import csv
import os
import tempfile
import unittest
from pathlib import Path
from time import sleep
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio.flight import run_flight
from aerostudio.flight_panel import CHANNELS, FlightPanel, channel_values


class FlightPanelTests(unittest.TestCase):
    """The Cessna flight workspace explains and isolates the default turn (review findings FS-1, FS-4)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = FlightPanel()
        self.panel.first_visit = False  # no automatic run on show
        self.panel.set_payload(42.2, 2.4)
        self.panel.resize(900, 1100)
        self.panel.show()

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def fly(self):
        """Run the configured case in this thread and show it, as a finished background job would."""
        self.panel._finished(run_flight(self.panel._case()))
        self.app.processEvents()

    def wait_for_flight(self):
        for _ in range(100):
            if self.panel.job is None:
                break
            sleep(0.02)
            self.app.processEvents()
        self.assertIsNone(self.panel.job)

    def test_case_note_explains_the_turn_and_the_wind_direction(self):
        p = self.panel
        self.assertIn("rolls and yaws into a gentle descending right turn", p.case_note.text())
        self.assertEqual(p.wind.suffix(), " kt from 270°")
        p.wind.setValue(10)
        self.assertIn("A wind from 270° (toward the east) rises from calm to 10 kt", p.case_note.text())
        p.wings.setChecked(True)
        self.assertTrue(p._case().wings_level)
        self.assertIn("A wings-level hold moves the ailerons", p.case_note.text())
        self.assertNotIn("right turn", p.case_note.text())

    def test_trainer_selection_and_comparison_show_each_model(self):
        p = self.panel
        cessna_mesh = p.replay.view.faces
        shown_aircraft = []
        p.aircraft_changed.connect(lambda: shown_aircraft.append(p.aircraft_name))
        p.wings.setChecked(True)
        p.aircraft.setCurrentIndex(1)
        self.assertEqual(p.aircraft_name, "Piper J-3 Cub")
        self.assertEqual(p._case().payload_kg, 0)
        self.assertEqual((p.altitude.value(), p.speed.value()), (3000, 65))
        self.assertEqual((p.speed.minimum(), p.speed.maximum()), (60, 67))
        self.assertFalse(p.loading.isEnabled())
        self.assertFalse(p.wings.isEnabled())
        self.assertFalse(p._case().wings_level)
        self.assertIsNot(p.replay.view.faces, cessna_mesh)
        p.run_button.click()
        ordinary_run = p.job
        p.start_comparison()  # Home may request this while the first flight is running.
        p.start_comparison()
        self.assertIs(p.job, ordinary_run)
        self.assertTrue(p.comparison_queued)
        self.wait_for_flight()
        self.assertFalse(p.comparison_queued)
        self.assertIn("Comparison complete", p.status.text())
        self.assertEqual(p.result.case.aircraft, "J3Cub")
        self.assertEqual(p.previous.case.aircraft, "c172p")
        for run in (p.result, p.previous):
            self.assertEqual(run.case.altitude_ft, 3000)
            self.assertAlmostEqual(run.samples[5].throttle - run.samples[6].throttle, 0.15)
        self.assertIn("Piper J-3 Cub", p.stats.text())
        self.assertIn("Cessna 172P", p.stats.text())
        self.assertIs(p.chart.previous, p.previous)
        self.assertIn("J3Cub.xml", p.source.text())
        p.replay_aircraft.setCurrentIndex(1)
        self.assertIs(p.replay.view.faces, cessna_mesh)
        self.assertEqual(p.aircraft_name, "Cessna 172P")
        self.assertIn("c172p.xml", p.source.text())
        self.assertIn("Cessna 172P", p.replay.caption.text())
        p.replay_aircraft.setCurrentIndex(0)
        self.assertEqual(p.aircraft_name, "Piper J-3 Cub")
        self.assertEqual(shown_aircraft, ["Piper J-3 Cub", "Cessna 172P", "Piper J-3 Cub"])
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "cub.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export.click()
            with target.open(encoding="utf-8", newline="") as file:
                first = next(csv.DictReader(file))
            self.assertEqual(first["model"], "J3Cub")
            self.assertEqual(first["case_airspeed_kcas"], "65")
        p.replay_aircraft.setCurrentIndex(1)
        p.run_button.click()
        self.wait_for_flight()
        self.assertEqual(p.aircraft_name, "Piper J-3 Cub")
        self.assertEqual(shown_aircraft[-2:], ["Cessna 172P", "Piper J-3 Cub"])

    def test_directions_plot_continuously_through_north(self):
        def plotted(*headings):
            samples = [SimpleNamespace(heading_deg=h) for h in headings]
            return channel_values(SimpleNamespace(samples=samples), "heading_deg")

        self.assertEqual(plotted(0.0, 359.0, 352.5, 1.0), [0.0, -1.0, -7.5, 1.0])  # weathervaning left of north
        self.assertEqual(plotted(170.0, 185.0, 200.0), [170.0, 185.0, 200.0])  # a long turn continues past 180
        commands = [SimpleNamespace(aileron_cmd_norm=0.036)]
        self.assertAlmostEqual(channel_values(SimpleNamespace(samples=commands), "aileron_cmd_norm")[0], 3.6)

    def test_flight_with_and_without_the_hold_shows_the_turn_and_exports_lateral_channels(self):
        p = self.panel
        p.wings.setChecked(True)
        self.fly()
        self.assertRegex(p.stats.text(), r"Δ heading \+0\.[0-9]°")  # measured +0.55 deg
        p._display_sample(3)
        self.assertIn("The wings-level hold moves the ailerons", p.explanation.text())
        p.wings.setChecked(False)
        self.fly()
        self.assertIn("Δ heading +31.7°", p.stats.text())
        p._display_sample(len(p.result.samples) - 1)
        self.assertIn("Trim holds +3.6% aileron", p.explanation.text())
        self.assertIn("puts the CG 1.28 in left of the centreline", p.explanation.text())
        p.overlay.setChecked(True)
        self.assertIn("95 KCAS, throttle reduction, wings level, 0 kt wind from 270°", p.stats.text())
        for name in CHANNELS:  # every channel, including the new ones, paints with both runs
            p.channel.setCurrentText(name)
            p.chart.grab()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder)/"flight.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export.click()
            with open(target, encoding="utf-8", newline="") as file:
                rows = list(csv.DictReader(file))
        self.assertEqual(len(rows), 41)
        self.assertEqual(rows[0]["case_wings_level"], "False")
        self.assertAlmostEqual(float(rows[0]["cg_y_in"]), -1.28, delta=0.01)
        for column in ("sideslip_deg", "ground_track_deg", "aileron_cmd_norm"):
            self.assertIn(column, rows[0])
        self.assertEqual(rows[7]["time_s"], "7.0")


if __name__ == "__main__":
    unittest.main()
