"""Roster and per-user check-in catalogs derived from metadata events.

The roster is the built-in user ``me`` ("我") plus every active user from the
``user`` events, taking each user's latest state by ``(ts, id)`` so every
device agrees on the result. A user's catalog is the latest ``catalog``
snapshot for that ``user_id``, again by ``(ts, id)``.
"""

from .events import DEFAULT_USER, DEFAULT_USER_NAME


def _sort_key(ev):
    return (ev.get("ts") or "", ev.get("id") or "")


def _latest_by_user(meta, etype):
    latest = {}
    for ev in meta:
        if ev.get("type") != etype:
            continue
        uid = ev.get("user_id")
        if not isinstance(uid, str) or not uid:
            continue
        current = latest.get(uid)
        if current is None or _sort_key(ev) > _sort_key(current):
            latest[uid] = ev
    return latest


def derive_roster(meta):
    """Active users: ``me`` first, then others by creation order."""
    user_events = [ev for ev in meta if ev.get("type") == "user"]
    latest = _latest_by_user(meta, "user")

    first_seen = {}
    for ev in user_events:
        uid = ev.get("user_id")
        if not isinstance(uid, str) or not uid or uid == DEFAULT_USER:
            continue
        current = first_seen.get(uid)
        if current is None or _sort_key(ev) < _sort_key(current):
            first_seen[uid] = ev

    roster = [{"id": DEFAULT_USER, "name": DEFAULT_USER_NAME, "builtin": True}]
    others = []
    for uid, ev in latest.items():
        if uid == DEFAULT_USER or ev.get("deleted"):
            continue
        name = ev.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        created = first_seen.get(uid) or ev
        others.append((_sort_key(created),
                       {"id": uid, "name": name.strip(), "builtin": False}))
    others.sort(key=lambda pair: pair[0])
    roster.extend(entry for _key, entry in others)
    return roster


def resolve_active_user(meta, requested):
    """The requested user if active, otherwise the built-in ``me``."""
    if not isinstance(requested, str) or not requested:
        return DEFAULT_USER
    for user in derive_roster(meta):
        if user["id"] == requested:
            return requested
    return DEFAULT_USER


def name_taken(meta, name, exclude_id=None):
    """True when an active user (other than ``exclude_id``) already has ``name``."""
    text = name.strip() if isinstance(name, str) else ""
    if not text:
        return False
    for user in derive_roster(meta):
        if user["id"] == exclude_id:
            continue
        if user["name"] == text:
            return True
    return False


def catalog_items(meta, user_id):
    """The user's latest catalog snapshot, or ``None`` when it has none yet."""
    latest = _latest_by_user(meta, "catalog").get(user_id)
    if latest is None:
        return None
    items = latest.get("items")
    if not isinstance(items, list):
        return None
    return [dict(item) for item in items if isinstance(item, dict)]
