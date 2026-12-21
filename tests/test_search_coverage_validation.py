"""Saved search and band input validation and independent evidence checks."""

from copy import deepcopy
from dataclasses import replace
import unittest
from unittest.mock import patch

from aerostudio import design_search as search, design_sweep as grid, endurance
from aerostudio import endurance_uncertainty as eu
from aerostudio import cell_profile
from tests.test_aero_codec import section, battery
from tests.test_endurance import stand_fit
from tests.test_search_coverage_regressions import mixed_case, mixed_spec


class SearchValidationTests(unittest.TestCase):
    def test_bad_axis_and_spec_settings_are_named(self):
        for args, reason in (
            (("unknown", 1, 2), "Unknown design input"),
            (("parallel_cells", 1.5, 3), "whole numbers"),
            (("area_m2", 0.6, 0.5), "bounds must be ordered"),
            (("area_m2", 0.4, 0.6, (float("nan"),)), "invalid allowed value"),
            (("area_m2", 0.4, 0.6, (0.5, 0.5)), "distinct and ascending"),
            (("parallel_cells", 3, 5, (3, 4.5)), "invalid allowed value"),
            (("area_m2", 0.4001, 0.4002), "card's precision"),
        ):
            with self.subTest(args=args), self.assertRaisesRegex(ValueError, reason):
                search.SearchAxis(*args)
        spec = mixed_spec(13)
        for updates, reason in (
            ({"version": 4}, "Unsupported design search version"),
            ({"axes": spec.axes * 2}, "one to four different"),
            ({"objective": "unknown"}, "supported objective"),
            ({"cell_mass_kg": -1}, "Mass assumptions"),
            ({"designs": 0}, "Design budget"),
            ({"limits": None}, "Supply design and drive limits"),
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, reason):
                replace(spec, **updates)
        fitted = replace(mixed_case(), motor_fit=stand_fit())
        spec = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 8, 8),),
            drive=search.drive_limits.DriveLimits(max_motor_c=80),
        )
        with self.assertRaisesRegex(ValueError, "temperatures are unavailable"):
            search.check_case(fitted, spec)

    def test_result_rejects_malformed_evidence_and_summary(self):
        spec = mixed_spec(13)
        result = search.run_search(mixed_case(), spec)
        record = result.to_dict()
        best, refused = record["witnesses"]
        for witness, reason in (
            ({}, "Invalid search evidence"),
            (dict(best, values=[]), "evidence dimensions"),
            (dict(best, values=[1]), "outside the input range"),
            (dict(best, values=[850.5]), "not on the input lattice"),
            (dict(best, score=1), "evidence differs from the current model"),
        ):
            with self.subTest(witness=witness), self.assertRaisesRegex(ValueError, reason):
                search.verify_result(mixed_case(), spec, dict(record, witnesses=[witness, refused]))
        for updates, reason in (
            ({"tried": True}, "Invalid design count"),
            ({"exhaustive": True}, "Invalid exhaustive search flag"),
            ({"witnesses": []}, "Invalid search witnesses"),
            ({"witnesses": [None]}, "Duplicate or empty"),
            ({"witnesses": [best, best]}, "Duplicate or empty"),
            ({"best": None}, "Invalid best search evidence"),
            ({"closest": best}, "Invalid closest search evidence"),
            ({"counts": {"refused": 13, "feasible": True}}, "Invalid search counts"),
            ({"counts": {"unknown": 13}}, "Invalid search outcome counts"),
            ({"counts": {"refused": 13}}, "Inconsistent search counts"),
            ({"refusals": {}}, "Inconsistent search counts"),
            ({"edges": None}, "Invalid search boundary evidence"),
            ({"edges": ["made up"]}, "Inconsistent search boundary evidence"),
            ({"starts": None}, "Invalid search starts"),
            ({"starts": [None]}, "Invalid search start evidence"),
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, reason):
                search.verify_result(mixed_case(), spec, dict(record, **updates))
        oversized = [dict(s, evaluated=5) for s in record["starts"]]
        with self.assertRaisesRegex(ValueError, "Invalid restart evaluation count"):
            search.verify_result(mixed_case(), spec, dict(record, starts=oversized))
        # Explicit allowed values remain exact even if a damaged witness is on the numeric lattice.
        restricted = search.SearchSpec(
            (search.SearchAxis("parallel_cells", 3, 5, (3, 5)),), airspeed="chain", speed_m_s=15
        )
        raw = search.run_search(endurance.EnduranceCase(), restricted).to_dict()
        raw["witnesses"][0]["values"] = [4]
        with self.assertRaisesRegex(ValueError, "not on the input lattice"):
            search.verify_result(endurance.EnduranceCase(), restricted, raw)

    def test_refused_mass_and_speed_search_diagnostics(self):
        case = endurance.EnduranceCase()
        spec = search.SearchSpec(
            (search.SearchAxis("series_cells", 1, 1), search.SearchAxis("parallel_cells", 1, 1)),
            airspeed="chain",
            speed_m_s=15,
            cell_mass_kg=10,
        )
        row = search.evaluate(case, spec, (1, 1))
        self.assertEqual(row.refusal, "Mass outside the chain's range.")
        spec = search.SearchSpec((search.SearchAxis("area_m2", 0.1, 0.1),))
        row = search.evaluate(case, spec, (0.1,))
        self.assertEqual(row.status, "refused")
        self.assertIn("aspect ratio", row.refusal)
        with patch.object(endurance, "sweep", side_effect=ValueError("invalid measured wing")):
            row = search.evaluate(
                case, replace(spec, axes=(search.SearchAxis("area_m2", 0.4, 0.4),)), (0.4,)
            )
        self.assertEqual(row.refusal, "invalid measured wing")

    def test_method_one_reports_progress_and_can_stop_short_when_few_points_remain(self):
        case = endurance.EnduranceCase()
        spec = search.SearchSpec(
            (search.SearchAxis("area_m2", 0.4, 0.655),),
            airspeed="chain",
            speed_m_s=15,
            designs=255,
            version=1,
        )
        seen = []
        result = search.run_search(case, spec, lambda n, total: seen.append((n, total)))
        self.assertEqual(result.tried, 253)
        self.assertEqual(seen, [(n, 255) for n in range(1, 254)])
        self.assertFalse(result.exhaustive)
        self.assertAlmostEqual(result.best.score, 84.06522036823637)
        cancelled = []
        self.assertIsNone(
            search.run_search(
                case, spec, lambda n, total: cancelled.append(n), lambda: len(cancelled) >= 3
            )
        )
        self.assertEqual(cancelled, [1, 2, 3])

    def test_restarter_can_exhaust_a_small_sample_before_it_exhausts_its_budget(self):
        case = endurance.EnduranceCase()
        axes = (
            search.SearchAxis("parallel_cells", 3, 4),
            search.SearchAxis("series_cells", 4, 5),
            search.SearchAxis("motor_kv_rpm_per_v", 700, 701),
            search.SearchAxis("mass_kg", 3.5, 3.51),
        )
        spec = search.SearchSpec(
            axes, airspeed="chain", speed_m_s=15, designs=13, seed=3161, version=2
        )
        progress = []
        result = search.run_search(case, spec, lambda n, total: progress.append((n, total)))
        self.assertEqual(result.tried, 13)
        self.assertEqual(progress, [(n, 13) for n in range(1, 14)])
        self.assertEqual(
            [(s.start.values, s.evaluated) for s in result.starts],
            [((4, 4, 701, 3.51), 3), ((3, 5, 700, 3.5), 8)],
        )
        self.assertEqual(search.verify_result(case, spec, result.to_dict()), result)

    def test_refused_design_has_no_limit_excess_and_all_speeds_refused(self):
        case = replace(endurance.EnduranceCase(), series_cells=1, motor_kv_rpm_per_v=300)
        spec = search.SearchSpec((search.SearchAxis("series_cells", 1, 1),))
        row = search.evaluate(case, spec, (1,))
        self.assertEqual(row.status, "refused")
        self.assertIn("No airspeed", row.refusal)
        self.assertEqual(search._excess(grid.Design((1,), case, None, None, row.refusal), spec), 0)


class BandValidationTests(unittest.TestCase):
    def test_malformed_band_records_are_rejected(self):
        record = eu.run(mixed_case(), 15, draws=8, seed=3).to_dict()
        for updates, reason in (
            ({"unknown": 0}, "Invalid endurance band record"),
            ({"fingerprint": "a"}, "Invalid endurance band fingerprint"),
            ({"fingerprint": "g" * 64}, "Invalid endurance band fingerprint"),
            ({"accepted": 2}, "counts do not sum"),
            ({"limits": None}, "Invalid endurance band record"),
            ({"bands": {}}, "Invalid endurance band outcomes"),
            ({"refusals": [["reason", 0]]}, "Invalid endurance refusals"),
            ({"refusals": []}, "Invalid endurance refusal count"),
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, reason):
                eu.BandResult.from_dict(dict(record, **updates))
        key = "endurance_min"
        for edits, reason in (
            ({"p05": float("nan")}, "Invalid endurance percentiles"),
            ({"p05": None}, "Incomplete endurance percentiles"),
            ({"p05": 1e6}, "Unordered endurance percentiles"),
            ({"driver": 12}, "Invalid endurance sensitivity"),
            ({"correlation": 2}, "Invalid endurance correlation"),
        ):
            damaged = deepcopy(record)
            damaged["bands"][key].update(edits)
            with self.subTest(edits=edits), self.assertRaisesRegex(ValueError, reason):
                eu.BandResult.from_dict(damaged)
        damaged = deepcopy(record)
        damaged["inputs"][0]["lower"] = damaged["inputs"][0]["upper"] + 1
        with self.assertRaisesRegex(ValueError, "Invalid endurance inputs"):
            eu.BandResult.from_dict(damaged)
        with self.assertRaisesRegex(ValueError, "Invalid endurance band record"):
            eu.replay(mixed_case(), record)
        for operation in (eu.assumptions, eu.run):
            with self.assertRaisesRegex(ValueError, "Invalid drive thermal settings"):
                operation(mixed_case(), 15, limits=None)

    def test_imported_sections_and_cells_supply_their_own_band_basis(self):
        case = replace(
            endurance.EnduranceCase(),
            section_polar=section(),
            cell_profile=cell_profile.dmegc_profile(),
        )
        inputs = {i.key: i for i in eu.assumptions(case, 15)}
        self.assertEqual(
            inputs["section"].basis, "flow5 E387 comparison; assumed for other sections"
        )
        self.assertEqual(inputs["charge"].basis, "fitted cell withheld cutoff RMS")
        result = eu.run(case, 15, draws=4, spread=0)
        self.assertEqual(eu.replay(case, result), result)
        inputs = {i.key: i for i in eu.assumptions(replace(case, cell_profile=battery()), 15)}
        self.assertEqual(inputs["charge"].basis, "assumed; no withheld cell recording")

    def test_single_draw_propeller_preserves_source_and_curve(self):
        base = endurance.GENERIC_PROPELLER
        prop = eu._GenericDraw(base, 0.8, 1.2)
        self.assertEqual(prop.label, base.label)
        self.assertEqual(prop.basis, base.basis)
        self.assertEqual(prop.advance_ratio_range, base.advance_ratio_range)
        self.assertEqual(prop.knots(), base.knots())
        ct, cp = base.coefficients(0.5)
        self.assertEqual(prop.coefficients(0.5), (0.8 * ct, 1.2 * cp))

    def test_canonical_mappings_preserve_keys_and_normalize_array_values(self):
        import numpy as np

        canonical = eu._canonical({"grid": np.array([1.0, 2.0]), "bounds": (1, 2)})
        self.assertEqual(canonical["bounds"], [1, 2])
        self.assertEqual(canonical["grid"]["shape"], (2,))
        self.assertEqual(canonical["grid"]["sha256"], eu._canonical(np.array([1, 2]))["sha256"])
