"""Controles e contêineres genéricos: chaves, abas, avisos e listas."""

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from gui import theme
from gui.widgets.common import label, separator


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
