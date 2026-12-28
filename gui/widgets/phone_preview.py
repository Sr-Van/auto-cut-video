"""Prévia vertical 9:16 desenhada com as mesmas regras do render."""

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PySide6.QtWidgets import QWidget

from core.options import ProcessingOptions
from gui import theme

_FONT_FILE_FAMILIES: dict[str, str] = {}


def _font_family_for_file(path: str | None) -> str:
    """Familia Qt do arquivo de fonte (registra uma vez), para a previa usar a
    mesma fonte que o FFmpeg desenha."""
    if not path:
        return ""
    if path not in _FONT_FILE_FAMILIES:
        family = ""
        try:
            fid = QFontDatabase.addApplicationFont(path)
            fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
            family = fams[0] if fams else ""
        except Exception:
            family = ""
        _FONT_FILE_FAMILIES[path] = family
    return _FONT_FILE_FAMILIES[path]


SAMPLE_WORDS = [
    "o",
    "erro",
    "que",
    "ninguém",
    "conta",
    "sobre",
    "precificar",
    "de",
    "verdade",
]


class PhonePreviewWidget(QWidget):
    """Prévia técnica 9:16 neutra, destacando enquadramento, zoom e legenda real."""

    def __init__(
        self, phone_width: int = 160, in_settings: bool = False, parent=None
    ):
        super().__init__(parent)
        self._phone_width = phone_width
        self._in_settings = in_settings
        self._options = ProcessingOptions()
        self._frame: QImage | None = None
        self._frame_cache: dict = {}
        self.setFixedSize(phone_width + 20, int(phone_width * 16 / 9) + 20)

    def set_options(self, options: ProcessingOptions):
        self._options = options
        self.update()

    def set_frame(self, image: QImage | None):
        """Usa um frame real do video no lugar da silhueta generica."""
        self._frame = image if image is not None and not image.isNull() else None
        self._frame_cache.clear()
        self.update()

    def has_frame(self) -> bool:
        return self._frame is not None

    def _paint_frame(self, painter: QPainter, rect: QRectF, opts) -> None:
        """Replica o render: fundo 'cover' desfocado + video 'contain' * zoom."""
        frame = self._frame
        pw, ph = rect.width(), rect.height()
        dpr = self.devicePixelRatioF()
        key = (round(pw), round(ph), round(float(opts.zoom), 3),
               round(float(opts.blur_sigma), 1), round(float(opts.bg_brightness), 2), dpr)
        cached = self._frame_cache.get(key)
        if cached is None:
            tw, th = max(1, int(pw * dpr)), max(1, int(ph * dpr))
            canvas = QImage(tw, th, QImage.Format_ARGB32_Premultiplied)
            canvas.fill(QColor("#000000"))
            p = QPainter(canvas)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            # Fundo: reduz muito e amplia de volta = desfoque barato.
            sigma = max(4.0, float(opts.blur_sigma))
            small_w = max(4, int(tw / (sigma * 0.9)))
            bg = frame.scaled(
                small_w, max(4, int(small_w * th / tw)),
                Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation,
            ).scaled(tw, th, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
            p.drawImage(
                (tw - bg.width()) // 2, (th - bg.height()) // 2, bg
            )
            bright = float(opts.bg_brightness)
            if bright < 0:
                p.fillRect(0, 0, tw, th, QColor(0, 0, 0, int(min(1.0, -bright * 2.2) * 255)))
            elif bright > 0:
                p.fillRect(0, 0, tw, th, QColor(255, 255, 255, int(min(1.0, bright * 1.6) * 255)))
            # Video principal: cabe na largura e aplica o zoom, centralizado.
            fw = tw * max(0.2, float(opts.zoom))
            fh = fw * frame.height() / max(1, frame.width())
            if fh > th * max(1.0, float(opts.zoom)):
                fh = th * max(1.0, float(opts.zoom))
                fw = fh * frame.width() / max(1, frame.height())
            fg = frame.scaled(int(fw), int(fh), Qt.IgnoreAspectRatio, Qt.SmoothTransformation)
            p.drawImage(int((tw - fg.width()) / 2), int((th - fg.height()) / 2), fg)
            p.end()
            cached = canvas
            self._frame_cache = {key: cached}
        painter.drawImage(rect, cached)

    def paintEvent(self, _event):  # noqa: N802
        opts = self._options
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.TextAntialiasing)

        # Container externo sóbrio
        stage_rect = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        stage_path = QPainterPath()
        stage_path.addRoundedRect(stage_rect, 8, 8)
        painter.fillPath(stage_path, QColor(theme.BG))
        painter.setPen(QPen(QColor(theme.LINE), 1))
        painter.drawPath(stage_path)

        # Proporção da tela
        ratio = (opts.width / opts.height) if opts.height else (9 / 16)
        max_w = self.width() - 20
        max_h = self.height() - 20
        pw = min(max_w, max_h * ratio)
        ph = pw / ratio
        px = (self.width() - pw) / 2
        py = (self.height() - ph) / 2
        phone_rect = QRectF(px, py, pw, ph)
        radius = 12.0 if self._in_settings else 14.0

        phone_path = QPainterPath()
        phone_path.addRoundedRect(phone_rect, radius, radius)

        painter.save()
        painter.setClipPath(phone_path)

        # Fundo neutro ajustado por bg_brightness (sem orbes coloridos)
        bright = max(0.35, min(1.65, 1.0 + float(opts.bg_brightness)))

        def _adj(c: QColor) -> QColor:
            return QColor(
                min(255, int(c.red() * bright)),
                min(255, int(c.green() * bright)),
                min(255, int(c.blue() * bright)),
                c.alpha(),
            )

        from core.layouts import DEFAULT_LAYOUT_ID, get_layout

        layout = get_layout(getattr(opts, "layout_id", DEFAULT_LAYOUT_ID))
        if not layout.legacy:
            self._paint_layout(painter, phone_rect, opts, layout)
            self._draw_caption(painter, phone_rect, opts)
            painter.restore()
            painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(phone_path)
            return

        if self._frame is not None:
            self._paint_frame(painter, phone_rect, opts)
            shade = QLinearGradient(0, py + ph * 0.45, 0, py + ph)
            shade.setColorAt(0.0, QColor(0, 0, 0, 0))
            shade.setColorAt(1.0, QColor(0, 0, 0, 120))
            painter.fillRect(phone_rect, shade)
            self._draw_caption(painter, phone_rect, opts)
            painter.restore()
            painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
            painter.setBrush(Qt.NoBrush)
            painter.drawPath(phone_path)
            return

        painter.fillRect(phone_rect, _adj(QColor(theme.PANEL_2)))

        # Faixas superior/inferior representando o fundo desfocado (blur)
        crop_h = min(ph, (pw * 9 / 16) * max(1.0, float(opts.zoom) * 0.85))
        crop_y = py + (ph - crop_h) / 2
        if crop_h < ph - 4:
            blur_overlay = QColor(0, 0, 0, 75)
            painter.fillRect(QRectF(px, py, pw, crop_y - py), blur_overlay)
            painter.fillRect(
                QRectF(px, crop_y + crop_h, pw, (py + ph) - (crop_y + crop_h)),
                blur_overlay,
            )
            guide_pen = QPen(QColor(255, 255, 255, 22), 1, Qt.DashLine)
            painter.setPen(guide_pen)
            painter.drawLine(
                QPointF(px, crop_y), QPointF(px + pw, crop_y)
            )
            painter.drawLine(
                QPointF(px, crop_y + crop_h),
                QPointF(px + pw, crop_y + crop_h),
            )

        # Silhueta neutra escalada pelo zoom
        zoom_scale = max(0.75, min(1.75, float(opts.zoom) / 1.7))
        fig_w = pw * 0.50 * zoom_scale
        fig_h = fig_w * 1.15
        fig_x = px + (pw - fig_w) / 2
        fig_y = py + ph * 0.80 - fig_h

        head_r = fig_w * 0.21
        head_center = QPointF(px + pw / 2, fig_y - head_r * 0.35)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawEllipse(head_center, head_r, head_r)

        torso_rect = QRectF(
            fig_x, fig_y + head_r * 0.55, fig_w, fig_h * 0.82
        )
        painter.drawRoundedRect(torso_rect, fig_w * 0.38, fig_w * 0.32)

        # Sombra inferior suave para leitura da legenda
        shade = QLinearGradient(0, py + ph * 0.45, 0, py + ph)
        shade.setColorAt(0.0, QColor(0, 0, 0, 0))
        shade.setColorAt(1.0, QColor(0, 0, 0, 155))
        painter.fillRect(phone_rect, shade)

        # Legenda dinâmica
        self._draw_caption(painter, phone_rect, opts)

        painter.restore()

        # Borda externa do frame 9:16
        painter.setPen(QPen(QColor(theme.LINE_STRONG), 1.2))
        painter.setBrush(Qt.NoBrush)
        painter.drawPath(phone_path)

    # ---------------------------------------------------- formatos por slot
    def _aux_image(self, path: str):
        if not path:
            return None
        cached = self._frame_cache.get(("aux", path))
        if cached is None:
            img = QImage(path)
            cached = img if not img.isNull() else False
            self._frame_cache[("aux", path)] = cached
        return cached or None

    @staticmethod
    def _draw_cover(painter: QPainter, rect: QRectF, image: QImage, anchor_y: float = 0.5):
        if image is None or image.isNull():
            return
        scale = max(rect.width() / image.width(), rect.height() / image.height())
        sw, sh = rect.width() / scale, rect.height() / scale
        sx = (image.width() - sw) / 2
        sy = max(0.0, min(image.height() - sh, image.height() * anchor_y - sh / 2))
        painter.drawImage(rect, image, QRectF(sx, sy, sw, sh))

    def _draw_placeholder(self, painter: QPainter, rect: QRectF, label_text: str = ""):
        painter.fillRect(rect, QColor(theme.PANEL_2))
        r = min(rect.width(), rect.height()) * 0.16
        cx, cy = rect.center().x(), rect.center().y()
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 255, 255, 34))
        painter.drawEllipse(QPointF(cx, cy - r * 0.6), r, r)
        painter.drawRoundedRect(QRectF(cx - r * 1.6, cy + r * 0.6, r * 3.2, r * 2.0), r, r)
        if label_text:
            font = QFont()
            font.setPixelSize(max(8, int(rect.height() * 0.09)))
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(QColor(255, 255, 255, 120))
            painter.drawText(rect.adjusted(4, 4, -4, -4), Qt.AlignTop | Qt.AlignLeft, label_text)

    def _paint_layout(self, painter: QPainter, rect: QRectF, opts, layout) -> None:
        total = sum(s.height for s in layout.slots) or 1.0
        y = rect.top()
        frame = self._frame
        for slot in layout.slots:
            h = rect.height() * slot.height / total
            area = QRectF(rect.left(), y, rect.width(), h)
            painter.save()
            painter.setClipRect(area)
            if slot.kind in ("video", "content"):
                if frame is not None:
                    # fundo desfocado barato + video inteiro (contain * zoom)
                    small = frame.scaled(24, 14, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
                    self._draw_cover(painter, area, small)
                    painter.fillRect(area, QColor(0, 0, 0, 60))
                    if getattr(slot, "fit", "contain") == "cover":
                        self._draw_cover(painter, area, frame)
                        painter.restore()
                        y += h
                        continue
                    z = max(0.2, float(slot.zoom))
                    fw = area.width() * z
                    fh = fw * frame.height() / max(1, frame.width())
                    if fh > area.height() * z:
                        fh = area.height() * z
                        fw = fh * frame.width() / max(1, frame.height())
                    painter.drawImage(
                        QRectF(area.center().x() - fw / 2, area.center().y() - fh / 2, fw, fh),
                        frame,
                    )
                else:
                    self._draw_placeholder(painter, area, "VÍDEO")
            elif slot.kind in ("focus", "cam"):
                if frame is not None:
                    self._draw_cover(painter, area, frame, 0.42)
                else:
                    self._draw_placeholder(painter, area, "ROSTO" if slot.kind == "focus" else "WEBCAM")
            elif slot.kind == "image":
                img = self._aux_image(getattr(opts, "aux_image_path", ""))
                if img is not None:
                    self._draw_cover(painter, area, img)
                else:
                    painter.fillRect(area, QColor("#1A1A1A"))
                    pen = QPen(QColor(theme.ACCENT), 1.2, Qt.DashLine)
                    painter.setPen(pen)
                    painter.setBrush(Qt.NoBrush)
                    painter.drawRect(area.adjusted(4, 4, -4, -4))
                    font = QFont()
                    font.setPixelSize(max(8, int(area.height() * 0.12)))
                    font.setBold(True)
                    painter.setFont(font)
                    painter.setPen(QColor(theme.ACCENT))
                    painter.drawText(area, Qt.AlignCenter, "+ Imagem")
            else:  # text
                painter.fillRect(area, QColor(getattr(opts, "layout_band_color", "#D90A0A")))
                text_color = QColor(getattr(opts, "layout_text_color", "#FFFFFF"))
                if getattr(opts, "layout_band_border", False):
                    t = max(1.0, area.height() * 0.03)
                    painter.fillRect(QRectF(area.left(), area.top(), area.width(), t), text_color)
                    painter.fillRect(
                        QRectF(area.left(), area.bottom() - t, area.width(), t), text_color
                    )
                sample = (
                    getattr(opts, "layout_custom_text", "")
                    if getattr(opts, "layout_text_source", "hook") == "custom"
                    else ""
                ) or "O gancho do corte aparece aqui"
                self._draw_band_text(painter, area, opts, sample, text_color)
            painter.restore()
            y += h

    def _draw_band_text(self, painter: QPainter, area: QRectF, opts, sample: str,
                        text_color: QColor):
        """Desenha a faixa com a mesma quebra/tamanho do render (escala da previa)."""
        from core.render import BAND_LINE_HEIGHT, layout_band_text

        scale = area.width() / max(1, int(opts.width))
        band_h = int(round(area.height() / scale)) if scale > 0 else 0
        try:
            lines, size, font_path = layout_band_text(opts, sample, band_h)
        except Exception:
            lines, size, font_path = [sample], int(band_h * 0.24), None
        margin = getattr(opts, "layout_text_margin", 90) * scale * int(opts.width) / 1080.0
        if self._in_settings and margin > 0:
            pen = QPen(QColor(255, 255, 255, 150), 1, Qt.DashLine)
            painter.setPen(pen)
            for x in (area.left() + margin, area.right() - margin):
                painter.drawLine(QPointF(x, area.top() + 1), QPointF(x, area.bottom() - 1))
        if not lines or size <= 0:
            return
        family = _font_family_for_file(font_path) or (
            getattr(opts, "layout_text_font", "") or opts.caption_font or "Arial"
        )
        font = QFont(family)
        px = max(4, int(round(size * scale)))
        font.setPixelSize(px)
        font.setBold(True)
        # garantia: se o Qt medir mais largo que o render, encolhe ate caber
        avail = area.width() - 2 * margin
        widest = max(QFontMetricsF(font).horizontalAdvance(l) for l in lines)
        if widest > avail > 0:
            font.setPixelSize(max(4, int(px * avail / widest)))
        painter.setFont(font)
        painter.setPen(text_color)
        line_h = size * BAND_LINE_HEIGHT * scale
        top = area.top() + (area.height() - line_h * len(lines)) / 2
        for n, line in enumerate(lines):
            painter.drawText(
                QRectF(area.left(), top + n * line_h, area.width(), line_h),
                Qt.AlignCenter, line,
            )

    def _draw_caption(
        self, painter: QPainter, phone_rect: QRectF, opts: ProcessingOptions
    ):
        from core.layouts import caption_options

        # mesma regra do render: o formato decide tamanho e posicao
        opts = caption_options(opts)
        if not opts.captions_enabled and not self._in_settings:
            return  # legendas desligadas: a previa da tela Cortar mostra so o video
        try:
            from gui.caption_preview import draw_caption

            alpha = (
                1.0
                if opts.captions_enabled
                else (0.50 if self._in_settings else 0.22)
            )
            draw_caption(painter, phone_rect, opts, SAMPLE_WORDS, alpha)
            return
        except Exception:
            pass  # cai no desenho aproximado abaixo
        px, py, pw, ph = (
            phone_rect.x(),
            phone_rect.y(),
            phone_rect.width(),
            phone_rect.height(),
        )
        scale = pw / max(1, opts.width)
        font_px = max(8.0, min(22.0, opts.caption_font_size * scale))

        font = QFont(opts.caption_font or "Arial")
        font.setPixelSize(int(round(font_px)))
        font.setBold(True)
        painter.setFont(font)
        fm = QFontMetricsF(font)

        per_line = max(1, int(opts.caption_max_words_per_line))
        max_lines = max(1, int(opts.caption_max_lines))
        words = SAMPLE_WORDS[: per_line * max_lines]
        if opts.caption_uppercase:
            words = [w.upper() for w in words]
        hi_index = min(3, len(words) - 1)

        lines: list[list[tuple[int, str]]] = []
        for start in range(0, len(words), per_line):
            chunk = [
                (start + i, w)
                for i, w in enumerate(words[start : start + per_line])
            ]
            lines.append(chunk)

        alpha = (
            1.0
            if opts.captions_enabled
            else (0.50 if self._in_settings else 0.22)
        )
        text_color = QColor(opts.caption_text_color or "#FFFFFF")
        text_color.setAlphaF(alpha)

        box_opacity = max(
            0.0, min(1.0, float(opts.caption_highlight_opacity))
        )
        has_box = box_opacity > 0.01
        hl_color = QColor(opts.caption_highlight_color or "#7C3AED")
        hl_color.setAlphaF(box_opacity * alpha)

        active_word_color = QColor(opts.caption_highlight_color or "#FACC15")
        active_word_color.setAlphaF(alpha)

        outline_color = QColor(opts.caption_outline_color or "#000000")
        outline_color.setAlphaF(alpha * 0.9)

        pad_x = max(2.5, opts.caption_box_padding * scale * 0.55)
        pad_y = max(1.5, opts.caption_box_padding * scale * 0.24)
        box_radius = max(2.0, opts.caption_corner_radius * scale * 0.26)
        word_gap = max(
            2.0, fm.horizontalAdvance(" ") * float(opts.caption_word_spacing)
        )
        line_h = fm.height() + pad_y * 2 + 2

        margin_pct = min(
            0.55, max(0.04, opts.caption_margin_bottom / max(1, opts.height))
        )
        total_h = len(lines) * line_h
        base_y = py + ph * (1.0 - margin_pct) - total_h

        for line_idx, line in enumerate(lines):
            widths = [fm.horizontalAdvance(w) + pad_x * 2 for _, w in line]
            line_w = sum(widths) + word_gap * max(0, len(line) - 1)
            cur_x = px + (pw - line_w) / 2
            cur_y = base_y + line_idx * line_h

            for (word_idx, word), w_box in zip(line, widths):
                rect = QRectF(cur_x, cur_y, w_box, fm.height() + pad_y * 2)
                if word_idx == hi_index and has_box:
                    painter.setPen(Qt.NoPen)
                    painter.setBrush(hl_color)
                    painter.drawRoundedRect(rect, box_radius, box_radius)

                if getattr(opts, "caption_glow", False):
                    glow_pen = QColor("#FFFFFF")
                    glow_pen.setAlpha(int(36 * alpha))
                    painter.setPen(glow_pen)
                    for dx, dy in (
                        (-2.0, 0),
                        (2.0, 0),
                        (0, -2.0),
                        (0, 2.0),
                        (-1.5, -1.5),
                        (1.5, -1.5),
                        (-1.5, 1.5),
                        (1.5, 1.5),
                    ):
                        painter.drawText(
                            rect.translated(dx, dy), Qt.AlignCenter, word
                        )

                if opts.caption_outline_width > 0:
                    painter.setPen(outline_color)
                    d = max(
                        0.6,
                        min(2.5, opts.caption_outline_width * scale * 0.45),
                    )
                    for dx, dy in (
                        (-d, 0),
                        (d, 0),
                        (0, -d),
                        (0, d),
                    ):
                        painter.drawText(
                            rect.translated(dx, dy), Qt.AlignCenter, word
                        )

                if word_idx == hi_index and not has_box:
                    painter.setPen(active_word_color)
                else:
                    painter.setPen(text_color)
                painter.drawText(rect, Qt.AlignCenter, word)
                cur_x += w_box + word_gap
