import os
import unittest
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QLabel

from aerostudio import model, stability
from aerostudio.experiments import Experiment
from aerostudio.science import ModelInspector, _n, fixed


class DisplayedZeroTests(unittest.TestCase):
    """SC-06: values that round to zero at the displayed precision show as plain 0."""

    def test_floating_point_residue_reads_zero(self):
        # The solver now counts this bus as balanced (SC-06), but a residue elsewhere still reads 0.
        bus = model.BusState(4.1450000000000005, 4.145, 0.0, 0.0)
        self.assertEqual(model.battery_flow(bus, 0.0, 100.0, 50.0), (0.0, 0.0))
        self.assertEqual(f"{_n(-(bus.demand - bus.generation))} W", "0 W")
        self.assertEqual(f"{_n(bus.demand - bus.generation)} W", "0 W")
        self.assertEqual(f"{_n(-0.0)} W", "0 W")

    def test_values_below_the_displayed_precision_read_zero(self):
        for value in (-8.88e-16, 1e-15, -0.0004, 0.0004):
            self.assertEqual(_n(value), "0", value)
            self.assertEqual(fixed(value, 1), "0.0")
            self.assertEqual(fixed(value, 0), "0")

    def test_real_values_format_as_before(self):
        self.assertEqual(_n(-390), "-390")
        self.assertEqual(_n(4.145), "4.145")
        self.assertEqual(_n(-0.001), "-0.001")
        self.assertEqual(_n(1234.5), "1,234.5")
        self.assertEqual(fixed(-3.14, 1), "-3.1")
        self.assertEqual(fixed(12.34, 1), "12.3")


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

    def test_inspector_and_experiment_fingerprints_keep_note_free_values(self):
        """They hash the fields a project file saves, so a note changes them only when there is one (SC-08)."""
        project = model.default_project()
        for index, part in enumerate(project.components, 1):
            part.id = f"part-{index}"
        project.components = [replace(part, override_note="") for part in project.components]
        for note in ("", "Datasheet rev. C"):
            with self.subTest(note=note):
                project.components[1].override_note = note
                expected = model.project_fingerprint(project)
                self.assertEqual(expected == "627cf921b1", not note)  # recorded before schema 3
                d = self.open(project)
                for index, depth in enumerate(("Overview", "Engineering", "Equations")):
                    d.depth_tabs.setCurrentIndex(index)
                    self.assertEqual(d.depth_tabs.tabText(index), depth)
                    self.assertEqual(expected in d.browser.toPlainText(), depth != "Overview")
                self.assertEqual(Experiment.capture(project).fingerprint, expected)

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
        expected = f"{run.samples[d.slider.value() + 1].temp_c:.3f}".rstrip("0").rstrip(".")
        self.assertIn(f"{expected} °C", d.browser.toPlainText())
        d.slider.setValue(next(i for i, s in enumerate(run.samples) if not s.soc_pct))
        self.assertIn("390 W", d.browser.toPlainText())
        self.assertIn("no usable stored energy", d.browser.toPlainText())
        d.slider.setValue(d.slider.maximum())
        self.assertIn("final recorded sample", d.browser.toPlainText())
        project.scenario.fault = "None"
        project.name = "Changed"
        self.assertEqual(d.project.scenario.fault, "Generator outage")
        self.assertTrue(any("Run snapshot" in label.text() for label in d.findChildren(QLabel)))

    def test_a_bus_balanced_to_rounding_needs_no_reserve(self):
        """Loads of 4.1450000000000005 W against a 4.145 W panel are covered: no 0 W deficit (SC-06)."""
        for storage in ((), ("battery",), ("victron_agm_15ah",)):
            kinds = ("sensirion_scd30", "trig_ty91", "rpi_camera_3", "victron_bluesolar_40w")
            parts = [model.make_component(kind) for kind in (*kinds, *storage)]
            parts[1].power_w = 14 * 0.2  # 2.8000000000000003 W
            parts[3].generation_w = 4.145
            project = model.Project("Balanced bus", parts, model.Scenario(60, 20, "None", 0))
            for run in (None, model.simulate(project)):
                with self.subTest(storage=storage, run=run is not None):
                    shown = self.open(project, run=run).browser.toPlainText()
                    state = shown.split("If all generation stops")[0]
                    self.assertIn("Available generation covers the current demand.", state)
                    self.assertNotIn("deficit", state)

    def test_readonly_preview_and_zero_storage(self):
        project = model.Project("Empty")
        d = self.open(project, mode="bus")
        self.assertFalse(d.time_controls.isVisible())
        self.assertIn("static budget figures", d.browser.toPlainText())
        self.assertTrue(
            any("Current configuration preview" in label.text() for label in d.findChildren(QLabel))
        )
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

    def test_balance_shows_the_static_margin_equation_inputs_and_result(self):
        d = self.open(model.Project("Static margin", []), mode="balance")
        neutral = stability.airframe().neutral_point_m
        mac = stability.airframe_wing().mac_m
        result = f"{fixed(100 * stability.static_margin(model.AIRFRAME_CG_M), 1)} % MAC"
        for depth in range(3):
            d.depth_tabs.setCurrentIndex(depth)
            text = d.browser.toPlainText()
            self.assertIn("Static margin", text)
            self.assertIn(result, text)
            self.assertIn(f"{_n(neutral)} m", text)
        self.assertIn(
            f"SM = (xNP − xCG) / c̄ = ({_n(neutral)} − {_n(model.AIRFRAME_CG_M)}) m / {_n(mac)} m = {result}",
            text,
        )
        self.assertIn("vortex-lattice", text)
        self.assertIn("static margin by", text)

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

    def test_fault_after_the_run_ends_is_a_warning_with_no_fault_sample(self):
        """The run never reaches a fault set after it ends, so no sample is its onset (review finding SC-07)."""
        project = model.default_project()
        project.scenario.fault, project.scenario.fault_min = "Generator outage", 1000.0
        d = self.open(project, run=model.simulate(project))
        context = next(
            label.text() for label in d.findChildren(QLabel) if "Run snapshot" in label.text()
        )
        self.assertIn("\nGenerator outage at 1,000 min (after the run ends) · 45 min · ", context)
        self.assertTrue(d.fault_warning.isVisible())
        self.assertEqual(d.fault_warning.textFormat(), Qt.PlainText)
        self.assertEqual(
            d.fault_warning.text(),
            "Warning: Generator outage at 1,000 min is after the run ends at "
            "45 min, so it does not happen in this run. The run has no fault sample.",
        )
        self.assertEqual(d.slider.value(), 0)
        self.assertIn("At 0 min · Nominal", d.browser.toPlainText())
        project.scenario.fault_min = 45.0  # the last sample, so inside the run
        d = self.open(project, run=model.simulate(project))
        self.assertFalse(d.fault_warning.isVisible())
        self.assertEqual(d.time_label.text(), "45 min")
        self.assertIn("At 45 min · Generator outage", d.browser.toPlainText())


if __name__ == "__main__":
    unittest.main()
