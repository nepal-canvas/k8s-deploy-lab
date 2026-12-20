"""Per-Reel numbers so we can see which topics, hooks and lengths work.

stats.json: {video_id: {title, slot, published_at, updated, plays, reach, avg_watch_s, view_time_s, replays,
                        social_actions, follows, retention, likes, comments, length_s}}

Reels metrics come from GET /{video-id}/video_insights, with a Page token that has `read_insights`, from someone
who can ANALYZE the Page. Meta's reference also lists `pages_manage_engagement`; a live test (6 Dec 2026, Graph API Explorer, v26.0)
read Reel insights without it, so it is not required.
Until the token has it, every insights call is refused and only likes/comments/length are saved; the first
refusal is printed once with that hint. All metrics are asked for in ONE call per Reel; if that call is refused,
each metric is tried alone so one unsupported metric cannot hide the others.
"""
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

from . import config

STATS = Path(__file__).resolve().parent.parent / "stats.json"
# Graph metric name -> our field (Reels metrics documented on /{video-id}/video_insights, all period=lifetime)
METRICS = {"blue_reels_play_count": "plays",          # plays, replays excluded
           "fb_reels_total_plays": "plays_total",       # plays incl. replays
           "fb_reels_replay_count": "replays",
           "post_video_avg_time_watched": "avg_watch_ms",
           "post_video_view_time": "view_time_ms",
           "post_video_social_actions": "social_actions",
           "post_video_followers": "follows",
           "post_video_retention_graph": "retention"}
# Asked for separately: production (Dec 6, v23.0) answers "(#100) The value must be a valid insights metric" for it,
# and one invalid metric makes the whole combined call fail.
OPTIONAL = {"post_impressions_unique": "reach"}
_ERR = []
_STATE = {"no_permission": False}   # set once per run when the token lacks read_insights: stop asking


def _get(path, tok, **params):
    r = requests.get(f"{config.GRAPH}/{path}", params=params, timeout=30,
                     headers={"Authorization": f"Bearer {tok}"})   # token in a header, never in a URL an error could print
    return r.json() if r.ok else {"error": r.text[:300]}


def _note_error(name, d):
    if len(_ERR) < 1:
        msg = str(d)[:240]
        hint = " -> the Page token probably lacks the read_insights permission" if (
            "(#10)" in msg or "(#200)" in msg or "permission" in msg.lower() or "(#100)" in msg) else ""
        _ERR.append(f"{name}: {msg}{hint}")
        print(f"[analytics] insights refused: {_ERR[-1]}")


def _value(item):
    vals = item.get("values") or [{}]
    return vals[0].get("value")


def _retention(v):
    """Compact retention curve: list of percentages (one per segment Meta returns)."""
    if isinstance(v, dict):
        try:
            return [round(float(v[k]) * (100 if float(v[k]) <= 1 else 1), 1) for k in sorted(v, key=lambda x: int(x))]
        except Exception:
            return None
    return None


def _no_permission(d) -> bool:
    msg = str(d)
    return "read_insights" in msg or "(#10)" in msg or '"code":200' in msg or "(#200)" in msg


def video_stats(vid: str, tok: str) -> dict:
    out, raw = {}, {}
    if not _STATE["no_permission"]:
        d = _get(f"{vid}/video_insights", tok, metric=",".join(METRICS))
        if "data" in d:
            for item in d["data"]:
                raw[item.get("name")] = _value(item)
        elif _no_permission(d):   # no point asking metric by metric, or for the other Reels of this run
            _note_error("all metrics", d)
            _STATE["no_permission"] = True
        else:
            _note_error("all metrics", d)
            for name in METRICS:   # one refused metric must not hide the others
                d1 = _get(f"{vid}/video_insights", tok, metric=name)
                try:
                    raw[name] = _value(d1["data"][0])
                except Exception:
                    pass
        if not _STATE["no_permission"]:
            for name in OPTIONAL:
                d1 = _get(f"{vid}/video_insights", tok, metric=name)
                try:
                    raw[name] = _value(d1["data"][0])
                except Exception:
                    pass
    for name, key in {**METRICS, **OPTIONAL}.items():
        if raw.get(name) is not None:
            out[key] = raw[name]
    if "avg_watch_ms" in out:
        out["avg_watch_s"] = round(out.pop("avg_watch_ms") / 1000, 1)
    if "view_time_ms" in out:
        out["view_time_s"] = round(out.pop("view_time_ms") / 1000)
    if "retention" in out:
        out["retention"] = _retention(out["retention"])
    d = _get(vid, tok, fields="likes.summary(true).limit(0),comments.summary(true).limit(0),length")
    try:
        out["likes"] = d["likes"]["summary"]["total_count"]
    except Exception:
        pass
    try:
        out["comments"] = d["comments"]["summary"]["total_count"]
    except Exception:
        pass
    if d.get("length"):
        out["length_s"] = round(float(d["length"]), 1)
    return out


def update(posted: list, tok: str, days: int = 10, hours: int | None = None) -> dict:
    """Refresh stats for Reels published in the last `days` (or the last `hours`, when given) and save stats.json."""
    try:
        stats = json.loads(STATS.read_text())
    except Exception:
        stats = {}
    now = datetime.now(timezone.utc)
    n = 0
    for p in posted:
        vid = p.get("fb_video_id")
        if not vid or p.get("state") in ("DRAFT", "DELETED", "FAILED"):
            continue
        try:
            at = datetime.fromisoformat(p["published_at"])
        except Exception:
            continue
        if now - at > (timedelta(hours=hours) if hours else timedelta(days=days)) or at > now:
            continue
        s = video_stats(vid, tok)
        stats[vid] = {**stats.get(vid, {}), "title": p.get("title", ""), "slot": p.get("slot_key") or p.get("slot"),
                      "category": p.get("category", stats.get(vid, {}).get("category", "")),
                      "published_at": p["published_at"], "updated": now.isoformat(timespec="minutes"), **s}
        n += 1
    STATS.write_text(json.dumps(stats, ensure_ascii=False, indent=1), encoding="utf-8")
    with_plays = sum(1 for s in stats.values() if s.get("plays") is not None)
    print(f"[analytics] updated {n} reels; {with_plays}/{len(stats)} in stats.json have plays")
    for vid, s in sorted(stats.items(), key=lambda kv: kv[1].get("published_at", ""))[-12:]:
        print(f"[analytics] {s.get('published_at', '')[:16]} plays={s.get('plays', '-')} reach={s.get('reach', '-')} "
              f"watch={s.get('avg_watch_s', '-')}s likes={s.get('likes', '-')} | {s.get('title', '')[:50]}")
    return stats
