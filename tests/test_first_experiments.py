import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QPushButton

from aerostudio import __main__ as cli
from aerostudio.guides import ROOT
from aerostudio.survey import STRATEGIES
from aerostudio.window import Studio


class FirstExperimentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Studio()
        self.window.show_workspace("home")
        self.addCleanup(self.window.deleteLater)

    def click(self, name):
        button = next(b for b in self.window.home.findChildren(QPushButton) if b.text() == name)
        button.click()

    def test_startup_routes_new_sessions_and_project_files(self):
        for args, key in (
            ([], "home"),
            (["aircraft.json"], "configuration"),
            (["--workspace", "trainer"], "trainer"),
        ):
            with (
                self.subTest(args=args),
                patch("PySide6.QtWidgets.QApplication") as app,
                patch("aerostudio.window.Studio") as studio,
                patch("aerostudio.theme.apply_theme"),
                patch("aerostudio.wheel_guard.install_wheel_guard"),
                patch("aerostudio.crashes.install_crash_handler"),
                patch("aerostudio.crashes.install_log_handler"),
                patch.object(cli.sys, "argv", ["aerostudio", *args]),
            ):
                screen = app.return_value.primaryScreen.return_value.availableGeometry.return_value
                screen.width.return_value, screen.height.return_value = 1200, 800
                cli.main()
                studio.return_value.show_workspace.assert_called_once_with(key)

    def test_home_actions_launch_worked_cases(self):
        w = self.window
        with patch.object(w.flight, "start_comparison") as compare:
            self.click("Compare trainers")
            compare.assert_called_once_with()
        w.flight.aircraft.setCurrentIndex(w.flight.aircraft.findData("J3Cub"))
        self.assertIn("Piper J-3 Cub", w.project_label.text())
        w.survey.airspeed.setValue(20)
        self.click("Compare steering methods")
        self.assertEqual(list(w.survey.compared), list(STRATEGIES))
        self.assertEqual(w.survey.result.case.airspeed_mps, 35)
        self.assertEqual(w.survey.result.case.layout, "Line abreast")
        self.assertEqual(w.survey.result.case.wind, "Steady crosswind")
        self.click("Open measured battery lab")
        self.assertIs(w.pages.currentWidget(), w.measured_battery)

    def test_cold_case_starts_a_copy_and_preserves_a_cancelled_edit(self):
        w = self.window
        original = w.project
        w.changed()
        with patch.object(w, "confirm_changes", return_value=False):
            self.click("Check battery endurance")
        self.assertIs(w.project, original)
        self.assertTrue(w.dirty)
        reference = ROOT / "examples" / "battery-temperature-bench.json"
        initial = reference.read_bytes()
        with patch.object(w, "confirm_changes", return_value=True):
            self.click("Check battery endurance")
        self.assertIs(w.pages.currentWidget(), w.loads)
        self.assertIsNone(w.path)
        self.assertEqual(w.loads.ambient.value(), 0)
        self.assertIn("510", w.loads.endurance.text())
        w.loads.ambient.setValue(25)
        self.assertIn("600", w.loads.endurance.text())
        self.assertEqual(reference.read_bytes(), initial)
