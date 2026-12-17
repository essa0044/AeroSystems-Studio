"""Values typed into the Configuration inspector survive Save and Close (review finding SHELL-01)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from aerostudio import model
from aerostudio.window import Studio


class UnsavedInspectorEditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.window = Studio()
        self.window.show()
        self.app.processEvents()
        self.editor = self.window.editor
        self.editor.parts.setCurrentRow(0)
        self.part = self.editor.current
        self.folder = tempfile.TemporaryDirectory()
        self.window.path = Path(self.folder.name) / "aircraft.json"

    def tearDown(self):
        with patch.object(self.window, "confirm_changes", return_value=True):
            self.window.close()
        self.window.deleteLater()
        self.app.processEvents()
        self.folder.cleanup()

    def type_without_enter(self, widget, text):
        widget.setFocus()
        widget.selectAll()
        QTest.keyClicks(widget, text)
        self.app.processEvents()

    def save_from_menu(self):
        action = next(a for a in self.window.actions() if a.text() == "Save project")
        action.trigger()
        self.app.processEvents()
        return model.load_project(self.window.path).components[0]

    def test_typed_mass_is_saved(self):
        self.type_without_enter(self.editor.mass, "12.34")
        self.assertNotEqual(self.part.mass_kg, 12.34, "the field should still be pending")
        self.assertEqual(self.save_from_menu().mass_kg, 12.34)
        self.assertFalse(self.window.dirty)

    def test_typed_station_is_saved(self):
        self.type_without_enter(self.editor.station, "4.56")
        self.assertEqual(self.save_from_menu().station_m, 4.56)

    def test_typed_name_is_saved(self):
        self.type_without_enter(self.editor.title, "Survey camera (aft)")
        self.assertEqual(self.save_from_menu().label, "Survey camera (aft)")

    def test_close_after_typing_asks_to_save(self):
        self.assertFalse(self.window.dirty)
        self.type_without_enter(self.editor.mass, "12.34")
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Cancel) as question:
            self.window.close()
        question.assert_called_once()
        self.assertTrue(self.window.isVisible())
        self.assertTrue(self.window.dirty)

    def test_close_without_typing_does_not_ask(self):
        with patch.object(QMessageBox, "question") as question:
            self.assertTrue(self.window.confirm_changes())
        question.assert_not_called()
        self.assertFalse(self.window.dirty)


if __name__ == "__main__":
    unittest.main()
