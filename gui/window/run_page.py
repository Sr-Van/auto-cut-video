"""Página de processamento: progresso, log, cancelamento e erros."""

import copy
import time
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.captions.presets import detect_active_preset, VIRAL_PRESETS
from core.layouts import get_layout, missing_requirements
from gui.widgets import CollapsibleBox, ElidedLabel, label, StepRow
from gui.window.common import (
    _fmt_secs,
    _plural,
    friendly_error,
    LOG_MAX_LINES,
    PAGE_CONFIG,
    PAGE_RESULTS,
    PAGE_RUN,
    PIPE_STEPS,
    STAGE_LABELS,
)


class RunPageMixin:
    """Página de processamento: progresso, log, cancelamento e erros."""

    # --- Página de processamento ---------------------------------------
    def _build_run_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Root")
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(14)

        src = QVBoxLayout()
        src.setSpacing(2)
        self.run_source_title = ElidedLabel("", "FileName")
        self.run_source_meta = label("", "Faint")
        src.addWidget(self.run_source_title)
        src.addWidget(self.run_source_meta)
        col.addLayout(src)

        prog = QFrame()
        prog.setObjectName("Panel")
        pl = QVBoxLayout(prog)
        pl.setContentsMargins(20, 16, 20, 16)
        pl.setSpacing(10)
        top = QHBoxLayout()
        self.percent_label = label("0%", "BigPercent")
        top.addWidget(self.percent_label)
        top.addStretch(1)
        self.eta_label = label("calculando tempo…", "EtaLabel")
        top.addWidget(self.eta_label)
        pl.addLayout(top)
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(False)
        self.progress_bar.valueChanged.connect(
            lambda value: self.percent_label.setText(f"{value}%")
        )
        pl.addWidget(self.progress_bar)
        bottom = QHBoxLayout()
        self.stage_label = label("Pronto", "StageLabel")
        bottom.addWidget(self.stage_label)
        bottom.addStretch(1)
        self.elapsed_label = label("", "Faint")
        bottom.addWidget(self.elapsed_label)
        pl.addLayout(bottom)
        col.addWidget(prog)

        steps = QFrame()
        steps.setObjectName("Panel")
        sl = QVBoxLayout(steps)
        sl.setContentsMargins(8, 8, 8, 8)
        sl.setSpacing(2)
        self.pipe_steps: list[StepRow] = []
        for i, (title, hint, _stages) in enumerate(PIPE_STEPS):
            step = StepRow(i + 1, title, hint)
            sl.addWidget(step)
            self.pipe_steps.append(step)
        col.addWidget(steps)

        self.error_banner = QFrame()
        self.error_banner.setObjectName("ErrorBanner")
        el = QVBoxLayout(self.error_banner)
        el.setContentsMargins(16, 14, 16, 14)
        el.setSpacing(8)
        el.addWidget(label("Não foi possível concluir", "ErrorTitle"))
        self.error_text = label("", "ErrorText", wrap=True)
        self.error_text.setTextInteractionFlags(Qt.TextSelectableByMouse)
        el.addWidget(self.error_text)
        eb = QHBoxLayout()
        eb.setSpacing(8)
        back = QPushButton("Voltar e ajustar")
        back.setObjectName("Ghost")
        back.setCursor(Qt.PointingHandCursor)
        back.clicked.connect(lambda: self._show_page(PAGE_CONFIG))
        eb.addWidget(back)
        self.retry_button = QPushButton("Tentar de novo")
        self.retry_button.setObjectName("Primary")
        self.retry_button.setCursor(Qt.PointingHandCursor)
        self.retry_button.clicked.connect(self.process)
        eb.addWidget(self.retry_button)
        eb.addStretch(1)
        el.addLayout(eb)
        self.error_banner.setVisible(False)
        col.addWidget(self.error_banner)

        self.run_log_slot = QVBoxLayout()
        self.run_log_slot.addWidget(self.log_box)
        col.addLayout(self.run_log_slot)

        foot = QHBoxLayout()
        foot.setSpacing(12)
        foot.addStretch(1)
        self.run_hint = label(
            "Você pode usar Projetos e Ajustes enquanto isso — avisamos quando terminar.",
            "Faint",
        )
        foot.addWidget(self.run_hint)
        self.cancel_button = QPushButton("Cancelar")
        self.cancel_button.setObjectName("Danger")
        self.cancel_button.setCursor(Qt.PointingHandCursor)
        self.cancel_button.setToolTip("Esc")
        self.cancel_button.setEnabled(False)
        self.cancel_button.clicked.connect(self.cancel_processing)
        foot.addWidget(self.cancel_button)
        col.addLayout(foot)
        col.addStretch(1)
        return page

    def _build_log_box(self) -> CollapsibleBox:
        box = CollapsibleBox("Ver detalhes técnicos (log)", expanded=False)
        head = QHBoxLayout()
        head.addWidget(label("Saída detalhada do processamento", "Faint"))
        head.addStretch(1)
        clear_log = QPushButton("Limpar log")
        clear_log.setObjectName("Link")
        clear_log.setCursor(Qt.PointingHandCursor)
        head.addWidget(clear_log)
        box.set_content_layout(head)
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("Log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(LOG_MAX_LINES)
        self.log_view.setMinimumHeight(220)
        self.log_view.setPlainText("Aguardando um vídeo para processar.")
        clear_log.clicked.connect(self.log_view.clear)
        box.add_widget(self.log_view)
        return box

    # ------------------------------------------------------------------
    # Processamento
    # ------------------------------------------------------------------
    def _on_progress_updated(self, value: int):
        self.progress_bar.setValue(value)
        self._update_eta()
        if self.worker is not None and self._stage_text and self._stage_text != STAGE_LABELS["revisao"]:
            self._set_header_status(f"{self._stage_text} · {value}%", "busy")

    def _update_eta(self):
        if not self._run_started:
            return
        elapsed = time.monotonic() - self._run_started
        value = self.progress_bar.value()
        if value >= 100:
            self.eta_label.setText("concluído")
        elif value >= 8 and elapsed > 8:
            remaining = elapsed * (100 - value) / max(1, value)
            if remaining < 60:
                self.eta_label.setText("≈ menos de 1 min restante")
            else:
                mins = int(round(remaining / 60))
                self.eta_label.setText(f"≈ {_plural(mins, 'min restante', 'min restantes')}")
        else:
            self.eta_label.setText("calculando tempo…")

    def _tick(self):
        if not self._run_started:
            return
        self.elapsed_label.setText(
            f"Tempo decorrido {_fmt_secs(time.monotonic() - self._run_started)}"
        )
        self._update_eta()

    def _start_new_run_ui(self, yt_link, video_path):
        self.error_banner.setVisible(False)
        self.config_banner.setVisible(False)
        self.progress_bar.setValue(0)
        self.log_view.clear()
        self.log_box.set_expanded(False)
        self._step_started = {}
        self._active_step = -1
        for step in self.pipe_steps:
            step.set_state("idle")
        caption_hint = "vídeo vertical 9:16" + (
            " + legendas" if self.options.captions_enabled else ""
        )
        self.pipe_steps[3].set_hint(caption_hint)
        if video_path:
            self._title_url = ""
            self.run_source_title.setText(Path(video_path).name)
        else:
            # Mostra o link ate o yt-dlp devolver o titulo (ver _on_video_title).
            self._title_url = yt_link or ""
            self.run_source_title.setText(self._title_url)
            self.titles.request(self._title_url)
        active_preset_id = detect_active_preset(self.options)
        cap = (
            VIRAL_PRESETS[active_preset_id].name
            if self.options.captions_enabled and active_preset_id in VIRAL_PRESETS
            else ("legenda personalizada" if self.options.captions_enabled else "sem legenda")
        )
        self.run_source_meta.setText(
            f"{get_layout(self.options.layout_id).name} · {cap} · "
            f"até {_plural(self.options.max_clips, 'corte', 'cortes')}"
        )
        self.stage_label.setText("Etapa 1 de 5 · Iniciando")
        self.eta_label.setText("calculando tempo…")
        self.elapsed_label.setText("")
        self._run_started = time.monotonic()
        self._clock.start()
        self._show_page(PAGE_RUN)

    def _on_video_title(self, url: str, title: str):
        # Respostas de um link que ja saiu do campo/da tela sao ignoradas.
        if url == self._linked_url():
            if title:
                self.source_hint.setText(
                    f"✓ {title}  ·  Pressione Enter para gerar os cortes."
                )
            else:
                self.source_hint.setText(
                    "✓ Link reconhecido. Pressione Enter para gerar os cortes."
                )
        if title and url == self._title_url:
            self.run_source_title.setText(title)
            self.run_source_title.setToolTip(f"{title}\n{url}")

    def process(self):
        if self.worker is not None:
            return
        yt_link, video_path = self._active_source()
        if not yt_link and not video_path:
            QMessageBox.information(
                self,
                "Nada para processar",
                "Cole o link de um vídeo ou escolha um arquivo no passo 1.",
            )
            return
        if video_path and not Path(video_path).is_file():
            QMessageBox.warning(
                self, "Arquivo não encontrado", f"O vídeo não existe mais:\n{video_path}"
            )
            self.clear_video()
            return
        issues = self._environment_issues()
        issues += missing_requirements(
            get_layout(self.options.layout_id), self.options.aux_image_path
        )
        if self.options.aux_audio_path and not Path(self.options.aux_audio_path).is_file():
            issues.append("A música de fundo escolhida não existe mais (Ajustes → Formato).")
        if issues:
            self._refresh_env_status()
            QMessageBox.warning(
                self,
                "Falta pouco",
                "Antes de gerar os cortes, resolva:\n\n• " + "\n• ".join(issues),
            )
            return

        self.options.captions_enabled = self.captions_checkbox.isChecked()
        self.options.review_before_render = self.review_checkbox.isChecked()
        self.options.focus_instruction = self.focus_input.toPlainText().strip()

        self._start_new_run_ui(yt_link, video_path)
        self.set_busy(True)
        # Copia: mudar Ajustes durante o processamento não afeta o vídeo em andamento.
        self.worker = self.controller.start_pipeline(
            yt_link=yt_link,
            video_path=video_path,
            output_dir=self.output_dir,
            options=copy.deepcopy(self.options),
        )
        if not self.worker:
            self.worker = None
            self.set_busy(False)
            self._clock.stop()
            self._run_started = 0.0
            self._show_page(PAGE_CONFIG)
            self._update_process_enabled()

    def cancel_processing(self):
        if self.controller.cancel_pipeline():
            self.cancel_button.setEnabled(False)
            self.cancel_button.setText("Cancelando…")
            self.stage_label.setText("Cancelando…")
            self._set_header_status("Cancelando…", "busy")
            self.log_view.appendPlainText("Solicitando cancelamento do pipeline...")

    def set_busy(self, busy: bool):
        self.select_button.setEnabled(not busy)
        self.clear_file_button.setEnabled(not busy)
        self.change_file_button.setEnabled(not busy)
        self.cancel_button.setEnabled(busy)
        self.cancel_button.setVisible(busy)
        self.cancel_button.setText("Cancelar")
        self.run_hint.setVisible(busy)
        self.output_button.setEnabled(not busy)
        self.reset_output_button.setEnabled(not busy)
        self.video_link.setEnabled(not busy)
        if busy:
            self._set_header_status("Processando…", "busy")
        else:
            self.worker = None
        self._update_process_enabled()

    def _step_index(self, stage: str) -> int | None:
        return next(
            (i for i, (_, _, stages) in enumerate(PIPE_STEPS) if stage in stages), None
        )

    def on_stage(self, stage: str):
        stage_text = STAGE_LABELS.get(stage, stage)
        if stage == "concluido":
            self._set_header_status("Concluído", "done")
            self._finish_steps()
            self.stage_label.setText("Concluído")
            return
        active = self._step_index(stage)
        if active is None:
            self.stage_label.setText(stage_text)
            self._set_header_status(stage_text, "busy")
            return
        now = time.monotonic()
        if active != self._active_step:
            for index in range(len(self.pipe_steps)):
                if index < active and self.pipe_steps[index].property("state") != "done":
                    started = self._step_started.get(index)
                    took = f"concluído · {_fmt_secs(now - started)}" if started else "concluído"
                    self.pipe_steps[index].set_state("done", took)
            self._step_started.setdefault(active, now)
            self._active_step = active
        status = "aguardando você" if stage == "revisao" else "em andamento"
        self.pipe_steps[active].set_state("active", status)
        for index in range(active + 1, len(self.pipe_steps)):
            self.pipe_steps[index].set_state("idle")
        self._stage_text = stage_text
        self.stage_label.setText(f"Etapa {active + 1} de {len(PIPE_STEPS)} · {stage_text}")
        pill = stage_text if stage == "revisao" else f"{stage_text} · {self.progress_bar.value()}%"
        self._set_header_status(pill, "busy")

    def _finish_steps(self):
        now = time.monotonic()
        for index, step in enumerate(self.pipe_steps):
            if step.property("state") != "done":
                started = self._step_started.get(index)
                took = f"concluído · {_fmt_secs(now - started)}" if started else "concluído"
                step.set_state("done", took)

    def on_log(self, line: str):
        self.log_view.appendPlainText(line)
        self.log_view.verticalScrollBar().setValue(
            self.log_view.verticalScrollBar().maximum()
        )

    def _notify_if_away(self, title: str, body: str, action_text: str):
        away = self.main_stack.currentIndex() != 0 or not self.isActiveWindow()
        if away:
            self.toast.show_message(
                title,
                body,
                icon="✓",
                action_text=action_text,
                action=lambda: self.workspace_button.setChecked(True),
            )
            QApplication.alert(self)

    def on_finished(self, result: dict):
        self._refresh_performance()
        self.set_busy(False)
        self._clock.stop()
        clips = result.get("clips", [])
        self.clip_paths = result.get("clip_paths", []) or []
        self.report_path = result.get("report_path")

        for clip in clips:
            self.log_view.appendPlainText(
                f"[{clip.get('start')} - {clip.get('end')}] "
                f"{clip.get('category', '')} ({clip.get('viral_score')}) "
                f"{clip.get('title', '')}"
            )
            justification = clip.get("justification") or clip.get("analysis", "")
            self.log_view.appendPlainText(f"  Justificativa: {justification}")
        self.log_view.appendPlainText(f"\nClipes salvos: {len(self.clip_paths)}")

        self.progress_bar.setValue(100)
        self._finish_steps()
        self.stage_label.setText("Concluído")
        n = len(clips)
        self._set_header_status(
            f"Concluído · {_plural(n, 'corte', 'cortes')}", "done"
        )
        self._run_started = 0.0
        self._render_results(clips, self.clip_paths, self.report_path)
        self.log_box.set_expanded(False)
        self._show_page(PAGE_RESULTS)
        self.report_button.setEnabled(bool(self.report_path))
        self.open_folder_button.setEnabled(bool(self.clip_paths or self.report_path))
        if not clips:
            self.log_view.appendPlainText(
                "Nenhum corte atingiu a nota mínima. Tente 'Rigor da IA: Mais cortes' "
                "ou mude a instrução para a IA e gere de novo (a transcrição fica em cache)."
            )
        self._notify_if_away(
            "Cortes prontos" if n else "Processamento concluído",
            f"{_plural(n, 'corte gerado', 'cortes gerados')}.",
            "Ver cortes",
        )

    def _on_review_requested(self, clips):
        from PySide6.QtWidgets import QDialog

        from gui.review_dialog import ClipReviewDialog

        self.workspace_button.setChecked(True)
        QApplication.alert(self)
        dialog = ClipReviewDialog(list(clips or []), self)
        if dialog.exec() == QDialog.Accepted:
            self.controller.submit_review(dialog.selected_clips())
        else:
            self.controller.submit_review([])

    def on_cancelled(self, message: str):
        self._refresh_performance()
        self.set_busy(False)
        self._clock.stop()
        self._run_started = 0.0
        self.eta_label.setText("")
        self.stage_label.setText("Cancelado")
        self._set_header_status("Cancelado", "idle")
        for step in self.pipe_steps:
            if step.property("state") == "active":
                step.set_state("idle", "cancelado")
        self.log_view.appendPlainText(f"[CANCELADO] {message}")
        self.config_banner.setText(
            "Processamento cancelado. Ajuste o que quiser e clique em “Gerar cortes” para tentar de novo."
        )
        self.config_banner.setVisible(True)
        self._show_page(PAGE_CONFIG)

    def on_failed(self, error: str):
        self._refresh_performance()
        self.set_busy(False)
        self._clock.stop()
        self._run_started = 0.0
        self.eta_label.setText("")
        if 0 <= self._active_step < len(PIPE_STEPS):
            self.stage_label.setText(
                f"Parou na etapa {self._active_step + 1} de {len(PIPE_STEPS)} · "
                f"{PIPE_STEPS[self._active_step][0]}"
            )
        else:
            self.stage_label.setText("Erro")
        self._set_header_status("Erro", "error")
        for step in self.pipe_steps:
            if step.property("state") == "active":
                step.set_state("error")
        self.log_view.appendPlainText(f"[ERRO] {error}")
        self.error_text.setText(friendly_error(error))
        self.error_banner.setVisible(True)
        self.log_box.set_expanded(True)
        self._show_page(PAGE_RUN)
        self.cancel_button.setVisible(False)
        self._notify_if_away("Não foi possível concluir", "Veja o motivo na tela Cortar.", "Ver")

    def start_new_video(self):
        self.clear_video()
        self.video_link.clear()
        self.config_banner.setVisible(False)
        self._set_header_status("Pronto", "idle")
        self._show_page(PAGE_CONFIG)
        self.video_link.setFocus()
