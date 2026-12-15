import csv
import hashlib
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QFileDialog, QScrollArea

from aerostudio import endurance, flight_power
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.endurance import EnduranceCase
from aerostudio.flight_power import Settings
from aerostudio.flight_power_panel import summary
from tests.test_flight_power import (
    FLIGHT_SAMPLE, PINNED_AREA_M2, PINNED_POINTS, PINNED_STATISTICS, dataset, flown_at,
)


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
        return [[table.item(row, column).text() for column in range(table.columnCount())]
                for row in range(table.rowCount())]

    def column(self, title):
        titles = [self.card.table.horizontalHeaderItem(i).text().replace("\n", " ") for i in range(8)]
        return [row[titles.index(title)] for row in self.rows()]

    def test_the_card_starts_with_only_its_button(self):
        card = self.card
        self.assertTrue(card.open_button.isVisible())
        for widget in (card.airspeed, card.airspeed_caption, card.settings_box, card.status, card.chart, card.summary,
                       card.use_fit, card.table):
            self.assertTrue(widget.isHidden(), widget)
        self.assertFalse(card.export.isEnabled())
        self.assertEqual(card.check_settings(), Settings())
        self.chain.inputs["motor_kv_rpm_per_v"].setValue(720)  # an input above, with no log to compare
        self.assertIsNone(card.result)
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            card.open_button.click()  # cancelled
        self.assertTrue(card.status.isHidden())

    def test_the_sample_fills_the_card_with_the_modules_figures(self):
        self.open_sample()
        card = self.card
        self.assertEqual(card.result.case, self.chain.case())
        self.assertEqual(self.column("Airspeed (m/s)"), ["12.97", "15.95", "18.96", "21.99"])
        self.assertEqual(self.column("Windows"), ["4"] * 4)
        self.assertEqual(self.column("Climb (m/s)"), ["+0.00", "+0.03", "+0.02", "+0.00"])
        self.assertEqual(self.column("Measured (W)"), ["64.47 ± 0.92", "88.30 ± 1.29", "125.47 ± 1.54", "182.05 ± 1.00"])
        self.assertEqual(self.column("Predicted (W)"), ["59.67", "79.56", "110.98", "159.05"])
        self.assertEqual(self.column("Difference (W)"), ["−4.79", "−8.74", "−14.49", "−23.00"])
        self.assertEqual(self.column("Difference (%)"), ["−7.4", "−9.9", "−11.5", "−12.6"])
        self.assertEqual(self.column("Withheld error (W)"), ["+0.50", "+0.29", "+0.16", "−0.76"])
        bias, rmse, fitted, withheld = PINNED_STATISTICS
        mean = sum(point[1] for point in PINNED_POINTS) / 4
        lines = card.summary.text().splitlines()
        self.assertEqual(lines[0], f"Predicted minus measured at the entered drag area: bias −{-bias:.2f} W "
                                   f"(−{-100 * bias / mean:.1f} % of the mean measured power) and RMSE {rmse:.2f} W "
                                   f"({100 * rmse / mean:.1f} %), n = 4 airspeeds.")
        self.assertEqual(lines[1], f"Fitted drag area {PINNED_AREA_M2:.4f} m², against 0.0060 m² entered. It leaves an "
                                   f"RMSE of {fitted:.2f} W, n = 4.")
        self.assertEqual(lines[2], f"Each airspeed predicted from a fit without it: RMSE {withheld:.2f} W, n = 4.")
        self.assertIn("not a measurement of drag", lines[3])
        digest = hashlib.sha256(FLIGHT_SAMPLE.read_bytes()).hexdigest()
        self.assertEqual(card.status.text(), (
            f"flight-power.csv, SHA-256 {digest[:12]}…. Measured signals: True airspeed, Altitude, Battery voltage, "
            "Battery current, Roll. 16 steady windows of 20 s in the 439 s searched, at 4 airspeeds."))
        self.assertEqual(card.airspeed.currentText(), "True airspeed (measured, true)")
        self.assertEqual(card.chart.result, card.result)
        self.assertEqual((card.chart.entered, card.chart.fitted), tuple(
            flight_power.power_curve(card.result, area) for area in (0.006, card.result.fitted_drag_area_m2)))
        for widget in (card.airspeed, card.settings_box, card.status, card.chart, card.summary, card.use_fit, card.table):
            self.assertTrue(widget.isVisible(), widget)
        self.assertTrue(card.export.isEnabled())
        self.assertIsNone(QGuiApplication.overrideCursor())
        card.settings["avionics_power_w"].setValue(0)
        self.assertIn("The avionics power is 0 W", card.status.text())

    def test_inputs_above_compare_again_once_and_without_the_file(self):
        self.open_sample()
        before = self.card.result
        with patch.object(flight_power, "check", wraps=flight_power.check) as check, \
                patch.object(flight_power, "read_log", wraps=flight_power.read_log) as read:
            self.panel.inputs["mass_kg"].setValue(4.0)
            self.assertEqual(check.call_count, 1)
            self.assertGreater(self.card.result.points[0].predicted_power_w, before.points[0].predicted_power_w)
            self.assertNotEqual(self.column("Predicted (W)")[0], "59.67")
            self.chain.changed.emit()  # nothing differs, so nothing is computed
            self.panel.inputs["speed_m_s"].setValue(20.0)  # the study's own airspeed is not the flight's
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
        card.use_fit.click()
        self.assertEqual(spin.value(), 0.0086)
        self.assertGreater(endurance.chain(self.chain.case(), 15.0).value("Pack power"), pack_power + 5)
        self.assertLess(abs(card.result.bias_w), 0.3)
        self.assertEqual(self.column("Predicted (W)"), ["64.98", "88.62", "125.68", "181.91"])
        self.assertFalse(card.use_fit.isEnabled())  # the fit, rounded as the input rounds it, is what is entered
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
            self.assertRegex(self.card.status.text(), "^bench.csv could not be compared. bench.csv has no airspeed"
                                                      ".* There is no comparison.$")
            self.assertTrue(self.card.status.isVisible())
            self.assertTrue(self.card.settings_box.isHidden())
            self.open_sample()
            result, rows, status = self.card.result, self.rows(), self.card.status.text()
            self.open(bad)
            problem, kept = self.card.status.text().split("\n", 1)
            self.assertIn("The comparison with flight-power.csv is unchanged.", problem)
            self.assertEqual(kept, status)
            self.open(Path(folder) / "missing.ulg")
            self.assertIn("missing.ulg could not be read: No such file or directory. The comparison with",
                          self.card.status.text())
        self.assertIs(self.card.result, result)
        self.assertEqual(self.rows(), rows)
        self.assertTrue(self.card.export.isEnabled())
        self.assertIsNone(QGuiApplication.overrideCursor())
        self.panel.inputs["mass_kg"].setValue(3.6)  # the comparison still follows the inputs
        self.assertIsNot(self.card.result, result)
        self.assertEqual(self.card.status.text(), status)

    def test_the_airspeed_signal_can_be_changed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "two.csv"
            two_airspeeds(path)
            self.open(path)
        box = self.card.airspeed
        self.assertEqual([box.itemText(i) for i in range(box.count())],
                         ["True airspeed (measured, true)", "Indicated airspeed (measured, indicated)"])
        self.assertEqual(self.column("Airspeed (m/s)")[0], "12.97")
        self.assertNotIn("converted", self.card.status.text())
        box.setCurrentIndex(1)
        self.assertEqual(self.card.result.log.airspeed_choice.name, "Indicated airspeed")
        # (12.973 + 1) m/s x sqrt(rho0 / rho(120 m)), 1.00582
        self.assertEqual(self.column("Airspeed (m/s)")[0], "14.05")
        self.assertIn("converted to true airspeed with the standard atmosphere", self.card.status.text())
        with patch.object(flight_power, "read_log", side_effect=ValueError("The signals do not overlap.")):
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
        log = dataset(seconds, ("airspeed_estimate_m_s", "m/s", 15.0, "estimated"), ("altitude_m", "m", 120.0),
                      ("battery_voltage_v", "V", 16.0), ("battery_current_a", "A", 6.0), name="px4.ulg")
        with patch("aerostudio.measured_import.import_file", return_value=log):
            self.open("px4.ulg")
        self.assertEqual(self.card.airspeed.currentText(),
                         "airspeed_estimate_m_s (autopilot estimate, indicated)")
        self.assertIn("Estimated signals: airspeed_estimate_m_s. Measured signals: altitude_m, battery_voltage_v, "
                      "battery_current_a.", self.card.status.text())
        self.assertIn("no roll signal", self.card.status.text())

    def test_the_export_writes_the_csv_and_reports_a_failure(self):
        self.open_sample()
        card = self.card
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "check.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")) as dialog:
                card.export.click()
            self.assertEqual(dialog.call_args.args[2], "flight-power-comparison.csv")
            self.assertEqual(target.read_bytes().decode("utf-8"), flight_power.check_csv(card.result))
            status = card.status.text()
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(Path(folder) / "no" / "x.csv"), "")):
                card.export.click()
            self.assertTrue(card.status.text().startswith("Export failed. "))
            self.assertTrue(card.status.text().endswith(status))

    def test_a_setting_without_a_window_says_so_and_recovers(self):
        with tempfile.TemporaryDirectory() as folder:  # the indicated airspeed has a warning of its own
            path = Path(folder) / "two.csv"
            two_airspeeds(path)
            self.open(path)
        card = self.card
        card.airspeed.setCurrentIndex(1)
        rows = self.rows()
        card.settings["window_s"].setValue(60)
        self.assertIn("No steady window of 60 s was found in the 439 s searched", card.status.text())
        self.assertIn("two.csv, SHA-256", card.status.text())
        self.assertIn("converted to true airspeed", card.status.text())  # the log's own warning
        self.assertIsNone(card.result)
        self.assertEqual((card.summary.text(), card.table.rowCount()), ("", 0))
        for widget in (card.summary, card.use_fit, card.table):
            self.assertTrue(widget.isHidden())
        self.assertFalse(card.export.isEnabled() or card.use_fit.isEnabled())
        self.assertTrue(card.settings_box.isVisible())
        card.chart.grab()
        card.settings["window_s"].setValue(20)
        self.assertEqual(self.rows(), rows)
        self.assertTrue(card.table.isVisible() and card.export.isEnabled())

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
        self.assertIsNone(self.card.chart.entered[0][1])  # the line starts where the chain has a prediction
        self.assertIsNotNone(self.card.chart.entered[-1][1])
        self.panel.inputs["mass_kg"].setValue(14.0)
        self.assertEqual(self.column("Predicted (W)"), ["refused"] * 4)
        self.assertIn("no errors and no fit", self.card.summary.text())
        self.assertFalse(self.card.use_fit.isEnabled())
        self.assertTrue(self.card.export.isEnabled())
        self.card.chart.grab()

    def test_the_summary_without_a_fit_or_a_withheld_error(self):
        case = EnduranceCase(propeller=None, propeller_diameter_m=0.30)
        one = summary(flight_power.check(flown_at((15.0,)), case))
        self.assertIn("n = 1 airspeed.", one)
        self.assertIn("No airspeed could be predicted from a fit without it. There is no other airspeed to fit.", one)
        none = summary(flight_power.check(flown_at((13.0, 16.0), scale=0.5), case))
        self.assertIn("There is no fitted drag area. No drag area fits: the flight used less power", none)
        self.assertNotIn("not a measurement of drag", none)

    def test_the_chart_paints_with_no_one_and_several_points(self):
        case = EnduranceCase(propeller=None, propeller_diameter_m=0.30)
        chart = self.card.chart

        def pixels(result, colour):
            """How many pixels of the chart, painted at 600 x 300, have the colour."""
            chart.set_result(result)
            chart.resize(600, 300)
            image = chart.grab().toImage()
            return sum(image.pixelColor(x, y).name() == colour for x in range(image.width())
                       for y in range(image.height()))

        amber, teal = "#bc6b29", "#087b73"
        self.assertEqual(pixels(None, teal), 0)
        one = flight_power.check(flown_at((15.0,), seconds=21), case)
        self.assertIsNone(one.points[0].scatter_w)
        single = pixels(one, amber)
        self.assertGreater(single, 0)
        self.assertGreater(pixels(one, teal), 0)
        self.assertGreater(pixels(flight_power.check(flown_at((13.0, 16.0, 19.0)), case), amber), single)
        chart.resize(250, 280)  # the legend takes a row for each entry
        self.assertEqual(len(chart._legend(chart.fontMetrics(), 230)), 3)
        self.assertEqual(len(chart._legend(chart.fontMetrics(), 2000)), 1)
        chart.grab()

    def test_the_card_does_not_widen_the_page(self):
        self.open_sample()
        content = self.panel.findChild(QScrollArea).widget()

        def narrowest():
            self.app.processEvents()
            return content.minimumSizeHint().width()

        with_card = narrowest()
        self.card.hide()
        without_card = narrowest()
        self.card.show()
        self.assertLessEqual(with_card, without_card)
        self.assertEqual(self.card.table.horizontalScrollBar().maximum(), 0)  # every column is in view at 900 px
        self.assertEqual(self.card.status.textFormat(), Qt.PlainText)


if __name__ == "__main__":
    unittest.main()
