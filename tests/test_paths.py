import importlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import core.paths as paths


class DataDirTests(unittest.TestCase):
    def test_data_dir_fica_em_localappdata_por_padrao(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"LOCALAPPDATA": tmp, "XDG_DATA_HOME": tmp}
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("CANICORTES_DATA_DIR", None)
                reloaded = importlib.reload(paths)
                self.assertEqual(reloaded.DATA_DIR, Path(tmp) / "CaniCortes")
                self.assertEqual(reloaded.ENV_FILE.parent, reloaded.DATA_DIR)
                self.assertEqual(reloaded.TEMP_DIR.parent, reloaded.DATA_DIR)
        importlib.reload(paths)

    def test_variaveis_de_ambiente_sobrescrevem(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "CANICORTES_DATA_DIR": str(Path(tmp) / "dados"),
                "CANICORTES_OUTPUT_DIR": str(Path(tmp) / "cortes"),
            }
            with mock.patch.dict(os.environ, env, clear=False):
                reloaded = importlib.reload(paths)
                self.assertEqual(reloaded.DATA_DIR, Path(tmp) / "dados")
                self.assertEqual(reloaded.OUTPUT_DIR, Path(tmp) / "cortes")
        importlib.reload(paths)

    def test_dados_nao_ficam_na_pasta_do_programa(self):
        self.assertNotEqual(paths.DATA_DIR, paths.BASE_DIR)
        self.assertFalse(paths.ENV_FILE.is_relative_to(paths.BASE_DIR))


class MigrationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.old = self.root / "programa"
        self.new = self.root / "dados"
        (self.old / "output").mkdir(parents=True)
        self.pairs = (
            (self.old / ".env", self.new / ".env"),
            (self.old / "cookies.txt", self.new / "cookies.txt"),
            (self.old / "output" / "projetos.json", self.new / "projetos.json"),
        )
        patcher = mock.patch.object(paths, "_LEGACY_FILES", self.pairs)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_copia_arquivos_antigos_e_mantem_originais(self):
        (self.old / ".env").write_text("API_KEYS=gsk_teste\n", encoding="utf-8")
        (self.old / "output" / "projetos.json").write_text("[]", encoding="utf-8")

        copied = paths.migrate_legacy_data()

        self.assertEqual(set(copied), {self.new / ".env", self.new / "projetos.json"})
        self.assertEqual((self.new / ".env").read_text(encoding="utf-8"), "API_KEYS=gsk_teste\n")
        self.assertTrue((self.old / ".env").is_file())
        self.assertFalse((self.new / "cookies.txt").exists())

    def test_nao_sobrescreve_dados_novos(self):
        (self.old / ".env").write_text("API_KEYS=antiga\n", encoding="utf-8")
        self.new.mkdir()
        (self.new / ".env").write_text("API_KEYS=nova\n", encoding="utf-8")

        self.assertEqual(paths.migrate_legacy_data(), [])
        self.assertEqual((self.new / ".env").read_text(encoding="utf-8"), "API_KEYS=nova\n")


if __name__ == "__main__":
    unittest.main()
