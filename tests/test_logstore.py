import json
import os

import pytest

from app.core import logstore
from app.core import events


def _write_lines(path, evts):
    with open(path, "w", encoding="utf-8") as fh:
        for ev in evts:
            fh.write(json.dumps(ev) + "\n")


def test_append_preserves_existing(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    a = events.make_reading("L", 120, 80)
    b = events.make_reading("R", 125, 82)
    logstore.append_event(path, a)
    logstore.append_event(path, b)
    raw = logstore.read_raw(path)
    assert [e["id"] for e in raw] == [a["id"], b["id"]]


def test_reading_without_hr_ok():
    ev = events.make_reading("L", 131, 94)
    assert "hr" not in ev
    assert ev["type"] == "reading"


def test_reading_missing_required_raises():
    with pytest.raises(ValueError):
        events.make_reading("X", 120, 80)
    with pytest.raises(ValueError):
        events.make_body()


def test_body_requires_weight_or_waist():
    ev = events.make_body(waist=88)
    assert ev["waist"] == 88
    with pytest.raises(ValueError):
        events.make_body()


def test_write_uses_current_schema():
    ev = events.make_reading("L", 120, 80)
    assert ev["schema"] == events.CURRENT_SCHEMA


def test_high_schema_readonly(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    _write_lines(path, [{"schema": events.CURRENT_SCHEMA + 1, "id": "x",
                         "ts": "2026-01-01T00:00:00", "type": "reading",
                         "arm": "L", "sys": 120, "dia": 80}])
    result = logstore.read_log(path)
    assert result.readonly is True
    assert result.max_schema == events.CURRENT_SCHEMA + 1


def test_low_schema_migrated(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    _write_lines(path, [{"schema": 0, "id": "x", "ts": "2026-01-01T00:00:00",
                         "type": "reading", "arm": "L", "sys": 120, "dia": 80}])
    result = logstore.read_log(path)
    assert result.readonly is False
    assert result.events[0]["schema"] == events.CURRENT_SCHEMA


def test_no_derived_fields():
    forbidden = {"mean", "avg", "trend", "ratio", "pct", "cluster", "period"}
    for ev in (events.make_reading("L", 120, 80),
               events.make_habit(["aerobic30"]),
               events.make_body(weight=70)):
        assert not (set(ev.keys()) & forbidden)


def test_forward_compat_read_and_merge(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    future = {"schema": 1, "id": "u1", "ts": "2026-01-01T00:00:00",
              "type": "future_widget", "payload": {"a": 1}}
    reading_extra = {"schema": 1, "id": "r1", "ts": "2026-01-02T07:00:00",
                     "type": "reading", "arm": "L", "sys": 120, "dia": 80,
                     "unknown_field": "keep-me"}
    _write_lines(path, [future, reading_extra])

    result = logstore.read_log(path)  # must not raise
    by_id = {e["id"]: e for e in result.events}
    assert by_id["u1"]["payload"] == {"a": 1}
    assert by_id["r1"]["unknown_field"] == "keep-me"

    merged, conflicts = logstore.merge_by_id(result.events, [])
    assert conflicts == []
    merged_ids = {e["id"]: e for e in merged}
    assert merged_ids["u1"]["type"] == "future_widget"
    assert merged_ids["r1"]["unknown_field"] == "keep-me"


def test_merge_by_id_conflict_and_union():
    a = events.make_reading("L", 120, 80, event_id="dup")
    a2 = events.make_reading("L", 121, 81, event_id="dup")  # same id, diff content
    remote = events.make_reading("R", 130, 85, event_id="r1")
    merged, conflicts = logstore.merge_by_id([a], [a2, remote])
    assert len(conflicts) == 1
    assert conflicts[0]["id"] == "dup"
    ids = [e["id"] for e in merged]
    assert "dup" in ids and "r1" in ids


def test_retract_hides_target_but_log_stays_append_only(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    a = events.make_reading("L", 120, 80)
    b = events.make_reading("R", 125, 82)
    logstore.append_event(path, a)
    logstore.append_event(path, b)
    logstore.append_event(path, events.make_retract(a["id"]))

    result = logstore.read_log(path)
    assert [e["id"] for e in result.events] == [b["id"]]
    raw = logstore.read_raw(path)
    assert [e["id"] for e in raw] == [a["id"], b["id"], raw[2]["id"]]
    assert raw[2]["type"] == "retract"


def test_reading_range_validation():
    assert events.make_reading("L", 50, 30, hr=30)["sys"] == 50
    assert events.make_reading("L", 300, 200, hr=250)["dia"] == 200
    with pytest.raises(ValueError) as exc:
        events.make_reading("L", 10, 80)
    assert "高压数值不合法" in str(exc.value) and "50-300" in str(exc.value)
    with pytest.raises(ValueError) as exc:
        events.make_reading("L", 120, 999)
    assert "低压数值不合法" in str(exc.value) and "30-200" in str(exc.value)
    with pytest.raises(ValueError) as exc:
        events.make_reading("L", 120, 80, hr=251)
    assert "心率数值不合法" in str(exc.value) and "30-250" in str(exc.value)
    with pytest.raises(ValueError):
        events.make_reading("L", 120.5, 80)
    with pytest.raises(ValueError):
        events.make_reading("L", None, 80)


def test_body_range_validation():
    assert events.make_body(weight=76.5)["weight"] == 76.5
    assert events.make_body(waist=88)["waist"] == 88
    with pytest.raises(ValueError) as exc:
        events.make_body(weight=10)
    assert "体重数值不合法" in str(exc.value) and "20-300 kg" in str(exc.value)
    with pytest.raises(ValueError) as exc:
        events.make_body(waist=500)
    assert "腰围数值不合法" in str(exc.value) and "30-250 cm" in str(exc.value)
    with pytest.raises(ValueError) as exc:
        events.make_body()
    assert "至少填写一项" in str(exc.value)


def test_retract_requires_target(tmpdir):
    with pytest.raises(ValueError):
        events.make_retract("")
    with pytest.raises(ValueError):
        events.make_retract(None)

    ev = {"schema": 1, "id": "t1", "ts": "2026-01-01T00:00:00", "type": "retract"}
    with pytest.raises(ValueError):
        events.validate_event(ev)


def test_user_scoped_read_hides_other_users_data(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    a = events.make_reading("L", 120, 80)
    a["user"] = "alice"
    a["id"] = "a1"
    b = events.make_reading("R", 130, 90)
    b["user"] = "bob"
    b["id"] = "b1"
    legacy = events.make_reading("L", 110, 70)
    legacy["id"] = "m1"
    _write_lines(path, [a, b, legacy])

    assert [e["id"] for e in logstore.read_log(path, user="alice").events] == ["a1"]
    assert [e["id"] for e in logstore.read_log(path, user="bob").events] == ["b1"]
    # Events without a user belong to the built-in user "me".
    assert [e["id"] for e in logstore.read_log(path, user="me").events] == ["m1"]
    # Unscoped reads still see everything.
    assert len(logstore.read_log(path).events) == 3


def test_metadata_events_are_unfiltered(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    me_cat = events.make_catalog("me", [
        {"id": "x", "label": "甲", "group": "must", "deleted": False}])
    bob_cat = events.make_catalog("bob", [
        {"id": "y", "label": "乙", "group": "bonus", "deleted": False}])
    bob_user = events.make_user("bob", "爸爸")
    habit = events.make_habit([], items=["x"])
    habit["user"] = "me"
    _write_lines(path, [me_cat, bob_cat, bob_user, habit])

    # Data reads never expose roster/catalog snapshots...
    assert [e["type"] for e in logstore.read_log(path, user="me").events] == ["habit"]
    assert logstore.read_log(path, user="bob").events == []
    # ...but the metadata channel sees every user's roster/catalog.
    meta = logstore.read_meta(path)
    assert {e["type"] for e in meta} == {"catalog", "user"}
    assert {e.get("user_id") for e in meta if e["type"] == "catalog"} == {"me", "bob"}


def test_retract_applies_to_every_user_view(tmpdir):
    path = str(tmpdir.join("log.jsonl"))
    a = events.make_reading("L", 120, 80)
    a["user"] = "alice"
    a["id"] = "a1"
    tomb = events.make_retract("a1")
    _write_lines(path, [a, tomb])

    # The tombstone hides the target even though it was written without an
    # owner, i.e. as the built-in user.
    assert logstore.read_log(path, user="alice").events == []
    assert logstore.read_log(path, user="me").events == []


def test_user_and_catalog_event_validation():
    with pytest.raises(ValueError):
        events.make_user("", "爸爸")
    with pytest.raises(ValueError):
        events.make_user("u1", "   ")
    with pytest.raises(ValueError):
        events.make_user("u1", "名" * (events.USER_NAME_MAX + 1))
    with pytest.raises(ValueError):
        events.make_user("u1")
    events.validate_event(events.make_user("u1", "爸爸"))
    events.validate_event(events.make_user("u1", deleted=True))

    with pytest.raises(ValueError):
        events.make_catalog("", [])
    with pytest.raises(ValueError):
        events.make_catalog("u1", [{"id": "", "label": "x", "group": "must"}])
    cat = events.make_catalog("u1", [
        {"id": "a", "label": "甲", "group": "must", "deleted": False},
        {"id": "a", "label": "重复", "group": "bonus"}])
    # Duplicate ids collapse to the first entry.
    assert [it["id"] for it in cat["items"]] == ["a"]
    assert cat["items"][0]["deleted"] is False
