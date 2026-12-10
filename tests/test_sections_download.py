"""Testes do fluxo audio-first: download de audio, trechos de video e render por trecho.

Nada acessa a rede: `yt_dlp.YoutubeDL`, transcricao, IA e render sao mockados.
"""

from __future__ import annotations

import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import yt_dlp

from core import cache, downloader, pipeline, video_ops
from core.exceptions import PipelineCancelledError
from core.framing import FramingPlan
from core.options import ProcessingOptions
from tests._isolation import isolate_projects_registry
from core.transcriber import Segment, Word

URL = "https://www.youtube.com/watch?v=abcdefghijk"


class FakeYDL:
    """Dublê de `yt_dlp.YoutubeDL` que registra opts e simula os downloads."""

    def __init__(self, record: dict):
        self.record = record
        self.record.setdefault("instances", [])
        self.record.setdefault("extract_calls", 0)
        self.record.setdefault("process_calls", 0)
        self.record.setdefault("lock", threading.Lock())

    def __call__(self, opts):
        inst = SimpleNamespace(opts=opts)
        rec = self.record
        with rec["lock"]:
            rec["instances"].append(opts)

        def extract_info(url, download=True):
            with rec["lock"]:
                rec["extract_calls"] += 1
            return rec.get("info") or {"id": "abcdefghijk", "title": "Titulo", "duration": 600.0}

        def prepare_filename(info):
            return str(Path(rec["dir"]) / "Titulo.abcdefghijk.audio.m4a")

        def process_ie_result(info, download=True):
            with rec["lock"]:
                rec["process_calls"] += 1
            if rec.get("fail_first_encoder") and rec["process_calls"] == 1:
                raise RuntimeError("encoder quebrou")
            target = opts["outtmpl"].replace("%%", "%")
            Path(target).write_bytes(b"secao")
            return info

        inst.extract_info = extract_info
        inst.prepare_filename = prepare_filename
        inst.process_ie_result = process_ie_result
        # `with` usa o tipo; por isso devolvemos um objeto com protocolo de contexto
        return _Ctx(inst)


class _Ctx:
    def __init__(self, inst):
        self._inst = inst

    def __enter__(self):
        return self._inst

    def __exit__(self, *_a):
        return False


class TestDownloadAudio(unittest.TestCase):
    def test_download_audio_uses_bestaudio_and_returns_stem_and_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "Titulo.abcdefghijk.audio.m4a"
            audio.write_bytes(b"audio")
            record = {
                "dir": tmp,
                "info": {
                    "id": "abcdefghijk",
                    "title": "Titulo",
                    "duration": 123.5,
                    "requested_downloads": [{"filepath": str(audio)}],
                },
            }
            fake = FakeYDL(record)
            with mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=fake):
                # URL sem id do YouTube: nao reaproveita arquivo, baixa de fato
                got = downloader.download_audio(
                    "https://example.com/video", diretorio_saida=tmp
                )

            self.assertIsNotNone(got)
            opts = record["instances"][0]
            self.assertEqual(opts["format"], "bestaudio[ext=m4a]/bestaudio/best")
            self.assertTrue(opts["outtmpl"].endswith("/%(title)s.%(id)s.audio.%(ext)s"))
            self.assertTrue(opts["noplaylist"])
            self.assertNotIn("merge_output_format", opts)
            self.assertNotIn("postprocessors", opts)
            self.assertEqual(got["audio_path"], str(audio))
            self.assertEqual(got["stem"], "Titulo.abcdefghijk")
            self.assertEqual(got["video_id"], "abcdefghijk")
            self.assertEqual(got["duration"], 123.5)
            self.assertEqual(got["cookie_opts"], {})

    def test_download_audio_reuses_existing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            audio = Path(tmp) / "Meu Video.abcdefghijk.audio.m4a"
            audio.write_bytes(b"audio")
            (Path(tmp) / "Meu Video.abcdefghijk.audio.m4a.part").write_bytes(b"x")
            with mock.patch("core.downloader.yt_dlp.YoutubeDL") as mock_ydl:
                got = downloader.download_audio(URL, diretorio_saida=tmp)
            mock_ydl.assert_not_called()
            self.assertEqual(got["audio_path"], str(audio))
            self.assertEqual(got["stem"], "Meu Video.abcdefghijk")
            self.assertEqual(got["title"], "Meu Video")
            self.assertIsNone(got["duration"])

    def test_download_audio_cancelled_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = threading.Event()
            ev.set()
            with self.assertRaises(PipelineCancelledError):
                downloader.download_audio("https://example.com/v", tmp, cancel_event=ev)

    def test_download_video_sets_noplaylist(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp}
            fake = FakeYDL(record)
            with mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=fake):
                downloader.download_video("https://example.com/v", diretorio_saida=tmp)
            self.assertTrue(record["instances"][0]["noplaylist"])


class TestDownloadSections(unittest.TestCase):
    def _patches(self, record):
        fake = FakeYDL(record)
        return (
            mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=fake),
            mock.patch("core.downloader._detect_section_encoder", return_value="libx264"),
        )

    def test_section_options_and_result_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp}
            progress = []
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_sections(
                    URL,
                    [(10.0, 40.5), (60.0, 90.0)],
                    tmp,
                    progress_callback=lambda *a: progress.append(a),
                )
            self.assertEqual(
                set(got), {(10.0, 40.5), (60.0, 90.0)},
            )
            self.assertEqual(Path(got[(10.0, 40.5)]).name, "seg_10000_40500.mp4")
            self.assertTrue(Path(got[(60.0, 90.0)]).is_file())
            # extract_info uma unica vez; um processamento por trecho
            self.assertEqual(record["extract_calls"], 1)
            self.assertEqual(record["process_calls"], 2)

            section_opts = [o for o in record["instances"] if "download_ranges" in o]
            self.assertEqual(len(section_opts), 2)
            by_name = {Path(o["outtmpl"]).name: o for o in section_opts}
            opts = by_name["seg_10000_40500.mp4"]
            self.assertEqual(
                opts["download_ranges"],
                yt_dlp.utils.download_range_func(None, [(10.0, 40.5)]),
            )
            self.assertIs(opts["force_keyframes_at_cuts"], True)
            self.assertEqual(opts["merge_output_format"], "mp4")
            self.assertTrue(opts["noplaylist"])
            ffmpeg_o = opts["external_downloader_args"]["ffmpeg_o"]
            self.assertIn("libx264", ffmpeg_o)
            self.assertEqual(ffmpeg_o[ffmpeg_o.index("-crf") + 1], "16")
            self.assertEqual(ffmpeg_o[ffmpeg_o.index("-c:a") + 1], "aac")
            self.assertIn("bestvideo", opts["format"])

            self.assertEqual(progress[-1][0], "baixando_trechos")
            self.assertEqual(progress[-1][1], 100)
            self.assertIn("2/2", progress[-1][2])

    def test_percent_sign_in_path_is_escaped_for_outtmpl(self):
        with tempfile.TemporaryDirectory() as tmp:
            target_dir = Path(tmp) / "100%"
            target_dir.mkdir()
            record = {"dir": str(target_dir)}
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_section(URL, 1.0, 5.0, str(target_dir))
            opts = [o for o in record["instances"] if "download_ranges" in o][0]
            self.assertIn("100%%", opts["outtmpl"])
            self.assertTrue(Path(got).is_file())

    def test_reuses_existing_section_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            existing = Path(tmp) / "seg_10000_40000.mp4"
            existing.write_bytes(b"ja-baixado")
            record = {"dir": tmp}
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_sections(URL, [(10.0, 40.0)], tmp)
            self.assertEqual(got[(10.0, 40.0)], str(existing))
            self.assertEqual(record["extract_calls"], 0)
            self.assertEqual(record["process_calls"], 0)
            self.assertEqual(record["instances"], [])

    def test_empty_existing_file_is_redownloaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "seg_1000_5000.mp4").write_bytes(b"")
            record = {"dir": tmp}
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_sections(URL, [(1.0, 5.0)], tmp)
            self.assertEqual(record["process_calls"], 1)
            self.assertGreater(Path(got[(1.0, 5.0)]).stat().st_size, 0)

    def test_cancelled_before_start_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            ev = threading.Event()
            ev.set()
            record = {"dir": tmp}
            p1, p2 = self._patches(record)
            with p1, p2:
                with self.assertRaises(PipelineCancelledError):
                    downloader.download_sections(
                        URL, [(1.0, 5.0)], tmp, cancel_event=ev
                    )
            self.assertEqual(record["process_calls"], 0)

    def test_hw_encoder_failure_retries_with_libx264(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp, "fail_first_encoder": True}
            fake = FakeYDL(record)
            with (
                mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=fake),
                mock.patch("core.downloader._detect_section_encoder", return_value="h264_nvenc"),
            ):
                got = downloader.download_sections(URL, [(2.0, 8.0)], tmp)
            self.assertTrue(Path(got[(2.0, 8.0)]).is_file())
            section_opts = [o for o in record["instances"] if "download_ranges" in o]
            self.assertEqual(len(section_opts), 2)
            self.assertIn("h264_nvenc", section_opts[0]["external_downloader_args"]["ffmpeg_o"])
            self.assertIn("libx264", section_opts[1]["external_downloader_args"]["ffmpeg_o"])

    AVC1_INFO = {
        "id": "abcdefghijk",
        "title": "Titulo",
        "duration": 600.0,
        "requested_formats": [
            {"vcodec": "avc1.64002A", "acodec": "none", "protocol": "https"},
            {"vcodec": "none", "acodec": "mp4a.40.2", "protocol": "https"},
        ],
    }

    def test_h264_section_is_stream_copied(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp, "info": self.AVC1_INFO}
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_sections(URL, [(2.0, 8.0)], tmp)
            self.assertTrue(Path(got[(2.0, 8.0)]).is_file())
            section_opts = [o for o in record["instances"] if "download_ranges" in o]
            self.assertEqual(len(section_opts), 1)
            self.assertIs(section_opts[0]["force_keyframes_at_cuts"], False)
            self.assertNotIn("external_downloader_args", section_opts[0])

    def test_stream_copy_failure_falls_back_to_encoder(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp, "info": self.AVC1_INFO, "fail_first_encoder": True}
            p1, p2 = self._patches(record)
            with p1, p2:
                got = downloader.download_sections(URL, [(2.0, 8.0)], tmp)
            self.assertTrue(Path(got[(2.0, 8.0)]).is_file())
            section_opts = [o for o in record["instances"] if "download_ranges" in o]
            self.assertEqual(len(section_opts), 2)
            self.assertIs(section_opts[0]["force_keyframes_at_cuts"], False)
            self.assertIs(section_opts[1]["force_keyframes_at_cuts"], True)
            self.assertIn("libx264", section_opts[1]["external_downloader_args"]["ffmpeg_o"])

    def test_stream_copy_can_be_disabled(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp, "info": self.AVC1_INFO}
            p1, p2 = self._patches(record)
            with p1, p2:
                fetcher = downloader.SectionFetcher(URL, tmp, stream_copy=False)
                with fetcher:
                    fetcher.get(2.0, 8.0)
            section_opts = [o for o in record["instances"] if "download_ranges" in o]
            self.assertIs(section_opts[0]["force_keyframes_at_cuts"], True)

    def test_can_stream_copy_only_h264_aac_over_http(self):
        ok = self.AVC1_INFO
        self.assertTrue(downloader._can_stream_copy(ok))
        vp9 = {"requested_formats": [
            {"vcodec": "vp09.00.40.08", "acodec": "none", "protocol": "https"},
            {"vcodec": "none", "acodec": "mp4a.40.2", "protocol": "https"},
        ]}
        self.assertFalse(downloader._can_stream_copy(vp9))
        opus = {"requested_formats": [
            {"vcodec": "avc1.64002A", "acodec": "none", "protocol": "https"},
            {"vcodec": "none", "acodec": "opus", "protocol": "https"},
        ]}
        self.assertFalse(downloader._can_stream_copy(opus))
        hls = {"vcodec": "avc1.64002A", "acodec": "mp4a.40.2", "protocol": "m3u8_native"}
        self.assertFalse(downloader._can_stream_copy(hls))
        self.assertFalse(downloader._can_stream_copy({"id": "x"}))

    def test_missing_output_raises_runtime_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp}
            fake = FakeYDL(record)

            def no_file_call(opts):
                ctx = fake(opts)
                ctx._inst.process_ie_result = lambda info, download=True: info
                return ctx

            with (
                mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=no_file_call),
                mock.patch("core.downloader._detect_section_encoder", return_value="libx264"),
            ):
                with self.assertRaises(RuntimeError) as ctx:
                    downloader.download_sections(URL, [(2.0, 8.0)], tmp)
            self.assertIn("Falha ao baixar trecho", str(ctx.exception))

    def test_concurrent_requests_download_each_section_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = {"dir": tmp}
            fake = FakeYDL(record)
            with (
                mock.patch("core.downloader.yt_dlp.YoutubeDL", side_effect=fake),
                mock.patch("core.downloader._detect_section_encoder", return_value="libx264"),
            ):
                fetcher = downloader.SectionFetcher(URL, tmp, total=2)
                results: list[str] = []
                lock = threading.Lock()

                def worker(window):
                    path = fetcher.get(*window)
                    with lock:
                        results.append(path)

                threads = [
                    threading.Thread(target=worker, args=(w,))
                    for w in [(1.0, 5.0)] * 4 + [(6.0, 9.0)] * 4
                ]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(timeout=20)
                fetcher.close(cancel_pending=False)
            self.assertEqual(len(results), 8)
            self.assertEqual(record["process_calls"], 2)
            self.assertEqual(record["extract_calls"], 1)


class TestCacheSourceHash(unittest.TestCase):
    def test_precomputed_hash_is_used_without_touching_file(self):
        key = cache.make_key(
            "nao_existe.m4a", "turbo", "pt", "auto", source_hash="abc123"
        )
        self.assertEqual(key["video_hash"], "abc123")
        ckey = cache.make_clip_key(
            None, 1.0, 2.0, "turbo", "pt", "auto", source_hash="abc123"
        )
        self.assertEqual(ckey["video_hash"], "abc123")
        self.assertEqual(ckey["window"], [1.0, 2.0])
        self.assertEqual(
            cache.window_hash(None, 1.0, 2.0, source_hash="abc123"),
            cache.window_hash("tambem_nao_existe", 1.0, 2.0, source_hash="abc123"),
        )

    def test_precomputed_hash_matches_real_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "a.m4a"
            f.write_bytes(b"conteudo" * 100)
            h = cache.video_hash(str(f))
            self.assertEqual(
                cache.window_hash(str(f), 3.0, 9.0),
                cache.window_hash(str(f), 3.0, 9.0, source_hash=h),
            )
            self.assertEqual(
                cache.make_key(str(f), "m", "pt", "auto"),
                cache.make_key(str(f), "m", "pt", "auto", source_hash=h),
            )


class TestOptionsClamp(unittest.TestCase):
    def test_max_workers_is_at_least_one(self):
        self.assertEqual(ProcessingOptions(max_workers=0).normalize().max_workers, 1)
        self.assertEqual(ProcessingOptions(max_workers=-3).normalize().max_workers, 1)
        self.assertEqual(ProcessingOptions(max_workers=4).normalize().max_workers, 4)


class TestPipelineFromUrl(unittest.TestCase):
    def setUp(self):
        isolate_projects_registry(self)

    def test_url_run_downloads_only_audio_then_sections_via_resolver(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            audio_file = tmp_dir / "Titulo.abcdefghijk.audio.m4a"
            audio_file.write_bytes(b"fake-audio")
            out_root = tmp_dir / "output"
            url_info = {
                "audio_path": str(audio_file),
                "video_id": "abcdefghijk",
                "title": "Titulo",
                "duration": 300.0,
                "stem": "Titulo.abcdefghijk",
                "cookie_opts": {"cookiefile": "c.txt"},
            }
            fake_segments = [
                SimpleNamespace(start=0.0, end=50.0, text="Parte um.", words=[]),
                SimpleNamespace(start=50.0, end=100.0, text="Parte dois.", words=[]),
            ]
            fake_clips = [
                {"title": "C1", "start": "00:01:00", "end": "00:01:40", "viral_score": 9},
                {"title": "C2", "start": "00:02:00", "end": "00:02:40", "viral_score": 9},
            ]
            captured = {}

            def fake_cut_all(video_path, clips, total_duration, out_dir, *_a, **kwargs):
                captured["video_path"] = video_path
                captured["kwargs"] = kwargs
                captured["total_duration"] = total_duration
                captured["out_dir"] = Path(out_dir)
                paths = []
                Path(out_dir).mkdir(parents=True, exist_ok=True)
                for idx, _c in enumerate(clips, 1):
                    p = Path(out_dir) / f"corte_{idx}.mp4"
                    p.write_bytes(b"x")
                    paths.append(str(p))
                return paths

            fetcher_cls = mock.MagicMock()
            fetcher = fetcher_cls.return_value
            fetcher.get.side_effect = lambda s, e: f"/secoes/seg_{int(s * 1000)}.mp4"
            events = []

            with (
                mock.patch.object(pipeline.downloader, "download_audio", return_value=url_info) as m_audio,
                mock.patch.object(pipeline.downloader, "download_video") as m_video,
                mock.patch.object(pipeline.downloader, "SectionFetcher", fetcher_cls),
                mock.patch.object(pipeline.audio, "extract_audio", return_value=str(tmp_dir / "a.wav")),
                mock.patch.object(pipeline.transcriber, "transcribe", return_value=fake_segments),
                mock.patch.object(pipeline.ai_analyzer, "analyze", return_value=fake_clips),
                mock.patch.object(pipeline.video_ops, "get_duration") as m_dur,
                mock.patch.object(pipeline.video_ops, "cut_all", side_effect=fake_cut_all),
            ):
                result = pipeline.run(
                    yt_link=URL,
                    output_dir=str(out_root),
                    options=ProcessingOptions(
                        min_clip_duration=20, max_clip_duration=60, padding_s=0.5
                    ),
                    progress_callback=lambda *a: events.append(a),
                )

            m_audio.assert_called_once()
            m_video.assert_not_called()
            m_dur.assert_not_called()  # duracao veio do info do yt-dlp
            self.assertIsNone(captured["video_path"])
            self.assertEqual(captured["total_duration"], 300.0)
            self.assertEqual(captured["out_dir"], out_root / "Titulo.abcdefghijk")
            kwargs = captured["kwargs"]
            self.assertEqual(kwargs["audio_path"], str(audio_file))
            self.assertEqual(kwargs["source_hash"], cache.video_hash(str(audio_file)))
            resolver = kwargs["source_resolver"]
            self.assertTrue(callable(resolver))
            self.assertEqual(resolver(1, 59.5, 100.5), ("/secoes/seg_59500.mp4", 59.5))

            # trechos agendados com as janelas finais (padding aplicado)
            windows = fetcher.prefetch.call_args.args[0]
            self.assertEqual(windows, [(59.5, 100.5), (119.5, 160.5)])
            self.assertEqual(
                fetcher_cls.call_args.args[1],
                str(out_root / "Titulo.abcdefghijk" / ".sources"),
            )
            self.assertEqual(
                fetcher_cls.call_args.kwargs["cookie_opts"], {"cookiefile": "c.txt"}
            )
            fetcher.close.assert_called()

            self.assertEqual(len(result["clip_paths"]), 2)
            self.assertEqual(events[0][0], "baixando_audio")
            percents = [e[1] for e in events]
            self.assertEqual(percents[-1], 100)
            # o registro do projeto aponta para o audio (o video nao existe localmente)
            self.assertEqual(result["project"]["video_path"], str(audio_file))
            self.assertEqual(result["project"]["yt_link"], URL)

    def test_audio_download_failure_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(pipeline.downloader, "download_audio", return_value=None):
                with self.assertRaises(RuntimeError):
                    pipeline.run(
                        yt_link=URL,
                        output_dir=str(Path(tmp) / "o"),
                        options=ProcessingOptions(),
                    )

    def test_monotonic_emitter_never_decreases(self):
        got = []
        emit = pipeline._monotonic_emitter(lambda *a: got.append(a), 70)
        emit("baixando_trechos", 0, "a")
        emit("clipes", 80, "b")
        emit("baixando_trechos", 20, "c")
        emit("clipes", 75, "d")
        self.assertEqual([g[1] for g in got], [70, 80, 80, 80])


class TestVideoOpsSections(unittest.TestCase):
    def _segments(self):
        return [
            Segment(
                id="S1",
                start=58.0,
                end=92.0,
                text="fala",
                words=[
                    Word(start=60.0, end=61.0, text="ola"),
                    Word(start=61.5, end=62.5, text="mundo"),
                ],
            )
        ]

    def test_resolver_offset_applied_to_render_and_framing_but_not_words_or_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "proj"
            section = Path(tmp) / "seg.mp4"
            section.write_bytes(b"secao")
            clips = [{"start": "00:01:00", "end": "00:01:30", "title": "Corte"}]
            opts = ProcessingOptions(
                layout_id="follow",
                captions_enabled=True,
                caption_transcribe_mode="full",
                padding_s=0.5,
                max_workers=1,
            )
            resolver_calls = []

            def resolver(idx, start, end):
                resolver_calls.append((idx, start, end))
                return str(section), start

            captured = {}

            def fake_analyze(video_path, start, end, **kw):
                captured["analyze"] = (video_path, start, end, kw)
                return FramingPlan(src_width=1920, src_height=1080)

            def fake_render(video_path, start, end, out_path, **kw):
                captured["render"] = (video_path, start, end, out_path, kw)
                return out_path

            def fake_write_ass(words, *_a, **_k):
                captured["words"] = list(words)
                return str(Path(tmp) / "x.ass")

            with (
                mock.patch("core.framing.analyze_clip", side_effect=fake_analyze),
                mock.patch("core.render.render_clip", side_effect=fake_render),
                mock.patch("core.video_ops._write_clip_captions", side_effect=fake_write_ass),
                mock.patch("core.cache.video_hash", side_effect=AssertionError("nao deve reler")),
            ):
                paths = video_ops.cut_all(
                    None,
                    clips,
                    300.0,
                    str(out_dir),
                    options=opts,
                    segments=self._segments(),
                    source_resolver=resolver,
                    audio_path=str(Path(tmp) / "full.m4a"),
                    source_hash="hash-da-fonte",
                )

            self.assertEqual(len(paths), 1)
            # janela absoluta com padding; resolver recebe tempos absolutos
            self.assertEqual(resolver_calls, [(1, 59.5, 90.5)])
            self.assertAlmostEqual(clips[0]["cut_duration_s"], 31.0)  # metadados absolutos

            r_path, r_start, r_end, _out, _kw = captured["render"]
            self.assertEqual(r_path, str(section))
            self.assertAlmostEqual(r_start, 0.0)
            self.assertAlmostEqual(r_end, 31.0)

            a_path, a_start, a_end, a_kw = captured["analyze"]
            self.assertEqual(a_path, str(section))
            self.assertAlmostEqual(a_start, 0.0)
            self.assertAlmostEqual(a_end, 31.0)
            # cache do enquadramento usa tempos absolutos e o hash pre-calculado
            self.assertEqual(a_kw["cache_key"]["video"], "hash-da-fonte")
            self.assertEqual(a_kw["cache_key"]["window"], [59.5, 90.5])

            # palavras relativas ao inicio da janela absoluta (60.0 - 59.5)
            self.assertAlmostEqual(captured["words"][0].start, 0.5)
            self.assertAlmostEqual(captured["words"][1].start, 2.0)

    def test_clip_mode_transcription_uses_full_audio_with_absolute_times(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "proj"
            section = Path(tmp) / "seg.mp4"
            section.write_bytes(b"secao")
            full_audio = Path(tmp) / "full.m4a"
            full_audio.write_bytes(b"audio")
            clips = [{"start": "00:01:00", "end": "00:01:30", "title": "Corte"}]
            opts = ProcessingOptions(
                layout_id="center",
                captions_enabled=True,
                caption_transcribe_mode="clip",
                padding_s=0.5,
                max_workers=1,
            )
            seen = {}

            def fake_extract(path, start, end, tmp_dir, cancel_event=None):
                seen["extract"] = (path, start, end)
                wav = Path(tmp_dir) / "w.wav"
                wav.write_bytes(b"w")
                return str(wav)

            segs = [
                Segment(
                    id="S1", start=0.0, end=2.0, text="oi",
                    words=[Word(start=0.1, end=0.4, text="oi")],
                )
            ]
            with (
                mock.patch("core.audio.extract_audio_segment", side_effect=fake_extract),
                mock.patch("core.transcriber.transcribe", return_value=segs),
                mock.patch("core.render.render_clip", side_effect=lambda v, s, e, o, **k: seen.setdefault("render", (v, s, e)) and o),
                mock.patch("core.video_ops._write_clip_captions", return_value=str(Path(tmp) / "x.ass")),
            ):
                video_ops.cut_all(
                    None,
                    clips,
                    300.0,
                    str(out_dir),
                    options=opts,
                    segments=[],
                    source_resolver=lambda i, s, e: (str(section), s),
                    audio_path=str(full_audio),
                    source_hash="h",
                )
            self.assertEqual(seen["extract"], (str(full_audio), 59.5, 90.5))
            self.assertEqual(seen["render"][0], str(section))
            self.assertAlmostEqual(seen["render"][1], 0.0)
            # cache da retranscricao fica sob a janela absoluta
            cached = list((out_dir / ".cache").glob("clip_*.json"))
            self.assertEqual(len(cached), 1)

    def test_default_resolver_keeps_local_file_behaviour(self):
        with tempfile.TemporaryDirectory() as tmp:
            video = Path(tmp) / "vid.mp4"
            video.write_bytes(b"0000")
            clips = [{"start": "00:00:10", "end": "00:00:40", "title": "X"}]
            opts = ProcessingOptions(layout_id="center", padding_s=1.0, max_workers=1)
            calls = {}

            def fake_render(path, start, end, out, **kw):
                calls["args"] = (path, start, end)
                return out

            with mock.patch("core.render.render_clip", side_effect=fake_render):
                video_ops.cut_all(
                    str(video), clips, 100.0, str(Path(tmp) / "o"),
                    vertical=True, options=opts,
                )
            self.assertEqual(calls["args"], (str(video), 9.0, 41.0))

    def test_requires_video_or_resolver(self):
        with self.assertRaises(ValueError):
            video_ops.cut_all(None, [], 10.0, "x")
        with self.assertRaises(ValueError):
            video_ops.cut_all(None, [], None, None, source_resolver=lambda *a: ("", 0.0))

    def test_cut_clip_copy_mode_with_section_offset(self):
        with tempfile.TemporaryDirectory() as tmp:
            section = Path(tmp) / "seg.mp4"
            section.write_bytes(b"secao-completa")
            out = Path(tmp) / "out.mp4"
            # janela == arquivo (t=0 local): so copia
            with mock.patch("core.video_ops.run_interruptible_cmd") as m_run:
                got = video_ops.cut_clip(
                    str(section), "00:01:00", "00:01:30", 300.0, str(out), 0.5, offset=59.5
                )
            m_run.assert_not_called()
            self.assertEqual(got, str(out))
            self.assertEqual(out.read_bytes(), b"secao-completa")

            # janela comeca depois do inicio do arquivo: ffmpeg copy com tempos locais
            with (
                mock.patch("core.video_ops._require_ffmpeg", return_value="ffmpeg"),
                mock.patch(
                    "core.video_ops.run_interruptible_cmd",
                    return_value=SimpleNamespace(returncode=0, stderr=""),
                ) as m_run,
            ):
                video_ops.cut_clip(
                    str(section), "00:01:00", "00:01:30", 300.0, str(out), 0.5, offset=50.0
                )
            cmd = m_run.call_args.args[0]
            self.assertAlmostEqual(float(cmd[cmd.index("-ss") + 1]), 9.5)
            self.assertAlmostEqual(float(cmd[cmd.index("-to") + 1]), 40.5)

    def test_job_error_shuts_executor_down_and_propagates(self):
        with tempfile.TemporaryDirectory() as tmp:
            clips = [
                {"start": "00:00:10", "end": "00:00:40", "title": f"C{i}"} for i in range(4)
            ]
            opts = ProcessingOptions(layout_id="center", max_workers=1)
            calls = []

            def boom(*args, **kwargs):
                calls.append(1)
                raise RuntimeError("falha no render")

            with mock.patch("core.video_ops._process_vertical", side_effect=boom):
                with self.assertRaises(RuntimeError):
                    video_ops.cut_all(
                        None, clips, 100.0, str(Path(tmp) / "o"),
                        vertical=True, options=opts,
                        source_resolver=lambda i, s, e: ("x.mp4", s),
                        source_hash="h",
                    )
            self.assertLess(len(calls), 4)


if __name__ == "__main__":
    unittest.main()
