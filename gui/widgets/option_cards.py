"""Cartões e grades para escolher legenda e formato."""

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMovie, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from gui import theme
from gui.widgets.common import ElidedLabel, label, readable_text_on

SAMPLES_DIR = theme.ASSETS_DIR / "captions"


class CaptionSample(QLabel):
    """Amostra do formato renderizada pelo proprio libass. Fica parada num quadro
    representativo e so anima quando `play` e chamado."""

    STILL_AT = 0.72  # fracao da animacao: quase toda a frase ja dita

    def __init__(self, preset_id: str, height: int, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignCenter)
        self.setFixedHeight(height)
        self.setObjectName("PresetStrip")
        self.setMinimumWidth(1)
        self.movie = QMovie(str(SAMPLES_DIR / f"{preset_id}.gif"))
        self.movie.setCacheMode(QMovie.CacheAll)
        self.movie.frameChanged.connect(self._show_frame)
        self.stop()

    @staticmethod
    def available(preset_id: str) -> bool:
        return (SAMPLES_DIR / f"{preset_id}.gif").is_file()

    def _show_frame(self, *_args):
        frame = self.movie.currentPixmap()
        if frame.isNull():
            return
        self.setPixmap(
            frame.scaled(
                max(1, self.width()), self.height(),
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
        )

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._show_frame()

    def play(self):
        if self.movie.state() != QMovie.Running:
            self.movie.start()

    def stop(self):
        self.movie.stop()
        self.movie.jumpToFrame(int(max(0, self.movie.frameCount() - 1) * self.STILL_AT))


class _SampleHoverMixin:
    """Anima a amostra do cartao enquanto o mouse ou o foco esta nele."""

    sample: CaptionSample | None = None

    def enterEvent(self, event):  # noqa: N802
        if self.sample is not None:
            self.sample.play()
        super().enterEvent(event)

    def leaveEvent(self, event):  # noqa: N802
        if self.sample is not None:
            self.sample.stop()
        super().leaveEvent(event)

    def focusInEvent(self, event):  # noqa: N802
        if self.sample is not None:
            self.sample.play()
        super().focusInEvent(event)

    def focusOutEvent(self, event):  # noqa: N802
        if self.sample is not None:
            self.sample.stop()
        super().focusOutEvent(event)


class PresetCard(_SampleHoverMixin, QFrame):
    """Card compacto clicável para representar um Preset Viral de legenda."""

    clicked = Signal(str)

    def __init__(self, preset, parent=None):
        super().__init__(parent)
        self.preset = preset
        self.preset_id = preset.id
        self._selected = False
        self.setObjectName("PresetCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"Preset de legenda {preset.name}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(5)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(6)
        title_lbl = label(preset.name, "FieldLabel")
        tag_lbl = label(preset.tag, "MiniPill")
        top.addWidget(title_lbl, 1)
        top.addWidget(tag_lbl, 0, Qt.AlignRight)
        layout.addLayout(top)

        if CaptionSample.available(preset.id):
            self.sample = CaptionSample(preset.id, 84, self)
            layout.addWidget(self.sample)
        else:
            layout.addWidget(self._text_sample(preset))

        desc = label(preset.description, "Faint", wrap=True)
        layout.addWidget(desc)
        self._apply_card_style()

    @staticmethod
    def _text_sample(preset) -> QLabel:
        sample = QLabel(preset.sample_text)
        sample.setAlignment(Qt.AlignCenter)
        sample.setFixedHeight(28)
        s_cfg = preset.settings
        fg = s_cfg.get("caption_text_color", "#FFFFFF")
        hl = s_cfg.get("caption_highlight_color", "#7C3AED")
        opacity = float(s_cfg.get("caption_highlight_opacity", 0.0))
        font_family = s_cfg.get("caption_font", "Arial")

        if s_cfg.get("caption_glow"):
            sample.setStyleSheet(
                f"background-color: {theme.BG}; color: #FFFFFF; "
                f"font-family: '{font_family}'; font-weight: 900; font-size: 12px; "
                "border: 1px solid rgba(255, 255, 255, 0.35); border-radius: 5px; padding: 2px 6px;"
            )
        elif opacity > 0.05:
            fg = readable_text_on(hl, fg)
            sample.setStyleSheet(
                f"background-color: {hl}; color: {fg}; "
                f"font-family: '{font_family}'; font-weight: 800; font-size: 12px; "
                "border-radius: 5px; padding: 2px 6px;"
            )
        else:
            hl = readable_text_on(theme.BG, hl)
            sample.setStyleSheet(
                f"background-color: {theme.BG}; color: {hl}; "
                f"font-family: '{font_family}'; font-weight: 800; font-size: 12px; "
                f"border: 1px solid {theme.LINE}; border-radius: 5px; padding: 2px 6px;"
            )
        return sample

    def set_selected(self, selected: bool):
        if self._selected != bool(selected):
            self._selected = bool(selected)
            self._apply_card_style()

    def is_selected(self) -> bool:
        return self._selected

    def _apply_card_style(self):
        if self._selected:
            self.setStyleSheet(
                "QFrame#PresetCard { "
                f"background-color: {theme.ACCENT_SOFT}; "
                f"border: 1px solid {theme.ACCENT}; "
                "border-radius: 6px; } "
                "QFrame#PresetCard:focus { "
                f"border: 2px solid {theme.ACCENT_TEXT}; }}"
            )
        else:
            self.setStyleSheet(
                "QFrame#PresetCard { "
                f"background-color: {theme.PANEL_2}; "
                f"border: 1px solid {theme.LINE}; "
                "border-radius: 6px; } "
                "QFrame#PresetCard:hover { "
                f"border: 1px solid {theme.LINE_STRONG}; }} "
                "QFrame#PresetCard:focus { "
                f"border: 1.5px solid {theme.ACCENT_TEXT}; }}"
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            self.clicked.emit(self.preset_id)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.preset_id)
            event.accept()
            return
        super().keyPressEvent(event)


class PresetGrid(QWidget):
    """Galeria em grade de PresetCards com seleção exclusiva."""

    preset_selected = Signal(str)

    def __init__(self, presets: dict, columns: int = 3, parent=None):
        super().__init__(parent)
        self.cards: dict[str, PresetCard] = {}
        self._selected_id: str | None = None

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setHorizontalSpacing(8)
        layout.setVerticalSpacing(8)

        for idx, (preset_id, preset) in enumerate(presets.items()):
            card = PresetCard(preset, self)
            card.clicked.connect(self._on_card_clicked)
            self.cards[preset_id] = card
            layout.addWidget(card, idx // columns, idx % columns)

    def _on_card_clicked(self, preset_id: str):
        self.select_preset(preset_id)
        self.preset_selected.emit(preset_id)

    def select_preset(self, preset_id: str | None):
        self._selected_id = preset_id
        for cid, card in self.cards.items():
            card.set_selected(cid == preset_id)

    def selected_preset(self) -> str | None:
        return self._selected_id


class LayoutSchematic(QWidget):
    """Miniatura esquematica dos slots de um formato."""

    COLORS = {
        "video": "#3A3A3A",
        "content": "#3A3A3A",
        "focus": "#4A4335",
        "cam": "#4A4335",
        "text": "#F5F5F4",
        "image": "#F5C400",
    }
    NAMES = {
        "video": "vídeo",
        "content": "conteúdo",
        "focus": "rosto",
        "cam": "webcam",
        "text": "texto",
        "image": "imagem",
    }

    def __init__(self, layout, parent=None, size: tuple[int, int] = (46, 82)):
        super().__init__(parent)
        self._layout = layout
        self._show_names = size[0] >= 40
        self.setFixedSize(*size)

    def paintEvent(self, _event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        path = QPainterPath()
        path.addRoundedRect(rect, 5, 5)
        painter.setClipPath(path)
        painter.fillRect(rect, QColor("#121212"))
        y = rect.top()
        total = sum(s.height for s in self._layout.slots) or 1.0
        font = QFont()
        font.setPixelSize(8)
        painter.setFont(font)
        for slot in self._layout.slots:
            h = rect.height() * slot.height / total
            area = QRectF(rect.left(), y, rect.width(), h).adjusted(2, 1, -2, -1)
            color = QColor(self.COLORS.get(slot.kind, "#3A3A3A"))
            if self._layout.legacy:
                painter.fillRect(rect, QColor("#262626"))
                area = QRectF(rect.left() + 2, rect.center().y() - 12, rect.width() - 4, 24)
            painter.fillRect(area, color)
            if self._show_names:
                painter.setPen(QColor("#121212") if slot.kind in ("text", "image") else QColor("#D6D3D1"))
                painter.drawText(area, Qt.AlignCenter, self.NAMES.get(slot.kind, slot.kind))
            y += h
        painter.setClipping(False)
        painter.setPen(QPen(QColor(theme.LINE_STRONG), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(path)


class LayoutCard(QFrame):
    """Card selecionavel de formato de short."""

    clicked = Signal(str)

    def __init__(self, layout, parent=None):
        super().__init__(parent)
        self.layout_id = layout.id
        self._selected = False
        self.setObjectName("PresetCard")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(f"Formato {layout.name}")

        row = QHBoxLayout(self)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)
        row.addWidget(LayoutSchematic(layout), 0, Qt.AlignTop)

        col = QVBoxLayout()
        col.setSpacing(4)
        head = QHBoxLayout()
        head.setSpacing(6)
        head.addWidget(label(layout.name, "FieldLabel"), 1)
        head.addWidget(label(layout.tag, "MiniPill"), 0, Qt.AlignRight)
        col.addLayout(head)
        col.addWidget(label(layout.description, "Faint", wrap=True))
        if layout.requires:
            col.addWidget(label("Precisa de imagem auxiliar", "FieldHint"))
        col.addStretch(1)
        row.addLayout(col, 1)
        self._apply_style()

    def set_selected(self, selected: bool):
        if self._selected != bool(selected):
            self._selected = bool(selected)
            self._apply_style()

    def _apply_style(self):
        border = (
            f"1.5px solid {theme.ACCENT}" if self._selected else f"1px solid {theme.LINE}"
        )
        bg = theme.ACCENT_SOFT if self._selected else theme.PANEL_2
        self.setStyleSheet(
            f"QFrame#PresetCard {{ background-color: {bg}; border: {border}; border-radius: 6px; }} "
            f"QFrame#PresetCard:hover {{ border: 1px solid {theme.LINE_STRONG}; }} "
            f"QFrame#PresetCard:focus {{ border: 2px solid {theme.ACCENT_TEXT}; }}"
        )

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.setFocus(Qt.MouseFocusReason)
            self.clicked.emit(self.layout_id)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.layout_id)
            event.accept()
            return
        super().keyPressEvent(event)


class LayoutGrid(QWidget):
    """Galeria de formatos com selecao exclusiva."""

    layout_selected = Signal(str)

    def __init__(self, layouts: dict, columns: int = 2, parent=None):
        super().__init__(parent)
        self.cards: dict[str, LayoutCard] = {}
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        for idx, (lid, lay) in enumerate(layouts.items()):
            card = LayoutCard(lay, self)
            card.clicked.connect(self._on_clicked)
            self.cards[lid] = card
            grid.addWidget(card, idx // columns, idx % columns)

    def _on_clicked(self, layout_id: str):
        self.select_layout(layout_id)
        self.layout_selected.emit(layout_id)

    def select_layout(self, layout_id: str):
        for lid, card in self.cards.items():
            card.set_selected(lid == layout_id)


class _SelectableCard(QFrame):
    """Base de cartao selecionavel por clique, Enter ou Espaco."""

    clicked = Signal(str)

    def __init__(self, key: str, accessible: str, parent=None):
        super().__init__(parent)
        self.key = key
        self._selected = False
        self.setObjectName("OptionCard")
        self.setProperty("selected", "false")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAccessibleName(accessible)

    def set_selected(self, selected: bool):
        self._selected = bool(selected)
        self.setProperty("selected", "true" if self._selected else "false")
        for widget in [self, *self.findChildren(QWidget)]:
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def is_selected(self) -> bool:
        return self._selected

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton and self.isEnabled():
            self.setFocus(Qt.MouseFocusReason)
            self.clicked.emit(self.key)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.key)
            event.accept()
            return
        super().keyPressEvent(event)


class FormatOption(_SelectableCard):
    """Cartao compacto de formato: esquema 9:16 + nome + etiqueta."""

    def __init__(self, layout, parent=None):
        super().__init__(layout.id, f"Formato {layout.name}", parent)
        self.setToolTip(layout.description)
        self.setFixedHeight(56)
        row = QHBoxLayout(self)
        row.setContentsMargins(8, 6, 10, 6)
        row.setSpacing(10)
        row.addWidget(LayoutSchematic(layout, size=(24, 42)), 0, Qt.AlignVCenter)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.name_lbl = ElidedLabel(layout.name, "OptionName")
        col.addWidget(self.name_lbl)
        tag = layout.tag + (" · precisa de imagem" if layout.requires else "")
        col.addWidget(label(tag, "OptionTag"))
        row.addLayout(col, 1)


class CompactPresetCard(_SampleHoverMixin, _SelectableCard):
    """Cartao compacto de estilo de legenda: nome + amostra."""

    HEIGHT = 96

    def __init__(self, preset, parent=None):
        super().__init__(preset.id, f"Estilo de legenda {preset.name}", parent)
        self.setToolTip(preset.description)
        self.setFixedHeight(self.HEIGHT)
        col = QVBoxLayout(self)
        col.setContentsMargins(8, 7, 8, 8)
        col.setSpacing(6)
        col.addWidget(ElidedLabel(preset.name, "OptionName"))
        if CaptionSample.available(preset.id):
            self.sample = CaptionSample(preset.id, 54, self)
            col.addWidget(self.sample)
            return
        strip = QLabel(preset.sample_text)
        strip.setAlignment(Qt.AlignCenter)
        strip.setFixedHeight(34)
        s_cfg = preset.settings
        fg = s_cfg.get("caption_text_color", "#FFFFFF")
        hl = s_cfg.get("caption_highlight_color", "#7C3AED")
        opacity = float(s_cfg.get("caption_highlight_opacity", 0.0))
        family = s_cfg.get("caption_font", "Arial")
        if s_cfg.get("caption_glow"):
            word = (
                f"color:#FFFFFF; font-family:'{family}'; font-weight:900; font-size:12px; "
                "border:1px solid rgba(255,255,255,0.35); border-radius:4px; padding:2px 6px;"
            )
        elif opacity > 0.05:
            word = (
                f"background-color:{hl}; color:{readable_text_on(hl, fg)}; font-family:'{family}'; "
                "font-weight:800; font-size:12px; border-radius:4px; padding:2px 6px;"
            )
        else:
            word = (
                f"color:{readable_text_on('#0B0B0B', hl)}; font-family:'{family}'; "
                "font-weight:800; font-size:13px;"
            )
        strip.setText(
            f"<span style=\"{word}\">&nbsp;{preset.sample_text}&nbsp;</span>"
        )
        strip.setTextFormat(Qt.RichText)
        strip.setObjectName("PresetStrip")
        col.addWidget(strip)
