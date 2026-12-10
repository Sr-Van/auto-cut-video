import logging
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from threading import Event, Lock, Thread
from types import SimpleNamespace

import numpy as np
from faster_whisper import BatchedInferencePipeline, WhisperModel
from faster_whisper.audio import decode_audio

from core.config import LANGUAGE, WHISPER_COMPUTE_TYPE, WHISPER_MODEL
from core.exceptions import check_cancelled

logger = logging.getLogger(__name__)


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Segment:
    start: float
    end: float
    text: str
    id: str = ""
    words: list[Word] = field(default_factory=list)


# Modelo carregado uma unica vez por processo. Carregar o `large` custa
# alguns segundos; em lote (varios clipes) isso precisa ser reaproveitado.
_MODEL: WhisperModel | None = None
_MODEL_KEY: tuple | None = None
_INIT_LOCK = Lock()
_RUN_LOCK = Lock()

SAMPLE_RATE = 16000
VAD_PARAMETERS = {"min_silence_duration_ms": 500, "speech_pad_ms": 200}

# --- passada completa em lote (so CUDA) ---
# Entra na chave do cache: mude quando o modo em lote passar a gerar outro resultado.
BATCH_ENGINE = "lote1"
# Fatias curtas limitam a RAM (mel empilhado) e deixam cancelar/reduzir o lote no meio.
SLICE_S = 300.0
SLICE_SEARCH_S = 20.0  # procura um silencio para cortar nos ultimos segundos da fatia
# VRAM (MB) por item do lote; estourar NAO da erro no Windows: ele pagina para a RAM
# e a transcricao fica dezenas de vezes mais lenta. Por isso o lote e calculado antes.
_BATCH_VRAM_MB = {"large": 350, "medium": 250, "turbo": 150}
_BATCH_CAP = {"large": 4}
_BATCH_CAP_DEFAULT = 8
_BATCH_VRAM_RESERVE_MB = 500
_BATCH_UNKNOWN_VRAM = 2
# Abaixo disto (segundos de audio por segundo) com lote > 1, reduz o lote.
_SLOW_REALTIME_FACTOR = 4.0
# O modo em lote nao refaz trechos ruins sozinho: estes limites (os mesmos do modo
# sequencial) marcam os que precisam ser refeitos.
_RETRY_COMPRESSION_RATIO = 2.4
_RETRY_AVG_LOGPROB = -1.0

# --- ressegmentacao pelas palavras (o lote devolve blocos de ~30 s) ---
RESEG_PAUSE_S = 0.5
RESEG_MAX_S = 8.0
_SENTENCE_END = (".", "?", "!", "…")


def _cuda_compute_types() -> set[str]:
    """Tipos suportados na GPU; vazio = sem CUDA."""
    try:
        import ctranslate2

        if ctranslate2.get_cuda_device_count() <= 0:
            return set()
        return set(ctranslate2.get_supported_compute_types("cuda"))
    except Exception:
        return set()


def resolve_compute_type(compute_type: str | None) -> str:
    """`auto` vira float16 na GPU: o padrao do CTranslate2 escolhe int8_float16, que e
    mais lento nas placas recentes. Escolhas explicitas sao respeitadas."""
    chosen = (compute_type or WHISPER_COMPUTE_TYPE).strip() or WHISPER_COMPUTE_TYPE
    if chosen == "auto" and "float16" in _cuda_compute_types():
        return "float16"
    return chosen


def uses_batch() -> bool:
    """A passada completa roda em lote? Em CPU um lote pode travar minutos sem cancelar."""
    return bool(_cuda_compute_types())


def get_model(
    model_name: str | None = None,
    compute_type: str | None = None,
) -> WhisperModel:
    global _MODEL, _MODEL_KEY
    chosen = (model_name or WHISPER_MODEL).strip() or WHISPER_MODEL
    eff_compute = resolve_compute_type(compute_type)
    with _INIT_LOCK:
        key = (chosen, eff_compute)
        if _MODEL is None or _MODEL_KEY != key:
            # solta o anterior antes: os dois juntos podem nao caber na VRAM
            _MODEL = None
            _MODEL_KEY = None
            _MODEL = WhisperModel(
                chosen, device="auto", compute_type=eff_compute
            )
            _MODEL_KEY = key
        return _MODEL


def preload_async(
    model_name: str | None = None, compute_type: str | None = None
) -> Thread:
    """Carrega e aquece o modelo em segundo plano (ex.: enquanto o audio baixa)."""

    def _load() -> None:
        try:
            model = get_model(model_name, compute_type)
            with _RUN_LOCK:
                segments, _info = model.transcribe(
                    np.zeros(SAMPLE_RATE, dtype=np.float32),
                    language=LANGUAGE,
                    beam_size=1,
                    vad_filter=False,
                )
                list(segments)
        except Exception:  # noqa: BLE001 - o erro real aparece na transcricao
            logger.debug("Pre-carga do modelo falhou", exc_info=True)

    thread = Thread(target=_load, name="whisper-preload", daemon=True)
    thread.start()
    return thread


def _free_vram_mb() -> int | None:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        out = subprocess.run(
            [exe, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        return int(out.strip().splitlines()[0])
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        return None


def pick_batch_size(model_name: str, free_mb: int | None) -> int:
    """Lote que cabe na VRAM livre (medida com o modelo ja carregado)."""
    name = (model_name or "").lower()
    family = next((f for f in ("turbo", "large", "medium") if f in name), "")
    cap = _BATCH_CAP.get(family, _BATCH_CAP_DEFAULT)
    if free_mb is None:
        return min(cap, _BATCH_UNKNOWN_VRAM)
    per_item = _BATCH_VRAM_MB.get(family, 100)
    return max(1, min(cap, (free_mb - _BATCH_VRAM_RESERVE_MB) // per_item))


def _slice_bounds(samples, slice_s: float = SLICE_S) -> list[tuple[int, int]]:
    """Corta o audio em fatias, sempre no ponto mais silencioso perto do limite."""
    total = len(samples)
    size = int(slice_s * SAMPLE_RATE)
    search = int(SLICE_SEARCH_S * SAMPLE_RATE)
    frame = int(0.3 * SAMPLE_RATE)
    bounds: list[tuple[int, int]] = []
    start = 0
    while total - start > size + search:
        window = samples[start + size - search : start + size]
        usable = len(window) // frame * frame
        energy = np.square(window[:usable].reshape(-1, frame)).mean(axis=1)
        quietest = int(energy.argmin())
        cut = start + size - search + quietest * frame + frame // 2
        bounds.append((start, cut))
        start = cut
    bounds.append((start, total))
    return bounds


def _is_suspect(seg) -> bool:
    """Trecho em lote que o modo sequencial teria refeito (repeticao ou baixa confianca)."""
    ratio = float(getattr(seg, "compression_ratio", 0.0) or 0.0)
    logprob = float(getattr(seg, "avg_logprob", 0.0) or 0.0)
    return ratio > _RETRY_COMPRESSION_RATIO or logprob < _RETRY_AVG_LOGPROB


def _shifted(seg, offset: float) -> SimpleNamespace:
    return SimpleNamespace(
        start=float(seg.start) + offset,
        end=float(seg.end) + offset,
        text=seg.text,
        words=[
            SimpleNamespace(
                start=float(w.start) + offset, end=float(w.end) + offset, word=w.word
            )
            for w in (getattr(seg, "words", None) or [])
        ],
    )


def _redo_sequential(model, samples, seg, language: str) -> list:
    """Refaz um trecho suspeito com as protecoes do modo sequencial."""
    begin = max(0, int((float(seg.start) - 0.2) * SAMPLE_RATE))
    finish = min(len(samples), int((float(seg.end) + 0.2) * SAMPLE_RATE))
    if finish <= begin:
        return []
    redone, _info = model.transcribe(
        samples[begin:finish],
        language=language,
        word_timestamps=True,
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters=dict(VAD_PARAMETERS),
    )
    return [_shifted(item, begin / SAMPLE_RATE) for item in redone]


def _transcribe_slice(
    model, samples, language: str, batch_size: int, cancel_event, on_segment
) -> list:
    # um pipeline por fatia: ele guarda estado (ultima fala) entre chamadas
    segments, _info = BatchedInferencePipeline(model).transcribe(
        samples,
        language=language,
        batch_size=batch_size,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters=dict(VAD_PARAMETERS),
    )
    out = []
    for seg in segments:
        check_cancelled(cancel_event)
        if _is_suspect(seg):
            out.extend(_redo_sequential(model, samples, seg, language))
        else:
            out.append(_shifted(seg, 0.0))
        on_segment(float(seg.end))
    return out


def _transcribe_batched(
    model, audio_path, model_name, language, cancel_event, progress_callback
) -> list:
    samples = decode_audio(audio_path, sampling_rate=SAMPLE_RATE)
    check_cancelled(cancel_event)
    batch = pick_batch_size(model_name, _free_vram_mb())
    total_s = len(samples) / SAMPLE_RATE
    last_pct = [-1]

    def report(seconds: float) -> None:
        if progress_callback is None or total_s <= 0:
            return
        frac = max(0.0, min(1.0, seconds / total_s))
        pct = int(round(frac * 100))
        if pct > last_pct[0]:
            last_pct[0] = pct
            progress_callback(frac)

    out: list = []
    for begin, finish in _slice_bounds(samples):
        check_cancelled(cancel_event)
        offset = begin / SAMPLE_RATE
        started = time.perf_counter()
        while True:
            try:
                part = _transcribe_slice(
                    model,
                    samples[begin:finish],
                    language,
                    batch,
                    cancel_event,
                    lambda end_s, base=offset: report(base + end_s),
                )
                break
            except RuntimeError as exc:
                if batch <= 1 or "memory" not in str(exc).lower():
                    raise
                batch = max(1, batch // 2)
                logger.warning("Sem VRAM na transcricao; lote reduzido para %d", batch)
        elapsed = time.perf_counter() - started
        audio_s = (finish - begin) / SAMPLE_RATE
        if batch > 1 and elapsed > 0 and audio_s / elapsed < _SLOW_REALTIME_FACTOR:
            batch = max(1, batch // 2)
            logger.warning("Transcricao lenta; lote reduzido para %d", batch)
        out.extend(_shifted(seg, offset) for seg in part)
        report(finish / SAMPLE_RATE)
    return out


def _resegment(raw_segments) -> list:
    """Quebra os blocos de ~30 s do lote em frases curtas, pelas palavras."""
    out: list = []

    def flush(words: list) -> None:
        text = "".join(w.word for w in words).strip()
        if text:
            out.append(
                SimpleNamespace(
                    start=words[0].start, end=words[-1].end, text=text, words=list(words)
                )
            )

    for seg in raw_segments:
        words = [w for w in (seg.words or []) if (w.word or "").strip()]
        if not words:
            if (seg.text or "").strip():
                out.append(seg)
            continue
        current: list = []
        for word in words:
            if current and (
                word.start - current[-1].end >= RESEG_PAUSE_S
                or current[-1].word.strip().endswith(_SENTENCE_END)
                or word.end - current[0].start > RESEG_MAX_S
            ):
                flush(current)
                current = []
            current.append(word)
        if current:
            flush(current)
    return out


def _transcribe_sequential(
    model, audio_path, language, word_timestamps, cancel_event, progress_callback
) -> list:
    raw_segments = []
    segments_iter, info = model.transcribe(
        audio_path,
        language=language,
        word_timestamps=word_timestamps,
        # sem herdar o texto da janela anterior: corta lacos de repeticao
        # (mesma protecao do _redo_sequential), sem custo de tempo
        condition_on_previous_text=False,
        vad_filter=True,
        vad_parameters=dict(VAD_PARAMETERS),
    )
    total_dur = float(getattr(info, "duration", 0.0) or 0.0)
    last_pct = -1
    for seg in segments_iter:
        check_cancelled(cancel_event)
        raw_segments.append(seg)
        if progress_callback is not None and total_dur > 0:
            frac = max(
                0.0,
                min(1.0, float(getattr(seg, "end", 0.0) or 0.0) / total_dur),
            )
            pct = int(round(frac * 100))
            if pct != last_pct:
                last_pct = pct
                progress_callback(frac)
    return raw_segments


def transcribe(
    audio_path: str,
    word_timestamps: bool = False,
    model_name: str | None = None,
    language: str | None = None,
    compute_type: str | None = None,
    cancel_event: Event | None = None,
    progress_callback=None,
    batched: bool = False,
) -> list[Segment]:
    """`batched` usa o modo em lote (bem mais rapido) quando ha GPU; sem GPU, ignora.

    Trechos curtos (clipes) ficam no sequencial, que refaz sozinho as alucinacoes.
    """
    check_cancelled(cancel_event)
    model = get_model(model_name, compute_type=compute_type)
    eff_lang = (language or LANGUAGE).strip() or LANGUAGE
    check_cancelled(cancel_event)

    # O modelo e compartilhado entre threads (clipes em paralelo), entao a
    # inferencia e serializada. A geracao precisa ser consumida sob o lock,
    # pois o trabalho de fato acontece durante a iteracao.
    with _RUN_LOCK:
        check_cancelled(cancel_event)
        if batched and uses_batch():
            raw_segments = _resegment(
                _transcribe_batched(
                    model,
                    audio_path,
                    model_name or WHISPER_MODEL,
                    eff_lang,
                    cancel_event,
                    progress_callback,
                )
            )
        else:
            raw_segments = _transcribe_sequential(
                model,
                audio_path,
                eff_lang,
                word_timestamps,
                cancel_event,
                progress_callback,
            )

    result: list[Segment] = []
    for i, seg in enumerate(raw_segments, start=1):
        check_cancelled(cancel_event)
        words: list[Word] = []
        if word_timestamps:
            for raw in getattr(seg, "words", None) or []:
                text = (getattr(raw, "word", "") or "").strip()
                if not text:
                    continue
                words.append(
                    Word(start=float(raw.start), end=float(raw.end), text=text)
                )
        result.append(
            Segment(
                id=f"S{i:04d}",
                start=seg.start,
                end=seg.end,
                text=seg.text.strip(),
                words=words,
            )
        )
    return result


if __name__ == "__main__":
    import sys

    if len(sys.argv) != 2:
        print("Uso: python -m core.transcriber <audio>")
        raise SystemExit(1)

    for seg in transcribe(sys.argv[1], word_timestamps=True):
        print(f"[{seg.start:7.2f} - {seg.end:7.2f}] {seg.text}")
        for word in seg.words:
            print(f"    {word.start:7.2f} - {word.end:7.2f}  {word.text}")
