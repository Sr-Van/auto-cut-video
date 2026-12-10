import copy
import logging
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from threading import Event

import yt_dlp

from core.config import COOKIES_FILE, TEMP_DIR
from core.exceptions import PipelineCancelledError, check_cancelled

logger = logging.getLogger(__name__)

OUTPUT_DIR = str(TEMP_DIR)
_YT_ID_RE = re.compile(
    r"(?:v=|youtu\.be/|/shorts/|/live/|/embed/)([A-Za-z0-9_-]{11})"
)

VIDEO_FORMAT = (
    "bestvideo[height<=1080][vcodec^=avc1]+bestaudio[ext=m4a]/"
    "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/"
    "best[height<=1080]/best"
)
AUDIO_FORMAT = "bestaudio[ext=m4a]/bestaudio/best"

# Trechos em H.264 sao copiados sem recodificar; este valor no lugar do encoder
# marca esse modo.
SECTION_COPY = "copy"
# Qualidade do re-encode intermediario dos trechos (o render final comprime de novo).
SECTION_CRF = 16
SECTION_PRESET = "veryfast"
DEFAULT_MAX_PARALLEL_SECTIONS = 3


def _extract_youtube_id(url: str) -> str | None:
    match = _YT_ID_RE.search(url or "")
    return match.group(1) if match else None


class _SilentLogger:
    """Engole a saida do yt-dlp (o `quiet` nao cala os `ERROR:`)."""

    def _ignore(self, _msg):
        pass

    debug = info = warning = error = _ignore


def fetch_video_title(url: str, timeout_s: float = 15.0) -> str:
    """Titulo do video pelos metadados do yt-dlp, sem baixar nada.

    Usa `process=False` (nao resolve formatos), entao e uma unica requisicao a
    pagina. Tenta sem cookies e depois com cookies.txt; cookies de navegador
    ficam de fora por serem lentos. Retorna "" em qualquer falha: o titulo e
    so cosmetico e nunca deve atrapalhar o corte.
    """
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "skip_download": True,
        "socket_timeout": timeout_s,
        "logger": _SilentLogger(),
    }
    strategies = [s for s in _cookie_strategies() if "cookiesfrombrowser" not in s]
    for cookie_opts in strategies:
        try:
            with yt_dlp.YoutubeDL({**opts, **cookie_opts}) as ydl:
                info = ydl.extract_info(url, download=False, process=False) or {}
        except Exception as e:  # noqa: BLE001
            if _is_auth_error(e):
                continue
            logger.debug("Falha ao obter titulo de %s: %s", url, e)
            return ""
        title = (info.get("title") or "").strip()
        if title:
            return title
    return ""


def _find_existing_download(diretorio_saida: str, video_id: str | None) -> str | None:
    if not video_id:
        return None
    out_dir = Path(diretorio_saida)
    if not out_dir.is_dir():
        return None
    for candidate in sorted(out_dir.glob(f"*.{video_id}.mp4")):
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return str(candidate)
        except OSError:
            continue
    return None


def _ordered_strategies(preferred: dict | None = None) -> list[dict]:
    """Estrategias de cookies, tentando primeiro a que ja funcionou (se houver)."""
    strategies = list(_cookie_strategies())
    if preferred is None:
        return strategies
    return [preferred] + [s for s in strategies if s != preferred]


def _run_with_cookie_strategies(
    url: str,
    ydl_opts: dict,
    cancel_event: Event | None,
    *,
    download: bool,
    preferred_cookie_opts: dict | None = None,
) -> tuple[dict, dict, str]:
    """Roda `extract_info` percorrendo as estrategias de cookies.

    Retorna `(cookie_opts_usado, info_dict, nome_de_arquivo_previsto)`.
    Excecoes: `PipelineCancelledError` (cancelamento) ou o ultimo erro do yt-dlp.
    """
    last_error: Exception | None = None
    for cookie_opts in _ordered_strategies(preferred_cookie_opts):
        check_cancelled(cancel_event)
        try:
            with yt_dlp.YoutubeDL({**ydl_opts, **cookie_opts}) as ydl:
                _safe_print(
                    f"Extraindo informações{' e baixando' if download else ''}: "
                    f"{url}... {cookie_opts or ''}"
                )
                info_dict = ydl.extract_info(url, download=download)
                check_cancelled(cancel_event)
                filename = ydl.prepare_filename(info_dict) if info_dict else ""
                return cookie_opts, info_dict, filename
        except PipelineCancelledError:
            raise
        except Exception as e:
            if cancel_event is not None and cancel_event.is_set():
                raise
            last_error = e
            if not _is_auth_error(e) and cookie_opts:
                # falha ao ler cookies do navegador (ex.: nao instalado) -> tenta o proximo
                continue
            if not _is_auth_error(e):
                raise
            print("YouTube pediu autenticacao; tentando com cookies...")
    raise last_error or RuntimeError("Falha ao baixar o video")


def _make_progress_hook(
    cancel_event: Event | None,
    partial_files: set[str],
    progress_callback,
    stage: str,
    message: str,
):
    last_percent = -1

    def _progress_hook(d):
        nonlocal last_percent
        filename = d.get("filename") or d.get("tmpfilename")
        if filename:
            partial_files.add(str(filename))

        check_cancelled(cancel_event)

        if progress_callback is None or d.get("status") != "downloading":
            return
        total = d.get("total_bytes") or d.get("total_bytes_estimate")
        if not total:
            return
        downloaded = d.get("downloaded_bytes") or 0
        percent = int(downloaded * 100 / total)
        if percent == last_percent:
            return
        last_percent = percent
        progress_callback(stage, percent, message)

    return _progress_hook


def _handle_download_failure(
    exc: Exception,
    partial_files: set[str],
    diretorio_saida: str,
    cancel_event: Event | None,
    what: str,
) -> None:
    """Limpa parciais no cancelamento (re-lancando) e registra o erro caso contrario."""
    if isinstance(exc, PipelineCancelledError):
        _cleanup_partials(partial_files, diretorio_saida)
        raise exc
    if cancel_event is not None and cancel_event.is_set():
        _cleanup_partials(partial_files, diretorio_saida)
        raise PipelineCancelledError() from exc
    _safe_print(f"Erro ao baixar {what}: {exc}")


def download_video(
    url: str,
    diretorio_saida: str = OUTPUT_DIR,
    progress_callback=None,
    cancel_event: Event | None = None,
) -> str | None:
    check_cancelled(cancel_event)
    Path(diretorio_saida).mkdir(parents=True, exist_ok=True)
    existing = _find_existing_download(diretorio_saida, _extract_youtube_id(url))
    if existing:
        if progress_callback is not None:
            progress_callback("baixando", 100, "Vídeo já baixado, reutilizando...")
        return existing

    partial_files: set[str] = set()
    ydl_opts = {
        "format": VIDEO_FORMAT,
        "paths": {
            "home": diretorio_saida,
            "temp": diretorio_saida,
        },
        "outtmpl": diretorio_saida + "/%(title)s.%(id)s.%(ext)s",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": False,
        "no_warnings": True,
        "progress_hooks": [
            _make_progress_hook(
                cancel_event, partial_files, progress_callback, "baixando", "Baixando video..."
            )
        ],
    }
    try:
        _cookie_opts, _info, caminho_arquivo = _run_with_cookie_strategies(
            url, ydl_opts, cancel_event, download=True
        )
        caminho_arquivo = caminho_arquivo.rsplit(".", 1)[0] + ".mp4"
        _safe_print(f"caminho definido do arquivo: {caminho_arquivo}")
        return caminho_arquivo
    except Exception as e:
        _handle_download_failure(e, partial_files, diretorio_saida, cancel_event, "o vídeo")
        return None


def _find_existing_audio(diretorio_saida: str, video_id: str | None) -> str | None:
    if not video_id:
        return None
    out_dir = Path(diretorio_saida)
    if not out_dir.is_dir():
        return None
    for candidate in sorted(out_dir.glob(f"*.{video_id}.audio.*")):
        if candidate.suffix.lower() in (".part", ".ytdl"):
            continue
        try:
            if candidate.is_file() and candidate.stat().st_size > 0:
                return str(candidate)
        except OSError:
            continue
    return None


def _audio_stem(filename: str) -> str:
    """`Titulo.id.audio.m4a` -> `Titulo.id` (nome da pasta do projeto)."""
    stem = Path(filename).stem
    return stem[: -len(".audio")] if stem.endswith(".audio") else stem


def download_audio(
    url: str,
    diretorio_saida: str = OUTPUT_DIR,
    progress_callback=None,
    cancel_event: Event | None = None,
) -> dict | None:
    """Baixa so o audio (bestaudio). Retorna dict com audio_path/stem/duration ou None."""
    check_cancelled(cancel_event)
    Path(diretorio_saida).mkdir(parents=True, exist_ok=True)
    video_id = _extract_youtube_id(url)
    existing = _find_existing_audio(diretorio_saida, video_id)
    if existing:
        if progress_callback is not None:
            progress_callback("baixando_audio", 100, "Áudio já baixado, reutilizando...")
        stem = _audio_stem(existing)
        suffix = f".{video_id}"
        return {
            "audio_path": existing,
            "video_id": video_id,
            "title": stem[: -len(suffix)] if stem.endswith(suffix) else stem,
            "duration": None,
            "stem": stem,
            "cookie_opts": {},
            "reused": True,
        }

    partial_files: set[str] = set()
    ydl_opts = {
        "format": AUDIO_FORMAT,
        "paths": {
            "home": diretorio_saida,
            "temp": diretorio_saida,
        },
        "outtmpl": diretorio_saida + "/%(title)s.%(id)s.audio.%(ext)s",
        "noplaylist": True,
        "quiet": False,
        "no_warnings": True,
        "progress_hooks": [
            _make_progress_hook(
                cancel_event,
                partial_files,
                progress_callback,
                "baixando_audio",
                "Baixando audio...",
            )
        ],
    }
    try:
        cookie_opts, info, filename = _run_with_cookie_strategies(
            url, ydl_opts, cancel_event, download=True
        )
        audio_path = ""
        for item in info.get("requested_downloads") or []:
            candidate = item.get("filepath")
            if candidate and Path(candidate).is_file():
                audio_path = str(candidate)
                break
        if not audio_path:
            audio_path = filename
        if not audio_path or not Path(audio_path).is_file():
            raise RuntimeError("Falha ao baixar o audio.")
        _safe_print(f"caminho definido do audio: {audio_path}")
        duration = info.get("duration")
        return {
            "audio_path": audio_path,
            "video_id": info.get("id") or video_id,
            "title": info.get("title") or _audio_stem(filename),
            "duration": float(duration) if duration else None,
            "stem": _audio_stem(filename),
            "cookie_opts": dict(cookie_opts),
            "reused": False,
        }
    except Exception as e:
        _handle_download_failure(e, partial_files, diretorio_saida, cancel_event, "o áudio")
        return None


def section_filename(start_s: float, end_s: float) -> str:
    return f"seg_{int(round(start_s * 1000))}_{int(round(end_s * 1000))}.mp4"


def _section_encoder_args(encoder: str) -> list[str]:
    """Argumentos de saida do ffmpeg para o re-encode do trecho (alta qualidade)."""
    from core import render

    return [
        *render.encoder_args(encoder, SECTION_CRF, SECTION_PRESET),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
    ]


def _can_stream_copy(info: dict) -> bool:
    """O trecho pode ser copiado sem recodificar: video H.264 e audio AAC por HTTP.

    Com copia o yt-dlp corta no keyframe anterior e o ffmpeg marca o pre-roll para
    descarte (edit list), entao o arquivo continua comecando em t=0 == start_s. Outros
    codecs (AV1/VP9) ficariam mais pesados para decodificar no render; esses recodificam.
    """
    formats = info.get("requested_formats") or [info]
    video = [f.get("vcodec") or "" for f in formats if f.get("vcodec") not in (None, "none")]
    audio = [f.get("acodec") or "" for f in formats if f.get("acodec") not in (None, "none")]
    if not video:
        return False
    if any(f.get("protocol") not in ("http", "https") for f in formats):
        return False
    return all(v.startswith("avc1") for v in video) and all(
        a.startswith("mp4a") for a in audio
    )


def _detect_section_encoder(override: str = "") -> str:
    try:
        from core import render

        return render.detect_encoder(override)
    except Exception:  # noqa: BLE001 - sem ffmpeg/deteccao: cai para software
        return "libx264"


class SectionFetcher:
    """Baixa trechos de video (janelas ja com padding) de uma URL, sob demanda.

    - Cada trecho e baixado no maximo uma vez, mesmo com pedidos concorrentes.
    - `extract_info` roda uma unica vez (preguicosamente, sob lock).
    - Downloads simultaneos limitados por `max_parallel` (pool interno).
    - `prefetch` agenda todos os trechos para baixar enquanto o render roda.
    - O arquivo de cada trecho comeca em t=0 == start_s (cortes frame-accurate).
    """

    def __init__(
        self,
        url: str,
        diretorio_saida: str,
        cookie_opts: dict | None = None,
        progress_callback=None,
        cancel_event: Event | None = None,
        max_parallel: int = DEFAULT_MAX_PARALLEL_SECTIONS,
        total: int | None = None,
        encoder: str = "",
        stream_copy: bool = True,
    ) -> None:
        self.url = url
        self.diretorio_saida = str(diretorio_saida)
        self.cookie_opts = cookie_opts
        self.progress_callback = progress_callback
        self.cancel_event = cancel_event
        self.total = total
        self.encoder = encoder
        self.stream_copy = stream_copy
        self._lock = threading.Lock()
        self._info_lock = threading.Lock()
        self._info: dict | None = None
        self._futures: dict[tuple[float, float], Future] = {}
        self._done = 0
        # contadores para as metricas de desempenho (protegidos por self._lock)
        # trecho -> (inicio, fim) em time.perf_counter, so dos realmente baixados
        self._downloaded: dict[tuple[float, float], tuple[float, float]] = {}
        self._reused: set[tuple[float, float]] = set()
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, int(max_parallel)), thread_name_prefix="secao"
        )

    # -- caminhos / estado
    def path_for(self, start_s: float, end_s: float) -> Path:
        return Path(self.diretorio_saida) / section_filename(start_s, end_s)

    @staticmethod
    def _valid_file(path: Path) -> bool:
        try:
            return path.is_file() and path.stat().st_size > 0
        except OSError:
            return False

    def _mark_reused(self, start_s: float, end_s: float) -> None:
        with self._lock:
            self._reused.add((start_s, end_s))

    def stats(self) -> dict:
        """Trechos baixados, tempo decorrido (uniao dos intervalos) e reaproveitados.

        Os downloads rodam em paralelo; somar a duracao de cada um contaria o mesmo
        intervalo varias vezes. Aqui o tempo e o relogio real em que havia algum baixando.
        """
        with self._lock:
            intervals = sorted(self._downloaded.values())
            quantity = len(self._downloaded)
            reused = len(self._reused - set(self._downloaded))
        elapsed = 0.0
        cur_start = cur_end = None
        for start, end in intervals:
            if cur_end is None or start > cur_end:
                if cur_end is not None:
                    elapsed += cur_end - cur_start
                cur_start, cur_end = start, end
            else:
                cur_end = max(cur_end, end)
        if cur_end is not None:
            elapsed += cur_end - cur_start
        return {
            "segundos": round(elapsed, 3),
            "quantidade": quantity,
            "reaproveitados": reused,
        }

    def _report(self) -> None:
        with self._lock:
            self._done += 1
            done = self._done
            total = max(self.total or 0, done)
        if self.progress_callback is not None:
            self.progress_callback(
                "baixando_trechos",
                int(done * 100 / total),
                f"Baixando trechos de video: {done}/{total}",
            )

    def _get_info(self) -> dict:
        with self._info_lock:
            if self._info is None:
                ydl_opts = {
                    "format": VIDEO_FORMAT,
                    "noplaylist": True,
                    "quiet": True,
                    "no_warnings": True,
                }
                cookie_opts, info, _ = _run_with_cookie_strategies(
                    self.url,
                    ydl_opts,
                    self.cancel_event,
                    download=False,
                    preferred_cookie_opts=self.cookie_opts,
                )
                if not info:
                    raise RuntimeError("Falha ao obter informacoes do video.")
                self.cookie_opts = dict(cookie_opts)
                self._info = info
            return self._info

    # -- download de um trecho
    def _ydl_opts(
        self, target: Path, start_s: float, end_s: float, encoder: str, partials: set[str]
    ) -> dict:
        hook = _make_progress_hook(
            self.cancel_event, partials, None, "baixando_trechos", ""
        )
        copy_mode = encoder == SECTION_COPY
        opts = {
            "format": VIDEO_FORMAT,
            "download_ranges": yt_dlp.utils.download_range_func(None, [(start_s, end_s)]),
            # sem forcar keyframes o yt-dlp usa -c copy
            "force_keyframes_at_cuts": not copy_mode,
            "outtmpl": str(target).replace("%", "%%"),
            "merge_output_format": "mp4",
            "noplaylist": True,
            "quiet": True,
            "noprogress": True,
            "no_warnings": True,
            "progress_hooks": [hook],
            **(self.cookie_opts or {}),
        }
        if not copy_mode:
            opts["external_downloader_args"] = {"ffmpeg_o": _section_encoder_args(encoder)}
        return opts

    def _section_modes(self) -> list[str]:
        """Modos a tentar, em ordem: copia, encoder detectado e libx264 (reserva)."""
        modes = []
        if self.stream_copy and _can_stream_copy(self._get_info()):
            modes.append(SECTION_COPY)
        encoder = _detect_section_encoder(self.encoder)
        modes.append(encoder)
        # encoder escolhido pelo usuario nao cai para software sozinho
        if not self.encoder and encoder != "libx264":
            modes.append("libx264")
        return modes

    def _run_section(
        self, target: Path, start_s: float, end_s: float, encoder: str, partials: set[str]
    ) -> None:
        info = copy.deepcopy(self._get_info())
        with yt_dlp.YoutubeDL(self._ydl_opts(target, start_s, end_s, encoder, partials)) as ydl:
            ydl.process_ie_result(info, download=True)

    def _download_one(self, start_s: float, end_s: float) -> str:
        target = self.path_for(start_s, end_s)
        if self._valid_file(target):
            self._mark_reused(start_s, end_s)
            return str(target)
        check_cancelled(self.cancel_event)
        Path(self.diretorio_saida).mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        partials: set[str] = set()
        try:
            modes = self._section_modes()
            for i, mode in enumerate(modes):
                try:
                    self._run_section(target, start_s, end_s, mode, partials)
                    break
                except PipelineCancelledError:
                    raise
                except Exception as exc:
                    check_cancelled(self.cancel_event)
                    if i == len(modes) - 1:
                        raise
                    logger.warning(
                        "Trecho com '%s' falhou; repetindo com '%s' (%s)",
                        mode,
                        modes[i + 1],
                        str(exc)[:200],
                    )
        except PipelineCancelledError:
            _cleanup_partials(partials, self.diretorio_saida)
            raise
        except Exception as exc:
            if self.cancel_event is not None and self.cancel_event.is_set():
                _cleanup_partials(partials, self.diretorio_saida)
                raise PipelineCancelledError() from exc
            raise RuntimeError(
                f"Falha ao baixar trecho {start_s:.1f}s-{end_s:.1f}s: {exc}"
            ) from exc
        if not self._valid_file(target):
            raise RuntimeError(
                f"Falha ao baixar trecho {start_s:.1f}s-{end_s:.1f}s: arquivo nao gerado."
            )
        with self._lock:
            self._downloaded[(start_s, end_s)] = (started, time.perf_counter())
        return str(target)

    def _worker(self, start_s: float, end_s: float) -> str:
        result = self._download_one(start_s, end_s)
        self._report()
        return result

    def _future_for(self, start_s: float, end_s: float) -> Future:
        key = (start_s, end_s)
        with self._lock:
            future = self._futures.get(key)
            if future is None:
                future = self._pool.submit(self._worker, start_s, end_s)
                self._futures[key] = future
            return future

    # -- API publica
    def prefetch(self, sections) -> None:
        """Agenda o download de todos os trechos (em ordem), sem bloquear."""
        for start_s, end_s in sections:
            if not self._valid_file(self.path_for(start_s, end_s)):
                self._future_for(start_s, end_s)
            else:
                self._mark_reused(start_s, end_s)

    def get(self, start_s: float, end_s: float) -> str:
        """Retorna o arquivo do trecho, baixando-o se preciso (bloqueia ate ficar pronto)."""
        check_cancelled(self.cancel_event)
        with self._lock:
            scheduled = (start_s, end_s) in self._futures
        if not scheduled and self._valid_file(self.path_for(start_s, end_s)):
            self._mark_reused(start_s, end_s)
            return str(self.path_for(start_s, end_s))
        future = self._future_for(start_s, end_s)
        while True:
            try:
                return future.result(timeout=0.5)
            except FutureTimeout:
                check_cancelled(self.cancel_event)

    def close(self, cancel_pending: bool = True) -> None:
        self._pool.shutdown(wait=False, cancel_futures=cancel_pending)

    def __enter__(self) -> "SectionFetcher":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def download_sections(
    url: str,
    sections,
    diretorio_saida: str,
    cookie_opts: dict | None = None,
    progress_callback=None,
    cancel_event: Event | None = None,
    max_parallel: int = DEFAULT_MAX_PARALLEL_SECTIONS,
    encoder: str = "",
) -> dict[tuple[float, float], str]:
    """Baixa so os trechos `(start_s, end_s)`; retorna `{(start, end): caminho}`."""
    unique = list(dict.fromkeys((float(s), float(e)) for s, e in sections))
    check_cancelled(cancel_event)
    if not unique:
        return {}
    fetcher = SectionFetcher(
        url,
        diretorio_saida,
        cookie_opts=cookie_opts,
        progress_callback=progress_callback,
        cancel_event=cancel_event,
        max_parallel=max_parallel,
        total=len(unique),
        encoder=encoder,
    )
    try:
        fetcher.prefetch(unique)
        results = {key: fetcher.get(*key) for key in unique}
    except BaseException:
        fetcher.close()
        raise
    fetcher.close(cancel_pending=False)
    return results


def download_section(
    url: str,
    start_s: float,
    end_s: float,
    diretorio_saida: str,
    **kwargs,
) -> str:
    """Conveniencia: baixa um unico trecho."""
    return download_sections(url, [(start_s, end_s)], diretorio_saida, **kwargs)[
        (float(start_s), float(end_s))
    ]


_BROWSERS = ("chrome", "firefox", "edge", "brave", "opera", "chromium")


def _safe_print(msg: str) -> None:
    try:
        print(msg)
    except UnicodeEncodeError:
        print(msg.encode("ascii", "replace").decode("ascii"))


def _is_auth_error(e: Exception) -> bool:
    msg = str(e).lower()
    return "sign in" in msg or "not a bot" in msg or "cookies" in msg or "login" in msg


def _cookie_strategies():
    """Sem cookies primeiro; depois cookies.txt; depois cookies dos navegadores.

    Pode-se forcar via env: YTDLP_COOKIES=<arquivo> ou YTDLP_BROWSER=<navegador>.
    """
    yield {}
    env_file = os.environ.get("YTDLP_COOKIES")
    for f in (env_file, COOKIES_FILE):
        if f and Path(f).is_file():
            yield {"cookiefile": str(f)}
    env_browser = os.environ.get("YTDLP_BROWSER")
    browsers = (env_browser,) if env_browser else _BROWSERS
    for b in browsers:
        yield {"cookiesfrombrowser": (b,)}


def _cleanup_partials(partial_files: set[str], diretorio_saida: str) -> None:
    """Remove arquivos temporarios/parciais deixados por download interrompido."""
    for fpath in list(partial_files):
        for candidate in (Path(fpath), Path(f"{fpath}.part"), Path(f"{fpath}.ytdl")):
            try:
                if candidate.exists():
                    candidate.unlink()
            except OSError:
                pass
    out_dir = Path(diretorio_saida)
    if out_dir.exists():
        for ext in ("*.part", "*.ytdl"):
            for leftover in out_dir.glob(ext):
                try:
                    leftover.unlink()
                except OSError:
                    pass
