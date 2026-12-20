"""Picture checks: one Gemini request per scene, fail open, best relevance first."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import config, scenes


def fake_download(url, path):
    Path(path).write_bytes(b"\xff" * 30_000)
    return path


class SceneTests(unittest.TestCase):
    def setUp(self):
        config.GEMINI_API_KEY = "k"
        scenes._CHECK.update({"start": None, "calls": 0, "fails": 0})
        self.dir = Path(tempfile.mkdtemp())
        mock.patch("pipeline.scenes.visuals.download", side_effect=fake_download).start()
        mock.patch("pipeline.scenes._frame", return_value=b"jpeg").start()
        mock.patch("pipeline.scenes._videos", side_effect=lambda q, n: [
            ("video", f"https://v/{q}/{i}", 8, "Pixabay") for i in range(n + 2)]).start()
        mock.patch("pipeline.scenes._stock", return_value=[("image", "https://p/1", 5, "Pixabay")]).start()
        mock.patch("pipeline.scenes.commons", return_value=[]).start()
        mock.patch("pipeline.scenes.openverse", return_value=[]).start()   # no network in tests
        self.addCleanup(mock.patch.stopall)

    def test_one_request_per_scene_and_rejections_respected(self):
        ask = mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": [
            {"i": 0, "ok": False, "relevance": 9}, {"i": 1, "ok": True, "relevance": 3},
            {"i": 2, "ok": True, "relevance": 8}, {"i": 3, "ok": True, "relevance": 6}]}).start()
        scene = {"text": "t", "subject": "Kathmandu traffic", "query_en": "traffic", "video_query": "Kathmandu traffic"}
        got = scenes.fetch_for_scene(scene, self.dir, 1, want=2, used=set(), headline="h")
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(len(got), 2)
        self.assertNotIn(self.dir / "s1_0.mp4", [g[1] for g in got])          # rejected picture never used
        self.assertEqual(got[0][1], self.dir / "s1_2.mp4")                       # highest relevance first

    def test_vision_failure_keeps_pictures(self):
        mock.patch("pipeline.scenes.llm.ask_images", side_effect=RuntimeError("429")).start()
        scene = {"text": "t", "subject": "x", "query_en": "x", "video_query": "x"}
        got = scenes.fetch_for_scene(scene, self.dir, 1, want=2, used=set(), headline="h")
        self.assertEqual(len(got), 2)

    def test_call_cap_per_reel(self):
        ask = mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        scene = {"text": "t", "subject": "x", "query_en": "x", "video_query": "x"}
        for i in range(12):
            scenes.fetch_for_scene(scene, self.dir, i, want=1, used=set(), headline="h")
        self.assertEqual(ask.call_count, scenes.CHECK_MAX_CALLS)


if __name__ == "__main__":
    unittest.main()
