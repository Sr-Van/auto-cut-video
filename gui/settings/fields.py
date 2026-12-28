"""Leitura e gravação dos campos de Ajustes em ProcessingOptions."""

from PySide6.QtCore import Qt

from core.options import ProcessingOptions
from gui.settings.common import _PRESET_EXTRA_FIELDS
from gui.widgets import FontComboBox


class OptionFieldsMixin:
    """Leitura e gravação dos campos de Ajustes em ProcessingOptions."""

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
            self.opencode_enabled.setChecked(options.opencode_enabled)
            self._sync_opencode()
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
        options.opencode_enabled = self.opencode_enabled.isChecked()
        options.ai_reasoning_effort = self.ai_reasoning_effort.currentData() or ""
        options.whisper_model = (
            self.whisper_model.currentData()
            or self.whisper_model.currentText().strip()
            or "turbo"
        )
