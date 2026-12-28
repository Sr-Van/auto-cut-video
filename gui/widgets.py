"""Componentes visuais reutilizáveis e prévia vertical 9:16 do Cani Cortes."""

from pathlib import Path

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QMovie,
    QPainter,
    QPainterPath,
    QPen,
    QStandardItem,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractItemView,
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from core.options import ProcessingOptions
from gui import theme


_FONT_FILE_FAMILIES: dict[str, str] = {}


def _font_family_for_file(path: str | None) -> str:
    """Familia Qt do arquivo de fonte (registra uma vez), para a previa usar a
    mesma fonte que o FFmpeg desenha."""
    if not path:
        return ""
    if path not in _FONT_FILE_FAMILIES:
        family = ""
        try:
            fid = QFontDatabase.addApplicationFont(path)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            family = fams[0] if fams else ""
        except Exception:
            family = ""
        _FONT_FILE_FAMILIES[path] = family
    return _FONT_FILE_FAMILIES[path]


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


class Switch(QAbstractButton):
    """Interruptor booleano enxuto e direto."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setText(text)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._animate)

    def sizeHint(self):
        width = 34 + 8 + self.fontMetrics().horizontalAdvance(self.text()) + 6
        return QSize(width, 22)

    def _animate(self, checked):
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def setChecked(self, checked):  # noqa: N802
        super().setChecked(checked)
        self._anim.stop()
        self._offset = 1.0 if checked else 0.0
        self.update()

    def get_offset(self):
        return self._offset

    def set_offset(self, value):
        self._offset = value
        self.update()

    offset = Property(float, get_offset, set_offset)

    def paintEvent(self, _event):  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        enabled = self.isEnabled()

        track = QRectF(0, (self.height() - 18) / 2, 32, 18)
        off = QColor(theme.LINE_STRONG)
        on = QColor(theme.ACCENT)
        color = QColor(
            int(off.red() + (on.red() - off.red()) * self._offset),
            int(off.green() + (on.green() - off.green()) * self._offset),
            int(off.blue() + (on.blue() - off.blue()) * self._offset),
        )
        if not enabled:
            color.setAlphaF(0.45)
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(track, 9, 9)
        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor(theme.ACCENT_TEXT), 1.5))
            painter.drawRoundedRect(track.adjusted(-2, -2, 2, 2), 11, 11)
            painter.setPen(Qt.NoPen)

        knob_x = track.left() + 3 + (32 - 18) * self._offset
        knob = QRectF(knob_x, track.top() + 3, 12, 12)
        painter.setBrush(
            QColor(theme.ON_ACCENT) if self._offset > 0.5 else QColor(theme.MUTED)
        )
        painter.drawEllipse(knob)

        painter.setPen(QColor(theme.TEXT if enabled else theme.FAINT))
        text_rect = self.rect().adjusted(40, 0, 0, 0)
        painter.drawText(
            text_rect, Qt.AlignVCenter | Qt.AlignLeft, self.text()
        )


class Segmented(QFrame):
    """Controle segmentado compacto."""

    changed = Signal(int)

    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for index, text in enumerate(labels):
            button = QPushButton(text)
            button.setObjectName("Segment")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.group.addButton(button, index)
            layout.addWidget(button)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(self._on_toggled)

    def _on_toggled(self, index, checked):
        if checked:
            self.changed.emit(index)

    def current(self) -> int:
        return self.group.checkedId()

    def set_current(self, index: int):
        btn = self.group.button(index)
        if btn:
            btn.setChecked(True)

    def clear_selection(self):
        """Desmarca todos os segmentos (valor atual fora das opcoes)."""
        self.group.setExclusive(False)
        for btn in self.group.buttons():
            btn.setChecked(False)
        self.group.setExclusive(True)

    def set_label(self, index: int, text: str):
        btn = self.group.button(index)
        if btn:
            btn.setText(text)


class SideNav(QFrame):
    """Navegacao vertical de secoes (estilo Configuracoes do Windows)."""

    changed = Signal(int)

    def __init__(self, items, parent=None):
        """items: lista de (titulo, subtitulo|None); None separa grupos."""
        super().__init__(parent)
        self.setObjectName("SideNav")
        self.setFixedWidth(210)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 16)
        layout.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        index = 0
        for item in items:
            if item is None:
                layout.addSpacing(6)
                layout.addWidget(separator())
                layout.addSpacing(6)
                continue
            title, sub = item
            button = QPushButton(title if not sub else f"{title}\n{sub}")
            button.setObjectName("SideNavItem")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.group.addButton(button, index)
            layout.addWidget(button)
            index += 1
        layout.addStretch(1)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(self._on_toggled)

    def _on_toggled(self, index, checked):
        if checked:
            self.changed.emit(index)

    def current(self) -> int:
        return self.group.checkedId()

    def set_current(self, index: int):
        btn = self.group.button(index)
        if btn:
            btn.setChecked(True)


class StepRow(QFrame):
    """Linha de etapa do processamento (stepper vertical)."""

    def __init__(self, number: int, title: str, hint: str, parent=None):
        super().__init__(parent)
        self.setObjectName("StepRow")
        self._number = number
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 8, 14, 8)
        row.setSpacing(12)
        self.badge = label(str(number), "StepBadge")
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setFixedSize(26, 26)
        row.addWidget(self.badge)
        col = QVBoxLayout()
        col.setSpacing(1)
        self.title_lbl = label(title, "StepRowTitle")
        self.hint_lbl = label(hint, "StepRowHint")
        col.addWidget(self.title_lbl)
        col.addWidget(self.hint_lbl)
        row.addLayout(col, 1)
        self.status_lbl = label("aguardando", "StepRowStatus")
        row.addWidget(self.status_lbl)
        self.set_state("idle")

    def set_state(self, state: str, status: str | None = None):
        self.setProperty("state", state)
        self.badge.setText(
            "✓" if state == "done" else ("!" if state == "error" else str(self._number))
        )
        default = {
            "idle": "aguardando",
            "active": "em andamento",
            "done": "concluído",
            "error": "falhou",
        }.get(state, "")
        self.status_lbl.setText(status if status is not None else default)
        for widget in [self, *self.findChildren(QWidget)]:
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def set_hint(self, text: str):
        self.hint_lbl.setText(text)


class Toast(QFrame):
    """Aviso flutuante no rodape da janela, com acao opcional."""

    def __init__(self, host: QWidget):
        super().__init__(host)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WA_StyledBackground, True)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 10, 10)
        row.setSpacing(12)
        self.icon = label("↗", "ToastIcon")
        row.addWidget(self.icon, 0, Qt.AlignTop)
        col = QVBoxLayout()
        col.setSpacing(2)
        self.title = label("", "ToastTitle", wrap=True)
        self.body = label("", "ToastBody", wrap=True)
        col.addWidget(self.title)
        col.addWidget(self.body)
        row.addLayout(col, 1)
        self.action = QPushButton("")
        self.action.setObjectName("Ghost")
        self.action.setCursor(Qt.PointingHandCursor)
        self.action.setVisible(False)
        row.addWidget(self.action, 0, Qt.AlignVCenter)
        close = QPushButton("✕")
        close.setObjectName("IconBtn")
        close.setCursor(Qt.PointingHandCursor)
        close.setToolTip("Fechar aviso")
        close.clicked.connect(self.hide)
        row.addWidget(close, 0, Qt.AlignTop)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.hide)
        self._action_cb = None
        self.action.clicked.connect(self._run_action)
        self.hide()

    def _run_action(self):
        cb = self._action_cb
        self.hide()
        if cb:
            cb()

    def show_message(
        self,
        title: str,
        body: str = "",
        icon: str = "↗",
        action_text: str = "",
        action=None,
        ms: int = 9000,
    ):
        self.icon.setText(icon)
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))
        self._action_cb = action
        self.action.setText(action_text)
        self.action.setVisible(bool(action_text and action))
        self._reposition()
        self.show()
        self.raise_()
        self._timer.start(ms)

    def _reposition(self):
        host = self.parentWidget()
        if host is None:
            return
        width = min(760, max(320, host.width() - 40))
        self.setFixedWidth(width)
        lay = self.layout()
        lay.activate()
        height = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        self.setFixedHeight(max(height, 44))
        x = (host.width() - width) // 2
        y = host.height() - self.height() - 18
        self.move(max(0, x), max(0, y))


class FlowGrid(QWidget):
    """Grade que ajusta o numero de colunas a largura disponivel."""

    def __init__(self, min_col_width: int = 260, parent=None):
        super().__init__(parent)
        self.setObjectName("Root")
        self._min_col = min_col_width
        self._items: list[QWidget] = []
        self._cols = 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(12)

    def clear(self):
        for w in self._items:
            self.grid.removeWidget(w)
            w.deleteLater()
        self._items = []
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._cols = 0

    def add(self, widget: QWidget):
        self._items.append(widget)
        self._relayout(force=True)

    def widgets(self) -> list[QWidget]:
        return list(self._items)

    def _columns_for(self, width: int) -> int:
        return max(1, min(4, (width + 12) // (self._min_col + 12)))

    def _relayout(self, force: bool = False):
        cols = self._columns_for(max(1, self.width()))
        if not force and cols == self._cols:
            return
        self._cols = cols
        for w in self._items:
            self.grid.removeWidget(w)
        for c in range(6):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)
        for idx, w in enumerate(self._items):
            self.grid.addWidget(w, idx // cols, idx % cols)
        rows = (len(self._items) + cols - 1) // cols
        self.grid.setRowStretch(rows, 1)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        self._relayout()


class UnderlineTabs(QFrame):
    """Abas horizontais sublinhadas com indicador sólido."""

    changed = Signal(int)

    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self.setObjectName("UnderlineBar")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 0, 20, 0)
        layout.setSpacing(4)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for index, text in enumerate(labels):
            button = QPushButton(text.replace("&", "&&"))
            button.setObjectName("UnderlineTab")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            self.group.addButton(button, index)
            layout.addWidget(button)
        layout.addStretch(1)
        self.group.button(0).setChecked(True)
        self.group.idToggled.connect(self._on_toggled)

    def _on_toggled(self, index, checked):
        if checked:
            self.changed.emit(index)

    def set_current(self, index: int):
        btn = self.group.button(index)
        if btn:
            btn.setChecked(True)


class PipeStep(QFrame):
    """Indicador compacto de etapa do pipeline."""

    def __init__(self, title: str, hint: str, parent=None):
        super().__init__(parent)
        self.setObjectName("Step")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(7)

        dot = QFrame()
        dot.setObjectName("StepDot")
        dot.setFixedSize(6, 6)
        layout.addWidget(dot, 0, Qt.AlignTop | Qt.AlignHCenter)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        col.addWidget(label(title, "StepTitle"))
        col.addWidget(label(hint, "StepHint"))
        layout.addLayout(col, 1)
        self.set_state("idle")

    def set_state(self, state: str):
        self.setProperty("state", state)
        for widget in [self, *self.findChildren(QWidget)]:
            widget.style().unpolish(widget)
            widget.style().polish(widget)


SAMPLE_WORDS = [
    "o",
    "erro",
    "que",
    "ninguém",
    "conta",
    "sobre",
    "precificar",
    "de",
    "verdade",
]


class PhonePreviewWidget(QWidget):
    """Prévia técnica 9:16 neutra, destacando enquadramento, zoom e legenda real."""

    def __init__(
        self, phone_width: int = 160, in_settings: bool = False, parent=None
    ):
        super().__init__(parent)
        self._phone_width = phone_width
        self._in_settings = in_settings
        self._options = ProcessingOptions()
        self._frame: QImage | None = None
        self._frame_cache: dict = {}
        self.setFixedSize(phone_width + 20, int(phone_width * 16 / 9) + 20)

    def set_options(self, options: ProcessingOptions):
        self._options = options
        self.update()

    def set_frame(self, image: QImage | None):
        """Usa um frame real do video no lugar da silhueta generica."""
        self._frame = image if image is not None and not image.isNull() else None
        self._frame_cache.clear()
        self.update()

    def has_frame(self) -> bool:
        return self._frame is not None

    def _paint_frame(self, painter: QPainter, rect: QRectF, opts) -> None:
        """Replica o render: fundo 'cover' desfocado + video 'contain' * zoom."""
        frame = self._frame
        pw, ph = rect.width(), rect.height()
        dpr = self.devicePixelRatioF()
        key = (round(pw), round(ph), round(float(opts.zoom), 3),
               round(float(opts.blur_sigma), 1), round(float(opts.bg_brightness), 2), dpr)
        cached = self._frame_cache.get(key)
        if cached is None:
            tw, th = max(1, int(pw * dpr)), max(1, int(ph * dpr))
            canvas = QImage(tw, th, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(QColor("#000000"))
            p = QPainter(canvas)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            # Fundo: reduz muito e amplia de volta = desfoque barato.
            sigma = max(4.0, float(opts.blur_sigma))
            small_w = max(4, int(tw / (sigma * 0.9)))
            bg = frame.scaled(
                small_w, max(4, int(small_w * th / tw)),
                Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation,
            ).scaled(tw, th, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage(
                (tw - bg.width()) // 2, (th - bg.height()) // 2, bg
            )
            bright = float(opts.bg_brightness)
            if bright < 0:
                p.fillRect(0, 0, tw, th, QColor(0, 0, 0, int(min(1.0, -bright * 2.2) * 255)))
            elif bright > 0:
                p.fillRect(0, 0, tw, th, QColor(255, 255, 255, int(min(1.0, bright * 1.6) * 255)))
            # Video principal: cabe na largura e aplica o zoom, centralizado.
            fw = tw * max(0.2, float(opts.zoom))
            fh = fw * frame.height() / max(1, frame.width())
            if fh > th * max(1.0, float(opts.zoom)):
                fh = th * max(1.0, float(opts.zoom))
                fw = fh * frame.width() / max(1, frame.height())
            fg = frame.scaled(int(fw), int(fh), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            p.drawImage(int((tw - fg.width()) / 2), int((th - fg.height()) / 2), fg)
            p.end()
            cached = canvas
            self._frame_cache = {key: cached}
        painter.drawImage(rect, cached)

    def paintEvent(self, _event):  # noqa: N802
        opts = self._options
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        # Container externo sóbrio
        stage_rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        stage_path = QPainterPath()
        stage_path.addRoundedRect(stage_rect, 8, 8)
        painter.fillPath(stage_path, QColor(theme.BG))
        painter.setPen(QPen(QColor(theme.LINE), 1))
        painter.drawPath(stage_path)

        # Proporção da tela
        ratio = (opts.width / opts.height) if opts.height else (9 / 16)
        max_w = self.width() - 20
        max_h = self.height() - 20
        pw = min(max_w, max_h * ratio)
        ph = pw / ratio
        px = (self.width() - pw) / 2
        py = (self.height() - ph) / 2
        phone_rect = QRectF(px, py, pw, ph)
        radius = 12.0 if self._in_settings else 14.0

        phone_path = QPainterPath()
        phone_path.addRoundedRect(phone_rect, radius, radius)

        painter.save()
        painter.setClipPath(phone_path)

        # Fundo neutro ajustado por bg_brightness (sem orbes coloridos)
        bright = max(0.35, min(1.65, 1.0 + float(opts.bg_brightness)))

        def _adj(c: QColor) -> QColor:
            return QColor(
                min(255, int(c.red() * bright)),
                min(255, int(c.green() * bright)),
                min(255, int(c.blue() * bright)),
                c.alpha(),
            )

        from core.layouts import DEFAULT_LAYOUT_ID, get_layout

        layout = get_layout(getattr(opts, "layout_id", DEFAULT_LAYOUT_ID))
        if not layout.legacy:
            self._paint_layout(painter, phone_rect, opts, layout)
            self._draw_caption(painter, phone_rect, opts)
            painter.restore()
            painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(phone_path)
            return

        if self._frame is not None:
            self._paint_frame(painter, phone_rect, opts)
            shade = QLinearGradient(0, py + ph * 0.45, 0, py + ph)
            shade.setColorAt(0.0, QColor(0, 0, 0, 0))
            shade.setColorAt(1.0, QColor(0, 0, 0, 120))
            painter.fillRect(phone_rect, shade)
            self._draw_caption(painter, phone_rect, opts)
            painter.restore()
            painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(phone_path)
            return

        painter.fillRect(phone_rect, _adj(QColor(theme.PANEL_2)))

        # Faixas superior/inferior representando o fundo desfocado (blur)
        crop_h = min(ph, (pw * 9 / 16) * max(1.0, float(opts.zoom) * 0.85))
        crop_y = py + (ph - crop_h) / 2
        if crop_h < ph - 4:
            blur_overlay = QColor(0, 0, 0, 75)
            painter.fillRect(QRectF(px, py, pw, crop_y - py), blur_overlay)
            painter.fillRect(
                QRectF(px, crop_y + crop_h, pw, (py + ph) - (crop_y + crop_h)),
                blur_overlay,
            )
            guide_pen = QPen(QColor(255, 255, 255, 22), 1, Qt.DashLine)
            painter.setPen(guide_pen)
            painter.drawLine(
                QPointF(px, crop_y), QPointF(px + pw, crop_y)
            )
            painter.drawLine(
                QPointF(px, crop_y + crop_h),
                QPointF(px + pw, crop_y + crop_h),
            )

        # Silhueta neutra escalada pelo zoom
        zoom_scale = max(0.75, min(1.75, float(opts.zoom) / 1.7))
        fig_w = pw * 0.50 * zoom_scale
        fig_h = fig_w * 1.15
        fig_x = px + (pw - fig_w) / 2
        fig_y = py + ph * 0.80 - fig_h

        head_r = fig_w * 0.21
        head_center = QPointF(px + pw / 2, fig_y - head_r * 0.35)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawEllipse(head_center, head_r, head_r)

        torso_rect = QRectF(
            fig_x, fig_y + head_r * 0.55, fig_w, fig_h * 0.82
        )
        painter.drawRoundedRect(torso_rect, fig_w * 0.38, fig_w * 0.32)

        # Sombra inferior suave para leitura da legenda
        shade = QLinearGradient(0, py + ph * 0.45, 0, py + ph)
        shade.setColorAt(0.0, QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QColor(0, 0, 0, 155))
        painter.fillRect(phone_rect, shade)

        # Legenda dinâmica
        self._draw_caption(painter, phone_rect, opts)

        painter.restore()

        # Borda externa do frame 9:16
        painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(phone_path)

    # ---------------------------------------------------- formatos por slot
    def _aux_image(self, path: str):
        if not path:
            return None
        cached = self._frame_cache.get(("aux", path))
        if cached is None:
            img = QImage(path)
            cached = img if not img.isNull() else False
            self._frame_cache[("aux", path)] = cached
        return cached or None

    @staticmethod
    def _draw_cover(painter: QPainter, rect: QRectF, image: QImage, anchor_y: float = 0.5):
        if image is None or image.isNull():
            return
        scale = max(rect.width() / image.width(), rect.height() / image.height())
        sw, sh = rect.width() / scale, rect.height() / scale
        sx = (image.width() - sw) / 2
        sy = max(0.0, min(image.height() - sh, image.height() * anchor_y - sh / 2))
        painter.drawImage(rect, image, QRectF(sx, sy, sw, sh))

    def _draw_placeholder(self, painter: QPainter, rect: QRectF, label_text: str = ""):
        painter.fillRect(rect, QColor(theme.PANEL_2))
        r = min(rect.width(), rect.height()) * 0.16
        cx, cy = rect.center().x(), rect.center().y()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawEllipse(QPointF(cx, cy - r * 0.6), r, r)
        painter.drawRoundedRect(QRectF(cx - r * 1.6, cy + r * 0.6, r * 3.2, r * 2.0), r, r)
        if label_text:
            font = QFont()
            font.setPixelSize(max(8, int(rect.height() * 0.09)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(255, 255, 255, 120))
            painter.drawText(rect.adjusted(4, 4, -4, -4), Qt.AlignTop | Qt.AlignLeft, label_text)

    def _paint_layout(self, painter: QPainter, rect: QRectF, opts, layout) -> None:
        total = sum(s.height for s in layout.slots) or 1.0
        y = rect.top()
        frame = self._frame
        for slot in layout.slots:
            h = rect.height() * slot.height / total
            area = QRectF(rect.left(), y, rect.width(), h)
            painter.save()
            painter.setClipRect(area)
            if slot.kind in ("video", "content"):
                if frame is not None:
                    # fundo desfocado barato + video inteiro (contain * zoom)
                    small = frame.scaled(24, 14, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                    self._draw_cover(painter, area, small)
                    painter.fillRect(area, QColor(0, 0, 0, 60))
                    if getattr(slot, "fit", "contain") == "cover":
                        self._draw_cover(painter, area, frame)
                        painter.restore()
                        y += h
                        continue
                    z = max(0.2, float(slot.zoom))
                    fw = area.width() * z
                    fh = fw * frame.height() / max(1, frame.width())
                    if fh > area.height() * z:
                        fh = area.height() * z
                        fw = fh * frame.width() / max(1, frame.height())
                    painter.drawImage(
                        QRectF(area.center().x() - fw / 2, area.center().y() - fh / 2, fw, fh),
                        frame,
                    )
                else:
                    self._draw_placeholder(painter, area, "VÍDEO")
            elif slot.kind in ("focus", "cam"):
                if frame is not None:
                    self._draw_cover(painter, area, frame, 0.42)
                else:
                    self._draw_placeholder(painter, area, "ROSTO" if slot.kind == "focus" else "WEBCAM")
            elif slot.kind == "image":
                img = self._aux_image(getattr(opts, "aux_image_path", ""))
                if img is not None:
                    self._draw_cover(painter, area, img)
                else:
                    painter.fillRect(area, QColor("#1A1A1A"))
                    pen = QPen(QColor(theme.ACCENT), 1.2, Qt.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRect(area.adjusted(4, 4, -4, -4))
                    font = QFont()
                    font.setPixelSize(max(8, int(area.height() * 0.12)))
                    font.setBold(True)
                    painter.setFont(font)
                    painter.setPen(QColor(theme.ACCENT))
                    painter.drawText(area, Qt.AlignCenter, "+ Imagem")
            else:  # text
                painter.fillRect(area, QColor(getattr(opts, "layout_band_color", "#D90A0A")))
                text_color = QColor(getattr(opts, "layout_text_color", "#FFFFFF"))
                if getattr(opts, "layout_band_border", False):
                    t = max(1.0, area.height() * 0.03)
                    painter.fillRect(QRectF(area.left(), area.top(), area.width(), t), text_color)
                    painter.fillRect(
                        QRectF(area.left(), area.bottom() - t, area.width(), t), text_color
                    )
                sample = (
                    getattr(opts, "layout_custom_text", "")
                    if getattr(opts, "layout_text_source", "hook") == "custom"
                    else ""
                ) or "O gancho do corte aparece aqui"
                self._draw_band_text(painter, area, opts, sample, text_color)
            painter.restore()
            y += h

    def _draw_band_text(self, painter: QPainter, area: QRectF, opts, sample: str,
                        text_color: QColor):
        """Desenha a faixa com a mesma quebra/tamanho do render (escala da previa)."""
        from core.render import BAND_LINE_HEIGHT, layout_band_text

        scale = area.width() / max(1, int(opts.width))
        band_h = int(round(area.height() / scale)) if scale > 0 else 0
        try:
            lines, size, font_path = layout_band_text(opts, sample, band_h)
        except Exception:
            lines, size, font_path = [sample], int(band_h * 0.24), None
        margin = getattr(opts, "layout_text_margin", 90) * scale * int(opts.width) / 1080.0
        if self._in_settings and margin > 0:
            pen = QPen(QColor(255, 255, 255, 150), 1, Qt.DashLine)
            painter.setPen(pen)
            for x in (area.left() + margin, area.right() - margin):
                painter.drawLine(QPointF(x, area.top() + 1), QPointF(x, area.bottom() - 1))
        if not lines or size <= 0:
            return
        family = _font_family_for_file(font_path) or (
            getattr(opts, "layout_text_font", "") or opts.caption_font or "Arial"
        )
        font = QFont(family)
        px = max(4, int(round(size * scale)))
        font.setPixelSize(px)
        font.setBold(True)
        # garantia: se o Qt medir mais largo que o render, encolhe ate caber
        avail = area.width() - 2 * margin
        widest = max(QFontMetricsF(font).horizontalAdvance(l) for l in lines)
        if widest > avail > 0:
            font.setPixelSize(max(4, int(px * avail / widest)))
        painter.setFont(font)
        painter.setPen(text_color)
        line_h = size * BAND_LINE_HEIGHT * scale
        top = area.top() + (area.height() - line_h * len(lines)) / 2
        for n, line in enumerate(lines):
            painter.drawText(
                QRectF(area.left(), top + n * line_h, area.width(), line_h),
                Qt.AlignCenter, line,
            )

    def _draw_caption(
        self, painter: QPainter, phone_rect: QRectF, opts: ProcessingOptions
    ):
        from core.layouts import caption_options

        # mesma regra do render: o formato decide tamanho e posicao
        opts = caption_options(opts)
        if not opts.captions_enabled and not self._in_settings:
            return  # legendas desligadas: a previa da tela Cortar mostra so o video
        try:
            from gui.caption_preview import draw_caption

            alpha = (
                1.0
                if opts.captions_enabled
                else (0.50 if self._in_settings else 0.22)
            )
            draw_caption(painter, phone_rect, opts, SAMPLE_WORDS, alpha)
            return
        except Exception:
            pass  # cai no desenho aproximado abaixo
        px, py, pw, ph = (
            phone_rect.x(),
            phone_rect.y(),
            phone_rect.width(),
            phone_rect.height(),
        )
        scale = pw / max(1, opts.width)
        font_px = max(8.0, min(22.0, opts.caption_font_size * scale))

        font = QFont(opts.caption_font or "Arial")
        font.setPixelSize(int(round(font_px)))
        font.setBold(True)
        painter.setFont(font)
        fm = QFontMetricsF(font)

        per_line = max(1, int(opts.caption_max_words_per_line))
        max_lines = max(1, int(opts.caption_max_lines))
        words = SAMPLE_WORDS[: per_line * max_lines]
        if opts.caption_uppercase:
            words = [w.upper() for w in words]
        hi_index = min(3, len(words) - 1)

        lines: list[list[tuple[int, str]]] = []
        for start in range(0, len(words), per_line):
            chunk = [
                (start + i, w)
                for i, w in enumerate(words[start : start + per_line])
            ]
            lines.append(chunk)

        alpha = (
            1.0
            if opts.captions_enabled
            else (0.50 if self._in_settings else 0.22)
        )
        text_color = QColor(opts.caption_text_color or "#FFFFFF")
        text_color.setAlphaF(alpha)

        box_opacity = max(
            0.0, min(1.0, float(opts.caption_highlight_opacity))
        )
        has_box = box_opacity > 0.01
        hl_color = QColor(opts.caption_highlight_color or "#7C3AED")
        hl_color.setAlphaF(box_opacity * alpha)

        active_word_color = QColor(opts.caption_highlight_color or "#FACC15")
        active_word_color.setAlphaF(alpha)

        outline_color = QColor(opts.caption_outline_color or "#000000")
        outline_color.setAlphaF(alpha * 0.9)

        pad_x = max(2.5, opts.caption_box_padding * scale * 0.55)
        pad_y = max(1.5, opts.caption_box_padding * scale * 0.24)
        box_radius = max(2.0, opts.caption_corner_radius * scale * 0.26)
        word_gap = max(
            2.0, fm.horizontalAdvance(" ") * float(opts.caption_word_spacing)
        )
        line_h = fm.height() + pad_y * 2 + 2

        margin_pct = min(
            0.55, max(0.04, opts.caption_margin_bottom / max(1, opts.height))
        )
        total_h = len(lines) * line_h
        base_y = py + ph * (1.0 - margin_pct) - total_h

        for line_idx, line in enumerate(lines):
            widths = [fm.horizontalAdvance(w) + pad_x * 2 for _, w in line]
            line_w = sum(widths) + word_gap * max(0, len(line) - 1)
            cur_x = px + (pw - line_w) / 2
            cur_y = base_y + line_idx * line_h

            for (word_idx, word), w_box in zip(line, widths):
                rect = QRectF(cur_x, cur_y, w_box, fm.height() + pad_y * 2)
                if word_idx == hi_index and has_box:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(hl_color)
                    painter.drawRoundedRect(rect, box_radius, box_radius)

                if getattr(opts, "caption_glow", False):
                    glow_pen = QColor("#FFFFFF")
                    glow_pen.setAlpha(int(36 * alpha))
                    painter.setPen(glow_pen)
                    for dx, dy in (
                        (-2.0, 0),
                        (2.0, 0),
                        (0, -2.0),
                        (0, 2.0),
                        (-1.5, -1.5),
                        (1.5, -1.5),
                        (-1.5, 1.5),
                        (1.5, 1.5),
                    ):
                        painter.drawText(
                            rect.translated(dx, dy), Qt.AlignCenter, word
                        )

                if opts.caption_outline_width > 0:
                    painter.setPen(outline_color)
                    d = max(
                        0.6,
                        min(2.5, opts.caption_outline_width * scale * 0.45),
                    )
                    for dx, dy in (
                        (-d, 0),
                        (d, 0),
                        (0, -d),
                        (0, d),
                    ):
                        painter.drawText(
                            rect.translated(dx, dy), Qt.AlignCenter, word
                        )

                if word_idx == hi_index and not has_box:
                    painter.setPen(active_word_color)
                else:
                    painter.setPen(text_color)
                painter.drawText(rect, Qt.AlignCenter, word)
                cur_x += w_box + word_gap


SAMPLES_DIR = Path(__file__).resolve().parent / "assets" / "captions"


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


class CollapsibleBox(QWidget):
    """Container retrátil (Accordion) para agrupar configurações avançadas."""

    toggled = Signal(bool)

    def __init__(
        self,
        title: str = "Configurações Avançadas",
        expanded: bool = False,
        parent=None,
    ):
        super().__init__(parent)
        self._title = title
        self._expanded = bool(expanded)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        self.toggle_button = QPushButton()
        self.toggle_button.setObjectName("Ghost")
        self.toggle_button.setCursor(Qt.PointingHandCursor)
        self.toggle_button.clicked.connect(self.toggle)
        root.addWidget(self.toggle_button)

        self.content_area = QWidget()
        self.content_layout = QVBoxLayout(self.content_area)
        self.content_layout.setContentsMargins(0, 4, 0, 0)
        self.content_layout.setSpacing(10)
        root.addWidget(self.content_area)

        self._sync_ui()

    def set_content_layout(self, layout):
        self.content_layout.addLayout(layout)

    def add_widget(self, widget: QWidget):
        self.content_layout.addWidget(widget)

    def toggle(self):
        self.set_expanded(not self._expanded)

    def set_expanded(self, expanded: bool):
        self._expanded = bool(expanded)
        self._sync_ui()
        self.toggled.emit(self._expanded)

    def is_expanded(self) -> bool:
        return self._expanded

    def _sync_ui(self):
        arrow = "▾" if self._expanded else "▸"
        self.toggle_button.setText(f"{arrow}   {self._title}")
        self.content_area.setVisible(self._expanded)


class FontPreviewDelegate(QStyledItemDelegate):
    """Delegate que exibe o nome da fonte e uma amostra visual no dropdown."""

    ROW_HEIGHT = 48
    HEADER_HEIGHT = 28
    SEPARATOR_HEIGHT = 10
    SAMPLE_DEFAULT = "Legenda · ABC 123"
    HEADER_ACCENT_ROLE = Qt.UserRole + 1

    def __init__(
        self,
        combo: QComboBox | None = None,
        sample_text: str = SAMPLE_DEFAULT,
        bold: bool = True,
        parent=None,
    ):
        super().__init__(parent or combo)
        self._combo = combo
        self._sample_text = sample_text or self.SAMPLE_DEFAULT
        self._bold = bool(bold)
        self._italic = False
        self._uppercase = False

    def set_uppercase(self, uppercase: bool) -> None:
        self._uppercase = bool(uppercase)

    def set_italic(self, italic: bool) -> None:
        self._italic = bool(italic)

    def set_sample_text(self, text: str) -> None:
        self._sample_text = text or self.SAMPLE_DEFAULT

    def _effective_sample(self) -> str:
        return self._sample_text.upper() if self._uppercase else self._sample_text

    @staticmethod
    def _is_separator(index) -> bool:
        return index.data(Qt.AccessibleDescriptionRole) == "separator"

    @staticmethod
    def _is_section_header(index) -> bool:
        return index.data(Qt.AccessibleDescriptionRole) == "section_header"

    def sizeHint(self, option, index) -> QSize:  # noqa: N802
        width = max(240, option.rect.width())
        if self._is_section_header(index):
            return QSize(width, self.HEADER_HEIGHT)
        if self._is_separator(index):
            return QSize(width, self.SEPARATOR_HEIGHT)
        return QSize(width, self.ROW_HEIGHT)

    def paint(self, painter: QPainter, option, index) -> None:  # noqa: N802
        if self._is_section_header(index):
            painter.save()
            painter.setRenderHint(QPainter.TextAntialiasing)
            rect = QRectF(option.rect)
            painter.setClipRect(rect)
            top_pad = 4.0
            if index.row() > 0:
                painter.setPen(QPen(QColor(theme.LINE_STRONG), 1))
                painter.drawLine(
                    QPointF(rect.left() + 8, rect.top() + 3),
                    QPointF(rect.right() - 8, rect.top() + 3),
                )
                top_pad = 7.0
            accent = bool(index.data(self.HEADER_ACCENT_ROLE))
            title = str(index.data(Qt.DisplayRole) or "").strip()
            hdr_font = QFont(option.font)
            hdr_font.setPixelSize(10)
            hdr_font.setWeight(QFont.DemiBold)
            hdr_font.setLetterSpacing(QFont.AbsoluteSpacing, 0.8)
            painter.setFont(hdr_font)
            painter.setPen(
                QColor(theme.ACCENT_TEXT if accent else theme.FAINT)
            )
            text_rect = rect.adjusted(10, top_pad, -10, -2)
            painter.drawText(
                text_rect, Qt.AlignLeft | Qt.AlignVCenter, title.upper()
            )
            painter.restore()
            return

        if self._is_separator(index):
            painter.save()
            y = option.rect.center().y()
            painter.setPen(QPen(QColor(theme.LINE_STRONG), 1))
            painter.drawLine(option.rect.left() + 8, y, option.rect.right() - 8, y)
            painter.restore()
            return

        font_name = str(index.data(Qt.DisplayRole) or "").strip()
        is_selected = bool(option.state & QStyle.State_Selected)
        is_hovered = bool(option.state & QStyle.State_MouseOver)
        is_current = (
            self._combo is not None and index.row() == self._combo.currentIndex()
        )

        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        row_rect = QRectF(option.rect).adjusted(2, 1, -2, -1)
        painter.setClipRect(option.rect)

        if is_selected:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ACCENT))
            painter.drawRoundedRect(row_rect, 5, 5)
            name_color = QColor(theme.ON_ACCENT)
            name_color.setAlpha(215)
            sample_color = QColor(theme.ON_ACCENT)
        elif is_hovered:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.PANEL_3))
            painter.drawRoundedRect(row_rect, 5, 5)
            name_color = QColor(theme.ACCENT_TEXT if is_current else theme.MUTED)
            sample_color = QColor(theme.TEXT)
        elif is_current:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.ACCENT_SOFT))
            painter.drawRoundedRect(row_rect, 5, 5)
            name_color = QColor(theme.ACCENT_TEXT)
            sample_color = QColor(theme.TEXT)
        else:
            name_color = QColor(theme.MUTED)
            sample_color = QColor(theme.TEXT)

        inner = row_rect.adjusted(10, 4, -10, -4)
        top_rect = QRectF(inner.left(), inner.top(), inner.width(), 15)
        bottom_rect = QRectF(
            inner.left(), inner.top() + 16, inner.width(), inner.height() - 16
        )

        # Linha 1: nome legível da fonte na tipografia da UI
        name_font = QFont(option.font)
        name_font.setPixelSize(11)
        name_font.setWeight(
            QFont.DemiBold if (is_current or is_selected) else QFont.Medium
        )
        painter.setFont(name_font)
        fm_name = QFontMetricsF(name_font)

        badge_w = 0.0
        if is_current:
            badge_text = "Atual"
            badge_w = fm_name.horizontalAdvance(badge_text) + 10
            painter.setPen(name_color)
            painter.drawText(top_rect, Qt.AlignRight | Qt.AlignVCenter, badge_text)

        elided_name = fm_name.elidedText(
            font_name, Qt.ElideRight, max(20.0, top_rect.width() - badge_w)
        )
        painter.setPen(name_color)
        painter.drawText(top_rect, Qt.AlignLeft | Qt.AlignVCenter, elided_name)

        # Linha 2: amostra real renderizada com a própria fonte selecionável
        sample_font = QFont(font_name)
        sample_font.setPixelSize(16)
        sample_font.setBold(self._bold)
        sample_font.setItalic(self._italic)
        painter.setFont(sample_font)
        painter.setPen(sample_color)
        fm_sample = QFontMetricsF(sample_font)
        sample_str = fm_sample.elidedText(
            self._effective_sample(), Qt.ElideRight, max(20.0, bottom_rect.width())
        )
        painter.drawText(bottom_rect, Qt.AlignLeft | Qt.AlignVCenter, sample_str)

        if not is_selected and not is_hovered:
            painter.setPen(QPen(QColor(theme.LINE), 1))
            painter.drawLine(
                QPointF(row_rect.left() + 8, option.rect.bottom()),
                QPointF(row_rect.right() - 8, option.rect.bottom()),
            )

        painter.restore()


class FontComboBox(QComboBox):
    """Seletor de fonte com amostra visual de cada opção na lista suspensa."""

    popup_closed = Signal()

    def __init__(
        self,
        sample_text: str = FontPreviewDelegate.SAMPLE_DEFAULT,
        bold: bool = True,
        min_popup_width: int = 320,
        parent=None,
    ):
        super().__init__(parent)
        self._min_popup_width = int(min_popup_width)
        self.setEditable(False)
        self.setMaxVisibleItems(10)
        self.setStyleSheet("QComboBox { combobox-popup: 0; }")

        view = QListView(self)
        view.setUniformItemSizes(False)
        view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        view.setMouseTracking(True)
        self.setView(view)

        self._delegate = FontPreviewDelegate(
            combo=self, sample_text=sample_text, bold=bold, parent=self
        )
        self.setItemDelegate(self._delegate)

    def add_section_header(self, title: str, accent: bool = False) -> None:
        item = QStandardItem(title)
        item.setFlags(Qt.NoItemFlags)
        item.setData("section_header", Qt.AccessibleDescriptionRole)
        item.setData(bool(accent), FontPreviewDelegate.HEADER_ACCENT_ROLE)
        self.model().appendRow(item)

    def select_first_font(self) -> None:
        for idx in range(self.count()):
            if self.itemData(idx):
                self.setCurrentIndex(idx)
                return

    def ensure_font(self, font_name: str) -> int:
        name = (font_name or "Arial").strip()
        for idx in range(self.count()):
            data = self.itemData(idx)
            if isinstance(data, str) and data.lower() == name.lower():
                return idx
        self.addItem(name, name)
        return self.count() - 1

    def set_uppercase(self, uppercase: bool) -> None:
        self._delegate.set_uppercase(uppercase)
        if self.view().isVisible():
            self.view().viewport().update()

    def set_italic(self, italic: bool) -> None:
        self._delegate.set_italic(italic)
        if self.view().isVisible():
            self.view().viewport().update()

    def showPopup(self) -> None:  # noqa: N802
        view = self.view()
        view.setMinimumWidth(max(self.width(), self._min_popup_width))
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)
        rows = min(self.count(), max(1, self.maxVisibleItems()))
        if self.count() > 0:
            height = sum(max(8, view.sizeHintForRow(i)) for i in range(rows)) + 10
        else:
            height = FontPreviewDelegate.ROW_HEIGHT + 10
        view.setMaximumHeight(height)
        if view.parentWidget() is not None:
            view.parentWidget().setMaximumHeight(height + 2)
        super().showPopup()
        view.setVerticalScrollBarPolicy(Qt.ScrollBarAsNeeded)

    def hidePopup(self) -> None:  # noqa: N802
        super().hidePopup()
        self.popup_closed.emit()
