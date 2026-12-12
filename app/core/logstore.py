"""Append-only JSONL event log: read, append, migrate, merge."""

import json
import os
import tempfile

from . import events


class ReadResult(object):
    def __init__(self, events, readonly=False, max_schema=0):
        self.events = events
        self.readonly = readonly
        self.max_schema = max_schema


def read_raw(path):
    if not os.path.exists(path):
        return []
    out = []
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except ValueError:
                raise ValueError("invalid JSON line in event log: %r" % line[:120])
    return out


def migrate_event(ev, current=events.CURRENT_SCHEMA):
    """Migrate a single event up to ``current`` schema.

    For schema v1 -> v1 this is a schema-number bump only; structure is
    preserved unchanged (including unknown fields).
    """
    version = ev.get("schema", 1)
    if version < current:
        ev = dict(ev)
        ev["schema"] = current
    return ev


def is_meta(ev):
    """Roster/catalog metadata: shared, read unfiltered to derive state."""
    return ev.get("type") in events.META_EVENT_TYPES


def read_log(path, current=events.CURRENT_SCHEMA, user=None):
    """Read events, optionally scoped to ``user``'s data.

    With ``user=None`` every non-retracted event is returned (all users and
    metadata), preserving the unscoped behaviour. With a ``user_id`` only that
    user's data events are returned: other users' data is dropped, roster and
    catalog snapshots are dropped (they are read through :func:`read_meta`),
    and legacy ``checkin_item`` events follow the same attribution rule so the
    built-in user's pre-snapshot history still reconstructs.
    """
    raw = read_raw(path)
    max_schema = 0
    for ev in raw:
        version = ev.get("schema", 1)
        if version > max_schema:
            max_schema = version
    readonly = max_schema > current

    # Deletions are tombstones, not rewrites: a retract event hides its target
    # for every reader, and the tombstones themselves never surface. The
    # retracted set is computed from *all* raw events so a tombstone applies
    # globally, regardless of which user is currently active.
    retracted = set()
    for ev in raw:
        if ev.get("type") == "retract" and isinstance(ev.get("target"), str):
            retracted.add(ev["target"])

    result = []
    for ev in raw:
        if ev.get("type") == "retract" or ev.get("id") in retracted:
            continue
        if user is not None:
            etype = ev.get("type")
            if is_meta(ev):
                if etype != "checkin_item" or events.event_user(ev) != user:
                    continue
            elif events.event_user(ev) != user:
                continue
        if ev.get("schema", 1) < current:
            result.append(migrate_event(ev, current))
        else:
            result.append(ev)
    return ReadResult(result, readonly, max_schema)


def read_meta(path, current=events.CURRENT_SCHEMA):
    """All roster/catalog metadata events, never filtered by current user."""
    return [ev for ev in read_log(path, current).events if is_meta(ev)]


def append_event(path, ev):
    """Append one event; existing lines are never rewritten."""
    events.validate_event(ev)
    directory = os.path.dirname(path)
    if directory and not os.path.exists(directory):
        os.makedirs(directory)
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n")


def write_log(path, evts):
    """Rewrite the whole log atomically (used by sync merge write-back).

    The merged content is written to a temp file in the same directory and then
    swapped in with ``os.replace``, so a crash or a cancelled sync can never
    leave a half-written JSONL file behind.
    """
    directory = os.path.dirname(path)
    if directory and not os.path.exists(directory):
        os.makedirs(directory)
    fd, tmp = tempfile.mkstemp(prefix=".bp-log-", suffix=".tmp",
                               dir=directory or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            for ev in evts:
                fh.write(json.dumps(ev, ensure_ascii=False, sort_keys=True) + "\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def merge_by_id(local, remote):
    """Union merge two event lists keyed by ``id``.

    Returns ``(merged, conflicts)``. ``merged`` preserves local order then
    appends remote-only events. When the same ``id`` appears on both sides with
    differing content, the local version is kept provisionally and the pair is
    reported in ``conflicts`` for user adjudication.
    """
    local_ids = {}
    for ev in local:
        eid = ev.get("id")
        if eid is not None:
            local_ids.setdefault(eid, ev)
    remote_ids = {}
    for ev in remote:
        eid = ev.get("id")
        if eid is not None:
            remote_ids.setdefault(eid, ev)

    conflicts = []
    for eid, lev in local_ids.items():
        rev = remote_ids.get(eid)
        if rev is not None and lev != rev:
            conflicts.append({"id": eid, "local": lev, "remote": rev})

    merged = []
    seen = set()
    for ev in local:
        eid = ev.get("id")
        if eid in seen:
            continue
        seen.add(eid)
        merged.append(ev)
    for ev in remote:
        eid = ev.get("id")
        if eid in seen:
            continue
        seen.add(eid)
        merged.append(ev)
    return merged, conflicts
