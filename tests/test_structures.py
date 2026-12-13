import os
import unittest
from math import inf

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio import model
from aerostudio.structures import G, MATERIALS, solve
from aerostudio.structures_panel import StructurePanel


class BenchTests(unittest.TestCase):
    def test_reference_point_mass(self):
        # Hand example: 200 × 20 × 10 mm steel bar, E=200 GPa, end mass 1 kg.
        r = solve(.200, .020, .010, 1, MATERIALS["steel304"], False)
        self.assertAlmostEqual(r.inertia_m4 * 1e9, 1.6666666667)
        self.assertAlmostEqual(r.moment_nm, 1.96133)
        self.assertAlmostEqual(r.stress_pa / 1e6, 5.88399)
        self.assertAlmostEqual(r.tip_m * 1000, .0784532)
        self.assertEqual(r.points[0], (0, 0))
        # Euler–Bernoulli end-load shape at halfway is 5/16 of tip deflection.
        self.assertAlmostEqual(r.points[40][1] / r.tip_m, 5/16)

    def test_distributed_weight_solution_and_zero_load(self):
        mat = MATERIALS["al5052"]
        span, width, depth = .4, .03, .012
        r = solve(span, width, depth, 0, mat)
        self.assertAlmostEqual(r.weight_n_m, mat.density_kg_m3 * width * depth * G)
        self.assertAlmostEqual(r.tip_m, r.weight_n_m * span**4 / (8 * mat.modulus_pa * r.inertia_m4))
        self.assertEqual(solve(span, width, depth, 0, mat, False).tip_m, 0)
        with self.assertRaises(ValueError):
            solve(span, width, 0, 0, mat)

    def test_yield_and_buckling_checks_flag_the_review_beams(self):
        # Review finding ENG-STR-1: all three beams were reported as passing the lab's screens.
        steel = solve(.600, .005, .020, 25, MATERIALS["steel304"])
        self.assertAlmostEqual(steel.stress_pa / 1e6, 445.5, delta=0.1)
        self.assertAlmostEqual(steel.safety_factor, 205 / 445.5, delta=0.001)
        aluminium = solve(.300, .005, .020, 25, MATERIALS["al5052"])
        self.assertAlmostEqual(aluminium.stress_pa / 1e6, 221.0, delta=0.1)
        self.assertAlmostEqual(aluminium.safety_factor, 160 / 221.0, delta=0.001)
        deep = solve(1.0, .005, .060, 25, MATERIALS["al5052"])
        # Hand check: Iy = hb³/12 = 6.25e-10 m⁴, J = hb³(1/3 - 0.21 b/h (1 - b⁴/12h⁴)) = 2.3687e-9 m⁴ and
        # G = 25.9 GPa, so P_cr = 4.013 sqrt(69.3e9 × 6.25e-10 × 25.9e9 × 2.3687e-9) / 1² = 206.9 N.
        self.assertAlmostEqual(deep.buckling_end_load_n, 206.9, delta=0.1)
        self.assertAlmostEqual(deep.buckling_weight_n, 12.85 / 4.013 * deep.buckling_end_load_n)
        self.assertAlmostEqual(deep.buckling_utilisation,
                               25 * G / deep.buckling_end_load_n + deep.beam_kg * G / deep.buckling_weight_n)
        self.assertGreater(deep.buckling_utilisation, 1)
        self.assertGreater(deep.safety_factor, 1.5)
        wide = solve(.400, .030, .010, 1, MATERIALS["al5052"])
        self.assertEqual((wide.buckling_end_load_n, wide.buckling_utilisation), (inf, 0))
        self.assertEqual(solve(.400, .030, .010, 0, MATERIALS["al5052"], False).safety_factor, inf)

    def test_cue_names_yield_buckling_and_what_it_does_not_check(self):
        _app = QApplication.instance() or QApplication([])
        w = StructurePanel()
        self.addCleanup(w.deleteLater)
        self.addCleanup(w.close)

        def cue(material, span, width, depth, mass):
            w.material.setCurrentIndex(w.material.findData(material))
            for spin, value in ((w.span, span), (w.width, width), (w.depth, depth), (w.mass, mass)):
                spin.setValue(value)
            return w.cue.text()
        for text in (cue("steel304", 600, 5, 20, 25), cue("al5052", 300, 5, 20, 25)):
            self.assertIn("so the beam yields", text)
            self.assertNotIn("passes", text)
        self.assertIn("so the beam would twist sideways", cue("al5052", 1000, 5, 60, 25))
        self.assertIn("No check flags this beam: safety factor", cue("al5052", 400, 30, 10, 1))
        self.assertIn("Not checked: fatigue, creep", w.cue.text())
        w.show_details.setChecked(True)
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
        self.assertAlmostEqual(w.plot.result.load_n, 2.5*G)
        self.assertEqual(w.span.value(), 350)
        self.assertEqual(w.material.currentData(), "pomc")
        self.assertFalse(w.mass.isEnabled())
        w.resize(820, 620)
        w.show()
        app.processEvents()
        self.assertFalse(w.grab().isNull())
        p.components.remove(sensor)
        w.bind(p)
        self.assertIsNone(w.load.currentData())
        self.assertTrue(w.mass.isEnabled())
