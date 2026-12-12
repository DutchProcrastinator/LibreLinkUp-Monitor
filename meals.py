#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""CLI and storage helpers for logging custom meals to meals.jsonl."""

from __future__ import annotations

import argparse
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from dashboard import GlucoseReading, parse_glucose_jsonl, resolve_glucose_file

DEFAULT_MEALS_PATH = Path.home() / "Documents" / ".librelink" / "meals.jsonl"


@dataclass(frozen=True)
class CustomMeal:
    """A user-logged custom meal with closest glucose context."""

    timestamp: datetime
    food: str
    carbs_grams: float
    closest_glucose_mmol: float | None = None
    closest_glucose_timestamp: datetime | None = None
    closest_glucose_delta_minutes: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialize to a JSON-compatible dictionary."""
        return {
            "timestamp": self.timestamp.isoformat(),
            "food": self.food,
            "carbs_grams": self.carbs_grams,
            "closest_glucose_mmol": self.closest_glucose_mmol,
            "closest_glucose_timestamp": (
                self.closest_glucose_timestamp.isoformat()
                if self.closest_glucose_timestamp is not None
                else None
            ),
            "closest_glucose_delta_minutes": self.closest_glucose_delta_minutes,
        }


def parse_meal_time(raw: str | None) -> datetime:
    """Parse a meal timestamp string or 'now'/'right now' into a timezone-aware datetime."""
    if raw is None or raw.strip().lower() in ("", "now", "right now"):
        return datetime.now().astimezone()

    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"

    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        dt = None
        for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M", "%Y/%m/%d %H:%M"):
            try:
                dt = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        if dt is None:
            raise ValueError(
                f"Unrecognized date/time format: {raw!r}. "
                "Use ISO format, 'YYYY-MM-DD HH:MM', or 'now'."
            )

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
    return dt


def find_closest_glucose(
    target_ts: datetime,
    readings: list[GlucoseReading],
) -> tuple[GlucoseReading | None, float | None]:
    """Return the GlucoseReading closest to target_ts and the absolute delta in minutes."""
    if not readings:
        return None, None

    closest = min(readings, key=lambda r: abs((r.timestamp - target_ts).total_seconds()))
    delta_min = round(abs((closest.timestamp - target_ts).total_seconds()) / 60.0, 1)
    return closest, delta_min


def add_custom_meal(
    food: str,
    carbs_grams: float,
    meal_time: datetime,
    meals_path: Path = DEFAULT_MEALS_PATH,
    glucose_path: Path | None = None,
) -> CustomMeal:
    """Find closest glucose reading, append meal to meals_path, and return the CustomMeal."""
    food_clean = food.strip()
    if not food_clean:
        raise ValueError("Food description cannot be empty.")
    if carbs_grams < 0:
        raise ValueError("Carbs in grams cannot be negative.")

    readings: list[GlucoseReading] = []
    resolved_glucose, _ = resolve_glucose_file(glucose_path)
    if resolved_glucose is not None:
        readings, _ = parse_glucose_jsonl(resolved_glucose)

    closest, delta_min = find_closest_glucose(meal_time, readings)
    meal = CustomMeal(
        timestamp=meal_time,
        food=food_clean,
        carbs_grams=round(float(carbs_grams), 1),
        closest_glucose_mmol=closest.mmol if closest is not None else None,
        closest_glucose_timestamp=closest.timestamp if closest is not None else None,
        closest_glucose_delta_minutes=delta_min,
    )

    meals_path.parent.mkdir(parents=True, exist_ok=True)
    with meals_path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(meal.to_dict(), ensure_ascii=False) + "\n")

    return meal


def load_custom_meals(meals_path: Path = DEFAULT_MEALS_PATH) -> list[dict[str, Any]]:
    """Load raw custom meal records from meals.jsonl."""
    if not meals_path.exists():
        return []
    records: list[dict[str, Any]] = []
    with meals_path.open("r", encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            try:
                rec = json.loads(text)
            except json.JSONDecodeError:
                continue
            if isinstance(rec, dict):
                records.append(rec)
    return records


def _prompt_if_missing(value: str | None, prompt_text: str) -> str:
    if value is not None and value.strip():
        return value.strip()
    return input(prompt_text).strip()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Log and inspect custom meals in meals.jsonl")
    parser.add_argument(
        "--meals-file",
        type=Path,
        default=DEFAULT_MEALS_PATH,
        help=f"Path to meals JSONL file (default: {DEFAULT_MEALS_PATH.name})",
    )
    parser.add_argument(
        "--glucose-file",
        type=Path,
        default=None,
        help="Optional path to glucose.jsonl (defaults to auto-discovery)",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    add_parser = subparsers.add_parser("add", help="Add a custom meal")
    add_parser.add_argument("--food", type=str, default=None, help="Food description")
    add_parser.add_argument("--carbs", type=float, default=None, help="Carbs in grams")
    add_parser.add_argument(
        "--time",
        type=str,
        default=None,
        help="Meal date/time (e.g. '2026-12-12 12:15', ISO-8601, or 'now')",
    )

    list_parser = subparsers.add_parser("list", help="List recent custom meals")
    list_parser.add_argument("--limit", type=int, default=20, help="Max meals to show")

    args = parser.parse_args(argv)

    if args.command == "add":
        food = _prompt_if_missing(args.food, "Food: ")
        if args.carbs is not None:
            carbs = args.carbs
        else:
            carbs = float(input("Carbs (g): ").strip())
        time_raw = args.time
        if time_raw is None and args.food is None:
            time_raw = input("Time (YYYY-MM-DD HH:MM or 'now' [now]): ").strip() or "now"
        meal_time = parse_meal_time(time_raw)

        meal = add_custom_meal(
            food=food,
            carbs_grams=carbs,
            meal_time=meal_time,
            meals_path=args.meals_file,
            glucose_path=args.glucose_file,
        )
        glucose_info = (
            f"{meal.closest_glucose_mmol} mmol/L (Δ {meal.closest_glucose_delta_minutes} min)"
            if meal.closest_glucose_mmol is not None
            else "no glucose reading found"
        )
        print(
            f"Saved meal: {meal.food} ({meal.carbs_grams}g carbs) at {meal.timestamp.isoformat()} "
            f"| Closest glucose: {glucose_info}"
        )
        return 0

    if args.command == "list":
        records = load_custom_meals(args.meals_file)
        if not records:
            print("No custom meals recorded yet.")
            return 0
        for rec in records[-args.limit :]:
            ts = rec.get("timestamp", "?")
            food = rec.get("food", "?")
            carbs = rec.get("carbs_grams", "?")
            gluc = rec.get("closest_glucose_mmol")
            delta = rec.get("closest_glucose_delta_minutes")
            gluc_str = f"{gluc} mmol/L (Δ {delta}m)" if gluc is not None else "n/a"
            print(f"{ts} | {food} | {carbs}g carbs | glucose: {gluc_str}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
