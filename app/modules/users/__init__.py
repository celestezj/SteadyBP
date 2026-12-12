"""User roster: list, create, rename and soft-delete family users.

Every change is an appended ``user`` event; a new user also gets a ``catalog``
event carrying a copy of the built-in default catalog, so their checklist works
immediately without copying another user's (possibly private) items. The
built-in ``me`` ("我") can never be renamed or deleted.
"""

import uuid

from flask import Blueprint, current_app, jsonify, request

from app.core import identity
from app.core.events import (DEFAULT_USER, USER_NAME_MAX, make_catalog,
                             make_user)
from app.modules.checkin import registry as ck_registry

bp = Blueprint("users", __name__)

MANIFEST = {
    "id": "users",
    "name": "用户",
    # No nav tab: the roster is a topbar control, not a full-screen module.
    "nav": None,
    "blueprint": bp,
    "url_prefix": "",
    "event_types": ["user", "catalog"],
    "charts": [],
}


def _store():
    return current_app.extensions["store"]


def _readonly(store):
    return store.read().readonly


def _validate_name(raw, meta, exclude_id=None):
    """Return ``(name, error)``; strips the name and enforces the rules."""
    if not isinstance(raw, str) or not raw.strip():
        return None, "用户名不能为空"
    name = raw.strip()
    if len(name) > USER_NAME_MAX:
        return None, "用户名最多 %d 个字符" % USER_NAME_MAX
    if identity.name_taken(meta, name, exclude_id):
        return None, "用户名已存在"
    return name, None


def _find(meta, user_id):
    for user in identity.derive_roster(meta):
        if user["id"] == user_id:
            return user
    return None


@bp.route("/api/users", methods=["GET"])
def list_users():
    store = _store()
    return jsonify({
        "users": identity.derive_roster(store.meta_events()),
        "current": store.current_user(),
    })


@bp.route("/api/users", methods=["POST"])
def create_user():
    store = _store()
    if _readonly(store):
        return jsonify({"error": "只读模式，暂不可写"}), 409
    meta = store.meta_events()
    data = request.get_json(silent=True) or {}
    name, error = _validate_name(data.get("name"), meta)
    if error:
        return jsonify({"error": error}), 400

    user_id = "u-" + uuid.uuid4().hex
    user = {"id": user_id, "name": name, "builtin": False}
    store.append(make_user(user_id, name))
    store.append(make_catalog(user_id, ck_registry.default_registry()))
    return jsonify({"user": user,
                    "users": identity.derive_roster(store.meta_events())}), 201


@bp.route("/api/users/<user_id>/rename", methods=["POST"])
def rename_user(user_id):
    store = _store()
    if _readonly(store):
        return jsonify({"error": "只读模式，暂不可写"}), 409
    meta = store.meta_events()
    if user_id == DEFAULT_USER:
        return jsonify({"error": "默认用户不可改名"}), 400
    existing = _find(meta, user_id)
    if existing is None:
        return jsonify({"error": "用户不存在"}), 404
    data = request.get_json(silent=True) or {}
    name, error = _validate_name(data.get("name"), meta, exclude_id=user_id)
    if error:
        return jsonify({"error": error}), 400

    store.append(make_user(user_id, name))
    return jsonify({"user": {"id": user_id, "name": name, "builtin": False}}), 201


@bp.route("/api/users/<user_id>", methods=["DELETE"])
def delete_user(user_id):
    store = _store()
    if _readonly(store):
        return jsonify({"error": "只读模式，暂不可写"}), 409
    if user_id == DEFAULT_USER:
        return jsonify({"error": "默认用户不可删除"}), 400
    existing = _find(store.meta_events(), user_id)
    if existing is None:
        return jsonify({"error": "用户不存在"}), 404

    # Soft delete: the profile is hidden, the user's data is kept and synced.
    store.append(make_user(user_id, name=existing["name"], deleted=True))
    return jsonify({"user": dict(existing, deleted=True)}), 201
