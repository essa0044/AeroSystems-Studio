"""Read the standalone engineering report as HTML and reopen its optional experiment."""

import base64
import os
import tempfile
import unittest
from dataclasses import replace
from html.parser import HTMLParser
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from aerostudio import aero_experiment, aero_report, flight_power, flight_validation
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_endurance import stand_fit
from tests.test_flight_power import CASE, sample_log
from tests.test_flight_validation import table


class Document(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags, self.links, self.words = [], [], []
        self.feed(source)
        self.close()
        self.text = " ".join(self.words)

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        for key, value in attrs:
            if key in ("src", "href"):
                self.links.append(value)
            if key.startswith("on"):
                raise AssertionError("Unexpected event handler")

    def handle_data(self, data):
        self.words.append(data)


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
