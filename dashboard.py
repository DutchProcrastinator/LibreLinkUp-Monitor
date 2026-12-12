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

TARGET_LOW_MMOL = 3.9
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
    """Locate the glucose data file without mutating the source in Documents."""
    if explicit_path is not None:
        if not explicit_path.exists():
            raise FileNotFoundError(f"Input file not found: {explicit_path}")
        return explicit_path, f"explicit ({explicit_path})"

    docs_dir = Path.home() / "Documents"
    for name in CANDIDATE_FILENAMES:
        candidate = docs_dir / name
        if candidate.is_file():
            CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidate, CACHE_PATH)
            return candidate, f"Documents ({candidate})"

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
    payload = json.dumps(
        {
            "points": points,
            "events": event_items,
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
  <meta http-equiv="refresh" content="60" />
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
  <div class="container">
    <header>
      <h1>LibreLinkUp Monitor</h1>
      <div class="source-badge">Source: {source_label}</div>
    </header>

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
        <div class="kpi-sub">3.31 + 0.02392 × mg/dL</div>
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

    <div class="chart-card">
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

  <script>
    // First-start medical disclaimer
    (function () {{
      const KEY = 'librelinkup_disclaimer_dismissed';
      const modal = document.getElementById('disclaimer-modal');
      const dontShow = document.getElementById('disclaimer-dont-show');
      const okBtn = document.getElementById('disclaimer-ok');
      if (!modal || !okBtn) return;
      try {{
        if (localStorage.getItem(KEY) !== '1') {{
          modal.classList.add('open');
        }}
      }} catch (e) {{
        modal.classList.add('open');
      }}
      okBtn.addEventListener('click', () => {{
        if (dontShow && dontShow.checked) {{
          try {{ localStorage.setItem(KEY, '1'); }} catch (e) {{}}
        }}
        modal.classList.remove('open');
      }});
    }})();

    const DATA = {payload};
    const TARGET_LOW = {TARGET_LOW_MMOL};
    const TARGET_HIGH = {TARGET_HIGH_MMOL};

    const targetBandPlugin = {{
      id: 'targetBand',
      beforeDatasetsDraw(chart) {{
        const {{ ctx, chartArea, scales }} = chart;
        if (!chartArea || !scales.y) return;
        const yTop = scales.y.getPixelForValue(TARGET_HIGH);
        const yBottom = scales.y.getPixelForValue(TARGET_LOW);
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

    function filterPoints(range) {{
      if (range === 'all' || DATA.points.length === 0) return DATA.points;
      const hours = range === 'custom' ? getCustomHours() : RANGE_HOURS[range];
      if (!hours) return DATA.points;
      const lastTs = new Date(DATA.points[DATA.points.length - 1].t).getTime();
      const cutoff = lastTs - hours * 3600 * 1000;
      return DATA.points.filter(p => new Date(p.t).getTime() >= cutoff);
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
        return h > 0 ? `${{h}}h ${{m}}m/day` : `${{m}}m/day`;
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
      barVLow.title = `Very Low (<3.0): ${{vlow.toFixed(1)}}% (${{fmtDayDur(vlow)}} · target <1%)`;
      barLow.title = `Low (3.0–3.8): ${{low.toFixed(1)}}% (${{fmtDayDur(low)}} · target <4% incl. Very Low)`;
      barIn.title = `In Range (3.9–10.0): ${{inRange.toFixed(1)}}% (${{fmtDayDur(inRange)}} · target >70%)`;
      barHigh.title = `High (10.1–13.9): ${{high.toFixed(1)}}% (${{fmtDayDur(high)}} · target <25% incl. Very High)`;
      barVHigh.title = `Very High (>13.9): ${{vhigh.toFixed(1)}}% (${{fmtDayDur(vhigh)}} · target <5%)`;
      document.getElementById('kpi-tir-sub').textContent = `VL ${{vlow.toFixed(1)}}% · L ${{low.toFixed(1)}}% · H ${{high.toFixed(1)}}% · VH ${{vhigh.toFixed(1)}}%`;

      // Latest Glucose trend arrow + rate of change
      if (DATA.points.length >= 2) {{
        const pLast = DATA.points[DATA.points.length - 1];
        const pPrev = DATA.points[DATA.points.length - 2];
        const dtMin = (new Date(pLast.t) - new Date(pPrev.t)) / 60000;
        if (dtMin > 0 && dtMin <= 30) {{
          const rate = (pLast.y - pPrev.y) / dtMin;
          const arrow = rate >= 0.11 ? '↑↑' : rate >= 0.06 ? '↑' : rate > 0.02 ? '↗' : rate >= -0.02 ? '→' : rate > -0.06 ? '↘' : rate > -0.11 ? '↓' : '↓↓';
          const latestEl = document.getElementById('kpi-latest');
          latestEl.textContent = `${{pLast.y.toFixed(1)}} mmol/L ${{arrow}}`;
          const sign = rate >= 0 ? '+' : '';
          const timeStr = new Date(pLast.t).toLocaleTimeString([], {{ hour: '2-digit', minute: '2-digit' }});
          document.getElementById('kpi-latest-time').textContent = `at ${{timeStr}} · ${{sign}}${{rate.toFixed(2)}} mmol/L/min`;
        }}
      }}
      const avgEl = document.getElementById('kpi-avg');
      avgEl.textContent = `${{avg.toFixed(2)}} mmol/L`;
      avgEl.style.color = avg < 3.9 ? 'var(--red)' : avg <= 8.6 ? 'var(--green)' : avg <= 10.2 ? '#eab308' : '#f97316';
      const expectedReadings = spanMs > 0 ? Math.max(1, Math.round(spanMs / (5 * 60000)) + 1) : n;
      const activePct = Math.min(100, Math.round((n / expectedReadings) * 100));
      const activeColor = activePct >= 70 ? 'var(--green)' : '#eab308';
      document.getElementById('kpi-count').innerHTML = `${{n}} readings · <span style="color:${{activeColor}}" title="Active Sensor Time (target ≥70%)">${{activePct}}% active</span>`;
      const gmiEl = document.getElementById('kpi-gmi');
      gmiEl.textContent = `${{gmi.toFixed(2)}}%`;
      gmiEl.style.color = gmi < 7.0 ? 'var(--green)' : gmi <= 8.0 ? '#eab308' : '#f97316';
      const cvEl = document.getElementById('kpi-cv');
      cvEl.textContent = `${{cv.toFixed(1)}}%`;
      cvEl.style.color = cv <= 36 ? 'var(--green)' : '#eab308';
      document.getElementById('kpi-minmax').textContent = `Min ${{Math.min(...vals).toFixed(2)}} · Max ${{Math.max(...vals).toFixed(2)}}`;

      // Day (06:00-22:00) vs Night (22:00-06:00) split
      const dayPts = pts.filter(p => {{ const h = new Date(p.t).getHours(); return h >= 6 && h < 22; }});
      const nightPts = pts.filter(p => {{ const h = new Date(p.t).getHours(); return h < 6 || h >= 22; }});
      const calcSplit = (arr) => {{
        if (!arr.length) return '--';
        const inR = arr.filter(p => p.y >= TARGET_LOW && p.y <= TARGET_HIGH).length / arr.length * 100;
        const m = arr.reduce((a, p) => a + p.y, 0) / arr.length;
        return `${{inR.toFixed(0)}}% (${{m.toFixed(1)}})`;
      }};
      document.getElementById('kpi-daynight').innerHTML = `Day: ${{calcSplit(dayPts)}}<br>Night: ${{calcSplit(nightPts)}}`;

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
      document.getElementById('kpi-episodes').innerHTML = `<span style="color:var(--red)">${{lowEps}} Low</span> · <span style="color:#eab308">${{highEps}} High</span>`;
    }}

    function renderCharts(range) {{
      const pts = filterPoints(range);
      updateKPIs(pts);

      const labels = pts.map(p => new Date(p.t).toLocaleString([], {{ month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' }}));
      const values = pts.map(p => p.y);

      const minTs = pts.length ? new Date(pts[0].t).getTime() : 0;
      const maxTs = pts.length ? new Date(pts[pts.length - 1].t).getTime() : 0;
      const mealPoints = new Array(pts.length).fill(null);
      const notePoints = new Array(pts.length).fill(null);
      const mealMeta = new Array(pts.length).fill(null);
      const noteMeta = new Array(pts.length).fill(null);

      function nearestIndex(tsMs) {{
        let bestIdx = 0;
        let bestDiff = Infinity;
        for (let i = 0; i < pts.length; i++) {{
          const diff = Math.abs(new Date(pts[i].t).getTime() - tsMs);
          if (diff < bestDiff) {{ bestDiff = diff; bestIdx = i; }}
        }}
        return bestIdx;
      }}

      const mealWindows = [];
      (DATA.events || []).forEach(ev => {{
        const evMs = new Date(ev.t).getTime();
        if (pts.length === 0 || evMs < minTs - 3600000 || evMs > maxTs + 3600000) return;
        const idx = nearestIndex(evMs);
        if (ev.type === 5) {{
          mealPoints[idx] = 2.3;
          mealMeta[idx] = ev;
          const endIdx = nearestIndex(Math.min(maxTs, evMs + 2 * 3600000));
          mealWindows.push({{ startIdx: idx, endIdx: Math.max(idx, endIdx) }});
        }} else if (ev.type === 6) {{
          notePoints[idx] = 1.9;
          noteMeta[idx] = ev;
        }}
      }});

      const postMealHighlightPlugin = {{
        id: 'postMealHighlight',
        beforeDatasetsDraw(chart) {{
          if (!mealWindows.length) return;
          const {{ ctx, chartArea, scales: {{ x }} }} = chart;
          if (!chartArea || !x) return;
          const mealMetaDs = chart.getDatasetMeta(1);
          ctx.save();
          mealWindows.forEach(w => {{
            const pt1 = mealMetaDs && mealMetaDs.data && mealMetaDs.data[w.startIdx];
            const pt2 = mealMetaDs && mealMetaDs.data && mealMetaDs.data[w.endIdx];
            const x1 = (pt1 && Number.isFinite(pt1.x)) ? pt1.x : x.getPixelForValue(w.startIdx);
            const x2 = (pt2 && Number.isFinite(pt2.x)) ? pt2.x : x.getPixelForValue(w.endIdx);
            if (!Number.isFinite(x1) || !Number.isFinite(x2)) return;
            const width = Math.max(8, x2 - x1);
            ctx.fillStyle = 'rgba(245, 158, 11, 0.22)';
            ctx.fillRect(x1, chartArea.top, width, chartArea.bottom - chartArea.top);
            ctx.strokeStyle = 'rgba(245, 158, 11, 0.85)';
            ctx.lineWidth = 2;
            ctx.setLineDash([]);
            ctx.beginPath();
            ctx.moveTo(x1, chartArea.top);
            ctx.lineTo(x1, chartArea.bottom);
            ctx.stroke();
            ctx.strokeStyle = 'rgba(245, 158, 11, 0.55)';
            ctx.lineWidth = 1;
            ctx.setLineDash([4, 4]);
            ctx.beginPath();
            ctx.moveTo(x1 + width, chartArea.top);
            ctx.lineTo(x1 + width, chartArea.bottom);
            ctx.stroke();
          }});
          ctx.restore();
        }}
      }};

      if (glucoseChart) glucoseChart.destroy();
      glucoseChart = new Chart(document.getElementById('glucoseChart'), {{
        type: 'line',
        data: {{
          labels,
          datasets: [
            {{
              label: 'Glucose (mmol/L)',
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
              label: 'Meal',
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
              label: 'Note',
              data: notePoints,
              showLine: false,
              pointStyle: 'circle',
              pointRadius: 4,
              pointHoverRadius: 6,
              backgroundColor: '#a78bfa',
              borderColor: '#ede9fe',
              borderWidth: 1,
            }}
          ]
        }},
        options: {{
          responsive: true,
          plugins: {{
            legend: {{ labels: {{ color: '#94a3b8' }} }},
            tooltip: {{
              callbacks: {{
                afterLabel: (ctx) => {{
                  if (ctx.datasetIndex === 1 && mealMeta[ctx.dataIndex]) {{
                    const m = mealMeta[ctx.dataIndex];
                    const carbs = m.carbs_grams != null ? `${{m.carbs_grams}}g carbs` : (m.non_numeric_food ? 'non-numeric food' : '');
                    return [carbs, m.notes].filter(Boolean).join(' — ');
                  }}
                  if (ctx.datasetIndex === 2 && noteMeta[ctx.dataIndex]) {{
                    return noteMeta[ctx.dataIndex].notes;
                  }}
                  return '';
                }}
              }}
            }}
          }},
          scales: {{
            x: {{ ticks: {{ color: '#94a3b8', maxTicksLimit: 10 }}, grid: {{ color: '#1e293b' }} }},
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
          {{ label: '75th Percentile', data: p75, borderColor: 'transparent', pointRadius: 0, tension: 0.3, fill: false }},
          {{ label: 'IQR (25th–75th)', data: p25, borderColor: 'transparent', backgroundColor: 'rgba(56, 189, 248, 0.2)', pointRadius: 0, tension: 0.3, fill: '-1' }},
          {{ label: 'Median (50th)', data: p50, borderColor: '#38bdf8', borderWidth: 2.5, pointRadius: 0, tension: 0.3, fill: false }}
        );
      }}
      overlayDatasets.push(...dayDatasets);

      if (overlayChart) overlayChart.destroy();
      overlayChart = new Chart(document.getElementById('overlayChart'), {{
        type: 'line',
        data: {{ datasets: overlayDatasets }},
        options: {{
          responsive: true,
          plugins: {{ legend: {{ labels: {{ color: '#94a3b8' }} }} }},
          scales: {{
            x: {{ type: 'linear', min: 0, max: 24, title: {{ display: true, text: 'Hour of Day', color: '#94a3b8' }}, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }},
            y: {{ min: 2, suggestedMax: 14, ticks: {{ color: '#94a3b8' }}, grid: {{ color: '#334155' }} }}
          }}
        }},
        plugins: [targetBandPlugin, postMealHighlightPlugin]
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
            label: 'Avg Glucose (mmol/L)',
            data: hourAvgs,
            backgroundColor: hourColors,
            borderRadius: 4,
          }}]
        }},
        options: {{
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
            if (!hours.length) return 'None';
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
            `<span><strong style="color:var(--green)">Always in Target (3.9–10.0):</strong> ${{formatHourSpans(alwaysInTarget)}}</span>` +
            `<span><strong style="color:#eab308">Always Above Target (&gt;10.0):</strong> ${{formatHourSpans(alwaysAboveTarget)}}</span>`;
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

    document.querySelectorAll('.controls button').forEach(btn => {{
      btn.addEventListener('click', () => {{
        if (btn.dataset.range === 'custom' && !getCustomHours()) {{
          document.getElementById('custom-range-val')?.focus();
          return;
        }}
        applyRange(btn.dataset.range);
      }});
    }});

    document.getElementById('custom-range-val')?.addEventListener('keydown', (e) => {{
      if (e.key === 'Enter' && getCustomHours()) {{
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
        if (futureSec < 60) return 'in ' + futureSec + 's';
        const futureMins = Math.floor(futureSec / 60);
        return 'in ' + futureMins + 'm';
      }}
      const totalSec = Math.floor(ms / 1000);
      if (totalSec < 60) return totalSec + 's ago';
      const mins = Math.floor(totalSec / 60);
      if (mins < 60) return mins + 'm ago';
      const hrs = Math.floor(mins / 60);
      const remMins = mins % 60;
      return hrs + 'h ' + remMins + 'm ago';
    }}

    function updateStatusBar() {{
      const now = new Date();
      document.getElementById('status-now').textContent = now.toLocaleTimeString([], timeFmt);
      document.getElementById('status-refresh').textContent = pageLoadedAt.toLocaleTimeString([], timeFmt);
      const elapsedSec = Math.floor((now - pageLoadedAt) / 1000);
      const remainingSec = Math.max(0, REFRESH_INTERVAL_SEC - elapsedSec);
      document.getElementById('status-countdown').textContent = remainingSec;
      const latestEl = document.getElementById('status-latest');
      if (latestDataAt && !isNaN(latestDataAt)) {{
        latestEl.textContent = latestDataAt.toLocaleTimeString([], timeFmt) + ' (' + formatAge(now - latestDataAt) + ')';
      }} else {{
        latestEl.textContent = 'No data';
      }}
    }}

    updateStatusBar();
    setInterval(updateStatusBar, 1000);

    const initialRange = loadRangeState();
    applyRange(initialRange);
    document.getElementById('agp-toggle')?.addEventListener('change', () => {{
      const activeRange = document.querySelector('.controls button.active')?.dataset.range || '24h';
      renderCharts(activeRange);
    }});
  </script>
</body>
</html>
"""


def generate_dashboard(
    input_path: Path | None,
    output_path: Path,
    demo: bool = False,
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

    stats = compute_stats(readings)
    html = render_dashboard_html(readings, stats, source_label, events=events)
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
    handler = functools.partial(
        http.server.SimpleHTTPRequestHandler,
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

    result = generate_dashboard(args.input, args.output, demo=args.demo)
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
