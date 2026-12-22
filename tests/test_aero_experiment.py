import json
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import aero_experiment as ex, endurance, flight_power, flight_validation as fv
from aerostudio import measured_flights as flights, measured_import


SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "measured" / "flight-power.csv"


class ExperimentFiles(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "flight.aero"
        self.data = {"controls": {}, "flight": {}, "validation": None, "results": {}}

    def test_round_trip_and_integrity(self):
        ex.save(self.path, self.data)
        self.assertEqual(ex.load(self.path), self.data)
        content = json.loads(self.path.read_bytes())
        content["data"]["results"]["bias_w"] = 2
        self.path.write_text(json.dumps(content))
        with self.assertRaisesRegex(ValueError, "checksum"):
            ex.load(self.path)

    def test_invalid_documents_and_limits(self):
        for text in ('{"format":1,"format":2}', "[]", "{}", "NaN", "1e1000", "]", '"\\ud800"'):
            with self.subTest(text=text):
                self.path.write_text(text)
                with self.assertRaises(ValueError):
                    ex.load(self.path)
        ex.save(self.path, self.data)
        saved = self.path.read_bytes()
        with patch.object(ex, "MAX_BYTES", 4):
            with self.assertRaises(ValueError):
                ex.load(self.path)
            with self.assertRaises(ValueError):
                ex.save(self.path, self.data)
        self.assertEqual(self.path.read_bytes(), saved)
        with patch.object(ex, "FORMAT", "future"):
            with self.assertRaisesRegex(ValueError, "version"):
                ex.load(self.path)

    def test_a_damaged_file_says_what_is_wrong_with_it(self):
        self.data["controls"] = {"mass_kg": 3.5, "motors": 1, "name": "Müller"}
        ex.save(self.path, self.data)
        whole = self.path.read_bytes()
        text = whole.decode("utf-8")

        def refused(raw):
            self.path.write_bytes(raw)
            with self.assertRaises(ValueError) as caught:
                ex.load(self.path)
            return str(caught.exception)

        # Cut anywhere, also between the two bytes of "ü". Only the last line break can go.
        inside = whole.index("ü".encode()) + 1
        self.assertEqual(
            {
                refused(whole[:end])
                for end in (*range(0, len(whole) - 1, 20), inside, len(whole) - 2)
            },
            {"The file is incomplete or is not valid experiment JSON."},
        )
        for raw in (b"hello", b"[" * 100_000, text.replace("3.5", "3,5").encode()):
            with self.subTest(raw[:20]):
                self.assertIn("incomplete or is not valid experiment JSON", refused(raw))
        latin, wide = text.encode("latin-1"), text.encode("utf-16")
        for raw in (latin, wide, text.replace("Müller", "\\ud800").encode()):
            with self.subTest(raw[:20]):
                self.assertEqual(refused(raw), "The file is not valid UTF-8 experiment JSON.")
        huge = "9" * 5000  # more digits than Python converts to an integer
        for number in ("1e999", "-1e999", huge, f"-{huge}", "9" * 400, "NaN", "Infinity"):
            for field in ('"mass_kg":3.5', '"motors":1'):
                damaged = text.replace(field, f"{field.split(':')[0]}:{number}")
                with self.subTest(number[:8], field=field):
                    self.assertNotEqual(damaged, text)
                    self.assertEqual(
                        refused(damaged.encode()),
                        "A number in the experiment is not finite or is too large.",
                    )

    def test_a_number_that_is_not_finite_is_not_saved(self):
        ex.save(self.path, self.data)
        saved = self.path.read_bytes()
        for number in (float("inf"), float("nan"), 10**5000):
            self.data["results"] = {"power_w": number}
            with self.assertRaisesRegex(ValueError, "not finite or is too large"):
                ex.save(self.path, self.data)
        self.assertEqual(self.path.read_bytes(), saved)

    def test_forecast_does_not_follow_the_live_card(self):
        case = endurance.EnduranceCase()
        original = fv.freeze(case, flight_power.Settings(avionics_power_w=5))
        log = flight_power.read_log(measured_import.import_file(SAMPLE))
        first = fv.calibrate(original, log)
        before = ex.validation_data(original)
        self.assertTrue(before["prediction"]["level_power"])
        after = ex.validation_data(first)
        self.assertEqual(before["prediction_sha256"], after["prediction_sha256"])
        self.assertIsNone(ex.restore_validation(before).first)
        restored = ex.restore_validation(after)
        self.assertEqual(restored.first.log.source_sha256, log.source_sha256)
        self.assertAlmostEqual(restored.first.bias_w, -12.75, places=2)
        after["prediction"]["settings"]["avionics_power_w"] = 0
        with self.assertRaisesRegex(ValueError, "prediction"):
            ex.restore_validation(after)

    def test_transfer_replayed_and_drift_detected(self):
        a, b = flights.flight("atlantiksolar-curve"), flights.flight("atlantiksolar-dawn")
        record = fv.test_flight(
            fv.calibrate(fv.freeze(a.case, a.settings, a.key), a.log, a.key), b.log, b.key
        )
        data = ex.validation_data(record)
        self.data["validation"] = data
        ex.save(self.path, self.data)
        restored = ex.restore_validation(ex.load(self.path)["validation"])
        self.assertAlmostEqual(restored.predicted.rmse_w, 2.894, places=3)
        data["scores"]["predicted"]["rmse_w"] = 0.0
        with self.assertRaisesRegex(ValueError, "reproduce"):
            ex.restore_validation(data)
        data["second"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "source"):
            ex.restore_validation(data)

    def test_a_comparison_made_before_a_correction_of_its_aircraft_is_reproduced(self):
        x8 = flights.flight("skywalker-x8")
        settings = replace(x8.settings, avionics_power_w=12.0)

        def compared(case):
            return flight_power.check(x8.log, case, settings)

        def results(case):
            return ex.outcomes(None, None, None, None, compared(case))

        fresh = compared(x8.case)
        before, after = results(flights.before_correction(x8.key)), results(x8.case)
        self.assertNotEqual(before, after)
        note = flights.CORRECTED[x8.key][1]
        self.assertEqual(ex.with_corrections(before, x8.key, fresh), (after, note))
        edited = {**before, "comparison": {**before["comparison"], "bias_w": 0.0}}
        for name, saved, key, check in (
            ("saved since the correction", after, x8.key, fresh),
            ("figures that neither value gives", edited, x8.key, fresh),
            ("an aircraft that was not corrected", before, "atlantiksolar-curve", fresh),
            ("the user's own aircraft", before, "", fresh),
            ("no comparison now", before, x8.key, None),
            ("no results", None, x8.key, fresh),
        ):
            with self.subTest(name):
                self.assertEqual(ex.with_corrections(saved, key, check), (saved, ""))

    def test_numerical_tolerance_and_structure(self):
        ex.verify({"watts": [1.00000000001, None, "ok"]}, {"watts": [1.0, None, "ok"]})
        for altered in ([2, None, "ok"], [1, None], [True, None, "ok"], [1, None, "bad"]):
            with self.assertRaises(ValueError):
                ex.verify({"watts": [1, None, "ok"]}, {"watts": altered})
