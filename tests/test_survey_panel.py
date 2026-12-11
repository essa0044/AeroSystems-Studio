import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog, QSlider

from aerostudio.survey_panel import SurveyPanel


class SurveyPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = SurveyPanel()
        self.panel.resize(670, 470)
        self.panel.show()
        self.app.processEvents()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_playback_seek_restart_and_hide(self):
        p = self.panel
        self.assertTrue(p.timer.isActive())
        p.play.click()
        self.assertFalse(p.timer.isActive())
        p.slider.setValue(720)
        p.track.setCurrentIndex(1)
        self.assertEqual(p.map.inspect, 1)
        self.assertEqual(p.map.playhead, 72)
        self.assertIn("72 s sample", p.telemetry.text())
        p.follow.click()
        self.assertTrue(p.map.is_following)
        self.assertFalse(p.map.grab().isNull())
        p.restart.click()
        self.assertEqual(p.playhead, 0)
        self.assertTrue(p.timer.isActive())
        p.hide()
        self.assertFalse(p.timer.isActive())

    def test_compare_independent_scenarios_and_reveal_equations(self):
        p = self.panel
        p.pin.click()
        original = p.result
        p.strategy.setCurrentText("Wind correction")
        self.assertIs(p.baseline, original)
        self.assertIs(p.map.baseline, original)
        self.assertAlmostEqual(p.result.max_cross_track_m, 0)
        self.assertIn("Change from baseline", p.comparison.text())
        p.more.click()
        self.assertTrue(p.advanced.isVisible())
        self.assertIn("vE = V sin", p.equations.text())
        p.layout_choice.setCurrentText("Solo")
        self.assertEqual(p.track.count(), 1)
        self.assertFalse(p.spacing.isEnabled())
        p.clear.click()
        self.assertIsNone(p.map.baseline)

    def test_scenario_round_trip_and_bad_baseline_preserves_current_run(self):
        p = self.panel
        p.airspeed.setValue(36.75)
        p.pin.click()
        p.wind.setCurrentText("Variable wind")
        p.strategy.setCurrentText("Wind correction")
        saved = p.result
        baseline = p.baseline
        with TemporaryDirectory() as directory:
            path = Path(directory) / "transects.json"
            with patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(path), "")
            ):
                p.save_scenario()
            p.clear.click()
            p.duration.setValue(15)
            with patch.object(
                QFileDialog, "getOpenFileName", return_value=(str(path), "")
            ):
                p.open_scenario()
                self.assertEqual(p.result, saved)
                self.assertEqual(p.baseline, baseline)
                self.assertFalse(p.timer.isActive())
                data = json.loads(path.read_text())
                data["baseline"]["airspeed_mps"] = -80
                path.write_text(json.dumps(data))
                p.open_scenario()
                self.assertIn("Could not open", p.file_status.text())
                self.assertEqual(p.result, saved)
                self.assertEqual(p.baseline, baseline)

    def test_shear_and_gradual_correction_report_local_conditions(self):
        p = self.panel
        p.wind.setCurrentText("Sheared crosswind")
        p.strategy.setCurrentText("Gradual wind correction")
        p.more.click()
        p.slider.setValue(170)
        first = p.telemetry.text()
        p.track.setCurrentIndex(1)
        self.assertIn("8 s time constant", p.equations.text())
        self.assertIn("Measured between aircraft", p.telemetry.text())
        left, right = p.result.tracks
        self.assertNotEqual(
            left.samples[17].wind_east_mps, right.samples[17].wind_east_mps
        )
        self.assertNotEqual(first, p.telemetry.text())
        self.assertFalse(p.map.grab().isNull())

    def test_timeline_click_moves_five_percent_of_the_flight(self):
        p = self.panel
        self.assertEqual(p.slider.pageStep(), p.slider.maximum() // 20)
        p.play.click()
        start = p.slider.value()
        p.slider.triggerAction(QSlider.SliderPageStepAdd)
        self.assertAlmostEqual(p.playhead, (start + p.slider.pageStep()) / 10)

    def test_line_tracking_explains_its_steering_law(self):
        p = self.panel
        p.strategy.setCurrentText("Line tracking")
        self.assertEqual(p.result.case.strategy, "Line tracking")
        p.more.click()
        self.assertIn("Line tracking aims at its lane 150 m ahead", p.equations.text())
        self.assertNotIn("Gradual correction", p.equations.text())
