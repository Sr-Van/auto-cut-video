"""Seletor do modelo de IA: digitacao, sugestoes e lista ao vivo."""

import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLineEdit, QVBoxLayout, QWidget

from gui.ai_model_picker import AIModelPicker

GROUPS_COM_D_NO_MEIO = [
    (
        "opencode",
        "OpenCode",
        ("big-pickle", "deepseek-v4.1-flash-free", "hy4-flash-free", "glm-d-air"),
    ),
]

MULTI_GROUPS = [
    ("opencode", "OpenCode", ("big-pickle", "deepseek-v4.1-flash-free")),
    ("groq", "Groq", ("deepseek-v4.1-flash-free", "llama-3.3")),
]

LIVE_GROUPS = [
    (
        "opencode",
        "OpenCode",
        ("big-pickle", "deepseek-v4.1-flash-free", "devstral-small"),
    ),
    ("groq", "Groq", ("deepseek-v4.1-flash-free", "llama-3.3")),
]


class TestAIModelPicker(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def _criar_picker(self, groups=MULTI_GROUPS, saved=""):
        host = QWidget()
        layout = QVBoxLayout(host)
        outro = QLineEdit()
        # a consulta em segundo plano abriria rede/processos sem necessidade
        with (
            patch("gui.ai_model_picker.list_available_models", return_value=groups),
            patch("gui.ai_model_picker.AIModelPicker.refresh"),
        ):
            picker = AIModelPicker(keys=[])
            picker.set_local(True)
        if saved:
            picker.set_value(saved)
        layout.addWidget(picker)
        layout.addWidget(outro)
        host.show()
        self.app.processEvents()

        def fechar():
            host.close()
            host.deleteLater()
            self.app.processEvents()

        self.addCleanup(fechar)
        return host, picker

    def _digitar(self, picker, texto):
        edit = picker.combo.lineEdit()
        edit.selectAll()
        QTest.keyClick(edit, Qt.Key_Backspace)
        if texto:
            QTest.keyClicks(edit, texto)
        self.app.processEvents()

    def _sugestoes(self, picker):
        model = picker.combo.completer().completionModel()
        return [
            (
                model.index(r, 0).data(Qt.DisplayRole),
                model.index(r, 0).data(Qt.UserRole),
            )
            for r in range(model.rowCount())
        ]

    def _todas_entradas(self, picker):
        model = picker.combo.completer().model()
        return [
            (
                model.index(r, 0).data(Qt.DisplayRole),
                model.index(r, 0).data(Qt.UserRole),
            )
            for r in range(model.rowCount())
        ]

    def _escolher_sugestao(self, picker, linha):
        comp = picker.combo.completer()
        popup = comp.popup()
        self.assertTrue(popup.isVisible())
        rect = popup.visualRect(comp.completionModel().index(linha, 0))
        QTest.mouseClick(popup.viewport(), Qt.LeftButton, pos=rect.center())
        self.app.processEvents()

    def test_digitar_d_sugere_so_nomes_que_comecam_com_d_sem_mudar_valor(self):
        _host, picker = self._criar_picker(groups=GROUPS_COM_D_NO_MEIO)
        changes = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        esperado = [
            (
                "deepseek-v4.1-flash-free",
                "opencode:deepseek-v4.1-flash-free",
            )
        ]
        for texto in ("d", "D"):
            with self.subTest(texto=texto):
                self._digitar(picker, texto)
                self.assertEqual(self._sugestoes(picker), esperado)
                self.assertTrue(picker.combo.completer().popup().isVisible())
                self.assertEqual(picker.value(), "")
                self.assertEqual(changes, [])

    def test_escolher_sugestao_muda_valor_e_emite_changed_uma_vez(self):
        _host, picker = self._criar_picker(groups=MULTI_GROUPS)
        changes = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        self._digitar(picker, "d")
        self._escolher_sugestao(picker, 0)
        self.assertEqual(
            picker.value(), "opencode:deepseek-v4.1-flash-free"
        )
        self.assertEqual(
            changes, ["opencode:deepseek-v4.1-flash-free"]
        )
        self.assertEqual(
            picker.combo.lineEdit().text(), "deepseek-v4.1-flash-free"
        )

    def test_nome_exato_com_outra_caixa_e_enter_seleciona(self):
        _host, picker = self._criar_picker(groups=MULTI_GROUPS)
        changes = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        edit = picker.combo.lineEdit()
        self._digitar(picker, "BIG-PICKLE")
        QTest.keyClick(edit, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(picker.value(), "opencode:big-pickle")
        self.assertEqual(changes, ["opencode:big-pickle"])
        self.assertEqual(edit.text(), "big-pickle")

    def test_texto_inexistente_e_enter_volta_ao_modelo_atual(self):
        _host, picker = self._criar_picker(
            groups=MULTI_GROUPS, saved="opencode:big-pickle"
        )
        changes = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        edit = picker.combo.lineEdit()
        self._digitar(picker, "modelo-que-nao-existe")
        QTest.keyClick(edit, Qt.Key_Return)
        self.app.processEvents()
        self.assertEqual(picker.value(), "opencode:big-pickle")
        self.assertEqual(edit.text(), "big-pickle")
        self.assertEqual(changes, [])

    def test_mesmo_modelo_em_dois_provedores_distingue_sugestoes_e_escolhe_certo(self):
        _host, picker = self._criar_picker(groups=MULTI_GROUPS)
        changes = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        self._digitar(picker, "d")
        self.assertEqual(
            self._sugestoes(picker),
            [
                (
                    "deepseek-v4.1-flash-free · OpenCode",
                    "opencode:deepseek-v4.1-flash-free",
                ),
                (
                    "deepseek-v4.1-flash-free · Groq",
                    "groq:deepseek-v4.1-flash-free",
                ),
            ],
        )
        # segunda sugestao e a do Groq
        self._escolher_sugestao(picker, 1)
        self.assertEqual(picker.value(), "groq:deepseek-v4.1-flash-free")
        self.assertEqual(changes, ["groq:deepseek-v4.1-flash-free"])
        self.assertEqual(
            picker.combo.lineEdit().text(), "deepseek-v4.1-flash-free"
        )

    def test_lista_ao_vivo_no_meio_da_digitacao_preserva_texto_e_emite_loaded(self):
        _host, picker = self._criar_picker(
            groups=MULTI_GROUPS, saved="opencode:big-pickle"
        )
        changes = []
        loaded = []
        picker.changed.connect(lambda: changes.append(picker.value()))
        picker.loaded.connect(lambda: loaded.append(True))
        self._digitar(picker, "d")
        self.assertTrue(picker.combo.completer().popup().isVisible())
        self.assertEqual(len(self._sugestoes(picker)), 2)

        picker._on_fetched(LIVE_GROUPS)
        self.app.processEvents()

        self.assertEqual(picker.combo.lineEdit().text(), "d")
        self.assertEqual(picker.value(), "opencode:big-pickle")
        self.assertEqual(changes, [])
        self.assertEqual(loaded, [True])
        self.assertEqual(
            self._sugestoes(picker),
            [
                (
                    "deepseek-v4.1-flash-free · OpenCode",
                    "opencode:deepseek-v4.1-flash-free",
                ),
                (
                    "devstral-small · OpenCode",
                    "opencode:devstral-small",
                ),
                (
                    "deepseek-v4.1-flash-free · Groq",
                    "groq:deepseek-v4.1-flash-free",
                ),
            ],
        )

    def test_modelo_salvo_fora_da_lista_continua_visivel(self):
        _host, picker = self._criar_picker(
            groups=MULTI_GROUPS, saved="groq:modelo-antigo"
        )
        self.assertEqual(picker.value(), "groq:modelo-antigo")
        self.assertGreaterEqual(
            picker.combo.findData("groq:modelo-antigo"), 0
        )
        self.assertEqual(
            picker.combo.lineEdit().text(), "groq:modelo-antigo"
        )
        self.assertIn(
            ("groq:modelo-antigo", "groq:modelo-antigo"),
            self._todas_entradas(picker),
        )


if __name__ == "__main__":
    unittest.main()
