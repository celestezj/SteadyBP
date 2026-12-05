# -*- coding: utf-8 -*-
"""Convert ``2026血压记录.xlsx`` into the project's historical data format.

Reads the workbook and turns every measurement row into ``reading`` events in
``data/bp-log.jsonl`` (the same append-only log the app and sync use). This is
a *format conversion* that establishes the historical dataset, not a throwaway
import: the produced log is the project's source of truth.

Layout handled (confirmed against the real sheet):

- col A ``日期``   : date, stored in a merged cell at each day's first row -> forward-filled
- col B ``测量时间``: time of day (no date)
- col D/E ``手臂(左) 收缩压/舒张压``, col F/G ``手臂(右) 收缩压/舒张压``, col H ``脉搏``
- data rows 2..287; row 288 is the global-average summary, 290+ are notes

Each row with values for an arm yields one ``reading`` event (left and right on
one row -> two events). The source file is only read; sha256 is printed before
and after to prove it is untouched. Event ids are deterministic
(``imp-<row>-<arm>``) so re-running is idempotent.
"""

from __future__ import print_function

import argparse
import hashlib
import os
import re
import sys
from datetime import date, datetime, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string

from app.core import logstore
from app.core.events import make_reading

DEFAULT_XLSX = r"D:\muggledy\daily_space\杂项\血压测量\2026血压记录.xlsx"


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_date(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y.%m.%d", "%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    parts = re.split(r"[./-]", text)
    if len(parts) == 3 and all(p.isdigit() for p in parts):
        try:
            return date(int(parts[0]), int(parts[1]), int(parts[2]))
        except ValueError:
            return None
    return None


def _parse_time(value):
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.time()
    if isinstance(value, time):
        return value
    text = str(value).strip()
    for fmt in ("%H:%M:%S", "%H:%M"):
        try:
            return datetime.strptime(text, fmt).time()
        except ValueError:
            continue
    return None


def _to_int(value):
    if value is None or value == "":
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def build_events(workbook_path, sheet, mapping, start_row, end_row):
    wb = load_workbook(workbook_path, read_only=True, data_only=True)
    ws = wb[sheet] if sheet else wb.active

    def cell(row, col):
        if not col:
            return None
        return ws.cell(row=row, column=col).value

    events = []
    skipped_no_time = []
    no_bp_rows = []
    current_date = None

    for row_idx in range(start_row, end_row + 1):
        date_val = _parse_date(cell(row_idx, mapping["date"]))
        if date_val is not None:
            current_date = date_val
        t = _parse_time(cell(row_idx, mapping["time"]))
        if current_date is None or t is None:
            skipped_no_time.append(row_idx)
            continue
        ts = datetime.combine(current_date, t).strftime("%Y-%m-%dT%H:%M:%S")
        hr = _to_int(cell(row_idx, mapping["hr"]))

        left_sys = _to_int(cell(row_idx, mapping["left_sys"]))
        left_dia = _to_int(cell(row_idx, mapping["left_dia"]))
        right_sys = _to_int(cell(row_idx, mapping["right_sys"]))
        right_dia = _to_int(cell(row_idx, mapping["right_dia"]))

        made = False
        if left_sys is not None and left_dia is not None:
            events.append(make_reading("L", left_sys, left_dia, hr=hr, ts=ts,
                                       event_id="imp-%d-L" % row_idx))
            made = True
        if right_sys is not None and right_dia is not None:
            events.append(make_reading("R", right_sys, right_dia, hr=hr, ts=ts,
                                       event_id="imp-%d-R" % row_idx))
            made = True
        if not made:
            no_bp_rows.append(row_idx)

    return events, skipped_no_time, no_bp_rows


def main(argv=None):
    parser = argparse.ArgumentParser(description="Convert 2026血压记录.xlsx to reading events")
    parser.add_argument("--xlsx", default=DEFAULT_XLSX)
    parser.add_argument("--out", default=os.path.join(ROOT, "data", "bp-log.jsonl"))
    parser.add_argument("--sheet", default=None)
    parser.add_argument("--start-row", type=int, default=2)
    parser.add_argument("--end-row", type=int, default=287)
    parser.add_argument("--date-col", default="A")
    parser.add_argument("--time-col", default="B")
    parser.add_argument("--left-sys-col", default="D")
    parser.add_argument("--left-dia-col", default="E")
    parser.add_argument("--right-sys-col", default="F")
    parser.add_argument("--right-dia-col", default="G")
    parser.add_argument("--hr-col", default="H")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if not os.path.exists(args.xlsx):
        print("ERROR: workbook not found: %s" % args.xlsx)
        return 2

    mapping = {
        "date": column_index_from_string(args.date_col),
        "time": column_index_from_string(args.time_col),
        "left_sys": column_index_from_string(args.left_sys_col),
        "left_dia": column_index_from_string(args.left_dia_col),
        "right_sys": column_index_from_string(args.right_sys_col),
        "right_dia": column_index_from_string(args.right_dia_col),
        "hr": column_index_from_string(args.hr_col) if args.hr_col else None,
    }

    before = sha256(args.xlsx)
    events, skipped, no_bp = build_events(args.xlsx, args.sheet, mapping,
                                          args.start_row, args.end_row)
    after = sha256(args.xlsx)

    days = sorted(set(ev["ts"][:10] for ev in events))
    left_n = sum(1 for ev in events if ev["arm"] == "L")
    right_n = sum(1 for ev in events if ev["arm"] == "R")

    existing_ids = set()
    if os.path.exists(args.out):
        existing_ids = set(ev.get("id") for ev in logstore.read_raw(args.out))
    fresh = [ev for ev in events if ev.get("id") not in existing_ids]

    print("source sha256 before : %s" % before)
    print("source sha256 after  : %s" % after)
    print("source unchanged     : %s" % (before == after))
    print("days covered         : %d (%s .. %s)" % (len(days), days[0], days[-1]) if days else "days covered: 0")
    print("reading events built : %d (L=%d, R=%d)" % (len(events), left_n, right_n))
    print("rows skipped (no time/date): %d %s" % (len(skipped), skipped[:10]))
    print("rows with time but no BP   : %d %s" % (len(no_bp), no_bp[:10]))
    print("new events to append : %d (existing ids: %d)" % (len(fresh), len(existing_ids)))

    if args.dry_run:
        print("[dry-run] no file written")
        return 0

    for ev in fresh:
        logstore.append_event(args.out, ev)
    print("appended %d events to %s" % (len(fresh), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
