import unittest
from dataclasses import dataclass

from utils.normalize import compute_cut_points, normalize_clips
from utils.timefmt import hhmmss_to_seconds, seconds_to_hhmmss


@dataclass
class _DummySeg:
    start: float
    end: float
    text: str = ""


class TestNormalize(unittest.TestCase):
    def test_compute_cut_points_identifies_pauses(self):
        segments = [
            _DummySeg(0.0, 10.0),
            _DummySeg(10.5, 20.0),  # gap 0.5 < 1.5
            _DummySeg(22.0, 30.0),  # gap 2.0 >= 1.5 -> midpoint 21.0
        ]
        points = compute_cut_points(segments, total_duration=40.0, pause_gap=1.5)
        self.assertEqual(points, [0.0, 21.0, 40.0])

    def test_normalize_expands_short_clip_to_min_duration(self):
        segments = [_DummySeg(0.0, 30.0), _DummySeg(32.0, 60.0)]
        clips = [
            {
                "start": "00:00:10",
                "end": "00:00:15",
                "hook": "00:00:12",
                "viral_score": 9,
                "title": "Curto",
            }
        ]
        result = normalize_clips(
            clips,
            segments,
            total_duration=60.0,
            min_duration=30,
            max_duration=50,
            pause_gap=1.5,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["start"], "00:00:00")
        # Snap near 31.0 (midpoint between 30 and 32)
        self.assertEqual(result[0]["end"], "00:00:31")

    def test_normalize_merges_overlapping_clips_keeping_higher_score(self):
        segments = [_DummySeg(0.0, 100.0)]
        clips = [
            {
                "start": "00:00:10",
                "end": "00:00:45",
                "hook": "00:00:15",
                "viral_score": 8,
                "title": "Corte Nota 8",
            },
            {
                "start": "00:00:30",
                "end": "00:01:05",
                "hook": "00:00:35",
                "viral_score": 10,
                "title": "Corte Nota 10",
            },
        ]
        result = normalize_clips(
            clips,
            segments,
            total_duration=120.0,
            min_duration=30,
            max_duration=60,
            pause_gap=1.5,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["viral_score"], 10)
        self.assertEqual(result[0]["title"], "Corte Nota 10")
        self.assertEqual(result[0]["start"], "00:00:10")

    def test_normalize_does_not_merge_beyond_max_duration(self):
        segments = [_DummySeg(0.0, 120.0)]
        clips = [
            {
                "start": "00:00:10",
                "end": "00:00:55",
                "hook": "00:00:15",
                "viral_score": 8,
                "title": "Corte Nota 8",
            },
            {
                "start": "00:00:45",
                "end": "00:01:30",
                "hook": "00:00:50",
                "viral_score": 10,
                "title": "Corte Nota 10",
            },
        ]
        result = normalize_clips(
            clips,
            segments,
            total_duration=120.0,
            min_duration=30,
            max_duration=60,
            pause_gap=1.5,
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["viral_score"], 10)
        self.assertEqual(result[0]["title"], "Corte Nota 10")
        self.assertEqual(result[0]["start"], "00:00:45")
        self.assertEqual(result[0]["end"], "00:01:30")

    def _window(self, segments, start, end, *, hook=None, lo=30, hi=90, total=300.0):
        """Janela final de um clipe cujos tempos chegam arredondados, como os da IA."""
        clip = {
            "start": seconds_to_hhmmss(start),
            "end": seconds_to_hhmmss(end),
            "hook": seconds_to_hhmmss(start if hook is None else hook),
            "viral_score": 9,
        }
        out = normalize_clips([clip], segments, total, lo, hi, 1.5)[0]
        return hhmmss_to_seconds(out["start"]), hhmmss_to_seconds(out["end"])

    def test_end_chosen_by_ai_is_not_dragged_to_a_distant_pause(self):
        # ha pausas longas 6 s antes e 5 s depois do fim escolhido
        segments = [
            _DummySeg(10.4, 38.3),
            _DummySeg(40.3, 46.4),
            _DummySeg(46.6, 51.2),
            _DummySeg(53.4, 60.0),
        ]
        self.assertEqual(self._window(segments, 10.4, 46.4), (10.4, 46.4))

    def test_rounded_times_recover_the_exact_segment_limits(self):
        # 10,6 vira 11 (cortaria a primeira palavra); 46,4 vira 46 (cortaria a ultima)
        segments = [_DummySeg(10.6, 30.0), _DummySeg(30.2, 46.4), _DummySeg(46.7, 60.0)]
        self.assertEqual(self._window(segments, 10.6, 46.4), (10.6, 46.4))

    def test_duration_lost_to_rounding_does_not_stretch_the_clip(self):
        segments = [_DummySeg(10.4, 25.0), _DummySeg(25.1, 39.6), _DummySeg(39.8, 60.0)]
        self.assertEqual(self._window(segments, 10.4, 39.6), (10.4, 39.6))

    def test_expanding_never_ends_before_the_chosen_sentence(self):
        segments = [
            _DummySeg(100.0, 110.0),
            _DummySeg(112.0, 120.0),
            _DummySeg(120.2, 128.0),
            _DummySeg(128.1, 140.0),
        ]
        start, end = self._window(segments, 100.0, 128.0)
        self.assertGreaterEqual(end, 128.0)
        self.assertGreaterEqual(end - start, 30.0)

    def test_long_clip_with_hook_at_start_keeps_the_maximum(self):
        segments = [_DummySeg(10.0 + 5 * i, 14.8 + 5 * i) for i in range(30)]
        start, end = self._window(segments, 10.0, 109.8)
        self.assertEqual(start, 10.0)
        self.assertAlmostEqual(end, 99.8)

    def test_long_clip_with_late_hook_keeps_the_hook_and_starts_on_a_sentence(self):
        segments = [_DummySeg(10.0 + 5 * i, 14.8 + 5 * i) for i in range(30)]
        start, end = self._window(segments, 10.0, 129.8, hook=110.0)
        self.assertIn(start, [seg.start for seg in segments])
        self.assertLessEqual(start, 110.0)
        self.assertGreater(end, 110.0)
        self.assertLessEqual(end - start, 90.0)

    def test_invented_end_goes_to_the_nearest_sentence_end(self):
        segments = [_DummySeg(10.0, 44.0), _DummySeg(44.2, 52.0), _DummySeg(52.2, 70.0)]
        self.assertEqual(self._window(segments, 10.0, 46.0), (10.0, 44.0))

    def test_adjacent_clips_are_not_merged(self):
        segments = [_DummySeg(10.0, 45.0), _DummySeg(45.0, 80.0)]
        clips = [
            {"start": "00:00:10", "end": "00:00:45", "viral_score": 9},
            {"start": "00:00:45", "end": "00:01:20", "viral_score": 8},
        ]
        result = normalize_clips(clips, segments, 100.0, 30, 90, 1.5)
        self.assertEqual([c["end"] for c in result], ["00:00:45", "00:01:20"])

    def test_default_padding_is_short_phonetic_margin(self):
        from core.options import ProcessingOptions

        self.assertAlmostEqual(ProcessingOptions().padding_s, 0.3)


if __name__ == "__main__":
    unittest.main()

