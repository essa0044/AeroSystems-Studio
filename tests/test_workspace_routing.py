import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QSignalSpy

from aerostudio import __main__ as cli
from aerostudio.guides import GUIDES
from aerostudio.window import Studio


class WorkspaceRoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_sidebar_routes_to_named_panels_and_workspace_metadata(self):
        window = Studio()
        self.addCleanup(window.close)
        expected = (
            ("Home", "home", "home", None, False, "First experiments"),
            ("Sandbox", "sandbox", "sandbox", None, False, "Sandbox"),
            ("Configuration", "configuration", "editor", "balance", True, "Mass properties"),
            ("Equipment library", "library", "library", None, False, "Equipment data"),
            ("Architecture", "architecture", "architecture", "bus", True, "Model evidence"),
            ("Electrical loads", "loads", "loads", None, True, "Electrical loads"),
            ("DC feeder", "feeder", "feeder", None, False, "DC feeder"),
            ("Trainer flight", "cessna", "flight", None, False, "Trainer flight"),
            ("Survey flight", "survey", "survey", None, False, "Model evidence"),
            ("Systems lab", "systems", "experiments", None, True, "Model evidence"),
            ("Aerodynamics", "aerodynamics", "aero", None, False, "Airfoil measurements"),
            (
                "Measured battery",
                "measured-battery",
                "measured_battery",
                None,
                False,
                "Measured battery lab",
            ),
            ("Structures", "structures", "structures", None, False, "Structural materials"),
            ("Trade studies", "studies", "studies", None, False, "Start a study"),
            ("Uncertainty", "uncertainty", "uncertainty", None, False, "Systems uncertainty"),
            ("Predictions", "predictions", "predictions", None, False, "Prediction records"),
            (
                "Reconciliation",
                "reconciliation",
                "reconciliation",
                None,
                False,
                "Reconciliation report",
            ),
            ("Instructor", "instructor", "instructor", None, False, "Assignments and grading"),
        )
        self.assertEqual(list(window.nav_by_key), [row[1] for row in expected])
        for label, key, attr, mode, can_save, guide in expected:
            with self.subTest(workspace=key):
                nav = window.nav_by_key[key]
                self.assertEqual(nav.text(), label)
                nav.click()
                self.assertTrue(nav.isChecked())
                self.assertEqual(window.current_workspace.key, key)
                # A page carries the name that its reader has just chosen in the sidebar. Home asks a question.
                name = "What would you like to do?" if key == "home" else label
                self.assertEqual(window.heading.text(), name)
                self.assertEqual(window.caption.text(), window.current_workspace.caption)
                self.assertIs(window.pages.currentWidget(), getattr(window, attr))
                self.assertEqual(window.save_button.isHidden(), not can_save)
                self.assertEqual(window.details_button.isHidden(), mode is None)
                section = window.page_guide()  # it links to the guide with the page's details
                self.addCleanup(section.deleteLater)
                links = re.findall(r'href="([^"#]+)', section.reader.toHtml())
                self.assertIn(GUIDES[guide], links)
                if mode:
                    with patch("aerostudio.window.ModelInspector") as inspector:
                        window.details_button.click()
                        inspector.assert_called_once_with(window.project, mode=mode, parent=window)

    def test_a_legacy_index_selects_the_workspace_that_it_always_did(self):
        window = Studio()
        self.addCleanup(window.close)
        window.show_page(2)
        self.assertIs(window.pages.currentWidget(), window.experiments)
        window.show_page(4)
        self.assertIs(window.pages.currentWidget(), window.survey)
        self.assertEqual(window.current_workspace.key, "survey")
        window.show_workspace("trainer")  # its name on the command line in earlier versions
        self.assertEqual(window.current_workspace.key, "cessna")

    def test_cli_passes_workspace_key_to_studio(self):
        with (
            patch("PySide6.QtWidgets.QApplication") as app,
            patch("aerostudio.window.Studio") as studio,
            patch("aerostudio.theme.apply_theme"),
            patch("aerostudio.wheel_guard.install_wheel_guard"),
            patch("aerostudio.crashes.install_crash_handler"),
            patch("aerostudio.crashes.install_log_handler"),
            patch.object(cli.sys, "argv", ["aerostudio", "--workspace", "library"]),
        ):
            rect = app.return_value.primaryScreen.return_value.availableGeometry.return_value
            rect.width.return_value = 1400
            rect.height.return_value = 900
            cli.main()
            studio.return_value.show_workspace.assert_called_once_with("library")

    def test_scenario_edit_notifies_workspaces_with_the_active_project(self):
        window = Studio()
        self.addCleanup(window.deleteLater)
        changes = QSignalSpy(window.project_changed)
        window.show_workspace("systems")
        window.experiments.ambient.setValue(31)
        self.assertEqual(changes.count(), 1)
        self.assertIs(changes.at(0)[0], window.project)
        self.assertEqual(window.uncertainty.project.scenario.ambient_c, 31)
