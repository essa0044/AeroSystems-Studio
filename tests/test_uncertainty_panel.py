import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEventLoop, Qt, QTimer
from PySide6.QtWidgets import QApplication

from aerostudio import model, uncertainty, uncertainty_panel
from aerostudio.uncertainty_panel import UncertaintyPanel


class UncertaintyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.project = model.default_project()
        self.panel = UncertaintyPanel()
        self.panel.bind(self.project)
        self.panel.resize(840, 640)
        self.panel.show()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def wait_for_ensemble(self):
        loop = QEventLoop()
        check = QTimer()
        check.timeout.connect(lambda: loop.quit() if self.panel.job is None else None)
        timeout = QTimer()
        timeout.setSingleShot(True)
        timeout.timeout.connect(loop.quit)
        try:
            check.start(5)
            timeout.start(10000)
            if self.panel.job is not None:
                loop.exec()
        finally:  # a polling timer left running once turned a failed wait into a segfault
            check.stop()
            timeout.stop()
        self.assertIsNone(self.panel.job)
        self.assertIsNotNone(self.panel.result, self.panel.status.text())

    def test_outcome_selector_uses_the_shared_outcome_units(self):
        self.assertIs(uncertainty_panel.OUTCOMES, uncertainty.OUTCOMES)
        self.assertEqual(
            [self.panel.outcome.itemData(index) for index in range(self.panel.outcome.count())],
            list(uncertainty.OUTCOMES),
        )
        self.assertEqual(self.panel.outcome.itemText(0), "Time to empty (min)")

    def test_outage_evidence_censoring_and_ranked_measurement(self):
        panel = self.panel
        self.project.scenario.fault = "Generator outage"
        panel.refresh_status()
        self.assertIn("45 min duration", panel.scenario_context.text())
        self.assertIn("20 °C ambient", panel.scenario_context.text())
        self.assertIn("Generator outage at 15 min", panel.scenario_context.text())
        evidence = panel.evidence.model()
        self.assertGreater(evidence.rowCount(), 1)
        panel.evidence.selectRow(1)
        self.assertIn("Measurement", panel.evidence_detail.text())
        self.assertIn(evidence.index(1, 0).data(), panel.evidence_detail.text())

        panel.seed.setValue(103)
        panel.run_button.click()
        self.assertFalse(panel.run_button.isEnabled())
        self.wait_for_ensemble()
        self.assertIn("seed 103", panel.status.text())
        self.assertIn("still charged at scenario end", panel.summary.text())
        self.assertIn("Percentiles and ranking use runs that reached empty", panel.summary.text())
        ranking = panel.ranking.model()
        self.assertEqual(ranking.index(0, 0).data(), "1")
        self.assertIn("capacity", ranking.index(0, 1).data().lower())
        self.assertTrue(ranking.index(0, 3).data())

        panel.channel.setCurrentIndex(panel.channel.findData("unserved_w"))
        self.assertEqual(panel.plot.unit, "W")
        self.assertIsNotNone(panel.plot.band)
        self.assertFalse(panel.plot.grab().isNull())
        panel.outcome.setCurrentIndex(panel.outcome.findData("energy_unserved_wh"))
        self.assertIn("Wh", panel.summary.text())

        first = panel.result
        panel.run_button.click()
        self.wait_for_ensemble()
        self.assertEqual(panel.result, first)

    def test_snapshot_stale_results_and_zero_spread_rerun(self):
        panel = self.panel
        panel.samples.setValue(16)
        panel.run_button.click()
        self.project.scenario.ambient_c += 5
        panel.spread.setValue(0)
        panel.samples.setValue(8)
        self.wait_for_ensemble()
        self.assertIn("Inputs have changed", panel.status.text())
        self.assertEqual(panel.result.samples, 16)
        self.assertEqual(panel.result.scale, 1)

        panel.run_button.click()
        self.wait_for_ensemble()
        self.assertNotIn("Inputs have changed", panel.status.text())
        self.assertEqual(panel.result.samples, 8)
        self.assertEqual(panel.result.scale, 0)
        panel.outcome.setCurrentIndex(panel.outcome.findData("peak_temp_c"))
        self.assertIn("varying inputs and outcomes", panel.rank_note.text())
        self.assertEqual(panel.ranking.model().rowCount(), 0)
        self.assertEqual(panel.result.temp_c.p50[0], self.project.scenario.ambient_c)
        self.assertEqual(panel.result.temp_c.p05, panel.result.temp_c.p95)

    def test_no_connected_storage_preserves_other_channels(self):
        panel = self.panel
        for component in self.project.components:
            if component.kind == "battery":
                component.enabled = False
        panel.refresh_status()
        panel.samples.setValue(8)
        panel.run_button.click()
        self.wait_for_ensemble()
        self.assertIn("without connected storage", panel.summary.text())
        panel.outcome.setCurrentIndex(panel.outcome.findData("final_soc_pct"))
        self.assertIn("without connected storage", panel.summary.text())
        panel.channel.setCurrentIndex(panel.channel.findData("soc_pct"))
        self.assertIn("without connected storage", panel.plot.accessibleDescription())
        self.assertIsNone(panel.plot.band)
        self.assertFalse(panel.plot.grab().isNull())

        panel.channel.setCurrentIndex(panel.channel.findData("temp_c"))
        self.assertIsNotNone(panel.plot.band)
        panel.outcome.setCurrentIndex(panel.outcome.findData("peak_temp_c"))
        self.assertIn("°C", panel.summary.text())

    def test_fault_after_the_run_ends_is_named_as_a_warning(self):
        """No run of the ensemble reaches a fault set after the run ends, so the panel warns (review finding SC-07)."""
        panel, scene = self.panel, self.project.scenario
        self.assertTrue(panel.fault_warning.isHidden())
        scene.fault, scene.fault_min = "Generator outage", 1000.0
        panel.refresh_status()
        self.assertTrue(
            panel.scenario_context.text().endswith(
                "Generator outage at 1000 min (after the run ends)"
            )
        )
        self.assertFalse(panel.fault_warning.isHidden())
        self.assertEqual(panel.fault_warning.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(
            panel.fault_warning.text(),
            "Warning: Generator outage at 1000 min is after the run ends at "
            "45 min, so it does not happen in any run of the ensemble.",
        )
        scene.fault_min = 45.0
        panel.refresh_status()
        self.assertTrue(panel.scenario_context.text().endswith("Generator outage at 45 min"))
        self.assertTrue(panel.fault_warning.isHidden())
