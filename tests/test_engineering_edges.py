"""Boundary conditions, physically inadmissible fits and meaningful failure reports."""

from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

from aerostudio import (
    aero_lab,
    battery,
    battery_pool,
    cyclone,
    dc_feeder,
    drive_limits,
    drive_validation,
    electric_aircraft,
    endurance,
    flight_battery,
    flight_power,
    fmi_export,
    load_analysis,
    model,
    pybamm_cells,
    stability,
    survey,
    uncertainty,
)
from tests.test_drive_validation import stand
from tests.test_interchange_commands import command


class EvidenceBoundaries(unittest.TestCase):
    def test_tunnel_holdout_requires_an_interior_reynolds_and_real_angle(self):
        runs = aero_lab.tunnel_runs()
        for reynolds, angle, why in (
            (-1, 0, "No measured run"),
            (runs[0].reynolds, 0, "both sides"),
            (runs[1].reynolds, 400, "No measured point"),
        ):
            with self.subTest(reynolds=reynolds), self.assertRaisesRegex(ValueError, why):
                aero_lab.holdout_points(runs, reynolds, angle)

    def test_zero_storage_and_coincident_time_do_not_divide_by_zero(self):
        self.assertEqual(battery_pool.BatteryPool([], 20).soc_pct, 0)
        self.assertEqual(pybamm_cells._mean([2, 2], [5, 7]), 6)
        profile = replace(
            battery.BATTERY_PROFILES[0], temperature_points=(battery.TemperaturePoint(20, 0.8),)
        )
        self.assertEqual(battery._temperature_factor(profile, 20, []), 0.8)
        self.assertEqual(
            flight_battery._charge_at(np.array([0, 2, 4]), np.array([3.8, 4.0, 3.7]), 4), 2
        )

    def test_constant_assumption_has_no_rank_correlation(self):
        scores = uncertainty._sensitivity(
            np.array([1.0, 2.0, 3.0]), np.array([[2, 1], [2, 2], [2, 3]]), ("fixed", "rising")
        )
        self.assertEqual(len(scores), 1)
        self.assertEqual(scores[0].assumption, "rising")

    def test_invalid_load_or_survey_inputs_fail_before_calculation(self):
        with self.assertRaisesRegex(ValueError, "flight phase"):
            load_analysis.analyze_loads(model.default_project(), "unknown", "continuous", "normal")
        with self.assertRaisesRegex(ValueError, "survey case"):
            survey._validate(None)
        with self.assertRaisesRegex(ValueError, "spacing"):
            stability._lattice(None, 4, 2, "irregular")
        for options in ({"source_v": np.nan}, {"rail_v": 0}, {"efficiency": 1.1}):
            with self.subTest(options=options), self.assertRaises(ValueError):
                dc_feeder.calculate_feeder(replace(fmi_export.REFERENCE_CASE, **options))

    def test_configuration_with_bad_mass_equipment_or_power_is_not_accepted(self):
        case = endurance.EnduranceCase()
        with self.assertRaisesRegex(ValueError, "positive mass"):
            electric_aircraft.record(replace(case, wing=replace(case.wing, mass_kg=101)), [])
        with self.assertRaisesRegex(ValueError, "equipment list"):
            electric_aircraft.record(case, ["id"] * 501)
        with self.assertRaisesRegex(ValueError, "capture a design"):
            electric_aircraft.resolve(model.default_project())
        record = electric_aircraft.record(case, [])
        bad = electric_aircraft._seal(
            {"case": record["case"], "origin": record["origin"], "auxiliary_w": -1}
        )
        with self.assertRaisesRegex(ValueError, "auxiliary power"):
            electric_aircraft.read_snapshot(bad)

    def test_benchmark_commands_and_unexpected_measurement_columns(self):
        with tempfile.TemporaryDirectory() as raw, patch.object(cyclone, "DATA", Path(raw)):
            (Path(raw) / "bad.csv").write_text("rpm,mystery\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unexpected columns"):
                cyclone._read("bad.csv")
        for name in ("cyclone", "stability"):
            with self.subTest(name=name):
                code, out, _ = command(name)
                self.assertEqual(code, 0)
                self.assertIn("0.", out)


class DriveBoundaries(unittest.TestCase):
    def test_nonphysical_operating_points_are_rejected(self):
        case = endurance.EnduranceCase()
        for function, args in (
            (endurance.ModelErrors, (-1,)),
            (endurance.drag, (case.wing, 0, 0)),
            (endurance.drag, (case.wing, 10, -1)),
            (endurance.apc_holdout, (next(iter(endurance.APC_SWEEPS)), 0)),
            (
                endurance.read_uiuc_propeller,
                (b"x" * (endurance.MAX_PROPELLER_BYTES + 1), "large.txt"),
            ),
            (endurance.propeller_point, (endurance.GENERIC_PROPELLER, 0, 15, 0.3, 1.2)),
            (endurance.motor_point, (1, 1000, 0, 1, 0.1)),
            (endurance.controller_point, (15, 30, 1.01, 16)),
            (endurance.constant_power_discharge, (0, 3, 2)),
            (endurance.profile_discharge, (0, 3, 2, None)),
            (endurance.flight_discharge, (0, 3, 2, None)),
            (endurance.bay_temperature_c, (1, 20, 25, 0, 1)),
            (endurance.chain, (replace(case, bay_conductance_w_per_k=0), 15)),
        ):
            with self.subTest(function=function.__name__), self.assertRaises(ValueError):
                function(*args)
        with self.assertRaises(endurance.Refused):
            endurance.constant_power_discharge(1000, 1, 1)
        with self.assertRaisesRegex(endurance.Refused, "momentum"):
            endurance.chain(case, 15, errors=endurance.ModelErrors(shaft_power_fraction=-0.99))

    def test_limit_violation_more_precise_than_display_rounding(self):
        case = endurance.EnduranceCase()
        chain = endurance.chain(case, 15)
        with self.assertRaises(KeyError):
            chain.step("unmeasured")
        amps = chain.value("Motor current")
        limit = amps - 1e-8
        self.assertLess(float(f"{amps:.2f}"), limit)
        result = drive_limits.evaluate(case, chain, drive_limits.DriveLimits(max_motor_a=limit))
        self.assertIn(str(limit), result.violations[0])
        self.assertIn(str(amps), result.violations[0])

    def test_stand_torque_sign_and_poor_voltage_fit(self):
        readings = stand()
        columns, values = endurance.stand_readings(readings)
        for index, scale, reason in ((1, 10, "negative no-load"), (0, -1, "static point")):
            altered = values.copy()
            altered[index] *= scale
            with (
                patch.object(endurance, "stand_readings", return_value=(columns, altered)),
                self.assertRaisesRegex(ValueError, reason),
            ):
                endurance.fit_thrust_stand(readings, 0.315)
        values[3, 1::2] *= 1.4
        with patch.object(endurance, "stand_readings", return_value=(columns, values)):
            fit = endurance.fit_thrust_stand(readings, 0.315)
        self.assertIn("poorly", fit.warnings[0])

    def test_held_out_nonfinite_values_are_counted_and_grouped(self):
        with patch.object(drive_validation, "_predict", return_value=(np.nan, 1, 2, 3)):
            check = drive_validation.thrust_stand(stand(), 0.315)
        self.assertEqual(check.count, 0)
        self.assertIn("non-finite", check.summary())
        rows = tuple(
            replace(check.rows[0], refusal=reason) for reason in ("rpm", "voltage", "torque")
        )
        self.assertIn("1 more skipped", replace(check, rows=rows, total=3).summary())

    def test_refused_drag_steps_and_iteration_limit_have_different_diagnostics(self):
        case = endurance.EnduranceCase()

        def powers(*args):
            if powers.first:
                return powers.first.pop(0)
            raise endurance.Refused("no power margin")

        powers.first = [1, 1.01]
        with patch.object(flight_power, "_power", side_effect=powers):
            area, reason = flight_power._fit(case, [None], [2], 0)
            self.assertIsNone(area)
            self.assertIn("no power margin", reason)
        with (
            patch.object(flight_power, "FIT_STEPS", 1),
            patch.object(flight_power, "_power", side_effect=[1, 1.01, 2]),
        ):
            area, reason = flight_power._fit(case, [None], [2], 0)
            self.assertIsNone(area)
            self.assertIn("did not settle", reason)
