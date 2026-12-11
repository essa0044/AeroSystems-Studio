"""Systems lab results without a battery (SC-05) and user text shown as text (SHELL-17)."""
import csv
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from aerostudio import model
from aerostudio.editor import Editor
from aerostudio.experiments import Experiments

TEAL = QColor("#087b73").rgb()


def disconnect_storage(project):
    for part in project.components:
        if model.CATALOG[part.kind].role == "storage":
            part.enabled = False
    return project


class NoStorageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = Experiments()
        self.panel.resize(1100, 800)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.deleteLater()
        self.app.processEvents()

    def run_project(self, project):
        self.panel.bind(project)
        self.panel.run()
        self.app.processEvents()

    def teal_pixels(self, channel):
        self.panel.channel.setCurrentText(channel)
        image = self.panel.plot.grab().toImage()
        return sum(image.pixel(x, y) == TEAL
                   for x in range(0, image.width(), 2) for y in range(0, image.height(), 2))

    def test_summary_reports_charge_as_not_applicable(self):
        project = disconnect_storage(model.default_project())
        self.assertEqual(model.analyze(project).battery_wh, 0)
        self.run_project(project)
        self.assertIn("Final charge   N/A", self.panel.summary.text())
        self.assertNotIn("0.0%", self.panel.summary.text())

    def test_summary_keeps_charge_with_a_battery(self):
        self.run_project(model.default_project())
        self.assertRegex(self.panel.summary.text(), r"Final charge   \d+\.\d%")

    def test_charge_chart_is_not_drawn_without_a_battery(self):
        self.run_project(model.default_project())
        self.assertGreater(self.teal_pixels("Battery charge (%)"), 0)
        self.run_project(disconnect_storage(model.default_project()))
        self.assertEqual(self.teal_pixels("Battery charge (%)"), 0)
        self.assertGreater(self.teal_pixels("Bay temperature (°C)"), 0)

    def test_baseline_comparison_omits_charge_change(self):
        project = model.default_project()
        self.run_project(project)
        self.panel.pin_run()
        disconnect_storage(project)
        self.panel.run()
        self.assertIn("Charge N/A", self.panel.legend.text())
        self.assertNotIn("-100.0 points", self.panel.legend.text())

    def test_csv_leaves_charge_blank_without_a_battery(self):
        self.run_project(disconnect_storage(model.default_project()))
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "run.csv")
            with patch.object(QFileDialog, "getSaveFileName", return_value=(path, "CSV (*.csv)")):
                self.panel.export_csv()
            with open(path, encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
        self.assertTrue(rows)
        self.assertTrue(all(row["soc_pct"] == "" for row in rows))
        self.assertTrue(all(row["temp_c"] != "" for row in rows))


class UserTextTests(unittest.TestCase):
    """Names from shared project files display as text, never as markup (review finding SHELL-17)."""

    NAME = '<h1 style="color:red">Spoofed</h1><img src="wallpaper.png">'

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_systems_legend_shows_project_name_as_text(self):
        panel = Experiments()
        try:
            project = model.default_project()
            project.name = self.NAME
            panel.bind(project)
            panel.run()
            self.assertEqual(panel.legend.textFormat(), Qt.PlainText)
            self.assertIn(self.NAME, panel.legend.text())
        finally:
            panel.deleteLater()

    def test_remove_confirmation_shows_label_as_text(self):
        editor = Editor()
        seen = []

        def answer(box):
            seen.append((box.text(), box.textFormat()))
            return QMessageBox.No

        try:
            project = model.default_project()
            project.components[0].label = self.NAME
            editor.bind(project)
            count = len(project.components)
            with patch.object(QMessageBox, "exec", answer):
                editor.delete()
            self.assertEqual(seen, [(f"Remove {self.NAME} from this aircraft?", Qt.PlainText)])
            self.assertEqual(len(project.components), count)
        finally:
            editor.deleteLater()


if __name__ == "__main__":
    unittest.main()
