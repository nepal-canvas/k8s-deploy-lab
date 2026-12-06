"""posted.json merge: one stable record per slot, no history lost, no state regressions."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import save_state as ss  # noqa: E402


def claim(key, at="2026-12-06T08:00:00+00:00", state="CLAIMED"):
    return {"id": f"claim-{key}", "title": "", "slot_key": key, "state": state, "claimed_at": at, "run": "1"}


def published(key, vid="111", state="SCHEDULED"):
    return {"id": "story1", "title": "T", "fb_video_id": vid, "slot_key": key, "state": state,
            "published_at": "2026-12-06T09:15:00+00:00"}


class MergeTests(unittest.TestCase):
    def test_legacy_duplicates_collapse_into_one_row_keeping_claim_fields(self):
        theirs = [claim("2026-12-06-1500"), claim("2026-12-06-1500", state="USED"), published("2026-12-06-1500")]
        out = ss.merge_posted(theirs, [])
        self.assertEqual(len(out), 1)
        row = out[0]
        self.assertEqual(row["state"], "SCHEDULED")
        self.assertEqual(row["fb_video_id"], "111")
        self.assertEqual(row["id"], "story1")
        self.assertEqual(row["claimed_at"], "2026-12-06T08:00:00+00:00")   # claim fields kept

    def test_late_job_cannot_turn_published_slot_back_into_a_claim(self):
        theirs = [{**claim("k"), **published("k")}]
        ours = [claim("k")]               # an older copy from a job that started before the publish
        out = ss.merge_posted(theirs, ours)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["state"], "SCHEDULED")

    def test_release_of_same_claim_cycle_wins(self):
        out = ss.merge_posted([claim("k")], [claim("k", state="RELEASED")])
        self.assertEqual(out[0]["state"], "RELEASED")

    def test_new_claim_cycle_after_release_wins(self):
        out = ss.merge_posted([claim("k", state="RELEASED")], [claim("k", at="2026-12-06T08:30:00+00:00")])
        self.assertEqual(out[0]["state"], "CLAIMED")
        self.assertEqual(out[0]["claimed_at"], "2026-12-06T08:30:00+00:00")

    def test_deleted_is_sticky(self):
        theirs = [{**published("k"), "state": "DELETED"}]
        ours = [published("k")]
        self.assertEqual(ss.merge_posted(theirs, ours)[0]["state"], "DELETED")

    def test_rows_without_slot_merge_by_video_id(self):
        a = {"id": "s", "fb_video_id": "9", "state": "DRAFT", "slot_key": None, "published_at": "2026-12-01"}
        b = {**a, "note": "x"}
        out = ss.merge_posted([a], [b])
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]["note"], "x")

    def test_history_is_not_cut_at_500(self):
        rows = [published(f"k{i}", vid=str(i)) for i in range(900)]
        self.assertEqual(len(ss.merge_posted(rows, [])), 900)

    def test_real_posted_json_shrinks_without_losing_published_reels(self):
        import json
        posted = json.loads((Path(__file__).resolve().parent.parent / "posted.json").read_text())
        before = {p["fb_video_id"] for p in posted if p.get("fb_video_id")}
        out = ss.merge_posted(posted, [])
        after = {p["fb_video_id"] for p in out if p.get("fb_video_id")}
        self.assertEqual(before, after)
        self.assertLessEqual(len(out), len(posted))   # shrinks once (legacy duplicates), then stays
        keys = [p["slot_key"] for p in out if p.get("slot_key")]
        self.assertEqual(len(keys), len(set(keys)))    # one row per slot

    def test_branch_runs_never_push(self):
        import os
        old = os.environ.get("GITHUB_REF_NAME")
        os.environ["GITHUB_REF_NAME"] = "phase1-reliability"
        try:
            self.assertFalse(ss.on_main())
        finally:
            if old is None:
                os.environ.pop("GITHUB_REF_NAME")
            else:
                os.environ["GITHUB_REF_NAME"] = old


if __name__ == "__main__":
    unittest.main()
