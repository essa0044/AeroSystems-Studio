import json
import tempfile
import unittest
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

    def test_numerical_tolerance_and_structure(self):
        ex.verify({"watts": [1.00000000001, None, "ok"]}, {"watts": [1.0, None, "ok"]})
        for altered in ([2, None, "ok"], [1, None], [True, None, "ok"], [1, None, "bad"]):
            with self.assertRaises(ValueError):
                ex.verify({"watts": [1, None, "ok"]}, {"watts": altered})
