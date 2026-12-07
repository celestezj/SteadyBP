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

# Cumulative reward for consecutive achieved days; each value is independently
# overridable through ``checkin_streak_bonus`` in the project config. Month and
# year milestones are natural calendar anniversaries of the streak's first day.
DEFAULT_STREAK_BONUS = {"a1": 3, "a2": 6, "a3": 12, "a4": 24, "a5": 48,
                        "a6": 8, "a7": 60}
STREAK_BONUS_KEYS = ("a1", "a2", "a3", "a4", "a5", "a6", "a7")
WEEK_DAYS = 7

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


def note_for_day(events, day, start_hour):
    """The latest recorded note for ``day`` (empty string when none)."""
    text = ""
    latest_ts = None
    for ev in events:
        if ev.get("type") != "note":
            continue
        try:
            dt = parse_ts(ev["ts"])
        except (ValueError, KeyError):
            continue
        if bio_day(dt, start_hour) != day:
            continue
        value = ev.get("text")
        if not isinstance(value, str):
            continue
        if latest_ts is None or dt >= latest_ts:
            text = value
            latest_ts = dt
    return text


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


def _bonus_or_default(bonus_cfg):
    return bonus_cfg if isinstance(bonus_cfg, dict) else DEFAULT_STREAK_BONUS


def add_months(day, months):
    """The same calendar day ``months`` later, clamped to the month's end."""
    index = day.month - 1 + months
    year = day.year + index // 12
    month = index % 12 + 1
    last = _calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last))


def _month_award(months, cfg):
    """Bonus for reaching the ``months``-th calendar anniversary (0 if none)."""
    if months == 1:
        return cfg["a2"]
    if months == 3:
        return cfg["a3"]
    if months == 6:
        return cfg["a4"]
    award = 0
    if months >= 12:
        if months == 12:
            award += cfg["a5"]
        elif months % 12 == 0:
            award += cfg["a7"]
        if months > 12:
            award += cfg["a6"]
    return award


def _day_slope(start, day, years_done):
    """Daily accrual for ``day``: 1 plus each completed full year before it."""
    while add_months(start, 12 * (years_done + 1)) < day:
        years_done += 1
    return 1 + years_done, years_done


def streak_bonus(start, length, bonus_cfg=None):
    """Cumulative bonus for ``length`` consecutive achieved days from ``start``.

    Day 1 is ``start``. Days 1-6 earn nothing, day 7 earns A1, then every day
    adds its slope (1 in year one, 2 in year two, ...). Calendar month and year
    anniversaries add their own awards on top.
    """
    cfg = _bonus_or_default(bonus_cfg)
    if length <= 0:
        return 0
    end = start + timedelta(days=length - 1)
    bonus = 0
    if length < WEEK_DAYS:
        return 0
    bonus += cfg["a1"]
    months = 1
    while True:
        anniversary = add_months(start, months)
        if anniversary > end:
            break
        bonus += _month_award(months, cfg)
        months += 1
    years_done = 0
    for offset in range(WEEK_DAYS, length):
        day = start + timedelta(days=offset)
        slope, years_done = _day_slope(start, day, years_done)
        bonus += slope
    return bonus


def _recorded_bonus(ev):
    if ev is not None:
        recorded = ev.get("bonus")
        if isinstance(recorded, (int, float)) and not isinstance(recorded, bool):
            return recorded
    return None


def _day_bonus(entries, ev, events, day, start_hour, registry,
               bonus_cfg=None):
    """A recorded bonus wins; legacy achieved days derive it from the streak."""
    recorded = _recorded_bonus(ev)
    if recorded is not None:
        return recorded
    if not _day_achieved(entries, ev):
        return 0
    length = streak(events, day, start_hour, registry)
    if not length:
        return 0
    return streak_bonus(day - timedelta(days=length - 1), length, bonus_cfg)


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


def _prior_streak(events, day, start_hour, registry, latest):
    """Consecutive achieved days immediately before ``day``."""
    count = 0
    cursor = day - timedelta(days=1)
    while True:
        entries, ev = _day_view(events, cursor, start_hour, registry, latest)
        if ev is None or not _day_achieved(entries, ev):
            break
        count += 1
        cursor -= timedelta(days=1)
    return count


def build_toggle_event(events, registry, day, item_id, done, start_hour=5,
                       ts=None, weights=None, bonus_cfg=None):
    """Compute the new habit event for a toggle (append-only).

    ``items`` snapshots the whole active catalog so the day renders exactly
    later; ``done`` is pruned to those ids.
    """
    active = [e for e in registry if not e.get("deleted")]
    active_ids = [e["id"] for e in active]
    if item_id not in active_ids:
        raise ValueError("unknown check-in item %r" % item_id)
    latest = _habit_days(events, start_hour)
    ev = latest.get(day)
    current = (set(ev.get("done") or []) & set(active_ids)) if ev else set()
    if done:
        current.add(item_id)
    else:
        current.discard(item_id)
    achieved = _achieved(active, current)
    bonus = 0
    if achieved:
        prior = _prior_streak(events, day, start_hour, registry, latest)
        bonus = streak_bonus(day - timedelta(days=prior), prior + 1,
                             bonus_cfg)
    from app.core.events import make_habit
    return make_habit(sorted(current), items=active_ids, achieved=achieved,
                      score=_score(active, current, weights), bonus=bonus,
                      ts=ts)


def current_status(events, day, start_hour, registry, weights=None,
                   bonus_cfg=None):
    """The live checklist: deleted items are hidden, done is pruned to it."""
    active = [e for e in registry if not e.get("deleted")]
    ev = _habit_days(events, start_hour).get(day)
    done = _done_on(active, ev)
    return {
        "date": day.isoformat(),
        "done": sorted(done),
        "achieved": _day_achieved(active, ev),
        "score": _day_score(active, ev, weights),
        "bonus": _day_bonus(active, ev, events, day, start_hour, registry,
                            bonus_cfg),
        "streak": streak(events, day, start_hour, registry),
        "groups": _grouped(active, done),
    }


def day_status(events, day, start_hour, registry, weights=None,
               bonus_cfg=None):
    """A specific day as it was: uses that day's item snapshot unfiltered."""
    latest = _habit_days(events, start_hour)
    entries, ev = _day_view(events, day, start_hour, registry, latest)
    done = _done_on(entries, ev)
    return {
        "date": day.isoformat(),
        "done": sorted(done),
        "achieved": _day_achieved(entries, ev),
        "score": _day_score(entries, ev, weights),
        "bonus": _day_bonus(entries, ev, events, day, start_hour, registry,
                            bonus_cfg),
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


def history_days(events, today, start_hour, registry, weights=None,
                 bonus_cfg=None):
    """Every bio-day from the first check-in through ``today``, zero-filled.

    Missing days score 0 so the history chart is a continuous series. Future
    habit events are ignored; with no history at all the result is empty.
    Streak bonuses are replayed once in order, so long histories stay linear.
    """
    latest = _habit_days(events, start_hour)
    if not latest:
        return []
    first = min(latest)
    if first > today:
        return []
    cfg = _bonus_or_default(bonus_cfg)
    out = []
    streak_len = 0
    streak_start = None
    running_bonus = 0
    months = 1
    years_done = 0
    day = first
    while day <= today:
        ev = latest.get(day)
        if ev is None:
            score, done_count, achieved = 0, 0, False
        else:
            entries, _ev = _day_view(events, day, start_hour, registry, latest)
            score = _day_score(entries, _ev, weights)
            done_count = len(_done_on(entries, _ev))
            achieved = _day_achieved(entries, _ev)
        if not achieved:
            streak_len = 0
            streak_start = None
            running_bonus = 0
            months = 1
            years_done = 0
            bonus = 0
        else:
            if streak_len == 0:
                streak_start = day
                running_bonus = 0
                months = 1
                years_done = 0
            streak_len += 1
            if streak_len == WEEK_DAYS:
                running_bonus += cfg["a1"]
            if streak_len > WEEK_DAYS:
                while add_months(streak_start, months) == day:
                    running_bonus += _month_award(months, cfg)
                    months += 1
                slope, years_done = _day_slope(streak_start, day, years_done)
                running_bonus += slope
            bonus = running_bonus
            recorded = _recorded_bonus(ev)
            if recorded is not None:
                bonus = recorded
        out.append({
            "date": day.isoformat(),
            "score": score,
            "bonus": bonus,
            "done_count": done_count,
            "achieved": achieved,
        })
        day += timedelta(days=1)
    return out
