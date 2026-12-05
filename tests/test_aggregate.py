import pytest

from app.analysis import aggregate
from app.core.config import default_config
from app.core.events import make_reading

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
