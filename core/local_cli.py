"""Execucao de CLIs de IA instalados na maquina (opencode e os que vierem depois).

Entrada e saida passam por arquivos, nao por pipes: um CLI que demora a ler a entrada
nao bloqueia a thread, e a saida pode ser lida enquanto o processo ainda roda.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from threading import Event

from core.exceptions import NO_WINDOW_FLAGS, PipelineCancelledError, check_cancelled

_POLL_S = 0.1


def kill_tree(proc: subprocess.Popen) -> None:
    """Encerra o processo e os filhos (no Windows, atalhos .cmd abrem outro processo)."""
    if proc.poll() is not None:
        return
    try:
        if sys.platform == "win32":
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                capture_output=True,
                creationflags=NO_WINDOW_FLAGS,
                timeout=10,
            )
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):
        pass
    if proc.poll() is None:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def run_cli(
    cmd: list[str],
    *,
    folder: Path,
    env: dict[str, str],
    stdin_text: str = "",
    timeout: float,
    cancel_event: Event | None = None,
    check_output: Callable[[str], None] | None = None,
) -> subprocess.CompletedProcess:
    """Roda `cmd` em `folder/trabalho` (vazia) e devolve a saida em texto.

    `check_output` recebe o stdout acumulado sempre que ele cresce e uma ultima vez ao
    estourar `timeout`; se levantar, o processo e encerrado e a excecao segue. Estourar
    `timeout` sem excecao de `check_output` levanta `TimeoutError`.
    """
    check_cancelled(cancel_event)
    work = folder / "trabalho"
    work.mkdir(parents=True, exist_ok=True)
    paths = {name: folder / f"{name}.txt" for name in ("entrada", "saida", "erros")}
    paths["entrada"].write_text(stdin_text, encoding="utf-8", newline="\n")

    with (
        paths["entrada"].open("rb") as fin,
        paths["saida"].open("wb") as fout,
        paths["erros"].open("wb") as ferr,
    ):
        proc = subprocess.Popen(
            cmd,
            cwd=work,
            env=env,
            stdin=fin,
            stdout=fout,
            stderr=ferr,
            creationflags=NO_WINDOW_FLAGS,
            start_new_session=sys.platform != "win32",
        )
        deadline = time.monotonic() + timeout
        seen = 0
        try:
            while proc.poll() is None:
                if cancel_event is not None and cancel_event.is_set():
                    raise PipelineCancelledError()
                if time.monotonic() >= deadline:
                    if check_output is not None:
                        check_output(_read(paths["saida"]))
                    raise TimeoutError(f"sem resposta em {timeout:.0f} s")
                if check_output is not None:
                    size = paths["saida"].stat().st_size
                    if size != seen:
                        seen = size
                        check_output(_read(paths["saida"]))
                time.sleep(_POLL_S)
        finally:
            kill_tree(proc)

    return subprocess.CompletedProcess(
        cmd, proc.returncode, _read(paths["saida"]), _read(paths["erros"])
    )
