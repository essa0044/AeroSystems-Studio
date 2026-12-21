"""Prediction records must preserve finite values, provenance and sampled assumptions."""

import copy
from unittest.mock import patch

from aerostudio import predictions
from tests.test_predictions import RecordTestCase, ensemble


class PredictionEvidenceTests(RecordTestCase):
    def test_build_uses_current_utc_when_not_given(self):
        project, result = ensemble(samples=2)
        record = predictions.new_record(predictions.build_prediction(project, result))
        self.assertRegex(record["prediction"]["created_utc"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue(predictions.parse_record(record).verified)

    def test_structural_checks(self):
        _, _, record = self.save(samples=2)
        for change, message in (
            (lambda p: p.update(prediction=[]), "must be a JSON object"),
            (
                lambda p: p["prediction"].update(created_utc="2026-02-31T12:00:00Z"),
                "must be a UTC time",
            ),
            (lambda p: p["prediction"]["versions"].update(solver=True), "solver version must be"),
            (
                lambda p: p["prediction"]["aircraft"]["scenario"].update(duration_min=0),
                "scenario duration",
            ),
            (lambda p: p["prediction"].update(sampled_inputs=[]), "list of 1–5000"),
            (
                lambda p: p["prediction"]["sampled_inputs"].append(
                    p["prediction"]["sampled_inputs"][0]
                ),
                "repeats",
            ),
            (
                lambda p: p["prediction"]["outcomes"]["peak_temp_c"].update(p05=None),
                "percentiles are not all numbers",
            ),
            (lambda p: p.update(measurements={}), "measurements must be a list"),
            (lambda p: p["prediction"]["aircraft"].update(extension="\ud800"), "not valid Unicode"),
        ):
            data = copy.deepcopy(record.data)
            change(data)
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                predictions.parse_record(data)
        tampered = copy.deepcopy(record.data)
        tampered["prediction"]["hypothesis"] = "Changed after saving"
        with self.assertRaisesRegex(ValueError, "was not saved"):
            predictions.save_record(tampered, self.directory / "tampered.json")
        with (
            patch.object(predictions, "MAX_RECORD_BYTES", 10),
            self.assertRaisesRegex(ValueError, "larger than 4 MB"),
        ):
            predictions.save_record(record.data, self.directory / "too-large.json")

    def test_attachment_size_and_count(self):
        self.save(samples=2)
        supporting = self.directory / "support.csv"
        supporting.write_bytes(b"abcde")
        with patch.object(predictions, "MAX_FILE_BYTES", 4):
            with self.assertRaisesRegex(ValueError, "100 MB"):
                predictions.file_reference(supporting)
        ref = predictions.file_reference(supporting)
        with (
            patch.object(predictions, "MAX_FILE_BYTES", 4),
            self.assertRaisesRegex(ValueError, "whole number of bytes"),
        ):
            self.attach(file=ref)
        with (
            patch.object(predictions, "MAX_MEASUREMENTS", 0),
            self.assertRaisesRegex(ValueError, "at most 0 measurements"),
        ):
            self.attach()

    def test_rerun_checks_assumption_identity_precision_and_order(self):
        _, _, record = self.save(samples=2)
        original = record.prediction["sampled_inputs"]
        self.assertGreater(len(original), 1)
        for changed, expected in (
            (original[1:], "is now sampled"),
            (original + [dict(original[0], key="legacy_input")], "is no longer sampled"),
            (list(reversed(original)), "different order"),
        ):
            data = copy.deepcopy(record.prediction)
            data["sampled_inputs"] = changed
            replay = predictions.parse_record(predictions.new_record(data))
            plan = predictions.reproduction_plan(replay)
            self.assertTrue(any(expected in reason for reason in plan.reasons), plan.reasons)
        # Distinguish two close but different assumptions that have the same default six digits.
        first = dict(original[0], lower=original[0]["lower"] * (1 - 1e-10))
        self.assertNotEqual(first["lower"], original[0]["lower"])
        data = copy.deepcopy(record.prediction)
        data["sampled_inputs"][0] = first
        replay = predictions.parse_record(predictions.new_record(data))
        plan = predictions.reproduction_plan(replay)
        self.assertTrue(any(str(first["lower"]) in reason for reason in plan.reasons), plan.reasons)
