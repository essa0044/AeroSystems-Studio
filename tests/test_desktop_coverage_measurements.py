"""Exercise measurement and flight export controls on cancellation and I/O failure."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog, QPlainTextEdit, QPushButton

from aerostudio import measured_battery_panel as battery_ui
from aerostudio.flight_panel import FlightPanel
from tests.test_measured_battery import CSV
from tests.test_prediction_panel import wait_until


class MeasurementControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def widget(self, cls):
        p = cls()
        self.addCleanup(p.deleteLater)
        self.addCleanup(p.close)
        return p

    def test_battery_schema_source_and_cancelled_import_preserve_measurement(self):
        p = self.widget(battery_ui.MeasuredBatteryPanel)
        original = p.result
        shown = []

        def look(dialog):
            info = dialog.findChild(QPlainTextEdit)
            shown.append((info.isReadOnly(), info.toPlainText()))
            return QDialog.Rejected

        schema = next(
            button for button in p.findChildren(QPushButton) if button.text() == "CSV format"
        )
        with patch.object(QDialog, "exec", new=look):
            schema.click()
        self.assertTrue(shown[0][0])
        self.assertIn("time_s,voltage_v,current_a", shown[0][1])
        self.assertIn("3.20 V cutoff", shown[0][1])
        source = next(
            button for button in p.findChildren(QPushButton) if button.text() == "NASA source"
        )
        with patch.object(battery_ui.QDesktopServices, "openUrl") as opened:
            source.click()
        self.assertEqual(opened.call_args.args[0].toString(), battery_ui.lab.SOURCE)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            p._import_pair()
            p._open_run()
        self.assertIs(p.result, original)
        with TemporaryDirectory() as folder:
            baseline = Path(folder) / "baseline.csv"
            baseline.write_text(CSV, encoding="utf-8")
            with patch.object(
                QFileDialog, "getOpenFileName", side_effect=[(str(baseline), ""), ("", "")]
            ):
                p._import_pair()
            self.assertIs(p.result, original)
            bad = Path(folder) / "missing"
            for method, extension in [(p._export_report, ".pdf"), (p._export_run, ".json")]:
                dest = bad / ("run" + extension)
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(dest), "")):
                    method()
                self.assertFalse(dest.exists())
                self.assertTrue(p.feedback.text())
                self.assertIs(p.result, original)
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                p._export_report()
                p._export_run()
            with patch.object(
                QFileDialog,
                "getSaveFileName",
                return_value=(str(Path(folder) / "bundled.json"), ""),
            ):
                p._export_run()
            p.runs.setCurrentIndex(1)
            self.assertIsNot(p.result, original)
            with patch.object(
                QFileDialog,
                "getOpenFileName",
                return_value=(str(Path(folder) / "bundled.json"), ""),
            ):
                p._open_run()
            self.assertEqual(p.result, original)
            self.assertEqual(p.runs.currentIndex(), 0)

    def test_flight_disabled_run_and_replay_selection_and_export_error(self):
        p = self.widget(FlightPanel)
        self.addCleanup(lambda: wait_until(lambda: p.job is None))
        p.first_visit = False
        p.set_payload(60, 2.4)
        p.start_experiment()
        self.assertFalse(p.run_button.isEnabled())
        self.assertIsNone(p.job)
        p._export()
        p._display_sample(0)
        p._plot()
        p.set_payload(0, 2.4)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            p._export_aircraft()
        with TemporaryDirectory() as folder:
            path = Path(folder) / "missing" / "airframe.zip"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                p._export_aircraft()
            self.assertIn("Could not export the JSBSim aircraft", p.status.text())
            self.assertFalse(path.exists())
            p.start_experiment()
            active = p.job
            p._launch(p._case())
            self.assertIs(p.job, active)
            self.assertTrue(wait_until(lambda: p.job is None))
            before = p.result
            p.aircraft.setCurrentIndex(1)
            p.aircraft.setCurrentIndex(0)
            self.assertIs(p.replay.view.result, before)
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                p._export()
            path = Path(folder) / "missing" / "flight.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                p._export()
            self.assertIn("Could not export the flight", p.status.text())
            self.assertFalse(path.exists())
            p.start_comparison()
            self.assertTrue(wait_until(lambda: p.job is None))
            p.aircraft.setCurrentIndex(1)
            self.assertTrue(p.is_comparison)
            self.assertEqual(p.replay.view.result.case.aircraft, "J3Cub")
