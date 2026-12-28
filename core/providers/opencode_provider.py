"""OpenCode instalado na maquina, usado pela linha de comando (`opencode run`).

So os modelos gratuitos do proprio OpenCode entram, e sem login: cada chamada roda com
configuracao e dados proprios numa pasta descartavel. Assim o app nunca gasta de uma
conta paga do usuario, nao herda as regras pessoais dele (AGENTS.md, plugins, MCP) e nao
deixa a transcricao no historico do OpenCode. O programa e local, mas o modelo nao: a
transcricao vai para os servidores do OpenCode.

`CANICORTES_OPENCODE_PATH` troca o executavel (os testes apontam para um falso).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock

import httpx

from core.config import TEMP_DIR, TEMPERATURA
from core.exceptions import check_cancelled
from core.local_cli import run_cli
from core.providers.base import APIHTTPError, BaseAIProvider, extract_json

EXECUTABLE_ENV = "CANICORTES_OPENCODE_PATH"
INSTALL_URL = "https://opencode.ai/download"

CALL_TIMEOUT_S = float(os.getenv("OPENCODE_TIMEOUT_S", "240"))
LIST_TIMEOUT_S = 30.0
TEST_TIMEOUT_S = 90.0
# Cada processo usa cerca de 500 MB de memoria.
MAX_PARALLEL = 2
# Sem retencao nem treino com os dados, segundo https://opencode.ai/docs/zen. O automatico
# fica neles; os outros gratuitos podem treinar com o texto e so entram se o usuario
# escolher um, ou se nenhum destes existir mais.
NO_RETENTION_MODELS = ("deepseek-v4.1-flash-free", "hy4-flash-free")

_AUTO_FALLBACK = 3

_AGENT = "cortes"
_FOLDER_PREFIX = "opencode-"
_OLD_FOLDER_S = 3600.0
_MODEL_LINE = re.compile(r"^opencode/(\S+)[ \t]*\r?\n(?=\{)", re.MULTILINE)
_STREAM_ERROR = re.compile(r'message="stream error".*?error\.error="([^"]*)"')
_LIMIT_MARKERS = re.compile(
    r"rate.?limit|too many requests|quota|usage limit|free usage|limit exceeded|\b429\b",
    re.IGNORECASE,
)
# Folga para ele encerrar sozinho depois de uma falha e informar o codigo HTTP.
_EXIT_GRACE_S = 2.0

_slots = BoundedSemaphore(MAX_PARALLEL)
_models_lock = Lock()
_models_cache: dict[str, tuple[str, ...]] = {}


def find_executable() -> Path | None:
    """Caminho do opencode, ou None. Barato: pode ser chamado pela interface."""
    configured = os.environ.get(EXECUTABLE_ENV, "").strip()
    if configured:
        path = Path(configured)
        return path if path.is_file() else None

    found = shutil.which("opencode")
    if found:
        return _behind_npm_shim(Path(found))
    # app aberto pelo icone nem sempre herda o PATH do terminal
    home = Path.home()
    name = "opencode.exe" if sys.platform == "win32" else "opencode"
    candidates = [home / ".opencode" / "bin" / name]
    if sys.platform == "win32":
        appdata = os.environ.get("APPDATA", "")
        if appdata:
            candidates.append(Path(appdata) / "npm" / "opencode.cmd")
    else:
        candidates += [
            home / ".local" / "bin" / name,
            Path("/opt/homebrew/bin") / name,
            Path("/usr/local/bin") / name,
        ]
    for candidate in candidates:
        if candidate.is_file():
            return _behind_npm_shim(candidate)
    return None


def _behind_npm_shim(path: Path) -> Path:
    """Troca o atalho .cmd do npm pelo programa que ele abre."""
    if path.suffix.lower() in (".cmd", ".bat"):
        real = path.parent / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        if real.is_file():
            return real
    return path


def _config(system_prompt: str) -> dict:
    """Sem ferramentas: o modelo so responde texto, nunca le ou altera arquivos."""
    deny = {"*": "deny"}
    return {
        "enabled_providers": ["opencode"],
        "permission": deny,
        "snapshot": False,
        "share": "disabled",
        "autoupdate": False,
        "agent": {
            _AGENT: {
                "mode": "primary",
                "prompt": system_prompt,
                "temperature": TEMPERATURA,
                "permission": deny,
            }
        },
    }


def _environment(folder: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OPENCODE_")}
    env.update(
        XDG_CONFIG_HOME=str(folder / "config"),
        XDG_DATA_HOME=str(folder / "dados"),
        XDG_STATE_HOME=str(folder / "estado"),
        OPENCODE_DISABLE_PROJECT_CONFIG="1",
        OPENCODE_DISABLE_CLAUDE_CODE="1",
        OPENCODE_DISABLE_AUTOUPDATE="1",
    )
    return env


def _delete_folder(folder: Path) -> None:
    # o Windows pode demorar um instante para soltar os arquivos do processo encerrado
    for _ in range(10):
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.1)


def _delete_old_folders(root: Path) -> None:
    """Restos de um app fechado no meio da analise; podem conter a transcricao."""
    limit = time.time() - _OLD_FOLDER_S
    for folder in root.glob(f"{_FOLDER_PREFIX}*"):
        try:
            if folder.is_dir() and folder.stat().st_mtime < limit:
                shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            continue


@contextmanager
def _disposable_folder(system_prompt: str = "") -> Iterator[Path]:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    _delete_old_folders(TEMP_DIR)
    folder = Path(tempfile.mkdtemp(prefix=_FOLDER_PREFIX, dir=TEMP_DIR))
    try:
        config = folder / "config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text(
            json.dumps(_config(system_prompt), ensure_ascii=False), encoding="utf-8"
        )
        yield folder
    finally:
        _delete_folder(folder)


@contextmanager
def _slot(cancel_event: Event | None) -> Iterator[None]:
    while not _slots.acquire(timeout=0.2):
        check_cancelled(cancel_event)
    try:
        yield
    finally:
        _slots.release()


def _require_executable() -> str:
    path = find_executable()
    if path is None:
        raise RuntimeError("OpenCode não encontrado neste computador.")
    return str(path)


def parse_models(text: str) -> dict[str, tuple[str, ...]]:
    """Le `opencode models opencode --verbose`: {modelo gratuito: niveis de raciocinio}."""
    decoder = json.JSONDecoder()
    models: dict[str, tuple[str, ...]] = {}
    pos = 0
    while match := _MODEL_LINE.search(text, pos):
        try:
            data, pos = decoder.raw_decode(text, match.end())
        except ValueError:
            pos = match.end()
            continue
        cost = data.get("cost") or {}
        # custo ausente nao e custo zero
        if cost.get("input") != 0 or cost.get("output") != 0:
            continue
        models[match.group(1)] = tuple(data.get("variants") or {})
    return models


def free_models(*, refresh: bool = False) -> dict[str, tuple[str, ...]]:
    """Modelos gratuitos do OpenCode instalado. Vazio se ele falhar ou nao existir."""
    with _models_lock:
        if _models_cache and not refresh:
            return dict(_models_cache)
        try:
            executable = _require_executable()
            with _disposable_folder() as folder:
                done = run_cli(
                    [executable, "models", "opencode", "--verbose", "--pure"],
                    folder=folder,
                    env=_environment(folder),
                    timeout=LIST_TIMEOUT_S,
                )
            found = parse_models(done.stdout)
        except (OSError, RuntimeError):  # TimeoutError e um OSError
            found = {}
        if found:
            _models_cache.clear()
            _models_cache.update(found)
        return dict(_models_cache)


def reset_models_cache() -> None:
    with _models_lock:
        _models_cache.clear()


def ordered_models(found: dict[str, tuple[str, ...]]) -> tuple[str, ...]:
    first = [m for m in NO_RETENTION_MODELS if m in found]
    return tuple(first + [m for m in found if m not in first])


def automatic_models(found: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(m for m in found if m in NO_RETENTION_MODELS) or found[:_AUTO_FALLBACK]


def _error_from(message: str) -> Exception:
    if "free usage limit" in message.lower():
        # O servidor da a mesma resposta para limite atingido e para uso fora do OpenCode:
        # em 2026-12-28 aceitou 8 de 16 pedidos do OpenCode puro e 0 de 10 com agente proprio.
        # O texto original traz um link de propaganda do plano pago.
        message = (
            "limite gratuito do OpenCode atingido, ou ele não aceita os modelos gratuitos "
            "em outros apps (free usage limit)"
        )
    return APIHTTPError(429 if _LIMIT_MARKERS.search(message) else 503, message)


class _RetryGuard:
    """Encerra o OpenCode na primeira falha do servidor.

    Ele repete sozinho, com esperas de segundos a horas (num limite de uso). A analise ja
    alterna modelos e volta aos que falharam: esperar aqui so atrasaria a troca.
    """

    def __init__(self) -> None:
        self.first_error_at: float | None = None

    def __call__(self, stderr: str) -> None:
        errors = _STREAM_ERROR.findall(stderr)
        if not errors:
            return
        now = time.monotonic()
        if self.first_error_at is None:
            self.first_error_at = now
        if _LIMIT_MARKERS.search(errors[0]) or now - self.first_error_at >= _EXIT_GRACE_S:
            raise _error_from(errors[0])


def parse_answer(stdout: str) -> str:
    """Junta o texto dos eventos de `run --format json`; erro do modelo vira excecao."""
    texts: list[str] = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "text":
            texts.append(str((event.get("part") or {}).get("text") or ""))
        elif event.get("type") == "error":
            error = event.get("error") or {}
            data = error.get("data") or {}
            message = str(data.get("message") or error.get("name") or "erro desconhecido")
            status = data.get("statusCode")
            if status == 429:
                raise _error_from(message)
            if isinstance(status, int):
                raise APIHTTPError(status, message)
            raise RuntimeError(f"OpenCode: {message}")
    return "".join(texts).strip()


class OpenCodeProvider(BaseAIProvider):
    provider_id = "opencode"
    provider_name = "OpenCode"
    default_models = NO_RETENTION_MODELS
    # Roda aqui, sem chave; recebe o cancelamento porque da para encerrar o processo.
    is_local_cli = True

    def fetch_models(
        self,
        api_key: str = "",
        base_url: str | None = None,
        client: httpx.Client | None = None,
    ) -> tuple[str, ...]:
        return ordered_models(free_models())

    def ask(
        self,
        model: str,
        system_prompt: str,
        text: str,
        *,
        reasoning_effort: str = "",
        info: dict | None = None,
        cancel_event: Event | None = None,
        timeout: float = CALL_TIMEOUT_S,
    ) -> str:
        """Uma pergunta avulsa; devolve o texto da resposta."""
        cmd = [
            _require_executable(), "run", "--format", "json", "--pure",
            "--print-logs", "--log-level", "ERROR",
            "--agent", _AGENT, "--model", f"opencode/{model}",
            # sem titulo pronto ele gasta outra chamada so para criar um
            "--title", "Cani Cortes",
        ]  # fmt: skip
        effort = (reasoning_effort or "").strip().lower()
        applied = ""
        if effort:
            variant = "none" if effort == "off" else effort
            applied = "ignorado"
            if variant in free_models().get(model, ()):
                cmd += ["--variant", variant]
                applied = effort
        if info is not None:
            info["reasoning_applied"] = applied

        with _slot(cancel_event), _disposable_folder(system_prompt) as folder:
            done = run_cli(
                cmd,
                folder=folder,
                env=_environment(folder),
                stdin_text=text,
                timeout=timeout,
                cancel_event=cancel_event,
                check_stderr=_RetryGuard(),
            )
        answer = parse_answer(done.stdout)
        if not answer:
            raise RuntimeError(f"OpenCode terminou sem resposta (código {done.returncode}).")
        return answer

    def analyze_transcript(
        self,
        api_key: str,
        model: str,
        system_prompt: str,
        transcript_block: str,
        *,
        base_url: str | None = None,
        schema: dict | None = None,
        fallback_instruction: str = "",
        temperature: float = TEMPERATURA,
        client: httpx.Client | None = None,
        reasoning_effort: str = "",
        info: dict | None = None,
        cancel_event: Event | None = None,
    ) -> dict:
        """O CLI nao aceita schema: o formato pedido vai junto das regras."""
        return extract_json(
            self.ask(
                model,
                system_prompt + fallback_instruction,
                transcript_block,
                reasoning_effort=reasoning_effort,
                info=info,
                cancel_event=cancel_event,
            )
        )


def check_opencode() -> tuple[str, tuple[str, ...]]:
    """Testa de ponta a ponta com um pedido minimo. ValueError com texto para o usuario."""
    if find_executable() is None:
        raise ValueError("o programa não foi encontrado neste computador.")
    models = ordered_models(free_models(refresh=True))
    if not models:
        raise ValueError("ele não listou nenhum modelo gratuito.")
    provider = OpenCodeProvider()
    try:
        provider.ask(models[0], "Responda somente: ok", "ok?", timeout=TEST_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001
        raise ValueError(f"{models[0]} não respondeu ({exc}).") from exc
    return provider.provider_name, models
