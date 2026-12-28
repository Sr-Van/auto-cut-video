"""Painel e diálogo de configurações (vídeo vertical, legendas e IA), persistido via QSettings.

Suporta execução embarcada na navegação principal (`embedded=True`) e uso
como diálogo autônomo (`SettingsDialog(options)`).
"""

import re

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtGui import QColor, QFontDatabase
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QFileDialog,
    QMessageBox,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.captions.anims import ANIMATIONS, PHASED, upcoming_mode
from core.captions import (
    PRESETS,
    RECOMMENDED_FONTS,
    DEFAULT_PRESET_ID,
    VIRAL_PRESETS,
    apply_preset,
    detect_active_preset,
    visible_presets,
    list_available_fonts,
)
from core.captions.fonts import register_bundled_fonts
from core.options import ProcessingOptions
from gui import theme
from gui.ai_model_picker import AIModelPicker
from core.layouts import get_layout, visible_layouts
from gui.widgets import (
    CollapsibleBox,
    FontComboBox,
    LayoutGrid,
    PhonePreviewWidget,
    PresetGrid,
    Switch,
    SideNav,
    label,
    separator,
)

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


class _KeyTestSignals(QObject):
    done = Signal(object)


class _KeyTestJob(QRunnable):
    """Testa uma API key fora da thread da interface; emite (ok, provedor, modelos|erro)."""

    def __init__(self, raw_key: str):
        super().__init__()
        self.setAutoDelete(False)
        self.raw_key = raw_key
        self.signals = _KeyTestSignals()

    def run(self):  # noqa: D401 - roda no pool
        from core.providers import check_api_key

        try:
            name, models = check_api_key(self.raw_key)
            result = (True, name, models)
        except Exception as exc:  # noqa: BLE001
            result = (False, "", str(exc))
        self.signals.done.emit(result)


class SettingsDialog(QDialog):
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

    # --- Abas ---------------------------------------------------------
    def _build_video_tab(self) -> QWidget:
        pane = QWidget()
        pane.setObjectName("Root")
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        layout.addWidget(label("Enquadramento vertical", "SectionTitle"))

        grid1 = QGridLayout()
        grid1.setHorizontalSpacing(14)
        grid1.setVerticalSpacing(12)

        self.zoom = QDoubleSpinBox()
        self.zoom.setRange(1.0, 3.0)
        self.zoom.setSingleStep(0.05)
        self.zoom.setDecimals(2)
        grid1.addWidget(_field_box("Zoom do vídeo", self.zoom, "1.0 – 3.0"), 0, 0)

        self.blur = QDoubleSpinBox()
        self.blur.setRange(0.0, 50.0)
        self.blur.setSingleStep(0.5)
        self.blur.setDecimals(1)
        grid1.addWidget(
            _field_box("Desfoque do fundo", self.blur, "0 – 50"), 0, 1
        )

        self.bg_brightness = QDoubleSpinBox()
        self.bg_brightness.setRange(-0.5, 0.5)
        self.bg_brightness.setSingleStep(0.02)
        self.bg_brightness.setDecimals(2)
        grid1.addWidget(
            _field_box("Brilho do fundo", self.bg_brightness, "-0.5 – 0.5"),
            0,
            2,
        )

        self.resolution = QComboBox()
        for res_label, width, height in RESOLUTIONS:
            self.resolution.addItem(res_label, (width, height))
        grid1.addWidget(_field_box("Resolução de saída", self.resolution), 1, 0)

        layout.addLayout(grid1)
        layout.addWidget(separator())
        layout.addWidget(label("Codificação de vídeo", "SectionTitle"))

        grid2 = QGridLayout()
        grid2.setHorizontalSpacing(14)
        grid2.setVerticalSpacing(12)

        self.crf = QSpinBox()
        self.crf.setRange(0, 51)
        grid2.addWidget(
            _field_box("Qualidade (CRF)", self.crf, "0 – 51"), 0, 0
        )

        self.preset = QComboBox()
        self.preset.addItems(
            ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium"]
        )
        grid2.addWidget(_field_box("Preset de CPU", self.preset), 0, 1)

        self.encoder = QComboBox()
        self.encoder.addItems(
            ["auto", "libx264", "h264_nvenc", "h264_qsv", "h264_amf"]
        )
        grid2.addWidget(_field_box("Encoder H.264", self.encoder), 0, 2)

        layout.addLayout(grid2)

        self.audio_normalize = Switch("Normalizar volume (-14 LUFS)")
        layout.addWidget(self.audio_normalize)

        note = label(
            "O modo 'auto' utiliza aceleração por placa de vídeo (NVENC/QSV/AMF) quando disponível "
            "e recorre ao libx264 como fallback. Valores menores de CRF produzem maior qualidade visual.",
            "Note",
            wrap=True,
        )
        layout.addWidget(note)
        layout.addStretch(1)
        return pane

    def _build_caption_tab(self) -> QWidget:
        pane = QWidget()
        pane.setObjectName("Root")
        outer = QHBoxLayout(pane)
        outer.setContentsMargins(20, 18, 8, 18)
        outer.setSpacing(20)

        # --- Coluna principal de controles (rolavel)
        left_holder = QWidget()
        left_holder.setObjectName("Root")
        left = QVBoxLayout(left_holder)
        left.setContentsMargins(0, 0, 8, 0)
        left.setSpacing(12)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(12)
        self.captions_enabled_toggle = Switch("Usar legendas")
        top_bar.addWidget(self.captions_enabled_toggle)
        top_bar.addStretch(1)
        self.preset_status_badge = label("", "MiniPill")
        top_bar.addWidget(self.preset_status_badge)
        left.addLayout(top_bar)

        left.addWidget(separator())
        left.addWidget(label("Estilos prontos", "SectionTitle"))

        self.preset_grid = PresetGrid(visible_presets(), columns=2, parent=pane)
        self.preset_grid.preset_selected.connect(self._on_preset_card_selected)
        left.addWidget(self.preset_grid)

        left.addWidget(separator())

        # --- Seção retrátil: Configurações Avançadas
        self.advanced_box = CollapsibleBox(
            "Configurações Avançadas de Tipografia e Bloco",
            expanded=False,
            parent=pane,
        )

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(10)

        self.caption_font = FontComboBox()
        self._populate_font_combo()
        grid.addWidget(_field_box("Fonte", self.caption_font), 0, 0)

        self.caption_font_size = QSpinBox()
        self.caption_font_size.setRange(24, 320)
        grid.addWidget(
            _field_box("Tamanho (px)", self.caption_font_size, "24 – 320"),
            0,
            1,
        )

        self.caption_text_color = ColorButton()
        grid.addWidget(
            _field_box("Cor do texto base", self.caption_text_color), 1, 0
        )

        self.caption_highlight_color = ColorButton()
        grid.addWidget(
            _field_box("Cor da palavra ativa", self.caption_highlight_color),
            1,
            1,
        )

        self.caption_highlight_opacity = QDoubleSpinBox()
        self.caption_highlight_opacity.setRange(0.0, 1.0)
        self.caption_highlight_opacity.setSingleStep(0.05)
        self.caption_highlight_opacity.setDecimals(2)
        grid.addWidget(
            _field_box(
                "Opacidade da caixa", self.caption_highlight_opacity, "0 – 1"
            ),
            2,
            0,
        )

        self.caption_box_padding = QSpinBox()
        self.caption_box_padding.setRange(0, 60)
        grid.addWidget(
            _field_box("Padding da caixa", self.caption_box_padding), 2, 1
        )

        self.caption_corner_radius = QSpinBox()
        self.caption_corner_radius.setRange(0, 80)
        grid.addWidget(
            _field_box("Arredondamento da caixa", self.caption_corner_radius),
            3,
            0,
        )

        self.caption_word_spacing = QDoubleSpinBox()
        self.caption_word_spacing.setRange(0.5, 3.0)
        self.caption_word_spacing.setSingleStep(0.05)
        self.caption_word_spacing.setDecimals(2)
        grid.addWidget(
            _field_box(
                "Espaço entre palavras", self.caption_word_spacing, "0.5 – 3.0"
            ),
            3,
            1,
        )

        self.caption_outline_color = ColorButton()
        grid.addWidget(
            _field_box("Cor do contorno", self.caption_outline_color), 4, 0
        )

        self.caption_outline_width = QSpinBox()
        self.caption_outline_width.setRange(0, 20)
        grid.addWidget(
            _field_box("Espessura do contorno", self.caption_outline_width, "0 – 20"),
            4,
            1,
        )

        self.caption_max_words_per_line = QSpinBox()
        self.caption_max_words_per_line.setRange(1, 8)
        grid.addWidget(
            _field_box("Palavras por linha", self.caption_max_words_per_line),
            5,
            0,
        )

        self.caption_max_lines = QSpinBox()
        self.caption_max_lines.setRange(1, 3)
        grid.addWidget(_field_box("Máximo de linhas", self.caption_max_lines), 5, 1)

        self.caption_margin_bottom = QSpinBox()
        self.caption_margin_bottom.setRange(0, 1200)
        self.caption_margin_bottom.setSingleStep(10)
        margin_box = _field_box("Margem inferior", self.caption_margin_bottom, "px")
        self.caption_margin_hint = margin_box.hint_label
        grid.addWidget(
            margin_box,
            6,
            0,
        )

        self.caption_transcribe_mode = QComboBox()
        self.caption_transcribe_mode.addItem("Automático · reaproveita", "auto")
        self.caption_transcribe_mode.addItem("Por clipe · mais preciso", "clip")
        self.caption_transcribe_mode.addItem("Completa · mais rápido", "full")
        grid.addWidget(
            _field_box("Modo de transcrição", self.caption_transcribe_mode),
            6,
            1,
        )

        self.caption_animation = QComboBox()
        for anim_id, anim_name in ANIMATIONS:
            self.caption_animation.addItem(anim_name, anim_id)
        grid.addWidget(
            _field_box("Animação de entrada", self.caption_animation), 7, 0
        )

        self.caption_shadow = QSpinBox()
        self.caption_shadow.setRange(0, 12)
        grid.addWidget(_field_box("Sombra", self.caption_shadow, "px"), 7, 1)

        self.caption_karaoke_mode = QComboBox()
        self.caption_karaoke_mode.addItem("Só a palavra ativa", "active")
        self.caption_karaoke_mode.addItem("Karaokê (acende e fica)", "cumulative")
        grid.addWidget(
            _field_box("Destaque da fala", self.caption_karaoke_mode), 8, 0
        )

        self.caption_layout = QComboBox()
        self.caption_layout.addItem("Linhas centralizadas", "line")
        self.caption_layout.addItem("Escada (uma palavra por degrau)", "stairs")
        grid.addWidget(_field_box("Disposição", self.caption_layout), 11, 1)

        self.caption_upcoming_color = ColorButton()
        grid.addWidget(
            _field_box("Cor das palavras futuras", self.caption_upcoming_color),
            8,
            1,
        )

        self.caption_upcoming_opacity = QDoubleSpinBox()
        self.caption_upcoming_opacity.setRange(0.0, 1.0)
        self.caption_upcoming_opacity.setSingleStep(0.05)
        self.caption_upcoming_opacity.setDecimals(2)
        grid.addWidget(
            _field_box(
                "Opacidade das futuras", self.caption_upcoming_opacity, "0 – 1"
            ),
            9,
            0,
        )

        self.caption_glow_color = ColorButton()
        grid.addWidget(_field_box("Cor do glow", self.caption_glow_color), 9, 1)

        self.caption_glow_strength = QSpinBox()
        self.caption_glow_strength.setRange(0, 30)
        grid.addWidget(
            _field_box("Intensidade do glow", self.caption_glow_strength), 10, 0
        )

        self.caption_emphasis_color = ColorButton()
        grid.addWidget(
            _field_box("Cor da palavra-chave", self.caption_emphasis_color), 10, 1
        )

        self.caption_emphasis_scale = QDoubleSpinBox()
        self.caption_emphasis_scale.setRange(0.5, 2.5)
        self.caption_emphasis_scale.setSingleStep(0.05)
        self.caption_emphasis_scale.setDecimals(2)
        grid.addWidget(
            _field_box(
                "Escala da palavra-chave", self.caption_emphasis_scale, "0.5 – 2.5"
            ),
            11,
            0,
        )

        # Atalho para cor + opacidade das palavras futuras: cada formato tem o seu.
        self.caption_upcoming_mode = QComboBox()
        for mode_id, mode_name in (
            ("visible", "Visível, igual às outras"),
            ("gray", "Cinza"),
            ("dim", "Opacidade baixa"),
            ("hidden", "Só aparece quando dita"),
        ):
            self.caption_upcoming_mode.addItem(mode_name, mode_id)
        self.caption_upcoming_mode.activated.connect(self._on_upcoming_mode)
        grid.addWidget(
            _field_box("Palavra ainda não dita", self.caption_upcoming_mode), 12, 0
        )

        self.advanced_box.set_content_layout(grid)

        toggles = QHBoxLayout()
        toggles.setSpacing(20)
        self.caption_uppercase = Switch("Forçar maiúsculas")
        toggles.addWidget(self.caption_uppercase)
        self.caption_glow = Switch("Efeito Glow (halo)")
        toggles.addWidget(self.caption_glow)
        self.caption_italic = Switch("Itálico")
        toggles.addWidget(self.caption_italic)
        self.caption_emphasis = Switch("Destacar palavra-chave")
        toggles.addWidget(self.caption_emphasis)
        toggles.addStretch(1)
        self.advanced_box.set_content_layout(toggles)

        left.addWidget(self.advanced_box)
        left.addStretch(1)
        left_scroll = self._wrap_scroll(left_holder)
        left_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(left_scroll, 1)

        # --- Coluna lateral de prévia 9:16
        preview_box = QFrame()
        preview_box.setObjectName("SettingsPreviewBox")
        preview_layout = QVBoxLayout(preview_box)
        preview_layout.setContentsMargins(12, 12, 12, 12)
        preview_layout.setSpacing(8)
        preview_layout.addWidget(label("Prévia 9:16", "SectionTitle"))
        self.preview_widget = PhonePreviewWidget(
            phone_width=156, in_settings=True
        )
        preview_layout.addWidget(self.preview_widget, 0, Qt.AlignHCenter)
        outer.addWidget(preview_box, 0, Qt.AlignTop)

        return pane

    def _build_format_tab(self) -> QWidget:
        """Formato do short (pre-definido) + itens auxiliares condicionais."""
        pane = QWidget()
        pane.setObjectName("Root")
        outer = QHBoxLayout(pane)
        outer.setContentsMargins(20, 18, 8, 18)
        outer.setSpacing(20)

        holder = QWidget()
        holder.setObjectName("Root")
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(12)

        col.addWidget(label("Formato do short", "SectionTitle"))
        col.addWidget(
            label(
                "Escolha uma vez: todos os próximos cortes saem neste formato.",
                "FieldHint",
                wrap=True,
            )
        )
        self.layout_grid = LayoutGrid(visible_layouts(), columns=2)
        self.layout_grid.layout_selected.connect(self._on_layout_selected)
        col.addWidget(self.layout_grid)
        self.old_layout_note = label("", "FieldHint", wrap=True)
        self.old_layout_note.setVisible(False)
        col.addWidget(self.old_layout_note)

        col.addWidget(label("Itens auxiliares", "SectionTitle"))

        # --- Texto da faixa (so formatos com texto)
        self.text_box = QWidget()
        tgrid = QGridLayout(self.text_box)
        tgrid.setContentsMargins(0, 0, 0, 0)
        tgrid.setHorizontalSpacing(14)
        tgrid.setVerticalSpacing(10)
        self.layout_text_source = QComboBox()
        self.layout_text_source.addItem("Gancho gerado pela IA", "hook")
        self.layout_text_source.addItem("Título do corte", "title")
        self.layout_text_source.addItem("Texto fixo", "custom")
        tgrid.addWidget(_field_box("Texto da faixa", self.layout_text_source), 0, 0)
        self.layout_custom_text = QLineEdit()
        self.layout_custom_text.setPlaceholderText("Ex.: SIGA PARA MAIS CORTES")
        tgrid.addWidget(_field_box("Texto fixo", self.layout_custom_text), 0, 1)
        self.layout_band_color = ColorButton("#D90A0A")
        tgrid.addWidget(_field_box("Cor da faixa", self.layout_band_color), 1, 0)
        self.layout_text_color = ColorButton("#FFFFFF")
        tgrid.addWidget(_field_box("Cor do texto", self.layout_text_color), 1, 1)
        self.layout_text_font = FontComboBox(
            sample_text="Texto da faixa · ABC 123"
        )
        self._populate_font_combo(self.layout_text_font)
        tgrid.addWidget(_field_box("Fonte da faixa", self.layout_text_font), 2, 0)
        switches = QVBoxLayout()
        switches.setSpacing(6)
        self.layout_text_uppercase = Switch("Maiúsculas")
        self.layout_band_border = Switch("Linhas em cima e embaixo")
        switches.addWidget(self.layout_text_uppercase)
        switches.addWidget(self.layout_band_border)
        tgrid.addLayout(switches, 2, 1)
        self.layout_text_size = QSpinBox()
        self.layout_text_size.setRange(30, 220)
        self.layout_text_size.setSingleStep(5)
        self.layout_text_size.setSuffix(" px")
        self.layout_text_size.setToolTip(
            "Tamanho máximo do texto (em px para 1080×1920). Se o texto não "
            "couber, ele diminui sozinho em vez de ser cortado."
        )
        tgrid.addWidget(
            _field_box("Tamanho do texto", self.layout_text_size, "máximo"), 3, 0
        )
        self.layout_text_margin = QSpinBox()
        self.layout_text_margin.setRange(0, 300)
        self.layout_text_margin.setSingleStep(10)
        self.layout_text_margin.setSuffix(" px")
        self.layout_text_margin.setToolTip(
            "Espaço livre em cada lado (em px para 1080 de largura). As linhas "
            "tracejadas na prévia mostram o limite; ~90 px evita as bordas e "
            "os botões do YouTube Shorts."
        )
        tgrid.addWidget(
            _field_box("Margem lateral", self.layout_text_margin, "por lado"), 3, 1
        )
        col.addWidget(self.text_box)

        # --- Imagem auxiliar (so formatos que exigem)
        self.image_box = QWidget()
        irow = QHBoxLayout(self.image_box)
        irow.setContentsMargins(0, 0, 0, 0)
        irow.setSpacing(6)
        self.aux_image_path = QLineEdit()
        self.aux_image_path.setReadOnly(True)
        self.aux_image_path.setObjectName("MonoInput")
        self.aux_image_path.setPlaceholderText("Nenhuma imagem escolhida")
        pick_img = QPushButton("Escolher...")
        pick_img.setObjectName("Ghost")
        pick_img.clicked.connect(self._choose_aux_image)
        clear_img = QPushButton("✕")
        clear_img.setObjectName("IconBtn")
        clear_img.setToolTip("Remover imagem")
        clear_img.clicked.connect(lambda: self._set_aux_path(self.aux_image_path, ""))
        irow.addWidget(self.aux_image_path, 1)
        irow.addWidget(pick_img)
        irow.addWidget(clear_img)
        self.image_field = _field_box("Imagem auxiliar", self.image_box, "PNG ou JPG")
        col.addWidget(self.image_field)

        # --- Musica de fundo (qualquer formato)
        audio_holder = QWidget()
        arow = QHBoxLayout(audio_holder)
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(6)
        self.aux_audio_path = QLineEdit()
        self.aux_audio_path.setReadOnly(True)
        self.aux_audio_path.setObjectName("MonoInput")
        self.aux_audio_path.setPlaceholderText("Sem música")
        pick_audio = QPushButton("Escolher...")
        pick_audio.setObjectName("Ghost")
        pick_audio.clicked.connect(self._choose_aux_audio)
        clear_audio = QPushButton("✕")
        clear_audio.setObjectName("IconBtn")
        clear_audio.setToolTip("Remover música")
        clear_audio.clicked.connect(lambda: self._set_aux_path(self.aux_audio_path, ""))
        self.aux_audio_volume = QSpinBox()
        self.aux_audio_volume.setRange(0, 100)
        self.aux_audio_volume.setSuffix(" %")
        self.aux_audio_volume.setToolTip("Volume da música; ela abaixa sozinha quando alguém fala")
        arow.addWidget(self.aux_audio_path, 1)
        arow.addWidget(pick_audio)
        arow.addWidget(clear_audio)
        arow.addWidget(self.aux_audio_volume)
        col.addWidget(
            _field_box("Música de fundo (opcional)", audio_holder, "abaixa quando há voz")
        )
        col.addStretch(1)

        scroll = self._wrap_scroll(holder)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        preview_box = QFrame()
        preview_box.setObjectName("SettingsPreviewBox")
        pv = QVBoxLayout(preview_box)
        pv.setContentsMargins(12, 12, 12, 12)
        pv.setSpacing(8)
        pv.addWidget(label("Prévia 9:16", "SectionTitle"))
        self.format_preview = PhonePreviewWidget(phone_width=156, in_settings=True)
        pv.addWidget(self.format_preview, 0, Qt.AlignHCenter)
        outer.addWidget(preview_box, 0, Qt.AlignTop)

        self.layout_text_source.currentIndexChanged.connect(self._sync_layout_fields)
        self.layout_text_source.currentIndexChanged.connect(self._refresh_preview)
        self.layout_custom_text.textChanged.connect(self._refresh_preview)
        self.layout_band_color.changed.connect(self._refresh_preview)
        self.layout_text_color.changed.connect(self._refresh_preview)
        self.layout_text_font.currentIndexChanged.connect(self._refresh_preview)
        self.layout_text_uppercase.toggled.connect(self._refresh_preview)
        self.layout_band_border.toggled.connect(self._refresh_preview)
        self.layout_text_size.valueChanged.connect(self._refresh_preview)
        self.layout_text_margin.valueChanged.connect(self._refresh_preview)
        self.aux_audio_volume.valueChanged.connect(self._refresh_preview)
        return pane

    def _on_layout_selected(self, layout_id: str):
        self._layout_id = layout_id
        self._sync_layout_fields()
        self._refresh_preview()

    def _sync_layout_fields(self, *_args):
        layout = get_layout(self._layout_id)
        self.layout_grid.select_layout(layout.id)
        self.old_layout_note.setVisible(layout.hidden)
        if layout.hidden:
            self.old_layout_note.setText(
                f"Você usa o {layout.name}, que saiu da lista. Ele continua valendo "
                "até você escolher outro formato."
            )
        # so o filtro classico usa o zoom geral
        self.zoom.setEnabled(layout.legacy)
        self.zoom.setToolTip(
            "" if layout.legacy else f"O formato '{layout.name}' define o próprio zoom."
        )
        self.text_box.setVisible(layout.has_text)
        self.image_field.setVisible(layout.has_image)
        self.layout_custom_text.setEnabled(
            self.layout_text_source.currentData() == "custom"
        )
        single_slot = len(layout.slots) == 1
        if hasattr(self, "caption_margin_bottom"):
            self.caption_margin_bottom.setEnabled(single_slot)
            if single_slot:
                self.caption_margin_bottom.setToolTip(
                    "Distância da legenda até a borda inferior (em px para 1080×1920)."
                )
            else:
                self.caption_margin_bottom.setToolTip(
                    f"No formato '{layout.name}', a legenda fica ancorada dentro do slot dedicado."
                )
        if getattr(self, "caption_margin_hint", None) is not None:
            self.caption_margin_hint.setText(
                "px" if single_slot else "Fixo pelo formato"
            )

    def _set_aux_path(self, field: QLineEdit, path: str):
        field.setText(path)
        field.setToolTip(path)
        self._refresh_preview()

    def _choose_aux_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Escolher imagem", "", "Imagens (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self._set_aux_path(self.aux_image_path, path)

    def _choose_aux_audio(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Escolher música", "", "Áudio (*.mp3 *.wav *.m4a *.ogg *.aac *.flac)"
        )
        if path:
            self._set_aux_path(self.aux_audio_path, path)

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

    def _build_cuts_tab(self) -> QWidget:
        pane, layout = self._page(
            "Cortes",
            "Quantos cortes gerar, de que tamanho e com que rigor. "
            "Estes valores também aparecem na tela Cortar.",
        )

        grid1 = QGridLayout()
        grid1.setHorizontalSpacing(14)
        grid1.setVerticalSpacing(12)

        self.max_clips = QSpinBox()
        self.max_clips.setRange(1, 50)
        grid1.addWidget(
            _field_box("Quantidade de cortes", self.max_clips, "máximo por vídeo · 1 – 50"), 0, 0
        )

        self.min_viral_score = QSpinBox()
        self.min_viral_score.setRange(1, 10)
        grid1.addWidget(
            _field_box(
                "Rigor da IA (nota mínima)",
                self.min_viral_score,
                "1 – 10 · padrão 8",
            ),
            0,
            1,
        )

        self.min_clip_duration = QSpinBox()
        self.min_clip_duration.setRange(10, 180)
        self.min_clip_duration.setSingleStep(5)
        self.min_clip_duration.setSuffix(" s")
        self.min_clip_duration.valueChanged.connect(
            self._on_min_duration_changed
        )
        grid1.addWidget(
            _field_box("Duração mínima do corte", self.min_clip_duration, "10 – 180s"),
            1,
            0,
        )

        self.max_clip_duration = QSpinBox()
        self.max_clip_duration.setRange(15, 300)
        self.max_clip_duration.setSingleStep(5)
        self.max_clip_duration.setSuffix(" s")
        self.max_clip_duration.valueChanged.connect(
            self._on_max_duration_changed
        )
        grid1.addWidget(
            _field_box("Duração máxima do corte", self.max_clip_duration, "15 – 300s"),
            1,
            1,
        )
        layout.addLayout(grid1)

        self.review_before_render = Switch("Revisar cortes antes de renderizar")
        self.review_before_render.setToolTip(
            "Pausa após a análise de IA para você aprovar cortes e ajustar início/fim antes de renderizar"
        )
        layout.addWidget(self.review_before_render)

        note = label(
            "A IA seleciona trechos independentes que atinjam a nota mínima, até a quantidade escolhida. "
            "Os cortes são ajustados automaticamente em pausas naturais da fala.",
            "Note",
            wrap=True,
        )
        layout.addWidget(note)
        layout.addStretch(1)
        return pane

    def _build_ai_tab(self) -> QWidget:
        pane, layout = self._page(
            "Contas e IA",
            "Qual modelo de IA escolhe os cortes e as chaves de acesso dos provedores.",
        )

        self.ai_model = AIModelPicker()
        layout.addWidget(
            _field_box(
                "Modelo de IA",
                self.ai_model,
                "“Automático” alterna entre provedores e chaves quando um falha (recomendado)",
            )
        )
        self.ai_reasoning_effort = QComboBox()
        for e_label, e_val in (
            ("Padrão do provedor", ""),
            ("Desligado", "off"),
            ("Baixo", "low"),
            ("Médio", "medium"),
            ("Alto", "high"),
        ):
            self.ai_reasoning_effort.addItem(e_label, e_val)
        layout.addWidget(
            _field_box(
                "Esforço de raciocínio",
                self.ai_reasoning_effort,
                "padrão do provedor",
            )
        )
        layout.addWidget(separator())
        layout.addWidget(label("Chaves de API (.env)", "SectionTitle"))

        self.api_keys_list = QListWidget()
        self.api_keys_list.setMaximumHeight(120)
        self.api_keys_list.setToolTip("Chaves de API configuradas localmente no arquivo .env")
        layout.addWidget(self.api_keys_list)

        key_row = QHBoxLayout()
        key_row.setSpacing(8)
        self.api_key_input = QLineEdit()
        self.api_key_input.setEchoMode(QLineEdit.Password)
        self.api_key_input.setPlaceholderText(
            "Cole uma chave (AIza..., gsk_..., sk-or-..., csk-..., sk-... do DeepSeek) ou provedor:chave"
        )
        key_row.addWidget(self.api_key_input, 1)

        self.add_api_key_btn = QPushButton("Adicionar")
        self.add_api_key_btn.setProperty("variant", "secondary")
        self.add_api_key_btn.setCursor(Qt.PointingHandCursor)
        self.add_api_key_btn.clicked.connect(self._on_add_api_key)
        key_row.addWidget(self.add_api_key_btn)

        self.test_api_key_btn = QPushButton("Testar")
        self.test_api_key_btn.setProperty("variant", "ghost")
        self.test_api_key_btn.setCursor(Qt.PointingHandCursor)
        self.test_api_key_btn.clicked.connect(self._on_test_api_key)
        key_row.addWidget(self.test_api_key_btn)

        self.remove_api_key_btn = QPushButton("Remover")
        self.remove_api_key_btn.setProperty("variant", "ghost")
        self.remove_api_key_btn.setCursor(Qt.PointingHandCursor)
        self.remove_api_key_btn.clicked.connect(self._on_remove_api_key)
        key_row.addWidget(self.remove_api_key_btn)
        layout.addLayout(key_row)

        self.api_key_status = label("", "Muted", wrap=True)
        layout.addWidget(self.api_key_status)
        self._refresh_api_keys_list()
        layout.addStretch(1)
        return pane

    def _build_advanced_tab(self) -> QWidget:
        pane, layout = self._page(
            "Avançado",
            "Ajustes técnicos de transcrição, recorte e vídeo. Os padrões funcionam bem na maioria dos casos.",
        )
        layout.addWidget(label("Transcrição e recorte", "SectionTitle"))

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(12)

        self.whisper_model = QComboBox()
        for w_label, w_val in (
            ("turbo · rápido e preciso (recomendado)", "turbo"),
            ("large · máxima precisão, mais lento", "large"),
            ("medium · equilibrado", "medium"),
            ("small · leve", "small"),
            ("base · muito leve", "base"),
            ("tiny · ultra rápido", "tiny"),
        ):
            self.whisper_model.addItem(w_label, w_val)
        grid.addWidget(
            _field_box("Modelo de transcrição (Whisper)", self.whisper_model), 0, 0
        )

        self.pause_gap = QDoubleSpinBox()
        self.pause_gap.setRange(0.2, 10.0)
        self.pause_gap.setSingleStep(0.1)
        self.pause_gap.setDecimals(1)
        grid.addWidget(
            _field_box("Pausa natural para corte", self.pause_gap, "0.2 – 10s"),
            0,
            1,
        )

        self.padding_s = QDoubleSpinBox()
        self.padding_s.setRange(0.0, 30.0)
        self.padding_s.setSingleStep(0.5)
        self.padding_s.setDecimals(1)
        grid.addWidget(
            _field_box("Margem de segurança (padding)", self.padding_s, "0 – 30s"),
            1,
            0,
        )

        self.max_workers = QSpinBox()
        self.max_workers.setRange(1, 8)
        grid.addWidget(
            _field_box("Renderizações em paralelo", self.max_workers, "1 – 8"),
            1,
            1,
        )
        layout.addLayout(grid)
        layout.addWidget(separator())

        video = self._build_video_tab()
        video.layout().setContentsMargins(0, 0, 0, 0)
        layout.addWidget(video)
        layout.addStretch(1)
        return pane

    def _refresh_api_keys_list(self) -> None:
        from core import config as core_config

        self.api_keys_list.clear()
        for raw_key in core_config.API_KEYS:
            self.api_keys_list.addItem(core_config.mask_api_key(raw_key))
        has_keys = bool(core_config.API_KEYS)
        self.remove_api_key_btn.setEnabled(has_keys)
        if not has_keys:
            self.api_key_status.setText("Nenhuma chave configurada. Adicione uma acima para usar a IA.")

    def _on_add_api_key(self) -> None:
        from core import config as core_config

        raw = self.api_key_input.text().strip()
        if not raw:
            self.api_key_status.setText("Cole uma chave de API antes de adicionar.")
            return
        prov, _clean = core_config.detect_provider(raw)
        updated = list(core_config.API_KEYS)
        if raw not in updated:
            updated.append(raw)
        core_config.save_api_keys(updated)
        self.api_key_input.clear()
        self._refresh_api_keys_list()
        self.ai_model.set_keys()
        prov_name = core_config.PROVIDERS_CATALOG.get(prov, {}).get("name", prov)
        self.api_key_status.setText(f"Chave {prov_name} salva no .env e ativada.")
        self.api_keys_changed.emit()

    def _on_remove_api_key(self) -> None:
        from core import config as core_config

        row = self.api_keys_list.currentRow()
        if row < 0 or row >= len(core_config.API_KEYS):
            self.api_key_status.setText("Selecione uma chave na lista para remover.")
            return
        updated = list(core_config.API_KEYS)
        updated.pop(row)
        core_config.save_api_keys(updated)
        self._refresh_api_keys_list()
        self.ai_model.set_keys()
        self.api_key_status.setText("Chave removida do .env.")
        self.api_keys_changed.emit()

    def _on_test_api_key(self) -> None:
        from core import config as core_config

        raw = self.api_key_input.text().strip()
        if not raw:
            row = self.api_keys_list.currentRow()
            if 0 <= row < len(core_config.API_KEYS):
                raw = core_config.API_KEYS[row]
            elif core_config.API_KEYS:
                raw = core_config.API_KEYS[0]
        if not raw:
            self.api_key_status.setText("Informe ou selecione uma chave para testar.")
            return

        self.test_api_key_btn.setEnabled(False)
        self.api_key_status.setText("Testando conexão com o provedor...")
        # a consulta vai a rede (ate 10 s): roda fora da thread da interface
        self._key_test_job = _KeyTestJob(raw)
        self._key_test_job.signals.done.connect(self._on_api_key_tested)
        QThreadPool.globalInstance().start(self._key_test_job)

    def _on_api_key_tested(self, result) -> None:
        self._key_test_job = None
        self.test_api_key_btn.setEnabled(True)
        ok, name, payload = result
        if not ok:
            self.api_key_status.setText(f"Falha ao testar chave: {payload}")
        elif payload:
            self.api_key_status.setText(
                f"Conexão OK ({name}): {len(payload)} modelo(s) disponível(is)."
            )
        else:
            self.api_key_status.setText(
                f"Chave {name} aceita, mas sem modelos ativos. Verifique permissão/cota."
            )

    def _on_min_duration_changed(self, value: int):
        if (
            hasattr(self, "max_clip_duration")
            and value > self.max_clip_duration.value()
        ):
            self.max_clip_duration.setValue(value)

    def _on_max_duration_changed(self, value: int):
        if (
            hasattr(self, "min_clip_duration")
            and value < self.min_clip_duration.value()
        ):
            self.min_clip_duration.setValue(value)

    def _populate_font_combo(self, combo=None):
        combo = combo if combo is not None else self.caption_font
        qt_families = [
            f.strip()
            for f in QFontDatabase.families()
            if f and not f.startswith("@")
        ]
        qt_lower = {f.lower() for f in qt_families}
        bundled_required = {
            "poppins",
            "montserrat",
            "inter",
            "lato",
            "fira sans",
            "bebas neue",
            "eb garamond",
            "bodoni moda",
        }
        if not bundled_required <= qt_lower:
            if register_bundled_fonts() > 0:
                qt_families = [
                    f.strip()
                    for f in QFontDatabase.families()
                    if f and not f.startswith("@")
                ]

        discovered = list_available_fonts()
        seen: set[str] = set()
        recommended: list[str] = []
        system_fonts: list[str] = []

        qt_lookup = {f.lower(): f for f in qt_families}
        disc_lookup = {f.lower(): f for f in discovered}

        for name in RECOMMENDED_FONTS:
            key = name.lower()
            if key in qt_lookup or key in disc_lookup:
                seen.add(key)
                recommended.append(name)

        if not recommended:
            for name in RECOMMENDED_FONTS[:6]:
                seen.add(name.lower())
                recommended.append(name)

        merged_system = sorted(
            set(qt_families) | set(discovered), key=str.casefold
        )
        for name in merged_system:
            key = name.lower()
            if key and key not in seen:
                seen.add(key)
                system_fonts.append(name)

        combo.clear()
        if isinstance(combo, FontComboBox):
            combo.add_section_header("Recomendadas", accent=True)
        for name in recommended:
            combo.addItem(name, name)
        if system_fonts:
            if isinstance(combo, FontComboBox):
                combo.add_section_header("Outras fontes do sistema", accent=False)
            else:
                combo.insertSeparator(combo.count())
            for name in system_fonts:
                combo.addItem(name, name)
        if isinstance(combo, FontComboBox):
            combo.select_first_font()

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

    def _on_caption_font_highlighted(self, index: int):
        if not self.caption_font.view().isVisible():
            return
        font_name = self.caption_font.itemData(index)
        if not font_name or not hasattr(self, "preview_widget"):
            return
        draft = self._draft_options()
        draft.caption_font = str(font_name)
        self.preview_widget.set_options(draft)

    def _on_layout_font_highlighted(self, index: int):
        if not self.layout_text_font.view().isVisible():
            return
        font_name = self.layout_text_font.itemData(index)
        if not font_name or not hasattr(self, "format_preview"):
            return
        draft = self._draft_options()
        draft.layout_text_font = str(font_name)
        self.format_preview.set_options(draft)

    def _restore_font_preview(self):
        draft = self._draft_options()
        if hasattr(self, "preview_widget"):
            self.preview_widget.set_options(draft)
        if hasattr(self, "format_preview"):
            self.format_preview.set_options(draft)

    def _sync_font_samples(self, options: ProcessingOptions):
        if isinstance(self.caption_font, FontComboBox):
            self.caption_font.set_uppercase(bool(options.caption_uppercase))
            self.caption_font.set_italic(bool(options.caption_italic))
        if isinstance(self.layout_text_font, FontComboBox):
            self.layout_text_font.set_uppercase(
                bool(options.layout_text_uppercase)
            )

    def _on_upcoming_mode(self, _index: int):
        mode = self.caption_upcoming_mode.currentData()
        color, opacity = {
            "visible": (self.caption_text_color.color(), 1.0),
            "gray": ("#B4B4B4", 1.0),
            "dim": ("#9AA0AA", 0.65),
            "hidden": (self.caption_text_color.color(), 0.0),
        }[mode]
        self._syncing_preset = True
        try:
            self.caption_upcoming_color.set_color(color)
            self.caption_upcoming_opacity.setValue(opacity)
        finally:
            self._syncing_preset = False
        self._refresh_preview()

    def _sync_upcoming_mode(self, options: ProcessingOptions):
        """So vale onde o render usa: animacoes por palavra e karaoke em linhas."""
        self.caption_upcoming_mode.setCurrentIndex(
            max(0, self.caption_upcoming_mode.findData(upcoming_mode(options)))
        )
        self.caption_upcoming_mode.setEnabled(
            options.caption_animation in PHASED
            or (
                options.caption_karaoke_mode == "cumulative"
                and options.caption_animation != "rise"
            )
        )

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

    def _update_preset_status(self, options: ProcessingOptions):
        active_id = detect_active_preset(options)
        if hasattr(self, "preset_grid"):
            self.preset_grid.select_preset(active_id)
        if hasattr(self, "preset_status_badge"):
            if active_id and active_id in VIRAL_PRESETS:
                self.preset_status_badge.setText(
                    f"Preset: {VIRAL_PRESETS[active_id].name}"
                )
            else:
                self.preset_status_badge.setText("Personalizado (Custom)")

    def _on_preset_card_selected(self, preset_id: str):
        draft = self._draft_options()
        apply_preset(draft, preset_id)
        draft.captions_enabled = True
        self._syncing_preset = True
        try:
            self._load_caption_fields(draft)
        finally:
            self._syncing_preset = False
        self._refresh_preview()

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

    def _load_caption_fields(self, options: ProcessingOptions):
        # campos do formato sem controle proprio na tela: viajam junto
        self._preset_extras = {
            name: getattr(options, name) for name in _PRESET_EXTRA_FIELDS
        }
        self.captions_enabled_toggle.setChecked(options.captions_enabled)
        font_name = (options.caption_font or "Arial").strip()
        if isinstance(self.caption_font, FontComboBox):
            font_idx = self.caption_font.ensure_font(font_name)
        else:
            font_idx = self.caption_font.findText(font_name, Qt.MatchFixedString)
            if font_idx < 0:
                self.caption_font.insertItem(0, font_name, font_name)
                font_idx = 0
        self.caption_font.setCurrentIndex(font_idx)
        self.caption_font_size.setValue(options.caption_font_size)
        self.caption_text_color.set_color(options.caption_text_color)
        self.caption_highlight_color.set_color(options.caption_highlight_color)
        self.caption_highlight_opacity.setValue(
            options.caption_highlight_opacity
        )
        self.caption_box_padding.setValue(options.caption_box_padding)
        self.caption_corner_radius.setValue(options.caption_corner_radius)
        self.caption_word_spacing.setValue(options.caption_word_spacing)
        self.caption_outline_color.set_color(options.caption_outline_color)
        self.caption_outline_width.setValue(options.caption_outline_width)
        self.caption_max_words_per_line.setValue(
            options.caption_max_words_per_line
        )
        self.caption_max_lines.setValue(options.caption_max_lines)
        self.caption_margin_bottom.setValue(options.caption_margin_bottom)
        self.caption_uppercase.setChecked(options.caption_uppercase)
        self.caption_glow.setChecked(
            bool(getattr(options, "caption_glow", False))
        )

        mode = options.caption_transcribe_mode or "auto"
        for idx in range(self.caption_transcribe_mode.count()):
            if self.caption_transcribe_mode.itemData(idx) == mode:
                self.caption_transcribe_mode.setCurrentIndex(idx)
                break

        anim = options.caption_animation or "pop"
        if anim == "rise_swing":
            anim = "rise"
        for idx in range(self.caption_animation.count()):
            if self.caption_animation.itemData(idx) == anim:
                self.caption_animation.setCurrentIndex(idx)
                break

        self.caption_italic.setChecked(bool(options.caption_italic))
        self.caption_shadow.setValue(int(options.caption_shadow))
        idx = self.caption_karaoke_mode.findData(options.caption_karaoke_mode)
        self.caption_karaoke_mode.setCurrentIndex(max(0, idx))
        idx = self.caption_layout.findData(options.caption_layout)
        self.caption_layout.setCurrentIndex(max(0, idx))
        self.caption_upcoming_color.set_color(options.caption_upcoming_color)
        self.caption_upcoming_opacity.setValue(options.caption_upcoming_opacity)
        self.caption_glow_color.set_color(options.caption_glow_color)
        self.caption_glow_strength.setValue(int(options.caption_glow_strength))
        self.caption_emphasis.setChecked(bool(options.caption_emphasis))
        self.caption_emphasis_color.set_color(options.caption_emphasis_color)
        self.caption_emphasis_scale.setValue(options.caption_emphasis_scale)

    def _load(self, options: ProcessingOptions):
        self._syncing_preset = True
        try:
            self.zoom.setValue(options.zoom)
            self.blur.setValue(options.blur_sigma)
            self.bg_brightness.setValue(options.bg_brightness)
            self.crf.setValue(options.crf)
            self.preset.setCurrentText(options.preset)
            self.encoder.setCurrentText(options.encoder or "auto")
            self.audio_normalize.setChecked(
                bool(getattr(options, "audio_normalize", True))
            )
            self.review_before_render.setChecked(
                bool(getattr(options, "review_before_render", False))
            )
            for index in range(self.resolution.count()):
                width, height = self.resolution.itemData(index)
                if (width, height) == (options.width, options.height):
                    self.resolution.setCurrentIndex(index)
                    break

            self._load_caption_fields(options)

            self._layout_id = options.layout_id
            idx = self.layout_text_source.findData(options.layout_text_source)
            self.layout_text_source.setCurrentIndex(max(0, idx))
            self.layout_custom_text.setText(options.layout_custom_text)
            self.layout_band_color.set_color(options.layout_band_color)
            self.layout_text_color.set_color(options.layout_text_color)
            fidx = self.layout_text_font.findData(options.layout_text_font)
            if fidx < 0:
                self.layout_text_font.addItem(options.layout_text_font, options.layout_text_font)
                fidx = self.layout_text_font.count() - 1
            self.layout_text_font.setCurrentIndex(fidx)
            self.layout_text_uppercase.setChecked(options.layout_text_uppercase)
            self.layout_band_border.setChecked(options.layout_band_border)
            self.layout_text_size.setValue(int(options.layout_text_size))
            self.layout_text_margin.setValue(int(options.layout_text_margin))
            self.aux_image_path.setText(options.aux_image_path)
            self.aux_audio_path.setText(options.aux_audio_path)
            self.aux_audio_volume.setValue(int(round(options.aux_audio_volume * 100)))
            self._sync_layout_fields()

            self.max_clips.setValue(options.max_clips)
            self.min_viral_score.setValue(options.min_viral_score)
            self.min_clip_duration.setValue(options.min_clip_duration)
            self.max_clip_duration.setValue(
                max(options.min_clip_duration, options.max_clip_duration)
            )
            self.pause_gap.setValue(options.pause_gap)
            self.padding_s.setValue(options.padding_s)
            self.max_workers.setValue(options.max_workers)

            self.ai_model.set_value(options.ai_model)
            e_idx = self.ai_reasoning_effort.findData(options.ai_reasoning_effort)
            self.ai_reasoning_effort.setCurrentIndex(max(0, e_idx))
            w_model = (options.whisper_model or "turbo").strip()
            w_found = False
            for idx in range(self.whisper_model.count()):
                if self.whisper_model.itemData(idx) == w_model:
                    self.whisper_model.setCurrentIndex(idx)
                    w_found = True
                    break
            if not w_found:
                self.whisper_model.insertItem(0, w_model, w_model)
                self.whisper_model.setCurrentIndex(0)
        finally:
            self._syncing_preset = False
        self._sync_font_samples(options)
        self._update_preset_status(options)

    def _write_into(self, options: ProcessingOptions):
        options.zoom = self.zoom.value()
        options.blur_sigma = self.blur.value()
        options.bg_brightness = self.bg_brightness.value()
        options.crf = self.crf.value()
        options.preset = self.preset.currentText()
        options.encoder = (
            ""
            if self.encoder.currentText() == "auto"
            else self.encoder.currentText()
        )
        options.audio_normalize = self.audio_normalize.isChecked()
        options.review_before_render = self.review_before_render.isChecked()
        res_data = self.resolution.currentData()
        if res_data:
            options.width, options.height = res_data

        options.captions_enabled = self.captions_enabled_toggle.isChecked()
        options.caption_font = (
            self.caption_font.currentData()
            or self.caption_font.currentText().strip()
            or "Arial"
        )
        for name, value in self._preset_extras.items():
            setattr(options, name, value)
        options.caption_font_size = self.caption_font_size.value()
        options.caption_text_color = self.caption_text_color.color()
        options.caption_highlight_color = self.caption_highlight_color.color()
        options.caption_highlight_opacity = (
            self.caption_highlight_opacity.value()
        )
        options.caption_box_padding = self.caption_box_padding.value()
        options.caption_corner_radius = self.caption_corner_radius.value()
        options.caption_word_spacing = self.caption_word_spacing.value()
        options.caption_outline_color = self.caption_outline_color.color()
        options.caption_outline_width = self.caption_outline_width.value()
        options.caption_max_words_per_line = (
            self.caption_max_words_per_line.value()
        )
        options.caption_max_lines = self.caption_max_lines.value()
        options.caption_margin_bottom = self.caption_margin_bottom.value()
        options.caption_uppercase = self.caption_uppercase.isChecked()
        options.caption_glow = self.caption_glow.isChecked()
        options.caption_italic = self.caption_italic.isChecked()
        options.caption_shadow = self.caption_shadow.value()
        options.caption_karaoke_mode = (
            self.caption_karaoke_mode.currentData() or "active"
        )
        options.caption_layout = self.caption_layout.currentData() or "line"
        options.caption_upcoming_color = self.caption_upcoming_color.color()
        options.caption_upcoming_opacity = self.caption_upcoming_opacity.value()
        options.caption_glow_color = self.caption_glow_color.color()
        options.caption_glow_strength = self.caption_glow_strength.value()
        options.caption_emphasis = self.caption_emphasis.isChecked()
        options.caption_emphasis_color = self.caption_emphasis_color.color()
        options.caption_emphasis_scale = self.caption_emphasis_scale.value()
        options.caption_transcribe_mode = (
            self.caption_transcribe_mode.currentData()
            or self.caption_transcribe_mode.currentText()
        )
        options.caption_animation = (
            self.caption_animation.currentData()
            or self.caption_animation.currentText()
            or "pop"
        )
        options.layout_id = self._layout_id
        options.layout_text_source = self.layout_text_source.currentData() or "hook"
        options.layout_custom_text = self.layout_custom_text.text().strip()
        options.layout_band_color = self.layout_band_color.color()
        options.layout_text_color = self.layout_text_color.color()
        options.layout_text_font = self.layout_text_font.currentData() or "Impact"
        options.layout_text_uppercase = self.layout_text_uppercase.isChecked()
        options.layout_band_border = self.layout_band_border.isChecked()
        options.layout_text_size = self.layout_text_size.value()
        options.layout_text_margin = self.layout_text_margin.value()
        options.aux_image_path = self.aux_image_path.text().strip()
        options.aux_audio_path = self.aux_audio_path.text().strip()
        options.aux_audio_volume = self.aux_audio_volume.value() / 100.0
        options.max_clips = self.max_clips.value()
        options.min_viral_score = self.min_viral_score.value()
        options.min_clip_duration = self.min_clip_duration.value()
        options.max_clip_duration = max(
            options.min_clip_duration, self.max_clip_duration.value()
        )
        options.pause_gap = self.pause_gap.value()
        options.padding_s = self.padding_s.value()
        options.max_workers = self.max_workers.value()
        options.ai_model = self.ai_model.value()
        options.ai_reasoning_effort = self.ai_reasoning_effort.currentData() or ""
        options.whisper_model = (
            self.whisper_model.currentData()
            or self.whisper_model.currentText().strip()
            or "turbo"
        )

    def _apply(self):
        self._write_into(self.options)

    def accept(self):
        self._apply()
        self.options_changed.emit(self.options)
        super().accept()
