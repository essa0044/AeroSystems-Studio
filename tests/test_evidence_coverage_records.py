"""Validate the edges of stored and imported measurement records."""

import contextlib
import io
import json
import runpy
import tempfile
import unittest
import warnings
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import (
    cell_profile,
    controlled_bench,
    measured_data,
    measured_import,
    stability_import,
)
from aerostudio import measured_battery as lab
from tests.test_cell_profile import samples
from tests.test_measured_battery import CSV
from tests.test_stability_import import VSP, VSP_TEXT, AVL, read


class ControlledBenchEvidenceTests(unittest.TestCase):
    def test_bad_trace_cases(self):
        header = ",".join(controlled_bench.HEADER) + "\n"
        cases = (
            ("time,volts,amps,temp\n", "expected"),
            (header + "0,wrong,1,25\n", "invalid trace CSV"),
            (header + "0,3,nan,25\n", "four finite quantities"),
            (header + "1,3,1,25\n", "reader bounds"),
            (header + "0,3,0,25\n0,3,1.5,25\n", "strictly increasing"),
            (header + "0,3,0,25\n1,3,1.5,25\n", "at least two loaded rows"),
            (header + "0,3,0.2,25\n1,3,1.5,25\n2,3,1.5,25\n3,3,0,25\n", "rests must be"),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sample.csv"
            for body, message in cases:
                with self.subTest(message=message):
                    path.write_text(body, encoding="utf-8")
                    with self.assertRaisesRegex(ValueError, message):
                        controlled_bench.read_run(path)
            with patch.object(controlled_bench, "MAX_BYTES", 5):
                with self.assertRaisesRegex(ValueError, "file exceeds"):
                    controlled_bench.read_run(path)
            with contextlib.redirect_stderr(io.StringIO()) as output:
                self.assertEqual(controlled_bench.main([folder]), 2)
            self.assertIn("discharge-1.csv", output.getvalue())

    def test_command_line_reports_holdout(self):
        with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()) as output:
            warnings.filterwarnings(
                "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
            )
            with patch("sys.argv", ["controlled_bench"]), self.assertRaises(SystemExit) as exc:
                runpy.run_module("aerostudio.controlled_bench", run_name="__main__")
            self.assertEqual(exc.exception.code, 0)
        self.assertAlmostEqual(
            json.loads(output.getvalue())["holdout"]["time_weighted_voltage_rmse_mv"],
            2.10668,
            places=5,
        )


class StoredMeasurementEvidenceTests(unittest.TestCase):
    def test_signal_and_dataset_invalid_shapes(self):
        signal = measured_data.Signal("Voltage", "V", "measured", [0, 1], [3, 4], "voltage")
        for changes, message in (
            ({"times_s": 0}, "times must be a list"),
            ({"note": 3}, "note must be text"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                replace(signal, **changes)
        ds = measured_data.Dataset("trace.csv", "a" * 64, "test", 1, (signal,))
        for changes, message in (
            ({"metadata": ["bad"]}, "key and a value"),
            ({"metadata": [("temperature", 3)]}, "must be text"),
            ({"importer_version": True}, "whole number"),
            ({"metadata": {}}, "metadata must be a list"),
        ):
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, message):
                replace(ds, **changes)
        with self.assertRaises(KeyError):
            ds.signal("Current")

    def test_stability_record_and_csv_validation(self):
        for old, new, message in (
            ("Coef          Total", "Coef          Other", "no 'Total' or 'Alpha'"),
            ("CL        0.2725000", "CL", "row has fewer values"),
        ):
            body = VSP_TEXT.replace(old, new)
            if message == "row has fewer values":
                body = "\n".join(
                    "CL" if line.startswith("CL  ") else line for line in VSP_TEXT.splitlines()
                )
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                stability_import.read_stability(body.encode(), VSP.name)
        data = stability_import.record(read(AVL), "m", 0.0)
        for change, message in (
            (None, "must be an object"),
            ({**data, "source_name": 1}, "must be text"),
            ({**data, "neutral_point_method": "invented"}, "must be 'reported' or 'derived'"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                stability_import.from_record(change)
        latin1 = AVL.read_bytes().replace(b"Synthetic airframe", b"Mod\xe8le airframe")
        self.assertIn("Modèle", stability_import.read_stability(latin1, AVL.name).title)

    def test_cell_profile_invalid_samples_are_refused(self):
        source = samples()[0]
        v, a = source.signals[:2]
        ds = replace(source, signals=(replace(v, values=(7.0,) + v.values[1:]), a))
        for changed, message in (
            (ds, "single cell's voltage"),
            (
                replace(source, signals=(v, replace(a, values=(0.0,) * len(a.values)))),
                "one contiguous positive discharge",
            ),
            (
                replace(source, signals=(v, replace(a, times_s=tuple(t + 1 for t in a.times_s)))),
                "same timestamps",
            ),
            (
                replace(
                    source,
                    signals=(
                        replace(v, times_s=(0.0,) * len(v.times_s)),
                        replace(a, times_s=(0.0,) * len(a.times_s)),
                    ),
                ),
                "increasing time",
            ),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                cell_profile.fit_datasets([changed, *samples()[1:]], 3.0)

    def test_cell_profile_command_line_displays_each_cell(self):
        with warnings.catch_warnings(), contextlib.redirect_stdout(io.StringIO()) as output:
            warnings.filterwarnings(
                "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
            )
            runpy.run_module("aerostudio.cell_profile", run_name="__main__")
        for cell in ("R1", "R2", "R3", "R4"):
            self.assertIn(cell, output.getvalue())

    def test_import_metadata_and_projection_guard(self):
        with self.assertRaisesRegex(ValueError, "at or past a pole"):
            measured_import.lat_lon(90, 0, 1, 0)
        with self.assertRaisesRegex(ValueError, "encoding Studio does not read"):
            measured_import.read_gpx(
                b'<?xml version="1.0" encoding="unknown-test-encoding"?><gpx/>', "trace.gpx"
            )
        with self.assertRaisesRegex(ValueError, "not a GPX 1.0 or 1.1"):
            measured_import.read_gpx(
                b'<root xmlns="http://www.topografix.com/GPX/1/1"/>', "trace.gpx"
            )
        with self.assertRaisesRegex(ValueError, "no column with"):
            measured_import.read_csv(b"Time (s),Voltage (V)\n0,1\n1,\n", "trace.csv")
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            with self.assertRaisesRegex(ValueError, "requires a .mat file"):
                measured_import.import_file(path, quarc_channels=[])
            with self.assertRaisesRegex(ValueError, "requires a .xlsx file"):
                measured_import.import_file(path, vdas_series=1)
            with self.assertRaisesRegex(ValueError, "explicit channel map"):
                measured_import.import_file(path.with_suffix(".mat"))


class BatteryEvidenceTests(unittest.TestCase):
    def test_csv_limits_and_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            for changed, message in (
                (CSV.replace("3.8", "2.5"), "3.00–4.25 V"),
                (CSV.replace("30,3.8,1", "30,3.8,2"), "0.95–1.05 A"),
                (CSV.replace("3.8", "x"), "numeric time"),
                (
                    CSV.replace(
                        "time_s,voltage_v,current_a", "time_s,voltage_v,current_a,temperature_c"
                    ).replace("1\n", "1,99\n"),
                    "outside 15–40",
                ),
            ):
                path.write_text(changed, encoding="utf-8")
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    lab.load_csv(path)
            path.write_text(CSV, encoding="utf-8")
            with patch.object(lab, "MAX_CSV_BYTES", 1), self.assertRaisesRegex(ValueError, "2 MB"):
                lab.load_csv(path)
            with patch.object(lab, "MAX_ROWS", 2), self.assertRaisesRegex(ValueError, "2 samples"):
                lab.load_csv(path)

    def test_saved_battery_run_refuses_malformed_input(self):
        traces = lab.reference_traces()
        original = lab.recipe(lab.compare(traces["3"], traces["5"]))
        changes = (
            (lambda p: p.update(measured=[]), "trace name"),
            (lambda p: p["measured"].update(sha256="fake"), "invalid SHA-256"),
            (lambda p: p["measured"].update(samples=[]), "requires 3 to"),
            (lambda p: p["measured"]["samples"][0].clear(), "sample must contain"),
            (
                lambda p: p["measured"]["samples"][0].update(voltage_v=10**400),
                "out-of-range number",
            ),
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run.json"
            for change, message in changes:
                payload = json.loads(original)
                change(payload)
                path.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    lab.load_run(path)
            with patch.object(lab, "MAX_RUN_BYTES", 1), self.assertRaisesRegex(ValueError, "10 MB"):
                lab.load_run(path)

    def test_battery_reader_errors_for_limits_an_unfinished_csv_and_double_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            for changed, message in (
                (CSV.replace("0,4.1", "0,3.8"), "full-charge loaded start"),
                (CSV + '"unterminated', "could not be read"),
            ):
                path.write_text(changed, encoding="utf-8")
                with self.assertRaisesRegex(ValueError, message):
                    lab.load_csv(path)
            path.write_text(CSV, encoding="utf-8")
            # Imported unit-labelled recordings take the second reader path.
            annotated = CSV.replace(
                "time_s,voltage_v,current_a", "Time (s),Voltage (V),Current (A)"
            )
            path.write_text(annotated, encoding="utf-8")
            with patch.object(lab, "MAX_ROWS", 2), self.assertRaisesRegex(ValueError, "2 samples"):
                lab.load_csv(path)
            path.write_text('{"format":"aerostudio.run.v1","format":"other"}', encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate fields"):
                lab.load_run(path)
            traces = lab.reference_traces()
            payload = json.loads(lab.recipe(lab.compare(traces["3"], traces["5"])))
            payload["measured"]["source"] = "fabricated"
            path.write_text(json.dumps(payload), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "unrecognized or missing data source"):
                lab.load_run(path)

    def test_extremely_close_sample_times_fail_finite_residual(self):
        baseline = lab.Trace("baseline", (lab.Sample(0, 4.2, 1), lab.Sample(1e-310, 3.2, 1)), "")
        measured = lab.Trace(
            "held",
            (lab.Sample(0, 4.1, 1), lab.Sample(5e-311, 3.9, 1), lab.Sample(1e-310, 3.2, 1)),
            "",
        )
        with self.assertRaisesRegex(ValueError, "finite voltage comparison"):
            lab.compare(baseline, measured)

    def test_csv_stream_bad_decimal_and_unfinished_record(self):
        self.assertEqual(measured_import.read_limited(io.BytesIO(b"012345"), 3), b"0123")
        for raw, message in (
            (b'Time (s),Voltage (V)\n0,"1,2"\n1,2\n', "finite number"),
            (b'Time (s),Voltage (V)\n0,2\n1,"unterminated', "could not be read"),
        ):
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                measured_import.read_csv(raw, "bad.csv")
