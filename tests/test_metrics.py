"""Metricas de desempenho: etapas, historico em JSONL, pipeline e analise de IA."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from core import ai_analyzer, cache, downloader, pipeline
from core import metrics as run_metrics
from core.exceptions import PipelineCancelledError
from core.options import ProcessingOptions
from tests._isolation import isolate_projects_registry
from core.providers import APIHTTPError
from core.providers.base import KeyTarget
from core.transcriber import Segment


class TestRunMetrics(unittest.TestCase):
    def test_stage_measures_with_perf_counter_and_sums_repeats(self):
        m = run_metrics.RunMetrics()
        with mock.patch.object(
            run_metrics.time, "perf_counter", side_effect=[1.0, 3.5, 10.0, 11.0]
        ):
            with m.stage(run_metrics.STAGE_TRANSCRIPTION):
                pass
            with m.stage(run_metrics.STAGE_TRANSCRIPTION):
                pass
        self.assertAlmostEqual(m.seconds(run_metrics.STAGE_TRANSCRIPTION), 3.5)

    def test_stage_records_time_even_when_block_raises(self):
        m = run_metrics.RunMetrics()
        with self.assertRaises(RuntimeError):
            with m.stage(run_metrics.STAGE_ANALYSIS):
                raise RuntimeError("falhou")
        self.assertIsNotNone(m.seconds(run_metrics.STAGE_ANALYSIS))

    def test_to_dict_has_none_for_stages_that_did_not_run(self):
        m = run_metrics.RunMetrics()
        m.origem = "arquivo"
        data = m.to_dict()
        self.assertIsNone(data["download"])
        self.assertIsNone(data["transcricao"])
        self.assertIsNone(data["analise"])
        self.assertEqual(data["origem"], "arquivo")
        json.dumps(data)

    def test_to_dict_reports_cache_and_reuse_flags(self):
        m = run_metrics.RunMetrics()
        m.add_seconds(run_metrics.STAGE_AUDIO, 2.0)
        m.note(run_metrics.STAGE_AUDIO, reaproveitado=True)
        m.add_seconds(run_metrics.STAGE_SECTIONS, 8.5)
        m.note(run_metrics.STAGE_SECTIONS, quantidade=3, reaproveitados=1)
        m.add_seconds(run_metrics.STAGE_TRANSCRIPTION, 0.01)
        m.note(run_metrics.STAGE_TRANSCRIPTION, em_cache=True)
        m.add_seconds(run_metrics.STAGE_ANALYSIS, 4.0)
        m.note(run_metrics.STAGE_ANALYSIS, em_cache=True)
        data = m.to_dict()
        self.assertTrue(data["download"]["audio"]["reaproveitado"])
        self.assertEqual(data["download"]["trechos"]["quantidade"], 3)
        self.assertEqual(data["download"]["trechos"]["reaproveitados"], 1)
        self.assertTrue(data["transcricao"]["em_cache"])
        self.assertTrue(data["analise"]["em_cache"])

    def test_finish_sets_status_error_and_timestamp(self):
        m = run_metrics.RunMetrics()
        m.finish(run_metrics.STATUS_FAILED, "x" * 2000)
        data = m.to_dict()
        self.assertEqual(data["status"], "falhou")
        self.assertTrue(data["finished_at"])
        self.assertLessEqual(len(data["error"]), 500)

    def test_settings_snapshot_has_canonical_labels_and_no_api_keys(self):
        secret = "sk-or-v1-SEGREDO123456"
        opts = ProcessingOptions(
            ai_model="openrouter:google/gemma",
            ai_reasoning_effort="low",
            focus_instruction="foco",
            max_clips=7,
        )
        m = run_metrics.RunMetrics(opts)
        m.set_providers(
            [KeyTarget("openrouter", "OpenRouter", secret, "https://x", ("m1", "m2"))]
        )
        data = m.to_dict()
        conf = data["configuracoes"]
        self.assertEqual(conf["Modelo de IA"], "openrouter:google/gemma")
        self.assertEqual(conf["Esforço de raciocínio"], "low")
        self.assertEqual(conf["Quantidade de cortes"], 7)
        self.assertEqual(conf["Instrução para a IA"], "sim")
        self.assertEqual(conf["Provedores e modelos"][0]["provedor"], "OpenRouter")
        self.assertEqual(conf["Provedores e modelos"][0]["modelos"], ["m1", "m2"])
        dumped = json.dumps(data, ensure_ascii=False)
        self.assertNotIn(secret, dumped)
        self.assertNotIn("api_key", dumped.lower())
        # nada que dependa da maquina
        for forbidden in ("encoder", "gpu", "device", "compute", "thread"):
            self.assertNotIn(forbidden, dumped.lower())

    def test_default_effort_shows_provider_default(self):
        conf = run_metrics.settings_snapshot(ProcessingOptions())
        self.assertEqual(conf["Esforço de raciocínio"], "padrão do provedor")
        self.assertEqual(conf["Modelo de IA"], "automático")
        self.assertEqual(conf["Instrução para a IA"], "não")


class TestHistory(unittest.TestCase):
    def test_append_and_load_newest_first_tolerating_corrupt_lines(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = run_metrics.history_path(Path(tmp) / "saida")
            self.assertEqual(path.name, "desempenho.jsonl")
            self.assertEqual(run_metrics.load_history(path), [])
            run_metrics.append_history(
                path, {"run_id": "a", "started_at": "2026-01-01T10:00:00-03:00"}
            )
            with path.open("a", encoding="utf-8") as fh:
                fh.write("{linha quebrada\n\n[1, 2]\n")
            run_metrics.append_history(
                path, {"run_id": "c", "started_at": "2026-01-03T10:00:00-03:00"}
            )
            run_metrics.append_history(
                path, {"run_id": "b", "started_at": "2026-01-02T10:00:00-03:00"}
            )
            loaded = run_metrics.load_history(path)
            self.assertEqual([e["run_id"] for e in loaded], ["c", "b", "a"])
            self.assertEqual(len(run_metrics.load_history(path, limit=2)), 2)

    def test_append_accepts_run_metrics_and_only_appends(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "desempenho.jsonl"
            m = run_metrics.RunMetrics()
            run_metrics.append_history(path, m)
            run_metrics.append_history(path, m)
            self.assertEqual(
                len(path.read_text(encoding="utf-8").strip().splitlines()), 2
            )


class TestAnalysisCacheKey(unittest.TestCase):
    def test_effort_changes_key_and_empty_effort_keeps_old_shape(self):
        base = {"video_hash": "h", "whisper_model": "turbo", "language": "pt"}
        old = cache.make_analysis_key(base)
        self.assertNotIn("ai_reasoning_effort", old)
        self.assertEqual(old, cache.make_analysis_key(base, ai_reasoning_effort=""))
        high = cache.make_analysis_key(base, ai_reasoning_effort="high")
        low = cache.make_analysis_key(base, ai_reasoning_effort="low")
        self.assertNotEqual(old, high)
        self.assertNotEqual(high, low)

    def test_option_normalizes_invalid_effort(self):
        self.assertEqual(
            ProcessingOptions(ai_reasoning_effort=" HIGH ").ai_reasoning_effort, "high"
        )
        self.assertEqual(
            ProcessingOptions(ai_reasoning_effort="turbo").ai_reasoning_effort, ""
        )
        restored = ProcessingOptions.from_json(
            ProcessingOptions(ai_reasoning_effort="low").to_json()
        )
        self.assertEqual(restored.ai_reasoning_effort, "low")


class TestAnalyzerMetrics(unittest.TestCase):
    def _targets(self):
        return [
            KeyTarget("groq", "Groq", "gsk_segredo1", "http://x", ("m1",)),
            KeyTarget("google", "Google AI Studio", "AIzaSegredo2", "http://y", ("g1",)),
        ]

    def test_attempts_winner_and_effort_are_recorded(self):
        calls = []

        def fake_call(target, model, _sys, _block, reasoning_effort="", info=None):
            calls.append((target.provider, reasoning_effort))
            if target.provider == "groq":
                raise APIHTTPError(429, "rate limit por minuto")
            if info is not None:
                info["reasoning_applied"] = reasoning_effort
            return {
                "clips": [
                    {
                        "start": "00:00:00",
                        "end": "00:00:40",
                        "viral_score": 9,
                        "title": "T",
                    }
                ]
            }

        m = run_metrics.RunMetrics()
        opts = ProcessingOptions(ai_reasoning_effort="low")
        with (
            mock.patch.object(
                ai_analyzer, "_resolve_targets", return_value=self._targets()
            ),
            mock.patch.object(
                ai_analyzer, "_call_with_schema_fallback", side_effect=fake_call
            ),
        ):
            with m.stage(run_metrics.STAGE_ANALYSIS):
                clips = ai_analyzer.analyze(
                    [Segment(start=0.0, end=40.0, text="Teste")],
                    api_keys=["gsk_x"],
                    options=opts,
                    metrics=m,
                )
        self.assertEqual(len(clips), 1)
        self.assertEqual(calls, [("groq", "low"), ("google", "low")])
        analysis = m.to_dict()["analise"]
        self.assertEqual(analysis["provedor"], "Google AI Studio")
        self.assertEqual(analysis["modelo"], "g1")
        self.assertEqual(analysis["esforco_pedido"], "low")
        self.assertEqual(analysis["esforco_aplicado"], "low")
        self.assertEqual(analysis["blocos"], 1)
        self.assertEqual(
            [a["resultado"] for a in analysis["tentativas"]], ["429", "ok"]
        )
        self.assertEqual(analysis["tentativas"][0]["provedor"], "Groq")
        dumped = json.dumps(m.to_dict())
        self.assertNotIn("gsk_segredo1", dumped)
        self.assertNotIn("AIzaSegredo2", dumped)

    def test_filter_failure_is_recorded_once_as_error_and_sets_no_winner(self):
        single = [KeyTarget("groq", "Groq", "gsk_segredo1", "http://x", ("m1",))]
        ok_data = {"clips": [{"start": "00:00:00", "end": "00:00:40", "viral_score": 9}]}
        m = run_metrics.RunMetrics()
        with (
            mock.patch.object(ai_analyzer, "_resolve_targets", return_value=single),
            mock.patch.object(
                ai_analyzer, "_call_with_schema_fallback", return_value=ok_data
            ),
            mock.patch.object(
                ai_analyzer, "_filter_by_score", side_effect=RuntimeError("filtro")
            ),
        ):
            with self.assertRaises(RuntimeError):
                with m.stage(run_metrics.STAGE_ANALYSIS):
                    ai_analyzer.analyze(
                        [Segment(start=0.0, end=40.0, text="Teste")],
                        api_keys=["gsk_x"],
                        metrics=m,
                    )
        analysis = m.to_dict()["analise"]
        results = [a["resultado"] for a in analysis["tentativas"]]
        self.assertEqual(results, ["erro"])
        self.assertEqual(analysis["provedor"], "")
        self.assertEqual(analysis["modelo"], "")

    def test_attempt_seconds_cover_only_the_ai_call(self):
        single = [KeyTarget("groq", "Groq", "gsk_segredo1", "http://x", ("m1",))]
        ok_data = {"clips": [{"start": "00:00:00", "end": "00:00:40", "viral_score": 9}]}
        clock = iter([100.0, 102.0, 500.0, 600.0, 700.0])

        m = run_metrics.RunMetrics()
        with (
            mock.patch.object(ai_analyzer, "_resolve_targets", return_value=single),
            mock.patch.object(
                ai_analyzer, "_call_with_schema_fallback", return_value=ok_data
            ),
            mock.patch.object(
                ai_analyzer.time, "perf_counter", side_effect=lambda: next(clock)
            ),
        ):
            ai_analyzer.analyze(
                [Segment(start=0.0, end=40.0, text="Teste")],
                api_keys=["gsk_x"],
                metrics=m,
            )
        m.add_seconds(run_metrics.STAGE_ANALYSIS, 1.0)
        attempt = m.to_dict()["analise"]["tentativas"][0]
        self.assertEqual(attempt["segundos"], 2.0)

    def test_later_failing_block_gets_no_winner_and_both_attempts_are_listed(self):
        single = [KeyTarget("groq", "Groq", "gsk_segredo1", "http://x", ("m1",))]
        ok_data = {"clips": [{"start": "00:05:00", "end": "00:05:45", "viral_score": 9}]}
        calls = []

        def fake_call(target, model, _sys, _block, reasoning_effort="", info=None):
            calls.append(model)
            if len(calls) == 1:
                return ok_data
            raise APIHTTPError(400, "requisicao invalida")

        long_segs = [
            Segment(start=i * 60.0, end=i * 60.0 + 58.0, text=f"segmento {i}")
            for i in range(90)
        ]
        m = run_metrics.RunMetrics()
        with (
            mock.patch.object(ai_analyzer, "_resolve_targets", return_value=single),
            mock.patch.object(
                ai_analyzer, "_call_with_schema_fallback", side_effect=fake_call
            ),
        ):
            # em serie para a ordem das tentativas ser deterministica
            with (
                mock.patch.object(ai_analyzer, "AI_MAX_PARALLEL", 1),
                self.assertRaises(RuntimeError),
            ):
                with m.stage(run_metrics.STAGE_ANALYSIS):
                    ai_analyzer.analyze(long_segs, api_keys=["gsk_x"], metrics=m)
        analysis = m.to_dict()["analise"]
        attempts = analysis["tentativas"]
        self.assertEqual([a["resultado"] for a in attempts], ["ok", "erro"])
        self.assertEqual([a["bloco"] for a in attempts], [1, 2])
        # o vencedor vem so do bloco que deu certo; o bloco que falhou nao marca ninguem
        self.assertEqual(analysis["provedor"], "Groq")
        self.assertGreaterEqual(analysis["blocos"], 2)


class TestSectionFetcherStats(unittest.TestCase):
    def test_counts_downloaded_and_reused_sections(self):
        with tempfile.TemporaryDirectory() as tmp:
            fetcher = downloader.SectionFetcher(
                "https://example.com/v", tmp, total=2, stream_copy=False
            )
            # um trecho ja existe no disco (reaproveitado)
            fetcher.path_for(1.0, 5.0).write_bytes(b"ja existia")

            def fake_run(_self, target, *_a, **_k):
                Path(target).write_bytes(b"baixado")

            with (
                mock.patch.object(downloader.SectionFetcher, "_run_section", fake_run),
                mock.patch.object(
                    downloader, "_detect_section_encoder", return_value="libx264"
                ),
            ):
                fetcher.prefetch([(1.0, 5.0), (6.0, 9.0)])
                fetcher.get(1.0, 5.0)
                fetcher.get(6.0, 9.0)
            fetcher.close(cancel_pending=False)
            stats = fetcher.stats()
            self.assertEqual(stats["quantidade"], 1)
            self.assertEqual(stats["reaproveitados"], 1)
            self.assertGreaterEqual(stats["segundos"], 0.0)

    def test_elapsed_time_is_union_of_overlapping_intervals(self):
        fetcher = downloader.SectionFetcher("https://example.com/v", tempfile.gettempdir())
        # 3 trechos em paralelo: [0,4] [1,5] [2,6] -> 6 s de relogio, nao 12 s; + [10,12]
        fetcher._downloaded = {
            (1.0, 5.0): (0.0, 4.0),
            (2.0, 6.0): (1.0, 5.0),
            (3.0, 7.0): (2.0, 6.0),
            (20.0, 24.0): (10.0, 12.0),
        }
        stats = fetcher.stats()
        self.assertEqual(stats["quantidade"], 4)
        self.assertAlmostEqual(stats["segundos"], 8.0)
        fetcher.close()

    def test_parallel_downloads_are_not_counted_more_than_once(self):
        import time as _time

        with tempfile.TemporaryDirectory() as tmp:
            fetcher = downloader.SectionFetcher(
                "https://example.com/v",
                tmp,
                total=3,
                max_parallel=3,
                stream_copy=False,
            )

            def fake_run(_self, target, *_a, **_k):
                _time.sleep(0.3)
                Path(target).write_bytes(b"baixado")

            with (
                mock.patch.object(downloader.SectionFetcher, "_run_section", fake_run),
                mock.patch.object(
                    downloader, "_detect_section_encoder", return_value="libx264"
                ),
            ):
                windows = [(1.0, 5.0), (6.0, 9.0), (10.0, 14.0)]
                fetcher.prefetch(windows)
                for window in windows:
                    fetcher.get(*window)
            fetcher.close(cancel_pending=False)
            stats = fetcher.stats()
            self.assertEqual(stats["quantidade"], 3)
            # somando cada trecho daria ~0.9 s; o relogio real fica perto de 0.3 s
            self.assertLess(stats["segundos"], 0.75)
            self.assertGreaterEqual(stats["segundos"], 0.25)


class TestPipelineMetrics(unittest.TestCase):
    def setUp(self):
        isolate_projects_registry(self)

    def _run(
        self,
        tmp_dir: Path,
        *,
        options=None,
        review_callback=None,
        transcribe=None,
    ):
        video = tmp_dir / "podcast.mp4"
        if not video.exists():
            video.write_bytes(b"fake-mp4-data")
        out_root = tmp_dir / "output"
        fake_segments = [
            SimpleNamespace(start=0.0, end=15.0, text="Introdução forte.", words=[]),
            SimpleNamespace(start=16.0, end=42.0, text="História viral.", words=[]),
        ]
        fake_clips = [
            {
                "title": "Corte 1",
                "start": "00:00:00",
                "end": "00:00:42",
                "viral_score": 9,
                "reason": "r",
                "description": "d",
            },
        ]

        def fake_cut_all(_vp, clips, _td, out_dir, *_a, **_k):
            paths = []
            for idx, _c in enumerate(clips, 1):
                p = Path(out_dir) / f"corte_{idx:02d}.mp4"
                p.write_bytes(b"x")
                paths.append(str(p))
            return paths

        transcribe_kwargs = (
            {"side_effect": transcribe} if transcribe else {"return_value": fake_segments}
        )
        with (
            mock.patch.object(
                pipeline.audio, "extract_audio", return_value=str(tmp_dir / "a.wav")
            ),
            mock.patch.object(pipeline.transcriber, "transcribe", **transcribe_kwargs),
            mock.patch.object(pipeline.ai_analyzer, "analyze", return_value=fake_clips),
            mock.patch.object(pipeline.video_ops, "get_duration", return_value=120.0),
            mock.patch.object(pipeline.video_ops, "cut_all", side_effect=fake_cut_all),
        ):
            try:
                result = pipeline.run(
                    video_path=str(video),
                    output_dir=str(out_root),
                    options=options
                    or ProcessingOptions(min_clip_duration=20, max_clip_duration=60),
                    review_callback=review_callback,
                )
            except Exception:
                return None, out_root
        return result, out_root

    def test_completed_run_is_appended_with_stage_times_and_in_result(self):
        with tempfile.TemporaryDirectory() as tmp:
            result, out_root = self._run(Path(tmp))
            self.assertIn("metrics", result)
            history = run_metrics.load_history(run_metrics.history_path(out_root))
            self.assertEqual(len(history), 1)
            entry = history[0]
            self.assertEqual(entry["run_id"], result["metrics"]["run_id"])
            self.assertEqual(entry["status"], "concluido")
            self.assertEqual(entry["origem"], "arquivo")
            self.assertEqual(entry["titulo"], "podcast")
            self.assertEqual(entry["duracao_video_s"], 120.0)
            self.assertIsNone(entry["download"])
            self.assertFalse(entry["transcricao"]["em_cache"])
            self.assertIsInstance(entry["transcricao"]["segundos"], float)
            self.assertIsInstance(entry["analise"]["segundos"], float)
            self.assertIn("Modelo de transcrição (Whisper)", entry["configuracoes"])

            # segunda execucao: transcricao e analise vem do cache e entram no historico
            self._run(Path(tmp))
            history = run_metrics.load_history(run_metrics.history_path(out_root))
            self.assertEqual(len(history), 2)
            newest = history[0]
            self.assertTrue(newest["transcricao"]["em_cache"])
            self.assertTrue(newest["analise"]["em_cache"])

    def test_cancelled_run_is_recorded_with_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            opts = ProcessingOptions(
                min_clip_duration=20, max_clip_duration=60, review_before_render=True
            )
            result, out_root = self._run(
                Path(tmp), options=opts, review_callback=lambda _c: []
            )
            self.assertIsNone(result)
            history = run_metrics.load_history(run_metrics.history_path(out_root))
            self.assertEqual(len(history), 1)
            self.assertEqual(history[0]["status"], "cancelado")
            self.assertTrue(history[0]["finished_at"])
            self.assertIsNotNone(history[0]["transcricao"])

    def test_failed_run_is_recorded_with_error_message(self):
        with tempfile.TemporaryDirectory() as tmp:

            def boom(*_a, **_k):
                raise RuntimeError("whisper explodiu")

            result, out_root = self._run(Path(tmp), transcribe=boom)
            self.assertIsNone(result)
            history = run_metrics.load_history(run_metrics.history_path(out_root))
            self.assertEqual(history[0]["status"], "falhou")
            self.assertIn("whisper explodiu", history[0]["error"])
            self.assertIsNone(history[0]["analise"])

    def test_cancelled_error_type_is_still_raised(self):
        with tempfile.TemporaryDirectory() as tmp:
            opts = ProcessingOptions(review_before_render=True)
            video = Path(tmp) / "v.mp4"
            video.write_bytes(b"x")
            clips = [
                {
                    "title": "c",
                    "start": "00:00:00",
                    "end": "00:00:40",
                    "viral_score": 9,
                }
            ]
            segments = [SimpleNamespace(start=0.0, end=40.0, text="t", words=[])]
            with (
                mock.patch.object(pipeline.audio, "extract_audio", return_value="a.wav"),
                mock.patch.object(
                    pipeline.transcriber, "transcribe", return_value=segments
                ),
                mock.patch.object(pipeline.ai_analyzer, "analyze", return_value=clips),
                mock.patch.object(pipeline.video_ops, "get_duration", return_value=60.0),
            ):
                with self.assertRaises(PipelineCancelledError):
                    pipeline.run(
                        video_path=str(video),
                        output_dir=str(Path(tmp) / "o"),
                        options=opts,
                        review_callback=lambda _c: [],
                    )


if __name__ == "__main__":
    unittest.main()
