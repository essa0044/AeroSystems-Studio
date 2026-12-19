"""Per-device limits on a solved endurance chain."""

import csv
import unittest
from dataclasses import FrozenInstanceError, replace
from math import inf, nan

import numpy as np

from aerostudio import drive_limits, endurance
from aerostudio.drive_limits import DriveLimits, evaluate
from tests.test_endurance import stand_fit


class DriveLimitsTests(unittest.TestCase):
    def setUp(self):
        self.case = endurance.EnduranceCase()
        self.chain = endurance.chain(self.case, 15.0)

    def test_require_physical_resistances_and_optional_finite_limits(self):
        defaults = DriveLimits()
        with self.assertRaises(FrozenInstanceError):
            defaults.motor_k_per_w = 1.0
        self.assertEqual(defaults, DriveLimits(3.0, 4.0, None, None, None, None))
        for field in (
            "motor_k_per_w",
            "controller_k_per_w",
            "max_motor_c",
            "max_controller_c",
            "max_motor_a",
            "max_controller_a",
        ):
            bad = [True, False, "3", nan, inf, -inf, 10**400]
            if field.endswith("_a"):
                bad.append(-1.0)
            if field.endswith("_w"):
                bad.extend([0, -1.0, None])
            for value in bad:
                with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                    replace(defaults, **{field: value})
        DriveLimits(max_motor_c=-10, max_controller_c=0, max_motor_a=0, max_controller_a=0)

    def test_default_motor_is_in_ambient_and_controller_is_in_the_bay(self):
        check = evaluate(self.case, self.chain, DriveLimits())
        self.assertAlmostEqual(check.motor_loss_w, 11.32976765)
        self.assertAlmostEqual(check.controller_loss_w, 3.31261611)
        self.assertAlmostEqual(check.motor_c, 48.98930295)
        self.assertAlmostEqual(check.controller_c, 41.88620348)
        self.assertAlmostEqual(check.motor_a, 8.65065016)
        self.assertAlmostEqual(check.controller_a, 5.17596268)
        self.assertEqual(check.violations, ())
        self.assertIn("peak bay", check.note)
        with self.assertRaises(FrozenInstanceError):
            check.motor_c = 0

    def test_each_of_two_drives_dissipates_its_own_heat(self):
        case = replace(self.case, motors=2)
        chain = endurance.chain(case, 15.0)
        check = evaluate(case, chain, DriveLimits(motor_k_per_w=1.5, controller_k_per_w=2.5))
        self.assertAlmostEqual(
            2 * (check.motor_loss_w + check.controller_loss_w + chain.value("Shaft power")),
            chain.value("Pack power"),
        )
        self.assertAlmostEqual(2 * check.controller_loss_w, chain.value("Controller loss"))
        self.assertAlmostEqual(
            check.motor_c, chain.value("Ambient temperature") + 1.5 * check.motor_loss_w
        )
        self.assertAlmostEqual(
            check.controller_c, chain.peak_bay_temperature_c + 2.5 * check.controller_loss_w
        )
        self.assertEqual(check.motor_a, chain.value("Motor current"))

    def test_peak_controller_current_is_dc_input_at_the_lowest_loaded_voltage(self):
        # The lowest voltage is inside this synthetic curve, before it recovers.
        case = replace(self.case, motors=2)
        curve = endurance.CellCurve("dip", np.array([0, 1, 2]), np.array([4.1, 3.6, 3.9]), "")
        chain = endurance.chain(case, 15.0, curve)
        discharge = endurance.constant_power_discharge(
            chain.value("Pack power"), case.series_cells, case.parallel_cells, curve
        )
        expected = chain.value("Pack power") / (case.series_cells * discharge.cell_voltage_v[1] * 2)
        self.assertGreater(
            expected, chain.value("Cell current at cutoff") * case.parallel_cells / 2
        )
        self.assertAlmostEqual(chain.peak_controller_current_a, expected)
        self.assertAlmostEqual(evaluate(case, chain, DriveLimits()).controller_a, expected)

    def test_active_limits_report_every_violation_and_allow_equality(self):
        check = evaluate(self.case, self.chain, DriveLimits())
        exact = DriveLimits(
            max_motor_c=check.motor_c,
            max_controller_c=check.controller_c,
            max_motor_a=check.motor_a,
            max_controller_a=check.controller_a,
        )
        self.assertFalse(evaluate(self.case, self.chain, exact).violations)
        tight = DriveLimits(max_motor_c=40, max_controller_c=30, max_motor_a=8, max_controller_a=0)
        failures = evaluate(self.case, self.chain, tight).violations
        self.assertEqual(len(failures), 4)
        for actual, limit, unit in (
            (check.motor_c, 40, "°C"),
            (check.controller_c, 30, "°C"),
            (check.motor_a, 8, "A"),
            (check.controller_a, 0, "A"),
        ):
            self.assertTrue(
                any(f"{actual:.2f} {unit}" in f and f"{limit:g} {unit}" in f for f in failures)
            )
        self.assertFalse(drive_limits.exceeds(0.1 + 0.2, 0.3))
        self.assertTrue(drive_limits.exceeds(0.30001, 0.3))

    def test_lossless_components_cannot_cool_below_their_surroundings(self):
        case = replace(
            self.case, motor_no_load_current_a=0, motor_resistance_ohm=0, controller_efficiency=1
        )
        chain = endurance.chain(case, 15.0)
        check = evaluate(case, chain, DriveLimits())
        self.assertEqual((check.motor_loss_w, check.controller_loss_w), (0, 0))
        self.assertEqual(
            (check.motor_c, check.controller_c),
            (chain.value("Ambient temperature"), chain.peak_bay_temperature_c),
        )

    def test_combined_fit_keeps_currents_but_cannot_meet_temperature_constraints(self):
        case = replace(self.case, motor_fit=stand_fit())
        chain = endurance.chain(case, 15.0)
        check = evaluate(case, chain, DriveLimits())
        self.assertEqual(
            (check.motor_loss_w, check.controller_loss_w, check.motor_c, check.controller_c),
            (None,) * 4,
        )
        self.assertIn("thrust-stand", check.note)
        self.assertEqual(check.violations, ())
        self.assertEqual(check.motor_a, chain.value("Motor current"))
        self.assertEqual(check.controller_a, chain.peak_controller_current_a)
        limits = DriveLimits(max_motor_c=200, max_controller_c=150, max_controller_a=1)
        failures = evaluate(case, chain, limits).violations
        self.assertEqual(len(failures), 3)
        self.assertEqual(sum("unavailable" in f for f in failures), 2)
        self.assertIn("200 °C", " ".join(failures))
        self.assertIn("150 °C", " ".join(failures))

    def test_csv_has_distinct_columns_even_for_missing_points_and_infeasible_drives(self):
        limits = DriveLimits(max_motor_c=40)
        case = replace(self.case, motors=2)
        sweep = endurance.sweep(case, [8, 15])
        raw = endurance.sweep_csv(case, sweep, limits=limits)
        reader = csv.DictReader(raw.splitlines())
        refused, flown = reader
        self.assertEqual(len(reader.fieldnames), len(set(reader.fieldnames)))
        self.assertEqual(refused["status"], "outside")
        self.assertEqual(refused["motor_temperature_c"], "")
        self.assertEqual(refused["max_motor_c"], "40")
        self.assertEqual(refused["max_controller_a"], "")
        self.assertEqual(float(refused["controller_k_per_w"]), 4)
        self.assertEqual(flown["status"], "flown")
        self.assertAlmostEqual(
            2 * float(flown["controller_loss_per_device_w"]), float(flown["controller_loss_w"])
        )
        self.assertAlmostEqual(
            float(flown["peak_controller_current_a"]),
            sweep.points[1].chain.peak_controller_current_a,
        )
        self.assertIn("ambient", flown["drive_basis"])
        self.assertEqual(flown["drive_violations"], "")
        tight = DriveLimits(max_motor_a=0)
        rows = list(csv.DictReader(endurance.sweep_csv(case, sweep, limits=tight).splitlines()))
        self.assertEqual(rows[1]["status"], "flown")
        self.assertIn("0 A", rows[1]["drive_violations"])
        self.assertEqual(rows[1]["endurance_min"], flown["endurance_min"])

    def test_exported_values_use_the_displayed_units_and_per_device_basis(self):
        limits = DriveLimits(2.5, 5.5, 42, 60, 9.5, 4)
        sweep = endurance.sweep(self.case, [15])
        row = next(
            csv.DictReader(endurance.sweep_csv(self.case, sweep, limits=limits).splitlines())
        )
        expected = {
            "motor_k_per_w": 2.5,
            "controller_k_per_w": 5.5,
            "max_motor_c": 42,
            "max_controller_c": 60,
            "max_motor_a": 9.5,
            "max_controller_a": 4,
            "motor_loss_w": 11.32976765,
            "controller_loss_per_device_w": 3.31261611,
            "motor_temperature_c": 15 + 2.5 * 11.32976765,
            "controller_temperature_c": 28.63573903 + 5.5 * 3.31261611,
            "motor_current_a": 8.65065016,
            "peak_controller_current_a": 5.17596268,
        }
        for name, value in expected.items():
            self.assertAlmostEqual(float(row[name]), value, msg=name)
        self.assertIn("42 °C", row["drive_violations"])
        self.assertIn("4 A", row["drive_violations"])
        self.assertIn("peak DC input", row["drive_basis"])

    def test_csv_never_invents_thermal_results_for_a_combined_fit(self):
        case = replace(self.case, motor_fit=stand_fit())
        result = endurance.sweep(case, [15])
        text = endurance.sweep_csv(case, result)
        row = next(csv.DictReader(text.splitlines()))
        self.assertEqual(row["max_motor_c"], "")
        self.assertEqual(row["drive_violations"], "")
        self.assertIn("thrust-stand", row["drive_basis"])
        for column in (
            "motor_loss_w",
            "controller_loss_per_device_w",
            "motor_temperature_c",
            "controller_temperature_c",
        ):
            self.assertEqual(row[column], "")
