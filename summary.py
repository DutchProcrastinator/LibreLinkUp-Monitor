#!/usr/bin/env python3
"""CLI summary of daily/weekly glucose stats (TIR, average, GMI, CV%, min/max)."""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

from dashboard import (
    GlucoseReading,
    compute_stats,
    generate_demo_readings,
    parse_glucose_jsonl,
    resolve_glucose_file,
)

DEFAULT_LAST = {"day": 7, "week": 4}


def period_key(reading: GlucoseReading, period: str) -> str:
    """Return the group label (YYYY-MM-DD or YYYY-Www) for a reading."""
    ts = reading.timestamp
    if ts.tzinfo is not None:
        ts = ts.astimezone()
    if period == "week":
        iso = ts.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    return ts.date().isoformat()


def group_readings(
    readings: list[GlucoseReading], period: str, last: int | None = None
) -> list[tuple[str, list[GlucoseReading]]]:
    """Group readings by day/week in chronological order, keeping the latest `last` groups."""
    groups: dict[str, list[GlucoseReading]] = defaultdict(list)
    for reading in sorted(readings, key=lambda r: r.timestamp):
        groups[period_key(reading, period)].append(reading)
    items = sorted(groups.items())
    return items[-last:] if last else items


def summarize(
    readings: list[GlucoseReading], period: str, last: int | None = None
) -> dict[str, Any]:
    """Build per-period rows plus an overall row covering the selected periods."""
    groups = group_readings(readings, period, last)
    rows = [{"period": label, **compute_stats(pts)} for label, pts in groups]
    overall = compute_stats([r for _, pts in groups for r in pts])
    return {"period": period, "rows": rows, "overall": overall}


_HEADERS = ("Period", "N", "Avg", "Min", "Max", "TIR%", "Low%", "High%", "GMI%", "CV%")


def _row_cells(label: str, s: dict[str, Any]) -> list[str]:
    return [
        label,
        str(s["count"]),
        f"{s['avg_mmol']:.2f}",
        f"{s['min_mmol']:.1f}",
        f"{s['max_mmol']:.1f}",
        f"{s['tir_in_pct']:.1f}",
        f"{s['tir_low_pct']:.1f}",
        f"{s['tir_high_pct']:.1f}",
        f"{s['gmi_pct']:.2f}",
        f"{s['cv_pct']:.1f}",
    ]


def format_table(summary: dict[str, Any]) -> str:
    """Render the summary as an aligned plain-text table (glucose in mmol/L)."""
    cells = [list(_HEADERS)] + [_row_cells(r["period"], r) for r in summary["rows"]]
    if summary["rows"]:
        cells.append(_row_cells("Overall", summary["overall"]))
    widths = [max(len(row[i]) for row in cells) for i in range(len(_HEADERS))]
    lines = ["  ".join(c.rjust(w) if i else c.ljust(w) for i, (c, w) in enumerate(zip(row, widths))) for row in cells]
    rule = "  ".join("-" * w for w in widths)
    lines.insert(1, rule)
    if summary["rows"]:
        lines.insert(len(lines) - 1, rule)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Summarize glucose stats per day or week.")
    parser.add_argument("--input", type=Path, default=None, help="Optional path to glucose.jsonl/json1")
    parser.add_argument("--period", choices=("day", "week"), default="day", help="Group by day or ISO week")
    parser.add_argument("--last", type=int, default=None, help="Number of most recent periods (default: 7 days / 4 weeks)")
    parser.add_argument("--all", action="store_true", help="Include every period")
    parser.add_argument("--json", action="store_true", help="Output JSON instead of a table")
    parser.add_argument("--demo", action="store_true", help="Use demo data")
    args = parser.parse_args(argv)

    if args.demo:
        readings = generate_demo_readings(hours=24 * 10)
    else:
        try:
            path, _ = resolve_glucose_file(args.input)
        except FileNotFoundError as exc:
            print(exc, file=sys.stderr)
            return 1
        if path is None:
            print("No glucose.jsonl found (use --input or --demo).", file=sys.stderr)
            return 1
        readings, _ = parse_glucose_jsonl(path)

    last = None if args.all else (args.last or DEFAULT_LAST[args.period])
    summary = summarize(readings, args.period, last)
    print(json.dumps(summary, indent=2) if args.json else format_table(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
