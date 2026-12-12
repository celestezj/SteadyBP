from datetime import datetime

from flask import Blueprint, current_app, jsonify, request

from app.analysis.timeperiod import bio_day
from app.core import identity
from app.core.events import DEFAULT_USER, NOTE_MAX_LENGTH, make_catalog, make_note
from app.modules.checkin import checkin
from app.modules.checkin import registry as ck_registry

bp = Blueprint("checkin", __name__)

MANIFEST = {
    "id": "checkin",
    "name": "打卡",
    "nav": {"label": "打卡", "order": 2},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": ["habit", "note"],
    "charts": [],
}


def _store():
    return current_app.extensions["store"]


def _start_hour():
    return _store().config()["cluster"]["bio_day_start_hour"]


def _parse_day(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def _registry_path():
    # Weights and streak awards stay in the shared project config. The item
    # catalog itself now lives in the data log as per-user ``catalog`` events;
    # this path survives only as the one-time source for the built-in user's
    # initial catalog (and is otherwise deprecated).
    return current_app.config["PROJECT_CONFIG_PATH"]


def _catalog_entries():
    """The current user's full catalog (deleted items included as tombstones).

    Priority: the user's latest ``catalog`` event; for the built-in user with
    no such event yet, the legacy project config; otherwise the built-in
    default catalog. Editing persists a catalog event, migrating lazily.
    """
    store = _store()
    user_id = store.current_user()
    items = identity.catalog_items(store.meta_events(), user_id)
    if items is not None:
        return items
    if user_id == DEFAULT_USER:
        return ck_registry.load(_registry_path())
    return ck_registry.default_catalog_entries()


def _append_catalog(entries):
    store = _store()
    store.append(make_catalog(store.current_user(), entries))


@bp.route("/api/checkin/items", methods=["GET"])
def get_items():
    return jsonify({"items": checkin.items(_catalog_entries())})


@bp.route("/api/checkin", methods=["GET"])
def get_status():
    start = _start_hour()
    day_str = request.args.get("date")
    try:
        day = _parse_day(day_str) if day_str else bio_day(datetime.now(), start)
    except ValueError:
        return jsonify({"error": "日期格式应为 YYYY-MM-DD"}), 400
    events = _store().read().events
    registry = _catalog_entries()
    weights = ck_registry.load_weights(_registry_path())
    bonus_cfg = ck_registry.load_streak_bonus(_registry_path())
    # A date argument asks for that day exactly as it was; no argument asks
    # for the live checklist, where deleted items are hidden.
    status = (checkin.day_status(events, day, start, registry, weights,
                                 bonus_cfg)
              if day_str else
              checkin.current_status(events, day, start, registry, weights,
                                     bonus_cfg))
    return jsonify({
        "status": status,
        "weekly": checkin.weekly_status(events, day, start, registry),
        "note": checkin.note_for_day(events, day, start),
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
    registry = _catalog_entries()
    weights = ck_registry.load_weights(_registry_path())
    bonus_cfg = ck_registry.load_streak_bonus(_registry_path())
    try:
        event = checkin.build_toggle_event(
            state.events, registry, day, item, done, start, ts=ts,
            weights=weights, bonus_cfg=bonus_cfg)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    store.append(event)
    events = store.read().events
    return jsonify({
        "event": event,
        "status": checkin.current_status(events, day, start, registry,
                                         weights, bonus_cfg),
    }), 201


@bp.route("/api/checkin/note", methods=["POST"])
def save_note():
    store = _store()
    state = store.read()
    if state.readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    data = request.get_json(silent=True) or {}
    text = data.get("text")
    if not isinstance(text, str):
        return jsonify({"error": "备注内容不合法"}), 400
    text = text.strip()
    if len(text) > NOTE_MAX_LENGTH:
        return jsonify({"error": "备注最多 %d 个字符" % NOTE_MAX_LENGTH}), 400

    start = _start_hour()
    # Like check-ins, notes always belong to the server's current bio-day.
    now = datetime.now()
    ts = now.strftime("%Y-%m-%dT%H:%M:%S")
    event = make_note(text, ts=ts)
    store.append(event)
    return jsonify({"event": event, "note": text}), 201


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

    entries = _catalog_entries()
    item = {"id": ck_registry.new_item_id(entries), "label": label,
            "group": group, "deleted": False}
    entries.append(item)
    _append_catalog(entries)
    return jsonify({"item": item, "items": checkin.items(entries)}), 201


@bp.route("/api/checkin/items/<item_id>", methods=["DELETE"])
def remove_item(item_id):
    store = _store()
    state = store.read()
    if state.readonly:
        return jsonify({"error": "只读模式，暂不可写"}), 409
    entries = _catalog_entries()
    for entry in entries:
        if entry["id"] == item_id and not entry["deleted"]:
            entry["deleted"] = True
            _append_catalog(entries)
            return jsonify({
                "item": entry,
                "items": checkin.items(entries),
            }), 201
    return jsonify({"error": "打卡项不存在"}), 404


@bp.route("/api/checkin/history", methods=["GET"])
def history():
    start = _start_hour()
    events = _store().read().events
    today = bio_day(datetime.now(), start)
    weights = ck_registry.load_weights(_registry_path())
    bonus_cfg = ck_registry.load_streak_bonus(_registry_path())
    days = checkin.history_days(events, today, start, _catalog_entries(), weights,
                                bonus_cfg)
    return jsonify({
        "start": days[0]["date"] if days else None,
        "end": today.isoformat(),
        "days": days,
        "weights": weights,
        "streak_bonus": bonus_cfg,
    })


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
        "days": checkin.calendar_days(
            events, first.year, first.month, start, _catalog_entries()),
    })
