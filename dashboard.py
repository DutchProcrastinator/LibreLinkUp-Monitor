#!/usr/bin/env python3
"""Generate an interactive HTML dashboard from FreeStyle Libre 2 glucose.jsonl/json1 data."""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import logging
import math
import shutil
import signal
import statistics
import threading
import webbrowser
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from i18n import NL
from labworks import (
    HBA1C_CACHE_PATH,
    HBA1C_CANDIDATES,
    LABWORKS_CACHE_PATH,
    LABWORKS_CANDIDATES,
    LabGlucoseEntry,
    LabHbA1cEntry,
    compute_prior_14d_gmi,
    parse_lab_glucose,
    parse_lab_hba1c,
    resolve_data_file,
)

TARGET_LOW_MMOL = 3.9
DEFAULT_MEALS_PATH = Path.home() / "Documents" / ".librelink" / "meals.jsonl"
TARGET_HIGH_MMOL = 10.0
MG_DL_PER_MMOL = 18.0182
CACHE_PATH = Path(".cache") / "glucose_last.jsonl"
DEFAULT_OUTPUT = Path("dashboard.html")
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
DEFAULT_INTERVAL_SECONDS = 60
CANDIDATE_FILENAMES = ("glucose.jsonl", "glucose.json1")

logger = logging.getLogger("librelinkup_monitor")


@dataclass(frozen=True)
class GlucoseReading:
    """Single chronological glucose measurement in mmol/L."""

    timestamp: datetime
    mmol: float
    trend: int | None = None


@dataclass(frozen=True)
class EventMarker:
    """Meal (type 5) or Note (type 6) event from glucose.jsonl."""

    timestamp: datetime
    record_type: int  # 5 = meal, 6 = note
    notes: str = ""
    carbs_grams: float | None = None
    carbs_servings: float | None = None
    non_numeric_food: bool = False


def resolve_glucose_file(explicit_path: Path | None = None) -> tuple[Path | None, str]:
    """Locate the glucose data file without mutating the source in ~/Documents/.librelink."""
    if explicit_path is not None:
        if not explicit_path.exists():
            raise FileNotFoundError(f"Input file not found: {explicit_path}")
        return explicit_path, f"explicit ({explicit_path})"

    docs_dir = Path.home() / "Documents" / ".librelink"
    for name in CANDIDATE_FILENAMES:
        candidate = docs_dir / name
        if candidate.is_file():
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidate, CACHE_PATH)
            return candidate, f"Documents/.librelink ({candidate})"

    for name in CANDIDATE_FILENAMES:
        local = Path(name)
        if local.is_file():
            return local, f"local ({local})"

    if CACHE_PATH.is_file():
        return CACHE_PATH, f"cached ({CACHE_PATH})"

    return None, "demo (no glucose.jsonl/json1 found)"


def _parse_timestamp(record: dict[str, Any]) -> datetime | None:
    """Extract and parse a timestamp from common LibreLinkUp JSONL keys."""
    raw = (
        record.get("Timestamp")
        or record.get("timestamp")
        or record.get("FactoryTimestamp")
        or record.get("date")
        or record.get("time")
    )
    if not raw or not isinstance(raw, str):
        return None
    cleaned = raw.strip().replace("Z", "+00:00")
    for fmt in (None, "%m/%d/%Y %I:%M:%S %p", "%Y-%m-%d %H:%M:%S"):
        try:
            if fmt is None:
                dt = datetime.fromisoformat(cleaned)
            else:
                dt = datetime.strptime(cleaned, fmt)
            if dt.tzinfo:
                return dt
            local_tz = datetime.now().astimezone().tzinfo
            return dt.replace(tzinfo=local_tz)
        except ValueError:
            continue
    return None


def _parse_mmol(record: dict[str, Any]) -> float | None:
    """Extract glucose value and normalize to mmol/L."""
    if "ValueInMgPerDl" in record and record["ValueInMgPerDl"] is not None:
        return round(float(record["ValueInMgPerDl"]) / MG_DL_PER_MMOL, 2)

    raw_val = record.get("Value") or record.get("value") or record.get("glucose")
    if raw_val is None:
        return None
    val = float(raw_val)
    units = record.get("GlucoseUnits")
    # LibreLinkUp uses GlucoseUnits=0 for mmol/L, 1 for mg/dL; >35 is also mg/dL.
    if units == 1 or val > 35.0:
        return round(val / MG_DL_PER_MMOL, 2)
    return round(val, 2)


def _dedup_key(record: dict[str, Any], rec_type: int | None) -> tuple[Any, ...]:
    """Build deduplication key: (ts[:16], type) for glucose, (ts[:16], type, notes) for meals/notes."""
    raw_ts = str(
        record.get("timestamp")
        or record.get("Timestamp")
        or record.get("factory_timestamp")
        or record.get("FactoryTimestamp")
        or ""
    ).strip()
    ts_min = raw_ts[:16]
    if rec_type in (5, 6):
        notes = str(record.get("notes") or "").strip()
        return (ts_min, rec_type, notes)
    return (ts_min, rec_type)


def parse_glucose_jsonl(path: Path) -> tuple[list[GlucoseReading], list[EventMarker]]:
    """Read a JSONL file read-only and return sorted GlucoseReading and EventMarker lists."""
    readings: list[GlucoseReading] = []
    events: list[EventMarker] = []
    seen: set[tuple[Any, ...]] = set()

    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue

            ts = _parse_timestamp(record)
            if ts is None:
                continue

            rec_type = record.get("type")
            key = _dedup_key(record, rec_type)
            if key in seen:
                continue

            if rec_type in (0, 1) or (rec_type is None and ("value" in record or "Value" in record or "ValueInMgPerDl" in record or "glucose" in record)):
                mmol = _parse_mmol(record)
                if mmol is None:
                    continue
                seen.add(key)
                trend = record.get("TrendArrow") or record.get("trend")
                readings.append(GlucoseReading(timestamp=ts, mmol=mmol, trend=trend))
            elif rec_type == 5:
                seen.add(key)
                carbs_g = record.get("carbs_grams")
                carbs_s = record.get("carbs_servings")
                events.append(
                    EventMarker(
                        timestamp=ts,
                        record_type=5,
                        notes=str(record.get("notes") or "").strip(),
                        carbs_grams=float(carbs_g) if carbs_g is not None else None,
                        carbs_servings=float(carbs_s) if carbs_s is not None else None,
                        non_numeric_food=bool(record.get("non_numeric_food", False)),
                    )
                )
            elif rec_type == 6:
                notes = str(record.get("notes") or "").strip()
                if not notes:
                    continue
                seen.add(key)
                events.append(EventMarker(timestamp=ts, record_type=6, notes=notes))

    readings.sort(key=lambda r: r.timestamp)
    events.sort(key=lambda e: e.timestamp)
    return readings, events


def parse_custom_meals_jsonl(path: Path) -> list[EventMarker]:
    """Read custom meals from meals.jsonl into EventMarker(record_type=5) items."""
    if not path.exists():
        return []
    meals: list[EventMarker] = []
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                record = json.loads(text)
            except json.JSONDecodeError:
                continue
            if not isinstance(record, dict):
                continue
            ts = _parse_timestamp(record)
            if ts is None:
                continue
            food = str(record.get("food") or "").strip()
            carbs_raw = record.get("carbs_grams")
            carbs_grams = float(carbs_raw) if carbs_raw is not None else None
            meals.append(
                EventMarker(
                    timestamp=ts,
                    record_type=5,
                    notes=food,
                    carbs_grams=carbs_grams,
                )
            )
    return meals
    return readings, events


def generate_demo_readings(hours: int = 48) -> list[GlucoseReading]:
    """Generate realistic 15-minute FreeStyle Libre 2 demo readings."""
    now = datetime.now(timezone.utc).replace(minute=0, second=0, microsecond=0)
    start = now - timedelta(hours=hours)
    readings: list[GlucoseReading] = []
    steps = hours * 4
    for i in range(steps + 1):
        ts = start + timedelta(minutes=15 * i)
        hour = ts.hour + ts.minute / 60.0
        # Simulate post-meal rises around 8:30, 13:00, 19:00
        meal_wave = (
            2.8 * math.exp(-((hour - 9.0) ** 2) / 2.2)
            + 2.4 * math.exp(-((hour - 13.5) ** 2) / 2.5)
            + 3.1 * math.exp(-((hour - 19.5) ** 2) / 2.8)
        )
        baseline = 5.4 + 0.5 * math.sin(i * 0.35)
        mmol = round(max(3.2, min(13.5, baseline + meal_wave)), 2)
        readings.append(GlucoseReading(timestamp=ts, mmol=mmol))
    return readings


def compute_stats(readings: list[GlucoseReading]) -> dict[str, Any]:
    """Compute Time-in-Range, average, CV%, min/max, and GMI."""
    if not readings:
        return {
            "count": 0,
            "avg_mmol": 0.0,
            "min_mmol": 0.0,
            "max_mmol": 0.0,
            "cv_pct": 0.0,
            "gmi_pct": 0.0,
            "tir_low_pct": 0.0,
            "tir_in_pct": 0.0,
            "tir_high_pct": 0.0,
        }

    values = [r.mmol for r in readings]
    count = len(values)
    avg = statistics.mean(values)
    stdev = statistics.stdev(values) if count > 1 else 0.0
    cv_pct = (stdev / avg * 100.0) if avg > 0 else 0.0
    avg_mg_dl = avg * MG_DL_PER_MMOL
    gmi_pct = 3.31 + 0.02392 * avg_mg_dl

    low = sum(1 for v in values if v < TARGET_LOW_MMOL)
    high = sum(1 for v in values if v > TARGET_HIGH_MMOL)
    in_range = count - low - high

    return {
        "count": count,
        "avg_mmol": round(avg, 2),
        "min_mmol": round(min(values), 2),
        "max_mmol": round(max(values), 2),
        "cv_pct": round(cv_pct, 1),
        "gmi_pct": round(gmi_pct, 2),
        "tir_low_pct": round(low / count * 100.0, 1),
        "tir_in_pct": round(in_range / count * 100.0, 1),
        "tir_high_pct": round(high / count * 100.0, 1),
    }


def render_dashboard_html(
    readings: list[GlucoseReading],
    stats: dict[str, Any],
    source_label: str,
    events: list[EventMarker] | None = None,
    lab_glucose: list[LabGlucoseEntry] | None = None,
    lab_hba1c: list[LabHbA1cEntry] | None = None,
) -> str:
    """Render a self-contained interactive HTML dashboard using Chart.js."""
    points = [
        {
            "t": r.timestamp.isoformat(),
            "y": r.mmol,
            "hour": round(r.timestamp.hour + r.timestamp.minute / 60.0, 2),
            "day": r.timestamp.strftime("%Y-%m-%d"),
        }
        for r in readings
    ]
    event_items = [
        {
            "t": e.timestamp.isoformat(),
            "type": e.record_type,
            "notes": e.notes,
            "carbs_grams": e.carbs_grams,
            "carbs_servings": e.carbs_servings,
            "non_numeric_food": e.non_numeric_food,
        }
        for e in (events or [])
    ]
    all_timestamps = [r.timestamp for r in readings] + [e.timestamp for e in (events or [])]
    latest_ts = max(all_timestamps) if all_timestamps else None
    latest_reading = max(readings, key=lambda r: r.timestamp) if readings else None
    if latest_reading is not None:
        latest_val_str = f"{latest_reading.mmol:.1f} mmol/L"
        latest_time_str = latest_reading.timestamp.strftime("%H:%M")
        if latest_reading.mmol < 3.9:
            latest_color = "var(--red)"
        elif latest_reading.mmol > 13.9:
            latest_color = "#f97316"
        elif latest_reading.mmol > 10.0:
            latest_color = "#eab308"
        else:
            latest_color = "var(--green)"
    else:
        latest_val_str = "--"
        latest_time_str = "No readings"
        latest_color = "var(--text)"
    lab_glucose_items = [
        {
            "t": g.timestamp.isoformat(),
            "day": g.timestamp.strftime("%Y-%m-%d"),
            "mmol": g.mmol,
            "mg_dl": g.mg_dl,
        }
        for g in (lab_glucose or [])
    ]
    lab_hba1c_items = []
    for h in (lab_hba1c or []):
        prior_gmi, active_pct = compute_prior_14d_gmi(readings, h.datum)
        lab_hba1c_items.append(
            {
                "datum": h.datum.isoformat(),
                "waarde": h.mmol_mol,
                "a1c_pct": h.a1c_pct,
                "eag_mmol": h.eag_mmol,
                "eag_mg_dl": h.eag_mg_dl,
                "prior_14d_gmi": prior_gmi,
                "prior_14d_active_pct": active_pct,
            }
        )
    i18n_json = json.dumps(NL, ensure_ascii=False).replace("</", "<\\/")
    payload = json.dumps(
        {
            "points": points,
            "events": event_items,
            "labGlucose": lab_glucose_items,
            "labHbA1c": lab_hba1c_items,
            "stats": stats,
            "source": source_label,
            "latestData": latest_ts.isoformat() if latest_ts else None,
        }
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <noscript><meta http-equiv="refresh" content="60" /></noscript>
  <title>LibreLinkUp Monitor — Glucose Dashboard</title>
  <script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.3/dist/chart.umd.min.js"></script>
  <style>
    :root {{
      --bg: #0f172a;
      --card: #1e293b;
      --text: #f8fafc;
      --muted: #94a3b8;
      --accent: #38bdf8;
      --green: #22c55e;
      --amber: #f59e0b;
      --red: #ef4444;
      --border: #334155;
    }}
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      user-select: text;
      -webkit-user-select: text;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: var(--bg);
      color: var(--text);
      padding: 24px;
      line-height: 1.5;
    }}
    .container {{ width: 100%; max-width: none; margin: 0 auto; }}
    header {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 24px;
    }}
    h1 {{ font-size: 1.5rem; font-weight: 700; }}
    .source-badge {{
      font-size: 0.8rem;
      color: var(--muted);
      background: var(--card);
      border: 1px solid var(--border);
      padding: 6px 12px;
      border-radius: 999px;
    }}
    .status-bar {{
      display: flex;
      flex-wrap: wrap;
      gap: 16px;
      font-size: 0.82rem;
      color: var(--muted);
      margin-top: -14px;
      margin-bottom: 20px;
    }}
    .status-bar strong {{ color: var(--text); font-weight: 600; }}
    .controls {{
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      margin-bottom: 20px;
    }}
    .pager {{
      display: flex;
      align-items: center;
      gap: 10px;
      margin: -8px 0 16px;
      color: var(--muted, #94a3b8);
      font-size: 0.875rem;
    }}
    .pager button {{
      padding: 3px 10px;
    }}
    .pager button:disabled {{
      opacity: 0.3;
      cursor: default;
    }}
    .custom-range {{
      display: inline-flex;
      align-items: center;
      gap: 6px;
      margin-left: 4px;
    }}
    .custom-range input,
    .custom-range select {{
      background: var(--card);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 7px 10px;
      border-radius: 8px;
      font-size: 0.875rem;
    }}
    .custom-range input {{
      width: 96px;
    }}
    button {{
      background: var(--card);
      color: var(--text);
      border: 1px solid var(--border);
      padding: 8px 14px;
      border-radius: 8px;
      cursor: pointer;
      font-size: 0.875rem;
    }}
    button.active {{
      background: var(--accent);
      color: #0f172a;
      border-color: var(--accent);
      font-weight: 600;
    }}
    .grid {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
      gap: 14px;
      margin-bottom: 24px;
    }}
    .card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 16px;
    }}
    .kpi-label {{ font-size: 0.78rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }}
    .kpi-label[title] {{ cursor: help; text-decoration: underline dotted rgba(148, 163, 184, 0.45); text-underline-offset: 3px; }}
    .kpi-value {{ font-size: 1.6rem; font-weight: 700; margin-top: 4px; }}
    .kpi-sub {{ font-size: 0.8rem; color: var(--muted); margin-top: 2px; }}
    .tir-bar {{
      display: flex;
      height: 12px;
      border-radius: 999px;
      overflow: hidden;
      margin-top: 10px;
      background: #0f172a;
    }}
    .tir-vlow {{ background: #991b1b; }}
    .tir-low {{ background: var(--red); }}
    .tir-in {{ background: var(--green); }}
    .tir-high {{ background: #eab308; }}
    .tir-vhigh {{ background: #f97316; }}
    .chart-card {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 20px;
      margin-bottom: 24px;
    }}
    .chart-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 24px;
      margin-bottom: 24px;
    }}
    @media (min-width: 1100px) {{
      .chart-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }}
    }}
    .chart-grid .chart-card {{
      margin-bottom: 0;
    }}
    .glucose-curve-card {{
      max-width: 1920px;
    }}
    .overview-charts-grid {{
      display: grid;
      grid-template-columns: 1fr;
      gap: 24px;
      margin-bottom: 24px;
    }}
    .overview-charts-grid .chart-card {{
      margin-bottom: 0;
    }}
    @media (min-width: 1100px) {{
      .overview-charts-grid {{
        grid-template-columns: repeat(2, minmax(0, 1fr));
      }}
      .overview-charts-grid .glucose-curve-card {{
        grid-column: 1 / -1;
      }}
    }}
    @media (min-width: 1920px) {{
      .overview-charts-grid {{
        grid-template-columns: repeat(3, minmax(0, 1fr));
      }}
      .overview-charts-grid .glucose-curve-card {{
        grid-column: auto;
      }}
    }}
    .chart-title {{ font-size: 1rem; font-weight: 600; margin-bottom: 12px; }}
    canvas {{ max-height: 360px; }}
    .modal-backdrop {{
      position: fixed;
      inset: 0;
      background: rgba(15, 23, 42, 0.78);
      display: none;
      align-items: center;
      justify-content: center;
      padding: 20px;
      z-index: 1000;
    }}
    .modal-backdrop.open {{ display: flex; }}
    .modal {{
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 14px;
      max-width: 480px;
      width: 100%;
      padding: 20px 22px;
      box-shadow: 0 20px 50px rgba(0, 0, 0, 0.45);
    }}
    .modal h2 {{ font-size: 1.1rem; margin-bottom: 10px; color: var(--amber); }}
    .modal p {{ font-size: 0.9rem; line-height: 1.5; color: var(--text); margin-bottom: 16px; }}
    .modal-actions {{
      display: flex;
      flex-wrap: wrap;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
    }}
    .modal-check {{
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 0.85rem;
      color: var(--muted);
      cursor: pointer;
    }}
    .modal-btn {{
      background: var(--accent);
      color: #0f172a;
      border: none;
      padding: 8px 16px;
      border-radius: 8px;
      font-weight: 600;
      cursor: pointer;
      font-size: 0.85rem;
    }}
    .nav-tabs {{
      display: flex;
      gap: 8px;
      margin-bottom: 14px;
    }}
    .nav-tab {{
      background: var(--card);
      color: var(--muted);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 8px 16px;
      font-size: 0.88rem;
      font-weight: 600;
      cursor: pointer;
    }}
    .nav-tab.active {{
      background: var(--accent);
      color: #0b1120;
      border-color: var(--accent);
    }}
    .lab-table {{
      width: 100%;
      border-collapse: collapse;
      font-size: 0.85rem;
    }}
    .lab-table th, .lab-table td {{
      padding: 8px 10px;
      border-bottom: 1px solid var(--border);
      text-align: left;
    }}
    .lab-table th {{
      color: var(--muted);
      font-weight: 600;
    }}
    .lab-badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 999px;
      font-size: 0.75rem;
      font-weight: 600;
    }}
  </style>
</head>
<body>
  <div class="modal-backdrop" id="disclaimer-modal" role="dialog" aria-modal="true" aria-labelledby="disclaimer-title">
    <div class="modal">
      <h2 id="disclaimer-title">Not a Medical Tool</h2>
      <p>
        This dashboard is for informational and personal tracking purposes only.
        It is not a medical device and must not be used for diagnosis, treatment,
        or insulin dosing decisions. Use at your own risk.
      </p>
      <div class="modal-actions">
        <label class="modal-check">
          <input type="checkbox" id="disclaimer-dont-show" />
          Don't show this again
        </label>
        <button class="modal-btn" id="disclaimer-ok">I Understand</button>
      </div>
    </div>
  </div>
  <div id="meal-modal" style="display:none; position:fixed; inset:0; background:rgba(2,6,23,0.72); z-index:1000; align-items:center; justify-content:center; padding:1rem;">
    <div style="background:var(--card); border:1px solid var(--border); border-radius:12px; padding:1.25rem; width:100%; max-width:420px; box-shadow:0 20px 50px rgba(0,0,0,0.45);">
      <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.9rem;">
        <h2 style="margin:0; font-size:1.05rem;">Add Custom Meal</h2>
        <button type="button" id="close-meal-modal" style="background:none; border:none; color:var(--muted); font-size:1.2rem; cursor:pointer;">&times;</button>
      </div>
      <form id="meal-form" style="display:flex; flex-direction:column; gap:0.75rem;">
        <label style="display:flex; flex-direction:column; gap:0.3rem; font-size:0.85rem; color:var(--muted);">
          Food
          <input type="text" id="meal-food" required placeholder="e.g. Oatmeal with banana" style="padding:0.5rem 0.65rem; border-radius:8px; border:1px solid var(--border); background:var(--bg); color:var(--text); font-size:0.9rem;" />
        </label>
        <label style="display:flex; flex-direction:column; gap:0.3rem; font-size:0.85rem; color:var(--muted);">
          Carbs (grams)
          <input type="number" id="meal-carbs" required min="0" step="0.1" placeholder="e.g. 45" style="padding:0.5rem 0.65rem; border-radius:8px; border:1px solid var(--border); background:var(--bg); color:var(--text); font-size:0.9rem;" />
        </label>
        <div style="display:flex; flex-direction:column; gap:0.35rem; font-size:0.85rem; color:var(--muted);">
          <label style="display:flex; align-items:center; gap:0.45rem; color:var(--text); cursor:pointer;">
            <input type="checkbox" id="meal-now" checked />
            Right now
          </label>
          <input type="datetime-local" id="meal-time" disabled style="padding:0.5rem 0.65rem; border-radius:8px; border:1px solid var(--border); background:var(--bg); color:var(--text); font-size:0.9rem;" />
        </div>
        <div id="meal-status" style="font-size:0.82rem; min-height:1.1rem; color:var(--muted);"></div>
        <div style="display:flex; justify-content:flex-end; gap:0.5rem; margin-top:0.25rem;">
          <button type="button" id="cancel-meal-modal" style="padding:0.45rem 0.9rem; border-radius:8px; border:1px solid var(--border); background:transparent; color:var(--muted); cursor:pointer;">Cancel</button>
          <button type="submit" id="save-meal-btn" style="padding:0.45rem 0.95rem; border-radius:8px; border:none; background:var(--accent); color:#0f172a; font-weight:600; cursor:pointer;">Save Meal</button>
        </div>
      </form>
    </div>
  </div>
  <div class="container">
    <header>
      <h1>LibreLinkUp Monitor</h1>
      <div style="display:flex; align-items:center; gap:0.75rem;">
        <select id="lang-select" aria-label="Language" style="border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--text); font-weight:600; padding:0.25rem 0.6rem; font-size:0.8rem; cursor:pointer;">
          <option value="en">English</option>
          <option value="nl">Nederlands</option>
        </select>
        <button type="button" id="open-meal-modal" style="border:1px solid var(--border); border-radius:999px; background:var(--card); color:var(--text); font-weight:600; padding:0.25rem 0.75rem; font-size:0.8rem; cursor:pointer;">+ Add Meal</button>
        <div class="unit-toggle" role="group" aria-label="Glucose unit" style="display:inline-flex; border:1px solid var(--border); border-radius:999px; overflow:hidden; background:var(--card);">
          <button type="button" class="unit-btn active" data-unit="mmol" style="border:none; background:var(--accent); color:#0f172a; font-weight:600; padding:0.25rem 0.65rem; font-size:0.8rem; cursor:pointer;">mmol/L</button>
          <button type="button" class="unit-btn" data-unit="mgdl" style="border:none; background:transparent; color:var(--muted); font-weight:600; padding:0.25rem 0.65rem; font-size:0.8rem; cursor:pointer;">mg/dL</button>
        </div>
        <div class="source-badge"><span>Source:</span> {source_label}</div>
      </div>
    </header>

    <div class="nav-tabs">
      <button class="nav-tab active" data-view="overview">Overview</button>
      <button class="nav-tab" data-view="labs">Lab Results</button>
    </div>

    <div id="view-overview">

    <div class="status-bar">
      <span>Now: <strong id="status-now">--:--:--</strong></span>
      <span>Last refresh: <strong id="status-refresh">--:--:--</strong> (next in <strong id="status-countdown">60</strong>s)</span>
      <span>Last new data: <strong id="status-latest">--</strong></span>
    </div>

    <div class="controls">
      <button class="active" data-range="24h">Last 24h</button>
      <button data-range="7d">Last 7d</button>
      <button data-range="14d">Last 14d</button>
      <button data-range="1m">Last 1m</button>
      <button data-range="1y">Last 1y</button>
      <button data-range="all">All Data</button>
      <div class="custom-range">
        <input type="number" id="custom-range-val" min="1" step="1" placeholder="Custom" aria-label="Custom range value">
        <select id="custom-range-unit" aria-label="Custom range unit">
          <option value="h">hours</option>
          <option value="d" selected>days</option>
          <option value="w">weeks</option>
          <option value="m">months</option>
          <option value="q">quarters</option>
          <option value="y">years</option>
        </select>
        <button type="button" data-range="custom" id="custom-range-btn">Apply</button>
      </div>
    </div>

    <div class="pager" id="pager" style="display:none">
      <button type="button" id="page-prev" title="Previous period" aria-label="Previous period">&#8592;</button>
      <span id="page-label"></span>
      <button type="button" id="page-next" title="Next period" aria-label="Next period">&#8594;</button>
    </div>

    <div class="grid">
      <div class="card">
        <div class="kpi-label" title="Your most recent CGM glucose reading. Colors: Green 3.9–10.0 mmol/L | Yellow >10.0–13.9 mmol/L | Orange >13.9 mmol/L | Red <3.9 mmol/L.">Latest Glucose</div>
        <div class="kpi-value" style="color: {latest_color}" id="kpi-latest">{latest_val_str}</div>
        <div class="kpi-sub" id="kpi-latest-time">at {latest_time_str}</div>
      </div>
      <div class="card">
        <div class="kpi-label" title="The percentage of readings spent in your target glucose range (3.9–10.0 mmol/L). Most adults aim for >70% (~17 hours/day), though >50% may be used for older or high-risk adults. Even a 5% increase is clinically meaningful—always check alongside Time Below Range (<4% below 3.9 mmol/L). Colors: Green >70% | Yellow 50%–70% | Orange <50%.">Time in Range (3.9–10.0)</div>
        <div class="kpi-value" style="color: var(--green)" id="kpi-tir">{stats["tir_in_pct"]}%</div>
        <div class="tir-bar">
          <div class="tir-vlow" id="bar-vlow" style="width: 0%"></div>
          <div class="tir-low" id="bar-low" style="width: {stats["tir_low_pct"]}%"></div>
          <div class="tir-in" id="bar-in" style="width: {stats["tir_in_pct"]}%"></div>
          <div class="tir-high" id="bar-high" style="width: {stats["tir_high_pct"]}%"></div>
          <div class="tir-vhigh" id="bar-vhigh" style="width: 0%"></div>
        </div>
        <div class="kpi-sub" id="kpi-tir-sub">Low {stats["tir_low_pct"]}% · High {stats["tir_high_pct"]}%</div>
      </div>
      <div class="card">
        <div class="kpi-label" title="The mean of all your CGM glucose readings over the selected time period. It closely tracks with long-term A1C—for reference, an average of ~8.6 mmol/L (154 mg/dL) corresponds to an A1C of 7.0%, and ~10.2 mmol/L (183 mg/dL) to 8.0%. Colors: Green 3.9–8.6 | Yellow 8.7–10.2 | Orange >10.2 | Red <3.9 mmol/L.">Average Glucose</div>
        <div class="kpi-value" id="kpi-avg">{stats["avg_mmol"]} mmol/L</div>
        <div class="kpi-sub" id="kpi-count">{stats["count"]} readings</div>
      </div>
      <div class="card">
        <div class="kpi-label" title="Estimates what your lab A1C would be if your current glucose levels continued for the next 30 days. Most adults target <7.0%, though GMI and lab A1C can differ—and a low GMI is only favorable when not driven by frequent lows. Colors: Green <7.0% | Yellow 7.0%–8.0% | Orange >8.0%.">Est. GMI (HbA1c)</div>
        <div class="kpi-value" id="kpi-gmi">{stats["gmi_pct"]}%</div>
        <div class="kpi-sub" id="kpi-gmi-reliability" style="color: var(--muted);"></div>
        <div class="kpi-sub">3.31 + 0.02392 × mg/dL</div>
        <div class="kpi-sub" id="kpi-gmi-lab-delta" title="Lab A1C reflects ~2-3 months of glycemia; GMI reflects the selected CGM window (most reliable at 14 days with >= 70% active sensor time)."></div>
      </div>
      <div class="card">
        <div class="kpi-label" title="Measures how much your glucose swings up and down relative to your average (standard deviation ÷ mean). A %CV of ≤36% is considered stable, while >36% signals higher glycemic variability and greater risk of hypoglycemia. Colors: Green ≤36% | Yellow >36%.">Variability (CV%)</div>
        <div class="kpi-value" id="kpi-cv">{stats["cv_pct"]}%</div>
        <div class="kpi-sub" id="kpi-minmax">Min {stats["min_mmol"]} · Max {stats["max_mmol"]}</div>
      </div>
      <div class="card">
        <div class="kpi-label" title="Time in Range (3.9–10.0 mmol/L) and average glucose split between Daytime (06:00–22:00) and Overnight (22:00–06:00).">Day / Night Split</div>
        <div class="kpi-value" style="font-size: 1.1rem; line-height: 1.4;" id="kpi-daynight">--</div>
        <div class="kpi-sub" id="kpi-daynight-sub">Day 06:00–22:00 · Night 22:00–06:00</div>
      </div>
      <div class="card">
        <div class="kpi-label" title="Distinct Low (<3.9 mmol/L) and High (>10.0 mmol/L) episodes lasting at least 15 minutes.">Episodes (≥15 min)</div>
        <div class="kpi-value" style="font-size: 1.2rem; line-height: 1.4;" id="kpi-episodes">--</div>
        <div class="kpi-sub">Distinct events ≥15m</div>
      </div>
    </div>

    <div class="overview-charts-grid">
      <div class="chart-card glucose-curve-card">
        <div class="chart-title">Glucose Curve (mmol/L) with Target Band (3.9–10.0)</div>
        <canvas id="glucoseChart"></canvas>
      </div>

      <div class="chart-card">
        <div class="chart-title" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:8px;">
          <span>24-Hour Overlay</span>
          <label style="font-size:0.8rem;font-weight:400;color:var(--muted);cursor:pointer;display:flex;align-items:center;gap:6px;">
            <input type="checkbox" id="agp-toggle" />
            AGP Median &amp; IQR (25th–75th)
          </label>
        </div>
        <canvas id="overlayChart"></canvas>
      </div>

      <div class="chart-card">
        <div class="chart-title">Average Glucose by Hour (mmol/L)</div>
        <canvas id="hourlyAvgChart"></canvas>
        <div id="hourly-patterns" style="margin-top:12px;font-size:0.85rem;color:var(--muted);display:flex;flex-wrap:wrap;gap:16px;"></div>
      </div>
    </div>
    </div><!-- /#view-overview -->

    <div id="view-labs" style="display:none">
      <div class="grid" id="lab-kpis">
        <div class="card">
          <div class="kpi-label">Last Lab HbA1c vs. Est. GMI</div>
          <div class="kpi-value" id="lab-kpi-hba1c">--</div>
          <div class="kpi-sub" id="lab-kpi-hba1c-delta">No lab HbA1c data</div>
        </div>
        <div class="card">
          <div class="kpi-label">Last Lab Glucose vs. CGM Avg</div>
          <div class="kpi-value" id="lab-kpi-glucose">--</div>
          <div class="kpi-sub" id="lab-kpi-glucose-sub">No lab glucose data</div>
        </div>
        <div class="card">
          <div class="kpi-label">Days Since Last Lab</div>
          <div class="kpi-value" id="lab-kpi-days">--</div>
          <div class="kpi-sub" id="lab-kpi-reminder">ADA recommends A1C testing every 3 months when not at goal or after treatment changes, and at least twice a year when stable at goal.</div>
        </div>
      </div>

      <div class="chart-grid">
        <div class="chart-card">
          <div class="chart-title">HbA1c Trend (All Historical Draws)</div>
          <canvas id="hba1cChart"></canvas>
        </div>

        <div class="chart-card">
          <div class="chart-title">Lab Glucose History (All Historical Draws)</div>
          <canvas id="labGlucoseChart"></canvas>
        </div>
      </div>

      <div class="chart-card">
        <div class="chart-title">Lab Glucose vs. eAG &amp; Prior 14d CGM GMI</div>
        <div style="overflow-x:auto;">
          <table class="lab-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Lab HbA1c</th>
                <th>Calculated eAG</th>
                <th>Lab Glucose</th>
                <th>Prior 14d CGM GMI</th>
                <th>Notes</th>
              </tr>
            </thead>
            <tbody id="lab-comparison-body">
              <tr><td colspan="6" style="color:var(--muted);">No lab records loaded.</td></tr>
            </tbody>
          </table>
        </div>
      </div>
    </div><!-- /#view-labs -->
  </div>

  <script>
    // First-start medical disclaimer
    (function () {{
      const KEY = 'librelinkup_disclaimer_dismissed';
      const modal = document.getElementById('disclaimer-modal');
      const dontShow = document.getElementById('disclaimer-dont-show');
      const okBtn = document.getElementById('disclaimer-ok');
      if (!modal || !okBtn) return;
      try {{
        if (localStorage.getItem(KEY) !== '1' && sessionStorage.getItem(KEY) !== '1') {{
          modal.classList.add('open');
        }}
      }} catch (e) {{
        modal.classList.add('open');
      }}
      okBtn.addEventListener('click', () => {{
        if (dontShow && dontShow.checked) {{
          try {{ localStorage.setItem(KEY, '1'); }} catch (e) {{}}
        }}
        try {{ sessionStorage.setItem(KEY, '1'); }} catch (e) {{}}
        modal.classList.remove('open');
      }});
    }})();

    const DATA = {payload};
    const I18N_NL = {i18n_json};
    let LANG = 'en';
    try {{ if (localStorage.getItem('llu_lang') === 'nl') LANG = 'nl'; }} catch (e) {{}}
    let LOCALE = LANG === 'nl' ? 'nl-NL' : [];
    function t(s, vars) {{
      let out = (LANG === 'nl' && I18N_NL[s]) || s;
      if (vars) out = out.replace(/\\{{(\\w+)\\}}/g, (m, k) => (k in vars ? vars[k] : m));
      return out;
    }}
    // Keep series hidden via a chart legend hidden after re-render and reload (per tab).
    (function () {{
      if (!window.Chart) return;
      const KEY = 'llu_legend_hidden';
      const load = () => {{ try {{ return JSON.parse(sessionStorage.getItem(KEY) || '{{}}'); }} catch (e) {{ return {{}}; }} }};
      Chart.register({{
        id: 'persistLegend',
        beforeInit(chart) {{
          const hidden = load()[chart.canvas.id] || [];
          chart.data.datasets.forEach(ds => {{ if (hidden.includes(ds.label)) ds.hidden = true; }});
        }},
      }});
      const defaultClick = Chart.defaults.plugins.legend.onClick;
      Chart.defaults.plugins.legend.onClick = function (e, item, legend) {{
        defaultClick.call(this, e, item, legend);
        const chart = legend.chart;
        const store = load();
        store[chart.canvas.id] = chart.data.datasets.filter((ds, i) => !chart.isDatasetVisible(i)).map(ds => ds.label);
        try {{ sessionStorage.setItem(KEY, JSON.stringify(store)); }} catch (e) {{}}
      }};
    }})();
    const _origText = new WeakMap();
    const _origTitle = document.title;
    function translateStatic() {{
      const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      const nodes = [];
      while (walker.nextNode()) {{
        const n = walker.currentNode;
        const tag = n.parentElement && n.parentElement.tagName;
        if (tag === 'SCRIPT' || tag === 'STYLE' || !n.nodeValue.trim()) continue;
        nodes.push(n);
      }}
      nodes.forEach(n => {{
        if (!_origText.has(n)) _origText.set(n, n.nodeValue);
        const orig = _origText.get(n);
        const m = orig.match(/^(\\s*)([\\s\\S]*?)(\\s*)$/);
        const key = m[2].replace(/\\s+/g, ' ');
        const tr = LANG === 'nl' ? I18N_NL[key] : null;
        n.nodeValue = tr ? m[1] + tr + m[3] : orig;
      }});
      document.querySelectorAll('[title],[placeholder],[aria-label]').forEach(el => {{
        ['title', 'placeholder', 'aria-label'].forEach(a => {{
          if (!el.hasAttribute(a)) return;
          const k = 'data-orig-' + a;
          if (!el.hasAttribute(k)) el.setAttribute(k, el.getAttribute(a));
          const orig = el.getAttribute(k);
          const tr = LANG === 'nl' ? I18N_NL[orig.replace(/\\s+/g, ' ').trim()] : null;
          el.setAttribute(a, tr || orig);
        }});
      }});
      document.title = (LANG === 'nl' && I18N_NL[_origTitle]) || _origTitle;
      document.documentElement.lang = LANG;
    }}
    function setLang(lang) {{
      LANG = lang === 'nl' ? 'nl' : 'en';
      LOCALE = LANG === 'nl' ? 'nl-NL' : [];
      try {{ localStorage.setItem('llu_lang', LANG); }} catch (e) {{}}
      const sel = document.getElementById('lang-select');
      if (sel) sel.value = LANG;
      translateStatic();
      if (typeof applyRange === 'function' && window._appReady) {{
        applyRange(document.querySelector('.controls button.active')?.dataset.range || '24h');
        updateStatusBar();
      }}
    }}
    const PT_MS = DATA.points.map(p => new Date(p.t).getTime());
    const MEAL_MS = (DATA.events || []).filter(e => e.type === 5).map(e => new Date(e.t).getTime()).sort((a, b) => a - b);
    // Recovery: first time after the post-meal peak that glucose is back within
    // 0.5 mmol/L of the pre-meal baseline (median of the 15 min before) and stays there 30 min.
    function computeRecovery(evMs) {{
      const TOL = 0.5, HOLD = 30 * 60000, MAX = 4 * 3600000;
      const next = MEAL_MS.find(m => m > evMs + 60000);
      const end = Math.min(evMs + MAX, next === undefined ? Infinity : next);
      const lastMs = PT_MS.length ? PT_MS[PT_MS.length - 1] : 0;
      const pre = [];
      const win = [];
      for (let i = 0; i < PT_MS.length; i++) {{
        if (PT_MS[i] >= evMs - 15 * 60000 && PT_MS[i] <= evMs) pre.push(DATA.points[i].y);
        else if (PT_MS[i] > evMs && PT_MS[i] <= end) win.push(i);
      }}
      if (!pre.length || !win.length) return {{ status: 'nodata' }};
      pre.sort((a, b) => a - b);
      const baseline = pre.length % 2 ? pre[(pre.length - 1) / 2] : (pre[pre.length / 2 - 1] + pre[pre.length / 2]) / 2;
      let peakIdx = win[0];
      win.forEach(i => {{ if (DATA.points[i].y > DATA.points[peakIdx].y) peakIdx = i; }});
      const peak = DATA.points[peakIdx].y;
      const res = {{ baseline, peak, peakMin: Math.round((PT_MS[peakIdx] - evMs) / 60000) }};
      if (peak - baseline <= TOL) return {{ ...res, status: 'norise' }};
      for (const i of win) {{
        if (PT_MS[i] < PT_MS[peakIdx] || DATA.points[i].y > baseline + TOL) continue;
        const limit = Math.min(PT_MS[i] + HOLD, end);
        let held = true;
        for (let j = i; j < PT_MS.length && PT_MS[j] <= limit; j++) {{
          if (DATA.points[j].y > baseline + TOL) {{ held = false; break; }}
        }}
        if (!held) continue;
        if (lastMs < limit) return {{ ...res, status: 'progress' }};
        return {{ ...res, status: 'recovered', min: Math.round((PT_MS[i] - evMs) / 60000) }};
      }}
      return {{ ...res, status: lastMs < end ? 'progress' : 'not' }};
    }}
    const fmtHM = (min) => `${{Math.floor(min / 60)}}:${{String(min % 60).padStart(2, '0')}}`;
    function recoveryLines(evMs) {{
      const r = computeRecovery(evMs);
      if (r.status === 'nodata') return [t('No glucose data around this meal')];
      const lines = [
        t('Baseline: {{b}} {{u}}', {{ b: fmtVal(r.baseline, 1), u: unitLabel() }}),
        t('Peak: {{p}} {{u}} after {{h}} h', {{ p: fmtVal(r.peak, 1), u: unitLabel(), h: fmtHM(r.peakMin) }}),
      ];
      if (r.status === 'recovered') lines.push(t('Recovered to baseline after {{h}} h', {{ h: fmtHM(r.min) }}));
      else if (r.status === 'progress') lines.push(t('Recovery still in progress'));
      else if (r.status === 'not') lines.push(t('Not recovered within {{h}}h (or before next meal)', {{ h: 4 }}));
      else return [t('No notable rise after this meal')];
      return lines;
    }}
    const TARGET_LOW = {TARGET_LOW_MMOL};
    const TARGET_HIGH = {TARGET_HIGH_MMOL};
    const MGDL_FACTOR = 18.0182;
    let currentUnit = (typeof localStorage !== 'undefined' && localStorage.getItem('cgm_unit')) || 'mmol';

    function toDisplayVal(mmol) {{
      return currentUnit === 'mgdl' ? mmol * MGDL_FACTOR : mmol;
    }}
    function fmtVal(mmol, decimals = 1) {{
      return currentUnit === 'mgdl' ? Math.round(mmol * MGDL_FACTOR).toString() : mmol.toFixed(decimals);
    }}
    function unitLabel() {{
      return currentUnit === 'mgdl' ? 'mg/dL' : 'mmol/L';
    }}
    function updateUnitLabels() {{
      const isMgdl = currentUnit === 'mgdl';
      const tirLabel = document.querySelector('#kpi-tir')?.previousElementSibling;
      if (tirLabel) tirLabel.textContent = t(isMgdl ? 'Time in Range (70–180)' : 'Time in Range (3.9–10.0)');
      const curveTitle = document.querySelector('.glucose-curve-card .chart-title');
      if (curveTitle) curveTitle.textContent = t(isMgdl
        ? 'Glucose Curve (mg/dL) with Target Band (70–180)'
        : 'Glucose Curve (mmol/L) with Target Band (3.9–10.0)');
      document.querySelectorAll('.chart-title').forEach(el => {{
        if (el.textContent.startsWith('Average Glucose by Hour') || el.textContent.startsWith(t('Average Glucose by Hour'))) {{
          el.textContent = t(isMgdl ? 'Average Glucose by Hour (mg/dL)' : 'Average Glucose by Hour (mmol/L)');
        }}
      }});
      document.querySelectorAll('.unit-btn').forEach(btn => {{
        const active = btn.dataset.unit === currentUnit;
        btn.classList.toggle('active', active);
        btn.style.background = active ? 'var(--accent)' : 'transparent';
        btn.style.color = active ? '#0f172a' : 'var(--muted)';
      }});
    }}

    const targetBandPlugin = {{
      id: 'targetBand',
      beforeDatasetsDraw(chart) {{
        const {{ ctx, chartArea, scales }} = chart;
        if (!chartArea || !scales.y) return;
        const yTop = scales.y.getPixelForValue(toDisplayVal(TARGET_HIGH));
        const yBottom = scales.y.getPixelForValue(toDisplayVal(TARGET_LOW));
        ctx.save();
        ctx.fillStyle = 'rgba(34, 197, 94, 0.12)';
        ctx.fillRect(chartArea.left, yTop, chartArea.right - chartArea.left, yBottom - yTop);
        ctx.restore();
      }}
    }};

    let glucoseChart = null;
    let overlayChart = null;
    let hourlyAvgChart = null;
    if (typeof Chart !== 'undefined') {{
      Chart.defaults.animation = false;
    }}

    const RANGE_HOURS = {{ '24h': 24, '7d': 24 * 7, '14d': 24 * 14, '1m': 24 * 30, '1y': 24 * 365 }};

    const UNIT_HOURS = {{ h: 1, d: 24, w: 24 * 7, m: 24 * 30, q: 24 * 90, y: 24 * 365 }};

    function getCustomHours() {{
      const val = parseFloat(document.getElementById('custom-range-val')?.value || '');
      const unit = document.getElementById('custom-range-unit')?.value || 'd';
      if (!Number.isFinite(val) || val <= 0) return null;
      return val * (UNIT_HOURS[unit] || 24);
    }}

    let pageOffset = 0;

    function filterPoints(range) {{
      if (range === 'all' || DATA.points.length === 0) return DATA.points;
      const hours = range === 'custom' ? getCustomHours() : RANGE_HOURS[range];
      if (!hours) return DATA.points;
      const lastTs = new Date(DATA.points[DATA.points.length - 1].t).getTime();
      const end = lastTs - pageOffset * hours * 3600000;
      const start = end - hours * 3600000;
      return DATA.points.filter(p => {{
        const t = new Date(p.t).getTime();
        return t >= start && t <= end;
      }});
    }}

    function updatePager(range) {{
      const pager = document.getElementById('pager');
      if (!pager) return;
      const hours = range === 'custom' ? getCustomHours() : RANGE_HOURS[range];
      if (range === 'all' || !hours || DATA.points.length === 0) {{
        pageOffset = 0;
        pager.style.display = 'none';
        return;
      }}
      const firstTs = new Date(DATA.points[0].t).getTime();
      const lastTs = new Date(DATA.points[DATA.points.length - 1].t).getTime();
      const end = lastTs - pageOffset * hours * 3600000;
      const start = end - hours * 3600000;
      const hasOlder = firstTs < start;
      pager.style.display = (hasOlder || pageOffset > 0) ? 'flex' : 'none';
      document.getElementById('page-prev').disabled = !hasOlder;
      document.getElementById('page-next').disabled = pageOffset === 0;
      const fmt = hours <= 24
        ? {{ month: 'short', day: 'numeric' }}
        : {{ month: 'short', day: 'numeric', year: 'numeric' }};
      document.getElementById('page-label').textContent = pageOffset === 0
        ? t('Current period')
        : `${{new Date(start).toLocaleDateString(LOCALE, fmt)}} – ${{new Date(end).toLocaleDateString(LOCALE, fmt)}}`;
    }}

    function updateKPIs(pts) {{
      if (pts.length === 0) return;
      const vals = pts.map(p => p.y);
      const n = vals.length;
      const avg = vals.reduce((a, b) => a + b, 0) / n;
      const variance = n > 1 ? vals.reduce((a, b) => a + (b - avg) ** 2, 0) / (n - 1) : 0;
      const cv = avg > 0 ? (Math.sqrt(variance) / avg) * 100 : 0;
      const gmi = 3.31 + 0.02392 * (avg * {MG_DL_PER_MMOL});
      const vlow = vals.filter(v => v < 3.0).length / n * 100;
      const low = vals.filter(v => v >= 3.0 && v < TARGET_LOW).length / n * 100;
      const high = vals.filter(v => v > TARGET_HIGH && v <= 13.9).length / n * 100;
      const vhigh = vals.filter(v => v > 13.9).length / n * 100;
      const inRange = 100 - vlow - low - high - vhigh;

      const tirEl = document.getElementById('kpi-tir');
      tirEl.textContent = `${{inRange.toFixed(1)}}%`;
      tirEl.style.color = inRange > 70 ? 'var(--green)' : inRange >= 50 ? '#eab308' : '#f97316';
      const spanMs = pts.length > 1 ? Math.max(0, new Date(pts[pts.length - 1].t) - new Date(pts[0].t)) : 0;
      const fmtDayDur = (pct) => {{
        const totalMin = Math.round((pct / 100) * 1440);
        const h = Math.floor(totalMin / 60);
        const m = totalMin % 60;
        return h > 0 ? t('{{h}}h {{m}}m/day', {{ h, m }}) : t('{{m}}m/day', {{ m }});
      }};
      const barVLow = document.getElementById('bar-vlow');
      const barLow = document.getElementById('bar-low');
      const barIn = document.getElementById('bar-in');
      const barHigh = document.getElementById('bar-high');
      const barVHigh = document.getElementById('bar-vhigh');
      barVLow.style.width = `${{vlow.toFixed(1)}}%`;
      barLow.style.width = `${{low.toFixed(1)}}%`;
      barIn.style.width = `${{inRange.toFixed(1)}}%`;
      barHigh.style.width = `${{high.toFixed(1)}}%`;
      barVHigh.style.width = `${{vhigh.toFixed(1)}}%`;
      barVLow.title = t('Very Low (<3.0): {{p}}% ({{d}} · target <1%)', {{ p: vlow.toFixed(1), d: fmtDayDur(vlow) }});
      barLow.title = t('Low (3.0–3.8): {{p}}% ({{d}} · target <4% incl. Very Low)', {{ p: low.toFixed(1), d: fmtDayDur(low) }});
      barIn.title = t('In Range (3.9–10.0): {{p}}% ({{d}} · target >70%)', {{ p: inRange.toFixed(1), d: fmtDayDur(inRange) }});
      barHigh.title = t('High (10.1–13.9): {{p}}% ({{d}} · target <25% incl. Very High)', {{ p: high.toFixed(1), d: fmtDayDur(high) }});
      barVHigh.title = t('Very High (>13.9): {{p}}% ({{d}} · target <5%)', {{ p: vhigh.toFixed(1), d: fmtDayDur(vhigh) }});
      document.getElementById('kpi-tir-sub').textContent = t('VL {{a}}% · L {{b}}% · H {{c}}% · VH {{d}}%', {{ a: vlow.toFixed(1), b: low.toFixed(1), c: high.toFixed(1), d: vhigh.toFixed(1) }});

      // Latest Glucose trend arrow + rate of change
      if (DATA.points.length >= 2) {{
        const pLast = DATA.points[DATA.points.length - 1];
        const pPrev = DATA.points[DATA.points.length - 2];
        const dtMin = (new Date(pLast.t) - new Date(pPrev.t)) / 60000;
        if (dtMin > 0 && dtMin <= 30) {{
          const rate = (pLast.y - pPrev.y) / dtMin;
          const arrow = rate >= 0.11 ? '↑↑' : rate >= 0.06 ? '↑' : rate > 0.02 ? '↗' : rate >= -0.02 ? '→' : rate > -0.06 ? '↘' : rate > -0.11 ? '↓' : '↓↓';
          const latestEl = document.getElementById('kpi-latest');
          latestEl.textContent = `${{fmtVal(pLast.y, 1)}} ${{unitLabel()}} ${{arrow}}`;
          const sign = rate >= 0 ? '+' : '';
          const rateStr = currentUnit === 'mgdl' ? (rate * MGDL_FACTOR).toFixed(1) : rate.toFixed(2);
          const timeStr = new Date(pLast.t).toLocaleTimeString(LOCALE, {{ hour: '2-digit', minute: '2-digit' }});
          document.getElementById('kpi-latest-time').textContent = t('at {{time}} · {{rate}} {{unit}}/min', {{ time: timeStr, rate: sign + rateStr, unit: unitLabel() }});
        }}
      }}
      const avgEl = document.getElementById('kpi-avg');
      avgEl.textContent = `${{fmtVal(avg, 2)}} ${{unitLabel()}}`;
      avgEl.style.color = avg < 3.9 ? 'var(--red)' : avg <= 8.6 ? 'var(--green)' : avg <= 10.2 ? '#eab308' : '#f97316';
      const expectedReadings = spanMs > 0 ? Math.max(1, Math.round(spanMs / (5 * 60000)) + 1) : n;
      const activePct = Math.min(100, Math.round((n / expectedReadings) * 100));
      const activeColor = activePct >= 70 ? 'var(--green)' : '#eab308';
      document.getElementById('kpi-count').innerHTML = `${{t('{{n}} readings · ', {{ n }})}}<span style="color:${{activeColor}}" title="${{t('Active Sensor Time (target ≥70%)')}}">${{t('{{pct}}% active', {{ pct: activePct }})}}</span>`;
      const gmiEl = document.getElementById('kpi-gmi');
      gmiEl.textContent = `${{gmi.toFixed(2)}}%`;
      const isGmiPreliminary = (spanMs / 86400000) < 14 || activePct < 70;
      gmiEl.style.color = isGmiPreliminary
        ? 'var(--muted)'
        : (gmi < 7.0 ? 'var(--green)' : gmi <= 8.0 ? '#eab308' : '#f97316');
      const gmiRelEl = document.getElementById('kpi-gmi-reliability');
      if (gmiRelEl) {{
        gmiRelEl.textContent = isGmiPreliminary ? t('Preliminary: needs 14d & ≥70% active') : '';
      }}
      const gmiLabDeltaEl = document.getElementById('kpi-gmi-lab-delta');
      if (gmiLabDeltaEl) {{
        const labs = DATA.labHbA1c || [];
        if (labs.length) {{
          const lastLab = labs[labs.length - 1];
          const diffPct = gmi - lastLab.a1c_pct;
          const curMmolMol = Math.round((gmi - 2.15) / 0.0915);
          const diffMmolMol = curMmolMol - Math.round(lastLab.waarde);
          const sPct = diffPct >= 0 ? '+' : '';
          const sMmol = diffMmolMol >= 0 ? '+' : '';
          const dStr = new Date(lastLab.datum + 'T00:00:00').toLocaleDateString(LOCALE, {{ month: 'short', day: 'numeric' }});
          gmiLabDeltaEl.textContent = t('vs. Last Lab: {{a}}% ({{m}} mmol/mol) on {{d}} ({{dp}}% / {{dm}} mmol/mol)', {{ a: lastLab.a1c_pct.toFixed(1), m: Math.round(lastLab.waarde), d: dStr, dp: sPct + diffPct.toFixed(1), dm: sMmol + diffMmolMol }});
        }} else {{
          gmiLabDeltaEl.textContent = '';
        }}
      }}
      if (typeof renderLabResults === 'function') renderLabResults(gmi, avg);
      const cvEl = document.getElementById('kpi-cv');
      cvEl.textContent = `${{cv.toFixed(1)}}%`;
      cvEl.style.color = cv <= 36 ? 'var(--green)' : '#eab308';
      document.getElementById('kpi-minmax').textContent = t('Min {{a}} · Max {{b}}', {{ a: fmtVal(Math.min(...vals), 2), b: fmtVal(Math.max(...vals), 2) }});

      // Day (06:00-22:00) vs Night (22:00-06:00) split
      const dayPts = pts.filter(p => {{ const h = new Date(p.t).getHours(); return h >= 6 && h < 22; }});
      const nightPts = pts.filter(p => {{ const h = new Date(p.t).getHours(); return h < 6 || h >= 22; }});
      const calcSplit = (arr) => {{
        if (!arr.length) return '--';
        const inR = arr.filter(p => p.y >= TARGET_LOW && p.y <= TARGET_HIGH).length / arr.length * 100;
        const m = arr.reduce((a, p) => a + p.y, 0) / arr.length;
        return `${{inR.toFixed(0)}}% (${{fmtVal(m, 1)}})`;
      }};
      document.getElementById('kpi-daynight').innerHTML = `${{t('Day: {{x}}', {{ x: calcSplit(dayPts) }})}}<br>${{t('Night: {{x}}', {{ x: calcSplit(nightPts) }})}}`;

      // Distinct Low (<3.9) and High (>10.0) episodes lasting >= 15 min
      const countEpisodes = (pred) => {{
        let count = 0, startTs = null, lastTs = null;
        for (const p of pts) {{
          const ts = new Date(p.t).getTime();
          if (pred(p.y)) {{
            if (startTs === null) {{
              startTs = ts;
            }} else if (ts - lastTs > 30 * 60000) {{
              if (lastTs - startTs >= 15 * 60000) count++;
              startTs = ts;
            }}
            lastTs = ts;
          }} else if (startTs !== null) {{
            if (lastTs - startTs >= 15 * 60000) count++;
            startTs = null;
            lastTs = null;
          }}
        }}
        if (startTs !== null && lastTs - startTs >= 15 * 60000) count++;
        return count;
      }};
      const lowEps = countEpisodes(v => v < TARGET_LOW);
      const highEps = countEpisodes(v => v > TARGET_HIGH);
      const lowColor = lowEps >= 1 ? 'var(--red)' : 'var(--green)';
      document.getElementById('kpi-episodes').innerHTML = `<span style="color:${{lowColor}}">${{t('{{n}} Low', {{ n: lowEps }})}}</span> · <span style="color:#eab308">${{t('{{n}} High', {{ n: highEps }})}}</span>`;
    }}

    function renderCharts(range) {{
      updateUnitLabels();
      updatePager(range);
      const pts = filterPoints(range);
      updateKPIs(pts);

      const minTs = pts.length ? new Date(pts[0].t).getTime() : 0;
      const maxTs = pts.length ? new Date(pts[pts.length - 1].t).getTime() : 0;
      const xRangeHours = range === 'custom' ? getCustomHours() : RANGE_HOURS[range];
      const allLast = DATA.points.length ? new Date(DATA.points[DATA.points.length - 1].t).getTime() : 0;
      const xMax = xRangeHours && allLast ? allLast - pageOffset * xRangeHours * 3600000 : (maxTs || Date.now());
      const xMin = xRangeHours ? xMax - xRangeHours * 3600000 : minTs;
      const xSpanHours = Math.max(0.1, (xMax - xMin) / 3600000);
      const toX = (tsMs) => (tsMs - xMin) / 3600000;

      const values = pts.map(p => ({{ x: toX(new Date(p.t).getTime()), y: toDisplayVal(p.y) }}));

      const mealPoints = [];
      const notePoints = [];
      const labPoints = [];
      const mealMeta = [];
      const noteMeta = [];
      const labMeta = [];

      const mealWindows = [];
      (DATA.events || []).forEach(ev => {{
        const evMs = new Date(ev.t).getTime();
        if (pts.length === 0 || evMs < xMin - 2 * 3600000 || evMs > xMax + 3600000) return;
        if (ev.type === 5) {{
          if (evMs >= xMin && evMs <= xMax) {{
            mealPoints.push({{ x: toX(evMs), y: toDisplayVal(2.3) }});
            mealMeta.push(ev);
          }}
          mealWindows.push({{ startX: toX(evMs), endX: toX(evMs + 2 * 3600000) }});
        }} else if (ev.type === 6) {{
          if (evMs >= xMin && evMs <= xMax) {{
            notePoints.push({{ x: toX(evMs), y: 1.9 }});
            noteMeta.push(ev);
          }}
        }}
      }});

      (DATA.labGlucose || []).forEach(lg => {{
        const lgMs = new Date(lg.t).getTime();
        if (pts.length === 0 || lgMs < xMin || lgMs > xMax) return;
        labPoints.push({{ x: toX(lgMs), y: toDisplayVal(lg.mmol) }});
        labMeta.push(lg);
      }});

      const postMealHighlightPlugin = {{
        id: 'postMealHighlight',
        beforeDatasetsDraw(chart) {{
          if (!mealWindows.length) return;
          const {{ ctx, chartArea, scales: {{ x }} }} = chart;
          if (!chartArea || !x) return;
          const intervals = [];
          mealWindows.forEach(w => {{
            const x1 = Math.max(chartArea.left, Math.min(chartArea.right, x.getPixelForValue(w.startX)));
            const x2 = Math.max(chartArea.left, Math.min(chartArea.right, x.getPixelForValue(w.endX)));
            if (Number.isFinite(x1) && Number.isFinite(x2) && x2 > x1) {{
              intervals.push({{ x1, x2 }});
            }}
          }});
          if (!intervals.length) return;
          intervals.sort((a, b) => a.x1 - b.x1);
          const merged = [{{ ...intervals[0] }}];
          for (let i = 1; i < intervals.length; i++) {{
            const prev = merged[merged.length - 1];
            if (intervals[i].x1 <= prev.x2) {{
              prev.x2 = Math.max(prev.x2, intervals[i].x2);
            }} else {{
              merged.push({{ ...intervals[i] }});
            }}
          }}
          ctx.save();
          merged.forEach(m => {{
            ctx.fillStyle = 'rgba(56, 189, 248, 0.14)';
            ctx.fillRect(m.x1, chartArea.top, m.x2 - m.x1, chartArea.bottom - chartArea.top);
            ctx.strokeStyle = 'rgba(56, 189, 248, 0.35)';
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.moveTo(m.x2, chartArea.top);
            ctx.lineTo(m.x2, chartArea.bottom);
            ctx.stroke();
          }});
          intervals.forEach(iv => {{
            ctx.strokeStyle = 'rgba(56, 189, 248, 0.6)';
            ctx.lineWidth = 2;
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.moveTo(iv.x1, chartArea.top);
            ctx.lineTo(iv.x1, chartArea.bottom);
            ctx.stroke();
          }});
          ctx.restore();
        }}
      }};

      if (glucoseChart) glucoseChart.destroy();
      glucoseChart = new Chart(document.getElementById('glucoseChart'), {{
        type: 'line',
        data: {{
          datasets: [
            {{
              label: `Glucose (${{unitLabel()}})`,
              data: values,
              borderColor: '#38bdf8',
              pointBackgroundColor: (ctx) => (ctx.parsed?.y > TARGET_HIGH ? '#eab308' : '#38bdf8'),
              pointBorderColor: (ctx) => (ctx.parsed?.y > TARGET_HIGH ? '#eab308' : '#38bdf8'),
              segment: {{
                borderColor: (ctx) => {{
                  const y0 = ctx.p0?.parsed?.y;
                  const y1 = ctx.p1?.parsed?.y;
                  return (y0 > TARGET_HIGH || y1 > TARGET_HIGH) ? '#eab308' : '#38bdf8';
                }},
              }},
              backgroundColor: 'rgba(56, 189, 248, 0.15)',
              borderWidth: 2,
              pointRadius: 1.5,
              tension: 0.25,
            }},
            {{
              label: t('Meal'),
              data: mealPoints,
              showLine: false,
              pointStyle: 'circle',
              pointRadius: 4,
              pointHoverRadius: 6,
              backgroundColor: '#f59e0b',
              borderColor: '#fef3c7',
              borderWidth: 1,
            }},
            {{
              label: t('Note'),
              data: notePoints,
              showLine: false,
              pointStyle: 'circle',
              pointRadius: 4,
              pointHoverRadius: 6,
              backgroundColor: '#a78bfa',
              borderColor: '#ede9fe',
              borderWidth: 1,
            }},
            {{
              label: t('Lab Draw'),
              data: labPoints,
              showLine: false,
              pointStyle: 'rectRot',
              pointRadius: 6,
              pointHoverRadius: 8,
              backgroundColor: '#a855f7',
              borderColor: '#f3e8ff',
              borderWidth: 1.5,
            }}
          ]
        }},
        options: {{
          animation: false,
          responsive: true,
          plugins: {{
            legend: {{ labels: {{ color: '#94a3b8' }} }},
            tooltip: {{
              callbacks: {{
                label: (ctx) => (ctx.datasetIndex === 1 || ctx.datasetIndex === 2)
                  ? ctx.dataset.label
                  : `${{ctx.dataset.label}}: ${{ctx.formattedValue}}`,
                title: (items) => items.length ? new Date(xMin + items[0].parsed.x * 3600000).toLocaleString(LOCALE, {{ month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }}) : '',
                afterLabel: (ctx) => {{
                  if (ctx.datasetIndex === 1 && mealMeta[ctx.dataIndex]) {{
                    const m = mealMeta[ctx.dataIndex];
                    const carbs = m.carbs_grams != null ? t('{{g}}g carbs', {{ g: m.carbs_grams }}) : (m.non_numeric_food ? t('non-numeric food') : '');
                    return [[carbs, m.notes].filter(Boolean).join(' — '), ...recoveryLines(new Date(m.t).getTime())].filter(Boolean);
                  }}
                  if (ctx.datasetIndex === 2 && noteMeta[ctx.dataIndex]) {{
                    return noteMeta[ctx.dataIndex].notes;
                  }}
                  if (ctx.datasetIndex === 3 && labMeta[ctx.dataIndex]) {{
                    const lg = labMeta[ctx.dataIndex];
                    const dayPts = DATA.points.filter(p => p.day === lg.day);
                    const dayAvg = dayPts.length ? (dayPts.reduce((a, p) => a + p.y, 0) / dayPts.length).toFixed(2) + ' mmol/L' : t('N/A');
                    return [t('Lab: {{mmol}} mmol/L ({{mg}} mg/dL)', {{ mmol: lg.mmol.toFixed(2), mg: lg.mg_dl }}), t('Same-day CGM avg: {{x}}', {{ x: dayAvg }})];
                  }}
                  return '';
                }}
              }}
            }}
          }},
          scales: {{
            x: {{
              type: 'linear',
              min: 0,
              max: xSpanHours,
              ticks: {{
                color: '#94a3b8',
                maxTicksLimit: 10,
                callback: (val) => {{
                  const d = new Date(xMin + val * 3600000);
                  return (xRangeHours && xRangeHours <= 24)
                    ? d.toLocaleTimeString(LOCALE, {{ hour: '2-digit', minute: '2-digit' }})
                    : d.toLocaleString(LOCALE, {{ month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }});
                }}
              }},
              grid: {{ color: '#1e293b' }}
            }},
            y: {{ min: 1.5, suggestedMax: 14, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
          }}
        }},
        plugins: [targetBandPlugin, postMealHighlightPlugin]
      }});

      const agpEnabled = document.getElementById('agp-toggle')?.checked;
      const byDay = {{}};
      pts.forEach(p => {{
        if (!byDay[p.day]) byDay[p.day] = [];
        byDay[p.day].push({{ x: p.hour, y: p.y }});
      }});
      const palette = ['#38bdf8', '#a78bfa', '#34d399', '#fbbf24', '#f472b6', '#60a5fa'];
      const dayDatasets = Object.entries(byDay).map(([day, data], idx) => ({{
        label: day,
        data,
        borderColor: agpEnabled ? 'rgba(148, 163, 184, 0.22)' : palette[idx % palette.length],
        borderWidth: agpEnabled ? 1 : 1.8,
        pointRadius: 0,
        tension: 0.25,
      }}));

      const overlayDatasets = [];
      if (agpEnabled && pts.length > 0) {{
        const buckets = Array.from({{ length: 48 }}, () => []);
        pts.forEach(p => {{
          const idx = Math.min(47, Math.max(0, Math.floor(p.hour * 2)));
          buckets[idx].push(p.y);
        }});
        const quantile = (sorted, q) => {{
          const pos = (sorted.length - 1) * q;
          const base = Math.floor(pos);
          const rest = pos - base;
          return sorted[base + 1] !== undefined ? sorted[base] + rest * (sorted[base + 1] - sorted[base]) : sorted[base];
        }};
        const p25 = [], p50 = [], p75 = [];
        buckets.forEach((arr, i) => {{
          if (!arr.length) return;
          arr.sort((a, b) => a - b);
          const x = i * 0.5 + 0.25;
          p25.push({{ x, y: quantile(arr, 0.25) }});
          p50.push({{ x, y: quantile(arr, 0.50) }});
          p75.push({{ x, y: quantile(arr, 0.75) }});
        }});
        overlayDatasets.push(
          {{ label: t('75th Percentile'), data: p75, borderColor: 'transparent', pointRadius: 0, tension: 0.3, fill: false }},
          {{ label: t('IQR (25th–75th)'), data: p25, borderColor: 'transparent', backgroundColor: 'rgba(56, 189, 248, 0.2)', pointRadius: 0, tension: 0.3, fill: '-1' }},
          {{ label: t('Median (50th)'), data: p50, borderColor: '#38bdf8', borderWidth: 2.5, pointRadius: 0, tension: 0.3, fill: false }}
        );
      }}
      overlayDatasets.push(...dayDatasets);

      if (overlayChart) overlayChart.destroy();
      overlayChart = new Chart(document.getElementById('overlayChart'), {{
        type: 'line',
        data: {{ datasets: overlayDatasets }},
        options: {{
          animation: false,
          responsive: true,
          plugins: {{ legend: {{ labels: {{ color: '#94a3b8' }} }} }},
          scales: {{
            x: {{ type: 'linear', min: 0, max: 24, title: {{ display: true, text: t('Hour of Day'), color: '#94a3b8' }}, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }},
            y: {{ min: 2, suggestedMax: 14, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
          }}
        }},
        plugins: [targetBandPlugin]
      }});
      const hourBuckets = Array.from({{ length: 24 }}, () => []);
      pts.forEach(p => {{
        const h = new Date(p.t).getHours();
        hourBuckets[h].push(p.y);
      }});
      const hourLabels = hourBuckets.map((_, h) => `${{String(h).padStart(2, '0')}}:00`);
      const hourAvgs = hourBuckets.map(arr => arr.length ? +(arr.reduce((a, b) => a + b, 0) / arr.length).toFixed(2) : null);
      const hourColors = hourAvgs.map(v => {{
        if (v === null) return 'rgba(148, 163, 184, 0.25)';
        if (v < TARGET_LOW) return '#ef4444';
        if (v <= TARGET_HIGH) return '#22c55e';
        if (v <= 13.9) return '#eab308';
        return '#f97316';
      }});

      if (hourlyAvgChart) hourlyAvgChart.destroy();
      hourlyAvgChart = new Chart(document.getElementById('hourlyAvgChart'), {{
        type: 'bar',
        data: {{
          labels: hourLabels,
          datasets: [{{
            label: t(currentUnit === 'mgdl' ? 'Avg Glucose (mg/dL)' : 'Avg Glucose (mmol/L)'),
            data: hourAvgs,
            backgroundColor: hourColors,
            borderRadius: 4,
          }}]
        }},
        options: {{
          animation: false,
          responsive: true,
          plugins: {{
            legend: {{ display: false }},
            tooltip: {{
              callbacks: {{
                title: (items) => {{
                  const h = items[0]?.dataIndex ?? 0;
                  const hh = String(h).padStart(2, '0');
                  return `${{hh}}:00 – ${{hh}}:59`;
                }},
                label: (ctx) => {{
                  const h = ctx.dataIndex;
                  const count = hourBuckets[h].length;
                  return ctx.parsed.y !== null
                    ? `${{ctx.parsed.y}} mmol/L (${{count}} readings)`
                    : 'No data';
                }}
              }}
            }}
          }},
          scales: {{
            x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: 'rgba(148,163,184,0.1)' }} }},
            y: {{
              min: 2,
              suggestedMax: 16,
              ticks: {{ color: '#94a3b8' }},
              grid: {{ color: 'rgba(148,163,184,0.12)' }}
            }}
          }}
        }},
        plugins: [targetBandPlugin]
      }});

      const patternsEl = document.getElementById('hourly-patterns');
      const rangeHours = range === 'custom' ? getCustomHours() : RANGE_HOURS[range];
      const isSingleDay = range === '24h' || (rangeHours && rangeHours <= 24);
      if (patternsEl) {{
        if (isSingleDay) {{
          patternsEl.style.display = 'none';
          patternsEl.innerHTML = '';
        }} else {{
          const formatHourSpans = (hours) => {{
            if (!hours.length) return t('None');
            const spans = [];
            let start = hours[0];
            let end = hours[0];
            for (let i = 1; i < hours.length; i++) {{
              if (hours[i] === end + 1) {{
                end = hours[i];
              }} else {{
                spans.push(`${{String(start).padStart(2, '0')}}:00–${{String(end).padStart(2, '0')}}:59`);
                start = end = hours[i];
              }}
            }}
            spans.push(`${{String(start).padStart(2, '0')}}:00–${{String(end).padStart(2, '0')}}:59`);
            return spans.join(', ');
          }};
          const alwaysInTarget = [];
          const alwaysAboveTarget = [];
          hourBuckets.forEach((arr, h) => {{
            if (!arr.length) return;
            if (arr.every(v => v >= TARGET_LOW && v <= TARGET_HIGH)) {{
              alwaysInTarget.push(h);
            }} else if (arr.every(v => v > TARGET_HIGH)) {{
              alwaysAboveTarget.push(h);
            }}
          }});
          patternsEl.style.display = 'flex';
          patternsEl.innerHTML =
            `<span><strong style="color:var(--green)">${{t('Always in Target (3.9–10.0):')}}</strong> ${{formatHourSpans(alwaysInTarget)}}</span>` +
            `<span><strong style="color:#eab308">${{t('Always Above Target (>10.0):')}}</strong> ${{formatHourSpans(alwaysAboveTarget)}}</span>`;
        }}
      }}
    }}

    const STORAGE_KEYS = {{
      range: 'librelinkup_range',
      customVal: 'librelinkup_custom_val',
      customUnit: 'librelinkup_custom_unit',
    }};

    function saveRangeState(range) {{
      try {{
        localStorage.setItem(STORAGE_KEYS.range, range);
        const val = document.getElementById('custom-range-val')?.value || '';
        const unit = document.getElementById('custom-range-unit')?.value || 'd';
        localStorage.setItem(STORAGE_KEYS.customVal, val);
        localStorage.setItem(STORAGE_KEYS.customUnit, unit);
        sessionStorage.setItem('librelinkup_page_offset', String(pageOffset));
      }} catch (_) {{}}
    }}

    function loadRangeState() {{
      try {{
        const val = localStorage.getItem(STORAGE_KEYS.customVal);
        const unit = localStorage.getItem(STORAGE_KEYS.customUnit);
        if (val !== null && document.getElementById('custom-range-val')) {{
          document.getElementById('custom-range-val').value = val;
        }}
        if (unit && document.getElementById('custom-range-unit')) {{
          document.getElementById('custom-range-unit').value = unit;
        }}
        const range = localStorage.getItem(STORAGE_KEYS.range) || '24h';
        const savedOffset = parseInt(sessionStorage.getItem('librelinkup_page_offset') || '0', 10);
        pageOffset = Number.isFinite(savedOffset) && savedOffset > 0 ? savedOffset : 0;
        if (range === 'custom' && !getCustomHours()) return '24h';
        return range;
      }} catch (_) {{
        return '24h';
      }}
    }}

    function applyRange(range) {{
      const btn = document.querySelector(`.controls button[data-range="${{range}}"]`)
        || document.querySelector('.controls button[data-range="24h"]');
      const effectiveRange = btn?.dataset.range || '24h';
      document.querySelectorAll('.controls button').forEach(b => b.classList.remove('active'));
      btn?.classList.add('active');
      saveRangeState(effectiveRange);
      renderCharts(effectiveRange);
    }}

    document.querySelectorAll('.unit-btn').forEach(btn => {{
      btn.addEventListener('click', () => {{
        currentUnit = btn.dataset.unit;
        if (typeof localStorage !== 'undefined') localStorage.setItem('cgm_unit', currentUnit);
        const activeRange = document.querySelector('.controls button.active')?.dataset.range || '24h';
        applyRange(activeRange);
      }});
    }});

    document.querySelectorAll('.controls button').forEach(btn => {{
      btn.addEventListener('click', () => {{
        if (btn.dataset.range === 'custom' && !getCustomHours()) {{
          document.getElementById('custom-range-val')?.focus();
          return;
        }}
        pageOffset = 0;
        applyRange(btn.dataset.range);
      }});
    }});

    document.getElementById('page-prev')?.addEventListener('click', () => {{
      pageOffset += 1;
      applyRange(document.querySelector('.controls button.active')?.dataset.range || '24h');
    }});
    document.getElementById('page-next')?.addEventListener('click', () => {{
      pageOffset = Math.max(0, pageOffset - 1);
      applyRange(document.querySelector('.controls button.active')?.dataset.range || '24h');
    }});

    document.getElementById('custom-range-val')?.addEventListener('keydown', (e) => {{
      if (e.key === 'Enter' && getCustomHours()) {{
        applyRange('custom');
      }}
    }});

    document.getElementById('custom-range-val')?.addEventListener('input', () => {{
      if (getCustomHours()) {{
        pageOffset = 0;
        applyRange('custom');
      }}
    }});

    document.getElementById('custom-range-unit')?.addEventListener('change', () => {{
      if (getCustomHours()) {{
        pageOffset = 0;
        applyRange('custom');
      }}
    }});

    const REFRESH_INTERVAL_SEC = 60;
    const pageLoadedAt = new Date();
    const latestDataAt = DATA.latestData ? new Date(DATA.latestData) : null;
    const timeFmt = {{ hour: '2-digit', minute: '2-digit', second: '2-digit' }};

    function formatAge(ms) {{
      if (ms < 0) {{
        const futureSec = Math.floor(Math.abs(ms) / 1000);
        if (futureSec < 60) return t('in {{n}}s', {{ n: futureSec }});
        const futureMins = Math.floor(futureSec / 60);
        return t('in {{n}}m', {{ n: futureMins }});
      }}
      const totalSec = Math.floor(ms / 1000);
      if (totalSec < 60) return t('{{n}}s ago', {{ n: totalSec }});
      const mins = Math.floor(totalSec / 60);
      if (mins < 60) return t('{{n}}m ago', {{ n: mins }});
      const hrs = Math.floor(mins / 60);
      const remMins = mins % 60;
      return t('{{h}}h {{m}}m ago', {{ h: hrs, m: remMins }});
    }}

    // Auto-refresh is paused while a dialog is open or the user is typing in a field,
    // so a reload never closes a form or throws away input.
    function refreshPaused() {{
      const mealModal = document.getElementById('meal-modal');
      if (mealModal && mealModal.style.display !== 'none') return true;
      if (document.getElementById('disclaimer-modal')?.classList.contains('open')) return true;
      const el = document.activeElement;
      if (el && (el.tagName === 'TEXTAREA' || (el.tagName === 'INPUT' && !['checkbox', 'radio', 'button', 'submit'].includes(el.type)))) return true;
      return false;
    }}

    function updateStatusBar() {{
      const now = new Date();
      document.getElementById('status-now').textContent = now.toLocaleTimeString(LOCALE, timeFmt);
      document.getElementById('status-refresh').textContent = pageLoadedAt.toLocaleTimeString(LOCALE, timeFmt);
      const elapsedSec = Math.floor((now - pageLoadedAt) / 1000);
      const remainingSec = Math.max(0, REFRESH_INTERVAL_SEC - elapsedSec);
      const paused = refreshPaused();
      document.getElementById('status-countdown').textContent = paused && remainingSec === 0 ? t('paused') : remainingSec;
      if (remainingSec === 0 && !paused && window._appReady && !window._reloading) {{
        window._reloading = true;
        window.location.reload();
      }}
      const latestEl = document.getElementById('status-latest');
      if (latestDataAt && !isNaN(latestDataAt)) {{
        latestEl.textContent = latestDataAt.toLocaleTimeString(LOCALE, timeFmt) + ' (' + formatAge(now - latestDataAt) + ')';
      }} else {{
        latestEl.textContent = t('No data');
      }}
    }}

    updateStatusBar();
    setInterval(updateStatusBar, 1000);

    // Remember the AGP checkbox (preference) and scroll position (per tab) across reloads.
    (function () {{
      const agp = document.getElementById('agp-toggle');
      try {{ if (agp && localStorage.getItem('llu_agp') === '1') agp.checked = true; }} catch (e) {{}}
      agp?.addEventListener('change', () => {{
        try {{ localStorage.setItem('llu_agp', agp.checked ? '1' : '0'); }} catch (e) {{}}
      }});
      if ('scrollRestoration' in history) history.scrollRestoration = 'manual';
      window.addEventListener('pagehide', () => {{
        try {{ sessionStorage.setItem('llu_scroll_y', String(window.scrollY)); }} catch (e) {{}}
      }});
    }})();

    const initialRange = loadRangeState();
    setLang(LANG);
    applyRange(initialRange);
    window._appReady = true;
    try {{
      const y = parseInt(sessionStorage.getItem('llu_scroll_y') || '0', 10);
      if (y > 0) requestAnimationFrame(() => window.scrollTo(0, y));
    }} catch (e) {{}}
    document.getElementById('lang-select')?.addEventListener('change', (e) => setLang(e.target.value));
    var hba1cChart = null;
    var labGlucoseChart = null;
    function renderLabResults(currentGmi, currentCgmAvg) {{
      const labs = DATA.labHbA1c || [];
      const glucs = DATA.labGlucose || [];

      const hba1cEl = document.getElementById('lab-kpi-hba1c');
      const hba1cDeltaEl = document.getElementById('lab-kpi-hba1c-delta');
      const daysEl = document.getElementById('lab-kpi-days');
      if (labs.length) {{
        const last = labs[labs.length - 1];
        hba1cEl.textContent = `${{last.a1c_pct.toFixed(1)}}% (${{Math.round(last.waarde)}} mmol/mol)`;
        hba1cEl.style.color = last.a1c_pct < 7.0 ? 'var(--green)' : last.a1c_pct <= 8.0 ? '#eab308' : '#f97316';
        const parts = [];
        if (labs.length >= 2) {{
          const prev = labs[labs.length - 2];
          const dp = last.a1c_pct - prev.a1c_pct;
          const dm = Math.round(last.waarde - prev.waarde);
          parts.push(t('vs. prev lab: {{dp}}% ({{dm}} mmol/mol)', {{ dp: (dp >= 0 ? '+' : '') + dp.toFixed(1), dm: (dm >= 0 ? '+' : '') + dm }}));
        }}
        if (Number.isFinite(currentGmi) && currentGmi > 0) {{
          const dg = currentGmi - last.a1c_pct;
          parts.push(t('vs. Est. GMI ({{g}}%): {{d}}%', {{ g: currentGmi.toFixed(1), d: (dg >= 0 ? '+' : '') + dg.toFixed(1) }}));
        }}
        hba1cDeltaEl.textContent = parts.join(' · ') || t('Drawn on {{d}}', {{ d: last.datum }});

        const daysAgo = Math.max(0, Math.floor((Date.now() - new Date(last.datum + 'T00:00:00').getTime()) / 86400000));
        daysEl.textContent = t('Last lab: {{n}} days ago', {{ n: daysAgo }});
        daysEl.style.color = daysAgo > 90 ? '#eab308' : 'var(--green)';
      }} else {{
        hba1cEl.textContent = '--';
        hba1cDeltaEl.textContent = t('No lab HbA1c data');
        daysEl.textContent = '--';
      }}

      const glucEl = document.getElementById('lab-kpi-glucose');
      const glucSubEl = document.getElementById('lab-kpi-glucose-sub');
      if (glucs.length) {{
        const lastG = glucs[glucs.length - 1];
        glucEl.textContent = `${{lastG.mmol.toFixed(2)}} mmol/L`;
        glucEl.style.color = lastG.mmol < 3.9 ? 'var(--red)' : lastG.mmol <= 8.6 ? 'var(--green)' : lastG.mmol <= 10.2 ? '#eab308' : '#f97316';
        const cgmStr = Number.isFinite(currentCgmAvg) && currentCgmAvg > 0 ? `${{currentCgmAvg.toFixed(2)}} mmol/L` : '--';
        glucSubEl.textContent = t('Drawn {{d}} · Current CGM Avg: {{x}}', {{ d: lastG.day, x: cgmStr }});
      }} else {{
        glucEl.textContent = '--';
        glucSubEl.textContent = t('No lab glucose data');
      }}

      // HbA1c Trend Chart
      const hba1cBandPlugin = {{
        id: 'hba1cBands',
        beforeDatasetsDraw(chart) {{
          const {{ ctx, chartArea, scales: {{ y }} }} = chart;
          if (!chartArea || !y) return;
          ctx.save();
          const y53 = y.getPixelForValue(53);
          const y64 = y.getPixelForValue(64);
          ctx.fillStyle = 'rgba(34, 197, 94, 0.08)';
          ctx.fillRect(chartArea.left, y53, chartArea.right - chartArea.left, chartArea.bottom - y53);
          ctx.fillStyle = 'rgba(234, 179, 8, 0.08)';
          ctx.fillRect(chartArea.left, y64, chartArea.right - chartArea.left, y53 - y64);
          ctx.fillStyle = 'rgba(249, 115, 22, 0.08)';
          ctx.fillRect(chartArea.left, chartArea.top, chartArea.right - chartArea.left, y64 - chartArea.top);
          ctx.restore();
        }}
      }};
      const hCanvas = document.getElementById('hba1cChart');
      if (hCanvas) {{
        Chart.getChart(hCanvas)?.destroy();
        hba1cChart = new Chart(hCanvas, {{
          type: 'line',
          data: {{
            labels: labs.map(l => l.datum),
            datasets: [{{
              label: t('HbA1c (mmol/mol)'),
              data: labs.map(l => l.waarde),
              borderColor: '#38bdf8',
              backgroundColor: 'rgba(56, 189, 248, 0.15)',
              pointBackgroundColor: labs.map(l => l.a1c_pct < 7.0 ? '#22c55e' : l.a1c_pct <= 8.0 ? '#eab308' : '#f97316'),
              pointRadius: 5,
              tension: 0.2,
            }}]
          }},
          options: {{
          animation: false,
            responsive: true,
            plugins: {{
              legend: {{ labels: {{ color: '#94a3b8' }} }},
              tooltip: {{
                callbacks: {{
                  label: (ctx) => {{
                    const l = labs[ctx.dataIndex];
                    return `${{l.a1c_pct.toFixed(1)}}% (${{Math.round(l.waarde)}} mmol/mol) · eAG ${{l.eag_mmol.toFixed(1)}} mmol/L`;
                  }}
                }}
              }}
            }},
            scales: {{
              x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#1e293b' }} }},
              y: {{ suggestedMin: 30, suggestedMax: 90, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
            }}
          }},
          plugins: [hba1cBandPlugin]
        }});
      }}

      // Lab Glucose History Chart
      const lgBandPlugin = {{
        id: 'labGlucoseBands',
        beforeDatasetsDraw(chart) {{
          const {{ ctx, chartArea, scales: {{ y }} }} = chart;
          if (!chartArea || !y) return;
          ctx.save();
          const y39 = y.getPixelForValue(3.9);
          const y86 = y.getPixelForValue(8.6);
          const y102 = y.getPixelForValue(10.2);
          ctx.fillStyle = 'rgba(239, 68, 68, 0.08)';
          ctx.fillRect(chartArea.left, y39, chartArea.right - chartArea.left, chartArea.bottom - y39);
          ctx.fillStyle = 'rgba(34, 197, 94, 0.08)';
          ctx.fillRect(chartArea.left, y86, chartArea.right - chartArea.left, y39 - y86);
          ctx.fillStyle = 'rgba(234, 179, 8, 0.08)';
          ctx.fillRect(chartArea.left, y102, chartArea.right - chartArea.left, y86 - y102);
          ctx.fillStyle = 'rgba(249, 115, 22, 0.08)';
          ctx.fillRect(chartArea.left, chartArea.top, chartArea.right - chartArea.left, y102 - chartArea.top);
          ctx.restore();
        }}
      }};
      const lgCanvas = document.getElementById('labGlucoseChart');
      if (lgCanvas) {{
        Chart.getChart(lgCanvas)?.destroy();
        labGlucoseChart = new Chart(lgCanvas, {{
          type: 'line',
          data: {{
            labels: glucs.map(g => g.day),
            datasets: [{{
              label: t('Lab Glucose (mmol/L)'),
              data: glucs.map(g => g.mmol),
              borderColor: '#a855f7',
              backgroundColor: 'rgba(168, 85, 247, 0.15)',
              pointBackgroundColor: glucs.map(g => g.mmol < 3.9 ? '#ef4444' : g.mmol <= 8.6 ? '#22c55e' : g.mmol <= 10.2 ? '#eab308' : '#f97316'),
              pointRadius: 5,
              tension: 0.2,
            }}]
          }},
          options: {{
          animation: false,
            responsive: true,
            plugins: {{
              legend: {{ labels: {{ color: '#94a3b8' }} }},
              tooltip: {{
                callbacks: {{
                  label: (ctx) => {{
                    const g = glucs[ctx.dataIndex];
                    return `${{g.mmol.toFixed(2)}} mmol/L (${{g.mg_dl}} mg/dL)`;
                  }},
                  footer: () => [
                    t('Note: 8.6 / 10.2 mmol/L bands reflect avg-glucose cutoffs.'),
                    t('Venous draws may be fasting (4.4–7.2) or post-meal (<10.0).')
                  ]
                }}
              }}
            }},
            scales: {{
              x: {{ ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#1e293b' }} }},
              y: {{ suggestedMin: 3, suggestedMax: 16, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
            }}
          }},
          plugins: [lgBandPlugin]
        }});
      }}

      // Comparison Table
      const tbody = document.getElementById('lab-comparison-body');
      if (tbody) {{
        if (!labs.length) {{
          tbody.innerHTML = `<tr><td colspan="6" style="color:var(--muted);">${{t('No lab HbA1c records loaded.')}}</td></tr>`;
        }} else {{
          const glucByDay = new Map();
          glucs.forEach(g => glucByDay.set(g.day, g.mmol));
          tbody.innerHTML = labs.slice().reverse().map(l => {{
            const lg = glucByDay.has(l.datum) ? `${{glucByDay.get(l.datum).toFixed(2)}} mmol/L` : '--';
            const p14 = l.prior_14d_gmi != null ? `${{l.prior_14d_gmi.toFixed(2)}}% (${{t('{{n}}% active', {{ n: l.prior_14d_active_pct }})}})` : t('N/A ({{n}}% active)', {{ n: l.prior_14d_active_pct }});
            const diverge = l.prior_14d_gmi != null && Math.abs(l.a1c_pct - l.prior_14d_gmi) >= 0.5;
            const note = diverge
              ? '<span class="lab-badge" style="background:rgba(234,179,8,0.2);color:#eab308;" title="' + t('Lab A1C and 14d CGM GMI diverge — possible causes include red blood cell lifespan, iron deficiency, anemia, or acute glucose swings.') + '">' + t('Divergence') + '</span>'
              : '<span style="color:var(--muted);">--</span>';
            return `<tr>
              <td>${{l.datum}}</td>
              <td>${{l.a1c_pct.toFixed(1)}}% (${{Math.round(l.waarde)}} mmol/mol)</td>
              <td>${{l.eag_mmol.toFixed(1)}} mmol/L</td>
              <td>${{lg}}</td>
              <td>${{p14}}</td>
              <td>${{note}}</td>
            </tr>`;
          }}).join('');
        }}
      }}
    }}

    function applyView(view) {{
      const target = view === 'labs' ? 'labs' : 'overview';
      document.querySelectorAll('.nav-tab').forEach(b => b.classList.toggle('active', b.dataset.view === target));
      document.getElementById('view-overview').style.display = target === 'overview' ? '' : 'none';
      document.getElementById('view-labs').style.display = target === 'labs' ? '' : 'none';
      try {{ localStorage.setItem('llu_active_view', target); }} catch (e) {{}}
    }}

    document.querySelectorAll('.nav-tab').forEach(btn => {{
      btn.addEventListener('click', () => applyView(btn.dataset.view));
    }});

    try {{
      const savedView = localStorage.getItem('llu_active_view');
      if (savedView) applyView(savedView);
    }} catch (e) {{}}

    document.getElementById('agp-toggle')?.addEventListener('change', () => {{
      const activeRange = document.querySelector('.controls button.active')?.dataset.range || '24h';
      renderCharts(activeRange);
    }});
  </script>
  <script>
    (function () {{
      const modal = document.getElementById("meal-modal");
      const openBtn = document.getElementById("open-meal-modal");
      const closeBtn = document.getElementById("close-meal-modal");
      const cancelBtn = document.getElementById("cancel-meal-modal");
      const nowCb = document.getElementById("meal-now");
      const timeInput = document.getElementById("meal-time");
      const form = document.getElementById("meal-form");
      const statusEl = document.getElementById("meal-status");

      function localIsoMinute() {{
        const d = new Date();
        d.setMinutes(d.getMinutes() - d.getTimezoneOffset());
        return d.toISOString().slice(0, 16);
      }}

      function openModal() {{
        statusEl.textContent = "";
        statusEl.style.color = "var(--muted)";
        timeInput.value = localIsoMinute();
        modal.style.display = "flex";
        document.getElementById("meal-food").focus();
      }}

      function closeModal() {{
        modal.style.display = "none";
      }}

      // Keep an unsaved meal draft (and the open dialog) across a page reload.
      const DRAFT_KEY = "llu_meal_draft";
      let saved = false;
      window.addEventListener("pagehide", () => {{
        try {{
          if (saved || modal.style.display === "none") {{ sessionStorage.removeItem(DRAFT_KEY); return; }}
          sessionStorage.setItem(DRAFT_KEY, JSON.stringify({{
            food: document.getElementById("meal-food").value,
            carbs: document.getElementById("meal-carbs").value,
            now: nowCb.checked,
            time: timeInput.value,
          }}));
        }} catch (e) {{}}
      }});
      try {{
        const draft = JSON.parse(sessionStorage.getItem(DRAFT_KEY) || "null");
        if (draft) {{
          document.getElementById("meal-food").value = draft.food || "";
          document.getElementById("meal-carbs").value = draft.carbs || "";
          nowCb.checked = draft.now !== false;
          timeInput.disabled = nowCb.checked;
          timeInput.value = draft.time || localIsoMinute();
          modal.style.display = "flex";
        }}
      }} catch (e) {{}}

      openBtn.addEventListener("click", openModal);
      closeBtn.addEventListener("click", closeModal);
      cancelBtn.addEventListener("click", closeModal);
      modal.addEventListener("click", (e) => {{
        if (e.target === modal) closeModal();
      }});

      nowCb.addEventListener("change", () => {{
        timeInput.disabled = nowCb.checked;
        if (!nowCb.checked && !timeInput.value) {{
          timeInput.value = localIsoMinute();
        }}
      }});

      form.addEventListener("submit", async (e) => {{
        e.preventDefault();
        const food = document.getElementById("meal-food").value.trim();
        const carbs = parseFloat(document.getElementById("meal-carbs").value);
        const timeVal = nowCb.checked ? "now" : timeInput.value;

        statusEl.style.color = "var(--muted)";
        statusEl.textContent = t("Saving meal...");

        try {{
          const resp = await fetch("/api/meals", {{
            method: "POST",
            headers: {{ "Content-Type": "application/json" }},
            body: JSON.stringify({{ food, carbs_grams: carbs, time: timeVal }}),
          }});
          const data = await resp.json();
          if (!resp.ok) {{
            throw new Error(data.error || t("Failed to save meal"));
          }}
          const gluc = data.closest_glucose_mmol !== null && data.closest_glucose_mmol !== undefined
            ? `${{data.closest_glucose_mmol}} mmol/L (Δ ${{data.closest_glucose_delta_minutes}} min)`
            : "n/a";
          statusEl.style.color = "#22c55e";
          statusEl.textContent = t('Saved! Closest glucose: {{x}}', {{ x: gluc }});
          saved = true;
          form.reset();
          setTimeout(() => window.location.reload(), 700);
        }} catch (err) {{
          statusEl.style.color = "#ef4444";
          statusEl.textContent = window.location.protocol === "file:"
            ? t("Run 'python3 dashboard.py --serve' to save meals from the UI.")
            : (err.message || t("Error saving meal"));
        }}
      }});
    }})();
  </script>
</body>
</html>
"""


def generate_dashboard(
    input_path: Path | None,
    output_path: Path,
    demo: bool = False,
    labworks_path: Path | None = None,
    hba1c_path: Path | None = None,
    meals_path: Path | None = None,
) -> dict[str, Any]:
    """Read glucose data, compute stats, and write the HTML dashboard."""
    if demo:
        readings = generate_demo_readings()
        events: list[EventMarker] = []
        source_label = "demo (forced)"
    else:
        path, source_label = resolve_glucose_file(input_path)
        if path:
            readings, events = parse_glucose_jsonl(path)
        else:
            readings = generate_demo_readings()
            events = []

    custom_meals_file = meals_path if meals_path is not None else DEFAULT_MEALS_PATH
    custom_meals = parse_custom_meals_jsonl(custom_meals_file)
    if custom_meals:
        seen_events = {
            (e.timestamp.isoformat()[:16], e.record_type, e.notes)
            for e in events
        }
        for meal in custom_meals:
            key = (meal.timestamp.isoformat()[:16], meal.record_type, meal.notes)
            if key not in seen_events:
                seen_events.add(key)
                events.append(meal)
        events.sort(key=lambda e: e.timestamp)

    lw_file = resolve_data_file(labworks_path, LABWORKS_CANDIDATES, LABWORKS_CACHE_PATH)
    lab_glucose = parse_lab_glucose(lw_file) if lw_file else []

    hba1c_file = resolve_data_file(hba1c_path, HBA1C_CANDIDATES, HBA1C_CACHE_PATH)
    lab_hba1c = parse_lab_hba1c(hba1c_file) if hba1c_file else []

    stats = compute_stats(readings)
    html = render_dashboard_html(
        readings,
        stats,
        source_label,
        events=events,
        lab_glucose=lab_glucose,
        lab_hba1c=lab_hba1c,
    )
    output_path.write_text(html, encoding="utf-8")
    return {
        "stats": stats,
        "events_count": len(events),
        "source_label": source_label,
    }


def serve_dashboard(
    input_path: Path | None,
    output_path: Path,
    demo: bool,
    host: str,
    port: int,
    interval: int,
) -> None:
    """Continuously regenerate the dashboard and serve it over HTTP."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )
    result = generate_dashboard(input_path, output_path, demo=demo)
    stats = result["stats"]
    logger.info(
        "Generated %s (%s readings, %s events, source: %s) | TIR: %s%% | Avg: %s mmol/L",
        output_path,
        stats["count"],
        result["events_count"],
        result["source_label"],
        stats["tir_in_pct"],
        stats["avg_mmol"],
    )

    stop_event = threading.Event()

    def _refresh_loop() -> None:
        while not stop_event.wait(interval):
            try:
                res = generate_dashboard(input_path, output_path, demo=demo)
                s = res["stats"]
                logger.info(
                    "Refreshed %s (%s readings, %s events, source: %s) | TIR: %s%% | Avg: %s mmol/L",
                    output_path,
                    s["count"],
                    res["events_count"],
                    res["source_label"],
                    s["tir_in_pct"],
                    s["avg_mmol"],
                )
            except Exception:
                logger.exception("Failed to refresh dashboard")

    serve_dir = str(output_path.resolve().parent)

    class _DashboardRequestHandler(http.server.SimpleHTTPRequestHandler):
        def do_POST(self) -> None:
            if self.path != "/api/meals":
                self.send_error(404, "Not Found")
                return

            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(400, "Invalid Content-Length")
                return

            raw_body = self.rfile.read(length)
            try:
                payload = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(400, {"error": "Invalid JSON body"})
                return

            if not isinstance(payload, dict):
                self._send_json(400, {"error": "Expected JSON object"})
                return

            food = str(payload.get("food") or "").strip()
            if not food:
                self._send_json(400, {"error": "Food description is required"})
                return

            try:
                carbs_grams = float(payload.get("carbs_grams"))
            except (TypeError, ValueError):
                self._send_json(400, {"error": "Valid carbs_grams number is required"})
                return

            if carbs_grams < 0:
                self._send_json(400, {"error": "carbs_grams cannot be negative"})
                return

            from meals import add_custom_meal, parse_meal_time

            try:
                meal_time = parse_meal_time(payload.get("time"))
                meal = add_custom_meal(
                    food=food,
                    carbs_grams=carbs_grams,
                    meal_time=meal_time,
                    meals_path=DEFAULT_MEALS_PATH,
                    glucose_path=input_path,
                )
                generate_dashboard(input_path, output_path, demo=demo)
            except ValueError as exc:
                self._send_json(400, {"error": str(exc)})
                return
            except Exception as exc:
                logger.exception("Failed to save custom meal")
                self._send_json(500, {"error": str(exc)})
                return

            self._send_json(201, meal.to_dict())

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            body = json.dumps(data).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    handler = functools.partial(
        _DashboardRequestHandler,
        directory=serve_dir,
    )
    server = http.server.ThreadingHTTPServer((host, port), handler)

    def _handle_signal(signum: int, _frame: Any) -> None:
        logger.info("Received signal %s, shutting down...", signum)
        stop_event.set()
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, _handle_signal)

    worker = threading.Thread(target=_refresh_loop, daemon=True)
    worker.start()

    url = f"http://{host}:{port}/{output_path.name}"
    logger.info("Serving dashboard at %s (refreshing every %ss)", url, interval)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        logger.info("Interrupted, shutting down...")
    finally:
        stop_event.set()
        server.server_close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate interactive LibreLinkUp glucose dashboard.")
    parser.add_argument("--input", type=Path, default=None, help="Optional path to glucose.jsonl/json1")
    parser.add_argument("--labworks", type=Path, default=None, help="Optional path to labworks.json/jsonl")
    parser.add_argument("--hba1c", type=Path, default=None, help="Optional path to hba1c.json")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT, help="Output HTML path")
    parser.add_argument("--demo", action="store_true", help="Force demo data")
    parser.add_argument("--open", action="store_true", help="Open generated dashboard in browser")
    parser.add_argument("--serve", action="store_true", help="Run continuously and serve over HTTP")
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"HTTP bind host (default: {DEFAULT_HOST})")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"HTTP port (default: {DEFAULT_PORT})")
    parser.add_argument(
        "--interval",
        type=int,
        default=DEFAULT_INTERVAL_SECONDS,
        help=f"Refresh interval in seconds when using --serve (default: {DEFAULT_INTERVAL_SECONDS})",
    )
    args = parser.parse_args()

    if args.serve:
        if args.open:
            webbrowser.open(f"http://{args.host}:{args.port}/{args.output.name}")
        serve_dashboard(
            input_path=args.input,
            output_path=args.output,
            demo=args.demo,
            host=args.host,
            port=args.port,
            interval=args.interval,
        )
        return

    result = generate_dashboard(
        args.input,
        args.output,
        demo=args.demo,
        labworks_path=args.labworks,
        hba1c_path=args.hba1c,
    )
    stats = result["stats"]
    print(
        f"Generated {args.output} ({stats['count']} readings, {result['events_count']} events, "
        f"source: {result['source_label']})"
    )
    print(
        f"TIR: {stats['tir_in_pct']}% | Avg: {stats['avg_mmol']} mmol/L | "
        f"GMI: {stats['gmi_pct']}% | CV: {stats['cv_pct']}%"
    )

    if args.open:
        webbrowser.open(args.output.resolve().as_uri())


if __name__ == "__main__":
    main()
