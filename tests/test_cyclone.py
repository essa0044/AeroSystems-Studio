"""Compare measured ESC power on TU Delft's separate tunnel and flight runs."""

import csv
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from dataclasses import replace
from math import nan

from aerostudio import cyclone as c


class CycloneTests(unittest.TestCase):
    def setUp(self):
        # The rpm grids intentionally differ. At 7500 rpm the predicted power
        # is 40 W at 10 m/s and 25 W at 15 m/s.
        self.grid = (
            c.Sample(10, 10, 6000, 10),
            c.Sample(20, 10, 8000, 50),
            c.Sample(30, 15, 7000, 20),
            c.Sample(40, 15, 9000, 40),
        )

    def test_interpolate_in_rpm_then_speed(self):
        flight = (c.Sample(0, 12.5, 7500, 29.5), c.Sample(1, 15, 9000, 44))
        report = c.compare(self.grid, flight)
        self.assertEqual([r.predicted_w for r in report.rows], [32.5, 40])
        self.assertEqual(report.bias_w, -0.5)
        self.assertAlmostEqual(report.rmse_w, (25 / 2) ** 0.5)

    def test_exact_strip_only_needs_its_own_rpm_range(self):
        flight = (c.Sample(0, 10, 6000, 10), c.Sample(1, 15, 8500, 35))
        self.assertEqual(c.compare(self.grid, flight).rmse_w, 0)

    def test_no_extrapolation_or_refused_rows_counted_as_zero(self):
        flight = (
            c.Sample(0, 10, 6000, 12),
            c.Sample(1, 12, 6900, 999),
            c.Sample(2, 15.01, 8000, 500),
            c.Sample(3, -1.2, 7800, 450),
        )
        report = c.compare(self.grid, flight)
        self.assertEqual(report.count, 1)
        self.assertEqual(report.rmse_w, 2)
        self.assertEqual([r.exclusion for r in report.rows], ["", "rpm", "airspeed", "airspeed"])
        records = list(csv.DictReader(io.StringIO(c.to_csv(report))))
        self.assertEqual(records[0]["error_w"], "-2.000000")
        self.assertEqual(records[1]["predicted_esc_input_w"], "")
        self.assertEqual(records[2]["error_w"], "")
        self.assertEqual(records[3]["exclusion"], "airspeed")

    def test_power_never_used_as_a_predictor(self):
        sample = c.Sample(0, 12.5, 7500, 29.5)
        left = c.compare(self.grid, [sample])
        right = c.compare(self.grid, [replace(sample, esc_input_w=200)])
        self.assertEqual(left.rows[0].predicted_w, right.rows[0].predicted_w)
        self.assertNotEqual(left.rmse_w, right.rmse_w)

    def test_bad_map_or_missing_coverage_has_no_score(self):
        for grid in (self.grid[:2], self.grid[:3], self.grid + (self.grid[0],)):
            with self.assertRaises(ValueError):
                c.compare(grid, self.grid)
        for flight in ((), [c.Sample(0, 5, 7000, 10)], [c.Sample(0, 10, 7000, nan)]):
            with self.assertRaises(ValueError):
                c.compare(self.grid, flight)

    def test_command_exports_attributed_rows_and_summary(self):
        target = io.StringIO()
        with tempfile.TemporaryDirectory() as folder, redirect_stdout(target):
            path = Path(folder) / "comparison.csv"
            c.main(["--csv", str(path)])
            with path.open(encoding="utf-8") as file:
                rows = list(csv.DictReader(file))
        self.assertIn("70/87", target.getvalue())
        self.assertEqual(len(rows), 87)
        for row in rows:
            self.assertEqual(row["licence"], c.LICENCE)
            self.assertEqual(row["source_terms"], c.TERMS)
            self.assertIn("Ntouros", row["source"])

    def test_separate_recording_recomputed_at_eight_rounded_speeds(self):
        report = c.check()
        self.assertEqual(len(report.rows), 87)
        self.assertEqual(report.count, 70)
        scored = [row for row in report.rows if not row.exclusion]
        self.assertEqual({round(row.sample.airspeed_m_s) for row in scored}, set(range(11, 19)))
        self.assertAlmostEqual(report.rmse_w, 1.84598809)
        self.assertAlmostEqual(report.bias_w, -0.18544658)
        self.assertEqual(sum(r.exclusion == "airspeed" for r in report.rows), 17)
        self.assertEqual([row.sample.start_s for row in report.rows], list(range(87)))
