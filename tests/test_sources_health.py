"""Daily feed health: Nepali feeds that are empty or stale are reported; India/world/trends are ignored."""
import unittest

from pipeline import sources


class HealthTests(unittest.TestCase):
    def test_problems(self):
        rows = [("Onlinekhabar", "news", 40, 0.5, "u"), ("Setopati", "politics", 0, None, "-"),
                ("Ratopati", "breaking", 20, 30.0, "u"), ("NDTV", "india", 0, None, "-"),
                ("Google Trends Nepal", "trending", 0, None, "-")]
        bad = dict(sources.problems(rows))
        self.assertEqual(set(bad), {"Setopati", "Ratopati"})


if __name__ == "__main__":
    unittest.main()
