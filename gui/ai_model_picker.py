"""Seletor do modelo de IA, montado a partir das API keys configuradas.

Mostra na hora os modelos do catalogo de cada provedor das chaves do .env e,
em segundo plano, consulta `/models` de cada provedor para listar o que a
chave realmente enxerga. Com `set_local(True)`, inclui os do OpenCode instalado. O valor e "provedor:modelo" ("" = automatico).
"""

from __future__ import annotations

from PySide6.QtCore import (
    QEvent,
    QModelIndex,
    QObject,
    QPoint,
    QRunnable,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QCompleter,
    QHBoxLayout,
    QPushButton,
    QWidget,
)

from core.config import API_KEYS
from core.providers import list_available_models

AUTO_LABEL = "Automático · alterna modelos e chaves"
SEARCH_PLACEHOLDER = "Digite para filtrar…"
COMPLETER_POPUP_NAME = "AIModelCompleterPopup"


class _Signals(QObject):
    done = Signal(object)


class _FetchJob(QRunnable):
    def __init__(self, keys: list[str], local: bool = False):
        super().__init__()
        self.keys = list(keys)
        self.local = local
        self.signals = _Signals()

    def run(self):  # noqa: D401 - roda no pool
        try:
            groups = list_available_models(self.keys, live=True, local=self.local)
        except Exception:
            groups = None
        try:
            self.signals.done.emit(groups)
        except RuntimeError:
            # Widget destruído enquanto a consulta rodava no pool.
            pass


class AIModelPicker(QWidget):
    changed = Signal()
    loaded = Signal()

    def __init__(self, keys: list[str] | None = None, parent=None):
        super().__init__(parent)
        self._keys = list(API_KEYS if keys is None else keys)
        self._value = ""
        self._pool = QThreadPool(self)
        self._job: _FetchJob | None = None
        self._local = False
        self._stale = False  # as fontes mudaram com uma consulta em andamento
        self._dirty = False  # texto alterado pelo usuario e ainda nao confirmado
        self._entries: list[tuple[str, str, str]] = []  # (rotulo, modelo, dado)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)

        self.combo = QComboBox()
        self.combo.setEditable(True)
        self.combo.setInsertPolicy(QComboBox.NoInsert)
        self.combo.setMaxVisibleItems(16)
        self.combo.setCompleter(None)  # evita _q_completerActivated com indice errado

        self._completer_model = QStandardItemModel(self)
        self._completer = QCompleter(self._completer_model, self.combo)
        self._completer.setCompletionMode(QCompleter.PopupCompletion)
        self._completer.setCaseSensitivity(Qt.CaseInsensitive)
        self._completer.setFilterMode(Qt.MatchStartsWith)
        self._completer.setMaxVisibleItems(16)
        popup = self._completer.popup()
        popup.setObjectName(COMPLETER_POPUP_NAME)
        popup.installEventFilter(self)
        edit = self.combo.lineEdit()
        edit.setCompleter(self._completer)
        self._completer.activated[QModelIndex].connect(self._on_completer_activated)
        edit.setPlaceholderText(SEARCH_PLACEHOLDER)
        edit.textEdited.connect(self._on_text_edited)
        edit.returnPressed.connect(self._on_return_pressed)
        edit.editingFinished.connect(self._on_editing_finished)
        # QComboBox editavel e o dono do focusProxy: FocusIn/FocusOut chegam nele
        self.combo.installEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            # QCompleter consome FocusOut com o popup aberto; focusChanged sempre dispara
            app.focusChanged.connect(self._on_focus_changed)

        self.combo.currentIndexChanged.connect(self._on_index_changed)
        self.combo.activated.connect(self._on_combo_activated)
        layout.addWidget(self.combo, 1)

        self.refresh_btn = QPushButton("↻")
        self.refresh_btn.setToolTip("Buscar a lista de modelos de cada provedor")
        self.refresh_btn.setFixedWidth(36)
        self.refresh_btn.setCursor(Qt.PointingHandCursor)
        self.refresh_btn.clicked.connect(self.refresh)
        layout.addWidget(self.refresh_btn)

        self._reload()

    # --- valor -----------------------------------------------------------
    def value(self) -> str:
        return self._value

    def set_value(self, value: str) -> None:
        self._dirty = False
        self._value = (value or "").strip()
        self._select_value()

    # --- lista -----------------------------------------------------------
    def set_keys(self, keys: list[str] | None = None) -> None:
        from core import config as core_config

        self._keys = list(core_config.API_KEYS if keys is None else keys)
        self._reload()

    def set_local(self, enabled: bool) -> None:
        """Inclui (ou tira) os modelos do OpenCode instalado."""
        if enabled != self._local:
            self._local = enabled
            self._reload()

    def _reload(self) -> None:
        has_source = bool(self._keys) or self._local
        self.combo.setEnabled(has_source)
        self.refresh_btn.setEnabled(has_source)
        self.combo.setToolTip("" if has_source else "Nenhuma chave de IA nem OpenCode")
        self._populate(list_available_models(self._keys, live=False, local=self._local))
        if has_source:
            self.refresh()

    def refresh(self) -> None:
        if self._job is not None:
            self._stale = True
            return
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("…")
        self._job = _FetchJob(self._keys, self._local)
        self._job.signals.done.connect(self._on_fetched)
        self._pool.start(self._job)

    def _on_fetched(self, groups) -> None:
        self._job = None
        self.refresh_btn.setEnabled(True)
        self.refresh_btn.setText("↻")
        if self._stale:  # esta resposta e das fontes antigas
            self._stale = False
            self._reload()
            return
        if groups:
            self._populate(groups)
        self.loaded.emit()

    def _populate(self, groups) -> None:
        edit = self.combo.lineEdit()
        preserve = self._dirty and edit is not None
        typed = edit.text() if preserve else ""
        cursor = edit.cursorPosition() if preserve else 0
        popup_visible = self._completer.popup().isVisible()

        show_provider = sum(1 for _, _, models in groups if models) > 1
        self._entries = [(AUTO_LABEL, AUTO_LABEL, "")]
        self._completer_model.clear()
        auto_item = QStandardItem(AUTO_LABEL)
        auto_item.setData("", Qt.UserRole)
        self._completer_model.appendRow(auto_item)

        self.combo.blockSignals(True)
        self.combo.clear()
        self.combo.addItem(AUTO_LABEL, "")
        model = self.combo.model()
        for provider_id, name, models in groups:
            header = QStandardItem(f"── {name} ──")
            header.setFlags(Qt.NoItemFlags)
            model.appendRow(header)
            for m in models:
                data = f"{provider_id}:{m}"
                self.combo.addItem(f"   {m}", data)
                label = f"{m} · {name}" if show_provider else m
                self._entries.append((label, m, data))
                item = QStandardItem(label)
                item.setData(data, Qt.UserRole)
                self._completer_model.appendRow(item)
        self.combo.blockSignals(False)
        self._select_value(restore_text=not preserve)
        if preserve:
            self._set_edit_text(typed, cursor)
            if popup_visible:
                self._completer.setCompletionPrefix(typed)
                self._completer.complete()

    def _select_value(self, restore_text: bool = True) -> None:
        self.combo.blockSignals(True)
        idx = self.combo.findData(self._value) if self._value else 0
        if idx < 0:
            # modelo salvo que a lista atual nao trouxe: mantem visivel
            self.combo.addItem(f"   {self._value}", self._value)
            idx = self.combo.count() - 1
            if not any(d == self._value for _l, _r, d in self._entries):
                self._entries.append((self._value, self._value, self._value))
                item = QStandardItem(self._value)
                item.setData(self._value, Qt.UserRole)
                self._completer_model.appendRow(item)
        self.combo.setCurrentIndex(idx)
        self.combo.blockSignals(False)
        if restore_text:
            self._set_edit_text(self.combo.itemText(idx).strip())

    def _set_edit_text(self, text: str, cursor: int | None = None) -> None:
        edit = self.combo.lineEdit()
        if edit is None:
            return
        edit.blockSignals(True)
        edit.setText(text)
        if cursor is not None:
            edit.setCursorPosition(cursor)
        edit.blockSignals(False)

    def _popup_has_selection(self) -> bool:
        popup = self._completer.popup()
        return popup.isVisible() and popup.currentIndex().isValid()

    def _find_exact_data(self, text: str) -> str | None:
        key = text.strip().casefold()
        if not key:
            return None
        for label, _raw, data in self._entries:
            if label.casefold() == key:
                return data
        raw_matches = [d for _l, raw, d in self._entries if raw.casefold() == key]
        if len(raw_matches) == 1:
            return raw_matches[0]
        if len(raw_matches) > 1 and self._value in raw_matches:
            return self._value
        for _l, _r, data in self._entries:
            if data and data.casefold() == key:
                return data
        return None

    def _commit_data(self, data: str, idx: int = -1) -> None:
        self._dirty = False
        if idx < 0:
            idx = self.combo.findData(data) if data else 0
        if idx >= 0:
            self.combo.blockSignals(True)
            self.combo.setCurrentIndex(idx)
            self.combo.blockSignals(False)
            self._set_edit_text(self.combo.itemText(idx).strip())
        if data != self._value:
            self._value = data
            self.changed.emit()

    def _commit_typed_text(self) -> None:
        if self._popup_has_selection():
            return
        edit = self.combo.lineEdit()
        text = edit.text().strip() if edit is not None else ""
        matched = self._find_exact_data(text)
        if matched is not None:
            self._commit_data(matched)
        else:
            self._dirty = False
            self._select_value()

    def _on_text_edited(self, _text: str) -> None:
        self._dirty = True

    def _on_return_pressed(self) -> None:
        self._commit_typed_text()

    def _on_editing_finished(self) -> None:
        self._commit_typed_text()

    def _sync_selected_text(self, _text: str = "") -> None:
        if not self._dirty:
            idx = self.combo.currentIndex()
            if idx >= 0:
                self._set_edit_text(self.combo.itemText(idx).strip())

    def _on_completer_activated(self, index) -> None:
        data = index.data(Qt.UserRole)
        if data is None:
            return
        self._commit_data(str(data))
        # QCompleter sobrescreve o QLineEdit com o rotulo apos emitir activated
        QTimer.singleShot(0, self._sync_selected_text)

    def _on_combo_activated(self, idx: int) -> None:
        data = self.combo.itemData(idx)
        if data is None:  # cabecalho
            return
        self._commit_data(str(data), idx)

    def _on_index_changed(self, idx: int) -> None:
        data = self.combo.itemData(idx)
        if data is None:  # cabecalho
            return
        self._commit_data(str(data), idx)

    def _on_focus_changed(self, old, new) -> None:
        if (
            self._dirty
            and old in (self.combo, self.combo.lineEdit())
            and new is not None
            and new not in (self.combo, self.combo.lineEdit(), self._completer.popup())
        ):
            QTimer.singleShot(0, self._commit_if_unfocused)

    def _commit_if_unfocused(self) -> None:
        edit = self.combo.lineEdit()
        if edit is None or edit.hasFocus() or not self._dirty:
            return
        popup = self._completer.popup()
        if popup.isVisible():
            popup.hide()
        self._commit_typed_text()

    def _select_all_if_focused(self) -> None:
        edit = self.combo.lineEdit()
        if edit is not None and edit.hasFocus() and not self._dirty:
            edit.selectAll()

    def _fit_completer_popup(self) -> None:
        # QCompleter ignora o padding CSS ao calcular a altura do popup.
        popup = self._completer.popup()
        visible = min(
            self._completer.maxVisibleItems(),
            self._completer.completionModel().rowCount(),
        )
        if visible <= 0:
            return
        popup.ensurePolished()
        row_h = popup.sizeHintForRow(0)
        if row_h <= 0:
            return
        margins = popup.contentsMargins()
        desired_h = (
            row_h * visible
            + popup.spacing() * max(0, visible - 1)
            + margins.top()
            + margins.bottom()
        )
        if popup.height() != desired_h:
            geo = popup.geometry()
            top = geo.y()
            if self.combo.isVisible() and top < self.combo.mapToGlobal(QPoint(0, 0)).y():
                top = geo.bottom() - desired_h + 1
            popup.setGeometry(geo.x(), top, geo.width(), desired_h)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if (
            obj is self.combo
            and event.type() == QEvent.FocusIn
            and event.reason() != Qt.PopupFocusReason
        ):
            QTimer.singleShot(0, self._select_all_if_focused)
        elif (
            obj is self._completer.popup()
            and event.type() in (QEvent.Show, QEvent.Resize)
        ):
            self._fit_completer_popup()
        return super().eventFilter(obj, event)
