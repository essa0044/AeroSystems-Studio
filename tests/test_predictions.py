"""Prediction records (roadmap 3.1): freeze a prediction before a test, then append measurements."""

import copy
import hashlib
import json
import os
import stat
import subprocess
import sys
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from aerostudio import __version__, model, predictions, studies, uncertainty
from aerostudio.predictions import ORIGIN, Record

ROOT = Path(__file__).resolve().parents[1]
OUTAGE = ROOT / "examples" / "survey-generator-outage.json"
CREATED = "2026-12-12T14:03:27Z"
LATER = "2026-12-13T09:30:00Z"


def ensemble(project=None, samples=64):
    project = project or model.load_project(OUTAGE)
    return project, uncertainty.run_uncertainty(project, samples=samples, seed=57, scale=1.0)


def canonical_sha256(value):
    """The hash recipe from the prediction records guide, written out independently of the module."""
    text = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class RecordTestCase(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.path = self.directory / "prediction.json"

    def save(self, project=None, samples=64, hypothesis="Battery capacity sets the time to empty."):
        project, result = ensemble(project, samples)
        prediction = predictions.build_prediction(project, result, hypothesis, created_utc=CREATED)
        return (
            project,
            result,
            predictions.save_record(predictions.new_record(prediction), self.path),
        )

    def attach(
        self,
        outcome="time_to_empty_min",
        value=37.5,
        unit="min",
        note="Bench discharge at 390 W.",
        file=None,
    ):
        expected = predictions.load_record(self.path).prediction_sha256
        return predictions.append_measurement(
            self.path,
            expected_sha256=expected,
            outcome=outcome,
            value=value,
            unit=unit,
            method_note=note,
            file=file,
            recorded_utc=LATER,
        )

    def edit_file(self, change, *, rehash=False):
        data = json.loads(self.path.read_text(encoding="utf-8"))
        change(data)
        if rehash:
            data["prediction_sha256"] = canonical_sha256(data["prediction"])
        self.path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class RecordFormatTests(RecordTestCase):
    def test_records_name_the_aircraft_schema_written_and_schema_2_records_still_reproduce(self):
        """Schema 2 without override notes, 3 with one; both load and reproduce (review finding SC-08)."""
        project, result, record = self.save()
        prediction = record.prediction
        self.assertEqual(
            (prediction["versions"]["aircraft_schema"], prediction["aircraft"]["schema_version"]),
            (2, 2),
        )
        self.assertNotIn("override_note", json.dumps(prediction["aircraft"]))
        self.assertEqual(predictions.reproduce(predictions.load_record(self.path)).status, "exact")
        note = "Generator rating from the bench run of 12 May"
        project.components[0].override_note = note
        noted = predictions.build_prediction(project, result, created_utc=CREATED)
        self.assertEqual(
            (noted["versions"]["aircraft_schema"], noted["aircraft"]["schema_version"]), (3, 3)
        )
        self.assertEqual(noted["aircraft"]["components"][0]["override_note"], note)
        self.assertEqual(noted["aircraft_fingerprint"], model.project_fingerprint(project))
        self.assertNotEqual(noted["aircraft_fingerprint"], prediction["aircraft_fingerprint"])
        self.assertEqual(noted["model_fingerprint"], prediction["model_fingerprint"])
        path = self.directory / "noted.json"
        predictions.save_record(predictions.new_record(noted), path)
        loaded = predictions.load_record(path)
        self.assertTrue(loaded.verified)
        self.assertEqual(model.project_from_data(loaded.prediction["aircraft"]), project)
        self.assertEqual(predictions.reproduce(loaded).status, "exact")

    def test_record_freezes_the_run_with_explicit_units_and_round_trips(self):
        project, result, record = self.save()
        prediction = record.prediction
        self.assertEqual(
            list(record.data), ["format", "prediction", "prediction_sha256", "measurements"]
        )
        self.assertEqual(record.data["format"], "aerostudio.prediction.v1")
        self.assertTrue(record.verified)
        self.assertEqual(
            list(prediction),
            [
                "created_utc",
                "versions",
                "environment",
                "aircraft",
                "aircraft_fingerprint",
                "model_fingerprint",
                "method",
                "sampled_inputs",
                "outcomes",
                "hypothesis",
            ],
        )
        self.assertEqual(prediction["created_utc"], CREATED)
        self.assertEqual(
            prediction["versions"],
            {
                "studio": __version__,
                "solver": model.SOLVER_VERSION,
                "ensemble": uncertainty.ENSEMBLE_VERSION,
                "aircraft_schema": 2,
            },
        )
        self.assertEqual(list(prediction["environment"]), ["python", "numpy", "os"])
        self.assertEqual(model.project_from_data(prediction["aircraft"]), project)
        self.assertEqual(prediction["aircraft_fingerprint"], model.project_fingerprint(project))
        self.assertEqual(prediction["model_fingerprint"], studies.model_fingerprint(project))
        self.assertEqual(prediction["method"], {"samples": 64, "seed": 57, "spread": 1.0})
        self.assertEqual(len(prediction["sampled_inputs"]), len(result.assumptions))
        capacity = next(
            item for item in prediction["sampled_inputs"] if item["key"] == "capacity_wh"
        )
        self.assertEqual(
            capacity,
            {
                "key": "capacity_wh",
                "component_id": "battery-01",
                "label": "Backup battery — usable battery capacity",
                "basis": "synthetic",
                "nominal": 180.0,
                "lower": 126.0,
                "upper": 234.0,
                "unit": "Wh",
            },
        )
        self.assertTrue(all(item["unit"] for item in prediction["sampled_inputs"]))
        for key, (label, unit) in uncertainty.OUTCOMES.items():
            outcome, expected = prediction["outcomes"][key], result.outcomes[key]
            self.assertEqual(
                outcome,
                {
                    "label": label,
                    "unit": unit,
                    "p05": expected.p05,
                    "p50": expected.p50,
                    "p95": expected.p95,
                    "observed": expected.observed,
                },
            )
        self.assertEqual(prediction["hypothesis"], "Battery capacity sets the time to empty.")
        self.assertEqual(record.measurements, [])
        loaded = predictions.load_record(self.path)
        self.assertEqual(loaded.data, record.data)
        self.assertTrue(loaded.verified)
        project, result = ensemble(samples=8)
        self.assertIsNone(
            predictions.build_prediction(project, result, " \n ", created_utc=CREATED)["hypothesis"]
        )

    def test_special_spaces_in_the_hypothesis_are_stored_as_plain_spaces(self):
        # Word processors put a narrow no-break space in "20 °C" and a non-breaking one after "Fig."; the record's
        # text check refused both as control characters. A tab stays a tab, and a line break a line break.
        _, _, record = self.save(hypothesis="Peak 20 °C, as in Fig. 3,　then\tdrops\nsecond line ")
        self.assertEqual(
            record.prediction["hypothesis"], "Peak 20 °C, as in Fig. 3, then\tdrops\nsecond line"
        )
        self.assertTrue(predictions.load_record(self.path).verified)

    @unittest.skipUnless(os.name == "posix", "Windows files have no POSIX permission bits")
    def test_save_keeps_the_file_mode_and_a_new_file_follows_the_umask(self):
        """Saving used to leave every record owner-only (0600), unreadable to teammates (SC-09)."""
        self.addCleanup(os.umask, os.umask(0o027))
        _, _, record = self.save()
        self.assertEqual(oct(stat.S_IMODE(self.path.stat().st_mode)), "0o640")
        for mode in (0o644, 0o600):
            self.path.chmod(mode)
            predictions.save_record(record.data, self.path)
            self.assertEqual(oct(stat.S_IMODE(self.path.stat().st_mode)), oct(mode))
        self.assertEqual(os.listdir(self.directory), ["prediction.json"])

    def test_prediction_hash_is_sha256_of_the_documented_canonical_json(self):
        _, _, record = self.save(hypothesis="Überflug — Ω: “quoted” \\ text\nsecond line")
        canonical = json.dumps(
            record.prediction,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
        self.assertEqual(predictions.canonical_json(record.prediction), canonical)
        self.assertEqual(record.prediction_sha256, hashlib.sha256(canonical).hexdigest())
        # Layout and key order are not part of the hash.
        data = json.loads(self.path.read_text(encoding="utf-8"))
        reordered = {key: data[key] for key in reversed(list(data))}
        reordered["prediction"] = {
            key: data["prediction"][key] for key in reversed(list(data["prediction"]))
        }
        self.path.write_text(json.dumps(reordered), encoding="utf-8")
        self.assertTrue(predictions.load_record(self.path).verified)

    def test_result_must_come_from_the_recorded_aircraft(self):
        project, result = ensemble(samples=8)
        next(part for part in project.components if part.kind == "battery").capacity_wh = 200
        with self.assertRaisesRegex(ValueError, "not produced from this aircraft"):
            predictions.build_prediction(project, result, created_utc=CREATED)

    def test_supporting_file_is_hashed_without_its_folder(self):
        bench = self.directory / "bench-log.csv"
        bench.write_bytes(b"time_min,soc_pct\n0,100\n")
        reference = predictions.file_reference(bench)
        self.assertEqual(
            reference,
            {
                "name": "bench-log.csv",
                "sha256": hashlib.sha256(bench.read_bytes()).hexdigest(),
                "size_bytes": len(bench.read_bytes()),
            },
        )
        self.save(samples=8)
        record = self.attach(file=reference)
        self.assertEqual(record.measurements[0]["file"], reference)
        self.assertNotIn(self.directory.name, self.path.read_text(encoding="utf-8"))

    def test_malformed_records_are_refused_with_a_reason(self):
        self.save()
        self.attach()
        text = self.path.read_bytes()
        valid = json.loads(text)

        def edited(change):
            data = copy.deepcopy(valid)
            change(data)
            return json.dumps(data).encode()

        def prediction(change):
            return edited(lambda data: change(data["prediction"]))

        def measurement(change):
            return edited(lambda data: change(data["measurements"][0]))

        folder_file = {"name": "C:\\data\\log.csv", "sha256": "0" * 64, "size_bytes": 1}
        cases = [
            ("not JSON", b"{", "valid UTF-8 JSON"),
            ("not UTF-8", b"\xff\xfe\x00", "valid UTF-8 JSON"),
            ("over 4 MB", b" " * 4_000_001, "4 MB or smaller"),
            ("a list", b"[]", "Choose a prediction record"),
            ("aircraft project", OUTAGE.read_bytes(), "aircraft project"),
            (
                "other format",
                edited(lambda d: d.update(format="aerostudio.prediction.v2")),
                "Choose a prediction record",
            ),
            (
                "missing field",
                edited(lambda d: d.pop("measurements")),
                "record is missing measurements",
            ),
            (
                "extra field",
                edited(lambda d: d.update(notes="x")),
                "record has an unknown field: 'notes'",
            ),
            (
                "repeated field",
                text.replace(
                    b'"format": "aerostudio.prediction.v1",',
                    b'"format": "aerostudio.prediction.v1", "format": "x",',
                    1,
                ),
                "repeats the field 'format'",
            ),
            ("NaN", text.replace(b'"seed": 57', b'"seed": NaN', 1), "not a finite number"),
            (
                "overflow",
                text.replace(b'"spread": 1.0', b'"spread": 1e999', 1),
                "not a finite number",
            ),
            (
                "boolean seed",
                prediction(lambda p: p["method"].update(seed=True)),
                "seed must be a whole number",
            ),
            (
                "no samples",
                prediction(lambda p: p["method"].update(samples=0)),
                "samples must be a whole number",
            ),
            (
                "wide spread",
                prediction(lambda p: p["method"].update(spread=3.5)),
                "spread must be a number from 0 to 3",
            ),
            (
                "local time",
                prediction(lambda p: p.update(created_utc="2026-12-12 14:03")),
                "UTC time",
            ),
            (
                "short hash",
                edited(lambda d: d.update(prediction_sha256="abc")),
                "64 lowercase hexadecimal",
            ),
            (
                "missing outcome",
                prediction(lambda p: p["outcomes"].pop("peak_temp_c")),
                "missing peak_temp_c",
            ),
            (
                "unknown outcome",
                prediction(lambda p: p["outcomes"].update(speed_mps={})),
                "unknown field: 'speed_mps'",
            ),
            (
                "too many runs",
                prediction(lambda p: p["outcomes"]["peak_temp_c"].update(observed=65)),
                "observed",
            ),
            (
                "unordered band",
                prediction(lambda p: p["outcomes"]["peak_temp_c"].update(p05=99.0)),
                "p05 ≤ p50 ≤ p95",
            ),
            (
                "band without runs",
                prediction(lambda p: p["outcomes"]["time_to_empty_min"].update(observed=0)),
                "percentiles but no observed runs",
            ),
            (
                "outcome unit",
                prediction(lambda p: p["outcomes"]["time_to_empty_min"].update(unit="h")),
                "must be in min",
            ),
            (
                "control character",
                prediction(lambda p: p.update(hypothesis="Bad\u0007text")),
                "control character",
            ),
            (
                "input range",
                prediction(lambda p: p["sampled_inputs"][0].update(lower=2000.0)),
                "lower ≤ nominal ≤ upper",
            ),
            (
                "aircraft schema",
                prediction(lambda p: p["aircraft"].update(schema_version=1)),
                "aircraft_schema",
            ),
            ("origin", measurement(lambda m: m.update(origin="simulated")), "entered by student"),
            ("measured unit", measurement(lambda m: m.update(unit="s")), "predicted in min"),
            (
                "out of range",
                measurement(lambda m: m.update(value=-1.0)),
                r"value \(min\) must be a number from 0",
            ),
            (
                "text value",
                measurement(lambda m: m.update(value="37.5")),
                r"value \(min\) must be a number",
            ),
            (
                "file folder",
                measurement(lambda m: m.update(file=folder_file)),
                "must not include a folder",
            ),
            (
                "unknown measured outcome",
                measurement(lambda m: m.update(outcome="speed")),
                "unknown outcome",
            ),
            (
                "blank note",
                measurement(lambda m: m.update(method_note=" ")),
                "method note must contain",
            ),
            (
                "too many measurements",
                edited(lambda d: d.update(measurements=d["measurements"] * 501)),
                "at most 500",
            ),
        ]
        for name, raw, reason in cases:
            with self.subTest(name):
                self.path.write_bytes(raw)
                with self.assertRaisesRegex(ValueError, reason):
                    predictions.load_record(self.path)

    def test_a_repeated_field_is_found_in_one_pass(self):
        # The first field that appears a second time is named, in reading order.
        self.path.write_bytes(b'{"a": 1, "b": 2, "b": 3, "a": 4}')
        with self.assertRaisesRegex(ValueError, "^Prediction record repeats the field 'b'.$"):
            predictions.load_record(self.path)
        # 50,000 distinct fields and one repeat took minutes when each field was checked against a new dict of
        # the fields before it. The bound is generous so that a slow CI machine does not fail it.
        fields = ", ".join(f'"k{number}": 0' for number in range(50_000))
        self.path.write_text(f'{{{fields}, "k0": 1}}', encoding="utf-8")
        start = time.perf_counter()
        with self.assertRaisesRegex(ValueError, "^Prediction record repeats the field 'k0'.$"):
            predictions.load_record(self.path)
        self.assertLess(time.perf_counter() - start, 5)


class IntegrityTests(RecordTestCase):
    def test_attaching_keeps_the_frozen_prediction_byte_identical(self):
        self.save()
        before = self.path.read_bytes()
        original = predictions.load_record(self.path)
        first = self.attach()
        second = self.attach(
            outcome="peak_temp_c", value=33.0, unit="°C", note="Bay thermocouple peak."
        )
        after = self.path.read_bytes()
        marker = b'\n  "measurements": '
        self.assertEqual(after[: after.index(marker)], before[: before.index(marker)])
        self.assertEqual(
            predictions.canonical_json(second.prediction),
            predictions.canonical_json(original.prediction),
        )
        self.assertEqual(second.prediction_sha256, original.prediction_sha256)
        self.assertEqual(second.measurements[0], first.measurements[0])
        entry = second.measurements[0]
        body = {key: value for key, value in entry.items() if key != "sha256"}
        self.assertEqual(
            entry["sha256"],
            canonical_sha256({"previous_sha256": original.prediction_sha256, "measurement": body}),
        )
        self.assertEqual(
            second.measurements[1]["sha256"][:8],
            canonical_sha256(
                {
                    "previous_sha256": entry["sha256"],
                    "measurement": {
                        k: v for k, v in second.measurements[1].items() if k != "sha256"
                    },
                }
            )[:8],
        )
        self.assertEqual(
            (entry["origin"], entry["unit"], entry["value"], entry["recorded_utc"], entry["file"]),
            (ORIGIN, "min", 37.5, LATER, None),
        )
        self.assertTrue(predictions.load_record(self.path).verified)

    def test_edits_to_the_frozen_prediction_are_detected_and_block_attachment(self):
        def capacity(data):
            battery = next(
                part
                for part in data["prediction"]["aircraft"]["components"]
                if part["kind"] == "battery"
            )
            battery["capacity_wh"] = 250.0

        def median(data):
            outcome = data["prediction"]["outcomes"]["time_to_empty_min"]
            outcome["p50"] = (outcome["p05"] + outcome["p95"]) / 2

        edits = {
            "median": median,
            "hypothesis": lambda data: data["prediction"].update(
                hypothesis="Written after the test."
            ),
            "rating": capacity,
            "seed": lambda data: data["prediction"]["method"].update(seed=58),
        }
        self.save()
        clean = self.path.read_bytes()
        for name, change in edits.items():
            with self.subTest(name):
                self.path.write_bytes(clean)
                self.edit_file(change)
                record = predictions.load_record(self.path)
                self.assertFalse(record.verified)
                self.assertIn("changed since it was saved", record.problems[0])
                with self.assertRaisesRegex(ValueError, "cannot be verified"):
                    self.attach()
                self.assertEqual(predictions.load_record(self.path).measurements, [])
        # Re-hashing an edited aircraft still leaves it inconsistent with its fingerprint.
        self.path.write_bytes(clean)
        self.edit_file(capacity, rehash=True)
        self.assertEqual(
            predictions.load_record(self.path).problems,
            ("The recorded aircraft does not match its aircraft fingerprint.",),
        )

    def test_measurement_chain_detects_edits_removal_and_reordering(self):
        self.save()
        for value in (36.0, 37.0, 38.0):
            self.attach(value=value)
        clean = self.path.read_bytes()
        cases = {
            "edited value": (lambda entries: entries[1].update(value=39.0), "Measurement 2"),
            "removed first": (lambda entries: entries.pop(0), "Measurement 1"),
            "removed middle": (lambda entries: entries.pop(1), "Measurement 2"),
            "reordered": (lambda entries: entries.reverse(), "Measurement 1"),
        }
        for name, (change, reason) in cases.items():
            with self.subTest(name):
                self.path.write_bytes(clean)
                self.edit_file(lambda data: change(data["measurements"]))
                record = predictions.load_record(self.path)
                self.assertFalse(record.verified)
                self.assertIn(f"{reason} was changed, removed or reordered", record.problems[0])
        # Dropping the newest measurements cannot be detected, as the guide says.
        self.path.write_bytes(clean)
        self.edit_file(lambda data: data["measurements"].pop())
        self.assertTrue(predictions.load_record(self.path).verified)

    def test_refusals_echo_a_long_unit_or_outcome_briefly(self):
        # A crafted record must not make a refusal print megabytes; short values read exactly as before.
        entry = dict.fromkeys(predictions._MEASUREMENT_FIELDS)
        outcome = dict(dict.fromkeys(predictions._OUTCOME_FIELDS), label="Peak bay temperature")
        long = "x" * 100_000
        for check in (
            lambda: predictions._check_measurement({**entry, "outcome": long}, 1),
            lambda: predictions._check_measurement(
                {**entry, "outcome": "peak_temp_c", "unit": long}, 1
            ),
            lambda: predictions._check_outcome("peak_temp_c", {**outcome, "unit": long}, 8),
        ):
            with self.assertRaises(ValueError) as raised:
                check()
            self.assertIn("'xxxx", str(raised.exception))
            self.assertLess(len(str(raised.exception)), 200)
        with self.assertRaisesRegex(
            ValueError,
            r"^Measurement 1 is in 'K', but peak bay temperature is predicted in "
            r"°C\.$",
        ):
            predictions._check_measurement({**entry, "outcome": "peak_temp_c", "unit": "K"}, 1)

    def test_measurement_units_must_match_the_prediction(self):
        self.save()
        with self.assertRaisesRegex(ValueError, "in 's', but time to empty is predicted in min"):
            self.attach(unit="s", value=2250.0)
        with self.assertRaisesRegex(ValueError, "predicted in °C"):
            self.attach(outcome="peak_temp_c", unit="K", value=306.0)
        self.assertEqual(predictions.load_record(self.path).measurements, [])

    def test_attaching_refuses_a_file_that_now_holds_another_prediction(self):
        self.save()
        expected = predictions.load_record(self.path).prediction_sha256
        self.save(samples=16)
        with self.assertRaisesRegex(ValueError, "different prediction"):
            predictions.append_measurement(
                self.path,
                expected_sha256=expected,
                outcome="time_to_empty_min",
                value=37.5,
                unit="min",
                method_note="Bench discharge.",
            )


class ComparisonTests(RecordTestCase):
    def compare(self, key, values, p05=None, p50=None, p95=None, observed=512, samples=512):
        _, _, record = self.save(samples=8)
        data = copy.deepcopy(record.data)
        data["prediction"]["method"]["samples"] = samples
        data["prediction"]["outcomes"][key].update(p05=p05, p50=p50, p95=p95, observed=observed)
        unit = uncertainty.OUTCOMES[key][1]
        data["measurements"] = [
            {
                "outcome": key,
                "value": value,
                "unit": unit,
                "recorded_utc": LATER,
                "origin": ORIGIN,
                "method_note": "Test",
                "file": None,
                "sha256": "0" * 64,
            }
            for value in values
        ]
        return predictions.compare(Record(data))

    def test_band_position_and_median_error_keep_their_units(self):
        rows = self.compare(
            "peak_temp_c", (32.5, 30.0, 34.0, 29.5, 34.5), 30.0, 32.0, 34.0, observed=8, samples=8
        )
        self.assertEqual(
            [row.status for row in rows],
            ["Inside band", "Inside band", "Inside band", "Below band", "Above band"],
        )
        self.assertEqual([row.error for row in rows], [-0.5, 2.0, -2.0, 2.5, -2.5])
        self.assertEqual({row.unit for row in rows}, {"°C"})
        self.assertEqual([row.number for row in rows], [1, 2, 3, 4, 5])
        self.assertEqual(rows[0].note, "")

    def test_whole_numbers_are_compared_in_floating_point(self):
        # A hand-edited record can hold whole numbers. Its error is a float, as for the floats Studio writes: a
        # median just below the largest float gives that float, and one beyond every float gives infinity, rather
        # than a 309-digit integer that no statistic can use, or an OverflowError.
        near = 2**1024 - 2**970 - 1
        row = self.compare("peak_temp_c", (-80,), near, near, near)[0]
        self.assertEqual(
            (row.status, row.error, type(row.error)), ("Below band", 1.7976931348623157e308, float)
        )
        row = self.compare("peak_temp_c", (-80.0,), 10**400, 10**400, 10**400)[0]
        self.assertEqual((row.status, row.error), ("Below band", float("inf")))
        rows = self.compare("peak_temp_c", (31, 35), 30, 32, 34)
        self.assertEqual(
            [(row.status, row.error, type(row.error)) for row in rows],
            [("Inside band", 1.0, float), ("Above band", -3.0, float)],
        )

    def test_time_to_empty_distinguishes_runs_still_charged_at_the_end(self):
        rows = self.compare("time_to_empty_min", (37.5, 46.0), 34.11, 39.67, 44.45, observed=331)
        self.assertEqual((rows[0].status, rows[0].error), ("Inside band", 39.67 - 37.5))
        self.assertIn("331 of 512 runs that emptied within 45 min", rows[0].note)
        self.assertEqual((rows[1].status, rows[1].error), ("After scenario end", None))
        self.assertIn("181 of 512 runs were still charged", rows[1].note)
        none = self.compare("time_to_empty_min", (30.0, 50.0), observed=0)
        self.assertEqual(
            [(row.status, row.error) for row in none],
            [("Not predicted", None), ("After scenario end", None)],
        )
        self.assertIn("No run emptied within the 45 min scenario", none[0].note)
        self.assertIn("No run emptied within the 45 min scenario", none[1].note)
        every = self.compare("time_to_empty_min", (50.0,), 30.0, 35.0, 40.0, observed=512)
        self.assertEqual((every[0].status, every[0].error), ("Above band", -15.0))

    def test_battery_outcomes_need_a_connected_battery(self):
        project = model.load_project(OUTAGE)
        next(part for part in project.components if part.kind == "battery").enabled = False
        _, _, record = self.save(project, samples=8)
        self.assertEqual(
            predictions.attachable_outcomes(record.prediction),
            ("peak_temp_c", "energy_unserved_wh"),
        )
        with self.assertRaisesRegex(ValueError, "no battery"):
            self.attach()
        self.attach(
            outcome="energy_unserved_wh", value=120.0, unit="Wh", note="Integrated bus logger."
        )


class ReproductionTests(RecordTestCase):
    def test_uncertainty_guide_example_reproduces_exactly_with_the_documented_numbers(self):
        self.save(samples=512)
        record = predictions.load_record(self.path)
        reproduction = predictions.reproduce(record)
        self.assertEqual(reproduction.status, "exact")
        self.assertTrue(reproduction.message.startswith("Reproduced exactly"), reproduction.message)
        outcomes = record.prediction["outcomes"]
        rounded = {
            key: (
                *(round(outcomes[key][name], 2) for name in ("p05", "p50", "p95")),
                outcomes[key]["observed"],
            )
            for key in outcomes
        }
        self.assertEqual(
            rounded,
            {
                "time_to_empty_min": (34.11, 39.67, 44.45, 331),
                "peak_temp_c": (30.62, 34.81, 40.21, 512),
                "energy_unserved_wh": (0.0, 17.37, 71.62, 512),
                "final_soc_pct": (0.0, 0.0, 19.97, 512),
            },
        )
        # The prediction records guide quotes these bands and the worked comparison of 37.5 min.
        guide = (ROOT / "docs" / "prediction-records.md").read_text(encoding="utf-8")
        for text in (
            "time to empty 34.11–44.45 min, median 39.67 min, from the 331 of 512 runs",
            "peak bay temperature 30.62–40.21 °C, median 34.81 °C",
            "unserved energy 0–71.62 Wh, median 17.37 Wh",
            "final battery charge 0–19.97 %, median 0 %",
            "181 runs were still charged",
        ):
            self.assertIn(text, guide)
        data = copy.deepcopy(record.data)
        data["measurements"] = [
            {
                "outcome": "time_to_empty_min",
                "value": 37.5,
                "unit": "min",
                "recorded_utc": LATER,
                "origin": ORIGIN,
                "method_note": "Illustrative",
                "file": None,
                "sha256": "0" * 64,
            }
        ]
        row = predictions.compare(Record(data))[0]
        self.assertEqual(row.status, "Inside band")
        self.assertIn(f"**Median − measured** is {row.error:+.3g} min.", guide)

    def test_rounding_and_mismatch_tiers_use_explicit_tolerances(self):
        _, result, record = self.save()
        plan = predictions.reproduction_plan(record)
        self.assertTrue(plan.runnable)

        def shifted(key, **changes):
            return replace(
                result, outcomes={**result.outcomes, key: replace(result.outcomes[key], **changes)}
            )

        peak, energy = result.outcomes["peak_temp_c"], result.outcomes["energy_unserved_wh"]
        self.assertEqual(energy.p05, 0)  # so the absolute tolerance applies
        self.assertEqual(predictions.assess(record, plan, result).status, "exact")
        rounding = predictions.assess(
            record, plan, shifted("peak_temp_c", p50=peak.p50 * (1 + 5e-10))
        )
        self.assertEqual(rounding.status, "rounding")
        self.assertRegex(
            rounding.message,
            r"^Reproduced within floating-point rounding \(largest difference "
            r"[0-9.e+-]+ °C in the peak bay temperature median\)",
        )
        self.assertEqual(
            predictions.assess(record, plan, shifted("energy_unserved_wh", p05=5e-13)).status,
            "rounding",
        )
        for name, changed in (
            ("relative", shifted("peak_temp_c", p50=peak.p50 * (1 + 2e-9))),
            ("absolute", shifted("energy_unserved_wh", p05=2e-12)),
        ):
            with self.subTest(name):
                reproduction = predictions.assess(record, plan, changed)
                self.assertEqual(reproduction.status, "not reproduced")
                self.assertTrue(
                    reproduction.message.startswith("Not reproduced: largest difference")
                )
                self.assertIn(
                    "Studio, Python, NumPy and OS match the recording.", reproduction.message
                )
        counts = predictions.assess(
            record, plan, shifted("peak_temp_c", observed=peak.observed - 1)
        )
        self.assertEqual(counts.status, "not reproduced")
        self.assertIn(
            f"peak bay temperature {peak.observed} → {peak.observed - 1} runs", counts.message
        )
        data = copy.deepcopy(record.data)
        data["prediction"]["environment"]["numpy"] = "1.26.4"
        other = Record(data)
        moved = predictions.assess(
            other, predictions.reproduction_plan(other), shifted("peak_temp_c", p50=peak.p50 + 1)
        )
        self.assertIn("largest difference 1 °C in the peak bay temperature median", moved.message)
        self.assertIn("NumPy 1.26.4 → ", moved.message)

    def test_changed_model_is_explained_and_not_rerun(self):
        _, _, record = self.save(samples=16)
        solver = model.SOLVER_VERSION
        battery = model.CATALOG["battery"]
        cases = [
            (
                "solver",
                patch.object(model, "SOLVER_VERSION", solver + 1),
                f"Solver version {solver} → {solver + 1}.",
            ),
            (
                "ensemble",
                patch.object(uncertainty, "ENSEMBLE_VERSION", uncertainty.ENSEMBLE_VERSION + 1),
                f"Ensemble method version {uncertainty.ENSEMBLE_VERSION} → {uncertainty.ENSEMBLE_VERSION + 1}.",
            ),
            (
                "rating",
                patch.dict(model.CATALOG, {"battery": replace(battery, capacity_wh=200.0)}),
                "Backup battery — usable battery capacity: 126–234 Wh (synthetic) → 140–260 Wh (synthetic).",
            ),
            (
                "evidence width",
                patch.dict(uncertainty.EVIDENCE_HALF_WIDTHS, {"synthetic": 0.1}),
                "Backup battery — usable battery capacity: 126–234 Wh (synthetic) → 162–198 Wh (synthetic).",
            ),
        ]
        for name, change, reason in cases:
            with self.subTest(name), change:
                self.assertFalse(predictions.reproduction_plan(record).runnable)
                reproduction = predictions.reproduce(record)
                self.assertEqual(reproduction.status, "not run")
                self.assertIn(reason, reproduction.message)
                self.assertTrue(
                    reproduction.message.endswith("The prediction is shown as recorded.")
                )
        # The model fingerprint covers ratings but not evidence widths, which the sampled inputs catch.
        with patch.dict(uncertainty.EVIDENCE_HALF_WIDTHS, {"synthetic": 0.1}):
            self.assertNotIn("model fingerprint", predictions.reproduce(record).message.lower())

    def test_an_edited_input_bound_too_large_for_a_float_is_explained_exactly(self):
        # JSON reads a long run of digits as an int that "{:g}" cannot format: OverflowError, so the workspace showed
        # an unexpected error instead of the changed range (fuzz seed 2).
        _, _, record = self.save(samples=16)
        data = copy.deepcopy(record.data)
        item = data["prediction"]["sampled_inputs"][0]
        item["upper"] = 10**400
        plan = predictions.reproduction_plan(Record(data))
        self.assertFalse(plan.runnable)
        self.assertIn(f"–{10**400} {item['unit']} ({item['basis']}) → ", " ".join(plan.reasons))

    def test_other_studio_version_still_reruns_and_says_so(self):
        _, _, record = self.save(samples=16)
        with patch.object(predictions, "__version__", "9.9.9"):
            reproduction = predictions.reproduce(record)
        self.assertEqual(reproduction.status, "exact")
        self.assertIn(f"Studio {__version__} → 9.9.9", reproduction.message)

    def test_unloadable_aircraft_is_explained(self):
        self.save(samples=8)
        self.edit_file(
            lambda data: data["prediction"]["aircraft"]["components"][0].update(kind="warp_drive"),
            rehash=True,
        )
        reproduction = predictions.reproduce(predictions.load_record(self.path))
        self.assertEqual(reproduction.status, "not run")
        self.assertRegex(
            reproduction.message,
            r"cannot load the recorded aircraft: Component 1 \(ID '[^']+', label '[^']+'\): "
            r"Unknown component type: 'warp_drive'",
        )

    def test_rerun_is_bit_identical_in_another_process(self):
        script = (
            "from aerostudio import model, uncertainty\n"
            f"project = model.load_project({str(OUTAGE)!r})\n"
            "print(repr(uncertainty.run_uncertainty(project, samples=512, seed=57, scale=1.0)))\n"
        )
        child = subprocess.run(
            [sys.executable, "-c", script],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
            env={**os.environ, "PYTHONHASHSEED": "12345", "PYTHONIOENCODING": "utf-8"},
        )
        self.assertEqual(child.returncode, 0, child.stderr)
        _, result = ensemble(samples=512)
        self.assertEqual(child.stdout.strip(), repr(result))


if __name__ == "__main__":
    unittest.main()
