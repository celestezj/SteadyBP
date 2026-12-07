import json
from datetime import date, timedelta

import pytest

from app.core.events import (make_checkin_item, make_habit, make_note,
                             validate_event)
from app.modules.checkin import checkin, registry


def _defaults():
    return registry.default_registry()


def _all_ids(entries):
    return [e["id"] for e in entries if not e.get("deleted")]


def _grouped_ids(status):
    out = []
    for group in checkin.GROUPS:
        out.extend(it["id"] for it in status["groups"][group])
    return out


def _habit_all(day_iso):
    return make_habit(checkin.MUST_IDS, ts=day_iso + "T12:00:00")


def test_registry_defaults_when_missing(tmpdir):
    path = str(tmpdir.join("config.json"))
    entries = registry.load(path)
    assert [e["id"] for e in entries] == [e["id"] for e in checkin.CHECKIN_ITEMS]
    assert all(e["deleted"] is False for e in entries)


def test_registry_round_trip_preserves_other_keys(tmpdir):
    path = str(tmpdir.join("config.json"))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"git_url": "git@example:me/data.git"}, fh)

    entries = registry.load(path)
    entries[0]["deleted"] = True
    entries.append({"id": "custom-abc", "label": "新项", "group": "bonus",
                    "deleted": False})
    registry.save(path, entries)

    reloaded = registry.load(path)
    assert reloaded[0]["deleted"] is True
    assert any(e["id"] == "custom-abc" and not e["deleted"] for e in reloaded)
    with open(path, encoding="utf-8") as fh:
        raw = json.load(fh)
    assert raw["git_url"] == "git@example:me/data.git"


def test_registry_skips_malformed_and_duplicate_entries(tmpdir):
    path = str(tmpdir.join("config.json"))
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"checkin_items": [
            {"id": "keep", "label": "保留", "group": "must", "deleted": False},
            {"id": "keep", "label": "重复", "group": "bonus", "deleted": False},
            {"id": "", "label": "空id", "group": "must", "deleted": False},
            {"id": "bad", "label": "坏组", "group": "nope", "deleted": False},
        ]}, fh, ensure_ascii=False)
    entries = registry.load(path)
    assert [(e["id"], e["label"]) for e in entries] == [("keep", "保留")]


def test_new_item_id_never_reuses_a_deleted_id(tmpdir, monkeypatch):
    class FakeUUID(object):
        def __init__(self, hexed):
            self.hex = hexed

    hexes = iter([FakeUUID("aaaaaaaaaaaa"), FakeUUID("bbbbbbbbbbbb")])
    monkeypatch.setattr(registry.uuid, "uuid4", lambda: next(hexes))
    entries = [{"id": "custom-aaaaaaaaaaaa", "label": "旧", "group": "must",
                "deleted": True}]
    assert registry.new_item_id(entries) == "custom-bbbbbbbbbbbb"


def test_streak_accumulates():
    events = [_habit_all("2026-03-01"), _habit_all("2026-03-02"),
              _habit_all("2026-03-03")]
    assert checkin.streak(events, date(2026, 3, 3), 5, _defaults()) == 3


def test_streak_resets_and_restarts():
    events = [_habit_all("2026-03-01"), _habit_all("2026-03-02"),
              _habit_all("2026-03-03")]
    assert checkin.streak(events, date(2026, 3, 4), 5, _defaults()) == 0
    events.append(_habit_all("2026-03-05"))
    assert checkin.streak(events, date(2026, 3, 5), 5, _defaults()) == 1


def test_toggle_snapshots_the_whole_catalog():
    ts = "2026-03-05T12:00:00"
    reg = _defaults()
    events = []
    ev = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                    "aerobic30", True, ts=ts)
    assert ev["type"] == "habit" and ev["done"] == ["aerobic30"]
    assert ev["items"] == _all_ids(reg)
    assert ev["achieved"] is False
    events.append(ev)

    ev2 = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     "potassium", True, ts=ts)
    assert set(ev2["done"]) == set(["aerobic30", "potassium"])
    events.append(ev2)

    ev3 = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     "aerobic30", False, ts=ts)
    assert "aerobic30" not in ev3["done"]
    assert "potassium" in ev3["done"]


def test_toggle_records_achievement():
    reg = _defaults()
    events = []
    ts = "2026-03-05T12:00:00"
    must = [e["id"] for e in reg if e["group"] == "must"]
    for idx, item_id in enumerate(must):
        ev = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                        item_id, True, ts=ts)
        events.append(ev)
        assert ev["achieved"] is (idx == len(must) - 1)
    assert events[-1]["achieved"] is True
    assert checkin.is_achieved(events, date(2026, 3, 5), 5, reg) is True

    off = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     must[0], False, ts=ts)
    assert off["achieved"] is False
    events.append(off)
    assert checkin.is_achieved(events, date(2026, 3, 5), 5, reg) is False


def test_recorded_achievement_wins_over_derivation():
    reg = _defaults()
    # The only must item present is done, which would derive True, but the
    # recorded flag says otherwise and must win.
    events = [make_habit(["bp_am_pm"], items=["bp_am_pm"], achieved=False,
                         ts="2026-03-02T22:00:00")]
    assert checkin.is_achieved(events, date(2026, 3, 2), 5, reg) is False
    assert checkin.day_status(
        events, date(2026, 3, 2), 5, reg)["achieved"] is False
    days = checkin.calendar_days(events, 2026, 3, 5, reg)
    assert days[0]["achieved"] is False


def test_deleted_items_are_hidden_and_untoggleable():
    reg = _defaults()
    reg[0]["deleted"] = True
    with pytest.raises(ValueError):
        checkin.build_toggle_event([], reg, date(2026, 3, 5),
                                   reg[0]["id"], True)
    ev = checkin.build_toggle_event([], reg, date(2026, 3, 5),
                                    "aerobic30", True,
                                    ts="2026-03-05T12:00:00")
    assert reg[0]["id"] not in ev["items"]
    current = checkin.current_status([ev], date(2026, 3, 5), 5, reg)
    assert reg[0]["id"] not in _grouped_ids(current)
    assert current["done"] == ["aerobic30"]


def test_stale_done_ids_are_filtered():
    events = [
        make_habit(["aerobic30", "potassium"], ts="2026-03-05T12:00:00"),
        make_checkin_item("remove", "aerobic30", ts="2026-03-05T13:00:00"),
    ]
    assert checkin.done_for_day(events, date(2026, 3, 5), 5,
                                _defaults()) == set(["potassium"])


def test_history_renders_the_day_catalog_not_the_current_one():
    reg = _defaults()
    day1_ids = [reg[0]["id"], reg[1]["id"], reg[4]["id"]]
    events = [make_habit([day1_ids[0]], items=day1_ids,
                         ts="2026-03-01T12:00:00")]

    # Later the first item is removed and two new ones are added.
    reg[0]["deleted"] = True
    reg.append({"id": "custom-new1", "label": "新一", "group": "bonus",
                "deleted": False})
    reg.append({"id": "custom-new2", "label": "新二", "group": "bonus",
                "deleted": False})

    detail = checkin.day_status(events, date(2026, 3, 1), 5, reg)
    assert set(_grouped_ids(detail)) == set(day1_ids)
    labels = {it["id"]: it["label"]
              for group in detail["groups"].values() for it in group}
    assert labels[reg[0]["id"]] == checkin.CHECKIN_ITEMS[0]["label"]
    assert detail["done"] == [day1_ids[0]]

    current = checkin.current_status(events, date(2026, 3, 2), 5, reg)
    current_ids = _grouped_ids(current)
    assert reg[0]["id"] not in current_ids
    assert "custom-new1" in current_ids and "custom-new2" in current_ids


def test_legacy_days_replay_catalog_as_of_the_day():
    reg = _defaults()
    events = [
        make_habit(["aerobic30"], ts="2026-03-01T12:00:00"),
        make_checkin_item("remove", "aerobic30", ts="2026-03-02T12:00:00"),
        make_habit(["potassium"], ts="2026-03-02T13:00:00"),
    ]
    day1 = checkin.day_status(events, date(2026, 3, 1), 5, reg)
    assert "aerobic30" in _grouped_ids(day1)
    day2 = checkin.day_status(events, date(2026, 3, 2), 5, reg)
    assert "aerobic30" not in _grouped_ids(day2)
    assert day2["done"] == ["potassium"]


def test_achievement_and_streak_use_the_day_catalog():
    reg = _defaults()
    # That day only the first must item existed, and it was done.
    events = [make_habit(["bp_am_pm"], items=["bp_am_pm"],
                         ts="2026-03-02T22:00:00")]
    assert checkin.is_achieved(events, date(2026, 3, 2), 5, reg) is True
    assert checkin.streak(events, date(2026, 3, 2), 5, reg) == 1


def test_calendar_days_lists_checked_days():
    reg = _defaults()
    events = [
        make_habit(["aerobic30"], ts="2026-03-02T12:00:00"),
        make_habit(checkin.MUST_IDS, items=_all_ids(reg),
                   ts="2026-03-04T12:00:00"),
    ]
    by_date = {d["date"]: d for d in checkin.calendar_days(events, 2026, 3, 5, reg)}
    assert set(by_date) == set(["2026-03-02", "2026-03-04"])
    assert by_date["2026-03-02"]["done_count"] == 1
    assert by_date["2026-03-02"]["achieved"] is False
    assert by_date["2026-03-04"]["achieved"] is True


def test_weekly_status_unions_across_week():
    events = [make_habit(["weigh"], ts="2026-03-03T12:00:00")]
    week = checkin.weekly_status(events, date(2026, 3, 5), 5, _defaults())
    assert week["week_start"] == "2026-03-02"
    done = {it["id"]: it["done"] for it in week["items"]}
    assert done["weigh"] is True
    assert done["measure_waist"] is False


def test_weights_default_and_validation(tmpdir):
    path = str(tmpdir.join("config.json"))
    assert registry.load_weights(path) == checkin.DEFAULT_WEIGHTS
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"checkin_weights": {"must": 5, "bonus": -1,
                                       "weekly": "x"}}, fh)
    assert registry.load_weights(path) == {"must": 5, "bonus": 2,
                                           "weekly": 1}


def test_toggle_records_score():
    reg = _defaults()
    ts = "2026-03-05T12:00:00"
    events = []
    ev = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                    "aerobic30", True, ts=ts)
    assert ev["score"] == 3
    events.append(ev)
    ev2 = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     "resistance", True, ts=ts)
    assert ev2["score"] == 5
    events.append(ev2)
    ev3 = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     "weigh", True, ts=ts)
    assert ev3["score"] == 6
    events.append(ev3)
    ev4 = checkin.build_toggle_event(events, reg, date(2026, 3, 5),
                                     "aerobic30", False, ts=ts)
    assert ev4["score"] == 3
    assert checkin.current_status(
        events + [ev4], date(2026, 3, 5), 5, reg)["score"] == 3


def test_toggle_uses_custom_weights():
    reg = _defaults()
    ev = checkin.build_toggle_event(
        [], reg, date(2026, 3, 5), "aerobic30", True,
        ts="2026-03-05T12:00:00",
        weights={"must": 10, "bonus": 2, "weekly": 1})
    assert ev["score"] == 10


def test_recorded_score_wins_over_derivation():
    reg = _defaults()
    events = [make_habit(["bp_am_pm"], items=["bp_am_pm"], score=99,
                         ts="2026-03-02T22:00:00")]
    assert checkin.day_status(
        events, date(2026, 3, 2), 5, reg)["score"] == 99
    assert checkin.history_days(
        events, date(2026, 3, 2), 5, reg)[-1]["score"] == 99


def test_legacy_score_is_derived_from_the_day_catalog():
    reg = _defaults()
    # No items snapshot and no score: replay the default catalog.
    events = [make_habit(["bp_am_pm", "resistance"],
                         ts="2026-03-02T22:00:00")]
    assert checkin.day_status(
        events, date(2026, 3, 2), 5, reg)["score"] == 5


def test_history_days_zero_fills_gaps():
    reg = _defaults()
    all_ids = _all_ids(reg)
    events = [
        make_habit(all_ids, items=all_ids, ts="2026-03-01T12:00:00"),
        make_habit(["bp_am_pm"], items=all_ids, ts="2026-03-03T12:00:00"),
    ]
    days = checkin.history_days(events, date(2026, 3, 5), 5, reg)
    assert [d["date"] for d in days] == [
        "2026-03-01", "2026-03-02", "2026-03-03", "2026-03-04",
        "2026-03-05"]
    by = {d["date"]: d for d in days}
    assert by["2026-03-01"]["score"] == 25
    assert by["2026-03-01"]["achieved"] is True
    assert by["2026-03-02"]["score"] == 0
    assert by["2026-03-02"]["done_count"] == 0
    assert by["2026-03-03"]["score"] == 3
    assert by["2026-03-03"]["achieved"] is False
    assert by["2026-03-04"]["score"] == 0
    assert by["2026-03-05"]["score"] == 0


def test_history_days_empty_and_ignores_future():
    reg = _defaults()
    assert checkin.history_days([], date(2026, 3, 5), 5, reg) == []
    future = [make_habit(["bp_am_pm"], ts="2026-04-01T12:00:00")]
    assert checkin.history_days(future, date(2026, 3, 5), 5, reg) == []


def test_streak_bonus_week_and_daily_accrual():
    start = date(2026, 1, 1)
    assert checkin.streak_bonus(start, 6) == 0
    assert checkin.streak_bonus(start, 7) == 3
    assert checkin.streak_bonus(start, 8) == 4
    assert checkin.streak_bonus(start, 9) == 5


def test_streak_bonus_natural_calendar_months():
    start = date(2026, 1, 1)
    # 2026-02-01: A1 + 25 daily points + A2.
    assert checkin.streak_bonus(start, 32) == 34
    # 2026-04-01: A1 + A2 + A3 + 84 daily points.
    assert checkin.streak_bonus(start, 91) == 105
    # 2026-07-01: A1 + A2 + A3 + A4 + 175 daily points.
    assert checkin.streak_bonus(start, 182) == 220


def test_streak_bonus_escalates_each_year():
    start = date(2025, 1, 1)
    # 2026-01-01: milestone sums plus 359 days at one point each.
    assert checkin.streak_bonus(start, 366) == 452
    # The day after the first anniversary accrues two points.
    assert checkin.streak_bonus(start, 367) == 454
    # 2027-01-01: 12 monthly A6 awards and a second yearly A7 on top.
    assert checkin.streak_bonus(start, 731) == 1338


def test_add_months_clamps_to_month_end():
    assert checkin.add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert checkin.add_months(date(2024, 2, 29), 12) == date(2025, 2, 28)


def test_streak_bonus_honours_custom_awards():
    start = date(2026, 1, 1)
    cfg = {"a1": 10, "a2": 20, "a3": 30, "a4": 40, "a5": 50,
           "a6": 60, "a7": 70}
    assert checkin.streak_bonus(start, 7, cfg) == 10
    assert checkin.streak_bonus(start, 8, cfg) == 11
    assert checkin.streak_bonus(start, 32, cfg) == 11 + 24 + 20


def _complete_toggle(events, reg, day, ts):
    ev = None
    for item_id in checkin.MUST_IDS:
        ev = checkin.build_toggle_event(events, reg, day, item_id, True,
                                        ts=ts)
        events.append(ev)
    return ev


def test_toggle_records_the_week_bonus():
    reg = _defaults()
    events = [_habit_all((date(2026, 3, 1) + timedelta(days=i)).isoformat())
              for i in range(6)]
    day = date(2026, 3, 7)
    ev = _complete_toggle(events, reg, day, "2026-03-07T20:00:00")
    assert ev["achieved"] is True
    assert ev["bonus"] == 3
    assert checkin.day_status(events, day, 5, reg)["bonus"] == 3


def test_toggle_records_the_next_day_accrual():
    reg = _defaults()
    events = [_habit_all((date(2026, 3, 1) + timedelta(days=i)).isoformat())
              for i in range(7)]
    day = date(2026, 3, 8)
    ev = _complete_toggle(events, reg, day, "2026-03-08T20:00:00")
    assert ev["bonus"] == 4


def test_partial_day_resets_the_streak_bonus():
    reg = _defaults()
    events = [_habit_all((date(2026, 3, 1) + timedelta(days=i)).isoformat())
              for i in range(6)]
    events.append(make_habit(["bp_am_pm"], items=_all_ids(reg),
                             achieved=False, score=3, bonus=0,
                             ts="2026-03-07T12:00:00"))
    day = date(2026, 3, 8)
    ev = _complete_toggle(events, reg, day, "2026-03-08T20:00:00")
    assert ev["achieved"] is True
    assert ev["bonus"] == 0


def test_recorded_bonus_wins_over_derivation():
    reg = _defaults()
    events = [make_habit(checkin.MUST_IDS, items=_all_ids(reg),
                         achieved=True, bonus=99,
                         ts="2026-03-02T22:00:00")]
    assert checkin.day_status(
        events, date(2026, 3, 2), 5, reg)["bonus"] == 99
    assert checkin.history_days(
        events, date(2026, 3, 2), 5, reg)[-1]["bonus"] == 99


def test_legacy_bonus_is_derived_from_the_streak():
    reg = _defaults()
    events = [_habit_all((date(2026, 3, 1) + timedelta(days=i)).isoformat())
              for i in range(7)]
    assert checkin.day_status(events, date(2026, 3, 7), 5, reg)["bonus"] == 3
    days = checkin.history_days(events, date(2026, 3, 7), 5, reg)
    assert [d["bonus"] for d in days] == [0, 0, 0, 0, 0, 0, 3]


def test_history_bonus_zero_fills_and_resets():
    reg = _defaults()
    events = [_habit_all((date(2026, 3, 1) + timedelta(days=i)).isoformat())
              for i in range(7)]
    events.append(_habit_all("2026-03-09"))
    days = checkin.history_days(events, date(2026, 3, 9), 5, reg)
    by = {d["date"]: d for d in days}
    assert by["2026-03-07"]["bonus"] == 3
    assert by["2026-03-08"]["bonus"] == 0
    assert by["2026-03-09"]["bonus"] == 0


def test_streak_bonus_defaults_and_validation(tmpdir):
    path = str(tmpdir.join("config.json"))
    assert registry.load_streak_bonus(path) == checkin.DEFAULT_STREAK_BONUS
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"checkin_streak_bonus": {"a1": 10, "a2": -1,
                                            "a3": "x", "a4": True}}, fh)
    assert registry.load_streak_bonus(path) == {
        "a1": 10, "a2": 6, "a3": 12, "a4": 24, "a5": 48, "a6": 8, "a7": 60}


def test_note_for_day_latest_wins():
    events = [
        make_note("第一天", ts="2026-03-05T08:00:00"),
        make_note("改一下", ts="2026-03-05T09:00:00"),
        make_note("次日", ts="2026-03-06T08:00:00"),
    ]
    assert checkin.note_for_day(events, date(2026, 3, 5), 5) == "改一下"
    assert checkin.note_for_day(events, date(2026, 3, 6), 5) == "次日"
    assert checkin.note_for_day(events, date(2026, 3, 7), 5) == ""


def test_note_empty_latest_clears_the_day():
    events = [
        make_note("旧备注", ts="2026-03-05T08:00:00"),
        make_note("", ts="2026-03-05T09:00:00"),
    ]
    assert checkin.note_for_day(events, date(2026, 3, 5), 5) == ""


def test_note_follows_the_bio_day_start():
    events = [make_note("凌晨写的", ts="2026-03-06T03:00:00")]
    assert checkin.note_for_day(events, date(2026, 3, 5), 5) == "凌晨写的"
    assert checkin.note_for_day(events, date(2026, 3, 6), 5) == ""


def test_note_event_validation():
    ev = make_note("  多行\n备注  ", ts="2026-03-05T08:00:00")
    assert ev["type"] == "note"
    assert ev["text"] == "多行\n备注"
    validate_event(ev)
    with pytest.raises(ValueError):
        make_note("x" * 201)
    with pytest.raises(ValueError):
        make_note(5)
    with pytest.raises(ValueError):
        validate_event({"schema": 1, "id": "n1", "ts": "2026-03-05T08:00:00",
                        "type": "note", "text": 5})
