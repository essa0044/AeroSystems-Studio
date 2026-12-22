"""The Instructor workspace (roadmap 8.3): set up an assignment, give a roster their values and grade a class set
without JSON or a command line. For the same assignment, roster and submissions it writes what
python -m aerostudio.grader writes, byte for byte."""

import contextlib
import csv
import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QLocale, Qt, QThreadPool
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
)

from aerostudio import grader, instructor_panel
from aerostudio.instructor_panel import InstructorPanel
from aerostudio.page import Disclosure
from aerostudio.window import Studio
from tests.test_grader import (
    edit_entry,
    prediction_record,
    study_bundle,
    warmer_first_case,
    write_roster,
)
from tests import test_grader_aero as aero
from tests.test_page import offered
from tests.test_project_dialogs import box_title
from tests.test_reconciliation_panel import Warnings, wait_until

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples" / "assignment-outage.json"
AIRCRAFT = ROOT / "examples" / "survey-generator-outage.json"
CHOICES = QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel
GRADING_MS = 120_000


def command_line(*arguments):
    """Run python -m aerostudio.grader in this process, as its main() runs in a terminal. Its printout is dropped."""
    with contextlib.redirect_stdout(io.StringIO()):
        grader.main([str(argument) for argument in arguments])


def csv_rows(path):
    with open(path, encoding="utf-8", newline="") as file:
        return list(csv.reader(file))


def copied_spec(folder):
    """The outage example's assignment and aircraft, copied into `folder`. Returns the assignment's path."""
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy(AIRCRAFT, folder)
    return Path(shutil.copy(SPEC, folder))


def class_set(root):
    """A class set for the outage example: s1 hands in correct work; s2 a study with an edited number, a damaged
    record, a record made with s1's aircraft and a ZIP with an unsafe path; s3 nothing; and one file names no student.
    Returns the assignment, the roster and the submissions folder."""
    spec, roster = copied_spec(root / "spec"), root / "roster.csv"
    write_roster(roster, "s1", "s2", "s3")
    assignment = grader.load_assignment(spec)
    first, second = (grader.student_project(assignment, student) for student in ("s1", "s2"))
    folder = root / "submissions"
    folder.mkdir()
    study_bundle(first, folder / "s1-study.zip")
    prediction_record(first, folder / "s1-prediction.json")
    study_bundle(second, folder / "s2-study.zip")
    edit_entry(folder / "s2-study.zip", "cases.csv", warmer_first_case)
    (folder / "s2-a-corrupt.json").write_bytes(b"\x00 not a record")
    prediction_record(first, folder / "s2-b-prediction.json")
    with zipfile.ZipFile(folder / "s2-c-unsafe.zip", "w") as archive:
        archive.writestr("../evil.json", "{}")
    (folder / "zz-unknown.zip").write_bytes(b"PK not a zip")
    (folder / ".DS_Store").write_bytes(b"skipped")
    return spec, roster, folder


class PanelTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        # Tests never open real dialogs: one this test does not answer fails it instead of waiting for a click.
        for name in ("question", "warning", "information", "exec"):
            stub = patch.object(
                QMessageBox, name, side_effect=AssertionError(f"unexpected QMessageBox.{name}")
            )
            stub.start()
            self.addCleanup(stub.stop)
        for name in ("getOpenFileName", "getSaveFileName", "getExistingDirectory"):
            stub = patch.object(
                QFileDialog, name, side_effect=AssertionError(f"unexpected QFileDialog.{name}")
            )
            stub.start()
            self.addCleanup(stub.stop)

    def panel(self) -> InstructorPanel:
        panel = InstructorPanel()
        panel.resize(1100, 900)
        panel.show()
        self.addCleanup(self.app.processEvents)
        self.addCleanup(panel.deleteLater)
        self.addCleanup(panel.close)
        # Let grading finish before the panel and its folder are removed
        self.addCleanup(lambda: wait_until(lambda: panel.job is None, GRADING_MS))
        return panel

    def opened(self, spec, roster) -> InstructorPanel:
        panel = self.panel()
        self.assertTrue(panel.open_assignment(spec))
        self.assertTrue(panel.import_roster(roster))
        return panel

    def graded(self, panel, folder):
        self.assertTrue(panel.grade_folder(folder))
        self.assertTrue(wait_until(lambda: panel.job is None, GRADING_MS))

    def aircraft(self):
        """A copy of the outage example's aircraft in a folder of its own."""
        folder = self.directory / "aircraft"
        folder.mkdir(exist_ok=True)
        return Path(shutil.copy(AIRCRAFT, folder))


class ExperimentTests(PanelTestCase):
    def test_grade_without_assigning_aircraft_and_export_the_same_checks_as_the_cli(self):
        roster = self.directory / "class.csv"
        write_roster(roster, "s1", "s2", "s3")
        submissions = self.directory / "submissions"
        submissions.mkdir()
        aero.save(submissions / "s1.aero", aero.bundled())
        aero.save(submissions / "s2.aero", aero.bundled(test=False))
        panel = self.opened(aero.SPEC, roster)
        self.assertTrue(panel.experiment_note.isVisible())
        self.assertIn("an Aerodynamics experiment", panel.assignment_note.text())
        self.assertIn("grade the .aero files directly", panel.roster_note.text())
        self.assertEqual(panel.students_table.model().headers, ["student_id"])
        self.graded(panel, submissions)
        panel.summary_table.selectRow(0)
        rows = panel.checks_table.model().rows
        self.assertEqual([row[1] for row in rows], aero.CHECKS)
        self.assertEqual({row[-1] for row in rows}, {"pass"})
        target = self.directory / "results.csv"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            panel.export_button.click()
        command_line("grade", aero.SPEC, roster, submissions, self.directory / "cli.csv")
        for suffix in (".csv", "-summary.csv"):
            self.assertEqual(
                (self.directory / ("results" + suffix)).read_bytes(),
                (self.directory / ("cli" + suffix)).read_bytes(),
            )

    def test_other_deliverables_still_need_parameters(self):
        panel = self.panel()
        self.assertTrue(panel.open_assignment(aero.SPEC))
        self.assertTrue(panel.save_button.isEnabled())
        panel.deliverable_boxes["study"].click()
        self.assertFalse(panel.save_button.isEnabled())
        row = panel.add_parameter("scenario.ambient_c", "15", "25", "5")
        self.assertTrue(panel.save_button.isEnabled(), panel.assignment_note.text())
        self.assertTrue(panel.experiment_note.isVisible())
        panel.deliverable_boxes["aero"].click()
        self.assertTrue(panel.experiment_note.isHidden())
        panel.remove_parameter(row)
        self.assertFalse(panel.save_button.isEnabled())


class ChecksTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_long_number_shows_ten_digits_and_its_tooltip_has_them_all(self):
        table = instructor_panel._table("Checks", ("expected",), (0,))
        self.addCleanup(table.deleteLater)
        shown = instructor_panel._TenDigits(table)
        for value, text in (
            ("38.846050244419246", "38.84605024"),
            ("0.00012345678901234", "0.000123456789"),
            ("24.0", "24.0"),
            ("202612220136", "202612220136"),
            ("installed_equipment.json", "installed_equipment.json"),
            ("2026-12-22T01:36:08.123Z", "2026-12-22T01:36:08.123Z"),
        ):
            with self.subTest(value=value):
                self.assertEqual(shown.displayText(value, QLocale.c()), text)
        table.model().replace([("38.846050244419246",)])
        index = table.model().index(0, 0)
        self.assertIn("38.846050244419246", index.data(Qt.ItemDataRole.ToolTipRole))


class CommandLineTests(PanelTestCase):
    """For the same assignment, roster and submissions, the workspace writes what the command line writes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.spec, cls.roster, cls.submissions = class_set(cls.root)
        command_line("assign", cls.spec, cls.roster, cls.root / "cli-assigned")
        (cls.root / "cli").mkdir()
        command_line(
            "grade", cls.spec, cls.roster, cls.submissions, cls.root / "cli" / "report.csv"
        )

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_assign_writes_the_files_the_command_line_writes(self):
        panel = self.opened(self.spec, self.roster)
        target = self.directory / "assigned"
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(target)):
            panel.assign_button.click()
        expected = self.root / "cli-assigned"
        names = sorted(path.name for path in expected.iterdir())
        self.assertEqual(names, ["assignment.csv", "s1.json", "s2.json", "s3.json"])
        self.assertEqual(sorted(path.name for path in target.iterdir()), names)
        for name in names:
            self.assertEqual((target / name).read_bytes(), (expected / name).read_bytes(), name)
        header, *rows = csv_rows(expected / "assignment.csv")
        self.assertEqual(panel.students_table.model().headers, header)
        self.assertEqual(panel.students_table.model().rows, rows)
        self.assertIn(
            f"Wrote 3 student aircraft and assignment.csv to {target}.", panel.roster_note.text()
        )

    def test_the_exported_report_and_summary_are_the_command_lines_byte_for_byte(self):
        panel = self.opened(self.spec, self.roster)
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(self.submissions)):
            panel.grade_button.click()
        self.assertTrue(wait_until(lambda: panel.job is None, GRADING_MS))
        target = self.directory / "report.csv"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            panel.export_button.click()
        for name in ("report.csv", "report-summary.csv"):
            self.assertEqual(
                (self.directory / name).read_bytes(), (self.root / "cli" / name).read_bytes(), name
            )
        self.assertIn("report.csv", panel.progress_note.text())
        self.assertIn("report-summary.csv", panel.progress_note.text())

    def test_the_summary_tells_missing_malformed_and_mismatched_submissions_apart(self):
        panel = self.opened(self.spec, self.roster)
        self.graded(panel, self.submissions)
        header, *expected = csv_rows(self.root / "cli" / "report-summary.csv")
        self.assertEqual(panel.summary_table.model().headers, header)
        self.assertEqual(panel.summary_table.model().rows, expected)
        results = {row[0]: row[-1] for row in expected}
        self.assertEqual(
            results, {"s1": "pass", "s2": "error", "s3": "missing", grader.UNKNOWN: "error"}
        )
        statuses = {
            (row[0], row[1], row[2]): row[-1] for row in csv_rows(self.root / "cli" / "report.csv")
        }
        self.assertEqual(statuses[("s2", "s2-study.zip", "C01 peak_temp_c")], "mismatch")
        self.assertEqual(statuses[("s2", "s2-a-corrupt.json", "prediction record")], "error")
        self.assertEqual(statuses[("s3", "", "study bundle")], "missing")
        self.assertEqual(statuses[("", "zz-unknown.zip", "student ID")], "error")
        self.assertEqual(
            panel.summary_note.text(),
            "Graded 6 files of 3 students: 1 pass, 1 missing, 1 error. 1 file in the folder names no student "
            f"on the roster: see {grader.UNKNOWN}.",
        )

    def test_selecting_a_student_shows_their_checks_as_the_report_gives_them(self):
        panel = self.opened(self.spec, self.roster)
        self.graded(panel, self.submissions)
        header, *report = csv_rows(self.root / "cli" / "report.csv")
        self.assertEqual(panel.checks_table.model().headers, header[1:])
        for number, key in enumerate(("s1", "s2", "s3", "")):
            with self.subTest(student=key):
                panel.summary_table.selectRow(number)
                self.assertEqual(
                    panel.checks_table.model().rows, [row[1:] for row in report if row[0] == key]
                )
        self.assertIn(grader.UNKNOWN, panel.checks_caption.text())

    def test_a_report_that_would_replace_an_input_is_refused(self):
        panel = self.opened(self.spec, self.roster)
        self.graded(panel, self.submissions)
        before = self.roster.read_bytes()
        with Warnings() as warnings:
            self.assertFalse(panel.export_report(self.roster))
        self.assertEqual(
            warnings.shown,
            [
                (
                    box_title("Export failed"),
                    "Choose a report path distinct from the inputs.",
                    Qt.TextFormat.PlainText,
                )
            ],
        )
        self.assertEqual(self.roster.read_bytes(), before)

    def test_a_new_roster_or_assignment_clears_the_last_grading(self):
        panel = self.opened(self.spec, self.roster)
        other = self.directory / "other-roster.csv"
        write_roster(other, "s1", "s2")
        for change, reason in (
            (lambda: panel.import_roster(other), "the roster changed"),
            (lambda: panel.open_assignment(self.spec), "the assignment changed"),
            (panel.new_assignment, "the assignment changed"),
        ):
            with self.subTest(reason=reason):
                self.graded(panel, self.submissions)
                self.assertTrue(panel.export_button.isEnabled())
                self.assertTrue(change())
                self.assertFalse(panel.export_button.isEnabled())
                self.assertEqual(panel.summary_table.model().rows, [])
                self.assertEqual(panel.checks_table.model().rows, [])
                self.assertEqual(
                    panel.progress_note.text(),
                    f"The results of the last grading were cleared because {reason}. Grade a folder "
                    "again to see results.",
                )

    def test_assigning_asks_before_replacing_files_and_names_them(self):
        panel = self.opened(self.spec, self.roster)
        target = self.directory / "assigned"
        self.assertTrue(panel.assign_to(target))  # nothing to replace, so nothing is asked
        (target / "s1.json").write_text("a student's own file", encoding="utf-8")
        question = (
            "Replace files?",
            f"{target} already holds s1.json, s2.json, s3.json and assignment.csv. Studio replaces them "
            "with the student aircraft and assignment.csv.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(panel.assign_to(target))
        self.assertEqual(ask.call_args.args, (panel, *question))
        self.assertEqual((target / "s1.json").read_text(encoding="utf-8"), "a student's own file")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Yes):
            self.assertTrue(panel.assign_to(target))
        self.assertEqual(
            (target / "s1.json").read_bytes(), (self.root / "cli-assigned" / "s1.json").read_bytes()
        )

    def test_export_asks_before_replacing_the_report_or_its_summary(self):
        panel = self.opened(self.spec, self.roster)
        self.graded(panel, self.submissions)
        target, summary = self.directory / "report.csv", self.directory / "report-summary.csv"
        summary.write_text("the teacher's notes", encoding="utf-8")
        question = (
            "Replace files?",
            f"{self.directory} already holds report-summary.csv. Studio replaces it with the report and "
            "summary of this grading.",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")) as choose,
            patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask,
        ):
            panel.export_button.click()
        self.assertEqual(
            choose.call_args.kwargs["options"], QFileDialog.Option.DontConfirmOverwrite
        )
        self.assertEqual(ask.call_args.args, (panel, *question))
        self.assertFalse(target.exists())
        self.assertEqual(summary.read_text(encoding="utf-8"), "the teacher's notes")
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Yes),
        ):
            panel.export_button.click()
        self.assertEqual(
            summary.read_bytes(), (self.root / "cli" / "report-summary.csv").read_bytes()
        )


class FormTests(PanelTestCase):
    def test_controls_have_the_names_screen_readers_announce(self):
        panel = self.panel()
        panel.add_parameter()
        panel.add_tolerance()
        names = {
            widget.accessibleName()
            for kind in (QLineEdit, QComboBox, QCheckBox, QAbstractItemView)
            for widget in panel.findChildren(kind)
        }
        self.assertLessEqual(
            {
                "Assignment title",
                "Deliverable: Aerodynamics experiment",
                "Seed",
                "Parameter 1 path",
                "Parameter 1 low",
                "Parameter 1 high",
                "Parameter 1 step",
                "Tolerance 1 quantity",
                "Tolerance 1 absolute",
                "Students",
                "Grading summary",
                "Checks",
            },
            names,
        )
        self.assertEqual(
            [box.text() for box in panel.deliverable_boxes.values()],
            [
                "Study bundle (.zip)",
                "Prediction record (.json)",
                "Reconciliation bundle (.zip)",
                "Aerodynamics experiment (.aero)",
            ],
        )
        self.assertEqual(
            [
                widget.text()
                for widget in (
                    panel.new_button,
                    panel.open_button,
                    panel.save_button,
                    panel.save_as_button,
                    panel.aircraft_button,
                    panel.roster_button,
                    panel.assign_button,
                    panel.grade_button,
                    panel.stop_button,
                    panel.export_button,
                )
            ],
            [
                "New assignment",
                "Open assignment…",
                "Save assignment",
                "Save as…",
                "Choose aircraft…",
                "Import roster…",
                "Assign to folder…",
                "Grade submissions…",
                "Stop grading",
                "Export report…",
            ],
        )
        # Nothing to assign, grade or export yet, and each disabled control says why
        for widget, reason in (
            (panel.assign_button, "Choose the base aircraft."),
            (panel.grade_button, "Choose the base aircraft."),
            (panel.stop_button, "Nothing is being graded."),
            (panel.export_button, "Grade a folder of submissions first."),
        ):
            self.assertFalse(widget.isEnabled())
            self.assertEqual(widget.toolTip(), reason)

    def test_a_filled_in_form_saves_an_assignment_that_the_command_line_uses(self):
        panel = self.panel()
        aircraft = self.aircraft()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(aircraft), "")):
            panel.aircraft_button.click()
        panel.title_field.setText("Battery reserve")
        panel.seed_field.setText("reserve-2026")
        first = panel.add_parameter("scenario.ambient_c", "10", "40", "0.5")
        second = panel.add_parameter("components.battery-01.capacity_wh", "150", "240", "5")
        self.assertEqual((first.unit.text(), second.unit.text()), ("°C", "Wh"))
        panel.deliverable_boxes["prediction"].setChecked(True)
        panel.add_tolerance("peak_temp_c", "0.001")
        self.assertTrue(panel.unsaved)
        target = self.directory / "assignments" / "reserve.json"
        target.parent.mkdir()
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            panel.save_button.click()
        self.assertEqual(
            json.loads(target.read_text(encoding="utf-8")),
            {
                "format": grader.FORMAT,
                "title": "Battery reserve",
                "aircraft": "../aircraft/survey-generator-outage.json",
                "seed": "reserve-2026",
                "parameters": [
                    {
                        "path": "scenario.ambient_c",
                        "low": 10,
                        "high": 40,
                        "step": 0.5,
                        "unit": "°C",
                    },
                    {
                        "path": "components.battery-01.capacity_wh",
                        "low": 150,
                        "high": 240,
                        "step": 5,
                        "unit": "Wh",
                    },
                ],
                "deliverables": ["prediction"],
                "tolerances": {"peak_temp_c": {"absolute": 0.001, "unit": "°C"}},
            },
        )
        self.assertFalse(panel.unsaved)
        self.assertIn("reserve.json", panel.file_note.text())
        roster = self.directory / "roster.csv"
        write_roster(roster, "ada", "bo")
        self.assertTrue(panel.import_roster(roster))
        command_line("assign", target, roster, self.directory / "cli")
        self.assertTrue(panel.assign_to(self.directory / "panel"))
        for name in ("ada.json", "bo.json", "assignment.csv"):
            self.assertEqual(
                (self.directory / "panel" / name).read_bytes(),
                (self.directory / "cli" / name).read_bytes(),
                name,
            )

    def test_the_form_shows_the_graders_refusal_and_cannot_be_saved_until_it_is_put_right(self):
        panel = self.panel()
        aircraft = self.aircraft()
        self.assertTrue(panel.set_aircraft(aircraft))
        panel.title_field.setText("Outage")
        panel.seed_field.setText("7")
        row = panel.add_parameter("scenario.fault_min", "5", "30", "1")
        panel.deliverable_boxes["study"].setChecked(True)
        self.assertTrue(panel.save_button.isEnabled())
        self.assertTrue(panel.assignment_note.text().startswith("Ready: 1 parameter"))
        where = aircraft.parent / "assignment.json"
        for typed, reason in (
            ("4000", "'high' is outside what the aircraft accepts"),
            ("ten", "'high' must be a finite number"),
        ):
            with self.subTest(high=typed):
                row.high.setText(typed)
                with self.assertRaises(ValueError) as refusal:  # the grader's own words
                    grader.parse_assignment(panel.form_data(where), where)
                self.assertIn(reason, str(refusal.exception))
                self.assertEqual(
                    panel.assignment_note.text(),
                    f"Studio cannot save this assignment yet. {refusal.exception}",
                )
                self.assertFalse(panel.save_button.isEnabled())
                self.assertIn(str(refusal.exception), panel.save_button.toolTip())
                self.assertIn(str(refusal.exception), panel.assign_button.toolTip())
        row.high.setText("30")
        self.assertTrue(panel.save_button.isEnabled())

    def test_a_whole_number_too_large_for_a_float_is_refused_in_the_form(self):
        panel = self.panel()
        self.assertTrue(panel.set_aircraft(self.aircraft()))
        panel.title_field.setText("Outage")
        panel.seed_field.setText("7")
        row = panel.add_parameter("scenario.fault_min", "5", "30", "1")
        panel.deliverable_boxes["study"].setChecked(True)
        row.high.setText("9" * 400)
        self.assertEqual(
            panel.assignment_note.text(),
            "Studio cannot save this assignment yet. Parameter 1 (scenario.fault_min): 'high' must be "
            "a finite number.",
        )
        self.assertFalse(panel.save_button.isEnabled())

    def test_a_number_that_may_have_a_thousands_separator_is_asked_about(self):
        panel = self.panel()
        self.assertTrue(panel.set_aircraft(self.aircraft()))
        panel.title_field.setText("Outage")
        panel.seed_field.setText("7")
        row = panel.add_parameter("scenario.fault_min", "5", "30", "0.5")
        tolerance = panel.add_tolerance("peak_temp_c", "0.1")
        panel.deliverable_boxes["study"].setChecked(True)
        english, german = QLocale("en_US"), QLocale("de_DE")
        for place, typed, meant in (
            (english, "1,500", "1500 or 1.5"),
            (german, "1.500", "1500 or 1,5"),
            (english, "1,500e-3", "1500e-3 or 1.5e-3"),
            (german, "1.500E+03", "1500E+03 or 1,5E+03"),
        ):
            panel.setLocale(place)
            for field, name in (
                (row.high, "Parameter 1 high"),
                (tolerance.absolute, "Tolerance 1 absolute"),
            ):
                before = field.text()
                field.setText(typed)
                with self.subTest(typed, field=name):
                    reason = (
                        f"{name}: {typed} can mean {meant}. Write it without a thousands separator."
                    )
                    self.assertEqual(
                        panel.assignment_note.text(),
                        f"Studio cannot save this assignment yet. {reason}",
                    )
                    self.assertFalse(panel.save_button.isEnabled())
                    self.assertIn(reason, panel.save_button.toolTip())
                field.setText(before)
                self.assertTrue(panel.save_button.isEnabled(), panel.assignment_note.text())
            for typed, value in (
                ("12", 12),
                ("0.5", 0.5),
                ("0,5", 0.5),
                ("1,234.5" if place is english else "1.234,5", 1234.5),
                ("1.5e-3", 0.0015),
                ("1,5e-3", 0.0015),
                ("12,5,5", "12,5,5"),
                ("9" * 5000, "9" * 5000),  # more digits than Python converts
            ):
                row.step.setText(typed)
                with self.subTest(typed[:20], place=place.name()):
                    (parameter,) = panel.form_data()["parameters"]
                    self.assertEqual(
                        (parameter["step"], type(parameter["step"])), (value, type(value))
                    )
            row.step.setText("0.5")

    def test_an_opened_number_reads_back_whatever_the_decimal_mark(self):
        spec = copied_spec(self.directory / "spec")
        original = json.loads(spec.read_text(encoding="utf-8"))
        original["parameters"][0] |= {"low": 1.125, "high": 32.125, "step": 0.5}
        original["tolerances"]["peak_temp_c"]["absolute"] = 1.5e-05
        spec.write_text(json.dumps(original), encoding="utf-8")
        for place, shown in ((QLocale("en_US"), "32.125"), (QLocale("de_DE"), "32,125")):
            panel = self.panel()
            panel.setLocale(place)
            with self.subTest(place.name()):
                self.assertTrue(panel.open_assignment(spec))
                self.assertEqual(panel.parameter_rows[0].high.text(), shown)
                self.assertEqual(panel.form_data(), original)
                self.assertFalse(panel.unsaved)
                self.assertTrue(panel.save_button.isEnabled(), panel.assignment_note.text())

    def test_an_existing_assignment_opens_in_the_form_and_saves_as_it_was(self):
        spec = copied_spec(self.directory / "spec")
        original = json.loads(spec.read_text(encoding="utf-8"))
        panel = self.panel()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(spec), "")):
            panel.open_button.click()
        self.assertEqual(panel.title_field.text(), original["title"])
        self.assertEqual(panel.seed_field.text(), original["seed"])
        self.assertEqual(
            [
                (
                    row.path.currentData(),
                    row.low.text(),
                    row.high.text(),
                    row.step.text(),
                    row.unit.text(),
                )
                for row in panel.parameter_rows
            ],
            [
                ("scenario.ambient_c", "10", "40", "0.5", "°C"),
                ("scenario.fault_min", "5", "30", "1", "min"),
            ],
        )
        self.assertEqual(
            [kind for kind, box in panel.deliverable_boxes.items() if box.isChecked()],
            ["study", "prediction"],
        )
        self.assertEqual(
            [
                (row.quantity.currentData(), row.absolute.text(), row.unit.text())
                for row in panel.tolerance_rows
            ],
            [
                (name, str(entry["absolute"]), entry["unit"])
                for name, entry in original["tolerances"].items()
            ],
        )
        self.assertEqual(panel.form_data(), original)
        self.assertFalse(panel.unsaved)
        self.assertTrue(panel.save_assignment())  # over the file it came from, without asking where
        self.assertEqual(spec.read_bytes(), SPEC.read_bytes())

    def test_an_assignment_the_grader_refuses_opens_with_its_reason_to_be_put_right(self):
        folder = self.directory / "spec"
        folder.mkdir()
        spec = Path(shutil.copy(SPEC, folder))  # its aircraft is not beside it
        with self.assertRaises(ValueError) as refusal:
            grader.load_assignment(spec)
        panel = self.panel()
        with Warnings() as warnings:
            self.assertTrue(panel.open_assignment(spec))
        self.assertEqual(len(warnings.shown), 1)
        self.assertEqual(warnings.shown[0][0], box_title("Assignment needs changes"))
        self.assertIn(str(refusal.exception), warnings.shown[0][1])
        self.assertEqual(
            panel.title_field.text(), "Generator outage: bay temperature and battery reserve"
        )
        self.assertEqual(len(panel.parameter_rows), 2)
        self.assertFalse(panel.save_button.isEnabled())
        self.assertIn(str(refusal.exception), panel.assignment_note.text())
        # Whatever the reason names is in sight.
        self.assertTrue(panel.parameters_row.is_open() and panel.tolerances_row.is_open())
        self.assertTrue(panel.set_aircraft(self.aircraft()))
        self.assertTrue(panel.save_button.isEnabled())
        self.assertTrue(panel.save_assignment())
        self.assertEqual(
            grader.read_assignment_data(spec)["aircraft"],
            "../aircraft/survey-generator-outage.json",
        )

    def test_a_file_that_is_not_an_assignment_is_not_opened(self):
        panel = self.panel()
        panel.title_field.setText("Kept")
        with (
            Warnings() as warnings,
            patch.object(QMessageBox, "question", return_value=QMessageBox.Discard),
        ):
            self.assertFalse(panel.open_assignment(AIRCRAFT))
        self.assertEqual(warnings.shown[0][0], box_title("Open failed"))
        self.assertIn(grader.FORMAT, warnings.shown[0][1])
        self.assertEqual(panel.title_field.text(), "Kept")

    def test_the_assignment_is_not_saved_over_its_aircraft(self):
        panel = self.panel()
        aircraft = self.aircraft()
        before = aircraft.read_bytes()
        self.assertTrue(panel.set_aircraft(aircraft))
        panel.title_field.setText("Outage")
        panel.seed_field.setText("7")
        panel.add_parameter("scenario.fault_min", "5", "30", "1")
        panel.deliverable_boxes["study"].setChecked(True)
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(aircraft), "")),
            Warnings() as warnings,
        ):
            self.assertFalse(panel.save_assignment(choose=True))
        self.assertEqual(warnings.shown[0][0], box_title("Save failed"))
        self.assertEqual(aircraft.read_bytes(), before)


class PageTests(PanelTestCase):
    """Three steps, each with its next button in green, that show what there is to do and to see."""

    RESULTS = ("summary_note", "summary_table", "checks_caption", "checks_table", "legend_row")

    def green(self, card):
        buttons = card.findChildren(QPushButton)
        return [b.text() for b in buttons if offered(b) and b.property("role") == "primary"]

    def test_a_new_workspace_shows_only_what_can_be_done_yet(self):
        panel = self.panel()
        titles = [panel.steps.bar.tabText(i) for i in range(panel.steps.bar.count())]
        self.assertEqual(titles, ["Assignment", "Students", "Grading"])
        self.assertEqual(panel.steps.current(), "Assignment")
        waiting = ("new_button", "save_as_button", "file_note", "experiment_note", "assign_button")
        waiting += ("assign_problem", "students_table", "stop_button", "export_button")
        for name in (*waiting, *self.RESULTS):
            self.assertFalse(offered(getattr(panel, name)), name)
        self.assertEqual(
            panel.assignment_note.text(),
            "Studio cannot save this assignment yet. Choose the base aircraft.",
        )
        self.assertEqual(
            panel.grade_problem.text(),
            "Finish the assignment first. Choose the base aircraft.",
        )
        self.assertEqual(self.green(panel.students_card), ["Import roster…"])
        self.assertEqual(self.green(panel.grading_card), ["Grade submissions…"])
        self.assertEqual(
            (panel.parameters_row.hint.text(), panel.tolerances_row.hint.text()),
            (
                "none: every student gets the same aircraft",
                "none: results must match to rounding",
            ),
        )
        panel.title_field.setText("Outage")  # now there is something to start again from
        self.assertTrue(offered(panel.new_button))
        panel.deliverable_boxes["aero"].setChecked(True)
        self.assertTrue(offered(panel.experiment_note))

    def test_each_step_leads_to_the_next_one(self):
        panel = self.panel()
        self.assertTrue(panel.open_assignment(copied_spec(self.directory / "spec")))
        self.assertEqual(panel.file_note.text(), "assignment-outage.json")
        self.assertIn(str(self.directory), panel.file_note.toolTip())
        self.assertTrue(offered(panel.file_note) and offered(panel.save_as_button))
        ready = "Ready: 2 parameters for each student, and a study bundle and a prediction record to hand in."
        self.assertEqual(panel.assignment_note.text(), f"{ready} It is saved. Go on to Students.")
        self.assertEqual(panel.parameters_row.hint.text(), "2 values drawn for each student")
        self.assertEqual(
            panel.tolerances_row.hint.text(), f"for {len(panel.tolerance_rows)} quantities"
        )
        self.assertFalse(panel.parameters_row.is_open() or panel.tolerances_row.is_open())
        self.assertEqual(panel.grade_problem.text(), "Import a roster under Students first.")

        panel.title_field.setText("Renamed")
        self.assertEqual(
            panel.file_note.text(),
            "assignment-outage.json (changed since it was saved or opened)",
        )
        self.assertEqual(panel.assignment_note.text(), f"{ready} Save it, then go on to Students.")

        write_roster(self.directory / "roster.csv", "ada")
        self.assertTrue(panel.import_roster(self.directory / "roster.csv"))
        self.assertEqual(self.green(panel.students_card), ["Assign to folder…"])
        self.assertTrue(offered(panel.students_table))
        self.assertFalse(offered(panel.assign_problem) or offered(panel.grade_problem))

        panel.title_field.clear()  # an assignment that cannot be used says so on every step
        reason = panel.assignment_note.text().split("yet. ", 1)[1]
        for note in (panel.assign_problem, panel.grade_problem):
            self.assertTrue(offered(note))
            self.assertEqual(note.text(), f"Finish the assignment first. {reason}")

    def test_results_appear_with_what_their_words_mean(self):
        spec, roster, folder = class_set(self.directory)
        panel = self.opened(spec, roster)
        self.graded(panel, folder)
        for name in (*self.RESULTS, "export_button", "grade_button"):
            self.assertTrue(offered(getattr(panel, name)), name)
        self.assertFalse(offered(panel.stop_button))
        self.assertEqual(
            panel.progress_note.text(), f"Graded {folder} with {spec.name} and roster.csv."
        )
        self.assertTrue(panel.import_roster(roster))  # the results were of the roster before it
        for name in (*self.RESULTS, "export_button"):
            self.assertFalse(offered(getattr(panel, name)), name)
        self.assertIn("were cleared because the roster changed", panel.progress_note.text())


class RosterTests(PanelTestCase):
    def test_an_imported_roster_lists_each_student_with_their_values(self):
        roster = self.directory / "roster.csv"
        write_roster(roster, "ada", "bo", "cy")
        panel = self.panel()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(roster), "")):
            panel.roster_button.click()
        self.assertEqual(panel.students_table.model().rows, [["ada"], ["bo"], ["cy"]])
        self.assertIn("3 students", panel.roster_note.text())
        self.assertTrue(panel.open_assignment(copied_spec(self.directory / "spec")))
        self.assertEqual(
            panel.students_table.model().headers,
            ["student_id", "scenario.ambient_c (°C)", "scenario.fault_min (min)"],
        )
        # The values that docs/grader.md gives for this assignment and roster
        self.assertEqual(
            panel.students_table.model().rows,
            [["ada", "37.0", "20.0"], ["bo", "35.0", "23.0"], ["cy", "35.5", "11.0"]],
        )

    def test_a_roster_the_grader_refuses_is_named_in_a_warning(self):
        roster = self.directory / "roster.csv"
        write_roster(roster, "ada", "ADA")
        with self.assertRaises(ValueError) as refusal:
            grader.read_roster(roster)
        panel = self.panel()
        with Warnings() as warnings:
            self.assertFalse(panel.import_roster(roster))
        self.assertEqual(
            warnings.shown,
            [
                (
                    box_title("Roster not imported"),
                    f"roster.csv could not be imported. {refusal.exception}",
                    Qt.TextFormat.PlainText,
                )
            ],
        )
        self.assertEqual(panel.students_table.model().rows, [])

    def test_assigning_an_unsaved_assignment_saves_it_first_if_asked(self):
        spec = copied_spec(self.directory / "spec")
        roster = self.directory / "roster.csv"
        write_roster(roster, "ada")
        panel = self.opened(spec, roster)
        panel.title_field.setText("Renamed")
        target = self.directory / "assigned"
        question = (
            "Unsaved assignment",
            "Save the assignment first? Studio assigns from the saved file, as the command line does.",
            QMessageBox.Save | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(panel.assign_to(target))
        self.assertEqual(ask.call_args.args, (panel, *question))
        self.assertFalse(target.exists())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save):
            self.assertTrue(panel.assign_to(target))
        self.assertEqual(grader.load_assignment(spec).title, "Renamed")
        self.assertTrue((target / "ada.json").exists())

    def test_an_assignment_changed_outside_studio_is_not_used(self):
        spec = copied_spec(self.directory / "spec")
        roster = self.directory / "roster.csv"
        write_roster(roster, "ada")
        panel = self.opened(spec, roster)
        data = json.loads(spec.read_text(encoding="utf-8"))
        data["seed"] = "changed"
        spec.write_text(json.dumps(data), encoding="utf-8")
        with Warnings() as warnings:
            self.assertFalse(panel.assign_to(self.directory / "assigned"))
        self.assertEqual(warnings.shown[0][0], box_title("Assign failed"))
        self.assertIn("has changed since Studio opened or saved it", warnings.shown[0][1])
        self.assertFalse((self.directory / "assigned").exists())


class GradingTests(PanelTestCase):
    def test_grading_runs_in_a_worker_and_stop_grading_stops_before_the_next_file(self):
        spec, roster, folder = class_set(self.directory)
        panel = self.opened(spec, roster)
        entered, release, started = threading.Event(), threading.Event(), []
        real = grader._grade_file

        def held(assignment, student, values, entry):
            started.append(entry.name)
            if len(started) == 1:  # the first file is still being graded when grading stops
                entered.set()
                release.wait(20)
            return real(assignment, student, values, entry)

        with patch.object(grader, "_grade_file", held):
            self.assertTrue(panel.grade_folder(folder))
            self.assertTrue(entered.wait(20))
            self.app.processEvents()
            self.assertFalse(panel.grade_button.isEnabled() or offered(panel.grade_button))
            self.assertFalse(panel.assign_button.isEnabled())
            self.assertTrue(panel.stop_button.isEnabled() and offered(panel.stop_button))
            self.assertFalse(offered(panel.grade_problem))
            self.assertIn("Grading file 1 of 6: s1-prediction.json", panel.progress_note.text())
            waiting = (
                panel.new_button,
                panel.open_button,
                panel.roster_button,
                panel.assign_button,
                panel.grade_button,
                panel.export_button,
            )
            self.assertEqual(
                {(widget.isEnabled(), widget.toolTip()) for widget in waiting},
                {(False, "Grading is under way.")},
            )
            panel.stop_button.click()
            self.assertFalse(panel.stop_button.isEnabled())
            self.assertEqual(
                panel.stop_button.toolTip(), "Grading stops when this file has been graded."
            )
            release.set()
            self.assertTrue(wait_until(lambda: panel.job is None, GRADING_MS))
        self.assertEqual(started, ["s1-prediction.json"])
        self.assertIn("Grading stopped", panel.progress_note.text())
        self.assertEqual(panel.summary_table.model().rows, [])
        self.assertFalse(panel.export_button.isEnabled())
        self.assertTrue(panel.grade_button.isEnabled() and offered(panel.grade_button))
        self.assertFalse(offered(panel.stop_button) or offered(panel.summary_table))
        self.assertIn("student_id column", panel.roster_button.toolTip())
        self.assertNotIn("under way", panel.new_button.toolTip() + panel.open_button.toolTip())

    def test_grading_again_replaces_the_results(self):
        spec, roster, folder = class_set(self.directory)
        panel = self.opened(spec, roster)
        self.graded(panel, folder)
        self.assertEqual(len(panel.summary_table.model().rows), 4)
        for path in folder.iterdir():
            if path.name.startswith(("s2", "zz")):
                path.unlink()
        self.graded(panel, folder)
        self.assertEqual(
            [(row[0], row[-1]) for row in panel.summary_table.model().rows],
            [("s1", "pass"), ("s2", "missing"), ("s3", "missing")],
        )

    def test_an_unexpected_worker_error_is_logged_and_explained(self):
        spec, roster, folder = class_set(self.directory)
        panel = self.opened(spec, roster)
        with (
            patch.object(grader, "summarise", side_effect=RuntimeError("boom")),
            self.assertLogs("aerostudio.instructor_panel", "ERROR"),
        ):
            self.graded(panel, folder)
        self.assertIn("Studio could not grade", panel.progress_note.text())
        self.assertEqual(panel.summary_table.model().rows, [])


class GuideTests(PanelTestCase):
    def test_the_guide_names_each_control_as_the_workspace_labels_it(self):
        guide = (ROOT / "docs" / "grader.md").read_text(encoding="utf-8")
        heading = "## In Studio: the Instructor workspace"
        self.assertIn("(#in-studio-the-instructor-workspace)", guide)
        section = guide.split(heading, 1)[1].split("\n## ", 1)[0]
        panel = self.panel()
        for widget in (
            panel.open_button,
            panel.aircraft_button,
            panel.save_button,
            panel.roster_button,
            panel.assign_button,
            panel.grade_button,
            panel.stop_button,
            panel.export_button,
        ):
            self.assertIn(f"**{widget.text()}**", section)
        steps = [panel.steps.bar.tabText(index) for index in range(panel.steps.bar.count())]
        closed = [row.toggle.text() for row in panel.findChildren(Disclosure)]
        self.assertEqual((len(steps), len(closed)), (3, 3))
        for words in ("Title", "Base aircraft", "Seed", "Low", "High", "Step", "Deliverables"):
            self.assertIn(f"**{words}**", section)
        for words in steps + closed:
            self.assertIn(f"**{words}**", section)


class CloseTests(PanelTestCase):
    def studio(self):
        window = Studio()
        window.show()
        window.show_workspace("instructor")

        def close():
            wait_until(lambda: window.instructor.job is None, GRADING_MS)
            with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
                window.close()
            window.deleteLater()

        self.addCleanup(close)
        return window

    def test_closing_studio_asks_before_discarding_an_unsaved_assignment(self):
        window = self.studio()
        panel = window.instructor
        panel.title_field.setText("Draft")
        question = (
            "Unsaved assignment",
            "Save changes to the assignment?",
            CHOICES,
            QMessageBox.Save,
        )
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as ask:
            self.assertFalse(window.close())
        self.assertEqual(ask.call_args.args, (panel, *question))
        self.assertTrue(window.isVisible())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard) as ask:
            self.assertTrue(window.close())
        ask.assert_called_once()

    def test_closing_studio_stops_grading_before_the_next_file(self):
        spec, roster, folder = class_set(self.directory)
        window = self.studio()
        panel = window.instructor
        self.assertTrue(panel.open_assignment(spec))
        self.assertTrue(panel.import_roster(roster))
        entered, release, started = threading.Event(), threading.Event(), []
        real = grader._grade_file

        def held(assignment, student, values, entry):
            started.append(entry.name)
            if len(started) == 1:
                entered.set()
                release.wait(20)
            return real(assignment, student, values, entry)

        with patch.object(grader, "_grade_file", held):
            self.assertTrue(panel.grade_folder(folder))
            self.assertTrue(entered.wait(20))
            self.assertTrue(window.close())  # nothing unsaved, so nothing is asked
            release.set()
            QThreadPool.globalInstance().waitForDone()  # as aerostudio.__main__.main() does
        self.assertEqual(started, ["s1-prediction.json"])
        self.assertIsNone(panel.job)


if __name__ == "__main__":
    unittest.main()
