import uuid
from datetime import datetime

from flask import Blueprint, current_app, jsonify, request

from app.analysis.timeperiod import bio_day
from app.core.events import make_checkin_item
from app.modules.checkin import checkin

bp = Blueprint("checkin", __name__)

MANIFEST = {
    "id": "checkin",
    "name": "打卡",
    "nav": {"label": "打卡", "order": 2},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": ["habit", "checkin_item"],
    "charts": [],
}


def _store():
    return current_app.extensions["store"]


def _start_hour():
    return _store().config()["cluster"]["bio_day_start_hour"]


def _parse_day(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


@bp.route("/api/checkin/items", methods=["GET"])
def get_items():
    return jsonify({"items": checkin.items(_store().read().events)})


@bp.route("/api/checkin", methods=["GET"])
def get_status():
    start = _start_hour()
    day_str = request.args.get("date")
    try:
        day = _parse_day(day_str) if day_str else bio_day(datetime.now(), start)
    except ValueError:
        return jsonify({"error": "日期格式应为 YYYY-MM-DD"}), 400
    events = _store().read().events
    return jsonify({
        "status": checkin.day_status(events, day, start),
        "weekly": checkin.weekly_status(events, day, start),
    })


@bp.route("/api/checkin/toggle", methods=["POST"])
def toggle():
    store = _store()
    state = store.read()
    if state.readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    data = request.get_json(silent=True) or {}
    item = data.get("item")
    done = data.get("done")
    if not isinstance(item, str) or not item:
        return jsonify({"error": "打卡项不合法"}), 400
    if not isinstance(done, bool):
        return jsonify({"error": "done 必须为布尔值"}), 400

    start = _start_hour()
    # Timestamps always come from the server clock; a client-supplied date or
    # ts is deliberately ignored so check-ins cannot be backdated.
    now = datetime.now()
    day = bio_day(now, start)
    ts = now.strftime("%Y-%m-%dT%H:%M:%S")
    try:
        event = checkin.build_toggle_event(
            state.events, day, item, done, start, ts=ts)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.append(event)
    events = store.read().events
    return jsonify({
        "event": event,
        "status": checkin.day_status(events, day, start),
    }), 201


@bp.route("/api/checkin/items", methods=["POST"])
def add_item():
    store = _store()
    state = store.read()
    if state.readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    data = request.get_json(silent=True) or {}
    group = data.get("group")
    label = data.get("label")
    if group not in checkin.GROUPS:
        return jsonify({"error": "分组不合法"}), 400
    if not isinstance(label, str) or not label.strip():
        return jsonify({"error": "项目名称不能为空"}), 400
    label = label.strip()
    if len(label) > 40:
        return jsonify({"error": "项目名称最多 40 个字符"}), 400

    existing = set(it["id"] for it in checkin.catalog(state.events))
    item_id = "custom-" + uuid.uuid4().hex[:12]
    while item_id in existing:
        item_id = "custom-" + uuid.uuid4().hex[:12]
    event = make_checkin_item("add", item_id, label=label, group=group)
    store.append(event)
    events = store.read().events
    return jsonify({"event": event, "items": checkin.items(events)}), 201


@bp.route("/api/checkin/items/<item_id>", methods=["DELETE"])
def remove_item(item_id):
    store = _store()
    state = store.read()
    if state.readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    existing = set(it["id"] for it in checkin.catalog(state.events))
    if item_id not in existing:
        return jsonify({"error": "打卡项不存在"}), 404
    event = make_checkin_item("remove", item_id)
    store.append(event)
    events = store.read().events
    return jsonify({"event": event, "items": checkin.items(events)}), 201


@bp.route("/api/checkin/calendar", methods=["GET"])
def calendar():
    start = _start_hour()
    month = request.args.get("month")
    try:
        if month:
            first = datetime.strptime(month, "%Y-%m")
        else:
            now = datetime.now()
            first = datetime(now.year, now.month, 1)
    except ValueError:
        return jsonify({"error": "月份格式应为 YYYY-MM"}), 400
    events = _store().read().events
    return jsonify({
        "month": first.strftime("%Y-%m"),
        "days": checkin.calendar_days(events, first.year, first.month, start),
    })
