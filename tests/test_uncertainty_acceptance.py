"""Physics acceptance cases for evidence-weighted uncertainty (roadmap 1.2)."""

import unittest
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from aerostudio import model, uncertainty


OUTAGE_EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "survey-generator-outage.json"


class UncertaintyAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.project = model.load_project(OUTAGE_EXAMPLE)

    def test_zero_spread_reproduces_deterministic_channels_and_outcomes(self):
        nominal = model.simulate(self.project)
        ensemble = uncertainty.run_uncertainty(self.project, samples=8, seed=92, scale=0)

        self.assertEqual(ensemble.times_min, tuple(row.time_min for row in nominal.samples))
        for field in ("soc_pct", "temp_c", "unserved_w"):
            band = getattr(ensemble, field)
            expected = tuple(getattr(row, field) for row in nominal.samples)
            self.assertEqual((band.p05, band.p50, band.p95), (expected,) * 3)
        for field in ("final_soc_pct", "peak_temp_c", "energy_unserved_wh"):
            outcome = ensemble.outcomes[field]
            expected = getattr(nominal, field)
            self.assertEqual((outcome.p05, outcome.p50, outcome.p95), (expected,) * 3)
            self.assertEqual(outcome.observed, ensemble.samples)
            self.assertFalse(outcome.sensitivity)

        # The 390 W bus is fully supplied before minute 15. The 180 Wh pack
        # then serves all loads until depletion, with 15 Wh of demand left.
        empty = ensemble.outcomes["time_to_empty_min"]
        expected_empty = 15 + 60 * 180 / 390
        self.assertEqual(empty.observed, ensemble.samples)
        for percentile in (empty.p05, empty.p50, empty.p95):
            self.assertAlmostEqual(percentile, expected_empty, places=10)
        self.assertAlmostEqual(ensemble.outcomes["energy_unserved_wh"].p50, 15, places=10)

    def test_seed_repeats_bands_and_rankings_without_editing_project(self):
        original = deepcopy(self.project)
        first = uncertainty.run_uncertainty(self.project, samples=128, seed=57)
        second = uncertainty.run_uncertainty(self.project, samples=128, seed=57)
        different = uncertainty.run_uncertainty(self.project, samples=128, seed=58)

        self.assertEqual(first, second)
        self.assertNotEqual(first.temp_c, different.temp_c)
        self.assertEqual(self.project, original)
        for band in (first.soc_pct, first.temp_c, first.unserved_w):
            self.assertEqual(len(band.p50), len(first.times_min))
            self.assertTrue(
                all(low <= mid <= high for low, mid, high in zip(band.p05, band.p50, band.p95))
            )

    def test_capacity_is_top_driver_for_duration_of_outage_example(self):
        ensemble = uncertainty.run_uncertainty(self.project, samples=512, seed=57)
        empty = ensemble.outcomes["time_to_empty_min"]

        self.assertGreater(empty.observed, 0)
        self.assertLess(empty.observed, ensemble.samples)
        self.assertLess(empty.p05, empty.p95)
        self.assertGreaterEqual(empty.p05, self.project.scenario.fault_min)
        self.assertLessEqual(empty.p95, self.project.scenario.duration_min)
        first = empty.sensitivity[0]
        self.assertEqual(first.assumption.key, "capacity_wh")
        self.assertEqual(first.assumption.component_id, "battery-01")
        self.assertGreater(first.correlation, 0)
        self.assertTrue(first.assumption.measurement.strip())

    def test_non_depletion_and_no_battery_have_no_endurance_estimate(self):
        self.project.scenario = replace(self.project.scenario, duration_min=15.0)
        connected = uncertainty.run_uncertainty(self.project, samples=12, seed=57)
        battery = next(part for part in self.project.components if part.kind == "battery")
        battery.enabled = False
        disconnected = uncertainty.run_uncertainty(self.project, samples=12, seed=57)

        for ensemble in (connected, disconnected):
            empty = ensemble.outcomes["time_to_empty_min"]
            self.assertEqual(empty.observed, 0)
            self.assertEqual((empty.p05, empty.p50, empty.p95), (None, None, None))
            self.assertFalse(empty.sensitivity)
        self.assertEqual(connected.outcomes["final_soc_pct"].p50, 100)
        self.assertIsNone(disconnected.outcomes["final_soc_pct"].p50)
        self.assertFalse(any(item.component_id == battery.id for item in disconnected.assumptions))

    def test_unserved_energy_quantiles_follow_uniform_load_over_one_hour(self):
        load = model.make_component("avionics")
        load.power_w = 100
        project = model.Project("Unpowered constant load", [load], model.Scenario(duration_min=60))

        ensemble = uncertainty.run_uncertainty(project, samples=1024, seed=57)
        energy = ensemble.outcomes["energy_unserved_wh"]

        # A 100 W override has a uniform ±25% range. With no source,
        # every watt stays unserved for one hour.
        for field, expected in (("p05", 77.5), ("p50", 100), ("p95", 122.5)):
            percentile = getattr(energy, field)
            self.assertAlmostEqual(percentile, expected, delta=3)
            for power in getattr(ensemble.unserved_w, field):
                self.assertAlmostEqual(power, percentile, places=10)


if __name__ == "__main__":
    unittest.main()
