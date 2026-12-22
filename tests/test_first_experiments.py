import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QComboBox, QLabel, QPushButton

from aerostudio import __main__ as cli
from aerostudio.guides import ROOT
from aerostudio.survey import STRATEGIES
from aerostudio.window import Studio
from tests.test_page import squeezed, themed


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
        w.survey.airspeed.setValue(20)
        self.click("Compare steering methods")
        self.assertEqual(list(w.survey.compared), list(STRATEGIES))
        self.assertEqual(w.survey.result.case.airspeed_mps, 35)
        self.assertEqual(w.survey.result.case.layout, "Line abreast")
        self.assertEqual(w.survey.result.case.wind, "Steady crosswind")
        self.click("Design aircraft")
        self.assertIs(w.pages.currentWidget(), w.aero)
        self.assertEqual(w.aero.steps.current(), "Wing")

    def test_the_start_page_has_one_green_button_and_few_words(self):
        self.enterContext(themed(self.app))
        w = self.window
        w.resize(1330, 823)
        w.show()
        self.addCleanup(w.hide)
        for _ in range(5):  # the grid follows the width through one layout after another
            self.app.processEvents()
        home = w.home
        shown = [b for b in home.findChildren(QPushButton) if b.isVisible()]
        green = [b.text() for b in shown if b.property("role") == "primary"]
        self.assertEqual(green, ["Start two-flight test"])
        self.assertIn("green button", w.caption.text())
        self.assertLessEqual(len(shown) + len(home.findChildren(QComboBox)), 11)
        words = " ".join(item.text() for item in home.findChildren(QLabel) if item.isVisible())
        self.assertLess(len(words.split()), 150)
        self.assertEqual(home.scroll_area.verticalScrollBar().maximum(), 0)  # one screen
        self.assertTrue(home.picture.isVisible())
        w.resize(900, 600)
        for _ in range(5):
            self.app.processEvents()
        self.assertFalse(home.picture.isVisible())
        self.assertFalse(home.flight_test.visibleRegion().isEmpty())
        self.assertEqual(squeezed(home), [])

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
