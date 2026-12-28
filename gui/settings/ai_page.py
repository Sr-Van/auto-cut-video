"""Ajustes de cortes, contas de IA, chaves de API e opções avançadas."""

from PySide6.QtCore import Qt, QThreadPool
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QListWidget,
    QPushButton,
    QSpinBox,
    QWidget,
)

from gui.ai_model_picker import AIModelPicker
from gui.settings.api_key_test import _KeyTestJob
from gui.settings.common import _field_box
from gui.widgets import label, separator, Switch


class AiPageMixin:
    """Ajustes de cortes, contas de IA, chaves de API e opções avançadas."""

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
