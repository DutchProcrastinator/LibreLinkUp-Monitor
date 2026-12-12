#!/usr/bin/env python3
"""Labworks (glucose & HbA1c) parsing, unit normalization, and eAG calculations."""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

EAG_MG_DL_PER_MMOL = 18.018

LABWORKS_CACHE_PATH = Path(".cache") / "labworks_last.json"
HBA1C_CACHE_PATH = Path(".cache") / "hba1c_last.json"

LABWORKS_CANDIDATES = ("labworks_glucose.json", "labworks.json", "labworks.jsonl")
HBA1C_CANDIDATES = ("labworks_hba1c.json", "hba1c.json", "lab_hba1c.json")


@dataclass(frozen=True)
class LabGlucoseEntry:
    """Single lab glucose draw."""

    timestamp: datetime
    mmol: float
    mg_dl: float


@dataclass(frozen=True)
class LabHbA1cEntry:
    """Single lab HbA1c draw."""

    datum: date
    mmol_mol: float
    a1c_pct: float
    eag_mmol: float
    eag_mg_dl: float


def a1c_pct_from_mmol_mol(mmol_mol: float) -> float:
    """Convert IFCC HbA1c (mmol/mol) to NGSP (%): A1C(%) = (0.0915 * mmol_mol) + 2.15."""
    return (0.0915 * mmol_mol) + 2.15


def eag_mg_dl_from_a1c(a1c_pct: float) -> float:
    """Calculate Estimated Average Glucose (mg/dL) from HbA1c (%)."""
    return 28.7 * a1c_pct - 46.7


def eag_mmol_from_a1c(a1c_pct: float) -> float:
    """Calculate Estimated Average Glucose (mmol/L) from HbA1c (%)."""
    return eag_mg_dl_from_a1c(a1c_pct) / EAG_MG_DL_PER_MMOL


def hba1c_color_tier(a1c_pct: float) -> str:
    """Return color tier ('green', 'yellow', 'orange') for HbA1c (%)."""
    if a1c_pct < 7.0:
        return "green"
    if a1c_pct <= 8.0:
        return "yellow"
    return "orange"


def lab_glucose_color_tier(mmol: float) -> str:
    """Return color tier ('red', 'green', 'yellow', 'orange') for lab glucose / eAG (mmol/L)."""
    if mmol < 3.9:
        return "red"
    if mmol <= 8.6:
        return "green"
    if mmol <= 10.2:
        return "yellow"
    return "orange"


def resolve_data_file(
    explicit_path: Path | None,
    candidates: tuple[str, ...],
    cache_path: Path,
) -> Path | None:
    """Locate a labworks/HbA1c file in explicit path, ~/Documents/.librelink, local dir, or .cache."""
    if explicit_path is not None:
        if not explicit_path.exists():
            raise FileNotFoundError(f"Input file not found: {explicit_path}")
        return explicit_path

    docs_dir = Path.home() / "Documents" / ".librelink"
    for name in candidates:
        candidate = docs_dir / name
        if candidate.is_file():
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidate, cache_path)
            return candidate

    for name in candidates:
        local = Path(name)
        if local.is_file():
            return local

    if cache_path.is_file():
        return cache_path

    return None


def _load_json_records(path: Path) -> list[dict[str, Any]]:
    """Load JSON array or JSONL records from a file."""
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        data = json.loads(text)
        return [r for r in data if isinstance(r, dict)]
    records: list[dict[str, Any]] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        obj = json.loads(line)
        if isinstance(obj, dict):
            records.append(obj)
    return records


def _parse_iso_datetime(raw: str) -> datetime | None:
    raw = raw.strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def parse_lab_glucose(path: Path) -> list[LabGlucoseEntry]:
    """Parse labworks glucose JSON/JSONL into sorted LabGlucoseEntry list."""
    records = _load_json_records(path)
    entries: list[LabGlucoseEntry] = []
    for rec in records:
        ts_raw = rec.get("timestamp")
        if not isinstance(ts_raw, str):
            continue
        dt = _parse_iso_datetime(ts_raw)
        if dt is None:
            continue
        val_mmol = rec.get("value")
        val_mg = rec.get("value_in_mg_per_dl")
        if val_mmol is None and val_mg is None:
            continue
        mmol = float(val_mmol) if val_mmol is not None else float(val_mg) / EAG_MG_DL_PER_MMOL
        mg_dl = float(val_mg) if val_mg is not None else mmol * EAG_MG_DL_PER_MMOL
        entries.append(
            LabGlucoseEntry(
                timestamp=dt,
                mmol=round(mmol, 2),
                mg_dl=round(mg_dl, 1),
            )
        )
    entries.sort(key=lambda e: e.timestamp)
    return entries


def parse_lab_hba1c(path: Path) -> list[LabHbA1cEntry]:
    """Parse Lab HbA1c JSON/JSONL (datum, waarde) into sorted LabHbA1cEntry list."""
    records = _load_json_records(path)
    entries: list[LabHbA1cEntry] = []
    for rec in records:
        datum_raw = rec.get("datum")
        waarde_raw = rec.get("waarde")
        if not isinstance(datum_raw, str) or waarde_raw is None:
            continue
        try:
            d = date.fromisoformat(datum_raw.strip())
            mmol_mol = float(waarde_raw)
        except ValueError:
            continue
        a1c_pct = a1c_pct_from_mmol_mol(mmol_mol)
        eag_mg = eag_mg_dl_from_a1c(a1c_pct)
        eag_mmol = eag_mg / EAG_MG_DL_PER_MMOL
        entries.append(
            LabHbA1cEntry(
                datum=d,
                mmol_mol=round(mmol_mol, 1),
                a1c_pct=round(a1c_pct, 2),
                eag_mmol=round(eag_mmol, 2),
                eag_mg_dl=round(eag_mg, 1),
            )
        )
    entries.sort(key=lambda e: e.datum)
    return entries


def compute_prior_14d_gmi(
    readings: list[Any],
    target_date: date,
) -> tuple[float | None, float]:
    """Compute prior 14-day CGM GMI (%) and active sensor % for a given lab date.

    Returns (gmi_pct_or_None_if_under_70pct, active_pct).
    """
    end_dt = datetime(target_date.year, target_date.month, target_date.day, tzinfo=timezone.utc)
    start_dt = end_dt - timedelta(days=14)
    window = [r for r in readings if start_dt <= r.timestamp < end_dt]
    if not window:
        return None, 0.0

    # Active sensor time based on distinct 15-minute buckets over 14 days (14 * 96 = 1344 buckets)
    buckets = {int(r.timestamp.timestamp() // 900) for r in window}
    active_pct = min(100.0, (len(buckets) / (14 * 96)) * 100.0)
    if active_pct < 70.0:
        return None, round(active_pct, 1)

    avg_mmol = sum(r.mmol for r in window) / len(window)
    avg_mg_dl = avg_mmol * 18.0182
    gmi_pct = 3.31 + 0.02392 * avg_mg_dl
    return round(gmi_pct, 2), round(active_pct, 1)
