"""Commit posted.json / stats.json / token.enc / maps safely when several runs finish at once.

Our copy is merged into the newest origin/main, then pushed; on a race we fetch again and retry.
Plain `git pull --rebase` conflicts on JSON appends.

posted.json merge (Dec 2026): ONE record per slot.
- A row is identified by its slot ("slot:<slot_key>"), else its Facebook video id, else its story id.
- Two rows for the same slot are merged field by field, so nothing recorded in either copy is lost
  (claimed_at, run id, video id, status...).
- Which copy's values win: a newer claim cycle (later claimed_at) wins; inside the same claim cycle the more
  advanced state wins (CLAIMED < RELEASED < USED < FAILED < DRAFT/SCHEDULED/PUBLISHED < DELETED), and on a tie
  our copy wins. So a late job can never turn a published slot back into a claim.
- Legacy duplicates (a CLAIMED and a USED claim marker beside the published row) collapse into the published
  row on the first save, keeping the claim fields. The previous file stays in git history (rollback).
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["posted.json", "stats.json", "token.enc"]
MAX_ROWS = 5000   # was 500, which silently dropped history; ~9 rows a day fits >1 year
RANK = {"CLAIMED": 0, "RELEASED": 1, "USED": 2, "FAILED": 3, "DRAFT": 4, "SCHEDULED": 4, "PUBLISHED": 4,
        "DELETED": 5}


def git(*a, check=True):
    return subprocess.run(["git", *a], cwd=ROOT, check=check, capture_output=True, text=True)


def load(p):
    try:
        return json.loads(Path(p).read_text())
    except Exception:
        return None


def row_key(p: dict) -> str:
    if p.get("slot_key"):
        return "slot:" + str(p["slot_key"])
    if p.get("fb_video_id"):
        return "vid:" + str(p["fb_video_id"])
    return "id:" + str(p.get("id"))


def combine(old: dict, new: dict) -> dict:
    """Merge two rows that describe the same slot/video. `new` is the later copy (ours)."""
    oc, nc = old.get("claimed_at"), new.get("claimed_at")
    if oc and nc and oc != nc:                       # different claim cycles: the newer cycle wins outright
        return dict(new) if nc > oc else dict(old)
    ro, rn = RANK.get(old.get("state"), 4), RANK.get(new.get("state"), 4)
    lo, hi = (new, old) if ro > rn else (old, new)   # tie -> ours (new) wins
    return {**lo, **hi}


def merge_posted(theirs: list, ours: list) -> list:
    merged, seen = [], {}
    for p in theirs + ours:
        k = row_key(p)
        if k in seen:
            merged[seen[k]] = combine(merged[seen[k]], p)
        else:
            seen[k] = len(merged)
            merged.append(dict(p))
    merged.sort(key=lambda p: p.get("published_at") or p.get("claimed_at") or "")
    return merged[-MAX_ROWS:]


def on_main() -> bool:
    ref = os.getenv("GITHUB_REF_NAME", "main")
    return ref in ("", "main")


def main(msg):
    if not on_main():
        print(f"[state] branch run ({os.getenv('GITHUB_REF_NAME')}): state is never pushed from a branch"); return
    keep = Path(tempfile.mkdtemp())
    for f in FILES:
        if (ROOT / f).exists():
            shutil.copy(ROOT / f, keep / f)
    maps = ROOT / "assets" / "maps"
    if maps.exists():
        shutil.copytree(maps, keep / "maps")
    git("config", "user.name", "nepal-canvas-bot")
    git("config", "user.email", "bot@users.noreply.github.com")
    for attempt in range(6):
        git("fetch", "-q", "origin", "main")
        git("reset", "-q", "--hard", "origin/main")
        theirs, ours = load(ROOT / "posted.json") or [], load(keep / "posted.json") or []
        merged = merge_posted(theirs, ours)
        (ROOT / "posted.json").write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
        st = load(ROOT / "stats.json") or {}
        for vid, row in (load(keep / "stats.json") or {}).items():
            st[vid] = {**st.get(vid, {}), **row}
        if st:
            (ROOT / "stats.json").write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        if (keep / "token.enc").exists():
            shutil.copy(keep / "token.enc", ROOT / "token.enc")
        if (keep / "maps").exists():
            shutil.copytree(keep / "maps", maps, dirs_exist_ok=True)
        for f in ["posted.json", "stats.json", "token.enc", "assets/maps"]:
            if (ROOT / f).exists():
                git("add", "-A", f)
        git("rm", "-q", "--cached", "--ignore-unmatch", "token.json", check=False)
        if git("diff", "--cached", "--quiet", check=False).returncode == 0:
            print("[state] nothing to save"); return
        git("commit", "-q", "-m", msg)
        if git("push", "-q", "origin", "HEAD:main", check=False).returncode == 0:
            print(f"[state] saved (attempt {attempt + 1})"); return
        time.sleep(5 + 5 * attempt)
    sys.exit("[state] could not push state")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "state")
