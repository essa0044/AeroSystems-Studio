import json
import unittest
from dataclasses import replace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from aerostudio import aero_report, design_search as search, design_sweep as grid, endurance
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aero_report import Document


class DesignSearchTests(unittest.TestCase):
    def setUp(self):
        self.case = endurance.EnduranceCase()

    def test_guide_matches_grid_and_roundtrip(self):
        lim = grid.Limits(5, 100, 50, 6)
        drive = search.drive_limits.DriveLimits(
            max_motor_c=40, max_motor_a=8, max_controller_c=42, max_controller_a=6
        )
        axes = (
            search.SearchAxis("area_m2", 0.4, 1.2, (0.4, 0.6, 0.8, 1.2)),
            search.SearchAxis("parallel_cells", 3, 12, (3, 6, 12)),
        )
        spec = search.SearchSpec(axes, limits=lim, drive=drive)
        result = search.run_search(self.case, spec)
        reference = grid.sweep(
            self.case,
            "area_m2",
            axes[0].values,
            "parallel_cells",
            axes[1].values,
            limits=lim,
            drive=drive,
            objective="endurance",
        )
        self.assertEqual(result.best.values, reference.best.values)
        self.assertAlmostEqual(result.best.score, reference.best.chain.endurance_min)
        self.assertEqual(result.tried, 12)
        self.assertTrue(result.exhaustive)
        record = json.loads(json.dumps(result.to_dict()))
        self.assertEqual(search.verify_result(self.case, spec, record), result)
        record["best"]["score"] += 1
        with self.assertRaises(ValueError):
            search.verify_result(self.case, spec, record)
        self.assertEqual(search.SearchSpec.from_dict(json.loads(json.dumps(spec.to_dict()))), spec)

    def test_seed_budget_and_cancel(self):
        spec = search.SearchSpec(
            (
                search.SearchAxis("area_m2", 0.4, 0.8),
                search.SearchAxis("parallel_cells", 3, 8),
                search.SearchAxis("chord_m", 0.15, 0.25),
            ),
            airspeed="chain",
            speed_m_s=15,
            designs=24,
            seed=7,
        )
        for seed in (-1, 2147483648, True):
            with self.assertRaises(ValueError):
                replace(spec, seed=seed)
        with self.assertRaises(ValueError):
            search.SearchSpec.from_dict({"axes": [None]})
        a = search.run_search(self.case, spec)
        self.assertEqual(a, search.run_search(self.case, spec))
        self.assertLessEqual(a.tried, 24)
        self.assertFalse(a.exhaustive)
        self.assertEqual(search.verify_result(self.case, spec, a.to_dict()), a)
        progress = []
        self.assertIsNone(
            search.run_search(
                self.case, spec, lambda n, t: progress.append(n), lambda: len(progress) >= 2
            )
        )
        self.assertEqual(progress, [1, 2])
        self.assertTrue(all(int(w.values[1]) == w.values[1] for w in a.witnesses))

    def test_limits_and_whole_numbers(self):
        spec = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 3, 5),),
            airspeed="chain",
            speed_m_s=15,
            limits=grid.Limits(max_mass_kg=0),
        )
        result = search.run_search(self.case, spec)
        self.assertIsNone(result.best)
        self.assertIsNotNone(result.closest)
        self.assertIn("Mass", result.failures)
        with self.assertRaises(ValueError):
            search.SearchAxis("parallel_cells", 2.5, 4)
        with self.assertRaises(ValueError):
            search.SearchSpec((spec.axes[0], spec.axes[0]))

    def test_four_inputs_against_manual_candidates(self):
        axes = (
            search.SearchAxis("area_m2", 0.2, 1.2),
            search.SearchAxis("chord_m", 0.1, 0.3),
            search.SearchAxis("parallel_cells", 1, 12),
            search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),
        )
        for goal in ("endurance", "power", "mass"):
            spec = search.SearchSpec(
                axes,
                objective=goal,
                airspeed="chain",
                speed_m_s=15,
                limits=grid.Limits(max_mass_kg=5),
                seed=5,
            )
            result = search.run_search(self.case, spec)
            from itertools import product

            manual = max(
                (
                    search.evaluate(self.case, spec, values)
                    for values in product(
                        (0.4, 0.6, 0.8, 1.0),
                        (0.15, 0.2, 0.25),
                        (3, 6, 9, 12),
                        (300, 600, 900, 1200, 1500),
                    )
                ),
                key=lambda r: r.rank,
            )
            self.assertEqual(result.tried, 800)
            self.assertGreaterEqual(result.best.score, manual.score)

    def test_locked_inputs_and_malformed_records(self):
        spec = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 3, 4),), airspeed="chain", speed_m_s=15
        )
        result = search.run_search(self.case, spec)
        for key in ("best", "witnesses", "edges", "blockers", "counts"):
            record = result.to_dict()
            del record[key]
            with self.assertRaises(ValueError):
                search.verify_result(self.case, spec, record)
        locked = replace(self.case, aircraft_polar=object())
        search.check_case(locked, spec)
        with self.assertRaises(ValueError):
            search.check_case(locked, replace(spec, axes=(search.SearchAxis("area_m2", 0.4, 0.5),)))
        for bad in (float("nan"), float("inf"), 10**400, True):
            with self.assertRaises(ValueError):
                search.SearchAxis("area_m2", bad, 1)

    def test_limit_counts_need_evidence_and_cannot_exceed_failed_designs(self):
        spec = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 3, 5),),
            airspeed="chain",
            speed_m_s=15,
            limits=grid.Limits(max_mass_kg=0.1, min_range_km=2000),
        )
        result = search.run_search(self.case, spec)
        self.assertEqual(result.failures, {"Mass": 3, "Range": 3})
        self.assertEqual(search.verify_result(self.case, spec, result.to_dict()), result)
        for failures in ({"Mass": 3, "Range": 3, "Unspecified": 1}, {"Mass": 1, "Range": 1}):
            with self.assertRaises(ValueError):
                search.verify_result(self.case, spec, dict(result.to_dict(), failures=failures))
        mixed = replace(spec, limits=grid.Limits(max_mass_kg=self.case.wing.mass_kg))
        result = search.run_search(self.case, mixed)
        self.assertIsNotNone(result.best)
        self.assertIsNotNone(result.closest)
        self.assertEqual(search.verify_result(self.case, mixed, result.to_dict()), result)
        with self.assertRaises(ValueError):
            search.verify_result(self.case, mixed, dict(result.to_dict(), failures={"Mass": 3}))

    def test_speed_bounds_and_closest_flight(self):
        axis = search.SearchAxis("parallel_cells", 4, 4)
        for speed in (0, 0.99, 60.01, 1e308, float("nan")):
            with self.assertRaises(ValueError):
                search.SearchSpec((axis,), airspeed="chain", speed_m_s=speed)
        spec = search.SearchSpec((axis,), limits=grid.Limits(min_range_km=150, max_bay_c=30))
        result = search.run_search(self.case, spec)
        self.assertIsNone(result.best)
        self.assertIsNotNone(result.closest)
        design, _ = grid.design_case(self.case, {"parallel_cells": 4})
        candidates = []
        for point in endurance.sweep(design).points:
            if point.chain is not None:
                chain = point.chain
                check = search.drive_limits.evaluate(design, chain, spec.drive)
                flight = grid.Design((4,), design, chain.speed_m_s, chain, drive_check=check)
                candidates.append(search._excess(flight, spec))
        self.assertAlmostEqual(result.closest.excess, min(candidates))

    def test_a_seed_can_stop_short_of_the_best_design(self):
        # docs/design-sweeps.md, "Four-input check": eight of seeds 0 to 9 end within 0.01 % of 300.09 min and
        # two stop 11 % short.
        axes = (
            search.SearchAxis("area_m2", 0.2, 1.2),
            search.SearchAxis("chord_m", 0.1, 0.3),
            search.SearchAxis("parallel_cells", 1, 12),
            search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),
        )
        best = {}
        for seed in range(10):
            spec = search.SearchSpec(
                axes,
                airspeed="chain",
                speed_m_s=15,
                limits=grid.Limits(max_mass_kg=5),
                seed=seed,
                version=1,
            )
            best[seed] = search.run_search(self.case, spec).best
        short = [seed for seed, design in best.items() if design.score < 300.09 * 0.9999]
        self.assertEqual(short, [0, 8])
        for seed in short:
            self.assertAlmostEqual(best[seed].score, 267.14, places=2)
            self.assertEqual(best[seed].values, (0.612, 0.18, 10, 439))
        self.assertAlmostEqual(best[5].score, 300.09, places=2)

    def test_saved_evidence_with_corrected_wording_still_opens(self):
        # Studio once advised a lower Kv for a motor-voltage shortfall; a file that holds that sentence opens.
        case = replace(self.case, series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=900)
        spec = search.SearchSpec(
            (search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),),
            airspeed="chain",
            speed_m_s=15,
            designs=40,
            seed=1,
        )
        result = search.run_search(case, spec)
        text = json.dumps(result.to_dict())
        self.assertIn("choose a higher Kv", text)
        saved = json.loads(text.replace("choose a higher Kv", "choose a lower Kv"))
        self.assertEqual(search.verify_result(case, spec, saved), result)
        altered = json.loads(text.replace("choose a higher Kv", "choose a bigger Kv"))
        with self.assertRaisesRegex(ValueError, "evidence differs from the current model"):
            search.verify_result(case, spec, altered)

    def test_method_versions_and_restart_evidence(self):
        axes = (
            search.SearchAxis("area_m2", 0.2, 1.2),
            search.SearchAxis("chord_m", 0.1, 0.3),
            search.SearchAxis("parallel_cells", 1, 12),
            search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),
        )
        spec = search.SearchSpec(
            axes, airspeed="chain", speed_m_s=15, limits=grid.Limits(max_mass_kg=5), version=2
        )
        old = replace(spec, version=1)
        old_data = old.to_dict()
        del old_data["version"]
        self.assertEqual(search.SearchSpec.from_dict(old_data), old)
        old_result = search.run_search(self.case, old)
        self.assertNotIn("starts", old_result.to_dict())
        self.assertEqual(search.verify_result(self.case, old, old_result.to_dict()), old_result)
        result = search.run_search(self.case, spec)
        self.assertEqual(result, search.run_search(self.case, spec))
        self.assertEqual(result.tried, 800)
        self.assertEqual(len(result.starts), 4)
        self.assertEqual(search.verify_result(self.case, spec, result.to_dict()), result)
        record = json.loads(json.dumps(result.to_dict()))
        with self.assertRaises(ValueError):
            search.verify_result(self.case, spec, dict(record, starts=[]))
        record["starts"][0]["finish"]["score"] += 1
        with self.assertRaises(ValueError):
            search.verify_result(self.case, spec, record)
        record = result.to_dict()
        record["starts"][0]["evaluated"] = 801
        with self.assertRaises(ValueError):
            search.verify_result(self.case, spec, record)

    def test_exhaustive_restart_methods_have_no_starts(self):
        for version in (2, 3):
            with self.subTest(version=version):
                spec = search.SearchSpec(
                    (search.SearchAxis("parallel_cells", 3, 5),), version=version
                )
                result = search.run_search(self.case, spec)
                self.assertTrue(result.exhaustive)
                self.assertEqual((result.version, result.starts), (version, ()))
                self.assertEqual(search.verify_result(self.case, spec, result.to_dict()), result)

    def test_three_input_fine_grid(self):
        axes = (
            search.SearchAxis("area_m2", 0.4, 0.8, (0.4, 0.5, 0.6, 0.7, 0.8)),
            search.SearchAxis("parallel_cells", 3, 6),
            search.SearchAxis("chord_m", 0.18, 0.22, (0.18, 0.19, 0.2, 0.21, 0.22)),
        )
        spec = search.SearchSpec(axes, airspeed="chain", speed_m_s=15, designs=100)
        exact = search.run_search(self.case, spec)
        approx = search.run_search(self.case, replace(spec, designs=80))
        self.assertTrue(exact.exhaustive)
        self.assertGreaterEqual(approx.best.score, exact.best.score * 0.995)


class SearchMethodTwoTests(unittest.TestCase):
    """Method 2 as 0.4.0 released it, where method 3's default no longer reaches it."""

    def test_budget_left_after_converged_restarts_samples_further_designs(self):
        spec = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 1, 24),),
            airspeed="chain",
            speed_m_s=15,
            designs=20,
            version=2,
        )
        result = search.run_search(endurance.EnduranceCase(), spec)
        # 8 sampled designs and the 4 restarts' 8 new designs leave 4 of the 20 to further designs.
        self.assertEqual((result.tried, [s.evaluated for s in result.starts]), (20, [3, 2, 0, 3]))
        self.assertEqual(
            search.verify_result(endurance.EnduranceCase(), spec, result.to_dict()), result
        )


class SearchMethodThreeTests(unittest.TestCase):
    """Method 3 on the guide's four-input check, small budgets and refused samples."""

    AXES = (
        search.SearchAxis("area_m2", 0.2, 1.2),
        search.SearchAxis("chord_m", 0.1, 0.3),
        search.SearchAxis("parallel_cells", 1, 12),
        search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),
    )

    def setUp(self):
        self.case = endurance.EnduranceCase()

    def spec(self, **changes):
        return search.SearchSpec(
            self.AXES, airspeed="chain", speed_m_s=15, limits=grid.Limits(max_mass_kg=5), **changes
        )

    def test_method_three_is_the_default_and_four_is_unknown(self):
        self.assertEqual(self.spec().version, 3)
        self.assertEqual(search._restart_plan(800), (160, 426, 4))
        with self.assertRaisesRegex(ValueError, "Unsupported design search version 4"):
            self.spec(version=4)

    def test_four_input_check_ends_near_the_best_design(self):
        # docs/design-sweeps.md, "Four-input check": with 800 designs, nine of seeds 0 to 9 end within
        # 0.01 % of 300.09 min and seed 5 ends 0.19 % short.
        best = {seed: search.run_search(self.case, self.spec(seed=seed)).best for seed in range(10)}
        short = [seed for seed, design in best.items() if design.score < 300.0929 * 0.9999]
        self.assertEqual(short, [5])
        self.assertAlmostEqual(best[5].score, 299.51, places=2)
        self.assertEqual(best[5].values, (0.336, 0.116, 11, 442))
        self.assertAlmostEqual(best[6].score, 300.09, places=2)
        self.assertEqual(best[6].values, (0.319, 0.113, 11, 442))

    def test_saved_search_replays_and_checks_its_starts(self):
        spec = self.spec(seed=5)
        result = search.run_search(self.case, spec)
        self.assertEqual((result.version, len(result.starts)), (3, 4))
        record = json.loads(json.dumps(result.to_dict()))
        self.assertEqual(search.verify_result(self.case, spec, record), result)
        self.assertEqual(search.replay_search(self.case, spec).to_dict(), result.to_dict())
        with self.assertRaisesRegex(ValueError, "Unsupported or incomplete"):
            search.verify_result(self.case, replace(spec, version=2), record)
        first, second, *rest = record["starts"]
        refused = next(w for w in record["witnesses"] if w["status"] == "refused")
        for starts, reason in (
            ([], "Invalid search starts"),
            (record["starts"] + [first], "Invalid search starts"),
            ([second, first, *rest], "Inconsistent search start evidence"),
            ([first, dict(second, start=refused), *rest], "Inconsistent search start evidence"),
        ):
            with self.subTest(reason=reason, starts=len(starts)):
                with self.assertRaisesRegex(ValueError, reason):
                    search.verify_result(self.case, spec, dict(record, starts=starts))

    def test_small_budgets_start_only_where_each_start_has_two_designs(self):
        # Budgets of 9 and 10 leave fewer than two designs to share, so no start runs.
        expected = {
            9: [],
            10: [],
            11: [3],
            12: [4],
            14: [4, 2],
            20: [6, 2, 2, 2],
            45: [18, 6, 6, 6],
        }
        for budget, evaluated in expected.items():
            with self.subTest(budget=budget):
                spec = self.spec(designs=budget)
                result = search.run_search(self.case, spec)
                self.assertEqual([s.evaluated for s in result.starts], evaluated)
                self.assertEqual(search.verify_result(self.case, spec, result.to_dict()), result)
                self.assertEqual(
                    search.no_starts_reason(result),
                    None if evaluated else "No restarts: the budget is too small.",
                )
        record = search.run_search(self.case, self.spec(designs=10)).to_dict()
        donor = search.run_search(self.case, self.spec(designs=11)).to_dict()
        with self.assertRaisesRegex(ValueError, "Invalid search starts"):
            search.verify_result(
                self.case, self.spec(designs=10), dict(record, starts=donor["starts"])
            )

    def test_a_refused_sample_starts_from_a_later_usable_design(self):
        # At the default chord most areas of 0.01-20 m² have an aspect ratio outside the wing study.
        # With 20 designs and seed 2 the whole sample is refused, so method 3 tries further designs
        # and starts from the first usable one. Method 2 starts from refused designs and finds none.
        spec = search.SearchSpec(
            (search.SearchAxis("area_m2", 0.01, 20),),
            airspeed="chain",
            speed_m_s=15,
            designs=20,
            seed=2,
        )
        result = search.run_search(self.case, spec)
        self.assertEqual(
            [(s.start.status, s.start.values) for s in result.starts], [("feasible", (0.909,))]
        )
        self.assertAlmostEqual(result.best.score, 79.15, places=2)
        old = search.run_search(self.case, replace(spec, version=2))
        self.assertIsNone(old.best)
        self.assertEqual({s.start.status for s in old.starts}, {"refused"})
        record = result.to_dict()
        self.assertEqual(search.verify_result(self.case, spec, record), result)
        refused = next(w for w in record["witnesses"] if w["status"] == "refused")
        start = dict(record["starts"][0], start=refused)
        with self.assertRaisesRegex(ValueError, "Inconsistent search start evidence"):
            search.verify_result(self.case, spec, dict(record, starts=[start]))
        # With seed 0 no design of the budget is usable, and the search records no start.
        spec = replace(spec, seed=0)
        none = search.run_search(self.case, spec)
        self.assertEqual((none.counts, none.starts), ({"refused": 20}, ()))
        self.assertEqual(search.verify_result(self.case, spec, none.to_dict()), none)
        self.assertEqual(
            search.no_starts_reason(none), "No restarts: no usable design was found to start from."
        )
        # Method 2 makes no starts only when the budget is too small, and method 1 none at all.
        for version, designs, reason in (
            (2, 8, "No restarts: the budget is too small."),
            (1, 20, None),
        ):
            old = search.run_search(self.case, replace(spec, version=version, designs=designs))
            self.assertEqual(search.no_starts_reason(old), reason)


class SearchMethodThreeDisplayTests(unittest.TestCase):
    """The card and the report give the same reason for a method 3 search without starts."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.addCleanup(self.close_panel)

    def close_panel(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_card_and_report_say_why_a_search_has_no_starts(self):
        card, case = self.panel.design_search, self.panel.endurance.case()
        for axis, designs, reason in (
            (search.SearchAxis("parallel_cells", 1, 24), 10, "the budget is too small"),
            # Every area gives an aspect ratio below the wing study's at the default chord.
            (
                search.SearchAxis("area_m2", 0.1, 0.12),
                13,
                "no usable design was found to start from",
            ),
        ):
            with self.subTest(reason=reason):
                spec = search.SearchSpec((axis,), airspeed="chain", speed_m_s=15, designs=designs)
                result = search.run_search(case, spec)
                self.assertEqual((result.version, result.starts, result.exhaustive), (3, (), False))
                with patch.object(search, "run_search", side_effect=AssertionError("repeated")):
                    card.restore(spec.to_dict(), result.to_dict())
                report = aero_report._Report(self.panel)
                report.search(card)
                for shown in (card.status.text(), Document("".join(report.html)).text):
                    self.assertIn(f"No restarts: {reason}.", shown)
                    self.assertEqual(shown.count("No restarts"), 1)

    def test_card_and_report_say_a_start_can_begin_after_the_sample(self):
        card, case = self.panel.design_search, self.panel.endurance.case()
        # As in SearchMethodThreeTests: the whole sample of seed 2 is refused, so the start comes later.
        axis = search.SearchAxis("area_m2", 0.01, 20)
        spec = search.SearchSpec((axis,), airspeed="chain", speed_m_s=15, designs=20, seed=2)
        result = search.run_search(case, spec)
        self.assertEqual([s.start.status for s in result.starts], ["feasible"])
        card.restore(spec.to_dict(), result.to_dict())
        report = aero_report._Report(self.panel)
        report.search(card)
        for shown in (card.status.text(), Document("".join(report.html)).text):
            self.assertIn(
                "Each start's first design comes from the exploration sample, or from the designs "
                "tried after it if the sample held no usable design.",
                shown,
            )


if __name__ == "__main__":
    unittest.main()
