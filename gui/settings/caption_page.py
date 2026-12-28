"""Ajustes de legenda: formatos, cores, fontes e animação."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.captions import (
    apply_preset,
    detect_active_preset,
    list_available_fonts,
    RECOMMENDED_FONTS,
    VIRAL_PRESETS,
    visible_presets,
)
from core.captions.anims import ANIMATIONS, PHASED, upcoming_mode
from core.captions.fonts import register_bundled_fonts
from core.options import ProcessingOptions
from gui.settings.common import _field_box, ColorButton
from gui.widgets import (
    CollapsibleBox,
    FontComboBox,
    label,
    PhonePreviewWidget,
    PresetGrid,
    separator,
    Switch,
)


class CaptionPageMixin:
    """Ajustes de legenda: formatos, cores, fontes e animação."""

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
