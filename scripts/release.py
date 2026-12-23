"""Release a slot this run claimed but never started to make (a setup step failed or hung).

The Reel is only ever uploaded inside the "Run pipeline" step, so when that step never ran nothing can have reached
Facebook, and the slot can safely go back to the schedule (a later run retries it, as after a Gemini error).
Dec 22: `apt-get` hung for 35 minutes, the job was cancelled before the pipeline started, and the 20:00 slot stayed
CLAIMED, so it was never retried.

  python scripts/release.py <slot_key>   -> only a CLAIMED row with this run's id is touched
"""
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
POSTED = ROOT / "posted.json"


def release(key: str, run_id: str, path: Path = POSTED) -> bool:
    posted = json.loads(path.read_text()) if path.exists() else []
    hit = False
    for p in posted:
        if p.get("slot_key") == key and p.get("state") == "CLAIMED" and str(p.get("run", "")) == run_id and run_id:
            p["state"] = "RELEASED"
            p["released_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            p["release_reason"] = "setup failed before the pipeline started"
            hit = True
    if hit:
        path.write_text(json.dumps(posted, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"[release] {key}: {'released for a later retry' if hit else 'nothing to release'}")
    return hit


if __name__ == "__main__":
    release(sys.argv[1], os.getenv("GITHUB_RUN_ID", ""))
