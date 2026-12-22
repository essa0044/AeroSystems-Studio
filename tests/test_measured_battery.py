import hashlib
import json
import os
import re
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtGui import QPainter
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from aerostudio import measured_battery as lab, measured_battery_panel, pybamm_cells
from aerostudio.measured_battery_panel import MeasuredBatteryPanel
from aerostudio.page import Prose
from tests.test_page import offered, open_rows, squeezed, themed

ROOT = Path(__file__).resolve().parents[1]
CSV = "time_s,voltage_v,current_a\n0,4.1,1\n30,3.8,1\n60,3.19,1\n"
PARTIAL = "time_s,voltage_v,current_a,temperature_c\n0,4.1,1,23\n16,3.9,1,24\n41,3.6,1,25\n"
EXAMPLES = Path(__file__).resolve().parents[1] / "examples" / "measured"
BENCH_PROVENANCE = (
    "time_s from 'Time (s)'",
    "voltage_v measured, from 'Voltage (mV)'",
    "current_a measured, from 'Current (mA)'",
    "temperature_c measured, from 'Temperature (°C)'",
)


class MeasuredBatteryTests(unittest.TestCase):
    def test_reference_provenance_and_held_out_errors(self):
        traces = lab.reference_traces()
        baseline = traces["3"]
        self.assertEqual(len(baseline.samples), 725)
        self.assertAlmostEqual(baseline.cutoff_s, 7232.95)
        self.assertEqual(
            baseline.sha256, "026a2e18fcac2e761143caa2b0653bd90afdaab147f7f6e2e3eea89d15ffe769"
        )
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

    def test_the_other_cells_of_the_set_and_the_guides_table(self):
        traces = lab.reference_traces()
        self.assertEqual(list(traces), ["3", "5", "945", "RW4-3", "RW5-3", "RW6-6"])
        guide = (ROOT / "docs" / "measured-battery-lab.md").read_text(encoding="utf-8")
        for key, count, cutoff_error, rmse_mv in (
            ("RW4-3", 714, 110.35, 20.6),
            ("RW5-3", 711, 140.86, 24.5),
            ("RW6-6", 696, 287.06, 55.7),
        ):
            with self.subTest(run=key):
                trace = traces[key]
                self.assertEqual(
                    trace.sha256, "d701ca16ab7a6132da3ee894f444f6ec130c0307822a738df7c06950a4d65cc0"
                )
                self.assertEqual(len(trace.samples), count)
                result = lab.compare(traces["3"], trace)
                self.assertAlmostEqual(result.cutoff_error_s, cutoff_error, delta=0.005)
                self.assertAlmostEqual(result.rmse_v * 1000, rmse_mv, delta=0.05)
                self.assertTrue(lab.of_another_cell(result))
                cell, step = key.split("-")
                row = (
                    f"| Cell {cell}, step {step} | 120.55 min | {trace.cutoff_s / 60:.2f} min | "
                    f"{result.cutoff_error_s:+.1f} s | {result.rmse_v * 1000:.1f} mV | {result.bias_v * 1000:+.1f} mV | "
                    f"{result.max_error_v * 1000:.1f} mV |"
                )
                self.assertTrue(row in guide, row)
        other = {"method": lab.OTHER_CELL_METHOD, "bounds": lab.OTHER_CELL_BOUNDS}
        same = {"method": lab.METHOD, "bounds": lab.BOUNDS}
        imported = replace(traces["3"], source="")
        for baseline, measured, expected in (
            (traces["3"], traces["RW6-6"], other),
            (traces["3"], traces["5"], same),
            (traces["3"], traces["945"], same),
            (traces["RW4-3"], traces["5"], other),
            (imported, replace(traces["5"], source=""), same),
            (imported, traces["RW4-3"], same),
        ):
            run = json.loads(lab.recipe(lab.compare(baseline, measured)))
            self.assertEqual(
                {key: run[key] for key in expected}, expected, (baseline.name, measured.name)
            )

    def test_instructor_values_in_the_lab_guide(self):
        # docs/measured-battery-lab.md, "Instructor values" table and the paragraph below it.
        traces = lab.reference_traces()
        for key, observed_min, mean_mv, residuals_mv in (
            ("5", 120.19, 2.0, (0, 3, 10)),  # "the repeat residual is 0, +3 and +10 mV"
            ("945", 116.62, 14.7, (6, 17, 150)),  # "The later run gives +6, +17 and +150 mV."
        ):
            with self.subTest(run=key):
                result = lab.compare(traces["3"], traces[key])
                self.assertAlmostEqual(
                    result.baseline.cutoff_s / 60, 120.55, delta=0.005
                )  # Predicted cutoff
                self.assertAlmostEqual(
                    result.measured.cutoff_s / 60, observed_min, delta=0.005
                )  # Observed cutoff
                self.assertAlmostEqual(
                    result.bias_v * 1000, mean_mv, delta=0.05
                )  # Mean residual, +2.0 / +14.7 mV
                times, residual = zip(*result.residual)
                for minute, expected_mv in zip(
                    (60, 100, 115), residuals_mv
                ):  # "At 60, 100 and 115 minutes"
                    self.assertAlmostEqual(
                        np.interp(minute * 60, times, residual) * 1000, expected_mv, delta=0.5
                    )

    def test_csv_validation_and_interpolated_cutoff(self):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "trace.csv"
            path.write_text(CSV, encoding="utf-8-sig")
            trace = lab.load_csv(path)
            self.assertAlmostEqual(trace.cutoff_s, 30 + 30 * (3.8 - 3.2) / (3.8 - 3.19))
            self.assertEqual(lab.trace_curve(trace)[-1], (trace.cutoff_s, lab.CUTOFF_V))
            self.assertIsNone(trace.samples[0].temperature_c)
            for broken in (
                CSV.replace("time_s", "time"),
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
        measured = lab.Trace(
            "Held-out",
            (
                lab.Sample(0, 4.2, 1),
                lab.Sample(2, 3.96, 1),
                lab.Sample(5, 3.6, 1),
            ),
            "",
        )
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

    def test_reopen_bundled_run_recomputes_cached_results(self):
        traces = lab.reference_traces()
        original = lab.compare(traces["3"], traces["945"])
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "run.json"
            payload = json.loads(lab.recipe(original))
            payload["result"]["rmse_v"] = 100
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(lab.load_run(path), original)

            payload["measured"]["samples"][1]["voltage_v"] += 0.001
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "NASA attribution"):
                lab.load_run(path)

            other = lab.compare(traces["3"], traces["RW5-3"])
            path.write_text(lab.recipe(other), encoding="utf-8")
            self.assertEqual(lab.load_run(path), other)
            # The baseline is RW3's first discharge, whichever run was measured.
            path.write_text(
                lab.recipe(lab.compare(traces["RW4-3"], traces["RW5-3"])), encoding="utf-8"
            )
            with self.assertRaisesRegex(ValueError, "NASA attribution"):
                lab.load_run(path)

    def test_nasa_export_credits_the_dataset_and_earlier_exports_still_open(self):
        traces = lab.reference_traces()
        original = lab.compare(traces["3"], traces["5"])
        payload = json.loads(lab.recipe(original))
        # The credit is copied from docs/third-party-notices.md (without its Markdown emphasis).
        credit = (
            "NASA Ames Research Center's Randomized Battery Usage Data Set, Part 2, "
            "by Brian Bole, Chetan S. Kulkarni and Matthew Daigle"
        )
        notices = (
            (ROOT / "docs" / "third-party-notices.md").read_text(encoding="utf-8").replace("*", "")
        )
        self.assertIn(credit, notices)
        self.assertEqual(
            payload["data_source"],
            {"credit": credit, "url": lab.SOURCE, "terms": "See docs/third-party-notices.md"},
        )
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "run.json"
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(lab.load_run(path), original)
            # An export written before the credit was added has no data_source field.
            del payload["data_source"]
            path.write_text(json.dumps(payload), encoding="utf-8")
            self.assertEqual(lab.load_run(path), original)

    def test_reopen_rejects_bad_versions_conditions_and_sample_values(self):
        traces = lab.reference_traces()
        encoded = lab.recipe(lab.compare(traces["3"], traces["5"]))
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / "run.json"
            for key, value, message in (
                ("lab_version", True, "unsupported"),
                ("cutoff_v", 2.8, "conditions differ"),
                ("nominal_current_a", True, "conditions differ"),
            ):
                with self.subTest(field=key):
                    payload = json.loads(encoded)
                    payload[key] = value
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        lab.load_run(path)
            for value, message in (
                (True, "numeric samples"),
                (float("nan"), "non-finite"),
                (20, "0.95"),
            ):
                with self.subTest(current=value):
                    payload = json.loads(encoded)
                    payload["measured"]["samples"][1]["current_a"] = value
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        lab.load_run(path)

    def test_a_trace_name_may_hold_a_non_breaking_space_as_a_project_name_may(self):
        """Trace names use the project file's name check, model.check_name(), and keep their 255-character limit."""
        with tempfile.TemporaryDirectory() as work:
            baseline, recording = Path(work) / "baseline.csv", Path(work) / "bench\u00a0run.csv"
            baseline.write_text(CSV.replace("60,3.19", "70,3.19"), encoding="utf-8")
            recording.write_text(CSV, encoding="utf-8")
            original = lab.compare(lab.load_csv(baseline), lab.load_csv(recording))
            path = Path(work) / "run.json"
            path.write_text(lab.recipe(original), encoding="utf-8")
            self.assertEqual(lab.load_run(path), original)
            for name, message in (
                ("x" * 256, "Measurement trace name must contain 1–255 characters."),
                ("bench\u0007run.csv", "Measurement trace name contains a control character."),
            ):
                with self.subTest(name=name[-8:]):
                    payload = json.loads(lab.recipe(original))
                    payload["measured"]["name"] = name
                    path.write_text(json.dumps(payload), encoding="utf-8")
                    with self.assertRaises(ValueError) as caught:
                        lab.load_run(path)
                    self.assertEqual(str(caught.exception), message)


class CsvFormatTests(unittest.TestCase):
    """Recordings import as Excel saves them on English, German and French Windows (review finding SC-16)."""

    def load(self, data, name="trace.csv"):
        with tempfile.TemporaryDirectory() as work:
            path = Path(work) / name
            path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
            return lab.load_csv(path)

    def rejection(self, data):
        with self.assertRaises(ValueError) as caught:
            self.load(data)
        return str(caught.exception)

    def test_excel_and_locale_formats_import(self):
        # (time_s, voltage_v, current_a, temperature_c): seconds, volts, amperes and °C
        three = (lab.Sample(0, 4.105, 1.002), lab.Sample(30, 3.8, 1), lab.Sample(60, 3.19, 0.999))
        cases = {
            "comma-separated UTF-8": (
                "time_s,voltage_v,current_a\n0,4.105,1.002\n30,3.8,1\n60,3.19,0.999\n",
                three,
            ),
            "Excel Unicode Text with decimal commas": (
                "time_s\tvoltage_v\tcurrent_a\r\n0\t4,105\t1,002\r\n30\t3,8\t1\r\n60\t3,19\t0,999\r\n".encode(
                    "utf-16"
                ),
                three,
            ),
            "German CSV UTF-8 with semicolons and decimal commas": (
                "﻿time_s;voltage_v;current_a\r\n0;4,105;1,002\r\n30;3,8;1\r\n60;3,19;0,999\r\n",
                three,
            ),
            "semicolons and decimal points": (
                "time_s;voltage_v;current_a\n0;4.105;1.002\n30;3.8;1\n60;3.19;0.999\n",
                three,
            ),
            "tabs and a byte-order mark": (
                "﻿time_s\tvoltage_v\tcurrent_a\n0\t4.105\t1.002\n30\t3.8\t1\n60\t3.19\t0.999\n",
                three,
            ),
            "semicolons with the cell temperature": (
                "time_s;voltage_v;current_a;temperature_c\n0;4,1;1;23,5\n16;3,9;1;24\n41;3,6;1;25,25\n",
                (
                    lab.Sample(0, 4.1, 1, 23.5),
                    lab.Sample(16, 3.9, 1, 24),
                    lab.Sample(41, 3.6, 1, 25.25),
                ),
            ),
        }
        for name, (data, samples) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.load(data).samples, samples)

    def test_a_semicolon_file_with_the_right_header_is_checked_like_any_other(self):
        # It used to be told "CSV header must be time_s,voltage_v,current_a with optional ,temperature_c."
        cases = {
            "a voltage out of range": (
                "time_s;voltage_v;current_a\n0;4,1;1\n30;4,5;1\n60;3,19;1\n",
                "trace.csv, row 3 must have 3.00–4.25 V terminal voltage.",
            ),
            "a missing value": (
                "time_s;voltage_v;current_a\n0;4,1;1\n30;3,8\n60;3,19;1\n",
                "CSV row 3 must have 3 fields.",
            ),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.rejection(data), message)

    def test_wrong_column_names_are_named(self):
        needs = (
            "trace.csv needs the columns time_s, voltage_v and current_a in that order, optionally followed "
            "by temperature_c, or columns named with their units, such as Time (s), Voltage (mV) and Current "
            "(mA); its header row has "
        )
        cases = {
            "no units in the names": ("time,voltage,current\n0,4.1,1\n", "time, voltage, current."),
            "no current in a semicolon file": (
                "time_s;voltage_v\n0;4,1\n30;3,8\n",
                "time_s, voltage_v.",
            ),
            "another language in a tab file": (
                "Zeit (s)\tSpannung (V)\tStrom (A)\n0\t4.1\t1\n",
                "Zeit (s), Spannung (V), Strom (A).",
            ),
            "an empty file": ("", "no column names."),
        }
        for name, (data, found) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.rejection(data), needs + found)

    def test_a_recording_with_units_in_its_headers_gives_the_native_trace(self):  # roadmap 3.2
        sample = EXAMPLES / "bench-discharge.csv"
        annotated = lab.load_csv(sample)
        rows = [line.split(",") for line in sample.read_text(encoding="utf-8").splitlines()[1:]]
        native = "time_s,voltage_v,current_a,temperature_c\n" + "".join(
            f"{t},{int(mv) / 1000},{int(ma) / 1000},{c}\n" for t, mv, ma, c in rows
        )
        self.assertEqual(annotated.samples, self.load(native).samples)
        self.assertEqual(annotated.sha256, hashlib.sha256(sample.read_bytes()).hexdigest())
        self.assertEqual(annotated.provenance, BENCH_PROVENANCE)
        self.assertEqual(self.load(native).provenance, ())
        three = (lab.Sample(0, 4.1, 1), lab.Sample(30, 3.8, 1), lab.Sample(60, 3.19, 1))
        for name, data in {
            "minutes, another order, semicolons and decimal commas": "Voltage (V);current_a;time_min\n4,1;1;0\n3,8;1;0,5\n3,19;1;1\n",
            "the lab's names with Excel's empty columns": "time_s,voltage_v,current_a,,\n0,4.1,1,,\n30,3.8,1,,\n60,3.19,1,,\n",
            "units in brackets and milliseconds": "Time [ms],Voltage [V],Current [mA]\n0,4.1,1000\n30000,3.8,1000\n60000,3.19,1000\n",
        }.items():
            with self.subTest(name):
                self.assertEqual(self.load(data).samples, three)

    def test_recordings_with_units_are_checked_like_any_other(self):
        cases = {
            "a voltage out of range in mV": (
                "Time (s),Voltage (mV),Current (mA)\n0,4100,1000\n30,4500,1000\n60,3190,1000\n",
                "trace.csv, row 3 must have 3.00–4.25 V terminal voltage.",
            ),
            "a commanded voltage": (
                "Time (s),Voltage setpoint (V),Current (A)\n0,4.1,1\n30,3.8,1\n60,3.19,1\n",
                "trace.csv: the lab compares measured voltage, and 'Voltage setpoint (V)' is commanded.",
            ),
            "two voltages": (
                "Time (s),Cell (V),Pack (V),Current (A)\n0,4.1,4.1,1\n30,3.8,3.8,1\n",
                "trace.csv has 2 columns in V: 'Cell (V)', 'Pack (V)'. Keep one.",
            ),
            "a gap": (
                "Time (s),Voltage (V),Current (A)\n0,4.1,1\n30,,1\n60,3.19,1\n",
                "trace.csv needs a reading on every row in 'Voltage (V)', 'Current (A)'.",
            ),
            "a cell that is not a number": (
                "Time (s),Voltage (V),Current (A)\n0,4.1,1\n30,x,1\n",
                "trace.csv, CSV line 3: 'Voltage (V)' is 'x', which is not a finite number.",
            ),
            "a single row": (
                "time_s,voltage_v,current_a,,\n0,4.1,1,,\n",
                "trace.csv needs at least two rows of readings below its header; it has 1.",
            ),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name):
                self.assertEqual(self.rejection(data), message)

    def test_bundled_nasa_runs_load_unchanged_from_each_format(self):
        """Each bundled run, saved on its own as a student would save it, gives the bundled samples."""
        raw = lab.DATA.read_bytes()
        # The checksum and sample counts quoted in docs/measured-battery-lab.md
        self.assertEqual(
            hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
            "026a2e18fcac2e761143caa2b0653bd90afdaab147f7f6e2e3eea89d15ffe769",
        )
        header, *lines = raw.decode("ascii").splitlines()
        self.assertEqual(header, "run,time_s,voltage_v,current_a,temperature_c")
        traces = lab.reference_traces()
        formats = {
            "comma-separated UTF-8": (",", ".", "utf-8"),
            "German CSV UTF-8": (";", ",", "utf-8-sig"),
            "Excel Unicode Text with decimal commas": ("\t", ",", "utf-16"),
            "tabs and a byte-order mark": ("\t", ".", "utf-8-sig"),
        }
        for run, count in (("3", 725), ("5", 723), ("945", 701)):
            rows = [line.split(",")[1:] for line in lines if line.split(",")[0] == run]
            self.assertEqual((len(rows), len(traces[run].samples)), (count, count))
            for name, (separator, mark, encoding) in formats.items():
                with self.subTest(run=run, format=name):
                    table = [
                        header.split(",")[1:],
                        *([cell.replace(".", mark) for cell in row] for row in rows),
                    ]
                    text = "".join(separator.join(row) + "\r\n" for row in table)
                    self.assertEqual(self.load(text.encode(encoding)).samples, traces[run].samples)

    def test_a_semicolon_file_uses_one_decimal_mark(self):
        """With decimal commas, 3.800 may mean 3800, so a file that mixes marks is rejected (review finding SC-17)."""
        self.assertEqual(
            self.rejection("time_s;voltage_v;current_a\n0;4,1;1\n30;3.8;1\n60;3,19;1\n"),
            "trace.csv mixes '.' and ',' in its numbers: '4,1' on CSV line 2 and '3.8' on CSV line 3. "
            "Use one decimal mark throughout, without thousands separators.",
        )


class MeasuredBatteryPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_imported_signals_show_their_provenance(self):  # roadmap 3.2
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.close)
        before = panel.run_details.text()
        self.assertNotIn("from '", before)  # the bundled runs keep their details unchanged
        with tempfile.TemporaryDirectory() as work:
            heldout = Path(work) / "heldout.csv"
            heldout.write_text(PARTIAL, encoding="utf-8")
            with patch(
                "PySide6.QtWidgets.QFileDialog.getOpenFileName",
                side_effect=[
                    (str(EXAMPLES / "bench-discharge.csv"), ""),
                    (str(heldout), ""),
                ],
            ):
                panel._import_pair()
        self.assertEqual(
            panel.run_details.text().splitlines(),
            [
                "User-supplied runs",
                "Baseline  bench-discharge.csv · cell sensor 24.00 to 28.50 °C",
                "    " + "; ".join(BENCH_PROVENANCE),
                "Measured  heldout.csv · cell sensor 23.00 to 25.00 °C",
            ],
        )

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
        self.assertTrue(panel.bounds.text().startswith("One cell, "))
        for index, key in enumerate(("RW4-3", "RW5-3", "RW6-6"), start=2):
            panel.runs.setCurrentIndex(index)
            self.assertIs(panel.result.measured, panel.traces[key])
            self.assertIn(key.split("-")[0], panel.runs.currentText())
            self.assertTrue(panel.bounds.text().startswith("Two cells of one set, "))
            self.assertIn("another cell of the same set", panel.exercise.text())
        with tempfile.TemporaryDirectory() as work:
            earlier = Path(work) / "earlier.csv"
            heldout = Path(work) / "heldout.csv"
            earlier.write_text(CSV, encoding="utf-8")
            heldout.write_text(PARTIAL, encoding="utf-8")
            with patch(
                "PySide6.QtWidgets.QFileDialog.getOpenFileName",
                side_effect=[
                    (str(earlier), ""),
                    (str(heldout), ""),
                ],
            ):
                panel._import_pair()
            self.assertEqual(panel.result.measured.name, heldout.name)
            self.assertIsNone(panel.result.measured.cutoff_s)
            self.assertEqual(
                [reading.text() for reading in panel.readings[1:3]], ["Not recorded", "—"]
            )
            self.assertIn("so its cutoff is unknown", panel.open_end.text())
            self.assertEqual(panel.recordings_row.hint.text(), "earlier.csv predicts heldout.csv")
            with patch(
                "PySide6.QtWidgets.QFileDialog.getOpenFileName",
                side_effect=[
                    (str(earlier), ""),
                    (str(earlier), ""),
                ],
            ):
                panel._import_pair()
            self.assertEqual(panel.result.measured.name, heldout.name)
            self.assertIn("distinct", panel.feedback.text())
            self.assertTrue(panel.bounds.text().startswith("One cell, "))
            data = Path(work) / "run.json"
            report = Path(work) / "lab.pdf"
            with patch(
                "PySide6.QtWidgets.QFileDialog.getSaveFileName",
                side_effect=[
                    (str(data), ""),
                    (str(report), ""),
                ],
            ):
                panel._export_run()
                panel._export_report()
            payload = json.loads(data.read_text(encoding="utf-8"))
            self.assertNotIn("data_source", payload)  # the NASA credit is only for the NASA traces
            self.assertEqual(len(payload["baseline"]["samples"]), 3)
            self.assertEqual(payload["measured"]["samples"][-1]["temperature_c"], 25)
            self.assertIsNone(payload["result"]["observed_cutoff_s"])
            self.assertEqual(len(re.findall(rb"/Type\s*/Page\b", report.read_bytes())), 1)

            imported = panel.result
            panel.runs.setCurrentIndex(0)
            with patch(
                "PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=(str(data), "")
            ):
                panel._open_run()
                self.assertEqual(panel.result, imported)
                self.assertEqual(panel.runs.currentIndex(), -1)
                self.assertIn("Opened run.json", panel.feedback.text())
                data.write_text("invalid", encoding="utf-8")
                prior = panel.result
                panel._open_run()
                self.assertIs(panel.result, prior)
                self.assertIs(panel.plot.result, prior)
                self.assertEqual(panel.runs.currentIndex(), -1)
                self.assertIn("valid UTF-8", panel.feedback.text())

    def test_the_answer_comes_first_and_its_evidence_is_in_closed_rows(self):
        self.enterContext(themed(self.app))
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.close)
        for size in ((1100, 730), (689, 468)):  # beside each other, and in the narrowest window
            panel.resize(*size)
            panel.show()
            self.app.processEvents()
            self.assertEqual(squeezed(panel), [], size)
        self.assertEqual(
            [reading.text() for reading in panel.readings],
            ["120.55 min", "116.62 min", "+236.0 s", "31.8 mV"],
        )
        self.assertEqual(
            panel.result_details.text(),
            "Over the 116.62 min that both recordings cover: mean residual +14.7 mV, peak absolute error "
            "206.5 mV. Each error is prediction minus measurement.",
        )
        self.assertEqual(panel.recordings_row.hint.text(), "RW3 step 3 predicts RW3 step 945")
        details = (panel.result_details, panel.run_details, panel.exercise, panel.bounds)
        for text in details:
            self.assertFalse(text.isVisible())
            self.assertTrue(offered(text))
        self.assertFalse(offered(panel.open_end))
        open_rows(panel)
        self.app.processEvents()
        self.assertEqual(squeezed(panel), [])
        for text in details:
            self.assertTrue(text.isVisible())

    def test_the_report_names_the_cell_compared(self):
        drawn = []

        class Spy(QPainter):
            def drawText(self, *arguments):
                drawn.append(arguments[-1])
                return super().drawText(*arguments)

        traces = lab.reference_traces()
        for key, texts in (
            (
                "RW4-3",
                (
                    f"{lab.OTHER_CELL_METHOD} {lab.OTHER_CELL_BOUNDS}",
                    measured_battery_panel.OTHER_CELL_PROMPT,
                ),
            ),
            ("945", (f"{lab.METHOD} {lab.BOUNDS}", measured_battery_panel.NASA_PROMPT)),
        ):
            drawn.clear()
            with (
                tempfile.TemporaryDirectory() as work,
                patch.object(measured_battery_panel, "QPainter", Spy),
            ):
                measured_battery_panel.write_report(
                    str(Path(work) / "lab.pdf"), lab.compare(traces["3"], traces[key])
                )
            for text in texts:
                self.assertIn(text, drawn, key)

    def test_import_offers_text_files_such_as_excel_unicode_text(self):
        # Excel saves Unicode Text as .txt (review finding SC-16).
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.close)
        with tempfile.TemporaryDirectory() as work:
            earlier, heldout = Path(work) / "earlier.txt", Path(work) / "heldout.txt"
            earlier.write_bytes(CSV.replace(",", "\t").encode("utf-16"))
            heldout.write_bytes(PARTIAL.replace(",", "\t").encode("utf-16"))
            with patch(
                "PySide6.QtWidgets.QFileDialog.getOpenFileName",
                side_effect=[
                    (str(earlier), ""),
                    (str(heldout), ""),
                ],
            ) as choose:
                panel._import_pair()
        self.assertEqual(choose.call_count, 2)
        for call in choose.call_args_list:
            self.assertIn("*.txt", call.args[3])
        self.assertEqual(
            (panel.result.baseline.name, panel.result.measured.name), ("earlier.txt", "heldout.txt")
        )

    # Compare with PyBaMM… (roadmap 2.2). A fake discharge stands in for PyBaMM, which tests/test_pybamm_cells.py runs.
    def _pybamm_panel(self, available=True):
        with patch.object(pybamm_cells, "available", return_value=available):
            panel = MeasuredBatteryPanel()
        self.addCleanup(panel.close)
        return panel

    def _run_pybamm(self, panel, **fake):
        with patch.object(pybamm_cells, "discharge", **fake) as discharge:
            panel.pybamm_button.menu().actions()[0].trigger()
            QThreadPool.globalInstance().waitForDone()
            self.app.processEvents()
        return discharge

    def test_compare_with_pybamm_needs_the_extra(self):
        panel = self._pybamm_panel(available=False)
        self.assertEqual(panel.pybamm_button.text(), "Compare with PyBaMM…")
        self.assertFalse(panel.pybamm_button.isEnabled())
        self.assertEqual(panel.model_row.hint.text(), "not installed")
        text = panel.model_row.body.findChild(Prose).text()
        self.assertIn(f"optional {pybamm_cells.EXTRA} extra", text)
        self.assertIn(pybamm_cells.INSTALL, text)
        self.assertTrue(offered(panel.pybamm_button))
        self.assertEqual(self._pybamm_panel().model_row.hint.text(), "")

    def test_the_windows_build_leaves_out_the_row_that_it_cannot_use(self):
        with patch("aerostudio.resources.bundle", return_value=Path("build")):
            panel = self._pybamm_panel(available=False)
        self.assertFalse(offered(panel.pybamm_button))

    def test_a_pybamm_discharge_adds_a_labelled_trace_its_results_and_citations(self):
        panel = self._pybamm_panel()
        self.assertTrue(panel.pybamm_button.isEnabled())
        menu = [action.text() for action in panel.pybamm_button.menu().actions()]
        for cell, text in zip(pybamm_cells.PARAMETER_SETS, menu, strict=True):
            self.assertIn(cell.label, text)
        cell = pybamm_cells.PARAMETER_SETS[0]
        times = np.arange(0, 9_001, 60.0)
        citation = "[1] A. Author. A cited paper. Journal, 2020."
        fake = pybamm_cells.Discharge(
            cell, tuple(times), tuple(4.15 - 0.95 * times / 9_000), (citation,), 1.0, 24.0, "0.0"
        )
        discharge = self._run_pybamm(panel, return_value=fake)
        current, temperature, _ = pybamm_cells.conditions(panel.result.measured)
        discharge.assert_called_once_with(cell, current, temperature)
        self.assertIs(panel.plot.model, fake)
        self.assertTrue(offered(panel.model_details))
        text = panel.model_details.text()
        self.assertTrue(text.startswith(cell.label + ". PyBaMM cutoff 150.00 min"))
        self.assertIn("PyBaMM − measured +33.38 min", text)
        self.assertIn("A different cell from the measured one", text)
        self.assertTrue(text.endswith(citation))
        self.assertTrue(panel.model_status.isHidden())
        self.assertTrue(panel.pybamm_button.isEnabled())
        panel.resize(900, 1000)
        self.assertFalse(panel.plot.grab().isNull())  # paints the third trace and its legend
        panel.runs.setCurrentIndex(1)  # the curve was for the other run's current and temperature
        self.assertIsNone(panel.plot.model)
        self.assertFalse(offered(panel.model_details))
        panel._pybamm_done(
            panel.pybamm_serial - 1, (fake, None), ""
        )  # a run for an earlier selection
        self.assertIsNone(panel.plot.model)

    def test_a_failed_pybamm_run_says_why_and_frees_the_control(self):
        panel = self._pybamm_panel()
        with self.assertLogs(measured_battery_panel.__name__, "ERROR"):
            self._run_pybamm(panel, side_effect=ValueError("no convergence"))
        self.assertIn("no convergence", panel.model_status.text())
        self.assertTrue(offered(panel.model_status))
        self.assertIsNone(panel.plot.model)
        self.assertTrue(panel.pybamm_button.isEnabled())
