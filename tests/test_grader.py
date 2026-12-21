"""Assignments with per-student parameters and headless grading of a class set (roadmap item 3.5), including
reconciliation bundles (3.3)."""

import copy
import csv
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import grader, model, predictions, reconciliation, studies, uncertainty

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "assignment-outage.json"
RECONCILE = ROOT / "examples" / "assignment-reconciliation.json"
CREATED = "2026-12-13T10:00:00Z"
NOTE = "Illustrative value typed for a test, not a measurement."
STATISTICS = ("n", "inside", "bias", "rmse", "withheld_rmse")


def write_roster(path, *identifiers):
    path.write_text(
        "student_id,name\n" + "".join(f"{i},Student {i}\n" for i in identifiers), encoding="utf-8"
    )


def study_bundle(project, path):
    """What a student exports after running one study case at their assigned conditions."""
    recipe = studies.Recipe((project.scenario.ambient_c,), (project.scenario.fault_min,))
    studies.export_study(studies.run_study(project, recipe), path)


def prediction_record(project, path):
    result = uncertainty.run_uncertainty(project, samples=8, seed=3)
    record = predictions.new_record(
        predictions.build_prediction(project, result, created_utc=CREATED)
    )
    predictions.save_record(record, path)


def edit_entry(path, name, edit):
    with zipfile.ZipFile(path) as archive:
        entries = [(info, archive.read(info)) for info in archive.infolist()]
    with zipfile.ZipFile(path, "w") as archive:
        for info, data in entries:
            archive.writestr(info, edit(data) if info.filename == name else data)


def warmer_first_case(data):
    rows = list(csv.reader(io.StringIO(data.decode("utf-8"))))
    column = rows[0].index("peak_temp_c")
    rows[1][column] = repr(float(rows[1][column]) + 1.0)
    text = io.StringIO()
    csv.writer(text).writerows(rows)
    return text.getvalue().encode("utf-8")


def report(path):
    with open(path, encoding="utf-8", newline="") as file:
        return list(csv.DictReader(file))


def condition_record(project, ambient_c, day, path, error, change=None):
    """A student's prediction for one test condition, with a typed peak bay temperature of median − error."""
    project = replace(project, scenario=replace(project.scenario, ambient_c=ambient_c))
    result = uncertainty.run_uncertainty(project, samples=8, seed=3)
    prediction = predictions.build_prediction(
        project, result, created_utc=f"2026-12-{day:02d}T10:00:00Z"
    )
    if change:
        change(prediction["outcomes"])
    predictions.save_record(predictions.new_record(prediction), path)
    record = predictions.load_record(path)
    predictions.append_measurement(
        path,
        expected_sha256=record.prediction_sha256,
        outcome="peak_temp_c",
        value=record.prediction["outcomes"]["peak_temp_c"]["p50"] - error,
        unit="°C",
        method_note=NOTE,
        recorded_utc="2026-12-14T10:00:00Z",
    )
    return path


def reconciliation_bundle(records, path, edit=None):
    """Reconcile the records and export the bundle with the reconciliation module's public functions."""
    conditions, refused = reconciliation.add_records((), records)
    assert not refused, refused
    report = reconciliation.build_report(
        "Bay temperature", conditions, None, reconciliation.rerun_all(conditions)
    )
    if edit:
        report = replace(report, results=edit(copy.deepcopy(report.results)))
    reconciliation.write_bundle(path, report)


def better_bias(results):
    """What a student who edits the exported bias, and recomputes the report's hash, hands in."""
    results["outcomes"][0]["bias"] -= 1.0
    return results


def nudged_median(outcomes):
    """A prediction edited before it was hashed: it verifies, but its ensemble no longer reproduces it."""
    outcomes["peak_temp_c"]["p50"] += 0.01


def edited_report(edit):
    """An edit_entry() change to reconciliation.json: edit its report, then recompute the report's SHA-256, as anyone
    who edits a bundle can."""

    def change(data):
        index = json.loads(data)
        edit(index["report"])
        index["report_sha256"] = predictions.sha256_hex(predictions.canonical_json(index["report"]))
        return json.dumps(index, ensure_ascii=False).encode("utf-8")

    return change


class AssignmentTest(unittest.TestCase):
    def setUp(self):
        self.assignment = grader.load_assignment(EXAMPLE)

    def test_values_are_seeded_per_student_on_the_step_grid_and_in_bounds(self):
        first = grader.assigned_values(self.assignment, "s1")
        self.assertEqual(first, grader.assigned_values(grader.load_assignment(EXAMPLE), "s1"))
        self.assertNotEqual(first, grader.assigned_values(self.assignment, "s2"))
        seen = set()
        for number in range(60):
            values = grader.assigned_values(self.assignment, f"student-{number}")
            seen.add(tuple(values.values()))
            for parameter in self.assignment.parameters:
                value = values[parameter.path]
                self.assertTrue(parameter.low <= value <= parameter.high, (parameter.path, value))
                steps = (value - parameter.low) / parameter.step
                self.assertAlmostEqual(steps, round(steps), places=9)
        self.assertGreater(len(seen), 40)

    def test_the_seed_string_fixes_the_values_on_every_machine(self):
        self.assertEqual(
            grader.assigned_values(self.assignment, "s1"),
            {"scenario.ambient_c": 24.0, "scenario.fault_min": 29.0},
        )

    def test_student_project_carries_the_values(self):
        project = grader.student_project(self.assignment, "s2")
        values = grader.assigned_values(self.assignment, "s2")
        self.assertEqual(project.scenario.ambient_c, values["scenario.ambient_c"])
        self.assertEqual(project.scenario.fault_min, values["scenario.fault_min"])
        self.assertEqual(project.components, self.assignment.aircraft.components)

    def test_bad_specifications_are_refused_naming_the_field(self):
        base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        edits = (
            (
                lambda spec: spec["parameters"][0].update(unit="K"),
                r"Parameter 1 \(scenario\.ambient_c\).*unit",
            ),
            (lambda spec: spec["parameters"][1].update(step=0), r"Parameter 2 .*step"),
            (lambda spec: spec["parameters"][1].update(high=4000), r"Parameter 2 .*high"),
            (
                lambda spec: spec["parameters"].append(
                    {"path": "components.nope.power_w", "low": 1, "high": 2, "step": 1, "unit": "W"}
                ),
                "'nope'",
            ),
            (
                lambda spec: spec["tolerances"].update(peak_temp_c={"absolute": 0.1, "unit": "K"}),
                r"tolerances\.peak_temp_c\.unit",
            ),
            (
                lambda spec: spec["tolerances"].update(peak_temp={"absolute": 0.1, "unit": "°C"}),
                "peak_temp",
            ),
            (lambda spec: spec.update(deliverables=["essay"]), "deliverables"),
            (
                lambda spec: spec.update(deliverables=["Reconciliation"]),
                r"deliverables.*'Reconciliation'.*\"reconciliation\"",
            ),
            (
                lambda spec: spec.update(
                    deliverables=["reconciliation", "study", "reconciliation"]
                ),
                r"deliverables.*'reconciliation' twice",
            ),
            (lambda spec: spec.update(deliverables=[]), r"deliverables.*one or more"),
            (lambda spec: spec.update(deliverables="reconciliation"), r"deliverables.*one or more"),
            (lambda spec: spec.update(seed=True), "seed"),
            (lambda spec: spec.update(colour="red"), "colour"),
            (lambda spec: spec.pop("title"), "title"),
        )
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / "examples" / "survey-generator-outage.json", folder)
            path = Path(folder) / "spec.json"
            for edit, message in edits:
                spec = json.loads(json.dumps(base))
                edit(spec)
                path.write_text(json.dumps(spec), encoding="utf-8")
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    grader.load_assignment(path)

    def test_rosters_refuse_repeated_and_unsafe_identifiers(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roster.csv"
            write_roster(path, "s1", "s2")
            self.assertEqual(grader.read_roster(path), ("s1", "s2"))
            for identifiers, message in (
                (("s1", "S1"), "S1"),
                (("s1", "../x"), r"\.\./x"),
                (("con",), "con"),
                (("s1", ""), "line 3"),
            ):
                write_roster(path, *identifiers)
                with (
                    self.subTest(identifiers=identifiers),
                    self.assertRaisesRegex(ValueError, message),
                ):
                    grader.read_roster(path)
            path.write_text("name\nAda\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "student_id"):
                grader.read_roster(path)

    def test_every_example_assignment_parses_and_old_ones_are_unchanged(self):
        found = {
            path.name: grader.load_assignment(path)
            for path in sorted((ROOT / "examples").glob("assignment-*.json"))
        }
        self.assertEqual(found["assignment-outage.json"].deliverables, ("study", "prediction"))
        self.assertEqual(found["assignment-reconciliation.json"].deliverables, ("reconciliation",))
        base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / "examples" / "survey-generator-outage.json", folder)
            path = Path(folder) / "spec.json"
            for deliverables in (
                ["study"],
                ["prediction"],
                ["prediction", "study"],
                ["study", "reconciliation"],
            ):
                path.write_text(
                    json.dumps({**base, "deliverables": deliverables}), encoding="utf-8"
                )
                with self.subTest(deliverables=deliverables):
                    self.assertEqual(grader.load_assignment(path).deliverables, tuple(deliverables))


class SavedAssignmentTest(unittest.TestCase):
    """What the Instructor workspace (8.3) uses to save an assignment: the grader's own checks and the examples'
    layout."""

    def test_an_example_saved_again_is_byte_for_byte_the_same(self):
        for path in sorted((ROOT / "examples").glob("assignment-*.json")):
            with self.subTest(example=path.name), tempfile.TemporaryDirectory() as folder:
                target = Path(folder) / path.name
                shutil.copy(ROOT / "examples" / "survey-generator-outage.json", folder)
                saved = grader.save_assignment(grader.read_assignment_data(path), target)
                self.assertEqual(target.read_bytes(), path.read_bytes())
                self.assertEqual(saved, grader.load_assignment(target))

    def test_content_the_grader_refuses_is_not_written(self):
        data = grader.read_assignment_data(EXAMPLE)
        data["parameters"][1]["high"] = 4000
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / "examples" / "survey-generator-outage.json", folder)
            target = Path(folder) / "spec.json"
            with self.assertRaisesRegex(ValueError, r"Parameter 2 .*'high' is outside"):
                grader.save_assignment(data, target)
            self.assertFalse(target.exists())
            aircraft = Path(folder) / "survey-generator-outage.json"
            before = aircraft.read_bytes()
            data["parameters"][1]["high"] = 30
            with self.assertRaisesRegex(ValueError, "this file is its aircraft"):
                grader.save_assignment(data, aircraft)
            self.assertEqual(aircraft.read_bytes(), before)

    def test_the_aircraft_is_named_relative_to_the_assignment_with_forward_slashes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            aircraft = root / "aircraft" / "a.json"
            self.assertEqual(
                grader.aircraft_reference(aircraft, root / "aircraft" / "s.json"), "a.json"
            )
            self.assertEqual(
                grader.aircraft_reference(aircraft, root / "class" / "week 1" / "s.json"),
                "../../aircraft/a.json",
            )

    def test_parameter_paths_offer_each_rating_the_aircraft_has_with_its_unit(self):
        project = grader.load_assignment(EXAMPLE).aircraft
        paths = grader.parameter_paths(project)
        self.assertEqual(
            list(paths)[:3], ["scenario.ambient_c", "scenario.fault_min", "scenario.duration_min"]
        )
        self.assertEqual(paths["components.battery-01.capacity_wh"], "Wh")
        self.assertEqual(paths["components.avionics-01.power_w"], "W")
        self.assertNotIn("components.avionics-01.capacity_wh", paths)  # it stores no energy
        for part in project.components:
            self.assertEqual(paths[f"components.{part.id}.station_m"], "m")
        for path, unit in paths.items():
            self.assertEqual(grader.parameter_unit(path), unit)
        for path in ("scenario.colour", "components.x", "wing.span_m", "", None):
            self.assertEqual(grader.parameter_unit(path), "")

    def test_progress_is_told_of_each_file_and_can_stop_grading(self):
        assignment = grader.load_assignment(EXAMPLE)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("s1-a.json", "s1-b.json", "s2-a.json", "zz.json", ".hidden"):
                (root / name).write_bytes(b"{}")
            seen = []
            rows = grader.grade(assignment, ("s1", "s2"), root, lambda *args: seen.append(args))
            self.assertEqual(seen, [(0, 3, "s1-a.json"), (1, 3, "s1-b.json"), (2, 3, "s2-a.json")])
            self.assertEqual(rows, grader.grade(assignment, ("s1", "s2"), root))

            def stop(graded, total, name):
                if graded == 1:
                    raise KeyboardInterrupt

            with patch.object(grader, "_grade_file", wraps=grader._grade_file) as graded:
                with self.assertRaises(KeyboardInterrupt):
                    grader.grade(assignment, ("s1", "s2"), root, stop)
            self.assertEqual(graded.call_count, 1)


class ReconciliationBundleTest(unittest.TestCase):
    """Five students hand in reconciliation bundles: genuine (s1); a re-run mismatch and an edited bias (s2); s1's
    bundle (s3); only a study bundle (s4); a truncated bundle and a file that is no ZIP (s5)."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        write_roster(root / "roster.csv", "s1", "s2", "s3", "s4", "s5", "s6")
        cls.assignment = grader.load_assignment(RECONCILE)
        cls.students = grader.read_roster(root / "roster.csv")
        grader.assign(cls.assignment, cls.students, root / "assigned")
        first, second, fourth, sixth = (
            model.load_project(root / "assigned" / f"{i}.json") for i in ("s1", "s2", "s4", "s6")
        )
        records, folder = root / "records", root / "submissions"
        records.mkdir()
        folder.mkdir()
        cls.submissions = folder
        cls.genuine = folder / "s1-reconciliation.zip"
        reconciliation_bundle(
            [
                condition_record(first, 15.0, 1, records / "s1-15C.json", 1.5),
                condition_record(first, 25.0, 2, records / "s1-25C.json", -0.5),
            ],
            cls.genuine,
        )
        cool = condition_record(second, 15.0, 1, records / "s2-15C.json", 1.0)
        cls.nudged = condition_record(second, 25.0, 2, records / "s2-25C.json", 0.5, nudged_median)
        reconciliation_bundle([cool, cls.nudged], folder / "s2-a-rerun.zip")
        reconciliation_bundle(
            [cool, condition_record(second, 35.0, 3, records / "s2-35C.json", 2.0)],
            folder / "s2-b-edited.zip",
            better_bias,
        )
        shutil.copy(cls.genuine, folder / "s3-reconciliation.zip")  # a classmate's bundle
        study_bundle(
            fourth, folder / "s4-study.zip"
        )  # a study bundle is not a reconciliation bundle
        data = cls.genuine.read_bytes()
        (folder / "s5-a-truncated.zip").write_bytes(data[: len(data) // 2])
        (folder / "s5-b-garbage.zip").write_bytes(b"PK not a zip")
        with patch.object(
            model, "SOLVER_VERSION", model.SOLVER_VERSION + 1
        ):  # a record this Studio cannot re-run
            later = condition_record(sixth, 25.0, 2, records / "s6-25C.json", 0.5)
        reconciliation_bundle(
            [condition_record(sixth, 15.0, 1, records / "s6-15C.json", 1.0), later],
            folder / "s6-a-next-solver.zip",
        )
        shutil.copy(folder / "s6-a-next-solver.zip", folder / "s6-b-broken.zip")
        edit_entry(folder / "s6-b-broken.zip", "records/C1.json", lambda data: b"{}")
        cls.rows = grader.grade(cls.assignment, cls.students, folder)
        cls.summary = {
            line["student_id"]: line for line in grader.summarise(cls.rows, cls.students)
        }

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def rows_for(self, file):
        return {row.check: row for row in self.rows if row.file == file}

    def not_passing(self, file):
        return [row.check for row in self.rows if row.file == file and row.status != "pass"]

    def grade_alone(self, student, *paths):
        """Grade copies of the files as the student's only submissions: their rows, by file and then by check."""
        folder = Path(tempfile.mkdtemp(dir=self.folder.name))
        for path in paths:
            shutil.copy(path, folder)
        graded = {}
        for row in grader.grade(self.assignment, (student,), folder):
            graded.setdefault(row.file, {})[row.check] = row
        return graded

    def expected_checks(self):
        paths = [parameter.path for parameter in self.assignment.parameters]
        checks = ["headless check"]
        for condition in ("C1", "C2"):
            checks += [f"{condition} re-run", *(f"{condition} parameter {path}" for path in paths)]
        return checks + [f"peak_temp_c {field}" for field in STATISTICS]

    def test_a_genuine_bundle_passes_every_row(self):
        rows = self.rows_for("s1-reconciliation.zip")
        self.assertEqual(list(rows), self.expected_checks())
        self.assertEqual(self.not_passing("s1-reconciliation.zip"), [])
        self.assertEqual(rows["headless check"].expected, "exit 0")
        self.assertTrue(
            rows["headless check"].found.startswith("exit 0: every record verifies"),
            rows["headless check"].found,
        )
        self.assertEqual(
            reconciliation.check_bundle(reconciliation.read_bundle(self.genuine)).exit_code, 0
        )
        self.assertEqual(rows["C2 re-run"].found, "reproduced")
        stored = reconciliation.read_bundle(self.genuine).index["report"]["results"]["outcomes"][0]
        bias = rows["peak_temp_c bias"]
        self.assertEqual(
            (bias.expected, bias.found, bias.unit, bias.tolerance),
            (repr(stored["bias"]), repr(stored["bias"]), "°C", "exact"),
        )
        self.assertAlmostEqual(stored["bias"], 0.5)
        self.assertEqual(
            (rows["peak_temp_c n"].found, rows["peak_temp_c n"].unit), ("2", "conditions")
        )
        values = grader.assigned_values(self.assignment, "s1")
        for path, value in values.items():
            self.assertEqual(rows[f"C1 parameter {path}"].found, repr(value))

    def test_a_rerun_mismatch_names_the_condition_and_why(self):
        rows = self.rows_for("s2-a-rerun.zip")
        self.assertEqual(self.not_passing("s2-a-rerun.zip"), ["headless check", "C2 re-run"])
        # Why, as the Predictions workspace says it when it re-runs the record: the median moved by the 0.01 °C edit.
        reason = (
            "largest difference 0.01 °C in the peak bay temperature median. Studio, Python, NumPy and OS match "
            "the recording."
        )
        shown = predictions.reproduce(predictions.load_record(self.nudged))
        self.assertEqual(
            (shown.status, shown.message), ("not reproduced", f"Not reproduced: {reason}")
        )
        row = rows["C2 re-run"]
        self.assertEqual(
            (row.expected, row.found, row.status),
            ("reproduced", f"not reproduced: {reason}", "mismatch"),
        )
        self.assertEqual(rows["C1 re-run"].found, "reproduced")
        found = rows["headless check"].found
        self.assertTrue(
            found.startswith(
                "exit 1: something differs. C2: re-running its ensemble does not "
                "reproduce the record."
            ),
            found,
        )

    def test_an_edited_value_is_a_mismatch_naming_the_statistic(self):
        rows = self.rows_for("s2-b-edited.zip")
        self.assertEqual(
            self.not_passing("s2-b-edited.zip"), ["headless check", "peak_temp_c bias"]
        )
        edited = rows["peak_temp_c bias"]
        self.assertAlmostEqual(float(edited.expected) - float(edited.found), 1.0)
        self.assertIn("results › outcomes › peak_temp_c › bias", rows["headless check"].found)
        self.assertEqual(rows["peak_temp_c rmse"].status, "pass")

    def test_another_students_parameters_fail_each_conditions_parameter_rows(self):
        rows = self.rows_for("s3-reconciliation.zip")
        mine, theirs = (grader.assigned_values(self.assignment, i) for i in ("s3", "s1"))
        self.assertNotEqual(mine, theirs)
        for condition in ("C1", "C2"):
            for path in mine:
                row = rows[f"{condition} parameter {path}"]
                self.assertEqual((row.expected, row.found), (repr(mine[path]), repr(theirs[path])))
                self.assertEqual(row.status, "pass" if mine[path] == theirs[path] else "mismatch")
        self.assertEqual(
            rows["headless check"].status, "pass"
        )  # the classmate's bundle itself is consistent

    def test_a_missing_bundle_is_reported_beside_a_study_bundle(self):
        rows = [row for row in self.rows if row.student_id == "s4"]
        self.assertEqual({row.file for row in rows}, {"s4-study.zip", ""})
        self.assertEqual({row.status for row in rows if row.file}, {"pass"})  # graded as a study
        self.assertEqual(
            [row for row in rows if not row.file],
            [
                grader.Row(
                    "s4", "", "reconciliation bundle", "s4*.zip", "no file", "", "", "missing"
                )
            ],
        )
        self.assertEqual(self.summary["s4"]["result"], "missing")

    def test_a_corrupt_zip_is_an_error_row_with_the_reason(self):
        rows = [row for row in self.rows if row.student_id == "s5"]
        self.assertEqual(
            [(row.file, row.check, row.expected, row.status) for row in rows],
            [
                ("s5-a-truncated.zip", "reconciliation bundle", "readable", "error"),
                ("s5-b-garbage.zip", "reconciliation bundle", "readable", "error"),
            ],
        )
        for row in rows:
            self.assertIn("not a readable ZIP bundle", row.found)
        self.assertEqual(self.summary["s5"]["result"], "error")

    def test_an_incomplete_check_and_a_record_that_does_not_load_are_error_rows(self):
        rows = self.rows_for("s6-a-next-solver.zip")
        self.assertEqual(self.not_passing("s6-a-next-solver.zip"), ["headless check", "C2 re-run"])
        self.assertEqual(
            {rows[check].status for check in ("headless check", "C2 re-run")}, {"error"}
        )
        self.assertTrue(
            rows["headless check"].found.startswith(
                "exit 2: nothing checked differs, but the check is "
                "incomplete. C2's ensemble cannot be re-run here"
            )
        )
        self.assertTrue(rows["C2 re-run"].found.startswith("not run: "), rows["C2 re-run"].found)
        rows = self.rows_for("s6-b-broken.zip")
        self.assertTrue(
            rows["headless check"].found.startswith(
                "exit 1: something differs. C1: records/C1.json does not load"
            ),
            rows["headless check"].found,
        )
        self.assertEqual({rows[f"{c} re-run"].status for c in ("C1", "C2")}, {"error"})
        self.assertEqual(
            [check for check in rows if "parameter" in check],
            [f"C2 parameter {parameter.path}" for parameter in self.assignment.parameters],
        )
        self.assertFalse(
            [check for check in rows if check.startswith("peak_temp_c")]
        )  # nothing was recomputed

    def test_a_condition_that_is_not_run_keeps_its_reasons(self):
        rows = self.rows_for("s6-a-next-solver.zip")
        check = reconciliation.check_bundle(
            reconciliation.read_bundle(self.submissions / "s6-a-next-solver.zip")
        )
        reasons = check.report.condition_results("C2")[
            "not_run_reasons"
        ]  # the reasons the report stores
        self.assertEqual(list(check.reruns["C2"].reasons), reasons)
        self.assertEqual(
            reasons[0], f"Solver version {model.SOLVER_VERSION + 1} → {model.SOLVER_VERSION}."
        )
        row = rows["C2 re-run"]
        self.assertEqual((row.found, row.status), ("not run: " + " ".join(reasons), "error"))

    def test_the_records_are_parsed_once_when_nothing_is_recomputed(self):
        # C1 does not load, so nothing is recomputed, and C2's parameter rows use the check's own parse of C2.
        with patch.object(
            reconciliation, "parse_record_bytes", wraps=reconciliation.parse_record_bytes
        ) as parse:
            rows = self.grade_alone("s6", self.submissions / "s6-b-broken.zip")["s6-b-broken.zip"]
        self.assertEqual(parse.call_count, 2)  # C1 and C2, once each
        paths = [parameter.path for parameter in self.assignment.parameters]
        self.assertEqual(
            list(rows),
            ["headless check", "C1 re-run", "C2 re-run", *(f"C2 parameter {p}" for p in paths)],
        )
        reason = "The results were not recomputed, because a record does not load or cannot join a report."
        self.assertEqual(
            {(rows[f"{c} re-run"].found, rows[f"{c} re-run"].status) for c in ("C1", "C2")},
            {(f"not run: {reason}", "error")},
        )
        values = grader.assigned_values(self.assignment, "s6")
        self.assertEqual(
            [(rows[f"C2 parameter {p}"].found, rows[f"C2 parameter {p}"].status) for p in paths],
            [(repr(values[p]), "pass") for p in paths],
        )

    def test_a_reordered_index_is_refused_and_swapped_records_keep_the_index_ids(self):
        # A condition's ID comes from the index, which the reader requires to list C1, C2… in order, each with its file
        # records/Cn.json. An index in another order is one row with the reader's reason. Records swapped between
        # those files are read: their rows keep the index's IDs, and the headless check names what differs.
        folder = Path(tempfile.mkdtemp(dir=self.folder.name))
        reordered, swapped = folder / "s1-a-reordered.zip", folder / "s1-b-swapped.zip"
        for path in (reordered, swapped):
            shutil.copy(self.genuine, path)
        edit_entry(
            reordered,
            reconciliation.INDEX_NAME,
            edited_report(lambda report: report["conditions"].reverse()),
        )
        with zipfile.ZipFile(self.genuine) as archive:
            first, second = archive.read("records/C1.json"), archive.read("records/C2.json")
        edit_entry(swapped, "records/C1.json", lambda data: second)
        edit_entry(swapped, "records/C2.json", lambda data: first)
        graded = self.grade_alone("s1", reordered, swapped)
        self.assertEqual(
            [
                (row.check, row.expected, row.found, row.status)
                for row in graded[reordered.name].values()
            ],
            [
                (
                    "reconciliation bundle",
                    "readable",
                    "Condition 1 must have ID C1 and file records/C1.json.",
                    "error",
                )
            ],
        )
        rows = graded[swapped.name]
        self.assertEqual(list(rows), self.expected_checks())
        self.assertEqual(
            [check for check, row in rows.items() if row.status != "pass"], ["headless check"]
        )
        found = rows["headless check"].found
        self.assertTrue(
            found.startswith("exit 1: something differs. C1: the record holds prediction SHA-256 "),
            found,
        )
        self.assertEqual(
            [rows[f"{c} re-run"].found for c in ("C1", "C2")], ["reproduced", "reproduced"]
        )

    def test_a_check_naming_conditions_otherwise_than_the_index_still_gives_every_row(self):
        # check_bundle names each condition and re-run by the index's ID. Were a check to name them otherwise, the
        # re-run rows would be errors, and the parameter and statistic rows would still follow.
        check_bundle = reconciliation.check_bundle

        def renamed(bundle):
            check = check_bundle(bundle)
            conditions = tuple(replace(item, id=item.id.lower()) for item in check.conditions)
            results = {
                **check.report.results,
                "conditions": [
                    {**entry, "id": entry["id"].lower()}
                    for entry in check.report.results["conditions"]
                ],
            }
            return replace(
                check,
                report=replace(check.report, conditions=conditions, results=results),
                conditions=conditions,
                reruns={key.lower(): rerun for key, rerun in check.reruns.items()},
            )

        with patch.object(reconciliation, "check_bundle", renamed):
            rows = self.grade_alone("s1", self.genuine)[self.genuine.name]
        self.assertEqual(list(rows), self.expected_checks())
        self.assertEqual(
            [check for check, row in rows.items() if row.status != "pass"],
            ["C1 re-run", "C2 re-run"],
        )
        self.assertEqual(
            {rows[f"{c} re-run"].found for c in ("C1", "C2")},
            {"not run: the check has no re-run for this condition ID."},
        )

    def test_a_rerun_that_was_not_checked_is_an_error(self):
        # The grader re-runs every ensemble. A check made without re-running leaves each condition "not checked".
        check_bundle = reconciliation.check_bundle
        with patch.object(
            reconciliation, "check_bundle", lambda bundle: check_bundle(bundle, rerun=False)
        ):
            rows = self.grade_alone("s1", self.genuine)[self.genuine.name]
        self.assertEqual(
            list(rows), self.expected_checks()
        )  # the parameter and statistic rows follow
        self.assertEqual(
            [check for check, row in rows.items() if row.status != "pass"],
            ["headless check", "C1 re-run", "C2 re-run"],
        )
        self.assertEqual(
            {(rows[f"{c} re-run"].found, rows[f"{c} re-run"].status) for c in ("C1", "C2")},
            {("not checked", "error")},
        )

    def test_a_rerun_that_fails_or_cannot_be_compared_gives_the_checks_error(self):
        # A re-run that raises a ValueError or an ArithmeticError, or whose result cannot be compared with the record,
        # does not reproduce it. Its message is the check's, with no "Not reproduced: " to drop, so the row gives it
        # whole, in the words the headless check uses for that condition.
        rerun, assess = predictions.rerun, predictions.assess

        def failing(plan):  # C2, at 25 °C
            if plan.project.scenario.ambient_c == 25.0:
                raise ValueError("Sample count must be an integer.")
            return rerun(plan)

        def not_comparable(record, plan, result):  # C1, at 15 °C
            if plan.project.scenario.ambient_c == 15.0:
                raise OverflowError("int too large to convert to float")
            return assess(record, plan, result)

        with (
            patch.object(predictions, "rerun", failing),
            patch.object(predictions, "assess", not_comparable),
        ):
            rows = self.grade_alone("s1", self.genuine)[self.genuine.name]
        self.assertEqual(list(rows), self.expected_checks())
        self.assertEqual(
            [check for check, row in rows.items() if row.status != "pass"],
            ["headless check", "C1 re-run", "C2 re-run"],
        )
        reasons = {
            "C1": "The re-run could not be compared with the record: int too large to convert to float",
            "C2": "The re-run failed: Sample count must be an integer.",
        }
        for condition, reason in reasons.items():
            row = rows[f"{condition} re-run"]
            self.assertEqual(
                (row.expected, row.found, row.status),
                ("reproduced", f"not reproduced: {reason}", "mismatch"),
            )
            self.assertIn(
                f"{condition}: re-running its ensemble does not reproduce the record. {reason}",
                rows["headless check"].found,
            )

    def test_the_summary_counts_the_new_rows(self):
        first = self.summary["s1"]
        self.assertEqual(
            (first["files"], first["checks"], first["pass"], first["result"]),
            (1, len(self.expected_checks()), len(self.expected_checks()), "pass"),
        )
        second = self.summary["s2"]
        self.assertEqual(
            (second["files"], second["checks"], second["mismatch"], second["result"]),
            (2, 2 * len(self.expected_checks()), 4, "mismatch"),
        )
        third = self.summary["s3"]
        self.assertEqual(
            (third["checks"], third["result"]), (len(self.expected_checks()), "mismatch")
        )
        self.assertEqual(
            third["mismatch"],
            sum(
                row.status == "mismatch" for row in self.rows if row.file == "s3-reconciliation.zip"
            ),
        )


class ClassSetTest(unittest.TestCase):
    """Three students: one correct, one with an edited number and another's parameters, one missing."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        write_roster(root / "roster.csv", "s1", "s2", "s3")
        cls.assignment = grader.load_assignment(EXAMPLE)
        students = grader.read_roster(root / "roster.csv")
        grader.assign(cls.assignment, students, root / "assigned")
        first, second = (model.load_project(root / "assigned" / f"{i}.json") for i in ("s1", "s2"))
        folder = root / "submissions"
        folder.mkdir()
        study_bundle(first, folder / "s1-study.zip")
        prediction_record(first, folder / "s1-prediction.json")
        study_bundle(second, folder / "s2-study.zip")
        edit_entry(folder / "s2-study.zip", "cases.csv", warmer_first_case)
        (folder / "s2-a-corrupt.json").write_bytes(b"\x00 not a record")
        prediction_record(first, folder / "s2-b-prediction.json")  # made with s1's parameters
        with zipfile.ZipFile(folder / "s2-c-unsafe.zip", "w") as archive:
            archive.writestr("../evil.json", "{}")
        (folder / "zz-unknown.zip").write_bytes(b"PK not a zip")
        cls.rows = grader.grade(cls.assignment, students, folder)
        cls.summary = {line["student_id"]: line for line in grader.summarise(cls.rows, students)}

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def rows_for(self, file):
        return {row.check: row for row in self.rows if row.file == file}

    def test_correct_bundle_and_record_pass(self):
        for file, checks in (
            (
                "s1-study.zip",
                (
                    "parameter scenario.ambient_c",
                    "C01 peak_temp_c",
                    "C01 final_soc_pct",
                    "samples.csv temp_c",
                    "intervals.csv rows",
                ),
            ),
            (
                "s1-prediction.json",
                (
                    "parameter scenario.fault_min",
                    "hash chain",
                    "peak_temp_c p50",
                    "time_to_empty_min observed",
                ),
            ),
        ):
            rows = self.rows_for(file)
            for check in checks:
                self.assertIn(check, rows, file)
            self.assertEqual(
                {row.status for row in rows.values()},
                {"pass"},
                [r for r in rows.values() if r.status != "pass"],
            )
        self.assertEqual(self.rows_for("s1-study.zip")["C01 peak_temp_c"].unit, "°C")
        self.assertEqual(self.rows_for("s1-study.zip")["C01 peak_temp_c"].tolerance, "0.001")
        self.assertEqual(self.summary["s1"]["result"], "pass")

    def test_an_edited_number_is_a_mismatch_naming_the_quantity(self):
        rows = self.rows_for("s2-study.zip")
        edited = rows["C01 peak_temp_c"]
        self.assertEqual(edited.status, "mismatch")
        self.assertAlmostEqual(float(edited.found) - float(edited.expected), 1.0)
        self.assertEqual(
            [row.check for row in rows.values() if row.status != "pass"], ["C01 peak_temp_c"]
        )

    def test_another_students_parameters_fail_the_parameter_check(self):
        values = [grader.assigned_values(self.assignment, i) for i in ("s1", "s2")]
        rows = self.rows_for("s2-b-prediction.json")
        for path in values[0]:
            row = rows[f"parameter {path}"]
            self.assertEqual(row.expected, repr(values[1][path]))
            self.assertEqual(row.found, repr(values[0][path]))
            self.assertEqual(
                row.status, "pass" if values[0][path] == values[1][path] else "mismatch"
            )
        self.assertIn("mismatch", {row.status for row in rows.values()})
        self.assertEqual(rows["hash chain"].status, "pass")

    def test_missing_submissions_are_reported(self):
        rows = [row for row in self.rows if row.student_id == "s3"]
        self.assertEqual(
            [(row.check, row.status) for row in rows],
            [("study bundle", "missing"), ("prediction record", "missing")],
        )
        self.assertEqual(self.summary["s3"]["result"], "missing")

    def test_bad_files_are_error_rows_and_grading_continues(self):
        corrupt = self.rows_for("s2-a-corrupt.json")
        self.assertEqual([row.status for row in corrupt.values()], ["error"])
        unsafe = next(iter(self.rows_for("s2-c-unsafe.zip").values()))
        self.assertEqual(unsafe.status, "error")
        self.assertIn("../evil.json", unsafe.found)
        unknown = next(iter(self.rows_for("zz-unknown.zip").values()))
        self.assertEqual((unknown.student_id, unknown.status), ("", "error"))
        self.assertTrue(self.rows_for("s2-b-prediction.json"))  # graded after the corrupt file
        self.assertEqual(self.summary["s2"]["result"], "error")
        self.assertEqual(int(self.summary["s2"]["files"]), 4)


class SubmissionSafetyTest(unittest.TestCase):
    """What reaches the teacher's spreadsheet and the form, whatever a submission or an assignment holds."""

    def test_text_a_spreadsheet_would_run_starts_with_an_apostrophe_and_numbers_stay(self):
        rows = [
            grader.Row(
                "s1", "=HYPERLINK(1).zip", "+C01 case", "-0.5", "-cmd|x", "°C", "1e-05", "pass"
            ),
            grader.Row("s1", "s1.json", "@SUM(1)", "-inf", "\tx", "", "+2.5e+20", "mismatch"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.csv"
            grader.write_report(rows, path)
            written = [list(row.values()) for row in report(path)]
        self.assertEqual(
            written,
            [
                [
                    "s1",
                    "'=HYPERLINK(1).zip",
                    "'+C01 case",
                    "-0.5",
                    "'-cmd|x",
                    "°C",
                    "1e-05",
                    "pass",
                ],
                ["s1", "s1.json", "'@SUM(1)", "-inf", "'\tx", "", "+2.5e+20", "mismatch"],
            ],
        )

    def test_a_name_that_is_not_utf8_is_escaped_and_the_report_is_still_written(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            submissions = root / "submissions"
            submissions.mkdir()
            try:
                with open(os.fsencode(submissions) + b"/s1-\xff.zip", "wb") as handle:
                    handle.write(b"PK not a zip")
            except (OSError, UnicodeError):
                self.skipTest("This file system keeps only UTF-8 names.")
            (submissions / "=HYPERLINK(1).zip").write_bytes(b"PK not a zip")
            names = []
            rows = grader.grade(
                grader.load_assignment(EXAMPLE),
                ("s1",),
                submissions,
                lambda graded, total, name: names.append(name),
            )
            grader.write_report(rows, root / "report.csv")
            written = report(root / "report.csv")
        self.assertEqual(names, ["s1-\\xff.zip"])
        self.assertEqual(
            [(row["file"], row["status"]) for row in written],
            [("s1-\\xff.zip", "error"), ("", "missing"), ("'=HYPERLINK(1).zip", "error")],
        )

    def test_a_whole_number_too_large_for_a_float_is_refused_naming_the_field(self):
        for place, reason in (
            (
                ("parameters", 0, "high"),
                r"Parameter 1 \(scenario.ambient_c\): 'high' must be a finite",
            ),
            (("tolerances", "peak_temp_c", "absolute"), r"peak_temp_c.absolute must be a finite"),
        ):
            with self.subTest(place=place):
                data = json.loads(EXAMPLE.read_text(encoding="utf-8"))
                *parents, key = place
                target = data
                for parent in parents:
                    target = target[parent]
                target[key] = 10**400
                with self.assertRaisesRegex(ValueError, reason):
                    grader.parse_assignment(data, EXAMPLE)

    def test_a_submitted_whole_number_too_large_for_a_float_is_a_mismatch(self):
        # math.isclose() raised OverflowError for it, so the grader reported the whole file as unreadable and did not
        # grade the rest of it (fuzz seed 2).
        report = grader._Report("s1", "s1-study.zip", {})
        for found in (10**400, -(10**400)):
            report.number("C01 temp_c rmse", 0.5, found, "°C", "temp_c")
        self.assertEqual([row.status for row in report], ["mismatch", "mismatch"])
        self.assertEqual([row.found for row in report], [str(10**400), str(-(10**400))])


class OwnerTest(unittest.TestCase):
    def test_a_file_belongs_to_the_longest_id_that_no_letter_or_digit_continues(self):
        names = (
            "ab-study.zip",
            "ab_v2.zip",
            "ab.json",
            "ab",
            "abc-study.zip",
            "ab2.zip",
            "a.b-study.zip",
            "s1-study.zip",
            "s10.json",
            "s100.zip",
        )
        with tempfile.TemporaryDirectory() as folder:
            for name in names:
                (Path(folder) / name).write_bytes(b"PK not a zip")
            rows = grader.grade(grader.load_assignment(EXAMPLE), ("ab", "a.b", "s1", "s10"), folder)
        owners = {row.file: row.student_id for row in rows if row.file}
        self.assertEqual(
            owners,
            {
                "ab-study.zip": "ab",
                "ab_v2.zip": "ab",
                "ab.json": "ab",
                "ab": "ab",
                "abc-study.zip": "",  # a student who is not on the roster
                "ab2.zip": "",
                "a.b-study.zip": "a.b",
                "s1-study.zip": "s1",
                "s10.json": "s10",
                "s100.zip": "",
            },
        )
        self.assertEqual(
            {row.expected for row in rows if not row.student_id},
            {"a roster student_id at the start of the name, with no letter or digit after it"},
        )


class RosterRuleTest(unittest.TestCase):
    def test_an_id_that_cannot_name_a_file_is_refused_with_the_whole_rule(self):
        """IDs that end with '.' or that Windows keeps for a device meet the first half of the rule (R6-12)."""
        rule = (
            "cannot name a file. Use 1–64 letters, digits, '.', '_' or '-', starting with a letter or digit "
            "and not ending with '.', and not a Windows device name such as CON, NUL or COM1, alone or "
            "before a '.'."
        )
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "roster.csv"
            for identifier in ("ada.", "nul", "Con.x", "COM1", "lpt9.b"):
                write_roster(path, "s1", identifier)
                with self.subTest(identifier), self.assertRaises(ValueError) as refusal:
                    grader.read_roster(path)
                self.assertEqual(
                    str(refusal.exception),
                    f"Roster line 3: student_id {identifier!r} {rule}",
                )
            write_roster(path, "s1", "ada.b", "console", "com10", "nul_x")
            self.assertEqual(grader.read_roster(path), ("s1", "ada.b", "console", "com10", "nul_x"))


class RepeatedCaseTest(unittest.TestCase):
    """A case repeated in cases.csv: the first row is compared and the repetition is a mismatch, whichever row the
    student edited."""

    def test_a_repeated_case_row_is_a_mismatch_and_cannot_hide_an_edited_one(self):
        with tempfile.TemporaryDirectory() as folder:
            submissions = Path(folder)
            assignment = grader.load_assignment(EXAMPLE)
            genuine = submissions / "genuine.zip"
            study_bundle(grader.student_project(assignment, "s1"), genuine)

            def repeated(edited_first):
                def edit(data):
                    header, case = list(csv.reader(io.StringIO(data.decode("utf-8"))))
                    warmer = list(csv.reader(io.StringIO(warmer_first_case(data).decode("utf-8"))))[
                        1
                    ]
                    text = io.StringIO()
                    csv.writer(text).writerows(
                        [header, warmer, case] if edited_first else [header, case, warmer]
                    )
                    return text.getvalue().encode("utf-8")

                return edit

            for name, edited_first in (("s1-a-study.zip", True), ("s1-b-study.zip", False)):
                shutil.copy(genuine, submissions / name)
                edit_entry(submissions / name, "cases.csv", repeated(edited_first))
            genuine.unlink()
            rows = grader.grade(assignment, ("s1",), submissions)
        for name, edited_first in (("s1-a-study.zip", True), ("s1-b-study.zip", False)):
            checks = {row.check: row for row in rows if row.file == name}
            with self.subTest(file=name):
                self.assertEqual(
                    (checks["C01 case"].expected, checks["C01 case"].found), ("one row", "2 rows")
                )
                self.assertEqual(
                    sorted(check for check, row in checks.items() if row.status != "pass"),
                    ["C01 case", "C01 peak_temp_c"] if edited_first else ["C01 case"],
                )


class CommandLineTest(unittest.TestCase):
    def test_assign_and_grade_end_to_end_from_another_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / "elsewhere"
            work.mkdir()
            write_roster(root / "roster.csv", "s1", "s2")
            environment = {**os.environ, "PYTHONPATH": str(ROOT)}

            def run(*arguments):
                return subprocess.run(
                    [sys.executable, "-m", "aerostudio.grader", *map(str, arguments)],
                    cwd=work,
                    env=environment,
                    capture_output=True,
                    text=True,
                    timeout=120,
                )

            done = run("assign", EXAMPLE, root / "roster.csv", root / "assigned")
            self.assertEqual(done.returncode, 0, done.stderr)
            assigned = report(root / "assigned" / "assignment.csv")
            expected = grader.assigned_values(grader.load_assignment(EXAMPLE), "s1")
            self.assertEqual(
                float(assigned[0]["scenario.ambient_c (°C)"]), expected["scenario.ambient_c"]
            )
            self.assertEqual(
                assigned[0]["project_fingerprint"],
                model.project_fingerprint(model.load_project(root / "assigned" / "s1.json")),
            )
            submissions = root / "submissions"
            submissions.mkdir()
            study_bundle(
                model.load_project(root / "assigned" / "s1.json"), submissions / "s1-study.zip"
            )
            done = run("grade", EXAMPLE, root / "roster.csv", submissions, root / "report.csv")
            self.assertEqual(done.returncode, 0, done.stderr)
            rows = report(root / "report.csv")
            self.assertEqual(list(rows[0]), list(grader.COLUMNS))
            statuses = {(row["student_id"], row["check"]): row["status"] for row in rows}
            self.assertEqual(statuses[("s1", "C01 peak_temp_c")], "pass")
            self.assertEqual(statuses[("s1", "prediction record")], "missing")
            self.assertEqual(statuses[("s2", "study bundle")], "missing")
            summary = {row["student_id"]: row for row in report(root / "report-summary.csv")}
            self.assertEqual(summary["s1"]["result"], "missing")
            self.assertIn("s2", done.stdout)
            done = run("grade", EXAMPLE, root / "roster.csv", submissions, root / "roster.csv")
            self.assertEqual(done.returncode, 2)
            self.assertIn("distinct", done.stderr)


if __name__ == "__main__":
    unittest.main()
