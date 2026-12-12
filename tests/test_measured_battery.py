import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio import measured_battery as lab
from aerostudio.measured_battery_panel import MeasuredBatteryPanel

CSV = "time_s,voltage_v,current_a\n0,4.1,1\n30,3.8,1\n60,3.19,1\n"
PARTIAL = "time_s,voltage_v,current_a,temperature_c\n0,4.1,1,23\n16,3.9,1,24\n41,3.6,1,25\n"


class MeasuredBatteryTests(unittest.TestCase):
    def test_reference_provenance_and_held_out_errors(self):
        traces = lab.reference_traces()
        baseline = traces["3"]
        self.assertEqual(len(baseline.samples), 725)
        self.assertAlmostEqual(baseline.cutoff_s, 7232.95)
        self.assertEqual(baseline.sha256, "026a2e18fcac2e761143caa2b0653bd90afdaab147f7f6e2e3eea89d15ffe769")
        for key, count, cutoff_error, rmse_mv, peak_mv in (
            ("5", 723, 21.51, 4.4, 29.1),
            ("945", 701, 235.99, 31.8, 206.5),
        ):
            with self.subTest(run=key):
                trace = traces[key]
                result = lab.compare(baseline, trace)
                self.assertEqual(len(trace.samples), count)
                self.assertAlmostEqual(result.cutoff_error_s, cutoff_error)
                self.assertAlmostEqual(result.rmse_v * 1000, rmse_mv, delta=0.05)
                self.assertAlmostEqual(result.max_error_v * 1000, peak_mv, delta=0.05)
                self.assertAlmostEqual(result.common_s, trace.cutoff_s)
                self.assertEqual(result.residual[-1][0], result.common_s)

    def test_csv_validation_and_interpolated_cutoff(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "trace.csv"
            path.write_text(CSV, encoding="utf-8-sig")
            trace = lab.load_csv(path)
            self.assertAlmostEqual(trace.cutoff_s, 30 + 30 * (3.8 - 3.2) / (3.8 - 3.19))
            self.assertEqual(lab.trace_curve(trace)[-1], (trace.cutoff_s, lab.CUTOFF_V))
            self.assertIsNone(trace.samples[0].temperature_c)
            for broken in (
                CSV.replace("time_s", "time_min"),
                CSV.replace("30,3.8,1", "30,NaN,1"),
                CSV.replace("30,3.8,1", "30,3.8,-1"),
                CSV.replace("30,3.8,1", "0,3.8,1"),
                CSV.replace("30,3.8,1", "30,3.8,1,22"),
                CSV + "61,3.17,1\n",
            ):
                with self.subTest(broken=broken):
                    path.write_text(broken, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        lab.load_csv(path)

    def test_error_weighting_on_irregular_samples(self):
        base = lab.Trace("Earlier", (lab.Sample(0, 4.2, 1), lab.Sample(10, 3.2, 1)), "")
        measured = lab.Trace("Held-out", (
            lab.Sample(0, 4.2, 1), lab.Sample(2, 3.96, 1), lab.Sample(5, 3.6, 1),
        ), "")
        case = lab.compare(base, measured)
        self.assertEqual(case.common_s, 5)
        self.assertAlmostEqual(case.bias_v, 0.05)
        self.assertAlmostEqual(case.rmse_v, 0.1 / 3**0.5)
        self.assertAlmostEqual(case.max_error_v, 0.1)
        self.assertIsNone(case.cutoff_error_s)
        with self.assertRaisesRegex(ValueError, "distinct"):
            lab.compare(base, base)
        with self.assertRaisesRegex(ValueError, "baseline must reach"):
            lab.compare(measured, base)


class MeasuredBatteryPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_select_import_and_export(self):
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.close)
        panel.resize(740, 670)
        panel.show()
        self.app.processEvents()
        self.assertEqual(panel.result.measured, panel.traces["945"])
        panel.runs.setCurrentIndex(1)
        self.assertEqual(panel.result.measured, panel.traces["5"])
        self.assertFalse(panel.plot.grab().isNull())
        with tempfile.TemporaryDirectory() as work:
            earlier = Path(work) / "earlier.csv"
            heldout = Path(work) / "heldout.csv"
            earlier.write_text(CSV, encoding="utf-8")
            heldout.write_text(PARTIAL, encoding="utf-8")
            with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", side_effect=[
                (str(earlier), ""), (str(heldout), ""),
            ]):
                panel._import_pair()
            self.assertEqual(panel.result.measured.name, heldout.name)
            self.assertIsNone(panel.result.measured.cutoff_s)
            self.assertIn("measured cutoff unobserved", panel.result_details.text())
            with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", side_effect=[
                (str(earlier), ""), (str(earlier), ""),
            ]):
                panel._import_pair()
            self.assertEqual(panel.result.measured.name, heldout.name)
            self.assertIn("distinct", panel.feedback.text())
            data = Path(work) / "run.json"
            report = Path(work) / "lab.pdf"
            with patch("PySide6.QtWidgets.QFileDialog.getSaveFileName", side_effect=[
                (str(data), ""), (str(report), ""),
            ]):
                panel._export_run()
                panel._export_report()
            payload = json.loads(data.read_text(encoding="utf-8"))
            self.assertEqual(len(payload["baseline"]["samples"]), 3)
            self.assertEqual(payload["measured"]["samples"][-1]["temperature_c"], 25)
            self.assertIsNone(payload["result"]["observed_cutoff_s"])
            self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", report.read_bytes())), 1)
