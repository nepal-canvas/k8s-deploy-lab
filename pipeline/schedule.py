"""Fixed daily posting slots, independent of when GitHub actually starts the job.

GitHub's cron can start late, so the job runs before each slot (attempts at about 100, 60 and 25 minutes
before), renders the Reel and hands it to Facebook with scheduled_publish_time = the exact slot time.
Facebook then publishes on the minute. A slot that is already done (posted.json has its key) is skipped,
so the extra attempts cost almost nothing. A slot missed completely is still posted up to LATE_MAX
minutes late rather than dropped.

Stdlib only: `python -m pipeline.schedule` runs before any dependencies are installed and prints
key/time/kind to $GITHUB_OUTPUT (or 'none').
"""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

NPT = timezone(timedelta(hours=5, minutes=45))
# 10 a day, weighted to the evening: on this Page Reels posted 15:00-21:00 get ~200-320 plays,
# morning/midday ones ~10. One morning and one lunch slot keep the Page alive during the day.
KINDS = {7: "national", 14: "sports", 15: "politics", 16: "national", 17: "evening", 18: "national", 19: "politics", 20: "evening"}  # Nov 30 (owner): 7-day test of 3 evening Reels 18-20h (peak hours; 15-20h gave the breakouts, after 21h died); compare with Nov 23-30 on Dec 7. Dec 2 (owner): 09/11/13h Reels got 3-8 plays while 15-20h got 215-414, so those 3 slots moved to 14h and 16h
# Nov 23 (owner): Reels through the whole Nepal day, first one at 07:00 so the Page has the morning news,
# while keeping 15:00 and 17:00, which gave the biggest Reels so far.
# Genres (Nov 22): politics twice (best reach), sports (named players did well), national (society, economy,
# development, local human stories), international (world news Nepalis care about), and one open "evening" slot.
# Nov 22: the 20:00 slot got 8 plays and a Reel that never appeared. Nov 23: the 14:00 slot got 13 plays, so it is
# dropped too: 5 Reels a day, 15:00-19:00 only.
# 6 a day, 15:00-20:00 Nepal (09:15-14:15 UTC). Data (Nov 19): Reels posted 07:00-13:00 and after 21:00 mostly died (<30 plays);
# 15:00-20:00 gave nearly every 200+ and all the 400-800 breakouts.
SLOTS = [(h, 0, k) for h, k in KINDS.items()]
BREAK_HOURS = range(6, 21)    # extra breaking Reels only while people are awake (06:00-20:59 Nepal)
BREAK_GAP = 180              # minutes between two breaking Reels
BREAK_PER_DAY = 1            # breaking Reels under-perform here (43-58 plays): at most 1 a day
BREAK_MAX_24H = 25           # total posts in 24 h before breaking checks stop (Meta cap is 30)
AHEAD_MAX = 58    # prepare a slot at most ~1 h before it (cron-job.org runs at :05 and :35)
LATE_MAX = 40     # still post a missed slot up to 40 min late (next slot is 1 h later)
MIN_LEAD = 15     # Facebook needs the scheduled time >= 10 min ahead; below this publish immediately
POSTED = Path(__file__).resolve().parent.parent / "posted.json"


def load_posted():
    try:
        return json.loads(POSTED.read_text())
    except Exception:
        return []


def due_slot(posted, now=None):
    """(key, slot_time, kind) of the earliest slot that is not done and is in the work window, else None."""
    now = now or datetime.now(NPT)
    done = {p.get("slot_key") for p in posted if p.get("slot_key") and p.get("state") != "RELEASED"}
    today = now.astimezone(NPT).date()
    for day in (today - timedelta(days=1), today, today + timedelta(days=1)):
        for h, m, kind in SLOTS:
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=NPT)
            key = t.strftime("%Y-%m-%d-%H%M")
            delta = (t - now).total_seconds() / 60
            if key not in done and -LATE_MAX <= delta <= AHEAD_MAX:
                return key, t, kind
    return None


def breaking_due(posted, now=None):
    """A breaking check is allowed when no slot is due, during the 14:00-20:59 window that gets reach, not too soon after the last one."""
    now = now or datetime.now(NPT)
    if now.astimezone(NPT).hour not in BREAK_HOURS:
        return None
    recent = []
    for p in posted:
        try:
            recent.append((datetime.fromisoformat(p["published_at"]), p.get("slot_key") or ""))
        except Exception:
            pass
    if sum(1 for t, _ in recent if now - t < timedelta(hours=24)) >= BREAK_MAX_24H:
        return None
    if any(k.startswith("brk-") and now - t < timedelta(minutes=BREAK_GAP) for t, k in recent):
        return None
    if sum(1 for t, k in recent if k.startswith("brk-") and now - t < timedelta(hours=24)) >= BREAK_PER_DAY:
        return None
    return "brk-" + now.astimezone(NPT).strftime("%Y-%m-%d-%H%M")


def main():
    posted = load_posted()
    slot = due_slot(posted)
    brk = None if slot else breaking_due(posted)
    out = os.getenv("GITHUB_OUTPUT")
    if slot:
        lines = ["due=yes", f"key={slot[0]}", f"time={slot[1].isoformat()}", f"kind={slot[2]}", "breaking=0"]
    elif brk:
        lines = ["due=yes", f"key={brk}", "time=", "kind=breaking", "breaking=1"]
    else:
        lines = ["due=none"]
    print("[schedule] " + " ".join(lines))
    if out:
        with open(out, "a") as f:
            f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
