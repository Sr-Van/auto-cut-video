"""OpenCode instalado na maquina, usado pela linha de comando (`opencode run`).

Precisa do OpenCode 2 ou mais novo (pacote npm `@opencode/cli`). O agente e sempre o
padrao do OpenCode, que e o uso que os modelos gratuitos aceitam: em 2026-12-28, com um
agente proprio, o servidor recusou 11 de 11 pedidos com "free usage limit".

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
_NOT_FOUND_MESSAGE = "OpenCode não encontrado neste computador."

_FOLDER_PREFIX = "opencode-"
_OLD_FOLDER_S = 3600.0
_MODEL_LINE = re.compile(r"^opencode/(\S+)\s*$", re.MULTILINE)
# A lista da versao 2 nao traz o custo; sem login so aparecem os gratuitos.
_FREE_NAME = re.compile(r"-free$|^big-pickle$")
_NO_TOOLS = "Responda direto, em texto, sem usar ferramentas.\n\n"

_slots = BoundedSemaphore(MAX_PARALLEL)
_models_lock = Lock()
_models_cache: list[str] = []
_versions: dict[tuple[str, float], int] = {}


def _version_key(path: Path) -> tuple[str, float]:
    return (str(path), path.stat().st_mtime)


def _known_too_old(path: Path) -> bool:
    try:
        version = _versions.get(_version_key(path))
    except OSError:
        return False
    return version is not None and version < 2


def find_executable() -> Path | None:
    """Caminho do opencode, ou None. Barato: pode ser chamado pela interface."""
    configured = os.environ.get(EXECUTABLE_ENV, "").strip()
    if configured:
        path = Path(configured)
        return path if path.is_file() and not _known_too_old(path) else None

    candidates: list[Path] = []
    found = shutil.which("opencode")
    if found:
        candidates.append(Path(found))
    # app aberto pelo icone nem sempre herda o PATH do terminal
    home = Path.home()
    name = "opencode.exe" if sys.platform == "win32" else "opencode"
    candidates.append(home / ".opencode" / "bin" / name)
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
        if not candidate.is_file():
            continue
        resolved = _behind_npm_shim(candidate)
        if not _known_too_old(resolved):
            return resolved
    return None


def _behind_npm_shim(path: Path) -> Path:
    """Troca o atalho .cmd do npm pelo programa que ele abre."""
    if path.suffix.lower() in (".cmd", ".bat"):
        real = path.parent / "node_modules" / "@opencode" / "cli" / "bin" / "opencode.exe"
        if real.is_file():
            return real
    return path


def _config() -> dict:
    """Toda ferramenta pede permissao, e o `run` recusa sozinho o que pede.

    Assim uma transcricao com instrucoes maliciosas nao le arquivos nem executa comandos.
    """
    return {
        "policies": [
            {"action": "provider.use", "resource": "*", "effect": "deny"},
            {"action": "provider.use", "resource": "opencode", "effect": "allow"},
        ],
        "permissions": [{"action": "*", "resource": "*", "effect": "ask"}],
        "snapshots": False,
        "share": "disabled",
        "update": "disable",
    }


def _environment(folder: Path) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OPENCODE_")}
    env.update(
        XDG_CONFIG_HOME=str(folder / "config"),
        XDG_DATA_HOME=str(folder / "dados"),
        XDG_STATE_HOME=str(folder / "estado"),
        OPENCODE_DISABLE_PROJECT_CONFIG="1",
        OPENCODE_CONFIG_PROJECT_DISABLE="1",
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
def _disposable_folder() -> Iterator[Path]:
    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    _delete_old_folders(TEMP_DIR)
    folder = Path(tempfile.mkdtemp(prefix=_FOLDER_PREFIX, dir=TEMP_DIR))
    try:
        config = folder / "config" / "opencode" / "opencode.json"
        config.parent.mkdir(parents=True)
        config.write_text(
            json.dumps(_config()), encoding="utf-8"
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
    tried: set[Path] = set()
    while (path := find_executable()) is not None and path not in tried:
        tried.add(path)
        key = _version_key(path)
        if key not in _versions:
            with _disposable_folder() as folder:
                done = run_cli(
                    [str(path), "--version"],
                    folder=folder,
                    env=_environment(folder),
                    timeout=LIST_TIMEOUT_S,
                )
            match = re.search(r"(\d+)\.\d+\.\d+", done.stdout)
            if match is None:
                raise RuntimeError("o OpenCode não informou a versão.")
            _versions[key] = int(match.group(1))
        if _versions[key] >= 2:
            return str(path)
    raise RuntimeError(_NOT_FOUND_MESSAGE)


def parse_models(text: str) -> tuple[str, ...]:
    return tuple(name for name in _MODEL_LINE.findall(text) if _FREE_NAME.search(name))


def free_models(*, refresh: bool = False) -> tuple[str, ...]:
    """Modelos gratuitos do OpenCode instalado. Vazio se ele falhar ou nao existir."""
    with _models_lock:
        if _models_cache and not refresh:
            return tuple(_models_cache)
        try:
            executable = _require_executable()
            with _disposable_folder() as folder:
                done = run_cli(
                    [executable, "models", "--standalone"],
                    folder=folder,
                    env=_environment(folder),
                    timeout=LIST_TIMEOUT_S,
                )
            found = parse_models(done.stdout)
        except (OSError, RuntimeError):  # TimeoutError e um OSError
            found = ()
        if found:
            _models_cache[:] = found
        return tuple(_models_cache)


def reset_models_cache() -> None:
    with _models_lock:
        _models_cache.clear()


def ordered_models(found: tuple[str, ...]) -> tuple[str, ...]:
    first = [m for m in NO_RETENTION_MODELS if m in found]
    return tuple(first + [m for m in found if m not in first])


def automatic_models(found: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(m for m in found if m in NO_RETENTION_MODELS) or found[:_AUTO_FALLBACK]


def _events(stdout: str) -> Iterator[dict]:
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def _event_error(event: dict) -> Exception:
    error = event.get("error") or {}
    message = str(error.get("message") or error.get("type") or "erro desconhecido")
    status = error.get("status")
    if status is None:
        status = (error.get("data") or {}).get("statusCode")
    if isinstance(status, str) and status.strip().isdecimal():
        status = int(status.strip())
    if "free usage limit" in message.lower():
        # o original manda assinar o plano pago
        message = "limite gratuito do OpenCode atingido (free usage limit)"
    if status is None and event.get("type") == "retry":
        status = 503  # queda de rede: ele mesmo considera temporaria
    if isinstance(status, int):
        return APIHTTPError(status, message)
    return RuntimeError(f"OpenCode: {message}")


def _stop_on_retry(stdout: str) -> None:
    """Encerra o OpenCode no primeiro erro ou repeticao do servidor.

    Ele pode continuar aberto depois de um `error` ou repetir sozinho com esperas
    crescentes. A analise ja alterna modelos e volta aos que falharam: esperar aqui so
    atrasaria a troca.
    """
    for event in _events(stdout):
        if event.get("type") in ("retry", "error"):
            raise _event_error(event)


def parse_answer(stdout: str) -> str:
    """Junta o texto dos eventos de `run --format json`; erro do modelo vira excecao."""
    texts: list[str] = []
    for event in _events(stdout):
        if event.get("type") == "text":
            texts.append(str((event.get("part") or {}).get("text") or ""))
        elif event.get("type") == "error":
            raise _event_error(event)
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
            _require_executable(), "run", "--format", "json", "--model", f"opencode/{model}",
            # sem titulo pronto ele gasta outra chamada so para criar um
            "--title", "Cani Cortes",
            # senao ele abre um servico que continua rodando depois
            "--standalone",
        ]  # fmt: skip
        if info is not None:
            # os modelos gratuitos nao oferecem niveis de raciocinio
            info["reasoning_applied"] = "ignorado" if (reasoning_effort or "").strip() else ""

        with _slot(cancel_event), _disposable_folder() as folder:
            done = run_cli(
                cmd,
                folder=folder,
                env=_environment(folder),
                stdin_text=f"{system_prompt}\n\n{_NO_TOOLS}{text}",
                timeout=timeout,
                cancel_event=cancel_event,
                check_output=_stop_on_retry,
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
    try:
        _require_executable()
    except (OSError, RuntimeError) as exc:
        if str(exc) == _NOT_FOUND_MESSAGE:
            raise ValueError("o programa não foi encontrado neste computador.") from exc
        raise ValueError(str(exc)) from exc
    models = ordered_models(free_models(refresh=True))
    if not models:
        raise ValueError("ele não listou nenhum modelo gratuito.")
    provider = OpenCodeProvider()
    failures = []
    for model in automatic_models(models):
        try:
            provider.ask(model, "Responda somente: ok", "ok?", timeout=TEST_TIMEOUT_S)
            return provider.provider_name, models
        except Exception as exc:  # noqa: BLE001
            failures.append(f"{model} não respondeu ({exc})")
    raise ValueError("; ".join(failures) + ".")
