"""Rótulos, painéis e utilidades de cor usados em toda a interface."""

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QVBoxLayout, QWidget


def label(text: str, name: str | None = None, wrap: bool = False) -> QLabel:
    widget = QLabel(text)
    if name:
        widget.setObjectName(name)
    widget.setWordWrap(wrap)
    return widget


def _luminance(hex_color: str) -> float:
    c = QColor(hex_color)
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(c.red()) + 0.7152 * ch(c.green()) + 0.0722 * ch(c.blue())


def contrast_ratio(fg: str, bg: str) -> float:
    a, b = sorted((_luminance(fg), _luminance(bg)), reverse=True)
    return (a + 0.05) / (b + 0.05)


def readable_text_on(bg: str, preferred: str) -> str:
    """Mantem a cor preferida se passar AA (4.5:1); senao usa escuro ou branco."""
    if contrast_ratio(preferred, bg) >= 4.5:
        return preferred
    dark, light = "#0A0D12", "#FFFFFF"
    return dark if contrast_ratio(dark, bg) >= contrast_ratio(light, bg) else light


class ElidedLabel(QLabel):
    """QLabel de linha unica que corta com reticencias em vez de alargar o layout."""

    def __init__(self, text: str = "", name: str | None = None, parent=None):
        super().__init__(parent)
        self._full_text = text
        if name:
            self.setObjectName(name)
        self.setMinimumWidth(40)
        from PySide6.QtWidgets import QSizePolicy

        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.setToolTip(text)
        self._refresh()

    def setText(self, text: str):  # noqa: N802
        self._full_text = text
        self.setToolTip(text)
        self._refresh()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._refresh()

    def _refresh(self):
        elided = self.fontMetrics().elidedText(
            self._full_text, Qt.ElideRight, max(0, self.width())
        )
        super().setText(elided)


def flash_button(button, text: str, ms: int = 1400) -> None:
    """Confirma uma acao trocando o texto do botao por alguns instantes."""
    original = button.property("_flash_original") or button.text()
    button.setProperty("_flash_original", original)
    button.setText(text)

    def restore():
        try:
            button.setText(original)
            button.setProperty("_flash_original", None)
        except RuntimeError:  # widget ja destruido
            pass

    QTimer.singleShot(ms, restore)


def separator() -> QFrame:
    line = QFrame()
    line.setObjectName("Separator")
    line.setFrameShape(QFrame.NoFrame)
    return line


class Panel(QFrame):
    """Painel utilitário com cabeçalho limpo e slot opcional para controles."""

    def __init__(
        self,
        kicker: str,
        title: str,
        compact: bool = False,
        source_accent: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self.setObjectName("SourcePanel" if source_accent else "Panel")

        self.body = QVBoxLayout(self)
        pad = 14 if compact else 16
        self.body.setContentsMargins(pad, pad, pad, pad)
        self.body.setSpacing(10 if compact else 12)

        self.head = QHBoxLayout()
        self.head.setContentsMargins(0, 0, 0, 0)
        self.head.setSpacing(10)

        title_lbl = label(
            title, "PanelTitleCompact" if compact else "PanelTitle"
        )
        self.head.addWidget(title_lbl)

        # O subtitulo (kicker) vira tooltip: o conteudo do painel ja se explica.
        if kicker:
            title_lbl.setToolTip(kicker)

        self.head.addStretch(1)
        self.body.addLayout(self.head)

    def add_head_widget(self, widget: QWidget):
        self.head.addWidget(widget, 0, Qt.AlignVCenter)
