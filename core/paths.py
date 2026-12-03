"""Onde o app guarda o que e do usuario, fora da pasta do programa.

A pasta do programa (`BASE_DIR`) so tem codigo e recursos embutidos (fontes, modelos,
icones) e deve ser tratada como somente leitura: instalado em `C:\\Program Files` ou
empacotado pelo PyInstaller (`_internal/`), o app nao pode gravar nela.

- Dados (chaves, cookies, temporarios, registro de projetos): `%LOCALAPPDATA%\\CaniCortes`
- Cortes renderizados (padrao, o usuario pode trocar na tela): `Videos\\CaniCortes`

Para rodar portatil ou isolar testes: `CANICORTES_DATA_DIR` e `CANICORTES_OUTPUT_DIR`.
"""

from __future__ import annotations

import os
import shutil
import sys
import uuid
from pathlib import Path

APP_DIR_NAME = "CaniCortes"

# Codigo e recursos embutidos (somente leitura).
BASE_DIR = Path(__file__).resolve().parent.parent

# Windows: pasta "Videos" do usuario (respeita redirecionamento para OneDrive/outro disco).
_FOLDERID_VIDEOS = "18989B1D-99B5-455B-841C-AB7C74E4DDFC"


def _local_appdata() -> Path:
    if sys.platform == "win32":
        env = os.environ.get("LOCALAPPDATA", "").strip()
        return Path(env) if env else Path.home() / "AppData" / "Local"
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    return Path(xdg) if xdg else Path.home() / ".local" / "share"


def _known_videos_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes

        guid = ctypes.create_string_buffer(uuid.UUID(_FOLDERID_VIDEOS).bytes_le, 16)
        out = ctypes.c_wchar_p()
        hr = ctypes.windll.shell32.SHGetKnownFolderPath(guid, 0, None, ctypes.byref(out))
        try:
            return Path(out.value) if hr == 0 and out.value else None
        finally:
            ctypes.windll.ole32.CoTaskMemFree(out)
    except (AttributeError, OSError, ValueError):
        return None


def _env_path(name: str) -> Path | None:
    value = os.environ.get(name, "").strip()
    return Path(value).expanduser() if value else None


DATA_DIR = _env_path("CANICORTES_DATA_DIR") or _local_appdata() / APP_DIR_NAME
OUTPUT_DIR = _env_path("CANICORTES_OUTPUT_DIR") or (
    (_known_videos_dir() or Path.home() / "Videos") / APP_DIR_NAME
)

ENV_FILE = DATA_DIR / ".env"
COOKIES_FILE = DATA_DIR / "cookies.txt"
TEMP_DIR = DATA_DIR / "temp"
PROJECTS_REGISTRY_FILE = DATA_DIR / "projetos.json"

# Onde versoes antigas (rodando do codigo-fonte) gravavam os mesmos arquivos.
_LEGACY_FILES = (
    (BASE_DIR / ".env", ENV_FILE),
    (BASE_DIR / "cookies.txt", COOKIES_FILE),
    (BASE_DIR / "output" / "projetos.json", PROJECTS_REGISTRY_FILE),
)


def migrate_legacy_data() -> list[Path]:
    """Copia (uma vez) os dados da pasta do programa para `DATA_DIR`.

    So copia quando o destino ainda nao existe, e nunca apaga o original. Os caminhos
    gravados no registro de projetos sao absolutos, entao projetos antigos continuam
    abrindo de onde estao.
    """
    copied: list[Path] = []
    for legacy, target in _LEGACY_FILES:
        try:
            if target.exists() or not legacy.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy, target)
            copied.append(target)
        except OSError:
            # Sem permissao ou disco cheio: o app segue com os dados novos vazios.
            continue
    return copied
