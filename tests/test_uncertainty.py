import copy
import unittest

from aerostudio.model import Scenario, default_project, make_component, simulate
from aerostudio.uncertainty import ENSEMBLE_VERSION, OUTCOMES, assumptions_for, run_uncertainty


class UncertaintyTests(unittest.TestCase):
    def test_zero_spread_retains_exact_solver_samples(self):
        project = default_project()
        project.scenario = Scenario(45.2, 20, "Generator outage", 13.25)
        nominal = simulate(project)
        study = run_uncertainty(project, samples=8, scale=0.0)
        self.assertEqual(study.times_min, tuple(sample.time_min for sample in nominal.samples))
        for field in ("soc_pct", "temp_c", "unserved_w"):
            band = getattr(study, field)
            expected = tuple(getattr(sample, field) for sample in nominal.samples)
            self.assertEqual((band.p05, band.p50, band.p95), (expected, expected, expected))
        empty = study.outcomes["time_to_empty_min"]
        self.assertAlmostEqual(empty.p50, 13.25 + 180 / 390 * 60)
        self.assertEqual(empty.observed, 8)
        self.assertEqual(empty.sensitivity, ())

    def test_paired_seed_and_censored_depletion(self):
        project = default_project()
        project.scenario.fault = "Generator outage"
        original = copy.deepcopy(project)
        study = run_uncertainty(project, seed=103)
        self.assertEqual(study, run_uncertainty(project, seed=103))
        self.assertNotEqual(study.temp_c, run_uncertainty(project, seed=104).temp_c)
        self.assertEqual(project, original)
        empty = study.outcomes["time_to_empty_min"]
        self.assertGreater(empty.observed, 0)
        self.assertLess(empty.observed, study.samples)
        self.assertLessEqual(empty.p95, project.scenario.duration_min)
        self.assertEqual(empty.sensitivity[0].assumption.key, "capacity_wh")

    def test_variable_limits_and_evidence(self):
        project = default_project()
        project.components.append(make_component("noctua_nf_a4x10_flx"))
        project.components.append(make_component("victron_agm_15ah"))
        project.components[2].power_w = 100
        project.components[4].enabled = False
        assumptions = assumptions_for(project)
        bases = {item.basis for item in assumptions}
        self.assertEqual(
            bases, {"manufacturer", "derived", "assumed", "synthetic", "instance override"}
        )
        overrides = [item for item in assumptions if item.basis == "instance override"]
        self.assertEqual(
            [(item.key, item.nominal, item.lower, item.upper) for item in overrides],
            [("power_w", 100, 75, 125)],
        )
        self.assertTrue(all(item.component_id != project.components[4].id for item in assumptions))
        self.assertTrue(all(item.lower >= 0 for item in assumptions_for(project, scale=3)))
        self.assertTrue(all(item.upper <= 1 for item in assumptions if item.key == "heat_fraction"))
        self.assertTrue(all(item.measurement and item.source for item in assumptions))

    def test_empty_storage_is_not_a_depletion_event(self):
        project = default_project()
        project.components[1].capacity_wh = 0
        project.scenario.fault = "Generator outage"
        study = run_uncertainty(project, samples=8)
        for key in ("time_to_empty_min", "final_soc_pct"):
            outcome = study.outcomes[key]
            self.assertEqual(outcome.observed, 0)
            self.assertIsNone(outcome.p50)
            self.assertEqual(outcome.sensitivity, ())
        self.assertEqual(set(study.soc_pct.p50), {0})

    def test_outcomes_name_their_units_for_records_and_the_panel(self):
        study = run_uncertainty(default_project(), samples=4)
        self.assertEqual(tuple(study.outcomes), tuple(OUTCOMES))
        self.assertEqual(
            {key: unit for key, (_, unit) in OUTCOMES.items()},
            {
                "time_to_empty_min": "min",
                "peak_temp_c": "°C",
                "energy_unserved_wh": "Wh",
                "final_soc_pct": "%",
            },
        )
        self.assertIs(type(ENSEMBLE_VERSION), int)
        self.assertGreaterEqual(ENSEMBLE_VERSION, 1)

    def test_study_inputs_must_be_finite_and_bounded(self):
        for options in (
            {"samples": 0},
            {"samples": 1025},
            {"samples": True},
            {"scale": -1},
            {"scale": float("nan")},
            {"scale": 3.1},
            {"seed": "0"},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                run_uncertainty(default_project(), **options)
