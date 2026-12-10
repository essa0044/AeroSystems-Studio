import os
import unittest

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
