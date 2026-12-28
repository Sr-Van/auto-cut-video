"""Teste de chave de API fora da thread da interface."""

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

    def run(self):  # noqa: D401 - roda no pool
        from core.providers import check_api_key

        try:
            name, models = check_api_key(self.raw_key)
            result = (True, name, models)
        except Exception as exc:  # noqa: BLE001
            result = (False, "", str(exc))
        self.signals.done.emit(result)
