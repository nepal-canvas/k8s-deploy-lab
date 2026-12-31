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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

NPT = timezone(timedelta(hours=5, minutes=45))
# Posting slots (Nepal hour -> story type). History, newest first:
# Dec 10 (owner): 6 a day, 15:00-20:00 only. Dec 5-9: 07:00 and 09:00 Reels got 4-19 plays while 15:00-20:00 got
# ~200-550, and 9 a day gave no more total plays than 6.
# Dec 30 (owner): 8 a day. The two extra Reels go INSIDE the 15:00-20:00 window that gets reach (17:30, 19:30),
# not at 14:00 or 21:00, which died before. Keys are (hour, minute) in Nepal time.
KINDS = {(15, 0): "politics", (16, 0): "national", (17, 0): "evening", (17, 30): "national",
         (18, 0): "national", (19, 0): "politics", (19, 30): "evening", (20, 0): "evening"}
# Dec 3 (owner): 7, 9 and 15-20h. Over Nov 2-Dec 2, 12-14h Reels were the weakest (13h: 4 of 8 under 50 plays).
# Nov 23 (owner): Reels through the whole Nepal day, first one at 07:00 so the Page has the morning news,
# while keeping 15:00 and 17:00, which gave the biggest Reels so far.
# Genres (Nov 22): politics twice (best reach), sports (named players did well), national (society, economy,
# development, local human stories), international (world news Nepalis care about), and one open "evening" slot.
# Nov 22: the 20:00 slot got 8 plays and a Reel that never appeared. Nov 23: the 14:00 slot got 13 plays, so it is
# dropped too: 5 Reels a day, 15:00-19:00 only.
# 6 a day, 15:00-20:00 Nepal (09:15-14:15 UTC). Data (Nov 19): Reels posted 07:00-13:00 and after 21:00 mostly died (<30 plays);
# 15:00-20:00 gave nearly every 200+ and all the 400-800 breakouts.
SLOTS = [(h, m, k) for (h, m), k in KINDS.items()]
# Content mix from 4 Jan 2027 (owner, Dec 30): 4 news Reels plus one "useful" Reel (a decision, rule, price or result
# that changes daily life) and one "human" Reel (a real person, a clear outcome), to get more shares.
# Same times; only the story type of 18:00 and 20:00 changes.
MIX_FROM = date(2027, 1, 4)
KINDS_MIX = {(15, 0): "politics", (16, 0): "national", (17, 0): "evening", (17, 30): "national",
             (18, 0): "useful", (19, 0): "politics", (19, 30): "evening", (20, 0): "human"}


def slots_on(day):
    """[(hour, minute, kind)] for a Nepal date: the content mix from MIX_FROM, the old kinds before it."""
    kinds = KINDS_MIX if day >= MIX_FROM else KINDS
    return [(h, m, k) for (h, m), k in kinds.items()]


BREAKING_ON = False          # Dec 10 (owner): no extra breaking Reels (8 a day in total since Dec 30) (morning ones got 4-19 plays)
BREAK_HOURS = range(15, 21)  # if switched back on: only 15:00-20:59 Nepal, the hours that get reach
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
        for h, m, kind in slots_on(day):
            t = datetime(day.year, day.month, day.day, h, m, tzinfo=NPT)
            key = t.strftime("%Y-%m-%d-%H%M")
            delta = (t - now).total_seconds() / 60
            if key not in done and -LATE_MAX <= delta <= AHEAD_MAX:
                return key, t, kind
    return None


def breaking_due(posted, now=None):
    """A breaking check is allowed when switched on, no slot is due, inside BREAK_HOURS, not too soon after the last one."""
    if not BREAKING_ON:
        return None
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
