"""Painel e diálogo de configurações (vídeo vertical, legendas e IA), persistido via QSettings.

Suporta execução embarcada na navegação principal (`embedded=True`) e uso
como diálogo autônomo (`SettingsDialog(options)`).
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.captions import apply_preset, DEFAULT_PRESET_ID
from core.options import ProcessingOptions
from gui.settings.ai_page import AiPageMixin
from gui.settings.caption_page import CaptionPageMixin
from gui.settings.fields import OptionFieldsMixin
from gui.settings.format_page import FormatPageMixin
from gui.widgets import label, separator, SideNav


class SettingsDialog(
    FormatPageMixin,
    CaptionPageMixin,
    AiPageMixin,
    OptionFieldsMixin,
    QDialog,
):
    """Configurações completas de Vídeo, Legenda e Cortes/IA."""

    options_changed = Signal(object)
    api_keys_changed = Signal()

    def __init__(
        self,
        options: ProcessingOptions,
        parent=None,
        embedded: bool = False,
    ):
        super().__init__(parent)
        self.embedded = bool(embedded)
        if self.embedded:
            self.setWindowFlags(Qt.Widget)
        else:
            self.setWindowTitle("Ajustes")
            self.resize(840, 680)
            self.setMinimumSize(680, 540)

        self.options = options
        self._syncing_preset = False

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- Cabeçalho (apenas quando aberto como diálogo isolado)
        if not self.embedded:
            head = QFrame()
            head.setObjectName("SettingsHead")
            head_layout = QVBoxLayout(head)
            head_layout.setContentsMargins(20, 16, 20, 14)
            head_layout.setSpacing(4)
            head_layout.addWidget(
                label("Ajustes do processamento", "PanelTitle")
            )
            sub = QLabel(
                "Parâmetros de vídeo vertical, estilo de legendas e critérios de corte por IA."
            )
            sub.setObjectName("Faint")
            head_layout.addWidget(sub)
            root.addWidget(head)

        # --- Navegação vertical por intenção (mesma ordem da tela Cortar)
        self._layout_id = options.layout_id
        self.tabs = SideNav(
            [
                ("Formato", None),
                ("Legenda", None),
                ("Cortes", None),
                ("Contas e IA", None),
                None,
                ("Avançado", "vídeo, Whisper"),
            ]
        )

        # --- Corpo rolável
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_format_tab())                         # 0
        # A aba Legenda tem rolagem propria: a previa 9:16 fica fixa ao lado.
        self.stack.addWidget(self._build_caption_tab())                        # 1
        self.stack.addWidget(self._wrap_scroll(self._build_cuts_tab()))        # 2
        self.stack.addWidget(self._wrap_scroll(self._build_ai_tab()))          # 3
        self.stack.addWidget(self._wrap_scroll(self._build_advanced_tab()))    # 4
        self.tabs.changed.connect(self.stack.setCurrentIndex)
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self.tabs)
        body.addWidget(self.stack, 1)
        root.addLayout(body, 1)

        # --- Rodapé
        foot = QFrame()
        foot.setObjectName("Footer")
        foot_layout = QHBoxLayout(foot)
        foot_layout.setContentsMargins(20, 12, 20, 12)

        restore_btn = QPushButton("Restaurar padrões")
        restore_btn.setObjectName("Ghost")
        restore_btn.setCursor(Qt.PointingHandCursor)
        restore_btn.clicked.connect(self._restore_defaults)
        foot_layout.addWidget(restore_btn)
        foot_layout.addStretch(1)

        if self.embedded:
            self.status_hint = label(
                "As alterações são aplicadas e salvas automaticamente.",
                "Faint",
            )
            foot_layout.addWidget(self.status_hint)
        else:
            cancel_btn = QPushButton("Cancelar")
            cancel_btn.setObjectName("Ghost")
            cancel_btn.setCursor(Qt.PointingHandCursor)
            cancel_btn.clicked.connect(self.reject)

            save_btn = QPushButton("Salvar ajustes")
            save_btn.setObjectName("Primary")
            save_btn.setCursor(Qt.PointingHandCursor)
            save_btn.clicked.connect(self.accept)

            foot_layout.addWidget(cancel_btn)
            foot_layout.addWidget(save_btn)

        root.addWidget(foot)

        self._load(options)
        self._connect_live_preview()
        self._refresh_preview()

    PAGE_FORMAT, PAGE_CAPTION, PAGE_CUTS, PAGE_AI, PAGE_ADVANCED = range(5)

    def set_active_tab(self, index: int):
        self.tabs.set_current(index)
        self.stack.setCurrentIndex(index)

    def reload_options(self, options: ProcessingOptions):
        self.options = options
        self._load(options)
        self._refresh_preview(emit_change=False)

    @staticmethod
    def _wrap_scroll(content: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidget(content)
        return scroll

    def set_preview_frame(self, image):
        for widget in (getattr(self, "preview_widget", None), getattr(self, "format_preview", None)):
            if widget is not None:
                widget.set_frame(image)

    def _page(self, title: str, subtitle: str) -> tuple[QWidget, QVBoxLayout]:
        pane = QWidget()
        pane.setObjectName("Root")
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(28, 22, 28, 22)
        layout.setSpacing(14)
        layout.addWidget(label(title, "PageTitle"))
        if subtitle:
            layout.addWidget(label(subtitle, "Faint", wrap=True))
        layout.addWidget(separator())
        return pane, layout

    def _connect_live_preview(self):
        for spin in (
            self.zoom,
            self.blur,
            self.bg_brightness,
            self.crf,
            self.caption_font_size,
            self.caption_highlight_opacity,
            self.caption_box_padding,
            self.caption_corner_radius,
            self.caption_word_spacing,
            self.caption_outline_width,
            self.caption_max_words_per_line,
            self.caption_max_lines,
            self.caption_margin_bottom,
            self.caption_shadow,
            self.caption_upcoming_opacity,
            self.caption_glow_strength,
            self.caption_emphasis_scale,
            self.max_clips,
            self.min_viral_score,
            self.min_clip_duration,
            self.max_clip_duration,
            self.pause_gap,
            self.padding_s,
            self.max_workers,
        ):
            spin.valueChanged.connect(self._refresh_preview)
        for combo in (
            self.resolution,
            self.preset,
            self.encoder,
            self.caption_font,
            self.caption_transcribe_mode,
            self.caption_animation,
            self.caption_karaoke_mode,
            self.caption_layout,
            self.whisper_model,
            self.ai_reasoning_effort,
        ):
            combo.currentIndexChanged.connect(self._refresh_preview)
            if combo.isEditable():
                combo.editTextChanged.connect(self._refresh_preview)
        self.ai_model.changed.connect(self._refresh_preview)
        for color_btn in (
            self.caption_text_color,
            self.caption_highlight_color,
            self.caption_outline_color,
            self.caption_upcoming_color,
            self.caption_glow_color,
            self.caption_emphasis_color,
        ):
            color_btn.changed.connect(self._refresh_preview)
        self.captions_enabled_toggle.toggled.connect(self._refresh_preview)
        self.caption_uppercase.toggled.connect(self._refresh_preview)
        self.audio_normalize.toggled.connect(self._refresh_preview)
        self.review_before_render.toggled.connect(self._refresh_preview)
        self.caption_glow.toggled.connect(self._refresh_preview)
        self.caption_italic.toggled.connect(self._refresh_preview)
        self.caption_emphasis.toggled.connect(self._refresh_preview)
        self.caption_font.highlighted.connect(self._on_caption_font_highlighted)
        self.caption_font.popup_closed.connect(self._restore_font_preview)
        self.layout_text_font.highlighted.connect(
            self._on_layout_font_highlighted
        )
        self.layout_text_font.popup_closed.connect(self._restore_font_preview)

    def _draft_options(self) -> ProcessingOptions:
        draft = ProcessingOptions.from_dict(self.options.to_dict())
        self._write_into(draft)
        return draft

    def _refresh_preview(self, *_args, emit_change: bool = True):
        if self._syncing_preset:
            return
        draft = self._draft_options()
        self._sync_font_samples(draft)
        self._sync_upcoming_mode(draft)
        if hasattr(self, "preview_widget"):
            self.preview_widget.set_options(draft)
        if hasattr(self, "format_preview"):
            self.format_preview.set_options(draft)
        self._update_preset_status(draft)
        if self.embedded and emit_change:
            self._apply()
            self.options_changed.emit(self.options)

    def _restore_defaults(self):
        answer = QMessageBox.question(
            self,
            "Restaurar padrões",
            "Substituir todos os ajustes de vídeo, legenda e IA pelos valores padrão?",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return
        self._load(apply_preset(ProcessingOptions(), DEFAULT_PRESET_ID))
        if getattr(self, "status_hint", None) is not None:
            self.status_hint.setText("Padrões restaurados e salvos.")
        self._refresh_preview()

    def _apply(self):
        self._write_into(self.options)

    def accept(self):
        self._apply()
        self.options_changed.emit(self.options)
        super().accept()
