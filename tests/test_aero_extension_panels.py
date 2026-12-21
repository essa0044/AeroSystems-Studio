"""Cross-card behaviour of saved uncertainty and optimisation results."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QMessageBox

from aerostudio import aero_experiment, aero_report, lab_api
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.window import Studio
from tests.test_reconciliation_panel import wait_until


class DesktopExtensionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "design.aero"
        self.w = Studio()
        self.w.show_workspace("aerodynamics")
        self.w.resize(900, 600)
        self.w.show()
        self.addCleanup(self.close_studio)

    def close_studio(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.w.close()
        self.w.deleteLater()
        self.app.processEvents()

    def run_both(self):
        panel = self.w.aero
        band = panel.endurance.band_card
        band.draws.setValue(8)
        band.seed.setText("32")
        band.spread.setValue(0)
        search = panel.design_search
        search.budget.setValue(24)
        search.seed.setValue(9)
        band.run_button.click()
        search.run_button.click()
        self.assertTrue(wait_until(lambda: band.job is None and not search.running, 30000))
        self.assertIsNotNone(band.band_result(), band.status.text())
        self.assertIsNotNone(search.result, search.status.text())
        return panel

    def test_roundtrip_report_replay_and_stale_results(self):
        panel = self.run_both()
        self.assertTrue(panel.experiment.dirty())
        data = panel.experiment.data()
        aero_experiment.save(self.path, data)
        envelope = json.loads(self.path.read_text(encoding="utf-8"))
        restored = AeroLabPanel()
        self.addCleanup(restored.deleteLater)
        with patch(
            "aerostudio.design_search.run_search",
            side_effect=AssertionError("desktop repeated search"),
        ):
            restored.experiment.restore(self.path)
        self.assertFalse(restored.experiment.dirty())
        self.assertIn("not repeated", restored.experiment.message.text())
        self.assertEqual(restored.endurance.band_card.seed.text(), "32")
        self.assertEqual(restored.design_search.budget.value(), 24)
        method = restored.design_search.method
        self.assertEqual([method.itemData(i) for i in range(method.count())], [3, 2, 1])
        self.assertEqual(method.currentData(), 3)
        aero_experiment.verify(data, restored.experiment.data())
        html = aero_report.render(restored, include_experiment=True)
        for phrase in (
            "Endurance uncertainty",
            "Bounded design search",
            "Search starts",
            "5th",
            "95th",
            "not repeated",
        ):
            self.assertIn(phrase, html)
        for operation, key in (("design_search", "design_search"), ("endurance", "endurance_band")):
            replay = lab_api.invoke(operation, {"experiment": envelope})
            aero_experiment.verify(data["results"][key], replay[key])
        restored.endurance.chain_speed.setValue(restored.endurance.chain_speed.value() + 1)
        self.assertTrue(restored.experiment.dirty())
        for part in ("controls", "results"):
            self.assertNotIn("design_search", restored.experiment.data()[part])
            self.assertNotIn("endurance_band", restored.experiment.data()[part])

    def test_earlier_band_and_search_methods_restore_without_migration(self):
        from dataclasses import replace
        from aerostudio import design_search, endurance_uncertainty

        panel = self.run_both()
        data = panel.experiment.data()
        controls, results = data["controls"], data["results"]
        controls["endurance_band"]["version"] = 1
        case = panel.endurance.case()
        band = endurance_uncertainty.run(
            case,
            panel.endurance.speed_m_s(),
            limits=panel.endurance.drive_limits(),
            **controls["endurance_band"],
        )
        results["endurance_band"] = band.to_dict()
        spec = replace(panel.design_search.spec(), version=1)
        controls["design_search"] = spec.to_dict()
        results["design_search"] = design_search.run_search(case, spec).to_dict()
        aero_experiment.save(self.path, data)
        restored = AeroLabPanel()
        self.addCleanup(restored.deleteLater)
        restored.experiment.restore(self.path)
        self.assertEqual(restored.design_search.method.currentData(), 1)
        self.assertEqual(restored.endurance.band_card.band_result().version, 1)
        self.assertNotIn("Search starts", aero_report.render(restored, include_experiment=True))
        aero_experiment.verify(data, restored.experiment.data())

    def test_a_change_during_a_run_leaves_the_earlier_band_marked_outdated(self):
        from aerostudio.endurance_band_panel import OUTDATED

        band = self.w.aero.endurance.band_card
        band.draws.setValue(8)
        band.run_button.click()
        self.assertTrue(wait_until(lambda: band.job is None, 30000))
        earlier = band.band_result()
        self.assertIsNotNone(earlier, band.status.text())
        band.draws.setValue(band.draws.maximum())
        band.run_button.click()
        self.assertIsNotNone(band.job)
        speed = self.w.aero.endurance.chain_speed
        speed.setValue(speed.value() + 1)
        self.assertTrue(wait_until(lambda: band.job is None, 30000))
        # The table still shows the earlier band, so the status must not read only "Run cancelled.".
        self.assertEqual(band.status.text(), OUTDATED)
        self.assertIs(band.result, earlier)
        self.assertIsNone(band.band_result())

    def test_reasons_that_differ_only_in_their_numbers_are_counted_together(self):
        from dataclasses import replace

        from aerostudio import endurance, endurance_uncertainty as eu

        case = replace(
            endurance.EnduranceCase(), series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=900
        )
        result = eu.run(case, 15, draws=32, seed=3)
        report = aero_report._Report(None)
        report.uncertainty_band(result)
        html = "".join(report.html)
        self.assertIn("Reasons that differ only in their numbers are counted together", html)
        self.assertIn("<td>8</td>", html)
        self.assertEqual(html.count("The motor needs"), 1)
        band = self.w.aero.endurance.band_card
        band.result = result
        band._display()
        self.assertIn("8 × such as: The motor needs 6.48 V", band.status.text())
        self.assertIn("1 × At 15.0 m/s the propeller efficiency", band.status.text())

    def test_editing_a_saved_band_does_not_replace_the_open_experiment(self):
        from PySide6.QtWidgets import QFileDialog

        panel = self.run_both()
        data = panel.experiment.data()
        data["results"]["endurance_band"]["accepted"] += 1
        aero_experiment.save(self.path, data)
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.path), "")):
            panel.experiment.open_dialog()
        self.assertIs(self.w.aero, panel)
        self.assertIn("unchanged", panel.experiment.message.text())
        self.assertIsNotNone(panel.design_search.result)
