import os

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


def _repo_path():
    return current_app.config["PROJECT_ROOT"]


def _relpath():
    log_path = current_app.config["LOG_PATH"]
    try:
        return os.path.relpath(log_path, _repo_path()).replace(os.sep, "/")
    except ValueError:
        return "data/bp-log.jsonl"


@bp.route("/api/sync/status", methods=["GET"])
def status():
    repo = _repo_path()
    ok, checks = sync_logic.preconditions(repo, _relpath())
    # The config names the data repo explicitly; the git remote is only a
    # fallback because this checkout may point at the code repo instead.
    config = current_app.extensions["store"].config()
    url = (config.get("sync") or {}).get("repo_url")
    if not sync_logic.web_url(url):
        url = sync_logic.remote_url(repo)
    remote = {"url": url, "web_url": sync_logic.web_url(url)} if url else None
    return jsonify({"ok": ok, "checks": checks, "remote": remote})


@bp.route("/api/sync", methods=["POST"])
def run_sync():
    body = request.get_json(silent=True) or {}
    resolutions = body.get("resolutions")
    if resolutions is not None and not isinstance(resolutions, dict):
        return jsonify({"status": "invalid", "message": "resolutions 必须为对象"}), 400
    result = sync_logic.sync(_repo_path(), _relpath(), resolutions=resolutions)
    status = result.get("status")
    code = 200 if status == "ok" else (400 if status == "invalid" else 409)
    return jsonify(result), code
