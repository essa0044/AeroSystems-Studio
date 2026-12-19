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
from tests.test_aero_codec import plane
from tests.test_endurance import stand_fit
from tests.test_flight_power import CASE, flight, sample_log
from tests.test_flight_validation import table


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
        self.bar.test_second()
        self.panel.inputs["mass_kg"].setValue(4.2)
        text = self.report().text
        saved = self.bar.data()["validation"]
        for token in (
            "4.2 kg",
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

    def test_the_mass_and_extra_drag_area_say_where_they_come_from(self):
        default = "(assumed, Studio's default)"
        entered = "(entered by the user or from an earlier fit)"
        card, area = self.panel.flight_power, self.panel.endurance.inputs["parasite_drag_area_m2"]

        def stated(doc):
            return doc.named("Aircraft"), doc.named("Extra drag area")

        self.assertEqual(
            stated(self.report()),
            ([[f"3.5 kg {default} at 0 m {default}"]], [[f"0.006000 m² {default}"]]),
        )
        self.panel.inputs["mass_kg"].setValue(4.2)
        self.panel.inputs["altitude_m"].setValue(300)
        area.setValue(0.0075)
        self.assertEqual(
            stated(self.report()),
            (
                [["4.2 kg (entered by the user) at 300 m (entered by the user)"]],
                [[f"0.007500 m² {entered}"]],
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
                [f"0.006000 m² {default}"],
            ],
        )
        self.bar.fit()  # the frozen prediction keeps its own area and basis
        self.assertEqual(
            self.report().named("Extra drag area"),
            [[f"{fitted} (fitted on flight A, flight-power.csv)"], [f"0.006000 m² {default}"]],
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
        self.assertEqual(self.report().named("Extra drag area"), [[f"{fitted} {entered}"]])

    def test_a_polar_and_an_imported_mass_state_their_basis(self):
        area = self.panel.endurance.inputs["parasite_drag_area_m2"]
        self.panel.endurance.apply_aircraft_polar(plane())
        self.assertEqual(
            self.report().named("Extra drag area"),
            [["0.000000 m² (assumed, none added to the whole-aircraft drag)"]],
        )
        area.setValue(0.002)
        self.assertIn("entered by the user", self.report().named("Extra drag area")[0][0])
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
            [["4.13 kg (imported from wing mass.txt) at 0 m (assumed, Studio's default)"]],
        )
        self.panel.inputs["mass_kg"].setValue(5)  # an edit after the import is the user's own
        self.assertIn("5 kg (entered by the user)", self.report().named("Aircraft")[0][0])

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
                [f"6.93 kg (published) at 578 m {reference}"],
                ["6.93 kg (published) at 578 m (assumed)"],
            ],
        )
        self.assertEqual(doc.named("Extra drag area")[1:], 2 * [["0.011600 m² (published)"]])
        box.setCurrentIndex(box.findData("skywalker-x8"))
        doc = self.report()
        self.assertEqual(doc.named("Aircraft")[2], [f"3.73 kg (published) at 120 m {reference}"])
        self.assertEqual(
            doc.named("Extra drag area")[2], ["0.000000 m² (none added to the whole-aircraft drag)"]
        )
        for example in measured_flights.flights():  # a new one must list its mass and drag area too
            self.assertTrue(all(aero_report._basis(self.panel, example.case, example)), example.key)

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
