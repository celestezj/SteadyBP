import json
import os
import tempfile
import threading
import time
import uuid

from flask import Blueprint, current_app, jsonify, request

from app.modules.sync import sync as sync_logic

bp = Blueprint("sync", __name__)

MANIFEST = {
    "id": "sync",
    "name": "同步",
    "nav": {"label": "同步", "order": 4},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": [],
    "charts": [],
}

# One sync at a time; jobs live in memory because this is a local app.
_JOBS = {}
_JOBS_LOCK = threading.Lock()
_RUN_LOCK = threading.Lock()
_ACTIVE = {"id": None}


def _local_path():
    return current_app.config["LOG_PATH"]


def _settings():
    cfg = current_app.extensions["store"].sync_config()
    return {
        "git_url": cfg.get("git_url"),
        "branch": cfg.get("branch") or "main",
        "data_path": cfg.get("data_path") or sync_logic.REMOTE_FILE,
    }


def _public_remote(ssh_url):
    web = sync_logic.github_web_url(ssh_url) if ssh_url else None
    configured = bool(web)
    return {
        "ssh_url": ssh_url if configured else None,
        "web_url": web,
        "configured": configured,
    }


def _save_ssh_url(config_path, ssh_url):
    raw = {}
    if os.path.exists(config_path):
        with open(config_path, encoding="utf-8") as fh:
            raw = json.load(fh)
    if not isinstance(raw, dict):
        raise ValueError("配置文件格式不正确")
    # Flat project-root config: only the remote is device-local, so keep any
    # branch/data_path the user set and write an explicit null when cleared.
    raw["git_url"] = ssh_url or None
    raw.setdefault("branch", "main")
    raw.setdefault("data_path", sync_logic.REMOTE_FILE)
    parent = os.path.dirname(config_path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=parent or None, prefix=".config-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(raw, fh, ensure_ascii=False, indent=2)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, config_path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _public(job):
    return {
        "id": job["id"],
        "state": job["state"],
        "stage": job["stage"],
        "progress": job["progress"],
        "result": job["result"],
    }


def _prune():
    now = time.time()
    with _JOBS_LOCK:
        finished = [(k, j) for k, j in _JOBS.items() if j["state"] != "running"]
        finished.sort(key=lambda kv: kv[1].get("finished", 0))
        while len(finished) > 20:
            key, _ = finished.pop(0)
            _JOBS.pop(key, None)
        for key, job in list(_JOBS.items()):
            if job["state"] != "running" and now - job.get("finished", now) > 3600:
                _JOBS.pop(key, None)


def _run_job(job, git_url, branch, local_path, data_path, resolutions):
    def progress(stage, pct):
        job["stage"] = stage
        if isinstance(pct, (int, float)):
            job["progress"] = int(max(0, min(100, pct)))

    try:
        with _RUN_LOCK:
            result = sync_logic.sync(
                local_path, branch=branch, resolutions=resolutions,
                progress=progress, cancel=job["cancel"],
                remote_path=data_path, git_url=git_url)
    except Exception as exc:  # keep the UI informed instead of hanging
        result = {"status": "error", "message": str(exc)}

    with _JOBS_LOCK:
        job["result"] = result
        job["state"] = "finished"
        job["finished"] = time.time()
        if _ACTIVE["id"] == job["id"]:
            _ACTIVE["id"] = None


@bp.route("/api/sync/status", methods=["GET"])
def status():
    settings = _settings()
    ok, checks = sync_logic.preconditions(_local_path(), settings["git_url"])
    return jsonify({"ok": ok, "checks": checks,
                    "remote": _public_remote(settings["git_url"])})


@bp.route("/api/sync/settings", methods=["POST"])
def save_settings():
    body = request.get_json(silent=True) or {}
    ssh_url = (body.get("ssh_url") or "").strip()
    if ssh_url and not sync_logic.github_web_url(ssh_url):
        return jsonify({
            "status": "invalid",
            "message": "请填写 SSH 形式的地址，例如 "
                       "git@github.com:you/SteadyBP-data.git",
        }), 400
    try:
        _save_ssh_url(current_app.config["SYNC_CONFIG_PATH"], ssh_url)
    except (OSError, ValueError) as exc:
        return jsonify({"status": "error",
                        "message": "无法保存配置：%s" % exc}), 500
    return jsonify({"ok": True, "remote": _public_remote(ssh_url)})


@bp.route("/api/sync/jobs", methods=["POST"])
def start_job():
    body = request.get_json(silent=True) or {}
    resolutions = body.get("resolutions")
    if resolutions is not None and not isinstance(resolutions, dict):
        return jsonify({"status": "invalid", "message": "resolutions 必须为对象"}), 400

    settings = _settings()
    _prune()
    local_path = _local_path()
    with _JOBS_LOCK:
        if _ACTIVE["id"]:
            active = _JOBS.get(_ACTIVE["id"])
            if active and active["state"] == "running":
                return jsonify({"status": "busy",
                                "message": "已有同步正在进行"}), 409
            _ACTIVE["id"] = None
        job = {
            "id": uuid.uuid4().hex,
            "state": "running",
            "stage": "准备中…",
            "progress": 0,
            "result": None,
            "cancel": threading.Event(),
            "started": time.time(),
        }
        _JOBS[job["id"]] = job
        _ACTIVE["id"] = job["id"]

    worker = threading.Thread(
        target=_run_job,
        args=(job, settings["git_url"], settings["branch"], local_path,
              settings["data_path"], resolutions),
        daemon=True)
    worker.start()
    return jsonify({"ok": True, "job": _public(job)}), 202


@bp.route("/api/sync/jobs/<job_id>", methods=["GET"])
def job_state(job_id):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return jsonify({"status": "missing",
                            "message": "同步任务不存在"}), 404
        return jsonify(_public(job))


@bp.route("/api/sync/jobs/<job_id>/cancel", methods=["POST"])
def cancel_job(job_id):
    with _JOBS_LOCK:
        job = _JOBS.get(job_id)
        if not job:
            return jsonify({"status": "missing",
                            "message": "同步任务不存在"}), 404
        if job["state"] == "running":
            job["cancel"].set()
            job["stage"] = "正在取消…"
            return jsonify({"ok": True, "state": "cancelling"})
        return jsonify({"ok": True, "state": job["state"]})


@bp.route("/api/sync", methods=["POST"])
def run_sync():
    """Blocking variant kept for scripts; the UI uses the job endpoints."""
    body = request.get_json(silent=True) or {}
    resolutions = body.get("resolutions")
    if resolutions is not None and not isinstance(resolutions, dict):
        return jsonify({"status": "invalid", "message": "resolutions 必须为对象"}), 400

    settings = _settings()
    if not _RUN_LOCK.acquire(blocking=False):
        return jsonify({"status": "busy", "message": "已有同步正在进行"}), 409
    try:
        result = sync_logic.sync(
            _local_path(), branch=settings["branch"],
            resolutions=resolutions, remote_path=settings["data_path"],
            git_url=settings["git_url"])
    finally:
        _RUN_LOCK.release()
    state = result.get("status")
    code = 200 if state == "ok" else (400 if state == "invalid" else 409)
    return jsonify(result), code
