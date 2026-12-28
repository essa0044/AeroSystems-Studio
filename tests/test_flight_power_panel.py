import csv
import hashlib
import os
import shutil
import tempfile
import unittest
from dataclasses import replace
from html import escape
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import (
    endurance,
    flight_battery,
    flight_power,
    measured_flights,
    measured_import,
    page,
)
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.endurance import EnduranceCase
from aerostudio.flight_power import Settings
from aerostudio.flight_power_panel import OWN_AIRCRAFT, duration_text, refusals, summary
from tests.test_flight_battery import EXAMPLES, FIRST, SECOND
from tests.test_flight_power import (
    FLIGHT_SAMPLE,
    PINNED_AREA_M2,
    PINNED_POINTS,
    PINNED_STATISTICS,
    dataset,
    flown_at,
    true_power_w,
)
from tests.test_page import cut_cells, offered, open_rows, squeezed, themed


def two_airspeeds(path):
    """The sample flight with a second, indicated airspeed column that reads 1 m/s more."""
    with open(FLIGHT_SAMPLE, encoding="utf-8", newline="") as handle:
        rows = list(csv.reader(handle))
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow([*rows[0][:-1], "Indicated airspeed (m/s)"])
        writer.writerows([*row[:-1], f"{float(row[1]) + 1:.2f}"] for row in rows[1:])


class FlightPowerCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.steps.show_step("Flight test")
        self.panel.show()
        self.app.processEvents()
        self.chain, self.card = self.panel.endurance, self.panel.flight_power
        # The sample's aircraft, named here whatever propeller the chain starts with.
        self.chain.propeller_choice.setCurrentIndex(0)
        self.chain.inputs["propeller_diameter_m"].setValue(0.30)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def open(self, path):
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            self.card.open_button.click()

    def open_sample(self):
        self.open(FLIGHT_SAMPLE)
        self.card.settings["avionics_power_w"].setValue(5.0)

    def rows(self):
        table = self.card.table
        shown = [
            column for column in range(table.columnCount()) if not table.isColumnHidden(column)
        ]
        return [
            [table.item(row, column).text() for column in shown] for row in range(table.rowCount())
        ]

    def legend(self):
        chart = self.card.chart
        return [text for row in chart._legend(chart.fontMetrics(), 2000) for _, text, _ in row]

    def column(self, title):
        titles = [
            self.card.table.horizontalHeaderItem(i).text().replace("\n", " ") for i in range(9)
        ]
        return [row[titles.index(title)] for row in self.rows()]

    def test_the_card_starts_with_only_its_button(self):
        card = self.card
        self.assertTrue(card.open_button.isVisible())
        self.assertEqual(card.flight.currentText(), "Your own flight")
        self.assertTrue(card.start.isVisible())  # what to do first, in place of a result
        self.assertFalse(card.settings_box.is_open())
        for widget in (
            card.airspeed,
            card.airspeed_caption,
            card.readings,
            card.status,
            card.chart,
            card.summary,
            card.use_fit,
            card.table,
            card.about,
            card.sources,
        ):
            self.assertFalse(offered(widget), widget)
        self.assertFalse(card.export.isEnabled())
        self.assertEqual(card.check_settings(), Settings())
        self.chain.inputs["motor_kv_rpm_per_v"].setValue(
            720
        )  # an input above, with no log to compare
        self.assertIsNone(card.result)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            card.open_button.click()  # cancelled
        self.assertFalse(offered(card.status))

    def test_the_sample_fills_the_card_with_the_modules_figures(self):
        self.open_sample()
        card = self.card
        self.assertEqual(card.result.case, self.chain.case())
        self.assertEqual(self.column("Airspeed (m/s)"), ["12.97", "15.95", "18.96", "21.99"])
        self.assertEqual(self.column("Windows"), ["4"] * 4)
        self.assertEqual(self.column("Climb (m/s)"), ["+0.00", "+0.03", "+0.02", "+0.00"])
        self.assertEqual(
            self.column("Measured (W)"),
            ["64.47 ± 0.92", "88.30 ± 1.29", "125.47 ± 1.54", "182.05 ± 1.00"],
        )
        self.assertEqual(self.column("Predicted (W)"), ["59.67", "79.56", "110.98", "159.05"])
        self.assertEqual(self.column("Error (W)"), ["−4.79", "−8.74", "−14.49", "−23.00"])
        self.assertEqual(self.column("Error (%)"), ["−7.4", "−9.9", "−11.5", "−12.6"])
        self.assertEqual(self.column("Withheld error (W)"), ["+0.50", "+0.29", "+0.16", "−0.76"])
        bias, rmse, fitted, withheld = PINNED_STATISTICS
        mean = sum(point[1] for point in PINNED_POINTS) / 4
        lines = card.summary.text().splitlines()
        self.assertEqual(
            lines[0],
            f"Predicted minus measured at the entered drag area: bias −{-bias:.2f} W "
            f"(−{-100 * bias / mean:.1f} % of the mean measured power) and RMSE {rmse:.2f} W "
            f"({100 * rmse / mean:.1f} %), n = 4 airspeeds.",
        )
        self.assertEqual(
            lines[1],
            f"Fitted drag area {PINNED_AREA_M2:.4f} m², against 0.0060 m² entered. It leaves an "
            f"RMSE of {fitted:.2f} W, n = 4.",
        )
        self.assertEqual(
            lines[2],
            f"Each airspeed predicted from a fit without it: RMSE {withheld:.2f} W "
            f"({100 * withheld / mean:.1f} %), n = 4.",
        )
        self.assertIn("not a measurement of drag", lines[3])
        digest = hashlib.sha256(FLIGHT_SAMPLE.read_bytes()).hexdigest()
        self.assertEqual(
            card.provenance.text(),
            (
                f"flight-power.csv, SHA-256 {digest[:12]}…. Measured signals: True airspeed, Altitude, Battery voltage, "
                "Battery current, Roll. 16 steady windows of 20 s in the 439 s searched, at 4 airspeeds."
            ),
        )
        self.assertEqual(card.status.text(), "")  # this flight needs no notes
        self.assertTrue(card.start.isHidden() and card.notes_row.isHidden())
        self.assertEqual(
            [metric.text() for metric in card.metrics],
            [
                f"−{-bias:.2f} W (−{-100 * bias / mean:.1f} %)",
                f"{rmse:.2f} W ({100 * rmse / mean:.1f} %)",
                "4 of 4",
            ],
        )
        self.assertEqual(card.airspeed.currentText(), "True airspeed (measured, true)")
        self.assertEqual(card.chart.result, card.result)
        self.assertEqual(
            (card.chart.entered, card.chart.fitted),
            tuple(
                flight_power.power_curve(card.result, area)
                for area in (0.006, card.result.fitted_drag_area_m2)
            ),
        )
        for widget in (card.airspeed, card.settings_box, card.readings, card.chart):
            self.assertTrue(widget.isVisible(), widget)
        for widget in (card.provenance, card.summary, card.use_fit, card.table):
            self.assertTrue(offered(widget), widget)
            self.assertFalse(widget.isVisible(), widget)  # in a row until it is wanted
        self.assertTrue(card.export.isEnabled())
        self.assertIsNone(QGuiApplication.overrideCursor())
        self.assertIn(
            "standard deviation of measured minus predicted",
            card.table.horizontalHeaderItem(3).toolTip(),
        )
        self.assertNotIn("Measured, no prediction", self.legend())
        card.settings["avionics_power_w"].setValue(0)
        self.assertIn("The avionics power is 0 W", card.status.text())
        # A note does not stand in the way of the comparison: its row says that it is there.
        self.assertEqual(card.notes_row.toggle.text(), "1 note on this comparison")
        self.assertTrue(card.notes_row.isVisible())
        self.assertFalse(card.notes_row.is_open())
        card.notes_row.set_open()
        card.settings["avionics_power_w"].setValue(0.1)
        self.assertTrue(card.notes_row.isHidden())
        card.settings["avionics_power_w"].setValue(0)
        self.assertFalse(card.notes_row.is_open())

    def test_inputs_above_compare_again_once_and_without_the_file(self):
        self.open_sample()
        before = self.card.result
        with (
            patch.object(flight_power, "check", wraps=flight_power.check) as check,
            patch.object(flight_power, "read_log", wraps=flight_power.read_log) as read,
        ):
            self.panel.inputs["mass_kg"].setValue(4.0)
            self.assertEqual(check.call_count, 1)
            self.assertGreater(
                self.card.result.points[0].predicted_power_w, before.points[0].predicted_power_w
            )
            self.assertNotEqual(self.column("Predicted (W)")[0], "59.67")
            self.chain.changed.emit()  # nothing differs, so nothing is computed
            self.panel.inputs["speed_m_s"].setValue(
                20.0
            )  # the study's own airspeed is not the flight's
            self.assertEqual(check.call_count, 1)
            self.panel.inputs["mass_kg"].setValue(3.5)
            self.assertEqual(check.call_count, 2)
            self.card.use_fit.click()
            self.assertEqual(check.call_count, 3)
            self.assertEqual(read.call_count, 0)

    def test_use_fitted_drag_area_sets_the_chains_input(self):
        self.open_sample()
        card, spin = self.card, self.chain.inputs["parasite_drag_area_m2"]
        pack_power = endurance.chain(self.chain.case(), 15.0).value("Pack power")
        self.assertTrue(card.use_fit.isEnabled())
        self.assertEqual(
            self.legend()[:2],
            ["Predicted, entered drag area 0.0060 m²", "Predicted, fitted drag area 0.0086 m²"],
        )
        card.use_fit.click()
        self.assertEqual(spin.value(), 0.0086)
        self.assertEqual(self.legend()[0], "Predicted, entered and fitted drag area 0.0086 m²")
        self.assertEqual(
            (len(self.legend()), card.chart.fitted), (2, ())
        )  # one line, not one hidden under the other
        self.assertGreater(
            endurance.chain(self.chain.case(), 15.0).value("Pack power"), pack_power + 5
        )
        self.assertLess(abs(card.result.bias_w), 0.3)
        self.assertEqual(self.column("Predicted (W)"), ["64.98", "88.62", "125.68", "181.91"])
        self.assertFalse(
            card.use_fit.isEnabled()
        )  # the fit, rounded as the input rounds it, is what is entered
        spin.setValue(0.0085)
        self.assertTrue(card.use_fit.isEnabled())
        with patch.object(spin, "maximum", return_value=0.008):  # a fit that the input cannot hold
            card.update_check()
            self.assertIsNone(card._fitted_input())

    def test_a_file_that_fails_leaves_the_comparison_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bench.csv"
            bad.write_text("Time (s),Battery voltage (V)\n0,16\n1,16\n", encoding="utf-8")
            self.open(bad)
            self.assertRegex(
                self.card.status.text(),
                "^bench.csv could not be compared. bench.csv has no airspeed"
                ".* There is no comparison.$",
            )
            self.assertTrue(self.card.status.isVisible())
            self.assertEqual(self.card.notes_row.toggle.text(), "Please read")
            self.assertTrue(self.card.start.isVisible())
            self.open(FLIGHT_SAMPLE)  # without the avionics power, so that it has a note
            result, rows, status = self.card.result, self.rows(), self.card.status.text()
            self.assertIn("The avionics power is 0 W", status)
            self.assertFalse(self.card.status.isVisible())
            self.open(bad)
            self.assertTrue(self.card.status.isVisible())  # a refused file is never only a row
            problem, kept = self.card.status.text().split("\n", 1)
            self.assertIn("The comparison with flight-power.csv is unchanged.", problem)
            self.assertEqual(kept, status)
            self.open(Path(folder) / "missing.ulg")
            self.assertIn(
                "missing.ulg could not be read: No such file or directory. The comparison with",
                self.card.status.text(),
            )
        self.assertIs(self.card.result, result)
        self.assertEqual(self.rows(), rows)
        self.assertTrue(self.card.export.isEnabled())
        self.assertIsNone(QGuiApplication.overrideCursor())
        self.panel.inputs["mass_kg"].setValue(3.6)  # the comparison still follows the inputs
        self.assertIsNot(self.card.result, result)
        self.assertEqual(self.card.status.text(), status)

    def test_a_file_that_fails_names_a_loaded_log_without_a_comparison(self):
        self.open_sample()
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bench.csv"
            bad.write_text("Time (s),Battery voltage (V)\n0,16\n1,16\n", encoding="utf-8")
            self.card.settings["window_s"].setValue(120)
            reason = self.card.status.text()
            self.assertTrue(self.card.status.isVisible())
            self.open(bad)
            problem, kept = self.card.status.text().split("\n", 1)
            self.assertTrue(
                problem.endswith("flight-power.csv is still loaded, but it has no comparison."),
                problem,
            )
            self.assertEqual(kept, reason)
            self.card.settings["window_s"].setValue(20)
            self.open(bad)
            self.assertIn(
                "The comparison with flight-power.csv is unchanged.", self.card.status.text()
            )

    def test_an_unusable_first_airspeed_gives_way_to_the_next(self):
        times = range(41)
        log = dataset(
            times,
            ("True airspeed", "m/s", 15.0, "measured", range(500, 541)),
            ("Indicated airspeed", "m/s", 15.0),
            ("Altitude", "m", 120.0),
            ("Battery voltage", "V", 16.0),
            ("Battery current", "A", 6.0),
            name="half.csv",
        )
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open("half.csv")
        card = self.card
        self.assertIsNotNone(card.result)
        self.assertEqual(card.result.log.airspeed_choice.name, "Indicated airspeed")
        self.assertEqual(
            (card.airspeed.count(), card.airspeed.currentData()), (2, "Indicated airspeed")
        )
        first = card.status.text().splitlines()[0]
        self.assertTrue(
            first.startswith(
                "True airspeed could not be used, so the check uses Indicated airspeed."
            ),
            first,
        )
        self.assertIn("do not overlap for a whole second: airspeed 500.0 to 540.0 s", first)
        card.airspeed.setCurrentIndex(0)
        self.assertIsNone(card.result)
        self.assertTrue(card.status.text().startswith("The signals of half.csv do not overlap"))

    def test_a_log_without_a_window_says_that_it_replaced_the_comparison(self):
        self.open_sample()
        log = dataset(
            range(4),
            ("True airspeed", "m/s", 15.0),
            ("Altitude", "m", 120.0),
            ("Battery voltage", "V", 16.0),
            ("Battery current", "A", 6.0),
            name="short.csv",
        )
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open("short.csv")
            self.assertIsNone(self.card.result)
            first, reason = self.card.status.text().splitlines()[:2]
            self.assertEqual(first, "short.csv has replaced flight-power.csv and its comparison.")
            self.assertIn("overlap for 3 s, less than one window of 20 s", reason)
            self.open("short.csv")  # no comparison is lost this time
            self.assertNotIn("has replaced", self.card.status.text())

    def choose(self, key):
        self.card.flight.setCurrentIndex(self.card.flight.findData(key))
        self.app.processEvents()

    def test_the_flight_list_offers_the_users_own_and_every_measured_flight(self):
        box = self.card.flight
        self.assertEqual(
            [box.itemData(i) for i in range(box.count())], ["", *measured_flights.BUILDERS]
        )
        self.assertEqual(
            [box.itemText(i) for i in range(1, box.count())],
            [flight.title for flight in measured_flights.flights()],
        )
        self.assertTrue(box.isVisible())

    def test_a_measured_flight_uses_its_own_aircraft_and_leaves_the_users_as_it_was(self):
        self.open_sample()
        card = self.card
        card.settings["climb_limit_m_s"].setValue(0.25)
        own = (
            self.chain.case(),
            self.rows(),
            card.provenance.text(),
            card.summary.text(),
            card.check_settings(),
        )
        for flight in measured_flights.flights():
            with self.subTest(flight.key):
                self.choose(flight.key)
                self.assertEqual(
                    card.result, measured_flights.result(flight.key)
                )  # its case, its settings, its log
                self.assertEqual(self.chain.case(), own[0])
                self.assertEqual(card.about.text(), f"{flight.about} {OWN_AIRCRAFT}")
                for text in (
                    flight.credit,
                    *flight.limits,
                    *(item.source for item in flight.inputs),
                ):
                    self.assertIn(escape(text), card.sources.text())
                self.assertIn("at the published drag area", card.summary.text())
                self.assertTrue(
                    self.legend()[0].startswith("Predicted, published drag "), self.legend()[0]
                )
                for widget in (card.about, card.sources, card.chart, card.table, card.settings_box):
                    self.assertTrue(offered(widget), widget)
                for widget in (
                    card.airspeed,
                    card.airspeed_caption,
                    card.use_fit,
                    card.use_battery,
                ):
                    self.assertTrue(
                        widget.isHidden(), widget
                    )  # nothing of the user's to choose or set
                self.assertEqual(offered(card.battery_note), bool(flight.nights))
                searched = isinstance(flight.log, flight_power.FlightLog)
                self.assertEqual(
                    [card.settings[name].isEnabled() for name in ("window_s", "avionics_power_w")],
                    [searched, True],
                )
                self.assertEqual(card.table.isColumnHidden(8), flight.key != "skywalker-x8")
                with patch.object(flight_power, "check", wraps=flight_power.check) as check:
                    self.panel.inputs["mass_kg"].setValue(4.0)  # an input of the user's aircraft
                    self.panel.inputs["mass_kg"].setValue(3.5)
                self.assertEqual(check.call_count, 0)
        self.choose("")
        self.assertEqual(
            (
                self.chain.case(),
                self.rows(),
                card.provenance.text(),
                card.summary.text(),
                card.check_settings(),
            ),
            own,
        )
        self.assertTrue(
            card.airspeed.isVisible()
            and offered(card.use_fit)
            and card.settings["window_s"].isEnabled()
        )
        self.assertTrue(card.about.isHidden() and card.sources.isHidden())
        self.assertIsNone(QGuiApplication.overrideCursor())

    def test_a_measured_flight_without_a_file_of_the_users_leaves_nothing_behind(self):
        card = self.card
        self.choose("skywalker-x8")
        self.assertTrue(card.export.isEnabled())
        card.settings["avionics_power_w"].setValue(10)  # tried on the measured flight only
        self.assertAlmostEqual(
            card.result.bias_w, measured_flights.result("skywalker-x8").bias_w + 10
        )
        self.choose("")
        self.assertIsNone(card.result)
        self.assertFalse(card.export.isEnabled())
        self.assertEqual(card.check_settings(), Settings())
        self.assertTrue(card.start.isVisible())
        self.assertEqual(card.provenance.text(), "")
        for widget in (
            card.status,
            card.readings,
            card.chart,
            card.summary,
            card.use_fit,
            card.battery_note,
            card.use_battery,
            card.table,
            card.about,
            card.sources,
            card.airspeed,
        ):
            self.assertFalse(offered(widget), widget)
        self.chain.inputs["motor_kv_rpm_per_v"].setValue(720)
        self.assertIsNone(card.result)

    def test_opening_a_log_returns_to_the_users_own_flight(self):
        card = self.card
        card.settings["avionics_power_w"].setValue(5.0)
        self.choose("atlantiksolar-curve")
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bench.csv"
            bad.write_text("Time (s),Battery voltage (V)\n0,16\n1,16\n", encoding="utf-8")
            self.open(bad)
        self.assertIn(
            "The comparison with atlantiksolar-power-curve.csv is unchanged.", card.status.text()
        )
        self.assertEqual(card.flight.currentData(), "atlantiksolar-curve")
        self.open(FLIGHT_SAMPLE)
        self.assertEqual(
            (card.flight.currentData(), card.check_settings()), ("", Settings(avionics_power_w=5.0))
        )
        self.assertEqual(card.result.case, self.chain.case())
        self.assertEqual(self.column("Predicted (W)"), ["59.67", "79.56", "110.98", "159.05"])
        self.assertIn("at the entered drag area", card.summary.text())
        self.assertTrue(card.settings["window_s"].isEnabled() and card.sources.isHidden())

    def test_an_airspeed_without_a_comparison_says_so_again_after_a_measured_flight(self):
        log = dataset(
            range(41),
            ("True airspeed", "m/s", 15.0, "measured", range(500, 541)),
            ("Indicated airspeed", "m/s", 15.0),
            ("Altitude", "m", 120.0),
            ("Battery voltage", "V", 16.0),
            ("Battery current", "A", 6.0),
            name="half.csv",
        )
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open("half.csv")
        self.card.airspeed.setCurrentIndex(0)
        self.assertIsNone(self.card.log)
        self.choose("atlantiksolar-dawn")
        self.assertIsNotNone(self.card.result)
        self.choose("")
        self.assertIsNone(self.card.result)
        self.assertTrue(
            self.card.status.text().startswith("The signals of half.csv do not overlap")
        )
        self.card.airspeed.setCurrentIndex(1)
        self.assertEqual(self.card.result.log.airspeed_choice.name, "Indicated airspeed")

    def test_a_table_of_steady_points_is_compared_with_the_users_aircraft(self):
        card = self.card
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.csv"
            path.write_text(
                "True airspeed (m/s);Battery power (W)\n"
                + "".join(
                    f"{v};{true_power_w(v, 0.0, avionics=0):.3f}\n".replace(".", ",")
                    for v in (14, 17, 20)
                ),
                encoding="utf-8",
            )
            self.open(path)
            self.assertIn(
                "Measured signals: True airspeed, Battery power. A table of 3 steady points.",
                card.provenance.text(),
            )
            self.assertIn("The check uses 0 m there", card.status.text())
            self.assertTrue(card.airspeed.isHidden() and offered(card.use_fit))
            self.assertEqual(
                [spin.isEnabled() for spin in card.settings.values()], [False] * 5 + [True]
            )
            self.assertEqual(self.column("Windows"), ["1"] * 3)
            card.use_fit.click()
            self.assertEqual(self.chain.inputs["parasite_drag_area_m2"].value(), 0.0085)
            self.assertLess(card.result.rmse_w, 0.01)
            path.write_text("True airspeed (m/s);Battery power (W)\n14;-5\n", encoding="utf-8")
            self.open(path)
            self.assertIn(
                "report.csv could not be compared. report.csv, CSV line 2: the battery power must be positive, "
                "not -5 W. The comparison with report.csv is unchanged.",
                card.status.text(),
            )
        self.open_sample()
        self.assertTrue(card.airspeed.isVisible() and card.settings["window_s"].isEnabled())

    def note(self):
        return self.card.battery_note.text().replace("\u200b", "")

    def test_a_log_measures_its_battery_and_the_next_one_tests_it(self):
        card, cells = self.card, self.chain.battery_choice
        card.settings["avionics_power_w"].setValue(5.0)
        self.open(EXAMPLES / FIRST)
        battery = flight_battery.measure(flight_battery.trace_of(card.log), 4, 3)
        measured = f"The battery in this flight: {battery.measured_text}"
        self.assertEqual((self.note(), card.durations), (measured, ()))
        self.assertTrue(offered(card.use_battery) and card.use_battery.isEnabled())
        before = cells.count()
        card.use_battery.click()
        self.assertEqual(self.chain.case().cell_profile.fingerprint, battery.fingerprint)
        self.assertEqual((cells.count(), cells.currentText()), (before + 1, f"{FIRST} (4S3P)"))
        self.assertEqual(self.chain.battery_note.text().replace("\u200b", ""), battery.note)
        self.assertEqual(
            self.note(),
            f"{measured}\nThe endurance chain flies on the battery of this flight. Compare another "
            f"flight of the same cells to test how long it lasts.",
        )
        self.assertFalse(card.use_battery.isEnabled())
        self.chain.inputs["parallel_cells"].setValue(
            4
        )  # the chain keeps the battery that it was given
        other = flight_battery.measure(flight_battery.trace_of(card.log), 4, 4)
        self.assertEqual(
            self.note(),
            f"The battery in this flight: {other.measured_text}\nThe endurance chain flies on the "
            f"battery of this flight, measured as a 4S3P pack. Compare another flight of the "
            f"same cells to test how long it lasts.",
        )
        self.assertTrue(card.use_battery.isEnabled())
        self.chain.inputs["parallel_cells"].setValue(3)
        cells.setCurrentIndex(0)
        self.assertEqual(self.note(), measured)
        card.use_battery.click()  # chosen again, not added again
        self.assertEqual((cells.count(), cells.currentIndex()), (before + 1, before))

        self.open(EXAMPLES / SECOND)
        (check,) = card.durations
        self.assertEqual(check.battery.fingerprint, battery.fingerprint)
        self.assertEqual(
            self.note(),
            f"The battery in this flight: {card.battery.measured_text}\n{duration_text(check)}",
        )
        self.assertIn(
            f"The battery measured in {FIRST} gives 26.9 min (−0.7 %) at the flight's own power, 101.3 W on "
            f"average, and 30.5 min (+12.3 %) at the power that the chain predicts, 90.4 W on average.",
            self.note(),
        )
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "check.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                card.export.click()
            self.assertEqual(
                target.read_bytes().decode("utf-8"), flight_power.check_csv(card.result, (check,))
            )
        card.use_fit.click()  # the fitted drag area corrects the chain's time, not the battery's
        self.assertIn(
            "gives 26.9 min (−0.7 %) at the flight's own power, 101.3 W on average, and 26.9 min (",
            self.note(),
        )

    def test_a_log_that_does_not_show_its_battery_says_why(self):
        self.open_sample()  # its voltage falls in a straight line, whatever the current does
        reason = "This log does not measure the battery. The current changed too little"
        self.assertTrue(self.note().startswith(reason), self.note())
        self.assertTrue(offered(self.card.use_battery))
        self.assertFalse(self.card.use_battery.isEnabled())
        self.open(EXAMPLES / FIRST)
        self.chain.inputs["series_cells"].setValue(6)
        self.assertIn("Set Cells in series", self.note())
        self.assertIsNone(self.card.battery)
        self.chain.inputs["series_cells"].setValue(4)
        self.card.use_battery.click()
        self.open(EXAMPLES / SECOND)
        self.assertEqual(len(self.card.durations), 1)
        self.open_sample()
        first, second = self.note().split("\n")
        self.assertTrue(first.startswith(reason), first)
        self.assertTrue(
            second.startswith(
                f"This flight does not test the battery of {FIRST}. The two flights have too "
                f"little of the battery's charge in common,"
            ),
            second,
        )
        self.assertEqual(self.card.durations, ())

    def test_the_flight_tested_has_the_chains_cells(self):
        self.open(EXAMPLES / FIRST)
        self.card.use_battery.click()
        self.open(EXAMPLES / SECOND)
        battery, errors = self.chain.case().cell_profile, []
        for parallel in (3, 4):  # whatever pack measured the battery
            self.chain.inputs["parallel_cells"].setValue(parallel)
            (check,) = self.card.durations
            expected = flight_battery.check_duration(
                flight_battery.trace_of(self.card.log), battery, 4, parallel
            )
            self.assertEqual(
                (check.pack_cells, check.error_pct), ((4, parallel), expected.error_pct)
            )
            errors.append(check.error_pct)
        self.assertGreater(errors[1] - errors[0], 20)

    def test_batteries_of_files_with_one_name_can_be_told_apart(self):
        with tempfile.TemporaryDirectory() as folder:
            for k, name in enumerate((FIRST, SECOND)):
                path = Path(folder) / str(k) / "flight.csv"
                path.parent.mkdir()
                path.write_bytes((EXAMPLES / name).read_bytes())
                self.open(path)
                self.card.use_battery.click()
        cells = self.chain.battery_choice
        self.assertEqual(
            [cells.itemText(cells.count() - k) for k in (2, 1)],
            ["flight.csv (4S3P)", "flight.csv (4S3P) (2)"],
        )

    def test_the_nights_test_each_others_battery(self):
        self.choose("atlantiksolar-nights")
        flight, card = measured_flights.flight("atlantiksolar-nights"), self.card
        self.assertEqual(
            *(
                [flight_battery.duration_columns(check) for check in checks]
                for checks in (card.durations, measured_flights.durations(flight, card.result))
            )
        )
        lines = self.note().split("\n")
        self.assertEqual(
            [line.split("both had, ")[1].split(" took")[0] for line in lines],
            ["night 1 (8.57 m/s)", "night 2 (8.40 m/s)", "night 3 (8.32 m/s)"],
        )
        self.assertIn(
            "The battery measured in night 1 gives 7.25 h (+0.2 %) at the flight's own power, 43.9 W on average",
            lines[1],
        )
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "check.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                card.export.click()
            with open(target, encoding="utf-8", newline="") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(
            [row["duration_battery"] for row in rows], [f"night {n} (6S10P)" for n in (2, 1, 2)]
        )
        card.settings["avionics_power_w"].setValue(
            0
        )  # the chain's time follows the prediction, the battery's does not
        again = self.note().split("\n")
        for old, new in zip(lines, again, strict=True):
            self.assertEqual(old.split(" on average")[0], new.split(" on average")[0])
            self.assertNotEqual(old, new)

    def test_the_airspeed_signal_can_be_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "two.csv"
            two_airspeeds(path)
            self.open(path)
        box = self.card.airspeed
        self.assertEqual(
            [box.itemText(i) for i in range(box.count())],
            ["True airspeed (measured, true)", "Indicated airspeed (measured, indicated)"],
        )
        self.assertEqual(self.column("Airspeed (m/s)")[0], "12.97")
        self.assertNotIn("converted", self.card.status.text())
        box.setCurrentIndex(1)
        self.assertEqual(self.card.result.log.airspeed_choice.name, "Indicated airspeed")
        # (12.973 + 1) m/s x sqrt(rho0 / rho(120 m)), 1.00582
        self.assertEqual(self.column("Airspeed (m/s)")[0], "14.05")
        self.assertIn(
            "converted to true airspeed with the standard atmosphere", self.card.status.text()
        )
        with patch.object(
            flight_power, "read_log", side_effect=ValueError("The signals do not overlap.")
        ):
            box.setCurrentIndex(0)
        self.assertEqual(self.card.status.text(), "The signals do not overlap.")
        self.assertIsNone(self.card.result)
        self.assertEqual(self.card.table.rowCount(), 0)
        box.setCurrentIndex(1)
        self.assertEqual(self.column("Airspeed (m/s)")[0], "14.05")
        self.open_sample()  # a new log replaces the choices
        self.assertEqual(box.count(), 1)

    def test_an_autopilot_estimate_is_named_in_the_box(self):
        seconds = range(41)
        log = dataset(
            seconds,
            ("airspeed_estimate_m_s", "m/s", 15.0, "estimated"),
            ("altitude_m", "m", 120.0),
            ("battery_voltage_v", "V", 16.0),
            ("battery_current_a", "A", 6.0),
            name="px4.ulg",
        )
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open("px4.ulg")
        self.assertEqual(
            self.card.airspeed.currentText(),
            "airspeed_estimate_m_s (autopilot estimate, indicated)",
        )
        self.assertIn(
            "Estimated signals: airspeed_estimate_m_s. Measured signals: altitude_m, battery_voltage_v, "
            "battery_current_a.",
            self.card.provenance.text(),
        )
        self.assertIn("no roll signal", self.card.status.text())

    def test_a_simulators_values_are_not_called_measured(self):
        self.open_sample()
        measured = [self.card.provenance.text(), self.card.summary.text(), *self.legend()]
        self.assertTrue(all("simulated" not in text.lower() for text in measured), measured)
        self.assertEqual(len(self.column("Measured (W)")), 4)
        name = "ArduPilot's simulator (SIM messages in the log)"
        log = measured_import.import_file(FLIGHT_SAMPLE)
        log = replace(log, metadata=(*log.metadata, ("simulator", name)))
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open_sample()
        said = self.card.provenance.text()
        self.assertIn("Simulated signals: True airspeed, Altitude, Battery voltage, ", said)
        self.assertNotIn("easured", said)
        self.assertIn(f"The log comes from {name}. ", self.card.status.text().splitlines()[0])
        self.assertEqual(self.card.airspeed.currentText(), "True airspeed (simulated, true)")
        first = self.card.summary.text().splitlines()[0]
        self.assertTrue(
            first.startswith("Predicted minus simulated at the entered drag area"), first
        )
        self.assertIn("% of the mean simulated power", first)
        self.assertIn("Simulated, less the climb allowance, ± 1 standard deviation", self.legend())
        self.assertEqual(len(self.column("Simulated (W)")), 4)
        self.open_sample()  # a measured log again
        self.assertEqual(
            [self.card.provenance.text(), self.card.summary.text(), *self.legend()], measured
        )
        self.assertEqual(self.card.status.text(), "")
        self.assertEqual(len(self.column("Measured (W)")), 4)

    def test_the_export_writes_the_csv_and_reports_a_failure(self):
        self.open_sample()
        card = self.card
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "check.csv"
            with patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(target), "")
            ) as dialog:
                card.export.click()
            self.assertEqual(dialog.call_args.args[2], "flight-power-comparison.csv")
            self.assertEqual(
                target.read_bytes().decode("utf-8"), flight_power.check_csv(card.result)
            )
            card.settings["avionics_power_w"].setValue(0)  # which the notes point out
            status = card.status.text()
            self.assertTrue(status)
            with patch.object(
                QFileDialog,
                "getSaveFileName",
                return_value=(str(Path(folder) / "no" / "x.csv"), ""),
            ):
                card.export.click()
            self.assertTrue(card.status.text().startswith("Export failed. "))
            self.assertTrue(card.status.text().endswith(status))
            self.assertTrue(card.status.isVisible())

    def test_a_setting_without_a_window_says_so_and_recovers(self):
        with (
            tempfile.TemporaryDirectory() as folder
        ):  # the indicated airspeed has a warning of its own
            path = Path(folder) / "two.csv"
            two_airspeeds(path)
            self.open(path)
        card = self.card
        card.airspeed.setCurrentIndex(1)
        rows = self.rows()
        card.settings["window_s"].setValue(60)
        self.assertIn(
            "No steady window of 60 s was found in the 439 s searched", card.status.text()
        )
        self.assertTrue(card.status.isVisible())
        self.assertIn("two.csv, SHA-256", card.provenance.text())
        self.assertIn("converted to true airspeed", card.status.text())  # the log's own warning
        self.assertIsNone(card.result)
        self.assertEqual((card.summary.text(), card.table.rowCount()), ("", 0))
        self.assertEqual([metric.text() for metric in card.metrics], ["—"] * 3)
        for widget in (card.summary, card.use_fit, card.table):
            self.assertFalse(offered(widget))
        self.assertFalse(card.export.isEnabled() or card.use_fit.isEnabled())
        self.assertTrue(card.settings_box.isVisible())
        card.chart.grab()
        card.settings["window_s"].setValue(20)
        self.assertEqual(self.rows(), rows)
        self.assertTrue(offered(card.table) and card.export.isEnabled())

    def test_an_input_the_check_refuses_clears_the_figures_until_it_is_valid(self):
        self.open_sample()
        with patch.object(flight_power, "check", side_effect=OSError("uiuc_e387.csv is missing")):
            self.panel.inputs["mass_kg"].setValue(4.0)
        self.assertIn("uiuc_e387.csv is missing", self.card.status.text())
        self.assertIsNone(self.card.result)
        self.panel.inputs["mass_kg"].setValue(3.5)
        self.assertEqual(self.column("Predicted (W)")[0], "59.67")

    def test_a_refused_airspeed_shows_its_reason(self):
        self.open_sample()
        self.panel.inputs["mass_kg"].setValue(6.0)
        self.assertEqual(self.rows()[0][3:], ["64.47", "refused", "—", "—", "—"])
        reason = self.card.result.points[0].refusal
        self.assertIn("outside the wing data", reason)
        self.assertIn(reason, self.card.table.item(0, 4).toolTip())
        self.assertIn(reason, self.card.status.text())
        self.assertIn("n = 3 airspeeds.", self.card.summary.text())
        self.assertIsNone(
            self.card.chart.entered[0][1]
        )  # the line starts where the chain has a prediction
        self.assertIsNotNone(self.card.chart.entered[-1][1])
        points, marks = self.card.result.points, self.card.chart.marks()
        # The refused airspeed is drawn too, hollow, at the power that was measured.
        self.assertEqual(marks[0], (points[0].airspeed_m_s, points[0].measured_power_w, None, True))
        self.assertEqual(
            [mark[1:] for mark in marks[1:]],
            [(point.level_power_w, point.scatter_w, False) for point in points[1:]],
        )
        self.assertIn("Measured, no prediction", self.legend())
        self.assertEqual(self.card.metrics[2].text(), "3 of 4")
        self.panel.inputs["mass_kg"].setValue(14.0)
        self.assertEqual(self.column("Predicted (W)"), ["refused"] * 4)
        self.assertEqual([metric.text() for metric in self.card.metrics], ["—", "—", "0 of 4"])
        self.assertIn("no errors and no fit", self.card.summary.text())
        self.assertFalse(self.card.use_fit.isEnabled())
        self.assertTrue(self.card.export.isEnabled())
        self.card.chart.grab()

    def test_the_summary_without_a_fit_or_a_withheld_error(self):
        case = EnduranceCase(propeller=None, propeller_diameter_m=0.30)
        one = summary(flight_power.check(flown_at((15.0,)), case))
        self.assertIn("n = 1 airspeed.", one)
        self.assertIn(
            "No airspeed could be predicted from a fit without it. There is no other airspeed to fit.",
            one,
        )
        turned = "From the measured motor speed, without the drag model: "
        self.assertNotIn(turned, one)
        x8 = summary(measured_flights.result("skywalker-x8"), published=True)
        self.assertIn(
            turned
            + "bias +15.55 W (+8.7 %) and RMSE 15.55 W, n = 1 airspeed. Mean predicted speed is "
            "4,490 rpm against 4,878 rpm measured. The propeller data give 6.52 N of thrust on average, "
            "and the chain requires 4.18 N.",
            x8,
        )
        self.assertIn(
            "Fitted drag area 0.0089 m², in addition to the published drag coefficients.", x8
        )
        none = summary(flight_power.check(flown_at((13.0, 16.0), scale=0.5), case))
        self.assertIn(
            "There is no fitted drag area. No drag area fits: the flight used less power", none
        )
        self.assertNotIn("not a measurement of drag", none)

    def test_a_motor_speed_that_gives_no_power_says_why(self):
        refused = flight_power.check(
            flight_power.read_points(
                b"True airspeed (m/s),Battery power (W),Motor speed (rpm)\n15,100,2000\n18,120,\n",
                "slow.csv",
            ),
            EnduranceCase(propeller=None, propeller_diameter_m=0.30),
        )
        self.assertIn(
            "The measured motor speed gives no power. At 15.0 m/s, 2,000 rpm gives the propeller",
            summary(refused),
        )
        outside = flight_power.check(
            flight_power.read_points(
                b"True airspeed (m/s),Battery power (W),Motor speed (rpm)\n2,100,1000\n", "low.csv"
            ),
            EnduranceCase(propeller=None, propeller_diameter_m=0.30),
        )
        text = summary(outside)  # no prediction from the drag, but one from the motor speed
        self.assertIn("no errors and no fit.\nFrom the measured motor speed", text)
        self.assertNotIn("of thrust on average", text)

    def test_bias_uses_common_airspeeds_even_when_the_two_counts_match(self):
        def compare(shared):
            raw = (
                "True airspeed (m/s),Battery power (W),Motor speed (rpm)\n"
                f"2,100,1000\n{shared}18,900,2000\n"
            )
            return flight_power.check(
                flight_power.read_points(raw.encode(), "mixed.csv"),
                EnduranceCase(propeller=None, propeller_diameter_m=0.30),
                fit=False,
            )

        mixed = compare("15,140,5000\n")
        self.assertEqual((mixed.count, mixed.speed_count), (2, 2))
        self.assertEqual(mixed.paired_points, (mixed.points[1],))
        self.assertIn(
            "On shared airspeeds (n = 1), bias is −73.75 W (−52.7 %) for the chain and "
            "−39.96 W (−28.5 %) at the measured motor speed. Mean predicted speed is "
            "4,487 rpm against 5,000 rpm measured.",
            summary(mixed),
        )
        self.assertIn("no airspeeds in common", summary(compare("")))

    def test_many_refusals_are_counted_and_the_slowest_is_quoted(self):
        result = measured_flights.result("atlantiksolar-curve")
        (quoted,) = refusals(result)
        self.assertIn("no prediction at 4 airspeeds", quoted)
        self.assertTrue(quoted.endswith(result.points[0].refusal))
        self.choose("atlantiksolar-curve")
        self.assertEqual(self.card.status.text().splitlines()[-1], quoted)
        self.assertIn("7.6 m/s", self.card.table.item(3, 4).toolTip())

    def test_the_chart_paints_with_no_one_and_several_points(self):
        case = EnduranceCase(propeller=None, propeller_diameter_m=0.30)
        chart = self.card.chart

        def pixels(result, colour):
            """How many pixels of the chart, painted at 600 x 300, have the colour."""
            chart.set_result(result)
            chart.resize(600, 300)
            image = chart.grab().toImage()
            return sum(
                image.pixelColor(x, y).name() == colour
                for x in range(image.width())
                for y in range(image.height())
            )

        amber, teal = "#bc6b29", "#087b73"
        self.assertEqual(pixels(None, teal), 0)
        one = flight_power.check(flown_at((15.0,), seconds=21), case)
        self.assertIsNone(one.points[0].scatter_w)
        single = pixels(one, amber)
        self.assertGreater(single, 0)
        self.assertGreater(pixels(one, teal), 0)
        self.assertGreater(
            pixels(flight_power.check(flown_at((13.0, 16.0, 19.0)), case), amber), single
        )
        chart.resize(250, 280)  # the legend takes a row for each entry
        self.assertEqual(len(chart._legend(chart.fontMetrics(), 230)), 3)
        self.assertEqual(len(chart._legend(chart.fontMetrics(), 2000)), 1)
        chart.grab()
        turned = measured_flights.result("skywalker-x8")
        with_speed = pixels(turned, teal)
        self.assertEqual(len(chart.speed_marks()), 1)
        with patch.object(type(chart), "speed_marks", return_value=[]):
            self.assertGreater(
                with_speed, pixels(turned, teal) + 40
            )  # the mark and its legend entry

    def test_the_card_fits_the_narrowest_window(self):
        """Every row open, at the width that the smallest window leaves for a page."""
        self.enterContext(themed(self.app))
        self.panel.resize(690, 560)
        open_rows(self.card)
        area = page.scrolling_page(self.card)

        def check(name):
            for _ in range(5):  # a new width reaches the page through one layout after another
                self.app.processEvents()
            self.assertEqual(squeezed(self.card), [], name)
            self.assertEqual(area.horizontalScrollBar().maximum(), 0, name)
            self.assertLessEqual(self.card.width(), area.viewport().width(), name)
            self.assertEqual(cut_cells(self.card), [], name)

        self.open_sample()
        check("the sample")
        self.assertEqual(self.card.status.textFormat(), Qt.PlainText)
        self.assertEqual(self.card.provenance.textFormat(), Qt.PlainText)
        with tempfile.TemporaryDirectory() as folder:
            name = "a_very_long_log_name_" * 6 + ".csv"  # nothing in it where a line could break
            shutil.copy(FLIGHT_SAMPLE, Path(folder) / name)
            self.open(Path(folder) / name)
        self.assertIsNotNone(self.card.result)
        self.assertIn(name, self.card.provenance.text().replace("\u200b", ""))
        check("a long file name")
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(EXAMPLES / FIRST, Path(folder) / name)
            self.open(Path(folder) / name)
        self.card.use_battery.click()  # the chain names the file too
        self.assertIn(name, self.chain.battery_choice.currentText())
        check("a long battery name")
        for key in measured_flights.BUILDERS:
            self.choose(key)
            check(key)


if __name__ == "__main__":
    unittest.main()
