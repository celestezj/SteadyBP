"""Event construction and validation for the raw event log.

Three event types are defined: ``reading`` (single blood-pressure
measurement), ``habit`` (a day's check-in completion set) and ``body``
(weight / waist). Only raw facts are stored; no derived values.
"""

import uuid
from datetime import datetime

CURRENT_SCHEMA = 1

EVENT_TYPES = ("reading", "habit", "body")


def _now_ts():
    # Local naive ISO timestamp; tz offset stored separately for reference.
    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def _tz_offset():
    off = datetime.now().astimezone().utcoffset()
    if off is None:
        return "+00:00"
    total = int(off.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    return "%s%02d:%02d" % (sign, total // 3600, (total % 3600) // 60)


def _normalize_ts(ts):
    if not ts:
        return _now_ts()
    text = str(ts).strip()
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M"):
        try:
            return datetime.strptime(text, fmt).strftime("%Y-%m-%dT%H:%M:%S")
        except ValueError:
            continue
    return text


def _base_event(etype, ts=None, event_id=None):
    ts = _normalize_ts(ts)
    return {
        "schema": CURRENT_SCHEMA,
        "id": event_id or uuid.uuid4().hex,
        "ts": ts,
        "tz": _tz_offset(),
        "type": etype,
    }


def _as_int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be an integer" % name)


def make_reading(arm, sys, dia, hr=None, ts=None, event_id=None):
    if arm not in ("L", "R"):
        raise ValueError("arm must be 'L' or 'R'")
    ev = _base_event("reading", ts, event_id)
    ev["arm"] = arm
    ev["sys"] = _as_int(sys, "sys")
    ev["dia"] = _as_int(dia, "dia")
    if hr is not None:
        ev["hr"] = _as_int(hr, "hr")
    return ev


def make_habit(done, ts=None, event_id=None):
    if done is None:
        raise ValueError("habit requires a 'done' collection")
    ev = _base_event("habit", ts, event_id)
    ev["done"] = sorted(set(done))
    return ev


def make_body(weight=None, waist=None, ts=None, event_id=None):
    if weight is None and waist is None:
        raise ValueError("body requires weight or waist")
    ev = _base_event("body", ts, event_id)
    if weight is not None:
        ev["weight"] = float(weight)
    if waist is not None:
        ev["waist"] = float(waist)
    return ev


def validate_event(ev):
    """Validate a raw event dict. Raises ValueError when invalid.

    Unknown event types are accepted as long as the base envelope is valid,
    so forward-compatible events from future modules are preserved.
    """
    if not isinstance(ev, dict):
        raise ValueError("event must be an object")
    for key in ("schema", "id", "ts", "type"):
        if key not in ev:
            raise ValueError("event missing required field %r" % key)
    if not isinstance(ev["schema"], int):
        raise ValueError("schema must be an integer")
    if not isinstance(ev["id"], str) or not ev["id"]:
        raise ValueError("id must be a non-empty string")
    if not isinstance(ev["ts"], str) or not ev["ts"]:
        raise ValueError("ts must be a non-empty string")
    if not isinstance(ev["type"], str) or not ev["type"]:
        raise ValueError("type must be a non-empty string")

    etype = ev["type"]
    if etype == "reading":
        if ev.get("arm") not in ("L", "R"):
            raise ValueError("reading.arm must be 'L' or 'R'")
        _as_int(ev.get("sys"), "sys")
        _as_int(ev.get("dia"), "dia")
        if ev.get("hr") is not None:
            _as_int(ev.get("hr"), "hr")
    elif etype == "habit":
        if not isinstance(ev.get("done"), list):
            raise ValueError("habit.done must be a list")
    elif etype == "body":
        if ev.get("weight") is None and ev.get("waist") is None:
            raise ValueError("body requires weight or waist")
    # unknown types: base envelope validation is enough (forward compatible).
