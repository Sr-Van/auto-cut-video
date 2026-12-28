"""Textos, limites e funções puras da janela principal."""

import re

LOG_MAX_LINES = 500

PAGE_CONFIG, PAGE_RUN, PAGE_RESULTS = 0, 1, 2

# (titulo, dica, etapas do pipeline que pertencem a esta linha)
PIPE_STEPS = [
    ("Preparando o vídeo", "download e extração do áudio", {"baixando", "baixando_audio", "audio", "iniciando", "upload"}),
    ("Transcrevendo", "transformando a fala em texto", {"transcricao"}),
    ("Analisando com IA", "escolhendo os melhores momentos", {"analise", "normalizacao", "revisao"}),
    ("Renderizando cortes", "vídeo vertical 9:16", {"corte", "clipes", "baixando_trechos"}),
    ("Relatório", "títulos e descrições", {"relatorio"}),
]

STAGE_LABELS = {
    "pronto": "Pronto",
    "iniciando": "Iniciando",
    "upload": "Preparando o vídeo",
    "baixando": "Baixando vídeo",
    "baixando_audio": "Baixando áudio",
    "audio": "Extraindo áudio",
    "transcricao": "Transcrevendo",
    "analise": "Analisando com IA",
    "normalizacao": "Ajustando duração",
    "revisao": "Aguardando sua revisão",
    "corte": "Cortando clipes",
    "clipes": "Renderizando cortes",
    "baixando_trechos": "Baixando trechos do vídeo",
    "relatorio": "Gerando relatório",
    "concluido": "Concluído",
}

# Escolhas em linguagem simples da tela Cortar -> valores tecnicos.
DURATION_CHOICES = [("Curto", 15, 40), ("Médio", 40, 90), ("Longo", 90, 120)]
RIGOR_CHOICES = [("Mais cortes", 6), ("Equilibrado", 8), ("Só os melhores", 9)]

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v"}
VIDEO_FILTER = "Vídeos (*.mp4 *.mkv *.mov *.avi *.webm *.m4v)"

QUICK_PRESETS_SHOWN = 4
PREVIEW_COL_WIDTH = 220

_ERROR_HINTS = (
    ("api key", "Verifique as chaves de IA em Ajustes → Contas e IA."),
    ("ffmpeg", "Confira se o FFmpeg está instalado e no PATH."),
    ("informe yt_link", "Cole um link ou escolha um arquivo antes de gerar os cortes."),
    ("falha ao baixar", "Não foi possível baixar o vídeo. Confira o link e a conexão."),
    ("quota", "A cota gratuita do provedor de IA acabou. Tente outra chave ou mais tarde."),
    ("429", "O provedor de IA limitou as requisições. Aguarde um pouco e tente de novo."),
    ("cuda", "Falha na GPU ao transcrever. Tente o modelo Whisper 'small' em Ajustes → Avançado."),
    (
        "expecting value",
        "A IA respondeu em um formato inesperado. Tente de novo ou escolha outro "
        "modelo em Ajustes → Contas e IA.",
    ),
    (
        "json",
        "A IA respondeu em um formato inesperado. Tente de novo ou escolha outro "
        "modelo em Ajustes → Contas e IA.",
    ),
)


def friendly_error(error: str) -> str:
    """Orientacao em linguagem simples seguida do detalhe tecnico."""
    text = str(error or "Erro desconhecido.")
    low = text.lower()
    for needle, hint in _ERROR_HINTS:
        if needle in low:
            return f"{hint}\n\nDetalhe técnico:\n{text}"
    return (
        "Algo deu errado durante o processamento. Tente de novo; se repetir, "
        f"veja o log abaixo.\n\nDetalhe técnico:\n{text}"
    )


def link_state(text: str) -> str:
    """'empty', 'ok' ou 'invalid' para o texto do campo de link."""
    t = (text or "").strip()
    if not t:
        return "empty"
    if re.match(r"^https?://[^\s/]+\.[^\s]+", t, re.I):
        return "ok"
    if re.match(r"^(www\.|m\.)?(youtube\.com|youtu\.be)/\S+", t, re.I):
        return "ok"
    return "invalid"


def normalize_link(text: str) -> str:
    t = (text or "").strip()
    if t and not re.match(r"^https?://", t, re.I):
        t = "https://" + t
    return t


def _fmt_secs(secs: float) -> str:
    secs = max(0, int(secs))
    return f"{secs // 60}:{secs % 60:02d}"


def _plural(n: int, one: str, many: str) -> str:
    return f"{n} {one if n == 1 else many}"
