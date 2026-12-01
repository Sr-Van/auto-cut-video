"""Isolamento de testes que chamam `pipeline.run`.

`register_project` grava em `OUTPUT_DIR / projetos.json` quando nenhum caminho e dado.
Aqui o `OUTPUT_DIR` de `utils.report` aponta para uma pasta temporaria, de modo que o
registro real do usuario nunca e tocado (e `register_project` continua sendo exercitado).
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from unittest import mock


def isolate_projects_registry(testcase) -> Path:
    """Redireciona o registro de projetos para uma pasta temporaria ate o fim do teste."""
    tmp = tempfile.TemporaryDirectory(prefix="autocut_registry_")
    testcase.addCleanup(tmp.cleanup)
    patcher = mock.patch("utils.report.OUTPUT_DIR", Path(tmp.name))
    patcher.start()
    testcase.addCleanup(patcher.stop)
    # o pipeline pre-carrega o Whisper e consulta o video em segundo plano: em teste,
    # nem modelo real nem rede
    for name in ("core.transcriber.preload_async", "core.pipeline._warm_video_info"):
        warm = mock.patch(name)
        warm.start()
        testcase.addCleanup(warm.stop)
    return Path(tmp.name)
