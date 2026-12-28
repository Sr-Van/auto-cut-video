"""Página "Novo corte": montagem das etapas de configuração."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.captions.presets import VIRAL_PRESETS, visible_presets
from core.layouts import visible_layouts
from gui.settings_dialog import SettingsDialog
from gui.widgets import (
    CompactPresetCard,
    ElidedLabel,
    FormatOption,
    label,
    PhonePreviewWidget,
    Segmented,
    separator,
    Switch,
)
from gui.window.common import (
    DURATION_CHOICES,
    PREVIEW_COL_WIDTH,
    QUICK_PRESETS_SHOWN,
    RIGOR_CHOICES,
)


class ConfigPageMixin:
    """Página "Novo corte": montagem das etapas de configuração."""

    # --- Passos da configuração ---------------------------------------
    def _step(self, number: int, title: str, hint: str = ""):
        frame = QFrame()
        frame.setObjectName("StepSection")
        col = QVBoxLayout(frame)
        col.setContentsMargins(0, 0, 0, 16)
        col.setSpacing(10)
        head = QHBoxLayout()
        head.setSpacing(10)
        badge = label(str(number), "StepNum")
        badge.setAlignment(Qt.AlignCenter)
        badge.setFixedSize(24, 24)
        badge.setProperty("state", "idle")
        head.addWidget(badge)
        head.addWidget(label(title, "StepTitleBig"))
        if hint:
            head.addWidget(label(hint, "Faint"))
        head.addStretch(1)
        col.addLayout(head)
        return frame, col, head, badge

    @staticmethod
    def _set_badge(badge: QLabel, number: int, state: str):
        badge.setText("✓" if state == "done" else str(number))
        badge.setProperty("state", state)
        badge.style().unpolish(badge)
        badge.style().polish(badge)

    def _build_config_page(self) -> QWidget:
        page = QWidget()
        page.setObjectName("Root")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(12)

        title_row = QHBoxLayout()
        title_row.setSpacing(14)
        title_row.addWidget(label("Novo corte", "PageTitle"))
        title_row.addWidget(
            label("Escolha o vídeo e o formato, decida se quer legendas e gere os cortes", "Muted")
        )
        title_row.addStretch(1)
        outer.addLayout(title_row)

        self.config_banner = label("", "InfoBanner", wrap=True)
        self.config_banner.setVisible(False)
        outer.addWidget(self.config_banner)

        grid = QHBoxLayout()
        grid.setSpacing(32)
        steps = QVBoxLayout()
        steps.setSpacing(0)
        steps.addWidget(self._build_source_step())
        steps.addWidget(separator())
        steps.addSpacing(14)
        steps.addWidget(self._build_format_step())
        steps.addWidget(separator())
        steps.addSpacing(14)
        steps.addWidget(self._build_caption_step())
        steps.addWidget(separator())
        steps.addSpacing(14)
        steps.addWidget(self._build_cuts_step())
        steps.addStretch(1)
        grid.addLayout(steps, 1)
        preview_holder = QWidget()
        preview_holder.setFixedWidth(PREVIEW_COL_WIDTH)
        preview_holder.setLayout(self._build_preview_column())
        grid.addWidget(preview_holder, 0, Qt.AlignTop)
        outer.addLayout(grid, 1)
        return page

    def _build_config_footer(self) -> QWidget:
        """Barra fixa com o botao principal: sempre visivel, sem rolar."""
        footer = QFrame()
        footer.setObjectName("ActionFooter")
        row = QHBoxLayout(footer)
        row.setContentsMargins(24, 12, 24, 12)
        row.addStretch(1)
        inner = QWidget()
        inner.setMaximumWidth(1120)
        il = QHBoxLayout(inner)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(32)
        il.addLayout(self._build_action_bar(), 1)
        il.addSpacing(PREVIEW_COL_WIDTH)
        row.addWidget(inner, 100)
        row.addStretch(1)
        return footer

    def _build_source_step(self) -> QWidget:
        frame, col, _head, self.source_badge = self._step(1, "Vídeo", "link ou arquivo · um por vez")

        self.source_drop = QFrame()
        self.source_drop.setObjectName("SourceDrop")
        self.source_drop.setProperty("drag", "false")
        drop = QVBoxLayout(self.source_drop)
        drop.setContentsMargins(14, 14, 14, 12)
        drop.setSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.video_link = QLineEdit()
        self.video_link.setPlaceholderText(
            "Cole aqui o link do YouTube — ou arraste um arquivo de vídeo para a janela"
        )
        self.video_link.setClearButtonEnabled(True)
        self.video_link.textChanged.connect(self._on_link_edited)
        self.video_link.returnPressed.connect(self._run_process_shortcut)
        row.addWidget(self.video_link, 1)
        self.select_button = QPushButton("Procurar arquivo")
        self.select_button.setObjectName("Ghost")
        self.select_button.setCursor(Qt.PointingHandCursor)
        self.select_button.setToolTip("Ctrl+O")
        self.select_button.clicked.connect(self.select_video)
        row.addWidget(self.select_button)
        drop.addLayout(row)
        self.source_hint = label(
            "Links do YouTube ou arquivos MP4, MKV, MOV, AVI, WEBM, M4V  ·  "
            "Ctrl+O procura um arquivo  ·  Enter gera os cortes",
            "SourceHint",
            wrap=True,
        )
        self.source_hint.setProperty("state", "idle")
        drop.addWidget(self.source_hint)
        col.addWidget(self.source_drop)

        self.file_selected_card = QFrame()
        self.file_selected_card.setObjectName("FileSelected")
        sel_row = QHBoxLayout(self.file_selected_card)
        sel_row.setContentsMargins(12, 10, 12, 10)
        sel_row.setSpacing(12)
        self.file_badge = QLabel("MP4")
        self.file_badge.setObjectName("FileSelectedBadge")
        self.file_badge.setAlignment(Qt.AlignCenter)
        self.file_badge.setFixedSize(42, 34)
        sel_row.addWidget(self.file_badge)
        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        self.path_label = ElidedLabel("Nenhum vídeo selecionado", "FileName")
        self.file_size_label = ElidedLabel("—", "Faint")
        info_col.addWidget(self.path_label)
        info_col.addWidget(self.file_size_label)
        sel_row.addLayout(info_col, 1)
        self.change_file_button = QPushButton("Trocar")
        self.change_file_button.setObjectName("Ghost")
        self.change_file_button.setCursor(Qt.PointingHandCursor)
        self.change_file_button.clicked.connect(self.select_video)
        sel_row.addWidget(self.change_file_button)
        self.clear_file_button = QPushButton("✕")
        self.clear_file_button.setObjectName("IconBtn")
        self.clear_file_button.setCursor(Qt.PointingHandCursor)
        self.clear_file_button.setToolTip("Remover arquivo e usar um link")
        self.clear_file_button.clicked.connect(self.clear_video)
        sel_row.addWidget(self.clear_file_button)
        self.file_selected_card.setVisible(False)
        col.addWidget(self.file_selected_card)

        out_row = QHBoxLayout()
        out_row.setSpacing(8)
        out_row.addWidget(label("Salvar em", "Faint"))
        self.output_label = ElidedLabel(self.output_dir, "OutputPath")
        out_row.addWidget(self.output_label, 1)
        self.output_button = QPushButton("Alterar…")
        self.output_button.setObjectName("Link")
        self.output_button.setCursor(Qt.PointingHandCursor)
        self.output_button.clicked.connect(self.select_output_dir)
        out_row.addWidget(self.output_button)
        self.reset_output_button = QPushButton("Usar padrão")
        self.reset_output_button.setObjectName("Link")
        self.reset_output_button.setCursor(Qt.PointingHandCursor)
        self.reset_output_button.setToolTip("Usar a pasta padrão do projeto")
        self.reset_output_button.clicked.connect(self.reset_output_dir)
        out_row.addWidget(self.reset_output_button)
        col.addLayout(out_row)
        return frame

    def _build_format_step(self) -> QWidget:
        frame, col, _head, self.format_badge = self._step(
            2, "Formato", "como o vídeo é enquadrado no 9:16"
        )
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self.format_cards: dict[str, FormatOption] = {}
        for idx, (lid, lay) in enumerate(visible_layouts().items()):
            card = FormatOption(lay)
            card.clicked.connect(self._on_format_clicked)
            self.format_cards[lid] = card
            grid.addWidget(card, idx // 3, idx % 3)
        for c in range(3):
            grid.setColumnStretch(c, 1)
        col.addLayout(grid)

        # formato descontinuado em uso: oferece outro, nunca troca sozinho
        self.replace_format_row = QWidget()
        replace_row = QHBoxLayout(self.replace_format_row)
        replace_row.setContentsMargins(0, 0, 0, 0)
        replace_row.setSpacing(8)
        self.replace_format_note = label("", "Faint")
        replace_row.addWidget(self.replace_format_note)
        self.replace_format_button = QPushButton("")
        self.replace_format_button.setObjectName("Ghost")
        self.replace_format_button.setCursor(Qt.PointingHandCursor)
        self.replace_format_button.clicked.connect(self._replace_old_format)
        replace_row.addWidget(self.replace_format_button)
        replace_row.addStretch(1)
        self.replace_format_row.setVisible(False)
        col.addWidget(self.replace_format_row)

        warn_row = QHBoxLayout()
        warn_row.setSpacing(8)
        self.format_warning = label("", "WarnText", wrap=True)
        warn_row.addWidget(self.format_warning, 1)
        self.format_warning_button = QPushButton("Escolher em Ajustes → Formato")
        self.format_warning_button.setObjectName("Link")
        self.format_warning_button.setCursor(Qt.PointingHandCursor)
        self.format_warning_button.clicked.connect(
            lambda: self.open_settings(SettingsDialog.PAGE_FORMAT)
        )
        warn_row.addWidget(self.format_warning_button)
        self.format_warning_holder = QWidget()
        self.format_warning_holder.setLayout(warn_row)
        self.format_warning_holder.setVisible(False)
        col.addWidget(self.format_warning_holder)
        return frame

    def _build_caption_step(self) -> QWidget:
        frame, col, head, self.caption_badge = self._step(3, "Legendas", "opcional")
        self.captions_checkbox = Switch("Usar legendas")
        self.captions_checkbox.setChecked(self.options.captions_enabled)
        self.captions_checkbox.toggled.connect(self.on_captions_toggled)
        head.addWidget(self.captions_checkbox)

        self.caption_body = QWidget()
        body = QVBoxLayout(self.caption_body)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        self.preset_row = QHBoxLayout()
        self.preset_row.setSpacing(8)
        body.addLayout(self.preset_row)
        self.preset_cards: dict[str, CompactPresetCard] = {}
        self._shown_presets: list[str] = []
        self.more_presets_button = QPushButton(f"Ver todos ({len(visible_presets())}) →")
        self.more_presets_button.setObjectName("MoreCard")
        self.more_presets_button.setCursor(Qt.PointingHandCursor)
        self.more_presets_button.setFixedHeight(CompactPresetCard.HEIGHT)
        self.more_presets_button.setToolTip("Todos os estilos e ajustes finos de fonte, cor e posição")
        self.more_presets_button.clicked.connect(
            lambda: self.open_settings(SettingsDialog.PAGE_CAPTION)
        )
        self.custom_preset_note = label(
            "Estilo personalizado em uso (ajustado em Ajustes → Legenda).", "Faint"
        )
        body.addWidget(self.custom_preset_note)
        # formato antigo em uso: oferece o equivalente, nunca troca sozinho
        self.replace_preset_row = QWidget()
        replace_row = QHBoxLayout(self.replace_preset_row)
        replace_row.setContentsMargins(0, 0, 0, 0)
        replace_row.setSpacing(8)
        self.replace_preset_note = label("", "Faint")
        replace_row.addWidget(self.replace_preset_note)
        self.replace_preset_button = QPushButton("")
        self.replace_preset_button.setObjectName("Ghost")
        self.replace_preset_button.setCursor(Qt.PointingHandCursor)
        self.replace_preset_button.clicked.connect(self._replace_old_preset)
        replace_row.addWidget(self.replace_preset_button)
        replace_row.addStretch(1)
        self.replace_preset_row.setVisible(False)
        body.addWidget(self.replace_preset_row)
        col.addWidget(self.caption_body)

        self.caption_off_note = label(
            "Os cortes saem sem legenda. Ligue “Usar legendas” para escolher um estilo.",
            "Faint",
        )
        col.addWidget(self.caption_off_note)
        self._build_preset_strip(list(visible_presets())[:QUICK_PRESETS_SHOWN])
        return frame

    def _build_preset_strip(self, preset_ids: list[str]):
        while self.preset_row.count():
            item = self.preset_row.takeAt(0)
            w = item.widget()
            if w is not None and w is not self.more_presets_button:
                w.deleteLater()
        self.preset_cards = {}
        for pid in preset_ids:
            card = CompactPresetCard(VIRAL_PRESETS[pid])
            card.clicked.connect(self.select_quick_preset)
            self.preset_cards[pid] = card
            self.preset_row.addWidget(card, 1)
        self.preset_row.addWidget(self.more_presets_button, 1)
        self._shown_presets = list(preset_ids)

    def _build_cuts_step(self) -> QWidget:
        frame, col, head, self.cuts_badge = self._step(4, "Cortes", "quantos e de que tipo")
        self.focus_toggle = QPushButton("+ Instrução para a IA (opcional)")
        self.focus_toggle.setObjectName("DashedButton")
        self.focus_toggle.setCursor(Qt.PointingHandCursor)
        self.focus_toggle.clicked.connect(self._toggle_focus_input)
        head.addWidget(self.focus_toggle)

        row = QHBoxLayout()
        row.setSpacing(18)

        box = QVBoxLayout()
        box.setSpacing(5)
        box.addWidget(label("Quantos cortes", "FieldLabel"))
        self.quick_max_clips = QSpinBox()
        self.quick_max_clips.setRange(1, 50)
        self.quick_max_clips.setMinimumWidth(90)
        self.quick_max_clips.valueChanged.connect(self._on_quick_params_changed)
        box.addWidget(self.quick_max_clips)
        box.addStretch(1)
        row.addLayout(box)

        box = QVBoxLayout()
        box.setSpacing(5)
        box.addWidget(label("Duração", "FieldLabel"))
        self.duration_seg = Segmented([name for name, _lo, _hi in DURATION_CHOICES])
        self.duration_seg.setToolTip(
            "  ·  ".join(f"{name}: {lo}–{hi}s" for name, lo, hi in DURATION_CHOICES)
        )
        self.duration_seg.setObjectName("ChoiceSeg")
        self.duration_seg.changed.connect(self._on_duration_choice)
        box.addWidget(self.duration_seg)
        self.duration_hint = label("", "Faint")
        box.addWidget(self.duration_hint)
        box.addStretch(1)
        row.addLayout(box)

        box = QVBoxLayout()
        box.setSpacing(5)
        box.addWidget(label("Rigor da IA", "FieldLabel"))
        self.rigor_seg = Segmented([name for name, _ in RIGOR_CHOICES])
        self.rigor_seg.setToolTip(
            "Mais cortes = nota mínima 6 · Equilibrado = 8 · Só os melhores = 9"
        )
        self.rigor_seg.setObjectName("ChoiceSeg")
        self.rigor_seg.changed.connect(self._on_rigor_choice)
        box.addWidget(self.rigor_seg)
        self.rigor_hint = label("", "Faint")
        box.addWidget(self.rigor_hint)
        box.addStretch(1)
        row.addLayout(box)
        row.addStretch(1)
        col.addLayout(row)

        self.focus_input = QPlainTextEdit()
        self.focus_input.setPlaceholderText(
            "Ex.: foque em polêmicas entre jogadores e técnicos · priorize dicas práticas"
        )
        self.focus_input.setPlainText(self.options.focus_instruction)
        self.focus_input.setFixedHeight(60)
        self.focus_input.setTabChangesFocus(True)
        self.focus_input.textChanged.connect(self._on_focus_edited)
        self.focus_input.setVisible(False)
        col.addWidget(self.focus_input)
        self._sync_focus_toggle()

        self.review_checkbox = Switch("Revisar cortes antes de renderizar")
        self.review_checkbox.setChecked(self.options.review_before_render)
        self.review_checkbox.setToolTip(
            "Pausa após a análise de IA para aprovar cortes e ajustar início/fim antes de renderizar"
        )
        self.review_checkbox.toggled.connect(self.on_review_toggled)
        col.addWidget(self.review_checkbox)
        return frame

    def _build_action_bar(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(8)
        self.process_button = QPushButton("Gerar cortes")
        self.process_button.setObjectName("ProcessButton")
        self.process_button.setCursor(Qt.PointingHandCursor)
        self.process_button.clicked.connect(self.process)
        col.addWidget(self.process_button)

        sum_row = QHBoxLayout()
        sum_row.setSpacing(6)
        self.config_summary = label("", "Faint")
        sum_row.addWidget(self.config_summary)
        self.summary_edit_button = QPushButton("alterar em Ajustes")
        self.summary_edit_button.setObjectName("LinkUnderline")
        self.summary_edit_button.setCursor(Qt.PointingHandCursor)
        self.summary_edit_button.clicked.connect(
            lambda: self.open_settings(SettingsDialog.PAGE_ADVANCED)
        )
        sum_row.addWidget(self.summary_edit_button)
        sum_row.addStretch(1)
        col.addLayout(sum_row)

        self.env_status_label = label("", "FieldHint", wrap=True)
        self.env_status_label.setTextFormat(Qt.RichText)
        col.addWidget(self.env_status_label)
        return col

    def _build_preview_column(self) -> QVBoxLayout:
        col = QVBoxLayout()
        col.setSpacing(8)
        head = QHBoxLayout()
        head.addWidget(label("Prévia", "StepTitleBig"))
        head.addStretch(1)
        self.preview_ratio = label("9:16", "MiniPill")
        head.addWidget(self.preview_ratio)
        col.addLayout(head)
        self.phone_preview = PhonePreviewWidget(phone_width=180)
        col.addWidget(self.phone_preview, 0, Qt.AlignHCenter)
        self.preview_caption_state = label("", "Muted", wrap=True)
        self.preview_caption_state.setAlignment(Qt.AlignCenter)
        col.addWidget(self.preview_caption_state)
        self.preview_resolution = label("1080 × 1920", "Faint")
        self.preview_resolution.setAlignment(Qt.AlignCenter)
        col.addWidget(self.preview_resolution)
        col.addStretch(1)
        holder = QVBoxLayout()
        holder.addLayout(col)
        return holder
