"""Página de resultados: cartões dos cortes e publicação."""

from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from gui.clip_card import ClipCard
from gui.widgets import ElidedLabel, FlowGrid, label
from gui.window.common import PAGE_CONFIG
from utils.report import update_clip_published


class ResultsPageMixin:
    """Página de resultados: cartões dos cortes e publicação."""

    # --- Página de resultados ------------------------------------------
    def _build_results_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Root")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(24, 18, 24, 0)
        outer.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(10)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        self.results_title = label("0 cortes prontos", "PageTitle")
        self.result_count = self.results_title
        titles.addWidget(self.results_title)
        self.result_path = ElidedLabel("", "ClipPath")
        titles.addWidget(self.result_path)
        head.addLayout(titles, 1)
        self.report_button = QPushButton("Abrir relatório")
        self.report_button.setObjectName("Ghost")
        self.report_button.setCursor(Qt.PointingHandCursor)
        self.report_button.clicked.connect(self._open_report)
        head.addWidget(self.report_button)
        self.open_folder_button = QPushButton("Abrir pasta")
        self.open_folder_button.setObjectName("Ghost")
        self.open_folder_button.setCursor(Qt.PointingHandCursor)
        self.open_folder_button.clicked.connect(self._open_output_folder)
        head.addWidget(self.open_folder_button)
        self.new_video_button = QPushButton("Novo vídeo")
        self.new_video_button.setObjectName("Primary")
        self.new_video_button.setCursor(Qt.PointingHandCursor)
        self.new_video_button.clicked.connect(self.start_new_video)
        head.addWidget(self.new_video_button)
        outer.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("Root")
        hl = QVBoxLayout(host)
        hl.setContentsMargins(0, 0, 6, 18)
        hl.setSpacing(12)

        self.results_empty = QFrame()
        self.results_empty.setObjectName("ResultsEmptyBox")
        rel = QVBoxLayout(self.results_empty)
        rel.setContentsMargins(20, 22, 20, 22)
        rel.setSpacing(10)
        self.results_empty_text = label(
            "Nenhum corte atingiu os critérios. Tente “Rigor da IA: Mais cortes” "
            "ou mude a instrução para a IA — a transcrição fica em cache, então a "
            "próxima tentativa é mais rápida.",
            "Muted",
            wrap=True,
        )
        self.results_empty_text.setAlignment(Qt.AlignCenter)
        rel.addWidget(self.results_empty_text)
        retry = QPushButton("Ajustar e tentar de novo")
        retry.setObjectName("Primary")
        retry.setCursor(Qt.PointingHandCursor)
        retry.clicked.connect(lambda: self._show_page(PAGE_CONFIG))
        rr = QHBoxLayout()
        rr.addStretch(1)
        rr.addWidget(retry)
        rr.addStretch(1)
        rel.addLayout(rr)
        self.results_empty.setVisible(False)
        hl.addWidget(self.results_empty)

        self.results_grid = FlowGrid(min_col_width=250)
        hl.addWidget(self.results_grid)
        self.results_log_slot = QVBoxLayout()
        hl.addLayout(self.results_log_slot)
        hl.addStretch(1)
        scroll.setWidget(host)
        outer.addWidget(scroll, 1)
        return page

    def request_clip_thumb(self, button, clip_path: str, label_text: str):
        key = "clip:" + clip_path
        self._thumb_targets.setdefault(key, []).append((button, label_text))
        self.frames.request_clip_thumb(clip_path)

    # ------------------------------------------------------------------
    # Cortes gerados
    # ------------------------------------------------------------------
    def _render_results(self, clips, paths, report_path):
        self.results_grid.clear()
        self.last_clips = list(clips)
        total = len(clips)
        self.results_title.setText(
            f"{total} corte pronto" if total == 1 else f"{total} cortes prontos"
        )
        self.result_path.setText(str(self._result_folder() or report_path or "—"))
        self.results_empty.setVisible(not clips)
        self.results_grid.setVisible(bool(clips))
        for idx, clip in enumerate(clips):
            path = paths[idx] if idx < len(paths) else str(clip.get("file") or "")
            card = ClipCard(clip, path, idx, thumb_requester=self.request_clip_thumb)
            card.posted.connect(self._on_clip_posted)
            card.published_changed.connect(self._on_result_published_changed)
            self.results_grid.add(card)

    def _on_clip_posted(self, path: str, index: int, marked: bool = False):
        n = index + 1
        if not (path and Path(path).is_file()):
            body = (
                "O arquivo deste corte não foi encontrado; envie manualmente. "
                "Nada foi marcado como publicado."
            )
        elif marked:
            body = (
                f"Corte #{n} marcado como publicado. O arquivo está selecionado na "
                "pasta, é só arrastar. Para desfazer: ⋯ → Desmarcar publicado."
            )
        else:
            body = (
                f"O arquivo do corte #{n} está selecionado na pasta, é só arrastar. "
                "Ele continua marcado como publicado."
            )
        self.toast.show_message(
            "Abrimos o YouTube Studio e o TikTok Studio no navegador.", body, icon="↗"
        )

    def _on_result_published_changed(self, index: int, published: bool):
        if self.report_path and Path(self.report_path).exists():
            update_clip_published(self.report_path, index, published)
            self.projects_view.sync_report(self.report_path)

    def _result_folder(self):
        for path in self.clip_paths:
            if path:
                return Path(path).parent
        if self.report_path:
            return Path(self.report_path).parent
        return Path(self.output_dir) if self.output_dir else None

    def _open_report(self):
        if self.report_path and Path(self.report_path).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.report_path)))
        else:
            self._open_output_folder()

    def _open_output_folder(self):
        folder = self._result_folder()
        if folder and Path(folder).exists():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))
