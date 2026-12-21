import csv
import json
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from time import sleep
from types import SimpleNamespace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio.flight import DT_HZ, run_flight
from aerostudio.flight_panel import CHANNELS, FlightPanel, channel_values
from aerostudio.page import Disclosure
from tests.test_page import offered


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

    def test_what_belongs_to_a_flight_appears_with_the_first_one(self):
        p = self.panel
        of_a_flight = (p.export, p.stats_row, p.physics_row)
        for widget in (*of_a_flight, p.overlay, p.replay_aircraft, p.status, p.problem):
            self.assertFalse(offered(widget), widget)
        p.duration.setValue(15)
        self.fly()
        for widget in of_a_flight:
            self.assertTrue(offered(widget), widget)
        self.assertFalse(offered(p.overlay) or offered(p.replay_aircraft) or offered(p.status))
        # The rows say what they hold before anyone opens them.
        self.assertRegex(
            p.stats_row.hint.text(),
            r"^altitude [+-]\d+ ft, airspeed [+-]\d+\.\d kt, heading [+-]\d+\.\d°$",
        )
        p._display_sample(7)
        self.assertEqual(p.physics_row.hint.text(), "at 7 s")
        self.assertTrue(p.explanation.text().startswith("At 7 s, true airspeed is "))
        # The Cub has not flown, so its preview has no figures of a flight.
        p.aircraft.setCurrentIndex(p.aircraft.findData("J3Cub"))
        self.assertFalse(offered(p.physics_row))

    def test_a_changed_input_says_that_the_replay_is_of_the_last_run(self):
        p = self.panel
        p.duration.setValue(15)
        self.assertFalse(offered(p.status))  # nothing has been flown yet
        self.fly()
        p.speed.setValue(90)
        self.assertEqual(
            p.status.text(), "Inputs changed. The replay and the chart still show the last run."
        )
        self.assertTrue(offered(p.status))
        p.speed.setValue(95)
        self.assertFalse(offered(p.status))

    def test_exports_the_selected_aircraft_and_load_without_a_completed_flight(self):
        p = self.panel
        self.assertIsNone(p.result)
        self.assertTrue(p.model_export.isEnabled())
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder) / "trainer.zip")
            for model, payload in (("c172p", 42.2), ("J3Cub", 0)):
                with self.subTest(model=model):
                    p.aircraft.setCurrentIndex(p.aircraft.findData(model))
                    with patch.object(
                        QFileDialog, "getSaveFileName", return_value=(path, "ZIP archives")
                    ):
                        p.model_export.click()
                    with zipfile.ZipFile(path) as archive:
                        evidence = json.loads(archive.read("provenance.json"))
                    self.assertEqual(evidence["model"], model)
                    self.assertEqual(evidence["loading"]["payload_kg"], payload)
                    self.assertIn("Saved", p.status.text())
        p.aircraft.setCurrentIndex(p.aircraft.findData("c172p"))
        p.set_payload(55, 2.4)
        self.assertFalse(p.model_export.isEnabled())
        p.loading.setCurrentIndex(1)
        self.assertTrue(p.model_export.isEnabled())

    def test_case_note_explains_the_turn_and_the_wind_direction(self):
        p = self.panel
        self.assertIn("rolls and yaws into a gentle descending right turn", p.case_note.text())
        self.assertEqual(p.wind.suffix(), " kt from 270°")
        p.wind.setValue(10)
        self.assertIn(
            "A wind from 270° (toward the east) rises from calm to 10 kt", p.case_note.text()
        )
        p.wings.setChecked(True)
        self.assertTrue(p._case().wings_level)
        self.assertIn("A wings-level hold moves the ailerons", p.case_note.text())
        self.assertNotIn("right turn", p.case_note.text())

    def test_trainer_selection_and_comparison_show_each_model(self):
        p = self.panel
        cessna_mesh = p.replay.view.faces
        p.wings.setChecked(True)
        p.aircraft.setCurrentIndex(1)
        self.assertEqual(p.replay.view.aircraft, "J3Cub")
        self.assertEqual(p._case().payload_kg, 0)
        self.assertEqual((p.altitude.value(), p.speed.value()), (3000, 65))
        self.assertEqual((p.speed.minimum(), p.speed.maximum()), (60, 67))
        self.assertFalse(offered(p.loading) or offered(p.wings))  # only the Cessna has them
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
        self.assertEqual(p.status.text(), "")
        self.assertTrue(offered(p.replay_aircraft))
        self.assertEqual(
            [p.replay_aircraft.itemText(i) for i in range(p.replay_aircraft.count())],
            ["Piper J-3 Cub", "Cessna 172P"],
        )
        self.assertEqual(p.overlay.text(), "Overlay the other aircraft")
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
        self.assertEqual(p.replay.view.aircraft, "c172p")
        self.assertIn("c172p.xml", p.source.text())
        self.assertIn("Cessna 172P", p.replay.caption.text())
        p.replay_aircraft.setCurrentIndex(0)
        self.assertEqual(p.replay.view.aircraft, "J3Cub")
        self.assertIn("Piper J-3 Cub", p.replay.caption.text())
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "cub.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                p.export.click()
            with target.open(encoding="utf-8", newline="") as file:
                first = next(csv.DictReader(file))
            self.assertEqual(first["model"], "J3Cub")
            self.assertEqual(first["case_airspeed_kcas"], "65")
        p.replay_aircraft.setCurrentIndex(1)
        p.aircraft.setCurrentIndex(0)  # choosing an aircraft also shows its half of the comparison
        self.assertEqual(p.replay.view.aircraft, "c172p")
        self.assertTrue(offered(p.loading) and offered(p.wings))
        p.aircraft.setCurrentIndex(1)
        self.assertEqual(p.replay.view.aircraft, "J3Cub")
        p.replay_aircraft.setCurrentIndex(1)
        p.run_button.click()
        self.wait_for_flight()
        self.assertEqual(p.replay.view.aircraft, "J3Cub")
        self.assertFalse(offered(p.replay_aircraft))

    def test_directions_plot_continuously_through_north(self):
        def plotted(*headings):
            samples = [SimpleNamespace(heading_deg=h) for h in headings]
            return channel_values(SimpleNamespace(samples=samples), "heading_deg")

        self.assertEqual(
            plotted(0.0, 359.0, 352.5, 1.0), [0.0, -1.0, -7.5, 1.0]
        )  # weathervaning left of north
        self.assertEqual(
            plotted(170.0, 185.0, 200.0), [170.0, 185.0, 200.0]
        )  # a long turn continues past 180
        commands = [SimpleNamespace(aileron_cmd_norm=0.036)]
        self.assertAlmostEqual(
            channel_values(SimpleNamespace(samples=commands), "aileron_cmd_norm")[0], 3.6
        )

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
        self.assertIn(
            "95 KCAS, throttle reduction, wings level, 0 kt wind from 270°", p.stats.text()
        )
        for name in CHANNELS:  # every channel, including the new ones, paints with both runs
            p.channel.setCurrentText(name)
            p.chart.grab()
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "flight.csv"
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

    def export_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "flight.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                self.panel.export.click()
            with target.open(encoding="utf-8", newline="") as file:
                reader = csv.reader(file)
                header = next(reader)
                return header, list(reader)

    def test_csv_export_header_units_and_one_row_per_sample(self):
        p = self.panel
        p.duration.setValue(15)
        self.fly()
        header, rows = self.export_rows()
        self.assertEqual(
            header,
            [
                "model",
                "jsbsim_version",
                "integration_hz",
                "gross_mass_kg",
                "cg_x_in",
                "cg_y_in",
                "case_payload_kg",
                "case_altitude_ft",
                "case_airspeed_kcas",
                "case_duration_s",
                "case_power_step",
                "case_crosswind_kt",
                "case_wings_level",
                "case_aircraft",
                "time_s",
                "altitude_ft",
                "airspeed_kcas",
                "pitch_deg",
                "bank_deg",
                "throttle",
                "latitude_deg",
                "longitude_deg",
                "heading_deg",
                "vertical_speed_fpm",
                "true_airspeed_m_s",
                "density_kg_m3",
                "dynamic_pressure_pa",
                "alpha_deg",
                "elevator_deg",
                "east_wind_kt",
                "engine_rpm",
                "sideslip_deg",
                "ground_track_deg",
                "aileron_cmd_norm",
            ],
        )
        self.assertEqual(len(rows), len(p.result.samples))
        self.assertEqual(len(rows), 16)  # 0..15 s at 1 s samples
        self.assertEqual(
            [float(r[header.index("time_s")]) for r in rows], [float(i) for i in range(16)]
        )
        first = dict(zip(header, rows[0]))
        self.assertEqual(first["model"], "c172p")
        self.assertEqual(first["case_duration_s"], "15")
        self.assertEqual(first["case_payload_kg"], "42.2")
        self.assertEqual(first["integration_hz"], str(DT_HZ))
        self.assertTrue(all(len(r) == len(header) for r in rows))

    def test_failed_run_shows_the_message_and_frees_the_controls(self):
        p = self.panel
        with (
            patch(
                "aerostudio.flight_panel.run_flight", side_effect=RuntimeError("JSBSim exploded")
            ),
            self.assertLogs("aerostudio.flight_panel", "ERROR"),
        ):
            p.run_button.click()
            self.wait_for_flight()
        self.assertEqual(p.status.text(), "JSBSim exploded")  # no earlier run, so no suffix
        self.assertIsNone(p.result)
        self.assertFalse(offered(p.export))
        self.assertTrue(p.run_button.isEnabled())
        self.assertTrue(p.aircraft.isEnabled())
        p.duration.setValue(15)
        self.fly()
        self.assertEqual(p.status.text(), "")
        with (
            patch("aerostudio.flight_panel.run_flight", side_effect=RuntimeError("second failure")),
            self.assertLogs("aerostudio.flight_panel", "ERROR"),
        ):
            p.run_button.click()
            self.wait_for_flight()
        self.assertEqual(
            p.status.text(), "second failure The replay and the chart still show the last run."
        )
        self.assertIsNotNone(p.result)
        self.assertTrue(offered(p.export))

    def test_payload_limit_of_54_kg_gates_the_run_button(self):
        p = self.panel
        for mass, allowed in ((53.9, True), (54.0, True), (54.1, False)):
            with self.subTest(mass_kg=mass):
                p.set_payload(mass, 2.4)
                self.assertEqual(p.run_button.isEnabled(), allowed)
                self.assertEqual(offered(p.problem), not allowed)
        self.assertEqual(
            p.problem.text(),
            "The Cessna can carry 0–54 kg here. Choose an empty baggage station under Altitude, "
            "speed, wind and loading, or remove equipment in Configuration.",
        )
        names = [row.toggle.text() for row in p.findChildren(Disclosure)]
        self.assertIn("Altitude, speed, wind and loading", names)
        # An empty baggage station makes an over-limit editor payload irrelevant.
        p.loading.setCurrentIndex(1)
        self.assertEqual(p._case().payload_kg, 0)
        self.assertTrue(p.run_button.isEnabled())
        self.assertFalse(offered(p.problem))
        # The Cub ignores the editor payload entirely.
        p.loading.setCurrentIndex(0)
        self.assertFalse(p.run_button.isEnabled())
        p.aircraft.setCurrentIndex(1)
        self.assertTrue(p.run_button.isEnabled())

    def test_first_visit_with_over_limit_payload_selects_empty_baggage_station(self):
        panel = FlightPanel()
        try:
            panel.set_payload(60, 2.4)
            self.assertFalse(panel.run_button.isEnabled())
            with patch.object(FlightPanel, "start_experiment"):
                panel.show()
                self.app.processEvents()
                self.app.processEvents()
            self.assertEqual(panel.loading.currentIndex(), 1)
            self.assertTrue(panel.run_button.isEnabled())
        finally:
            panel.close()
            panel.deleteLater()

    def test_overlay_is_enabled_by_a_second_run_and_shows_the_previous_run(self):
        p = self.panel
        p.duration.setValue(15)
        self.fly()
        self.assertFalse(offered(p.overlay))  # nothing to overlay on the first run
        first = p.result
        p.speed.setValue(90)
        self.fly()
        self.assertIs(p.previous, first)
        self.assertTrue(offered(p.overlay))
        self.assertFalse(p.overlay.isChecked())
        self.assertEqual(p.overlay.text(), "Overlay previous run")
        self.assertIsNone(p.chart.previous)
        self.assertNotIn("Amber trace", p.stats.text())
        p.overlay.setChecked(True)
        self.assertIs(p.chart.previous, first)
        self.assertIn("Teal trace", p.stats.text())
        self.assertIn("Amber trace", p.stats.text())
        self.assertIn("90 KCAS", p.stats.text().split("\n")[0])
        self.assertIn("95 KCAS", p.stats.text().split("\n")[1])
        p.overlay.setChecked(False)
        self.assertIsNone(p.chart.previous)
        self.assertNotIn("Amber trace", p.stats.text())


if __name__ == "__main__":
    unittest.main()
