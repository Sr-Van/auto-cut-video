"""Gera as amostras animadas dos formatos de legenda (gui/assets/captions/*.gif).

Usa o mesmo ASS e o mesmo libass do render, para a amostra nunca divergir do
resultado. Rode de novo sempre que um formato mudar:

    python -m utils.gerar_amostras
"""

from __future__ import annotations

import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from core.captions import CaptionWord, apply_preset, build_ass
from core.captions.fonts import find_font_path
from core.captions.presets import REPLACEMENTS, VIRAL_PRESETS, CaptionPreset
from core.options import ProcessingOptions

OUT_DIR = Path(__file__).resolve().parent.parent / "gui" / "assets" / "captions"
WIDTH, HEIGHT, FPS = 384, 168, 20
BACKGROUND = "0x0B0B0B"  # igual a faixa do cartao (QLabel#PresetStrip)
STEP_S, HOLD_S = 0.45, 0.6


def _vertical_center(ass: str) -> float:
    """Centro vertical do texto no canvas, pelas posicoes escritas no ASS."""
    ys = [
        float(y)
        for y in re.findall(r"\\an5\\(?:pos|move)\([\d.]+,([\d.]+)", ass)
    ]
    if not ys:
        tops = re.findall(r"\\an7\\(?:pos\([\d.]+,([\d.]+)|move\([^)]*?,[\d.]+,([\d.]+),0)", ass)
        ys = [float(a or b) + 60 for a, b in tops]
    return (min(ys) + max(ys)) / 2


def generate(preset: CaptionPreset) -> Path:
    options = apply_preset(ProcessingOptions(captions_enabled=True), preset.id)
    words = [
        CaptionWord(start=i * STEP_S, end=(i + 1) * STEP_S - 0.03, text=text)
        for i, text in enumerate(preset.sample_text.split())
    ]
    ass = build_ass(words, options, 1080, 1920)
    duration = len(words) * STEP_S + HOLD_S - 0.25
    crop_h = int(1080 * HEIGHT / WIDTH) // 2 * 2
    top = int(max(0, min(1920 - crop_h, _vertical_center(ass) - crop_h / 2)))
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    target = OUT_DIR / f"{preset.id}.gif"
    with tempfile.TemporaryDirectory() as work:
        Path(work, "s.ass").write_text(ass, encoding="utf-8")
        font = find_font_path(
            options.caption_font, options.caption_bold, options.caption_italic
        )
        if font:
            shutil.copy2(font, work)
        graph = (
            f"subtitles=s.ass:fontsdir='.',crop=1080:{crop_h}:0:{top},"
            f"scale={WIDTH}:{HEIGHT}:flags=lanczos,split[a][b];"
            "[a]palettegen=max_colors=64:stats_mode=full[p];[b][p]paletteuse=dither=none"
        )
        subprocess.run(
            [
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                "-i", f"color={BACKGROUND}:s=1080x1920:r={FPS}:d={duration:.2f}",
                "-vf", graph, "-loop", "0", str(target),
            ],
            cwd=work,
            check=True,
        )
    return target


if __name__ == "__main__":
    for item in VIRAL_PRESETS.values():
        if item.id in REPLACEMENTS:  # formatos antigos
            continue
        path = generate(item)
        print(path.name, path.stat().st_size // 1024, "KB")
