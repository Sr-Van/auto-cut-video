"""Testes de chave de API e do OpenCode fora da thread da interface."""

from PySide6.QtCore import QObject, QRunnable, Signal


class _KeyTestSignals(QObject):
    done = Signal(object)


class _KeyTestJob(QRunnable):
    """Testa uma API key fora da thread da interface; emite (ok, provedor, modelos|erro)."""

    def __init__(self, raw_key: str):
        super().__init__()
        self.setAutoDelete(False)
        self.raw_key = raw_key
        self.signals = _KeyTestSignals()

    def check(self) -> tuple[str, tuple[str, ...]]:
        from core.providers import check_api_key

        return check_api_key(self.raw_key)

    def run(self):  # noqa: D401 - roda no pool
        try:
            name, models = self.check()
            result = (True, name, models)
        except Exception as exc:  # noqa: BLE001
            result = (False, "", str(exc))
        self.signals.done.emit(result)


class _OpenCodeTestJob(_KeyTestJob):
    """O mesmo para o OpenCode: faz um pedido minimo de verdade."""

    def __init__(self):
        super().__init__("")

    def check(self) -> tuple[str, tuple[str, ...]]:
        from core.providers import check_opencode

        return check_opencode()
