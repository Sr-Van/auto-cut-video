"""Barra de título nativa do Windows nas cores do tema.

Usa a DWM (Desktop Window Manager) para pintar a barra de título da janela com
a mesma cor do cabeçalho do app, texto claro e borda discreta. No Windows 11 a
cor é exata; no Windows 10 cai para o modo escuro do sistema. Em outros
sistemas não faz nada.
"""

import sys

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QWidget

# Atributos de DwmSetWindowAttribute.
_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19  # Windows 10 anterior ao 20H1
_DWMWA_BORDER_COLOR = 34  # Windows 11+
_DWMWA_CAPTION_COLOR = 35  # Windows 11+
_DWMWA_TEXT_COLOR = 36  # Windows 11+

_STYLED_PROPERTY = "_cani_titlebar_styled"


def _colorref(hex_color: str) -> int:
    """'#RRGGBB' -> COLORREF (0x00BBGGRR)."""
    value = hex_color.lstrip("#")
    r, g, b = int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)
    return (b << 16) | (g << 8) | r


def style_title_bar(widget: QWidget, caption: str, text: str, border: str) -> bool:
    """Pinta a barra de título de `widget`. Retorna False fora do Windows ou em falha."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes

        dwm = ctypes.windll.dwmapi
        hwnd = wintypes.HWND(int(widget.winId()))

        def set_attr(attribute: int, value: int) -> bool:
            data = ctypes.c_int(value)
            result = dwm.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(data), ctypes.sizeof(data)
            )
            return result == 0

        if not set_attr(_DWMWA_USE_IMMERSIVE_DARK_MODE, 1):
            set_attr(_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD, 1)
        # Só existem no Windows 11; no 10 falham em silêncio e fica o modo escuro.
        set_attr(_DWMWA_CAPTION_COLOR, _colorref(caption))
        set_attr(_DWMWA_TEXT_COLOR, _colorref(text))
        set_attr(_DWMWA_BORDER_COLOR, _colorref(border))
        return True
    except (AttributeError, OSError, ValueError):
        return False


class TitleBarStyler(QObject):
    """Filtro de eventos que aplica a barra temática a toda janela que aparece.

    Cobre a janela principal, diálogos e QMessageBox sem precisar mexer em cada um.
    """

    def __init__(self, caption: str, text: str, border: str, parent=None):
        super().__init__(parent)
        self._colors = (caption, text, border)

    def eventFilter(self, obj, event):
        if (
            event.type() == QEvent.Show
            and isinstance(obj, QWidget)
            and obj.isWindow()
            and not obj.property(_STYLED_PROPERTY)
        ):
            if style_title_bar(obj, *self._colors):
                obj.setProperty(_STYLED_PROPERTY, True)
        return False
