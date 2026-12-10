import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio.flight import FlightCase, run_flight
from aerostudio.flight_replay import FlightReplay, local_track, model_axes, shortest_angle


class FlightReplayTests(unittest.TestCase):
    def test_orientation_uses_aviation_signs(self):
        aft, starboard, up = model_axes(0,0,0)
        self.assertEqual(aft, (0,-1,0))
        self.assertEqual(starboard, (1,0,0))
        self.assertEqual(up, (0,0,1))
        self.assertAlmostEqual(model_axes(90,0,0)[0][0], -1)
        self.assertLess(model_axes(0,10,0)[0][2], 0)  # nose-up lowers tail
        self.assertLess(model_axes(0,0,10)[1][2], 0)  # right bank lowers right wing
        self.assertAlmostEqual(shortest_angle(359,1,.5) % 360, 0)

    def test_track_scrubbing_and_replay_use_recorded_samples(self):
        app = QApplication.instance() or QApplication([])
        run = run_flight(FlightCase(duration_s=15, power_step=False))
        track = local_track(run.samples)
        self.assertEqual(track[0], (0,0))
        self.assertGreater(track[-1][1], 700)
        self.assertLess(abs(track[-1][0]), 5)
        widget = FlightReplay()
        try:
            widget.set_result(run)
            widget.slider.setValue(6250)
            self.assertEqual(widget.view.index, 6)
            self.assertAlmostEqual(widget.view.fraction, .25, places=5)
            self.assertIn("Sample 6 s", widget.live.text())
            widget.resize(600,380)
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
