import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path

from aerostudio.model import Component, Project, analyze, load_project, mass_properties

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"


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
        rear = Component(
            "rear", "sensor", "Disconnected aft sensor", 6.15, enabled=False, mass_kg=15.0
        )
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
                expected_inertia = 1552.5 + (690.0 * 100.0 / 790.0) * (station - 3.15) ** 2
                self.assertAlmostEqual(properties.pitch_inertia_kg_m2, expected_inertia)
                if margin == 0.0:
                    self.assertEqual(properties.margin_m, 0.0)

    def test_loading_bench_example_reproduces_the_worked_exercise(self):
        # Project → Open project reads the file with load_project (Studio.open_project).
        project = load_project(EXAMPLES / "cg-loading-bench.json")
        (mass,) = project.components
        # docs/mass-properties.md: "The 69 kg test mass starts at 6.45 m."
        self.assertEqual(
            (mass.label, mass.mass_kg, mass.station_m), ("Movable test mass", 69.0, 6.45)
        )
        start = mass_properties(project)
        self.assertEqual(start.mass_kg, 759.0)  # "Dividing the combined 2,618.55 kg·m by 759 kg"
        self.assertAlmostEqual(start.moment_kg_m, 2618.55, places=2)  # "the combined 2,618.55 kg·m"
        self.assertAlmostEqual(
            start.cg_m, 3.450, places=3
        )  # "gives 3.45 m, exactly at the aft boundary"
        # "The signed margin is 0 m." README: the CG starts "exactly on the aft limit".
        self.assertEqual((start.margin_m, start.status), (0.0, "aft-limit"))
        self.assertAlmostEqual(start.pitch_inertia_kg_m2, 2235.6, places=1)  # "= 2,235.6 kg·m²"

        mass.station_m = 7.55  # "Move the test mass to 7.55 m"
        moved = mass_properties(project)
        self.assertAlmostEqual(
            moved.moment_kg_m, 2694.45, places=2
        )  # "increase the total moment to 2,694.45 kg·m"
        self.assertAlmostEqual(moved.cg_m, 3.550, places=3)  # "The loaded CG shifts to 3.55 m"
        # "the margin becomes −0.10 m". README: the CG ends "0.100 m beyond" the aft limit.
        self.assertAlmostEqual(moved.margin_m, -0.100, places=3)
        self.assertEqual(moved.status, "aft")
        self.assertAlmostEqual(moved.pitch_inertia_kg_m2, 2766.9, places=1)  # "= 2,766.9 kg·m²"

        # "two 34.5 kg masses at stations 0.15 m and 6.15 m ... the CG is centred with a +0.30 m margin"
        project.components = [
            replace(mass, id=f"half-{x}", mass_kg=34.5, station_m=x) for x in (0.15, 6.15)
        ]
        centred = mass_properties(project)
        self.assertEqual(centred.mass_kg, 759.0)
        self.assertAlmostEqual(centred.cg_m, 3.15, places=2)
        self.assertAlmostEqual(centred.margin_m, 0.30, places=2)
        self.assertAlmostEqual(
            centred.pitch_inertia_kg_m2, 2173.5, places=1
        )  # "yielding 2,173.5 kg·m²"
        # "Placing the same total mass at the CG would ... give 1,552.5 kg·m² of pitch inertia."
        project.components = [replace(mass, station_m=3.15)]
        self.assertAlmostEqual(mass_properties(project).pitch_inertia_kg_m2, 1552.5, places=1)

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
