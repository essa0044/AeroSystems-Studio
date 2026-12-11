import csv
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio.aero_lab import WingCase, atmosphere, polar_curve, section_point, solve, tunnel_runs
from aerostudio.aero_lab_panel import AeroLabPanel


class WingStudyTests(unittest.TestCase):
    def test_coesa_against_published_pds_atmosphere_table(self):
        for height, temperature, pressure, density in [
            (0, 288.15, 101325, 1.2250),
            (1000, 281.65, 89874.5705, 1.1116),
            (3000, 268.65, 70108.5447, .9091),
        ]:
            with self.subTest(height=height):
                result = atmosphere(height)
                self.assertAlmostEqual(result.temperature_k, temperature, delta=.01)
                self.assertAlmostEqual(result.pressure_pa, pressure, delta=1)
                self.assertAlmostEqual(result.density_kg_m3, density, delta=.0001)

    def test_uiuc_table_knot_and_omitted_run_cross_check(self):
        all_runs = tunnel_runs()
        self.assertEqual(sum(len(run.points) for run in all_runs),76)
        p = section_point(polar_curve(199604)[0], 4.15)
        self.assertEqual((p.cl,p.cd), (.779,.0141))
        omitted = tuple(run for run in all_runs if run.reynolds != 199604)
        held_out = section_point(polar_curve(199604, omitted)[0], 4.15)
        self.assertAlmostEqual(held_out.cl,.76489,places=5)
        self.assertAlmostEqual(held_out.cd,.01963,places=5)

    def test_induced_drag_and_inverse_lift_condition(self):
        case = WingCase()
        direct = solve(case)
        inverse = solve(replace(case, mass_kg=direct.lift_n/9.80665, balance_lift=True))
        self.assertAlmostEqual(inverse.weight_n,inverse.lift_n)
        self.assertAlmostEqual(inverse.operating_point.alpha_deg,case.effective_alpha_deg)
        self.assertGreater(direct.geometric_alpha_deg, case.effective_alpha_deg)
        lower_efficiency = solve(replace(case,span_efficiency=.65))
        self.assertEqual(lower_efficiency.lift_n, direct.lift_n)
        self.assertGreater(lower_efficiency.induced_drag_n, direct.induced_drag_n)

    def test_outside_measured_angles_and_reynolds_are_rejected(self):
        for changes in ({"speed_m_s":1}, {"effective_alpha_deg":18}, {"altitude_m":12000},
                        {"balance_lift":True, "mass_kg":90}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                solve(replace(WingCase(), **changes))

    def test_student_workflow(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(820,680)
            panel.show()
            app.processEvents()
            self.assertIsNotNone(panel.result)
            panel.mode.setCurrentIndex(1)
            self.assertAlmostEqual(panel.result.lift_n, panel.result.weight_n)
            self.assertFalse(panel.inputs["effective_alpha_deg"].isEnabled())
            panel.pick_angle(3.2)
            self.assertEqual(panel.result.operating_point.alpha_deg, 3.2)
            panel.inspector.setChecked(True)
            self.assertIn("0.779", panel.notes.text())
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory)/"polar.csv"
                with patch.object(QFileDialog,"getSaveFileName",return_value=(str(file),"")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
                self.assertEqual(len(rows), len(panel.result.curve)+1)
                self.assertEqual(rows[0]["row_type"], "operating_point")
                self.assertAlmostEqual(float(rows[0]["sample_alpha_deg"]), 3.2)
                self.assertEqual(rows[0]["section"], "E387 (C)")
            panel.inputs["speed_m_s"].setValue(1)
            self.assertIsNone(panel.plot.result)
            self.assertFalse(panel.export.isEnabled())
            panel.reset()
            self.assertIsNotNone(panel.result)
        finally:
            panel.close()

    def test_reset_from_level_lift_restores_every_default(self):
        # Review finding ENG-AERO-1: Reset used to leave the solved level-lift angle in place.
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.show()
            app.processEvents()
            fresh = panel.result
            panel.mode.setCurrentIndex(1)
            panel.inputs["mass_kg"].setValue(4.2)
            panel.inputs["speed_m_s"].setValue(17)
            self.assertNotAlmostEqual(panel.inputs["effective_alpha_deg"].value(), WingCase().effective_alpha_deg)
            panel.reset()
            self.assertEqual(panel.mode.currentIndex(), 0)
            self.assertTrue(panel.inputs["effective_alpha_deg"].isEnabled())
            for name, spin in panel.inputs.items():
                self.assertAlmostEqual(spin.value(), getattr(WingCase(), name), msg=name)
            self.assertEqual(panel.case(), WingCase())
            self.assertAlmostEqual(panel.result.lift_n, fresh.lift_n)
            self.assertAlmostEqual(panel.result.operating_point.alpha_deg, WingCase().effective_alpha_deg)
        finally:
            panel.close()
