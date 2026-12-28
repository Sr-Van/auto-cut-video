from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core import metrics as run_metrics
from core.options import ProcessingOptions
from gui.controllers.pipeline_controller import PipelineController
from gui.performance_view import PerformanceView
from gui.projects_dialog import ProjectsDialog
from gui.settings_dialog import SettingsDialog
from gui.theme import app_icon, APP_NAME
from gui.thumbnails import FrameLoader
from gui.widgets import Toast
from gui.window.common import PAGE_CONFIG, PAGE_RESULTS, PAGE_RUN, VIDEO_EXTS
from gui.window.config_page import ConfigPageMixin
from gui.window.quick_options import QuickOptionsMixin
from gui.window.results_page import ResultsPageMixin
from gui.window.run_page import RunPageMixin
from gui.window.source_state import SourceStateMixin
from gui.workers import TitleFetcher
from utils.report import load_report


class MainWindow(
    ConfigPageMixin,
    SourceStateMixin,
    QuickOptionsMixin,
    RunPageMixin,
    ResultsPageMixin,
    QMainWindow,
):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(app_icon())
        self.resize(1280, 840)
        self.setMinimumSize(980, 660)
        self.video_path = None
        self.worker = None
        self.clip_paths: list[str] = []
        self.report_path: str | None = None
        self.last_clips: list[dict] = []
        self._syncing_quick = False
        self._run_started = 0.0
        self._step_started: dict[int, float] = {}
        self._active_step = -1
        self._stage_text = ""

        self.frames = FrameLoader(self)
        self.titles = TitleFetcher(self)
        self.titles.fetched.connect(self._on_video_title)
        self._title_url = ""
        # Busca o titulo logo que o link e colado; espera a digitacao parar.
        self._title_debounce = QTimer(self)
        self._title_debounce.setSingleShot(True)
        self._title_debounce.setInterval(400)
        self._title_debounce.timeout.connect(self._prefetch_title)
        self.frames.loaded.connect(self._on_frame_loaded)
        self._thumb_targets: dict[str, list] = {}
        self.controller = PipelineController(self)
        self.settings = self.controller.settings
        self.output_dir = self.controller.load_output_dir()
        self.options = self.controller.load_options()
        self.controller.stage_changed.connect(self.on_stage)
        self.controller.progress.connect(self._on_progress_updated)
        self.controller.message.connect(self.on_log)
        self.controller.finished.connect(self.on_finished)
        self.controller.failed.connect(self.on_failed)
        self.controller.cancelled.connect(self.on_cancelled)
        self.controller.review_requested.connect(self._on_review_requested)

        root = QWidget()
        root.setObjectName("Root")
        if QApplication.instance() is not None and not QApplication.instance().property("theme_applied"):
            from gui.theme import apply_theme
            apply_theme(QApplication.instance())
            QApplication.instance().setProperty("theme_applied", True)

        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        root_layout.addWidget(self._build_header())

        # --- Pilha principal de navegação (Cortar | Projetos | Ajustes)
        self.main_stack = QStackedWidget()
        self.log_box = self._build_log_box()
        self.workspace_view = self._build_workspace_view()
        self.projects_view = ProjectsDialog(self, embedded=True)
        self.projects_view.project_deleted.connect(self._on_project_deleted_in_dialog)
        self.projects_view.clip_published_changed.connect(
            self._on_clip_published_changed_in_dialog
        )

        self.settings_view = SettingsDialog(self.options, self, embedded=True)
        self.settings_view.api_keys_changed.connect(self._refresh_env_status)
        self.settings_view.options_changed.connect(self._on_embedded_settings_changed)

        self.main_stack.addWidget(self.workspace_view)  # 0
        self.main_stack.addWidget(self.projects_view)   # 1
        self.main_stack.addWidget(self.settings_view)   # 2
        self.performance_view = PerformanceView(
            lambda: run_metrics.history_path(self.output_dir)
        )
        self.main_stack.addWidget(self.performance_view)  # 3
        root_layout.addWidget(self.main_stack, 1)

        self.setCentralWidget(root)
        self.toast = Toast(root)

        self._clock = QTimer(self)
        self._clock.setInterval(1000)
        self._clock.timeout.connect(self._tick)

        self._refresh_summary()
        self.setAcceptDrops(True)
        self._install_shortcuts()
        self._refresh_env_status()
        self._update_process_enabled()
        self._show_page(PAGE_CONFIG)

    # ------------------------------------------------------------------
    # Barra superior com navegação integrada
    # ------------------------------------------------------------------
    def _build_header(self) -> QWidget:
        header = QWidget()
        header.setObjectName("Header")
        header.setAttribute(Qt.WA_StyledBackground, True)
        layout = QHBoxLayout(header)
        layout.setContentsMargins(20, 10, 20, 10)
        layout.setSpacing(10)

        mark = QLabel()
        mark.setObjectName("BrandMark")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(28, 28)
        mark.setPixmap(app_icon().pixmap(28, 28))
        mark.setToolTip(APP_NAME)
        layout.addWidget(mark)

        brand = QLabel(APP_NAME)
        brand.setObjectName("Brand")
        layout.addWidget(brand)
        layout.addSpacing(18)

        nav_bar = QFrame()
        nav_bar.setObjectName("NavBar")
        nav_layout = QHBoxLayout(nav_bar)
        nav_layout.setContentsMargins(3, 3, 3, 3)
        nav_layout.setSpacing(2)

        self.nav_group = QButtonGroup(self)
        self.nav_group.setExclusive(True)

        self.workspace_button = QPushButton("Cortar")
        self.projects_button = QPushButton("Projetos")
        self.settings_button = QPushButton("Ajustes")
        self.performance_button = QPushButton("Desempenho")
        for idx, (btn, key) in enumerate(
            (
                (self.workspace_button, "Ctrl+1"),
                (self.projects_button, "Ctrl+2"),
                (self.settings_button, "Ctrl+3"),
                (self.performance_button, "Ctrl+4"),
            )
        ):
            btn.setObjectName("NavTab")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(key)
            self.nav_group.addButton(btn, idx)
            nav_layout.addWidget(btn)
        self.workspace_button.setChecked(True)

        self.nav_group.idToggled.connect(self._on_nav_changed)
        layout.addWidget(nav_bar)
        layout.addStretch(1)

        self.header_status_pill = QPushButton("Pronto")
        self.header_status_pill.setObjectName("StatusPill")
        self.header_status_pill.setProperty("state", "idle")
        self.header_status_pill.setCursor(Qt.PointingHandCursor)
        self.header_status_pill.setToolTip("Ir para a tela Cortar")
        self.header_status_pill.clicked.connect(
            lambda: self.workspace_button.setChecked(True)
        )
        layout.addWidget(self.header_status_pill)
        return header

    def _on_nav_changed(self, index: int, checked: bool):
        if not checked:
            return
        if index == 1:
            self.projects_view.refresh_projects()
        elif index == 2:
            self.settings_view.reload_options(self.options)
        elif index == 3:
            self.performance_view.refresh()
        self.main_stack.setCurrentIndex(index)

    def _set_header_status(self, text: str, state: str = "idle"):
        self.header_status_pill.setText(text)
        self.header_status_pill.setProperty("state", state)
        self.header_status_pill.style().unpolish(self.header_status_pill)
        self.header_status_pill.style().polish(self.header_status_pill)

    # ------------------------------------------------------------------
    # Visão 0: Cortar (configurar -> processando -> resultados)
    # ------------------------------------------------------------------
    def _build_workspace_view(self) -> QWidget:
        self.workspace_stack = QStackedWidget()
        config = QWidget()
        config.setObjectName("Root")
        cl = QVBoxLayout(config)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self._centered_scroll(self._build_config_page(), 1120), 1)
        cl.addWidget(self._build_config_footer())
        self.workspace_stack.addWidget(config)
        self.workspace_stack.addWidget(self._centered_scroll(self._build_run_page(), 960))
        self.workspace_stack.addWidget(self._build_results_page())
        return self.workspace_stack

    @staticmethod
    def _centered_scroll(content: QWidget, max_width: int) -> QScrollArea:
        holder = QWidget()
        holder.setObjectName("Root")
        row = QHBoxLayout(holder)
        row.setContentsMargins(24, 18, 24, 24)
        row.setSpacing(0)
        row.addStretch(1)
        content.setMaximumWidth(max_width)
        row.addWidget(content, 100)
        row.addStretch(1)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(holder)
        return scroll

    def _show_page(self, page: int):
        """Troca o estado da tela Cortar; o log acompanha a pagina visivel."""
        slot = {PAGE_RUN: self.run_log_slot, PAGE_RESULTS: self.results_log_slot}.get(page)
        if slot is not None and self.log_box.parentWidget() is not None:
            slot.addWidget(self.log_box)
        self.workspace_stack.setCurrentIndex(page)

    # --- Arrastar e soltar video na janela
    VIDEO_EXTS = VIDEO_EXTS

    def dragEnterEvent(self, event):  # noqa: N802
        if self.worker is None and self._dropped_video(event):
            self._set_drag_highlight(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):  # noqa: N802
        self._set_drag_highlight(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event):  # noqa: N802
        self._set_drag_highlight(False)
        path = self._dropped_video(event)
        if path and self.worker is None:
            self.workspace_button.setChecked(True)
            self._show_page(PAGE_CONFIG)
            self._set_selected_video(path)
            event.acceptProposedAction()

    def closeEvent(self, event):  # noqa: N802
        if self.worker is not None:
            answer = QMessageBox.question(
                self,
                "Processamento em andamento",
                "Um vídeo ainda está sendo processado. Cancelar e sair?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                event.ignore()
                return
            self.controller.cancel_pipeline()
            wait = getattr(self.worker, "wait", None)
            if callable(wait):
                wait(5000)
        super().closeEvent(event)

    def resizeEvent(self, event):  # noqa: N802
        super().resizeEvent(event)
        if getattr(self, "toast", None) is not None and self.toast.isVisible():
            self.toast._reposition()

    def _run_process_shortcut(self):
        if (
            self.main_stack.currentIndex() == 0
            and self.workspace_stack.currentIndex() == PAGE_CONFIG
            and self.process_button.isEnabled()
        ):
            self.process()

    def _install_shortcuts(self):
        def nav(i):
            btn = self.nav_group.button(i)
            if btn is not None and btn.isEnabled():
                btn.setChecked(True)

        def run_select():
            if self.worker is None:
                self.workspace_button.setChecked(True)
                self._show_page(PAGE_CONFIG)
                self.select_video()

        def run_cancel():
            if self.cancel_button.isEnabled():
                self.cancel_processing()

        bindings = [
            ("Ctrl+Return", self._run_process_shortcut),
            ("Ctrl+Enter", self._run_process_shortcut),
            ("Ctrl+O", run_select),
            ("Escape", run_cancel),
            ("Ctrl+1", lambda: nav(0)),
            ("Ctrl+2", lambda: nav(1)),
            ("Ctrl+3", lambda: nav(2)),
            ("Ctrl+4", lambda: nav(3)),
        ]
        self._shortcuts = []
        for seq, fn in bindings:
            sc = QShortcut(QKeySequence(seq), self)
            sc.activated.connect(fn)
            self._shortcuts.append(sc)

    def _on_embedded_settings_changed(self, updated_options: ProcessingOptions):
        self.options = updated_options
        self._save_options()
        self._refresh_summary()

    def open_settings(self, page: int | None = None):
        self.settings_button.setChecked(True)
        if page is not None:
            self.settings_view.set_active_tab(page)

    def open_projects(self):
        self.projects_button.setChecked(True)

    def _on_project_deleted_in_dialog(self, project_dir: str):
        cur_folder = self._result_folder()
        if (
            cur_folder
            and str(Path(cur_folder).resolve()).lower()
            == str(Path(project_dir).resolve()).lower()
        ):
            self.results_grid.clear()
            self.clip_paths = []
            self.report_path = None
            self.last_clips = []
            if self.workspace_stack.currentIndex() == PAGE_RESULTS:
                self._show_page(PAGE_CONFIG)

    def _on_clip_published_changed_in_dialog(
        self, report_path: str, _clip_idx: int, _published: bool
    ):
        if self.report_path and Path(self.report_path).exists() and report_path:
            if (
                str(Path(self.report_path).resolve()).lower()
                == str(Path(report_path).resolve()).lower()
            ):
                self._render_results(
                    load_report(self.report_path), self.clip_paths, self.report_path
                )

    def _refresh_performance(self) -> None:
        try:
            self.performance_view.refresh()
        except Exception:  # noqa: BLE001 - o historico nunca deve atrapalhar o fim da execucao
            pass
