"""Rows left out of the propeller interpolation and static thrust-stand fit."""

import unittest
from dataclasses import replace
from math import pi, sqrt
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from aerostudio import drive_validation as dv, endurance, endurance_panel, measured_import
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_endurance import EXAMPLE, STAND_SWEEP


def table():
    return endurance.read_uiuc_propeller(EXAMPLE.read_bytes(), EXAMPLE.name)


def stand(lines=None):
    raw = STAND_SWEEP.read_bytes() if lines is None else b"\n".join(lines)
    return measured_import.read_csv(raw, STAND_SWEEP.name)


class PropellerTests(unittest.TestCase):
    def test_interpolate_in_j_without_the_hidden_row_at_uneven_spacing(self):
        data = endurance.read_uiuc_propeller(
            b"J CT CP eta\n.2 .1 .05 .4\n.3 .08 .045 .5333\n.6 .04 .035 .6857\n", "j.txt"
        )
        check = dv.propeller(data)
        self.assertEqual((check.count, check.total), (1, 3))
        first, middle, last = check.rows
        for edge in (first, last):
            self.assertIsNone(edge.predicted)
            self.assertIn("extrapolation", edge.refusal)
        self.assertEqual((middle.number, middle.at, middle.measured), (2, 0.3, (0.08, 0.045)))
        self.assertEqual([m.name for m in check.metrics], ["CT", "CP"])
        for i, error in enumerate((0.005, 0.00125)):
            self.assertAlmostEqual(middle.errors[i], error)
            self.assertAlmostEqual(check.metrics[i].bias, error)
            self.assertAlmostEqual(check.metrics[i].rmse, error)
        changed = replace(
            data, thrust_coefficient=(0.1, 0.07, 0.04), power_coefficient=(0.05, 0.04, 0.035)
        )
        self.assertEqual(dv.propeller(changed).rows[1].predicted, middle.predicted)
        self.assertIn("dimensionless", check.summary())

    def test_non_finite_fold_is_refused_without_losing_other_predictions(self):
        data = endurance.read_uiuc_propeller(
            b"J CT CP eta\n0 1e308 1e308 0\n.1 -1e308 1e308 -.1\n"
            b".2 1e308 1e308 .2\n.3 1e308 1e308 .3\n",
            "extreme.txt",
        )
        check = dv.propeller(data)
        self.assertIn("non-finite", check.rows[1].refusal)
        self.assertIsNotNone(check.rows[2].errors)

    def test_two_points_cannot_check_interpolation(self):
        data = endurance.read_uiuc_propeller(b"J CT CP eta\n0 .1 .05 0\n.2 .1 .05 .4", "pair.txt")
        check = dv.propeller(data)
        self.assertEqual((check.count, check.total, check.metrics), (0, 2, ()))
        self.assertIn("0 of 2", check.summary())
        self.assertIn("extrapolation", check.summary())

    def test_same_definition_as_bundled_propeller_holdouts_and_cached_for_card_refresh(self):
        for rpm in endurance.APC_SWEEPS:
            data = endurance._apc_sweep(rpm)
            check = dv.propeller(data)
            self.assertIs(check, dv.propeller(data))
            for i, row in enumerate(check.rows[1:-1], 1):
                for actual, expected in zip(row.errors, endurance.apc_holdout(rpm, i), strict=True):
                    self.assertAlmostEqual(actual, expected)


class StandTests(unittest.TestCase):
    def test_refits_without_entire_row_using_only_held_out_rpm(self):
        lines = STAND_SWEEP.read_bytes().splitlines()
        original = stand(lines)
        conditions = (0.315, 21.0, 97_000.0)
        check = dv.thrust_stand(original, *conditions)
        self.assertEqual((check.count, check.total), (17, 19))
        for edge in check.rows[0], check.rows[-1]:
            self.assertIn("rpm", edge.refusal)
            self.assertIsNone(edge.errors)
        # Re-read the CSV without the tenth data row. Compute its predictions from that fit.
        row = check.rows[9]
        self.assertEqual((row.number, row.at), (10, 4858))
        fit = endurance.fit_thrust_stand(stand(lines[:10] + lines[11:]), *conditions)
        scale = fit.density_kg_m3 * (4858 / 60) ** 2 * fit.diameter_m**4
        thrust = scale * fit.static_thrust_coefficient
        torque = scale * fit.diameter_m * fit.static_power_coefficient / (2 * pi)
        kt = 60 / (2 * pi * fit.kv_rpm_per_v)
        current = fit.no_load_current_a + torque / kt
        voltage = 2 * pi * 4858 / 60 * kt + current * fit.resistance_ohm
        for expected, predicted in zip(
            (thrust, torque, voltage, current), row.predicted, strict=True
        ):
            self.assertAlmostEqual(expected, predicted)
        lines[10] = b"9.0,2000,0.25,0.0300,13.20,100.0,4858,"
        changed = dv.thrust_stand(stand(lines), *conditions).rows[9]
        self.assertEqual(changed.predicted, row.predicted)
        self.assertNotEqual(changed.errors, row.errors)

    def test_aggregate_is_from_scored_rows_only_and_sign_is_predicted_minus_measured(self):
        check = dv.thrust_stand(stand(), 0.30)
        self.assertEqual([m.unit for m in check.metrics], ["N", "N·m", "V", "A"])
        for i, metric in enumerate(check.metrics):
            errors = [r.predicted[i] - r.measured[i] for r in check.rows if not r.refusal]
            self.assertAlmostEqual(metric.bias, sum(errors) / len(errors))
            self.assertAlmostEqual(metric.rmse, sqrt(sum(e**2 for e in errors) / len(errors)))
        summary = check.summary()
        for text in ("17 of 19", "rpm", "RMSE", "N·m", "V", "A"):
            self.assertIn(text, summary)

    def test_stopped_and_incomplete_rows_are_excluded_before_refitting(self):
        lines = STAND_SWEEP.read_bytes().splitlines()
        extra = [b"19,0,0,0,0,0,0,", b"20,2000,1.3,,11,18,7030,"]
        self.assertEqual(
            dv.thrust_stand(stand(lines + extra), 0.30), dv.thrust_stand(stand(), 0.30)
        )

    def test_short_or_singular_sweep_does_not_claim_zero_error(self):
        lines = STAND_SWEEP.read_bytes().splitlines()
        small = stand(lines[:4])
        self.assertEqual(endurance.fit_thrust_stand(small, 0.30).rows, 3)
        check = dv.thrust_stand(small, 0.30)
        self.assertEqual((check.count, check.total, check.metrics), (0, 3, ()))
        self.assertIn("four", check.summary())
        singular = stand(
            [lines[0]] + [f"{n},2000,.21,.03,4,{n},{1000 * n},".encode() for n in range(2, 7)]
        )
        refused = dv.thrust_stand(singular, 0.30)
        self.assertEqual(refused.count, 0)
        self.assertIn("proportion", refused.rows[2].refusal)

    def test_rows_refused_for_one_cause_are_counted_together(self):
        # Every refit of this recording fails on its own Kt and negative Rm.
        path = STAND_SWEEP.with_name("thrust-stand.csv")
        check = dv.thrust_stand(measured_import.read_csv(path.read_bytes(), path.name), 0.30)
        causes = [row.refusal for row in check.rows if "no motor has" in row.refusal]
        self.assertEqual((check.count, check.total, len(causes)), (0, 10, 8))
        self.assertGreater(len(set(causes)), 1)
        summary = check.summary()
        self.assertIn(f"8 skipped, for example · {causes[0]}", summary)
        self.assertIn("2 skipped · The rpm is outside", summary)
        self.assertNotIn("other reasons", summary)

    def test_predicted_current_must_be_supported_by_the_remaining_rows(self):
        fit = replace(endurance.fit_thrust_stand(stand(), 0.30), current_range_a=(0, 0.1))
        with patch.object(endurance, "fit_thrust_stand", return_value=fit):
            check = dv.thrust_stand(stand(), 0.30)
        self.assertEqual(check.count, 0)
        self.assertIn("current", check.rows[1].refusal)

    def test_expensive_checks_are_bounded_without_truncating_the_fit(self):
        with (
            patch.object(dv, "MAX_STAND_ROWS", 10),
            patch.object(endurance, "fit_thrust_stand") as fit,
        ):
            check = dv.thrust_stand(stand(), 0.30)
            fit.assert_not_called()
            self.assertEqual((check.count, check.total), (0, 19))
            self.assertIn("10", check.summary())
        self.assertEqual(endurance.fit_thrust_stand(stand(), 0.30).rows, 19)


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_loading_changing_and_reopening_evidence(self):
        panel = AeroLabPanel()
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        panel.show()
        self.app.processEvents()
        card = panel.endurance
        card.propeller_choice.setCurrentIndex(0)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), "")):
            card.load_propeller.click()
        self.assertIn("21 of 23", card.propeller_note.text())
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(STAND_SWEEP), "")),
            patch.object(endurance_panel.ThrustStandDialog, "exec", return_value=QDialog.Accepted),
        ):
            card.fit_stand.click()
        self.assertIn("17 of 19", card.fit_note.text())
        self.assertIn("21 of 23", card.propeller_note.text())
        self.assertEqual(card.motor_fit, endurance.fit_thrust_stand(stand(), 0.30))
        with patch.object(dv, "thrust_stand") as repeated:
            card.update_sweep()
            repeated.assert_not_called()
        card.propeller_choice.setCurrentIndex(0)
        self.assertNotIn("21 of 23", card.propeller_note.text())
        card.apply_fit(card.motor_fit)
        self.assertIn("Refit", card.fit_note.text())
        self.assertNotIn("17 of 19", card.fit_note.text())
        card.clear_fit.click()
        self.assertFalse(card.fit_note.text())
