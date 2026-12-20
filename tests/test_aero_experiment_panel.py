"""Exercise the two-file workflow using the real Aerodynamics workspace."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from aerostudio import aero_experiment as ex, flight_validation as fv
from aerostudio.window import Studio

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "measured" / "flight-power.csv"


class DesktopExperiments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "study.aero"
        self.w = Studio()
        self.w.show_workspace("aerodynamics")
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.close_studio)

    def close_studio(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def save(self):
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.w.aero.experiment.save_button.click()
        self.assertTrue(self.path.exists())
        self.assertFalse(self.w.aero.experiment.dirty())

    def open(self):
        old = self.w.aero
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            old.experiment.open_button.click()
        self.assertIsNot(old, self.w.aero)
        self.assertIs(self.w.pages.currentWidget(), self.w.aero)
        self.assertFalse(self.w.aero.experiment.dirty())
        return self.w.aero

    def test_saved_calibration_survives_live_refit_and_fresh_panel(self):
        p = self.w.aero
        self.assertFalse(p.experiment.dirty())
        p.endurance.propeller_choice.setCurrentIndex(0)
        c = p.flight_power
        c.settings["avionics_power_w"].setValue(5.0)
        p.experiment.freeze_button.click()
        self.assertTrue(p.experiment.dirty())
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(SAMPLE), "")):
            c.open_button.click()
        p.experiment.fit_button.click()
        self.assertAlmostEqual(p.experiment.record.first.bias_w, -12.75, places=2)
        c.use_fit.click()
        self.assertAlmostEqual(c.result.bias_w, 0.23, places=2)
        self.save()
        fresh = self.open()
        self.assertAlmostEqual(fresh.flight_power.result.bias_w, 0.23, places=2)
        self.assertAlmostEqual(fresh.experiment.record.first.bias_w, -12.75, places=2)
        self.assertEqual(fresh.flight_power.settings["avionics_power_w"].value(), 5)
        self.assertEqual(fresh.endurance.inputs["parasite_drag_area_m2"].value(), 0.0086)
        self.assertIsNone(self.w.path)
        self.assertFalse(self.w.dirty)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(SAMPLE), "")):
            fresh.experiment.test_button.click()
        self.assertIsNone(fresh.experiment.record.predicted)
        other = self.path.with_name("second.csv")
        other.write_text("True airspeed (m/s),Battery power (W)\n15,95\n18,135\n")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(other), "")):
            fresh.experiment.test_button.click()
        self.assertEqual(fresh.experiment.record.predicted.count, 2)
        self.save()
        other.unlink()
        final = self.open()
        self.assertEqual(final.experiment.record.predicted.count, 2)
        self.assertFalse(final.experiment.test_button.isEnabled())

    def test_a_copy_of_flight_a_is_refused_as_b_and_named_in_an_older_file(self):
        bar = self.w.aero.experiment
        copy = self.path.with_name("copy.csv")
        copy.write_bytes(SAMPLE.read_bytes() + b"\n")
        bar.freeze_button.click()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(SAMPLE), "")):
            self.w.aero.flight_power.open_button.click()
        bar.fit_button.click()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(copy), "")):
            bar.test_button.click()
            self.assertTrue(bar.problem.isVisible())
            self.assertEqual(
                bar.problem.text().replace("\u200b", ""),
                "Flight B has the same measured battery power as flight A. "
                "Choose a different flight for B.",
            )
            self.assertIsNone(bar.record.predicted)
            self.assertTrue(bar.test_button.isEnabled())
            with patch.object(fv, "same_measurements", return_value=False):  # as Studio once did
                bar.test_button.click()
                self.assertNotIn("not an independent", bar.score.text())
        self.assertEqual(bar.record.predicted.log.source_name, "copy.csv")
        before = fv.results(bar.record)
        self.save()
        reopened = self.open().experiment
        self.assertEqual(fv.results(reopened.record), before)
        self.assertIn("It is not an independent test.", reopened.score.text())

    def test_measured_flights_and_frozen_record_round_trip(self):
        p = self.w.aero
        c = p.flight_power
        c.flight.setCurrentIndex(c.flight.findData("atlantiksolar-curve"))
        p.experiment.freeze_button.click()
        self.save()
        p = self.open()
        self.assertIsNone(p.experiment.record.first)
        p.experiment.fit_button.click()
        p.experiment.test_button.click()
        self.assertAlmostEqual(p.experiment.record.predicted.rmse_w, 2.894, places=3)
        self.save()
        p = self.open()
        self.assertEqual(p.experiment.record.baseline.count, 7)
        self.assertEqual(p.experiment.points.rowCount(), 7)
        self.assertIn("6.97 W", p.experiment.original.text())
        self.assertIn("2.89 W", p.experiment.calibrated.text())
        self.assertEqual(p.experiment.score.text().count("holds averages"), 1)
        p.experiment.details.click()
        self.assertTrue(p.experiment.points.isVisible())
        self.assertEqual(
            p.experiment.points.item(0, 0).text(),
            f"{p.experiment.record.baseline.points[0].airspeed_m_s:.2f}",
        )
        self.assertEqual(p.flight_power.flight.currentData(), "atlantiksolar-curve")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            p.experiment.clear_button.click()
        self.assertIsNone(p.experiment.record)
        self.assertTrue(p.experiment.dirty())

    def test_a_log_whose_name_holds_a_unicode_space_saves_and_reopens(self):
        raw = SAMPLE.read_bytes()
        for space in "\u00a0\u202f\u3000":
            name = f"Flight 3.14{space}PM.csv"
            source = self.path.with_name(name)
            source.write_bytes(raw)
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(source), "")):
                self.w.aero.flight_power.open_button.click()
            self.path.unlink(missing_ok=True)
            with self.subTest(ascii(name)):
                self.save()
                self.assertEqual(self.open().flight_power.log.source_name, name)

    def test_a_disabled_flight_test_button_says_what_enables_it(self):
        p = self.w.aero
        bar, flights = p.experiment, p.flight_power.flight
        flights.setCurrentIndex(flights.findData("atlantiksolar-curve"))
        freeze, fit, clear = "Freeze prediction", "Fit current flight as A", "Clear test"
        buttons = {
            "freeze": bar.freeze_button,
            "fit": bar.fit_button,
            "test": bar.test_button,
            "clear": bar.clear_button,
        }

        def check(stage, **reasons):
            for name, control in buttons.items():
                with self.subTest(stage, button=name):
                    self.assertEqual(control.isEnabled(), name not in reasons)
                    if name not in reasons:
                        self.assertEqual(control.toolTip(), "")
                    for action in reasons.get(name, ()):
                        self.assertIn(action, control.toolTip())

        start = {"fit": [freeze], "test": [freeze, fit], "clear": [freeze]}
        check("start", **start)
        bar.freeze_button.click()
        check("frozen", freeze=[clear], test=[fit])
        bar.fit_button.click()
        check("fitted", freeze=[clear], fit=[clear, freeze])
        bar.test_button.click()
        check("tested", freeze=[clear], fit=[clear, freeze], test=[clear, freeze])
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            bar.clear_button.click()
        check("cleared", **start)

    def test_saved_sweep_and_failed_open_do_not_change_live_project(self):
        p = self.w.aero
        p.design_sweep.run_sweep()
        self.assertIsNotNone(p.design_sweep.result)
        self.save()
        p = self.open()
        self.assertIsNotNone(p.design_sweep.result)
        original = self.path.read_bytes()
        doc = json.loads(original)
        doc["data"]["results"]["wing"]["lift_n"] += 1
        ex.save(self.path, doc["data"])
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            p.experiment.open_button.click()
        self.assertIs(self.w.aero, p)
        self.assertIn("reproduce", p.experiment.message.text())
        self.path.write_bytes(original)
        p.inputs["mass_kg"].setValue(4)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertFalse(self.w.close())
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
                p.experiment.open_button.click()
            self.assertIs(self.w.aero, p)
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
            patch.object(QFileDialog, "getSaveFileName", return_value=("", "")),
        ):
            self.assertFalse(self.w.close())

    def test_empty_cancel_and_failed_save(self):
        bar = self.w.aero.experiment
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            bar.open_button.click()
        self.assertFalse(bar.dirty())
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")),
            patch.object(ex, "save", side_effect=OSError("disk full")),
        ):
            self.assertFalse(bar.save())
        self.assertIn("disk full", bar.message.text())
        self.assertFalse(self.path.exists())

    def test_preflight_switching_and_shortcut(self):
        from PySide6.QtGui import QKeySequence
        from PySide6.QtTest import QTest

        bar = self.w.aero.experiment
        bar.jump.click()
        bar.check.flight.setCurrentIndex(bar.check.flight.findData("skywalker-x8"))
        bar.freeze_button.click()
        self.assertIsNone(bar.record)
        bar.check.flight.setCurrentIndex(bar.check.flight.findData("atlantiksolar-curve"))
        bar.check.flight.setCurrentIndex(0)
        bar.check.preflight.click()
        spin = bar.check.settings["window_s"]
        self.assertTrue(spin.isEnabled())
        spin.setValue(30)
        bar.freeze_button.click()
        bar.fit_button.click()
        self.assertIn("flight A", bar.problem.text())
        self.w.activateWindow()
        self.assertTrue(QTest.qWaitForWindowActive(self.w))
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            QTest.keySequence(self.w, QKeySequence(QKeySequence.Save))
        self.assertTrue(self.path.exists())
        self.assertIsNone(self.w.path)
        self.assertEqual(self.open().experiment.record.settings.window_s, 30)

    def test_experiment_across_project_switch_and_user_cancellation(self):
        bar = self.w.aero.experiment
        bar.check.settings["avionics_power_w"].setValue(8)
        bar.freeze_button.click()
        self.w.show_workspace("configuration")
        self.w.show_workspace("aerodynamics")
        self.assertEqual(bar.record.settings.avionics_power_w, 8)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.No):
            bar.clear_button.click()
        self.assertIsNotNone(bar.record)
        self.save()
        p = self.open()
        self.assertEqual(p.flight_power.settings["avionics_power_w"].value(), 8)
        self.assertTrue(p.flight_power.settings_box.isVisible())

    def test_survey_takes_new_design_after_open_without_replacing_prior_snapshot(self):
        mission = self.w.survey.mission
        mission.take_design()
        taken = mission.design
        self.assertIsNotNone(taken)
        self.w.aero.inputs["mass_kg"].setValue(3.21)
        self.save()
        fresh = self.open()
        self.assertIs(mission.design, taken)
        fresh.inputs["mass_kg"].setValue(3.22)
        mission.take_design()
        self.assertEqual(mission.design.wing.mass_kg, 3.22)
        fresh.inputs["mass_kg"].setValue(3.21)

    def test_saving_into_the_file_being_opened_keeps_the_just_saved_version(self):
        self.save()
        bar = self.w.aero.experiment
        self.w.aero.inputs["mass_kg"].setValue(3.77)
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
        ):
            bar.open_button.click()
        self.assertEqual(self.w.aero.case().mass_kg, 3.77)
        self.assertFalse(self.w.aero.experiment.dirty())
        self.assertEqual(self.open().case().mass_kg, 3.77)
