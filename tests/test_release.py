"""A slot whose run died before the pipeline started goes back to the schedule; nothing else is touched."""
import json
import tempfile
import unittest
from pathlib import Path

from scripts.release import release


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "posted.json"

    def write(self, rows):
        self.path.write_text(json.dumps(rows))

    def rows(self):
        return json.loads(self.path.read_text())

    def test_own_claim_is_released(self):
        self.write([{"slot_key": "2026-12-22-2000", "state": "CLAIMED", "run": "51067862957"}])
        self.assertTrue(release("2026-12-22-2000", "51067862957", self.path))
        self.assertEqual(self.rows()[0]["state"], "RELEASED")

    def test_other_runs_claim_is_untouched(self):
        self.write([{"slot_key": "2026-12-22-2000", "state": "CLAIMED", "run": "111"}])
        self.assertFalse(release("2026-12-22-2000", "222", self.path))
        self.assertEqual(self.rows()[0]["state"], "CLAIMED")

    def test_published_slot_is_never_released(self):
        self.write([{"slot_key": "2026-12-22-2000", "state": "SCHEDULED", "run": "222"}])
        self.assertFalse(release("2026-12-22-2000", "222", self.path))
        self.assertEqual(self.rows()[0]["state"], "SCHEDULED")

    def test_empty_run_id_does_nothing(self):
        self.write([{"slot_key": "k", "state": "CLAIMED", "run": ""}])
        self.assertFalse(release("k", "", self.path))
        self.assertEqual(self.rows()[0]["state"], "CLAIMED")

    def test_released_row_wins_the_state_merge(self):
        from scripts.save_state import merge_posted
        claim = {"slot_key": "k", "state": "CLAIMED", "claimed_at": "2026-12-22T13:20:27+00:00", "run": "9"}
        released = dict(claim, state="RELEASED")
        self.assertEqual(merge_posted([claim], [released])[0]["state"], "RELEASED")


if __name__ == "__main__":
    unittest.main()
