"""Daily check-in catalog, per-day completion, achievement and streak.

``CHECKIN_ITEMS`` is the seed for the persistent item registry (see
``registry.py``). The registry stores every item that has ever existed, so a
day's habit event only needs item ids: ``items`` is the full snapshot of that
day's catalog and ``done`` the checked subset. Historical days therefore
render exactly as they were, even after items were added or removed later.
"""

import calendar as _calendar
from datetime import date, datetime, time, timedelta

from app.analysis.timeperiod import parse_ts, bio_day

CHECKIN_ITEMS = [
    {"id": "bp_am_pm", "label": "早晚各测一次血压", "group": "must", "freq": "daily"},
    {"id": "aerobic30", "label": "有氧 ≥ 30 分钟", "group": "must", "freq": "daily"},
    {"id": "potassium", "label": "高钾食物 ≥ 1 份", "group": "must", "freq": "daily"},
    {"id": "no_sugar_drink", "label": "含糖饮料 = 0", "group": "must", "freq": "daily"},
    {"id": "resistance", "label": "抗阻 2–3 次/周", "group": "bonus", "freq": "daily"},
    {"id": "vegetable500", "label": "蔬菜 ≥ 500g", "group": "bonus", "freq": "daily"},
    {"id": "sleep7", "label": "睡眠 ≥ 7 小时且 23:30 前入睡", "group": "bonus", "freq": "daily"},
    {"id": "stand_hourly", "label": "每坐 1 小时起身活动", "group": "bonus", "freq": "daily"},
    {"id": "breathing", "label": "睡前 5 分钟呼吸放松", "group": "bonus", "freq": "daily"},
    {"id": "measure_waist", "label": "量腰围", "group": "weekly", "freq": "weekly"},
    {"id": "weigh", "label": "称体重", "group": "weekly", "freq": "weekly"},
    {"id": "weekly_review", "label": "复盘周平均 / 最高", "group": "weekly", "freq": "weekly"},
]

GROUPS = ("must", "bonus", "weekly")

# Per-item weight by group, overridable through ``checkin_weights`` in the
# tracked project config. Must outweighs bonus, bonus outweighs weekly.
DEFAULT_WEIGHTS = {"must": 3, "bonus": 2, "weekly": 1}

MUST_IDS = [item["id"] for item in CHECKIN_ITEMS if item["group"] == "must"]
DAILY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "daily"]
WEEKLY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "weekly"]
VALID_IDS = set(item["id"] for item in CHECKIN_ITEMS)


def _freq_for(group):
    return "weekly" if group == "weekly" else "daily"


def _grouped(entries, done=None):
    groups = {group: [] for group in GROUPS}
    for entry in entries:
        groups[entry["group"]].append({
            "id": entry["id"],
            "label": entry["label"],
            "freq": _freq_for(entry["group"]),
            "done": entry["id"] in done if done is not None else False,
        })
    return groups


def items(entries):
    """Current checklist groups: deleted entries never surface here."""
    return _grouped([e for e in entries if not e.get("deleted")])


def _habit_days(events, start_hour):
    """Map bio-day -> latest habit event (by ts)."""
    latest = {}
    latest_ts = {}
    for ev in events:
        if ev.get("type") != "habit":
            continue
        try:
            dt = parse_ts(ev["ts"])
        except (ValueError, KeyError):
            continue
        day = bio_day(dt, start_hour)
        if day not in latest or dt >= latest_ts[day]:
            latest[day] = ev
            latest_ts[day] = dt
    return latest


def _legacy_catalog(events, day, start_hour):
    """Replay ``checkin_item`` events that ended before ``day``'s bio-day.

    Only needed for habit events written before daily snapshots existed.
    """
    items = [dict(it) for it in CHECKIN_ITEMS]
    cutoff = datetime.combine(day + timedelta(days=1), time(hour=start_hour))
    changes = []
    for idx, ev in enumerate(events):
        if ev.get("type") != "checkin_item":
            continue
        try:
            when = parse_ts(ev.get("ts"))
        except (ValueError, TypeError):
            continue
        if when >= cutoff:
            continue
        changes.append((when, idx, ev))
    changes.sort(key=lambda entry: (entry[0], entry[1]))

    by_id = {it["id"]: it for it in items}
    for _when, _idx, ev in changes:
        op = ev.get("op")
        item_id = ev.get("item_id")
        if not isinstance(item_id, str) or not item_id:
            continue
        if op == "remove":
            if item_id in by_id:
                by_id.pop(item_id, None)
                items = [it for it in items if it["id"] != item_id]
        elif op == "add":
            group = ev.get("group")
            label = ev.get("label")
            if group not in GROUPS or not isinstance(label, str):
                continue
            label = label.strip()
            if not label or item_id in by_id:
                continue
            item = {"id": item_id, "label": label, "group": group}
            items.append(item)
            by_id[item_id] = item
    return items


def _resolve(ids, registry_by_id, legacy_by_id):
    out = []
    for item_id in ids:
        entry = registry_by_id.get(item_id)
        if entry is None and legacy_by_id:
            entry = legacy_by_id.get(item_id)
        if entry is None:
            # Written by a device whose config had not synced yet: keep the id
            # visible rather than silently dropping the day's data.
            entry = {"id": item_id, "label": item_id, "group": "bonus"}
        out.append({"id": item_id, "label": entry["label"],
                    "group": entry["group"]})
    return out


def _day_view(events, day, start_hour, registry, latest):
    """(entries, habit event) describing the catalog as of ``day``.

    Habit events carry their own ``items`` snapshot. Legacy events (written
    before snapshots existed) are reconstructed by replaying catalog events.
    """
    ev = latest.get(day)
    registry_by_id = {e["id"]: e for e in registry}
    if ev is not None and isinstance(ev.get("items"), list):
        ids = []
        seen = set()
        for item_id in ev["items"]:
            if isinstance(item_id, str) and item_id and item_id not in seen:
                seen.add(item_id)
                ids.append(item_id)
        return _resolve(ids, registry_by_id, None), ev
    legacy = _legacy_catalog(events, day, start_hour)
    legacy_by_id = {it["id"]: it for it in legacy}
    return _resolve([it["id"] for it in legacy], registry_by_id,
                    legacy_by_id), ev


def _done_on(entries, ev):
    if ev is None:
        return set()
    ids = set(e["id"] for e in entries)
    return set(ev.get("done") or []) & ids


def _must_ids(entries):
    return [e["id"] for e in entries if e["group"] == "must"]


def _achieved(entries, done):
    must = _must_ids(entries)
    return bool(must) and all(mid in done for mid in must)


def _day_achieved(entries, ev):
    """Recorded achievement wins; events written before it existed derive."""
    if ev is not None and isinstance(ev.get("achieved"), bool):
        return ev["achieved"]
    return _achieved(entries, _done_on(entries, ev))


def _weights_or_default(weights):
    return weights if isinstance(weights, dict) else DEFAULT_WEIGHTS


def _score(entries, done, weights=None):
    """Weighted sum of the done items, using each item's group weight."""
    w = _weights_or_default(weights)
    by_id = {e["id"]: w.get(e["group"], 0) for e in entries}
    return sum(by_id.get(item_id, 0) for item_id in done)


def _day_score(entries, ev, weights=None):
    """A recorded score wins; legacy events derive it from that day's items."""
    if ev is not None:
        recorded = ev.get("score")
        if isinstance(recorded, (int, float)) and not isinstance(recorded, bool):
            return recorded
    return _score(entries, _done_on(entries, ev), weights)


def day_entries(events, day, start_hour, registry):
    latest = _habit_days(events, start_hour)
    return _day_view(events, day, start_hour, registry, latest)[0]


def done_for_day(events, day, start_hour, registry):
    latest = _habit_days(events, start_hour)
    entries, ev = _day_view(events, day, start_hour, registry, latest)
    return _done_on(entries, ev)


def is_achieved(events, day, start_hour, registry):
    latest = _habit_days(events, start_hour)
    entries, ev = _day_view(events, day, start_hour, registry, latest)
    return _day_achieved(entries, ev)


def streak(events, today, start_hour, registry):
    latest = _habit_days(events, start_hour)
    count = 0
    day = today
    while True:
        entries, ev = _day_view(events, day, start_hour, registry, latest)
        if ev is None:
            break
        if _day_achieved(entries, ev):
            count += 1
            day = day - timedelta(days=1)
        else:
            break
    return count


def build_toggle_event(events, registry, day, item_id, done, start_hour=5,
                       ts=None, weights=None):
    """Compute the new habit event for a toggle (append-only).

    ``items`` snapshots the whole active catalog so the day renders exactly
    later; ``done`` is pruned to those ids.
    """
    active = [e for e in registry if not e.get("deleted")]
    active_ids = [e["id"] for e in active]
    if item_id not in active_ids:
        raise ValueError("unknown check-in item %r" % item_id)
    ev = _habit_days(events, start_hour).get(day)
    current = (set(ev.get("done") or []) & set(active_ids)) if ev else set()
    if done:
        current.add(item_id)
    else:
        current.discard(item_id)
    from app.core.events import make_habit
    return make_habit(sorted(current), items=active_ids,
                      achieved=_achieved(active, current),
                      score=_score(active, current, weights), ts=ts)


def current_status(events, day, start_hour, registry, weights=None):
    """The live checklist: deleted items are hidden, done is pruned to it."""
    active = [e for e in registry if not e.get("deleted")]
    ev = _habit_days(events, start_hour).get(day)
    done = _done_on(active, ev)
    return {
        "date": day.isoformat(),
        "done": sorted(done),
        "achieved": _day_achieved(active, ev),
        "score": _day_score(active, ev, weights),
        "streak": streak(events, day, start_hour, registry),
        "groups": _grouped(active, done),
    }


def day_status(events, day, start_hour, registry, weights=None):
    """A specific day as it was: uses that day's item snapshot unfiltered."""
    latest = _habit_days(events, start_hour)
    entries, ev = _day_view(events, day, start_hour, registry, latest)
    done = _done_on(entries, ev)
    return {
        "date": day.isoformat(),
        "done": sorted(done),
        "achieved": _day_achieved(entries, ev),
        "score": _day_score(entries, ev, weights),
        "streak": streak(events, day, start_hour, registry),
        "groups": _grouped(entries, done),
    }


def _week_days(day):
    start = day - timedelta(days=day.weekday())
    return [start + timedelta(days=i) for i in range(7)]


def weekly_status(events, day, start_hour, registry):
    active = [e for e in registry
              if not e.get("deleted") and e["group"] == "weekly"]
    valid = set(e["id"] for e in active)
    latest = _habit_days(events, start_hour)
    done_union = set()
    for d in _week_days(day):
        ev = latest.get(d)
        if ev:
            done_union |= set(ev.get("done") or []) & valid
    return {
        "week_start": _week_days(day)[0].isoformat(),
        "items": [
            {"id": e["id"], "label": e["label"], "done": e["id"] in done_union}
            for e in active
        ],
    }


def calendar_days(events, year, month, start_hour, registry):
    """Checked days (done non-empty) in a month, for the calendar."""
    latest = _habit_days(events, start_hour)
    out = []
    for day_num in range(1, _calendar.monthrange(year, month)[1] + 1):
        day = date(year, month, day_num)
        ev = latest.get(day)
        if ev is None:
            continue
        entries, _ev = _day_view(events, day, start_hour, registry, latest)
        done = _done_on(entries, _ev)
        if not done:
            continue
        out.append({
            "date": day.isoformat(),
            "done_count": len(done),
            "achieved": _day_achieved(entries, _ev),
        })
    return out


def history_days(events, today, start_hour, registry, weights=None):
    """Every bio-day from the first check-in through ``today``, zero-filled.

    Missing days score 0 so the history chart is a continuous series. Future
    habit events are ignored; with no history at all the result is empty.
    """
    latest = _habit_days(events, start_hour)
    if not latest:
        return []
    start = min(latest)
    if start > today:
        return []
    out = []
    day = start
    while day <= today:
        ev = latest.get(day)
        if ev is None:
            out.append({"date": day.isoformat(), "score": 0,
                        "done_count": 0, "achieved": False})
        else:
            entries, _ev = _day_view(events, day, start_hour, registry, latest)
            out.append({
                "date": day.isoformat(),
                "score": _day_score(entries, _ev, weights),
                "done_count": len(_done_on(entries, _ev)),
                "achieved": _day_achieved(entries, _ev),
            })
        day += timedelta(days=1)
    return out
