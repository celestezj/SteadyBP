import json
import os
import subprocess
import tempfile
import threading

from app.core import logstore
from app.core.events import make_catalog, make_reading, make_user
from app.modules.sync import sync as sync_logic

REMOTE = "bp-log.jsonl"


def _git(args, cwd=None):
    return subprocess.run(
        ["git"] + args, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace",
    )


def _identity(repo):
    _git(["config", "user.email", "t@example.com"], repo)
    _git(["config", "user.name", "tester"], repo)


def _make_event(event_id, ts, arm="L", sys=120, dia=80):
    ev = make_reading(arm, sys, dia, event_id=event_id)
    ev["ts"] = ts
    return ev


def _bare(tmpdir, name="data-remote.git"):
    path = os.path.join(str(tmpdir), name)
    os.makedirs(path)
    _git(["init", "--bare", "-q", path])
    return path


def _seed_remote(bare, tmpdir, files):
    """Create a commit with ``files`` and push it to main in the bare repo."""
    work = tempfile.mkdtemp(prefix="seed-", dir=str(tmpdir))
    _git(["init", "-q"], work)
    _identity(work)
    for rel, content in files.items():
        path = os.path.join(work, rel.replace("/", os.sep))
        parent = os.path.dirname(path)
        if parent and not os.path.isdir(parent):
            os.makedirs(parent)
        with open(path, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
    _git(["add", "-A"], work)
    _git(["commit", "-m", "seed"], work)
    _git(["push", bare, "HEAD:refs/heads/main"], work)
    return work


def _data_repo(tmpdir, name, events, remote, code_file=None):
    """Create <tmp>/<name>/data as a standalone repo whose origin is ``remote``.

    Project code (if any) sits beside ``data/``, never inside it.
    """
    root = os.path.join(str(tmpdir), name)
    data = os.path.join(root, "data")
    os.makedirs(data)
    if code_file:
        with open(os.path.join(root, code_file[0]), "w",
                  encoding="utf-8", newline="\n") as fh:
            fh.write(code_file[1])
    _git(["init", "-q", "-b", "main"], data)
    _identity(data)
    logstore.write_log(os.path.join(data, "bp-log.jsonl"), events)
    _git(["add", "-A"], data)
    _git(["commit", "-m", "init"], data)
    if remote:
        _git(["remote", "add", "origin", remote], data)
    return data


def _log_path(data):
    return os.path.join(data, "bp-log.jsonl")


def _sync(data, **kwargs):
    return sync_logic.sync(_log_path(data), **kwargs)


def _local_ids(data):
    return set(ev["id"] for ev in logstore.read_raw(_log_path(data)))


def _local_event(data, event_id):
    for ev in logstore.read_raw(_log_path(data)):
        if ev["id"] == event_id:
            return ev
    return None


def _remote_ids(bare):
    show = _git(["show", "main:" + REMOTE], bare)
    assert show.returncode == 0, show.stderr
    return set(json.loads(line)["id"]
               for line in show.stdout.splitlines() if line.strip())


def _remote_event(bare, event_id):
    show = _git(["show", "main:" + REMOTE], bare)
    assert show.returncode == 0, show.stderr
    for line in show.stdout.splitlines():
        if not line.strip():
            continue
        ev = json.loads(line)
        if ev["id"] == event_id:
            return ev
    return None


def _remote_files(bare):
    out = _git(["ls-tree", "-r", "--name-only", "main"], bare)
    assert out.returncode == 0, out.stderr
    return set(out.stdout.split())


def test_sync_pushes_data_only_and_preserves_remote_files(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {"README.md": "keep\n"})
    data = _data_repo(
        tmpdir, "project",
        [_make_event("A1", "2026-03-01T07:00:00"),
         _make_event("A2", "2026-03-02T07:00:00")],
        bare, code_file=("app.py", "print('code')\n"))

    result = _sync(data)
    assert result["status"] == "ok", result
    assert result["local_added"] == 2
    assert result["remote_added"] == 0
    assert _remote_ids(bare) == {"A1", "A2"}

    files = _remote_files(bare)
    assert REMOTE in files
    assert "README.md" in files          # unrelated remote files survive
    assert "app.py" not in files         # project code is never pushed
    assert "data/bp-log.jsonl" not in files
    # code repo (the outer checkout) is untouched by sync
    assert not os.path.isdir(os.path.join(os.path.dirname(data), ".git"))
    assert os.path.isfile(os.path.join(os.path.dirname(data), "app.py"))


def test_two_devices_union(tmpdir):
    bare = _bare(tmpdir)
    a = _data_repo(tmpdir, "a", [_make_event("A1", "2026-03-01T07:00:00")], bare)
    b = _data_repo(tmpdir, "b", [_make_event("B1", "2026-03-02T07:00:00", arm="R")],
                   bare)

    assert _sync(a)["status"] == "ok"

    result = _sync(b)
    assert result["status"] == "ok", result
    assert result["local_added"] == 1
    assert result["remote_added"] == 1
    assert _local_ids(b) == {"A1", "B1"}

    logstore.append_event(_log_path(a),
                          _make_event("A2", "2026-03-03T07:00:00", sys=125))
    result = _sync(a)
    assert result["status"] == "ok", result
    assert _local_ids(a) == {"A1", "A2", "B1"}
    assert _remote_ids(bare) == {"A1", "A2", "B1"}


def test_user_and_catalog_events_union_and_keep_attribution(tmpdir):
    bare = _bare(tmpdir)
    created = make_user("bob", "爸爸", ts="2026-03-01T09:00:00")
    created["id"] = "U1"
    renamed = make_user("bob", "老爸", ts="2026-03-02T09:00:00")
    renamed["id"] = "U2"
    catalog = make_catalog("bob", [
        {"id": "a", "label": "甲", "group": "must", "deleted": False}],
        ts="2026-03-01T09:00:00")
    catalog["id"] = "C1"
    alice = _make_event("R-alice", "2026-03-01T07:00:00")
    alice["user"] = "alice"
    bob = _make_event("R-bob", "2026-03-02T07:00:00", arm="R")
    bob["user"] = "bob"

    a = _data_repo(tmpdir, "a", [alice, created], bare)
    b = _data_repo(tmpdir, "b", [bob, catalog, renamed], bare)

    assert _sync(a)["status"] == "ok"
    assert _sync(b)["status"] == "ok"
    assert _sync(a)["status"] == "ok"

    # Same user_id keeps both versions; distinct ids are unioned, not merged.
    assert _local_ids(a) == {"U1", "U2", "C1", "R-alice", "R-bob"}
    assert _remote_ids(bare) == {"U1", "U2", "C1", "R-alice", "R-bob"}
    # The per-event owner survives the round trip.
    assert _local_event(a, "R-alice")["user"] == "alice"
    assert _local_event(a, "R-bob")["user"] == "bob"
    assert _remote_event(bare, "R-bob")["user"] == "bob"


def test_conflict_pauses_then_resolves_remote(tmpdir):
    bare = _bare(tmpdir)
    ts = "2026-03-01T07:00:00"
    remote_event = _make_event("dup", ts, sys=120)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(remote_event, ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("dup", ts, sys=140)], bare)

    result = _sync(data)
    assert result["status"] == "conflict", result
    assert result["conflicts"][0]["id"] == "dup"
    assert _local_event(data, "dup")["sys"] == 140
    assert _remote_event(bare, "dup")["sys"] == 120

    result = _sync(data, resolutions={"dup": "remote"})
    assert result["status"] == "ok", result
    assert _local_event(data, "dup")["sys"] == 120
    assert _remote_event(bare, "dup")["sys"] == 120


def test_conflict_resolution_local_wins(tmpdir):
    bare = _bare(tmpdir)
    ts = "2026-03-01T07:00:00"
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("dup", ts, sys=120), ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("dup", ts, sys=140)], bare)

    assert _sync(data)["status"] == "conflict"
    result = _sync(data, resolutions={"dup": "local"})
    assert result["status"] == "ok", result
    assert _local_event(data, "dup")["sys"] == 140
    assert _remote_event(bare, "dup")["sys"] == 140


def test_invalid_resolution_value(tmpdir):
    bare = _bare(tmpdir)
    ts = "2026-03-01T07:00:00"
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("dup", ts, sys=120), ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("dup", ts, sys=140)], bare)

    assert _sync(data)["status"] == "conflict"
    result = _sync(data, resolutions={"dup": "mine"})
    assert result["status"] == "invalid", result
    assert result["bad"] == ["dup"]


def test_offline_keeps_local_data(tmpdir):
    missing = os.path.join(str(tmpdir), "missing.git")
    data = _data_repo(tmpdir, "p", [_make_event("L1", "2026-03-01T07:00:00")],
                      missing)
    result = _sync(data)
    assert result["status"] == "offline", result
    assert _local_ids(data) == {"L1"}


def test_missing_origin_blocks(tmpdir):
    data = _data_repo(tmpdir, "p", [_make_event("L1", "2026-03-01T07:00:00")], None)
    result = _sync(data)
    assert result["status"] == "blocked", result
    assert _local_ids(data) == {"L1"}


def test_sync_initializes_fresh_device_and_pulls(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        "README.md": "keep\n",
        REMOTE: json.dumps(_make_event("R1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
    })
    root = os.path.join(str(tmpdir), "fresh")
    os.makedirs(root)
    data = os.path.join(root, "data")
    log_path = os.path.join(data, "bp-log.jsonl")

    result = sync_logic.sync(log_path, git_url=bare)
    assert result["status"] == "ok", result
    assert result["local_added"] == 0
    assert result["remote_added"] == 1
    assert os.path.isdir(os.path.join(data, ".git"))
    assert [ev["id"] for ev in logstore.read_raw(log_path)] == ["R1"]
    assert _remote_ids(bare) == {"R1"}
    assert os.path.isfile(os.path.join(data, "README.md"))
    # The code checkout beside data/ is not turned into a repository.
    assert not os.path.isdir(os.path.join(root, ".git"))


def test_sync_initializes_plain_data_dir_and_merges(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("R1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
    })
    data = os.path.join(str(tmpdir), "plain", "data")
    os.makedirs(data)
    log_path = os.path.join(data, "bp-log.jsonl")
    logstore.write_log(log_path, [_make_event("L1", "2026-03-02T07:00:00")])

    result = sync_logic.sync(log_path, git_url=bare)
    assert result["status"] == "ok", result
    assert {ev["id"] for ev in logstore.read_raw(log_path)} == {"L1", "R1"}
    assert _remote_ids(bare) == {"L1", "R1"}


def test_sync_commits_and_pushes_data_config(tmpdir):
    bare = _bare(tmpdir)
    data = _data_repo(tmpdir, "p", [_make_event("A1", "2026-03-01T07:00:00")],
                      bare)
    caliber = {"caliber_version": 1, "targets": {"waist_goal": 80}}
    with open(os.path.join(data, "config.json"), "w",
              encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps(caliber, ensure_ascii=False) + "\n")

    result = _sync(data)
    assert result["status"] == "ok", result
    show = _git(["show", "main:config.json"], bare)
    assert show.returncode == 0, show.stderr
    assert json.loads(show.stdout)["targets"]["waist_goal"] == 80


def test_sync_fresh_device_restores_config(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("R1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
        "config.json": json.dumps({"targets": {"waist_goal": 82}}) + "\n",
    })
    root = os.path.join(str(tmpdir), "fresh")
    os.makedirs(root)
    data = os.path.join(root, "data")
    log_path = os.path.join(data, "bp-log.jsonl")

    result = sync_logic.sync(log_path, git_url=bare)
    assert result["status"] == "ok", result
    with open(os.path.join(data, "config.json"), encoding="utf-8") as fh:
        assert json.load(fh)["targets"]["waist_goal"] == 82


def test_sync_local_config_wins_over_remote(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("A1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
        "config.json": json.dumps({"targets": {"waist_goal": 70}}) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("B1", "2026-03-02T07:00:00")],
                      bare)
    local_config = os.path.join(data, "config.json")
    with open(local_config, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"targets": {"waist_goal": 80}}) + "\n")

    result = _sync(data)
    assert result["status"] == "ok", result
    with open(local_config, encoding="utf-8") as fh:
        assert json.load(fh)["targets"]["waist_goal"] == 80
    show = _git(["show", "main:config.json"], bare)
    assert show.returncode == 0, show.stderr
    assert json.loads(show.stdout)["targets"]["waist_goal"] == 80


def test_sync_adopts_remote_config_when_local_clean(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("A1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
        "config.json": json.dumps({"targets": {"waist_goal": 70}}) + "\n",
    })
    data = _data_repo(tmpdir, "b", [_make_event("B1", "2026-03-02T07:00:00")],
                      bare)
    # An earlier sync left this device on the old caliber, committed cleanly.
    local_config = os.path.join(data, "config.json")
    with open(local_config, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(json.dumps({"targets": {"waist_goal": 60}}) + "\n")
    _git(["add", "-A"], data)
    _git(["commit", "-m", "old caliber"], data)

    result = _sync(data)
    assert result["status"] == "ok", result
    with open(local_config, encoding="utf-8") as fh:
        assert json.load(fh)["targets"]["waist_goal"] == 70


def test_preconditions_tolerate_missing_data_dir(tmpdir):
    root = os.path.join(str(tmpdir), "fresh")
    os.makedirs(root)
    log_path = os.path.join(root, "data", "bp-log.jsonl")

    ok, checks = sync_logic.preconditions(
        log_path, "git@example.invalid:me/data.git")
    assert ok is True
    by_name = {c["check"]: c for c in checks}
    assert by_name["repo"]["ok"] is True
    assert "自动" in by_name["repo"]["message"]

    # Without any configured remote there is still a real blocker.
    ok, checks = sync_logic.preconditions(log_path)
    assert ok is False
    assert {c["check"]: c for c in checks}["remote"]["ok"] is False


def test_progress_reports_stages(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("A1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [
        _make_event("A1", "2026-03-01T07:00:00"),
        _make_event("B1", "2026-03-02T07:00:00", arm="R"),
    ], bare)
    seen = []
    result = _sync(data, progress=lambda s, p: seen.append((s, p)))
    assert result["status"] == "ok", result
    assert seen[0][1] <= 5
    assert seen[-1] == ("同步完成", 100)
    assert any("拉取" in stage for stage, _ in seen)
    assert any("推送" in stage for stage, _ in seen)


def test_cancel_before_write_leaves_local_unchanged(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("A1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("B1", "2026-03-02T07:00:00")], bare)
    cancel = threading.Event()

    def progress(stage, _pct):
        if stage == "合并事件":
            cancel.set()

    result = _sync(data, progress=progress, cancel=cancel)
    assert result["status"] == "cancelled", result
    assert result["local_changed"] is False
    assert _local_ids(data) == {"B1"}
    assert _remote_ids(bare) == {"A1"}


def test_cancel_after_write_keeps_merged_local_log(tmpdir):
    bare = _bare(tmpdir)
    _seed_remote(bare, tmpdir, {
        REMOTE: json.dumps(_make_event("A1", "2026-03-01T07:00:00"),
                           ensure_ascii=False) + "\n",
    })
    data = _data_repo(tmpdir, "p", [_make_event("B1", "2026-03-02T07:00:00")], bare)
    cancel = threading.Event()

    def progress(stage, _pct):
        if stage == "写入本地日志":
            cancel.set()

    result = _sync(data, progress=progress, cancel=cancel)
    assert result["status"] == "cancelled", result
    assert result["local_changed"] is True
    assert _local_ids(data) == {"A1", "B1"}
    assert _remote_ids(bare) == {"A1"}


def test_preconditions_require_origin(tmpdir):
    data = _data_repo(tmpdir, "p", [], None)
    ok, checks = sync_logic.preconditions(_log_path(data))
    assert ok is False
    by_name = {c["check"]: c for c in checks}
    assert by_name["remote"]["ok"] is False
    assert by_name["repo"]["ok"] is True

    ok, checks = sync_logic.preconditions(
        _log_path(data), "git@example.invalid:me/data.git")
    assert ok is True
    assert all(c["ok"] for c in checks)


def test_github_web_url_from_ssh():
    target = "https://github.com/celestezj/SteadyBP-data"
    assert sync_logic.github_web_url(
        "git@github.com:celestezj/SteadyBP-data.git") == target
    # A local SSH alias must still infer the GitHub page from the repo path.
    assert sync_logic.github_web_url(
        "git@celestezj:celestezj/SteadyBP-data.git") == target
    assert sync_logic.github_web_url(
        "ssh://git@github.com:22/celestezj/SteadyBP-data.git") == target
    # Only SSH remotes are accepted, so credentials never become a link.
    assert sync_logic.github_web_url(
        "https://user:secret@github.com/a/b.git") is None
    assert sync_logic.github_web_url("https://github.com/a/b.git") is None
    assert sync_logic.github_web_url("javascript:alert(1)") is None
    assert sync_logic.github_web_url("/srv/git/repo.git") is None
    assert sync_logic.github_web_url("C:/work/repo") is None
    assert sync_logic.github_web_url("git@github.com:onlyowner") is None
    assert sync_logic.github_web_url(None) is None


def test_token_scrubbed(monkeypatch):
    monkeypatch.setenv("STEADYBP_GIT_TOKEN", "secret-token-xyz")
    from app.modules.sync.sync import _scrub
    assert _scrub("fatal: secret-token-xyz rejected") == "fatal: *** rejected"
    assert _scrub("fatal: https://user:secret@github.com/x") == \
        "fatal: https://***@github.com/x"
