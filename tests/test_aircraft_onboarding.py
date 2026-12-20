"""Exercise Home with the same model, dialogs and guides as a student."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox, QScrollArea

from aerostudio.guides import Guides
from aerostudio.home_panel import LABS
from aerostudio.window import Studio


class OnboardingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Studio()
        self.w.resize(900, 600)
        self.w.show_workspace("home")
        self.w.show()
        self.app.processEvents()
        self.addCleanup(self.close_studio)

    def close_studio(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def launch(self, action):
        self.w.show_workspace("home")
        home = self.w.home
        self.app.processEvents()
        self.assertFalse(home.flight_test.visibleRegion().isEmpty())
        home.flight_test.setFocus()
        QTest.keyClick(home.flight_test, Qt.Key_Space)
        self.app.processEvents()
        self.app.processEvents()
        self.assertIs(self.w.pages.currentWidget(), self.w.aero)
        self.assertIs(self.w.focusWidget(), action)
        self.assertFalse(action.visibleRegion().isEmpty(), action.accessibleName())

    def test_keyboard_reaches_each_step_and_the_saved_result_exports(self):
        w = self.w
        e = w.aero.experiment
        self.assertEqual(w.home.flight_test.text(), "Start two-flight test")
        self.launch(e.freeze_button)
        self.assertEqual(e.check.flight.currentData(), "atlantiksolar-curve")
        self.assertIsNone(e.record)
        for action, following in (
            (e.freeze_button, e.fit_button),
            (e.fit_button, e.test_button),
            (e.test_button, e.details),
        ):
            QTest.keyClick(action, Qt.Key_Space)
            record = e.record
            self.launch(following)
            self.assertIs(e.record, record)
            self.assertEqual(w.home.flight_test.text(), "Continue flight test")
        self.assertEqual(e.record.predicted.count, 7)
        self.assertAlmostEqual(e.record.baseline.rmse_w, 6.969, places=3)
        self.assertAlmostEqual(e.record.predicted.rmse_w, 2.894, places=3)
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "lab.aero")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "")):
                e.save_button.click()
            with patch.object(QFileDialog, "getOpenFileName", return_value=(path, "")):
                e.open_button.click()
            replay = w.aero.experiment
            self.assertIsNot(replay, e)
            self.launch(replay.details)
            self.assertFalse(replay.dirty())
            w.show_workspace("home")
            report = Path(folder) / "lab.html"
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(report), "")),
                patch.object(QMessageBox, "question", return_value=QMessageBox.No),
            ):
                w.home.routes[-1].click()
            html = report.read_text(encoding="utf-8")
            self.assertIn("2.89 W", html)
            self.assertNotIn("base64,", html)

    def test_edited_inputs_and_existing_flight_are_preserved(self):
        w = self.w
        w.home.routes[1].click()
        e = w.aero.experiment
        e.check.settings["avionics_power_w"].setValue(5.0)
        self.launch(e.check.flight)
        self.assertIsNone(e.check.log)
        self.assertEqual(e.check.settings["avionics_power_w"].value(), 5.0)
        e.check.flight.setCurrentIndex(e.check.flight.findData("atlantiksolar-dawn"))
        log = e.check.log
        self.assertIsNotNone(log)
        self.launch(e.freeze_button)
        self.assertIs(e.check.log, log)
        self.assertEqual(e.check.flight.currentData(), "atlantiksolar-dawn")

    def test_plan_and_worksheets_are_modeless_and_preserve_the_prediction(self):
        w = self.w
        w.resize(1366, 768)
        self.launch(w.aero.experiment.freeze_button)
        w.aero.experiment.freeze_button.click()
        record = w.aero.experiment.record
        w.show_workspace("home")
        w.home.routes[2].click()
        guide = w.findChild(Guides, "worksheet")
        self.assertEqual(guide.current.name, "flight-test-plan.md")
        self.assertFalse(guide.isModal())
        self.assertEqual(w.home.labs.count(), 5)
        for index, key in enumerate(LABS):
            with self.subTest(key=key):
                w.show_workspace("home")
                w.home.labs.setCurrentIndex(index)
                w.home.worksheet.click()
                self.app.processEvents()
                guide = w.findChild(Guides, "worksheet")
                self.assertEqual(guide.current.name, f"lab-{key}.md")
                self.assertTrue(guide.isVisible())
                self.assertFalse(guide.isModal())
                self.assertIs(w.pages.currentWidget(), w.measured_battery if index == 0 else w.aero)
                self.assertIs(w.aero.experiment.record, record)
                self.assertIn("What to submit", guide.reader.toPlainText())
                self.assertIn("Marking", guide.reader.toPlainText())
                guide.go_back()
                self.assertEqual(guide.current.name, "university-labs.md")
                guide.open_topic("Teaching notes")
                guide.follow(QUrl(f"teaching-{key}.md"))
                self.assertEqual(guide.current.name, f"teaching-{key}.md")
        guide.close()

    def test_battery_lab_routes_put_the_keyboard_on_the_nasa_run(self):
        w = self.w
        home = w.home
        battery = w.measured_battery
        bar = battery.findChild(QScrollArea).verticalScrollBar()
        home.labs.setCurrentIndex(0)
        for control in (home.worksheet, home.action_buttons[0]):
            with self.subTest(control.accessibleName()):
                w.show_workspace("measured-battery")
                self.app.processEvents()
                bar.setValue(bar.maximum())
                self.assertGreater(bar.value(), 0)
                w.show_workspace("home")
                control.setFocus()
                QTest.keyClick(control, Qt.Key_Space)
                self.app.processEvents()
                self.assertIs(w.pages.currentWidget(), battery)
                self.assertIs(w.focusWidget(), battery.runs)
                self.assertFalse(battery.runs.visibleRegion().isEmpty())
        guide = w.findChild(Guides, "worksheet")
        self.assertEqual(guide.current.name, "lab-01-battery.md")
        guide.close()
