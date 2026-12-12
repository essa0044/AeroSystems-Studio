import unittest
from pathlib import Path

from aerostudio.load_analysis import analyze_loads
from aerostudio.model import load_project, simulate


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "battery-temperature-bench.json"


class BatteryBenchTests(unittest.TestCase):
    def test_temperature_endpoints_in_worksheet_and_time_history(self):
        project = load_project(EXAMPLE)
        # CSPower specifies capacity fractions at the 10-hour load (1.38 A).
        for ambient_c, minutes in ((-15, 390), (0, 510), (25, 600), (40, 612)):
            with self.subTest(ambient_c=ambient_c):
                project.scenario.ambient_c = ambient_c
                worksheet = analyze_loads(project, "cruise", "continuous", "normal")
                self.assertAlmostEqual(worksheet.battery_used_w, 16.56)
                self.assertAlmostEqual(worksheet.endurance_min, minutes)
                history = simulate(project)
                empty = next(row for row in history.samples if row.soc_pct == 0)
                self.assertEqual(empty.time_min, minutes)
                at_cutoff = [row for row in history.samples if abs(row.time_min - minutes) < 1e-8]
                self.assertEqual(at_cutoff, [empty])
                self.assertAlmostEqual(empty.unserved_w, 16.56)
                unmet_wh = 16.56 * (project.scenario.duration_min - minutes) / 60
                self.assertAlmostEqual(history.energy_unserved_wh, unmet_wh)

    def test_lower_discharge_rate_recovers_twenty_hour_rating(self):
        project = load_project(EXAMPLE)
        load = next(part for part in project.components if part.id == "bench-load")
        load.power_w = 9  # 0.75 A at the pack's nominal 12 V
        worksheet = analyze_loads(project, "cruise", "continuous", "normal")
        self.assertAlmostEqual(worksheet.endurance_min, 20 * 60)
