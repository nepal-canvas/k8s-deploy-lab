"""One stable record per slot in main.py, branch safety in config.py and claim.py."""
import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class RecordTests(unittest.TestCase):
    def test_claim_row_becomes_the_published_row(self):
        from pipeline import main
        posted = [{"id": "claim-k", "slot_key": "k", "state": "CLAIMED", "claimed_at": "t0", "run": "5"}]
        main.record(posted, "k", {"id": "story", "slot_key": "k", "state": "SCHEDULED", "fb_video_id": "v"})
        self.assertEqual(len(posted), 1)
        self.assertEqual(posted[0]["state"], "SCHEDULED")
        self.assertEqual(posted[0]["claimed_at"], "t0")

    def test_manual_run_appends(self):
        from pipeline import main
        posted = []
        main.record(posted, "", {"id": "story", "slot_key": None, "state": "DRAFT", "fb_video_id": "v"})
        self.assertEqual(len(posted), 1)

    def test_fail_exits_non_zero(self):
        from pipeline import main
        with self.assertRaises(SystemExit) as cm:
            main.fail("publish failed", "test")
        self.assertEqual(cm.exception.code, 1)


class BranchSafetyTests(unittest.TestCase):
    def run_py(self, code, ref):
        env = {**os.environ, "GITHUB_REF_NAME": ref, "MODE": "publish"}
        return subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)

    def test_branch_forces_dry_mode(self):
        r = self.run_py("from pipeline import config; print(config.MODE)", "phase1-reliability")
        self.assertEqual(r.stdout.strip().splitlines()[-1], "dry")

    def test_main_keeps_publish_mode(self):
        r = self.run_py("from pipeline import config; print(config.MODE)", "main")
        self.assertEqual(r.stdout.strip().splitlines()[-1], "publish")

    def test_branch_cannot_claim_a_slot(self):
        import tempfile
        out = Path(tempfile.mkdtemp()) / "out.txt"
        env = {**os.environ, "GITHUB_REF_NAME": "phase1-reliability", "GITHUB_OUTPUT": str(out)}
        subprocess.run([sys.executable, "scripts/claim.py", "2099-01-01-0700"], cwd=ROOT, env=env,
                       capture_output=True, text=True)
        self.assertIn("claimed=no", out.read_text())


if __name__ == "__main__":
    unittest.main()
