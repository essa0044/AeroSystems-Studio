"""Read the standalone engineering report as HTML and reopen its optional experiment."""

import base64
import os
import re
import tempfile
import unittest
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtWidgets import QApplication, QFileDialog

from aerostudio import aero_experiment, aero_report, flight_power, flight_validation
from aerostudio import measured_flights, vsp_geometry, vsp_geometry_panel
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aero_codec import EXAMPLES, battery, plane
from tests.test_endurance import stand_fit
from tests.test_flight_power import CASE, FLIGHT_SAMPLE, flight, sample_log
from tests.test_flight_validation import table

DEFAULT = "(assumed, Studio's default)"
UNRECORDED = "(source not recorded)"
DOCS = Path(__file__).resolve().parents[1] / "docs"
TUNNEL = "UIUC wind-tunnel measurements of the clean E387 section"
RW3 = "NASA RW3 reference cell (measured, Studio's default)"


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags, self.links, self.words = [], [], []
        self.rows, self.cell = [], None
        self.feed(source)
        self.close()
        self.text = " ".join(self.words)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "tr":
            self.rows.append([])
        elif tag in ("th", "td"):
            self.cell = ""
        for key, value in attrs:
            if key in ("src", "href"):
                self.links.append(value)
            if key.startswith("on"):
                raise AssertionError("Unexpected event handler")

    def handle_endtag(self, tag):
        if tag in ("th", "td"):
            self.rows[-1].append(self.cell)
            self.cell = None

    def handle_data(self, data):
        self.words.append(data)
        if self.cell is not None:
            self.cell += data

    def named(self, name):
        """The cells after the name in every table row of that name."""
        return [cells[1:] for cells in self.rows if cells[0] == name]

    def inputs(self):
        """Every table of model inputs as {input: value and basis}, the active design's first."""
        starts = [i for i, row in enumerate(self.rows) if row == ["Model input", "Value and basis"]]
        return [dict(self.rows[i + 1 : i + 10]) for i in starts]


class EngineeringReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.bar = self.panel.experiment

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def report(self, include=False):
        return Document(aero_report.render(self.panel, include_experiment=include))

    def test_partial_report_is_offline_and_does_not_change_the_experiment(self):
        source = aero_report.render(self.panel)
        doc = Document(source)
        self.assertIn("@media print", source)
        self.assertIn("default-src 'none'", source)
        self.assertFalse({"script", "iframe", "img", "object", "form", "link"} & set(doc.tags))
        self.assertEqual(doc.links, [])
        self.assertNotIn("base64,", source)
        for label in ("No frozen prediction", "No current design sweep", "114.46 min", "K/W"):
            self.assertIn(label, doc.text)
        self.assertFalse(self.bar.dirty())

    def test_worked_flights_and_partial_stages(self):
        box = self.panel.flight_power.flight
        box.setCurrentIndex(box.findData("atlantiksolar-curve"))
        self.bar.freeze()
        self.assertIn("Flight A pending", self.report().text)
        self.bar.fit()
        self.assertIn("Flight B pending", self.report().text)
        self.assertIn("shaft rpm", self.bar.score.text())
        self.bar.test_second()
        self.assertIn("averaged table", self.bar.notes.text())
        self.panel.inputs["mass_kg"].setValue(4.2)
        text = self.report().text
        saved = self.bar.data()["validation"]
        for token in (
            "4.2 kg",
            "Matched-flight evidence",
            "Incomplete matched-flight evidence",
            "Original prediction",
            "Flight A",
            "Flight B",
            "6.97 W",
            "2.89 W",
            "7 of 7",
            "Withheld",
            "Measured",
            saved["prediction_sha256"],
            saved["first"]["sha256"],
            saved["second"]["sha256"],
            f"{self.bar.record.first.fitted_drag_area_m2:.6f} m²",
            f"{self.bar.record.predicted.points[0].predicted_power_w:.2f}",
        ):
            self.assertIn(token, text)

    def test_every_input_of_an_untouched_design_is_studios_default(self):
        self.assertEqual(
            self.report().inputs(),
            [
                {
                    "Aircraft": f"3.5 kg · altitude 0 m {DEFAULT}",
                    "Drag model": f"{TUNNEL} (Studio's default)",
                    "Reference area": f"0.4 m² · chord 0.2 m · span efficiency 0.85 {DEFAULT}",
                    "Extra drag area": f"0.006000 m² {DEFAULT}",
                    "Propeller": "UIUC APC Thin Electric 12×8 (measured curve, Studio's default); "
                    "diameter 0.3048 m (of the tested propeller)",
                    "Motor": f"1 motor · 700 rpm/V · 0.6 A no load · 0.1 Ω {DEFAULT}",
                    "Controller": f"Efficiency 95.00% {DEFAULT}",
                    "Battery": f"4 in series · 3 in parallel {DEFAULT}; {RW3}",
                    "Battery bay": f"Conductance 0.5 W/K {DEFAULT}",
                }
            ],
        )

    def test_an_entered_input_is_not_called_assumed(self):
        card, wing = self.panel.endurance.inputs, self.panel.inputs
        for name, value in (
            ("motor_kv_rpm_per_v", 900),
            ("motor_no_load_current_a", 0.9),
            ("motor_resistance_ohm", 0.2),
            ("controller_efficiency", 0.8),
            ("bay_conductance_w_per_k", 1.5),
            ("series_cells", 6),
        ):
            card[name].setValue(value)
        wing["area_m2"].setValue(0.5)
        self.bar.freeze()
        entered = {
            "Reference area": f"0.5 m² {UNRECORDED}; chord 0.2 m · span efficiency 0.85 {DEFAULT}",
            "Motor": f"1 motor {DEFAULT}; 900 rpm/V · 0.9 A no load · 0.2 Ω {UNRECORDED}",
            "Controller": f"Efficiency 80.00% {UNRECORDED}",
            "Battery": f"6 in series {UNRECORDED}; 3 in parallel {DEFAULT}; {RW3}",
            "Battery bay": f"Conductance 1.5 W/K {UNRECORDED}",
        }
        for shown in self.report().inputs():  # the active design and the frozen prediction
            self.assertEqual(shown, shown | entered)
        # A value between two of another basis stands alone, and a row of one basis is short again.
        card["motor_no_load_current_a"].setValue(0.6)
        card["motors"].setValue(2)
        card["parallel_cells"].setValue(2)
        wing["chord_m"].setValue(0.25)
        wing["span_efficiency"].setValue(0.9)
        active, frozen = self.report().inputs()
        self.assertEqual(
            active,
            active
            | {
                "Reference area": f"0.5 m² · chord 0.25 m · span efficiency 0.9 {UNRECORDED}",
                "Motor": f"2 motors · 900 rpm/V {UNRECORDED}; 0.6 A no load {DEFAULT}; 0.2 Ω {UNRECORDED}",
                "Battery": f"6 in series · 2 in parallel {UNRECORDED}; {RW3}",
            },
        )
        self.assertEqual(frozen, frozen | entered)

    def test_an_entered_thermal_resistance_is_not_called_assumed(self):
        self.panel.endurance.drive_inputs["motor_k_per_w"].setValue(1.5)
        doc = self.report()
        head = next(row for row in doc.rows if row[0] == "Device")
        self.assertEqual(head[1], "Thermal resistance (K/W)")
        devices = [doc.named(name)[1][0] for name in ("Motor", "Controller")]
        self.assertEqual(devices, [f"1.5 {UNRECORDED}", f"4 {DEFAULT}"])

    def test_the_propeller_row_separates_the_curve_from_the_diameter(self):
        card = self.panel.endurance
        diameter, path = card.inputs["propeller_diameter_m"], EXAMPLES / "propellers"
        path /= "synthetic-12x8-uiuc-format.txt"

        def shown():
            return self.report().inputs()[0]["Propeller"]

        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
            card.load_propeller.click()
        curve = f"Measured curve (imported from {path.name})"
        self.assertEqual(shown(), f"{curve}; diameter 0.3 m {DEFAULT}")
        diameter.setValue(0.25)
        self.assertEqual(shown(), f"{curve}; diameter 0.25 m {UNRECORDED}")
        card.propeller_choice.setCurrentIndex(0)  # its name says that it is assumed
        self.assertEqual(shown(), f"Assumed generic propeller; diameter 0.25 m {UNRECORDED}")
        card.propeller_choice.setCurrentIndex(1)  # the APC propeller locks its own diameter
        curve = "UIUC APC Thin Electric 12×8 (measured curve, Studio's default)"
        self.assertEqual(shown(), f"{curve}; diameter 0.3048 m (of the tested propeller)")
        diameter.setValue(0.25)  # only a script can do this
        self.assertEqual(shown(), f"{curve}; diameter 0.25 m {UNRECORDED}")

    def test_a_thrust_stand_fit_is_the_basis_of_what_it_gives(self):
        card = self.panel.endurance
        card.propeller_choice.setCurrentIndex(0)
        card.apply_fit(stand_fit(diameter_m=0.28))
        card.inputs["motors"].setValue(2)
        shown = self.report().inputs()[0]
        fit = "(combined thrust-stand fit from thrust-stand-sweep.csv)"
        scaled = "Generic propeller (assumed shape, measured static point)"
        self.assertEqual(
            shown,
            shown
            | {
                "Motor": f"2 motors {UNRECORDED}; 763.244 rpm/V · 0.61241 A no load · 0.086666 Ω {fit}",
                "Controller": "Losses included in the combined motor fit",
                "Propeller": f"{scaled}; diameter 0.28 m (of the tested propeller)",
            },
        )
        card.inputs["propeller_diameter_m"].setValue(0.25)
        shown = self.report().inputs()[0]["Propeller"]
        self.assertEqual(shown, f"{scaled}; diameter 0.25 m {UNRECORDED}")
        card.inputs["propeller_diameter_m"].setValue(0.28)
        card.propeller_choice.setCurrentIndex(0)  # the fit's diameter stays, and nobody typed it
        shown = self.report().inputs()[0]["Propeller"]
        self.assertEqual(shown, f"Assumed generic propeller; diameter 0.28 m {UNRECORDED}")
        card.clear_fit.click()
        shown = self.report().inputs()[0]["Motor"]
        self.assertEqual(
            shown, f"2 motors {UNRECORDED}; 700 rpm/V · 0.6 A no load · 0.1 Ω {DEFAULT}"
        )

    def test_a_cell_profile_says_what_it_was_measured_on(self):
        card = self.panel.endurance
        card.battery_choice.setCurrentIndex(1)
        pack = f"4 in series · 3 in parallel {DEFAULT}; "
        label = card.case().cell_profile.label
        self.assertEqual(
            self.report().inputs()[0]["Battery"],
            f"{pack}{label} (fitted on 2 discharge recordings)",
        )
        card.use_battery(battery())
        label = card.case().cell_profile.label
        self.assertIn("measured in flight", label)
        self.assertEqual(self.report().inputs()[0]["Battery"], pack + label)

    def test_the_mass_and_extra_drag_area_say_where_they_come_from(self):
        card, area = self.panel.flight_power, self.panel.endurance.inputs["parasite_drag_area_m2"]

        def stated(doc):
            return doc.named("Aircraft"), doc.named("Extra drag area")

        self.assertEqual(
            stated(self.report()),
            ([[f"3.5 kg · altitude 0 m {DEFAULT}"]], [[f"0.006000 m² {DEFAULT}"]]),
        )
        self.panel.inputs["mass_kg"].setValue(4.2)
        self.panel.inputs["altitude_m"].setValue(300)
        area.setValue(0.0075)
        self.assertEqual(
            stated(self.report()),
            (
                [[f"4.2 kg · altitude 300 m {UNRECORDED}"]],
                [[f"0.007500 m² {UNRECORDED}"]],
            ),
        )
        self.panel.reset()
        area.setValue(0.006)
        card.log = sample_log()
        card.update_check()
        self.bar.freeze()
        card.use_fit.click()  # fitted on a flight, but there is no flight A yet
        fitted = f"{area.value():.6f} m²"
        self.assertEqual(
            self.report().named("Extra drag area"),
            [
                [f"{fitted} (fitted on the working flight, flight-power.csv)"],
                [f"0.006000 m² {DEFAULT}"],
            ],
        )
        self.bar.fit()  # the frozen prediction keeps its own area and basis
        self.assertEqual(
            self.report().named("Extra drag area"),
            [[f"{fitted} (fitted on flight A, flight-power.csv)"], [f"0.006000 m² {DEFAULT}"]],
        )
        # Frozen again with the fitted area: the "original" prediction then holds flight A's own fit.
        self.bar._display(None)
        self.bar.freeze()
        self.bar.fit()
        self.assertEqual(
            self.report().named("Extra drag area"),
            2 * [[f"{fitted} (fitted on flight A, flight-power.csv)"]],
        )
        # The applied area stays when another flight is opened. Nothing here shows where it came from.
        self.bar._display(None)
        card.log = table("15,100,120,0,15\n20,150,120,0,15\n")
        card.update_check()
        self.assertIsNotNone(card.result.fitted_drag_area_m2)
        self.assertEqual(self.report().named("Extra drag area"), [[f"{fitted} {UNRECORDED}"]])

    def test_a_polar_and_an_imported_mass_state_their_basis(self):
        area = self.panel.endurance.inputs["parasite_drag_area_m2"]
        self.panel.endurance.apply_aircraft_polar(plane())
        self.assertEqual(
            self.report().named("Extra drag area"),
            [["0.000000 m² (assumed, none added to the whole-aircraft drag)"]],
        )
        self.assertEqual(
            self.report().named("Reference area"),
            [["0.4 m² (for the whole-aircraft drag, source not recorded)"]],
        )
        area.setValue(0.002)
        self.assertIn(UNRECORDED, self.report().named("Extra drag area")[0][0])
        mass = vsp_geometry.MassProperties(
            "wing mass.txt", "0" * 64, "m", "kg", 4.126, 0.1, 0.0, 0.0
        )
        reference = vsp_geometry.Reference(
            "wing.vsp3", "1" * 64, 4, "ID", "Wing", "m", 0.6, 3.0, 0.22, vsp_geometry.MAC_SAVED,
            mass, True,
        )  # fmt: skip
        vsp_geometry_panel.apply_reference(self.panel, reference)
        self.assertEqual(
            self.report().named("Aircraft"),
            [[f"4.13 kg (imported from wing mass.txt); altitude 0 m {DEFAULT}"]],
        )
        self.panel.endurance.clear_aircraft_polar.click()
        wing, kept = "(imported from wing.vsp3)", f"span efficiency 0.85 {DEFAULT}"
        self.assertEqual(
            self.report().named("Reference area"), [[f"0.6 m² · chord 0.2 m {wing}; {kept}"]]
        )
        self.bar.freeze()  # the frozen design keeps these values when another wing is imported
        other = replace(reference, source_name="other.vsp3", area_m2=0.7)
        vsp_geometry_panel.apply_reference(self.panel, other)
        self.assertEqual(
            [row[0].split(";")[0] for row in self.report().named("Reference area")],
            ["0.7 m² · chord 0.233 m (imported from other.vsp3)", f"0.6 m² {UNRECORDED}"],
        )
        self.bar._display(None)
        vsp_geometry_panel.apply_reference(self.panel, reference)
        self.panel.inputs["mass_kg"].setValue(5)  # an edit after the import is the user's own
        self.panel.inputs["area_m2"].setValue(0.61)
        self.assertIn(f"5 kg {UNRECORDED}", self.report().named("Aircraft")[0][0])
        self.assertEqual(
            self.report().named("Reference area"),
            [[f"0.61 m² {UNRECORDED}; chord 0.2 m {wing}; {kept}"]],
        )

    def test_a_measured_aircraft_keeps_the_basis_of_its_own_list(self):
        box = self.panel.flight_power.flight
        box.setCurrentIndex(box.findData("atlantiksolar-dawn"))
        self.bar.freeze()
        box.setCurrentIndex(box.findData("atlantiksolar-curve"))
        doc = self.report()
        reference = "(reference, each point has its recorded altitude)"
        self.assertEqual(
            doc.named("Aircraft")[1:],
            [
                [f"6.93 kg (published); altitude 578 m {reference}"],
                ["6.93 kg (published); altitude 578 m (assumed)"],
            ],
        )
        unlisted = "(not in the list below)"
        for shown in doc.inputs()[1:]:
            self.assertEqual(
                shown,
                shown
                | {
                    "Drag model": f"{TUNNEL} (assumed)",
                    "Reference area": "1.73545 m² · chord 0.305 m · span efficiency 0.92 (published)",
                    "Propeller": "UIUC Aero-Naut CAM folding 11×10, 5,019 rpm · diameter 0.66 m (assumed)",
                    "Motor": f"1 motor {DEFAULT}; 94 rpm/V (published); 0.3 A no load · 0.38 Ω (assumed)",
                    "Controller": "Efficiency 95.00% (assumed)",
                    "Battery": f"6 in series · 10 in parallel {unlisted}; {RW3}",
                    "Battery bay": f"Conductance 0.5 W/K {DEFAULT}",
                },
            )
        self.assertEqual(doc.named("Extra drag area")[1:], 2 * [["0.011600 m² (published)"]])
        box.setCurrentIndex(box.findData("skywalker-x8"))
        doc = self.report()
        self.assertEqual(
            doc.named("Aircraft")[2], [f"3.73 kg (published); altitude 120 m {reference}"]
        )
        shown = doc.inputs()[2]
        self.assertTrue(shown["Drag model"].endswith("m/s."))  # its own words name the wind tunnel
        self.assertEqual(
            shown,
            shown
            | {
                "Reference area": "0.75 m² (published)",
                "Propeller": "NTNU's fit of the Aero-Naut CAM folding 14×8 · diameter 0.3556 m (measured)",
                "Motor": f"1 motor {DEFAULT}; 608 rpm/V (published); 1.6 A no load (assumed); 0.017 Ω (published)",
                "Battery": f"4 in series · 10 in parallel {unlisted}; {RW3}",
            },
        )
        self.assertEqual(
            doc.named("Extra drag area")[2], ["0.000000 m² (none added to the whole-aircraft drag)"]
        )
        # The table must know every name in the lists, or it would call a listed input unlisted.
        known = {name for names in aero_report.LISTED.values() for name in names}
        elsewhere = {"Drag", "Avionics power", "Altitude and battery voltage"}  # not in this table
        for example in measured_flights.flights():  # a new one must list its mass and drag area too
            self.assertLessEqual({item.name for item in example.inputs} - known, elsewhere)
            basis = aero_report._basis(self.panel, example.case, example)
            self.assertTrue(basis["mass_kg"] and basis["parasite_drag_area_m2"], example.key)
            self.assertNotIn(unlisted[1:-1], (basis["mass_kg"], basis["parasite_drag_area_m2"]))

    def test_point_tables_name_the_predictions_and_the_flight_they_were_fitted_on(self):
        box = self.panel.flight_power.flight
        box.setCurrentIndex(box.findData("atlantiksolar-curve"))
        self.bar.freeze()
        self.bar.fit()
        self.bar.test_second()
        heads = [row for row in self.report().rows if row[:2] == ["#", "Airspeed (m/s)"]]
        self.assertEqual(len(heads), 3)  # flight A, flight B and the working flight
        for head, flown in zip(heads, ("A", "A", "this flight"), strict=True):
            self.assertEqual(
                head[2:7],
                [
                    "Measured (W)",
                    "Predicted, original (W)",
                    "Error, original (W)",
                    f"Predicted, fitted on {flown} (W)",
                    f"Error, fitted on {flown} (W)",
                ],
            )
        self.assertEqual([len(head) for head in heads], [8, 7, 8])
        self.assertEqual(heads[0][7], "Predicted, withheld (W)")
        # Lab 5 and its teaching notes tell students which columns to copy
        lab, key = (
            (DOCS / name).read_text(encoding="utf-8")
            for name in ("lab-05-report.md", "teaching-05-report.md")
        )
        copied = re.search(
            r"Copy \*\*(.+?)\*\* and \*\*(.+?)\*\* from the report’s Flight B table", lab
        )
        self.assertEqual([heads[1].index(name) for name in copied.groups()], [4, 6])
        self.assertEqual(heads[0].index(re.search(r"A’s \*\*(.+?)\*\* column", key)[1]), 2)

    def test_the_mean_error_in_percent_is_the_panels(self):
        box = self.panel.flight_power.flight
        box.setCurrentIndex(box.findData("atlantiksolar-curve"))
        self.bar.freeze()
        self.bar.fit()
        self.bar.test_second()
        doc = self.report()
        shown = [
            re.match(r"Bias (.+?) ·", note.text()).group(1)
            for note in (self.bar.before, self.bar.after)
        ]
        self.assertEqual(
            [re.search(r"\((.+)%\)", text).group(1) for text in shown], ["+13.7", "+2.6"]
        )
        original, calibrated = doc.named("Original"), doc.named("Calibrated on A")
        self.assertEqual([cells[1] for cells in calibrated], [shown[1]])
        self.assertEqual(original[1], ["7 of 7", shown[0], "6.97 W"])
        flight_a = re.search(r"Flight A, original .* bias (.+?) ·", self.bar.score.text()).group(1)
        self.assertEqual(
            [original[0][1], original[2][1]], 2 * [flight_a]
        )  # A is also the working flight
        self.assertIn("mean measured power", doc.text)

    def test_a_report_without_the_experiment_has_no_limit_on_speed_groups(self):
        most = flight_power.MOST_POINTS
        speeds = np.repeat(np.arange(most + 1) * 3.0 + 12.0, 22)
        card = self.panel.flight_power
        card.log = flight(seconds=len(speeds), airspeed=speeds)
        card.update_check()
        self.assertEqual(len(card.result.points), most + 1)
        with self.assertRaises(ValueError) as refused:
            self.report(True)
        for token in ("attached experiment", f"at most {most} speed groups", "report alone"):
            self.assertIn(token, str(refused.exception))
        doc = self.report()
        head = next(i for i, row in enumerate(doc.rows) if row[:2] == ["#", "Airspeed (m/s)"])
        rows = doc.rows[head + 1 : head + 1 + len(card.result.points)]
        self.assertEqual(
            [row[:2] for row in rows],
            [[str(i), f"{p.airspeed_m_s:.2f}"] for i, p in enumerate(card.result.points, 1)],
        )
        self.assertIn(f"at most {most} speed groups", doc.text)
        self.assertIn("cannot be saved as one", doc.text)
        self.assertNotIn("Experiment data SHA-256", doc.text)
        self.assertEqual(doc.links, [])

    def test_a_report_keeps_the_frozen_test_when_the_experiment_cannot_be_saved(self):
        card = self.panel.flight_power
        rows = b"True airspeed (m/s),Battery power (W)\n15,100\n20,150.5\n"
        card.log = flight_power.read_points(
            rows, "points\u200b.csv"
        )  # a name that cannot be stored
        card.update_check()
        card.flight.setCurrentIndex(card.flight.findData("atlantiksolar-curve"))
        self.bar.freeze()
        self.bar.fit()
        self.bar.test_second()
        with self.assertRaisesRegex(ValueError, "attached experiment.*cannot be stored"):
            self.report(True)
        text = self.report().text
        frozen = aero_experiment.validation_data(self.bar.record)
        for token in (frozen["prediction_sha256"], "Calibrated on A", "2.89 W", "Rename the file"):
            self.assertIn(token, text)

    def test_a_log_without_a_usable_airspeed_is_reported_with_the_reason(self):
        rows = [
            "Time (s),True airspeed (m/s),IAS airspeed (m/s),Altitude (m),Battery voltage (V),Battery current (A)"
        ]
        rows += [f"{t / 2},15,{15 if t < 2 else ''},100,16.0,6" for t in range(120)]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "two airspeeds.csv"
            path.write_text("\n".join(rows) + "\n", encoding="utf-8")
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(path), "")):
                self.panel.flight_power.open_button.click()
        card = self.panel.flight_power
        card.airspeed.setCurrentIndex(card.airspeed.findData("IAS airspeed"))
        self.assertIsNone(card.log)
        with self.assertRaisesRegex(ValueError, "attached experiment.*usable airspeed"):
            self.report(True)
        text = self.report().text
        self.assertIn("Working flight comparison", text)
        self.assertIn(card.description, text)

    def test_the_report_keeps_what_the_page_shows_only_in_a_row(self):
        chain, check = self.panel.endurance, self.panel.flight_power
        with patch.object(QFileDialog, "getOpenFileName", return_value=(str(FLIGHT_SAMPLE), "")):
            check.open_button.click()
        check.settings["window_s"].setValue(120)
        self.assertIsNone(check.result)
        text = self.report().text
        self.assertIn(chain.limits_note.text(), text)
        self.assertRegex(chain.limits_note.text(), "^Evaluated from .* Slower: .* Faster: ")
        self.assertIn("No steady window of 120 s was found", text)
        self.assertIn("Measured signals: True airspeed, Altitude", text)
        self.assertNotIn("\u200b", text)

    def test_a_test_on_a_copy_of_flight_a_is_not_called_independent(self):
        frozen = flight_validation.freeze(CASE, flight_power.Settings(avionics_power_w=5))
        first = flight_validation.calibrate(frozen, sample_log())
        copy = replace(sample_log(), source_name="copy.csv", source_sha256="0" * 64)
        for log, independent in ((copy, False), (table("15,100,360,0.2,15\n"), True)):
            self.bar._display(flight_validation.test_flight(first, log, replay=True))
            with self.subTest(log.source_name):
                self.assertEqual(
                    "Flight B has the same measured battery power as flight A. "
                    "It is not an independent test." not in self.report().text,
                    independent,
                )

    def test_excluded_points_and_user_text_are_preserved_without_active_content(self):
        attack = '<img src="local" onerror="bad()"> & <script>bad()</script>'
        log = replace(sample_log(), source_name=attack, simulator="Test simulator")
        prediction = flight_validation.freeze(CASE, flight_power.Settings(avionics_power_w=5))
        fit = flight_validation.calibrate(prediction, log)
        other = table("15,100,120,0,15\n20,150,120,0,9.4\n")
        self.bar.record = flight_validation.test_flight(fit, other)
        self.panel.design_sweep.value_fields[0].setText(attack)
        doc = self.report()
        self.assertNotIn("script", doc.tags)
        self.assertNotIn("img", doc.tags)
        self.assertEqual(doc.links, [])
        for token in (
            attack,
            "Test simulator",
            "2 of 2",
            "1 of 2",
            "different points",
            "motor needs",
        ):
            self.assertIn(token, doc.text)

    def test_design_selection_drive_warnings_and_failed_speed(self):
        sweep = self.panel.design_sweep
        sweep.value_fields[0].setText("0.1, 0.4")
        sweep.value_fields[1].setText("3")
        sweep.run_sweep()
        self.assertIsNotNone(sweep.result.best)
        text = self.report().text
        self.assertIn("Best feasible design", text)
        self.assertIn(sweep.result.designs[0].refusal, text)
        card = self.panel.endurance
        card.drive_inputs["max_motor_a"].setValue(0.1)
        sweep.run_sweep()
        text = self.report().text
        self.assertIn("No feasible design", text)
        self.assertIn(sweep.result.designs[1].violations[0], text)
        card.apply_fit(stand_fit())
        self.assertIn("combined", self.report().text.lower())
        card.chain_speed.setValue(60)
        self.assertIn(card.status.text(), self.report().text)

    def test_opt_in_payload_is_exact_and_reopens(self):
        self.bar.freeze()
        doc = self.report(True)
        self.assertEqual(len(doc.links), 1)
        prefix, payload = doc.links[0].split(",", 1)
        self.assertEqual(prefix, "data:application/octet-stream;base64")
        raw = base64.b64decode(payload, validate=True)
        self.assertEqual(raw, aero_experiment.dumps(self.bar.data()))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "report.aero"
            path.write_bytes(raw)
            fresh = AeroLabPanel()
            self.addCleanup(fresh.deleteLater)
            fresh.experiment.restore(path)
            self.assertEqual(fresh.experiment.data(), self.bar.data())
