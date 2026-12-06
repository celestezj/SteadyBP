"""Daily check-in catalog, per-day completion, achievement and streak.

``CHECKIN_ITEMS`` is only the default seed. ``checkin_item`` events add or
remove items; replaying them over the seed yields the current catalog, so the
catalog can change without rewriting the append-only log.
"""

import calendar as _calendar
from datetime import date, timedelta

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
MUST_IDS = [item["id"] for item in CHECKIN_ITEMS if item["group"] == "must"]
DAILY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "daily"]
WEEKLY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "weekly"]
VALID_IDS = set(item["id"] for item in CHECKIN_ITEMS)


def _freq_for(group):
    return "weekly" if group == "weekly" else "daily"


def catalog(events):
    """Replay ``checkin_item`` events over the default seed.

    Ordering is ``(ts, file order)``, so at equal timestamps the later line
    wins. Malformed or unknown events are skipped, never fatal.
    """
    items = [dict(it) for it in CHECKIN_ITEMS]
    by_id = {it["id"]: it for it in items}
    changes = []
    for idx, ev in enumerate(events):
        if ev.get("type") != "checkin_item":
            continue
        try:
            when = parse_ts(ev.get("ts"))
        except (ValueError, TypeError):
            continue
        changes.append((when, idx, ev))
    changes.sort(key=lambda entry: (entry[0], entry[1]))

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
            item = {"id": item_id, "label": label, "group": group,
                    "freq": _freq_for(group)}
            items.append(item)
            by_id[item_id] = item
    return items


def items(events):
    groups = {group: [] for group in GROUPS}
    for item in catalog(events):
        groups[item["group"]].append(item)
    return groups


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


def done_for_day(events, day, start_hour=5, catalog_items=None):
    items_now = catalog_items if catalog_items is not None else catalog(events)
    valid = set(it["id"] for it in items_now)
    ev = _habit_days(events, start_hour).get(day)
    return (set(ev.get("done", [])) & valid) if ev else set()


def _must_ids(items_now):
    return [it["id"] for it in items_now if it["group"] == "must"]


def is_achieved(events, day, start_hour=5):
    items_now = catalog(events)
    must = _must_ids(items_now)
    done = done_for_day(events, day, start_hour, items_now)
    return bool(must) and all(mid in done for mid in must)


def streak(events, today, start_hour=5):
    items_now = catalog(events)
    must = _must_ids(items_now)
    if not must:
        return 0
    valid = set(it["id"] for it in items_now)
    latest = _habit_days(events, start_hour)
    count = 0
    day = today
    while True:
        ev = latest.get(day)
        done = (set(ev.get("done", [])) & valid) if ev else set()
        if all(mid in done for mid in must):
            count += 1
            day = day - timedelta(days=1)
        else:
            break
    return count


def build_toggle_event(events, day, item_id, done, start_hour=5, ts=None):
    """Compute the new habit event for a toggle (append-only).

    Stale ids from removed catalog entries are pruned from the snapshot.
    """
    items_now = catalog(events)
    if item_id not in set(it["id"] for it in items_now):
        raise ValueError("unknown check-in item %r" % item_id)
    current = done_for_day(events, day, start_hour, items_now)
    if done:
        current.add(item_id)
    else:
        current.discard(item_id)
    from app.core.events import make_habit
    return make_habit(sorted(current), ts=ts)


def day_status(events, day, start_hour=5):
    items_now = catalog(events)
    done = done_for_day(events, day, start_hour, items_now)
    must = _must_ids(items_now)
    groups = {group: [] for group in GROUPS}
    for item in items_now:
        groups[item["group"]].append({
            "id": item["id"], "label": item["label"],
            "freq": item["freq"], "done": item["id"] in done,
        })
    return {
        "date": day.isoformat(),
        "done": sorted(done),
        "achieved": bool(must) and all(mid in done for mid in must),
        "streak": streak(events, day, start_hour),
        "groups": groups,
    }


def _week_days(day):
    start = day - timedelta(days=day.weekday())
    return [start + timedelta(days=i) for i in range(7)]


def weekly_status(events, day, start_hour=5):
    items_now = catalog(events)
    valid = set(it["id"] for it in items_now)
    latest = _habit_days(events, start_hour)
    done_union = set()
    for d in _week_days(day):
        ev = latest.get(d)
        if ev:
            done_union |= set(ev.get("done", [])) & valid
    return {
        "week_start": _week_days(day)[0].isoformat(),
        "items": [
            {"id": it["id"], "label": it["label"],
             "done": it["id"] in done_union}
            for it in items_now if it["freq"] == "weekly"
        ],
    }


def calendar_days(events, year, month, start_hour=5):
    """Checked days (done non-empty) in a month, for the calendar."""
    items_now = catalog(events)
    valid = set(it["id"] for it in items_now)
    must = _must_ids(items_now)
    latest = _habit_days(events, start_hour)
    out = []
    for day_num in range(1, _calendar.monthrange(year, month)[1] + 1):
        day = date(year, month, day_num)
        ev = latest.get(day)
        done = (set(ev.get("done", [])) & valid) if ev else set()
        if not done:
            continue
        out.append({
            "date": day.isoformat(),
            "done_count": len(done),
            "achieved": bool(must) and all(mid in done for mid in must),
        })
    return out
