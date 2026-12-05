from datetime import date

from app.modules.checkin import checkin
from app.core.config import default_config
from app.core.events import make_habit, make_body


def _habit_all(day_iso):
    return make_habit(checkin.MUST_IDS, ts=day_iso + "T12:00:00")


def test_streak_accumulates():
    events = [_habit_all("2026-03-01"), _habit_all("2026-03-02"), _habit_all("2026-03-03")]
    assert checkin.streak(events, date(2026, 3, 3)) == 3


def test_streak_resets_and_restarts():
    events = [_habit_all("2026-03-01"), _habit_all("2026-03-02"), _habit_all("2026-03-03")]
    assert checkin.streak(events, date(2026, 3, 4)) == 0
    events.append(_habit_all("2026-03-05"))
    assert checkin.streak(events, date(2026, 3, 5)) == 1


def test_toggle_appends_and_latest_wins():
    ts = "2026-03-05T12:00:00"
    events = []
    ev = checkin.build_toggle_event(events, date(2026, 3, 5), "aerobic30", True, ts=ts)
    assert ev["type"] == "habit" and "aerobic30" in ev["done"]
    events.append(ev)

    ev2 = checkin.build_toggle_event(events, date(2026, 3, 5), "potassium", True, ts=ts)
    assert set(ev2["done"]) == set(["aerobic30", "potassium"])
    events.append(ev2)

    ev3 = checkin.build_toggle_event(events, date(2026, 3, 5), "aerobic30", False, ts=ts)
    assert "aerobic30" not in ev3["done"]
    assert "potassium" in ev3["done"]


def test_targets_waist_and_weight():
    cfg = default_config()
    events = [
        make_body(waist=92, ts="2026-03-01T08:00:00"),
        make_body(waist=88, ts="2026-03-02T08:00:00"),
    ]
    t = checkin.targets(events, cfg)
    assert t["waist"]["value"] == 88
    assert t["waist"]["lt_90"] is True

    only_high = [make_body(waist=95, ts="2026-03-01T08:00:00")]
    assert checkin.targets(only_high, cfg)["waist"]["lt_90"] is False

    weights = [
        make_body(weight=80, ts="2026-03-01T08:00:00"),
        make_body(weight=77, ts="2026-03-02T08:00:00"),
    ]
    tw = checkin.targets(weights, cfg)
    assert tw["weight"]["drop"] == 3.0
    assert tw["weight"]["reached"] is True
