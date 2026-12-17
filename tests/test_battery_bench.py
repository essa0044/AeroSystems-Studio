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

    def test_profiled_battery_steps_in_the_electrical_loads_guide(self):
        # docs/electrical-loads.md, "Worked example with a profiled battery": Cruise, Continuous,
        # Emergency · battery only.
        project = load_project(EXAMPLE)

        def case(ambient_c):
            project.scenario.ambient_c = ambient_c
            worksheet = analyze_loads(project, "cruise", "continuous", "emergency")
            return worksheet, worksheet.battery_endurance.initial_dispatch[0]

        warm, pack = case(25)
        warm_rate_factor = pack.estimate.rate_factor
        self.assertAlmostEqual(
            pack.power_w / pack.profile.nominal_voltage_v, 1.38, places=2
        )  # "this is **1.38 A**"
        self.assertAlmostEqual(
            pack.usable_wh, 165.6, places=1
        )  # step 2: "12 V × 13.8 Ah = **165.6 Wh**"
        _, pack = case(0)
        self.assertAlmostEqual(
            pack.estimate.temperature_factor, 0.85
        )  # step 3: "capacity factor is 0.85"
        self.assertAlmostEqual(
            pack.usable_wh, 140.76, places=2
        )  # step 3: "165.6 Wh × 0.85 = **140.76 Wh**"
        # Step 4: at −20 °C "The worksheet warns that this is outside the data range and uses the factor
        # at **−15 °C**, the nearest boundary."
        boundary, boundary_pack = case(-15)
        colder, pack = case(-20)
        self.assertFalse(boundary.battery_endurance.warnings)
        self.assertTrue(any("outside" in warning for warning in colder.battery_endurance.warnings))
        self.assertEqual(
            pack.estimate.temperature_factor, boundary_pack.estimate.temperature_factor
        )
        self.assertEqual(colder.endurance_min, boundary.endurance_min)
        # Step 5: back at 25 °C with the bench load at 24 W, the case "now draws **2.00 A**". "Compare the
        # lower rate factor and shorter endurance with the 16.56 W case."
        next(part for part in project.components if part.id == "bench-load").power_w = 24
        heavy, pack = case(25)
        self.assertAlmostEqual(pack.power_w / pack.profile.nominal_voltage_v, 2.00, places=2)
        self.assertLess(pack.estimate.rate_factor, warm_rate_factor)
        self.assertLess(heavy.endurance_min, warm.endurance_min)

    def test_lower_discharge_rate_recovers_twenty_hour_rating(self):
        project = load_project(EXAMPLE)
        load = next(part for part in project.components if part.id == "bench-load")
        load.power_w = 9  # 0.75 A at the pack's nominal 12 V
        worksheet = analyze_loads(project, "cruise", "continuous", "normal")
        self.assertAlmostEqual(worksheet.endurance_min, 20 * 60)
