"""Suite de testes automatizados do AutoCortesBR."""

import os

# nenhum teste chama o OpenCode de verdade, mesmo instalado na maquina
os.environ["CANICORTES_OPENCODE_PATH"] = "opencode-ausente-nos-testes"
