import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAction
from PySide6.QtWidgets import QApplication, QDialog

from aerostudio import measured_data, model
from aerostudio.quarc_import import inspect_quarc_mat4
from aerostudio.vdas_import import inspect_vdas_series
from aerostudio.vendor_import_dialog import MENU_LABEL, MeasuredDataReview, QuarcChannelDialog
from aerostudio.window import Studio
from tests.test_quarc_import import mat4
from tests.test_vdas_import import xlsx


class VendorImportDesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.studio = Studio()
        self.studio.show()
        self.app.processEvents()
        self.action = next(
            action for action in self.studio.findChildren(QAction) if action.text() == MENU_LABEL
        )
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.folder = Path(self.directory.name)
        self.addCleanup(self.studio.deleteLater)
        self.addCleanup(self.studio.close)

    def test_quarc_mapping_validates_then_previews_and_saves_json_without_mutating_project(self):
        raw = mat4(((0, 0, 1, 0), (0.25, 0.1, 1.2, 0.02)))
        original = self.folder / "hardware.mat"
        original.write_bytes(raw)
        saved = self.folder / "converted.json"
        project = model.project_data(self.studio.project)
        self.assertEqual(inspect_quarc_mat4(raw, original.name), ("trial", 4, 2))

        def fill(mapping):
            table = mapping.channel_table
            table.item(0, 0).setText("Encoder angle")
            mapping.accept()
            self.assertIn("Row 2", mapping.error.text())
            self.assertIsNone(mapping.dataset)
            table.cellWidget(0, 1).setCurrentText("rad")
            table.cellWidget(0, 2).setCurrentText("measured")
            table.item(1, 0).setText("Target voltage")
            table.cellWidget(1, 1).setCurrentText("V")
            table.cellWidget(1, 2).setCurrentText("commanded")
            table.item(2, 0).setText("Encoder rate")
            table.cellWidget(2, 1).setCurrentText("rad/s")
            table.cellWidget(2, 2).setCurrentText("estimated")
            mapping.accept()
            self.assertIn("explain how", mapping.error.text())
            self.assertIsNone(mapping.dataset)
            table.item(2, 3).setText("Computed from the encoder samples.")
            mapping.accept()
            return mapping.result()

        def preview(review):
            table = review.signal_table
            self.assertEqual(table.rowCount(), 3)
            self.assertEqual(
                [table.item(0, col).text() for col in (0, 1, 2)],
                ["Encoder angle", "deg", "measured"],
            )
            self.assertEqual(table.item(1, 2).text(), "commanded")
            self.assertEqual(table.item(2, 7).text(), "Computed from the encoder samples.")
            with patch(
                "aerostudio.vendor_import_dialog.QFileDialog.getSaveFileName",
                return_value=(str(original), ""),
            ):
                review.save_button.click()
            self.assertIn("not saved", review.status.text())
            with patch(
                "aerostudio.vendor_import_dialog.QFileDialog.getSaveFileName",
                return_value=(str(saved), ""),
            ):
                review.save_button.click()
            self.assertTrue(saved.exists())
            return QDialog.DialogCode.Rejected

        review = Mock(side_effect=preview)
        with (
            patch(
                "aerostudio.vendor_import_dialog.QFileDialog.getOpenFileName",
                return_value=(str(original), ""),
            ),
            patch.object(QuarcChannelDialog, "exec", new=fill),
            patch.object(MeasuredDataReview, "exec", new=lambda dialog: review(dialog)),
        ):
            self.action.trigger()
        review.assert_called_once()
        data = measured_data.dataset_from_json(saved.read_text(encoding="utf-8"))
        self.assertEqual(data.importer, "quarc-mat4")
        self.assertEqual(data.source_sha256, hashlib.sha256(raw).hexdigest())
        self.assertEqual(data.signal("Encoder angle").times_s, (0.0, 0.25))
        self.assertEqual(original.read_bytes(), raw)
        self.assertEqual(model.project_data(self.studio.project), project)
        self.assertFalse(self.studio.dirty)

    def test_vdas_menu_lists_actual_series_and_cancel_does_not_open_a_review(self):
        path = self.folder / "experiment.xlsx"
        raw = xlsx((3, 9))
        path.write_bytes(raw)
        self.assertEqual(inspect_vdas_series(raw, path.name), (3, 9))

        def preview(review):
            self.assertEqual(dict(review.dataset.metadata)["data_series"], "9")
            self.assertEqual(review.dataset.signal("Model Angle").values, (9.0, 18.0))
            self.assertEqual(review.dataset.source_sha256, hashlib.sha256(raw).hexdigest())
            return QDialog.DialogCode.Rejected

        review = Mock(side_effect=preview)
        with (
            patch(
                "aerostudio.vendor_import_dialog.QFileDialog.getOpenFileName",
                return_value=(str(path), ""),
            ),
            patch(
                "aerostudio.vendor_import_dialog.QInputDialog.getItem",
                side_effect=[("Data Series 9", True), ("", False)],
            ) as selector,
            patch.object(MeasuredDataReview, "exec", new=lambda dialog: review(dialog)),
        ):
            self.action.trigger()
            self.action.trigger()
        self.assertEqual(selector.call_args.args[3], ["Data Series 3", "Data Series 9"])
        review.assert_called_once()
        self.assertFalse(self.studio.dirty)

    def test_single_series_skips_picker_and_invalid_mat_gets_a_clear_error(self):
        workbook = self.folder / "single.xlsx"
        workbook.write_bytes(xlsx((4,)))
        invalid = self.folder / "old.mat"
        invalid.write_bytes(b"MATLAB 5.0 MAT-file".ljust(128, b" "))
        seen = []

        def capture(warning):
            seen.append(warning.text())

        with (
            patch(
                "aerostudio.vendor_import_dialog.QFileDialog.getOpenFileName",
                side_effect=[(str(workbook), ""), (str(invalid), "")],
            ),
            patch("aerostudio.vendor_import_dialog.QInputDialog.getItem") as picker,
            patch.object(MeasuredDataReview, "exec", autospec=True) as review,
            patch("aerostudio.vendor_import_dialog.QMessageBox.exec", new=capture),
        ):
            self.action.trigger()
            self.action.trigger()
        picker.assert_not_called()
        review.assert_called_once()
        self.assertIn("MAT-file v4", seen[0])
        self.assertFalse(self.studio.dirty)
