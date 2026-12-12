import csv
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio.aero_lab import (WingCase, atmosphere, polar_curve, section_point, solve, steep_segments,
                                 tunnel_runs)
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
        # Straight-line interpolation in Re and cd gave 0.76489 (-1.81 %) and 0.01963 (+39.2 %).
        self.assertAlmostEqual(held_out.cl,.77377,places=5)
        self.assertAlmostEqual(held_out.cd,.01564,places=5)

    def test_log_reynolds_interpolation_predicts_a_held_out_run(self):
        # Review finding ENG-AERO-2: straight-line interpolation gave a mean drag error of +21.5 %
        # (RMSE 25.5 %) across the held-out run's angles.
        runs = tunnel_runs()
        held = next(run for run in runs if run.reynolds == 199604)
        curve = polar_curve(held.reynolds, tuple(run for run in runs if run is not held))[0]
        errors = [section_point(curve, p.alpha_deg).cd / p.cd - 1 for p in held.points
                  if curve[0].alpha_deg <= p.alpha_deg <= curve[-1].alpha_deg]
        self.assertEqual(len(errors), 15)
        self.assertAlmostEqual(sum(errors) / len(errors), 0.067, delta=0.005)
        self.assertAlmostEqual((sum(e * e for e in errors) / len(errors)) ** 0.5, 0.087, delta=0.005)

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

    def test_steep_segments_flag_the_laminar_bubble_jump(self):
        # Review finding ENG-AERO-3: lift jumps 0.760 -> 1.064 and drag falls 0.0844 -> 0.0356.
        runs = {run.reynolds: run for run in tunnel_runs()}
        self.assertEqual(steep_segments(runs[59885].points), ((7.11, 8.29),))
        for reynolds in (99744, 199604, 299856):
            self.assertEqual(steep_segments(runs[reynolds].points), ())
        # Re 80,000 gives the 59,885 run 43 % of the weight, so the blend inherits most of the jump, merged
        # into one range. Its last 0.07 deg, from 8.22 deg, falls just under the slope threshold.
        curve, _ = polar_curve(80000)
        self.assertEqual(steep_segments(curve), ((7.11, 8.22),))

    def test_level_lift_inside_the_jump_is_flagged_shaded_and_exported(self):
        glider = WingCase(speed_m_s=9, chord_m=0.10, area_m2=0.10, mass_kg=0.45, balance_lift=True)
        result = solve(glider)
        self.assertAlmostEqual(result.operating_point.alpha_deg, 7.57, delta=0.01)
        self.assertEqual(result.steep_range, (7.11, 8.29))
        self.assertIsNone(solve(WingCase()).steep_range)
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(820, 680)
            panel.show()
            panel.mode.setCurrentIndex(1)
            for name, value in (("chord_m", 0.10), ("area_m2", 0.10), ("speed_m_s", 9), ("mass_kg", 0.45)):
                panel.inputs[name].setValue(value)
            app.processEvents()
            self.assertEqual(panel.result.steep_range, (7.11, 8.29))
            self.assertIn("Unmeasured regime change: 7.57° lies between the measured angles 7.11° and 8.29°",
                          panel.condition.text())
            self.assertIn("Shaded angles", panel.legend.text())
            image = panel.plot.grab().toImage()
            bounds, curve = panel.plot.area(), panel.result.curve
            def pixel_at(angle):
                x = bounds.left() + bounds.width() * (angle - curve[0].alpha_deg) / (curve[-1].alpha_deg - curve[0].alpha_deg)
                return image.pixelColor(int(x), int(bounds.top()) + 4)
            self.assertGreater(pixel_at(7.7).red(), pixel_at(3.0).red() + 30)
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory)/"polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
            self.assertEqual(rows[0]["inside_steep_segment"], "True")
            for row in rows[1:]:  # knots blended from the other run at 7.15 and 8.22 deg fall inside too
                inside = 7.11 < float(row["sample_alpha_deg"]) < 8.29
                self.assertEqual(row["inside_steep_segment"], str(inside), row["sample_alpha_deg"])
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
