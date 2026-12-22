import csv
import os
import tempfile
import unittest
from math import inf
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from aerostudio import model
from aerostudio.structures import G, MATERIALS, solve
from aerostudio import __version__
from aerostudio.structures_panel import StructurePanel
from tests.test_page import offered


class BenchTests(unittest.TestCase):
    def test_reference_point_mass(self):
        # Hand example: 200 × 20 × 10 mm steel bar, E=200 GPa, end mass 1 kg.
        r = solve(0.200, 0.020, 0.010, 1, MATERIALS["steel304"], False)
        self.assertAlmostEqual(r.inertia_m4 * 1e9, 1.6666666667)
        self.assertAlmostEqual(r.moment_nm, 1.96133)
        self.assertAlmostEqual(r.stress_pa / 1e6, 5.88399)
        self.assertAlmostEqual(r.tip_m * 1000, 0.0784532)
        self.assertEqual(r.points[0], (0, 0))
        # Euler–Bernoulli end-load shape at halfway is 5/16 of tip deflection.
        self.assertAlmostEqual(r.points[40][1] / r.tip_m, 5 / 16)

    def test_distributed_weight_solution_and_zero_load(self):
        mat = MATERIALS["al5052"]
        span, width, depth = 0.4, 0.03, 0.012
        r = solve(span, width, depth, 0, mat)
        self.assertAlmostEqual(r.weight_n_m, mat.density_kg_m3 * width * depth * G)
        self.assertAlmostEqual(
            r.tip_m, r.weight_n_m * span**4 / (8 * mat.modulus_pa * r.inertia_m4)
        )
        self.assertEqual(solve(span, width, depth, 0, mat, False).tip_m, 0)
        with self.assertRaises(ValueError):
            solve(span, width, 0, 0, mat)

    def test_end_load_and_self_weight_combine_by_superposition(self):
        # Review finding ENG-TEST-1: the end mass and the beam's own weight act together. Linear bending adds
        # the two cases: tip deflection P L^3/3EI + w L^4/8EI, root moment P L + w L^2/2 and stress M c/I.
        steel = MATERIALS["steel304"]
        span, width, depth, end_kg = 0.4, 0.03, 0.01, 4.0
        both = solve(span, width, depth, end_kg, steel)
        end_only = solve(span, width, depth, end_kg, steel, self_weight=False)
        weight_only = solve(span, width, depth, 0, steel)
        self.assertAlmostEqual(both.tip_m, end_only.tip_m + weight_only.tip_m, delta=1e-12)
        self.assertAlmostEqual(
            both.moment_nm, end_only.moment_nm + weight_only.moment_nm, delta=1e-9
        )
        for (x, combined), (_, end), (_, weight) in zip(
            both.points, end_only.points, weight_only.points
        ):
            self.assertAlmostEqual(combined, end + weight, delta=1e-12, msg=f"x = {x} m")
        inertia = width * depth**3 / 12  # m^4
        rigidity = steel.modulus_pa * inertia  # N m^2
        point_n = end_kg * G
        line_n_per_m = steel.density_kg_m3 * width * depth * G
        self.assertAlmostEqual(
            both.tip_m,
            point_n * span**3 / (3 * rigidity) + line_n_per_m * span**4 / (8 * rigidity),
            delta=1e-12,
        )
        self.assertAlmostEqual(
            both.moment_nm, point_n * span + line_n_per_m * span**2 / 2, delta=1e-9
        )
        self.assertAlmostEqual(both.stress_pa, both.moment_nm * (depth / 2) / inertia, delta=1e-3)

    def test_yield_and_buckling_checks_flag_the_review_beams(self):
        # Review finding ENG-STR-1: all three beams were reported as passing the lab's screens.
        steel = solve(0.600, 0.005, 0.020, 25, MATERIALS["steel304"])
        self.assertAlmostEqual(steel.stress_pa / 1e6, 445.5, delta=0.1)
        self.assertAlmostEqual(steel.safety_factor, 205 / 445.5, delta=0.001)
        aluminium = solve(0.300, 0.005, 0.020, 25, MATERIALS["al5052"])
        self.assertAlmostEqual(aluminium.stress_pa / 1e6, 221.0, delta=0.1)
        self.assertAlmostEqual(aluminium.safety_factor, 160 / 221.0, delta=0.001)
        deep = solve(1.0, 0.005, 0.060, 25, MATERIALS["al5052"])
        # Hand check: Iy = hb³/12 = 6.25e-10 m⁴, J = hb³(1/3 - 0.21 b/h (1 - b⁴/12h⁴)) = 2.3687e-9 m⁴ and
        # G = 25.9 GPa, so P_cr = 4.013 sqrt(69.3e9 × 6.25e-10 × 25.9e9 × 2.3687e-9) / 1² = 206.9 N.
        self.assertAlmostEqual(deep.buckling_end_load_n, 206.9, delta=0.1)
        self.assertAlmostEqual(deep.buckling_weight_n, 12.85 / 4.013 * deep.buckling_end_load_n)
        self.assertAlmostEqual(
            deep.buckling_utilisation,
            25 * G / deep.buckling_end_load_n + deep.beam_kg * G / deep.buckling_weight_n,
        )
        self.assertGreater(deep.buckling_utilisation, 1)
        self.assertGreater(deep.safety_factor, 1.5)
        wide = solve(0.400, 0.030, 0.010, 1, MATERIALS["al5052"])
        self.assertEqual((wide.buckling_end_load_n, wide.buckling_utilisation), (inf, 0))
        self.assertEqual(
            solve(0.400, 0.030, 0.010, 0, MATERIALS["al5052"], False).safety_factor, inf
        )

    def test_cue_names_yield_buckling_and_what_it_does_not_check(self):
        _app = QApplication.instance() or QApplication([])
        w = StructurePanel()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)

        def cue(material, span, width, depth, mass):
            w.material.setCurrentIndex(w.material.findData(material))
            for spin, value in (
                (w.span, span),
                (w.width_input, width),
                (w.depth_input, depth),
                (w.mass, mass),
            ):
                spin.setValue(value)
            self.assertIn("Not checked: fatigue, creep", w.cue.text())
            return w.warning.text()

        for flagged in (
            cue("steel304", 600, 5, 20, 25),
            cue("al5052", 300, 5, 20, 25),
        ):
            self.assertIn("so the beam yields", flagged)
        self.assertIn("so the beam would twist sideways", cue("al5052", 1000, 5, 60, 25))
        self.assertTrue(offered(w.warning))
        self.assertNotIn("No check flags", w.cue.text())
        self.assertEqual(cue("al5052", 400, 30, 10, 1), "")
        self.assertFalse(offered(w.warning))
        self.assertTrue(w.cue.text().startswith("No check flags this beam. Not checked: "))
        self.assertIn(
            "L/h below 10 (here 40), tip deflection above 5% of span (here 0.34%)", w.details.text()
        )
        self.assertIn("AS/NZS 1734", w.details.text())
        self.assertIn("at least as wide as it is deep", w.details.text())

    def test_binding_preserves_choices_and_updates_end_mass(self):
        app = QApplication.instance() or QApplication([])
        p = model.default_project()
        w = StructurePanel()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)
        w.bind(p)
        sensor = next(c for c in p.components if c.kind == "sensor")
        w.load.setCurrentIndex(w.load.findData(sensor.id))
        w.material.setCurrentIndex(w.material.findData("pomc"))
        w.span.setValue(350)
        sensor.mass_kg = 2.5
        w.bind(p)
        self.assertEqual(w.load.currentData(), sensor.id)
        self.assertAlmostEqual(w.plot.result.load_n, 2.5 * G)
        self.assertEqual(w.span.value(), 350)
        self.assertEqual(w.material.currentData(), "pomc")
        self.assertFalse(offered(w.mass))  # the component has a mass of its own
        w.resize(820, 620)
        w.show()
        app.processEvents()
        self.assertFalse(w.grab().isNull())
        p.components.remove(sensor)
        w.bind(p)
        self.assertIsNone(w.load.currentData())
        self.assertTrue(offered(w.mass))


class PanelControlTests(unittest.TestCase):
    def setUp(self):
        self.app = QApplication.instance() or QApplication([])
        self.w = StructurePanel()
        self.addCleanup(self.w.deleteLater)
        self.addCleanup(self.w.close)

    def test_no_attribute_shadows_a_qt_method(self):
        # Review findings ENG-STR-3 and SHELL-16: self.width and self.depth replaced QWidget.width() and depth().
        self.assertIsInstance(self.w.width(), int)
        self.assertIsInstance(self.w.depth(), int)
        clashes = [
            name
            for name, value in vars(self.w).items()
            if callable(getattr(QWidget, name, None)) and not callable(value)
        ]
        self.assertEqual(clashes, [])
        self.assertEqual(self.w.width_input.value(), 30)
        self.assertEqual(self.w.depth_input.value(), 10)

    def test_pinned_baseline_stays_while_inputs_change_and_shares_the_scale(self):
        # Review finding ENG-STR-2: the scale followed each tip deflection, so a depth change looked identical.
        w = self.w
        w.weight.setChecked(False)
        self.assertIsNone(w.plot.baseline)
        self.assertFalse(offered(w.clear_baseline) or offered(w.pinned))
        free_scale = w.plot.scale_mm()
        w.pin_baseline.click()
        base_tip = w.plot.result.tip_m
        self.assertEqual(w.plot.baseline, w.plot.result)
        self.assertTrue(offered(w.clear_baseline) and offered(w.pinned))
        w.depth_input.setValue(20)
        self.assertAlmostEqual(w.plot.baseline.tip_m, base_tip)
        self.assertAlmostEqual(w.plot.result.tip_m, base_tip / 8, delta=1e-9)
        # The deeper beam is drawn on the baseline's scale, 1.15 times its tip deflection, not on its own.
        self.assertAlmostEqual(w.plot.scale_mm(), 1000 * base_tip * 1.15)
        self.assertAlmostEqual(w.plot.scale_mm(), free_scale)
        self.assertTrue(w.pinned.text().startswith("Baseline (dashed): tip deflection "))
        self.assertIn("depth 10 mm, end mass 1 kg, self-weight off", w.pinned.text())
        w.show()
        self.app.processEvents()
        self.assertFalse(w.plot.grab().isNull())
        w.clear_baseline.click()
        self.assertIsNone(w.plot.baseline)
        self.assertFalse(offered(w.clear_baseline) or offered(w.pinned))
        self.assertAlmostEqual(w.plot.scale_mm(), 1000 * w.plot.result.tip_m * 1.15)

    def test_lock_scale_holds_the_scale_and_grows_only_to_fit(self):
        w = self.w
        w.weight.setChecked(False)
        w.lock_scale.setChecked(True)
        locked = w.plot.scale_mm()
        w.depth_input.setValue(20)
        self.assertAlmostEqual(w.plot.scale_mm(), locked)
        w.depth_input.setValue(5)  # a more flexible beam must still fit
        self.assertAlmostEqual(w.plot.scale_mm(), 1000 * w.plot.result.tip_m * 1.15)
        w.lock_scale.setChecked(False)
        w.depth_input.setValue(20)
        self.assertAlmostEqual(w.plot.scale_mm(), 1000 * w.plot.result.tip_m * 1.15)

    def export(self, name="beam.csv"):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        file = Path(folder.name) / name
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")) as dialog:
            self.w.export_csv.click()
        self.assertEqual(dialog.call_args.args[2], "cantilever-deflection.csv")
        with open(file, newline="", encoding="utf-8") as handle:
            return list(csv.DictReader(handle))

    def test_export_writes_units_inputs_and_material_source(self):
        w = self.w
        w.material.setCurrentIndex(w.material.findData("steel304"))
        w.span.setValue(200)
        w.width_input.setValue(20)
        w.depth_input.setValue(10)
        w.mass.setValue(1)
        w.weight.setChecked(False)
        rows = self.export()
        self.assertEqual(len(rows), 81)
        first = rows[0]
        for column in (
            "row_type",
            "x_mm",
            "deflection_mm",
            "tip_deflection_mm",
            "root_stress_mpa",
            "span_mm",
            "width_mm",
            "depth_mm",
            "end_mass_kg",
            "material_source",
            "studio_version",
        ):
            self.assertIn(column, first)
        self.assertEqual({r["row_type"] for r in rows}, {"current"})
        self.assertEqual((float(first["x_mm"]), float(first["deflection_mm"])), (0, 0))
        self.assertAlmostEqual(float(rows[-1]["x_mm"]), 200)
        self.assertAlmostEqual(
            float(rows[-1]["deflection_mm"]), 0.0784532, places=6
        )  # hand example above
        self.assertAlmostEqual(float(first["root_stress_mpa"]), 5.88399, places=4)
        self.assertEqual(
            (first["span_mm"], first["width_mm"], first["depth_mm"], first["end_mass_kg"]),
            ("200", "20", "10", "1"),
        )
        self.assertEqual(first["self_weight_included"], "false")
        self.assertEqual(first["material"], MATERIALS["steel304"].name)
        self.assertEqual(first["material_source"], MATERIALS["steel304"].source)
        self.assertEqual(first["studio_version"], __version__)

    def test_export_includes_the_pinned_baseline_with_its_own_inputs(self):
        w = self.w
        w.weight.setChecked(False)
        w.pin_baseline.click()
        w.depth_input.setValue(20)
        rows = self.export()
        self.assertEqual(len(rows), 162)
        base = [r for r in rows if r["row_type"] == "baseline"]
        now = [r for r in rows if r["row_type"] == "current"]
        self.assertEqual((len(base), len(now)), (81, 81))
        self.assertEqual((base[0]["depth_mm"], now[0]["depth_mm"]), ("10", "20"))
        self.assertAlmostEqual(
            float(base[-1]["deflection_mm"]) / float(now[-1]["deflection_mm"]), 8
        )

    def test_export_cancel_writes_nothing(self):
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            self.w.export_csv.click()
