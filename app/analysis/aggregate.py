"""Derived trend analysis computed at read time from raw readings.

Nothing here is persisted: sessions, period labels, aggregations, gaps and
fits are recomputed on every request from the source event log + caliber config.
"""

import math
from datetime import datetime, timedelta

from .timeperiod import (
    PERIOD_ORDER,
    PERIOD_LABELS,
    parse_ts,
    bio_day,
    minute_in_bioday,
    period_of,
    day_list,
)
from .clustering import cluster_times

AGG_LABELS = {"mean": "均值", "min": "最小值", "max": "最大值"}
SOURCE_LABELS = {"L": "左臂", "R": "右臂", "HR": "心率"}
BODY_METRICS = {"weight": ("体重", "kg"), "waist": ("腰围", "cm")}


def load_readings(events, start_hour=5):
    out = []
    for ev in events:
        if ev.get("type") != "reading":
            continue
        try:
            dt = parse_ts(ev["ts"])
        except (ValueError, KeyError):
            continue
        if ev.get("sys") is None or ev.get("dia") is None:
            continue
        out.append({
            "raw": ev,
            "dt": dt,
            "bio_day": bio_day(dt, start_hour),
            "minute": minute_in_bioday(dt, start_hour),
            "arm": ev.get("arm"),
            "sys": ev.get("sys"),
            "dia": ev.get("dia"),
            "hr": ev.get("hr"),
        })
    out.sort(key=lambda r: r["dt"])
    return out


def build_sessions(day_readings, config):
    """Cluster one day's readings into big sessions. Returns (sessions, merged)."""
    if not day_readings:
        return [], False
    rs = sorted(day_readings, key=lambda r: r["minute"])
    times = [r["minute"] for r in rs]
    groups, merged = cluster_times(
        times,
        config["cluster"]["penalty"],
        config["cluster"]["max_k"],
    )
    sessions = []
    for group in groups:
        members = [rs[i] for i in group]
        first = min(members, key=lambda r: r["minute"])
        sessions.append({
            "readings": members,
            "minute": first["minute"],
            "first_dt": first["dt"],
            "period": period_of(first["dt"], config["periods"]),
        })
    sessions.sort(key=lambda s: s["minute"])
    return sessions, merged


def day_sessions_map(readings, config):
    grouped = {}
    for r in readings:
        grouped.setdefault(r["bio_day"], []).append(r)
    sessions_map = {}
    merged_days = {}
    for d, rs in grouped.items():
        sessions, merged = build_sessions(rs, config)
        sessions_map[d] = sessions
        merged_days[d] = merged
    return sessions_map, merged_days


def _selected_arms(sources):
    return [s for s in sources if s in ("L", "R")]


def _arm_day_value(sessions, metric, arms, agg):
    if not arms:
        return None
    if agg == "mean":
        means = []
        for s in sessions:
            vals = [r[metric] for r in s["readings"]
                    if r["arm"] in arms and r.get(metric) is not None]
            if vals:
                means.append(sum(vals) / float(len(vals)))
        if not means:
            return None
        return sum(means) / float(len(means))
    vals = []
    for s in sessions:
        for r in s["readings"]:
            if r["arm"] in arms and r.get(metric) is not None:
                vals.append(r[metric])
    if not vals:
        return None
    return min(vals) if agg == "min" else max(vals)


def _hr_day_value(sessions, arms, agg):
    def hrs(session):
        return [r["hr"] for r in session["readings"]
                if r.get("hr") is not None and (not arms or r["arm"] in arms)]

    if agg == "mean":
        means = []
        for s in sessions:
            vals = hrs(s)
            if vals:
                means.append(sum(vals) / float(len(vals)))
        if not means:
            return None
        return sum(means) / float(len(means))
    vals = []
    for s in sessions:
        vals.extend(hrs(s))
    if not vals:
        return None
    return min(vals) if agg == "min" else max(vals)


def _parse_date(value):
    return datetime.strptime(value, "%Y-%m-%d").date()


def _mark_gaps(points):
    for i, point in enumerate(points):
        point["dash_next"] = False
        if i + 1 < len(points):
            cur = _parse_date(point["date"])
            nxt = _parse_date(points[i + 1]["date"])
            if (nxt - cur).days > 1:
                point["dash_next"] = True


def _days_payload(days, day0):
    return [{"x": (d - day0).days, "date": d.isoformat()} for d in days]


def _y_axes(want_arms, want_hr):
    axes = {}
    if want_arms:
        axes["left"] = {"unit": "mmHg", "name": "血压"}
    if want_hr:
        axes["right"] = {"unit": "bpm", "name": "心率"}
    return axes


def _period_sessions(sessions_map, day, periods):
    return [s for s in sessions_map.get(day, []) if s["period"] in periods]


def build_aggregate(sessions_map, days, day0, periods, sources, agg, config):
    arms = _selected_arms(sources)
    want_arms = bool(arms)
    want_hr = "HR" in sources
    series = []
    if want_arms:
        for metric, name in (("sys", "高压"), ("dia", "低压")):
            points = []
            for d in days:
                sess = _period_sessions(sessions_map, d, periods)
                value = _arm_day_value(sess, metric, arms, agg)
                if value is not None:
                    points.append({"x": (d - day0).days, "y": round(value, 3),
                                   "date": d.isoformat()})
            series.append({"key": metric, "name": name, "unit": "mmHg",
                           "axis": "left", "points": points})
    if want_hr:
        points = []
        for d in days:
            sess = _period_sessions(sessions_map, d, periods)
            value = _hr_day_value(sess, arms, agg)
            if value is not None:
                points.append({"x": (d - day0).days, "y": round(value, 3),
                               "date": d.isoformat()})
        series.append({"key": "hr", "name": "心率", "unit": "bpm",
                       "axis": "right", "points": points})
    for s in series:
        _mark_gaps(s["points"])
    ref = config.get("reference_lines") if want_arms else None
    return {
        "mode": "aggregate",
        "aggregation": agg,
        "series": series,
        "yAxes": _y_axes(want_arms, want_hr),
        "reference_lines": ref,
        "days": _days_payload(days, day0),
    }


def build_flat(sessions_map, days, day0, periods, sources, config):
    arms = _selected_arms(sources)
    want_arms = bool(arms)
    want_hr = "HR" in sources
    sys_points = []
    dia_points = []
    hr_points = []
    records = []
    for d in days:
        sess = _period_sessions(sessions_map, d, periods)
        hit = []
        for s in sess:
            for r in s["readings"]:
                is_hit = (r["arm"] in arms) or (want_hr and r.get("hr") is not None)
                if is_hit:
                    hit.append(r)
        hit.sort(key=lambda r: r["minute"])
        n = len(hit)
        if n == 0:
            continue
        base_x = (d - day0).days
        for i, r in enumerate(hit):
            x = round(base_x + (i + 0.5) / float(n), 4)
            include_arms = want_arms and r["arm"] in arms
            include_hr = (want_hr and r.get("hr") is not None
                          and (not arms or r["arm"] in arms))
            if include_arms:
                if r.get("sys") is not None:
                    sys_points.append({"x": x, "y": r["sys"], "date": d.isoformat()})
                if r.get("dia") is not None:
                    dia_points.append({"x": x, "y": r["dia"], "date": d.isoformat()})
            if include_hr:
                hr_points.append({"x": x, "y": r["hr"], "date": d.isoformat()})
            # One entry per plotted reading, in the same order as the points,
            # so the frontend can copy exactly what the chart shows.
            if include_arms or include_hr:
                record = {"time": r["dt"].strftime("%Y-%m-%d %H:%M")}
                if include_arms:
                    if r.get("sys") is not None:
                        record["sys"] = r["sys"]
                    if r.get("dia") is not None:
                        record["dia"] = r["dia"]
                if include_hr:
                    record["hr"] = r["hr"]
                records.append(record)
    series = []
    if want_arms:
        series.append({"key": "sys", "name": "高压", "unit": "mmHg",
                       "axis": "left", "points": sys_points})
        series.append({"key": "dia", "name": "低压", "unit": "mmHg",
                       "axis": "left", "points": dia_points})
    if want_hr:
        series.append({"key": "hr", "name": "心率", "unit": "bpm",
                       "axis": "right", "points": hr_points})
    for s in series:
        _mark_gaps(s["points"])
    ref = config.get("reference_lines") if want_arms else None
    return {
        "mode": "flat",
        "series": series,
        "yAxes": _y_axes(want_arms, want_hr),
        "reference_lines": ref,
        "days": _days_payload(days, day0),
        "records": records,
    }


def build_cross(sessions_map, days, day0, periods, sources, aggs, config):
    if not periods or not sources or not aggs:
        raise ValueError("cross mode requires at least one period, source and aggregation")
    subplots = []
    for period in PERIOD_ORDER:
        if period not in periods:
            continue
        for source in ("L", "R", "HR"):
            if source not in sources:
                continue
            for agg in ("mean", "min", "max"):
                if agg not in aggs:
                    continue
                series = []
                if source in ("L", "R"):
                    arms = [source]
                    for metric, name in (("sys", "高压"), ("dia", "低压")):
                        points = []
                        for d in days:
                            sess = [s for s in sessions_map.get(d, [])
                                    if s["period"] == period]
                            value = _arm_day_value(sess, metric, arms, agg)
                            if value is not None:
                                points.append({"x": (d - day0).days,
                                               "y": round(value, 3),
                                               "date": d.isoformat()})
                        series.append({"key": metric, "name": name, "unit": "mmHg",
                                       "axis": "left", "points": points})
                    ref = config.get("reference_lines")
                    y_axes = {"left": {"unit": "mmHg", "name": "血压"}}
                else:
                    points = []
                    for d in days:
                        sess = [s for s in sessions_map.get(d, [])
                                if s["period"] == period]
                        value = _hr_day_value(sess, [], agg)
                        if value is not None:
                            points.append({"x": (d - day0).days,
                                           "y": round(value, 3),
                                           "date": d.isoformat()})
                    series.append({"key": "hr", "name": "心率", "unit": "bpm",
                                   "axis": "left", "points": points})
                    ref = None
                    y_axes = {"left": {"unit": "bpm", "name": "心率"}}
                for s in series:
                    _mark_gaps(s["points"])
                title = "%s + %s + %s" % (
                    PERIOD_LABELS[period], SOURCE_LABELS[source], AGG_LABELS[agg])
                # Each subplot is its own chart, so give it its own axis window:
                # a series that ends earlier must not be stretched (and its fit
                # extrapolated) across the union window of every subplot.
                xs = [p["x"] for s in series for p in s["points"]]
                if xs:
                    lo, hi = min(xs), max(xs)
                    subplot_days = [d for d in days
                                    if lo <= (d - day0).days <= hi]
                else:
                    subplot_days = days
                subplots.append({
                    "period": period,
                    "source": source,
                    "agg": agg,
                    "title": title,
                    "series": series,
                    "yAxes": y_axes,
                    "reference_lines": ref,
                    "days": _days_payload(subplot_days, day0),
                })
    return {
        "mode": "cross",
        "subplots": subplots,
        "days": _days_payload(days, day0),
    }


def build_body(events, metrics, start_hour, config):
    """Body charts are independent plots: raw daily means plus fit support.

    Each selected metric gets its own subplot and its own day window, so a
    sparse waist series is not stretched across a long weight timeline. Missing
    days are left out of ``points``; the frontend fills them from the fit (the
    same 缺失拟合 behaviour as the BP aggregate view).
    """
    records = []
    for ev in events:
        if ev.get("type") != "body":
            continue
        try:
            dt = parse_ts(ev["ts"])
        except (ValueError, KeyError):
            continue
        records.append((bio_day(dt, start_hour), ev))

    subplots = []
    union = set()
    for metric in ("weight", "waist"):
        if metric not in metrics:
            continue
        name, unit = BODY_METRICS[metric]
        by_day = {}
        for day, ev in records:
            value = ev.get(metric)
            if value is None:
                continue
            by_day.setdefault(day, []).append(float(value))
        if by_day:
            day0 = min(by_day)
            days = day_list(day0, max(by_day))
            points = [{"x": (d - day0).days,
                       "y": round(sum(by_day[d]) / float(len(by_day[d])), 2),
                       "date": d.isoformat()} for d in sorted(by_day)]
            _mark_gaps(points)
            day_payload = _days_payload(days, day0)
        else:
            points = []
            days = []
            day_payload = []
        union.update(days)
        subplots.append({
            "metric": metric,
            "title": name + "趋势",
            "series": [{"key": metric, "name": name, "unit": unit,
                        "axis": "left", "points": points}],
            "yAxes": {"left": {"unit": unit, "name": name}},
            "days": day_payload,
        })

    if union:
        all_days = day_list(min(union), max(union))
        overall = _days_payload(all_days, min(union))
    else:
        overall = []
    return {
        "mode": "body",
        "subplots": subplots,
        "days": overall,
        "merged_days": [],
        "caliber_version": config.get("caliber_version"),
    }


def _plot_xs(result):
    if result.get("mode") == "cross":
        return [p["x"] for sub in result.get("subplots", [])
                for s in sub["series"] for p in s["points"]]
    return [p["x"] for s in result.get("series", []) for p in s["points"]]


def analyze(events, params, config):
    start_hour = config["cluster"]["bio_day_start_hour"]
    body_metrics = [m for m in ("weight", "waist")
                    if m in (params.get("body") or [])]
    if body_metrics:
        return build_body(events, body_metrics, start_hour, config)
    readings = load_readings(events, start_hour)
    if readings:
        all_days = sorted(set(r["bio_day"] for r in readings))
        day0 = all_days[0]
        last_day = all_days[-1]
        days = day_list(day0, last_day)
    else:
        day0 = None
        days = []
    sessions_map, merged_days = day_sessions_map(readings, config)

    periods = [p for p in PERIOD_ORDER if p in (params.get("periods") or [])]
    sources = params.get("sources") or []
    aggs = params.get("aggregations") or []

    def build(d0, ds):
        if params.get("cross"):
            return build_cross(sessions_map, ds, d0, periods, sources, aggs, config)
        if aggs:
            return build_aggregate(sessions_map, ds, d0, periods, sources, aggs[0], config)
        return build_flat(sessions_map, ds, d0, periods, sources, config)

    result = build(day0, days)

    # Trim the x-axis to the selected data. The raw log can run for months
    # beyond the last day a narrow selection covers (e.g. only "早" selected
    # while "中" readings continue later); a shared axis over the unselected
    # span leaves a long empty tail and lets fits stop well before the axis
    # ends. The whole `days` list feeds tooltips and gap marks, so rebuild once
    # against the trimmed window.
    xs = _plot_xs(result)
    if xs and day0 is not None:
        lo = int(math.floor(min(xs)))
        hi = int(math.ceil(max(xs)))
        if lo > 0 or hi < (last_day - day0).days:
            day0 = day0 + timedelta(days=lo)
            days = day_list(day0, day0 + timedelta(days=hi - lo))
            result = build(day0, days)

    result["merged_days"] = sorted(
        d.isoformat() for d, flag in merged_days.items() if flag)
    result["caliber_version"] = config.get("caliber_version")
    return result


def drilldown(events, day_str, config):
    start_hour = config["cluster"]["bio_day_start_hour"]
    target = _parse_date(day_str)
    readings = load_readings(events, start_hour)
    day_readings = [r for r in readings if r["bio_day"] == target]
    sessions, merged = build_sessions(day_readings, config)

    def mean_of(rs, key):
        vals = [r[key] for r in rs if r.get(key) is not None]
        if not vals:
            return None
        return round(sum(vals) / float(len(vals)), 3)

    payload = {"date": day_str, "merged": merged, "sessions": []}
    for s in sessions:
        rs = s["readings"]
        readings_out = []
        for r in sorted(rs, key=lambda x: x["minute"]):
            readings_out.append({
                "time": r["dt"].strftime("%H:%M"),
                "arm": r["arm"],
                "sys": r["sys"],
                "dia": r["dia"],
                "hr": r.get("hr"),
            })
        payload["sessions"].append({
            "period": s["period"],
            "period_label": PERIOD_LABELS[s["period"]],
            "time": s["first_dt"].strftime("%H:%M"),
            "mean": {"sys": mean_of(rs, "sys"), "dia": mean_of(rs, "dia"),
                     "hr": mean_of(rs, "hr")},
            "readings": readings_out,
        })
    return payload
