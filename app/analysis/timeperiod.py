"""Bio-day and period-of-day labelling."""

from datetime import date, datetime, timedelta

PERIOD_ORDER = ("early", "noon", "afternoon", "evening")
PERIOD_LABELS = {"early": "早", "noon": "中", "afternoon": "下", "evening": "晚"}


def parse_ts(ts):
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(ts, fmt)
        except (ValueError, TypeError):
            pass
    raise ValueError("invalid timestamp: %r" % (ts,))


def hhmm_to_min(value):
    parts = value.split(":")
    return int(parts[0]) * 60 + int(parts[1])


def bio_day(dt, start_hour=5):
    """Which calendar day a reading belongs to (day starts at ``start_hour``)."""
    d = dt.date()
    if dt.hour < start_hour:
        d = d - timedelta(days=1)
    return d


def minute_in_bioday(dt, start_hour=5):
    """Minute offset within the bio-day, in [0, 1440)."""
    base = start_hour * 60.0
    cur = dt.hour * 60.0 + dt.minute + dt.second / 60.0
    return (cur - base) % 1440.0


def period_of(dt, periods):
    """Map a datetime to a period name using configurable clock boundaries.

    ``periods`` maps name -> "HH:MM" start. The early start doubles as the
    bio-day boundary; the evening period wraps across midnight.
    """
    base = hhmm_to_min(periods["early"])
    cur = dt.hour * 60.0 + dt.minute + dt.second / 60.0
    pos = (cur - base) % 1440.0
    rel = []
    for name in PERIOD_ORDER:
        rel.append((name, (hhmm_to_min(periods[name]) - base) % 1440.0))
    rel.sort(key=lambda item: item[1])
    chosen = rel[0][0]
    for name, start in rel:
        if pos + 1e-9 >= start:
            chosen = name
    return chosen


def day_list(start, end):
    if start is None or end is None:
        return []
    out = []
    cur = start
    while cur <= end:
        out.append(cur)
        cur = cur + timedelta(days=1)
    return out


def iso(d):
    if isinstance(d, date):
        return d.isoformat()
    return d
