"""Git-based two-way sync with id-keyed union merge.

Flow: fetch -> snapshot local commit -> union merge by ``id`` -> write back ->
commit -> integrate remote ancestry -> push. Credentials are never read from or
written to the repo; any secret provided via env is scrubbed from messages.
"""

import json
import os
import subprocess

from app.core import logstore

TOKEN_ENV = "STEADYBP_GIT_TOKEN"


def _scrub(text):
    token = os.environ.get(TOKEN_ENV)
    if token and text:
        return text.replace(token, "***")
    return text


def _git(args, cwd):
    return subprocess.run(
        ["git"] + args, cwd=cwd,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        universal_newlines=True,
    )


def remote_url(repo, name="origin"):
    """Return the configured remote URL (falls back to the first remote)."""
    res = _git(["remote"], repo)
    if res.returncode != 0:
        return None
    names = [n for n in res.stdout.split() if n]
    if not names:
        return None
    if name not in names:
        name = names[0]
    got = _git(["remote", "get-url", name], repo)
    if got.returncode != 0:
        return None
    url = got.stdout.strip()
    return url or None


def web_url(url):
    """Best-effort browsable https link for common git remote forms.

    Only http(s) results are returned so the frontend never renders an
    arbitrary scheme (e.g. ``javascript:``) as a link.
    """
    if not url:
        return None
    url = url.strip()
    if url.startswith("git@") and ":" in url:
        host, path = url[4:].split(":", 1)
        url = "https://%s/%s" % (host, path)
    elif url.startswith("ssh://"):
        rest = url[len("ssh://"):]
        if "@" in rest:
            rest = rest.split("@", 1)[1]
        host, _, path = rest.partition("/")
        url = "https://%s/%s" % (host.split(":")[0], path)
    if url.startswith("http://") or url.startswith("https://"):
        if url.endswith(".git"):
            url = url[:-4]
        return url
    return None


def preconditions(repo, relpath=None):
    checks = []
    ok = True

    if os.path.isdir(os.path.join(repo, ".git")):
        checks.append({"check": "git", "ok": True, "message": "已在 git 仓库中"})
    else:
        ok = False
        checks.append({"check": "git", "ok": False, "message": "当前目录不是 git 仓库"})

    remote = _git(["remote"], repo)
    has_remote = remote.returncode == 0 and remote.stdout.strip() != ""
    if not has_remote:
        ok = False
    checks.append({
        "check": "remote", "ok": has_remote,
        "message": "已配置 git remote" if has_remote else "未配置 GitHub 私有仓库 remote",
    })

    if relpath:
        ignored = _git(["check-ignore", "-q", relpath], repo)
        is_ignored = ignored.returncode == 0
        if is_ignored:
            ok = False
        checks.append({
            "check": "data", "ok": not is_ignored,
            "message": "数据目录已被版本控制" if not is_ignored
            else "数据文件被 .gitignore 忽略，请放行 data/",
        })

    return ok, checks


def _parse_jsonl(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _commit_if_dirty(repo, relpath, message):
    _git(["add", relpath], repo)
    staged = _git(["diff", "--cached", "--quiet", "--", relpath], repo)
    if staged.returncode != 0:  # there are staged changes
        _git(["commit", "-m", message, "--", relpath], repo)


def _apply_resolutions(merged, conflicts, resolutions):
    remote_by_id = {c["id"]: c["remote"] for c in conflicts}
    out = []
    for ev in merged:
        eid = ev.get("id")
        if eid in remote_by_id and resolutions.get(eid) == "remote":
            ev = remote_by_id[eid]
        out.append(ev)
    return out


def sync(repo, relpath="data/bp-log.jsonl", resolutions=None):
    ok, checks = preconditions(repo, relpath)
    if not ok:
        return {"status": "blocked", "message": "同步前置条件不满足", "checks": checks}

    branch = _git(["rev-parse", "--abbrev-ref", "HEAD"], repo).stdout.strip()
    if not branch or branch == "HEAD":
        return {"status": "blocked", "message": "无法确定当前分支", "checks": checks}

    # Snapshot local changes before touching anything.
    _commit_if_dirty(repo, relpath, "sync: local snapshot")

    fetched = _git(["fetch", "origin"], repo)
    if fetched.returncode != 0:
        return {"status": "offline", "checks": checks,
                "message": _scrub(fetched.stderr.strip() or "网络或认证失败，本地数据未改动")}

    remote_ref = "origin/" + branch
    remote_path = relpath.replace(os.sep, "/")
    remote_events = []
    show = _git(["show", remote_ref + ":" + remote_path], repo)
    if show.returncode == 0:
        remote_events = _parse_jsonl(show.stdout)

    local_path = os.path.join(repo, relpath)
    local_events = logstore.read_raw(local_path) if os.path.exists(local_path) else []

    merged, conflicts = logstore.merge_by_id(local_events, remote_events)
    if conflicts:
        resolutions = resolutions or {}
        bad = [k for k, v in resolutions.items() if v not in ("local", "remote")]
        if bad:
            return {"status": "invalid", "checks": checks, "bad": bad,
                    "message": "裁决值必须为 local 或 remote"}
        pending = [c for c in conflicts if c["id"] not in resolutions]
        if pending:
            return {"status": "conflict", "checks": checks, "conflicts": pending}
        merged = _apply_resolutions(merged, conflicts, resolutions)

    local_ids = set(ev.get("id") for ev in local_events)
    remote_ids = set(ev.get("id") for ev in remote_events)
    local_added = len([i for i in local_ids if i not in remote_ids])
    remote_added = len([i for i in remote_ids if i not in local_ids])

    logstore.write_log(local_path, merged)
    _commit_if_dirty(repo, relpath, "sync: merge events by id")

    # Bring remote history into ancestry without a line-level merge so push can
    # fast-forward; keep our (already-merged) tree via the 'ours' strategy.
    verify = _git(["rev-parse", "--verify", remote_ref], repo)
    if verify.returncode == 0:
        ancestor = _git(["merge-base", "--is-ancestor", remote_ref, "HEAD"], repo)
        if ancestor.returncode != 0:
            _git(["merge", "-s", "ours", "--no-edit", remote_ref], repo)

    pushed = _git(["push", "origin", branch], repo)
    if pushed.returncode != 0:
        return {"status": "push_failed", "checks": checks,
                "local_added": local_added, "remote_added": remote_added,
                "message": _scrub(pushed.stderr.strip() or "推送失败，本地数据已保留")}

    return {"status": "ok", "checks": checks,
            "local_added": local_added, "remote_added": remote_added}
