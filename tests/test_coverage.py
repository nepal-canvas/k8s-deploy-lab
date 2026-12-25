"""Story coverage = number of different outlets running the same story (Nepali headlines tokenised correctly)."""
import unittest

from pipeline import sources


def _s(source, title):
    return {"source": source, "title": title}


class CoverageTests(unittest.TestCase):
    def test_same_story_in_three_outlets(self):
        items = [_s("Onlinekhabar", "सिरियामा ज्यान गुमाएका शान्ति सैनिकको शव काठमाडौं ल्याइयो"),
                 _s("Setopati", "सिरियामा मारिएका चार शान्तिसैनिकको शव स्वदेश ल्याइयो"),
                 _s("Ratopati", "सिरियामा ज्यान गुमाएका शान्ति सैनिकको शव ल्याइयो, विमानस्थलमा श्रद्धाञ्जली"),
                 _s("Kantipur", "मधेशको मुख्यमन्त्रीमा सरोजकुमार यादव नियुक्त")]
        sources.coverage(items)
        self.assertEqual([s["coverage"] for s in items], [3, 3, 3, 1])

    def test_unrelated_nepali_headlines_do_not_match(self):
        # the old letter-fragment count gave these coverage 2 each
        items = [_s("A", "सिरियामा ज्यान गुमाएका शान्ति सैनिकको शव काठमाडौं ल्याइयो"),
                 _s("B", "मधेशको मुख्यमन्त्रीमा सरोजकुमार यादव नियुक्त"),
                 _s("C", "स्वास्थ्य बीमा बोर्डको कार्यकारी निर्देशकमा बुद्धकाजी श्रेष्ठ नियुक्त")]
        sources.coverage(items)
        self.assertEqual([s["coverage"] for s in items], [1, 1, 1])

    def test_one_outlet_twice_counts_once(self):
        items = [_s("Onlinekhabar", "कांग्रेस सभापतिमा गगन थापा निर्वाचित"),
                 _s("Onlinekhabar", "गगन थापा कांग्रेस सभापतिमा निर्वाचित, देउवा पराजित"),
                 _s("Setopati", "कांग्रेस सभापति गगन थापा निर्वाचित")]
        sources.coverage(items)
        self.assertEqual([s["coverage"] for s in items], [2, 2, 2])

    def test_empty_title(self):
        items = [_s("A", ""), _s("B", "x")]
        sources.coverage(items)
        self.assertEqual([s["coverage"] for s in items], [1, 1])


if __name__ == "__main__":
    unittest.main()
