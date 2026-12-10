"""Excecoes e utilitarios de cancelamento cooperativo do pipeline."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path
from threading import Event

NO_WINDOW_FLAGS: int = (
    getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
)


def run_cmd(
    cmd: list[str],
    *,
    cwd: str | None = None,
    timeout: float | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess:
    """Executa um subprocesso oculto no Windows com captura UTF-8 segura.

    `text=False` devolve stdout/stderr em bytes (ex.: quadros crus do ffmpeg).
    """
    return subprocess.run(
        cmd,
        cwd=cwd,
        capture_output=True,
        timeout=timeout,
        creationflags=NO_WINDOW_FLAGS,
        **_text_kwargs(text),
    )


def _text_kwargs(text: bool) -> dict:
    if not text:
        return {}
    return {"text": True, "encoding": "utf-8", "errors": "replace"}


class PipelineCancelledError(RuntimeError):
    """Lancada quando o usuario solicita o cancelamento do processamento."""

    def __init__(self, message: str = "Processamento cancelado pelo usuário."):
        super().__init__(message)


def check_cancelled(cancel_event: Event | None) -> None:
    """Verifica se o evento de cancelamento foi acionado."""
    if cancel_event is not None and cancel_event.is_set():
        raise PipelineCancelledError()


def sleep_with_cancel(seconds: float, cancel_event: Event | None = None) -> None:
    """Aguarda `seconds` interrompendo imediatamente caso `cancel_event` seja acionado."""
    if seconds <= 0:
        check_cancelled(cancel_event)
        return
    if cancel_event is None:
        import time

        time.sleep(seconds)
        return
    if cancel_event.wait(timeout=seconds):
        raise PipelineCancelledError()


def run_interruptible_cmd(
    cmd: list[str],
    *,
    cancel_event: Event | None = None,
    cwd: str | None = None,
    cleanup_path: str | Path | None = None,
    timeout: float | None = None,
    text: bool = True,
) -> subprocess.CompletedProcess:
    """Executa um subprocesso permitindo interrupcao imediata via `cancel_event`.

    `timeout` encerra o processo e lanca `subprocess.TimeoutExpired`, como em
    `subprocess.run`; `text=False` devolve a saida em bytes.
    """
    check_cancelled(cancel_event)

    if cancel_event is None:
        return run_cmd(cmd, cwd=cwd, timeout=timeout, text=text)

    proc = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=NO_WINDOW_FLAGS,
        **_text_kwargs(text),
    )
    deadline = None if timeout is None else time.monotonic() + timeout
    try:
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.2)
                return subprocess.CompletedProcess(
                    args=cmd,
                    returncode=proc.returncode,
                    stdout=stdout,
                    stderr=stderr,
                )
            except subprocess.TimeoutExpired:
                if deadline is not None and time.monotonic() >= deadline:
                    raise subprocess.TimeoutExpired(cmd, timeout) from None
                if cancel_event.is_set():
                    proc.terminate()
                    try:
                        proc.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
                    if cleanup_path:
                        try:
                            if os.path.exists(cleanup_path):
                                os.remove(cleanup_path)
                        except OSError:
                            pass
                    raise PipelineCancelledError()
    except Exception:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=2.0)
        raise
    finally:
        for stream in (proc.stdout, proc.stderr):
            if stream is not None and not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass

