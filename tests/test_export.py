"""Unit tests for export.py CSV output."""

from __future__ import annotations

import csv
import io
from datetime import datetime

from dashboard import EventMarker, GlucoseReading
from export import write_events_csv, write_glucose_csv


def test_glucose_csv_sorted_with_mgdl() -> None:
    readings = [
        GlucoseReading(datetime(2026, 12, 15, 9, 0), 6.0, 3),
        GlucoseReading(datetime(2026, 12, 15, 8, 0), 5.5),
    ]
    buf = io.StringIO()
    assert write_glucose_csv(readings, buf) == 2
    rows = list(csv.DictReader(io.StringIO(buf.getvalue())))
    assert rows[0]["timestamp"] == "2026-12-15T08:00:00" and rows[0]["trend"] == ""
    assert rows[1]["mmol_l"] == "6.00" and rows[1]["mg_dl"] == "108"


def test_events_csv_quotes_notes() -> None:
    events = [EventMarker(datetime(2026, 12, 15, 12, 0), 5, 'Pasta, "extra" kaas', 60.0)]
    buf = io.StringIO()
    assert write_events_csv(events, buf) == 1
    row = next(csv.DictReader(io.StringIO(buf.getvalue())))
    assert row["type"] == "meal" and row["notes"] == 'Pasta, "extra" kaas' and row["carbs_grams"] == "60.0"
