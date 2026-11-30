"""Aba Desempenho: lista, detalhe, estado vazio, atalho e combo de esforço."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import QApplication, QLabel

from core import metrics as run_metrics
from core.options import ProcessingOptions
from gui import performance_view as pv
from gui.main_window import MainWindow
from gui.settings_dialog import SettingsDialog

_APP = QApplication.instance() or QApplication([])


def _entry(run_id, started_at, *, status="concluido", titulo="Video", error="", cached=False):
    m = run_metrics.RunMetrics(ProcessingOptions(ai_reasoning_effort="low"))
    m.run_id = run_id
    m.started_at = started_at
    m.titulo = titulo
    m.origem = "link"
    m.duracao_video_s = 3725.0
    m.add_seconds(run_metrics.STAGE_AUDIO, 12.0)
    m.note(run_metrics.STAGE_AUDIO, reaproveitado=False)
    m.add_seconds(run_metrics.STAGE_SECTIONS, 40.0)
    m.note(run_metrics.STAGE_SECTIONS, quantidade=3, reaproveitados=1)
    m.add_seconds(run_metrics.STAGE_TRANSCRIPTION, 0.2 if cached else 130.0)
    m.note(run_metrics.STAGE_TRANSCRIPTION, em_cache=cached)
    m.add_seconds(run_metrics.STAGE_ANALYSIS, 35.0)
    m.note(
        run_metrics.STAGE_ANALYSIS,
        provedor="Groq",
        modelo="llama-3.3-70b-versatile",
        esforco_pedido="low",
        esforco_aplicado="ignorado",
        blocos=1,
    )
    m.add_attempt("Groq", "llama-3.3-70b-versatile", 3.2, "429", bloco=1, http=429)
    m.add_attempt("Groq", "openai/gpt-oss-120b", 31.0, "ok", bloco=1)
    m.finish(status, error)
    data = m.to_dict()
    data["started_at"] = started_at
    return data


def _write_history(path: Path, entries):
    for entry in entries:
        run_metrics.append_history(path, entry)


def _all_text(widget) -> str:
    return "\n".join(lbl.text() for lbl in widget.findChildren(QLabel))


class TestFormatting(unittest.TestCase):
    def test_duration_and_dash(self):
        self.assertEqual(pv.fmt_duration(None), "—")
        self.assertEqual(pv.fmt_duration(0.2), "< 1 s")
        self.assertEqual(pv.fmt_duration(3725), "01:02:05")

    def test_stage_times_none_when_stage_did_not_run(self):
        rows = {r["key"]: r for r in pv.stage_times({"origem": "arquivo"})}
        for key in ("audio", "trechos", "transcricao", "analise"):
            self.assertIsNone(rows[key]["seconds"])

    def test_row_meta_has_date_origin_and_three_times(self):
        meta = pv.row_meta(_entry("a", "2026-03-04T10:00:00-03:00"))
        self.assertIn("04/03", meta)
        self.assertIn("link", meta)
        self.assertIn("00:00:52 + 00:02:10 + 00:00:35", meta)


class TestPerformanceView(unittest.TestCase):
    def test_empty_history_shows_empty_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            view = pv.PerformanceView(lambda: Path(tmp) / "desempenho.jsonl")
            self.assertEqual(view.rows, [])
            self.assertEqual(view.empty_list.text(), pv.EMPTY_TEXT)
            self.assertFalse(view.empty_list.isHidden())
            self.assertIsNone(view.detail.entry)

    def test_lists_entries_newest_first_and_selection_shows_detail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desempenho.jsonl"
            _write_history(
                path,
                [
                    _entry("a", "2026-03-01T10:00:00-03:00", titulo="Primeiro"),
                    _entry(
                        "b", "2026-03-02T10:00:00-03:00", titulo="Segundo",
                        status="falhou", error="whisper explodiu", cached=True,
                    ),
                ],
            )
            with path.open("a", encoding="utf-8") as fh:
                fh.write("{quebrada\n")
            view = pv.PerformanceView(lambda: path)
            self.assertEqual(len(view.rows), 2)
            self.assertEqual(view.rows[0].entry["run_id"], "b")
            self.assertTrue(view.empty_list.isHidden())
            # a mais recente vem selecionada
            self.assertEqual(view.detail.title.text(), "Segundo")
            text = _all_text(view.detail)
            self.assertIn("whisper explodiu", text)
            self.assertIn("em cache", text)
            self.assertIn("falhou", text)
            self.assertIn("Esforço de raciocínio", text)
            self.assertIn("Groq", text)
            self.assertIn("ignorado pelo provedor", text)
            self.assertIn("Soma dos tempos medidos", text)

            view.select_index(1)
            self.assertEqual(view.detail.title.text(), "Primeiro")
            self.assertEqual(view.rows[1].property("selected"), "true")
            self.assertEqual(view.rows[0].property("selected"), "false")

    def test_refresh_picks_up_new_entries_and_keeps_selection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desempenho.jsonl"
            _write_history(path, [_entry("a", "2026-03-01T10:00:00-03:00", titulo="A")])
            view = pv.PerformanceView(lambda: path)
            _write_history(path, [_entry("b", "2026-03-02T10:00:00-03:00", titulo="B")])
            view.refresh()
            self.assertEqual(len(view.rows), 2)
            self.assertEqual(view.detail.title.text(), "A")

    def test_missing_stages_show_dash(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desempenho.jsonl"
            m = run_metrics.RunMetrics(ProcessingOptions())
            m.titulo = "So arquivo"
            m.origem = "arquivo"
            m.finish("cancelado")
            run_metrics.append_history(path, m)
            view = pv.PerformanceView(lambda: path)
            self.assertEqual(view.detail.title.text(), "So arquivo")
            self.assertIn("—", _all_text(view.detail))
            self.assertEqual(view.rows[0].pill.text(), "cancelado")


class TestMainWindowIntegration(unittest.TestCase):
    def test_fourth_tab_and_ctrl4_open_performance_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            win = MainWindow()
            win.performance_view.path_provider = lambda: Path(tmp) / "desempenho.jsonl"
            self.assertEqual(win.performance_button.text(), "Desempenho")
            self.assertIs(win.main_stack.widget(3), win.performance_view)
            shortcut = next(
                sc for sc in win._shortcuts if sc.key() == QKeySequence("Ctrl+4")
            )
            shortcut.activated.emit()
            self.assertEqual(win.main_stack.currentIndex(), 3)
            self.assertTrue(win.performance_button.isChecked())
            self.assertEqual(win.performance_view.empty_list.text(), pv.EMPTY_TEXT)

            # abrir a aba recarrega o historico
            _write_history(
                Path(tmp) / "desempenho.jsonl",
                [_entry("x", "2026-03-01T10:00:00-03:00", titulo="Novo")],
            )
            win.workspace_button.setChecked(True)
            win.performance_button.setChecked(True)
            self.assertEqual(len(win.performance_view.rows), 1)


class TestSettingsEffortCombo(unittest.TestCase):
    def test_combo_round_trips_through_options(self):
        opts = ProcessingOptions(ai_reasoning_effort="high")
        dialog = SettingsDialog(opts)
        self.assertEqual(dialog.ai_reasoning_effort.currentData(), "high")
        dialog.ai_reasoning_effort.setCurrentIndex(dialog.ai_reasoning_effort.findData("off"))
        dialog._write_into(opts)
        self.assertEqual(opts.ai_reasoning_effort, "off")
        dialog.ai_reasoning_effort.setCurrentIndex(0)
        dialog._write_into(opts)
        self.assertEqual(opts.ai_reasoning_effort, "")


if __name__ == "__main__":
    unittest.main()
