import os
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QDialog

from aerostudio import model
from aerostudio.catalogue import provenance
from aerostudio.editor import Editor
from aerostudio.library_panel import LibraryPanel


class LibraryPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.library = LibraryPanel()
        self.library.resize(690, 480)
        self.library.show()
        self.app.processEvents()

    def tearDown(self):
        self.library.close()
        self.library.deleteLater()

    def test_search_category_empty_and_reset(self):
        library = self.library
        self.assertEqual(library.parts.count(), len(model.CATALOG))
        self.assertTrue(library.reset.isHidden())  # there is nothing to reset
        library.search.setText("sCd30 sensirion")
        self.assertFalse(library.reset.isHidden())
        self.assertEqual(library.parts.count(), 1)
        self.assertEqual(library.selected_kind, "sensirion_scd30")
        library.category.setCurrentText(model.CATALOG["battery"].category)
        self.assertIsNone(library.selected_kind)
        self.assertFalse(library.install.isEnabled())
        self.assertEqual(library.fields.rowCount(), 0)
        library.reset.click()
        self.assertEqual(library.parts.count(), len(model.CATALOG))
        self.assertTrue(library.reset.isHidden())

    def test_record_selects_corresponding_field_source_and_conditions(self):
        library = self.library
        library.search.setText("victron agm 15ah")
        self.assertEqual(library.selected_kind, "victron_agm_15ah")
        record = provenance(library.selected_kind)
        self.assertIn(record.title, library.source.text())
        self.assertFalse(library.evidence.is_open())  # the sources wait in the row of every page
        library.fields.cellClicked.emit(0, 0)
        self.assertTrue(library.evidence.is_open())
        for i in range(library.fields.rowCount()):
            key = library.fields.item(i, 0).data(Qt.ItemDataRole.UserRole)
            field = record.fields[key]
            library.fields.setCurrentCell(i, 0)
            self.assertEqual(field.note, library.note.text())
            self.assertIn(field.unit, library.fields.item(i, 1).text())
            self.assertEqual(field.status.capitalize(), library.fields.item(i, 2).text())
            self.assertEqual(bool(field.url), library.note_source.isVisible())
        self.assertFalse(library.grab().isNull())

    def test_install_new_source_storage_and_preserve_rounded_readings(self):
        editor = Editor()
        project = model.default_project()
        editor.bind(project)
        changes = []
        editor.changed.connect(lambda: changes.append(True))
        self.library.install_requested.connect(editor.install_component)
        source = "victron_bluesolar_40w"
        self.library.search.setText("victron bluesolar 40w")
        self.library.install.click()
        self.assertIs(editor.current, project.components[-1])
        self.assertEqual(editor.current.kind, source)
        editor.generation.setValue(28)
        self.assertEqual(editor.current.generation_w, 28)
        self.assertEqual(model.analyze(project).supply_w, 928)
        editor.generation.setValue(model.CATALOG[source].supply_w)
        self.assertIsNone(editor.current.generation_w)
        battery = editor.install_component("victron_agm_15ah")
        editor.capacity.setValue(123)
        self.assertEqual(battery.capacity_wh, 123)
        sensor = editor.install_component("sensirion_scd30")
        sensor.mass_kg = 0.003456789
        editor.bind(project, sensor.id)
        editor.connected.setChecked(False)
        self.assertAlmostEqual(sensor.mass_kg, 0.003456789, places=10)
        self.assertTrue(changes)
        editor.deleteLater()

    def test_add_dialog_uses_library_and_cancelling_preserves_project(self):
        editor = Editor()
        editor.bind(model.default_project())
        count = len(editor.project.components)

        def choose():
            dialog = QApplication.activeModalWidget()
            browser = dialog.findChild(LibraryPanel)
            browser.search.setText("scd30")
            browser.install.click()

        QTimer.singleShot(0, choose)
        editor.add()
        self.assertEqual(editor.current.kind, "sensirion_scd30")
        self.assertEqual(len(editor.project.components), count + 1)
        with patch.object(QDialog, "exec", return_value=QDialog.DialogCode.Rejected):
            editor.add()
        self.assertEqual(len(editor.project.components), count + 1)
        editor.deleteLater()
