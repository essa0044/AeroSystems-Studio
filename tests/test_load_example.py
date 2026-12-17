import math
import unittest
from pathlib import Path

from aerostudio.load_analysis import analyze_loads, failure_sources
from aerostudio.model import load_project


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "two-bus-survey.json"


class TwoBusSurveyExampleTests(unittest.TestCase):
    def setUp(self):
        self.project = load_project(EXAMPLE)

    def test_normal_operating_points_match_hand_calculated_loads(self):
        cases = [
            ("cruise", "continuous", 135, 390),
            ("cruise", "5min", 135, 390),
            ("cruise", "5s", 135, 390),
            ("engine_start", "continuous", 135, 390),
            ("engine_start", "5min", 185, 440),
            ("engine_start", "5s", 305, 560),
        ]
        for phase, band, main_w, total_w in cases:
            with self.subTest(phase=phase, band=band):
                result = analyze_loads(self.project, phase, band, "normal")
                buses = {row.bus: row for row in result.buses}
                self.assertEqual(
                    (buses["main"].requested_w, buses["main"].served_w), (main_w, main_w)
                )
                self.assertEqual(
                    (buses["essential"].requested_w, buses["essential"].served_w), (255, 255)
                )
                self.assertEqual(
                    (result.generation_limit_w, result.generation_used_w), (600, total_w)
                )
                self.assertEqual((result.battery_limit_w, result.battery_used_w), (600, 0))
                self.assertEqual(
                    result.continuous_utilization_pct, 65 if band == "continuous" else None
                )

    def test_contingencies_match_hand_calculated_power_and_endurance(self):
        cases = {
            "generator-left": (300, 90, 120),
            "generator-right": (300, 90, 120),
            "battery-01": (390, 0, math.inf),
        }
        sources = failure_sources(self.project)
        self.assertEqual({source.id for source in sources}, set(cases))
        for source in sources:
            with self.subTest(source=source.id):
                result = analyze_loads(
                    self.project, "cruise", "continuous", "generator_failed", source.id
                )
                self.assertEqual(
                    (result.generation_used_w, result.battery_used_w, result.endurance_min),
                    cases[source.id],
                )
                essential = next(row for row in result.buses if row.bus == "essential")
                self.assertEqual((essential.served_w, essential.shortfall_w), (255, 0))
                # docs/electrical-loads.md: after either generator fails "Both buses remain fully powered";
                # with the battery failed "The two generators supply 390 W".
                main = next(row for row in result.buses if row.bus == "main")
                self.assertEqual((main.served_w, main.shed_w), (135, 0))

    def test_emergency_uses_battery_to_serve_essential_bus_only(self):
        result = analyze_loads(self.project, "emergency", "continuous", "emergency")
        buses = {row.bus: row for row in result.buses}
        self.assertEqual((buses["main"].served_w, buses["main"].shed_w), (0, 135))
        self.assertEqual((buses["essential"].served_w, buses["essential"].shortfall_w), (255, 0))
        self.assertEqual((result.generation_limit_w, result.battery_used_w), (0, 255))
        self.assertAlmostEqual(result.endurance_min, 42.3529411765)
        self.assertEqual(result.target_min, 30)
        self.assertTrue(result.target_met)


if __name__ == "__main__":
    unittest.main()
