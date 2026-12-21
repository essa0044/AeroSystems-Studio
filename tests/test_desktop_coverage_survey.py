"""Survey scenario format and the mission's view and export boundary conditions."""

import copy
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import electric_aircraft as electric, mission_energy, model
from aerostudio import survey_panel as ui
from tests.test_mission_energy import desktop_design
from tests.test_survey_panel import SAMPLE


class SurveyBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.p = ui.SurveyPanel()
        self.addCleanup(self.p.deleteLater)
        self.addCleanup(self.p.close)
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.folder / "case.json"

    def save(self):
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            self.p.save_scenario()
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_scenario_refuses_wrong_fields_versions_and_precision(self):
        p = self.p
        data = self.save()
        for change, expected in (
            (lambda d: d.pop("expected"), "unavailable for verification"),
            (
                lambda d: d["expected"].update(case=None),
                "Current run cross-track errors could not be verified",
            ),
        ):
            altered = copy.deepcopy(data)
            change(altered)
            self.assertIn(expected, " ".join(ui.read_scenario(json.dumps(altered).encode())[3]))
        for change, expected in (
            (lambda d: d["case"].pop("spacing_m"), "Incomplete or unknown survey parameters"),
            (lambda d: d["case"].update(spacing_m=30.1234), "three decimals"),
            (lambda d: d.update(mission_flight={}), "require survey version 5"),
            (lambda d: d.update(electric_snapshot={}), "require survey version 4"),
            (lambda d: d.update(schema_version=5), "missing or incomplete"),
        ):
            altered = copy.deepcopy(data)
            change(altered)
            with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, expected):
                ui.read_scenario(json.dumps(altered).encode())
        with self.assertRaisesRegex(ValueError, "2 MB or smaller"):
            ui.read_scenario(b" " * (electric.MAX_BYTES + 1))
        p.set_design_source(desktop_design)
        m = p.mission
        m.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        m.whole_energy.setChecked(True)
        data = self.save()
        self.assertEqual(data["schema_version"], 5)
        for value in (True, 123456789, 0.1234567):
            altered = copy.deepcopy(data)
            altered["mission_flight"]["home_east_m"] = value
            with (
                self.subTest(value=value),
                self.assertRaisesRegex(ValueError, "mission_flight.home_east_m"),
            ):
                ui.read_scenario(json.dumps(altered).encode())

    def test_empty_chart_and_playback_restart_on_end(self):
        empty_map, error = ui._TransectMap(), ui._ErrorChart()
        for chart in (empty_map, error):
            self.addCleanup(chart.deleteLater)
            chart.resize(400, 200)
            self.assertFalse(chart.grab().isNull())
        seen = []
        error.seek.connect(seen.append)
        QTest.mouseClick(error, Qt.MouseButton.RightButton, pos=QPoint(15, 15))
        self.assertEqual(seen, [])
        p = self.p
        p._set_playing(False)
        p._seek(p.result.case.duration_s)
        p.toggle_playback()
        self.assertTrue(p.timer.isActive())
        self.assertEqual(p.playhead, 0)
        p._seek(p.result.case.duration_s)
        p._tick()
        self.assertFalse(p.timer.isActive())
        self.assertEqual(p.play.text(), "Play")
        m = p.mission
        area = m.map.extent()
        m.whole.setChecked(True)
        wider = m.map.extent()
        self.assertIsNone(m.result)
        self.assertLess(wider[2], area[2])
        image = QImage(800, 40, QImage.Format_ARGB32)
        painter = QPainter(image)
        try:
            full = m.map._legend(
                painter, painter.fontMetrics(), QRectF(0, 0, 800, 40), m.mission_case().strategy
            )
            narrow = m.map._legend(
                painter, painter.fontMetrics(), QRectF(0, 0, 50, 40), m.mission_case().strategy
            )
        finally:
            painter.end()
        self.assertGreater(len(full), len(narrow))
        self.assertEqual(full[: len(narrow)], narrow)

    def test_shared_source_project_switch_and_missing_manual_snapshot(self):
        p = self.p
        m = p.mission
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            p.open_scenario()
            m.open_log()
        m.take_design()
        with self.assertRaisesRegex(ValueError, "Take design from Aerodynamics"):
            m.aircraft()
        m.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        with patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")):
            p.save_scenario()
        self.assertIn("Take design from Aerodynamics first", p.file_status.text())
        self.assertFalse(self.path.exists())
        project = model.default_project()
        project.electric_aircraft = electric.record(desktop_design(), [], "Test design")
        m.bind_shared(project)
        m.source_choice.setCurrentText(electric.SOURCE)
        self.assertTrue(m.uses_shared())
        self.assertEqual(m.aircraft().design, desktop_design())
        m.bind_shared(model.default_project())
        self.assertEqual(m.source_choice.currentText(), mission_energy.ASSUMED_SOURCE)

    def test_exports_cancelled_or_failed_and_oversized_scenarios(self):
        p, m = self.p, self.p.mission
        p.export_comparison()
        m.export_legs()
        m.export_log()
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            p.save_scenario()
        self.assertFalse(self.path.exists())
        p.compare.setChecked(True)
        m.fly_button.click()
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(SAMPLE), "")):
            m.open_log()
        self.assertIsNotNone(m.comparison)
        with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
            p.export_comparison()
            m.export_legs()
            m.export_log()
        for method, text, label in (
            (p.export_comparison, "Could not export the comparison", p.file_status),
            (m.export_legs, "Could not export the legs", m.file_status),
            (m.export_log, "Could not export the log comparison", m.file_status),
            (p.save_scenario, "Could not save scenario", p.file_status),
        ):
            path = self.folder / "missing" / "bad.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                method()
            self.assertIn(text, label.text())
            self.assertFalse(path.exists())
        with (
            patch.object(QFileDialog, "getSaveFileName", return_value=(str(self.path), "")),
            patch.object(electric, "MAX_BYTES", 10),
        ):
            p.save_scenario()
        self.assertIn("exceeds 2 MB", p.file_status.text())
        self.assertFalse(self.path.exists())
        m.inputs["height_above_ground_m"].setValue(20)
        m.inputs["area_width_m"].setValue(2000)
        m.inputs["sidelap_percent"].setValue(80)
        self.assertIsNone(m.plan)
        with patch.object(QFileDialog, "getExistingDirectory") as choose:
            m.export_faults()
        choose.assert_not_called()
