from flask import Blueprint, current_app, jsonify, request

from app.analysis import aggregate
from app.analysis.fitting import fit_poly, clamp_degree

bp = Blueprint("analysis", __name__)

MANIFEST = {
    "id": "analysis",
    "name": "分析",
    "nav": {"label": "分析", "order": 3},
    "blueprint": bp,
    "url_prefix": "",
    "event_types": [],
    "charts": ["trend"],
}


def _store():
    return current_app.extensions["store"]


@bp.route("/api/analysis", methods=["POST"])
def run_analysis():
    store = _store()
    config = store.config()
    params = request.get_json(force=True) or {}
    events = store.read().events
    try:
        result = aggregate.analyze(events, params, config)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result)


@bp.route("/api/analysis/drilldown", methods=["GET"])
def drilldown():
    store = _store()
    config = store.config()
    day_str = request.args.get("date")
    if not day_str:
        return jsonify({"error": "date is required"}), 400
    try:
        payload = aggregate.drilldown(store.read().events, day_str, config)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(payload)


@bp.route("/api/fit", methods=["POST"])
def fit():
    data = request.get_json(force=True) or {}
    xs = data.get("xs") or []
    ys = data.get("ys") or []
    degree = data.get("degree", 2)
    eval_xs = data.get("eval_xs")
    if len(xs) != len(ys):
        return jsonify({"error": "xs and ys length mismatch"}), 400
    if eval_xs is not None and not isinstance(eval_xs, list):
        return jsonify({"error": "eval_xs must be a list"}), 400
    fitted = fit_poly(xs, ys, degree, eval_xs)
    return jsonify({"fitted": fitted, "degree": clamp_degree(degree)})
