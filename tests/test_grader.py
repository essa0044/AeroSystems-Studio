"""Assignments with per-student parameters and headless grading of a class set (roadmap item 3.5)."""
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
from pathlib import Path

from aerostudio import grader, model, predictions, studies, uncertainty

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE = ROOT / "examples" / "assignment-outage.json"
CREATED = "2026-12-13T10:00:00Z"


def write_roster(path, *identifiers):
    path.write_text("student_id,name\n" + "".join(f"{i},Student {i}\n" for i in identifiers), encoding="utf-8")


def study_bundle(project, path):
    """What a student exports after running one study case at their assigned conditions."""
    recipe = studies.Recipe((project.scenario.ambient_c,), (project.scenario.fault_min,))
    studies.export_study(studies.run_study(project, recipe), path)


def prediction_record(project, path):
    result = uncertainty.run_uncertainty(project, samples=8, seed=3)
    record = predictions.new_record(predictions.build_prediction(project, result, created_utc=CREATED))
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
        self.assertEqual(grader.assigned_values(self.assignment, "s1"),
                         {"scenario.ambient_c": 24.0, "scenario.fault_min": 29.0})

    def test_student_project_carries_the_values(self):
        project = grader.student_project(self.assignment, "s2")
        values = grader.assigned_values(self.assignment, "s2")
        self.assertEqual(project.scenario.ambient_c, values["scenario.ambient_c"])
        self.assertEqual(project.scenario.fault_min, values["scenario.fault_min"])
        self.assertEqual(project.components, self.assignment.aircraft.components)

    def test_bad_specifications_are_refused_naming_the_field(self):
        base = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        edits = (
            (lambda spec: spec["parameters"][0].update(unit="K"), r"Parameter 1 \(scenario\.ambient_c\).*unit"),
            (lambda spec: spec["parameters"][1].update(step=0), r"Parameter 2 .*step"),
            (lambda spec: spec["parameters"][1].update(high=4000), r"Parameter 2 .*high"),
            (lambda spec: spec["parameters"].append({"path": "components.nope.power_w", "low": 1, "high": 2,
                                                     "step": 1, "unit": "W"}), "'nope'"),
            (lambda spec: spec["tolerances"].update(peak_temp_c={"absolute": 0.1, "unit": "K"}),
             r"tolerances\.peak_temp_c\.unit"),
            (lambda spec: spec["tolerances"].update(peak_temp={"absolute": 0.1, "unit": "°C"}), "peak_temp"),
            (lambda spec: spec.update(deliverables=["essay"]), "deliverables"),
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
            for identifiers, message in ((("s1", "S1"), "S1"), (("s1", "../x"), r"\.\./x"), (("con",), "con"),
                                         (("s1", ""), "line 3")):
                write_roster(path, *identifiers)
                with self.subTest(identifiers=identifiers), self.assertRaisesRegex(ValueError, message):
                    grader.read_roster(path)
            path.write_text("name\nAda\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "student_id"):
                grader.read_roster(path)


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
        for file, checks in (("s1-study.zip", ("parameter scenario.ambient_c", "C01 peak_temp_c", "C01 final_soc_pct",
                                               "samples.csv temp_c", "intervals.csv rows")),
                             ("s1-prediction.json", ("parameter scenario.fault_min", "hash chain",
                                                     "peak_temp_c p50", "time_to_empty_min observed"))):
            rows = self.rows_for(file)
            for check in checks:
                self.assertIn(check, rows, file)
            self.assertEqual({row.status for row in rows.values()}, {"pass"}, [r for r in rows.values()
                                                                              if r.status != "pass"])
        self.assertEqual(self.rows_for("s1-study.zip")["C01 peak_temp_c"].unit, "°C")
        self.assertEqual(self.rows_for("s1-study.zip")["C01 peak_temp_c"].tolerance, "0.001")
        self.assertEqual(self.summary["s1"]["result"], "pass")

    def test_an_edited_number_is_a_mismatch_naming_the_quantity(self):
        rows = self.rows_for("s2-study.zip")
        edited = rows["C01 peak_temp_c"]
        self.assertEqual(edited.status, "mismatch")
        self.assertAlmostEqual(float(edited.found) - float(edited.expected), 1.0)
        self.assertEqual([row.check for row in rows.values() if row.status != "pass"], ["C01 peak_temp_c"])

    def test_another_students_parameters_fail_the_parameter_check(self):
        values = [grader.assigned_values(self.assignment, i) for i in ("s1", "s2")]
        rows = self.rows_for("s2-b-prediction.json")
        for path in values[0]:
            row = rows[f"parameter {path}"]
            self.assertEqual(row.expected, repr(values[1][path]))
            self.assertEqual(row.found, repr(values[0][path]))
            self.assertEqual(row.status, "pass" if values[0][path] == values[1][path] else "mismatch")
        self.assertIn("mismatch", {row.status for row in rows.values()})
        self.assertEqual(rows["hash chain"].status, "pass")

    def test_missing_submissions_are_reported(self):
        rows = [row for row in self.rows if row.student_id == "s3"]
        self.assertEqual([(row.check, row.status) for row in rows],
                         [("study bundle", "missing"), ("prediction record", "missing")])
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


class CommandLineTest(unittest.TestCase):
    def test_assign_and_grade_end_to_end_from_another_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / "elsewhere"
            work.mkdir()
            write_roster(root / "roster.csv", "s1", "s2")
            environment = {**os.environ, "PYTHONPATH": str(ROOT)}

            def run(*arguments):
                return subprocess.run([sys.executable, "-m", "aerostudio.grader", *map(str, arguments)], cwd=work,
                                      env=environment, capture_output=True, text=True, timeout=120)

            done = run("assign", EXAMPLE, root / "roster.csv", root / "assigned")
            self.assertEqual(done.returncode, 0, done.stderr)
            assigned = report(root / "assigned" / "assignment.csv")
            expected = grader.assigned_values(grader.load_assignment(EXAMPLE), "s1")
            self.assertEqual(float(assigned[0]["scenario.ambient_c (°C)"]), expected["scenario.ambient_c"])
            self.assertEqual(assigned[0]["project_fingerprint"],
                             model.project_fingerprint(model.load_project(root / "assigned" / "s1.json")))
            submissions = root / "submissions"
            submissions.mkdir()
            study_bundle(model.load_project(root / "assigned" / "s1.json"), submissions / "s1-study.zip")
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
