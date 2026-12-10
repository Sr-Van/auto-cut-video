"""Animacoes por palavra em fases: nao dita -> ativa -> dita.

Cada fase e um evento ASS proprio (no maximo 3 de texto por palavra), sem
camada dupla. Tudo que escala usa \\an5, porque a escala do libass parte da
ancora.
"""

from __future__ import annotations

from core.captions.ass_writer import (
    _bgr,
    _center_pos,
    _clean,
    _emph_size,
    _glow_tags,
    _num,
    _word_width,
    ass_color,
    ass_time,
    box_events,
    rounded_rect,
    word_span,
)
from core.captions.layout import PILL_EXTRA_H, PILL_EXTRA_W, display_text, highlight_box
from core.captions.models import CaptionBlock, CaptionWord
from core.options import ProcessingOptions

# (escala inicial, pico, ms ate o pico, ms ate assentar)
_POPS = {
    "word_pop": (88, 110, 60, 60),
    "lift_pop": (92, 106, 60, 60),
    "slam": (125, 95, 80, 50),
}
_ACCEL = 0.6
_SLAM_TILT = 3  # graus, alternando o lado a cada bloco
_LIFT_PX = 24
_LIFT_MS = 120
_LIGHT_MS = 90
_GLIDE_MS = 110


def pop_tags(anim: str, duration_s: float) -> str:
    """Escala da palavra ativa; nunca passa de metade da duracao da palavra."""
    if anim not in _POPS:
        return ""
    start, peak, up, down = _POPS[anim]
    ratio = min(1.0, duration_s * 1000 * 0.5 / (up + down))
    t1 = max(1, int(round(up * ratio)))
    t2 = max(t1 + 1, int(round((up + down) * ratio)))
    return (
        f"\\fscx{start}\\fscy{start}"
        f"\\t(0,{t1},{_ACCEL},\\fscx{peak}\\fscy{peak})"
        f"\\t({t1},{t2},\\fscx100\\fscy100)"
    )


def _pill_events(
    block: CaptionBlock, boxes, options: ProcessingOptions, start: float, end: float
) -> list[str]:
    """Pilula escura atras de cada linha, parada durante o bloco inteiro."""
    lines: dict[int, list[int]] = {}
    for index, word in enumerate(block.words):
        lines.setdefault(word.line, []).append(index)
    color = ass_color(options.caption_pill_color, options.caption_pill_opacity)
    tags = f"\\1c{_bgr(options.caption_pill_color)}\\1a&H{color[2:4]}&"
    events = []
    for indexes in lines.values():
        left = min(boxes[i][0] - boxes[i][2] / 2 for i in indexes) - PILL_EXTRA_W / 2
        right = max(boxes[i][0] + boxes[i][2] / 2 for i in indexes) + PILL_EXTRA_W / 2
        height = max(boxes[i][3] for i in indexes) + PILL_EXTRA_H
        cy = boxes[indexes[0]][1]
        shape = rounded_rect(
            right - left, height, options.caption_corner_radius + PILL_EXTRA_H / 2
        )
        events.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Box,,0,0,0,,"
            f"{{\\an7\\pos({_num(left)},{_num(cy - height / 2)}){tags}\\p1}}{shape}{{\\p0}}"
        )
    return events


def phase_events(
    blocks: list[CaptionBlock],
    options: ProcessingOptions,
    font,
    effective: float,
    metrics: tuple[float, float],
) -> list[str]:
    size = options.caption_font_size
    anim = options.caption_animation
    has_box = options.caption_highlight_opacity > 0.01
    text_hex = options.caption_text_color.upper()
    emph_hex = options.caption_emphasis_color
    upcoming_opacity = float(options.caption_upcoming_opacity)
    active_hex = (
        (options.caption_active_text_color or text_hex)
        if has_box
        else options.caption_highlight_color
    )
    recolors = active_hex.upper() != text_hex
    glow_on = bool(options.caption_glow)
    out: list[str] = []

    def line(layer, start, end, style, tags, text):
        if ass_time(end) <= ass_time(start):
            return
        out.append(
            f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},{style},,0,0,0,,"
            f"{{{tags}}}{text}"
        )

    def color_tag(word: CaptionWord, base_hex: str) -> str:
        """Cor da palavra-chave, so quando ela tem cor propria."""
        if word.emphasis and emph_hex.upper() not in (text_hex, base_hex.upper()):
            return f"\\1c{_bgr(emph_hex)}"
        return ""

    for block_index, block in enumerate(blocks):
        if not block.words:
            continue
        widths = [_word_width(w, options, font) for w in block.words]
        boxes = [
            highlight_box(w, widths[i], options, effective, metrics)
            for i, w in enumerate(block.words)
        ]
        if options.caption_pill_opacity > 0.01:
            out.extend(_pill_events(block, boxes, options, block.start, block.end))
        if has_box:
            out.extend(
                box_events(
                    block, boxes, options.caption_corner_radius,
                    pop="", layer=1, slide_cap=_GLIDE_MS,
                )
            )
        tilt = ""
        if anim == "slam":
            tilt = f"\\frz{_SLAM_TILT if block_index % 2 == 0 else -_SLAM_TILT}"

        for index, word in enumerate(block.words):
            text = _clean(display_text(word.text, options))
            size_tag = _emph_size(word, size)
            pos = _center_pos(word, widths[index], size)
            start, end = word_span(block, index)
            lit = max(block.start, min(start, block.end - 0.05))
            end = max(lit + 0.01, min(end, block.end))

            def place(begin: float) -> str:
                """Posicao; no `lift_pop` quem nasce com o bloco sobe com ele."""
                if anim != "lift_pop" or begin > block.start:
                    return pos
                cx = word.x + widths[index] / 2.0
                cy = word.y + size * (word.scale or 1.0) / 2.0
                return (
                    f"\\an5\\move({_num(cx)},{_num(cy + _LIFT_PX)},{_num(cx)},{_num(cy)},"
                    f"0,{_LIFT_MS})\\fad(80,0)"
                )

            hidden_before = lit > block.start and upcoming_opacity <= 0.01
            if lit > block.start and not hidden_before:
                line(2, block.start, lit, "Upcoming",
                     f"{place(block.start)}{tilt}{size_tag}", text)

            motion = pop_tags(anim, end - lit)
            if anim == "light":
                if lit > block.start and not hidden_before:
                    alpha = ass_color("#FFFFFF", upcoming_opacity)[2:4]
                    motion = (
                        f"\\1a&H{alpha}&\\1c{_bgr(options.caption_upcoming_color)}"
                        f"\\t(0,{_LIGHT_MS},\\1a&H00&\\1c{_bgr(active_hex)})"
                    )
                else:
                    motion = f"\\fad({_LIGHT_MS},0)"
            elif hidden_before and not motion:
                motion = "\\fad(60,0)"

            if glow_on:
                line(1, lit, block.end, "Glow",
                     f"{pos}{tilt}{size_tag}{_glow_tags(options)}", text)
            tags = f"{place(lit)}{tilt}{motion}{size_tag}"
            if not recolors:
                line(3, lit, block.end, "Phrase", tags + color_tag(word, text_hex), text)
                continue
            line(3, lit, end, "ActiveWord", tags + color_tag(word, active_hex), text)
            line(2, end, block.end, "Phrase",
                 f"{pos}{tilt}{size_tag}{color_tag(word, text_hex)}", text)
    return out
