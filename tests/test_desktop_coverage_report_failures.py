"""Atomic report export and the desktop's late worker notifications."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QSaveFile, QThreadPool
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QFileDialog, QWidget

from aerostudio import (
    measured_battery_panel as battery_ui,
    model,
    predictions,
    reconciliation,
    reconciliation_panel as report_ui,
)
from aerostudio.prediction_panel import AttachMeasurementDialog
from aerostudio.study_panel import StudyPanel
from aerostudio.tutor_setup import TutorSetup, _Check
from tests.test_battery_transient import outage
from tests.test_prediction_panel import make_record, wait_until


class ReportFailureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def widget(self, cls, *args):
        p = cls(*args)
        self.addCleanup(p.deleteLater)
        self.addCleanup(p.close)
        if hasattr(p, "job"):
            self.addCleanup(lambda: wait_until(lambda: p.job is None))
        return p

    def test_battery_reports_cancel_atomic_writes_when_painter_or_commit_fails(self):
        p = self.widget(battery_ui.MeasuredBatteryPanel)
        path = self.folder / "existing.pdf"
        path.write_bytes(b"older report")
        with patch.object(battery_ui, "QPainter") as painter:
            painter.return_value.isActive.return_value = False
            with self.assertRaisesRegex(OSError, "Could not start PDF rendering"):
                battery_ui.write_report(path, p.result)
        self.assertEqual(path.read_bytes(), b"older report")
        with patch.object(QSaveFile, "commit", return_value=False):
            with self.assertRaises(OSError):
                battery_ui.write_report(path, p.result)
            self.assertEqual(path.read_bytes(), b"older report")
            data = self.folder / "existing.json"
            data.write_bytes(b"older data")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(data), "")):
                p._export_run()
            self.assertEqual(data.read_bytes(), b"older data")
            self.assertTrue(p.feedback.text())

    def test_tutor_stop_tolerates_pool_deleted_job(self):
        with patch.object(TutorSetup, "check"):
            p = self.widget(TutorSetup)
        job = _Check(p._serial)
        p.job = job
        with patch.object(QThreadPool, "tryTake", side_effect=RuntimeError("already deleted")):
            p.stop()
        self.assertTrue(job.cancelled.is_set())
        self.assertIsNone(p.job)

    def test_supporting_file_can_be_cleared_prior_to_attachment(self):
        record = predictions.load_record(make_record(self.folder / "record.json", samples=8))
        d = self.widget(AttachMeasurementDialog, record)
        path = self.folder / "evidence.csv"
        path.write_bytes(b"a,b\n1,2\n")
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            d.choose_file()
        self.assertTrue(d.clear_button.isEnabled())
        self.assertIn(path.name, d.file_label.text())
        d.clear_button.click()
        self.assertIsNone(d.file)
        self.assertFalse(d.clear_button.isEnabled())
        self.assertIn("No supporting file", d.file_label.text())

    def test_study_busy_guard_and_battery_warning_and_chart_overlay(self):
        # During construction a selection signal may arrive before the plot exists.
        partial = StudyPanel.__new__(StudyPanel)
        QWidget.__init__(partial)
        self.addCleanup(partial.deleteLater)
        partial.render_case()
        self.assertFalse(hasattr(partial, "plot"))
        p = self.widget(StudyPanel)
        project = outage("cspower_cs12_15", 70, 0, 300)
        backup = model.make_component("battery")
        backup.capacity_wh = 12
        project.components.append(backup)
        p.bind(project)
        p.temps.setText("0")
        p.onsets.setText("0")
        p.start()
        first = p.job
        p.start()
        self.assertIs(p.job, first)
        self.assertTrue(wait_until(lambda: p.job is None))
        self.assertTrue(p.study.cases[0].run.battery_warnings)
        self.assertIn(p.study.cases[0].run.battery_warnings[0], p.notes.text())
        sample = p.study.cases[0].run.samples[:2]
        target = self.folder / "temp.csv"
        target.write_text(
            "time_min,temp_c\n" + "\n".join(f"{row.time_min},{row.temp_c - 2}" for row in sample)
        )
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(target), "")):
            p.import_trace()
        self.assertAlmostEqual(p.match.rmse, 2)
        self.assertFalse(p.plot.grab().isNull())

    def test_reconciliation_outputs_and_incomplete_check_messages(self):
        p = self.widget(report_ui.ReconciliationPanel)
        p.remove_condition()
        p._text_changed()
        self.assertFalse(p.conditions)
        self.assertEqual(report_ui._failure("report.html", ValueError("bad report")), "bad report")
        path = make_record(self.folder / "record.json", samples=8)
        rec = predictions.load_record(path)
        predictions.append_measurement(
            path,
            expected_sha256=rec.prediction_sha256,
            outcome="peak_temp_c",
            value=31,
            unit="°C",
            method_note="Bench temperature",
        )
        self.assertEqual(p.add_records([path]), 1)
        self.assertTrue(wait_until(lambda: p.job is None))
        report = p.report
        self.assertFalse(report.pending)
        with patch.object(QImage, "save", return_value=False):
            with self.assertRaisesRegex(OSError, "could not draw the chart"):
                report_ui.chart_png(report, "peak_temp_c")
        pdf = self.folder / "earlier.pdf"
        pdf.write_bytes(b"earlier report")
        with patch.object(QSaveFile, "commit", return_value=False):
            with self.assertRaises(OSError):
                report_ui.write_pdf(pdf, report, reconciliation.report_html(report, {}))
        self.assertEqual(pdf.read_bytes(), b"earlier report")
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertFalse(p.export_html())
            self.assertFalse(p.export_pdf())
        empty = self.widget(report_ui.ReconciliationPanel)
        with patch("aerostudio.reconciliation_panel.warn") as warn:
            self.assertFalse(empty.export_pdf())
        self.assertIn("has no condition", warn.call_args.args[-1])
        by_digest = reconciliation.rerun_all(report.conditions)
        reruns = {item.id: by_digest[item.record.prediction_sha256] for item in report.conditions}
        actual = reconciliation.Check(
            report, (), ("A condition could not be repeated.",), reruns=reruns
        )
        p._checking = "saved.zip"
        p._check_done(p._serial, report_ui._Checked(report.sha256, report.versions, actual), "")
        self.assertIn("not everything could be checked", p.progress.text())
        differences = tuple(f"Difference {i}" for i in range(report_ui.LISTED_DIFFERENCES + 1))
        mixed = reconciliation.Check(
            report, differences, ("A condition could not be repeated.",), reruns=reruns
        )
        p._checking = "saved.zip"
        with patch("aerostudio.reconciliation_panel.warn") as warn:
            p._check_done(p._serial, report_ui._Checked(report.sha256, report.versions, mixed), "")
        self.assertEqual(warn.call_args.args[1], "Bundle differs")
        self.assertIn("and 1 more", warn.call_args.args[-1])
        self.assertIn("Not checked here", warn.call_args.args[-1])
