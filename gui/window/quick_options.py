"""Opções rápidas da página "Novo corte" e o resumo delas."""

from core.captions.presets import (
    apply_preset,
    detect_active_preset,
    replacement_for,
    VIRAL_PRESETS,
    visible_presets,
)
from core.layouts import (
    get_layout,
    layout_replacement_for,
    LAYOUTS,
    missing_requirements,
)
from gui.window.common import (
    _plural,
    DURATION_CHOICES,
    QUICK_PRESETS_SHOWN,
    RIGOR_CHOICES,
)


class QuickOptionsMixin:
    """Opções rápidas da página "Novo corte" e o resumo delas."""

    # ------------------------------------------------------------------
    # Controles rápidos
    # ------------------------------------------------------------------
    def on_captions_toggled(self, checked: bool):
        if self._syncing_quick:
            return
        self.options.captions_enabled = bool(checked)
        self._save_options()
        self._refresh_summary()

    def on_review_toggled(self, checked: bool):
        if self._syncing_quick:
            return
        self.options.review_before_render = bool(checked)
        self._save_options()
        self._refresh_summary()

    def _replace_old_preset(self):
        newer = replacement_for(detect_active_preset(self.options))
        if newer is not None:
            self.select_quick_preset(newer.id)

    def select_quick_preset(self, preset_id: str):
        if preset_id not in VIRAL_PRESETS:
            return
        apply_preset(self.options, preset_id)
        self._save_options()
        self._refresh_summary()

    def _replace_old_format(self):
        newer = layout_replacement_for(self.options.layout_id)
        if newer is not None:
            self._on_format_clicked(newer.id)

    def _on_format_clicked(self, layout_id: str):
        if self._syncing_quick or layout_id not in LAYOUTS:
            return
        self.options.layout_id = layout_id
        self._save_options()
        self._refresh_summary()

    def _on_duration_choice(self, index: int):
        if self._syncing_quick or not (0 <= index < len(DURATION_CHOICES)):
            return
        _name, lo, hi = DURATION_CHOICES[index]
        self.options.min_clip_duration = lo
        self.options.max_clip_duration = hi
        self._save_options()
        self._refresh_summary()

    def _on_rigor_choice(self, index: int):
        if self._syncing_quick or not (0 <= index < len(RIGOR_CHOICES)):
            return
        self.options.min_viral_score = RIGOR_CHOICES[index][1]
        self._save_options()
        self._refresh_summary()

    def _on_quick_params_changed(self, *_args):
        if self._syncing_quick:
            return
        self.options.max_clips = self.quick_max_clips.value()
        self._save_options()
        self._refresh_summary()

    def _toggle_focus_input(self):
        show = self.focus_input.isHidden()
        self.focus_input.setVisible(show)
        if show:
            self.focus_input.setFocus()
        self._sync_focus_toggle()

    def _sync_focus_toggle(self):
        text = self.focus_input.toPlainText().strip()
        self.focus_toggle.setToolTip(text or "Diga à IA que tipo de momento procurar")
        if not self.focus_input.isHidden():
            self.focus_toggle.setText("− Ocultar instrução para a IA")
        elif text:
            self.focus_toggle.setText("✎ Instrução para a IA (ativa)")
        else:
            self.focus_toggle.setText("+ Instrução para a IA (opcional)")

    def _on_focus_edited(self):
        self.options.focus_instruction = self.focus_input.toPlainText().strip()
        self._save_options()
        if self.focus_input.isHidden():
            self._sync_focus_toggle()

    def _save_options(self):
        self.controller.save_options(self.options)

    def _refresh_summary(self):
        o = self.options
        active_preset_id = detect_active_preset(o)
        is_preset = active_preset_id in VIRAL_PRESETS
        preset_name = VIRAL_PRESETS[active_preset_id].name if is_preset else None
        layout_name = get_layout(o.layout_id).name
        caption_txt = (preset_name or "legenda personalizada") if o.captions_enabled else "sem legenda"
        ai_txt = "IA automática" if not o.ai_model else f"IA {o.ai_model.split(':', 1)[-1]}"
        self.config_summary.setText(
            f"{_plural(o.max_clips, 'corte', 'cortes')} · {layout_name} · {caption_txt} · "
            f"{o.width}×{o.height} · Whisper {o.whisper_model} · {ai_txt} —"
        )

        # Estilos visiveis: garante que o estilo em uso aparece na faixa.
        if is_preset and active_preset_id not in self._shown_presets:
            shown = list(visible_presets())[: QUICK_PRESETS_SHOWN - 1] + [active_preset_id]
            self._build_preset_strip(shown)

        newer = replacement_for(active_preset_id)
        self.replace_preset_row.setVisible(newer is not None)
        if newer is not None:
            self.replace_preset_note.setText(f"{preset_name} tem uma versão nova.")
            self.replace_preset_button.setText(f"Trocar por {newer.name}")

        new_format = layout_replacement_for(o.layout_id)
        self.replace_format_row.setVisible(new_format is not None)
        if new_format is not None:
            self.replace_format_note.setText(
                f"{layout_name} saiu da lista, mas continua valendo para você."
            )
            self.replace_format_button.setText(f"Trocar por {new_format.name}")
            self.replace_format_button.setToolTip(
                f"Depois da troca, {layout_name} não aparece mais como opção."
            )

        self._syncing_quick = True
        try:
            self.captions_checkbox.setChecked(o.captions_enabled)
            self.review_checkbox.setChecked(o.review_before_render)
            self.quick_max_clips.setValue(o.max_clips)
            for lid, card in self.format_cards.items():
                card.set_selected(lid == o.layout_id)
            for pid, card in self.preset_cards.items():
                card.set_selected(pid == active_preset_id)

            d_idx = next(
                (i for i, (_n, lo, hi) in enumerate(DURATION_CHOICES)
                 if lo == o.min_clip_duration and hi == o.max_clip_duration),
                -1,
            )
            if d_idx >= 0:
                self.duration_seg.set_current(d_idx)
                self.duration_hint.setText(f"{o.min_clip_duration}–{o.max_clip_duration}s por corte")
            else:
                self.duration_seg.clear_selection()
                self.duration_hint.setText(
                    f"Atual: {o.min_clip_duration}–{o.max_clip_duration}s (personalizado)"
                )


            r_idx = next(
                (i for i, (_n, score) in enumerate(RIGOR_CHOICES) if score == o.min_viral_score),
                -1,
            )
            if r_idx >= 0:
                self.rigor_seg.set_current(r_idx)
            else:
                self.rigor_seg.clear_selection()
                self.rigor_hint.setText(f"Atual: nota mínima {o.min_viral_score} (personalizado)")
            self.rigor_hint.setVisible(r_idx < 0)
        finally:
            self._syncing_quick = False

        self.caption_body.setVisible(o.captions_enabled)
        self.caption_off_note.setVisible(not o.captions_enabled)
        self.custom_preset_note.setVisible(o.captions_enabled and not is_preset)

        missing = missing_requirements(get_layout(o.layout_id), o.aux_image_path)
        self.format_warning_holder.setVisible(bool(missing))
        if missing:
            self.format_warning.setText(
                f"⚠ “{layout_name}” precisa de uma imagem auxiliar antes de gerar os cortes."
            )

        self.phone_preview.set_options(o)
        self.preview_resolution.setText(f"{o.width} × {o.height}")
        self.preview_ratio.setText(
            "1:1" if o.width == o.height else ("16:9" if o.width > o.height else "9:16")
        )
        self.preview_caption_state.setText(f"{layout_name} · {caption_txt}")
        self._update_process_enabled()
