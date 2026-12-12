#!/usr/bin/env python3
"""Unit tests for labworks.py and labworks integration in dashboard.py."""

import json
import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from dashboard import GlucoseReading, compute_stats, render_dashboard_html
from labworks import (
    a1c_pct_from_mmol_mol,
    compute_prior_14d_gmi,
    eag_mg_dl_from_a1c,
    eag_mmol_from_a1c,
    hba1c_color_tier,
    lab_glucose_color_tier,
    parse_lab_glucose,
    parse_lab_hba1c,
)


class TestLabworks(unittest.TestCase):
    def test_a1c_and_eag_conversions(self) -> None:
        # 53 mmol/mol -> ~7.0% -> ~8.6 mmol/L (154 mg/dL)
        a1c_53 = a1c_pct_from_mmol_mol(53)
        self.assertAlmostEqual(a1c_53, 7.0, delta=0.05)
        self.assertAlmostEqual(eag_mg_dl_from_a1c(7.0), 154.2, delta=0.5)
        self.assertAlmostEqual(eag_mmol_from_a1c(7.0), 8.56, delta=0.1)

        # 76 mmol/mol -> ~9.1%
        self.assertAlmostEqual(a1c_pct_from_mmol_mol(76), 9.104, delta=0.02)

    def test_color_tiers(self) -> None:
        self.assertEqual(hba1c_color_tier(6.5), "green")
        self.assertEqual(hba1c_color_tier(7.0), "yellow")
        self.assertEqual(hba1c_color_tier(8.0), "yellow")
        self.assertEqual(hba1c_color_tier(8.1), "orange")

        self.assertEqual(lab_glucose_color_tier(3.5), "red")
        self.assertEqual(lab_glucose_color_tier(3.9), "green")
        self.assertEqual(lab_glucose_color_tier(8.6), "green")
        self.assertEqual(lab_glucose_color_tier(8.7), "yellow")
        self.assertEqual(lab_glucose_color_tier(10.2), "yellow")
        self.assertEqual(lab_glucose_color_tier(10.3), "orange")

    def test_parse_lab_glucose_and_hba1c(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            lw_path = Path(tmp) / "labworks.json"
            lw_path.write_text(
                json.dumps([
                    {"timestamp": "2026-11-30T08:30:00Z", "value": 7.8, "value_in_mg_per_dl": 140.5},
                    {"timestamp": "2026-10-01T09:00:00Z", "value_in_mg_per_dl": 180.18},
                ]),
                encoding="utf-8",
            )
            gluc = parse_lab_glucose(lw_path)
            self.assertEqual(len(gluc), 2)
            self.assertEqual(gluc[0].mmol, 10.0)
            self.assertEqual(gluc[1].mmol, 7.8)

            hba1c_path = Path(tmp) / "hba1c.json"
            hba1c_path.write_text(
                json.dumps([
                    {"datum": "2026-11-30", "waarde": 76},
                    {"datum": "2026-08-30", "waarde": 53},
                ]),
                encoding="utf-8",
            )
            hba1c = parse_lab_hba1c(hba1c_path)
            self.assertEqual(len(hba1c), 2)
            self.assertEqual(hba1c[0].datum, date(2026, 8, 30))
            self.assertEqual(hba1c[1].mmol_mol, 76.0)
            self.assertAlmostEqual(hba1c[1].a1c_pct, 9.1, delta=0.05)

    def test_prior_14d_gmi_requires_70_pct_active(self) -> None:
        target = date(2026, 11, 30)
        start = datetime(2026, 11, 16, 0, 0, tzinfo=timezone.utc)
        # 14 days * 96 15-min slots = 1344 slots; 1000 slots > 70%
        readings = [
            GlucoseReading(timestamp=start + timedelta(minutes=15 * i), mmol=8.0)
            for i in range(1000)
        ]
        gmi, active = compute_prior_14d_gmi(readings, target)
        self.assertIsNotNone(gmi)
        self.assertGreaterEqual(active, 70.0)

        # Sparse readings (< 70%)
        sparse = readings[:100]
        gmi_sparse, active_sparse = compute_prior_14d_gmi(sparse, target)
        self.assertIsNone(gmi_sparse)
        self.assertLess(active_sparse, 70.0)

    def test_render_dashboard_with_labs(self) -> None:
        readings = [
            GlucoseReading(timestamp=datetime(2026, 11, 30, 8, 0, tzinfo=timezone.utc), mmol=7.5)
        ]
        stats = compute_stats(readings)
        html = render_dashboard_html(readings, stats, "test")
        self.assertIn("view-labs", html)
        self.assertIn("hba1cChart", html)
        self.assertIn("kpi-gmi-lab-delta", html)


if __name__ == "__main__":
    unittest.main()
