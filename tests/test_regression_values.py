"""Exact values that pin the systems solver (review finding SC-04).

The December 2026 review derived each value independently, from a closed form or a fine-step
reference solver, and a second verifier reproduced them. Before these tests, five of six deliberate
physics changes passed the suite: no charging, half the bay heat capacity, an explicit Euler step,
and heat or fan cooling not scaled by the served fraction. Each of those, and a change to passive
cooling, ambient temperature or heat fractions, now fails at least one test here.

The default parts are the catalogue's generic generator, battery, avionics, sensor, radio and
cooling fan at their catalogue ratings.
"""

import math
import unittest
from pathlib import Path

from aerostudio import model, studies
from aerostudio.battery_pool import BatteryEndurance, BatteryPool, estimate_endurance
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


class BalancedBusTests(unittest.TestCase):
    """Generation that equals demand up to floating-point rounding balances the bus (review finding SC-06).

    The review's case: the SCD30 (0.095 W), a TY91 entered as 14 V × 0.2 A and the camera allowance (1.25 W) add up to
    4.1450000000000005 W against a panel set to the 4.145 W shown, a surplus of -8.88e-16 W. That residue drew on the
    battery, or with no battery became unserved demand: the study reported unserved demand from 0 to 60 min while its
    table showed 0.00 Wh.
    """

    STORAGE = {"no storage": (), "ideal store": ("battery",), "profiled AGM": ("victron_agm_15ah",)}
    # (demand, generation) in W, with the residue of either sign
    RESIDUES = ((4.1450000000000005, 4.145), (0.3, 0.1 + 0.2))

    def balanced(self, storage):
        kinds = ("sensirion_scd30", "trig_ty91", "rpi_camera_3", "victron_bluesolar_40w")
        parts = [make_component(kind) for kind in (*kinds, *storage)]
        parts[1].power_w = 14 * 0.2  # 2.8000000000000003 W
        parts[3].generation_w = 4.145
        return Project("Balanced bus", parts, Scenario(60, 20, "None", 0))

    def test_a_rounding_residue_is_a_balanced_bus_on_both_solver_paths(self):
        for name, storage in self.STORAGE.items():
            with self.subTest(name):
                project = self.balanced(storage)
                budget = model.analyze(project)
                self.assertEqual((budget.load_w, budget.supply_w), (4.1450000000000005, 4.145))
                self.assertEqual(budget.margin_w, 0.0)
                self.assertEqual(math.copysign(1, budget.margin_w), 1)  # not -0.0
                run = model.simulate(project)
                self.assertEqual([sample.unserved_w for sample in run.samples], [0.0] * 121)
                self.assertEqual(run.energy_unserved_wh, 0.0)
                self.assertEqual(run.final_soc_pct, 100.0 if storage else 0.0)
                # Only the profiled path records battery flows.
                flows = (0.0,) * 121 if name == "profiled AGM" else ()
                self.assertEqual(run.battery_flows_w, flows)
                self.assertEqual(run.battery_warnings, ())
                study = studies.run_study(project, studies.Recipe((20,), (0,), fault="None"))
                self.assertEqual(study.cases[0].intervals, ())

    def test_no_store_charges_or_discharges_for_a_residue(self):
        # The ideal store through battery_flow() and profiled packs through BatteryPool.step(), empty to full.
        agm = model.effective_spec(make_component("victron_agm_15ah"))
        for demand, generation in self.RESIDUES:
            bus = model.BusState(demand, generation, 0.0, 0.0)
            for fraction in (0.0, 0.5, 1.0):
                with self.subTest(surplus=generation - demand, charge=fraction):
                    self.assertEqual(model.battery_flow(bus, 180 * fraction, 600, 180), (0.0, 0.0))
                    pool = BatteryPool([agm], 20)
                    pool.packs[0].soc = fraction
                    step = pool.step(demand - generation)
                    self.assertEqual(
                        (step.unmet_w, step.flow_w, step.dispatch, step.warnings), (0, 0, (), ())
                    )
                    self.assertEqual(step.duration_min, math.inf)
                    self.assertEqual(
                        estimate_endurance([agm], demand - generation, 20),
                        BatteryEndurance(math.inf, 0.0, (), ()),
                    )

    def test_the_tolerance_is_a_nanowatt(self):
        # At the tolerance the bus balances. At twice it, the margin keeps the surplus, a half-full store takes it
        # or covers it on both paths, and an empty store leaves a deficit unserved.
        self.assertEqual(model.BALANCE_TOLERANCE_W, 1e-9)
        agm = model.effective_spec(make_component("victron_agm_15ah"))
        for surplus, balanced in ((1e-9, True), (-1e-9, True), (2e-9, False), (-2e-9, False)):
            with self.subTest(surplus=surplus):
                expected = 0.0 if balanced else surplus
                source, load = make_component("generator"), make_component("avionics")
                source.generation_w, load.power_w = max(0.0, surplus), max(0.0, -surplus)
                self.assertEqual(model.analyze(Project("Bench", [source, load])).margin_w, expected)
                bus = model.BusState(load.power_w, source.generation_w, 0.0, 0.0)
                self.assertEqual(model.battery_flow(bus, 90, 600, 180), (expected, 0.0))
                self.assertEqual(model.battery_flow(bus, 0, 600, 180)[1], max(0.0, -expected))
                pool = BatteryPool([agm], 20)
                pool.packs[0].soc = 0.5
                self.assertEqual(pool.step(-surplus).flow_w, expected)


if __name__ == "__main__":
    unittest.main()
