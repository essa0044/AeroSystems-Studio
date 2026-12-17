"""Rate and temperature evidence through transient, worksheet and repeat-study paths."""

import unittest
from dataclasses import replace
from unittest.mock import patch

from aerostudio import model, studies, uncertainty
from aerostudio.battery_pool import estimate_endurance, installed_profile


def outage(kind, load_w, ambient_c, duration_min):
    load = model.make_component("avionics")
    load.power_w = load_w
    return model.Project(
        "Battery bench",
        [model.make_component(kind), load],
        model.Scenario(duration_min, ambient_c, "Generator outage", 0),
    )


class BatteryTransientTests(unittest.TestCase):
    def test_temperature_and_capacity_override_at_published_current(self):
        project = outage("cspower_cs12_15", 16.56, 25, 660)
        for ambient, depletion, override in ((25, 600, None), (0, 510, None), (0, 255, 90)):
            with self.subTest(ambient=ambient, override=override):
                project.scenario.ambient_c = ambient
                project.components[0].capacity_wh = override
                run = model.simulate(project)
                near_boundary = [
                    sample for sample in run.samples if abs(sample.time_min - depletion) < 1e-8
                ]
                self.assertEqual(len(near_boundary), 1)
                self.assertEqual(near_boundary[0].time_min, depletion)
                self.assertEqual(near_boundary[0].soc_pct, 0)
                self.assertEqual(near_boundary[0].unserved_w, 16.56)
                self.assertAlmostEqual(run.energy_unserved_wh, 16.56 * (660 - depletion) / 60)
                self.assertEqual(run.battery_warnings, ())

    def test_mixed_pool_rebalances_and_counts_only_actual_bus_energy(self):
        project = outage("cspower_cs12_15", 70, 0, 300)
        backup = model.make_component("battery")
        backup.capacity_wh = 12.0
        project.components.append(backup)
        profiled_draw = 70 * 36 / 636
        first_empty = 60 * 12 / (70 - profiled_draw)
        soc_at_event = 1 - (profiled_draw * first_empty / 60) / (180 * 0.85)
        last_empty = first_empty + 60 * 12 * 12.4 * 0.85 * soc_at_event / 36

        run = model.simulate(project)
        first = next(sample for sample in run.samples if sample.unserved_w == 34)
        last = next(sample for sample in run.samples if sample.unserved_w == 70)
        self.assertAlmostEqual(first.time_min, first_empty, places=9)
        self.assertAlmostEqual(last.time_min, last_empty, places=9)
        self.assertAlmostEqual(first.soc_pct, 100 * 180 * soc_at_event / (180 + 12), places=9)
        expected_unserved = (34 * (last_empty - first_empty) + 70 * (300 - last_empty)) / 60
        self.assertAlmostEqual(run.energy_unserved_wh, expected_unserved, places=9)
        self.assertEqual(
            len(run.battery_warnings), 1
        )  # low and high draws use the same reported range
        packs = [model.effective_spec(project.components[i]) for i in (0, 2)]
        estimate = estimate_endurance(packs, 70, 0)
        self.assertAlmostEqual(estimate.endurance_min, first_empty, places=9)
        self.assertAlmostEqual(estimate.delivered_wh, 70 * first_empty / 60, places=9)

    def test_cooling_fault_reverses_pack_flow_without_jumping_soc(self):
        project = outage("cspower_cs12_15", 30, 40, 100)
        generator = model.make_component("generator")
        generator.generation_w = 55.0
        cooling = model.make_component("cooling")
        project.components.extend([generator, cooling])
        project.scenario = model.Scenario(100, 40, "Cooling failure", 10)
        run = model.simulate(project)
        index = next(i for i, sample in enumerate(run.samples) if sample.time_min == 10)
        remaining = run.samples[index].soc_pct
        self.assertEqual(run.battery_flows_w[index - 1 : index + 1], (-20, 25))
        self.assertLess(remaining, 100)
        self.assertGreater(run.samples[index + 1].soc_pct, remaining)
        full = next(sample for sample in run.samples[index + 1 :] if sample.soc_pct == 100)
        replenished = 25 * (full.time_min - 10) / 60
        self.assertAlmostEqual(replenished, (1 - remaining / 100) * 180 * 1.02, places=9)
        self.assertGreaterEqual(replenished, 20 * 10 / 60)
        self.assertEqual(run.energy_unserved_wh, 0)

    def test_uncertainty_uses_profiled_resolved_solver(self):
        project = outage("cspower_cs12_15", 16.56, 0, 660)
        nominal = model.simulate(project)
        result = uncertainty.run_uncertainty(project, samples=2, seed=3, scale=1e-12)
        self.assertAlmostEqual(
            result.outcomes["energy_unserved_wh"].p50, nominal.energy_unserved_wh, places=7
        )
        project.scenario.ambient_c = 25
        warm = uncertainty.run_uncertainty(project, samples=2, seed=3, scale=1e-12)
        self.assertLess(
            warm.outcomes["energy_unserved_wh"].p50, result.outcomes["energy_unserved_wh"].p50
        )

    def test_legacy_replay_checks_profile_changes_and_independent_fingerprint(self):
        project = outage("victron_agm_15ah", 36, 20, 480)
        recipe = studies.Recipe((20,), (0,))
        self.assertFalse(studies._legacy_results_match(studies.run_study(project, recipe)))
        idle = replace(project, components=[*project.components, model.make_component("generator")])
        self.assertTrue(
            studies._legacy_results_match(studies.run_study(idle, replace(recipe, fault="None")))
        )
        low_rate = outage("victron_agm_15ah", 4.145, 20, 480)
        self.assertTrue(studies._legacy_results_match(studies.run_study(low_rate, recipe)))
        original = studies.model_fingerprint(project)
        legacy = studies.model_fingerprint(project, legacy=True)
        profile = installed_profile(model.effective_spec(project.components[0]))
        revised = replace(profile, cutoff_voltage_v=10.7)
        with patch(
            "aerostudio.battery_pool.battery_profile_for_catalogue_id", return_value=revised
        ):
            self.assertNotEqual(studies.model_fingerprint(project), original)
            self.assertEqual(studies.model_fingerprint(project, legacy=True), legacy)
