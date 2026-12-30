"""Posting slots (8 a day, 15:00-20:00 Nepal, no breaking Reels) and the ~15-18 s Reel length settings."""
from datetime import datetime

from pipeline import main, render, schedule, write
from pipeline.schedule import NPT


def test_eight_afternoon_evening_slots():
    assert [(h, m) for h, m, _ in schedule.SLOTS] == [(15, 0), (16, 0), (17, 0), (17, 30), (18, 0), (19, 0), (19, 30), (20, 0)]
    assert [(h, m) for h, m, _ in schedule.slots_on(schedule.MIX_FROM)] == [(h, m) for h, m, _ in schedule.SLOTS]


def test_half_hour_slot_is_due_and_keyed_by_minute():
    posted = [{"slot_key": f"2026-12-31-{k}", "state": "SCHEDULED"} for k in ("1600", "1700")]
    key, t, kind = schedule.due_slot(posted, datetime(2026, 12, 31, 16, 35, tzinfo=NPT))
    assert key == "2026-12-31-1730" and (t.hour, t.minute) == (17, 30) and kind == "national"


def test_no_morning_slot_is_ever_due():
    for hour in range(0, 14):
        assert schedule.due_slot([], datetime(2026, 12, 11, hour, 10, tzinfo=NPT)) is None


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


def test_content_mix_starts_on_4_january():
    before = schedule.due_slot([{"slot_key": "2027-01-03-1730"}], datetime(2027, 1, 3, 17, 45, tzinfo=NPT))
    assert before[0] == "2027-01-03-1800" and before[2] == "national"
    useful = schedule.due_slot([{"slot_key": "2027-01-04-1730"}], datetime(2027, 1, 4, 17, 45, tzinfo=NPT))
    assert useful[0] == "2027-01-04-1800" and useful[2] == "useful"
    human = schedule.due_slot([{"slot_key": "2027-01-04-1930"}], datetime(2027, 1, 4, 19, 45, tzinfo=NPT))
    assert human[0] == "2027-01-04-2000" and human[2] == "human"
    assert [k for _, _, k in schedule.slots_on(schedule.MIX_FROM)].count("politics") == 2


def test_mix_slots_have_scorer_preferences():
    from pipeline import config
    for kind in set(schedule.KINDS_MIX.values()) | set(schedule.KINDS.values()):
        assert kind in config.SLOTS
    assert "useful" in config.prompt("score") and "human" in config.prompt("score")
