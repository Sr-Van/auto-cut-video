"""OpenCode pela linha de comando, com um executavel falso no lugar do real."""

import json
import os
import stat
import sys
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event, Timer
from unittest.mock import patch

from core import ai_analyzer
from core.exceptions import PipelineCancelledError
from core.options import ProcessingOptions
from core.providers import APIHTTPError, KeyTarget, factory
from core.providers import opencode_provider as oc
from core.transcriber import Segment

# Imita o opencode 1.19: `models --verbose` e os eventos de `run --format json`.
FAKE = r'''
import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
home = Path(__file__).parent
if args[0] == "models":
    def show(name, cost, variants=()):
        print("opencode/" + name)
        print(json.dumps({"id": name, "cost": cost, "variants": {v: {} for v in variants}}, indent=2))
    show("big-pickle", {"input": 0, "output": 0})
    show("caro", {"input": 3, "output": 15})
    show("sem-custo-informado", {})
    show("deepseek-v4.1-flash-free", {"input": 0, "output": 0}, ("low", "high"))
    sys.exit(0)
model = args[args.index("--model") + 1].split("/", 1)[1]
config = Path(os.environ["XDG_CONFIG_HOME"]) / "opencode" / "opencode.json"
with (home / "chamadas.jsonl").open("a", encoding="utf-8") as f:
    f.write(json.dumps({
        "model": model, "args": args, "stdin": sys.stdin.buffer.read().decode("utf-8"),
        "config": json.loads(config.read_text(encoding="utf-8")), "cwd": os.listdir("."),
        "env": sorted(k for k in os.environ if k.startswith("OPENCODE_")),
    }) + "\n")
mode = (home / "modo.txt").read_text() if (home / "modo.txt").exists() else "ok"
def event(kind, **extra):
    print(json.dumps({"type": kind, **extra}), flush=True)
def stream_error(message):
    print(f'level=ERROR message="stream error" agent=cortes error.error="{message}"', file=sys.stderr, flush=True)
if mode == "trava":
    time.sleep(60)
if mode == "limite":
    stream_error("AI_APICallError: Free usage limit reached. Free models work in OpenCode (https://opencode.ai/go?utm=x)")
    time.sleep(60)
if mode == "instavel":
    stream_error("AI_APICallError: erro 500")
    time.sleep(60)
if mode == "negado":
    stream_error("AI_APICallError: chave ruim")
    time.sleep(0.3)
    event("error", error={"name": "APIError", "data": {"message": "chave ruim", "statusCode": 401}})
    sys.exit(1)
if mode == "vazio":
    sys.exit(0)
clip = {"start": "00:00:00", "end": "00:00:40", "viral_score": 9, "title": "Ação"}
answer = json.dumps({"clips": [clip]}, ensure_ascii=False)
event("step_start")
event("text", part={"text": answer[:20]})
event("text", part={"text": answer[20:]})
event("step_finish")
'''


class OpenCodeCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="opencode_falso_")
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        (self.dir / "falso.py").write_text(FAKE, encoding="utf-8")
        if sys.platform == "win32":
            self.exe = self.dir / "opencode.cmd"
            self.exe.write_text(f'@"{sys.executable}" "%~dp0falso.py" %*\n')
        else:
            self.exe = self.dir / "opencode"
            self.exe.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.dir}/falso.py" "$@"\n')
            self.exe.chmod(self.exe.stat().st_mode | stat.S_IXUSR)
        self.temp = self.dir / "temp"
        for p in (
            patch.dict(os.environ, {oc.EXECUTABLE_ENV: str(self.exe), "OPENCODE_API_KEY": "paga"}),
            patch.object(oc, "TEMP_DIR", self.temp),
        ):
            p.start()
            self.addCleanup(p.stop)
        oc.reset_models_cache()
        self.addCleanup(oc.reset_models_cache)
        self.provider = oc.OpenCodeProvider()

    def mode(self, name):
        (self.dir / "modo.txt").write_text(name)

    def calls(self):
        path = self.dir / "chamadas.jsonl"
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def analyze(self, model="deepseek-v4.1-flash-free", **kwargs):
        return self.provider.analyze_transcript("", model, "REGRAS", "fala", **kwargs)


class TestOpenCodeProvider(OpenCodeCase):
    def test_so_lista_modelos_gratuitos_e_sem_retencao_primeiro(self):
        self.assertEqual(
            self.provider.fetch_models(), ("deepseek-v4.1-flash-free", "big-pickle")
        )

    def test_analise_isolada_sem_ferramentas_e_com_acentos(self):
        texto = "[00:00:00] atenção, coração! " * 2000  # maior que um argumento do Windows
        data = self.provider.analyze_transcript(
            "", "big-pickle", "REGRAS çã", texto, fallback_instruction=" FORMATO"
        )
        self.assertEqual(data["clips"][0]["title"], "Ação")
        call = self.calls()[0]
        self.assertEqual(call["stdin"], texto)
        self.assertEqual(call["config"]["permission"], {"*": "deny"})
        agent = call["config"]["agent"]["cortes"]
        self.assertEqual(agent["prompt"], "REGRAS çã FORMATO")
        self.assertEqual(agent["permission"], {"*": "deny"})
        self.assertEqual(call["config"]["enabled_providers"], ["opencode"])
        self.assertEqual(call["cwd"], [])  # nenhum arquivo do usuario por perto
        self.assertNotIn("OPENCODE_API_KEY", call["env"])
        self.assertEqual(list(self.temp.iterdir()), [])  # a transcricao nao fica no disco

    def test_esforco_so_vai_quando_o_modelo_aceita(self):
        info = {}
        self.analyze(reasoning_effort="high", info=info)
        self.assertEqual(info["reasoning_applied"], "high")
        self.assertIn("--variant", self.calls()[-1]["args"])
        self.analyze(reasoning_effort="medium", info=info)
        self.assertEqual(info["reasoning_applied"], "ignorado")
        self.assertNotIn("--variant", self.calls()[-1]["args"])

    def test_limite_interrompe_as_repeticoes_internas(self):
        for mode, status in (("limite", 429), ("instavel", 503)):
            with self.subTest(mode):
                self.mode(mode)
                start = time.monotonic()
                with self.assertRaises(APIHTTPError) as ctx:
                    self.analyze()
                self.assertEqual(ctx.exception.status_code, status)
                self.assertNotIn("http", str(ctx.exception).split(":", 1)[1])
                self.assertLess(time.monotonic() - start, 15)

    def test_erro_do_modelo_guarda_o_codigo_http(self):
        self.mode("negado")
        with self.assertRaises(APIHTTPError) as ctx:
            self.analyze()
        self.assertEqual(ctx.exception.status_code, 401)

    def test_sem_resposta_vira_erro_claro(self):
        self.mode("vazio")
        with self.assertRaisesRegex(RuntimeError, "sem resposta"):
            self.analyze()

    def test_cancelar_e_tempo_limite_encerram_o_processo(self):
        self.mode("trava")
        cancel = Event()
        Timer(0.5, cancel.set).start()
        start = time.monotonic()
        with self.assertRaises(PipelineCancelledError):
            self.analyze(cancel_event=cancel)
        with self.assertRaises(TimeoutError):
            self.provider.ask("m", "s", "t", timeout=0.5)
        self.assertLess(time.monotonic() - start, 15)
        self.assertEqual(list(self.temp.iterdir()), [])

    def test_atalho_do_npm_aponta_para_o_programa(self):
        shim = self.dir / "npm" / "opencode.cmd"
        real = shim.parent / "node_modules" / "opencode-ai" / "bin" / "opencode.exe"
        real.parent.mkdir(parents=True)
        shim.write_text("")
        self.assertEqual(oc._behind_npm_shim(shim), shim)
        real.write_text("")
        self.assertEqual(oc._behind_npm_shim(shim), real)

    def test_pasta_antiga_de_um_app_encerrado_e_apagada(self):
        old, recent = self.temp / "opencode-velha", self.temp / "opencode-nova"
        other = self.temp / "video-do-usuario"
        for folder in (old, recent, other):
            folder.mkdir(parents=True)
        os.utime(old, (1, 1))
        os.utime(other, (1, 1))
        self.analyze()
        self.assertEqual({p.name for p in self.temp.iterdir()}, {recent.name, other.name})

    def test_botao_testar(self):
        name, models = oc.check_opencode()
        self.assertEqual((name, len(models)), ("OpenCode", 2))
        self.mode("negado")
        with self.assertRaisesRegex(ValueError, "chave ruim"):
            oc.check_opencode()
        with patch.dict(os.environ, {oc.EXECUTABLE_ENV: "nao-existe"}):
            with self.assertRaisesRegex(ValueError, "não foi encontrado"):
                oc.check_opencode()


class TestOpenCodeNaAnalise(OpenCodeCase):
    API = KeyTarget("groq", "Groq", "gsk_x", "", ("a", "b"))
    SEGMENTS = [Segment(0.0, 40.0, "fala de teste")]

    def test_ordem_reserva_escolhido_e_desligado(self):
        targets = factory.add_local_target([self.API], ProcessingOptions())
        self.assertEqual([t.provider for t in targets], ["groq", "opencode"])
        chosen = ProcessingOptions(ai_model="opencode:big-pickle")
        targets = factory.add_local_target([self.API], chosen)
        self.assertEqual([t.provider for t in targets], ["opencode", "groq"])
        self.assertEqual(targets[0].models[0], "big-pickle")
        off = ProcessingOptions(opencode_enabled=False)
        self.assertEqual(factory.add_local_target([self.API], off), [self.API])
        with patch.dict(os.environ, {oc.EXECUTABLE_ENV: "nao-existe"}):
            self.assertEqual(factory.add_local_target([], ProcessingOptions()), [])

    def test_modelo_que_deixou_de_ser_gratuito_nao_e_usado(self):
        target = factory.local_target(ProcessingOptions(ai_model="opencode:caro"))
        self.assertNotIn("caro", target.models)

    def test_sem_chave_a_analise_usa_o_opencode(self):
        with patch.object(ai_analyzer, "API_KEYS", []):
            clips = ai_analyzer.analyze(self.SEGMENTS, options=ProcessingOptions())
        self.assertEqual(len(clips), 1)
        self.assertEqual(self.calls()[0]["model"], "deepseek-v4.1-flash-free")

    def test_limite_gratuito_nao_insiste(self):
        self.mode("limite")
        start = time.monotonic()
        with patch.object(ai_analyzer, "API_KEYS", []):
            with self.assertRaisesRegex(RuntimeError, "limite gratuito do OpenCode"):
                ai_analyzer.analyze(self.SEGMENTS, options=ProcessingOptions())
        self.assertEqual(len(self.calls()), 1)
        self.assertLess(time.monotonic() - start, 10)

    def test_automatico_evita_modelos_que_treinam_com_o_texto(self):
        self.assertEqual(
            factory.local_target(ProcessingOptions()).models, ("deepseek-v4.1-flash-free",)
        )
        chosen = factory.local_target(ProcessingOptions(ai_model="opencode:big-pickle"))
        self.assertEqual(chosen.models, ("big-pickle", "deepseek-v4.1-flash-free"))
        self.assertEqual(oc.automatic_models(("x", "y")), ("x", "y"))

    def test_so_entra_depois_de_todos_os_modelos_das_chaves(self):
        real = ai_analyzer._call_with_schema_fallback
        order = []

        def call(target, model, *args, **kwargs):
            order.append(model)
            if target.provider == "groq":
                raise APIHTTPError(503, "overloaded")
            return real(target, model, *args, **kwargs)

        with (
            patch.object(ai_analyzer, "API_KEYS", ["gsk_x"]),
            patch.object(ai_analyzer, "_resolve_targets", lambda *a, **k: [self.API]),
            patch.object(ai_analyzer, "_call_with_schema_fallback", call),
        ):
            clips = ai_analyzer.analyze(self.SEGMENTS, options=ProcessingOptions())
        self.assertEqual(order, ["a", "b", "deepseek-v4.1-flash-free"])
        self.assertEqual(len(clips), 1)

    def test_preferencia_salva_antes_desta_versao_fica_ligada(self):
        saved = ProcessingOptions().to_dict()
        del saved["opencode_enabled"]
        self.assertTrue(ProcessingOptions.from_dict(saved).opencode_enabled)


class TestOpenCodeNaTela(OpenCodeCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def dialog(self, **options):
        from gui.settings_dialog import SettingsDialog

        # a consulta em segundo plano abriria processos depois do fim do teste
        with patch("gui.ai_model_picker.AIModelPicker.refresh"):
            dialog = SettingsDialog(ProcessingOptions(**options), embedded=True)
        self.addCleanup(dialog.deleteLater)
        return dialog

    def test_chave_liga_e_desliga_e_salva(self):
        dialog = self.dialog()
        combo = dialog.ai_model.combo
        self.assertTrue(dialog.opencode_enabled.isChecked())
        self.assertGreaterEqual(combo.findData("opencode:deepseek-v4.1-flash-free"), 0)
        dialog.opencode_enabled.setChecked(False)
        self.assertFalse(dialog.options.opencode_enabled)
        self.assertEqual(combo.findData("opencode:deepseek-v4.1-flash-free"), -1)
        self.assertFalse(self.dialog(opencode_enabled=False).opencode_enabled.isChecked())

    def test_sem_o_programa_mostra_como_instalar(self):
        with patch.dict(os.environ, {oc.EXECUTABLE_ENV: "nao-existe"}):
            dialog = self.dialog()
            self.assertFalse(dialog.opencode_install_btn.isHidden())
            self.assertEqual(dialog.opencode_test_btn.text(), "Verificar")
        dialog._sync_opencode()
        self.assertTrue(dialog.opencode_install_btn.isHidden())
        self.assertEqual(dialog.opencode_test_btn.text(), "Testar")

    def test_tela_principal_libera_sem_chave_de_api(self):
        from gui.window.source_state import SourceStateMixin

        class Tela(SourceStateMixin):
            options = ProcessingOptions()
            _configured_keys = staticmethod(lambda: ([], []))

        with patch("gui.window.source_state.shutil.which", lambda _n: "ffmpeg"):
            self.assertEqual(Tela()._environment_issues(), [])
            Tela.options = ProcessingOptions(opencode_enabled=False)
            self.assertEqual(len(Tela()._environment_issues()), 1)


if __name__ == "__main__":
    unittest.main()
