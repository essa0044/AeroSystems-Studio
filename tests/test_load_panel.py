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
from tests.test_page import offered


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
            saved = next(
                part for part in model.load_project(path).components if part.id == sensor.id
            )
        self.assertEqual(
            (saved.load_bus, saved.load_priority, saved.load_time_band), ("essential", 2, "5min")
        )
        self.assertNotIn("cruise", saved.load_phases)

    def test_case_controls_show_source_failure_and_emergency_results(self):
        panel = self.panel
        battery = next(part for part in self.project.components if part.kind == "battery")
        self.assertEqual(panel.utilization.text(), "43.3 %")
        self.assertEqual(
            panel.note.text(), "Generator use is within the 80 % rule of thumb (AC 43.13-1B)."
        )
        self.assertFalse(offered(panel.failed_source) or offered(panel.target))
        panel.state.setCurrentIndex(panel.state.findData("generator_failed"))
        self.assertTrue(offered(panel.failed_source))
        self.assertEqual(panel.result.generation_limit_w, 0)
        panel.failed_source.setCurrentIndex(panel.failed_source.findData(battery.id))
        self.assertEqual(panel.result.battery_limit_w, 0)
        self.assertEqual(panel.result.generation_limit_w, 900)
        self.assertEqual(panel.utilization.text(), "—")
        self.assertFalse(offered(panel.note))

        panel.state.setCurrentIndex(panel.state.findData("emergency"))
        self.assertTrue(offered(panel.target) and not offered(panel.failed_source))
        self.assertEqual(panel.buses.item(0, 3).text(), "135.0")
        self.assertEqual(panel.buses.item(1, 2).text(), "255.0")
        self.assertEqual(panel.endurance.text(), "42.4 min")
        self.assertEqual(panel.note.text(), "The 30.0 min endurance target is met.")
        self.assertEqual(
            panel.verdict.text(),
            "135.0 W on the main bus is switched off. Everything else is served.",
        )
        self.assertIn("Ideal storage", panel.battery_detail.text())
        panel.target.setValue(45)
        self.assertEqual(self.project.emergency_target_min, 45)
        self.assertEqual(panel.note.text(), "The 45.0 min endurance target is missed.")

    def test_profiled_battery_shows_effects_of_temperature_and_selected_load(self):
        battery = model.make_component("cspower_cs12_15")
        battery.enabled = True
        avionics = model.make_component("avionics")
        avionics.power_w = 16.56
        sensor = model.make_component("sensor")
        sensor.power_w = 16.56
        project = model.Project("Battery test", [battery, avionics, sensor])
        project.scenario.ambient_c = 25
        panel = self.panel
        panel.bind(project)
        panel.state.setCurrentIndex(panel.state.findData("emergency"))
        warm = panel.result.endurance_min
        self.assertGreater(warm, 0)
        self.assertIn("1.38 A", panel.battery_detail.text())
        self.assertIn("Capacity factors", panel.battery_detail.text())

        panel.ambient.setValue(0)
        cold = panel.result.endurance_min
        self.assertLess(cold, warm)
        self.assertEqual(project.scenario.ambient_c, 0)
        self.assertIn("temperature ×0.850", panel.battery_detail.text())

        panel.load.setCurrentIndex(panel.load.findData(sensor.id))
        panel.bus.setCurrentIndex(panel.bus.findData("essential"))
        self.assertLess(panel.result.endurance_min, cold)
        self.assertIn("2.76 A", panel.battery_detail.text())

        panel.ambient.setValue(-80)
        self.assertTrue(panel.result.battery_endurance.warnings)
        for warning in panel.result.battery_endurance.warnings:
            self.assertIn(warning, panel.warning.text())
        self.assertTrue(offered(panel.warning))

    def test_the_verdict_says_in_a_sentence_which_loads_are_served(self):
        panel = self.panel
        self.assertEqual(panel.verdict.text(), "Every load is served.")
        self.assertFalse(offered(panel.warning))
        self.assertEqual(panel.active_row.hint.text(), f"{len(panel.result.loads)} in this case")
        self.assertEqual(panel.endurance.text(), "No draw")  # the generator carries everything
        self.assertEqual(panel.generation_caption.text(), "Generation, of 900.0 W")
        self.assertEqual(panel.battery_caption.text(), "Battery, of 600.0 W")

        generator = next(part for part in self.project.components if part.kind == "generator")
        generator.generation_w = 100  # too little for any load on its own
        battery = next(part for part in self.project.components if part.kind == "battery")
        battery.enabled = False
        panel.refresh_status()
        self.assertFalse(offered(panel.verdict))
        self.assertEqual(
            panel.warning.text(),
            "190.0 W of essential demand cannot be served. "
            "135.0 W on the main bus is switched off.",
        )
        self.assertEqual(panel.endurance.text(), "Unavailable")

        for part in self.project.components:
            part.enabled = part is generator
        panel.refresh_status()
        self.assertEqual(
            panel.verdict.text(), "No connected loads are scheduled for this phase and time band."
        )
        panel.state.setCurrentIndex(panel.state.findData("emergency"))
        self.assertEqual(
            panel.note.text(),
            "The 30.0 min endurance target does not apply, because no essential load is on.",
        )

    def test_a_short_load_has_no_endurance_and_no_battery_row(self):
        panel = self.panel
        panel.state.setCurrentIndex(panel.state.findData("emergency"))
        self.assertTrue(offered(panel.battery_row))
        panel.band.setCurrentIndex(panel.band.findData("5s"))
        self.assertEqual(panel.endurance.text(), "—")
        self.assertFalse(offered(panel.battery_row) or offered(panel.note))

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
    def test_ambient_stays_in_sync_across_workspaces_and_commits_on_save(self):
        app = QApplication.instance() or QApplication([])
        window = Studio()
        window.show_workspace("loads")
        window.show()
        ambient = window.loads.ambient
        try:
            window.experiments.ambient.setValue(-5)
            self.assertEqual(ambient.value(), -5)
            ambient.setValue(-10)
            self.assertEqual(window.experiments.ambient.value(), -10)
            with tempfile.TemporaryDirectory() as folder:
                window.path = Path(folder) / "temperature.json"
                ambient.setFocus()
                ambient.selectAll()
                QTest.keyClicks(ambient, "-15")
                self.assertEqual(window.project.scenario.ambient_c, -10)
                self.assertTrue(window.save())
                self.assertEqual(model.load_project(window.path).scenario.ambient_c, -15)
                self.assertEqual(window.experiments.ambient.value(), -15)
                self.assertFalse(window.dirty)
        finally:
            with patch.object(window, "confirm_changes", return_value=True):
                window.close()
            window.deleteLater()
            app.processEvents()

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
