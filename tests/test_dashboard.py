"""Unit tests for dashboard.py JSONL parsing, deduplication, and rendering."""

from __future__ import annotations

import json
from pathlib import Path

from dashboard import compute_stats, parse_glucose_jsonl, render_dashboard_html


def test_parse_glucose_meals_and_notes(tmp_path: Path) -> None:
    """Verify type 0/1 glucose, type 5 meal, type 6 note, empty type 6 skip, and same-minute dedup."""
    records = [
        # Glucose and meal in the exact same minute (17:41) -> both preserved
        {
            "factory_timestamp": "2026-12-09 16:41:00+00:00",
            "timestamp": "2026-12-09 17:41:00",
            "type": 0,
            "value": 6.4,
            "source": "csv",
        },
        {
            "factory_timestamp": "2026-12-09 16:41:00+00:00",
            "timestamp": "2026-12-09 17:41:00",
            "type": 5,
            "carbs_grams": 45.0,
            "carbs_servings": None,
            "non_numeric_food": False,
            "notes": "Pannenkoeken, twee met stroop",
            "source": "csv",
        },
        # Duplicate glucose in same minute + type -> dropped
        {
            "factory_timestamp": "2026-12-09 16:41:00+00:00",
            "timestamp": "2026-12-09 17:41:30",
            "type": 0,
            "value": 6.5,
            "source": "csv",
        },
        # Non-numeric meal
        {
            "factory_timestamp": "2026-12-09 19:00:00+00:00",
            "timestamp": "2026-12-09 20:00:00",
            "type": 5,
            "carbs_grams": None,
            "carbs_servings": None,
            "non_numeric_food": True,
            "notes": "Babybel",
            "source": "csv",
        },
        # Empty type 6 note -> skipped
        {
            "factory_timestamp": "2026-12-09 21:00:00+00:00",
            "timestamp": "2026-12-09 22:00:00",
            "type": 6,
            "notes": "   ",
            "source": "csv",
        },
        # Valid type 6 note
        {
            "factory_timestamp": "2026-12-09 22:00:00+00:00",
            "timestamp": "2026-12-09 23:00:00",
            "type": 6,
            "notes": "Medicijnen",
            "source": "csv",
        },
    ]
    jsonl_file = tmp_path / "glucose.jsonl"
    jsonl_file.write_text("\n".join(json.dumps(r) for r in records), encoding="utf-8")

    readings, events = parse_glucose_jsonl(jsonl_file)

    assert len(readings) == 1
    assert readings[0].mmol == 6.4

    assert len(events) == 3
    assert [e.record_type for e in events] == [5, 5, 6]
    assert events[0].carbs_grams == 45.0
    assert events[0].non_numeric_food is False
    assert events[1].carbs_grams is None
    assert events[1].non_numeric_food is True
    assert events[2].notes == "Medicijnen"

    stats = compute_stats(readings)
    html = render_dashboard_html(readings, stats, "test", events=events)
    assert "Pannenkoeken, twee met stroop" in html
    assert "Medicijnen" in html
    assert "plugins: [targetBandPlugin, postMealHighlightPlugin]" in html
    assert "plugins: [postMealHighlightPlugin]" not in html
