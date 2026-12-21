import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QAccessible
from PySide6.QtWidgets import (
    QAbstractItemView,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QFileDialog,
    QHeaderView,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QSlider,
    QTextEdit,
    QWidget,
)

from aerostudio import model
from aerostudio.theme import apply_theme
from aerostudio.window import Studio


class WorkbenchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def setUp(self):
        self.window = Studio()
        self.window.show()
        self.app.processEvents()

    def tearDown(self):
        # Closing a modified document normally prompts to save. Each test
        # owns its document, so discard test changes during cleanup.
        with patch.object(self.window, "confirm_changes", return_value=True):
            self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def button(self, parent, caption):
        return next(b for b in parent.findChildren(QPushButton) if b.text() == caption)

    def select_sensor(self):
        for i, part in enumerate(self.window.project.components):
            if part.kind == "sensor":
                self.window.editor.parts.setCurrentRow(i)
                return part
        self.fail("Example project should have a survey sensor")

    def test_every_input_has_an_accessible_name(self):
        # Review finding SHELL-05: 17 of 56 inputs had neither an accessible name nor a buddy label.
        def name(widget):
            return QAccessible.queryAccessibleInterface(widget).text(QAccessible.Text.Name)

        inputs = (
            QLineEdit,
            QAbstractSpinBox,
            QComboBox,
            QAbstractItemView,
            QSlider,
            QPlainTextEdit,
            QTextEdit,
        )
        pages = [self.window.pages.widget(i) for i in range(self.window.pages.count())]
        unnamed, count = [], 0
        for index, page in enumerate(pages):
            self.window.pages.setCurrentIndex(index)
            self.app.processEvents()
            for widget in page.findChildren(QWidget):
                if (
                    not isinstance(widget, inputs)
                    or isinstance(widget, QHeaderView)
                    or widget.window() is not self.window
                    or isinstance(widget.parent(), (QComboBox, QAbstractSpinBox))
                ):
                    continue
                count += 1
                if not name(widget).strip():
                    unnamed.append(f"{type(page).__name__}: {type(widget).__name__}")
        self.assertGreaterEqual(count, 58)
        self.assertEqual(unnamed, [])
        systems = next(page for page in pages if type(page).__name__ == "Experiments")
        self.assertEqual(name(systems.duration), "Duration")  # from its caption, through the buddy

    def test_edit_installation_and_follow_architecture_back_to_inspector(self):
        editor = self.window.editor
        sensor = self.select_sensor()
        before = model.analyze(self.window.project)
        old_demand = editor.load.value()
        old_station = editor.station.value()
        old_payload_station = self.window.flight.station_m
        editor.station.setValue(old_station + 1)
        editor.load.setValue(old_demand + 70)
        self.assertEqual(sensor.station_m, old_station + 1)
        self.assertAlmostEqual(model.analyze(self.window.project).load_w, before.load_w + 70)
        self.assertGreater(self.window.flight.station_m, old_payload_station)
        self.assertTrue(self.window.windowTitle().startswith("*"))
        editor.parts.setCurrentRow(0)
        self.window.nav[1].click()
        self.assertIs(self.window.pages.currentWidget(), self.window.architecture)
        node = next(
            b
            for b in self.window.architecture.findChildren(QPushButton)
            if b.accessibleName().startswith(f"Edit {sensor.label},")
        )
        self.assertIn(f"{old_demand + 70:g} W", node.accessibleName())
        node.click()
        self.assertIs(self.window.pages.currentWidget(), editor)
        self.assertEqual(editor.current.id, sensor.id)
        self.assertEqual(editor.load.value(), old_demand + 70)

    def test_comparison_keeps_pinned_configuration_and_labels_stale_results(self):
        self.window.nav[2].click()
        lab = self.window.experiments
        execute = self.button(lab, "Run scenario")
        execute.click()
        lab.pin.click()
        nominal = lab.baseline
        lab.fault.setCurrentText("Generator outage")
        lab.fault_at.setValue(0)
        self.assertIn("configuration has changed", lab.stale.text())
        execute.click()
        self.assertEqual(lab.stale.text(), "")
        self.assertIs(lab.baseline, nominal)
        self.assertEqual(nominal.project.scenario.fault, "None")
        self.assertNotEqual(nominal.fingerprint, lab.last.fingerprint)
        self.assertLess(lab.last.result.final_soc_pct, nominal.result.final_soc_pct)
        self.assertEqual(lab.plot.runs, [nominal, lab.last])
        self.assertIn("Change from baseline", lab.legend.text())
        lab.clear.click()
        self.assertEqual(lab.plot.runs, [lab.last])

    def test_save_reopen_restores_edited_values_and_clean_state(self):
        sensor = self.select_sensor()
        self.window.editor.station.setValue(4.5)
        self.window.editor.load.setValue(221)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "survey.json"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.button(self.window, "Save").click()
            self.assertTrue(path.is_file())
            self.assertFalse(self.window.dirty)
            self.window.editor.station.setValue(5.5)
            self.assertTrue(self.window.dirty)
            with (
                patch.object(self.window, "confirm_changes", return_value=True),
                patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")),
            ):
                self.window.open_dialog()
            self.window.editor.select(sensor.id)
            self.assertEqual(self.window.editor.station.value(), 4.5)
            self.assertEqual(self.window.editor.load.value(), 221)
            self.assertFalse(self.window.dirty)
            self.assertFalse(self.window.windowTitle().startswith("*"))
            self.assertEqual(self.window.path, path)

    def test_share_run_snapshot_and_reproduce_it_as_baseline(self):
        lab = self.window.experiments
        lab.run()
        original = lab.last
        lab.fault.setCurrentText("Generator outage")
        with TemporaryDirectory() as directory:
            path = Path(directory) / "baseline.json"
            csv_path = Path(directory) / "comparison.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                lab.save_snapshot()
            lab.run()
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                lab.load_baseline()
            self.assertEqual(lab.baseline.fingerprint, original.fingerprint)
            self.assertEqual(lab.baseline.result, original.result)
            self.assertAlmostEqual(lab.last.result.energy_unserved_wh, 15)
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(csv_path), "")):
                lab.export_csv()
            csv_text = csv_path.read_text(encoding="utf-8")
            self.assertIn(f"baseline,{original.fingerprint},", csv_text)
            self.assertIn(f"current,{lab.last.fingerprint},", csv_text)

    def test_the_survey_flight_moves_only_while_its_page_is_open(self):
        lab = self.window.experiments
        self.window.nav[2].click()
        self.assertIn(self.window.project.name, lab.aircraft_info.text())
        self.window.nav_by_key["survey"].click()
        self.assertIs(self.window.pages.currentWidget(), self.window.survey)
        self.assertEqual(self.window.heading.text(), "Survey flight")
        self.assertTrue(self.window.survey.timer.isActive())
        self.window.nav[2].click()
        self.assertFalse(self.window.survey.timer.isActive())

    def test_chart_click_uses_completed_configuration_after_an_edit(self):
        lab = self.window.experiments
        lab.run()
        completed = lab.last
        self.window.editor.station.setValue(3.75)
        with patch("aerostudio.experiments.ModelInspector") as dialog:
            lab.inspect_chart(0.5)
        state = dialog.call_args
        self.assertIs(state.args[0], completed.project)
        self.assertIs(state.kwargs["run"], completed.result)
        self.assertAlmostEqual(
            completed.result.samples[state.kwargs["sample_index"]].time_min, 22.5
        )
