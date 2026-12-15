"""Unit tests for summary.py grouping and formatting."""

from __future__ import annotations

from datetime import datetime

from dashboard import GlucoseReading
from summary import format_table, group_readings, summarize


def _r(ts: str, mmol: float) -> GlucoseReading:
    return GlucoseReading(timestamp=datetime.fromisoformat(ts), mmol=mmol)


READINGS = [
    _r("2026-12-07 08:00", 5.0),  # Monday, week 50
    _r("2026-12-07 12:00", 11.0),
    _r("2026-12-08 08:00", 6.0),
    _r("2026-12-14 08:00", 3.0),  # Monday, week 51
]


def test_group_by_day_keeps_last_n() -> None:
    groups = group_readings(READINGS, "day", last=2)
    assert [label for label, _ in groups] == ["2026-12-08", "2026-12-14"]


def test_group_by_week() -> None:
    groups = group_readings(READINGS, "week")
    assert [(label, len(pts)) for label, pts in groups] == [("2026-W50", 3), ("2026-W51", 1)]


def test_summarize_stats() -> None:
    result = summarize(READINGS, "day")
    first = result["rows"][0]
    assert first["period"] == "2026-12-07"
    assert first["count"] == 2
    assert first["tir_in_pct"] == 50.0 and first["tir_high_pct"] == 50.0
    assert result["overall"]["count"] == 4
    assert result["overall"]["tir_low_pct"] == 25.0


def test_format_table_has_overall_and_empty_ok() -> None:
    table = format_table(summarize(READINGS, "week"))
    assert "Overall" in table and "2026-W51" in table
    assert "Overall" not in format_table(summarize([], "day"))
