"""Reconciliation protects record names, bundle member bounds and tied rankings."""

import contextlib
import io
import runpy
import tempfile
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from aerostudio import predictions, reconciliation, uncertainty
from tests.test_predictions import ensemble


class ReconciliationEvidenceTests(unittest.TestCase):
    def test_member_and_record_limits(self):
        info = SimpleNamespace(orig_filename="records/C1.json", file_size=2)
        archive = Mock()
        archive.open.return_value = io.BytesIO(b"0123456789")
        with self.assertRaisesRegex(ValueError, "records/C1.json.*larger"):
            reconciliation._member(archive, info, 5)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "record.json"
            path.write_bytes(b"abcde")
            with (
                patch.object(predictions, "MAX_RECORD_BYTES", 4),
                self.assertRaisesRegex(ValueError, "4 MB"),
            ):
                reconciliation.read_record_file(path)
        self.assertEqual(reconciliation.record_name("  "), "record.json")
        self.assertEqual(reconciliation.record_name("C1\tbad.json"), "C1?bad.json")
        with (
            patch.object(predictions, "parse_record", side_effect=RecursionError),
            self.assertRaisesRegex(ValueError, "nested too deeply"),
        ):
            reconciliation.parse_record_bytes(b"{}")

    def test_display_and_nonobject_comparison(self):
        self.assertIsNone(reconciliation._shown({"largest": None}, None))
        self.assertEqual(reconciliation._shown({}, 1.25), 1.25)
        differences = reconciliation.compare_results([], SimpleNamespace(results={}), {})
        self.assertEqual(len(differences), 1)
        self.assertIn("not an object", differences[0])

    def test_tied_input_omitted_at_reproduction_tolerance_boundary(self):
        project, result = ensemble(samples=2)
        prediction = predictions.build_prediction(project, result)
        record = predictions.parse_record(predictions.new_record(prediction))
        assumptions = result.assumptions[:5]
        self.assertEqual(len(assumptions), 5)
        # Three highest magnitudes, plus a fourth within the cutoff's tolerance. A fifth lies just beyond it.
        ranked = [
            uncertainty.Sensitivity(assumption, rho)
            for assumption, rho in zip(
                assumptions, (0.9, 0.8, 0.5, 0.5 - 0.3e-9, 0.5 - 0.7e-9), strict=True
            )
        ]
        self.assertEqual(len(reconciliation._top_scores(ranked)), 4)
        stored = [reconciliation._input_entry(record, score) for score in [*ranked[:3], ranked[4]]]
        found = reconciliation._compare_inputs(stored, ranked, record, "Peak")
        self.assertTrue(
            any("ties input 3 in |ρ| but is not listed" in message for message in found), found
        )

    def test_cli_with_narrow_console_reports_read_failure(self):
        raw_out, raw_err = io.BytesIO(), io.BytesIO()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "missing.zip"
            with (
                warnings.catch_warnings(),
                patch("sys.argv", ["reconciliation", str(path)]),
                contextlib.redirect_stdout(io.TextIOWrapper(raw_out, encoding="ascii")),
                contextlib.redirect_stderr(io.TextIOWrapper(raw_err, encoding="ascii")) as err,
            ):
                warnings.filterwarnings(
                    "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
                )
                with self.assertRaises(SystemExit) as exc:
                    runpy.run_module("aerostudio.reconciliation", run_name="__main__")
                self.assertEqual(exc.exception.code, 2)
                err.flush()
                self.assertIn(b"Cannot read", raw_err.getvalue())
