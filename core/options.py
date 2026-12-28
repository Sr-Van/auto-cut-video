"""Opcoes de processamento configuraveis em tempo de execucao.

Centraliza o que antes eram constantes do modulo `core.config`, permitindo
que o GUI (ou o CLI) ajuste video vertical, legendas e parametros de IA sem
mexer em env vars. `ProcessingOptions` atua como unica fonte de verdade
durante a execucao do pipeline.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields

from core import config as cfg


# Aumente quando um padrao mudar e as preferencias salvas precisarem acompanhar.
SETTINGS_VERSION = 3


def _migrate_saved(data: dict) -> dict:
    """Atualiza preferencias gravadas por versoes antigas do app."""
    try:
        version = int(data.get("settings_version") or 1)
    except (TypeError, ValueError):
        version = 1
    if version >= SETTINGS_VERSION:
        return data
    data = dict(data)
    # v2: 'large' era o padrao automatico com GPU; o padrao passou a ser 'turbo'.
    # Quem quiser volta ao 'large' em Ajustes > Avancado e a escolha fica.
    if version < 2 and data.get("whisper_model") == "large":
        data["whisper_model"] = cfg.WHISPER_MODEL
    # v3: 'clip' era o padrao; o padrao passou a ser 'auto', que so retranscreve o
    # clipe quando faltam palavras. 'clip' continua disponivel em Ajustes > Legenda.
    if data.get("caption_transcribe_mode") == "clip":
        data["caption_transcribe_mode"] = "auto"
    # v3: o padrao deixou de ser o Centralizado. Preferencias de antes dos formatos
    # existirem usavam ele sem dizer: continuam nele, sem troca automatica.
    data.setdefault("layout_id", "center")
    data["settings_version"] = SETTINGS_VERSION
    return data


@dataclass
class ProcessingOptions:
    # --- Video vertical 9:16 ---
    vertical_enabled: bool = cfg.VERTICAL_ENABLED
    width: int = cfg.VERTICAL_WIDTH
    height: int = cfg.VERTICAL_HEIGHT
    zoom: float = cfg.VERTICAL_ZOOM
    blur_sigma: float = cfg.VERTICAL_BLUR_SIGMA
    blur_divisor: int = cfg.VERTICAL_BLUR_DIVISOR
    bg_brightness: float = cfg.VERTICAL_BG_BRIGHTNESS
    encoder: str = cfg.VERTICAL_ENCODER
    crf: int = cfg.VERTICAL_CRF
    preset: str = cfg.VERTICAL_PRESET
    max_workers: int = cfg.VERTICAL_MAX_WORKERS
    padding_s: float = float(cfg.PADDING_S)
    audio_normalize: bool = True
    review_before_render: bool = False

    # --- Legendas dinamicas ---
    captions_enabled: bool = False
    caption_font: str = "Arial"
    caption_bold: bool = True
    caption_font_size: int = 72
    caption_text_color: str = "#FFFFFF"
    caption_highlight_color: str = "#7C3AED"
    caption_highlight_opacity: float = 1.0
    caption_box_padding: int = 14
    caption_corner_radius: int = 22
    # Multiplicador sobre o avanco do espaco da fonte (1.0 = natural).
    caption_word_spacing: float = 1.0
    caption_outline_color: str = "#000000"
    caption_outline_width: int = 3
    caption_uppercase: bool = False
    caption_max_words_per_line: int = 4
    caption_max_lines: int = 2
    caption_max_block_duration: float = 3.0
    caption_gap_break: float = 0.7
    # Margem a partir do rodape (em px do canvas). Valores altos caem na
    # faixa desfocada embaixo do video principal.
    caption_margin_bottom: int = 300
    # De onde vem o tempo de cada palavra:
    # "auto" = reaproveita a transcricao geral e so retranscreve o clipe se faltarem
    #          palavras; sem GPU a geral nao tem palavras, entao retranscreve sempre;
    # "clip" = sempre retranscreve cada clipe (mais preciso em falas sobrepostas);
    # "full" = sempre a transcricao geral.
    caption_transcribe_mode: str = "auto"
    # Estilo de animacao: "pop" (padrao dos presets) ou "rise" (subir e aparecer)
    caption_animation: str = "pop"
    # Efeito glow (brilho difuso em volta do texto)
    caption_glow: bool = False
    caption_glow_color: str = "#FFFFFF"
    # Raio do brilho (\blur do libass); 6 = halo padrao.
    caption_glow_strength: int = 6
    caption_italic: bool = False
    # Profundidade da sombra (px). Sem contorno, vira sombra suave translucida.
    caption_shadow: int = 1
    # "active" = so a palavra falada destaca; "cumulative" = karaoke, a palavra
    # acende quando falada e continua acesa ate o fim do bloco.
    caption_karaoke_mode: str = "active"
    # "line" = linhas centralizadas; "stairs" = uma palavra por degrau,
    # encavaladas e deslocadas em diagonal.
    caption_layout: str = "line"
    # Visual das palavras ainda nao faladas no modo cumulativo.
    caption_upcoming_color: str = "#FFFFFF"
    caption_upcoming_opacity: float = 1.0
    # Enfase semantica: a palavra-chave de cada bloco ganha cor e escala.
    caption_emphasis: bool = False
    caption_emphasis_color: str = "#22C55E"
    caption_emphasis_scale: float = 1.0
    # Os padroes abaixo reproduzem o comportamento anterior a eles: preferencias
    # salvas por versoes antigas continuam rendendo igual.
    # Largura maxima da linha em px de 1080 (0 = quebra so por n. de palavras).
    caption_wrap_width: int = 0
    # Junta palavras curtas ditas em sequencia numa unidade so.
    caption_merge_words: bool = False
    # Cor do texto dentro da caixa da palavra ativa ("" = cor do texto).
    caption_active_text_color: str = ""
    # Cor da sombra ("" = automatica).
    caption_shadow_color: str = ""
    # Pilula atras de cada linha (opacidade 0 = sem pilula).
    caption_pill_color: str = "#0E1016"
    caption_pill_opacity: float = 0.0
    # Quanto cada degrau da escada invade o anterior (fracao da altura).
    caption_stairs_overlap: float = 0.10

    # --- Formato do short (core/layouts.py) e itens auxiliares ---
    layout_id: str = "follow"
    # Fonte do texto da faixa: "hook" (gancho da IA), "title" ou "custom".
    layout_text_source: str = "hook"
    layout_custom_text: str = ""
    # Faixa padrao: vermelha, texto branco em caixa alta e linhas brancas.
    layout_band_color: str = "#D90A0A"
    layout_text_color: str = "#FFFFFF"
    layout_text_font: str = "Impact"
    layout_text_uppercase: bool = True
    layout_band_border: bool = True
    # Tamanho maximo do texto da faixa (px em 1080x1920). Ele so diminui
    # sozinho quando o texto nao cabe; nunca corta.
    layout_text_size: int = 110
    # Margem lateral de seguranca por lado (px em 1080 de largura), para o
    # texto nao encostar nas bordas/botoes do YouTube Shorts.
    layout_text_margin: int = 90
    aux_image_path: str = ""
    aux_audio_path: str = ""
    # Volume da musica de fundo (0-1); ela abaixa sozinha quando ha voz.
    aux_audio_volume: float = 0.18

    # --- Cortes & IA ---
    max_clips: int = cfg.MAX_CLIPS
    min_viral_score: int = cfg.MIN_VIRAL_SCORE
    min_clip_duration: int = cfg.MIN_CLIP_DURATION
    max_clip_duration: int = cfg.MAX_CLIP_DURATION
    pause_gap: float = float(cfg.PAUSE_GAP)
    whisper_model: str = cfg.WHISPER_MODEL
    whisper_compute_type: str = cfg.WHISPER_COMPUTE_TYPE
    language: str = cfg.LANGUAGE
    # Instrucao livre do usuario sobre em que focar (vira "REGRA EXTRA" no prompt).
    focus_instruction: str = ""
    # Modelo de IA preferido no formato "provedor:modelo" ("" = automatico).
    # Ele e tentado primeiro; os demais modelos continuam como reserva.
    ai_model: str = ""
    # Esforco de raciocinio: "" = padrao do provedor, ou off/low/medium/high.
    ai_reasoning_effort: str = cfg.AI_REASONING_EFFORT
    # Usa o OpenCode instalado no computador: reserva das chaves, ou sozinho sem elas.
    opencode_enabled: bool = True
    # Versao das preferencias salvas (ver _migrate_saved).
    settings_version: int = SETTINGS_VERSION

    def __post_init__(self) -> None:
        self.normalize()

    def normalize(self) -> "ProcessingOptions":
        """Garante consistencia e aplica fallbacks de `core.config` quando necessario."""
        self.ai_model = str(self.ai_model or "").strip()
        if self.ai_model and ":" not in self.ai_model:
            self.ai_model = ""
        effort = str(self.ai_reasoning_effort or "").strip().lower()
        self.ai_reasoning_effort = (
            effort if effort in ("off", "low", "medium", "high") else ""
        )
        self.whisper_model = (
            str(self.whisper_model or "").strip() or cfg.WHISPER_MODEL
        )
        self.whisper_compute_type = (
            str(self.whisper_compute_type or "").strip()
            or cfg.WHISPER_COMPUTE_TYPE
        )
        self.language = str(self.language or "").strip() or cfg.LANGUAGE
        self.min_clip_duration = max(
            1, int(self.min_clip_duration or cfg.MIN_CLIP_DURATION)
        )
        self.max_clip_duration = max(
            self.min_clip_duration,
            int(self.max_clip_duration or cfg.MAX_CLIP_DURATION),
        )
        self.pause_gap = float(
            self.pause_gap if self.pause_gap is not None else cfg.PAUSE_GAP
        )
        self.max_clips = max(1, int(self.max_clips or cfg.MAX_CLIPS))
        self.max_workers = max(1, int(self.max_workers or 1))
        self.min_viral_score = max(
            0,
            min(
                10,
                int(
                    self.min_viral_score
                    if self.min_viral_score is not None
                    else cfg.MIN_VIRAL_SCORE
                ),
            ),
        )
        self.focus_instruction = str(self.focus_instruction or "").strip()
        from core.captions.anims import ANIMATION_IDS

        self.caption_animation = (
            str(self.caption_animation or "pop").strip().lower()
        )
        if self.caption_animation in ("rise", "rise_swing"):
            self.caption_animation = "rise"
        elif self.caption_animation not in ANIMATION_IDS:
            self.caption_animation = "pop"
        self.caption_wrap_width = max(0, min(1080, int(self.caption_wrap_width or 0)))
        self.caption_merge_words = bool(self.caption_merge_words)
        self.caption_active_text_color = str(self.caption_active_text_color or "").strip()
        self.caption_shadow_color = str(self.caption_shadow_color or "").strip()
        self.caption_pill_color = str(self.caption_pill_color or "").strip() or "#0E1016"
        self.caption_pill_opacity = max(0.0, min(1.0, float(self.caption_pill_opacity or 0.0)))
        self.caption_stairs_overlap = max(
            -0.5, min(0.5, float(self.caption_stairs_overlap))
        )
        self.caption_glow = bool(self.caption_glow)
        self.caption_glow_strength = max(0, min(30, int(self.caption_glow_strength or 0)))
        self.caption_italic = bool(self.caption_italic)
        self.caption_shadow = max(0, min(12, int(self.caption_shadow or 0)))
        if self.caption_transcribe_mode not in ("auto", "clip", "full"):
            self.caption_transcribe_mode = "auto"
        if self.caption_layout not in ("line", "stairs"):
            self.caption_layout = "line"
        if self.caption_karaoke_mode not in ("active", "cumulative"):
            self.caption_karaoke_mode = "active"
        self.caption_upcoming_opacity = max(
            0.0, min(1.0, float(self.caption_upcoming_opacity))
        )
        self.caption_emphasis = bool(self.caption_emphasis)
        self.caption_emphasis_scale = max(
            0.5, min(2.5, float(self.caption_emphasis_scale or 1.0))
        )
        from core.layouts import DEFAULT_LAYOUT_ID, LAYOUTS, TEXT_SOURCES

        if self.layout_id not in LAYOUTS:
            self.layout_id = DEFAULT_LAYOUT_ID
        if self.layout_text_source not in TEXT_SOURCES:
            self.layout_text_source = "hook"
        self.layout_custom_text = str(self.layout_custom_text or "").strip()
        self.layout_text_font = str(self.layout_text_font or "").strip() or "Impact"
        self.layout_text_size = max(30, min(220, int(self.layout_text_size or 110)))
        self.layout_text_margin = max(0, min(300, int(self.layout_text_margin or 0)))
        self.aux_image_path = str(self.aux_image_path or "").strip()
        self.aux_audio_path = str(self.aux_audio_path or "").strip()
        self.aux_audio_volume = max(0.0, min(1.0, float(self.aux_audio_volume or 0.0)))
        self.audio_normalize = bool(self.audio_normalize)
        self.review_before_render = bool(self.review_before_render)
        return self

    @classmethod
    def from_env_or_config(cls, **overrides) -> "ProcessingOptions":
        """Constroi `ProcessingOptions` carregando todos os defaults de `core.config`."""
        opts = cls(
            vertical_enabled=cfg.VERTICAL_ENABLED,
            width=cfg.VERTICAL_WIDTH,
            height=cfg.VERTICAL_HEIGHT,
            zoom=cfg.VERTICAL_ZOOM,
            blur_sigma=cfg.VERTICAL_BLUR_SIGMA,
            blur_divisor=cfg.VERTICAL_BLUR_DIVISOR,
            bg_brightness=cfg.VERTICAL_BG_BRIGHTNESS,
            encoder=cfg.VERTICAL_ENCODER,
            crf=cfg.VERTICAL_CRF,
            preset=cfg.VERTICAL_PRESET,
            max_workers=cfg.VERTICAL_MAX_WORKERS,
            padding_s=float(cfg.PADDING_S),
            max_clips=cfg.MAX_CLIPS,
            min_viral_score=cfg.MIN_VIRAL_SCORE,
            min_clip_duration=cfg.MIN_CLIP_DURATION,
            max_clip_duration=cfg.MAX_CLIP_DURATION,
            pause_gap=float(cfg.PAUSE_GAP),
            whisper_model=cfg.WHISPER_MODEL,
            whisper_compute_type=cfg.WHISPER_COMPUTE_TYPE,
            language=cfg.LANGUAGE,
        )
        # padrao de fabrica; quem ja tem preferencias salvas nao passa por aqui
        from core.captions.presets import DEFAULT_PRESET_ID, apply_preset

        apply_preset(opts, DEFAULT_PRESET_ID)
        if overrides:
            return cls.from_dict({**opts.to_dict(), **overrides})
        return opts.normalize()

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict | None) -> "ProcessingOptions":
        opts = cls()
        if not data:
            return opts
        if "layout_text_font" not in data:
            # configuracao salva antes do estilo novo: troca a faixa branca
            # antiga (padrao de entao) pelo padrao atual.
            data = dict(data)
            if str(data.get("layout_band_color", "")).upper() == "#FFFFFF" and str(
                data.get("layout_text_color", "")
            ).upper() == "#121212":
                data.pop("layout_band_color", None)
                data.pop("layout_text_color", None)
        known = {f.name for f in fields(cls)}
        for key, value in data.items():
            if key not in known or value is None:
                continue
            current = getattr(opts, key)
            try:
                if isinstance(current, bool):
                    if isinstance(value, bool):
                        cast = value
                    else:
                        cast = str(value).strip().lower() in (
                            "1",
                            "true",
                            "yes",
                            "on",
                        )
                elif isinstance(current, int):
                    cast = int(float(value))
                elif isinstance(current, float):
                    cast = float(value)
                else:
                    cast = str(value)
            except (TypeError, ValueError):
                continue
            setattr(opts, key, cast)
        return opts.normalize()

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)

    @classmethod
    def from_json(cls, raw) -> "ProcessingOptions":
        if not raw:
            return cls.from_env_or_config()
        try:
            data = raw if isinstance(raw, dict) else json.loads(raw)
            return cls.from_dict(_migrate_saved(data) if data else data)
        except (TypeError, ValueError, AttributeError, json.JSONDecodeError):
            return cls.from_env_or_config()
