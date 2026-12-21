"""Desktop study and prediction controls at error and boundary conditions."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QFileDialog, QDialog

from aerostudio import model, predictions, uncertainty
from aerostudio.prediction_panel import AttachMeasurementDialog, PredictionPanel
from aerostudio.study_panel import StudyPanel
from aerostudio.uncertainty_panel import RecordPredictionDialog, UncertaintyPanel, _outcome_line
from tests.test_prediction_panel import attach_with, make_record, wait_until


class StudyBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def widget(self, cls, *args):
        p = cls(*args)
        self.addCleanup(p.deleteLater)
        self.addCleanup(p.close)
        if hasattr(p, "job"):
            self.addCleanup(lambda: wait_until(lambda: p.job is None))
        return p

    def test_study_failed_trace_export_stale_and_worker_refusal(self):
        p = self.widget(StudyPanel)
        p.refresh_status()
        p.bind(model.Project("Empty bus", []))
        p.fault.setCurrentText("None")
        p.temps.setText("20")
        p.start()
        self.assertTrue(wait_until(lambda: p.job is None))
        self.assertEqual(len(p.study.cases), 1)
        p.channel.setCurrentIndex(p.channel.findData("soc_pct"))
        self.assertFalse(p.plot.grab().isNull())
        self.assertIn("N/A", p.notes.text())
        p.channel.setCurrentIndex(p.channel.findData("temp_c"))
        p.temps.setText("not numbers")
        self.assertIn("Inputs have changed", p.status.text())
        p.start()
        self.assertIn("Enter ambient temperatures", p.status.text())
        p.temps.setText("200")
        p.start()
        self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIn("Previous results remain", p.status.text())
        first = p.study
        p.finish(p.serial - 1, None, "stale failure")
        self.assertIs(p.study, first)
        self.assertNotIn("stale failure", p.status.text())
        with TemporaryDirectory() as folder:
            folder = Path(folder)
            trace = folder / "bad.csv"
            trace.write_text("wrong,column\n1,2\n")
            with (
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(trace), "")),
                patch("aerostudio.study_panel.warn") as warn,
            ):
                p.import_trace()
            self.assertIsNone(p.trace)
            self.assertEqual(warn.call_args.args[1], "Trace import failed")
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
                p.import_trace()
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                p.export_zip()
            target = folder / "missing" / "study.zip"
            with (
                patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")),
                patch("aerostudio.study_panel.warn") as warn,
            ):
                p.export_zip()
            self.assertEqual(warn.call_args.args[1], "Export failed")
            self.assertFalse(target.exists())
        # A trace is valid for one case but may no longer fit the selected case.
        p.trace = "temp_c", "late.csv", ((999, 21), (1000, 22))
        p.render_case()
        self.assertIsNone(p.match)
        self.assertIn("within", p.notes.text())

    def test_uncertainty_evidence_and_expected_worker_error(self):
        p = self.widget(UncertaintyPanel)
        p.refresh_status()
        with patch(
            "aerostudio.uncertainty_panel.assumptions_for",
            side_effect=ValueError("bad input evidence"),
        ):
            p.bind(model.default_project())
        self.assertIn("bad input evidence", p.status.text())
        self.assertEqual(p.evidence.model().rowCount(), 0)
        p._show_evidence()
        self.assertIn("No evidence inputs", p.evidence_detail.text())
        p.refresh_status()
        evidence = p.evidence.model()
        self.assertGreater(evidence.rowCount(), 0)
        item = evidence.index(0, 0)
        self.assertIn(item.data(), item.data(Qt.ItemDataRole.ToolTipRole))
        p.samples.setValue(8)
        with patch(
            "aerostudio.uncertainty_panel.run_uncertainty",
            side_effect=ValueError("refused ensemble"),
        ):
            p.start()
            p.start()  # while a worker is queued/running, a second click cannot replace it
            self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIn("Ensemble failed. refused ensemble", p.status.text())
        self.assertIsNone(p.result)
        p.start()
        self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIsNotNone(p.result)
        prior = p.result
        with patch(
            "aerostudio.uncertainty_panel.run_uncertainty",
            side_effect=ValueError("one more refusal"),
        ):
            p.start()
            self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIs(p.result, prior)
        self.assertIn("one more refusal", p.status.text())
        dlg = self.widget(RecordPredictionDialog, p.project, prior)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            dlg.save()
        self.assertIsNone(dlg.saved_path)

    def test_prediction_file_dialog_cancel_and_attachment_write_failure(self):
        p = self.widget(PredictionPanel)
        p.attach()
        p.copy_hash()
        p.import_trace()
        with TemporaryDirectory() as folder:
            path = make_record(Path(folder) / "record.json", samples=8)
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
                p.open_dialog()
            self.assertIsNone(p.record)
            self.assertTrue(p.open_record(path))
            self.assertTrue(wait_until(lambda: p.job is None))
            before = path.read_bytes()
            dlg = self.widget(AttachMeasurementDialog, p.record)
            with (
                patch.object(
                    QFileDialog,
                    "getOpenFileName",
                    return_value=(str(Path(folder) / "missing.csv"), ""),
                ),
                patch("aerostudio.prediction_panel.warn") as warn,
            ):
                dlg.choose_file()
            self.assertEqual(warn.call_args.args[1], "File not added")
            self.assertIsNone(dlg.file)
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
                dlg.choose_file()
            with patch.object(AttachMeasurementDialog, "exec", return_value=QDialog.Rejected):
                p.attach()
            self.assertEqual(path.read_bytes(), before)
            with (
                patch.object(AttachMeasurementDialog, "exec", new=attach_with()),
                patch.object(predictions, "append_measurement", side_effect=OSError("read only")),
                patch("aerostudio.prediction_panel.warn") as warn,
            ):
                p.attach()
            self.assertEqual(warn.call_args.args[1], "Attach failed")
            self.assertEqual(path.read_bytes(), before)
            with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
                p.import_trace()
            self.assertIsNone(p._trace)

    def test_prediction_expected_worker_failure_and_unobserved_summary(self):
        p = self.widget(PredictionPanel)
        with TemporaryDirectory() as folder:
            path = make_record(Path(folder) / "record.json", samples=8)
            with patch.object(
                predictions, "rerun", side_effect=ArithmeticError("refused reproduction")
            ):
                self.assertTrue(p.open_record(path))
                self.assertTrue(wait_until(lambda: p.job is None))
            self.assertIn("Reproduction check failed. refused reproduction", p.reproduction.text())
            self.assertIsNone(p._ensemble)
            self.assertTrue(p.attach_button.isEnabled())
        result = uncertainty.run_uncertainty(model.default_project(), samples=8, seed=13, scale=0)
        outcome = result.outcomes["time_to_empty_min"]
        self.assertFalse(outcome.observed)
        self.assertIn("not observed", _outcome_line(outcome, 8, "time_to_empty_min"))
