import math
import unittest
from pathlib import Path

from aerostudio.load_analysis import LOAD_STATES, analyze_loads, failure_sources
from aerostudio.model import LOAD_PHASES, LOAD_TIME_BANDS, load_project, make_component


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "survey-generator-outage.json"


class LoadAnalysisTests(unittest.TestCase):
    def setUp(self):
        self.project = load_project(EXAMPLE)

    def case(self, state="normal", *, phase="cruise", band="continuous", failure=None):
        return analyze_loads(self.project, phase, band, state, failure)

    def test_survey_aircraft_matches_hand_calculated_load_table(self):
        normal = self.case()
        failed = self.case("generator_failed", failure="generator-01")
        emergency = self.case("emergency")
        self.assertEqual(normal.generation_used_w, 390)
        self.assertEqual(normal.battery_used_w, 0)
        self.assertAlmostEqual(normal.continuous_utilization_pct, 390 / 900 * 100)
        self.assertEqual(normal.endurance_min, math.inf)
        self.assertEqual(failed.generation_limit_w, 0)
        self.assertEqual(failed.battery_limit_w, 600)
        self.assertEqual(failed.battery_used_w, 390)
        self.assertAlmostEqual(failed.endurance_min, 180 / 390 * 60)
        self.assertEqual(emergency.battery_used_w, 255)
        self.assertAlmostEqual(emergency.endurance_min, 180 / 255 * 60)
        self.assertEqual(emergency.target_min, 30)
        self.assertTrue(emergency.target_met)
        self.project.emergency_target_min = 45
        self.assertFalse(self.case("emergency").target_met)
        buses = {row.bus: row for row in emergency.buses}
        main, essential = buses["main"], buses["essential"]
        self.assertEqual(
            (main.requested_w, main.served_w, main.shed_w, main.shortfall_w), (135, 0, 135, 0)
        )
        self.assertEqual(
            (essential.requested_w, essential.served_w, essential.shed_w, essential.shortfall_w),
            (255, 255, 0, 0),
        )

    def test_each_single_source_failure_preserves_essential_bus(self):
        for source in failure_sources(self.project):
            with self.subTest(source=source.id):
                result = self.case("generator_failed", failure=source.id)
                essential = next(row for row in result.buses if row.bus == "essential")
                self.assertEqual(essential.served_w, 255)
                self.assertEqual(essential.shortfall_w, 0)
        battery_failed = self.case("generator_failed", failure="battery-01")
        self.assertEqual(battery_failed.battery_limit_w, 0)
        self.assertEqual(battery_failed.endurance_min, math.inf)
        with self.assertRaises(ValueError):
            self.case("generator_failed", failure="sensor-01")

    def test_phase_and_time_band_filtering(self):
        sensor = next(part for part in self.project.components if part.kind == "sensor")
        sensor.load_phases = ("cruise",)
        sensor.load_time_band = "5min"
        radio = next(part for part in self.project.components if part.kind == "radio")
        radio.load_time_band = "5s"
        for phase in LOAD_PHASES:
            for band in LOAD_TIME_BANDS:
                for state in LOAD_STATES:
                    with self.subTest(phase=phase, band=band, state=state):
                        result = self.case(state, phase=phase, band=band)
                        rows = {row.component_id for row in result.loads}
                        self.assertEqual(
                            "sensor-01" in rows, phase == "cruise" and band != "continuous"
                        )
                        self.assertEqual("radio-01" in rows, band == "5s")
                        if band != "continuous":
                            self.assertIsNone(result.endurance_min)
                        if band != "continuous" or state != "normal":
                            self.assertIsNone(result.continuous_utilization_pct)

    def test_priority_uses_complete_loads_and_reports_unavailable_endurance(self):
        battery = next(part for part in self.project.components if part.kind == "battery")
        battery.enabled = False
        auxiliary = make_component("generator")
        auxiliary.generation_w = 210
        self.project.components.append(auxiliary)
        result = self.case("generator_failed", failure="generator-01")
        self.assertEqual(result.generation_used_w, 210)
        self.assertEqual(result.battery_used_w, 0.0)
        rows = {row.component_id: row for row in result.loads}
        self.assertEqual(rows["avionics-01"].served_w, 145)
        self.assertEqual(rows["radio-01"].served_w, 65)
        self.assertEqual(rows["cooling-01"].shortfall_w, 45)
        self.assertEqual(rows["sensor-01"].shed_w, 135)
        self.assertIsNone(result.endurance_min)
        self.assertFalse(self.case("emergency").target_met)

    def test_empty_essential_bus_does_not_pass_an_endurance_target(self):
        for part in self.project.components:
            part.load_bus = "main"
        emergency = self.case("emergency")
        self.assertEqual(emergency.endurance_min, math.inf)
        self.assertIsNone(emergency.target_met)

    def test_priority_within_bus_overrides_installation_order(self):
        recorder = make_component("recorder")
        recorder.load_priority = 1
        self.project.components.append(recorder)
        generator = next(part for part in self.project.components if part.kind == "generator")
        generator.generation_w = 390
        result = self.case("generator_failed", failure="battery-01")
        rows = {row.component_id: row for row in result.loads}
        self.assertEqual(rows[recorder.id].served_w, 55)
        self.assertEqual(rows["sensor-01"].shed_w, 135)
        self.assertEqual(result.generation_used_w, 310)

    def test_utilization_uses_requested_continuous_watts(self):
        generator = next(part for part in self.project.components if part.kind == "generator")
        generator.generation_w = 300
        self.assertAlmostEqual(self.case().continuous_utilization_pct, 130)
        generator.generation_w = 0
        self.assertIsNone(self.case().continuous_utilization_pct)


if __name__ == "__main__":
    unittest.main()
