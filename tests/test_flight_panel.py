import csv
import os
import tempfile
import unittest
from pathlib import Path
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
