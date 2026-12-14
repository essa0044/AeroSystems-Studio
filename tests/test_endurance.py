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

from PySide6.QtWidgets import QApplication, QFileDialog, QScrollArea

from aerostudio import endurance, polar_import
from aerostudio.aero_lab import G, WingCase, atmosphere, solve
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.endurance import (
    CellCurve, EnduranceCase, Refused, bay_temperature_c, chain, constant_power_discharge, controller_point,
    corrected_cell_voltage_v, drag, motor_point, propeller_point, read_uiuc_propeller, sweep,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "propellers" / "synthetic-12x8-uiuc-format.txt"
XFOIL_SAMPLE = ROOT / "examples" / "design-tools" / "e387-xfoil-polar-sample.txt"
HEADER = b"   J       CT       CP       eta\n"
ROWS = (b"0.2000   0.1000   0.0500   0.4000\n"
        b"0.4000   0.0800   0.0450   0.7111\n"
        b"0.6000   0.0400   0.0350   0.6857\n")


def flat_curve(voltage_v=3.7, charge_ah=2.0):
    return CellCurve("flat", np.array([0.0, charge_ah]), np.array([voltage_v, voltage_v]), "")


class DragTests(unittest.TestCase):
    def test_drag_is_the_wing_solve_plus_an_assumed_parasite_area(self):
        wing = WingCase()
        result = drag(wing, 15.0, 0.006)
        solved = solve(replace(wing, speed_m_s=15.0, balance_lift=True))
        rho = atmosphere(0).density_kg_m3
        q = .5 * rho * 15.0**2
        lift_coefficient = 3.5 * G / (q * .40)
        self.assertAlmostEqual(result.profile_drag_n, solved.profile_drag_n, places=12)
        self.assertAlmostEqual(result.induced_drag_n, q * .40 * lift_coefficient**2 / (pi * .85 * 10), places=7)
        self.assertAlmostEqual(result.parasite_drag_n, q * .006, places=12)
        self.assertAlmostEqual(result.total_drag_n,
                               result.profile_drag_n + result.induced_drag_n + result.parasite_drag_n, places=12)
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


class PropellerTests(unittest.TestCase):
    def test_generic_propeller_follows_its_documented_formula(self):
        ct, cp = endurance.GENERIC_PROPELLER.coefficients(0.5)
        self.assertAlmostEqual(ct, 0.11 * (1 - (0.5 / 0.85)**2), places=12)
        self.assertAlmostEqual(cp, 0.06 * (1 - 0.5 * (0.5 / 0.85)**2), places=12)
        self.assertEqual(endurance.GENERIC_PROPELLER.advance_ratio_range, (0.10, 0.80))
        self.assertEqual(endurance.GENERIC_PROPELLER.basis, "assumed")

    def test_rpm_solve_matches_the_closed_form_for_the_generic_propeller(self):
        rho, speed, diameter, thrust = 1.225, 15.0, 0.30, 2.0
        # CT(J)/J^2 = T/(rho V^2 D^2) with CT = CT0 (1 - J^2/J0^2) gives J^2 = CT0 / (c + CT0/J0^2).
        c = thrust / (rho * speed**2 * diameter**2)
        j = sqrt(0.11 / (c + 0.11 / 0.85**2))
        n = speed / (j * diameter)
        ct, cp = 0.11 * (1 - (j / 0.85)**2), 0.06 * (1 - 0.5 * (j / 0.85)**2)
        point = propeller_point(endurance.GENERIC_PROPELLER, thrust, speed, diameter, rho)
        self.assertAlmostEqual(point.advance_ratio, j, places=9)
        self.assertAlmostEqual(point.speed_rpm, 60 * n, places=5)
        self.assertAlmostEqual(rho * (point.speed_rpm / 60)**2 * diameter**4 * point.thrust_coefficient, thrust, places=9)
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
        ct, cp = table.coefficients(0.3)
        self.assertAlmostEqual(ct, 0.09, places=12)
        self.assertAlmostEqual(cp, 0.0475, places=12)
        # At 10 m/s the table gives 27.56 N at J 0.2 and 1.225 N at J 0.6, so 2 N lies inside it.
        point = propeller_point(table, 2.0, 10.0, 0.30, 1.225)
        self.assertTrue(0.4 <= point.advance_ratio <= 0.6)
        n = point.speed_rpm / 60
        self.assertAlmostEqual(1.225 * n**2 * 0.30**4 * table.coefficients(point.advance_ratio)[0], 2.0, places=9)
        for thrust, words in ((1.0, "above"), (30.0, "below")):  # 1 N needs J beyond 0.6; 30 N, J below 0.2
            with self.subTest(thrust=thrust), self.assertRaises(Refused) as caught:
                propeller_point(table, thrust, 10.0, 0.30, 1.225)
            self.assertIn(words, str(caught.exception))


class ReaderTests(unittest.TestCase):
    def test_reads_uiuc_columns_with_comments_blank_lines_and_crlf(self):
        raw = b"# not measured\n\n" + HEADER + ROWS
        table = read_uiuc_propeller(raw, "table.txt")
        self.assertEqual(table.advance_ratio, (0.2, 0.4, 0.6))
        self.assertEqual(table.thrust_coefficient, (0.1, 0.08, 0.04))
        self.assertEqual(table.power_coefficient, (0.05, 0.045, 0.035))
        self.assertEqual(table.sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(table.basis, "measured")
        self.assertEqual(read_uiuc_propeller(raw.replace(b"\n", b"\r\n"), "t").advance_ratio, table.advance_ratio)

    def test_refusals_name_the_line(self):
        cases = (
            (b"", "no 'J CT CP eta' header"),
            (b"RPM CT CP\n5000 0.1 0.05\n", "line 1: expected the header 'J CT CP eta'"),
            (HEADER + b"0.2 0.1 0.05\n", "line 2: expected 4 columns"),
            (HEADER + b"0.2 0.1 abc 0.4\n", "line 2: 'abc' is not a number"),
            (HEADER + b"0.2 0.1 nan 0.4\n", "line 2: 'nan' is not a number"),
            (HEADER + b"-0.2 0.1 0.05 -0.4\n", "line 2: the advance ratio J must not be negative"),
            (HEADER + b"0.4 0.08 0.045 0.7111\n0.2 0.1 0.05 0.4\n", "line 3: J 0.2 does not increase"),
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
        self.assertAlmostEqual(point.efficiency, 0.10 * 2 * pi * 5000 / 60 / (voltage * current), places=12)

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

    def test_constant_power_on_a_flat_curve_lasts_energy_over_power(self):
        result = constant_power_discharge(50.0, 4, 2, flat_curve(), resistance_ohm=0.0)
        self.assertAlmostEqual(result.endurance_s, 4 * 2 * 3.7 * 2.0 / 50.0 * 3600, places=6)
        self.assertAlmostEqual(result.pack_energy_wh, 4 * 2 * 3.7 * 2.0, places=9)
        self.assertFalse(result.cutoff_reached)
        np.testing.assert_allclose(result.cell_current_a, 50.0 / (8 * 3.7))

    def test_no_correction_at_exactly_one_ampere(self):
        self.assertEqual(corrected_cell_voltage_v(3.9, 1.0, 0.08), 3.9)
        self.assertAlmostEqual(corrected_cell_voltage_v(3.9, 2.5, 0.08), 3.9 - 1.5 * 0.08, places=12)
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
        np.testing.assert_allclose(result.cell_voltage_v, measured - (current - 1.0) * 0.08, rtol=0, atol=1e-12)
        # dt = dq / I: the time is the charge integrated over the current, sample by sample.
        np.testing.assert_allclose(np.diff(result.time_s),
                                   np.diff(result.charge_ah) * 3600 * (1 / current[1:] + 1 / current[:-1]) / 2,
                                   rtol=1e-3)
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
        self.assertAlmostEqual(v("Thrust"), v("Wing profile drag") + v("Induced drag") + v("Parasite drag"), places=12)
        self.assertAlmostEqual(v("Power required"), v("Thrust") * 15.0, places=12)
        self.assertAlmostEqual(v("Advance ratio"), 15.0 / (n * diameter), places=12)
        self.assertAlmostEqual(rho * n**2 * diameter**4 * v("Thrust coefficient"), v("Thrust"), places=9)
        self.assertAlmostEqual(v("Shaft power"), rho * n**3 * diameter**5 * v("Power coefficient"), places=9)
        self.assertAlmostEqual(v("Propeller efficiency"), v("Power required") / v("Shaft power"), places=9)
        kt = 60 / (2 * pi * case.motor_kv_rpm_per_v)
        self.assertAlmostEqual(v("Motor current"), v("Shaft torque") / kt + case.motor_no_load_current_a, places=9)
        self.assertAlmostEqual(v("Motor voltage"), 2 * pi * n * kt + v("Motor current") * case.motor_resistance_ohm,
                               places=9)
        self.assertAlmostEqual(v("Motor efficiency"), v("Shaft power") / v("Motor input power"), places=12)
        self.assertAlmostEqual(v("Controller duty at cutoff"), v("Motor voltage") / (4 * 3.2), places=12)
        self.assertAlmostEqual(v("Pack power"), v("Motor input power") / case.controller_efficiency, places=12)
        self.assertAlmostEqual(v("Controller loss"), v("Pack power") - v("Motor input power"), places=12)
        self.assertAlmostEqual(v("Cell current at cutoff"), v("Pack power") / (cells * 3.2), places=12)
        self.assertGreater(v("Cell current at cutoff"), v("Cell current at start"))
        self.assertAlmostEqual(v("Range"), 15.0 * v("Endurance") * 60 / 1000, places=12)
        self.assertAlmostEqual(v("Ambient temperature"), 15.0, places=9)
        self.assertAlmostEqual(v("Bay heat at cutoff"),
                               cells * v("Cell current at cutoff")**2 * 0.08 + v("Controller loss"), places=12)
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
        expected = {"Wing profile drag": "measured", "Induced drag": "model", "Parasite drag": "assumed",
                    "Advance ratio": "assumed", "Motor current": "assumed", "Pack power": "assumed",
                    "Endurance": "measured", "Peak bay temperature": "assumed", "Air density": "model"}
        self.assertEqual({name: basis[name] for name in expected}, expected)
        self.assertIn("E387", result.step("Wing profile drag").source)
        self.assertIn("lifting line", result.step("Induced drag").source)
        for name in ("Endurance", "Cell current at start", "Cell current at cutoff"):
            self.assertIn("measured at 1.00 A, corrected by an assumed resistance", result.step(name).source)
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
        light = EnduranceCase(wing=WingCase(area_m2=.16, mass_kg=1.2), parasite_drag_area_m2=0.0)
        for case in (EnduranceCase(), light):
            result = sweep(case, speeds)
            flown = [p for p in result.points if p.chain is not None]
            with self.subTest(case=case.wing):
                least_pack_power = min(flown, key=lambda p: p.chain.value("Pack power")).speed_m_s
                self.assertEqual(result.best_endurance_speed_m_s, least_pack_power)
                self.assertGreater(result.best_range_speed_m_s, result.best_endurance_speed_m_s)
                best = max(flown, key=lambda p: p.chain.range_km)
                self.assertEqual(result.best_range_speed_m_s, best.speed_m_s)
                for point in flown:  # pack power = power required / (propeller x motor x controller efficiency)
                    v = point.chain.value
                    self.assertAlmostEqual(
                        v("Pack power") * v("Propeller efficiency") * v("Motor efficiency") * case.controller_efficiency,
                        v("Power required"), places=9)
        # The light wing needs the least aerodynamic power near 16 m/s, where its power required is flat. Its 0.30 m
        # propeller is lightly loaded there and runs towards its zero-thrust advance ratio, so the propeller efficiency
        # falls faster with speed than the power required: the battery lasts longest at the slowest speed in the data.
        chains = {p.speed_m_s: p.chain for p in sweep(light, speeds).points if p.chain is not None}
        least_power = min(chains, key=lambda speed: chains[speed].value("Power required"))
        best = sweep(light, speeds).best_endurance_speed_m_s
        self.assertGreaterEqual(least_power - best, 4.0)
        self.assertEqual(best, min(chains))
        self.assertLess(chains[best].value("Power required"), 1.15 * chains[least_power].value("Power required"))
        self.assertGreater(chains[best].value("Propeller efficiency"),
                           1.5 * chains[least_power].value("Propeller efficiency"))

    def test_the_default_case_matches_the_worked_example_in_the_guide(self):
        result = sweep(EnduranceCase())
        chains = {p.speed_m_s: p.chain for p in result.points if p.chain is not None}
        self.assertEqual((min(chains), max(chains)), (11.5, 21.5))
        self.assertEqual((result.best_endurance_speed_m_s, result.best_range_speed_m_s), (11.5, 12.0))
        guide = (ROOT / "docs" / "endurance.md").read_text(encoding="utf-8")
        quoted = [f"{chains[11.5].endurance_min:.1f} min", f"{chains[12.0].range_km:.1f} km"]
        for name, decimals in (("Thrust", 2), ("Power required", 2), ("Shaft power", 2), ("Motor input power", 2),
                               ("Pack power", 2), ("Endurance", 1), ("Range", 1), ("Peak bay temperature", 1)):
            step = chains[15.0].step(name)
            quoted.append(f"{step.value:.{decimals}f} {step.unit}")
        self.assertEqual(quoted[:2], ["110.7 min", "76.7 km"])
        for text in quoted:
            self.assertIn(text, guide)

    def test_default_results_are_unchanged(self):
        # The chain's values before the section-data choice existed.
        result = chain(EnduranceCase(), 15.0)
        for name, before in (("Endurance", 79.74179567822972), ("Range", 71.76761611040676),
                             ("Peak bay temperature", 26.22758094866827), ("Wing profile drag", 0.7014538357664551)):
            self.assertAlmostEqual(result.value(name) / before, 1, places=12)
        self.assertEqual(chain(EnduranceCase(section_polar=None), 15.0), result)

    def test_an_imported_polar_makes_the_profile_drag_a_model_step(self):
        polar = polar_import.load_polar(XFOIL_SAMPLE)
        tunnel, computed = chain(EnduranceCase(), 15.0), chain(EnduranceCase(section_polar=polar), 15.0)
        step = computed.step("Wing profile drag")
        self.assertEqual(step.basis, "model")
        self.assertTrue(step.source.startswith("Computed by XFOIL 6.99 at Re 200,000"), step.source)
        self.assertIn(polar.sha256[:12], step.source)
        self.assertEqual(tunnel.step("Wing profile drag").basis, "measured")
        self.assertIn("UIUC E387 tunnel data", tunnel.step("Wing profile drag").source)
        self.assertEqual([s.basis for s in computed.steps if s.name != "Wing profile drag"],
                         [s.basis for s in tunnel.steps if s.name != "Wing profile drag"])
        wing = solve(WingCase(balance_lift=True), polar)
        self.assertAlmostEqual(step.value, wing.profile_drag_n, places=12)
        case = EnduranceCase(section_polar=polar)
        result = sweep(case)
        flown = [point.speed_m_s for point in result.points if point.chain]
        self.assertEqual((min(flown), max(flown)), (13.5, 16.0))  # Re within 10 % of 200,000
        refused = next(point for point in result.points if point.speed_m_s == 13.0)
        self.assertTrue(refused.outside)
        self.assertIn("Re 200,000", refused.refusal)
        for case, section, file, sha in ((case, "Imported polar (computed)", XFOIL_SAMPLE.name, polar.sha256),
                                         (EnduranceCase(), "UIUC E387 tunnel data (measured)", "E387C.DRG", None)):
            rows = list(csv.DictReader(endurance.sweep_csv(case, sweep(case, [15.0])).splitlines()))
            self.assertEqual((rows[0]["section_data"], rows[0]["airfoil_data_file"]), (section, file))
            if sha:
                self.assertEqual(rows[0]["airfoil_data_sha256"], sha)
                self.assertEqual(rows[0]["wing_profile_drag_n_basis"], "model")

    def test_sweep_csv_has_units_in_every_numeric_header(self):
        case = EnduranceCase()
        result = sweep(case, [8.0, 15.0])
        rows = list(csv.reader(endurance.sweep_csv(case, result).splitlines()))
        header = rows[0]
        self.assertEqual(len(rows), 3)
        for column in ("airspeed_m_s", "endurance_min", "range_km", "peak_bay_temperature_c", "shaft_power_w",
                       "propeller_speed_rpm", "motor_efficiency_fraction", "parasite_drag_area_m2",
                       "propeller_sha256", "battery_data_sha256", "airfoil_data_sha256", "endurance_min_basis"):
            self.assertIn(column, header)
        refused, flown = (dict(zip(header, row)) for row in rows[1:])
        self.assertEqual(refused["status"], "outside")
        self.assertEqual(refused["endurance_min"], "")
        self.assertEqual(flown["status"], "flown")
        self.assertAlmostEqual(float(flown["endurance_min"]), result.points[1].chain.endurance_min, places=9)
        self.assertEqual(flown["endurance_min_basis"], "measured")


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
        index = [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())].index(title)
        return [table.item(row, index).text() for row in range(table.rowCount())]

    def test_card_builds_updates_and_exports(self):
        card = self.card
        self.assertIsNotNone(card.result)
        self.assertEqual(card.chain_speed.value(), card.result.best_endurance_speed_m_s)
        self.assertEqual(set(self.column("Basis")), {"measured", "model", "assumed"})
        self.assertIn("Endurance", self.column("Step"))
        card.chain_speed.setValue(15.0)
        endurance_before = card.chain.endurance_min
        self.panel.inputs["mass_kg"].setValue(4.0)  # a wing input the card reads
        heavy = card.chain.endurance_min
        self.assertLess(heavy, endurance_before)
        self.panel.inputs["speed_m_s"].setValue(20.0)  # the wing study's own speed does not touch the card
        self.assertEqual(card.chain.speed_m_s, 15.0)
        card.inputs["parallel_cells"].setValue(4)
        self.assertGreater(card.chain.endurance_min, heavy)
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

    def test_loading_a_propeller_file(self):
        card = self.card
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


if __name__ == "__main__":
    unittest.main()
