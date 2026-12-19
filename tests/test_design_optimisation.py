"""Constrained design choices checked against direct calls to the endurance chain."""

import csv
import io
import unittest
from dataclasses import FrozenInstanceError, replace

from aerostudio import design_sweep as ds, endurance
from aerostudio.drive_limits import DriveLimits


def sweep(areas=(0.4,), cells=(3,), case=endurance.EnduranceCase(), **options):
    return ds.sweep(case, "area_m2", areas, "parallel_cells", cells, **options)


class OptimisationTests(unittest.TestCase):
    def test_exhaustive_small_grid(self):
        # Independent check, including the mass rule, without either sweep or the limit helpers.
        base = endurance.EnduranceCase()
        limits = ds.Limits(max_mass_kg=3.8, min_range_km=76.4, max_bay_c=25, max_pack_a=5)
        allowed = {}
        for area in (0.4, 0.6):
            for cells in (3, 4):
                mass = 3.5 + 4 * (cells - 3) * 0.046 + (area - 0.4)
                wing = replace(base.wing, area_m2=area, mass_kg=mass)
                case = replace(base, wing=wing, parallel_cells=cells)
                flights = []
                for i in range(61):
                    try:
                        chain = endurance.chain(case, 6 + i * 0.5)
                    except endurance.Refused:
                        continue
                    if (
                        mass <= 3.8
                        and chain.range_km >= 76.4
                        and chain.peak_bay_temperature_c <= 25
                        and cells * chain.value("Cell current at cutoff") <= 5
                    ):
                        flights.append(chain)
                allowed[area, cells] = flights
        self.assertEqual(sum(bool(v) for v in allowed.values()), 3)
        for objective, policy in (
            ("auto", "range"),
            ("endurance", "endurance"),
            ("range", "range"),
            ("power", "power"),
            ("mass", "range"),
        ):
            with self.subTest(objective=objective):
                result = sweep(
                    (0.6, 0.4), (4, 3), limits=limits, airspeed="range", objective=objective
                )
                self.assertEqual(result.speed_policy, policy)
                self.assertEqual(result.objective, "range" if objective == "auto" else objective)
                self.assertEqual(result.limits, limits)
                scores = {}
                for design in result.designs:
                    flights = allowed[design.values]
                    self.assertEqual(design.feasible_speeds, len(flights))
                    self.assertEqual(design.feasible, bool(flights))
                    if not flights:
                        continue
                    if policy == "power":
                        chosen = min(flights, key=lambda c: c.value("Pack power"))
                        score = -chosen.value("Pack power")
                    elif policy == "range":
                        chosen = max(flights, key=lambda c: c.range_km)
                        score = chosen.range_km
                    else:
                        chosen = max(flights, key=lambda c: c.endurance_min)
                        score = chosen.endurance_min
                    self.assertEqual(design.chain, chosen)
                    scores[design.values] = -design.mass_kg if objective == "mass" else score
                self.assertEqual(result.best.values, max(scores, key=scores.get))
                self.assertTrue(result.best_endurance.feasible)
                self.assertTrue(result.best_range.feasible)

    def test_another_airspeed_meets_the_minimum_range(self):
        result = sweep(limits=ds.Limits(min_range_km=76.4))
        best = result.best
        self.assertIs(best, result.design(0, 0))
        self.assertEqual(
            (best.airspeed_m_s, best.tested_speeds, best.evaluated_speeds), (12, 61, 21)
        )
        self.assertEqual(best.feasible_speeds, 1)
        self.assertIn("11.5 m/s", ds.detail(result, best))
        self.assertIn("76.4", ds.detail(result, best))
        self.assertEqual(best.violations, ())

    def test_power_and_range_override_the_default_airspeed_but_not_a_fixed_one(self):
        self.assertEqual(sweep(objective="range").best.airspeed_m_s, 12)
        self.assertEqual(sweep(objective="power", airspeed="range").best.airspeed_m_s, 11.5)
        result = sweep(
            airspeed="chain", speed_m_s=11.5, objective="range", limits=ds.Limits(min_range_km=76.4)
        )
        self.assertEqual(result.speed_policy, "chain")
        design = result.design(0, 0)
        self.assertEqual((design.airspeed_m_s, design.tested_speeds), (11.5, 1))
        self.assertFalse(design.feasible)
        self.assertIsNone(result.best)

    def test_limit_failures_do_not_hide_the_chain_or_claim_a_winner(self):
        result = sweep((0.4, 0.6), (3, 4), limits=ds.Limits(max_mass_kg=3))
        self.assertIsNone(result.best)
        self.assertIsNone(result.best_endurance)
        self.assertIsNone(result.best_range)
        self.assertIn("No feasible design", ds.summary(result))
        for design in result.designs:
            self.assertIsNotNone(design.chain)
            self.assertFalse(design.feasible)
            self.assertFalse(design.refusal)
            self.assertIn("kg", design.violations[0])
            self.assertIn("3", design.violations[0])
            self.assertIn("61", ds.detail(result, design))
        self.assertEqual(result.design(0, 0).airspeed_m_s, 11.5)

    def test_mixed_physical_refusal_and_infeasible_and_best(self):
        result = sweep((0.1, 0.4, 0.6), limits=ds.Limits(max_mass_kg=3.6))
        refused, winner, heavy = result.designs
        self.assertIsNone(refused.chain)
        self.assertIsNone(refused.drive_check)
        self.assertIn("aspect ratio", refused.refusal)
        self.assertEqual(refused.violations, ())
        self.assertIs(winner, result.best)
        self.assertIs(winner, result.best_endurance)
        self.assertIs(winner, result.best_range)
        self.assertGreater(heavy.chain.endurance_min, winner.chain.endurance_min)
        for word in ("feasible", "refused", "infeasible"):
            self.assertIn(word, ds.summary(result).lower())

    def test_requirements_must_hold_at_the_same_speed(self):
        # At 11.5 m/s the bay stays cool enough but range is short. At 12.0 m/s the reverse holds.
        self.assertEqual(sweep(limits=ds.Limits(max_bay_c=23.8)).best.airspeed_m_s, 11.5)
        result = sweep(limits=ds.Limits(min_range_km=76.4, max_bay_c=23.8))
        self.assertIsNone(result.best)
        self.assertNotIn("1 designs", ds.summary(result))
        design = result.design(0, 0)
        self.assertEqual(design.feasible_speeds, 0)
        self.assertEqual(len(design.violations), 1)
        self.assertIn("Range", design.violations[0])
        self.assertIn("before applying the limits", ds.detail(result, design))

    def test_for_a_fixed_speed_the_diagnosis_applies_only_there(self):
        result = sweep(airspeed="chain", speed_m_s=11.5, limits=ds.Limits(min_range_km=76.4))
        detail = ds.detail(result, result.design(0, 0))
        self.assertNotIn("No feasible airspeed", detail)
        self.assertIn("Only 11.5 m/s was tested", detail)

    def test_bay_and_drive_thermal_and_electrical_limits_are_joint(self):
        drive = DriveLimits(max_motor_c=20, max_controller_c=20, max_motor_a=5, max_controller_a=3)
        result = sweep(limits=ds.Limits(max_pack_a=3, max_bay_c=20), drive=drive)
        self.assertEqual(result.drive, drive)
        rejected = result.design(0, 0)
        self.assertEqual(len(rejected.violations), 6)
        self.assertAlmostEqual(rejected.pack_a, 3.77657, places=4)
        self.assertEqual(len(rejected.drive_check.violations), 4)
        for why in rejected.violations:
            self.assertIn(why, ds.detail(result, rejected))
        self.assertIn("°C", " ".join(rejected.violations))
        self.assertIn(" A", " ".join(rejected.violations))

    def test_pack_current_covers_all_motors(self):
        case = endurance.EnduranceCase(motors=2)
        design = sweep(case=case).best
        self.assertEqual(design.pack_a, 2 * design.drive_check.controller_a)
        self.assertIsNone(sweep(case=case, limits=ds.Limits(max_pack_a=0.75 * design.pack_a)).best)

    def test_inclusive_limits_and_ties_in_sorted_grid_order(self):
        result = sweep((0.6, 0.4), (4, 3), cell_mass_kg=0, wing_mass_kg_per_m2=0, objective="mass")
        self.assertEqual(result.best.values, (0.4, 3))
        # Decimal mass arithmetic may differ by one unit in the last place.
        self.assertIsNotNone(sweep((0.6,), (4,), limits=ds.Limits(max_mass_kg=3.884)).best)

    def test_csv_distinguishes_reasons_and_marks_the_resolved_objective(self):
        result = sweep((0.1, 0.4, 0.6), limits=ds.Limits(max_mass_kg=3.6), objective="power")
        reader = csv.DictReader(io.StringIO(ds.design_csv(result)))
        self.assertEqual(len(reader.fieldnames), len(set(reader.fieldnames)))
        refused, best, heavy = list(reader)
        self.assertEqual(refused["status"], "refused")
        self.assertEqual(refused["peak_pack_current_a"], "")
        self.assertEqual(best["objective"], "power")
        self.assertEqual(best["speed_policy"], "power")
        self.assertEqual(best["max_mass_kg"], "3.6")
        self.assertEqual(best["min_range_km"], "")
        self.assertEqual(float(best["motor_temperature_c"]), result.best.drive_check.motor_c)
        self.assertEqual(best["best"], "True")
        self.assertEqual(heavy["status"], "infeasible")
        self.assertEqual(heavy["feasible"], "False")
        self.assertEqual(heavy["refusal"], "")
        self.assertIn("kg", heavy["violations"])
        self.assertEqual(int(heavy["feasible_speeds"]), 0)
        self.assertTrue(heavy["pack_power_w"])

    def test_invalid_requests(self):
        with self.assertRaises(FrozenInstanceError):
            ds.Limits().max_mass_kg = 2
        for field in ("max_mass_kg", "min_range_km", "max_bay_c", "max_pack_a"):
            for bad in (True, "1", float("inf"), float("nan"), 10**500):
                with self.subTest(field=field, bad=bad), self.assertRaises(ValueError):
                    ds.Limits(**{field: bad})
            if field != "max_bay_c":
                with self.assertRaises(ValueError):
                    ds.Limits(**{field: -1})
        for options in ({"limits": None}, {"drive": 0}, {"objective": "speed"}, {"objective": []}):
            with self.assertRaises(ValueError):
                sweep(**options)
