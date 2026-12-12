import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dashboard import parse_custom_meals_jsonl
from meals import add_custom_meal, load_custom_meals, parse_meal_time


class TestCustomMeals(unittest.TestCase):
    def test_parse_meal_time_now_and_past(self) -> None:
        now_dt = parse_meal_time("right now")
        self.assertIsNotNone(now_dt.tzinfo)

        past_dt = parse_meal_time("2026-12-10 14:30")
        self.assertEqual(past_dt.year, 2026)
        self.assertEqual(past_dt.month, 12)
        self.assertEqual(past_dt.day, 10)
        self.assertEqual(past_dt.hour, 14)
        self.assertEqual(past_dt.minute, 30)
        self.assertIsNotNone(past_dt.tzinfo)

    def test_add_custom_meal_finds_closest_glucose_and_dashboard_loads_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            glucose_path = tmp_dir / "glucose.jsonl"
            meals_path = tmp_dir / "meals.jsonl"

            tz = timezone(timedelta(hours=1))
            glucose_records = [
                {"timestamp": "2026-12-12T12:00:00+01:00", "type": 0, "value": 5.8},
                {"timestamp": "2026-12-12T12:14:00+01:00", "type": 0, "value": 6.4},
                {"timestamp": "2026-12-12T12:30:00+01:00", "type": 0, "value": 7.9},
            ]
            glucose_path.write_text(
                "\n".join(json.dumps(r) for r in glucose_records) + "\n",
                encoding="utf-8",
            )

            meal_time = datetime(2026, 12, 12, 12, 15, tzinfo=tz)
            meal = add_custom_meal(
                food="Oatmeal with banana",
                carbs_grams=45,
                meal_time=meal_time,
                meals_path=meals_path,
                glucose_path=glucose_path,
            )

            self.assertEqual(meal.food, "Oatmeal with banana")
            self.assertEqual(meal.carbs_grams, 45.0)
            self.assertEqual(meal.closest_glucose_mmol, 6.4)
            self.assertEqual(meal.closest_glucose_delta_minutes, 1.0)

            loaded = load_custom_meals(meals_path)
            self.assertEqual(len(loaded), 1)
            self.assertEqual(loaded[0]["food"], "Oatmeal with banana")

            events = parse_custom_meals_jsonl(meals_path)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0].record_type, 5)
            self.assertEqual(events[0].notes, "Oatmeal with banana")
            self.assertEqual(events[0].carbs_grams, 45.0)


if __name__ == "__main__":
    unittest.main()
