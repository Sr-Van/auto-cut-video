"""Cache de transcricao em disco.

A chave inclui o hash do video (tamanho + mtime + primeiros MB) e os
parametros que alteram a transcricao. Qualquer divergencia = cache miss.
"""

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from core.transcriber import Segment, Word

HEAD_BYTES = 1024 * 1024  # primeiros 1 MB do video
TRANSCRIPT_FILENAME = "transcript.json"


def video_hash(video_path: str, head_bytes: int = HEAD_BYTES) -> str:
    """Hash barato: tamanho + mtime + primeiros bytes. Nao le o video inteiro."""
    path = Path(video_path)
    stat = path.stat()
    digest = hashlib.sha256()
    digest.update(str(stat.st_size).encode("utf-8"))
    digest.update(str(stat.st_mtime_ns).encode("utf-8"))
    with path.open("rb") as handle:
        digest.update(handle.read(head_bytes))
    return digest.hexdigest()


# Versao da transcricao por clipe (sequencial sem condition_on_previous_text);
# trocar o valor invalida so os caches de clipe.
CLIP_ENGINE = "seq-nocond"


def make_key(
    video_path,
    whisper_model,
    language,
    compute_type,
    word_timestamps=False,
    *,
    source_hash: str | None = None,
    engine: str = "",
) -> dict:
    """`source_hash` (opcional) reaproveita um hash ja calculado da fonte.

    `engine` identifica o modo de transcricao; vazio (sequencial) mantem a chave
    antiga, entao caches ja gravados continuam validos.
    """
    key = {
        "video_hash": source_hash or video_hash(video_path),
        "whisper_model": whisper_model,
        "language": language,
        "compute_type": compute_type,
        "word_timestamps": bool(word_timestamps),
    }
    if engine:
        key["engine"] = engine
    return key


def make_clip_key(
    video_path,
    start_s,
    end_s,
    whisper_model,
    language,
    compute_type,
    *,
    source_hash: str | None = None,
    engine: str = CLIP_ENGINE,
) -> dict:
    """Chave para a transcricao de um trecho (sempre com palavras)."""
    key = make_key(
        video_path,
        whisper_model,
        language,
        compute_type,
        word_timestamps=True,
        source_hash=source_hash,
        engine=engine,
    )
    key["window"] = [round(float(start_s), 3), round(float(end_s), 3)]
    return key


def window_hash(
    video_path: str | None,
    start_s: float,
    end_s: float,
    *,
    source_hash: str | None = None,
) -> str:
    """Hash deterministico curto para identificar a janela [start_s, end_s] de um video."""
    raw = f"{source_hash or video_hash(video_path)}|{round(float(start_s), 3):.3f}|{round(float(end_s), 3):.3f}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def transcript_path(out_dir) -> Path:
    return Path(out_dir) / TRANSCRIPT_FILENAME


def clip_transcript_path(cache_dir, index_or_tag: int | str) -> Path:
    if isinstance(index_or_tag, int):
        return Path(cache_dir) / f"clip_{index_or_tag:03d}.json"
    return Path(cache_dir) / f"clip_{str(index_or_tag)}.json"


def framing_cache_path(cache_dir, index_or_tag: int | str) -> Path:
    if isinstance(index_or_tag, int):
        return Path(cache_dir) / f"framing_{index_or_tag:03d}.json"
    return Path(cache_dir) / f"framing_{str(index_or_tag)}.json"


def make_analysis_key(
    transcript_key: dict,
    *,
    focus: str = "",
    max_clips: int = 15,
    min_viral_score: int = 8,
    min_clip_duration: int = 30,
    max_clip_duration: int = 90,
    ai_model: str = "",
    ai_reasoning_effort: str = "",
) -> dict:
    """Chave de cache para a resposta da analise de IA (independe de legenda/layout)."""
    key = {
        "video_hash": transcript_key.get("video_hash", ""),
        "whisper_model": transcript_key.get("whisper_model", ""),
        "language": transcript_key.get("language", ""),
        "focus": " ".join((focus or "").split()),
        "max_clips": int(max_clips),
        "min_viral_score": int(min_viral_score),
        "min_clip_duration": int(min_clip_duration),
        "max_clip_duration": int(max_clip_duration),
        "ai_model": str(ai_model or "").strip(),
    }
    effort = str(ai_reasoning_effort or "").strip().lower()
    if effort:
        # so entra na chave quando definido: caches antigos (sem effort) continuam validos
        key["ai_reasoning_effort"] = effort
    return key


def analysis_cache_path(out_dir, analysis_key: dict) -> Path:
    canonical = json.dumps(analysis_key, sort_keys=True, ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return Path(out_dir) / ".cache" / f"analysis_{digest}.json"


def save_analysis(out_dir, analysis_key: dict, clips: list[dict]) -> Path:
    path = analysis_cache_path(out_dir, analysis_key)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "key": analysis_key,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "clips": clips,
    }
    path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return path


def load_analysis(out_dir, analysis_key: dict) -> list[dict] | None:
    path = analysis_cache_path(out_dir, analysis_key)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("key") != analysis_key:
        return None
    clips = data.get("clips")
    if not isinstance(clips, list):
        return None
    return [dict(c) for c in clips if isinstance(c, dict)]


def _segment_to_dict(segment, index) -> dict:
    return {
        "id": getattr(segment, "id", "") or f"S{index:04d}",
        "start": float(segment.start),
        "end": float(segment.end),
        "text": segment.text,
        "words": [
            {"start": float(w.start), "end": float(w.end), "text": w.text}
            for w in (getattr(segment, "words", None) or [])
        ],
    }


def save_transcript_file(path, key, segments) -> dict:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {
        "key": key,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "segments": [
            _segment_to_dict(seg, i) for i, seg in enumerate(segments, start=1)
        ],
    }
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return data


def load_transcript_file(path, key) -> list[Segment] | None:
    """Retorna os segmentos apenas se TODOS os campos da chave baterem."""
    path = Path(path)
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("key") != key:
        return None
    raw_segments = data.get("segments")
    if not isinstance(raw_segments, list):
        return None
    try:
        segments = []
        for i, raw in enumerate(raw_segments, start=1):
            words = [
                Word(
                    start=float(w["start"]),
                    end=float(w["end"]),
                    text=str(w.get("text", "")),
                )
                for w in (raw.get("words") or [])
            ]
            segments.append(
                Segment(
                    id=raw.get("id") or f"S{i:04d}",
                    start=float(raw["start"]),
                    end=float(raw["end"]),
                    text=str(raw.get("text", "")),
                    words=words,
                )
            )
        return segments
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def save_transcript(out_dir, key, segments) -> dict:
    return save_transcript_file(transcript_path(out_dir), key, segments)


def load_transcript(out_dir, key) -> list[Segment] | None:
    return load_transcript_file(transcript_path(out_dir), key)
