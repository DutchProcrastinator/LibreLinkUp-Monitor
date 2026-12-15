#!/usr/bin/env python3
"""Export glucose readings and meal/note events from glucose.jsonl to CSV (read-only)."""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path
from typing import TextIO

from dashboard import (
    EventMarker,
    GlucoseReading,
    generate_demo_readings,
    parse_glucose_jsonl,
    resolve_glucose_file,
)

GLUCOSE_FIELDS = ("timestamp", "mmol_l", "mg_dl", "trend")
EVENT_FIELDS = ("timestamp", "type", "carbs_grams", "carbs_servings", "non_numeric_food", "notes")
MG_DL_PER_MMOL = 18.0182


def write_glucose_csv(readings: list[GlucoseReading], out: TextIO) -> int:
    """Write chronological readings; returns the number of rows."""
    writer = csv.writer(out)
    writer.writerow(GLUCOSE_FIELDS)
    rows = sorted(readings, key=lambda r: r.timestamp)
    for r in rows:
        trend = "" if r.trend is None else r.trend
        writer.writerow([r.timestamp.isoformat(), f"{r.mmol:.2f}", f"{r.mmol * MG_DL_PER_MMOL:.0f}", trend])
    return len(rows)


def write_events_csv(events: list[EventMarker], out: TextIO) -> int:
    """Write meal/note events; returns the number of rows."""
    writer = csv.writer(out)
    writer.writerow(EVENT_FIELDS)
    rows = sorted(events, key=lambda e: e.timestamp)
    for e in rows:
        writer.writerow([
            e.timestamp.isoformat(),
            "meal" if e.record_type == 5 else "note",
            "" if e.carbs_grams is None else e.carbs_grams,
            "" if e.carbs_servings is None else e.carbs_servings,
            int(e.non_numeric_food),
            e.notes,
        ])
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export glucose data to CSV.")
    parser.add_argument("--input", type=Path, default=None, help="Optional path to glucose.jsonl/json1")
    parser.add_argument("--output", type=Path, default=Path("glucose.csv"), help="Glucose CSV path")
    parser.add_argument("--events-output", type=Path, default=None, help="Also write meals/notes to this CSV")
    parser.add_argument("--demo", action="store_true", help="Use demo data")
    args = parser.parse_args(argv)

    events: list[EventMarker] = []
    if args.demo:
        readings = generate_demo_readings(hours=48)
    else:
        try:
            path, _ = resolve_glucose_file(args.input)
        except FileNotFoundError as exc:
            print(exc, file=sys.stderr)
            return 1
        if path is None:
            print("No glucose.jsonl found (use --input or --demo).", file=sys.stderr)
            return 1
        readings, events = parse_glucose_jsonl(path)

    with args.output.open("w", newline="", encoding="utf-8") as fh:
        n = write_glucose_csv(readings, fh)
    print(f"Wrote {n} readings to {args.output}")
    if args.events_output:
        with args.events_output.open("w", newline="", encoding="utf-8") as fh:
            m = write_events_csv(events, fh)
        print(f"Wrote {m} events to {args.events_output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
