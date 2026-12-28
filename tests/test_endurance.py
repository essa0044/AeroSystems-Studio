import csv
import hashlib
import os
import tempfile
import unittest
from dataclasses import replace
from math import exp, pi, sqrt
from pathlib import Path
from unittest.mock import patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QScrollArea

from aerostudio import aero_experiment, endurance, endurance_panel, jsbsim_airframe, measured_import
from aerostudio import polar_import
from aerostudio.aero_lab import G, WingCase, atmosphere, solve
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.endurance import (
    CellCurve,
    EnduranceCase,
    Refused,
    bay_temperature_c,
    chain,
    constant_power_discharge,
    controller_point,
    corrected_cell_voltage_v,
    drag,
    motor_point,
    propeller_point,
    read_uiuc_propeller,
    sweep,
)
from aerostudio.guides import GUIDES

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "propellers" / "synthetic-12x8-uiuc-format.txt"
XFOIL_SAMPLE = ROOT / "examples" / "design-tools" / "e387-xfoil-polar-sample.txt"
STAND_SWEEP = ROOT / "examples" / "measured" / "thrust-stand-sweep.csv"
# The synthetic sweep's true constants and noise (docs/endurance.md, "Thrust-stand fit"): a 760 rpm/V motor with
# 0.085 ohm and 0.70 A, a 0.30 m propeller with static CT0 0.115 and CP0 0.050, at ISA sea level.
STAND_TRUE = {"kv": 760.0, "rm": 0.085, "i0": 0.70, "ct0": 0.115, "cp0": 0.050, "diameter": 0.30}
STAND_NOISE = (0.005, 0.002, 0.01, 0.05, 5.0)  # standard deviations: kgf, N·m, V, A, rpm
STAND_DECIMALS = (4, 4, 3, 3, 0)  # as the file prints them
STAND_SEED = 4387
HEADER = b"   J       CT       CP       eta\n"
ROWS = (
    b"0.2000   0.1000   0.0500   0.4000\n"
    b"0.4000   0.0800   0.0450   0.7111\n"
    b"0.6000   0.0400   0.0350   0.6857\n"
)


def stand_sweep(seed=None):
    """The synthetic sweep's thrust (kgf), torque (N·m), voltage (V), current (A) and rpm, one row per supply voltage.

    Full throttle, so the controller passes the supply to the motor: the supply steps from 3.0 to 12.0 V. Each row
    solves V = 2 pi n Kt + (Q / Kt + I0) Rm with the static torque Q = CP0 rho n^2 D^5 / (2 pi) for n, then gives
    T = CT0 rho n^2 D^4 and I = Q / Kt + I0. With a seed, NumPy's default_rng(seed) adds STAND_NOISE.
    examples/measured/thrust-stand-sweep.csv holds stand_sweep(STAND_SEED), rounded to STAND_DECIMALS.
    """
    t = STAND_TRUE
    rho, diameter, kt = 101325 / (287.05287 * 288.15), t["diameter"], 60 / (2 * pi * t["kv"])
    a = t["cp0"] * rho * diameter**5 / (2 * pi)  # Q = a n^2
    rng = None if seed is None else np.random.default_rng(seed)
    rows = []
    for step in range(19):
        supply = 3.0 + 0.5 * step
        qa, qb, qc = a * t["rm"] / kt, 2 * pi * kt, t["i0"] * t["rm"] - supply
        n = (-qb + sqrt(qb * qb - 4 * qa * qc)) / (2 * qa)
        torque = a * n * n
        row = [
            t["ct0"] * rho * n * n * diameter**4 / 9.80665,
            torque,
            supply,
            torque / kt + t["i0"],
            60 * n,
        ]
        if rng is not None:
            row = [value + rng.normal(0, sigma) for value, sigma in zip(row, STAND_NOISE)]
        rows.append(row)
    return rows


def write_stand_sweep(path):
    """Write the synthetic sweep in an RCbenchmark-style layout (used once to make the example)."""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "Time (s)",
                "ESC signal (µs)",
                "Thrust (kgf)",
                "Torque (N·m)",
                "Voltage (V)",
                "Current (A)",
                "Motor Optical Speed (RPM)",
                "Notes",
            ]
        )
        for step, row in enumerate(stand_sweep(STAND_SEED)):
            note = (
                "synthetic, not measured: full throttle with the supply stepped; made by stand_sweep() in "
                "tests/test_endurance.py from Kv 760 rpm/V, Rm 0.085 ohm, I0 0.70 A, D 0.30 m, CT0 0.115, "
                "CP0 0.050 at ISA sea level, with seeded noise"
                if step == 0
                else ""
            )
            writer.writerow(
                [
                    f"{step:.1f}",
                    "2000",
                    *(f"{value:.{d}f}" for value, d in zip(row, STAND_DECIMALS)),
                    note,
                ]
            )


def stand_fit(**changes):
    raw = STAND_SWEEP.read_bytes()
    return endurance.fit_thrust_stand(
        measured_import.read_csv(raw, STAND_SWEEP.name), **{"diameter_m": 0.30, **changes}
    )


def flat_curve(voltage_v=3.7, charge_ah=2.0):
    return CellCurve("flat", np.array([0.0, charge_ah]), np.array([voltage_v, voltage_v]), "")


class DragTests(unittest.TestCase):
    def test_drag_is_the_wing_solve_plus_an_assumed_parasite_area(self):
        wing = WingCase()
        result = drag(wing, 15.0, 0.006)
        solved = solve(replace(wing, speed_m_s=15.0, balance_lift=True))
        rho = atmosphere(0).density_kg_m3
        q = 0.5 * rho * 15.0**2
        lift_coefficient = 3.5 * G / (q * 0.40)
        self.assertAlmostEqual(result.profile_drag_n, solved.profile_drag_n, places=12)
        self.assertAlmostEqual(
            result.induced_drag_n, q * 0.40 * lift_coefficient**2 / (pi * 0.85 * 10), places=7
        )
        self.assertAlmostEqual(result.parasite_drag_n, q * 0.006, places=12)
        self.assertAlmostEqual(
            result.total_drag_n,
            result.profile_drag_n + result.induced_drag_n + result.parasite_drag_n,
            places=12,
        )
        self.assertAlmostEqual(result.lift_coefficient, lift_coefficient, places=7)

    def test_a_speed_outside_the_data_is_refused_not_extrapolated(self):
        for speed in (8.0, 40.0):  # root beyond the lift data; Reynolds number beyond the runs
            with self.subTest(speed=speed), self.assertRaises(Refused) as caught:
                drag(WingCase(), speed, 0.006)
            self.assertTrue(caught.exception.outside)
            self.assertIn(f"{speed:.1f} m/s", str(caught.exception))
        result = sweep(EnduranceCase(), [8.0, 15.0, 40.0])
        self.assertEqual([p.chain is None for p in result.points], [True, False, True])
        self.assertTrue(result.points[0].outside)
        self.assertEqual(result.best_endurance_speed_m_s, 15.0)
        self.assertEqual(result.best_range_speed_m_s, 15.0)

    def test_invalid_wing_inputs_are_input_errors_not_outside_the_data(self):
        # aero_lab.solve() refuses these at every speed; the chain checks them once, up front, and names the input.
        for changes, words in (
            ({"span_efficiency": 1.2}, "span efficiency"),
            ({"altitude_m": 12000.0}, "altitude"),
            ({"mass_kg": -1.0}, "supported mass"),
            ({"area_m2": 0.1}, "aspect ratio"),
        ):
            wing = replace(WingCase(), **changes)
            case = EnduranceCase(wing=wing)
            for call, args in (
                (sweep, (case,)),
                (chain, (case, 15.0)),
                (drag, (wing, 15.0, 0.006)),
            ):
                with self.subTest(changes=changes, call=call.__name__):
                    with self.assertRaises(ValueError) as caught:
                        call(*args)
                    self.assertNotIsInstance(caught.exception, Refused)
                    self.assertIn(words, str(caught.exception))
        # Mach 0.3 at 110 m/s stays outside the wing data, like the Reynolds number and the root's lift above.
        with self.assertRaises(Refused) as caught:
            drag(WingCase(), 110.0, 0.006)
        self.assertTrue(caught.exception.outside)
        self.assertIn("Mach", str(caught.exception))


class PropellerTests(unittest.TestCase):
    def test_generic_propeller_follows_its_documented_formula(self):
        ct, cp = endurance.GENERIC_PROPELLER.coefficients(0.5)
        self.assertAlmostEqual(ct, 0.11 * (1 - (0.5 / 0.85) ** 2), places=12)
        self.assertAlmostEqual(cp, 0.06 * (1 - 0.5 * (0.5 / 0.85) ** 2), places=12)
        self.assertEqual(endurance.GENERIC_PROPELLER.advance_ratio_range, (0.10, 0.80))
        self.assertEqual(endurance.GENERIC_PROPELLER.basis, "assumed")

    def test_rpm_solve_matches_the_closed_form_for_the_generic_propeller(self):
        rho, speed, diameter, thrust = 1.225, 15.0, 0.30, 2.0
        # CT(J)/J^2 = T/(rho V^2 D^2) with CT = CT0 (1 - J^2/J0^2) gives J^2 = CT0 / (c + CT0/J0^2).
        c = thrust / (rho * speed**2 * diameter**2)
        j = sqrt(0.11 / (c + 0.11 / 0.85**2))
        n = speed / (j * diameter)
        ct, cp = 0.11 * (1 - (j / 0.85) ** 2), 0.06 * (1 - 0.5 * (j / 0.85) ** 2)
        point = propeller_point(endurance.GENERIC_PROPELLER, thrust, speed, diameter, rho)
        self.assertAlmostEqual(point.advance_ratio, j, places=9)
        self.assertAlmostEqual(point.speed_rpm, 60 * n, places=5)
        self.assertAlmostEqual(
            rho * (point.speed_rpm / 60) ** 2 * diameter**4 * point.thrust_coefficient,
            thrust,
            places=9,
        )
        self.assertAlmostEqual(point.shaft_power_w, rho * n**3 * diameter**5 * cp, places=6)
        self.assertAlmostEqual(point.torque_n_m, point.shaft_power_w / (2 * pi * n), places=9)
        self.assertAlmostEqual(point.efficiency, j * ct / cp, places=9)
        self.assertAlmostEqual(point.efficiency, thrust * speed / point.shaft_power_w, places=9)

    def test_a_thrust_outside_the_advance_ratio_range_is_refused(self):
        for thrust, words in ((0.3, "above"), (300.0, "below")):  # J beyond 0.80; J below 0.10
            with self.subTest(thrust=thrust), self.assertRaises(Refused) as caught:
                propeller_point(endurance.GENERIC_PROPELLER, thrust, 15.0, 0.30, 1.225)
            self.assertTrue(caught.exception.outside)
            self.assertIn(words, str(caught.exception))

    def test_a_table_is_interpolated_within_its_range_and_refused_outside(self):
        table = read_uiuc_propeller(HEADER + ROWS, "table.txt")
        # Replay depends on identical scalar interpolation at knots and between them.
        for j in (*table.knots(), *np.linspace(0.0, 0.8, 137), np.nan):
            expected = [
                np.interp(j, table.knots(), values)
                for values in (table.thrust_coefficient, table.power_coefficient)
            ]
            np.testing.assert_array_equal(table.coefficients(j), expected)
        ct, cp = table.coefficients(0.3)
        self.assertAlmostEqual(ct, 0.09, places=12)
        self.assertAlmostEqual(cp, 0.0475, places=12)
        # At 10 m/s the table gives 27.56 N at J 0.2 and 1.225 N at J 0.6, so 2 N lies inside it.
        point = propeller_point(table, 2.0, 10.0, 0.30, 1.225)
        self.assertTrue(0.4 <= point.advance_ratio <= 0.6)
        n = point.speed_rpm / 60
        self.assertAlmostEqual(
            1.225 * n**2 * 0.30**4 * table.coefficients(point.advance_ratio)[0], 2.0, places=9
        )
        for thrust, words in (
            (1.0, "above"),
            (30.0, "below"),
        ):  # 1 N needs J beyond 0.6; 30 N, J below 0.2
            with self.subTest(thrust=thrust), self.assertRaises(Refused) as caught:
                propeller_point(table, thrust, 10.0, 0.30, 1.225)
            self.assertIn(words, str(caught.exception))

    def test_no_point_beats_the_momentum_theory_limit(self):
        # An actuator disk of the same thrust, speed and diameter: eta_i = 2 / (1 + sqrt(1 + Tc)), Tc = 8 CT / (pi J^2).
        def ideal(result):
            return 2 / (
                1
                + sqrt(
                    1
                    + 8
                    * result.value("Thrust coefficient")
                    / (pi * result.value("Advance ratio") ** 2)
                )
            )

        fit = stand_fit()
        for case, highest in (
            (EnduranceCase(), 0.81),
            (EnduranceCase(motor_fit=fit, propeller=fit.propeller()), 0.76),
        ):
            result = sweep(case)
            ratios = [
                p.chain.value("Propeller efficiency") / ideal(p.chain)
                for p in result.points
                if p.chain
            ]
            self.assertLess(max(ratios), highest)  # 0.809 and 0.753 of the limit, both at 11.5 m/s
            self.assertFalse([p.refusal for p in result.points if "momentum" in p.refusal])
        # The fit's former scaling, the measured CT0 and CP0 on the generic J0 0.85, peaks at 0.930.
        unphysical = replace(
            endurance.GENERIC_PROPELLER,
            static_thrust_coefficient=fit.static_thrust_coefficient,
            static_power_coefficient=fit.static_power_coefficient,
        )
        case = EnduranceCase(motor_fit=fit, propeller=unphysical)
        with self.assertRaises(Refused) as caught:
            chain(case, 11.5)
        self.assertFalse(
            caught.exception.outside
        )  # a refusal of the model, not of the data's range
        self.assertIn(
            "exceeds the momentum-theory limit 0.913 at J 0.60: the propeller model is not physical here",
            str(caught.exception),
        )
        rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [11.5])).splitlines()))
        self.assertEqual(rows[0]["status"], "refused")
        table = read_uiuc_propeller(
            HEADER + b"0.4 0.10 0.04 1.0\n0.6 0.08 0.04 1.2\n", "unphysical.txt"
        )
        with self.assertRaisesRegex(Refused, "exceeds the momentum-theory limit"):
            propeller_point(table, 3.0, 10.0, 0.30, 1.225)


class ReaderTests(unittest.TestCase):
    def test_reads_uiuc_columns_with_comments_blank_lines_and_crlf(self):
        raw = b"# not measured\n\n" + HEADER + ROWS
        table = read_uiuc_propeller(raw, "table.txt")
        self.assertEqual(table.advance_ratio, (0.2, 0.4, 0.6))
        self.assertEqual(table.thrust_coefficient, (0.1, 0.08, 0.04))
        self.assertEqual(table.power_coefficient, (0.05, 0.045, 0.035))
        self.assertEqual(table.sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(table.basis, "measured")
        self.assertEqual(
            read_uiuc_propeller(raw.replace(b"\n", b"\r\n"), "t").advance_ratio, table.advance_ratio
        )

    def test_refusals_name_the_line(self):
        cases = (
            (b"", "no 'J CT CP eta' header"),
            (b"RPM CT CP\n5000 0.1 0.05\n", "line 1: expected the header 'J CT CP eta'"),
            (HEADER + b"0.2 0.1 0.05\n", "line 2: expected 4 columns"),
            (HEADER + b"0.2 0.1 abc 0.4\n", "line 2: 'abc' is not a number"),
            (HEADER + b"0.2 0.1 nan 0.4\n", "line 2: 'nan' is not a number"),
            (HEADER + b"-0.2 0.1 0.05 -0.4\n", "line 2: the advance ratio J must not be negative"),
            (
                HEADER + b"0.4 0.08 0.045 0.7111\n0.2 0.1 0.05 0.4\n",
                "line 3: J 0.2 does not increase",
            ),
            (HEADER + b"0.2 0.1 0 0\n", "line 2: the power coefficient CP must be positive"),
            (HEADER + b"0.2 0.1 0.05 0.9\n", "line 2: eta 0.9 disagrees with J·CT/CP = 0.4000"),
            (HEADER + b"0.2 0.1 0.05 0.4\n", "needs at least two rows"),
            (b"\xff\xfe\x00J", "not UTF-8 text"),
        )
        for raw, problem in cases:
            with self.subTest(problem=problem), self.assertRaises(ValueError) as caught:
                read_uiuc_propeller(raw, "table.txt")
            self.assertIn("table.txt", str(caught.exception))
            self.assertIn(problem, str(caught.exception))

    def test_the_synthetic_example_reads_and_says_it_is_not_uiuc_data(self):
        raw = EXAMPLE.read_bytes()
        self.assertIn(b"not UIUC data", raw)
        table = read_uiuc_propeller(raw, EXAMPLE.name)
        self.assertGreaterEqual(len(table.advance_ratio), 10)
        result = chain(EnduranceCase(propeller=table), 15.0)
        self.assertEqual(result.step("Advance ratio").basis, "measured")
        self.assertIn(table.sha256[:12], result.step("Advance ratio").source)


class MotorControllerBatteryTests(unittest.TestCase):
    def test_motor_first_order_dc_model(self):
        point = motor_point(0.10, 5000.0, 700.0, 0.6, 0.10)
        kt = 60 / (2 * pi * 700)
        current = 0.10 / kt + 0.6
        voltage = 2 * pi * 5000 / 60 * kt + current * 0.10
        self.assertAlmostEqual(point.torque_constant_n_m_per_a, kt, places=12)
        self.assertAlmostEqual(point.current_a, current, places=12)
        self.assertAlmostEqual(point.voltage_v, voltage, places=12)
        self.assertAlmostEqual(point.voltage_v, 5000 / 700 + current * 0.10, places=12)
        self.assertAlmostEqual(
            point.efficiency, 0.10 * 2 * pi * 5000 / 60 / (voltage * current), places=12
        )

    def test_controller_duty_and_refusal(self):
        point = controller_point(6.4, 48.0, 0.95, 12.8)
        self.assertAlmostEqual(point.duty, 0.5, places=12)
        self.assertAlmostEqual(point.input_power_w, 48.0 / 0.95, places=12)
        self.assertAlmostEqual(point.loss_w, 48.0 / 0.95 - 48.0, places=12)
        with self.assertRaises(Refused) as caught:
            controller_point(13.0, 48.0, 0.95, 12.8)
        self.assertFalse(caught.exception.outside)
        self.assertIn("duty 1.02", str(caught.exception))
        with self.assertRaises(Refused) as caught:
            chain(EnduranceCase(series_cells=1), 15.0)
        self.assertIn("duty", str(caught.exception))

    def test_the_motor_voltage_advice_cures_the_shortfall(self):
        # A lower Kv needs more voltage for the same speed, so the refusal asks for a higher one. Two cells in
        # series at 15 m/s: 800 rpm/V needs 6.59 V of the 6.40 V that the pack holds at its cutoff, 900 rpm/V flies.
        short = EnduranceCase(series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=800)
        with self.assertRaises(Refused) as caught:
            chain(short, 15.0)
        self.assertIn("Add cells in series or choose a higher Kv.", str(caught.exception))
        with self.assertRaises(Refused):
            chain(replace(short, motor_kv_rpm_per_v=700), 15.0)
        chain(replace(short, motor_kv_rpm_per_v=900), 15.0)
        chain(replace(short, series_cells=3), 15.0)
        self.assertEqual(
            endurance.current_wording(
                {"Add cells in series or choose a lower Kv.": ["… choose a lower Kv.", 1]}
            ),
            {"Add cells in series or choose a higher Kv.": ["… choose a lower Kv.", 1]},
        )

    def test_constant_power_on_a_flat_curve_lasts_energy_over_power(self):
        result = constant_power_discharge(50.0, 4, 2, flat_curve(), resistance_ohm=0.0)
        self.assertAlmostEqual(result.endurance_s, 4 * 2 * 3.7 * 2.0 / 50.0 * 3600, places=6)
        self.assertAlmostEqual(result.pack_energy_wh, 4 * 2 * 3.7 * 2.0, places=9)
        self.assertFalse(result.cutoff_reached)
        np.testing.assert_allclose(result.cell_current_a, 50.0 / (8 * 3.7))

    def test_no_correction_at_exactly_one_ampere(self):
        self.assertEqual(corrected_cell_voltage_v(3.9, 1.0, 0.08), 3.9)
        self.assertAlmostEqual(
            corrected_cell_voltage_v(3.9, 2.5, 0.08), 3.9 - 1.5 * 0.08, places=12
        )
        result = constant_power_discharge(8 * 3.7 * 1.0, 4, 2, flat_curve(), resistance_ohm=0.08)
        np.testing.assert_allclose(result.cell_voltage_v, 3.7, rtol=1e-12)
        np.testing.assert_allclose(result.cell_current_a, 1.0, rtol=1e-12)
        self.assertAlmostEqual(result.endurance_s, 2.0 * 3600, places=6)

    def test_the_loaded_voltage_satisfies_the_correction_and_stops_at_cutoff(self):
        curve = endurance.reference_cell_curve()
        result = constant_power_discharge(60.0, 4, 3, curve)
        current = result.cell_current_a
        measured = np.interp(result.charge_ah, curve.charge_ah, curve.voltage_v)
        self.assertTrue(result.cutoff_reached)
        self.assertAlmostEqual(result.cell_voltage_v[-1], 3.2, places=12)
        np.testing.assert_allclose(result.cell_voltage_v * current * 12, 60.0, rtol=1e-12)
        np.testing.assert_allclose(
            result.cell_voltage_v, measured - (current - 1.0) * 0.12, rtol=0, atol=1e-12
        )
        # dt = dq / I: the time is the charge integrated over the current, sample by sample.
        np.testing.assert_allclose(
            np.diff(result.time_s),
            np.diff(result.charge_ah) * 3600 * (1 / current[1:] + 1 / current[:-1]) / 2,
            rtol=1e-3,
        )
        self.assertLess(result.endurance_s, 12 * 7.46 / 60.0 * 3600)

    def test_a_cell_current_above_the_maximum_is_refused(self):
        with self.assertRaises(Refused) as caught:
            constant_power_discharge(200.0, 4, 1, flat_curve())
        self.assertFalse(caught.exception.outside)
        self.assertIn("cell current", str(caught.exception))
        self.assertIn(f"{endurance.MAX_CELL_CURRENT_A:.1f} A", str(caught.exception))
        with self.assertRaises(Refused):
            chain(EnduranceCase(parallel_cells=1), 20.0)

    def test_bay_temperature_follows_the_lumped_solution(self):
        time_s = np.arange(0, 3601, 10.0)
        temperature = bay_temperature_c(time_s, np.full(time_s.shape, 5.0), 15.0, 0.5, 540.0)
        expected = 15.0 + 5.0 / 0.5 * (1 - np.exp(-0.5 * time_s / 540.0))
        np.testing.assert_allclose(temperature, expected, rtol=0, atol=1e-10)
        self.assertAlmostEqual(temperature[-1], 15 + 10 * (1 - exp(-3600 / 1080)), places=10)


class ChainTests(unittest.TestCase):
    def test_each_step_links_to_the_last_by_hand(self):
        case = EnduranceCase()
        result = chain(case, 15.0)
        v = result.value
        rho = atmosphere(0).density_kg_m3
        n, diameter, cells = v("Propeller speed") / 60, case.propeller_diameter_m, 12
        self.assertAlmostEqual(v("Air density"), rho, places=12)
        self.assertAlmostEqual(
            v("Thrust"), v("Wing profile drag") + v("Induced drag") + v("Parasite drag"), places=12
        )
        self.assertAlmostEqual(v("Power required"), v("Thrust") * 15.0, places=12)
        self.assertAlmostEqual(v("Advance ratio"), 15.0 / (n * diameter), places=12)
        self.assertAlmostEqual(
            rho * n**2 * diameter**4 * v("Thrust coefficient"), v("Thrust"), places=9
        )
        self.assertAlmostEqual(
            v("Shaft power"), rho * n**3 * diameter**5 * v("Power coefficient"), places=9
        )
        self.assertAlmostEqual(
            v("Propeller efficiency"), v("Power required") / v("Shaft power"), places=9
        )
        kt = 60 / (2 * pi * case.motor_kv_rpm_per_v)
        self.assertAlmostEqual(
            v("Motor current"), v("Shaft torque") / kt + case.motor_no_load_current_a, places=9
        )
        self.assertAlmostEqual(
            v("Motor voltage"),
            2 * pi * n * kt + v("Motor current") * case.motor_resistance_ohm,
            places=9,
        )
        self.assertAlmostEqual(
            v("Motor efficiency"), v("Shaft power") / v("Motor input power"), places=12
        )
        self.assertAlmostEqual(
            v("Controller duty at cutoff"), v("Motor voltage") / (4 * 3.2), places=12
        )
        self.assertAlmostEqual(
            v("Pack power"), v("Motor input power") / case.controller_efficiency, places=12
        )
        self.assertAlmostEqual(
            v("Controller loss"), v("Pack power") - v("Motor input power"), places=12
        )
        self.assertAlmostEqual(
            v("Cell current at cutoff"), v("Pack power") / (cells * 3.2), places=12
        )
        self.assertGreater(v("Cell current at cutoff"), v("Cell current at start"))
        self.assertAlmostEqual(v("Range"), 15.0 * v("Endurance") * 60 / 1000, places=12)
        self.assertAlmostEqual(v("Ambient temperature"), 15.0, places=9)
        self.assertAlmostEqual(
            v("Bay heat at cutoff"),
            cells * v("Cell current at cutoff") ** 2 * 0.12 + v("Controller loss"),
            places=12,
        )
        delivered_wh = v("Pack power") * v("Endurance") / 60
        self.assertTrue(0.9 * cells * 7.46 < delivered_wh < cells * 7.46)
        self.assertGreater(v("Peak bay temperature"), v("Ambient temperature"))
        self.assertEqual(result.endurance_min, v("Endurance"))
        self.assertEqual(result.range_km, v("Range"))

    def test_each_step_is_labelled_measured_model_or_assumed(self):
        result = chain(EnduranceCase(), 15.0)
        basis = {step.name: step.basis for step in result.steps}
        self.assertLessEqual(set(basis.values()), set(endurance.BASES))
        self.assertEqual(set(basis.values()), {"measured", "model", "assumed"})
        expected = {
            "Wing profile drag": "measured",
            "Induced drag": "model",
            "Parasite drag": "assumed",
            "Advance ratio": "assumed",
            "Motor current": "assumed",
            "Pack power": "assumed",
            "Endurance": "measured",
            "Peak bay temperature": "assumed",
            "Air density": "model",
        }
        self.assertEqual({name: basis[name] for name in expected}, expected)
        self.assertIn("E387", result.step("Wing profile drag").source)
        self.assertIn("lifting line", result.step("Induced drag").source)
        for name in ("Endurance", "Cell current at start", "Cell current at cutoff"):
            self.assertIn(
                "measured at 1.00 A, corrected by the cell's measured resistance",
                result.step(name).source,
            )
        self.assertEqual(result.step("Endurance").unit, "min")
        self.assertEqual(result.step("Range").unit, "km")

    def test_a_hot_bay_warns_against_the_assumed_cell_limit(self):
        cool = chain(EnduranceCase(), 15.0)
        hot = chain(EnduranceCase(bay_conductance_w_per_k=0.01), 20.0)
        self.assertEqual(cool.warnings, ())
        self.assertGreater(hot.peak_bay_temperature_c, endurance.CELL_TEMPERATURE_LIMIT_C)
        self.assertIn("60 °C", hot.warnings[0])

    def test_best_endurance_is_the_least_pack_power_not_always_the_least_power_required(self):
        speeds = [8 + 0.5 * i for i in range(33)]
        light = EnduranceCase(wing=WingCase(area_m2=0.16, mass_kg=1.2), parasite_drag_area_m2=0.0)
        for case in (EnduranceCase(), light):
            result = sweep(case, speeds)
            flown = [p for p in result.points if p.chain is not None]
            with self.subTest(case=case.wing):
                least_pack_power = min(flown, key=lambda p: p.chain.value("Pack power")).speed_m_s
                self.assertEqual(result.best_endurance_speed_m_s, least_pack_power)
                self.assertGreater(result.best_range_speed_m_s, result.best_endurance_speed_m_s)
                best = max(flown, key=lambda p: p.chain.range_km)
                self.assertEqual(result.best_range_speed_m_s, best.speed_m_s)
                for point in (
                    flown
                ):  # pack power = power required / (propeller x motor x controller efficiency)
                    v = point.chain.value
                    self.assertAlmostEqual(
                        v("Pack power")
                        * v("Propeller efficiency")
                        * v("Motor efficiency")
                        * case.controller_efficiency,
                        v("Power required"),
                        places=9,
                    )
        # The light wing needs the least aerodynamic power near 16 m/s, where its power required is flat. Its 0.30 m
        # propeller is lightly loaded there and runs towards its zero-thrust advance ratio, so the propeller efficiency
        # falls faster with speed than the power required: the battery lasts longest at the slowest speed in the data.
        chains = {p.speed_m_s: p.chain for p in sweep(light, speeds).points if p.chain is not None}
        least_power = min(chains, key=lambda speed: chains[speed].value("Power required"))
        best = sweep(light, speeds).best_endurance_speed_m_s
        self.assertGreaterEqual(least_power - best, 4.0)
        self.assertEqual(best, min(chains))
        self.assertLess(
            chains[best].value("Power required"), 1.15 * chains[least_power].value("Power required")
        )
        self.assertGreater(
            chains[best].value("Propeller efficiency"),
            1.5 * chains[least_power].value("Propeller efficiency"),
        )

    def test_the_default_case_matches_the_worked_example_in_the_guide(self):
        result = sweep(EnduranceCase())
        chains = {p.speed_m_s: p.chain for p in result.points if p.chain is not None}
        self.assertEqual((min(chains), max(chains)), (11.5, 21.5))
        self.assertEqual(
            (result.best_endurance_speed_m_s, result.best_range_speed_m_s), (11.5, 12.0)
        )
        guide = (ROOT / "docs" / "endurance.md").read_text(encoding="utf-8")
        quoted = [f"{chains[11.5].endurance_min:.1f} min", f"{chains[12.0].range_km:.1f} km"]
        for name, decimals in (
            ("Thrust", 2),
            ("Power required", 2),
            ("Shaft power", 2),
            ("Motor input power", 2),
            ("Pack power", 2),
            ("Endurance", 1),
            ("Range", 1),
            ("Peak bay temperature", 1),
        ):
            step = chains[15.0].step(name)
            quoted.append(f"{step.value:.{decimals}f} {step.unit}")
        self.assertEqual(quoted[:2], ["110.5 min", "76.5 km"])
        for text in quoted:
            self.assertIn(text, guide)

    def test_default_results_are_unchanged(self):
        # The chain's values before the section-data choice and the thrust-stand fit existed, but for the cell's resistance:
        # measured at 0.12 ohm since, in place of an assumed 0.08.
        result = chain(EnduranceCase(), 15.0)
        for name, before in (
            ("Endurance", 79.01840251219396),
            ("Range", 71.11656226097456),
            ("Peak bay temperature", 28.635739031332086),
            ("Wing profile drag", 0.7014538357664551),
        ):
            self.assertAlmostEqual(result.value(name) / before, 1, places=12)
        self.assertEqual(chain(EnduranceCase(section_polar=None, motor_fit=None), 15.0), result)
        # The plain generic propeller passes the momentum-theory check, so the default sweep is as before it.
        best = sweep(EnduranceCase())
        flown = {p.speed_m_s: p.chain for p in best.points if p.chain}
        self.assertEqual(sorted(flown), [11.5 + 0.5 * i for i in range(21)])
        self.assertEqual((best.best_endurance_speed_m_s, best.best_range_speed_m_s), (11.5, 12.0))
        self.assertAlmostEqual(flown[11.5].endurance_min / 110.46230433911302, 1, places=12)
        self.assertAlmostEqual(flown[12.0].range_km / 76.54580320937316, 1, places=12)

    def test_measured_apc_reference_stays_within_both_sweeps_and_rpm_bounds(self):
        table = endurance.apc_reference_propeller()
        case = EnduranceCase(propeller=table, propeller_diameter_m=table.diameter_m)
        point = chain(case, 15.0)
        rpm = point.value("Propeller speed")
        self.assertGreater(rpm, 3026)
        self.assertLess(rpm, 6024)
        self.assertEqual(point.step("Thrust coefficient").basis, "measured")
        result = sweep(case)
        flown = [p for p in result.points if p.chain]
        self.assertEqual((flown[0].speed_m_s, flown[-1].speed_m_s), (11.5, 20.5))
        self.assertEqual(
            (result.best_endurance_speed_m_s, result.best_range_speed_m_s), (11.5, 13.5)
        )
        self.assertAlmostEqual(point.endurance_min, 87.7450225663, places=8)
        exported = next(csv.DictReader(endurance.sweep_csv(case, result).splitlines()))
        self.assertEqual(exported["propeller_low_sweep_sha256"], table.low.sha256)
        self.assertEqual(exported["propeller_high_sweep_sha256"], table.high.sha256)
        with self.assertRaisesRegex(endurance.Refused, "diameter"):
            chain(EnduranceCase(propeller=table), 15)
        with self.assertRaisesRegex(endurance.Refused, "shaft-speed range"):
            chain(case, 21)

    def test_external_apc_sweep_checks_the_rpm_interpolation(self):
        path = ROOT / "validation-source-intake" / "uiuc-apc-12in" / "apce_12x8_0623od_3997.txt"
        measured = endurance.read_uiuc_propeller(path.read_bytes(), path.name)
        self.assertEqual(
            measured.sha256, "a18b101c6977b68b746dcc941bb3f101da7996f82be398b5830a35bb0d921a79"
        )
        table = endurance.apc_reference_propeller()
        lo, hi = table.advance_ratio_range
        residuals = []
        for j in measured.knots():
            if lo <= j <= hi:
                speed = j * 3997 * table.diameter_m / 60
                _, coefficients = table.bracket(speed, table.diameter_m)
                residuals.append(np.subtract(coefficients(j), measured.coefficients(j)))
        self.assertEqual(len(residuals), 9)
        np.testing.assert_allclose(
            np.sqrt(np.mean(np.square(residuals), axis=0)),
            [0.0030901148724, 0.0017282307952],
            rtol=0,
            atol=1e-12,
        )

    def test_an_imported_polar_makes_the_profile_drag_a_model_step(self):
        polar = polar_import.load_polar(XFOIL_SAMPLE)
        tunnel, computed = (
            chain(EnduranceCase(), 15.0),
            chain(EnduranceCase(section_polar=polar), 15.0),
        )
        step = computed.step("Wing profile drag")
        self.assertEqual(step.basis, "model")
        self.assertTrue(step.source.startswith("Computed by XFOIL 6.99 at Re 200,000"), step.source)
        self.assertIn(polar.sha256[:12], step.source)
        self.assertEqual(tunnel.step("Wing profile drag").basis, "measured")
        self.assertIn("UIUC E387 tunnel data", tunnel.step("Wing profile drag").source)
        self.assertEqual(
            [s.basis for s in computed.steps if s.name != "Wing profile drag"],
            [s.basis for s in tunnel.steps if s.name != "Wing profile drag"],
        )
        wing = solve(WingCase(balance_lift=True), polar)
        self.assertAlmostEqual(step.value, wing.profile_drag_n, places=12)
        case = EnduranceCase(section_polar=polar)
        result = sweep(case)
        flown = [point.speed_m_s for point in result.points if point.chain]
        self.assertEqual((min(flown), max(flown)), (13.5, 16.0))  # Re within 10 % of 200,000
        refused = next(point for point in result.points if point.speed_m_s == 13.0)
        self.assertTrue(refused.outside)
        self.assertIn("Re 200,000", refused.refusal)
        for case, section, file, sha in (
            (case, "Imported polar (computed)", XFOIL_SAMPLE.name, polar.sha256),
            (EnduranceCase(), "UIUC E387 tunnel data (measured)", "E387C.DRG", None),
        ):
            rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [15.0])).splitlines()))
            self.assertEqual(
                (rows[0]["section_data"], rows[0]["airfoil_data_file"]), (section, file)
            )
            if sha:
                self.assertEqual(rows[0]["airfoil_data_sha256"], sha)
                self.assertEqual(rows[0]["wing_profile_drag_n_basis"], "model")

    def test_the_guides_example_with_the_polar_that_flow5_computed(self):
        polar, ncrit12 = (
            polar_import.load_polar(XFOIL_SAMPLE.with_name(f"e387-flow5-re200k{end}.txt"))
            for end in ("", "-ncrit12")
        )
        table = endurance.apc_reference_propeller()
        tunnel = EnduranceCase(propeller=table, propeller_diameter_m=table.diameter_m)
        guide = (ROOT / "docs" / "endurance.md").read_text(encoding="utf-8")
        for case, speed, values in (
            (tunnel, 15, ("0.7015 N", "87.7 min", "79.0 km")),
            (replace(tunnel, section_polar=polar), 15, ("0.6145 N", "90.9 min", "81.8 km")),
            (tunnel, 13.5, ("0.6784 N", "99.2 min", "80.4 km")),
            (replace(tunnel, section_polar=polar), 13.5, ("0.5373 N", "105.3 min", "85.3 km")),
        ):
            with self.subTest(speed=speed, polar=case.section_polar is not None):
                found = chain(case, speed)
                drag = found.value("Wing profile drag")
                texts = (
                    f"{drag:.4f} N",
                    f"{found.endurance_min:.1f} min",
                    f"{found.range_km:.1f} km",
                )
                self.assertEqual(texts, values)
                for text in texts if speed == 15 else texts[1:]:
                    self.assertIn(text, guide)
        best = sweep(replace(tunnel, section_polar=polar))
        self.assertEqual((best.best_endurance_speed_m_s, best.best_range_speed_m_s), (13.5, 13.5))
        longest = chain(replace(tunnel, section_polar=ncrit12), 15).endurance_min
        self.assertEqual(f"{longest:.1f} min", "87.9 min")
        self.assertIn("the pack lasts 87.9 min", guide)
        self.assertIn(
            "90.9 min with flow5's polar for Ncrit 9, 87.9 min with the one for Ncrit 12 and 87.7 min",
            (ROOT / "docs" / "polar-imports.md").read_text(encoding="utf-8"),
        )

    def test_sweep_csv_has_units_in_every_numeric_header(self):
        case = EnduranceCase()
        result = sweep(case, [8.0, 15.0])
        rows = list(csv.reader(endurance.sweep_csv(case, result).splitlines()))
        header = rows[0]
        self.assertEqual(len(rows), 3)
        for column in (
            "airspeed_m_s",
            "endurance_min",
            "range_km",
            "peak_bay_temperature_c",
            "shaft_power_w",
            "propeller_speed_rpm",
            "motor_efficiency_fraction",
            "parasite_drag_area_m2",
            "propeller_sha256",
            "battery_data_sha256",
            "airfoil_data_sha256",
            "endurance_min_basis",
        ):
            self.assertIn(column, header)
        refused, flown = (dict(zip(header, row)) for row in rows[1:])
        self.assertEqual(refused["status"], "outside")
        self.assertEqual(refused["endurance_min"], "")
        self.assertEqual(flown["status"], "flown")
        self.assertAlmostEqual(
            float(flown["endurance_min"]), result.points[1].chain.endurance_min, places=9
        )
        self.assertEqual(flown["endurance_min_basis"], "measured")


class SeveralMotorsTests(unittest.TestCase):
    def test_two_motors_share_the_thrust_and_the_battery_by_hand(self):
        case, speed = EnduranceCase(motors=2, propeller_diameter_m=0.25), 15.0
        v = chain(case, speed).value
        one = chain(replace(case, motors=1), speed).value
        self.assertEqual(v("Thrust"), one("Thrust"))
        rho, thrust = atmosphere(0).density_kg_m3, v("Thrust") / 2
        n, kt = v("Propeller speed") / 60, 60 / (2 * pi * 700)
        self.assertAlmostEqual(
            rho * n**2 * 0.25**4 * 0.11 * (1 - (speed / (n * 0.25) / 0.85) ** 2), thrust, places=9
        )
        shaft = rho * n**3 * 0.25**5 * 0.06 * (1 - 0.5 * (speed / (n * 0.25) / 0.85) ** 2)
        current = shaft / (2 * pi * n) / kt + 0.6
        electric = (2 * pi * n * kt + current * 0.1) * current
        for step, expected in (
            ("Shaft power", shaft),
            ("Motor current", current),
            ("Motor input power", electric),
            ("Pack power", 2 * electric / 0.95),
            ("Controller loss", 2 * electric * (1 / 0.95 - 1)),
            ("Cell current at cutoff", 2 * electric / 0.95 / (12 * 3.2)),
        ):
            self.assertAlmostEqual(v(step), expected, places=9, msg=step)
        self.assertAlmostEqual(
            v("Bay heat at cutoff"),
            12 * v("Cell current at cutoff") ** 2 * 0.12 + v("Controller loss"),
            places=9,
        )

    def test_motors_on_the_same_total_disk_area_differ_only_by_their_scale(self):
        """Two propellers of D/√2 have the disk area of one of D: the same J·CT/CP, so the same shaft power in all."""
        one = chain(EnduranceCase(), 15.0).value
        two = chain(EnduranceCase(motors=2, propeller_diameter_m=0.3 / sqrt(2)), 15.0).value
        self.assertAlmostEqual(two("Advance ratio"), one("Advance ratio"), places=12)
        self.assertAlmostEqual(2 * two("Shaft power"), one("Shaft power"), places=9)

    def test_the_sources_say_which_steps_are_for_one_motor(self):
        source = {step.name: step.source for step in chain(EnduranceCase(motors=2), 15.0).steps}
        self.assertEqual(
            source["Thrust"],
            "Level flight: T = D, profile + induced + parasite, shared by 2 propellers",
        )
        self.assertIn("Root of T / 2 = ", source["Advance ratio"])
        for step in ("Shaft power", "Shaft torque", "Motor input power"):
            self.assertTrue(source[step].endswith(", for one of 2 motors"), step)
        self.assertEqual(
            source["Pack power"], "2 × motor input power / controller efficiency 0.95 assumed"
        )
        self.assertEqual(source["Controller loss"], "Pack power − 2 × motor input power")
        fitted = chain(EnduranceCase(motors=2, motor_fit=stand_fit()), 15.0)
        self.assertTrue(
            fitted.step("Pack power").source.startswith(
                "2 × motor input power, controller efficiency 1"
            )
        )
        self.assertFalse(
            [
                step.name
                for step in chain(EnduranceCase(), 15.0).steps
                if " motors" in step.source
                or " × motor" in step.source
                or "propellers" in step.source
            ]
        )

    def test_the_number_of_motors_is_checked_and_exported(self):
        for motors in (0, -1, 1.5, 2.0, endurance.MAX_MOTORS + 1, float("nan"), "2", None):
            with (
                self.subTest(motors=motors),
                self.assertRaisesRegex(ValueError, "whole number from 1 to 8") as caught,
            ):
                chain(EnduranceCase(motors=motors), 15.0)
            self.assertNotIsInstance(caught.exception, Refused)
        with self.assertRaisesRegex(
            Refused, r"^[^.]+\.0 m/s, 0\.29 N .*, for each of 8 propellers\. The data are not ex"
        ):
            chain(EnduranceCase(motors=8), 15.0)
        apc = EnduranceCase(
            motors=4,
            propeller=endurance.apc_reference_propeller(),
            propeller_diameter_m=0.3048,
            parallel_cells=8,
        )
        self.assertIn(
            "shaft-speed range, for each of 4 propellers.", endurance_panel.evaluated(sweep(apc))
        )
        with self.assertRaisesRegex(Refused, r"requires its 0\.3048 m diameter\.$"):
            chain(replace(apc, propeller_diameter_m=0.25), 15.0)
        case = EnduranceCase(motors=2)
        rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [15.0])).splitlines()))
        self.assertEqual((rows[0]["motors_count"], list(rows[0])[-1]), ("2", "motors_count"))


class EnduranceCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.endurance

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def column(self, title):
        table = self.card.table
        index = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())].index(
            title
        )
        return [table.item(row, index).text() for row in range(table.rowCount())]

    def test_card_builds_updates_and_exports(self):
        card = self.card
        self.assertIsNotNone(card.result)
        self.assertEqual(card.propeller_choice.currentText(), endurance.ApcPropeller.name)
        self.assertAlmostEqual(card.chain.endurance_min, 114.4620989016, places=8)
        self.assertIn("20.5", card.limits_note.text())
        self.assertIn("Best endurance 114.5 min at 11.5 m/s", card.summary.text())
        self.assertEqual(card.chain_speed.value(), card.result.best_endurance_speed_m_s)
        self.assertEqual(set(self.column("Basis")), {"measured", "model", "assumed"})
        self.assertIn("Endurance", self.column("Step"))
        self.assertNotIn("SHA-256", " ".join(self.column("Source")))
        whole = card.chain.step("Thrust coefficient").source
        self.assertIn("profile SHA-256", whole)
        row = self.column("Step").index("Thrust coefficient")
        source = card.table.item(row, card.table.columnCount() - 1)
        self.assertEqual(source.toolTip(), whole)
        self.assertTrue(whole.startswith(source.text()) and source.text().endswith("0.789"))
        self.assertIn(endurance.apc_reference_propeller().sha256[:12], card.propeller_note.text())
        card.chain_speed.setValue(15.0)
        endurance_before = card.chain.endurance_min
        self.panel.inputs["mass_kg"].setValue(4.0)  # a wing input the card reads
        heavy = card.chain.endurance_min
        self.assertLess(heavy, endurance_before)
        self.panel.inputs["speed_m_s"].setValue(
            20.0
        )  # the wing study's own speed does not touch the card
        self.assertEqual(card.chain.speed_m_s, 15.0)
        card.inputs["parallel_cells"].setValue(4)
        self.assertGreater(card.chain.endurance_min, heavy)
        card.inputs["motors"].setValue(2)
        self.assertEqual(card.case().motors, 2)
        self.assertIn(
            "2 × motor input power / controller efficiency 0.95 assumed", self.column("Source")
        )
        card.inputs["motors"].setValue(1)
        card.chain_speed.setValue(40.0)
        self.assertIsNone(card.chain)
        self.assertIn("outside", card.status.text())
        self.assertEqual(card.table.rowCount(), 0)
        card.chart.grab()
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "endurance.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                card.export.click()
            rows = list(csv.reader(target.read_text(encoding="utf-8").splitlines()))
        self.assertEqual(len(rows), 1 + len(endurance.SWEEP_SPEEDS_M_S))
        self.assertIn("endurance_min", rows[0])
        self.assertIn("mass_kg", rows[0])
        self.assertIn("4.0", rows[1][rows[0].index("mass_kg")])

    def export_aircraft(self, target=""):
        """Press Export JSBSim aircraft… and answer its file dialog, with "" for Cancel. Returns the dialog's mock."""
        answer = patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), ""))
        with answer as dialog:
            self.card.aircraft_export.click()
        return dialog

    def test_the_design_on_screen_is_exported_as_a_jsbsim_aircraft(self):
        card = self.card
        self.panel.inputs["mass_kg"].setValue(3.2)
        card.inputs["parasite_drag_area_m2"].setValue(0.007)
        card.chain_speed.setValue(14.0)
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "my aircraft.zip"
            self.export_aircraft(target).assert_called_once()
            written = target.read_bytes()
            experiment = Path(directory) / "experiment.aero"
            aero_experiment.save(experiment, self.panel.experiment.data())
            saved = jsbsim_airframe.load_design(experiment)
        self.assertEqual(written, jsbsim_airframe.bundle(jsbsim_airframe.Design(card.case(), 14.0)))
        # The saved experiment of the same screen gives the same aircraft, apart from its own hash
        self.assertEqual(written, jsbsim_airframe.bundle(replace(saved, experiment_sha256=None)))
        for token in ("Saved my aircraft.zip", "14.0 m/s", "tail", "inertia", "assumed"):
            self.assertIn(token, card.status.text())

    def test_a_design_that_jsbsim_cannot_fly_is_refused_before_a_file_is_chosen(self):
        card = self.card
        card.chain_speed.setValue(15.0)
        card.inputs["motors"].setValue(2)
        self.assertIsNotNone(card.chain)  # the chain flies two motors; the aircraft has one
        self.export_aircraft("unused.zip").assert_not_called()
        self.assertIn("one motor", card.status.text())
        card.inputs["motors"].setValue(1)
        card.chain_speed.setValue(40.0)
        self.export_aircraft("unused.zip").assert_not_called()
        self.assertIn("Not exported to JSBSim", card.status.text())
        self.assertIn("40.0 m/s", card.status.text())

    def test_a_cancelled_aircraft_export_changes_nothing_and_a_failed_one_says_so(self):
        card = self.card
        before = card.status.text()
        self.export_aircraft().assert_called_once()
        self.assertEqual(card.status.text(), before)
        with tempfile.TemporaryDirectory() as directory:
            self.export_aircraft(Path(directory) / "missing folder" / "aircraft.zip")
            self.assertEqual(list(Path(directory).iterdir()), [])
        self.assertIn("could not be saved", card.status.text())

    def test_the_aircraft_export_names_its_guide(self):
        title = next(name for name, file in GUIDES.items() if file == "jsbsim-airframe.md")
        self.assertIn(title, self.card.aircraft_export.toolTip())

    def test_loading_a_propeller_file(self):
        card = self.card
        card.propeller_choice.setCurrentIndex(0)
        with tempfile.TemporaryDirectory() as directory:
            broken = Path(directory) / "broken.txt"
            broken.write_bytes(HEADER + b"0.2 0.1 0.05\n")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(broken), "")):
                card.load_propeller.click()
            self.assertIn("broken.txt, line 2", card.status.text())
            self.assertEqual(card.propeller_choice.currentIndex(), 0)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), "")):
            card.load_propeller.click()
        self.assertEqual(card.propeller_choice.currentText(), EXAMPLE.name)
        self.assertEqual(card.chain.step("Advance ratio").basis, "measured")
        card.propeller_choice.setCurrentIndex(0)
        self.assertEqual(card.chain.step("Advance ratio").basis, "assumed")

    def test_selecting_measured_apc_sets_its_diameter_and_restores_the_generic_setting(self):
        card = self.card
        card.propeller_choice.setCurrentIndex(0)
        diameter = card.inputs["propeller_diameter_m"]
        diameter.setValue(0.321)
        card.propeller_choice.setCurrentText(endurance.ApcPropeller.name)
        self.assertEqual(diameter.value(), 0.3048)
        self.assertFalse(diameter.isEnabled())
        self.assertEqual(card.chain.step("Thrust coefficient").basis, "measured")
        card.propeller_choice.setCurrentIndex(0)
        self.assertTrue(diameter.isEnabled())
        self.assertEqual(diameter.value(), 0.321)

    def test_card_does_not_widen_the_page(self):
        # Relative, as for the Survey flight page: Windows styles widen every control, so no fixed width holds.
        content = self.panel.findChild(QScrollArea).widget()

        def narrowest():
            self.app.processEvents()
            return content.minimumSizeHint().width()

        with_card = narrowest()
        self.card.hide()
        without_card = narrowest()
        self.card.show()
        self.assertLessEqual(with_card, without_card)


class ThrustStandTests(unittest.TestCase):
    """Roadmap 4.1 with 3.2: the motor and the static propeller point fitted to a thrust-stand file."""

    def test_the_sample_is_the_documented_synthetic_sweep(self):
        rows = list(csv.reader(STAND_SWEEP.read_text(encoding="utf-8").splitlines()))
        self.assertIn("synthetic, not measured", rows[1][-1])
        for row, model in zip(rows[1:], stand_sweep(), strict=True):
            for text, expected, sigma, decimals in zip(
                row[2:7], model, STAND_NOISE, STAND_DECIMALS
            ):
                self.assertLess(abs(float(text) - expected), 5 * sigma + 0.5 * 10.0**-decimals)

    def test_the_fit_recovers_the_constants_the_sample_was_made_from(self):
        fit = stand_fit()
        true = STAND_TRUE
        self.assertEqual(
            (fit.source_name, fit.sha256),
            (STAND_SWEEP.name, hashlib.sha256(STAND_SWEEP.read_bytes()).hexdigest()),
        )
        self.assertEqual(fit.rows, 19)
        self.assertEqual(
            fit.columns,
            (
                "Thrust (kgf)",
                "Torque (N·m)",
                "Motor Optical Speed (RPM)",
                "Voltage (V)",
                "Current (A)",
            ),
        )
        self.assertLess(abs(fit.kv_rpm_per_v / true["kv"] - 1), 0.01)
        self.assertLess(abs(fit.resistance_ohm / true["rm"] - 1), 0.10)
        self.assertLess(
            abs(fit.no_load_current_a - true["i0"]), 0.15
        )  # the least certain: docs/endurance.md
        self.assertLess(abs(fit.static_thrust_coefficient / true["ct0"] - 1), 0.01)
        self.assertLess(abs(fit.static_power_coefficient / true["cp0"] - 1), 0.01)
        self.assertAlmostEqual(fit.density_kg_m3, 1.2250, places=4)  # ISA sea level by default
        self.assertEqual(
            (fit.temperature_c, fit.pressure_pa, fit.diameter_m), (15.0, 101325.0, 0.30)
        )
        self.assertLess(fit.voltage_residual_v, 3 * STAND_NOISE[2] + 0.02)
        self.assertLess(fit.current_residual_a, 3 * STAND_NOISE[3] + 0.05)
        self.assertGreater(fit.thrust_residual_n, 0)
        self.assertGreater(fit.torque_residual_n_m, 0)
        low, high = fit.current_range_a
        self.assertTrue(2.5 < low < 3.5 and 27 < high < 30, fit.current_range_a)
        low, high = fit.speed_range_rpm
        self.assertTrue(2000 < low < 2200 and 7100 < high < 7400, fit.speed_range_rpm)
        self.assertEqual(fit.warnings, ())
        thin = stand_fit(temperature_c=35.0, pressure_pa=95000.0)  # rho = p / (R T)
        self.assertAlmostEqual(thin.density_kg_m3, 95000.0 / (287.05287 * 308.15), places=12)
        self.assertAlmostEqual(
            thin.static_thrust_coefficient * thin.density_kg_m3,
            fit.static_thrust_coefficient * fit.density_kg_m3,
            places=12,
        )
        self.assertEqual(thin.kv_rpm_per_v, fit.kv_rpm_per_v)
        wide = stand_fit(diameter_m=0.33)  # CT0 scales as 1/D^4 and CP0 as 1/D^5
        self.assertAlmostEqual(
            wide.static_thrust_coefficient * 0.33**4,
            fit.static_thrust_coefficient * 0.30**4,
            places=12,
        )
        self.assertAlmostEqual(
            wide.static_power_coefficient * 0.33**5,
            fit.static_power_coefficient * 0.30**5,
            places=12,
        )

    def test_refusals_name_the_problem(self):
        missing = measured_import.read_csv(
            b"Time (s),Thrust (N),Voltage (V),Current (A)\n0,1,10,2\n1,2,11,3\n", "partial.csv"
        )
        with self.assertRaises(ValueError) as caught:
            endurance.fit_thrust_stand(missing, 0.30)
        self.assertIn("partial.csv", str(caught.exception))
        self.assertIn("torque (N·m) and rpm", str(caught.exception))
        # A throttle ramp at a constant supply: the voltage column is not the motor's, and the fit says so.
        ramp = measured_import.import_file(ROOT / "examples" / "measured" / "thrust-stand.csv")
        with self.assertRaisesRegex(ValueError, "full throttle"):
            endurance.fit_thrust_stand(ramp, 0.30)
        for changes, message in (
            ({"diameter_m": 0.0}, "diameter"),
            ({"temperature_c": 90.0}, "temperature"),
            ({"pressure_pa": 5000.0}, "pressure"),
        ):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                stand_fit(**changes)
        few = measured_import.read_csv(
            b"Time (s),Thrust (N),Torque (N.m),RPM (rpm),Voltage (V),Current (A)\n0,0,0,0,10,0.1\n1,1,0.01,3000,8,3\n",
            "few.csv",
        )
        with self.assertRaisesRegex(ValueError, "at least three"):
            endurance.fit_thrust_stand(few, 0.30)

    def test_the_chain_uses_the_fitted_motor_and_scaled_propeller(self):
        fit = stand_fit()
        propeller = fit.propeller()
        self.assertEqual(propeller.name, "Generic propeller (assumed shape, measured static point)")
        self.assertEqual((propeller.basis, propeller.sha256), ("assumed", fit.sha256))
        self.assertEqual(
            (propeller.static_thrust_coefficient, propeller.static_power_coefficient),
            (fit.static_thrust_coefficient, fit.static_power_coefficient),
        )
        self.assertIn("assumed shape, measured static point", propeller.label)
        # The pitch is scaled so that the generic peak efficiency stays: J0' = 0.85 (0.11/0.06) / (CT0/CP0).
        scale = (0.11 / 0.06) / (fit.static_thrust_coefficient / fit.static_power_coefficient)
        self.assertAlmostEqual(propeller.zero_thrust_advance_ratio, 0.85 * scale, places=12)
        self.assertEqual(len(propeller.advance_ratio_range), 2)
        for scaled, generic in zip(propeller.advance_ratio_range, (0.10, 0.80)):
            self.assertAlmostEqual(scaled, generic * scale, places=12)
        self.assertIn(f"J/{0.85 * scale:.4g}", propeller.label)
        self.assertIn("pitch", propeller.label)

        def peak(prop):
            return max(
                j * prop.coefficients(j)[0] / prop.coefficients(j)[1]
                for j in np.linspace(*prop.advance_ratio_range, 2001)
            )

        self.assertAlmostEqual(peak(propeller), peak(endurance.GENERIC_PROPELLER), places=9)
        self.assertAlmostEqual(peak(endurance.GENERIC_PROPELLER), 0.742, places=3)
        case = EnduranceCase(motor_fit=fit, propeller=propeller)
        result = chain(case, 15.0)
        v = result.value
        for name in ("Motor current", "Motor voltage"):
            step = result.step(name)
            self.assertEqual(step.basis, "measured")
            self.assertIn(STAND_SWEEP.name, step.source)
            self.assertIn(fit.sha256[:12], step.source)
        expected = motor_point(
            v("Shaft torque"),
            v("Propeller speed"),
            fit.kv_rpm_per_v,
            fit.no_load_current_a,
            fit.resistance_ohm,
        )
        self.assertAlmostEqual(v("Motor current"), expected.current_a, places=12)
        self.assertAlmostEqual(v("Motor voltage"), expected.voltage_v, places=12)
        j = v("Advance ratio")
        self.assertAlmostEqual(
            v("Thrust coefficient"),
            fit.static_thrust_coefficient * (1 - (j / (0.85 * scale)) ** 2),
            places=12,
        )
        self.assertEqual(result.step("Thrust coefficient").basis, "assumed")
        self.assertIn(
            "assumed shape, measured static point", result.step("Thrust coefficient").source
        )
        self.assertEqual(result.warnings, ())  # inside the fitted currents and rpm
        narrow = chain(replace(case, motor_fit=replace(fit, current_range_a=(20.0, 28.0))), 15.0)
        self.assertTrue(
            any("outside the thrust-stand fit" in w for w in narrow.warnings), narrow.warnings
        )
        resized = chain(replace(case, propeller_diameter_m=0.35), 15.0)
        self.assertTrue(
            any("measured at D 0.300 m" in w for w in resized.warnings), resized.warnings
        )
        table = read_uiuc_propeller(
            EXAMPLE.read_bytes(), EXAMPLE.name
        )  # a loaded table stays as it is
        with_table = chain(EnduranceCase(motor_fit=fit, propeller=table), 15.0)
        self.assertEqual(with_table.step("Advance ratio").basis, "measured")
        self.assertEqual(with_table.step("Motor current").basis, "measured")
        rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [15.0])).splitlines()))
        self.assertEqual(
            (rows[0]["motor_basis"], rows[0]["motor_fit_file"], rows[0]["motor_fit_sha256"]),
            ("measured", STAND_SWEEP.name, fit.sha256),
        )
        self.assertEqual(float(rows[0]["motor_kv_rpm_per_v"]), fit.kv_rpm_per_v)
        self.assertEqual(rows[0]["propeller_sha256"], fit.sha256)
        self.assertEqual(
            float(rows[0]["propeller_static_thrust_coefficient"]), fit.static_thrust_coefficient
        )
        self.assertEqual(rows[0]["motor_current_a_basis"], "measured")
        default = list(
            csv.DictReader(
                endurance.sweep_csv(EnduranceCase(), sweep(EnduranceCase(), [15.0])).splitlines()
            )
        )
        self.assertEqual((default[0]["motor_basis"], default[0]["motor_fit_file"]), ("assumed", ""))

    def test_a_fit_counts_the_controller_losses_once(self):
        # The fit's V and I are the stand's supply readings, so the fitted Rm and I0 hold the controller's losses.
        fit = stand_fit()
        case = EnduranceCase(motor_fit=fit, propeller=fit.propeller())
        result = chain(case, 15.0)
        v = result.value
        self.assertEqual(v("Pack power"), v("Motor input power"))
        self.assertEqual(v("Controller loss"), 0.0)
        self.assertIn("inside the fitted Rm and I0", result.step("Pack power").source)
        loss = result.step("Controller loss")  # 0 W is not a measured or ideal controller
        self.assertEqual((loss.value, loss.unit, loss.basis), (0.0, "W", "model"))
        self.assertIn("0 W means not separated", loss.source)
        self.assertIn("inside the fitted Rm and I0", loss.source)
        self.assertAlmostEqual(
            v("Bay heat at cutoff"),
            12 * v("Cell current at cutoff") ** 2 * endurance.CELL_RESISTANCE_OHM,
            places=12,
        )
        self.assertIn("motor's fitted losses", result.step("Bay heat at cutoff").source)
        self.assertEqual(
            chain(replace(case, controller_efficiency=0.8), 15.0), result
        )  # the input is not used
        rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [15.0])).splitlines()))
        self.assertEqual(float(rows[0]["controller_efficiency_fraction"]), 1.0)
        self.assertAlmostEqual(
            float(rows[0]["propeller_zero_thrust_advance_ratio"]),
            case.propeller.zero_thrust_advance_ratio,
            places=12,
        )
        assumed = chain(EnduranceCase(), 15.0)
        self.assertAlmostEqual(
            assumed.value("Controller loss"), assumed.value("Pack power") * 0.05, places=9
        )

    def test_the_fitted_case_matches_the_worked_example_in_the_guide(self):
        fit = stand_fit()
        result = sweep(EnduranceCase(motor_fit=fit, propeller=fit.propeller()))
        chains = {p.speed_m_s: p.chain for p in result.points if p.chain is not None}
        self.assertEqual((min(chains), max(chains)), (11.5, 20.5))
        self.assertEqual(
            (result.best_endurance_speed_m_s, result.best_range_speed_m_s), (11.5, 11.5)
        )
        self.assertFalse(
            [speed for speed, flown in chains.items() if flown.warnings]
        )  # inside the fitted range
        at15, best = chains[15.0], chains[11.5]
        quoted = [
            f"{at15.value('Motor current'):.3f} A at {at15.value('Propeller speed'):,.0f} rpm",
            f"J {at15.value('Advance ratio'):.3f}",
            f"efficiency is {at15.value('Propeller efficiency'):.3f}",
            f"lasts {at15.endurance_min:.1f} min against 79.0 min",
            f"best endurance is {best.endurance_min:.1f} min at 11.5 m/s",
            f"best range {best.range_km:.1f} km at 11.5 m/s",
            f"J0 is {fit.propeller().zero_thrust_advance_ratio:.3f}",
        ]
        self.assertEqual(
            quoted,
            [
                "9.625 A at 5,186 rpm",
                "J 0.578",
                "efficiency is 0.570",
                "lasts 70.7 min against 79.0 min",
                "best endurance is 110.0 min at 11.5 m/s",
                "best range 75.9 km at 11.5 m/s",
                "J0 is 0.679",
            ],
        )
        guide = (ROOT / "docs" / "endurance.md").read_text(encoding="utf-8")
        for text in quoted:
            self.assertIn(text, guide)


class ThrustStandCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.endurance
        self.card.propeller_choice.setCurrentIndex(0)
        self.card.chain_speed.setValue(15.0)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def fit(self, path):
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
            patch.object(endurance_panel.ThrustStandDialog, "exec", return_value=QDialog.Accepted),
        ):
            self.card.fit_stand.click()

    def test_fit_and_clear(self):
        card = self.card
        before = card.chain.endurance_min
        self.assertTrue(card.clear_fit.isHidden())  # nothing to clear yet
        self.fit(ROOT / "examples" / "measured" / "bench-discharge.csv")  # no thrust, torque or rpm
        self.assertIn("thrust (N), torque (N·m) and rpm", card.status.text())
        self.assertIsNone(card.motor_fit)
        self.fit(STAND_SWEEP)
        fit = card.motor_fit
        self.assertIsNotNone(fit)
        self.assertEqual(
            (fit.diameter_m, fit.temperature_c, fit.pressure_pa), (0.30, 15.0, 101325.0)
        )
        self.assertEqual(
            card.propeller_choice.currentText(),
            "Generic propeller (assumed shape, measured static point)",
        )
        self.assertEqual(card.chain.step("Motor current").basis, "measured")
        self.assertFalse(card.clear_fit.isHidden())
        self.assertFalse(card.inputs["motor_kv_rpm_per_v"].isEnabled())
        self.assertEqual(card.inputs["motor_kv_rpm_per_v"].value(), round(fit.kv_rpm_per_v))
        controller = card.inputs[
            "controller_efficiency"
        ]  # the fitted Rm and I0 hold the controller's losses
        self.assertFalse(controller.isEnabled())
        self.assertEqual(controller.value(), 1.0)
        self.assertIn("inside the fitted Rm and I0", controller.toolTip())
        self.assertEqual(card.chain.value("Controller loss"), 0.0)
        self.assertTrue(card.fit_note.isVisibleTo(card))
        self.assertIn("Kv", card.fit_note.text())
        self.assertNotEqual(card.chain.endurance_min, before)
        card.clear_fit.click()
        self.assertIsNone(card.motor_fit)
        self.assertEqual(card.propeller_choice.count(), 2)
        self.assertTrue(card.inputs["motor_kv_rpm_per_v"].isEnabled())
        self.assertEqual(card.inputs["motor_kv_rpm_per_v"].value(), 700)
        self.assertTrue(controller.isEnabled())
        self.assertEqual(controller.value(), 0.95)
        self.assertNotIn("fitted", controller.toolTip())
        self.assertEqual(card.chain.step("Motor current").basis, "assumed")
        self.assertEqual(card.chain.endurance_min, before)
        self.assertFalse(card.fit_note.isVisibleTo(card))

    def test_a_loaded_table_stays_selected(self):
        card = self.card
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), "")):
            card.load_propeller.click()
        self.fit(STAND_SWEEP)
        self.assertEqual(card.propeller_choice.currentText(), EXAMPLE.name)
        self.assertEqual(card.chain.step("Advance ratio").basis, "measured")
        self.assertEqual(card.chain.step("Motor current").basis, "measured")
        self.assertIn("changes only the motor", card.fit_note.text())

    def test_the_dialog_defaults_to_isa_sea_level_and_the_card_diameter(self):
        dialog = endurance_panel.ThrustStandDialog(0.32)
        self.assertEqual(dialog.values(), (0.32, 15.0, 101325.0))
        dialog.deleteLater()


if __name__ == "__main__":
    unittest.main()
