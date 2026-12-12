import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path

from aerostudio.model import Component, Project, analyze, load_project, mass_properties


class MassPropertiesTests(unittest.TestCase):
    def test_empty_airframe(self):
        project = Project("Empty airframe")
        properties = mass_properties(project)
        self.assertEqual(properties.mass_kg, 690.0)
        self.assertAlmostEqual(properties.moment_kg_m, 2173.5)
        self.assertAlmostEqual(properties.cg_m, 3.15)
        self.assertAlmostEqual(properties.pitch_inertia_kg_m2, 1552.5)
        self.assertAlmostEqual(properties.margin_m, 0.30)
        self.assertEqual(properties.status, "within")
        with self.assertRaises(FrozenInstanceError):
            properties.cg_m = 0.0

    def test_point_masses_and_budget_share_cg(self):
        front = Component("front", "sensor", "Forward sensor", 1.65, mass_kg=30.0)
        rear = Component("rear", "sensor", "Disconnected aft sensor", 6.15, enabled=False, mass_kg=15.0)
        project = Project("Centered installation", [front, rear])
        properties = mass_properties(project)
        self.assertEqual(properties.mass_kg, 735.0)
        self.assertAlmostEqual(properties.moment_kg_m, 2315.25)
        self.assertAlmostEqual(properties.cg_m, 3.15)
        self.assertAlmostEqual(properties.pitch_inertia_kg_m2, 1755.0)
        self.assertAlmostEqual(properties.margin_m, 0.30)
        self.assertEqual(properties.status, "within")
        budget = analyze(project)
        self.assertEqual((budget.mass_kg, budget.cg_m), (properties.mass_kg, properties.cg_m))
        rear.enabled = True
        self.assertEqual(mass_properties(project), properties)
        self.assertGreater(analyze(project).load_w, budget.load_w)

    def test_cg_limits_and_signed_margin(self):
        for station, cg, margin, status in (
            (0.0, 2173.5 / 790.0, 2173.5 / 790.0 - 2.85, "forward"),
            (0.7799999, 2.85 - 0.00001 / 790.0, -0.00001 / 790.0, "forward"),
            (0.78, 2.85, 0.0, "forward-limit"),
            (5.52, 3.45, 0.0, "aft-limit"),
            (5.5200001, 3.45 + 0.00001 / 790.0, -0.00001 / 790.0, "aft"),
            (8.0, 2973.5 / 790.0, 3.45 - 2973.5 / 790.0, "aft"),
        ):
            with self.subTest(station=station):
                component = Component("payload", "sensor", "Payload", station, mass_kg=100.0)
                properties = mass_properties(Project("Limit case", [component]))
                self.assertAlmostEqual(properties.cg_m, cg, places=12)
                self.assertAlmostEqual(properties.margin_m, margin, places=12)
                self.assertEqual(properties.status, status)
                expected_inertia = 1552.5 + (690.0 * 100.0 / 790.0) * (station - 3.15)**2
                self.assertAlmostEqual(properties.pitch_inertia_kg_m2, expected_inertia)
                if margin == 0.0:
                    self.assertEqual(properties.margin_m, 0.0)

    def test_legacy_project_uses_catalogue_masses(self):
        example = Path(__file__).resolve().parents[1] / "examples" / "survey-nominal.json"
        project = load_project(example)
        before = mass_properties(project)
        sensor = next(part for part in project.components if part.kind == "sensor")
        self.assertIsNone(sensor.mass_kg)
        sensor.enabled = False
        self.assertEqual(mass_properties(project), before)
        sensor.mass_kg = 0.0
        after = mass_properties(project)
        self.assertEqual(before.mass_kg - after.mass_kg, 7.5)
        self.assertAlmostEqual(before.moment_kg_m - after.moment_kg_m, 28.875)


if __name__ == "__main__":
    unittest.main()
