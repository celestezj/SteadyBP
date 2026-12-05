"""Daily check-in rules: 12 items, achievement (完成必做4项), streak, targets."""

from datetime import timedelta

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

MUST_IDS = [item["id"] for item in CHECKIN_ITEMS if item["group"] == "must"]
DAILY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "daily"]
WEEKLY_IDS = [item["id"] for item in CHECKIN_ITEMS if item["freq"] == "weekly"]
VALID_IDS = set(item["id"] for item in CHECKIN_ITEMS)


def items():
    groups = {"must": [], "bonus": [], "weekly": []}
    for item in CHECKIN_ITEMS:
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


def done_for_day(events, day, start_hour=5):
    latest = _habit_days(events, start_hour)
    ev = latest.get(day)
    return set(ev.get("done", [])) if ev else set()


def is_achieved(events, day, start_hour=5):
    done = done_for_day(events, day, start_hour)
    return all(mid in done for mid in MUST_IDS)


def streak(events, today, start_hour=5):
    latest = _habit_days(events, start_hour)
    count = 0
    day = today
    while True:
        ev = latest.get(day)
        done = set(ev.get("done", [])) if ev else set()
        if all(mid in done for mid in MUST_IDS):
            count += 1
            day = day - timedelta(days=1)
        else:
            break
    return count


def build_toggle_event(events, day, item_id, done, start_hour=5, ts=None):
    """Compute the new habit event for a toggle (append-only)."""
    if item_id not in VALID_IDS:
        raise ValueError("unknown check-in item %r" % item_id)
    current = done_for_day(events, day, start_hour)
    if done:
        current.add(item_id)
    else:
        current.discard(item_id)
    from app.core.events import make_habit
    return make_habit(sorted(current), ts=ts)


def day_status(events, day, start_hour=5):
    done = done_for_day(events, day, start_hour)
    result = {"date": day.isoformat(), "done": sorted(done),
              "achieved": all(mid in done for mid in MUST_IDS),
              "streak": streak(events, day, start_hour), "groups": {}}
    for group, group_items in items().items():
        result["groups"][group] = [
            {"id": it["id"], "label": it["label"], "freq": it["freq"],
             "done": it["id"] in done}
            for it in group_items
        ]
    return result


def _week_days(day):
    start = day - timedelta(days=day.weekday())
    return [start + timedelta(days=i) for i in range(7)]


def weekly_status(events, day, start_hour=5):
    latest = _habit_days(events, start_hour)
    done_union = set()
    for d in _week_days(day):
        ev = latest.get(d)
        if ev:
            done_union.update(ev.get("done", []))
    return {
        "week_start": _week_days(day)[0].isoformat(),
        "items": [{"id": it["id"], "label": it["label"], "done": it["id"] in done_union}
                  for it in CHECKIN_ITEMS if it["freq"] == "weekly"],
    }


def targets(events, config):
    bodies = [ev for ev in events if ev.get("type") == "body"]
    bodies.sort(key=lambda e: e.get("ts", ""))
    latest_waist = None
    latest_weight = None
    first_weight = None
    for ev in bodies:
        if ev.get("waist") is not None:
            latest_waist = ev["waist"]
        if ev.get("weight") is not None:
            if first_weight is None:
                first_weight = ev["weight"]
            latest_weight = ev["weight"]
    target_cfg = config["targets"]
    out = {}
    if latest_waist is not None:
        out["waist"] = {
            "value": latest_waist,
            "lt_90": latest_waist < target_cfg["waist_lt"],
            "lt_85": latest_waist < target_cfg["waist_goal"],
            "target_lt": target_cfg["waist_lt"],
            "goal_value": target_cfg["waist_goal"],
        }
    if latest_weight is not None:
        drop = round(first_weight - latest_weight, 2)
        out["weight"] = {
            "value": latest_weight,
            "first": first_weight,
            "drop": drop,
            "reached": drop >= target_cfg["weight_drop"],
            "target_drop": target_cfg["weight_drop"],
        }
    return out
