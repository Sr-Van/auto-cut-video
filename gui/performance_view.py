"""Desempenho: histórico dos tempos de download, transcrição e análise de IA.

Só exibição. Lista de execuções à esquerda (mesmo padrão de Projetos) e, à
direita, o detalhe da execução escolhida: tempos, análise de IA e as
configurações usadas. Lê `desempenho.jsonl` da pasta de saída (core/metrics.py).
"""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from core import metrics as run_metrics
from gui.widgets import ElidedLabel, Panel, label
from utils.timefmt import seconds_to_hhmmss

EMPTY_TEXT = "Nenhuma execução registrada ainda. Processe um vídeo para ver os tempos aqui."
MAX_ROWS = 200
KEY_COL_WIDTH = 260
DASH = "—"

_STATUS_PILL = {
    run_metrics.STATUS_DONE: ("concluído", "done"),
    run_metrics.STATUS_FAILED: ("falhou", "error"),
    run_metrics.STATUS_CANCELLED: ("cancelado", "idle"),
}
_ORIGIN = {"link": "link", "arquivo": "arquivo"}
_EFFORT_LABELS = {
    "": "padrão do provedor",
    "off": "desligado",
    "low": "baixo",
    "medium": "médio",
    "high": "alto",
}


# -- formatação (funções puras, testáveis) --------------------------------
def fmt_duration(seconds) -> str:
    """HH:MM:SS; abaixo de 1 s mostra "< 1 s"; sem valor, "—"."""
    if seconds is None:
        return DASH
    try:
        value = float(seconds)
    except (TypeError, ValueError):
        return DASH
    if value < 1:
        return "< 1 s"
    return seconds_to_hhmmss(value)


def fmt_date(iso_str, short: bool = False) -> str:
    if not iso_str:
        return DASH
    try:
        dt = datetime.fromisoformat(str(iso_str))
    except ValueError:
        return str(iso_str)
    return dt.strftime("%d/%m" if short else "%d/%m/%Y · %H:%M")


def effort_label(value) -> str:
    key = str(value or "").strip().lower()
    return _EFFORT_LABELS.get(key, key or _EFFORT_LABELS[""])


def applied_effort_label(value) -> str:
    key = str(value or "").strip().lower()
    if key == "ignorado":
        return "ignorado pelo provedor"
    return effort_label(key)


def stage_times(entry: dict) -> list[dict]:
    """Linhas da tabela de tempos: chave, rótulo, segundos (None = não rodou), selo e detalhe."""
    download = entry.get("download") if isinstance(entry.get("download"), dict) else {}
    audio = download.get("audio") if isinstance(download.get("audio"), dict) else None
    sections = download.get("trechos") if isinstance(download.get("trechos"), dict) else None
    transcription = (
        entry.get("transcricao") if isinstance(entry.get("transcricao"), dict) else None
    )
    analysis = entry.get("analise") if isinstance(entry.get("analise"), dict) else None

    def num(block, key="segundos"):
        value = (block or {}).get(key)
        return float(value) if isinstance(value, (int, float)) else None

    sections_detail = ""
    if sections is not None:
        qty = int(sections.get("quantidade") or 0)
        reused = int(sections.get("reaproveitados") or 0)
        parts = [f"{qty} baixado{'s' if qty != 1 else ''}"]
        if reused:
            parts.append(f"{reused} reaproveitado{'s' if reused != 1 else ''}")
        parts.append("inclui a conversão de cada trecho")
        sections_detail = " · ".join(parts)

    return [
        {
            "key": "audio",
            "label": "Download do áudio",
            "seconds": num(audio),
            "badge": "reaproveitado" if audio and audio.get("reaproveitado") else "",
            "detail": "",
        },
        {
            "key": "trechos",
            "label": "Download dos trechos de vídeo",
            "seconds": num(sections),
            "badge": "",
            "detail": sections_detail,
        },
        {
            "key": "transcricao",
            "label": "Transcrição",
            "seconds": num(transcription),
            "badge": "em cache" if transcription and transcription.get("em_cache") else "",
            "detail": "inclui a extração do áudio",
        },
        {
            "key": "analise",
            "label": "Análise de IA",
            "seconds": num(analysis),
            "badge": "em cache" if analysis and analysis.get("em_cache") else "",
            "detail": "",
        },
    ]


def row_meta(entry: dict) -> str:
    """"data · link/arquivo · download + transcrição + análise" da lista."""
    rows = {r["key"]: r["seconds"] for r in stage_times(entry)}
    download_parts = [rows["audio"], rows["trechos"]]
    download = (
        None
        if all(v is None for v in download_parts)
        else sum(v for v in download_parts if v is not None)
    )
    origin = _ORIGIN.get(str(entry.get("origem") or ""), DASH)
    times = " + ".join(
        fmt_duration(v) for v in (download, rows["transcricao"], rows["analise"])
    )
    return f"{fmt_date(entry.get('started_at'), short=True)} · {origin} · {times}"


def status_pill_spec(status) -> tuple[str, str]:
    return _STATUS_PILL.get(str(status or ""), (str(status or DASH), "idle"))


# -- widgets --------------------------------------------------------------
def _pill(text: str, state: str = "idle") -> QLabel:
    pill = QLabel(text)
    pill.setObjectName("StatusPill")
    pill.setProperty("state", state)
    pill.setSizePolicy(QSizePolicy.Maximum, QSizePolicy.Fixed)
    return pill


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class PerformanceRow(QFrame):
    """Linha compacta da lista de execuções."""

    clicked = Signal(object)

    def __init__(self, entry: dict, parent=None):
        super().__init__(parent)
        self.entry = dict(entry)
        self.setObjectName("ProjectRow")
        self.setProperty("selected", "false")
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)

        col = QVBoxLayout(self)
        col.setContentsMargins(14, 9, 12, 9)
        col.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(8)
        self.title = ElidedLabel(
            str(entry.get("titulo") or "Execução sem título"), "ProjectRowTitle"
        )
        top.addWidget(self.title, 1)
        text, state = status_pill_spec(entry.get("status"))
        self.pill = _pill(text, state)
        top.addWidget(self.pill, 0, Qt.AlignVCenter)
        col.addLayout(top)

        self.meta = ElidedLabel(row_meta(entry), "ProjectRowMeta")
        col.addWidget(self.meta)

    def set_selected(self, selected: bool) -> None:
        self.setProperty("selected", "true" if selected else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def mousePressEvent(self, event):  # noqa: N802
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self)
        super().mousePressEvent(event)

    def keyPressEvent(self, event):  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self)
            event.accept()
            return
        super().keyPressEvent(event)


class PerformanceDetail(QWidget):
    """Detalhe de uma execução: tempos, análise de IA e configurações usadas."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("Root")
        self.entry: dict | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 18)
        root.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.title = label("", "DetailTitle", wrap=True)
        head.addWidget(self.title, 1)
        self.pill = _pill("", "idle")
        head.addWidget(self.pill, 0, Qt.AlignTop)
        root.addLayout(head)
        self.meta = label("", "Muted", wrap=True)
        root.addWidget(self.meta)
        self.error = label("", "ErrorText", wrap=True)
        root.addWidget(self.error)

        self.notice = label("", "ListEmpty", wrap=True)
        self.notice.setAlignment(Qt.AlignCenter)
        root.addWidget(self.notice)

        # --- Tempos
        self.times_panel = Panel("", "Tempos", compact=True)
        self.times_grid = QGridLayout()
        self.times_grid.setHorizontalSpacing(14)
        self.times_grid.setVerticalSpacing(10)
        self.times_grid.setColumnStretch(3, 1)
        self.times_grid.setColumnMinimumWidth(0, KEY_COL_WIDTH)
        self.times_panel.body.addLayout(self.times_grid)
        self.times_note = label("", "Faint", wrap=True)
        self.times_panel.body.addWidget(self.times_note)
        root.addWidget(self.times_panel)

        # --- Análise de IA
        self.ai_panel = Panel("", "Análise de IA", compact=True)
        self.ai_grid = QGridLayout()
        self.ai_grid.setHorizontalSpacing(14)
        self.ai_grid.setVerticalSpacing(8)
        self.ai_grid.setColumnStretch(1, 1)
        self.ai_grid.setColumnMinimumWidth(0, KEY_COL_WIDTH)
        self.ai_panel.body.addLayout(self.ai_grid)
        self.attempts_title = label("Tentativas", "FieldLabel")
        self.ai_panel.body.addWidget(self.attempts_title)
        self.attempts_box = QVBoxLayout()
        self.attempts_box.setSpacing(4)
        self.ai_panel.body.addLayout(self.attempts_box)
        root.addWidget(self.ai_panel)

        # --- Configurações usadas
        self.settings_panel = Panel("", "Configurações usadas", compact=True)
        self.settings_grid = QGridLayout()
        self.settings_grid.setHorizontalSpacing(14)
        self.settings_grid.setVerticalSpacing(8)
        self.settings_grid.setColumnStretch(1, 1)
        self.settings_grid.setColumnMinimumWidth(0, KEY_COL_WIDTH)
        self.settings_panel.body.addLayout(self.settings_grid)
        root.addWidget(self.settings_panel)

        root.addStretch(1)
        self._panels = (self.times_panel, self.ai_panel, self.settings_panel)
        self.show_entry(None)

    # -- helpers
    @staticmethod
    def _kv(grid: QGridLayout, row: int, key: str, value: str) -> None:
        key_lbl = label(key, "FieldLabel")
        key_lbl.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        value_lbl = label(value, None, wrap=True)
        value_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        grid.addWidget(key_lbl, row, 0, Qt.AlignTop)
        grid.addWidget(value_lbl, row, 1)

    def show_entry(self, entry: dict | None, empty_text: str = "") -> None:
        self.entry = dict(entry) if entry else None
        has = entry is not None
        for panel in self._panels:
            panel.setVisible(has)
        self.pill.setVisible(has)
        self.meta.setVisible(has)
        self.notice.setVisible(not has)
        if not has:
            self.title.setText("Nenhuma execução selecionada")
            self.error.setVisible(False)
            self.notice.setText(empty_text or "Escolha uma execução na lista ao lado.")
            return

        self.title.setText(str(entry.get("titulo") or "Execução sem título"))
        text, state = status_pill_spec(entry.get("status"))
        self.pill.setText(text)
        self.pill.setProperty("state", state)
        self.pill.style().unpolish(self.pill)
        self.pill.style().polish(self.pill)

        origin = _ORIGIN.get(str(entry.get("origem") or ""), DASH)
        video = entry.get("duracao_video_s")
        self.meta.setText(
            f"Iniciada em {fmt_date(entry.get('started_at'))}  ·  origem: {origin}"
            f"  ·  duração do vídeo: {fmt_duration(video)}"
        )
        error = str(entry.get("error") or "").strip()
        self.error.setText(error)
        self.error.setVisible(bool(error))

        self._fill_times(entry)
        self._fill_ai(entry)
        self._fill_settings(entry)

    # -- painéis
    def _fill_times(self, entry: dict) -> None:
        _clear_layout(self.times_grid)
        rows = stage_times(entry)
        total = sum(r["seconds"] for r in rows if r["seconds"] is not None)
        for idx, info in enumerate(rows):
            name_box = QVBoxLayout()
            name_box.setContentsMargins(0, 0, 0, 0)
            name_box.setSpacing(1)
            name_box.addWidget(label(info["label"], "FieldLabel"))
            if info["detail"] and info["seconds"] is not None:
                name_box.addWidget(label(info["detail"], "Faint", wrap=True))
            name_host = QWidget()
            name_host.setLayout(name_box)
            name_host.setFixedWidth(KEY_COL_WIDTH)
            self.times_grid.addWidget(name_host, idx, 0, Qt.AlignTop)

            time_lbl = label(fmt_duration(info["seconds"]), None)
            time_lbl.setMinimumWidth(70)
            self.times_grid.addWidget(time_lbl, idx, 1, Qt.AlignTop)

            badge_host = QHBoxLayout()
            badge_host.setContentsMargins(0, 0, 0, 0)
            if info["badge"]:
                badge_host.addWidget(_pill(info["badge"], "idle"))
            badge_host.addStretch(1)
            badge_widget = QWidget()
            badge_widget.setLayout(badge_host)
            badge_widget.setMinimumWidth(120)
            self.times_grid.addWidget(badge_widget, idx, 2, Qt.AlignTop)

            bar = QProgressBar()
            bar.setObjectName("TimeBar")
            bar.setTextVisible(False)
            bar.setRange(0, 1000)
            share = (
                0
                if info["seconds"] is None or total <= 0
                else int(round(info["seconds"] * 1000 / total))
            )
            bar.setValue(share)
            # a barra fica alinhada a primeira linha do nome (e nao ao centro da celula)
            bar_host = QWidget()
            bar_lay = QVBoxLayout(bar_host)
            bar_lay.setContentsMargins(0, 5, 0, 0)
            bar_lay.addWidget(bar)
            self.times_grid.addWidget(bar_host, idx, 3, Qt.AlignTop)

        sum_row = len(rows)
        self.times_grid.addWidget(label("Soma dos tempos medidos", "FieldLabel"), sum_row, 0)
        self.times_grid.addWidget(
            label(fmt_duration(total) if any(r["seconds"] is not None for r in rows) else DASH),
            sum_row,
            1,
        )
        self.times_note.setText("Revisão dos cortes e render não entram na medição.")

    def _fill_ai(self, entry: dict) -> None:
        _clear_layout(self.ai_grid)
        _clear_layout(self.attempts_box)
        analysis = entry.get("analise") if isinstance(entry.get("analise"), dict) else None
        cached = bool(analysis and analysis.get("em_cache"))
        a = analysis or {}
        requested = effort_label(a.get("esforco_pedido")) if analysis else DASH
        applied = (
            applied_effort_label(a.get("esforco_aplicado"))
            if analysis and a.get("provedor")
            else DASH
        )
        blocks = int(a.get("blocos") or 0) if analysis else 0
        rows = [
            ("Provedor", str(a.get("provedor") or "") or DASH),
            ("Modelo", str(a.get("modelo") or "") or DASH),
            ("Esforço pedido", DASH if cached else requested),
            ("Esforço aplicado", applied),
            ("Blocos da transcrição", str(blocks) if blocks else DASH),
        ]
        for idx, (key, value) in enumerate(rows):
            self._kv(self.ai_grid, idx, key, value)

        attempts = a.get("tentativas") if isinstance(a.get("tentativas"), list) else []
        if not attempts:
            self.attempts_box.addWidget(
                label(
                    "Nenhuma chamada (resultado em cache)" if cached else DASH,
                    "Muted",
                )
            )
            return
        for item in attempts:
            if not isinstance(item, dict):
                continue
            block = f"bloco {item['bloco']} · " if item.get("bloco") and blocks > 1 else ""
            text = (
                f"{block}{item.get('provedor') or DASH} · {item.get('modelo') or DASH}"
                f" · {fmt_duration(item.get('segundos'))} · {item.get('resultado') or DASH}"
            )
            lbl = label(text, "Muted", wrap=True)
            lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
            self.attempts_box.addWidget(lbl)

    def _fill_settings(self, entry: dict) -> None:
        _clear_layout(self.settings_grid)
        config = entry.get("configuracoes") if isinstance(entry.get("configuracoes"), dict) else {}
        row = 0
        for key, value in config.items():
            if key == run_metrics.LABEL_PROVIDERS:
                continue
            if key == run_metrics.LABEL_EFFORT:
                value = effort_label(value) if value in _EFFORT_LABELS else value
            self._kv(self.settings_grid, row, str(key), str(value) if value != "" else DASH)
            row += 1
        providers = config.get(run_metrics.LABEL_PROVIDERS)
        if isinstance(providers, list) and providers:
            lines = []
            for pos, item in enumerate(providers, start=1):
                if not isinstance(item, dict):
                    continue
                models = [str(m) for m in (item.get("modelos") or [])]
                extra = int(item.get("total_modelos") or len(models)) - len(models)
                tail = f" (+{extra})" if extra > 0 else ""
                lines.append(
                    f"{pos}. {item.get('provedor') or DASH} · "
                    f"{', '.join(models) if models else DASH}{tail}"
                )
            value = "\n".join(lines) or DASH
        else:
            value = DASH
        self._kv(self.settings_grid, row, run_metrics.LABEL_PROVIDERS, value)


class PerformanceView(QWidget):
    """Página Desempenho: lista de execuções + detalhe (somente leitura)."""

    def __init__(self, path_provider=None, parent=None):
        super().__init__(parent)
        # `path_provider()` devolve o caminho do desempenho.jsonl da pasta de saída atual.
        self.path_provider = path_provider
        self.rows: list[PerformanceRow] = []
        self._selected_id: str | None = None

        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        side = QFrame()
        side.setObjectName("ProjectsSide")
        side.setFixedWidth(360)
        side_l = QVBoxLayout(side)
        side_l.setContentsMargins(14, 14, 0, 0)
        side_l.setSpacing(10)

        top = QVBoxLayout()
        top.setContentsMargins(0, 0, 14, 0)
        self.count_label = label("", "Muted")
        top.addWidget(self.count_label)
        side_l.addLayout(top)

        list_scroll = QScrollArea()
        list_scroll.setWidgetResizable(True)
        list_scroll.setFrameShape(QScrollArea.NoFrame)
        list_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_host = QWidget()
        self.list_host.setObjectName("ProjectsSideList")
        self.list_layout = QVBoxLayout(self.list_host)
        self.list_layout.setContentsMargins(0, 0, 0, 12)
        self.list_layout.setSpacing(0)
        list_scroll.setWidget(self.list_host)
        side_l.addWidget(list_scroll, 1)
        root.addWidget(side)

        detail_scroll = QScrollArea()
        detail_scroll.setWidgetResizable(True)
        detail_scroll.setFrameShape(QScrollArea.NoFrame)
        detail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.detail = PerformanceDetail()
        detail_scroll.setWidget(self.detail)
        root.addWidget(detail_scroll, 1)

        self.empty_list: QLabel | None = None
        self.refresh()

    # -- dados
    def history_path(self):
        return self.path_provider() if self.path_provider is not None else None

    def refresh(self) -> None:
        """Relê o histórico e reconstrói a lista, mantendo a seleção quando possível."""
        path = self.history_path()
        entries = run_metrics.load_history(path, limit=MAX_ROWS) if path else []

        while self.list_layout.count():
            item = self.list_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.setParent(None)
                widget.deleteLater()
        self.rows = []

        for entry in entries:
            row = PerformanceRow(entry, parent=self.list_host)
            row.clicked.connect(self._on_row_clicked)
            self.rows.append(row)
            self.list_layout.addWidget(row)

        self.empty_list = label(EMPTY_TEXT, "ListEmpty", wrap=True)
        self.empty_list.setAlignment(Qt.AlignCenter)
        self.empty_list.setVisible(not self.rows)
        self.list_layout.addWidget(self.empty_list)
        self.list_layout.addStretch(1)

        total = len(self.rows)
        self.count_label.setText(
            f"{total} execução" if total == 1 else f"{total} execuções"
        )

        current = next(
            (r for r in self.rows if r.entry.get("run_id") == self._selected_id),
            self.rows[0] if self.rows else None,
        )
        self._select_row(current, force=True)

    def _on_row_clicked(self, row: PerformanceRow) -> None:
        self._select_row(row)

    def _select_row(self, row: PerformanceRow | None, force: bool = False) -> None:
        self._selected_id = str(row.entry.get("run_id") or "") if row else None
        for r in self.rows:
            r.set_selected(r is row)
        if row is None:
            self.detail.show_entry(None, "Nenhuma execução registrada ainda.")
        elif force or self.detail.entry is None or self.detail.entry.get(
            "run_id"
        ) != row.entry.get("run_id"):
            self.detail.show_entry(row.entry)

    def select_index(self, index: int) -> None:
        if 0 <= index < len(self.rows):
            self._select_row(self.rows[index])
