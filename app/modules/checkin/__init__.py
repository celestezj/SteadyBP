from datetime import datetime

from flask import Blueprint, current_app, jsonify, request

from app.analysis.timeperiod import bio_day
from app.modules.checkin import checkin

bp = Blueprint("checkin", __name__)

MANIFEST = {
    "id": "checkin",
    "name": "打卡",
    "nav": {"label": "打卡", "order": 2},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": ["habit"],
    "charts": [],
}


def _store():
    return current_app.extensions["store"]


def _parse_day(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


@bp.route("/api/checkin/items", methods=["GET"])
def get_items():
    return jsonify({"items": checkin.items()})


@bp.route("/api/checkin", methods=["GET"])
def get_status():
    config = _store().config()
    start = config["cluster"]["bio_day_start_hour"]
    day_str = request.args.get("date")
    if day_str:
        day = _parse_day(day_str)
    else:
        day = bio_day(datetime.now(), start)
    events = _store().read().events
    return jsonify({
        "status": checkin.day_status(events, day, start),
        "weekly": checkin.weekly_status(events, day, start),
        "targets": checkin.targets(events, config),
    })


@bp.route("/api/checkin/toggle", methods=["POST"])
def toggle():
    store = _store()
    if store.read().readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    config = store.config()
    start = config["cluster"]["bio_day_start_hour"]
    data = request.get_json(force=True) or {}
    try:
        day = _parse_day(data["date"])
        event = checkin.build_toggle_event(
            store.read().events, day, data["item"], bool(data.get("done")), start)
    except (KeyError, ValueError) as exc:
        return jsonify({"error": str(exc)}), 400
    store.append(event)
    events = store.read().events
    return jsonify({
        "event": event,
        "status": checkin.day_status(events, day, start),
    }), 201
