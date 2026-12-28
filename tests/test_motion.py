"""Animated scenes: number count-up text, the 'said in the script' guard, and which card each scene gets."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from pipeline import config, main, motion


class CountingTests(unittest.TestCase):
    def test_devanagari_number_with_unit(self):
        self.assertEqual(motion._counting("रु. १०७ करोड", 0.5), "रु. ५४ करोड")
        self.assertEqual(motion._counting("रु. १०७ करोड", 1.0), "रु. १०७ करोड")

    def test_ascii_and_decimals_and_separators(self):
        self.assertEqual(motion._counting("40%", 0.5), "20%")
        self.assertEqual(motion._counting("२.५ अर्ब", 0.5), "१.२ अर्ब")
        self.assertEqual(motion._counting("१,२५०", 0.5), "६२५")
        self.assertEqual(motion._counting("12,500", 0.5), "6,250")

    def test_no_number(self):
        self.assertEqual(motion._counting("धेरै", 0.3), "धेरै")
        self.assertIsNone(motion.number_clip("धेरै", "", Path("x.mp4")))

    def test_easing_ends(self):
        self.assertAlmostEqual(motion.ease_out(1), 1.0)
        self.assertAlmostEqual(motion.ease_back(1), 1.0)
        self.assertEqual(motion.ease_out(-1), 0.0)

    def test_keyword_limits(self):
        self.assertIsNone(motion.keyword_overlay("", Path("x.mov")))
        self.assertIsNone(motion.keyword_overlay("क" * 30, Path("x.mov")))


class SaidTests(unittest.TestCase):
    TEXT = "प्रधानमन्त्रीले भने– समस्या समाधान गर्न आएका हौँ। अध्यादेशमाथि छलफल।"

    def test_words_from_the_script_pass(self):
        self.assertTrue(main._said("समस्या समाधान गर्न आएका हौँ", self.TEXT))
        self.assertTrue(main._said('"अध्यादेश"', self.TEXT))

    def test_invented_words_fail(self):
        self.assertFalse(main._said("राजीनामा दिन्छु", self.TEXT))
        self.assertFalse(main._said("", self.TEXT))


class InfoVisualsTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        mock.patch.object(config, "ANIMATIONS", True).start()
        self.q = mock.patch("pipeline.main.motion.quote_clip", return_value=Path("q.mp4")).start()
        self.n = mock.patch("pipeline.main.motion.number_clip", return_value=Path("n.mp4")).start()
        self.m = mock.patch("pipeline.main.motion.map_clip", return_value=Path("m.mp4")).start()
        self.k = mock.patch("pipeline.main.motion.keyword_overlay", return_value=(Path("k.mov"), 600)).start()
        self.addCleanup(mock.patch.stopall)

    def test_first_scene_gets_nothing(self):
        sc = {"text": "५ जनाको मृत्यु", "number": {"value": "५", "label": "मृत्यु"}, "keyword": "मृत्यु"}
        self.assertEqual(main._info_visuals(sc, 0, {}, self.dir), [])
        self.assertNotIn("keyword_clip", sc)

    def test_one_card_per_scene_quote_first(self):
        sc = {"text": "मन्त्रीले भने– काम गर्छौँ। ५ जना घाइते।", "number": {"value": "५", "label": "घाइते"},
              "map": "Kaski", "quote": {"text": "काम गर्छौँ", "who": "मन्त्री"}, "keyword": "घाइते"}
        got = main._info_visuals(sc, 1, {}, self.dir)
        self.assertEqual(got, [("anim", Path("q.mp4"), 0, None)])
        self.n.assert_not_called(); self.m.assert_not_called()
        self.assertNotIn("keyword_clip", sc)          # no pop over a card

    def test_made_up_quote_is_dropped(self):
        sc = {"text": "५ जना घाइते भए।", "quote": {"text": "हामी जित्छौँ", "who": "नेता"},
              "number": {"value": "५", "label": "घाइते"}}
        got = main._info_visuals(sc, 1, {}, self.dir)
        self.q.assert_not_called()
        self.assertEqual(got[0][1], Path("n.mp4"))

    def test_keyword_only_without_a_card(self):
        sc = {"text": "अध्यादेशमाथि संसदमा छलफल भयो।", "keyword": "अध्यादेश"}
        self.assertEqual(main._info_visuals(sc, 2, {}, self.dir), [])
        self.assertEqual(sc["keyword_clip"], (Path("k.mov"), 600))

    def test_invented_keyword_is_dropped(self):
        sc = {"text": "अध्यादेशमाथि संसदमा छलफल भयो।", "keyword": "राजीनामा"}
        main._info_visuals(sc, 2, {}, self.dir)
        self.k.assert_not_called()

    def test_off_uses_still_cards(self):
        config.ANIMATIONS = False
        with mock.patch("pipeline.main.infocards.number_card", return_value=Path("n.png")):
            got = main._info_visuals({"text": "५ जना", "number": {"value": "५", "label": "x"}}, 1, {}, self.dir)
        self.assertEqual(got, [("card", Path("n.png"), 0, None)])
        self.n.assert_not_called()


if __name__ == "__main__":
    unittest.main()
