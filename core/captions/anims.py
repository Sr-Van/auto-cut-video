"""Nomes das animacoes de legenda e os seus grupos."""

from __future__ import annotations

# Animacoes por palavra em fases (nao dita -> ativa -> dita): core/captions/phases.py
PHASED = frozenset({"word_pop", "lift_pop", "slam", "light", "glide"})
# Animacoes que escalam o texto: a quebra de linha reserva espaco para o pico.
SCALED = frozenset({"word_pop", "lift_pop", "slam"})

# (id, nome exibido) na ordem dos Ajustes.
ANIMATIONS: tuple[tuple[str, str], ...] = (
    ("word_pop", "Salto na palavra ativa"),
    ("lift_pop", "Bloco sobe + salto"),
    ("slam", "Soco (bate e inclina)"),
    ("light", "Acender (sem mover)"),
    ("glide", "Caixa deslizante"),
    ("fall", "Cascata (cai de cima)"),
    ("mist", "Névoa (borrão de entrada)"),
    ("rise", "Subir e aparecer"),
    ("pop", "Padrão antigo (caixa)"),
    ("blur_in", "Borrão antigo"),
    ("drop", "Queda antiga"),
)
ANIMATION_IDS = frozenset(key for key, _name in ANIMATIONS)


def upcoming_mode(options) -> str:
    """Estado da palavra ainda nao dita: "hidden", "dim", "gray" ou "visible".

    E propriedade de cada formato (cor e opacidade proprias), nunca uma regra
    geral. Opacidade baixa tem prioridade sobre a cor.
    """
    opacity = float(getattr(options, "caption_upcoming_opacity", 1.0))
    if opacity <= 0.01:
        return "hidden"
    if opacity < 0.99:
        return "dim"
    color = str(getattr(options, "caption_upcoming_color", "") or "").upper()
    text = str(getattr(options, "caption_text_color", "") or "").upper()
    return "visible" if color == text else "gray"
