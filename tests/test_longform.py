"""Long-form videos: script parsing (shots, pictures, on-screen words), narration text and timing."""
import unittest

from longform import plan, timing

SCRIPT = """# Title
Format: `{anim: name}` notes like this line are not spoken.

## 1. The question (0:00)

[RS 145 अर्ब] (small: $1.36B)
पहिलो वाक्य। {anim: price_drop stage=1}

[name: Satish Lal Acharya — मालिक]
दोस्रो वाक्य? {footage: everest | anim: tower}

## 2. The start (~0:40)

[6% → 115%]
तेस्रो। {anim: ownership a=NTC:53.51 b=NCELL:46.49 color=blue}

## Sources
- not spoken {anim: question}
"""


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.shots = plan.parse(SCRIPT)

    def test_shots_and_chapters(self):
        self.assertEqual([s.chapter for s in self.shots], [1, 1, 2])
        self.assertEqual(self.shots[2].title, "The start")
        self.assertEqual(self.shots[0].text, "पहिलो वाक्य।")

    def test_pictures(self):
        v0, v1, v2 = (s.visual for s in self.shots)
        self.assertEqual((v0.anim, v0.params, v0.footage), ("price_drop", {"stage": "1"}, ""))
        self.assertEqual((v1.anim, v1.footage), ("tower", "everest"))
        self.assertEqual(v2.params["a"], "NTC:53.51")

    def test_on_screen_words(self):
        self.assertEqual((self.shots[0].cues[0].text, self.shots[0].cues[0].small), ("RS 145 अर्ब", "$1.36B"))
        self.assertEqual(self.shots[1].cues[0].kind, "name")
        self.assertEqual(self.shots[1].cues[0].data["name"], "Satish Lal Acharya")
        self.assertEqual(self.shots[2].cues[0].kind, "count_to")

    def test_spoken_text_has_no_notes(self):
        text = plan.spoken(self.shots)
        self.assertEqual(text, "पहिलो वाक्य। दोस्रो वाक्य?\n\nतेस्रो।")

    def test_sentences(self):
        self.assertEqual(plan.sentences("पहिलो अनुच्छेद। दोस्रो वाक्य?"), ["पहिलो अनुच्छेद।", "दोस्रो वाक्य?"])


class TimingTests(unittest.TestCase):
    def test_boundaries_snap_to_pauses_and_stay_ordered(self):
        self.assertEqual(timing.split([10, 10, 10], 0.0, 30.0, [9.4, 21.0], 2.0), [9.4, 21.0])

    def test_no_pause_nearby_keeps_estimate(self):
        self.assertEqual(timing.split([10, 10], 0.0, 20.0, [2.0], 1.0), [10.0])


if __name__ == "__main__":
    unittest.main()
