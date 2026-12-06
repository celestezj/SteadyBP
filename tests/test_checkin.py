from datetime import date

import pytest

from app.modules.checkin import checkin
from app.core.events import make_habit, make_checkin_item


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


def test_catalog_replays_add_and_remove():
    events = [
        make_checkin_item("remove", "aerobic30", ts="2026-03-01T08:00:00"),
        make_checkin_item("add", "custom-1", label=" 新项 ", group="bonus",
                          ts="2026-03-01T09:00:00"),
        make_checkin_item("add", "custom-2", label="周项", group="weekly",
                          ts="2026-03-01T09:00:00"),
    ]
    items = checkin.catalog(events)
    ids = [it["id"] for it in items]
    assert "aerobic30" not in ids
    custom = next(it for it in items if it["id"] == "custom-1")
    assert custom["label"] == "新项"
    assert custom["group"] == "bonus" and custom["freq"] == "daily"
    weekly = next(it for it in items if it["id"] == "custom-2")
    assert weekly["freq"] == "weekly"


def test_catalog_same_ts_later_line_wins():
    same_ts = "2026-03-01T08:00:00"
    re_added = [
        make_checkin_item("remove", "aerobic30", ts=same_ts),
        make_checkin_item("add", "aerobic30", label="复活", group="bonus", ts=same_ts),
    ]
    catalog = {it["id"]: it for it in checkin.catalog(re_added)}
    assert catalog["aerobic30"]["label"] == "复活"

    removed = [
        make_checkin_item("add", "custom-x", label="临时", group="bonus", ts=same_ts),
        make_checkin_item("remove", "custom-x", ts=same_ts),
    ]
    assert "custom-x" not in [it["id"] for it in checkin.catalog(removed)]


def test_catalog_skips_malformed_changes():
    events = [
        {"type": "checkin_item", "ts": "not-a-ts", "op": "remove",
         "item_id": "aerobic30"},
        make_checkin_item("add", "custom-bad", label="坏组", group="must",
                          ts="2026-03-01T08:00:00"),
    ]
    events[1]["group"] = "nonsense"
    ids = [it["id"] for it in checkin.catalog(events)]
    assert "aerobic30" in ids
    assert "custom-bad" not in ids


def test_achieved_and_streak_follow_catalog():
    events = [make_checkin_item("remove", "aerobic30",
                                ts="2026-03-01T08:00:00")]
    remaining = [it["id"] for it in checkin.catalog(events) if it["group"] == "must"]
    assert "aerobic30" not in remaining
    events.append(make_habit(remaining, ts="2026-03-02T22:00:00"))
    assert checkin.is_achieved(events, date(2026, 3, 2)) is True
    assert checkin.streak(events, date(2026, 3, 2)) == 1


def test_removed_item_cannot_be_toggled():
    events = [make_checkin_item("remove", "aerobic30",
                                ts="2026-03-01T08:00:00")]
    with pytest.raises(ValueError):
        checkin.build_toggle_event(events, date(2026, 3, 5), "aerobic30", True)


def test_stale_done_ids_are_filtered():
    events = [
        make_habit(["aerobic30", "potassium"], ts="2026-03-05T12:00:00"),
        make_checkin_item("remove", "aerobic30", ts="2026-03-05T13:00:00"),
    ]
    assert checkin.done_for_day(events, date(2026, 3, 5)) == set(["potassium"])

    ev = checkin.build_toggle_event(events, date(2026, 3, 5), "potassium", False)
    assert ev["done"] == []


def test_calendar_days_lists_checked_days():
    events = [
        make_habit(["aerobic30"], ts="2026-03-02T12:00:00"),
        make_habit(checkin.MUST_IDS, ts="2026-03-04T12:00:00"),
    ]
    by_date = {d["date"]: d for d in checkin.calendar_days(events, 2026, 3)}
    assert set(by_date) == set(["2026-03-02", "2026-03-04"])
    assert by_date["2026-03-02"]["done_count"] == 1
    assert by_date["2026-03-02"]["achieved"] is False
    assert by_date["2026-03-04"]["achieved"] is True


def test_weekly_status_unions_across_week():
    events = [make_habit(["weigh"], ts="2026-03-03T12:00:00")]
    week = checkin.weekly_status(events, date(2026, 3, 5))
    assert week["week_start"] == "2026-03-02"
    done = {it["id"]: it["done"] for it in week["items"]}
    assert done["weigh"] is True
    assert done["measure_waist"] is False
