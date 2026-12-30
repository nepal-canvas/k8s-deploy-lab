"""Posting slots (8 a day: 08:00, 11:00 and 15:00-20:00 Nepal, no breaking Reels) and the ~15-18 s Reel length settings."""
from datetime import datetime

from pipeline import main, render, schedule, write
from pipeline.schedule import NPT


def test_eight_slots_with_morning_news():
    assert [(h, m) for h, m, _ in schedule.SLOTS] == [(8, 0), (11, 0), (15, 0), (16, 0), (17, 0), (18, 0), (19, 0), (20, 0)]
    kinds = [k for _, _, k in schedule.SLOTS]
    assert sorted(set(kinds)) == ["national", "politics", "top", "trending"] and all(kinds.count(k) == 2 for k in set(kinds))


def test_morning_slot_is_due_about_an_hour_ahead():
    key, t, kind = schedule.due_slot([], datetime(2026, 12, 31, 7, 5, tzinfo=NPT))
    assert key == "2026-12-31-0800" and kind == "top" and t.hour == 8


def test_nothing_due_at_night_or_midday():
    done = [{"slot_key": "2026-12-11-0800"}, {"slot_key": "2026-12-11-1100"}]
    for hour in list(range(0, 7)) + [12, 13]:
        assert schedule.due_slot(done, datetime(2026, 12, 11, hour, 10, tzinfo=NPT)) is None


def test_afternoon_slot_is_due_about_an_hour_ahead():
    key, t, kind = schedule.due_slot([], datetime(2026, 12, 11, 14, 5, tzinfo=NPT))
    assert key == "2026-12-11-1500" and kind == "politics" and t.hour == 15


def test_done_slot_is_skipped():
    posted = [{"slot_key": "2026-12-11-1500", "state": "SCHEDULED"}]
    key, _, _ = schedule.due_slot(posted, datetime(2026, 12, 11, 15, 10, tzinfo=NPT))
    assert key == "2026-12-11-1600"


def test_breaking_reels_are_off():
    for hour in range(0, 24):
        assert schedule.breaking_due([], datetime(2026, 12, 11, hour, 35, tzinfo=NPT)) is None


def test_length_targets_are_short_and_consistent():
    assert 20 <= write.MIN_WORDS < write.TARGET < write.MAX_WORDS <= 36
    assert render.OUTRO <= 2.0
    assert len(main.FOLLOW_CTA["say"].split()) <= 4
    assert "Nepal Canvas" in main.FOLLOW_CTA["show"]


def test_hashtags_capped_at_five_with_page_tags_last():
    raw = ["#BalenShah", "#Kathmandu", "#LocalElection", "#नेपाल", "#viral", "#NepalCanvas", "#balenshah"]
    assert write.hashtags(raw) == ["#BalenShah", "#Kathmandu", "#LocalElection", "#NepalNews", "#NepalCanvas"]


def test_hashtags_handle_bad_input():
    assert write.hashtags(None) == ["#NepalNews", "#NepalCanvas"]
    # no '#', not a string, too short, and a Page tag written with a space are all dropped
    assert write.hashtags(["no hash", 5, "#a", "#Nepal News"]) == ["#NepalNews", "#NepalCanvas"]


def test_every_slot_kind_has_scorer_preferences():
    from pipeline import config
    for kind in set(schedule.KINDS.values()):
        assert kind in config.SLOTS
    assert "trending slot" in config.prompt("score") and "top slot" in config.prompt("score")
