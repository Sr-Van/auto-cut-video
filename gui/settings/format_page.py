"""Ajustes de enquadramento, formato do short e itens auxiliares."""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from core.layouts import get_layout, visible_layouts
from gui.settings.common import _field_box, ColorButton, RESOLUTIONS
from gui.widgets import (
    FontComboBox,
    label,
    LayoutGrid,
    PhonePreviewWidget,
    separator,
    Switch,
)


class FormatPageMixin:
    """Ajustes de enquadramento, formato do short e itens auxiliares."""

    # --- Abas ---------------------------------------------------------
    def _build_video_tab(self) -> QWidget:
        pane = QWidget()
        pane.setObjectName("Root")
        layout = QVBoxLayout(pane)
        layout.setContentsMargins(20, 18, 20, 18)
        layout.setSpacing(14)

        layout.addWidget(label("Enquadramento vertical", "SectionTitle"))

        grid1 = QGridLayout()
        grid1.setHorizontalSpacing(14)
        grid1.setVerticalSpacing(12)

        self.zoom = QDoubleSpinBox()
        self.zoom.setRange(1.0, 3.0)
        self.zoom.setSingleStep(0.05)
        self.zoom.setDecimals(2)
        grid1.addWidget(_field_box("Zoom do vídeo", self.zoom, "1.0 – 3.0"), 0, 0)

        self.blur = QDoubleSpinBox()
        self.blur.setRange(0.0, 50.0)
        self.blur.setSingleStep(0.5)
        self.blur.setDecimals(1)
        grid1.addWidget(
            _field_box("Desfoque do fundo", self.blur, "0 – 50"), 0, 1
        )

        self.bg_brightness = QDoubleSpinBox()
        self.bg_brightness.setRange(-0.5, 0.5)
        self.bg_brightness.setSingleStep(0.02)
        self.bg_brightness.setDecimals(2)
        grid1.addWidget(
            _field_box("Brilho do fundo", self.bg_brightness, "-0.5 – 0.5"),
            0,
            2,
        )

        self.resolution = QComboBox()
        for res_label, width, height in RESOLUTIONS:
            self.resolution.addItem(res_label, (width, height))
        grid1.addWidget(_field_box("Resolução de saída", self.resolution), 1, 0)

        layout.addLayout(grid1)
        layout.addWidget(separator())
        layout.addWidget(label("Codificação de vídeo", "SectionTitle"))

        grid2 = QGridLayout()
        grid2.setHorizontalSpacing(14)
        grid2.setVerticalSpacing(12)

        self.crf = QSpinBox()
        self.crf.setRange(0, 51)
        grid2.addWidget(
            _field_box("Qualidade (CRF)", self.crf, "0 – 51"), 0, 0
        )

        self.preset = QComboBox()
        self.preset.addItems(
            ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium"]
        )
        grid2.addWidget(_field_box("Preset de CPU", self.preset), 0, 1)

        self.encoder = QComboBox()
        self.encoder.addItems(
            ["auto", "libx264", "h264_nvenc", "h264_qsv", "h264_amf"]
        )
        grid2.addWidget(_field_box("Encoder H.264", self.encoder), 0, 2)

        layout.addLayout(grid2)

        self.audio_normalize = Switch("Normalizar volume (-14 LUFS)")
        layout.addWidget(self.audio_normalize)

        note = label(
            "O modo 'auto' utiliza aceleração por placa de vídeo (NVENC/QSV/AMF) quando disponível "
            "e recorre ao libx264 como fallback. Valores menores de CRF produzem maior qualidade visual.",
            "Note",
            wrap=True,
        )
        layout.addWidget(note)
        layout.addStretch(1)
        return pane

    def _build_format_tab(self) -> QWidget:
        """Formato do short (pre-definido) + itens auxiliares condicionais."""
        pane = QWidget()
        pane.setObjectName("Root")
        outer = QHBoxLayout(pane)
        outer.setContentsMargins(20, 18, 8, 18)
        outer.setSpacing(20)

        holder = QWidget()
        holder.setObjectName("Root")
        col = QVBoxLayout(holder)
        col.setContentsMargins(0, 0, 8, 0)
        col.setSpacing(12)

        col.addWidget(label("Formato do short", "SectionTitle"))
        col.addWidget(
            label(
                "Escolha uma vez: todos os próximos cortes saem neste formato.",
                "FieldHint",
                wrap=True,
            )
        )
        self.layout_grid = LayoutGrid(visible_layouts(), columns=2)
        self.layout_grid.layout_selected.connect(self._on_layout_selected)
        col.addWidget(self.layout_grid)
        self.old_layout_note = label("", "FieldHint", wrap=True)
        self.old_layout_note.setVisible(False)
        col.addWidget(self.old_layout_note)

        col.addWidget(label("Itens auxiliares", "SectionTitle"))

        # --- Texto da faixa (so formatos com texto)
        self.text_box = QWidget()
        tgrid = QGridLayout(self.text_box)
        tgrid.setContentsMargins(0, 0, 0, 0)
        tgrid.setHorizontalSpacing(14)
        tgrid.setVerticalSpacing(10)
        self.layout_text_source = QComboBox()
        self.layout_text_source.addItem("Gancho gerado pela IA", "hook")
        self.layout_text_source.addItem("Título do corte", "title")
        self.layout_text_source.addItem("Texto fixo", "custom")
        tgrid.addWidget(_field_box("Texto da faixa", self.layout_text_source), 0, 0)
        self.layout_custom_text = QLineEdit()
        self.layout_custom_text.setPlaceholderText("Ex.: SIGA PARA MAIS CORTES")
        tgrid.addWidget(_field_box("Texto fixo", self.layout_custom_text), 0, 1)
        self.layout_band_color = ColorButton("#D90A0A")
        tgrid.addWidget(_field_box("Cor da faixa", self.layout_band_color), 1, 0)
        self.layout_text_color = ColorButton("#FFFFFF")
        tgrid.addWidget(_field_box("Cor do texto", self.layout_text_color), 1, 1)
        self.layout_text_font = FontComboBox(
            sample_text="Texto da faixa · ABC 123"
        )
        self._populate_font_combo(self.layout_text_font)
        tgrid.addWidget(_field_box("Fonte da faixa", self.layout_text_font), 2, 0)
        switches = QVBoxLayout()
        switches.setSpacing(6)
        self.layout_text_uppercase = Switch("Maiúsculas")
        self.layout_band_border = Switch("Linhas em cima e embaixo")
        switches.addWidget(self.layout_text_uppercase)
        switches.addWidget(self.layout_band_border)
        tgrid.addLayout(switches, 2, 1)
        self.layout_text_size = QSpinBox()
        self.layout_text_size.setRange(30, 220)
        self.layout_text_size.setSingleStep(5)
        self.layout_text_size.setSuffix(" px")
        self.layout_text_size.setToolTip(
            "Tamanho máximo do texto (em px para 1080×1920). Se o texto não "
            "couber, ele diminui sozinho em vez de ser cortado."
        )
        tgrid.addWidget(
            _field_box("Tamanho do texto", self.layout_text_size, "máximo"), 3, 0
        )
        self.layout_text_margin = QSpinBox()
        self.layout_text_margin.setRange(0, 300)
        self.layout_text_margin.setSingleStep(10)
        self.layout_text_margin.setSuffix(" px")
        self.layout_text_margin.setToolTip(
            "Espaço livre em cada lado (em px para 1080 de largura). As linhas "
            "tracejadas na prévia mostram o limite; ~90 px evita as bordas e "
            "os botões do YouTube Shorts."
        )
        tgrid.addWidget(
            _field_box("Margem lateral", self.layout_text_margin, "por lado"), 3, 1
        )
        col.addWidget(self.text_box)

        # --- Imagem auxiliar (so formatos que exigem)
        self.image_box = QWidget()
        irow = QHBoxLayout(self.image_box)
        irow.setContentsMargins(0, 0, 0, 0)
        irow.setSpacing(6)
        self.aux_image_path = QLineEdit()
        self.aux_image_path.setReadOnly(True)
        self.aux_image_path.setObjectName("MonoInput")
        self.aux_image_path.setPlaceholderText("Nenhuma imagem escolhida")
        pick_img = QPushButton("Escolher...")
        pick_img.setObjectName("Ghost")
        pick_img.clicked.connect(self._choose_aux_image)
        clear_img = QPushButton("✕")
        clear_img.setObjectName("IconBtn")
        clear_img.setToolTip("Remover imagem")
        clear_img.clicked.connect(lambda: self._set_aux_path(self.aux_image_path, ""))
        irow.addWidget(self.aux_image_path, 1)
        irow.addWidget(pick_img)
        irow.addWidget(clear_img)
        self.image_field = _field_box("Imagem auxiliar", self.image_box, "PNG ou JPG")
        col.addWidget(self.image_field)

        # --- Musica de fundo (qualquer formato)
        audio_holder = QWidget()
        arow = QHBoxLayout(audio_holder)
        arow.setContentsMargins(0, 0, 0, 0)
        arow.setSpacing(6)
        self.aux_audio_path = QLineEdit()
        self.aux_audio_path.setReadOnly(True)
        self.aux_audio_path.setObjectName("MonoInput")
        self.aux_audio_path.setPlaceholderText("Sem música")
        pick_audio = QPushButton("Escolher...")
        pick_audio.setObjectName("Ghost")
        pick_audio.clicked.connect(self._choose_aux_audio)
        clear_audio = QPushButton("✕")
        clear_audio.setObjectName("IconBtn")
        clear_audio.setToolTip("Remover música")
        clear_audio.clicked.connect(lambda: self._set_aux_path(self.aux_audio_path, ""))
        self.aux_audio_volume = QSpinBox()
        self.aux_audio_volume.setRange(0, 100)
        self.aux_audio_volume.setSuffix(" %")
        self.aux_audio_volume.setToolTip("Volume da música; ela abaixa sozinha quando alguém fala")
        arow.addWidget(self.aux_audio_path, 1)
        arow.addWidget(pick_audio)
        arow.addWidget(clear_audio)
        arow.addWidget(self.aux_audio_volume)
        col.addWidget(
            _field_box("Música de fundo (opcional)", audio_holder, "abaixa quando há voz")
        )
        col.addStretch(1)

        scroll = self._wrap_scroll(holder)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll, 1)

        preview_box = QFrame()
        preview_box.setObjectName("SettingsPreviewBox")
        pv = QVBoxLayout(preview_box)
        pv.setContentsMargins(12, 12, 12, 12)
        pv.setSpacing(8)
        pv.addWidget(label("Prévia 9:16", "SectionTitle"))
        self.format_preview = PhonePreviewWidget(phone_width=156, in_settings=True)
        pv.addWidget(self.format_preview, 0, Qt.AlignHCenter)
        outer.addWidget(preview_box, 0, Qt.AlignTop)

        self.layout_text_source.currentIndexChanged.connect(self._sync_layout_fields)
        self.layout_text_source.currentIndexChanged.connect(self._refresh_preview)
        self.layout_custom_text.textChanged.connect(self._refresh_preview)
        self.layout_band_color.changed.connect(self._refresh_preview)
        self.layout_text_color.changed.connect(self._refresh_preview)
        self.layout_text_font.currentIndexChanged.connect(self._refresh_preview)
        self.layout_text_uppercase.toggled.connect(self._refresh_preview)
        self.layout_band_border.toggled.connect(self._refresh_preview)
        self.layout_text_size.valueChanged.connect(self._refresh_preview)
        self.layout_text_margin.valueChanged.connect(self._refresh_preview)
        self.aux_audio_volume.valueChanged.connect(self._refresh_preview)
        return pane

    def _on_layout_selected(self, layout_id: str):
        self._layout_id = layout_id
        self._sync_layout_fields()
        self._refresh_preview()

    def _sync_layout_fields(self, *_args):
        layout = get_layout(self._layout_id)
        self.layout_grid.select_layout(layout.id)
        self.old_layout_note.setVisible(layout.hidden)
        if layout.hidden:
            self.old_layout_note.setText(
                f"Você usa o {layout.name}, que saiu da lista. Ele continua valendo "
                "até você escolher outro formato."
            )
        # so o filtro classico usa o zoom geral
        self.zoom.setEnabled(layout.legacy)
        self.zoom.setToolTip(
            "" if layout.legacy else f"O formato '{layout.name}' define o próprio zoom."
        )
        self.text_box.setVisible(layout.has_text)
        self.image_field.setVisible(layout.has_image)
        self.layout_custom_text.setEnabled(
            self.layout_text_source.currentData() == "custom"
        )
        single_slot = len(layout.slots) == 1
        if hasattr(self, "caption_margin_bottom"):
            self.caption_margin_bottom.setEnabled(single_slot)
            if single_slot:
                self.caption_margin_bottom.setToolTip(
                    "Distância da legenda até a borda inferior (em px para 1080×1920)."
                )
            else:
                self.caption_margin_bottom.setToolTip(
                    f"No formato '{layout.name}', a legenda fica ancorada dentro do slot dedicado."
                )
        if getattr(self, "caption_margin_hint", None) is not None:
            self.caption_margin_hint.setText(
                "px" if single_slot else "Fixo pelo formato"
            )

    def _set_aux_path(self, field: QLineEdit, path: str):
        field.setText(path)
        field.setToolTip(path)
        self._refresh_preview()

    def _choose_aux_image(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Escolher imagem", "", "Imagens (*.png *.jpg *.jpeg *.webp)"
        )
        if path:
            self._set_aux_path(self.aux_image_path, path)

    def _choose_aux_audio(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Escolher música", "", "Áudio (*.mp3 *.wav *.m4a *.ogg *.aac *.flac)"
        )
        if path:
            self._set_aux_path(self.aux_audio_path, path)
