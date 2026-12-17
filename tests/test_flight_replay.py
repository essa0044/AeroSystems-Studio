import os
import unittest
from dataclasses import replace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QSlider

from aerostudio.flight import FlightCase, run_flight
from aerostudio.flight_replay import FlightReplay, local_track, model_axes, shortest_angle


class FlightReplayTests(unittest.TestCase):
    def test_orientation_uses_aviation_signs(self):
        aft, starboard, up = model_axes(0, 0, 0)
        self.assertEqual(aft, (0, -1, 0))
        self.assertEqual(starboard, (1, 0, 0))
        self.assertEqual(up, (0, 0, 1))
        self.assertAlmostEqual(model_axes(90, 0, 0)[0][0], -1)
        self.assertLess(model_axes(0, 10, 0)[0][2], 0)  # nose-up lowers tail
        self.assertLess(model_axes(0, 0, 10)[1][2], 0)  # right bank lowers right wing
        self.assertAlmostEqual(shortest_angle(359, 1, 0.5) % 360, 0)

    def test_track_scrubbing_and_replay_use_recorded_samples(self):
        app = QApplication.instance() or QApplication([])
        run = run_flight(FlightCase(duration_s=15, power_step=False))
        track = local_track(run.samples)
        self.assertEqual(track[0], (0, 0))
        self.assertGreater(track[-1][1], 700)
        self.assertLess(abs(track[-1][0]), 5)
        widget = FlightReplay()
        try:
            widget.set_result(run)
            widget.slider.setValue(6250)
            self.assertEqual(widget.view.index, 6)
            self.assertAlmostEqual(widget.view.fraction, 0.25, places=5)
            self.assertIn("Sample 6 s", widget.live.text())
            widget.resize(600, 380)
            widget.show()
            app.processEvents()
            self.assertFalse(widget.grab().isNull())
            widget.play.click()
            self.assertTrue(widget.timer.isActive())
            widget.play.click()
            self.assertFalse(widget.timer.isActive())
            widget.slider.setValue(15000)
            self.assertEqual(widget.view.index, 15)
        finally:
            widget.close()

    def test_timeline_click_during_playback_keeps_the_new_position(self):
        # Review findings FS-2 and SHELL-07: a groove click moved 10 ms, and any seek during
        # playback snapped back on the next timer tick.
        app = QApplication.instance() or QApplication([])
        run = run_flight(FlightCase(duration_s=40, power_step=False))
        widget = FlightReplay()
        try:
            widget.set_result(run)
            self.assertGreaterEqual(widget.slider.pageStep(), 2000)
            widget.toggle()
            self.assertTrue(widget.timer.isActive())
            widget.slider.triggerAction(QSlider.SliderPageStepAdd)
            jumped = widget.slider.value()
            self.assertGreaterEqual(jumped, 2000)
            widget._tick()
            self.assertGreaterEqual(widget.slider.value(), jumped)
            self.assertTrue(widget.timer.isActive())
            widget.slider.setValue(30000)
            widget._tick()
            self.assertGreaterEqual(widget.slider.value(), 30000)
        finally:
            widget.close()
            app.processEvents()

    def test_readout_never_shows_negative_zero_or_360(self):
        app = QApplication.instance() or QApplication([])
        run = run_flight(FlightCase(duration_s=15, power_step=False))
        first = replace(
            run.samples[0],
            vertical_speed_fpm=-0.3,
            pitch_deg=-0.04,
            bank_deg=-0.02,
            heading_deg=359.97,
        )
        widget = FlightReplay()
        try:
            widget.set_result(replace(run, samples=(first, *run.samples[1:])))
            widget.slider.setValue(1000)
            widget.slider.setValue(0)
            app.processEvents()
            text = widget.live.text()
            for reading in ("+0 ft/min", "Heading 000.0°T", "Pitch +0.0°", "Bank +0.0°"):
                self.assertIn(reading, text)
        finally:
            widget.close()
