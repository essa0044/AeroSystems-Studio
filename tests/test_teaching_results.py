"""Replay the numerical answers in the five university labs using only bundled data."""

import csv
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from aerostudio import aero_lab, design_sweep, flight_validation, measured_battery, measured_flights
from aerostudio.drive_limits import DriveLimits
from aerostudio.endurance import EnduranceCase


def sheet(name):
    text = (Path(__file__).resolve().parents[1] / "docs" / name).read_text(encoding="utf-8")
    return " ".join(text.replace("−", "-").split())


def measured_pairs(name):
    # Read the spreadsheet inputs independently of Studio's flight importer.
    with (measured_flights.DATA / name).open(encoding="utf-8", newline="") as source:
        return [
            (float(row["True airspeed (m/s)"]), float(row["Battery power (W)"]))
            for row in csv.DictReader(source)
        ]


class TeachingResults(unittest.TestCase):
    def test_battery_cutoff_and_voltage_residuals(self):
        key = sheet("teaching-01-battery.md")
        traces = measured_battery.reference_traces()
        for run, label in (("5", "RW3 step 5"), ("945", "RW3 step 945"), ("RW4-3", "RW4 step 3")):
            result = measured_battery.compare(traces["3"], traces[run])
            observed = result.measured.cutoff_s
            error = result.cutoff_error_s
            self.assertIn(
                f"| {label} | {observed / 60:.2f} | {error:+.1f} | {100 * error / observed:+.2f} | "
                f"{1000 * result.rmse_v:.1f} | {1000 * result.bias_v:+.1f} | "
                f"{1000 * result.max_error_v:.1f} |",
                key,
            )

    def test_wing_withheld_tunnel_run(self):
        key = sheet("teaching-02-wing.md")
        runs = aero_lab.tunnel_runs()
        withheld = next(run for run in runs if run.reynolds == 199604)
        others = tuple(run for run in runs if run != withheld)
        curve, _ = aero_lab.polar_curve(withheld.reynolds, others)
        actual = aero_lab.section_point(withheld.points, 4.15)
        prediction = aero_lab.section_point(curve, 4.15)
        for measured, predicted, digits in (
            (actual.cl, prediction.cl, 2),
            (actual.cd, prediction.cd, 1),
        ):
            error = 100 * (predicted / measured - 1)
            self.assertIn(f"| {measured} | {predicted:.5f} | {error:+.{digits}f} |", key)

        for balanced in (False, True):
            wing = aero_lab.solve(aero_lab.WingCase(balance_lift=balanced))
            drag = wing.profile_drag_n + wing.induced_drag_n
            self.assertIn(
                f"| {wing.operating_point.alpha_deg:.2f} | {wing.lift_n:.2f} | "
                f"{wing.profile_drag_n:.2f} | {wing.induced_drag_n:.2f} | {drag:.2f} |",
                key,
            )

    def test_design_winners_before_and_after_limits(self):
        key = sheet("teaching-03-design.md")
        grid = EnduranceCase(), "area_m2", (0.4, 0.6, 0.8, 1.2), "parallel_cells", (3, 6, 12)
        limits = design_sweep.Limits(max_mass_kg=5, min_range_km=100, max_bay_c=50, max_pack_a=6)
        for motor_c in (None, 40, 32):
            if motor_c is None:
                label = "Off"
                result = design_sweep.sweep(*grid)
            else:
                label = f"{motor_c} °C"
                drive = DriveLimits(
                    max_motor_c=motor_c, max_motor_a=8, max_controller_c=42, max_controller_a=6
                )
                result = design_sweep.sweep(*grid, limits=limits, drive=drive)
            counts = Counter(design.status for design in result.designs)
            self.assertIn(
                f"| {label} | {counts['evaluated']} | {counts['infeasible']} | "
                f"{counts['refused']} |",
                key,
            )
            best = result.best
            area, cells = best.values
            self.assertIn(
                f"| {label} | {area:.1f} | {cells:.0f} | {best.mass_kg:.2f} | "
                f"{best.airspeed_m_s:.1f} | {best.chain.endurance_min:.1f} | "
                f"{best.chain.range_km:.1f} |",
                key,
            )


class FlightTeachingResults(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        curve = measured_flights.flight("atlantiksolar-curve")
        dawn = measured_flights.flight("atlantiksolar-dawn")
        frozen = flight_validation.freeze(curve.case, curve.settings, curve.key)
        fitted = flight_validation.calibrate(frozen, curve.log, curve.key)
        cls.result = flight_validation.test_flight(fitted, dawn.log, dawn.key)

    def test_flight_curve_fit_and_dawn_scores(self):
        key = sheet("teaching-04-flight.md")
        first = self.result.first
        self.assertIn(f"{first.fitted_drag_area_m2:.5f} m²", key)
        self.assertIn(f"{first.fitted_rmse_w:.2f} W", key)
        self.assertIn(f"{first.withheld_rmse_w:.2f} W", key)
        for check in (first, self.result.baseline, self.result.predicted):
            self.assertIn(
                f"| {check.count} of {len(check.points)} | "
                f"{check.case.parasite_drag_area_m2:.5f} m² | {check.bias_w:+.2f} W | "
                f"{check.rmse_w:.2f} W |",
                key,
            )

    def test_report_spreadsheet_and_both_models_score_the_same_speeds(self):
        student = sheet("lab-05-report.md")
        key = sheet("teaching-05-report.md")
        curve = measured_pairs("atlantiksolar-power-curve.csv")
        knots = [(v, p) for v, p in curve if 7.808 <= v <= 9.929]
        dawn = measured_pairs("atlantiksolar-dawn.csv")
        for speed, power in knots + dawn:
            self.assertIn(f"| {speed:.3f} | {power:.2f} |", student)

        speed_a, power_a = zip(*knots)
        speed_b, power_b = zip(*dawn)
        lookup = np.interp(speed_b, speed_a, power_a, left=np.nan, right=np.nan)
        errors = lookup - power_b
        for speed, estimate, error in zip(speed_b, lookup, errors, strict=True):
            self.assertIn(f"| {speed:.3f} | {estimate:.3f} | {error:+.3f} |", key)
        rmse = np.sqrt(np.mean(errors**2))
        self.assertIn(f"{rmse:.3f} W", key)
        for check in (self.result.baseline, self.result.predicted):
            scored = [
                (p.airspeed_m_s, p.measured_power_w) for p in check.points if p.error_w is not None
            ]
            self.assertEqual(scored, dawn)
            self.assertIn(f"{check.rmse_w:.3f} W", key)
