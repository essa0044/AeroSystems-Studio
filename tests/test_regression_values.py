"""Exact values that pin the systems solver (review finding SC-04).

The December 2026 review derived each value independently, from a closed form or a fine-step
reference solver, and a second verifier reproduced them. Before these tests, five of six deliberate
physics changes passed the suite: no charging, half the bay heat capacity, an explicit Euler step,
and heat or fan cooling not scaled by the served fraction. Each of those, and a change to passive
cooling, ambient temperature or heat fractions, now fails at least one test here.

The default parts are the catalogue's generic generator, battery, avionics, sensor, radio and
cooling fan at their catalogue ratings.
"""

import unittest
from pathlib import Path

from aerostudio import model, studies
from aerostudio.model import Project, Scenario, make_component

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"  # not the working directory
DEFAULT_KINDS = ("generator", "battery", "avionics", "sensor", "radio", "cooling")


def run(scenario, kinds=DEFAULT_KINDS, overrides=None):
    """Simulate catalogue parts; overrides maps (kind, field) to an installed value."""
    parts = [make_component(kind) for kind in kinds]
    for part in parts:
        for (kind, field), value in (overrides or {}).items():
            if part.kind == kind:
                setattr(part, field, value)
    return model.simulate(Project("Regression", parts, scenario))


def first_sample(result, condition):
    return next((sample for sample in result.samples if condition(sample)), None)


class ThermalRegressionTests(unittest.TestCase):
    def test_nominal_bay_temperature_after_45_minutes(self):
        # Exact solution of C dT/dt = Q - G (T - Ta) with the nominal heat and conductance.
        result = run(Scenario(45, 20, "None", 15))
        self.assertAlmostEqual(result.samples[-1].temp_c, 35.482295, places=6)
        self.assertEqual(result.peak_temp_c, result.samples[-1].temp_c)  # still warming at 45 min

    def test_cooling_failure_from_the_start(self):
        result = run(Scenario(45, 20, "Cooling failure", 0))
        self.assertAlmostEqual(result.peak_temp_c, 67.649370, places=5)
        self.assertEqual(result.energy_unserved_wh, 0)

    def test_outage_from_the_start_scales_heat_and_cooling_by_served_power(self):
        # After the battery empties, heat from the loads and the fan's cooling both scale with the
        # fraction of demand that is served.
        result = run(Scenario(45, 20, "Generator outage", 0))
        self.assertAlmostEqual(result.peak_temp_c, 35.077529, places=5)
        self.assertAlmostEqual(result.samples[-1].temp_c, 28.970799, places=5)
        self.assertAlmostEqual(result.energy_unserved_wh, 112.5, places=9)


class EnergyRegressionTests(unittest.TestCase):
    def test_battery_refills_when_the_fan_fails(self):
        # 370 W of generation against 390 W of demand drains the 180 Wh battery at 20 W until the fan
        # fails at 10.1 min. Without the fan's 45 W, a 25 W surplus recharges it, so it is full again
        # at 10.1 + 20 * 10.1 / 25 = 18.18 min.
        result = run(
            Scenario(45, 20, "Cooling failure", 10.1),
            overrides={("generator", "generation_w"): 370},
        )
        at_fault = first_sample(result, lambda s: abs(s.time_min - 10.1) < 1e-9)
        self.assertAlmostEqual(at_fault.soc_pct, 100 * (180 - 20 * 10.1 / 60) / 180, places=9)
        full = first_sample(result, lambda s: s.time_min > 10.1 and s.soc_pct == 100)
        self.assertIsNotNone(full, "the battery never refilled")
        self.assertAlmostEqual(full.time_min, 10.1 + 20 * 10.1 / 25, places=9)

    def test_agm_battery_power_limit(self):
        # The 180 Wh AGM supplies at most 36 W of the 145 W avionics load after an outage at 0 min:
        # (145 - 36) W x 2 h = 218 Wh unserved. The 3 A rate clamps to the C5 row
        # (13 Ah or 156 Wh), leaving 1 - 72/156 of the discharge fraction after two hours.
        result = run(
            Scenario(120, 20, "Generator outage", 0),
            kinds=("generator", "victron_agm_15ah", "avionics"),
        )
        self.assertAlmostEqual(result.energy_unserved_wh, 218.0, places=9)
        self.assertAlmostEqual(result.final_soc_pct, 100 * (1 - 72 / 156), places=9)
        self.assertAlmostEqual(result.samples[-1].temp_c, 27.878678, places=5)


class DocumentedExampleTests(unittest.TestCase):
    def test_readme_generator_outage(self):
        result = model.simulate(model.load_project(EXAMPLES / "survey-generator-outage.json"))
        # 180 Wh at 390 W lasts 27.69 min after the outage at 15 min; the last 2.31 min go unserved.
        empty = first_sample(result, lambda s: s.soc_pct == 0)
        self.assertIsNotNone(empty, "the battery never emptied")
        self.assertAlmostEqual(empty.time_min, 15 + 180 / 390 * 60, places=9)
        self.assertAlmostEqual(result.energy_unserved_wh, 390 * (45 - 15) / 60 - 180, places=9)
        self.assertAlmostEqual(result.peak_temp_c, 35.465171, places=5)

    def test_instrumentation_bench_case(self):
        # Fitting the 0.75 A/C20 and 2.6 A/C5 rows gives 156.5532684 Wh at 30.255 W.
        # An eight-hour run with a fault at 30 min leaves 70.3592316 Wh unserved.
        project = model.load_project(EXAMPLES / "instrumentation-bench.json")
        study = studies.run_study(project, studies.Recipe((15, 25, 35), (0, 30, 60)))
        case = next(
            c for c in study.cases if c.scenario.ambient_c == 25 and c.scenario.fault_min == 30
        )
        self.assertEqual(case.scenario.duration_min, 480)
        self.assertAlmostEqual(case.run.samples[-1].demand_w, 30.255, places=9)
        self.assertAlmostEqual(case.run.energy_unserved_wh, 70.35923159789743, places=9)
        self.assertAlmostEqual(case.run.samples[-1].temp_c, 25.059055, places=5)

    def test_model_evidence_accounting_check(self):
        # docs/model-evidence.md: the loads draw 4.145 W, including the camera's 1.25 W allowance,
        # against the 40 W panel. This draw lies below the 0.75 A fit boundary, so the profile
        # uses the C20 capacity of 180 Wh. An hour of discharge leaves 100 x (180 - 4.145) / 180 %.
        kinds = (
            "sensirion_scd30",
            "trig_ty91",
            "victron_agm_15ah",
            "victron_bluesolar_40w",
            "rpi_camera_3",
        )
        project = Project(
            "Accounting",
            [make_component(kind) for kind in kinds],
            Scenario(60, 20, "Generator outage", 0),
        )
        budget = model.analyze(project)
        self.assertAlmostEqual(budget.load_w, 4.145, places=9)
        self.assertAlmostEqual(budget.margin_w, 35.855, places=9)
        self.assertAlmostEqual(
            model.simulate(project).final_soc_pct, 100 * (180 - 4.145) / 180, places=9
        )


if __name__ == "__main__":
    unittest.main()
