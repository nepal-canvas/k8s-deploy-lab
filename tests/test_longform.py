"""Long-form videos: script parsing, cue types, subtitle splitting and pause-snapped timing."""
import unittest

from longform import plan, timing

SCRIPT = """# Title
## 1. Hook (0:00)
[NTC vs NCELL logos] [RS 145 अर्ब] (small: $1.36B)

पहिलो अनुच्छेद। दोस्रो वाक्य?

## 2. The start (~0:40)
[1999] [NEPAL MAP — gold outline] [6% → 115%]

अर्को अनुच्छेद।

[bar chart: NTC 53.51% vs NCELL 46.49%] [name: Satish Lal Acharya — मालिक]

तेस्रो।

## Sources
- not spoken
"""


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.paras = plan.parse(SCRIPT)

    def test_paragraphs_and_chapters(self):
        self.assertEqual([p.chapter for p in self.paras], [1, 2, 2])
        self.assertEqual(self.paras[1].title, "The start")
        self.assertNotIn("not spoken", " ".join(p.text for p in self.paras))

    def test_cue_kinds_and_small_line(self):
        kinds = [[c.kind for c in p.cues] for p in self.paras]
        self.assertEqual(kinds, [["versus", "text"], ["date", "nepal", "count_to"], ["chart", "name"]])
        self.assertEqual(self.paras[0].cues[1].small, "$1.36B")
        self.assertEqual(self.paras[2].cues[0].data["a"], ("NTC", 53.51))
        self.assertEqual(self.paras[2].cues[1].data["name"], "Satish Lal Acharya")

    def test_scene_graphic_is_not_an_overlay(self):
        self.assertEqual(self.paras[1].scene.kind, "nepal")
        self.assertEqual([c.kind for c in self.paras[1].overlays], ["date", "count_to"])

    def test_sentences(self):
        self.assertEqual(plan.sentences("पहिलो अनुच्छेद। दोस्रो वाक्य?"), ["पहिलो अनुच्छेद।", "दोस्रो वाक्य?"])


class TimingTests(unittest.TestCase):
    def test_boundaries_snap_to_pauses_and_stay_ordered(self):
        b = timing.split([10, 10, 10], 0.0, 30.0, [9.4, 21.0], 2.0)
        self.assertEqual(b, [9.4, 21.0])

    def test_no_pause_nearby_keeps_estimate(self):
        self.assertEqual(timing.split([10, 10], 0.0, 20.0, [2.0], 1.0), [10.0])


if __name__ == "__main__":
    unittest.main()
