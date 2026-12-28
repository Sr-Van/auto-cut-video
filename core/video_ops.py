import os
import re
import shutil
import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from threading import Event
from typing import NamedTuple

from core import audio, cache, captions, framing, layouts, render, transcriber
from core.config import OUTPUT_DIR
from core.exceptions import (
    check_cancelled,
    run_cmd,
    run_interruptible_cmd,
)
from core.options import ProcessingOptions
from utils.timefmt import clamp_seconds, hhmmss_to_seconds, seconds_to_hhmmss


# (indice do clipe, cut_start abs, cut_end abs) -> (arquivo que contem a janela, offset_s).
# Tempo local no arquivo = tempo absoluto - offset_s.
SourceResolver = Callable[[int, float, float], tuple[str, float]]


class _Source(NamedTuple):
    """Fonte de um clipe: arquivo de midia (possivelmente so o trecho) + linha do tempo."""

    local_path: str
    offset: float = 0.0
    audio_path: str | None = None  # audio completo (timeline absoluta) p/ retranscrever
    source_hash: str | None = None  # hash pre-calculado da fonte (chaves de cache)


def _require_ffmpeg() -> str:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise RuntimeError(
            "FFmpeg nao encontrado. Instale o FFmpeg e adicione ao PATH."
        )
    return ffmpeg


def _require_ffprobe() -> str:
    ffprobe = shutil.which("ffprobe")
    if ffprobe is None:
        raise RuntimeError(
            "ffprobe nao encontrado. Instale o FFmpeg e adicione ao PATH."
        )
    return ffprobe


def get_duration(video_path: str) -> float:
    ffprobe = _require_ffprobe()
    cmd = [
        ffprobe,
        "-v",
        "error",
        "-show_entries",
        "format=duration",
        "-of",
        "default=noprint_wrappers=1:nokey=1",
        str(video_path),
    ]
    result = run_cmd(cmd, timeout=30)
    if result.returncode != 0:
        raise RuntimeError(f"Falha ao obter duracao: {result.stderr}")
    return float(result.stdout.strip())


def _cut_window(start: str, end: str, total_duration: float, padding_s: float):
    """Janela de corte com padding, limitada a duracao do video."""
    start_s = hhmmss_to_seconds(start)
    end_s = hhmmss_to_seconds(end)
    cut_start = clamp_seconds(start_s - padding_s, total_duration)
    cut_end = clamp_seconds(end_s + padding_s, total_duration)
    return cut_start, cut_end


def cut_clip(
    video_path: str,
    start: str,
    end: str,
    total_duration: float,
    out_path: str,
    padding_s: float = 0.3,
    cancel_event: Event | None = None,
    *,
    offset: float = 0.0,
) -> str:
    """Corta a janela (tempos absolutos) em copy-mode.

    `offset` != 0: `video_path` e um trecho cujo t=0 equivale ao tempo absoluto `offset`.
    """
    check_cancelled(cancel_event)
    ffmpeg = _require_ffmpeg()
    cut_start, cut_end = _cut_window(start, end, total_duration, padding_s)
    if offset:
        local_start = cut_start - offset
        if abs(local_start) < 0.05:
            # o trecho baixado ja e exatamente a janela: so copia
            shutil.copyfile(video_path, out_path)
            return out_path
        cut_start, cut_end = local_start, cut_end - offset

    cmd = [
        ffmpeg,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        str(cut_start),
        "-to",
        str(cut_end),
        "-i",
        str(video_path),
        "-c:v",
        "copy",
        "-c:a",
        "copy",
        str(out_path),
    ]
    result = run_interruptible_cmd(
        cmd,
        cancel_event=cancel_event,
        cleanup_path=out_path,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Falha ao cortar clip: {result.stderr}")
    return out_path


def _write_clip_captions(words, options: ProcessingOptions, tmp_dir: str) -> str:
    """Grava o .ass no diretorio temporario (fontes sao copiadas em `render_clip`)."""
    ass_path = os.path.join(tmp_dir, "captions.ass")
    captions.write_ass(words, ass_path, options, options.width, options.height)
    return ass_path


def _transcribe_clip_words(
    video_path: str,
    cut_start: float,
    cut_end: float,
    out_dir: Path,
    index: int,
    options: ProcessingOptions,
    cancel_event: Event | None = None,
    *,
    source_hash: str | None = None,
) -> list[captions.CaptionWord]:
    """Retranscreve so o trecho do clipe (timing local, mais preciso) com cache.

    `video_path` e a midia completa (video ou audio) na linha do tempo absoluta.
    """
    check_cancelled(cancel_event)
    cache_dir = out_dir / ".cache"
    key = cache.make_clip_key(
        video_path,
        cut_start,
        cut_end,
        options.whisper_model,
        options.language,
        options.whisper_compute_type,
        source_hash=source_hash,
    )
    win_tag = cache.window_hash(video_path, cut_start, cut_end, source_hash=source_hash)
    path = cache.clip_transcript_path(cache_dir, win_tag)

    segments = cache.load_transcript_file(path, key)
    if segments is None:
        with tempfile.TemporaryDirectory(prefix="autocut_audio_") as tmp_dir:
            wav_path = audio.extract_audio_segment(
                video_path,
                cut_start,
                cut_end,
                tmp_dir,
                cancel_event=cancel_event,
            )
            segments = transcriber.transcribe(
                wav_path,
                word_timestamps=True,
                model_name=options.whisper_model,
                language=options.language,
                compute_type=options.whisper_compute_type,
                cancel_event=cancel_event,
            )
        cache.save_transcript_file(path, key, segments)

    words: list[captions.CaptionWord] = []
    for seg in segments:
        for word in seg.words:
            text = (word.text or "").strip()
            if text:
                words.append(
                    captions.CaptionWord(start=word.start, end=word.end, text=text)
                )
    words.sort(key=lambda item: item.start)
    return words


# Trecho sem nenhuma palavra a partir do qual a transcricao geral fica sob suspeita: em
# falas sobrepostas o lote pode perder palavras, e o modo sequencial recupera.
WORDLESS_GAP_S = 3.0


def _has_wordless_gap(words, duration: float) -> bool:
    """Ha um buraco longo sem palavras no clipe (inclusive no comeco ou no fim)?"""
    cursor = 0.0
    for word in words:
        if word.start - cursor > WORDLESS_GAP_S:
            return True
        cursor = max(cursor, word.end)
    return duration - cursor > WORDLESS_GAP_S


def _clip_words(
    video_path: str,
    cut_start: float,
    cut_end: float,
    out_dir: Path,
    index: int,
    options: ProcessingOptions,
    segments,
    cancel_event: Event | None = None,
    *,
    source_hash: str | None = None,
):
    mode = options.caption_transcribe_mode
    if mode != "clip" and segments:
        words = captions.words_in_window(segments, cut_start, cut_end)
        if mode == "full" or (
            words and not _has_wordless_gap(words, cut_end - cut_start)
        ):
            return words
    if mode != "full":
        return _transcribe_clip_words(
            video_path,
            cut_start,
            cut_end,
            out_dir,
            index,
            options=options,
            cancel_event=cancel_event,
            source_hash=source_hash,
        )
    return []


def _process_vertical(
    video_path,
    clip,
    total_duration,
    out_path,
    options,
    segments,
    index,
    cancel_event: Event | None = None,
    source: _Source | None = None,
    warn_callback=None,
):
    check_cancelled(cancel_event)
    # Tempos ABSOLUTOS (palavras, chaves de cache, metadados); o arquivo de render pode
    # ser so um trecho -> seeks usam tempos LOCAIS (absoluto - offset).
    cut_start, cut_end = _cut_window(
        clip["start"], clip["end"], total_duration, options.padding_s
    )
    src = source or _Source(video_path)
    local_path = src.local_path
    local_start = cut_start - src.offset
    local_end = cut_end - src.offset
    words_media = src.audio_path or video_path
    shash = src.source_hash
    hash_kw = {"source_hash": shash} if shash else {}

    layout = layouts.get_layout(options.layout_id)
    band_text = (
        layouts.clip_band_text(
            clip, options.layout_text_source, options.layout_custom_text
        )
        if layout.has_text
        else ""
    )
    need_words = bool(options.captions_enabled or layout.dynamic)
    words = (
        _clip_words(
            words_media,
            cut_start,
            cut_end,
            Path(out_path).parent,
            index,
            options,
            segments,
            cancel_event=cancel_event,
            **hash_kw,
        )
        if need_words
        else []
    )
    if not words and layout.dynamic and options.caption_transcribe_mode == "full":
        words = _transcribe_clip_words(
            words_media,
            cut_start,
            cut_end,
            Path(out_path).parent,
            index,
            options=options,
            cancel_event=cancel_event,
            **hash_kw,
        )

    plan = None
    if layout.needs_vision:
        speech_words = (
            words
            if words
            else (
                captions.words_in_window(segments, cut_start, cut_end)
                if segments
                else []
            )
        )
        win_tag = cache.window_hash(
            words_media if shash else video_path, cut_start, cut_end, **hash_kw
        )
        plan = framing.analyze_clip(
            local_path,
            local_start,
            local_end,
            words=speech_words,
            want_cam=any(s.kind in ("cam", "content") for s in layout.slots),
            dynamic=layout.dynamic,
            cache_path=cache.framing_cache_path(
                Path(out_path).parent / ".cache", win_tag
            ),
            cache_key={
                "video": shash or cache.video_hash(video_path),
                "window": [round(cut_start, 3), round(cut_end, 3)],
                "layout": layout.id,
                "has_words": bool(speech_words),
            },
            cancel_event=cancel_event,
        )
    check_cancelled(cancel_event)
    extra = {"plan": plan, "band_text": band_text}
    if warn_callback is not None:
        extra["warn_callback"] = warn_callback

    if options.captions_enabled and words:
        with tempfile.TemporaryDirectory(prefix="autocut_caps_") as tmp_dir:
            # Tamanho e posicao da legenda dependem do formato escolhido.
            ass_path = _write_clip_captions(
                words, layouts.caption_options(options), tmp_dir
            )
            return render.render_clip(
                local_path,
                local_start,
                local_end,
                out_path,
                options=options,
                ass_path=ass_path,
                cancel_event=cancel_event,
                **extra,
            )

    return render.render_clip(
        local_path,
        local_start,
        local_end,
        out_path,
        options=options,
        cancel_event=cancel_event,
        **extra,
    )


def _safe_filename(title, fallback: str, max_length: int = 120) -> str:
    """Converte o titulo em um nome de arquivo valido (Windows/Linux)."""
    name = str(title or "").strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        return fallback
    return name[:max_length].rstrip(" .")


def _process_copy(
    video_path,
    clip,
    total_duration,
    out_path,
    options,
    segments,
    index,
    cancel_event: Event | None = None,
    source: _Source | None = None,
):
    src = source or _Source(video_path)
    return cut_clip(
        src.local_path,
        clip["start"],
        clip["end"],
        total_duration,
        out_path,
        options.padding_s,
        cancel_event=cancel_event,
        offset=src.offset,
    )


def cut_all(
    video_path: str | None,
    clips,
    total_duration: float | None = None,
    output_dir: str | None = None,
    vertical: bool | None = None,
    options: ProcessingOptions | None = None,
    segments=None,
    progress_callback=None,
    cancel_event: Event | None = None,
    *,
    source_resolver: SourceResolver | None = None,
    audio_path: str | None = None,
    source_hash: str | None = None,
) -> list[str]:
    """Renderiza todos os clipes.

    `source_resolver(idx, cut_start, cut_end) -> (arquivo, offset_s)` permite que cada
    clipe use um arquivo que contem so a sua janela (tempo local = absoluto - offset);
    e chamado dentro do worker, entao downloads se sobrepoem ao render. Sem resolver,
    todos usam `video_path` com offset 0. `audio_path` = audio completo na timeline
    absoluta (retranscricao por clipe); `source_hash` = hash pre-calculado da fonte.
    """
    check_cancelled(cancel_event)
    options = (options or ProcessingOptions.from_env_or_config()).normalize()

    if video_path is None and source_resolver is None:
        raise ValueError("Informe video_path ou source_resolver.")
    if source_resolver is not None and (total_duration is None or output_dir is None):
        raise ValueError("Com source_resolver, total_duration e output_dir sao obrigatorios.")

    if total_duration is None:
        total_duration = get_duration(video_path)

    if vertical is None:
        # Legendas exigem o caminho de render (que queima o .ass).
        vertical = (
            options.vertical_enabled
            or options.captions_enabled
            or options.layout_id not in (layouts.DEFAULT_LAYOUT_ID, "center")
            or bool(options.aux_audio_path)
        )

    out_dir = Path(output_dir) if output_dir else OUTPUT_DIR / Path(video_path).stem
    out_dir.mkdir(parents=True, exist_ok=True)

    process = _process_vertical if vertical else _process_copy

    if vertical and not source_hash:
        # calculado uma vez (video_hash le 1 MB); evita rehash por clipe
        hash_media = audio_path or video_path
        source_hash = cache.video_hash(hash_media) if hash_media else None

    if source_resolver is None:
        fixed_path = str(video_path)
        resolve = lambda _idx, _start, _end: (fixed_path, 0.0)  # noqa: E731
    else:
        resolve = source_resolver

    jobs = []
    used_names: set[str] = set()
    for idx, clip in enumerate(clips, start=1):
        cut_start, cut_end = _cut_window(
            clip["start"], clip["end"], total_duration, options.padding_s
        )
        clip["cut_start"] = seconds_to_hhmmss(cut_start)
        clip["cut_end"] = seconds_to_hhmmss(cut_end)
        clip["cut_duration_s"] = round(max(0.0, cut_end - cut_start), 2)
        category = clip.get("category", "CORTE")
        fallback = f"clip_{idx:03d}_{category}"
        base_name = _safe_filename(clip.get("title"), fallback)
        name = base_name
        suffix = 2
        while name.lower() in used_names:
            name = f"{base_name}_{suffix}"
            suffix += 1
        used_names.add(name.lower())
        out_path = out_dir / f"{name}.mp4"
        jobs.append((idx, clip, str(out_path), cut_start, cut_end))

    if not jobs:
        return []

    def _warn(msg: str) -> None:
        if progress_callback:
            progress_callback("clipes", 70, msg)

    stop = threading.Event()

    def _run_job(idx, clip, out_path, cut_start, cut_end):
        if stop.is_set():
            return None
        local_path, offset = resolve(idx, cut_start, cut_end)
        check_cancelled(cancel_event)
        if stop.is_set():
            return None
        source = _Source(str(local_path), float(offset), audio_path, source_hash)
        return process(
            video_path,
            clip,
            total_duration,
            out_path,
            options,
            segments,
            idx,
            cancel_event,
            source,
            **({"warn_callback": _warn} if vertical else {}),
        )

    max_workers = options.max_workers if vertical else None
    executor = ThreadPoolExecutor(max_workers=max_workers)
    try:
        futures = {
            executor.submit(_run_job, *job): job[2] for job in jobs
        }

        total = len(futures)
        results: dict[str, str] = {}
        done = 0
        for future in as_completed(futures):
            out_path = futures[future]
            results[out_path] = future.result()
            check_cancelled(cancel_event)
            done += 1
            if progress_callback:
                percent = 70 + int(22 * done / max(1, total))
                progress_callback(
                    "clipes", percent, f"Clipes renderizados: {done}/{total}"
                )
    except BaseException:
        # cancelamento ou erro de um job: nao deixa o executor pendurado
        stop.set()
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    else:
        executor.shutdown(wait=True)

    return [results[job[2]] for job in jobs]
