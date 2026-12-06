"""Persistent check-in item registry, stored in the tracked project config.

Every item that has ever existed is kept here with a stable id, its full
label and group, plus a ``deleted`` flag. Removing an item only flips that
flag: ids are never reused, so a habit record that stores ids alone can be
rendered exactly forever, including days before an item was added or after
it was removed.
"""

import json
import os
import tempfile
import uuid

from .checkin import CHECKIN_ITEMS, GROUPS

REGISTRY_KEY = "checkin_items"


def default_registry():
    return [{"id": it["id"], "label": it["label"], "group": it["group"],
             "deleted": False} for it in CHECKIN_ITEMS]


def _valid(entry):
    return (isinstance(entry, dict)
            and isinstance(entry.get("id"), str) and bool(entry["id"])
            and isinstance(entry.get("label"), str) and bool(entry["label"].strip())
            and entry.get("group") in GROUPS
            and isinstance(entry.get("deleted"), bool))


def _read_raw(path):
    if not path or not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            raw = json.load(fh)
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load(path):
    """Read the registry; fall back to the built-in seed when absent.

    Malformed entries and duplicate ids are skipped rather than fatal.
    """
    raw = _read_raw(path)
    entries = raw.get(REGISTRY_KEY)
    if not isinstance(entries, list):
        return default_registry()
    out = []
    seen = set()
    for entry in entries:
        if not _valid(entry) or entry["id"] in seen:
            continue
        seen.add(entry["id"])
        out.append({"id": entry["id"], "label": entry["label"].strip(),
                    "group": entry["group"], "deleted": entry["deleted"]})
    return out


def save(path, entries):
    """Persist the registry, preserving the rest of the project config."""
    raw = _read_raw(path)
    raw[REGISTRY_KEY] = [
        {"id": e["id"], "label": e["label"], "group": e["group"],
         "deleted": bool(e["deleted"])}
        for e in entries
    ]
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent or ".", prefix=".config-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(raw, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def active(entries):
    return [dict(e) for e in entries if not e["deleted"]]


def known_ids(entries):
    return set(e["id"] for e in entries)


def new_item_id(entries):
    """A fresh id that has never appeared in the registry, deleted or not."""
    used = known_ids(entries)
    while True:
        item_id = "custom-" + uuid.uuid4().hex[:12]
        if item_id not in used:
            return item_id
