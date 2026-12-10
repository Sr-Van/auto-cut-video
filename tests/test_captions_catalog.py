"""Catalogo novo de legendas: motor por fases, largura, fusao, pesos e interface."""

import os
import re
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from core.captions import (
    DEFAULT_PRESET_ID,
    VIRAL_PRESETS,
    CaptionWord,
    apply_preset,
    build_ass,
    detect_active_preset,
    replacement_for,
    visible_presets,
)
from core.captions.anims import PHASED, upcoming_mode
from core.captions.fonts import find_font_path, load_font
from core.captions.layout import (
    group_words,
    layout_blocks,
    max_line_width,
    merge_short_words,
)
from core.captions.presets import REPLACEMENTS
from core.options import ProcessingOptions

CATALOG = [
    "classica", "capsula", "soco", "linha_viva", "sobria", "cascata", "nevoa", "escada",
]
TEXT = "Cara, eu perdi cinquenta mil reais naquele campeonato internacional de futebol"


def _words(text=TEXT, step=0.4):
    return [
        CaptionWord(i * step, i * step + step - 0.05, t)
        for i, t in enumerate(text.split())
    ]


def _opts(preset_id):
    return apply_preset(ProcessingOptions(captions_enabled=True), preset_id)


def _events(ass, style):
    return [
        l for l in ass.splitlines() if l.startswith("Dialogue:") and f",{style},," in l
    ]


def _contrast(a, b):
    def lum(h):
        vals = [int(h[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        vals = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in vals]
        return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]

    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


class CatalogTests(unittest.TestCase):
    def test_grid_shows_only_the_new_formats_in_order(self):
        self.assertEqual(list(visible_presets()), CATALOG)
        self.assertEqual(DEFAULT_PRESET_ID, "classica")

    def test_old_formats_hidden_but_recognized_with_a_replacement(self):
        self.assertEqual(len(REPLACEMENTS), 13)
        for old_id, new_id in REPLACEMENTS.items():
            self.assertTrue(VIRAL_PRESETS[old_id].hidden)
            self.assertEqual(detect_active_preset(_opts(old_id)), old_id)
            self.assertEqual(replacement_for(old_id).id, new_id)
        for preset_id in CATALOG:
            self.assertIsNone(replacement_for(preset_id))

    def test_factory_default_is_classica_but_saved_settings_are_kept(self):
        self.assertEqual(
            detect_active_preset(ProcessingOptions.from_json("")), "classica"
        )
        # preferencias gravadas antes do catalogo: nao tem os campos novos
        saved = _opts("podcast_cabrini").to_dict()
        for field in ("wrap_width", "merge_words", "pill_opacity", "shadow_color",
                      "active_text_color", "stairs_overlap", "pill_color"):
            saved.pop(f"caption_{field}")
        self.assertEqual(
            detect_active_preset(ProcessingOptions.from_json(saved)), "podcast_cabrini"
        )

    def test_new_fields_do_not_leak_into_the_next_preset(self):
        for preset_id in CATALOG:
            opts = apply_preset(_opts(preset_id), "hormozi_bold")
            self.assertEqual(detect_active_preset(opts), "hormozi_bold")
            self.assertEqual(
                build_ass(_words(), opts, 1080, 1920),
                build_ass(_words(), _opts("hormozi_bold"), 1080, 1920),
            )

    def test_text_contrast_against_its_outline_or_box(self):
        for preset in VIRAL_PRESETS.values():
            if preset.id in REPLACEMENTS:
                continue
            o = _opts(preset.id)
            if o.caption_highlight_opacity > 0.01:
                self.assertGreaterEqual(
                    _contrast(o.caption_active_text_color, o.caption_highlight_color),
                    4.5, preset.id,
                )
                self.assertGreaterEqual(
                    _contrast(o.caption_text_color, o.caption_pill_color), 4.5, preset.id
                )
            else:
                self.assertGreater(o.caption_outline_width, 0, preset.id)
                for color in (o.caption_text_color, o.caption_highlight_color,
                              o.caption_emphasis_color):
                    self.assertGreaterEqual(
                        _contrast(color, o.caption_outline_color), 4.5, preset.id
                    )


class UpcomingWordTests(unittest.TestCase):
    """A palavra ainda nao dita depende do formato escolhido."""

    EXPECTED = {
        "classica": "visible", "capsula": "visible", "linha_viva": "gray",
        "sobria": "dim", "soco": "hidden", "cascata": "hidden", "nevoa": "hidden",
        "escada": "hidden",
    }

    def test_mode_of_each_format(self):
        for preset_id, mode in self.EXPECTED.items():
            self.assertEqual(upcoming_mode(_opts(preset_id)), mode, preset_id)

    def test_render_follows_the_mode(self):
        for preset_id, mode in self.EXPECTED.items():
            ass = build_ass(_words(), _opts(preset_id), 1080, 1920)
            upcoming = _events(ass, "Upcoming")
            self.assertEqual(bool(upcoming), mode != "hidden", preset_id)
            style = next(l for l in ass.splitlines() if l.startswith("Style: Upcoming"))
            color = style.split(",")[3]
            if mode == "gray":
                self.assertEqual(color, "&H00B4B4B4")
            elif mode == "dim":
                self.assertNotEqual(color[2:4], "00")
            elif mode == "visible":
                self.assertEqual(color, "&H00FFFFFF")

    def test_hidden_word_has_no_event_before_it_is_said(self):
        words = _words()
        ass = build_ass(words, _opts("cascata"), 1080, 1920)
        starts = {l.rsplit("}", 1)[1]: l.split(",")[1] for l in _events(ass, "Phrase")}
        from core.captions.ass_writer import ass_time

        for word in words:
            self.assertEqual(starts[word.text], ass_time(word.start))


class PhaseEngineTests(unittest.TestCase):
    def test_scaling_text_is_centered_and_events_are_bounded(self):
        for preset_id in CATALOG:
            opts = _opts(preset_id)
            ass = build_ass(_words(), opts, 1080, 1920)
            events = [l for l in ass.splitlines() if l.startswith("Dialogue:")]
            self.assertLessEqual(len(events) / len(_words()), 5, preset_id)
            if opts.caption_animation not in PHASED:
                continue
            for line in events:
                if "\\fscx" in line:
                    self.assertIn("\\an5", line)

    def test_pop_never_takes_more_than_half_the_word(self):
        from core.captions.phases import pop_tags

        for anim in ("word_pop", "lift_pop", "slam"):
            for duration in (0.08, 0.2, 0.5):
                last = max(int(b) for b in re.findall(r"\\t\(\d+,(\d+)", pop_tags(anim, duration)))
                self.assertLessEqual(last, max(2, duration * 500 + 1))
                self.assertLessEqual(last, 140)

    def test_capsule_has_one_pill_per_line_and_dark_active_text(self):
        ass = build_ass(_words("eu perdi tudo ali mesmo hoje"), _opts("capsula"), 1080, 1920)
        boxes = _events(ass, "Box")
        self.assertEqual(sum("\\an7" in l for l in boxes), 2)  # duas linhas
        style = next(l for l in ass.splitlines() if l.startswith("Style: ActiveWord"))
        self.assertEqual(style.split(",")[3], "&H0016100E")

    def test_slam_alternates_tilt_and_uses_hard_shadow(self):
        ass = build_ass(_words("primeiro segundo terceiro"), _opts("soco"), 1080, 1920)
        tilts = re.findall(r"\\frz(-?\d+)", ass)
        self.assertEqual(tilts, ["3", "-3", "3"])
        style = next(l for l in ass.splitlines() if l.startswith("Style: Phrase"))
        self.assertEqual(style.split(",")[6], "&H00FF2E5B")


class WidthTests(unittest.TestCase):
    LONG = "Inconstitucionalissimamente responsabilidade extraordinariamente internacionalização"

    def test_no_line_passes_the_limit(self):
        for preset_id in CATALOG:
            for scale in (1.0, 1.15):
                opts = _opts(preset_id)
                opts.caption_font_size = round(opts.caption_font_size * scale)
                font, *_ = load_font(
                    opts.caption_font, opts.caption_bold, opts.caption_font_size,
                    opts.caption_italic,
                )
                words = _words(f"{TEXT} {self.LONG}")
                blocks = group_words(words, opts, font, 1080)
                layout_blocks(blocks, opts, 1080, 1920, font)
                said = " ".join(w.text for b in blocks for w in b.words)
                self.assertEqual(said, f"{TEXT} {self.LONG}", preset_id)
                for block in blocks:
                    left = min(w.x for w in block.words)
                    right = max(w.x + w.width for w in block.words)
                    self.assertLessEqual(right - left, max_line_width(opts, 1080) + 1, preset_id)
                    self.assertLess(
                        max(w.line for w in block.words), opts.caption_max_lines, preset_id
                    )

    def test_old_formats_keep_breaking_by_word_count(self):
        opts = _opts("hormozi_bold")
        font, *_ = load_font(opts.caption_font, True, opts.caption_font_size)
        self.assertEqual(max_line_width(opts, 1080), 0)
        with_font = group_words(_words(), opts, font, 1080)
        without = group_words(_words(), opts)
        self.assertEqual(
            [[w.text for w in b.words] for b in with_font],
            [[w.text for w in b.words] for b in without],
        )


class MergeTests(unittest.TestCase):
    def test_fast_short_words_become_one_unit(self):
        words = [CaptionWord(0, 0.1, "eu"), CaptionWord(0.1, 0.2, "não"),
                 CaptionWord(0.2, 0.5, "vi"), CaptionWord(0.5, 0.9, "nada")]
        units = merge_short_words(words)
        self.assertEqual([u.text for u in units], ["eu não vi", "nada"])
        self.assertEqual((units[0].start, units[0].end), (0, 0.5))
        self.assertEqual(words[0].text, "eu")  # nao altera a transcricao

    def test_does_not_merge_across_sentence_pause_or_size(self):
        cases = (
            [(0, 0.1, "não."), (0.1, 0.2, "eu")],
            [(0, 0.1, "eu"), (0.5, 0.6, "vi")],
            [(0, 0.1, "extraordinário"), (0.1, 0.2, "isso")],
        )
        for spans in cases:
            units = merge_short_words([CaptionWord(*s) for s in spans])
            self.assertEqual(len(units), 2, spans)


class WeightedFontTests(unittest.TestCase):
    def test_black_resolves_to_its_own_file_never_to_arial(self):
        path = find_font_path("Montserrat Black", True)
        self.assertTrue(path.endswith("Montserrat-Black.ttf"), path)
        font, family, bold, _ = load_font("Montserrat Black", True, 100)
        self.assertEqual((family, bold), ("Montserrat Black", False))
        regular, family, bold, _ = load_font("Montserrat", True, 100)
        self.assertEqual((family, bold), ("Montserrat", True))
        ink = [sum(f.getmask("NINGUÉM")) for f in (font, regular)]
        self.assertGreater(ink[0], ink[1] * 1.2)

    def test_every_catalog_font_is_bundled(self):
        from core.captions.fonts import BUNDLED_FONTS_DIR

        for preset_id in CATALOG:
            o = _opts(preset_id)
            path = find_font_path(o.caption_font, o.caption_bold, o.caption_italic)
            self.assertEqual(os.path.dirname(path), BUNDLED_FONTS_DIR, preset_id)


class CatalogGuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_settings_keep_every_field_of_every_format(self):
        from gui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(_opts("classica"))
        for preset_id in CATALOG + ["classica"]:
            dialog._on_preset_card_selected(preset_id)
            # nada truncado pelos controles nem perdido por falta de controle
            self.assertEqual(detect_active_preset(dialog._draft_options()), preset_id)

    def test_upcoming_mode_control(self):
        from gui.settings_dialog import SettingsDialog

        dialog = SettingsDialog(_opts("linha_viva"))
        dialog._refresh_preview()
        combo = dialog.caption_upcoming_mode
        self.assertEqual(combo.currentData(), "gray")
        for mode in ("hidden", "dim", "visible", "gray"):
            combo.setCurrentIndex(combo.findData(mode))
            combo.activated.emit(combo.currentIndex())
            self.assertEqual(upcoming_mode(dialog._draft_options()), mode)
        dialog._on_preset_card_selected("escada")
        self.assertFalse(combo.isEnabled())

    def test_samples_exist_and_load(self):
        from gui.widgets import CaptionSample, PresetCard

        for preset in VIRAL_PRESETS.values():
            if preset.id in REPLACEMENTS:
                continue
            self.assertTrue(CaptionSample.available(preset.id), preset.id)
            sample = CaptionSample(preset.id, 84)
            self.assertTrue(sample.movie.isValid(), preset.id)
            self.assertGreater(sample.movie.frameCount(), 8, preset.id)
        self.assertIsNone(PresetCard(VIRAL_PRESETS["hormozi_bold"]).sample)


if __name__ == "__main__":
    unittest.main()
