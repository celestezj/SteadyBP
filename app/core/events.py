"""Event construction and validation for the raw event log.

Eight event types are defined: ``reading`` (single blood-pressure
measurement), ``habit`` (a day's check-in snapshot: ``items`` catalog ids, the
``done`` subset, the recorded ``achieved`` flag, the weighted ``score`` and
the streak ``bonus``), ``checkin_item`` (legacy add/remove of a check-in item,
still read to reconstruct pre-snapshot days), ``body`` (weight / waist),
``note`` (a free-form daily note), ``retract`` (tombstone naming the ``id`` of
an event to hide), ``user`` (roster create/rename/soft-delete) and ``catalog``
(one user's full check-in catalog snapshot). Only raw facts are stored; no
derived values.

Every event may carry an optional ``user`` attribution (a ``user_id``). Events
without it belong to the built-in default user ``me`` ("我"). Data events are
isolated per user; ``user`` and ``catalog`` are global roster/catalog metadata.
"""

import math
import uuid
from datetime import datetime

CURRENT_SCHEMA = 2

DEFAULT_USER = "me"
DEFAULT_USER_NAME = "我"
USER_NAME_MAX = 20

EVENT_TYPES = ("reading", "habit", "checkin_item", "body", "note", "retract",
               "user", "catalog")

# Events attributable to a user and therefore filtered per current user.
DATA_EVENT_TYPES = ("reading", "habit", "body", "note")
# Global metadata: roster and per-user catalogs (plus the legacy per-item
# catalog change events). Never filtered by the current user when deriving
# the roster or a user's catalog.
META_EVENT_TYPES = ("user", "catalog", "checkin_item")

CHECKIN_GROUPS = ("must", "bonus", "weekly")

NOTE_MAX_LENGTH = 200

# Plausibility bounds (inclusive). Shared wording with the frontend so a
# rejected value always reports the same range.
READING_LIMITS = {
    "sys": ("高压", 50, 300, "mmHg"),
    "dia": ("低压", 30, 200, "mmHg"),
    "hr": ("心率", 30, 250, "bpm"),
}
BODY_LIMITS = {
    "weight": ("体重", 20, 300, "kg"),
    "waist": ("腰围", 30, 250, "cm"),
}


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


def event_user(ev):
    """The event's owning user_id; an absent or blank ``user`` means ``me``."""
    user = ev.get("user")
    if isinstance(user, str) and user:
        return user
    return DEFAULT_USER


def _user_name(name):
    if not isinstance(name, str):
        raise ValueError("user.name must be a string")
    text = name.strip()
    if not text:
        raise ValueError("用户名不能为空")
    if len(text) > USER_NAME_MAX:
        raise ValueError("用户名最多 %d 个字符" % USER_NAME_MAX)
    return text


def _catalog_group(group):
    if group not in CHECKIN_GROUPS:
        raise ValueError("catalog item group must be must/bonus/weekly")
    return group


def _catalog_items(items):
    """Normalize a catalog snapshot to id/label/group/deleted, ids unique."""
    if not isinstance(items, list):
        raise ValueError("catalog.items must be a list")
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, dict):
            raise ValueError("catalog item must be an object")
        item_id = item.get("id")
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("catalog item id must be a non-empty string")
        if item_id in seen:
            continue
        seen.add(item_id)
        out.append({
            "id": item_id,
            "label": _checkin_label(item.get("label")),
            "group": _catalog_group(item.get("group")),
            "deleted": bool(item.get("deleted", False)),
        })
    return out


def _as_int(value, name):
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError("%s must be an integer" % name)


def _range_error(label, low, high, unit):
    return ValueError("%s数值不合法，合法范围 %s-%s%s" % (
        label, ("%g" % low), ("%g" % high), (" " + unit) if unit else ""))


def _checked_int(value, limits):
    label, low, high, unit = limits
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise _range_error(label, low, high, unit)
    # int() would truncate a float like 120.5; reject it instead.
    if isinstance(value, float) and value != n:
        raise _range_error(label, low, high, unit)
    if n < low or n > high:
        raise _range_error(label, low, high, unit)
    return n


def _checked_float(value, limits):
    label, low, high, unit = limits
    try:
        n = float(value)
    except (TypeError, ValueError):
        raise _range_error(label, low, high, unit)
    if not math.isfinite(n) or n < low or n > high:
        raise _range_error(label, low, high, unit)
    return n


def make_reading(arm, sys, dia, hr=None, ts=None, event_id=None):
    if arm not in ("L", "R"):
        raise ValueError("arm must be 'L' or 'R'")
    ev = _base_event("reading", ts, event_id)
    ev["arm"] = arm
    ev["sys"] = _checked_int(sys, READING_LIMITS["sys"])
    ev["dia"] = _checked_int(dia, READING_LIMITS["dia"])
    if hr is not None:
        ev["hr"] = _checked_int(hr, READING_LIMITS["hr"])
    return ev


def make_habit(done, items=None, achieved=None, score=None, bonus=None,
               ts=None, event_id=None):
    """``items`` is the full catalog snapshot for the day (ids, in order).

    ``achieved`` records whether all of that day's must items were done at
    write time, ``score`` the weighted sum of the done items and ``bonus`` the
    accumulated streak reward, so past results cannot drift when the catalog,
    the weights or the bonus rules change later.
    """
    if done is None:
        raise ValueError("habit requires a 'done' collection")
    ev = _base_event("habit", ts, event_id)
    ev["done"] = sorted(set(done))
    if items is not None:
        ordered = []
        seen = set()
        for item_id in items:
            if not isinstance(item_id, str) or not item_id:
                raise ValueError("habit.items must contain non-empty strings")
            if item_id not in seen:
                seen.add(item_id)
                ordered.append(item_id)
        ev["items"] = ordered
    if achieved is not None:
        if not isinstance(achieved, bool):
            raise ValueError("habit.achieved must be a boolean")
        ev["achieved"] = achieved
    if score is not None:
        if isinstance(score, bool) or not isinstance(score, (int, float)) \
                or score < 0:
            raise ValueError("habit.score must be a non-negative number")
        ev["score"] = score
    if bonus is not None:
        if isinstance(bonus, bool) or not isinstance(bonus, (int, float)) \
                or bonus < 0:
            raise ValueError("habit.bonus must be a non-negative number")
        ev["bonus"] = bonus
    return ev


def _checkin_label(label):
    text = label.strip() if isinstance(label, str) else ""
    if not text:
        raise ValueError("checkin_item.label must be a non-empty string")
    if len(text) > 40:
        raise ValueError("checkin_item.label must be at most 40 characters")
    return text


def make_checkin_item(op, item_id, label=None, group=None, ts=None,
                      event_id=None):
    """Add or remove a check-in item (append-only catalog change)."""
    if op not in ("add", "remove"):
        raise ValueError("checkin_item.op must be 'add' or 'remove'")
    if not isinstance(item_id, str) or not item_id:
        raise ValueError("checkin_item.item_id must be a non-empty string")
    ev = _base_event("checkin_item", ts, event_id)
    ev["op"] = op
    ev["item_id"] = item_id
    if op == "add":
        if group not in CHECKIN_GROUPS:
            raise ValueError("checkin_item.group must be must/bonus/weekly")
        ev["label"] = _checkin_label(label)
        ev["group"] = group
    return ev


def make_body(weight=None, waist=None, ts=None, event_id=None):
    if weight is None and waist is None:
        raise ValueError("体重、腰围至少填写一项")
    ev = _base_event("body", ts, event_id)
    if weight is not None:
        ev["weight"] = _checked_float(weight, BODY_LIMITS["weight"])
    if waist is not None:
        ev["waist"] = _checked_float(waist, BODY_LIMITS["waist"])
    return ev


def make_note(text, ts=None, event_id=None):
    """A day's free-form note; the latest note of a day wins. Empty clears."""
    if not isinstance(text, str):
        raise ValueError("note.text must be a string")
    text = text.strip()
    if len(text) > NOTE_MAX_LENGTH:
        raise ValueError("note.text must be at most %d characters"
                         % NOTE_MAX_LENGTH)
    ev = _base_event("note", ts, event_id)
    ev["text"] = text
    return ev


def make_retract(target, ts=None, event_id=None):
    """Tombstone for ``target``: readers hide that event, the log stays append-only."""
    if not isinstance(target, str) or not target:
        raise ValueError("retract target must be a non-empty string")
    ev = _base_event("retract", ts, event_id)
    ev["target"] = target
    return ev


def make_user(user_id, name=None, deleted=None, ts=None, event_id=None):
    """A roster change: create/rename (with ``name``) or soft-delete."""
    if not isinstance(user_id, str) or not user_id:
        raise ValueError("user.user_id must be a non-empty string")
    if name is None and deleted is None:
        raise ValueError("user requires a name or deleted flag")
    ev = _base_event("user", ts, event_id)
    ev["user_id"] = user_id
    if name is not None:
        ev["name"] = _user_name(name)
    if deleted is not None:
        if not isinstance(deleted, bool):
            raise ValueError("user.deleted must be a boolean")
        ev["deleted"] = deleted
    return ev


def make_catalog(user_id, items, ts=None, event_id=None):
    """A user's full check-in catalog snapshot (deleted items kept as tombstones)."""
    if not isinstance(user_id, str) or not user_id:
        raise ValueError("catalog.user_id must be a non-empty string")
    ev = _base_event("catalog", ts, event_id)
    ev["user_id"] = user_id
    ev["items"] = _catalog_items(items)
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
    if "user" in ev and (not isinstance(ev["user"], str) or not ev["user"]):
        raise ValueError("user must be a non-empty string")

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
        if "items" in ev:
            if not isinstance(ev.get("items"), list):
                raise ValueError("habit.items must be a list")
            for item_id in ev["items"]:
                if not isinstance(item_id, str) or not item_id:
                    raise ValueError(
                        "habit.items must contain non-empty strings")
        if "achieved" in ev and not isinstance(ev.get("achieved"), bool):
            raise ValueError("habit.achieved must be a boolean")
        if "score" in ev:
            score = ev.get("score")
            if isinstance(score, bool) or not isinstance(score, (int, float)) \
                    or score < 0:
                raise ValueError("habit.score must be a non-negative number")
        if "bonus" in ev:
            bonus = ev.get("bonus")
            if isinstance(bonus, bool) or not isinstance(bonus, (int, float)) \
                    or bonus < 0:
                raise ValueError("habit.bonus must be a non-negative number")
    elif etype == "checkin_item":
        op = ev.get("op")
        if op not in ("add", "remove"):
            raise ValueError("checkin_item.op must be 'add' or 'remove'")
        if not isinstance(ev.get("item_id"), str) or not ev["item_id"]:
            raise ValueError("checkin_item.item_id must be a non-empty string")
        if op == "add":
            if ev.get("group") not in CHECKIN_GROUPS:
                raise ValueError(
                    "checkin_item.group must be must/bonus/weekly")
            _checkin_label(ev.get("label"))
    elif etype == "body":
        if ev.get("weight") is None and ev.get("waist") is None:
            raise ValueError("body requires weight or waist")
    elif etype == "note":
        text = ev.get("text")
        if not isinstance(text, str):
            raise ValueError("note.text must be a string")
        if len(text) > NOTE_MAX_LENGTH:
            raise ValueError("note.text must be at most %d characters"
                             % NOTE_MAX_LENGTH)
    elif etype == "retract":
        if not isinstance(ev.get("target"), str) or not ev["target"]:
            raise ValueError("retract.target must be a non-empty string")
    elif etype == "user":
        if not isinstance(ev.get("user_id"), str) or not ev["user_id"]:
            raise ValueError("user.user_id must be a non-empty string")
        if "name" in ev:
            _user_name(ev.get("name"))
        if "deleted" in ev and not isinstance(ev.get("deleted"), bool):
            raise ValueError("user.deleted must be a boolean")
        if "name" not in ev and "deleted" not in ev:
            raise ValueError("user requires a name or deleted flag")
    elif etype == "catalog":
        if not isinstance(ev.get("user_id"), str) or not ev["user_id"]:
            raise ValueError("catalog.user_id must be a non-empty string")
        _catalog_items(ev.get("items"))
    # unknown types: base envelope validation is enough (forward compatible).
