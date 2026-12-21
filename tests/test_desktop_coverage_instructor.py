"""Instructor file dialogs and recoverable errors through the assignment form."""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from aerostudio.instructor_panel import InstructorPanel
from tests.test_instructor_panel import copied_spec, write_roster
from tests.test_prediction_panel import wait_until


class InstructorBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.spec = copied_spec(self.folder / "spec")
        self.roster = self.folder / "roster.csv"
        write_roster(self.roster, "s1")
        self.panel = InstructorPanel()
        self.addCleanup(self.panel.deleteLater)
        self.addCleanup(self.panel.close)
        self.addCleanup(lambda: wait_until(lambda: self.panel.job is None))

    def test_assignment_chooser_failures_and_discarding_an_unsaved_form(self):
        p = self.panel
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            p.open_dialog()
            p.choose_aircraft()
            p.import_roster_dialog()
        self.assertIsNone(p.aircraft_path)
        self.assertIsNone(p._roster_path)
        p.export_dialog()
        self.assertFalse(p.export_report(self.folder / "report.csv"))
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.spec), "")):
            p.open_dialog()
        self.assertFalse(p.unsaved)
        self.assertEqual(p._spec_path, self.spec)
        p.title_field.setText("Changed title")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertFalse(p.new_assignment())
            self.assertFalse(p.open_assignment(self.spec))
        self.assertTrue(p.unsaved)
        self.assertEqual(p.title_field.text(), "Changed title")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.assertTrue(p.new_assignment())
        self.assertFalse(p.unsaved)
        self.assertIsNone(p._spec_path)
        self.assertEqual(p.parameter_rows, [])
        with (
            patch.object(
                QFileDialog,
                "getOpenFileName",
                return_value=(str(self.folder / "not-here.json"), ""),
            ),
            patch("aerostudio.instructor_panel.warn") as warn,
        ):
            p.choose_aircraft()
        self.assertEqual(warn.call_args.args[1], "Aircraft not used")
        self.assertIsNone(p.aircraft_path)
        # Invalid assignment still opens for correction, with the missing aircraft identified.
        bad = self.folder / "missing-aircraft.json"
        data = json.loads(self.spec.read_text(encoding="utf-8"))
        data["aircraft"] = "not-here.json"
        bad.write_text(json.dumps(data), encoding="utf-8")
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertTrue(p.open_assignment(bad))
        self.assertEqual(warn.call_args.args[1], "Assignment needs changes")
        self.assertIn("cannot be loaded", p.aircraft_note.text())
        self.assertFalse(p.save_button.isEnabled())
        with (
            patch.object(
                QFileDialog,
                "getOpenFileName",
                return_value=(str(self.spec.parent / data.get("aircraft", "not-here.json")), ""),
            ),
            patch("aerostudio.instructor_panel.warn"),
        ):
            p.choose_aircraft()
        self.assertEqual(p.aircraft_path, bad.parent / "not-here.json")

    def test_roster_changes_and_assign_grade_report_file_choices(self):
        p = self.panel
        self.assertTrue(p.open_assignment(self.spec))
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertFalse(p.assign_to(self.folder / "issued"))
        self.assertIn("Import a roster first", warn.call_args.args[-1])
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(self.roster), "")):
            p.import_roster_dialog()
        self.assertEqual(p.students, ("s1",))
        write_roster(self.roster, "s1", "s2")
        with patch.object(QFileDialog, "getExistingDirectory", return_value=""):
            p.assign_dialog()
            p.grade_dialog()
        self.assertEqual(p.students, ("s1",))
        issued = self.folder / "issued"
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(issued)):
            p.assign_dialog()
        self.assertEqual(p.students, ("s1", "s2"))
        self.assertTrue((issued / "assignment.csv").exists())
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertFalse(p.assign_to(self.roster))
        self.assertEqual(warn.call_args.args[1], "Assign failed")
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertFalse(p.grade_folder(self.folder / "missing"))
        self.assertIn("does not exist", warn.call_args.args[-1])
        submissions = self.folder / "submissions"
        submissions.mkdir()
        with patch.object(QFileDialog, "getExistingDirectory", return_value=str(submissions)):
            p.grade_dialog()
        self.assertFalse(p.grade_folder(submissions))
        self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIsNotNone(p._graded)
        target = self.folder / "report.csv"
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
            p.export_dialog()
        self.assertTrue(target.exists())
        self.assertIn("Exported report.csv", p.progress_note.text())
        p._finished(p._serial - 1, None, "retired worker")
        self.assertNotIn("retired worker", p.progress_note.text())
        with patch(
            "aerostudio.instructor_panel.grader.grade",
            side_effect=ValueError("bad submissions folder"),
        ):
            self.assertTrue(p.grade_folder(submissions))
            self.assertTrue(wait_until(lambda: p.job is None))
        self.assertIn("bad submissions folder", p.progress_note.text())

    def test_form_preserves_unreadable_values_until_they_can_be_corrected(self):
        p = self.panel
        raw = json.loads(self.spec.read_text(encoding="utf-8"))
        original = raw["parameters"][0]
        raw["parameters"][0] = dict(original, path="unknown.path", low=None)
        malformed = self.spec.parent / "needs-correction.json"
        malformed.write_text(json.dumps(raw), encoding="utf-8")
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertTrue(p.open_assignment(malformed))
        self.assertEqual(warn.call_args.args[1], "Assignment needs changes")
        row = p.parameter_rows[0]
        self.assertEqual(row.chosen, "unknown.path")
        self.assertEqual(row.low.text(), "")
        self.assertFalse(p.save_button.isEnabled())
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.assertTrue(p.open_assignment(self.spec))
        item = p.tolerance_rows[0]
        duplicate = p.add_tolerance(item.chosen, item.absolute.text())
        self.assertIn("Two tolerances name", p.assignment_note.text())
        p.remove_tolerance(duplicate)
        self.assertTrue(p.save_button.isEnabled())
        with patch(
            "aerostudio.instructor_panel.grader.aircraft_reference",
            side_effect=ValueError("another drive"),
        ):
            self.assertEqual(
                p.form_data(self.folder / "other.json")["aircraft"], str(p.aircraft_path)
            )
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            self.assertFalse(p.save_assignment(choose=True))
        self.assertFalse(p.unsaved)
        with patch("aerostudio.instructor_panel.warn") as warn:
            self.assertFalse(p.grade_folder(self.folder))
        self.assertIn("Import a roster first", warn.call_args.args[-1])

    def test_stop_work_accepts_a_worker_whose_cpp_object_has_already_been_deleted(self):
        from PySide6.QtCore import QThreadPool
        from aerostudio.instructor_panel import _Job
        from aerostudio import grader

        p = self.panel
        job = _Job(p._serial, grader.load_assignment(self.spec), ("s1",), self.folder)
        p.job = job
        with patch.object(QThreadPool, "tryTake", side_effect=RuntimeError("already deleted")):
            p.stop_work()
        self.assertIsNone(p.job)
        self.assertTrue(job.stop.is_set())
        self.assertTrue(job.cancelled.is_set())
