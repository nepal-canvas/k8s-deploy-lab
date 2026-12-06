"""Daily feed health: Nepali feeds that are empty or stale are reported; India/world/trends are ignored;
known exceptions (blocked or slow sites) are warnings, not failures."""
import unittest

from pipeline import sources


class HealthTests(unittest.TestCase):
    def test_problems(self):
        rows = [("Onlinekhabar", "news", 40, 0.5, "u"), ("Setopati", "politics", 0, None, "-"),
                ("Ratopati", "breaking", 20, 30.0, "u"), ("NDTV", "india", 0, None, "-"),
                ("Google Trends Nepal", "trending", 0, None, "-")]
        bad, known = sources.problems(rows, expect={})
        self.assertEqual({b[0] for b in bad}, {"Setopati", "Ratopati"})
        self.assertEqual(known, [])

    def test_known_exceptions_do_not_fail(self):
        rows = [("Ujyaalo Online", "news", 0, None, "-"), ("Himal Khabar", "news", 5, 45.5, "u")]
        bad, known = sources.problems(rows)
        self.assertEqual(bad, [])
        self.assertEqual({k[0] for k in known}, {"Ujyaalo Online", "Himal Khabar"})

    def test_slow_site_still_fails_past_its_limit(self):
        bad, _ = sources.problems([("Himal Khabar", "news", 5, 120.0, "u")])
        self.assertEqual([b[0] for b in bad], ["Himal Khabar"])


if __name__ == "__main__":
    unittest.main()
