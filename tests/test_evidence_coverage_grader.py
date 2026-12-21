"""Assignment and bundle checks for malformed and incomplete submissions."""

import contextlib
import io
import json
import runpy
import tempfile
import unittest
import warnings
import zipfile
from pathlib import Path
from unittest.mock import patch

from aerostudio import grader, studies, predictions
from tests.test_grader import EXAMPLE, prediction_record, write_roster, edit_entry


class GraderEvidenceTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.assignment = grader.load_assignment(EXAMPLE)
        self.raw = grader.read_assignment_data(EXAMPLE)
        self.submissions = self.root / "submissions"
        self.submissions.mkdir()
        self.roster = self.root / "roster.csv"
        write_roster(self.roster, "s1")
        self.project = grader.student_project(self.assignment, "s1")
        self.values = grader.assigned_values(self.assignment, "s1")

    def test_assignment_format_and_duplicate_parameters(self):
        param = self.raw["parameters"][0]
        for changed, error in (
            ({"parameters": [None]}, "must be an object"),
            ({"parameters": [{k: v for k, v in param.items() if k != "unit"}]}, "missing field"),
            ({"parameters": [param, param]}, "already a parameter"),
            ({"parameters": [{**param, "high": param["low"] - 1}]}, "must not be below"),
            ({"tolerances": []}, "must map quantities"),
            ({"tolerances": {"peak_temp_c": 3}}, "exactly the fields"),
            (
                {"tolerances": {"peak_temp_c": {"absolute": -1, "unit": "°C"}}},
                "finite number of at least 0",
            ),
            ({"aircraft": "C:/absolute.json"}, "relative to the assignment"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                grader.parse_assignment({**self.raw, **changed}, EXAMPLE)
        with patch.object(grader, "MAX_SPEC_BYTES", 1):
            with self.assertRaisesRegex(ValueError, "exceeds"):
                grader.load_assignment(EXAMPLE)
            with self.assertRaisesRegex(ValueError, "exceeds"):
                grader.save_assignment(self.raw, EXAMPLE.with_name("new-spec.json"))
        with (
            patch.object(grader.os.path, "relpath", side_effect=ValueError("different drives")),
            self.assertRaisesRegex(ValueError, "same drive"),
        ):
            grader.aircraft_reference(self.assignment.aircraft_path, EXAMPLE)

    def test_roster_and_output_guard(self):
        for content, error in (
            ('student_id,name\ns1,Student\n"unfinished', "could not be read"),
            ("student_id,name\n", "must list 1"),
        ):
            self.roster.write_text(content, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, error):
                grader.read_roster(self.roster)
        with self.assertRaisesRegex(ValueError, "replace an input"):
            grader.assign(self.assignment, ("s1",), self.root, protected=(self.root / "s1.json",))
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as exc:
            write_roster(self.roster, "s1")
            grader.main(
                [
                    "grade",
                    str(EXAMPLE),
                    str(self.roster),
                    str(self.root / "missing"),
                    str(self.root / "report.csv"),
                ]
            )
        self.assertEqual(exc.exception.code, 2)
        self.assertIn("does not exist", err.getvalue())

    def test_removed_component_and_non_numeric_submissions(self):
        identifier = self.project.components[0].id
        path = f"components.{identifier}.mass_kg"
        self.project.components.clear()
        self.assertIsNone(grader._value(self.project, path))
        report = grader._Report("s1", "bundle.zip", {})
        report.number("numeric", 3, "missing", "W")
        report.exact("numeric", 3, {"value": 3}, "W")
        self.assertEqual([row.status for row in report], ["mismatch", "mismatch"])
        self.assertIn("value", report[1].found)
        self.assertFalse(report.judge("temp_c", "20", "NaN")[0])

    def test_artifact_format_guards(self):
        report = grader._Report("s1", "bundle.zip", {})
        for function, raw, expected in (
            (grader._json, b"bad", "valid UTF-8 JSON"),
            (grader._table, b"\xff", "readable UTF-8 CSV"),
        ):
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                function(raw, "cases.csv")
        path = self.submissions / "s1-study.zip"
        with warnings.catch_warnings(), zipfile.ZipFile(path, "w") as archive:
            warnings.filterwarnings("ignore", category=UserWarning, message="Duplicate name.*")
            archive.writestr("abc", "1")
            archive.writestr("abc", "2")
        with zipfile.ZipFile(path) as archive:
            with self.assertRaisesRegex(ValueError, "twice"):
                grader._bundle_entries(archive)
            with (
                patch.object(grader, "MAX_BUNDLE_ENTRIES", 1),
                self.assertRaisesRegex(ValueError, "more than 1"),
            ):
                grader._bundle_entries(archive)
        with (
            patch.object(grader, "MAX_BUNDLE_BYTES", 1),
            self.assertRaisesRegex(ValueError, "bundle exceeds"),
        ):
            grader._grade_study(self.assignment, self.values, path, report)
        path.write_bytes(b"not zip")
        with self.assertRaisesRegex(ValueError, "not a readable ZIP archive"):
            grader._grade_study(self.assignment, self.values, path, report)
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("study.json", "{}")
        with self.assertRaisesRegex(ValueError, "no study.json or aircraft.json"):
            grader._grade_study(self.assignment, self.values, path, report)

    def test_table_missing_columns_cases_and_empty_rows(self):
        report = grader._Report("s1", "bundle.zip", {})
        header = ["case", "temp_c"]
        expected = (header, [["A1", "23"]])
        grader._compare_table("cases.csv", expected, (["case", "voltage"], [["A1", "1"]]), report)
        grader._compare_table("cases.csv", expected, (header, [["A2", "23"]]), report)
        grader._compare_table("samples.csv", expected, (header, []), report)
        grader._compare_bundle(
            {"cases.csv": b"case,temp_c\nA1,20\n"}, lambda n, input: None, report, None
        )
        self.assertEqual([row.status for row in report], ["mismatch"] * 5)
        self.assertEqual(
            [row.check for row in report[:3]], ["cases.csv columns", "A1 case", "A2 case"]
        )

    def test_bundle_replay_and_prediction_errors_are_grade_rows(self):
        path = self.submissions / "s1-study.zip"
        project = self.project
        study = studies.run_study(project, studies.Recipe((20,), (0,)))
        case = study.cases[0]
        comparison = studies.match_trace(case, "temp_c", [(0, 20), (1, 21)])
        studies.export_study(study, path, (case.key, "temp_c", comparison))
        report = grader._Report("s1", path.name, {})
        grader._grade_study(self.assignment, self.values, path, report)
        self.assertTrue(
            any(row.check.startswith("comparison.json") and row.status == "pass" for row in report)
        )
        edit_entry(path, "study.json", lambda raw: b"{}")
        report = grader._Report("s1", path.name, {})
        grader._grade_study(self.assignment, self.values, path, report)
        self.assertEqual(report[-1].check, "re-run")
        self.assertEqual(report[-1].status, "error")
        pred = self.submissions / "s1-record.json"
        prediction_record(project, pred)
        data = json.loads(pred.read_text(encoding="utf-8"))
        data["prediction"]["versions"]["solver"] += 1
        data["prediction_sha256"] = predictions.sha256_hex(
            predictions.canonical_json(data["prediction"])
        )
        pred.write_text(json.dumps(data), encoding="utf-8")
        report = grader._Report("s1", pred.name, {})
        grader._grade_prediction(self.assignment, self.values, pred, report)
        self.assertEqual(report[-1].check, "re-run")
        self.assertEqual(report[-1].status, "error")

    def test_unknown_submission_and_nonregular_directory(self):
        directory = self.submissions / "s1-folder.zip"
        directory.mkdir()
        other = self.submissions / "s1-misc.txt"
        other.write_text("miscellaneous", encoding="utf-8")
        for path, found in ((directory, "not a regular file"), (other, ".txt file")):
            report = grader._grade_file(self.assignment, "s1", self.values, path)
            self.assertEqual(report[0].status, "error")
            self.assertIn(found, report[0].found)
        self.assertEqual(grader._reason(TypeError("bad")), "TypeError: bad")

    def test_cli_assign_and_grade_entrypoint(self):
        with (
            warnings.catch_warnings(),
            patch(
                "sys.argv",
                [
                    "grader",
                    "grade",
                    str(EXAMPLE),
                    str(self.roster),
                    str(self.submissions),
                    str(self.root / "report.csv"),
                ],
            ),
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            warnings.filterwarnings(
                "ignore", category=RuntimeWarning, message=".*found in sys.modules.*"
            )
            runpy.run_module("aerostudio.grader", run_name="__main__")
        self.assertIn("s1: missing", output.getvalue())
        self.assertTrue((self.root / "report-summary.csv").exists())

    def test_assignment_additional_bad_fields_and_blank_roster_row(self):
        param = self.raw["parameters"][0]
        for change, error in (
            ({"format": "unknown"}, "assignment file needs"),
            ({"aircraft": "missing.json"}, "cannot be loaded"),
            ({"parameters": [{**param, "path": "incorrect"}]}, "'path' must be"),
            ({"parameters": [{**param, "extra": 1}]}, "unknown field"),
        ):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                grader.parse_assignment({**self.raw, **change}, EXAMPLE)
        path = self.root / "bad.json"
        path.write_text("{bad", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "valid UTF-8 JSON"):
            grader.load_assignment(path)
        self.roster.write_text("student_id,name\ns1,Student\n\ns2,Student 2\n", encoding="utf-8")
        self.assertEqual(grader.read_roster(self.roster), ("s1", "s2"))
        with self.assertRaisesRegex(ValueError, "distinct from the inputs"):
            grader.report_paths(
                self.roster, EXAMPLE, self.roster, self.assignment, self.submissions
            )
        with contextlib.redirect_stdout(io.StringIO()) as output:
            grader.main(["assign", str(EXAMPLE), str(self.roster), str(self.root / "assigned")])
        self.assertIn("Wrote 2 student aircraft", output.getvalue())

    def test_study_bundle_size_crc_and_stream_guards(self):
        import struct
        from tests.test_grader import study_bundle

        path = self.submissions / "s1-study.zip"
        study_bundle(self.project, path)
        original = path.read_bytes()
        first = original.find(b"PK\x01\x02")
        self.assertGreater(first, 0)
        # Alter the central directory's compressed size, uncompressed size and CRC fields separately.
        for relative, value, message in (
            (20, len(original) * 2, "more than the bundle's"),
            (24, 2**31, "over its limit"),
            (16, 0, "cannot be read"),
        ):
            data = bytearray(original)
            struct.pack_into("<I", data, first + relative, value)
            path.write_bytes(data)
            report = grader._Report("s1", path.name, {})
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                grader._grade_study(self.assignment, self.values, path, report)
        path.write_bytes(original)
        open_part = zipfile.ZipFile.open

        def stream(archive, info, *args, **kwargs):
            if isinstance(info, zipfile.ZipInfo) and info.filename == "study.json":
                return io.BytesIO(b"abcdefghijk")
            return open_part(archive, info, *args, **kwargs)

        # A ZIP reading layer that returns more bytes than its ZipInfo reported must still stop at the bound.
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr("study.json", b"{}")
        with (
            patch.dict(grader.ENTRY_LIMITS, {"study.json": 10}),
            patch.object(zipfile.ZipFile, "open", stream),
            self.assertRaisesRegex(ValueError, "holds over 10 bytes"),
        ):
            grader._grade_study(
                self.assignment, self.values, path, grader._Report("s1", path.name, {})
            )

    def test_reconciliation_missing_statistic_and_invalid_record_aircraft(self):
        from tests.test_grader import condition_record, reconciliation_bundle, edited_report

        path = self.root / "prediction.json"
        condition_record(self.project, self.project.scenario.ambient_c, 13, path, 1)
        bundle = self.submissions / "s1-reconciliation.zip"
        reconciliation_bundle([path], bundle)
        edit_entry(
            bundle,
            "reconciliation.json",
            edited_report(lambda report: report["results"]["outcomes"][0].pop("bias")),
        )
        report = grader._Report("s1", bundle.name, {})
        with patch.object(
            grader, "_check_record_parameters", side_effect=ValueError("invalid component")
        ):
            grader._grade_reconciliation(self.assignment, self.values, bundle, report)
        rows = {row.check: row for row in report}
        self.assertIn("invalid component", rows["C1 aircraft"].found)
        self.assertEqual(rows["C1 aircraft"].status, "error")
        self.assertEqual(rows["peak_temp_c bias"].found, "absent")
        self.assertEqual(rows["peak_temp_c bias"].status, "mismatch")
