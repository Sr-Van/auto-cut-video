import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from gui.main_window import MainWindow
from gui.clip_card import ClipCard
from gui.projects_dialog import (
    ProjectsDialog,
    open_upload_pages,
    reveal_in_explorer,
)
from utils.report import (
    compute_average_viral_score,
    delete_project,
    load_projects_registry,
    load_report,
    register_project,
    remove_missing_projects,
    save_report,
    update_clip_published,
)


class TestProjectsRegistryAndDialog(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def test_save_report_includes_published_and_toggle(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "meu_video"
            clips = [
                {
                    "start": "00:00:10",
                    "end": "00:00:45",
                    "hook": "00:00:12",
                    "category": "EDUCATIVO",
                    "viral_score": 9,
                    "title": "Dica rapida",
                },
                {
                    "start": "00:01:00",
                    "end": "00:01:40",
                    "hook": "00:01:05",
                    "category": "POLÊMICO",
                    "viral_score": 10,
                    "title": "Opiniao forte",
                    "published": True,
                },
            ]
            clip_paths = [
                str(out_dir / "Dica rapida.mp4"),
                str(out_dir / "Opiniao forte.mp4"),
            ]
            report_path = save_report(clips, out_dir, clip_paths)

            loaded = load_report(report_path)
            self.assertEqual(len(loaded), 2)
            self.assertFalse(loaded[0]["published"])
            self.assertTrue(loaded[1]["published"])
            self.assertEqual(loaded[0]["file"], clip_paths[0])

            # Toggle published do primeiro clipe
            updated = update_clip_published(report_path, 0, True)
            self.assertTrue(updated[0]["published"])

            reloaded = load_report(report_path)
            self.assertTrue(reloaded[0]["published"])

            # Verifica se o CSV tambem contem a coluna published atualizada
            csv_text = (out_dir / "relatorio.csv").read_text(encoding="utf-8")
            self.assertIn("published", csv_text)
            self.assertIn("True", csv_text)

    def test_register_and_order_projects_newest_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_path = Path(tmp) / "projetos.json"
            dir_old = Path(tmp) / "video_antigo"
            dir_new = Path(tmp) / "video_novo"

            clips_old = [{"viral_score": 8}, {"viral_score": 9}]
            rep_old = save_report(clips_old, dir_old)
            entry_old = register_project(
                video_name="video_antigo",
                project_dir=dir_old,
                report_path=rep_old,
                clips=clips_old,
                registry_path=reg_path,
            )
            self.assertEqual(entry_old["clips_count"], 2)
            self.assertAlmostEqual(entry_old["average_viral_score"], 8.5)

            # Forca timestamp anterior para garantir teste de ordenacao
            data = json.loads(reg_path.read_text(encoding="utf-8"))
            data[0]["created_at"] = "2026-01-01T10:00:00"
            reg_path.write_text(json.dumps(data), encoding="utf-8")

            clips_new = [
                {"viral_score": 10},
                {"viral_score": 9},
                {"viral_score": 8},
            ]
            rep_new = save_report(clips_new, dir_new)
            entry_new = register_project(
                video_name="video_novo",
                project_dir=dir_new,
                report_path=rep_new,
                clips=clips_new,
                registry_path=reg_path,
            )
            self.assertEqual(entry_new["clips_count"], 3)
            self.assertAlmostEqual(entry_new["average_viral_score"], 9.0)

            projects = load_projects_registry(reg_path)
            self.assertEqual(len(projects), 2)
            self.assertEqual(projects[0]["video_name"], "video_novo")
            self.assertEqual(projects[1]["video_name"], "video_antigo")

    def test_delete_project_removes_entire_folder_and_registry_entry(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_path = Path(tmp) / "projetos.json"
            proj_dir = Path(tmp) / "projeto_para_excluir"
            proj_dir.mkdir(parents=True)
            dummy_clip = proj_dir / "corte_1.mp4"
            dummy_clip.write_bytes(b"mp4data")
            rep_path = save_report(
                [{"viral_score": 10, "title": "Corte 1"}],
                proj_dir,
                [str(dummy_clip)],
            )

            register_project(
                video_name="projeto_para_excluir",
                project_dir=proj_dir,
                report_path=rep_path,
                clips=[{"viral_score": 10, "title": "Corte 1"}],
                clip_paths=[str(dummy_clip)],
                registry_path=reg_path,
            )
            self.assertTrue(proj_dir.exists())
            self.assertEqual(len(load_projects_registry(reg_path)), 1)

            delete_project(proj_dir, registry_path=reg_path)
            self.assertFalse(proj_dir.exists())
            self.assertEqual(len(load_projects_registry(reg_path)), 0)

    def test_main_window_header_has_projects_button_and_no_pipeline_pronto(self) -> None:
        win = MainWindow()
        self.assertTrue(hasattr(win, "projects_button"))
        self.assertIn("Projetos", win.projects_button.text())

        # Verifica que o texto 'Pipeline local pronto' saiu do header
        header_texts = [
            lbl.text() for lbl in win.findChildren(type(win.stage_label))
        ]
        for txt in header_texts:
            self.assertNotIn("Pipeline local pronto", txt)

    def test_projects_dialog_accordion_and_actions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_path = Path(tmp) / "projetos.json"
            proj_dir = Path(tmp) / "video_teste_gui"
            clips = [
                {
                    "title": "Corte Alpha",
                    "viral_score": 9,
                    "start": "00:00:05",
                    "end": "00:00:40",
                    "category": "EDUCATIVO",
                }
            ]
            rep_path = save_report(clips, proj_dir)
            register_project(
                video_name="video_teste_gui",
                project_dir=proj_dir,
                report_path=rep_path,
                clips=clips,
                registry_path=reg_path,
            )

            dialog = ProjectsDialog(registry_path=reg_path)
            self.assertEqual(len(dialog.project_rows), 1)
            # O primeiro projeto ja vem selecionado e seus cortes aparecem no detalhe
            self.assertEqual(dialog.detail.project["video_name"], "video_teste_gui")
            self.assertEqual(len(dialog.detail.clip_cards), 1)
            card: ClipCard = dialog.detail.clip_cards[0]

            # Filtro "Nao publicados" mostra o projeto; "Publicados" nao
            dialog.filter_seg.set_current(1)
            self.assertFalse(dialog.project_rows[0].isHidden())
            dialog.filter_seg.set_current(2)
            self.assertTrue(dialog.project_rows[0].isHidden())
            self.assertTrue(dialog.empty_list.text())
            dialog.filter_seg.set_current(0)
            card = dialog.detail.clip_cards[0]

            # Marcar como publicado pelo card grava no relatorio
            self.assertFalse(card.is_published())
            card.set_published(True)
            self.assertTrue(load_report(rep_path)[0]["published"])
            self.assertIn("1 publicado", dialog.detail.count_line.text())

            # Busca sem resultado mostra mensagem em vez de area vazia
            dialog.search_input.setText("nao-existe-xyz")
            self.assertTrue(dialog.project_rows[0].isHidden())
            self.assertIn("Nenhum projeto encontrado", dialog.empty_list.text())
            dialog.search_input.setText("")

            # Excluir projeto pelo detalhe
            deleted = dialog.detail.confirm_and_delete(skip_confirm=True)
            self.assertTrue(deleted)
            self.assertFalse(proj_dir.exists())
            self.assertEqual(len(dialog.project_rows), 0)

    def test_remove_missing_projects_keeps_disk_untouched(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            reg_path = Path(tmp) / "projetos.json"
            alive = Path(tmp) / "vivo"
            clips = [{"title": "A", "viral_score": 9}]
            rep_alive = save_report(clips, alive)
            register_project(
                video_name="vivo", project_dir=alive, report_path=rep_alive,
                clips=clips, registry_path=reg_path,
            )
            gone = Path(tmp) / "sumiu"
            rep_gone = save_report(clips, gone)
            register_project(
                video_name="sumiu", project_dir=gone, report_path=rep_gone,
                clips=clips, registry_path=reg_path,
            )
            import shutil
            shutil.rmtree(gone)

            dialog = ProjectsDialog(registry_path=reg_path)
            self.assertTrue(dialog.missing_row.isVisibleTo(dialog))
            removed = dialog.remove_missing()
            self.assertEqual(removed, 1)
            self.assertEqual(
                [p["video_name"] for p in load_projects_registry(reg_path)], ["vivo"]
            )
            self.assertTrue(alive.exists())
            self.assertEqual(remove_missing_projects(reg_path), 0)

    def test_compute_average_viral_score_empty(self) -> None:
        self.assertEqual(compute_average_viral_score([]), 0.0)

    def test_old_format_is_offered_a_swap_and_never_changes_alone(self) -> None:
        win = MainWindow()
        self.addCleanup(win.deleteLater)
        win.controller.save_options = lambda _options: None
        win.options.layout_id = "center"
        win._refresh_summary()
        self.assertNotIn("center", win.format_cards)
        self.assertFalse(win.replace_format_row.isHidden())
        self.assertEqual(win.options.layout_id, "center")

        win.replace_format_button.click()
        self.assertEqual(win.options.layout_id, "follow")
        self.assertTrue(win.replace_format_row.isHidden())
        self.assertTrue(win.format_cards["follow"].is_selected())

    def test_integrated_navigation_and_quick_controls_sync(self) -> None:
        win = MainWindow()
        self.assertEqual(win.main_stack.currentIndex(), 0)

        # Alterna para Projetos e Ajustes na mesma janela (sem abrir modais bloqueantes)
        win.open_projects()
        self.assertEqual(win.main_stack.currentIndex(), 1)

        win.open_settings()
        self.assertEqual(win.main_stack.currentIndex(), 2)

        win.workspace_button.setChecked(True)
        self.assertEqual(win.main_stack.currentIndex(), 0)

        # Escolher um estilo na tela Cortar atualiza options e sincroniza com Ajustes
        win.select_quick_preset("stronda_red_box")
        self.assertEqual(win.options.caption_highlight_color, "#EF4444")

        win.open_settings()
        self.assertEqual(
            win.settings_view.preset_grid.selected_preset(), "stronda_red_box"
        )

        # Duração e rigor em linguagem simples mapeiam para os valores técnicos
        win.workspace_button.setChecked(True)
        win.duration_seg.set_current(0)
        self.assertEqual(
            (win.options.min_clip_duration, win.options.max_clip_duration), (15, 40)
        )
        win.rigor_seg.set_current(2)
        self.assertEqual(win.options.min_viral_score, 9)

        # Link e arquivo: uma origem por vez, link inválido não habilita o botão
        win.video_link.setText("isso nao e link")
        self.assertFalse(win.process_button.isEnabled())
        win.video_link.setText("youtu.be/abc123")
        self.assertTrue(win.process_button.isEnabled())
        self.assertEqual(win._active_source()[0], "https://youtu.be/abc123")
        win.video_link.clear()

        # Ao concluir, a tela Cortar mostra os resultados
        win.on_finished(
            {
                "clips": [
                    {
                        "title": "Corte Direto",
                        "viral_score": 9,
                        "start": "00:00:10",
                        "end": "00:00:45",
                        "category": "EDUCATIVO",
                    }
                ],
                "clip_paths": [],
                "report_path": None,
            }
        )
        self.assertEqual(win.workspace_stack.currentIndex(), 2)
        self.assertEqual(win.result_count.text(), "1 corte pronto")
        self.assertEqual(len(win.results_grid.widgets()), 1)

        # "Novo vídeo" volta para a configuração
        win.start_new_video()
        self.assertEqual(win.workspace_stack.currentIndex(), 0)

    def test_postar_opens_upload_pages_without_touching_clipboard(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            dummy_file = Path(tmp) / "corte_teste.mp4"
            dummy_file.write_bytes(b"dummy mp4")
            QApplication.clipboard().setText("titulo copiado antes")

            with patch("webbrowser.open_new_tab") as mock_open_tab, \
                 patch("gui.projects_dialog.reveal_in_explorer") as mock_reveal:
                open_upload_pages(str(dummy_file))

                opened_urls = [call.args[0] for call in mock_open_tab.call_args_list]
                self.assertIn("https://www.youtube.com/upload", opened_urls)
                self.assertIn(
                    "https://www.tiktok.com/tiktokstudio/upload?from=webapp&tab=video",
                    opened_urls,
                )
                mock_reveal.assert_called_once_with(dummy_file.resolve())

            # A área de transferência continua com o que o usuário copiou
            self.assertEqual(QApplication.clipboard().text(), "titulo copiado antes")

            with patch("PySide6.QtGui.QDesktopServices.openUrl") as mock_open_url:
                reveal_in_explorer(str(dummy_file))
                mock_open_url.assert_called_once()
                opened_url = mock_open_url.call_args[0][0]
                self.assertEqual(
                    Path(opened_url.toLocalFile()).resolve(),
                    dummy_file.parent.resolve(),
                )

            # Card do corte: "Postar" abre as paginas e ja marca como publicado
            clip = {"title": "Corte A", "viral_score": 9, "file": str(dummy_file)}
            card = ClipCard(clip, str(dummy_file), 0)
            posted, changed = [], []
            card.posted.connect(lambda p, i, m: posted.append((p, i, m)))
            card.published_changed.connect(lambda i, v: changed.append((i, v)))
            self.assertEqual(card.post_button.text(), "Postar ↗")
            with patch("gui.projects_dialog.open_upload_pages") as mock_open:
                card.post_button.click()
                mock_open.assert_called_once_with(str(dummy_file))
            self.assertTrue(card.is_published())
            self.assertIn("Postar de novo", card.post_button.text())
            self.assertEqual(posted, [(str(dummy_file), 0, True)])
            self.assertEqual(changed, [(0, True)])

            # Postar de novo: abre as paginas, continua publicado e nao emite mudanca
            with patch("gui.projects_dialog.open_upload_pages") as mock_open:
                card.post_button.click()
                mock_open.assert_called_once_with(str(dummy_file))
            self.assertTrue(card.is_published())
            self.assertIn("Postar de novo", card.post_button.text())
            self.assertEqual(posted[-1], (str(dummy_file), 0, False))
            self.assertEqual(changed, [(0, True)])

            # O menu "⋯" desmarca
            card.act_publish.trigger()
            self.assertFalse(card.is_published())
            self.assertEqual(card.post_button.text(), "Postar ↗")

            # Corte sem arquivo: abre as paginas, mas nao marca
            ghost = ClipCard({"title": "Sem arquivo"}, str(Path(tmp) / "nao_existe.mp4"), 1)
            ghost_posted = []
            ghost.posted.connect(lambda p, i, m: ghost_posted.append(m))
            with patch("gui.projects_dialog.open_upload_pages") as mock_open:
                ghost.post_button.click()
                mock_open.assert_called_once_with("")
            self.assertFalse(ghost.is_published())
            self.assertEqual(ghost.post_button.text(), "Postar ↗")
            self.assertEqual(ghost_posted, [False])

    def test_postar_survives_handler_that_deletes_the_card(self) -> None:
        import shiboken6

        with tempfile.TemporaryDirectory() as tmp:
            clip_file = Path(tmp) / "c.mp4"
            clip_file.write_bytes(b"x")
            card = ClipCard({"title": "A"}, str(clip_file), 0)
            posted = []
            card.posted.connect(lambda p, i, m: posted.append(m))
            card.published_changed.connect(lambda i, v: shiboken6.delete(card))
            with patch("gui.projects_dialog.open_upload_pages"):
                card.post()
            self.assertEqual(posted, [True])
            self.assertFalse(shiboken6.isValid(card))


class TestPostSyncsWithProjects(unittest.TestCase):
    """Postar na tela de resultados e o que aparece em Projetos."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.reg = self.tmp / "projetos.json"
        # Nada de miniatura/ffmpeg, navegador nem Explorer nos testes
        for patcher in (
            patch.object(MainWindow, "request_clip_thumb", lambda *a, **k: None),
            patch("gui.projects_dialog.open_upload_pages"),
            patch("webbrowser.open_new_tab"),
            patch("gui.projects_dialog.reveal_in_explorer"),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _make_project(self, name="video_x", titles=("A", "B")):
        proj_dir = self.tmp / name
        proj_dir.mkdir(parents=True, exist_ok=True)
        paths = []
        for t in titles:
            f = proj_dir / f"{t}.mp4"
            f.write_bytes(b"mp4")
            paths.append(str(f))
        clips = [
            {"title": t, "viral_score": 9, "start": "00:00:05", "end": "00:00:40"}
            for t in titles
        ]
        rep = save_report(clips, proj_dir, paths)
        register_project(
            video_name=name, project_dir=proj_dir, report_path=rep,
            clips=clips, clip_paths=paths, registry_path=self.reg,
        )
        return proj_dir, rep, paths

    def _make_window(self, rep, paths) -> MainWindow:
        win = MainWindow()
        self.addCleanup(win.deleteLater)
        # Registro temporario: nunca o output/ de verdade
        win.projects_view.registry_path = self.reg
        win.projects_view.detail.registry_path = self.reg
        win.projects_view.refresh_projects()
        win.on_finished(
            {"clips": load_report(rep), "clip_paths": paths, "report_path": rep}
        )
        return win

    def test_post_on_results_marks_report_and_projects_view(self) -> None:
        proj_dir, rep, paths = self._make_project()
        win = self._make_window(rep, paths)
        pv = win.projects_view
        # Projetos ja mostra este projeto (o caso do bug: nao era recarregado)
        self.assertEqual(len(pv.project_rows), 1)
        self.assertEqual(pv.detail.report_path, rep)
        detail_cards = list(pv.detail.clip_cards)
        self.assertFalse(detail_cards[0].is_published())
        self.assertIn("0 de 2 publicados", pv.project_rows[0].meta_lbl.text())

        result_card = win.results_grid.widgets()[0]
        with patch.object(win.toast, "show_message") as toast:
            result_card.post_button.click()

        # Gravou no JSON e no CSV
        self.assertTrue(load_report(rep)[0]["published"])
        self.assertFalse(load_report(rep)[1]["published"])
        csv_lines = (proj_dir / "relatorio.csv").read_text(encoding="utf-8").splitlines()
        self.assertTrue(csv_lines[1].endswith("True"))
        self.assertTrue(csv_lines[2].endswith("False"))
        # Toast diz que marcou e como desfazer
        body = toast.call_args.args[1]
        self.assertIn("marcado como publicado", body)
        self.assertIn("Desmarcar publicado", body)

        # Projetos, imediatamente: mesmos cards (sem reconstruir), publicado, contadores
        self.assertEqual(pv.detail.clip_cards, detail_cards)
        self.assertTrue(detail_cards[0].is_published())
        self.assertFalse(detail_cards[1].is_published())
        self.assertIn("1 publicado", pv.detail.count_line.text())
        self.assertIn("1 aguardando", pv.detail.count_line.text())
        self.assertIn("1 de 2 publicados", pv.project_rows[0].meta_lbl.text())
        self.assertTrue(pv.project_rows[0].has_pending())

        # E depois de trocar para a aba Projetos
        win.open_projects()
        self.assertEqual(win.main_stack.currentIndex(), 1)
        self.assertTrue(pv.detail.clip_cards[0].is_published())
        self.assertIn("1 publicado", pv.detail.count_line.text())
        self.assertIn("1 de 2 publicados", pv.project_rows[0].meta_lbl.text())

        # Marcar o segundo fecha o projeto: linha e filtros acompanham
        win.results_grid.widgets()[1].post_button.click()
        self.assertIn("2 de 2 publicados", pv.project_rows[0].meta_lbl.text())
        self.assertTrue(pv.project_rows[0].is_fully_published())
        self.assertFalse(pv.project_rows[0].has_pending())
        self.assertIn("Publicados 1", pv.filter_seg.group.button(2).text())

    def test_post_again_and_missing_file_toasts(self) -> None:
        proj_dir, rep, paths = self._make_project()
        Path(paths[1]).unlink()
        win = self._make_window(rep, paths)
        first, missing = win.results_grid.widgets()
        with patch.object(win.toast, "show_message") as toast:
            first.post_button.click()
            first.post_button.click()
            again = toast.call_args.args[1]
            missing.post_button.click()
            ghost = toast.call_args.args[1]
        self.assertIn("continua marcado como publicado", again)
        self.assertNotIn("Desmarcar", again)
        self.assertTrue(load_report(rep)[0]["published"])
        self.assertFalse(load_report(rep)[1]["published"])
        self.assertIn("não foi encontrado", ghost)
        self.assertIn("Nada foi marcado", ghost)

    def test_unmark_on_results_is_reflected_in_projects(self) -> None:
        proj_dir, rep, paths = self._make_project()
        win = self._make_window(rep, paths)
        pv = win.projects_view
        card = win.results_grid.widgets()[0]
        card.post_button.click()
        self.assertTrue(pv.detail.clip_cards[0].is_published())

        card.act_publish.trigger()  # "Desmarcar publicado"
        self.assertFalse(load_report(rep)[0]["published"])
        self.assertFalse(pv.detail.clip_cards[0].is_published())
        self.assertIn("0 publicado", pv.detail.count_line.text())
        self.assertIn("0 de 2 publicados", pv.project_rows[0].meta_lbl.text())
        win.open_projects()
        self.assertFalse(pv.detail.clip_cards[0].is_published())

    def test_projects_to_results_still_syncs(self) -> None:
        proj_dir, rep, paths = self._make_project()
        win = self._make_window(rep, paths)
        pv = win.projects_view
        old_cards = win.results_grid.widgets()
        self.assertFalse(old_cards[0].is_published())

        pv.detail.clip_cards[1].set_published(True)
        self.assertTrue(load_report(rep)[1]["published"])
        new_cards = win.results_grid.widgets()
        self.assertIsNot(new_cards[0], old_cards[0])  # grade refeita
        self.assertFalse(new_cards[0].is_published())
        self.assertTrue(new_cards[1].is_published())
        self.assertIn("1 de 2 publicados", pv.project_rows[0].meta_lbl.text())

        # E postar em Projetos marca e atualiza a tela de resultados
        pv.detail.clip_cards[0].post_button.click()
        self.assertTrue(load_report(rep)[0]["published"])
        self.assertTrue(win.results_grid.widgets()[0].is_published())
        self.assertIn("2 de 2 publicados", pv.project_rows[0].meta_lbl.text())

    def test_refresh_projects_syncs_detail_with_disk(self) -> None:
        proj_dir, rep, paths = self._make_project()
        dialog = ProjectsDialog(registry_path=self.reg)
        self.addCleanup(dialog.deleteLater)
        cards = list(dialog.detail.clip_cards)
        events = []
        dialog.clip_published_changed.connect(lambda *a: events.append(a))

        # Mudanca externa so em `published`: atualiza no lugar, sem sinais
        update_clip_published(rep, 1, True)
        dialog.refresh_projects()
        self.assertEqual(dialog.detail.clip_cards, cards)
        self.assertTrue(cards[1].is_published())
        self.assertIn("1 publicado", dialog.detail.count_line.text())
        self.assertIn("1 de 2 publicados", dialog.project_rows[0].meta_lbl.text())
        self.assertEqual(events, [])

        # Reprocessado (mesma pasta, cortes diferentes): reconstroi o detalhe
        new_clips = [
            {"title": "Novo 1", "viral_score": 8, "start": "00:00:01", "end": "00:00:30"},
            {"title": "Novo 2", "viral_score": 8, "start": "00:01:01", "end": "00:01:30"},
            {"title": "Novo 3", "viral_score": 8, "start": "00:02:01", "end": "00:02:30"},
        ]
        save_report(new_clips, proj_dir)
        register_project(
            video_name="video_x", project_dir=proj_dir, report_path=rep,
            clips=new_clips, registry_path=self.reg,
        )
        dialog.refresh_projects()
        self.assertEqual(len(dialog.detail.clip_cards), 3)
        self.assertEqual(dialog.detail.clip_cards[0].clip["title"], "Novo 1")
        self.assertIn("3 cortes", dialog.detail.count_line.text())
        self.assertIn("0 de 3 publicados", dialog.project_rows[0].meta_lbl.text())
        # O detalhe guarda a entrada nova do registro
        self.assertEqual(dialog.detail.project["clips_count"], 3)


if __name__ == "__main__":
    unittest.main()
