"""Studio's own unsaved-changes, project-name and file-error dialogs (review finding SHELL-11).

The tests answer QMessageBox, QInputDialog and QFileDialog, never confirm_changes, so that each one runs
the window's real confirm, ask-name, New, Rename, Open, Save and close code.
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox, QPushButton

from aerostudio import model, resources
from aerostudio.guides import ROOT
from aerostudio.window import PROJECT_FILTER, Studio


# Qt keeps no title on a macOS message box: QMessageBox::setWindowTitle() does nothing there, as macOS alerts
# have none. Elsewhere the title must be the one Studio sets.
def box_title(title):
    return "" if sys.platform == "darwin" else title


EXAMPLE = ROOT / "examples" / "two-bus-survey.json"
CHOICES = QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel
# A refused project name gets the message a project file with that name gets (review finding SC-07).
LENGTH_RULE = "Project name must contain 1–160 characters."
CONTROL_RULE = "Project name contains a control character."


class ProjectDialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        # An unanswered modal dialog would wait for a click forever, so any dialog a test does not
        # answer raises instead.
        for owner, name in (
            (QMessageBox, "question"),
            (QMessageBox, "warning"),
            (QMessageBox, "exec"),
            (QInputDialog, "getText"),
            (QFileDialog, "getOpenFileName"),
            (QFileDialog, "getSaveFileName"),
        ):
            unexpected = AssertionError(f"unexpected {owner.__name__}.{name}")
            self.enterContext(patch.object(owner, name, side_effect=unexpected))
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.window = Studio()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def menu(self, text):
        action = next(a for a in self.window.actions() if a.text() == text)
        action.trigger()
        self.app.processEvents()

    def edit_mass(self, kg=12.34):
        """Change the first installation's mass in the Configuration inspector."""
        editor = self.window.editor
        editor.parts.setCurrentRow(0)
        editor.mass.setValue(kg)
        self.assertTrue(self.window.dirty)
        return editor.current

    def answer_warnings(self):
        """Answer each warning box for the rest of the test with OK, and list its title and text."""
        shown = []

        def answer(box):
            shown.append((box.windowTitle(), box.text()))
            return QMessageBox.Ok

        self.enterContext(patch.object(QMessageBox, "exec", answer))
        return shown

    def test_save_answer_saves_before_starting_a_new_project(self):
        path = self.folder / "aircraft.json"
        self.window.path = path
        part = self.edit_mass()
        with (
            patch.object(QInputDialog, "getText", return_value=("Glider", True)) as ask,
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as question,
        ):
            self.menu("New project…")
        ask.assert_called_once_with(
            self.window, "New project", "Project name", text="Survey aircraft"
        )
        question.assert_called_once_with(
            self.window,
            "Unsaved project",
            "Save changes to this project?",
            CHOICES,
            QMessageBox.Save,
        )
        saved = next(p for p in model.load_project(path).components if p.id == part.id)
        self.assertEqual(saved.mass_kg, 12.34)
        self.assertEqual(self.window.project.name, "Glider")
        self.assertIsNone(self.window.path)
        self.assertTrue(self.window.dirty, "the new project has not been saved")

    def test_discard_answer_opens_another_project_without_saving(self):
        path = self.folder / "aircraft.json"
        self.window.path = path
        self.edit_mass()
        self.window.show_workspace("home")
        open_button = next(
            b for b in self.window.home.findChildren(QPushButton) if b.text() == "Open project…"
        )
        with (
            patch.object(
                QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), PROJECT_FILTER)
            ) as choose,
            patch.object(QMessageBox, "question", return_value=QMessageBox.Discard) as question,
        ):
            open_button.click()
        choose.assert_called_once_with(self.window, "Open aircraft project", "", PROJECT_FILTER)
        question.assert_called_once()
        self.assertFalse(path.exists())
        self.assertEqual(self.window.path, EXAMPLE)
        self.assertEqual(self.window.project.name, "Two-bus survey aircraft")
        self.assertFalse(self.window.dirty)

    def test_cancel_answer_keeps_the_unsaved_project(self):
        project = self.window.project
        self.edit_mass()
        with (
            patch.object(QInputDialog, "getText", return_value=("Glider", True)),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as question,
        ):
            self.menu("New project…")
        question.assert_called_once()
        self.assertIs(self.window.project, project)
        self.assertTrue(self.window.dirty)
        self.assertTrue(self.window.windowTitle().startswith("*Survey aircraft"))

    def test_close_is_ignored_on_cancel_and_accepted_on_discard(self):
        self.edit_mass()
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel):
            self.assertFalse(self.window.close())
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.dirty)
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.assertTrue(self.window.close())
        self.assertFalse(self.window.isVisible())

    def test_close_with_save_answer_asks_where_to_save_a_new_project(self):
        path = self.folder / "aircraft.json"
        part = self.edit_mass()
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
            patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as choose,
        ):
            self.assertFalse(self.window.close(), "cancelling the file dialog cancels the close")
        choose.assert_called_once_with(
            self.window, "Save aircraft project", "aircraft.json", PROJECT_FILTER
        )
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.dirty)
        self.assertIsNone(self.window.path)
        with (
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save),
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), PROJECT_FILTER)),
        ):
            self.assertTrue(self.window.close())
        saved = next(p for p in model.load_project(path).components if p.id == part.id)
        self.assertEqual(saved.mass_kg, 12.34)

    def test_new_project_takes_the_typed_name(self):
        with (
            patch.object(QInputDialog, "getText", return_value=("  Glider trainer  ", True)),
            patch.object(QMessageBox, "question") as question,
        ):
            self.menu("New project…")
        question.assert_not_called()  # there were no changes to save
        self.assertEqual(self.window.project.name, "Glider trainer")
        self.assertIsNone(self.window.path)
        self.assertTrue(self.window.dirty)
        self.assertTrue(self.window.windowTitle().startswith("*Glider trainer — "))
        self.assertEqual(self.window.current_workspace.key, "configuration")

    def test_rename_takes_the_typed_name(self):
        with patch.object(QInputDialog, "getText", return_value=("Survey aircraft", True)) as ask:
            self.menu("Rename project…")
        ask.assert_called_once_with(
            self.window, "Rename project", "Project name", text="Survey aircraft"
        )
        self.assertFalse(self.window.dirty, "the same name is not a change")
        longest = "Camera ship " + "x" * 148
        with patch.object(QInputDialog, "getText", return_value=(longest, True)):
            self.menu("Rename project…")
        self.assertEqual(self.window.project.name, longest)
        self.assertTrue(self.window.dirty)
        self.assertTrue(self.window.windowTitle().startswith(f"*{longest} — "))
        self.assertIn(longest, self.window.statusBar().currentMessage())
        self.assertIn("Unsaved changes", self.window.statusBar().currentMessage())

    def test_cancelled_or_invalid_names_change_nothing(self):
        for action, title in (
            ("New project…", "New project"),
            ("Rename project…", "Rename project"),
        ):
            for answer, message in (
                (("Glider", False), None),
                (("   ", True), LENGTH_RULE),
                (("x" * 161, True), LENGTH_RULE),
                (("Tab\tname", True), CONTROL_RULE),
                (("Zero​width", True), CONTROL_RULE),
            ):
                with self.subTest(action=action, answer=answer):
                    project = self.window.project
                    with (
                        patch.object(QInputDialog, "getText", return_value=answer),
                        patch.object(QMessageBox, "warning") as warning,
                        patch.object(QMessageBox, "question") as question,
                    ):
                        self.menu(action)
                    if message:
                        warning.assert_called_once_with(self.window, title, message)
                    else:
                        warning.assert_not_called()
                    question.assert_not_called()
                    self.assertIs(self.window.project, project)
                    self.assertEqual(project.name, "Survey aircraft")
                    self.assertFalse(self.window.dirty)

    def test_names_that_a_project_file_accepts_are_taken(self):
        """A name may contain a non-breaking space, as a name in a project file may (review finding SC-07)."""
        for action, name in (
            ("New project…", "Glider trainer"),
            ("Rename project…", "Survey aircraft 2"),
        ):
            with self.subTest(action=action):
                with patch.object(QInputDialog, "getText", return_value=(name, True)):
                    self.menu(action)
                self.assertEqual(self.window.project.name, name)
                model.validate(self.window.project)

    def test_open_failure_is_shown_and_keeps_unsaved_work(self):
        broken = self.folder / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        missing = self.folder / "missing.json"
        project = self.window.project
        part = self.edit_mass()
        shown = self.answer_warnings()
        for path, reason in (
            (broken, "Project file must contain valid UTF-8 JSON."),
            (missing, "missing.json"),
        ):
            with self.subTest(file=path.name):
                shown.clear()
                with (
                    patch.object(
                        QMessageBox, "question", return_value=QMessageBox.Discard
                    ) as question,
                    patch.object(
                        QFileDialog, "getOpenFileName", return_value=(str(path), PROJECT_FILTER)
                    ),
                ):
                    self.menu("Open project…")
                self.assertEqual(len(shown), 1, shown)
                self.assertEqual(shown[0][0], box_title("Open failed"))
                self.assertIn(reason, shown[0][1])
                # Studio asks before it reads the file; discarding takes effect only when another project opens
                question.assert_called_once()
                self.assertIs(self.window.project, project)
                self.assertEqual(part.mass_kg, 12.34)
                self.assertTrue(self.window.dirty)
                self.assertIsNone(self.window.path)

    def test_saving_over_the_chosen_file_in_the_prompt_opens_the_saved_contents(self):
        # Studio asks about unsaved changes before it reads the chosen file, so a save over that file counts
        path = self.folder / "aircraft.json"
        model.save_project(self.window.project, path)
        self.window.path = path
        part = self.edit_mass()
        project = self.window.project
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), PROJECT_FILTER)),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Save) as question,
        ):
            self.menu("Open project…")
        question.assert_called_once()
        self.assertIsNot(self.window.project, project)  # the file was read again after the save
        self.assertEqual(self.window.path, path)
        self.assertFalse(self.window.dirty)
        opened = next(item for item in self.window.project.components if item.id == part.id)
        self.assertEqual(opened.mass_kg, 12.34)

    def test_cancel_in_the_prompt_reads_nothing(self):
        path = self.folder / "aircraft.json"
        self.window.path = path
        project, part = self.window.project, self.edit_mass()
        with (
            patch.object(
                QFileDialog, "getOpenFileName", return_value=(str(EXAMPLE), PROJECT_FILTER)
            ),
            patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as question,
            patch.object(model, "load_project", wraps=model.load_project) as load,
        ):
            self.menu("Open project…")
        question.assert_called_once()
        load.assert_not_called()
        self.assertIs(self.window.project, project)
        self.assertEqual(part.mass_kg, 12.34)
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.path, path)
        self.assertFalse(path.exists())

    def test_an_example_this_copy_leaves_out_is_reported_and_changes_nothing(self):
        # The cold-battery case reads its example through aerostudio.resources (review finding SHELL-08)
        project = self.window.project
        self.window.show_workspace("home")
        shown = self.answer_warnings()
        missing = resources.NotInstalled("examples/battery-temperature-bench.json")
        with patch.object(resources, "path", side_effect=missing) as find:
            self.window.start_experiment("cold")
        find.assert_called_once_with("examples/battery-temperature-bench.json")
        self.assertEqual(
            shown,
            [
                (
                    box_title("Open failed"),
                    "examples/battery-temperature-bench.json is not "
                    "installed with this copy of AeroSystems Studio.",
                )
            ],
        )
        self.assertIs(self.window.project, project)
        self.assertEqual(self.window.current_workspace.key, "home")
        self.assertFalse(self.window.dirty)

    def test_save_failure_is_shown_and_the_project_stays_modified(self):
        removed = self.folder / "removed folder"
        target = removed / "aircraft.json"
        self.window.path = target
        self.edit_mass()
        shown = self.answer_warnings()
        self.menu("Save project")
        self.assertEqual(len(shown), 1, shown)
        self.assertEqual(shown[0][0], box_title("Save failed"))
        self.assertIn("removed folder", shown[0][1])
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.path, target)
        self.assertTrue(self.window.windowTitle().startswith("*"))
        # Closing with the Save answer meets the same failure, reports it and keeps the window open.
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Save):
            self.assertFalse(self.window.close())
        self.assertEqual([title for title, _ in shown], [box_title("Save failed")] * 2)
        self.assertTrue(self.window.isVisible())
        self.assertFalse(removed.exists())

    def test_cancelled_save_as_keeps_the_current_file(self):
        path = self.folder / "aircraft.json"
        self.window.path = path
        self.edit_mass()
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")) as choose:
            self.menu("Save project as…")
        choose.assert_called_once_with(
            self.window, "Save aircraft project", str(path), PROJECT_FILTER
        )
        self.assertFalse(path.exists())
        self.assertTrue(self.window.dirty)
        self.assertEqual(self.window.path, path)


if __name__ == "__main__":
    unittest.main()
