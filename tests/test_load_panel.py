import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from aerostudio import model
from aerostudio.load_panel import LoadPanel
from aerostudio.window import Studio


class LoadPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.project = model.default_project()
        self.panel = LoadPanel()
        self.panel.bind(self.project)
        self.changes = []
        self.panel.changed.connect(lambda: self.changes.append(True))

    def tearDown(self):
        self.panel.deleteLater()
        self.app.processEvents()

    def test_schedule_edits_change_active_loads_and_persist(self):
        panel = self.panel
        sensor = next(part for part in self.project.components if part.kind == "sensor")
        panel.load.setCurrentIndex(panel.load.findData(sensor.id))
        panel.bus.setCurrentIndex(panel.bus.findData("essential"))
        panel.priority.setCurrentIndex(panel.priority.findData(2))
        panel.load_band.setCurrentIndex(panel.load_band.findData("5min"))
        panel.phases["cruise"].click()
        self.assertEqual(len(self.changes), 4)
        self.assertNotIn(sensor.id, {load.component_id for load in panel.result.loads})

        panel.phase.setCurrentIndex(panel.phase.findData("taxi"))
        panel.band.setCurrentIndex(panel.band.findData("5s"))
        load = next(load for load in panel.result.loads if load.component_id == sensor.id)
        self.assertEqual((load.bus, load.priority, load.served_w), ("essential", 2, 135))
        self.assertEqual(len(self.changes), 4, "case controls do not edit the project")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "schedule.json"
            model.save_project(self.project, path)
            saved = next(part for part in model.load_project(path).components if part.id == sensor.id)
        self.assertEqual((saved.load_bus, saved.load_priority, saved.load_time_band),
                         ("essential", 2, "5min"))
        self.assertNotIn("cruise", saved.load_phases)

    def test_case_controls_show_source_failure_and_emergency_results(self):
        panel = self.panel
        battery = next(part for part in self.project.components if part.kind == "battery")
        self.assertIn("43.3%", panel.utilization.text())
        self.assertIn("80% rule of thumb", panel.utilization.text())
        self.assertFalse(panel.failed_source.isEnabled())
        panel.state.setCurrentIndex(panel.state.findData("generator_failed"))
        self.assertTrue(panel.failed_source.isEnabled())
        self.assertEqual(panel.result.generation_limit_w, 0)
        panel.failed_source.setCurrentIndex(panel.failed_source.findData(battery.id))
        self.assertEqual(panel.result.battery_limit_w, 0)
        self.assertEqual(panel.result.generation_limit_w, 900)
        self.assertTrue(panel.utilization.isHidden())

        panel.state.setCurrentIndex(panel.state.findData("emergency"))
        self.assertFalse(panel.failed_source.isEnabled())
        self.assertEqual(panel.buses.item(0, 3).text(), "135.0")
        self.assertEqual(panel.buses.item(1, 2).text(), "255.0")
        self.assertIn("42.4 min", panel.endurance.text())
        self.assertIn("target met", panel.endurance.text())
        panel.target.setValue(45)
        self.assertEqual(self.project.emergency_target_min, 45)
        self.assertIn("target missed", panel.endurance.text())

    def test_disconnecting_selected_source_refreshes_failure_case(self):
        panel = self.panel
        battery = next(part for part in self.project.components if part.kind == "battery")
        generator = next(part for part in self.project.components if part.kind == "generator")
        panel.state.setCurrentIndex(panel.state.findData("generator_failed"))
        panel.failed_source.setCurrentIndex(panel.failed_source.findData(battery.id))
        battery.enabled = False
        panel.refresh_status(self.project)
        self.assertEqual(panel.failed_source.currentData(), generator.id)
        self.assertEqual(panel.result.generation_limit_w, 0)
        self.assertEqual(panel.buses.item(1, 4).text(), "255.0")
        self.assertEqual(self.changes, [])


class LoadPanelSaveTests(unittest.TestCase):
    def test_save_commits_target_text_without_enter(self):
        app = QApplication.instance() or QApplication([])
        window = Studio()
        window.show_workspace("loads")
        window.show()
        target = window.loads.target
        try:
            with tempfile.TemporaryDirectory() as folder:
                window.path = Path(folder) / "schedule.json"
                target.setFocus()
                target.selectAll()
                QTest.keyClicks(target, "47")
                self.assertEqual(window.project.emergency_target_min, 30)
                self.assertTrue(window.save())
                self.assertEqual(model.load_project(window.path).emergency_target_min, 47)
                self.assertFalse(window.dirty)
        finally:
            with patch.object(window, "confirm_changes", return_value=True):
                window.close()
            window.deleteLater()
            app.processEvents()
