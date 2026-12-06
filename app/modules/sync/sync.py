"""Sync the private data repository that lives at ``data/``.

``data/`` is its own git repository; its ``origin`` points at the private
SteadyBP-data repo. The project checkout ignores ``data/`` entirely, so syncing
never reads, commits to, or pushes the code repository.

Flow: read local log -> fetch origin -> union merge by ``id`` -> write the
merged log atomically -> commit the local snapshot -> record a ``ours`` merge
when the remote advanced -> push. Only the data log is transferred.
"""

import json
import os
import re
import subprocess
import tempfile

from app.core import logstore

TOKEN_ENV = "STEADYBP_GIT_TOKEN"
DATA_FILE = "data/bp-log.jsonl"
# Path of the log inside the private data repo (the data repo root).
REMOTE_FILE = "bp-log.jsonl"
# Analysis caliber, shared across devices through the data repo.
CONFIG_FILE = "config.json"
IDENTITY = {
    "GIT_AUTHOR_NAME": "SteadyBP Sync",
    "GIT_AUTHOR_EMAIL": "steadybp@localhost",
    "GIT_COMMITTER_NAME": "SteadyBP Sync",
    "GIT_COMMITTER_EMAIL": "steadybp@localhost",
}


def _scrub(text):
    token = os.environ.get(TOKEN_ENV)
    if text and token:
        text = text.replace(token, "***")
    if text:
        # Never echo credentials embedded in an https remote.
        text = re.sub(r"(https?://)[^/@\s]+@", r"\1***@", text)
    return text


def _run(args, cwd=None, git_dir=None, env_extra=None):
    env = os.environ.copy()
    if env_extra:
        env.update(env_extra)
    cmd = ["git"]
    if git_dir:
        cmd.extend(["--git-dir", git_dir])
    cmd.extend(args)
    return subprocess.run(
        cmd, cwd=cwd, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        encoding="utf-8", errors="replace",
    )


_SSH_URL_RE = re.compile(
    r"^ssh://(?:[A-Za-z0-9._-]+@)?([A-Za-z0-9.-]+)(?::\d+)?/(.+)$")
_SSH_SCP_RE = re.compile(r"^(?:[A-Za-z0-9._-]+@)?([A-Za-z0-9.-]+):(.+)$")


def _ssh_repo_path(url):
    """Return ``owner/repo`` from an SSH git remote, or None if not SSH."""
    s = (url or "").strip()
    if not s or re.match(r"^[A-Za-z]:[\\/]", s) or s.startswith(("/", ".", "~")):
        return None
    if "://" in s and not s.startswith("ssh://"):
        return None
    m = _SSH_URL_RE.match(s) or _SSH_SCP_RE.match(s)
    if not m:
        return None
    path = m.group(2).strip("/")
    if path.endswith(".git"):
        path = path[:-4]
    parts = [p for p in path.split("/") if p]
    if len(parts) < 2:
        return None
    return "/".join(parts)


def github_web_url(ssh_url):
    """``https://github.com/<owner>/<repo>`` for an SSH remote, else None.

    The SSH host may be a local alias (``git@celestezj:celestezj/repo.git``),
    so the page URL is derived from the repository path, not the host. Only
    SSH remotes are accepted, which also keeps any embedded credentials out
    of the client.
    """
    path = _ssh_repo_path(ssh_url)
    return ("https://github.com/" + path) if path else None


def _data_dir(local_path):
    return os.path.dirname(os.path.abspath(local_path))


def _git(data_dir, args, env_extra=None):
    return _run(args, cwd=data_dir, env_extra=env_extra)


def _toplevel(data_dir):
    r = _git(data_dir, ["rev-parse", "--show-toplevel"])
    return r.stdout.strip() if r.returncode == 0 else None


def _origin_url(data_dir):
    r = _git(data_dir, ["remote", "get-url", "origin"])
    return r.stdout.strip() if r.returncode == 0 else None


def _is_standalone_repo(data_dir):
    """True when ``data_dir`` is itself a git work tree root.

    Never raises: the status check must survive a fresh checkout where data/
    does not exist yet.
    """
    if not os.path.isdir(data_dir):
        return False
    try:
        top = _toplevel(data_dir)
    except OSError:
        return False
    return top is not None and (
        os.path.realpath(top) == os.path.realpath(data_dir))


def _ensure_repo(data_dir, branch):
    """Make ``data_dir`` a standalone repository on ``branch``.

    A fresh device has only the code checkout. Creating data/ here lets the
    first sync fetch and pull the private data repository. Existing files
    (such as a local log) are left in place. Returns an error message or
    ``None``.
    """
    if os.path.exists(data_dir) and not os.path.isdir(data_dir):
        return "data 路径已存在且不是目录"
    try:
        os.makedirs(data_dir, exist_ok=True)
    except OSError as exc:
        return "无法创建 data 目录：%s" % exc
    try:
        top = _toplevel(data_dir)
    except OSError:
        return "未找到 git 命令，无法初始化 data/ 仓库"
    if top is not None and os.path.realpath(top) == os.path.realpath(data_dir):
        return None
    init = _git(data_dir, ["init", "-q"])
    if init.returncode != 0:
        return _scrub(init.stderr.strip() or "无法初始化 data 仓库")
    ref = _git(data_dir, ["symbolic-ref", "HEAD",
                          "refs/heads/" + (branch or "main")])
    if ref.returncode != 0:
        return _scrub(ref.stderr.strip() or "无法设置 data 仓库分支")
    return None


def preconditions(local_path, git_url=None):
    checks = []
    ok = True

    try:
        ver = _run(["--version"])
        has_git = ver.returncode == 0
    except OSError:
        has_git = False
    if not has_git:
        ok = False
    checks.append({
        "check": "git", "ok": has_git,
        "message": "git 可用" if has_git else "未找到 git 命令",
    })

    data_dir = _data_dir(local_path)
    # Sync initializes data/ itself, so a missing or uninitialized directory
    # is not a blocker as long as git is available.
    standalone = has_git and _is_standalone_repo(data_dir)
    if not has_git:
        repo_ok = False
        repo_msg = "无法初始化 data/（git 不可用）"
    elif standalone:
        repo_ok = True
        repo_msg = "data/ 是独立数据仓库"
    elif os.path.isdir(data_dir):
        repo_ok = True
        repo_msg = "data/ 尚未初始化，首次同步会自动初始化为独立仓库"
    else:
        repo_ok = True
        repo_msg = "data/ 尚未创建，首次同步会自动创建并拉取远端数据"
    if not repo_ok:
        ok = False
    checks.append({"check": "repo", "ok": repo_ok, "message": repo_msg})

    origin = None
    if has_git and os.path.isdir(data_dir):
        try:
            origin = _origin_url(data_dir)
        except OSError:
            origin = None
    has_remote = bool(origin or git_url)
    if not has_remote:
        ok = False
    checks.append({
        "check": "remote", "ok": has_remote,
        "message": ("已配置私有数据仓库" if has_remote
                    else "未配置数据仓库（在同步页填写 SSH 地址）"),
    })

    parent = os.path.dirname(local_path)
    if os.path.isdir(parent):
        data_ok = os.access(parent, os.W_OK)
        data_msg = "本地数据目录可写" if data_ok else "本地数据目录不可写"
    elif os.path.isdir(os.path.dirname(parent)):
        data_ok = os.access(os.path.dirname(parent), os.W_OK)
        data_msg = ("本地项目目录可写，首次同步会创建 data/" if data_ok
                    else "无法在本地创建 data/ 目录")
    else:
        data_ok = False
        data_msg = "本地项目目录不存在"
    if not data_ok:
        ok = False
    checks.append({"check": "data", "ok": data_ok, "message": data_msg})

    return ok, checks


def _parse_jsonl(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            out.append(json.loads(line))
    return out


def _apply_resolutions(merged, conflicts, resolutions):
    remote_by_id = {c["id"]: c["remote"] for c in conflicts}
    out = []
    for ev in merged:
        eid = ev.get("id")
        if eid in remote_by_id and resolutions.get(eid) == "remote":
            ev = remote_by_id[eid]
        out.append(ev)
    return out


def _counts(local_events, remote_events):
    local_ids = set(ev.get("id") for ev in local_events)
    remote_ids = set(ev.get("id") for ev in remote_events)
    return len(local_ids - remote_ids), len(remote_ids - local_ids)


def _write_text_atomic(path, text):
    parent = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=parent or None, prefix=".sync-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _config_is_clean(data_dir, rel):
    """True when the config is tracked and untouched since the last sync."""
    tracked = _git(data_dir, ["ls-files", "--error-unmatch", "--", rel])
    if tracked.returncode != 0:
        return False
    diff = _git(data_dir, ["diff", "--quiet", "HEAD", "--", rel])
    return diff.returncode == 0


def _is_cancelled(cancel):
    return bool(cancel is not None and cancel.is_set())


def _cancelled(stage, local_changed=False, local_added=0, remote_added=0):
    message = ("已取消：本地已合并但未推送，下次同步会继续" if local_changed
               else "已取消：本地数据未改动，远端未受影响")
    return {
        "status": "cancelled", "stage": stage, "message": message,
        "local_changed": local_changed, "pushed": False,
        "local_added": local_added, "remote_added": remote_added,
    }


def sync(local_path, branch="main", resolutions=None, progress=None,
         cancel=None, remote_path=REMOTE_FILE, git_url=None):
    """Merge the local log with the private data repo and push it back.

    All git commands run inside the directory that holds ``local_path``, which
    must be the root of its own repository. ``remote_path`` is the log's path
    inside that repo. ``progress(stage, percent)`` reports stages; ``cancel``
    is a ``threading.Event`` checked between steps. A cancelled run never
    interrupts a running git command and never leaves the log half-written.
    """
    def report(stage, pct):
        if progress is not None:
            try:
                progress(stage, pct)
            except Exception:
                pass

    def result(status, **extra):
        out = {"status": status, "checks": checks}
        out.update(extra)
        return out

    report("检查同步配置", 3)
    data_dir = _data_dir(local_path)
    branch = branch or "main"
    checks = []
    try:
        has_git = _run(["--version"]).returncode == 0
    except OSError:
        has_git = False
    if has_git:
        # Fresh device: only the code checkout exists. Make data/ a repo so
        # this first sync can fetch and pull the private data repository.
        init_err = _ensure_repo(data_dir, branch)
        if init_err:
            return result("blocked", message=init_err)
    ok, checks = preconditions(local_path, git_url)
    if not ok:
        return result("blocked", message="同步前置条件不满足")
    if _is_cancelled(cancel):
        return _cancelled("检查同步配置")

    remote_path = (remote_path or REMOTE_FILE).replace(os.sep, "/")
    rel = os.path.relpath(local_path, data_dir).replace(os.sep, "/")
    if rel != remote_path:
        return result("error",
                      message="配置的 data_path（%s）与本地日志位置（%s）不一致"
                              % (remote_path, rel))

    # The address configured on the sync page is authoritative: keep data/'s
    # origin in step with it so edits take effect on the next run.
    current_origin = _origin_url(data_dir)
    if git_url and current_origin != git_url:
        if current_origin is None:
            update = _git(data_dir, ["remote", "add", "origin", git_url])
        else:
            update = _git(data_dir, ["remote", "set-url", "origin", git_url])
        if update.returncode != 0:
            return result("error", message=_scrub(
                update.stderr.strip() or "无法配置数据仓库 origin"))

    report("读取本地日志", 15)
    local_events = (logstore.read_raw(local_path)
                    if os.path.exists(local_path) else [])
    if _is_cancelled(cancel):
        return _cancelled("读取本地日志")

    ls = _git(data_dir, ["ls-remote", "--heads", "origin",
                         "refs/heads/" + branch])
    if ls.returncode != 0:
        return result("offline", message=_scrub(
            ls.stderr.strip() or "无法连接数据仓库，本地数据未改动"))
    has_remote = bool(ls.stdout.strip())

    remote_events = []
    if has_remote:
        if _is_cancelled(cancel):
            return _cancelled("连接数据仓库")
        report("拉取数据仓库", 30)
        fetch = _git(data_dir, [
            "fetch", "origin",
            "refs/heads/%s:refs/remotes/origin/%s" % (branch, branch)])
        if fetch.returncode != 0:
            return result("offline", message=_scrub(
                fetch.stderr.strip() or "拉取数据仓库失败，本地数据未改动"))

        report("读取远端日志", 40)
        show = _git(data_dir, [
            "show", "refs/remotes/origin/%s:%s" % (branch, remote_path)])
        if show.returncode == 0:
            remote_events = _parse_jsonl(show.stdout)
        if _is_cancelled(cancel):
            return _cancelled("读取远端日志")

    report("合并事件", 50)
    local_added, remote_added = _counts(local_events, remote_events)
    merged, conflicts = logstore.merge_by_id(local_events, remote_events)
    if conflicts:
        resolutions = resolutions or {}
        bad = [k for k, v in resolutions.items()
               if v not in ("local", "remote")]
        if bad:
            return result("invalid", bad=bad,
                          message="裁决值必须为 local 或 remote")
        pending = [c for c in conflicts if c["id"] not in resolutions]
        if pending:
            return result("conflict", conflicts=pending, local_changed=False,
                          pushed=False)
        merged = _apply_resolutions(merged, conflicts, resolutions)
    if _is_cancelled(cancel):
        return _cancelled("合并事件", local_added=local_added,
                          remote_added=remote_added)

    local_changed = merged != local_events
    if local_changed:
        logstore.write_log(local_path, merged)
    report("写入本地日志", 60)
    if _is_cancelled(cancel):
        return _cancelled("写入本地日志", local_changed=local_changed,
                          local_added=local_added, remote_added=remote_added)

    local_config = os.path.join(data_dir, CONFIG_FILE)
    if has_remote:
        tree = _git(data_dir, ["ls-tree", "-r", "--name-only",
                                "refs/remotes/origin/" + branch])
        remote_paths = [p.strip() for p in tree.stdout.splitlines() if p.strip()]
        if CONFIG_FILE in remote_paths:
            show_cfg = _git(data_dir, ["show", "refs/remotes/origin/%s:%s"
                                       % (branch, CONFIG_FILE)])
            if show_cfg.returncode != 0:
                return result("error", local_changed=local_changed,
                              pushed=False, local_added=local_added,
                              remote_added=remote_added,
                              message=_scrub(show_cfg.stderr.strip() or
                                             "无法读取远端配置文件"))
            local_text = None
            if os.path.exists(local_config):
                with open(local_config, encoding="utf-8") as fh:
                    local_text = fh.read()
            # Adopt the remote caliber when this device never edited its copy
            # since the last sync, so changes made elsewhere propagate. A
            # genuine local edit (or a not-yet-tracked config) wins instead.
            if local_text is None or (
                    _config_is_clean(data_dir, CONFIG_FILE)
                    and local_text != show_cfg.stdout):
                try:
                    _write_text_atomic(local_config, show_cfg.stdout)
                except OSError as exc:
                    return result("error", local_changed=local_changed,
                                  pushed=False, local_added=local_added,
                                  remote_added=remote_added,
                                  message="无法写入本地配置：%s" % exc)

        # Keep unrelated remote files (README, .gitattributes) in our tree.
        # The log already holds the union; the config was handled above.
        others = [p for p in remote_paths
                  if p != remote_path and p != CONFIG_FILE]
        if others:
            bring = _git(data_dir, ["checkout",
                                    "refs/remotes/origin/" + branch,
                                    "--"] + others)
            if bring.returncode != 0:
                return result("error", local_changed=local_changed,
                              pushed=False, local_added=local_added,
                              remote_added=remote_added,
                              message=_scrub(bring.stderr.strip() or
                                             "无法读取远端仓库文件"))

    report("记录本地快照", 72)
    add = _git(data_dir, ["add", "--", remote_path])
    if add.returncode != 0:
        return result("error", message=_scrub(
            add.stderr.strip() or "无法暂存本地日志"))
    if os.path.exists(local_config):
        # Force-add: the caliber is meant to be tracked, and an old device may
        # still carry an ignore rule for it from before it moved into the repo.
        add = _git(data_dir, ["add", "-f", "--", CONFIG_FILE])
        if add.returncode != 0:
            return result("error", message=_scrub(
                add.stderr.strip() or "无法暂存分析口径配置"))
    staged = _git(data_dir, ["diff", "--cached", "--quiet"])
    if staged.returncode not in (0, 1):
        return result("error", message=_scrub(
            staged.stderr.strip() or "无法读取本地仓库状态"))
    if staged.returncode == 1:
        commit = _git(data_dir, [
            "commit", "-m", "sync: local +%d, remote +%d"
            % (local_added, remote_added)], env_extra=IDENTITY)
        if commit.returncode != 0:
            return result("error", message=_scrub(
                commit.stderr.strip() or "无法生成本地快照"))
    if _is_cancelled(cancel):
        return _cancelled("记录本地快照", local_changed=local_changed,
                          local_added=local_added, remote_added=remote_added)

    if has_remote:
        # Our tree already holds the union; record the remote tip as a parent
        # when it is not an ancestor, so the push stays fast-forward.
        ancestor = _git(data_dir, [
            "merge-base", "--is-ancestor",
            "refs/remotes/origin/" + branch, "HEAD"])
        if ancestor.returncode != 0:
            merge = _git(data_dir, [
                "merge", "--no-ff", "--allow-unrelated-histories", "-s", "ours",
                "refs/remotes/origin/" + branch,
                "-m", "sync: merge remote %s" % branch], env_extra=IDENTITY)
            if merge.returncode != 0:
                return result("error", local_changed=local_changed,
                              pushed=False, local_added=local_added,
                              remote_added=remote_added,
                              message=_scrub(merge.stderr.strip() or
                                             "无法合并远端历史"))
    if _is_cancelled(cancel):
        return _cancelled("合并远端历史", local_changed=local_changed,
                          local_added=local_added, remote_added=remote_added)

    report("推送数据仓库", 88)
    push = _git(data_dir, ["push", "origin", "HEAD:refs/heads/" + branch])
    if push.returncode != 0:
        return result("push_failed", local_changed=local_changed, pushed=False,
                      local_added=local_added, remote_added=remote_added,
                      message=_scrub(push.stderr.strip() or
                                     "推送失败，本地数据已保留"))

    report("同步完成", 100)
    return result("ok", local_changed=local_changed, pushed=True,
                  local_added=local_added, remote_added=remote_added)
