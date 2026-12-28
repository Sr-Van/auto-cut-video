"""Transcricao em lote, migracao de preferencias e analise de IA em paralelo."""

import json
import threading
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

from core import ai_analyzer, cache, transcriber
from core.exceptions import PipelineCancelledError
from core.options import SETTINGS_VERSION, ProcessingOptions
from core.providers import APIHTTPError, KeyTarget, resolve_targets
from core.transcriber import Segment


def word(start, end, text):
    return NS(start=start, end=end, word=text)


def seg(words, **kw):
    base = {
        "start": words[0].start if words else 0.0,
        "end": words[-1].end if words else 0.0,
        "text": "".join(w.word for w in words),
        "words": words,
        "compression_ratio": 1.2,
        "avg_logprob": -0.2,
    }
    return NS(**{**base, **kw})


class TestBatchSize(unittest.TestCase):
    def test_scales_with_free_vram_and_caps_large(self):
        self.assertEqual(transcriber.pick_batch_size("turbo", 4000), 8)
        self.assertEqual(transcriber.pick_batch_size("large", 8000), 4)
        # ~970 MB livres com o large carregado (medido): nao pode estourar
        self.assertEqual(transcriber.pick_batch_size("large", 970), 1)
        self.assertEqual(transcriber.pick_batch_size("large-v3-turbo", 100), 1)
        self.assertEqual(transcriber.pick_batch_size("turbo", None), 2)

    def test_auto_becomes_float16_only_with_cuda(self):
        with mock.patch.object(
            transcriber, "_cuda_compute_types", return_value={"float16", "int8"}
        ):
            self.assertEqual(transcriber.resolve_compute_type("auto"), "float16")
            self.assertEqual(transcriber.resolve_compute_type("int8"), "int8")
            self.assertTrue(transcriber.uses_batch())
        with mock.patch.object(transcriber, "_cuda_compute_types", return_value=set()):
            self.assertEqual(transcriber.resolve_compute_type("auto"), "auto")
            self.assertFalse(transcriber.uses_batch())


class TestSlices(unittest.TestCase):
    def test_cover_everything_and_cut_on_silence(self):
        sr = transcriber.SAMPLE_RATE
        audio = np.ones(sr * 50, dtype=np.float32)
        audio[int(sr * 14) : int(sr * 15)] = 0.0
        with mock.patch.object(transcriber, "SLICE_SEARCH_S", 10.0):
            bounds = transcriber._slice_bounds(audio, slice_s=20.0)
        self.assertEqual(bounds[0][0], 0)
        self.assertEqual(bounds[-1][1], len(audio))
        for (_a, end), (start, _b) in zip(bounds, bounds[1:]):
            self.assertEqual(end, start)
        self.assertTrue(14.0 <= bounds[0][1] / sr <= 15.0)

    def test_short_and_empty_audio_are_one_slice(self):
        self.assertEqual(transcriber._slice_bounds(np.zeros(10)), [(0, 10)])
        self.assertEqual(transcriber._slice_bounds(np.zeros(0)), [(0, 0)])


class TestResegment(unittest.TestCase):
    def test_splits_on_pause_sentence_and_length_without_losing_words(self):
        words = [word(0.0, 0.4, " Oi"), word(0.4, 0.8, " gente."), word(0.9, 1.2, " Hoje")]
        words.append(word(2.0, 2.3, " tem"))  # pausa de 0,8 s
        words += [word(2.3 + 0.3 * i, 2.6 + 0.3 * i, f" p{i}") for i in range(40)]
        out = transcriber._resegment([seg(words)])
        self.assertEqual([s.text for s in out[:2]], ["Oi gente.", "Hoje"])
        self.assertTrue(
            all(s.end - s.start <= transcriber.RESEG_MAX_S + 1e-6 for s in out)
        )
        self.assertEqual(sum(len(s.words) for s in out), len(words))

    def test_keeps_text_without_words_and_drops_empty(self):
        out = transcriber._resegment([seg([], text="sem palavras"), seg([], text=" ")])
        self.assertEqual([s.text for s in out], ["sem palavras"])


class TestBatchedTranscribe(unittest.TestCase):
    def run_batched(self, batches, model=None, cancel=None, words=False, seconds=10):
        """`batches`: lista de respostas (lista de segmentos ou excecao) por chamada."""
        calls = []
        it = iter(batches)

        class FakePipe:
            def __init__(self, _model):
                pass

            def transcribe(self, _samples, **kw):
                calls.append(kw["batch_size"])
                item = next(it)
                if isinstance(item, Exception):
                    raise item
                return iter(item), None

        audio = np.zeros(transcriber.SAMPLE_RATE * seconds, dtype=np.float32)
        with (
            mock.patch.object(transcriber, "BatchedInferencePipeline", FakePipe),
            mock.patch.object(transcriber, "decode_audio", return_value=audio),
            mock.patch.object(transcriber, "get_model", return_value=model or mock.MagicMock()),
            mock.patch.object(transcriber, "uses_batch", return_value=True),
            mock.patch.object(transcriber, "_free_vram_mb", return_value=8000),
        ):
            out = transcriber.transcribe(
                "a.wav",
                batched=True,
                word_timestamps=words,
                model_name="turbo",
                cancel_event=cancel,
            )
        return out, calls

    def test_result_is_resegmented_and_words_follow_the_flag(self):
        data = [seg([word(0, 0.5, " Um."), word(0.6, 1.0, " Dois.")])]
        out, _ = self.run_batched([data])
        self.assertEqual([s.text for s in out], ["Um.", "Dois."])
        self.assertEqual([s.id for s in out], ["S0001", "S0002"])
        self.assertEqual(out[0].words, [])
        out, _ = self.run_batched([data], words=True)
        self.assertEqual(out[0].words[0].text, "Um.")

    def test_out_of_memory_halves_the_batch_and_retries(self):
        data = [seg([word(0, 0.5, " Um.")])]
        out, calls = self.run_batched(
            [RuntimeError("CUDA failed with error out of memory"), data]
        )
        self.assertEqual(calls, [8, 4])
        self.assertEqual(len(out), 1)

    def test_other_errors_are_not_swallowed(self):
        with self.assertRaises(RuntimeError):
            self.run_batched([RuntimeError("arquivo invalido")])

    def test_suspect_block_is_redone_sequentially(self):
        model = mock.MagicMock()
        model.transcribe.return_value = (
            iter([seg([word(0.2, 0.6, " certo")])]),
            None,
        )
        loop = seg([word(1.0, 2.0, " bla")], compression_ratio=5.0)
        out, _ = self.run_batched([[loop]], model=model)
        self.assertEqual([s.text for s in out], ["certo"])
        # refeito a partir de 0,8 s (1,0 - 0,2): tempos voltam para a linha do audio
        self.assertAlmostEqual(out[0].start, 1.0, places=3)

    def test_no_speech_returns_empty(self):
        out, _ = self.run_batched([[]])
        self.assertEqual(out, [])

    def test_second_slice_gets_absolute_times(self):
        a = [seg([word(0.0, 0.5, " A.")])]
        b = [seg([word(1.0, 1.5, " B.")])]
        audio_s = 700
        out, calls = self.run_batched([a, b, []], seconds=audio_s)
        self.assertEqual(len(calls), 3)
        self.assertGreater(out[1].start, 250.0)

    def test_cancel_between_blocks(self):
        cancel = threading.Event()

        def gen():
            yield seg([word(0, 0.5, " A.")])
            cancel.set()
            yield seg([word(1, 1.5, " B.")])

        with self.assertRaises(PipelineCancelledError):
            self.run_batched([gen()], cancel=cancel)


class TestCacheAndSettings(unittest.TestCase):
    def test_engine_only_changes_key_when_given(self):
        base = cache.make_key("x", "turbo", "pt", "auto", source_hash="h")
        same = cache.make_key("x", "turbo", "pt", "auto", source_hash="h", engine="")
        batch = cache.make_key("x", "turbo", "pt", "auto", source_hash="h", engine="lote1")
        self.assertEqual(base, same)
        self.assertNotIn("engine", base)
        self.assertNotEqual(base, batch)

    def test_old_saved_large_moves_to_default_once(self):
        saved = json.loads(ProcessingOptions(whisper_model="large").to_json())
        del saved["settings_version"]
        opts = ProcessingOptions.from_json(json.dumps(saved))
        self.assertEqual(opts.whisper_model, ProcessingOptions().whisper_model)
        self.assertEqual(opts.settings_version, SETTINGS_VERSION)
        # escolha feita depois da migracao e respeitada
        opts.whisper_model = "large"
        self.assertEqual(
            ProcessingOptions.from_json(opts.to_json()).whisper_model, "large"
        )

    def test_other_saved_models_are_untouched(self):
        saved = json.loads(ProcessingOptions(whisper_model="small").to_json())
        del saved["settings_version"]
        self.assertEqual(
            ProcessingOptions.from_json(json.dumps(saved)).whisper_model, "small"
        )

    def test_old_default_transcribe_mode_moves_to_auto_once(self):
        saved = json.loads(ProcessingOptions(caption_transcribe_mode="clip").to_json())
        saved["settings_version"] = 2
        saved["whisper_model"] = "large"  # escolhido depois da v2: nao mexe
        opts = ProcessingOptions.from_json(json.dumps(saved))
        self.assertEqual(opts.caption_transcribe_mode, "auto")
        self.assertEqual(opts.whisper_model, "large")
        opts.caption_transcribe_mode = "clip"
        self.assertEqual(
            ProcessingOptions.from_json(opts.to_json()).caption_transcribe_mode, "clip"
        )

    def test_invalid_saved_json_falls_back(self):
        self.assertIsInstance(ProcessingOptions.from_json("[1]"), ProcessingOptions)


def target(provider, key, models=("m",)):
    return KeyTarget(provider, provider, key, "http://x", tuple(models))


class TestAIOrderAndParallel(unittest.TestCase):
    def setUp(self):
        self.segs = [
            Segment(start=i * 60.0, end=i * 60.0 + 58.0, text=f"segmento {i}")
            for i in range(130)
        ]

    def test_chosen_model_provider_comes_first(self):
        client = mock.MagicMock()
        client.get.side_effect = RuntimeError("sem rede")
        keys = ["sk-or-abc", "AIzaUm", "AIzaDois"]
        opts = ProcessingOptions(ai_model="google:gemini-x")
        with mock.patch("core.providers.factory._cached_live_models", return_value=()):
            got = resolve_targets(
                keys, options=opts, base_url_override="", models_override=[], client=client
            )
            auto = resolve_targets(
                keys,
                options=ProcessingOptions(),
                base_url_override="",
                models_override=[],
                client=client,
            )
        self.assertEqual([t.provider for t in got], ["google", "google", "openrouter"])
        self.assertEqual([t.api_key for t in got[:2]], ["AIzaUm", "AIzaDois"])
        self.assertEqual(got[0].models[0], "gemini-x")
        # no automatico a ordem das chaves continua mandando
        self.assertEqual(auto[0].provider, "openrouter")

    def test_rotation_only_inside_first_provider(self):
        ts = [target("google", "a"), target("google", "b"), target("groq", "c")]
        self.assertEqual(
            [t.api_key for t in ai_analyzer._rotate_targets(ts, 1)], ["b", "a", "c"]
        )
        self.assertEqual(
            [t.api_key for t in ai_analyzer._rotate_targets(ts, 2)], ["a", "b", "c"]
        )

    def analyze(self, fake, targets, **kw):
        with (
            mock.patch.object(ai_analyzer, "_resolve_targets", return_value=targets),
            mock.patch.object(
                ai_analyzer, "_call_with_schema_fallback", side_effect=fake
            ),
        ):
            return ai_analyzer.analyze(self.segs, api_keys=["k"], **kw)

    def test_blocks_overlap_and_order_is_stable(self):
        lock = threading.Lock()
        running, peak = [0], [0]

        def fake(_t, _m, _s, block):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.1)
            with lock:
                running[0] -= 1
            start = block[1:9]
            h, m, _ = start.split(":")
            return {
                "clips": [
                    {"start": f"{h}:{m}:00", "end": f"{h}:{m}:45", "viral_score": 9}
                ]
            }

        percents = []
        clips = self.analyze(
            fake,
            [target("groq", "a")],
            progress_callback=lambda _s, p, _m: percents.append(p),
        )
        self.assertGreater(peak[0], 1)
        self.assertLessEqual(peak[0], ai_analyzer.AI_MAX_PARALLEL)
        starts = [c["start"] for c in clips]
        self.assertEqual(starts, sorted(starts))
        self.assertLessEqual(max(percents), 64)

    def test_ollama_stays_serial(self):
        lock = threading.Lock()
        running, peak = [0], [0]

        def fake(*_a, **_k):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
            time.sleep(0.03)
            with lock:
                running[0] -= 1
            return {"clips": []}

        self.analyze(fake, [target("ollama", "a")])
        self.assertEqual(peak[0], 1)

    def test_invalid_key_is_dropped_for_every_block(self):
        bad = []

        def fake(t, _m, _s, _b):
            if t.api_key == "ruim":
                bad.append(1)
                raise APIHTTPError(401, "invalid key")
            return {"clips": []}

        with mock.patch.object(ai_analyzer, "AI_MAX_PARALLEL", 1):
            self.analyze(fake, [target("groq", "ruim"), target("cerebras", "boa")])
        self.assertEqual(len(bad), 1)

    def test_one_failing_block_fails_the_analysis(self):
        def fake(*_a, **_k):
            raise APIHTTPError(400, "requisicao invalida")

        with self.assertRaises(RuntimeError):
            self.analyze(fake, [target("groq", "a")])

    def test_cancel_stops_parallel_blocks(self):
        cancel = threading.Event()

        def fake(*_a, **_k):
            cancel.set()
            return {"clips": []}

        with self.assertRaises(PipelineCancelledError):
            self.analyze(fake, [target("groq", "a")], cancel_event=cancel)


class TestSequentialTranscribe(unittest.TestCase):
    def test_sequential_does_not_condition_on_previous_text(self):
        model = mock.MagicMock()
        model.transcribe.return_value = (iter([]), NS(duration=10.0))
        with (
            mock.patch.object(transcriber, "get_model", return_value=model),
            mock.patch.object(transcriber, "uses_batch", return_value=False),
        ):
            transcriber.transcribe("a.wav", word_timestamps=True, model_name="turbo")
        kwargs = model.transcribe.call_args.kwargs
        self.assertIs(kwargs["condition_on_previous_text"], False)
        self.assertTrue(kwargs["vad_filter"])


if __name__ == "__main__":
    unittest.main()
