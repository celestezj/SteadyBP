from flask import Blueprint, current_app, jsonify, request

from app.core.events import make_reading, make_body, make_retract

bp = Blueprint("data_log", __name__)

MANIFEST = {
    "id": "data_log",
    "name": "记录",
    "nav": {"label": "记录", "order": 1},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": ["reading", "body"],
    "charts": [],
}


def _store():
    return current_app.extensions["store"]


@bp.route("/api/log", methods=["GET"])
def get_log():
    result = _store().read()
    return jsonify({
        "events": result.events,
        "readonly": result.readonly,
        "max_schema": result.max_schema,
    })


@bp.route("/api/readings", methods=["POST"])
def add_reading():
    store = _store()
    if store.read().readonly:
        return jsonify({"error": "数据来自新版本软件，请先升级，暂为只读"}), 409
    data = request.get_json(force=True) or {}
    try:
        event = make_reading(
            arm=data.get("arm"),
            sys=data.get("sys"),
            dia=data.get("dia"),
            hr=data.get("hr"),
            ts=data.get("ts"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.append(event)
    return jsonify({"event": event}), 201


@bp.route("/api/body", methods=["POST"])
def add_body():
    store = _store()
    if store.read().readonly:
        return jsonify({"error": "数据来自新版本软件，请先升级，暂为只读"}), 409
    data = request.get_json(force=True) or {}
    try:
        event = make_body(
            weight=data.get("weight"),
            waist=data.get("waist"),
            ts=data.get("ts"),
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.append(event)
    return jsonify({"event": event}), 201


@bp.route("/api/log/<event_id>", methods=["DELETE"])
def delete_event(event_id):
    """Append a tombstone for a reading/body record; nothing is rewritten."""
    store = _store()
    result = store.read()
    if result.readonly:
        return jsonify({"error": "数据来自新版本软件，请先升级，暂为只读"}), 409
    target = next((ev for ev in result.events if ev.get("id") == event_id), None)
    if target is None:
        return jsonify({"error": "记录不存在或已删除"}), 404
    if target.get("type") not in ("reading", "body"):
        return jsonify({"error": "该类型记录不支持删除"}), 400
    event = make_retract(event_id)
    store.append(event)
    return jsonify({"event": event}), 201
