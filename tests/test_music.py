"""Background music: mood-matched track, quietly under the voice, silence if it cannot be downloaded."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import render


class MusicTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        mock.patch("pipeline.render.config.ASSETS", self.dir).start()   # no assets/music here
        mock.patch("pipeline.render._run").start()                       # no ffmpeg for the silent bed
        self.addCleanup(mock.patch.stopall)

    def test_mood(self):
        self.assertEqual(render.mood_for("breaking"), "urgent")
        self.assertEqual(render.mood_for("Politics"), "urgent")
        self.assertEqual(render.mood_for("publicinfo"), "calm")
        self.assertEqual(render.mood_for(""), "calm")

    def test_urgent_story_gets_an_urgent_track(self):
        got = []

        def dl(url, path):
            got.append(url); Path(path).write_bytes(b"\0" * 200_000); return path
        mock.patch("pipeline.render.visuals.download", side_effect=dl).start()
        path, is_music = render._bed(self.dir, 15.0, "urgent")
        self.assertTrue(is_music)
        self.assertIn(got[0], render.MUSIC["urgent"])

    def test_download_failure_falls_back_to_silence(self):
        mock.patch("pipeline.render.visuals.download", side_effect=RuntimeError("offline")).start()
        path, is_music = render._bed(self.dir, 15.0, "calm")
        self.assertFalse(is_music)
        self.assertEqual(path.name, "bed.wav")

    def test_tiny_download_is_not_used(self):
        def dl(url, path):
            Path(path).write_bytes(b"\0" * 500); return path
        mock.patch("pipeline.render.visuals.download", side_effect=dl).start()
        self.assertFalse(render._bed(self.dir, 15.0, "calm")[1])

    def test_loudness_default_when_unreadable(self):
        self.assertEqual(render._lufs(self.dir / "missing.mp3"), -16.0)

    def test_all_tracks_are_pixabay_cdn_mp3(self):
        for mood, urls in render.MUSIC.items():
            self.assertGreaterEqual(len(urls), 3, mood)
            for u in urls:
                self.assertTrue(u.startswith("https://cdn.pixabay.com/download/audio/") and u.endswith(".mp3"), u)


if __name__ == "__main__":
    unittest.main()
