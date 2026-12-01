"""Metricas de execucao: tempos de download, transcricao e analise de IA.

Cada execucao do pipeline gera um `RunMetrics`. Ao final ele e acrescentado a
`<pasta de saida>/desempenho.jsonl` (uma linha JSON por execucao). So os tempos
das tres etapas sao medidos; revisao e render ficam de fora. Nada aqui guarda
chaves de API: o snapshot de configuracoes tem so nomes de provedores/modelos.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

HISTORY_FILENAME = "desempenho.jsonl"

STATUS_DONE = "concluido"
STATUS_FAILED = "falhou"
STATUS_CANCELLED = "cancelado"
STATUSES = (STATUS_DONE, STATUS_FAILED, STATUS_CANCELLED)

# Etapas medidas por `stage()`.
STAGE_AUDIO = "download_audio"
STAGE_SECTIONS = "download_trechos"
STAGE_TRANSCRIPTION = "transcricao"
STAGE_ANALYSIS = "analise"
# Do inicio dos downloads de trechos ao ultimo clipe pronto (download + legenda +
# enquadramento + render, que se sobrepoem).
STAGE_CUT = "corte"

_MAX_ERROR_CHARS = 500
_MAX_LISTED_MODELS = 12

# Rotulos canonicos de Ajustes (gui/settings_dialog.py).
LABEL_WHISPER = "Modelo de transcrição (Whisper)"
LABEL_LANGUAGE = "Idioma"
LABEL_AI_MODEL = "Modelo de IA"
LABEL_EFFORT = "Esforço de raciocínio"
LABEL_MAX_CLIPS = "Quantidade de cortes"
LABEL_MIN_SCORE = "Rigor da IA (nota mínima)"
LABEL_MIN_DURATION = "Duração mínima do corte"
LABEL_MAX_DURATION = "Duração máxima do corte"
LABEL_PAUSE = "Pausa natural para corte"
LABEL_FOCUS = "Instrução para a IA"
LABEL_PROVIDERS = "Provedores e modelos"

REASONING_EFFORTS = ("off", "low", "medium", "high")


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def settings_snapshot(options) -> dict:
    """Configuracoes do usuario que influenciam as tres etapas, com rotulos de Ajustes.

    Valores ja vem prontos para exibicao. Nunca inclui chaves de API.
    """
    ai_model = str(getattr(options, "ai_model", "") or "").strip()
    effort = str(getattr(options, "ai_reasoning_effort", "") or "").strip()
    focus = str(getattr(options, "focus_instruction", "") or "").strip()
    return {
        LABEL_WHISPER: str(getattr(options, "whisper_model", "") or ""),
        LABEL_LANGUAGE: str(getattr(options, "language", "") or ""),
        LABEL_AI_MODEL: ai_model or "automático",
        LABEL_EFFORT: effort or "padrão do provedor",
        LABEL_MAX_CLIPS: int(getattr(options, "max_clips", 0) or 0),
        LABEL_MIN_SCORE: int(getattr(options, "min_viral_score", 0) or 0),
        LABEL_MIN_DURATION: f"{int(getattr(options, 'min_clip_duration', 0) or 0)} s",
        LABEL_MAX_DURATION: f"{int(getattr(options, 'max_clip_duration', 0) or 0)} s",
        LABEL_PAUSE: f"{float(getattr(options, 'pause_gap', 0.0) or 0.0):g} s",
        LABEL_FOCUS: "sim" if focus else "não",
    }


class RunMetrics:
    """Coletor thread-safe dos tempos e do contexto de uma execucao."""

    def __init__(self, options=None) -> None:
        self._lock = threading.Lock()
        self.run_id = uuid.uuid4().hex[:12]
        self.started_at = _now_iso()
        self._t0 = time.perf_counter()
        self._total_s: float | None = None
        self.finished_at = ""
        self.status = STATUS_FAILED
        self.error = ""
        self.titulo = ""
        self.origem = ""  # "link" ou "arquivo"
        self.duracao_video_s: float | None = None
        self.configuracoes: dict = settings_snapshot(options) if options is not None else {}
        self._timers: dict[str, float] = {}
        self._notes: dict[str, dict] = {
            STAGE_AUDIO: {},
            STAGE_SECTIONS: {},
            STAGE_TRANSCRIPTION: {},
            STAGE_ANALYSIS: {},
        }
        self._attempts: list[dict] = []

    # -- coleta
    @contextmanager
    def stage(self, name: str):
        """Mede (perf_counter) o tempo gasto dentro do bloco; soma se repetido."""
        start = time.perf_counter()
        try:
            yield self
        finally:
            elapsed = time.perf_counter() - start
            with self._lock:
                self._timers[name] = self._timers.get(name, 0.0) + elapsed

    def add_seconds(self, name: str, seconds: float) -> None:
        with self._lock:
            self._timers[name] = self._timers.get(name, 0.0) + max(0.0, float(seconds))

    def seconds(self, name: str) -> float | None:
        with self._lock:
            return self._timers.get(name)

    def note(self, section: str, **fields) -> None:
        """Anota campos de uma etapa (ex.: em_cache, reaproveitado, provedor)."""
        with self._lock:
            self._notes.setdefault(section, {}).update(fields)

    def get_note(self, section: str, key: str, default=None):
        with self._lock:
            return self._notes.get(section, {}).get(key, default)

    def add_attempt(
        self,
        provedor: str,
        modelo: str,
        segundos: float,
        resultado: str,
        *,
        bloco: int | None = None,
        http: int | None = None,
    ) -> None:
        item: dict = {
            "provedor": str(provedor or ""),
            "modelo": str(modelo or ""),
            "segundos": round(float(segundos), 3),
            "resultado": str(resultado),
        }
        if bloco is not None:
            item["bloco"] = int(bloco)
        if http is not None:
            item["http"] = int(http)
        with self._lock:
            self._attempts.append(item)

    def set_providers(self, targets) -> None:
        """Ordem dos provedores e modelos configurados (so nomes, nunca chaves)."""
        listed = []
        for target in targets or ():
            models = [str(m) for m in (getattr(target, "models", ()) or ())]
            listed.append(
                {
                    "provedor": str(
                        getattr(target, "provider_name", "")
                        or getattr(target, "provider", "")
                    ),
                    "modelos": models[:_MAX_LISTED_MODELS],
                    "total_modelos": len(models),
                }
            )
        with self._lock:
            self.configuracoes[LABEL_PROVIDERS] = listed

    def finish(self, status: str, error: str = "") -> None:
        with self._lock:
            self.status = status if status in STATUSES else STATUS_FAILED
            self.error = str(error or "")[:_MAX_ERROR_CHARS]
            if not self.finished_at:
                self.finished_at = _now_iso()
                self._total_s = time.perf_counter() - self._t0

    # -- saida
    def to_dict(self) -> dict:
        with self._lock:
            timers = dict(self._timers)
            notes = {k: dict(v) for k, v in self._notes.items()}
            attempts = [dict(a) for a in self._attempts]
            config = json.loads(json.dumps(self.configuracoes, ensure_ascii=False))

        def secs(name):
            value = timers.get(name)
            return None if value is None else round(value, 3)

        audio_seconds = secs(STAGE_AUDIO)
        sections = notes[STAGE_SECTIONS]
        sections_seconds = secs(STAGE_SECTIONS)
        download = None
        if audio_seconds is not None or sections or sections_seconds is not None:
            download = {
                "audio": (
                    None
                    if audio_seconds is None
                    else {
                        "segundos": audio_seconds,
                        "reaproveitado": bool(notes[STAGE_AUDIO].get("reaproveitado")),
                    }
                ),
                "trechos": (
                    None
                    if not sections and sections_seconds is None
                    else {
                        "segundos": sections_seconds
                        if sections_seconds is not None
                        else round(float(sections.get("segundos") or 0.0), 3),
                        "quantidade": int(sections.get("quantidade") or 0),
                        "reaproveitados": int(sections.get("reaproveitados") or 0),
                    }
                ),
            }

        transcription = None
        if secs(STAGE_TRANSCRIPTION) is not None:
            transcription = {
                "segundos": secs(STAGE_TRANSCRIPTION),
                "em_cache": bool(notes[STAGE_TRANSCRIPTION].get("em_cache")),
            }

        analysis = None
        if secs(STAGE_ANALYSIS) is not None:
            n = notes[STAGE_ANALYSIS]
            analysis = {
                "segundos": secs(STAGE_ANALYSIS),
                "em_cache": bool(n.get("em_cache")),
                "provedor": n.get("provedor", ""),
                "modelo": n.get("modelo", ""),
                "esforco_pedido": n.get("esforco_pedido", ""),
                "esforco_aplicado": n.get("esforco_aplicado", ""),
                "blocos": int(n.get("blocos") or 0),
                "tentativas": attempts,
            }

        return {
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "status": self.status,
            "error": self.error,
            "titulo": self.titulo,
            "origem": self.origem,
            "duracao_video_s": self.duracao_video_s,
            "download": download,
            "transcricao": transcription,
            "analise": analysis,
            "corte": (
                None if secs(STAGE_CUT) is None else {"segundos": secs(STAGE_CUT)}
            ),
            "total_segundos": (
                None if self._total_s is None else round(self._total_s, 3)
            ),
            "configuracoes": config,
        }


# -- historico (JSON Lines, so acrescenta)
def history_path(output_dir) -> Path:
    return Path(output_dir) / HISTORY_FILENAME


def append_history(path, entry) -> None:
    """Acrescenta uma execucao ao historico. `entry` e um dict ou um RunMetrics."""
    data = entry.to_dict() if isinstance(entry, RunMetrics) else entry
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    line = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    with target.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _sort_key(entry: dict) -> float:
    raw = str(entry.get("started_at") or "")
    try:
        return datetime.fromisoformat(raw).timestamp()
    except (TypeError, ValueError, OverflowError, OSError):
        return float("-inf")


def load_history(path, limit: int | None = None) -> list[dict]:
    """Le o historico, ignorando linhas corrompidas. Mais recentes primeiro."""
    target = Path(path)
    if not target.is_file():
        return []
    entries: list[dict] = []
    try:
        with target.open("r", encoding="utf-8", errors="replace") as handle:
            for raw in handle:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except (ValueError, json.JSONDecodeError):
                    continue
                if isinstance(item, dict):
                    entries.append(item)
    except OSError:
        return []
    # ordem de arquivo invertida como desempate: o que foi gravado por ultimo vem antes
    entries.reverse()
    entries.sort(key=_sort_key, reverse=True)
    if limit is not None:
        entries = entries[: max(0, int(limit))]
    return entries
