"""Regression cases for the released search and band methods and their evidence displays."""

import json
from dataclasses import replace
from pathlib import Path
import unittest
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from aerostudio import aero_experiment as ex, aero_report, design_search as search
from aerostudio import aero_codec, design_sweep as grid, endurance, endurance_uncertainty as eu
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aero_extensions import completed
from tests.test_aero_api import invoke
from tests.test_aero_report import Document

DATA = Path(__file__).parent / "fixtures"


def mixed_case():
    return replace(
        endurance.EnduranceCase(), series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=900
    )


def mixed_spec(budget, version=2):
    return search.SearchSpec(
        (search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),),
        airspeed="chain",
        speed_m_s=15,
        designs=budget,
        version=version,
    )


class ReleasedMethodTests(unittest.TestCase):
    def test_method_two_pins_all_ten_documented_seeds(self):
        axes = (
            search.SearchAxis("area_m2", 0.2, 1.2),
            search.SearchAxis("chord_m", 0.1, 0.3),
            search.SearchAxis("parallel_cells", 1, 12),
            search.SearchAxis("motor_kv_rpm_per_v", 300, 1500),
        )
        expected = (299.45, 299.11, 298.90, 299.70, 299.50, 298.69, 297.32, 298.68, 299.50, 298.05)
        for seed, score in enumerate(expected):
            with self.subTest(seed=seed):
                spec = search.SearchSpec(
                    axes,
                    airspeed="chain",
                    speed_m_s=15,
                    limits=grid.Limits(max_mass_kg=5),
                    seed=seed,
                    version=2,
                )
                result = search.run_search(endurance.EnduranceCase(), spec)
                self.assertEqual(result.tried, 800)
                self.assertEqual(len(result.starts), 4)
                self.assertAlmostEqual(result.best.score, score, places=2)

    def test_method_one_records_written_before_method_two_was_introduced(self):
        # Unmodified record format and numeric results from the method-one code at 281761c.
        case = mixed_case()
        fixture = json.loads((DATA / "search-method1-281761c.json").read_text(encoding="utf-8"))
        spec = search.SearchSpec.from_dict(fixture["spec"])
        verified = search.verify_result(case, spec, fixture["result"])
        self.assertEqual(verified.counts, {"refused": 9, "feasible": 15})
        ex.verify(fixture["result"], search.replay_search(case, spec).to_dict())
        saved = json.loads((DATA / "band-method1-281761c.json").read_text(encoding="utf-8"))
        band = eu.BandResult.from_dict(saved)
        self.assertEqual((band.accepted, band.refused), (6, 2))
        ex.verify(saved, eu.replay(case, band).to_dict())
        relabelled = eu.BandResult.from_dict(dict(saved, version=2))
        with self.assertRaises(ValueError):
            eu.replay(case, relabelled)

    def test_method_two_cancels_inside_a_restart(self):
        progress = []
        spec = mixed_spec(40)  # 10 exploration samples, all distinct for this seed.
        self.assertIsNone(
            search.run_search(
                mixed_case(),
                spec,
                lambda n, t: progress.append((n, t)),
                lambda: len(progress) >= 13,
            )
        )
        self.assertEqual(progress, [(n, 40) for n in range(1, 14)])

    def test_missing_version_defaults_to_method_one_in_headless_replay(self):
        body = completed(method=1)
        del body["data"]["controls"]["design_search"]["version"]
        actual = invoke("design_search", body)["design_search"]
        ex.verify(body["data"]["results"]["design_search"], actual)
        self.assertEqual(actual["version"], 1)

    def test_only_full_replay_checks_all_restarts_in_order(self):
        body = completed()
        controls = body["data"]["controls"]
        controls["case"] = aero_codec.encode(mixed_case())
        controls["design_sweep"]["airspeed"] = "chain"
        spec = mixed_spec(40)
        controls["design_search"] = spec.to_dict()
        saved = search.run_search(mixed_case(), spec)
        self.assertEqual(len(saved.starts), 4)
        for starts in (
            saved.starts[:1],
            tuple(reversed(saved.starts)),
            tuple(replace(s, evaluated=0) for s in saved.starts),
        ):
            record = replace(saved, starts=starts).to_dict()
            self.assertEqual(search.verify_result(mixed_case(), spec, record).starts, starts)
            body["data"]["results"]["design_search"] = record
            with self.assertRaisesRegex(ValueError, "cannot reproduce the saved experiment"):
                invoke("design_search", body)

    def test_method_two_zero_spread_leaves_nominal_thermal_model(self):
        case = endurance.EnduranceCase()
        band = eu.run(case, 15, draws=5, spread=0, version=2)
        thermal = next(i for i in band.inputs if i.key == "motor_thermal")
        self.assertEqual(thermal.lower, thermal.nominal)
        self.assertEqual(thermal.upper, thermal.nominal)
        nominal = endurance.chain(case, 15)
        expected = search.drive_limits.evaluate(case, nominal, band.limits).motor_c
        self.assertEqual(band.accepted, 5)
        self.assertAlmostEqual(band.bands["motor_temperature_c"].p05, expected)
        self.assertEqual(
            band.bands["motor_temperature_c"].p05, band.bands["motor_temperature_c"].p95
        )


class SearchCardDisplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.addCleanup(self.close_panel)
        self.card = self.panel.design_search
        self.chain = self.panel.endurance
        self.chain.inputs["series_cells"].setValue(2)
        self.chain.inputs["parallel_cells"].setValue(8)
        self.chain.inputs["motor_kv_rpm_per_v"].setValue(900)

    def close_panel(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def show(self, spec):
        case = self.chain.case()
        result = search.run_search(case, spec)
        with patch.object(search, "run_search", side_effect=AssertionError("repeated search")):
            self.card.restore(spec.to_dict(), result.to_dict())
        report = aero_report._Report(self.panel)
        report.search(self.card)
        return result, self.card.status.text(), Document("".join(report.html))

    def test_budget_counts_and_refused_start_are_reported_verbatim(self):
        for budget in (1, 9, 13):
            with self.subTest(budget=budget):
                result, text, doc = self.show(mixed_spec(budget))
                self.assertEqual(result.tried, budget)
                if budget == 1:
                    self.assertFalse(result.starts)
                    self.assertIn("No restarts: the budget is too small", text)
                    self.assertIn("No restarts: the budget is too small", doc.text)
                    continue
                if budget == 9:
                    self.assertEqual([start.evaluated for start in result.starts], [1])
                    self.assertIn("Start 1 (1 new design)", text)
                if budget == 13:
                    self.assertEqual(
                        [(s.start.status, s.finish.status, s.evaluated) for s in result.starts],
                        [
                            ("feasible", "feasible", 2),
                            ("feasible", "feasible", 1),
                            ("refused", "refused", 1),
                            ("feasible", "feasible", 1),
                        ],
                    )
                    self.assertIn("Spread between feasible results", doc.text)
                    self.assertIn("3 of 4 starts", doc.text)
                for shown in (text, doc.text):
                    self.assertIn("Small budgets and previously evaluated designs", shown)
                    self.assertIn(
                        "Each start's first design comes from the exploration sample", shown
                    )
                    self.assertIn(
                        f"{sum(s.finish.status == 'feasible' for s in result.starts)} of {len(result.starts)} starts",
                        shown,
                    )
                self.assertIn(["Run", "New designs", "First design", "Best result"], doc.rows)
                self.assertNotIn("1 new designs", text)
