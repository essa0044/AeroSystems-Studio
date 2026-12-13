import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QLabel

from aerostudio import model
from aerostudio.science import ModelInspector


class InspectorTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def open(self, project, **kwargs):
        dialog = ModelInspector(project, **kwargs)
        self.addCleanup(dialog.deleteLater)
        self.addCleanup(dialog.close)
        dialog.show()
        self.app.processEvents()
        return dialog

    def test_outage_and_scrubbing_actual_samples(self):
        project = model.default_project()
        project.scenario.fault = "Generator outage"
        run = model.simulate(project)
        d = self.open(project, run=run)
        self.assertIn("15 min", d.time_label.text())
        self.assertIn("180 Wh / 390 W", d.browser.toPlainText())
        self.assertIn("27.692 min", d.browser.toPlainText())
        self.assertTrue(d.time_controls.isVisible())
        self.assertEqual(d.slider.maximum(), len(run.samples) - 1)
        d.depth_tabs.setCurrentIndex(2)
        self.assertIn("176.75 Wh", d.browser.toPlainText())
        expected = f"{run.samples[d.slider.value()+1].temp_c:.3f}".rstrip("0").rstrip(".")
        self.assertIn(f"{expected} °C", d.browser.toPlainText())
        d.slider.setValue(next(i for i,s in enumerate(run.samples) if not s.soc_pct))
        self.assertIn("390 W", d.browser.toPlainText())
        self.assertIn("no usable stored energy", d.browser.toPlainText())
        d.slider.setValue(d.slider.maximum())
        self.assertIn("final recorded sample", d.browser.toPlainText())
        project.scenario.fault = "None"
        project.name = "Changed"
        self.assertEqual(d.project.scenario.fault, "Generator outage")
        self.assertTrue(any("Run snapshot" in label.text() for label in d.findChildren(QLabel)))

    def test_readonly_preview_and_zero_storage(self):
        project = model.Project("Empty")
        d = self.open(project, mode="bus")
        self.assertFalse(d.time_controls.isVisible())
        self.assertIn("static budget figures", d.browser.toPlainText())
        self.assertTrue(any("Current configuration preview" in label.text() for label in d.findChildren(QLabel)))
        d.depth_tabs.setCurrentIndex(2)
        self.assertIn("Storage capacity is zero", d.browser.toPlainText())

    def test_balance_keeps_disconnected_mass_and_escapes_text(self):
        project = model.Project("Airframe", [model.make_component("sensor")])
        project.components[0].enabled = False
        project.components[0].label = "<Survey & sampling>"
        d = self.open(project, mode="balance")
        self.assertIn("Within the synthetic CG envelope", d.browser.toPlainText())
        self.assertIn("Pitch inertia about the loaded centre of gravity", d.browser.toPlainText())
        d.depth_tabs.setCurrentIndex(1)
        display = d.browser.toPlainText()
        self.assertIn("<Survey & sampling>", display)
        self.assertIn("697.5 kg", display)
        self.assertIn("Offset from CG (m)", display)
        self.assertIn("1,552.5 kg·m²", display)
        d.depth_tabs.setCurrentIndex(2)
        self.assertIn("Move one installation", d.browser.toPlainText())
        self.assertIn("1.075 mm", d.browser.toPlainText())
        self.assertIn("<Survey & sampling>", d.browser.toPlainText())
        self.assertIn("parallel-axis theorem", d.browser.toPlainText())
        self.assertIn("Signed envelope margin", d.browser.toPlainText())

    def test_balance_reports_aft_boundary_and_signed_outside_margin(self):
        part = model.make_component("sensor")
        part.mass_kg = 69.0
        part.enabled = False
        project = model.Project("Loading bench", [part])
        for station, status, margin, inertia in (
            (6.45, "At the synthetic aft CG limit", "0 m", "2,235.6 kg·m²"),
            (7.55, "Aft of the synthetic CG envelope", "-0.1 m", "2,766.9 kg·m²"),
        ):
            with self.subTest(station=station):
                part.station_m = station
                dialog = self.open(project, mode="balance")
                display = dialog.browser.toPlainText()
                self.assertIn(status, display)
                self.assertIn(f"Signed margin {margin}", display)
                self.assertIn(inertia, display)


    def test_cooling_failure_uses_actual_fan_state(self):
        project = model.default_project()
        project.scenario.fault = "Cooling failure"
        project.scenario.fault_min = 0
        run = model.simulate(project)
        d = self.open(project, run=run, sample_index=1)
        self.assertEqual(d.time_label.text(), "0.5 min")
        d.depth_tabs.setCurrentIndex(1)
        self.assertIn("345 W", d.browser.toPlainText())
        self.assertIn("4 W/K", d.browser.toPlainText())


if __name__ == "__main__":
    unittest.main()
