"""Peças pequenas usadas pelas páginas de Ajustes."""

import re

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QColorDialog,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui import theme
from gui.widgets import label

RESOLUTIONS = [
    ("1080 × 1920 · Full HD (9:16)", 1080, 1920),
    ("720 × 1280 · HD (9:16)", 720, 1280),
    ("1440 × 2560 · 2K (9:16)", 1440, 2560),
]

# Campos de legenda definidos pelo formato e sem controle proprio nos Ajustes.
_PRESET_EXTRA_FIELDS = (
    "caption_bold",
    "caption_wrap_width",
    "caption_merge_words",
    "caption_active_text_color",
    "caption_shadow_color",
    "caption_pill_color",
    "caption_pill_opacity",
    "caption_stairs_overlap",
)


class ColorButton(QWidget):
    """Seletor de cor enxuto: amostra clicável + campo hexadecimal."""

    changed = Signal(str)

    def __init__(self, color: str = "#FFFFFF", parent=None):
        super().__init__(parent)
        self._color = (color or "#FFFFFF").upper()

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.swatch = QPushButton()
        self.swatch.setFixedSize(32, 32)
        self.swatch.setCursor(Qt.PointingHandCursor)
        self.swatch.clicked.connect(self._choose)

        self.hex_edit = QLineEdit(self._color)
        self.hex_edit.setObjectName("MonoInput")
        self.hex_edit.setMaxLength(7)
        self.hex_edit.textEdited.connect(self._on_hex_edited)

        layout.addWidget(self.swatch)
        layout.addWidget(self.hex_edit, 1)
        self._refresh()

    def _refresh(self):
        self.swatch.setStyleSheet(
            f"background-color: {self._color}; "
            f"border: 1px solid {theme.LINE_STRONG}; border-radius: 5px;"
        )
        if self.hex_edit.text().upper() != self._color:
            self.hex_edit.setText(self._color)

    def _choose(self):
        chosen = QColorDialog.getColor(
            QColor(self._color), self, "Escolher cor"
        )
        if chosen.isValid():
            self.set_color(chosen.name())
            self.changed.emit(self._color)

    def _on_hex_edited(self, text: str):
        value = text.strip().upper()
        if re.fullmatch(r"#[0-9A-F]{6}", value):
            self._color = value
            self.swatch.setStyleSheet(
                f"background-color: {self._color}; "
                f"border: 1px solid {theme.LINE_STRONG}; border-radius: 5px;"
            )
            self.changed.emit(self._color)

    def color(self) -> str:
        return self._color

    def set_color(self, value: str):
        self._color = (value or "#FFFFFF").upper()
        self._refresh()


def _field_box(title: str, control: QWidget, hint: str = "") -> QWidget:
    holder = QWidget()
    layout = QVBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(5)

    head = QHBoxLayout()
    head.setContentsMargins(0, 0, 0, 0)
    head.addWidget(label(title, "FieldLabel"))
    head.addStretch(1)
    hint_lbl = None
    if hint:
        hint_lbl = label(hint, "FieldHint")
        head.addWidget(hint_lbl)
    holder.hint_label = hint_lbl
    layout.addLayout(head)
    layout.addWidget(control)
    return holder
