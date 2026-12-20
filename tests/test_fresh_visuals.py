"""Fresh pictures: no picture repeated across recent Reels, named person's portrait first, Openverse filtering."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import config, scenes


def fake_download(url, path):
    Path(path).write_bytes(b"\xff" * 30_000)
    return path


class Resp:
    def __init__(self, data, code=200):
        self.status_code, self._data = code, data

    def json(self):
        return self._data


class FreshVisualsTests(unittest.TestCase):
    def setUp(self):
        config.GEMINI_API_KEY = "k"
        scenes._CHECK.update({"start": None, "calls": 0, "fails": 0})
        scenes.PATH_KEY.clear()
        self.dir = Path(tempfile.mkdtemp())
        mock.patch("pipeline.scenes.visuals.download", side_effect=fake_download).start()
        mock.patch("pipeline.scenes._frame", return_value=b"jpeg").start()
        mock.patch("pipeline.scenes._stock", return_value=[]).start()
        mock.patch("pipeline.scenes.commons", return_value=[]).start()
        mock.patch("pipeline.scenes.openverse", return_value=[]).start()
        mock.patch("pipeline.scenes.wikipedia", return_value=[]).start()
        self.addCleanup(mock.patch.stopall)

    def test_media_key_ignores_query_string(self):
        self.assertEqual(scenes.media_key("https://x/a.jpg?w=1"), scenes.media_key("https://x/a.jpg?w=2"))
        self.assertNotEqual(scenes.media_key("https://x/a.jpg"), scenes.media_key("https://x/b.jpg"))

    def test_recent_keys_reads_only_the_last_reels(self):
        posted = [{"media": ["old"]}] + [{"media": [f"k{i}"]} for i in range(3)] + [{"title": "no media"}]
        self.assertEqual(scenes.recent_keys(posted, n=4), {"k0", "k1", "k2"})

    def test_picture_from_a_recent_reel_is_skipped(self):
        mock.patch("pipeline.scenes._videos", return_value=[
            ("video", "https://v/shown-yesterday.mp4", 8, "Pixabay"), ("video", "https://v/new.mp4", 8, "Pixabay")]).start()
        mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        used = {scenes.media_key("https://v/shown-yesterday.mp4")}
        got = scenes.fetch_for_scene({"text": "t", "subject": "x", "video_query": "x"}, self.dir, 0, want=1,
                                     used=used, headline="h")
        self.assertEqual(len(got), 1)
        self.assertEqual(scenes.PATH_KEY[str(got[0][1])], scenes.media_key("https://v/new.mp4"))

    def test_portrait_first_and_not_sent_to_the_check(self):
        mock.patch("pipeline.scenes.portrait", return_value=[("image", "https://w/oli.jpg", 5, "X (CC BY-SA 4.0)")]).start()
        mock.patch("pipeline.scenes._videos", side_effect=lambda q, n: [
            ("video", f"https://v/{q}/{i}.mp4", 8, "Pixabay") for i in range(n + 2)]).start()
        ask = mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        scene = {"text": "ओलीले भने", "subject": "x", "video_query": "x", "person_wiki": "KP Sharma Oli"}
        got = scenes.fetch_for_scene(scene, self.dir, 1, want=2, used=set(), headline="ओलीको भाषण")
        self.assertEqual(got[0][3], "X (CC BY-SA 4.0)")
        n_checked = len(ask.call_args[0][1])   # frames sent to Gemini: the clips only, never the portrait
        self.assertEqual(n_checked, len([p for p in self.dir.iterdir() if p.suffix == ".mp4"]))

    def test_no_portrait_for_an_arrest_story(self):
        por = mock.patch("pipeline.scenes.portrait", return_value=[("image", "https://w/p.jpg", 5, "P")]).start()
        mock.patch("pipeline.scenes._videos", side_effect=lambda q, n: [
            ("video", f"https://v/{q}/{i}.mp4", 8, "Pixabay") for i in range(n + 2)]).start()
        mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        scene = {"text": "t", "subject": "x", "video_query": "x", "person_wiki": "Someone"}
        got = scenes.fetch_for_scene(scene, self.dir, 1, want=2, used=set(), headline="घुस लिएको आरोपमा पक्राउ")
        por.assert_not_called()
        self.assertTrue(all(g[3] == "Pixabay" for g in got))

    def test_all_rejected_falls_back_to_a_rotating_neutral_clip(self):
        mock.patch("pipeline.scenes._videos", side_effect=lambda q, n: [
            ("video", f"https://v/{q}/{i}.mp4", 8, "Pixabay") for i in range(n + 2)]).start()
        mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": [
            {"i": i, "ok": False, "relevance": 1} for i in range(6)]}).start()
        got = scenes.fetch_for_scene({"text": "t", "subject": "x", "video_query": "x"}, self.dir, 2, want=1,
                                     used=set(), headline="h")
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0][0], "video")

    def test_neutral_fallback_works_even_when_the_candidate_cap_is_full(self):
        mock.patch("pipeline.scenes.MAX_CANDIDATES", 2).start()
        mock.patch("pipeline.scenes._videos", side_effect=lambda q, n: [
            ("video", f"https://v/{q}/{i}.mp4", 8, "Pixabay") for i in range(n + 2)]).start()
        mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": [
            {"i": i, "ok": False, "relevance": 1} for i in range(6)]}).start()
        got = scenes.fetch_for_scene({"text": "t", "subject": "x", "video_query": "x"}, self.dir, 3, want=1,
                                     used=set(), headline="h")
        self.assertEqual(len(got), 1)
        neutral = {scenes.media_key(f"https://v/{q}/{i}.mp4") for q in scenes.NEUTRAL for i in range(3)}
        self.assertIn(scenes.PATH_KEY[str(got[0][1])], neutral)   # a neutral clip, not a rejected one

    def test_article_photos_may_show_public_figures_in_a_normal_story(self):
        wiki = mock.patch("pipeline.scenes.wikipedia", return_value=[("image", "https://w/nc.jpg", 5, "W")]).start()
        mock.patch("pipeline.scenes._videos", return_value=[("video", "https://v/a.mp4", 8, "Pixabay")]).start()
        ask = mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        scene = {"text": "t", "subject": "Nepali Congress", "wiki_title": "Nepali Congress", "video_query": "x"}
        scenes.fetch_for_scene(scene, self.dir, 1, want=2, used=set(), headline="कांग्रेसको बैठक")
        self.assertTrue(wiki.call_args.kwargs["people_ok"])
        prompt = ask.call_args[0][0]
        self.assertIn("EXCEPTION: Picture(s) 1 come from the Wikipedia article", prompt)   # 0 = the clip

    def test_no_public_figure_faces_in_an_arrest_story(self):
        wiki = mock.patch("pipeline.scenes.wikipedia", return_value=[("image", "https://w/x.jpg", 5, "W")]).start()
        mock.patch("pipeline.scenes._videos", return_value=[]).start()
        ask = mock.patch("pipeline.scenes.llm.ask_images", return_value={"pictures": []}).start()
        scene = {"text": "t", "subject": "Nepali Congress", "wiki_title": "Nepali Congress", "video_query": "x"}
        scenes.fetch_for_scene(scene, self.dir, 1, want=1, used=set(), headline="नेता पक्राउ")
        self.assertFalse(wiki.call_args.kwargs["people_ok"])
        self.assertNotIn("EXCEPTION", ask.call_args[0][0])

    def test_generic_wiki_titles_are_skipped(self):
        mock.patch.stopall()
        get = mock.patch("pipeline.scenes.requests.get").start()
        self.assertEqual(scenes.wikipedia("Kathmandu"), [])
        self.assertEqual(scenes.wikipedia(" nepal "), [])
        get.assert_not_called()

    def test_openverse_keeps_only_safe_commercial_photos(self):
        mock.patch.stopall()
        ok = {"license": "by-sa", "license_version": "2.0", "url": "https://live.staticflickr.com/a.jpg", "width": 2000,
              "title": "Dharahara tower", "tags": [{"name": "kathmandu"}], "creator": "Ram", "provider": "flickr"}
        results = [ok,
                   dict(ok, license="by-nc", url="https://x/nc.jpg"),            # non-commercial licence
                   dict(ok, title="Portrait of a man", url="https://x/p.jpg"),   # a person
                   dict(ok, width=640, url="https://x/small.jpg"),               # too small
                   dict(ok, title="map of Nepal", url="https://x/map.jpg")]       # a map
        mock.patch("pipeline.scenes.requests.get", return_value=Resp({"results": results})).start()
        got = scenes.openverse("Dharahara")
        self.assertEqual([g[1] for g in got], ["https://live.staticflickr.com/a.jpg"])
        self.assertIn("CC BY-SA 2.0", got[0][3])
        self.assertIn("Openverse", got[0][3])

    def test_openverse_rate_limit_fails_soft(self):
        mock.patch.stopall()
        mock.patch("pipeline.scenes.requests.get", return_value=Resp({}, 429)).start()
        self.assertEqual(scenes.openverse("x"), [])

    def test_portrait_rule(self):
        self.assertTrue(scenes.portrait_ok("प्रधानमन्त्रीको सम्बोधन", "उहाँले भन्नुभयो"))
        self.assertFalse(scenes.portrait_ok("सम्पत्ति शुद्धीकरण कसुरमा पक्राउ", ""))
        self.assertFalse(scenes.portrait_ok("x", "minister accused of fraud"))


if __name__ == "__main__":
    unittest.main()
