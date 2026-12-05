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
    _write_lines(path, [{"schema": 2, "id": "x", "ts": "2026-01-01T00:00:00",
                         "type": "reading", "arm": "L", "sys": 120, "dia": 80}])
    result = logstore.read_log(path)
    assert result.readonly is True
    assert result.max_schema == 2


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
