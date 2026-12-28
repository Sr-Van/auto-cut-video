"""Escolha do vídeo e da pasta de saída, com a checagem do ambiente."""

import shutil
from pathlib import Path

from PySide6.QtGui import QIcon, QImage
from PySide6.QtWidgets import QFileDialog

from core.providers import opencode_provider
from gui import theme
from gui.thumbnails import poster_pixmap
from gui.window.common import link_state, normalize_link, VIDEO_EXTS, VIDEO_FILTER


class SourceStateMixin:
    """Escolha do vídeo e da pasta de saída, com a checagem do ambiente."""

    # ------------------------------------------------------------------
    # Fonte (link ou arquivo)
    # ------------------------------------------------------------------
    def _on_link_edited(self, _text: str = ""):
        state = link_state(self.video_link.text())
        if state == "invalid":
            self.source_hint.setText(
                "Isso não parece um link. Cole um endereço como https://www.youtube.com/watch?v=…"
            )
        elif state == "ok":
            self.source_hint.setText(
                "✓ Link reconhecido · buscando o título…  Pressione Enter para gerar os cortes."
            )
        else:
            self.source_hint.setText(
                "Links do YouTube ou arquivos MP4, MKV, MOV, AVI, WEBM, M4V  ·  "
                "Ctrl+O procura um arquivo  ·  Enter gera os cortes"
            )
        self.source_hint.setProperty(
            "state", {"invalid": "error", "ok": "ok"}.get(state, "idle")
        )
        self.source_hint.style().unpolish(self.source_hint)
        self.source_hint.style().polish(self.source_hint)
        self._update_process_enabled()
        if state == "ok":
            self._title_debounce.start()
        else:
            self._title_debounce.stop()

    def _linked_url(self) -> str:
        """Link do campo, no mesmo formato usado ao iniciar o corte ('' se nao valido)."""
        if link_state(self.video_link.text()) != "ok":
            return ""
        return normalize_link(self.video_link.text())

    def _prefetch_title(self):
        url = self._linked_url()
        if url:
            self.titles.request(url)

    def _active_source(self) -> tuple[str | None, str | None]:
        """Retorna (yt_link, video_path): o arquivo escolhido tem prioridade."""
        if self.video_path:
            return None, self.video_path
        if link_state(self.video_link.text()) == "ok":
            return normalize_link(self.video_link.text()), None
        return None, None

    def _update_process_enabled(self):
        link, path = self._active_source()
        ready = bool(link) or bool(path)
        busy = self.worker is not None
        self.process_button.setEnabled(ready and not busy)
        if busy:
            text = "Processando…"
        elif ready:
            text = "Gerar cortes   ·   Ctrl+Enter"
        elif link_state(self.video_link.text()) == "invalid":
            text = "Confira o link do vídeo"
        else:
            text = "Escolha um vídeo para começar"
        self.process_button.setText(text)
        self._set_badge(self.source_badge, 1, "done" if ready else "active")
        for b, n in ((self.format_badge, 2), (self.caption_badge, 3), (self.cuts_badge, 4)):
            self._set_badge(b, n, "idle")

    @staticmethod
    def _configured_keys() -> tuple[list[str], list[str]]:
        try:
            from core import config as core_config

            keys = [k for k in core_config.API_KEYS if k and k.strip()]
            providers = sorted({core_config.detect_provider(k)[0] for k in keys})
        except Exception:  # noqa: BLE001
            return [], []
        return keys, providers

    def _opencode_ready(self) -> bool:
        return self.options.opencode_enabled and opencode_provider.find_executable() is not None

    def _environment_issues(self) -> list[str]:
        issues = []
        if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
            issues.append(
                "FFmpeg/ffprobe não encontrados no PATH. Instale o FFmpeg e reinicie o app."
            )
        keys, _providers = self._configured_keys()
        if not keys and not self._opencode_ready():
            issues.append(
                "Nenhuma chave de IA configurada. Adicione uma, ou instale o OpenCode "
                "(gratuito), em Ajustes → Contas e IA."
            )
        return issues

    def _refresh_env_status(self):
        ff_ok = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))
        keys, providers = self._configured_keys()
        opencode = self._opencode_ready()
        ok, bad = theme.SUCCESS, theme.DANGER
        ff = (
            f'<span style="color:{ok}">✓ FFmpeg</span>'
            if ff_ok
            else f'<span style="color:{bad}">✕ FFmpeg ausente</span>'
        )
        if keys:
            ia = (
                f'<span style="color:{ok}">✓ {len(keys)} chave(s) de IA</span>'
                f" ({', '.join(providers)})"
            )
            if opencode:
                ia += " + OpenCode"
        elif opencode:
            ia = f'<span style="color:{ok}">✓ OpenCode</span> (gratuito, sem chave)'
        else:
            ia = f'<span style="color:{bad}">✕ Sem chave de IA — adicione em Ajustes → Contas e IA</span>'
        self.env_status_label.setText(f"{ff} &nbsp;·&nbsp; {ia}")

    def _dropped_video(self, event) -> str | None:
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            local = url.toLocalFile()
            if local and Path(local).suffix.lower() in VIDEO_EXTS:
                return local
        return None

    def _set_drag_highlight(self, on: bool):
        self.source_drop.setProperty("drag", "true" if on else "false")
        self.source_drop.style().unpolish(self.source_drop)
        self.source_drop.style().polish(self.source_drop)

    # --- Frames reais (previa e miniaturas)
    def _set_preview_frame(self, image):
        self.phone_preview.set_frame(image)
        if hasattr(self.settings_view, "set_preview_frame"):
            self.settings_view.set_preview_frame(image)

    def _on_frame_loaded(self, key: str, jpg_path: str):
        if key.startswith("preview:"):
            if self.video_path and key == "preview:" + self.video_path and jpg_path:
                self._set_preview_frame(QImage(jpg_path))
            return
        if not jpg_path:
            return
        for button, label_text in self._thumb_targets.pop(key, []):
            try:
                size = button.size()
                button.setIcon(QIcon(poster_pixmap(
                    jpg_path, size.width(), size.height(), label_text,
                    button.devicePixelRatioF(),
                )))
                button.setIconSize(size)
                button.setText("")
            except RuntimeError:  # card ja removido da tela
                pass

    def select_video(self):
        file_path, _ = QFileDialog.getOpenFileName(self, "Escolher vídeo", "", VIDEO_FILTER)
        if file_path:
            self._set_selected_video(file_path)

    def _set_selected_video(self, file_path: str):
        self.video_path = file_path
        p = Path(file_path)
        self.path_label.setText(p.name)
        try:
            size_mb = p.stat().st_size / (1024 * 1024)
            self.file_size_label.setText(f"{size_mb:.1f} MB  ·  {p.parent}")
        except OSError:
            self.file_size_label.setText(str(p.parent))
        self.frames.request_preview(file_path)
        ext = p.suffix.lstrip(".").upper() or "VID"
        self.file_badge.setText(ext[:4])
        # Um arquivo escolhido substitui qualquer link digitado: uma origem por vez.
        self.video_link.blockSignals(True)
        self.video_link.clear()
        self.video_link.blockSignals(False)
        self._on_link_edited()
        self.source_drop.setVisible(False)
        self.file_selected_card.setVisible(True)
        self._update_process_enabled()

    def clear_video(self):
        self.video_path = None
        self.path_label.setText("Nenhum vídeo selecionado")
        self.file_size_label.setText("—")
        self.file_selected_card.setVisible(False)
        self.source_drop.setVisible(True)
        self._set_preview_frame(None)
        self._update_process_enabled()
        self.video_link.setFocus()

    def select_output_dir(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Escolher pasta de destino", self.output_dir
        )
        if folder:
            self.output_dir = folder
            self.output_label.setText(folder)
            self.controller.save_output_dir(folder)

    def reset_output_dir(self):
        self.output_dir = self.controller.reset_output_dir()
        self.output_label.setText(self.output_dir)
