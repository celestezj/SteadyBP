import pytest

from app.analysis import aggregate
from app.core.config import default_config
from app.core.events import make_reading, make_body

ALL = ["early", "noon", "afternoon", "evening"]


def rd(arm, sys, dia, ts, hr=None):
    return make_reading(arm, sys, dia, hr=hr, ts=ts)


def cfg():
    return default_config()


def _series(res, key):
    for s in res["series"]:
        if s["key"] == key:
            return s
    raise AssertionError("series %r not found" % key)


def test_mean_equal_weight_per_session():
    events = [
        rd("L", 131, 90, "2026-03-05T07:00:00"),
        rd("L", 129, 88, "2026-03-05T07:20:00"),
        rd("L", 135, 92, "2026-03-05T19:00:00"),
    ]
    res = aggregate.analyze(
        events, {"periods": ["early", "evening"], "sources": ["L"],
                 "aggregations": ["mean"]}, cfg())
    assert abs(_series(res, "sys")["points"][0]["y"] - 132.5) < 1e-6


def test_extremes_per_reading():
    events = [
        rd("L", 131, 80, "2026-03-05T07:00:00"),
        rd("L", 145, 95, "2026-03-05T07:20:00"),
        rd("L", 120, 70, "2026-03-05T19:00:00"),
    ]
    max_res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L"], "aggregations": ["max"]}, cfg())
    min_res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L"], "aggregations": ["min"]}, cfg())
    assert _series(max_res, "sys")["points"][0]["y"] == 145
    assert _series(min_res, "sys")["points"][0]["y"] == 120


def test_source_only_hr():
    events = [rd("L", 130, 80, "2026-03-05T07:00:00", hr=70)]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["HR"], "aggregations": ["mean"]}, cfg())
    assert [s["key"] for s in res["series"]] == ["hr"]
    assert res["reference_lines"] is None


def test_source_none_draws_nothing():
    events = [rd("L", 130, 80, "2026-03-05T07:00:00")]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": [], "aggregations": []}, cfg())
    assert res["series"] == []


def test_two_arms_merged():
    events = [
        rd("L", 130, 80, "2026-03-05T07:00:00"),
        rd("R", 135, 85, "2026-03-05T07:10:00"),
    ]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L", "R"], "aggregations": ["mean"]}, cfg())
    assert [s["key"] for s in res["series"]] == ["sys", "dia"]


def test_filter_early_left_arm():
    events = [
        rd("L", 130, 80, "2026-03-05T07:00:00"),
        rd("R", 150, 90, "2026-03-05T07:10:00"),
        rd("L", 140, 95, "2026-03-05T19:00:00"),
    ]
    res = aggregate.analyze(
        events, {"periods": ["early"], "sources": ["L"], "aggregations": ["mean"]}, cfg())
    assert _series(res, "sys")["points"][0]["y"] == 130


def test_dual_axis_assignment():
    events = [rd("L", 130, 80, "2026-03-05T07:00:00", hr=70)]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L", "HR"], "aggregations": ["mean"]}, cfg())
    axes = {s["key"]: s["axis"] for s in res["series"]}
    assert axes["sys"] == "left" and axes["dia"] == "left" and axes["hr"] == "right"
    assert res["yAxes"]["left"]["unit"] == "mmHg"
    assert res["yAxes"]["right"]["unit"] == "bpm"


def test_flat_equal_division():
    events = [rd("L", 120 + i, 80, "2026-03-05T07:%02d:00" % (i * 10)) for i in range(5)]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L"], "aggregations": []}, cfg())
    xs = [p["x"] for p in _series(res, "sys")["points"]]
    expected = [0.1, 0.3, 0.5, 0.7, 0.9]
    assert len(xs) == 5
    for a, b in zip(xs, expected):
        assert abs(a - b) < 1e-6


def test_flat_records_match_the_filters():
    events = [
        rd("L", 130, 80, "2026-03-05T07:00:00", hr=70),
        rd("R", 150, 90, "2026-03-05T07:10:00", hr=75),
        rd("L", 140, 95, "2026-03-05T19:00:00", hr=80),
    ]
    # Early + left arm only: one record, measurement only, no HR.
    res = aggregate.analyze(
        events, {"periods": ["early"], "sources": ["L"],
                 "aggregations": []}, cfg())
    assert res["mode"] == "flat"
    assert res["records"] == [
        {"time": "2026-03-05 07:00", "sys": 130, "dia": 80}]

    # Adding HR puts the reading's HR on the same record.
    res = aggregate.analyze(
        events, {"periods": ["early"], "sources": ["L", "HR"],
                 "aggregations": []}, cfg())
    assert res["records"] == [
        {"time": "2026-03-05 07:00", "sys": 130, "dia": 80, "hr": 70}]

    # HR alone plots every arm's reading and copies HR only.
    res = aggregate.analyze(
        events, {"periods": ["early"], "sources": ["HR"],
                 "aggregations": []}, cfg())
    assert res["records"] == [
        {"time": "2026-03-05 07:00", "hr": 70},
        {"time": "2026-03-05 07:10", "hr": 75},
    ]


def test_cross_cartesian_and_hr_subplot():
    events = [
        rd("L", 130, 80, "2026-03-05T07:00:00", hr=70),
        rd("R", 135, 85, "2026-03-05T07:10:00", hr=72),
    ]
    res = aggregate.analyze(events, {
        "cross": True, "periods": ALL,
        "sources": ["L", "R", "HR"],
        "aggregations": ["mean", "min", "max"],
    }, cfg())
    assert len(res["subplots"]) == 36
    hr_sub = [s for s in res["subplots"]
              if s["period"] == "early" and s["source"] == "HR" and s["agg"] == "max"][0]
    assert [x["key"] for x in hr_sub["series"]] == ["hr"]
    assert hr_sub["reference_lines"] is None


def test_cross_empty_dimension_raises():
    events = [rd("L", 130, 80, "2026-03-05T07:00:00")]
    with pytest.raises(ValueError):
        aggregate.analyze(events, {
            "cross": True, "periods": ALL, "sources": ["L"], "aggregations": [],
        }, cfg())


def test_gap_marks_dashed():
    events = [
        rd("L", 130, 80, "2026-03-05T07:00:00"),
        rd("L", 132, 82, "2026-03-08T07:00:00"),
    ]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L"], "aggregations": ["mean"]}, cfg())
    pts = _series(res, "sys")["points"]
    assert len(pts) == 2
    assert pts[0]["dash_next"] is True
    assert pts[1]["dash_next"] is False


def test_reference_lines_present_for_bp():
    events = [rd("L", 130, 80, "2026-03-05T07:00:00")]
    res = aggregate.analyze(
        events, {"periods": ALL, "sources": ["L"], "aggregations": ["mean"]}, cfg())
    assert res["reference_lines"]["sys"] == [130, 140]
    assert res["reference_lines"]["dia"] == [80, 90]


def test_body_weight_daily_mean_and_gap():
    events = [
        make_body(weight=70, ts="2026-03-01T07:00:00"),
        make_body(weight=72, ts="2026-03-01T20:00:00"),
        make_body(weight=69.5, ts="2026-03-04T07:00:00"),
    ]
    res = aggregate.analyze(events, {"body": ["weight"]}, cfg())
    assert res["mode"] == "body"
    assert len(res["subplots"]) == 1
    sub = res["subplots"][0]
    assert sub["metric"] == "weight"
    assert sub["series"][0]["key"] == "weight"
    pts = sub["series"][0]["points"]
    assert [p["y"] for p in pts] == [71.0, 69.5]
    assert [p["x"] for p in pts] == [0, 3]
    assert pts[0]["dash_next"] is True
    # Full span is returned so the frontend can fill missing days.
    assert len(sub["days"]) == 4


def test_body_metrics_have_independent_windows():
    events = [
        make_body(weight=70, ts="2026-03-01T07:00:00"),
        make_body(waist=88, ts="2026-03-10T07:00:00"),
    ]
    res = aggregate.analyze(events, {"body": ["weight", "waist"]}, cfg())
    subs = {s["metric"]: s for s in res["subplots"]}
    assert set(subs) == {"weight", "waist"}
    assert len(subs["weight"]["days"]) == 1
    assert subs["waist"]["series"][0]["points"][0]["x"] == 0


def test_body_ignores_bp_parameters():
    events = [
        make_body(weight=70, ts="2026-03-01T07:00:00"),
        rd("L", 130, 80, "2026-03-01T07:00:00"),
    ]
    res = aggregate.analyze(events, {
        "body": ["weight"], "cross": True,
        "periods": [], "sources": [], "aggregations": [],
    }, cfg())
    assert res["mode"] == "body"


def test_body_metric_without_records_is_empty():
    events = [make_body(weight=70, ts="2026-03-01T07:00:00")]
    res = aggregate.analyze(events, {"body": ["waist"]}, cfg())
    sub = res["subplots"][0]
    assert sub["metric"] == "waist"
    assert sub["series"][0]["points"] == []
    assert sub["days"] == []


def test_drilldown_structure():
    events = [
        rd("L", 131, 90, "2026-03-05T07:00:00"),
        rd("R", 135, 92, "2026-03-05T07:20:00"),
        rd("L", 140, 95, "2026-03-05T19:00:00"),
    ]
    payload = aggregate.drilldown(events, "2026-03-05", cfg())
    assert payload["date"] == "2026-03-05"
    assert len(payload["sessions"]) == 2
    early = [s for s in payload["sessions"] if s["period"] == "early"][0]
    assert len(early["readings"]) == 2
    assert early["mean"]["sys"] == 133.0
