"""Review pack: the measurements and the pass/fail judgement (no ffmpeg or network needed)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import yt_review as rv  # noqa: E402

N = rv.GW * rv.GH


def frame(v: int) -> bytes:
    return bytes([v]) * N


class MotionTests(unittest.TestCase):
    def test_still_video_scores_zero_and_is_reported_frozen(self):
        m = rv.motion_and_light([frame(100)] * 10)
        self.assertEqual(m["motion_score"], 0.0)
        self.assertEqual(m["frozen"], [{"at": "0:00", "seconds": 4.5}])

    def test_changing_video_scores_the_median_change(self):
        m = rv.motion_and_light([frame(v) for v in (0, 10, 20, 30)])
        self.assertEqual(m["motion_score"], 10.0)
        self.assertEqual(m["frozen"], [])

    def test_near_black_share(self):
        self.assertEqual(rv.motion_and_light([frame(5), frame(200)])["near_black_share"], 0.5)


class JudgeTests(unittest.TestCase):
    GOOD = {"avg_shot_s": 4.0, "max_shot_s": 6.5, "longest_shot_at": "1:00", "motion_score": 7.0, "wpm": 130,
            "loudness_lufs": -15.0, "true_peak_db": -1.5, "near_black_share": 0.0, "frozen": []}

    def test_a_render_on_target_misses_nothing(self):
        self.assertEqual(rv.judge(dict(self.GOOD)), [])

    def test_the_first_cut_numbers_are_flagged(self):
        bad = dict(self.GOOD, avg_shot_s=13.0, max_shot_s=32.5, motion_score=1.4, wpm=111)
        fails = " | ".join(rv.judge(bad))
        for part in ("average shot 13.0", "longest shot 32.5", "motion score 1.4", "111 words"):
            self.assertIn(part, fails)


if __name__ == "__main__":
    unittest.main()
