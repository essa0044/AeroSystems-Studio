"""Exercise the two-file workflow using the real Aerodynamics workspace."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from aerostudio import aero_experiment as ex, flight_validation as fv, measured_flights
from aerostudio.aero_experiment_panel import _verdict
from aerostudio.window import Studio

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "measured" / "flight-power.csv"
# Studio 0.4.1 wrote it with the Skywalker X8 on screen, when it assumed 1.6 A of no-load current for the motor.
EARLIER = Path(__file__).with_name("fixtures") / "experiment-x8-0.4.1.aero"


class VerdictTests(unittest.TestCase):
    """The sentence above the two scores says what flight B showed, and no more than that."""

    def verdict(self, before, after, refused=("", ""), copied=""):
        checks = [
            SimpleNamespace(rmse_w=score, points=[SimpleNamespace(refusal=refusal)])
            for score, refusal in zip((before, after), refused)
        ]
        with patch.object(fv, "copy_note", return_value=copied):
            return _verdict(SimpleNamespace(baseline=checks[0], predicted=checks[1]))

    def test_the_verdict_follows_the_two_scores(self):
        self.assertEqual(
            self.verdict(12.5, 1.25),
            "Fitting the drag to flight A cut the typical error on flight B from 12.50 W to 1.25 W.",
        )
        for after in (2.0, 3.0):  # no change is no help
            with self.subTest(after=after):
                self.assertEqual(
                    self.verdict(2.0, after),
                    "Fitting the drag to flight A did not help on flight B: its typical error went "
                    f"from 2.00 W to {after:.2f} W.",
                )

    def test_scores_that_cannot_be_compared_are_not_compared(self):
        self.assertIn(
            "different airspeeds", self.verdict(12.5, 1.25, refused=("", "above the motor's limit"))
        )
        self.assertEqual(
            self.verdict(None, None, refused=("stalled", "stalled")),
            "The model has no prediction at these airspeeds.",
        )
        copied = "Flight B is a copy of A. It is not an independent test."
        self.assertEqual(self.verdict(12.5, 1.25, copied=copied), copied)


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

    def test_only_looking_around_asks_nothing_on_the_way_out(self):
        p = self.w.aero
        p.inspector.setChecked(True)
        p.channel.setCurrentIndex(1)
        p.design_sweep.show_box.setCurrentIndex(1)
        with patch.object(QMessageBox, "question") as asked:
            self.assertTrue(p.experiment.confirm_changes())
        asked.assert_not_called()
        self.save()
        self.assertTrue(
            self.open().inspector.isChecked()
        )  # and a saved experiment still keeps them
        self.assertEqual(self.w.aero.channel.currentIndex(), 1)
        self.assertEqual(self.w.aero.design_sweep.show_box.currentIndex(), 1)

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

    def test_a_file_saved_before_a_correction_of_its_aircraft_opens_and_says_so(self):
        self.path.write_bytes(EARLIER.read_bytes())
        p = self.open()
        self.assertEqual(p.flight_power.flight.currentData(), "skywalker-x8")
        self.assertAlmostEqual(p.flight_power.result.bias_w, -42.805, places=3)
        opened = "Opened study.aero. Recomputed results match the saved experiment."
        note = measured_flights.CORRECTED["skywalker-x8"][1]
        self.assertEqual(p.experiment.message.text().replace("\u200b", ""), f"{opened} {note}")
        self.save()
        self.assertEqual(self.open().experiment.message.text().replace("\u200b", ""), opened)

    def test_a_copy_of_flight_a_is_refused_as_b_and_named_in_an_older_file(self):
        bar = self.w.aero.experiment
        bar.show_test()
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
                self.assertNotIn("not an independent", bar.verdict.text())
        self.assertEqual(bar.record.predicted.log.source_name, "copy.csv")
        before = fv.results(bar.record)
        self.save()
        reopened = self.open().experiment
        self.assertEqual(fv.results(reopened.record), before)
        self.assertIn("It is not an independent test.", reopened.verdict.text())
        self.assertIn("It is not an independent test.", reopened.score.text())

    def test_the_two_flight_test_says_what_it_did_and_what_comes_next(self):
        flight = self.w.aero.flight_power.flight
        flight.setCurrentIndex(flight.findData("atlantiksolar-curve"))
        bar = self.w.aero.experiment
        steps = (bar.freeze_button, bar.fit_button, bar.test_button)
        fitted = (
            "Flight A fits best with a drag area of 0.0034 m². The prediction had 0.0116 m². Next, "
        )
        for button, marks, said in (
            (bar.freeze_button, "123", "Fix the prediction, fit it to flight A, "),
            (bar.fit_button, "✓23", "The prediction is fixed. Next, "),
            (bar.test_button, "✓✓3", fitted),
            (None, "✓✓✓", "The test is done. "),
        ):
            with self.subTest(marks=marks):
                self.assertEqual("".join(mark.text() for mark in bar.marks), marks)
                self.assertEqual(bar.progress.text()[: len(said)], said)
                green = [step for step in steps if step.property("role") == "primary"]
                self.assertEqual(green, [button] if button else [])
                if button:
                    button.click()
        self.save()
        reopened = self.open().experiment
        self.assertEqual([mark.text() for mark in reopened.marks], ["✓"] * 3)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            reopened.clear_button.click()
        self.assertEqual([mark.text() for mark in reopened.marks], ["1", "2", "3"])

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
        # The row beside the scores says that the evidence is incomplete, and how much there is to read.
        self.assertTrue(p.experiment.notes_row.toggle.isVisibleTo(p.experiment.scores))
        self.assertFalse(p.experiment.notes_row.is_open())
        self.assertEqual(p.experiment.notes_row.toggle.text(), "Incomplete matched-flight evidence")
        notes = p.experiment.notes.text().splitlines()
        self.assertEqual(p.experiment.notes_row.hint.text(), f"{len(notes)} notes")
        self.assertEqual(sum("holds averages" in note for note in notes), 1)
        self.assertNotIn("shaft rpm", p.experiment.score.text())  # said once
        self.assertIn(
            "cut the typical error on flight B from 6.97 W to 2.89 W", p.experiment.verdict.text()
        )
        p.experiment.show_test()
        self.assertTrue(p.experiment.scores.isVisible())
        self.assertFalse(p.experiment.points.isVisible())
        p.experiment.details.toggle.click()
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

    def test_settings_switching_and_shortcut(self):
        from PySide6.QtGui import QKeySequence
        from PySide6.QtTest import QTest

        bar = self.w.aero.experiment
        bar.show_test()
        self.assertIs(self.w.focusWidget(), bar.check.flight)
        bar.check.flight.setCurrentIndex(bar.check.flight.findData("skywalker-x8"))
        bar.freeze_button.click()
        self.assertIsNone(bar.record)
        bar.check.flight.setCurrentIndex(bar.check.flight.findData("atlantiksolar-curve"))
        bar.check.flight.setCurrentIndex(0)
        spin = bar.check.settings["window_s"]
        self.assertFalse(spin.isVisible())
        bar.check.settings_box.toggle.click()
        self.assertTrue(spin.isVisible() and spin.isEnabled())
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
        self.assertTrue(p.flight_power.settings_box.is_open())  # they are not the usual ones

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
