import json
import os
import subprocess

from app.core import logstore
from app.core.events import make_reading
from app.modules.sync import sync as sync_logic


def _git(args, cwd):
    return subprocess.run(
        ["git"] + args, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        universal_newlines=True,
    )


def _identity(repo):
    _git(["config", "user.email", "t@example.com"], repo)
    _git(["config", "user.name", "tester"], repo)


def _append_event(repo, event):
    path = os.path.join(repo, "data", "bp-log.jsonl")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event) + "\n")


def _commit(repo, message):
    _git(["add", "data/bp-log.jsonl"], repo)
    _git(["commit", "-m", message], repo)


def _make_event(event_id, ts, arm="L", sys=120, dia=80):
    ev = make_reading(arm, sys, dia, event_id=event_id)
    ev["ts"] = ts
    return ev


def test_sync_two_clones_union(tmpdir):
    base = str(tmpdir)
    bare = os.path.join(base, "remote.git")
    os.makedirs(bare)
    _git(["init", "--bare"], bare)

    a = os.path.join(base, "a")
    _git(["clone", bare, a], base)
    _identity(a)
    os.makedirs(os.path.join(a, "data"))
    logstore.write_log(os.path.join(a, "data", "bp-log.jsonl"),
                       [_make_event("A1", "2026-03-01T07:00:00")])
    _commit(a, "init A1")
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], a).stdout.strip()
    _git(["push", "-u", "origin", branch], a)

    b = os.path.join(base, "b")
    _git(["clone", bare, b], base)
    _identity(b)

    # A adds a second event and pushes.
    _append_event(a, _make_event("A2", "2026-03-02T07:00:00", sys=125))
    _commit(a, "A2")
    _git(["push", "origin", branch], a)

    # B adds a divergent event locally, does not push.
    _append_event(b, _make_event("B1", "2026-03-03T07:00:00", arm="R", sys=130))
    _commit(b, "B1")

    result = sync_logic.sync(b, "data/bp-log.jsonl")
    assert result["status"] == "ok", result
    assert result["local_added"] == 1
    assert result["remote_added"] == 1

    ids = set(e["id"] for e in logstore.read_raw(os.path.join(b, "data", "bp-log.jsonl")))
    assert set(["A1", "A2", "B1"]).issubset(ids)

    # Remote should now contain B's event too (verify via git show).
    show = _git(["show", branch + ":data/bp-log.jsonl"], bare)
    remote_ids = set(json.loads(line)["id"] for line in show.stdout.splitlines() if line.strip())
    assert set(["A1", "A2", "B1"]).issubset(remote_ids)


def test_precondition_no_remote(tmpdir):
    repo = str(tmpdir.join("repo"))
    os.makedirs(repo)
    _git(["init"], repo)
    ok, checks = sync_logic.preconditions(repo, "data/bp-log.jsonl")
    assert ok is False
    by_name = {c["check"]: c for c in checks}
    assert by_name["remote"]["ok"] is False


def test_precondition_data_ignored(tmpdir):
    repo = str(tmpdir.join("repo"))
    os.makedirs(os.path.join(repo, "data"))
    _git(["init"], repo)
    _git(["remote", "add", "origin", "https://example.invalid/x.git"], repo)
    with open(os.path.join(repo, ".gitignore"), "w", encoding="utf-8") as fh:
        fh.write("data/\n")
    ok, checks = sync_logic.preconditions(repo, "data/bp-log.jsonl")
    assert ok is False
    by_name = {c["check"]: c for c in checks}
    assert by_name["data"]["ok"] is False


def test_offline_keeps_local_data(tmpdir):
    repo = str(tmpdir.join("repo"))
    os.makedirs(os.path.join(repo, "data"))
    _git(["init"], repo)
    _identity(repo)
    _git(["remote", "add", "origin", os.path.join(str(tmpdir), "does-not-exist.git")], repo)
    logstore.write_log(os.path.join(repo, "data", "bp-log.jsonl"),
                       [_make_event("L1", "2026-03-01T07:00:00")])
    _commit(repo, "local only")

    result = sync_logic.sync(repo, "data/bp-log.jsonl")
    assert result["status"] in ("offline", "push_failed"), result
    # Local data must be intact.
    ids = set(e["id"] for e in logstore.read_raw(os.path.join(repo, "data", "bp-log.jsonl")))
    assert "L1" in ids


def test_sync_conflict_pauses(tmpdir):
    base = str(tmpdir)
    bare = os.path.join(base, "remote.git")
    os.makedirs(bare)
    _git(["init", "--bare"], bare)

    a = os.path.join(base, "a")
    _git(["clone", bare, a], base)
    _identity(a)
    os.makedirs(os.path.join(a, "data"))
    logstore.write_log(os.path.join(a, "data", "bp-log.jsonl"),
                       [_make_event("dup", "2026-03-01T07:00:00", sys=120)])
    _commit(a, "init")
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], a).stdout.strip()
    _git(["push", "-u", "origin", branch], a)

    b = os.path.join(base, "b")
    _git(["clone", bare, b], base)
    _identity(b)
    # Same id, different content on the B side.
    logstore.write_log(os.path.join(b, "data", "bp-log.jsonl"),
                       [_make_event("dup", "2026-03-01T07:00:00", sys=140)])
    _commit(b, "change dup")

    result = sync_logic.sync(b, "data/bp-log.jsonl")
    assert result["status"] == "conflict", result
    assert result["conflicts"][0]["id"] == "dup"


def _conflict_clone(tmpdir):
    base = str(tmpdir)
    bare = os.path.join(base, "remote.git")
    os.makedirs(bare)
    _git(["init", "--bare"], bare)

    a = os.path.join(base, "a")
    _git(["clone", bare, a], base)
    _identity(a)
    os.makedirs(os.path.join(a, "data"))
    logstore.write_log(os.path.join(a, "data", "bp-log.jsonl"),
                       [_make_event("dup", "2026-03-01T07:00:00", sys=120)])
    _commit(a, "init")
    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], a).stdout.strip()
    _git(["push", "-u", "origin", branch], a)

    b = os.path.join(base, "b")
    _git(["clone", bare, b], base)
    _identity(b)
    logstore.write_log(os.path.join(b, "data", "bp-log.jsonl"),
                       [_make_event("dup", "2026-03-01T07:00:00", sys=140)])
    _commit(b, "change dup")
    return bare, b, branch


def _event_by_id(repo, event_id):
    for ev in logstore.read_raw(os.path.join(repo, "data", "bp-log.jsonl")):
        if ev["id"] == event_id:
            return ev
    return None


def test_conflict_resolution_remote(tmpdir):
    bare, b, branch = _conflict_clone(tmpdir)
    first = sync_logic.sync(b, "data/bp-log.jsonl")
    assert first["status"] == "conflict"

    result = sync_logic.sync(b, "data/bp-log.jsonl", resolutions={"dup": "remote"})
    assert result["status"] == "ok", result
    assert _event_by_id(b, "dup")["sys"] == 120

    show = _git(["show", branch + ":data/bp-log.jsonl"], bare)
    remote_ids = set(json.loads(line)["id"] for line in show.stdout.splitlines() if line.strip())
    assert "dup" in remote_ids


def test_conflict_resolution_local(tmpdir):
    bare, b, branch = _conflict_clone(tmpdir)
    first = sync_logic.sync(b, "data/bp-log.jsonl")
    assert first["status"] == "conflict"

    result = sync_logic.sync(b, "data/bp-log.jsonl", resolutions={"dup": "local"})
    assert result["status"] == "ok", result
    assert _event_by_id(b, "dup")["sys"] == 140


def test_conflict_resolution_invalid_value(tmpdir):
    bare, b, branch = _conflict_clone(tmpdir)
    assert sync_logic.sync(b, "data/bp-log.jsonl")["status"] == "conflict"

    result = sync_logic.sync(b, "data/bp-log.jsonl", resolutions={"dup": "mine"})
    assert result["status"] == "invalid", result
    assert result["bad"] == ["dup"]


def test_web_url_conversions():
    assert sync_logic.web_url("git@github.com:me/steady.git") == \
        "https://github.com/me/steady"
    assert sync_logic.web_url("ssh://git@github.com/me/steady.git") == \
        "https://github.com/me/steady"
    assert sync_logic.web_url("https://github.com/me/steady.git") == \
        "https://github.com/me/steady"
    assert sync_logic.web_url("http://example.com/me/repo") == \
        "http://example.com/me/repo"
    # non-web remotes and hostile schemes never become links
    assert sync_logic.web_url("/srv/git/repo.git") is None
    assert sync_logic.web_url("javascript:alert(1)") is None
    assert sync_logic.web_url(None) is None


def test_remote_url_reads_origin(tmpdir):
    repo = str(tmpdir.join("repo"))
    os.makedirs(repo)
    _git(["init"], repo)
    _git(["remote", "add", "origin", "git@github.com:me/steady.git"], repo)
    assert sync_logic.remote_url(repo) == "git@github.com:me/steady.git"
    assert sync_logic.web_url(sync_logic.remote_url(repo)) == \
        "https://github.com/me/steady"


def test_remote_url_without_remote(tmpdir):
    repo = str(tmpdir.join("repo"))
    os.makedirs(repo)
    _git(["init"], repo)
    assert sync_logic.remote_url(repo) is None


def test_token_scrubbed(monkeypatch):
    monkeypatch.setenv("STEADYBP_GIT_TOKEN", "secret-token-xyz")
    from app.modules.sync.sync import _scrub
    assert _scrub("fatal: secret-token-xyz rejected") == "fatal: *** rejected"
