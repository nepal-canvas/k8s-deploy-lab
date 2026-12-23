"""Big-story follow-ups: a Reel with 350+ plays or 7+ likes in the last 24 h is a hit; at most 2 follow-ups per 8 h."""
from datetime import datetime, timedelta, timezone

from pipeline import score


def _ago(h):
    return (datetime.now(timezone.utc) - timedelta(hours=h)).isoformat()


def _stats(**reels):
    return {vid: {"title": t, "published_at": _ago(h), "plays": pl, "likes": lk} for vid, (t, h, pl, lk) in reels.items()}


def test_plays_alone_make_a_hit(monkeypatch):
    monkeypatch.setattr(score.sources, "load_posted", lambda: [])
    st = _stats(a=("golan peacekeepers", 1, 664, 6), b=("normal", 2, 210, 3))
    assert score._hits(stats=st) == ["golan peacekeepers"]


def test_likes_still_make_a_hit(monkeypatch):
    monkeypatch.setattr(score.sources, "load_posted", lambda: [])
    st = _stats(a=("ordinance", 1, 200, 9))
    assert score._hits(stats=st) == ["ordinance"]


def test_old_reels_are_not_hits(monkeypatch):
    monkeypatch.setattr(score.sources, "load_posted", lambda: [])
    st = _stats(a=("two days ago", 30, 900, 20))
    assert score._hits(stats=st) == []


def test_last_evenings_hit_counts_the_next_afternoon(monkeypatch):
    # 20:00 hit, next slot 15:00 the day after = 19 h later
    monkeypatch.setattr(score.sources, "load_posted", lambda: [])
    st = _stats(a=("oli on development", 19, 639, 12), b=("normal", 19, 220, 2))
    assert score._hits(stats=st) == ["oli on development"]


def test_follow_ups_from_last_evening_do_not_block_today(monkeypatch):
    last_evening = [{"follow_up": True, "published_at": _ago(19)}, {"follow_up": True, "published_at": _ago(20)}]
    monkeypatch.setattr(score.sources, "load_posted", lambda: last_evening)
    st = _stats(a=("syria peacekeepers", 22, 1597, 30))
    assert score._hits(stats=st) == ["syria peacekeepers"]


def test_one_follow_up_used_still_allows_a_second(monkeypatch):
    monkeypatch.setattr(score.sources, "load_posted", lambda: [{"follow_up": True, "published_at": _ago(1)}])
    st = _stats(a=("golan", 2, 664, 6))
    assert score._hits(stats=st) == ["golan"]


def test_two_follow_ups_used_blocks_more(monkeypatch):
    used = [{"follow_up": True, "published_at": _ago(1)}, {"follow_up": True, "published_at": _ago(3)}]
    monkeypatch.setattr(score.sources, "load_posted", lambda: used)
    st = _stats(a=("golan", 2, 664, 6))
    assert score._hits(stats=st) == []


def test_follow_ups_outside_the_window_do_not_count(monkeypatch):
    old = [{"follow_up": True, "published_at": _ago(10)}, {"follow_up": True, "published_at": _ago(12)}]
    monkeypatch.setattr(score.sources, "load_posted", lambda: old)
    st = _stats(a=("golan", 2, 664, 6))
    assert score._hits(stats=st) == ["golan"]


def test_missing_numbers_are_not_hits(monkeypatch):
    monkeypatch.setattr(score.sources, "load_posted", lambda: [])
    st = {"x": {"title": "no data", "published_at": _ago(1), "plays": None, "likes": None}}
    assert score._hits(stats=st) == []
