"""Reconciliation report (roadmap 3.3): statistics across prediction records and the checkable bundle."""

import contextlib
import functools
import io
import itertools
import json
import lzma
import math
import os
import stat
import struct
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
import zipfile
import zlib
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from aerostudio import model, predictions, reconciliation, uncertainty
from aerostudio.reconciliation import INDEX_NAME, Condition, Rerun

ROOT = Path(__file__).resolve().parents[1]
OUTAGE = ROOT / "examples" / "survey-generator-outage.json"
SAMPLES = (
    16  # small ensembles keep these tests fast; the statistics do not depend on the sample count
)
PEAK, EMPTY, SOC = "peak_temp_c", "time_to_empty_min", "final_soc_pct"
MAIN = ("outage-15C.json", "outage-20C.json", "outage-25C.json", "outage-30C.json")
HUGE = (
    "huge-median-50C.json",
    "huge-median-55C.json",
)  # finite medians whose errors add up past the largest float
# Median − measured of peak bay temperature in C1–C4. Every typed value here is illustrative, not a measurement.
PEAK_ERRORS = (4.0, 3.5, 4.5, 3.0)
NOTE = "Illustrative value typed for a test, not a measurement."
TEXT = {
    PEAK: {
        "explanation": "  The bay ran <hotter> than the fan model assumes.  ",
        "improvement": "",
    },
    EMPTY: {"explanation": " ", "improvement": ""},
}


def studio_entry(name):
    """A member with the attributes Studio gives every member (SC-09), so only the change under test differs."""
    info = zipfile.ZipInfo(name, date_time=(2026, 12, 1, 0, 0, 0))
    info.create_system, info.external_attr, info.compress_type = (
        3,
        0o100644 << 16,
        zipfile.ZIP_DEFLATED,
    )
    return info


def outage(ambient_c):
    project = model.load_project(OUTAGE)
    return replace(project, scenario=replace(project.scenario, ambient_c=float(ambient_c)))


def median(path, outcome):
    return predictions.load_record(path).prediction["outcomes"][outcome]["p50"]


def rehashed(data) -> dict:
    """A record's data with its fingerprint and hashes recomputed, as anyone can after editing it by hand."""
    prediction = data["prediction"]
    prediction["aircraft_fingerprint"] = predictions._aircraft_fingerprint(prediction["aircraft"])
    data["prediction_sha256"] = previous = predictions.sha256_hex(
        predictions.canonical_json(prediction)
    )
    for entry in data["measurements"]:
        entry["sha256"] = previous = predictions._chain(previous, entry)
    return data


@functools.cache
def record_files() -> dict:
    """File name → bytes of every test record, built once with the predictions API."""
    files = {}
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        log = folder / "bench-log.csv"
        log.write_bytes(b"time_min,temp_c\n0,20.0\n")

        def make(
            name,
            ambient_c,
            day,
            measurements=(),
            *,
            seed=57,
            spread=1.0,
            samples=SAMPLES,
            change=None,
            file=None,
        ):
            path = folder / name
            project = outage(ambient_c)
            result = uncertainty.run_uncertainty(project, samples=samples, seed=seed, scale=spread)
            prediction = predictions.build_prediction(
                project, result, None, created_utc=f"2026-12-{day:02d}T09:00:00Z"
            )
            if change:
                change(prediction["outcomes"])
            predictions.save_record(predictions.new_record(prediction), path)
            for outcome, value in measurements:
                predictions.append_measurement(
                    path,
                    expected_sha256=predictions.load_record(path).prediction_sha256,
                    outcome=outcome,
                    value=value(path) if callable(value) else value,
                    unit=uncertainty.OUTCOMES[outcome][1],
                    method_note=NOTE,
                    file=file,
                    recorded_utc="2026-12-14T10:00:00Z",
                )
            files[name] = path.read_bytes()

        def typed(error, outcome=PEAK):
            # Each median and error here is exact in binary, so median − typed value gives the error exactly.
            return lambda path: median(path, outcome) - error

        make(MAIN[0], 15, 1, [(PEAK, typed(10.0)), (PEAK, typed(PEAK_ERRORS[0])), (EMPTY, 50.0)])
        make(MAIN[1], 20, 2, [(PEAK, typed(PEAK_ERRORS[1])), (EMPTY, typed(2.0, EMPTY))])
        make(MAIN[2], 25, 3, [(PEAK, typed(PEAK_ERRORS[2]))])
        make(MAIN[3], 30, 4, [(PEAK, typed(PEAK_ERRORS[3]))], file=predictions.file_reference(log))
        make("no-measurements.json", 35, 5)
        make("same-aircraft.json", 20, 6, [(PEAK, 33.0)], seed=58)
        make("half-spread.json", 40, 7, [(PEAK, 50.0)], spread=0.5)
        with patch.object(model, "SOLVER_VERSION", model.SOLVER_VERSION + 1):
            make("next-solver.json", 45, 8, [(PEAK, 55.0)])
        make(
            "edited-band.json",
            10,
            9,
            [(PEAK, 25.0)],
            change=lambda outcomes: outcomes[PEAK].update(p50=outcomes[PEAK]["p50"] + 0.01),
        )
        for name, ambient_c, day in (
            (HUGE[0], 50, 10),
            (HUGE[1], 55, 11),
        ):  # hand-edited bands that still verify
            make(
                name,
                ambient_c,
                day,
                [(PEAK, 30.0)],
                change=lambda outcomes: outcomes[PEAK].update(p05=1e308, p50=1e308, p95=1.5e308),
            )
        make("zero-spread.json", 60, 12, [(PEAK, 40.0)], spread=0.0)
        make("two-samples.json", 65, 13, [(PEAK, 40.0)], samples=2)
        make(
            "narrow-spread.json", 70, 14, [(SOC, 5.0)], spread=0.05
        )  # every run ends with an empty battery
        make("near-spread.json", 75, 15, [(PEAK, 80.0)], spread=1.0000001)
        make(
            "tied-inputs.json", 20, 16, [(EMPTY, 30.0)], samples=8, seed=1
        )  # six inputs share |ρ| 0.8
    return files


def parsed(*names):
    files = record_files()
    return [(name, files[name], reconciliation.parse_record_bytes(files[name])) for name in names]


class StatisticsTests(unittest.TestCase):
    def test_four_conditions_give_the_documented_bias_rmse_and_held_out_rms(self):
        statistics = reconciliation.error_statistics([4.0, 3.5, 4.5, 3.0])
        self.assertEqual((statistics["n"], statistics["bias"]), (4, 3.75))
        self.assertEqual(statistics["rmse"], math.sqrt(14.375))
        self.assertAlmostEqual(statistics["rmse"], 3.7914, places=4)
        self.assertEqual(statistics["others_bias"], [11.0 / 3, 11.5 / 3, 3.5, 4.0])
        for value, expected in zip(statistics["held_out"], (1 / 3, -1 / 3, 1.0, -1.0)):
            self.assertAlmostEqual(value, expected, places=15)
        self.assertAlmostEqual(statistics["held_out_rms"], 0.7454, places=4)
        # Exact rational arithmetic, and the identity held-out RMS = n/(n − 1) × population standard deviation.
        errors = [Fraction(value) for value in (4.0, 3.5, 4.5, 3.0)]
        held_out = [error - (sum(errors) - error) / 3 for error in errors]
        self.assertAlmostEqual(
            statistics["held_out_rms"],
            math.sqrt(sum(value * value for value in held_out) / 4),
            places=15,
        )
        self.assertAlmostEqual(
            statistics["held_out_rms"], 4 / 3 * math.sqrt(14.375 - 3.75**2), places=15
        )

    def test_three_conditions_with_mixed_signs(self):
        statistics = reconciliation.error_statistics([2.17, -1.40, 0.65])
        self.assertAlmostEqual(statistics["bias"], 0.47333, places=5)
        self.assertAlmostEqual(statistics["rmse"], 1.5375, places=4)
        self.assertAlmostEqual(
            statistics["held_out_rms"], 2.19419, places=5
        )  # 2.1941 to four figures, truncated
        for value, expected in zip(statistics["held_out"], (2.545, -2.81, 0.265)):
            self.assertAlmostEqual(value, expected, places=12)

    def test_one_condition_has_no_held_out_value_and_none_has_no_statistics(self):
        self.assertEqual(
            reconciliation.error_statistics([2.0]),
            {
                "n": 1,
                "bias": 2.0,
                "rmse": 2.0,
                "others_bias": None,
                "held_out": None,
                "held_out_rms": None,
            },
        )
        self.assertEqual(
            reconciliation.error_statistics([]),
            {
                "n": 0,
                "bias": None,
                "rmse": None,
                "others_bias": None,
                "held_out": None,
                "held_out_rms": None,
            },
        )

    def test_sums_and_squares_beyond_floating_point_are_not_computed(self):
        # Two errors of 1e308 add up past the largest float, though each is finite and their differences are 0.
        self.assertEqual(
            reconciliation.error_statistics([1e308, 1e308]),
            {
                "n": 2,
                "bias": None,
                "rmse": None,
                "others_bias": [1e308, 1e308],
                "held_out": [0.0, 0.0],
                "held_out_rms": 0.0,
                "not_computed": {"bias": "overflow", "rmse": "overflow"},
            },
        )
        statistics = reconciliation.error_statistics([1.5e308, -1.5e308])
        self.assertEqual(
            (statistics["bias"], statistics["held_out"], statistics["not_computed"]),
            (0.0, None, {"rmse": "overflow", "held_out": "overflow", "held_out_rms": "overflow"}),
        )
        self.assertEqual(
            reconciliation.error_statistics([1e200])["not_computed"], {"rmse": "overflow"}
        )
        # Squares that are each finite can still add up past the largest float.
        self.assertEqual(
            reconciliation.error_statistics([1.3e154, 1.3e154])["not_computed"],
            {"rmse": "overflow"},
        )

    def test_squares_that_round_to_zero_are_not_computed(self):
        # Squares of 1e-300 and 5e-324 round to 0, which would show an RMSE of 0 beside a bias of -5e-301.
        statistics = reconciliation.error_statistics([-1e-300, -5e-324])
        self.assertEqual(
            (statistics["bias"], statistics["rmse"], statistics["not_computed"]),
            (-5e-301, None, {"rmse": "underflow", "held_out_rms": "underflow"}),
        )
        self.assertEqual(
            reconciliation.error_statistics([1e-300])["not_computed"], {"rmse": "underflow"}
        )
        self.assertNotIn("not_computed", reconciliation.error_statistics([0.0, 0.0]))
        # Squares in the subnormal range keep too few digits: errors of -2.3e-162 would show an RMSE below |bias|.
        subnormal = reconciliation.error_statistics([-2.3e-162, -2.3e-162])
        self.assertEqual(
            (subnormal["bias"], subnormal["rmse"], subnormal["not_computed"]),
            (-2.3e-162, None, {"rmse": "underflow"}),
        )
        self.assertEqual(
            reconciliation.error_statistics([1e-160, 1e-160])["not_computed"], {"rmse": "underflow"}
        )
        # A mean square of the smallest normal size or more is computed as before.
        self.assertNotIn("not_computed", reconciliation.error_statistics([1.5e-154]))
        entry = {
            "outcome": SOC,
            "counted": 2,
            "n": 2,
            "inside": 0,
            "below": [],
            "above": ["C1", "C2"],
            "not_predicted": [],
            "after_end": [],
            "bias": statistics["bias"],
            "rmse": None,
            "largest": {"condition": "C1", "error": -1e-300},
            "withheld": None,
            "withheld_rmse": None,
            "sensitivity": None,
            "not_computed": {"rmse": "underflow", "withheld_rmse": "underflow"},
        }
        reason = (
            "the final battery charge errors are too small for floating point to square precisely"
        )
        self.assertEqual(
            reconciliation.agreement_cells(entry)[4:7],
            ("-5e-301 % (n = 2)", f"Not computed: {reason}", f"Not computed: {reason}"),
        )
        self.assertTrue(
            reconciliation.difference_summary(entry).endswith(
                f"Bias -5e-301 % (n = 2). RMSE and held-out RMSE not computed: {reason}."
            )
        )

    def test_rounding_residue_in_a_statistic_shows_as_zero(self):
        statistics = reconciliation.error_statistics([-0.1] * 4)
        self.assertTrue(
            0 < statistics["held_out_rms"] < 1e-16
        )  # what four identical errors of -0.1 leave
        entry = {
            "outcome": SOC,
            "counted": 4,
            "n": 4,
            "inside": 0,
            "below": [],
            "above": ["C1", "C2", "C3", "C4"],
            "not_predicted": [],
            "after_end": [],
            "bias": statistics["bias"],
            "rmse": statistics["rmse"],
            "largest": {"condition": "C1", "error": -0.1},
            "withheld": None,
            "withheld_rmse": statistics["held_out_rms"],
            "sensitivity": None,
        }
        self.assertEqual(
            reconciliation.agreement_cells(entry)[4:7],
            ("-0.1 % (n = 4)", "0.1 % (n = 4)", "0 % (n = 4)"),
        )
        self.assertIn(
            "Bias -0.1 %, RMSE 0.1 % and held-out RMSE 0 % (n = 4).",
            reconciliation.difference_summary(entry),
        )
        self.assertEqual(
            entry["withheld_rmse"], statistics["held_out_rms"]
        )  # the stored value is unchanged
        residue = reconciliation.error_statistics([0.1, 0.2, -0.3])["bias"]
        self.assertTrue(0 < residue < 1e-16)
        entry.update(bias=residue, largest={"condition": "C3", "error": -0.3})
        self.assertEqual(reconciliation.agreement_cells(entry)[4], "0 % (n = 4)")


class ReportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files = record_files()
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        for name, raw in cls.files.items():
            (cls.folder / name).write_bytes(raw)
        # Added newest first: conditions are numbered by prediction time, not by the order of adding.
        cls.conditions, cls.refusals = reconciliation.add_records(
            (), [cls.folder / name for name in reversed(MAIN)]
        )
        cls.reruns = reconciliation.rerun_all(cls.conditions)
        cls.report = reconciliation.build_report(
            "  Generator outage at four bay temperatures ", cls.conditions, TEXT, cls.reruns
        )

    def test_conditions_are_numbered_by_prediction_time_and_reproduce(self):
        self.assertEqual(self.refusals, ())
        self.assertEqual(
            [(item.id, item.name) for item in self.conditions],
            [("C1", MAIN[0]), ("C2", MAIN[1]), ("C3", MAIN[2]), ("C4", MAIN[3])],
        )
        self.assertEqual(
            [item.raw for item in self.conditions], [self.files[name] for name in MAIN]
        )
        self.assertEqual(self.report.title, "Generator outage at four bay temperatures")
        self.assertEqual(
            [entry["reproduction"] for entry in self.report.results["conditions"]],
            ["reproduced"] * 4,
        )
        self.assertIsNone(self.report.results["flag"])
        self.assertEqual(
            self.report.text,
            {
                PEAK: {
                    "explanation": "The bay ran <hotter> than the fan model assumes.",
                    "improvement": "",
                }
            },
        )

    def test_statistics_of_typed_values_match_the_pinned_errors(self):
        entry = self.report.outcome_results(PEAK)
        self.assertEqual(
            (entry["counted"], entry["n"], entry["inside"], entry["below"], entry["above"]),
            (4, 4, 3, ["C3"], []),
        )
        self.assertEqual([item["error"] for item in entry["withheld"]], list(PEAK_ERRORS))
        self.assertEqual(
            [item["condition"] for item in entry["withheld"]], ["C1", "C2", "C3", "C4"]
        )
        self.assertEqual((entry["bias"], entry["rmse"]), (3.75, math.sqrt(14.375)))
        self.assertAlmostEqual(entry["withheld_rmse"], 0.7454, places=4)
        self.assertEqual(entry["largest"], {"condition": "C3", "error": 4.5})
        self.assertEqual(
            reconciliation.agreement_cells(entry),
            (
                "Peak bay temperature (°C)",
                "4",
                "4",
                "3 of 4",
                "+3.75 °C (n = 4)",
                "3.79 °C (n = 4)",
                "0.745 °C (n = 4)",
                "C3: +4.5 °C",
            ),
        )

    def test_the_latest_entry_for_each_outcome_counts(self):
        rows = [
            entry for entry in self.report.results["measurements"] if entry["condition"] == "C1"
        ]
        self.assertEqual(
            [
                (entry["number"], entry["outcome"], entry["error"], entry["superseded_by"])
                for entry in rows
            ],
            [(1, PEAK, 10.0, 2), (2, PEAK, 4.0, None), (3, EMPTY, None, None)],
        )
        self.assertEqual(
            reconciliation.condition_measurements(self.report, self.conditions[0]),
            "3 (2 counted, 1 superseded)",
        )
        cells = reconciliation.measurement_cells(self.report)
        self.assertEqual(
            [row[8] for row in cells[:3]], ["Superseded by measurement 2", "Counted", "Counted"]
        )

    def test_unscored_rows_count_and_one_scored_condition_has_no_held_out_value(self):
        entry = self.report.outcome_results(EMPTY)
        self.assertEqual(
            (
                entry["counted"],
                entry["n"],
                entry["after_end"],
                entry["bias"],
                entry["withheld"],
                entry["withheld_rmse"],
            ),
            (2, 1, ["C1"], 2.0, None, None),
        )
        cells = reconciliation.agreement_cells(entry)
        self.assertEqual(cells[1:3], ("2 (1 not scored)", "1 (one condition)"))
        self.assertEqual(cells[6], "Not computed: needs at least 2 scored conditions")
        summary = reconciliation.difference_summary(entry)
        self.assertIn("After scenario end, not scored: C1.", summary)
        self.assertIn("Held-out RMSE: not computed: needs at least 2 scored conditions.", summary)
        self.assertIsNone(self.report.outcome_results("energy_unserved_wh"))

    def test_refused_records_are_named_with_the_reason(self):
        data = json.loads(self.files[MAIN[2]])
        data["measurements"][0]["value"] += 1.0
        cases = [
            (
                "edited.json",
                json.dumps(data).encode(),
                "edited.json cannot be verified, so it was not added. "
                "Measurement 1 was changed, removed or reordered",
            ),
            (
                "no-measurements.json",
                self.files["no-measurements.json"],
                "no-measurements.json has no measurements",
            ),
            (
                "copy.json",
                self.files[MAIN[1]],
                f"copy.json holds the same prediction as {MAIN[1]} (C2)",
            ),
            (
                "same-aircraft.json",
                self.files["same-aircraft.json"],
                f"same-aircraft.json and {MAIN[1]} (C2) describe the same aircraft and scenario",
            ),
            (
                "notes.json",
                b"not JSON",
                "notes.json is not a prediction record Studio can read, so it was not added. "
                "Prediction record must contain valid UTF-8 JSON.",
            ),
            (
                "aircraft.json",
                OUTAGE.read_bytes(),
                "aircraft.json is not a prediction record Studio can read",
            ),
        ]
        for name, raw, message in cases:
            with self.subTest(name):
                with self.assertRaises(ValueError) as caught:
                    reconciliation.admit(self.conditions, name, raw)
                self.assertIn(message, str(caught.exception))
        for raw, message in (
            (
                b" " * (predictions.MAX_RECORD_BYTES + 1),
                "Prediction records must be 4 MB or smaller.",
            ),
            (b'{"format": 1, "format": 2}', "Prediction record repeats the field 'format'."),
        ):
            with self.assertRaisesRegex(
                ValueError,
                f"^big.json is not a prediction record Studio can read, so it "
                f"was not added. {message}$",
            ):
                reconciliation.admit(self.conditions, "big.json", raw)
        full = self.conditions[:1] * reconciliation.MAX_CONDITIONS
        with self.assertRaisesRegex(
            ValueError, "^A report can hold at most 40 conditions, so extra.json was not "
        ):
            reconciliation.admit(full, "extra.json", self.files["half-spread.json"])
        conditions, refusals = reconciliation.add_records(
            self.conditions,
            [
                self.folder / "missing.json",
                self.folder / "same-aircraft.json",
                self.folder / "half-spread.json",
            ],
        )
        self.assertEqual([item.name for item in conditions], [*MAIN, "half-spread.json"])
        self.assertEqual(len(refusals), 2)
        self.assertRegex(
            refusals[0], r"^missing\.json could not be read, so it was not added\. .+\.$"
        )
        self.assertIn(f"same-aircraft.json and {MAIN[1]} (C2)", refusals[1])
        self.assertEqual(reconciliation.record_name(Path("folder") / "a\tb.json"), "a?b.json")

    def test_mixed_model_versions_and_spreads_are_flagged_not_refused(self):
        conditions, refusals = reconciliation.add_records(
            self.conditions, [self.folder / "half-spread.json", self.folder / "next-solver.json"]
        )
        self.assertEqual(refusals, ())
        reruns = {**self.reruns, **reconciliation.rerun_all(conditions[4:])}
        self.assertEqual(
            [reruns[item.record.prediction_sha256].status for item in conditions[4:]],
            ["reproduced", "not run"],
        )
        report = reconciliation.build_report("Mixed", conditions, None, reruns)
        solver = model.SOLVER_VERSION
        flag = report.results["flag"]
        self.assertEqual(
            flag,
            f"Conditions were predicted with different model versions and spreads: C1–C5 solver "
            f"{solver}, C6 solver {solver + 1}; C1–C4, C6 spread 1×, C5 spread 0.5×.",
        )
        self.assertIn(flag, reconciliation.summary_lines(report))
        self.assertIn(f'<p class="flag">{flag}</p>', reconciliation.report_html(report))
        self.assertEqual(report.index()["report"]["results"]["flag"], flag)

    def test_input_rankings_need_a_rerun_that_reproduces_the_record(self):
        entry = self.report.outcome_results(PEAK)
        self.assertEqual(entry["sensitivity"]["condition"], "C3")
        ranked = self.reruns[self.conditions[2].record.prediction_sha256].sensitivity[PEAK]
        self.assertEqual(
            [
                (item["key"], item["component_id"], item["correlation"])
                for item in entry["sensitivity"]["inputs"]
            ],
            [
                (score.assumption.key, score.assumption.component_id, score.correlation)
                for score in ranked[: reconciliation.TOP_INPUTS]
            ],
        )
        text = reconciliation.improvement_summary(self.report, entry)
        self.assertIn(
            "Inputs most associated with C3's predicted peak bay temperature (Spearman ρ: association "
            "within the ensemble, not the cause of the difference):",
            text,
        )
        self.assertIn(f"Suggested measurement: {ranked[0].assumption.measurement}", text)
        version = uncertainty.ENSEMBLE_VERSION
        with patch.object(uncertainty, "ENSEMBLE_VERSION", version + 1):
            not_run = reconciliation.rerun_condition(self.conditions[2].record)
        self.assertEqual((not_run.status, not_run.sensitivity), ("not run", None))
        report = reconciliation.build_report(
            "",
            self.conditions,
            None,
            {**self.reruns, self.conditions[2].record.prediction_sha256: not_run},
        )
        entry = report.outcome_results(PEAK)
        self.assertIsNone(entry["sensitivity"]["inputs"])
        self.assertIn(
            f"C3's ensemble was not re-run, so the inputs behind C3's predicted peak bay temperature are not "
            f"ranked. Ensemble method version {version} → {version + 1}.",
            reconciliation.improvement_summary(report, entry),
        )
        conditions, _ = reconciliation.add_records((), [self.folder / "edited-band.json"])
        rerun = reconciliation.rerun_condition(conditions[0].record)
        self.assertEqual((rerun.status, rerun.sensitivity), ("not reproduced", None))
        self.assertIn("peak bay temperature median", rerun.message)
        report = reconciliation.build_report(
            "", conditions, None, {conditions[0].record.prediction_sha256: rerun}
        )
        entry = report.outcome_results(PEAK)
        self.assertIsNone(entry["sensitivity"]["inputs"])
        self.assertIn(
            "C1's ensemble was not reproduced, so the inputs",
            reconciliation.improvement_summary(report, entry),
        )
        # A suggested measurement appears only where the input carries its text.
        stored = dict(self.report.outcome_results(PEAK)["sensitivity"]["inputs"][0], measurement="")
        entry = {
            **self.report.outcome_results(PEAK),
            "sensitivity": {"condition": "C3", "inputs": [stored]},
        }
        self.assertNotIn(
            "Suggested measurement", reconciliation.improvement_summary(self.report, entry)
        )
        entry["sensitivity"]["inputs"] = []
        self.assertEqual(
            reconciliation.improvement_summary(self.report, entry),
            "No sampled input is associated with C3's predicted peak bay temperature.",
        )
        # A re-run that cannot start or that fails is reported, not raised.
        record = self.conditions[0].record
        with patch.object(
            predictions, "reproduction_plan", side_effect=RecursionError("nested too deeply")
        ):
            self.assertEqual(
                reconciliation.rerun_condition(record).reasons,
                ("This Studio cannot load the recorded aircraft: nested too deeply",),
            )
        with patch.object(
            predictions, "rerun", side_effect=ValueError("Sample count must be an integer.")
        ):
            failed = reconciliation.rerun_condition(record)
        self.assertEqual(
            (failed.status, failed.message),
            ("not reproduced", "The re-run failed: Sample count must be an integer."),
        )
        with patch.object(
            predictions, "assess", side_effect=OverflowError("int too large to convert to float")
        ):
            failed = reconciliation.rerun_condition(record)
        self.assertEqual(
            (failed.status, failed.message),
            (
                "not reproduced",
                "The re-run could not be compared with "
                "the record: int too large to convert "
                "to float",
            ),
        )

    def test_inputs_left_unranked_say_why(self):
        cases = {
            "zero-spread.json": (
                PEAK,
                "C1's ensemble has spread 0, so no input was varied and none is ranked for "
                "C1's predicted peak bay temperature.",
            ),
            "two-samples.json": (
                PEAK,
                "No input is ranked for C1's predicted peak bay temperature: its ensemble has "
                "only 2 runs, too few to rank inputs (needs 3).",
            ),
            "narrow-spread.json": (
                SOC,
                "Every run gives the same value for C1's predicted final battery charge, so "
                "no input is ranked.",
            ),
        }
        for name, (key, text) in cases.items():
            with self.subTest(name):
                conditions = reconciliation.numbered(parsed(name))
                report = reconciliation.build_report(
                    "", conditions, None, reconciliation.rerun_all(conditions)
                )
                self.assertEqual(report.results["conditions"][0]["reproduction"], "reproduced")
                entry = report.outcome_results(key)
                self.assertEqual(entry["sensitivity"]["inputs"], [])
                self.assertEqual(reconciliation.improvement_summary(report, entry), text)

    def test_inputs_tied_with_the_third_are_all_listed_and_numbered_alike(self):
        conditions = reconciliation.numbered(parsed("tied-inputs.json"))
        reruns = reconciliation.rerun_all(conditions)
        ranked = reruns[conditions[0].record.prediction_sha256].sensitivity[EMPTY]
        # The second to sixth inputs share |ρ| 0.8, so listing only three would leave three out by input order.
        self.assertTrue(all(math.isclose(abs(score.correlation), 0.8) for score in ranked[1:6]))
        self.assertLess(abs(ranked[6].correlation), 0.7)
        report = reconciliation.build_report("", conditions, None, reruns)
        inputs = report.outcome_results(EMPTY)["sensitivity"]["inputs"]
        self.assertEqual(
            [(item["key"], item["component_id"]) for item in inputs],
            [(score.assumption.key, score.assumption.component_id) for score in ranked[:6]],
        )
        lines = reconciliation.improvement_summary(
            report, report.outcome_results(EMPTY)
        ).splitlines()
        self.assertEqual(
            [line.split(". ")[0] for line in lines[1:7]], ["1", "2", "2", "2", "2", "2"]
        )
        self.assertEqual(lines[7], "Ranked over the 4 of 8 runs that emptied.")
        # The bundle check expects the same list, in any order of tied inputs.
        path = self.folder / "tied.zip"
        index = reconciliation.write_bundle(path, report)
        self.assertEqual(reconciliation.check_bundle(reconciliation.read_bundle(path)).exit_code, 0)
        listed = index["report"]["results"]["outcomes"]
        tied = next(entry for entry in listed if entry["outcome"] == EMPTY)["sensitivity"]["inputs"]
        score = ranked[6]
        seventh = {
            "key": score.assumption.key,
            "component_id": score.assumption.component_id,
            "label": score.assumption.label,
            "basis": score.assumption.basis,
            "correlation": score.correlation,
            "measurement": score.assumption.measurement,
        }
        for name, inputs, message in (
            ("reordered ties", [tied[0], *reversed(tied[1:])], None),
            ("dropped tie", tied[:5], "inputs: the bundle lists 5 inputs, recomputed 6."),
            (
                "untied sixth",
                [*tied[:5], seventh],
                "inputs: input 6 is listed, but its |ρ| does not tie input 3's.",
            ),
        ):
            with self.subTest(name):
                data = json.loads(json.dumps(index))
                next(
                    entry
                    for entry in data["report"]["results"]["outcomes"]
                    if entry["outcome"] == EMPTY
                )["sensitivity"]["inputs"] = inputs
                data["report_sha256"] = predictions.sha256_hex(
                    predictions.canonical_json(data["report"])
                )
                check = reconciliation.check_bundle(
                    reconciliation.Bundle(data, reconciliation.read_bundle(path).records)
                )
                self.assertEqual(check.exit_code, 1 if message else 0, check.differences)
                if message:
                    self.assertTrue(
                        any(line.endswith(message) for line in check.differences), check.differences
                    )

    def test_spreads_that_read_alike_are_shown_in_full(self):
        conditions = reconciliation.numbered(parsed(MAIN[0], "near-spread.json"))
        report = reconciliation.build_report("", conditions)
        self.assertEqual(
            report.results["flag"],
            "Conditions were predicted with different spreads: C1 spread 1.0×, C2 spread 1.0000001×.",
        )
        self.assertEqual(
            [row[4].split(" · ")[2] for row in reconciliation.condition_rows(report)],
            ["spread 1.0×", "spread 1.0000001×"],
        )
        self.assertEqual(
            reconciliation.condition_ensemble(conditions[1].record).split(" · ")[2], "spread 1×"
        )

    def test_numbers_beyond_floating_point_are_not_computed_or_refused_plainly(self):
        # Medians of 1e308 are finite, but no prediction comes near them: a report refuses them, naming the file,
        # the outcome and the value. Numbered directly, they still show what floating point cannot hold.
        for name in HUGE:
            with self.assertRaisesRegex(
                ValueError,
                f"^{name} predicts a peak bay temperature 5th percentile of "
                "1e\\+308 °C, outside the ±1,000,000,000 °C a report accepts, so "
                "it was not added.$",
            ):
                reconciliation.admit((), name, self.files[name])
        conditions = reconciliation.numbered(parsed(*HUGE))
        report = reconciliation.build_report(
            "Huge", conditions, None, reconciliation.rerun_all(conditions)
        )
        entry = report.outcome_results(PEAK)
        self.assertEqual(
            (entry["bias"], entry["rmse"], entry["withheld_rmse"], entry["not_computed"]),
            (None, None, 0.0, {"bias": "overflow", "rmse": "overflow"}),
        )
        reason = "the peak bay temperature errors are too large for floating point"
        self.assertEqual(
            reconciliation.agreement_cells(entry)[4:7],
            (f"Not computed: {reason}", f"Not computed: {reason}", "0 °C (n = 2)"),
        )
        self.assertTrue(
            reconciliation.difference_summary(entry).endswith(
                f"Held-out RMSE 0 °C (n = 2). Bias and RMSE not computed: {reason}."
            )
        )
        self.assertIn(
            f"RMSE not computed: {reason}.", reconciliation.chart_description(report, PEAK)
        )
        self.assertIn(f"<td>Not computed: {reason}</td>", reconciliation.report_html(report))
        self.assertEqual(
            report.index()["report"]["results"]["outcomes"][0]["not_computed"],
            {"bias": "overflow", "rmse": "overflow"},
        )
        # A result that JSON cannot hold is refused in plain words.
        results = json.loads(json.dumps(self.report.results))
        next(item for item in results["outcomes"] if item["outcome"] == PEAK)["rmse"] = math.inf
        with self.assertRaisesRegex(
            ValueError,
            "^The report cannot be exported: results › outcomes › peak_temp_c › "
            "rmse is not a finite number.$",
        ):
            replace(self.report, results=results).index()
        # A whole number that no float can hold keeps a record out of a report; Predictions still opens it.
        data = rehashed(json.loads(self.files[MAIN[2]]))
        data["prediction"]["aircraft"]["scenario"]["ambient_c"] = 10**400
        path = self.folder / "huge-ambient.json"
        path.write_text(json.dumps(rehashed(data)), encoding="utf-8")
        self.assertTrue(predictions.load_record(path).verified)
        message = (
            "huge-ambient.json holds a 401-digit whole number at prediction › aircraft › scenario › ambient_c, "
            "too large for Studio to compute with, so it was not added."
        )
        self.assertEqual(
            reconciliation.add_records(self.conditions, [path]), (self.conditions, (message,))
        )
        # A whole-number median just below the largest float, with a whole-number measurement, and medians of 1e15
        # are refused plainly: no error from them is meaningful, and the first would not even become a float.
        near = 2**1024 - 2**970 - 1
        for value, shown in ((near, repr(near)[:39] + "…"), (1e15, "1000000000000000.0")):
            with self.subTest(shown):
                data = json.loads(self.files[MAIN[2]])
                data["prediction"]["outcomes"][PEAK].update(p05=value, p50=value, p95=value)
                data["measurements"][0]["value"] = -80
                path = self.folder / "edited-median.json"
                path.write_text(json.dumps(rehashed(data)), encoding="utf-8")
                self.assertTrue(predictions.load_record(path).verified)
                message = (
                    f"edited-median.json predicts a peak bay temperature 5th percentile of {shown} °C, outside "
                    "the ±1,000,000,000 °C a report accepts, so it was not added."
                )
                self.assertEqual(reconciliation.add_records((), [path]), ((), (message,)))
        # A record Studio wrote is unaffected.
        self.assertTrue(reconciliation.admit((), MAIN[0], self.files[MAIN[0]]).verified)

    def test_unscored_pending_and_unchecked_states_read_plainly(self):
        entry = {
            "outcome": EMPTY,
            "counted": 2,
            "n": 0,
            "inside": 0,
            "below": [],
            "above": [],
            "not_predicted": ["C1"],
            "after_end": ["C2"],
            "bias": None,
            "rmse": None,
            "largest": None,
            "withheld": None,
            "withheld_rmse": None,
            "sensitivity": None,
        }
        self.assertEqual(
            reconciliation.agreement_cells(entry),
            (
                "Time to empty (min)",
                "2 (2 not scored)",
                "0",
                "—",
                "No scored measurement",
                "—",
                "—",
                "—",
            ),
        )
        self.assertEqual(
            reconciliation.difference_summary(entry),
            "No scored measurement. Not predicted: C1. After scenario end, not scored: C2.",
        )
        self.assertEqual(
            reconciliation.improvement_summary(self.report, entry),
            "No scored measurement, so no condition's ensemble is examined.",
        )
        only = reconciliation.numbered(parsed(MAIN[0]))  # its time to empty outlasted the scenario
        report = reconciliation.build_report("", only, None, reconciliation.rerun_all(only))
        self.assertEqual(report.outcome_results(EMPTY)["n"], 0)
        self.assertEqual(
            reconciliation.chart_description(report, EMPTY),
            "No scored measurement of time to empty to plot.",
        )
        self.assertNotIn("<h3>Time to empty (min)</h3>", reconciliation.report_html(report))
        self.assertEqual(report.sha256, report.index()["report_sha256"])
        pending = reconciliation.build_report("", self.conditions)
        unchecked = reconciliation.build_report(
            "", self.conditions, None, {sha256: Rerun("not checked", "") for sha256 in self.reruns}
        )
        for report, status, improvement in (
            (
                pending,
                "Re-running…",
                "Re-running C3's ensemble to rank the inputs behind C3's predicted peak bay "
                "temperature…",
            ),
            (
                unchecked,
                "Not re-run here",
                "C3's ensemble was not re-run here, so the inputs behind C3's predicted "
                "peak bay temperature are not ranked.",
            ),
        ):
            self.assertEqual(reconciliation.condition_rows(report)[0][6], status)
            self.assertEqual(
                reconciliation.improvement_summary(report, report.outcome_results(PEAK)),
                improvement,
            )
        calm = predictions.Record(
            {
                "prediction": {
                    "aircraft": {
                        "name": "Bench",
                        "scenario": {
                            "duration_min": 30.0,
                            "ambient_c": 18.5,
                            "fault": "None",
                            "fault_min": 10.0,
                        },
                    }
                }
            }
        )
        self.assertEqual(
            reconciliation.condition_scenario(calm),
            "Bench: 18.5 °C ambient, no fault, 30 min scenario",
        )

    def test_html_marks_measured_values_as_entered_by_student(self):
        page = reconciliation.report_html(self.report, {PEAK: b"\x89PNG\r\n\x1a\n"})
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertIn("<th>Measured (entered by student)</th>", page)
        self.assertIn(
            "Measured values were typed by students and are marked &quot;entered by student&quot;",
            page,
        )
        value = self.conditions[2].record.measurements[0]["value"]
        p50 = self.conditions[2].record.prediction["outcomes"][PEAK]["p50"]
        self.assertIn(
            f"<tr><td>C3</td><td>1</td><td>Peak bay temperature</td><td>{value:.6g} °C</td>", page
        )
        self.assertIn(f"<td>{p50:.4g} °C</td><td>Below band</td><td>+4.5 °C</td>", page)
        self.assertIn(self.report.index()["report_sha256"], page)
        self.assertIn("The bay ran &lt;hotter&gt; than the fan model assumes.", page)
        self.assertIn(
            '<img src="data:image/png;base64,iVBORw0KGgo=" width="640" alt="Predicted median against '
            "measured peak bay temperature in °C for C1–C4",
            page,
        )
        self.assertNotIn("http://", page)
        self.assertNotIn('src="http', page)
        self.assertIn(
            "Rubric items are Studio&#x27;s mapping to two items of the AIAA Design/Build/Fly 2026–27 "
            "rubric",
            page,
        )
        self.assertNotRegex(page, r"\b(pts|points)\b")
        self.assertIn("C4 measurement 1: bench-log.csv · 23 bytes · SHA-256 ", page)

    def test_export_waits_for_reruns_and_checks_the_text(self):
        pending = reconciliation.build_report("", self.conditions)
        self.assertTrue(pending.pending)
        with self.assertRaisesRegex(ValueError, "still re-running"):
            pending.index()
        unchecked = reconciliation.build_report(
            "", self.conditions, None, {sha256: Rerun("not checked", "") for sha256 in self.reruns}
        )
        with self.assertRaisesRegex(ValueError, "were not re-run"):
            unchecked.index()
        with self.assertRaisesRegex(ValueError, "title contains a control character"):
            reconciliation.check_text("Two\nlines", {})
        with self.assertRaisesRegex(
            ValueError, "The planned improvement for peak bay temperature must contain"
        ):
            reconciliation.check_text("", {PEAK: {"improvement": "x" * 2001}})
        with self.assertRaisesRegex(
            ValueError, "The explanation for peak bay temperature must be text."
        ):
            reconciliation.check_text("", {PEAK: {"explanation": 3}})
        with self.assertRaisesRegex(ValueError, "names an unknown outcome: 'drag'"):
            reconciliation.check_text("", {"drag": {}})
        reconciliation.check_text("  ", {PEAK: {"explanation": " ", "improvement": None}})
        with (
            self.assertRaisesRegex(ValueError, "larger than 8 MB"),
            patch.object(reconciliation, "MAX_INDEX_BYTES", 100),
        ):
            reconciliation.write_bundle(self.folder / "too-big.zip", self.report)
        self.assertFalse((self.folder / "too-big.zip").exists())


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.conditions = reconciliation.numbered(parsed(*MAIN))
        cls.reruns = reconciliation.rerun_all(cls.conditions)
        report = reconciliation.build_report("Outage", cls.conditions, TEXT, cls.reruns)
        cls.path = Path(folder.name) / "bundle.zip"
        cls.report, cls.index = report, reconciliation.write_bundle(cls.path, report)
        with zipfile.ZipFile(cls.path) as archive:
            cls.members = [(info.filename, archive.read(info)) for info in archive.infolist()]

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.numbers = itertools.count(1)

    def bundle(self, members):
        path = self.folder / f"bundle-{next(self.numbers)}.zip"
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # zipfile warns about a duplicate name
            with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
                for member, data in members:
                    archive.writestr(studio_entry(member), data)
        return path

    def rewritten(self, old, new):
        """The bundle with a stored name replaced by one of the same length in both of its headers, as a ZIP tool
        other than Studio could write it."""
        data = self.path.read_bytes()
        self.assertEqual((len(new), data.count(old)), (len(old), 2))
        path = self.folder / f"rewritten-{next(self.numbers)}.zip"
        path.write_bytes(data.replace(old, new))
        return path

    def written(self, member=None, **options):
        """The bundle written member by member with ZipInfo options, such as a compression method or comment, or
        with force_zip64 through ZipFile.open()."""
        path = self.folder / f"written-{next(self.numbers)}.zip"
        zip64 = options.pop("force_zip64", False)
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, data in self.members:
                info = studio_entry(name)
                if member in (None, name):
                    for key, value in options.items():
                        setattr(info, key, value)
                with archive.open(
                    info, "w", force_zip64=zip64 and member in (None, name)
                ) as handle:
                    handle.write(data)
        return path

    def edited(self, change, *, rehash=True):
        """The bundle with reconciliation.json's report changed, and its SHA-256 recomputed unless rehash=False."""
        index = json.loads(dict(self.members)[INDEX_NAME])
        change(index["report"])
        if rehash:
            index["report_sha256"] = predictions.sha256_hex(
                predictions.canonical_json(index["report"])
            )
        return self.bundle(
            [
                (name, json.dumps(index).encode() if name == INDEX_NAME else data)
                for name, data in self.members
            ]
        )

    def check(self, path=None):
        return reconciliation.check_bundle(reconciliation.read_bundle(path or self.path))

    def run_main(self, path):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = reconciliation.main([str(path)])
        return code, out.getvalue(), err.getvalue()

    @staticmethod
    def peak(report):
        return next(entry for entry in report["results"]["outcomes"] if entry["outcome"] == PEAK)

    def list_fourth_input(self, report):
        """List C3's fourth-ranked input in place of its third, with its true correlation."""
        score = reconciliation.rerun_condition(self.conditions[2].record).sensitivity[PEAK][3]
        item = score.assumption
        self.peak(report)["sensitivity"]["inputs"][2] = {
            "key": item.key,
            "component_id": item.component_id,
            "label": item.label,
            "basis": item.basis,
            "correlation": score.correlation,
            "measurement": item.measurement,
        }

    def test_an_untouched_bundle_recomputes_and_reproduces(self):
        self.assertEqual(
            [name for name, _ in self.members],
            [INDEX_NAME, *(f"records/C{n}.json" for n in range(1, 5))],
        )
        self.assertEqual(
            [data for _, data in self.members[1:]], [record_files()[name] for name in MAIN]
        )
        self.assertEqual(list(self.index), ["format", "report", "report_sha256"])
        self.assertEqual(self.index["format"], "aerostudio.reconciliation.v1")
        self.assertEqual(
            self.index["report"]["conditions"][0],
            {
                "id": "C1",
                "file": "records/C1.json",
                "name": MAIN[0],
                "prediction_sha256": self.conditions[0].record.prediction_sha256,
                "measurements": 3,
                "last_measurement_sha256": self.conditions[0].record.measurements[-1]["sha256"],
            },
        )
        code, out, err = self.run_main(self.path)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"Report SHA-256 {self.index['report_sha256']}", out)
        # Exit 0 shows a consistent bundle; the hashes to compare with those handed in show whose it is.
        self.assertIn(
            "Prediction SHA-256 of each condition:\n"
            + "".join(
                f"  C{number} {condition.record.prediction_sha256}\n"
                for number, condition in enumerate(self.conditions, 1)
            )
            + reconciliation.NO_SIGNATURE
            + "\n",
            out,
        )
        self.assertIn(
            "Peak bay temperature (°C): 4 counted, scored 4; inside band 3 of 4; bias +3.75 °C (n = 4); "
            "RMSE 3.79 °C (n = 4); held-out RMSE 0.745 °C (n = 4); largest C3: +4.5 °C",
            out,
        )
        self.assertIn('marked "entered by student" in each record', out)
        self.assertTrue(out.rstrip().endswith("including the re-run ensembles."))
        # Within 3.1's tolerance, a stored correlation still matches another machine's re-run.
        nudged = self.edited(
            lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                correlation=self.peak(report)["sensitivity"]["inputs"][0]["correlation"]
                * (1 + 1e-12)
            )
        )
        self.assertEqual(self.check(nudged).exit_code, 0)
        # A suggested measurement is the exporting Studio's wording, for display only: a later rewording is no edit.
        reworded = self.edited(
            lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                measurement="Reworded by a later Studio."
            )
        )
        self.assertEqual(self.check(reworded).exit_code, 0)
        unsuggested = self.edited(
            lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(measurement=None)
        )
        self.assertEqual(self.check(unsuggested).exit_code, 0)

    def test_an_edited_number_or_text_is_named(self):
        for rehash in (False, True):
            with self.subTest(rehash=rehash):
                code, out, _ = self.run_main(
                    self.edited(lambda report: self.peak(report).update(bias=3.5), rehash=rehash)
                )
                self.assertEqual(code, 1)
                self.assertIn(
                    "results › outcomes › peak_temp_c › bias: bundle 3.5, recomputed 3.75.", out
                )
                self.assertEqual("its report SHA-256 no longer matches" in out, not rehash)
        cases = {
            "held-out": (
                lambda report: self.peak(report)["withheld"][2].update(corrected=1.25),
                "results › outcomes › peak_temp_c › withheld › C3 › corrected: bundle 1.25, recomputed 1.0.",
            ),
            "counting": (
                lambda report: report["results"]["measurements"][0].update(superseded_by=None),
                "results › measurements › C1 measurement 1 › superseded_by: bundle null, recomputed 2.",
            ),
            "correlation": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                    correlation=0.5
                ),
                "sensitivity › inputs › input 1 › correlation: bundle 0.5, recomputed ",
            ),
            "ranking order": (
                lambda report: self.peak(report)["sensitivity"]["inputs"].reverse(),
                "sensitivity › inputs: input 2 has a larger |ρ| than input 1.",
            ),
            "dropped input": (
                lambda report: self.peak(report)["sensitivity"]["inputs"].pop(),
                "sensitivity › inputs: the bundle lists 2 inputs, recomputed 3.",
            ),
            "input key": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                    key=["capacity_wh"]
                ),
                "sensitivity › inputs › input 1: the key and component ID must be text.",
            ),
            "text": (
                lambda report: report["text"].update(
                    {"energy_unserved_wh": {"explanation": "Why", "improvement": ""}}
                ),
                "The report text names unserved energy, which has no counted measurement.",
            ),
            "listed record": (
                lambda report: report["conditions"][0].update(
                    prediction_sha256=report["conditions"][1]["prediction_sha256"]
                ),
                "C1: the record holds prediction SHA-256",
            ),
            "count": (
                lambda report: report["conditions"][0].update(measurements=2),
                "C1: the record holds 3 measurements, but the index lists 2, so measurements were added or "
                "removed.",
            ),
            "last measurement": (
                lambda report: report["conditions"][0].update(last_measurement_sha256="0" * 64),
                "C1: the record's last measurement differs from the one the index lists.",
            ),
            "unstripped text": (
                lambda report: report["text"][PEAK].update(explanation=" Padded"),
                "The report text is not stored as Studio stores it",
            ),
            "object": (
                lambda report: self.peak(report).update(largest=5),
                "results › outcomes › peak_temp_c › largest: the bundle holds 5, not an object.",
            ),
            "missing field": (
                lambda report: report["results"].pop("flag"),
                "results: the bundle has no 'flag'.",
            ),
            "extra field": (
                lambda report: report["results"].update(note="x"),
                "results: the bundle has an unexpected 'note'.",
            ),
            "entries": (
                lambda report: report["results"]["measurements"].pop(),
                "results › measurements: the bundle holds 6 entries, recomputed 7 entries.",
            ),
            "outcomes": (
                lambda report: report["results"].update(outcomes={}),
                "results › outcomes: the bundle holds {}, recomputed 2 entries.",
            ),
            "outcome order": (
                lambda report: report["results"]["outcomes"].reverse(),
                'results › outcomes › time_to_empty_min › outcome: bundle "peak_temp_c", recomputed '
                '"time_to_empty_min".',
            ),
            "no ranking": (
                lambda report: self.peak(report)["sensitivity"].update(inputs=None),
                "sensitivity › inputs: bundle null, recomputed [{",
            ),
            "input fields": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].clear(),
                "input 1: the entry must have the fields key, component_id, label, basis, correlation, "
                "measurement.",
            ),
            "unknown input": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(key="drag_n"),
                "is not among the re-run's associated inputs.",
            ),
            "repeated input": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][1].update(
                    self.peak(report)["sensitivity"]["inputs"][0]
                ),
                "sensitivity › inputs › input 2: listed twice.",
            ),
            "skipped input": (self.list_fourth_input, "ranks above a listed input."),
            "suggested measurement": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                    measurement={"a": 1}
                ),
                'sensitivity › inputs › input 1 › measurement: bundle {"a": 1}, but a suggested '
                "measurement is text or null.",
            ),
            "numeric suggestion": (
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                    measurement=10**30
                ),
                "input 1 › measurement: bundle 1000000000000000000000000000000, but a "
                "suggested measurement is text or null.",
            ),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name):
                check = self.check(self.edited(change))
                self.assertEqual(check.exit_code, 1)
                self.assertTrue(
                    any(message in line for line in check.differences), check.differences
                )

    def test_numbers_beyond_floating_point_are_checked_without_a_traceback(self):
        conditions = reconciliation.numbered(parsed(*HUGE))
        report = reconciliation.build_report(
            "Huge", conditions, None, reconciliation.rerun_all(conditions)
        )
        reconciliation.write_bundle(self.folder / "huge.zip", report)
        code, out, err = self.run_main(self.folder / "huge.zip")
        self.assertEqual((code, err), (1, ""))
        # Studio does not add a record with medians of 1e308 to a report, so the check names each record and
        # recomputes nothing from them.
        refused = [
            f"C{n}: records/C{n}.json predicts a peak bay temperature 5th percentile of 1e+308 °C, outside the "
            "±1,000,000,000 °C a report accepts, and Studio does not add such a record to a report."
            for n in (1, 2)
        ]
        self.assertEqual(
            [line[4:] for line in out.splitlines() if line.startswith("  - ")], refused
        )
        self.assertIn("Not checked: The results were not recomputed", out)
        unchecked = reconciliation.check_bundle(
            reconciliation.read_bundle(self.folder / "huge.zip"), rerun=False
        )
        self.assertEqual(unchecked.differences, tuple(refused))
        # A whole number that no float can hold is named, as Studio would not add its record to a report.
        data = json.loads(dict(self.members)["records/C3.json"])
        data["prediction"]["outcomes"][PEAK]["p95"] = 10**400
        path = self.bundle(
            [
                (name, json.dumps(rehashed(data)).encode() if name == "records/C3.json" else raw)
                for name, raw in self.members
            ]
        )
        code, out, err = self.run_main(path)
        self.assertEqual((code, err), (1, ""))
        self.assertIn(
            "C3: records/C3.json holds a 401-digit whole number at prediction › outcomes › peak_temp_c › p95, "
            "too large for Studio to compute with, and Studio does not add such a record to a report.",
            out,
        )
        # So is a whole-number median just below the largest float, with a whole-number measurement, whose error
        # would not become a float.
        near = 2**1024 - 2**970 - 1
        data = json.loads(dict(self.members)["records/C3.json"])
        data["prediction"]["outcomes"][PEAK].update(p05=near, p50=near, p95=near)
        data["measurements"][0]["value"] = -80
        path = self.bundle(
            [
                (name, json.dumps(rehashed(data)).encode() if name == "records/C3.json" else raw)
                for name, raw in self.members
            ]
        )
        code, out, err = self.run_main(path)
        self.assertEqual((code, err), (1, ""))
        self.assertIn(
            f"C3: records/C3.json predicts a peak bay temperature 5th percentile of {repr(near)[:39]}… °C, "
            "outside the ±1,000,000,000 °C a report accepts, and Studio does not add such a record to a "
            "report.",
            out,
        )
        # A whole number that no float can hold in reconciliation.json is named, and the bundle is not read.
        path = self.edited(
            lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(correlation=10**400)
        )
        code, out, err = self.run_main(path)
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(
            err,
            f"Cannot read {path}: reconciliation.json holds a 401-digit whole number at report › "
            "results › outcomes › peak_temp_c › sensitivity › inputs › 1 › correlation, too large for "
            "Studio to compute with, so it was not read.\n",
        )

    def test_an_edited_or_unreadable_record_is_named(self):
        raw = dict(self.members)["records/C2.json"]
        at = raw.index(b"Illustrative")
        cases = {
            "one byte": (
                raw[:at] + b"i" + raw[at + 1 :],
                "C2: the record no longer verifies: Measurement 1 was "
                "changed, removed or reordered since it was attached.",
            ),
            "not JSON": (
                b"{",
                "C2: records/C2.json does not load: Prediction record must contain valid UTF-8 JSON.",
            ),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name):
                path = self.bundle(
                    [
                        (member, data if member == "records/C2.json" else original)
                        for member, original in self.members
                    ]
                )
                code, out, err = self.run_main(path)
                self.assertEqual((code, err), (1, ""))
                self.assertIn(message, out)

    def test_a_check_gives_each_condition_and_the_re_run_it_compared_by_condition_id(self):
        bundle = reconciliation.read_bundle(self.path)
        ids = [item.id for item in self.conditions]
        check = reconciliation.check_bundle(bundle, reruns=self.reruns)
        self.assertEqual(check.exit_code, 0)
        self.assertEqual([item.id for item in check.conditions], ids)
        self.assertEqual(check.conditions, check.report.conditions)
        self.assertEqual(list(check.reruns), ids)  # in condition order
        for item in self.conditions:
            self.assertIs(check.reruns[item.id], self.reruns[item.record.prediction_sha256])
        self.assertEqual({rerun.status for rerun in check.reruns.values()}, {"reproduced"})
        # Why a condition does not reproduce is on its re-run, so a grader need not read it from the difference text.
        second = self.conditions[1]
        moved = {
            **self.reruns,
            second.record.prediction_sha256: reconciliation.Rerun(
                "not reproduced", "The median moved."
            ),
        }
        check = reconciliation.check_bundle(bundle, reruns=moved)
        self.assertEqual(check.exit_code, 1)
        self.assertEqual(
            (check.reruns[second.id].status, check.reruns[second.id].message),
            ("not reproduced", "The median moved."),
        )
        self.assertEqual(
            [key for key, rerun in check.reruns.items() if rerun.status == "reproduced"],
            [key for key in ids if key != second.id],
        )
        # Checked without re-running, each condition's re-run is "not checked".
        check = reconciliation.check_bundle(bundle, rerun=False)
        self.assertEqual(
            {key: rerun.status for key, rerun in check.reruns.items()},
            dict.fromkeys(ids, "not checked"),
        )
        self.assertEqual(check.conditions, check.report.conditions)

    def test_a_check_that_recomputes_no_results_still_gives_the_parsed_conditions(self):
        members = dict(self.members)
        path = self.bundle(
            [
                (member, b"{" if member == "records/C2.json" else data)
                for member, data in self.members
            ]
        )
        bundle = reconciliation.read_bundle(path)
        with patch.object(
            reconciliation, "rerun_condition", side_effect=AssertionError("re-ran a condition")
        ):
            check = reconciliation.check_bundle(bundle)
        self.assertIsNone(check.report)
        self.assertEqual(
            check.unchecked,
            (
                "The results were not recomputed, because a record does not load or "
                "cannot join a report.",
            ),
        )
        # The same parse as bundle_conditions(), so a grader need not parse the records again.
        self.assertEqual(
            [None if item is None else (item.id, item.name, item.raw) for item in check.conditions],
            [
                None if item is None else (item.id, item.name, item.raw)
                for item in reconciliation.bundle_conditions(bundle)[0]
            ],
        )
        self.assertEqual(
            [None if item is None else (item.id, item.raw) for item in check.conditions],
            [
                ("C1", members["records/C1.json"]),
                None,
                ("C3", members["records/C3.json"]),
                ("C4", members["records/C4.json"]),
            ],
        )
        self.assertEqual(check.reruns, {})  # nothing was re-run

    def test_another_solver_or_ensemble_version_leaves_reproduction_unchecked(self):
        solver, ensemble = model.SOLVER_VERSION, uncertainty.ENSEMBLE_VERSION
        for change, reason in (
            (
                patch.object(model, "SOLVER_VERSION", solver + 1),
                f"Solver version {solver} → {solver + 1}.",
            ),
            (
                patch.object(uncertainty, "ENSEMBLE_VERSION", ensemble + 1),
                f"Ensemble method version {ensemble} → {ensemble + 1}.",
            ),
        ):
            with self.subTest(reason), change:
                check = self.check()
                self.assertEqual(
                    (check.exit_code, check.differences, len(check.unchecked)), (2, (), 4)
                )
                self.assertIn(
                    f"C1's ensemble cannot be re-run here, so its reproduction and input rankings are not "
                    f"checked. {reason}",
                    check.unchecked[0],
                )
                code, out, _ = self.run_main(self.path)
                self.assertEqual(code, 2)
                self.assertIn("Nothing checked differs, but the check is incomplete", out)
                # The statistics are still recomputed and compared.
                changed = self.edited(lambda report: self.peak(report).update(rmse=3.0))
                self.assertEqual(self.check(changed).exit_code, 1)
        check = reconciliation.check_bundle(reconciliation.read_bundle(self.path), rerun=False)
        self.assertEqual((check.exit_code, check.differences), (2, ()))
        self.assertEqual(check.report.results["conditions"][0]["reproduction"], "not checked")

    def test_a_condition_the_exporting_studio_could_not_rerun_is_noted_when_it_reproduces_here(
        self,
    ):
        # A later Studio, at the next solver version, cannot re-run these records and exports them as not run.
        with patch.object(model, "SOLVER_VERSION", model.SOLVER_VERSION + 1):
            conditions = reconciliation.numbered(parsed(MAIN[0], "edited-band.json"))
            reruns = reconciliation.rerun_all(conditions)
            for name, items in (("later-C1.zip", conditions[:1]), ("later.zip", conditions)):
                reconciliation.write_bundle(
                    self.folder / name, reconciliation.build_report("Later", items, None, reruns)
                )
            later = reconciliation.current_versions()
        self.assertEqual({rerun.status for rerun in reruns.values()}, {"not run"})
        # Untouched and checked by this Studio, which re-runs C1 and reproduces it: a note, not a difference.
        note = (
            f"C1 was re-run here and reproduces its record. The exporting Studio {json.dumps(later['studio'])} "
            f"(solver "
            f"{later['solver']}, ensemble {later['ensemble']}) stored it as not run, so no input ranking from it "
            "is compared with this re-run."
        )
        code, out, err = self.run_main(self.folder / "later-C1.zip")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"Note: {note}", out)
        # Exit 0 says what was checked and points to the note, rather than that every number matches the re-runs.
        self.assertTrue(
            out.rstrip().endswith(
                "Everything checked matches: every record verifies, every number in the bundle matches a recomputation "
                "from the records, and every ensemble re-runs here and reproduces its record. No input ranking from a "
                "condition noted above was compared: see the note."
            )
        )
        self.assertNotIn("including the re-run ensembles", out)
        # Checked without re-running, nothing was re-run here, so C1 is unchecked and no note says it reproduces.
        check = reconciliation.check_bundle(
            reconciliation.read_bundle(self.folder / "later-C1.zip"), rerun=False
        )
        self.assertEqual((check.exit_code, check.differences, check.notes), (2, (), ()))
        self.assertEqual(
            check.unchecked,
            ("The ensembles were not re-run, so reproduction and input rankings are not checked.",),
        )
        # A re-run here that does not reproduce stays a difference: C2's band was edited.
        check = self.check(self.folder / "later.zip")
        self.assertEqual((check.exit_code, check.notes), (1, (note,)))
        self.assertEqual([line for line in check.differences if "C1" in line], [])
        self.assertTrue(
            check.differences[0].startswith(
                "C2: re-running its ensemble does not reproduce the record."
            )
        )

        # Exported by a Studio of this one's versions, which could have re-run it, "not run" is a difference.
        def not_run(report):
            report["results"]["conditions"][0].update(
                reproduction="not run", not_run_reasons=["Solver version 2 → 3."]
            )
            for entry in report["results"]["outcomes"]:
                if entry["sensitivity"] and entry["sensitivity"]["condition"] == "C1":
                    entry["sensitivity"]["inputs"] = None

        check = self.check(self.edited(not_run))
        self.assertEqual((check.exit_code, check.notes), (1, ()))
        self.assertIn(
            'results › conditions › C1 › reproduction: bundle "not run", recomputed "reproduced".',
            check.differences,
        )
        # Stored as not run by an exporter of other versions, a condition must still hold what such an exporter
        # stores: its reasons, and no input ranking from it. An invented ranking, or anything but null, is a
        # difference, even beside the note.
        invented = {
            "key": "made_up",
            "component_id": "nothing-01",
            "label": "Pilot skill",
            "basis": "manufacturer",
            "correlation": 0.99,
            "measurement": "Invented suggestion.",
        }

        def noted(versions, inputs, reasons):
            def change(report):
                report["versions"].update(versions)
                report["results"]["conditions"][2].update(
                    reproduction="not run", not_run_reasons=list(reasons)
                )
                self.peak(report)["sensitivity"]["inputs"] = (
                    inputs  # C3 has the largest peak discrepancy
                )

            return self.check(self.edited(change))

        for name, versions, inputs, reasons, message in (
            (
                "an edited Studio string and an invented ranking",
                {"studio": "0.2.9"},
                [invented],
                ("Invented reason.",),
                'peak_temp_c › sensitivity › inputs: bundle [{"key": "made_up", ',
            ),
            (
                "an edited solver and inputs replaced by text",
                {"solver": model.SOLVER_VERSION - 1},
                "anything",
                ("Invented reason.",),
                'peak_temp_c › sensitivity › inputs: bundle "anything", expected null: the '
                "bundle stores C3 as not run, and a Studio that could not re-run it ranks no "
                "inputs from it.",
            ),
            (
                "no reasons",
                {"studio": "0.2.9"},
                None,
                (),
                "results › conditions › C3 › not_run_reasons: bundle [], but a Studio that stores a condition as not "
                "run gives its reasons as text.",
            ),
        ):
            with self.subTest(name):
                check = noted(versions, inputs, reasons)
                self.assertEqual((check.exit_code, len(check.notes)), (1, 1))
                self.assertTrue(
                    any(message in line for line in check.differences), check.differences
                )

    def test_anything_a_check_does_not_anticipate_ends_without_a_traceback(self):
        for target, error, message in (
            (
                "summary_lines",
                OverflowError("int too large to convert to float"),
                "int too large to convert to float",
            ),
            ("check_bundle", ArithmeticError(), "ArithmeticError"),
        ):
            with self.subTest(target), patch.object(reconciliation, target, side_effect=error):
                self.assertEqual(
                    self.run_main(self.path), (2, "", f"Cannot check {self.path}: {message}\n")
                )
        with patch.object(reconciliation, "read_bundle", side_effect=TypeError("unexpected")):
            self.assertEqual(
                self.run_main(self.path), (2, "", f"Cannot read {self.path}: unexpected\n")
            )
        # --help says what exit 0 can and cannot show.
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            reconciliation.main(["--help"])
        text = " ".join(out.getvalue().split())
        self.assertIn(
            "A bundle has no signature, so this cannot show that nobody edited the report or a record and "
            "recomputed its hashes",
            text,
        )
        self.assertIn("compare the SHA-256s the check prints with those handed in", text)

    def test_reproduction_failures_and_refused_contents_are_reported(self):
        cases = [
            (
                (MAIN[0], "edited-band.json"),
                1,
                "C2: re-running its ensemble does not reproduce the record. "
                "Not reproduced: largest difference",
            ),
            ((MAIN[0], "next-solver.json"), 2, "C2's ensemble cannot be re-run here"),
            (
                (MAIN[1], "same-aircraft.json"),
                1,
                "C2: the record holds the same aircraft and scenario as C1",
            ),
        ]
        for names, code, message in cases:
            with self.subTest(names):
                conditions = reconciliation.numbered(parsed(*names))
                report = reconciliation.build_report(
                    "", conditions, None, reconciliation.rerun_all(conditions)
                )
                reconciliation.write_bundle(self.folder / "bundle.zip", report)
                check = self.check(self.folder / "bundle.zip")
                self.assertEqual(check.exit_code, code)
                self.assertTrue(
                    any(message in line for line in check.differences + check.unchecked),
                    check.differences + check.unchecked,
                )
        # Records listed out of time order are a difference too.
        swapped = tuple(
            Condition(f"C{number}", item.name, item.raw, item.record)
            for number, item in enumerate(reversed(self.conditions[:2]), 1)
        )
        report = reconciliation.build_report("", swapped, None, reconciliation.rerun_all(swapped))
        reconciliation.write_bundle(self.folder / "swapped.zip", report)
        self.assertIn(
            "The conditions are not numbered in order of prediction time, as Studio numbers them.",
            self.check(self.folder / "swapped.zip").differences,
        )

    def test_unsafe_unexpected_or_unreadable_bundles_exit_2_without_a_traceback(self):
        index, records = self.members[0], self.members[1:]
        cases = {
            "zip slip": (
                [*self.members, ("records/../../evil.json", b"{}")],
                "a path that leaves its folder",
            ),
            "absolute": ([*self.members, ("/evil.json", b"{}")], "an absolute path, '/evil.json'"),
            "drive": ([*self.members, ("C:/evil.json", b"{}")], "an absolute path, 'C:/evil.json'"),
            "duplicate": ([*self.members, records[0]], "two files with the same name"),
            "extra": ([*self.members, ("notes.txt", b"Hello")], "an unexpected file, 'notes.txt'"),
            "unlisted": (
                [*self.members, ("records/C5.json", b"{}")],
                "an unexpected file, 'records/C5.json'",
            ),
            "missing": (self.members[:-1], "The bundle is missing records/C4.json."),
            "oversize": (
                [
                    index,
                    ("records/C1.json", b" " * (predictions.MAX_RECORD_BYTES + 1)),
                    *records[1:],
                ],
                "records/C1.json in the bundle is larger than 4 MB.",
            ),
            "too many": (
                [*self.members, *((f"extra-{n}.json", b"{}") for n in range(40))],
                "holds 45 files",
            ),
            "not JSON": (
                [(INDEX_NAME, b"{not JSON"), *records],
                "reconciliation.json must contain valid UTF-8 JSON.",
            ),
            "repeated field": (
                [(INDEX_NAME, b'{"format": 1, "format": 2}'), *records],
                "repeats the field 'format'",
            ),
            "not finite": (
                [(INDEX_NAME, b'{"format": NaN}'), *records],
                "contains NaN, which is not a finite number.",
            ),
            "other format": (
                [(INDEX_NAME, b'{"format": "aerostudio.prediction.v1"}'), *records],
                "not in the aerostudio.reconciliation.v1 format",
            ),
            "no index": (records, "has no reconciliation.json"),
        }
        paths = {
            name: (self.bundle(members), message) for name, (members, message) in cases.items()
        }
        refused_index = {
            "counting": (
                lambda report: report.update(counting="mean"),
                "The report counts measurements as 'mean'",
            ),
            "numbering": (
                lambda report: report["conditions"].reverse(),
                "Condition 1 must have ID C1 and file records/C1.json.",
            ),
            "no conditions": (
                lambda report: report.update(conditions=[]),
                "The report must list 1–40 conditions.",
            ),
            "folder name": (
                lambda report: report["conditions"][0].update(name="folder/x.json"),
                "Condition 1 file name must not include a folder.",
            ),
            "no measurement": (
                lambda report: report["conditions"][0].update(measurements=0),
                "Condition 1 measurement count must be a whole number from 1 to 500.",
            ),
            "version": (
                lambda report: report["versions"].update(solver=0),
                "The report's solver version must be a whole number from 1.",
            ),
            "text": (
                lambda report: report.update(text=[]),
                "The report text must be a JSON object.",
            ),
            "text outcome": (
                lambda report: report["text"].update(drag={"explanation": "", "improvement": ""}),
                "The report text names an unknown outcome: 'drag'.",
            ),
            "results": (
                lambda report: report.update(results=[]),
                "The report results must be a JSON object.",
            ),
        }
        paths.update(
            {
                name: (self.edited(change), message)
                for name, (change, message) in refused_index.items()
            }
        )
        damaged = {}
        with zipfile.ZipFile(self.path) as archive:
            damaged["encrypted"] = bytearray(self.path.read_bytes())
            damaged["encrypted"][archive.start_dir + 8] |= (
                1  # the first central directory entry's encryption flag
            )
            damaged["corrupt"] = bytearray(self.path.read_bytes())
            start = archive.getinfo("records/C1.json").header_offset
            data = (
                start
                + 30
                + int.from_bytes(damaged["corrupt"][start + 26 : start + 28], "little")
                + int.from_bytes(damaged["corrupt"][start + 28 : start + 30], "little")
            )
            damaged["corrupt"][data + 20 : data + 40] = bytes(20)
        for name, data in damaged.items():
            (self.folder / f"{name}.zip").write_bytes(data)
        (self.folder / "text.zip").write_text("Not a ZIP file.", encoding="utf-8")
        paths.update(
            {
                "encrypted": (self.folder / "encrypted.zip", "is encrypted, so it was not read."),
                "corrupt": (
                    self.folder / "corrupt.zip",
                    f"Cannot read {self.folder / 'corrupt.zip'}: "
                    "records/C1.json in the bundle could not be read: ",
                ),
                "not a ZIP": (self.folder / "text.zip", "This file is not a readable ZIP bundle"),
                "absent": (
                    self.folder / "absent.zip",
                    f"Cannot read {self.folder / 'absent.zip'}: ",
                ),
                "folder": (self.folder, f"Cannot read {self.folder}: "),
            }
        )
        for name, (path, message) in paths.items():
            with self.subTest(name):
                code, out, err = self.run_main(path)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
                self.assertNotIn("Traceback", err)
        for constant, message in (
            ("MAX_ARCHIVE_BYTES", "Reconciliation bundles must be 0 MB or smaller."),
            ("MAX_BUNDLE_BYTES", "at most 1,000 are read."),
        ):
            with self.subTest(constant), patch.object(reconciliation, constant, 1000):
                code, _, err = self.run_main(self.path)
                self.assertEqual(code, 2)
                self.assertIn(message, err)
        with patch.object(reconciliation, "check_bundle", side_effect=KeyError("results")):
            code, out, err = self.run_main(self.path)
        self.assertEqual((code, out, err), (2, "", f"Cannot check {self.path}: 'results'\n"))

    def test_archives_unlike_studio_bundles_are_refused_before_any_member_is_read(self):
        # Every case read, unpacked and checked before this release: each method below is read without a bound
        # on its output, and a corrupt LZMA member ended in a traceback.
        cases = {
            "LZMA": (
                self.written("records/C2.json", compress_type=zipfile.ZIP_LZMA),
                "records/C2.json in the bundle is compressed with LZMA; Studio reads only bundles stored or "
                "deflated, as it writes them.",
            ),
            "BZIP2": (
                self.written("records/C3.json", compress_type=zipfile.ZIP_BZIP2),
                "records/C3.json in the bundle is compressed with BZIP2",
            ),
            "ZIP64 entry": (
                self.written(INDEX_NAME, force_zip64=True),
                "reconciliation.json in the bundle uses ZIP64, which a reconciliation bundle never "
                "needs, so it was not read.",
            ),
            "ZIP64 field": (
                self.written("records/C1.json", extra=struct.pack("<HHQ", 1, 8, 0)),
                "records/C1.json in the bundle uses ZIP64",
            ),
            "long comments": (
                self.written(comment=b"x" * 20_000),
                "The bundle's list of files takes 100,",
            ),
            "backslash": (
                self.rewritten(b"records/C1.json", b"records\\C1.json"),
                "a file name with a backslash or NUL character, 'records\\\\C1.json', so it was not read.",
            ),
            "NUL": (self.rewritten(b"records/C4.json", b"records/C4.json"), None),  # replaced below
        }
        # zipfile cuts a stored name at NUL, so "reconciliation.json\0exe" would pass as reconciliation.json.
        index, records = self.members[0], self.members[1:]
        placeholder = self.bundle([("reconciliation.json.exe", index[1]), *records])
        data = placeholder.read_bytes()
        self.assertEqual(data.count(b"reconciliation.json.exe"), 2)
        placeholder.write_bytes(
            data.replace(b"reconciliation.json.exe", b"reconciliation.json\0exe")
        )
        cases["NUL"] = (
            placeholder,
            "a file name with a backslash or NUL character, 'reconciliation.json\\x00exe'",
        )
        with patch.object(
            zipfile, "ZIP_FILECOUNT_LIMIT", 1
        ):  # zipfile then ends the archive with ZIP64 records
            cases["ZIP64 directory"] = (
                self.bundle(self.members),
                "The bundle uses ZIP64, which a reconciliation "
                "bundle never needs, so it was not read.",
            )
        # A Unicode Path field gives a member a second name that zipfile and unzip tools show; Studio writes no
        # extra field at all.
        unicode_path = (
            struct.pack("<HHBL", 0x7075, 5 + 9, 1, zlib.crc32(b"records/C1.json")) + b"evil.json"
        )
        cases["Unicode Path field"] = (
            self.written("records/C1.json", extra=unicode_path),
            "records/C1.json in the bundle carries a second name, 'evil.json', that zipfile "
            "and other ZIP tools show in its place, so it was not read.",
        )
        cases["timestamp field"] = (
            self.written("records/C2.json", extra=struct.pack("<HHBL", 0x5455, 5, 1, 0)),
            "records/C2.json in the bundle has an extra ZIP field, which Studio never writes, "
            "so it was not read.",
        )
        # Windows tar shows a member flagged as an MS-DOS folder as a folder, whatever the check read from it.
        cases["folder attribute"] = (
            self.written("records/C1.json", external_attr=(0o100644 << 16) | 0x10),
            "records/C1.json in the bundle has file attributes or a comment that Studio "
            "never writes, such as a folder's, so it was not read.",
        )
        cases["member comment"] = (
            self.written("records/C3.json", comment=b"note"),
            "records/C3.json in the bundle has file attributes or a comment",
        )
        disks = bytearray(self.path.read_bytes())
        struct.pack_into("<HH", disks, disks.rfind(b"PK\x05\x06") + 4, 1, 1)
        (self.folder / "disks.zip").write_bytes(disks)
        cases["second disk"] = (
            self.folder / "disks.zip",
            "The bundle says it spans more than one disk, which a "
            "Studio bundle never does, so it was not read.",
        )
        # Two bundles in one file read as the second, though the file starts with the first.
        concatenated = self.folder / "concatenated.zip"
        concatenated.write_bytes(
            self.edited(lambda report: report.update(title="Edited title")).read_bytes()
            + self.path.read_bytes()
        )
        cases["two bundles"] = (
            concatenated,
            "The bundle has bytes before or inside its ZIP archive, which a Studio "
            "bundle never has, so it was not read.",
        )
        for name, (path, message) in cases.items():
            with self.subTest(name):
                code, out, err = self.run_main(path)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
                self.assertNotIn("Traceback", err)
        # The stated number of files is checked before zipfile parses the central directory, and the files
        # zipfile finds are counted again.
        data = bytearray(self.path.read_bytes())
        struct.pack_into("<HH", data, data.rfind(b"PK\x05\x06") + 8, 1000, 1000)
        (self.folder / "count.zip").write_bytes(data)
        with patch.object(
            zipfile, "ZipFile", side_effect=AssertionError("zipfile parsed the archive")
        ):
            with self.assertRaisesRegex(
                ValueError,
                "^The bundle holds 1000 files; a reconciliation bundle holds at most 41.$",
            ):
                reconciliation.read_bundle(self.folder / "count.zip")
        data = bytearray(
            self.bundle(
                [*self.members, *((f"records/C{n}.json", b"{}") for n in range(5, 46))]
            ).read_bytes()
        )
        struct.pack_into("<HH", data, data.rfind(b"PK\x05\x06") + 8, 5, 5)
        (self.folder / "understated.zip").write_bytes(data)
        with self.assertRaisesRegex(
            ValueError, "^The bundle holds 46 files; a reconciliation bundle holds at most 41.$"
        ):
            reconciliation.read_bundle(self.folder / "understated.zip")

    def test_bytes_that_zip_tools_read_differently_are_refused_before_any_member_is_read(self):
        # zipfile finds members through the bundle's list of files, the central directory, but Windows tar also
        # reads each member's local header, and every tool finds the end record from the end of the file. Before this
        # release each case below exited 0, but for "local name", which zipfile refused only on opening the member:
        # tar listed records/C1.json as ../../evil.json in the first, and both bundles' files in "two counts".
        edited = self.edited(lambda report: report.update(title="Edited title"))
        with zipfile.ZipFile(edited) as archive:
            other = [(info.filename, archive.read(info)) for info in archive.infolist()]

        def built(members, start=0, extra=None):
            """Local headers and data laid out as Studio writes them, but for extra={name: field} in a local
            header only, and then their list of files, with offsets counted from start."""
            body, listing = bytearray(), bytearray()
            for name, data in members:
                packer = zlib.compressobj(6, zlib.DEFLATED, -15)
                packed = packer.compress(data) + packer.flush()
                fields = (0, 8, 0, 0x5821, zlib.crc32(data), len(packed), len(data), len(name))
                field = (extra or {}).get(name, b"")
                listing += (
                    struct.pack(
                        "<4s6H3L5H2L",
                        b"PK\x01\x02",
                        20,
                        20,
                        *fields,
                        0,
                        0,
                        0,
                        0,
                        0o100644 << 16,
                        start + len(body),
                    )
                    + name.encode()
                )
                body += struct.pack("<4s5H3L2H", b"PK\x03\x04", 20, *fields, len(field))
                body += name.encode() + field + packed
            return bytes(body), bytes(listing)

        def end(listing, offset, here=5, comment=b""):
            return (
                struct.pack(
                    "<4s4H2LH", b"PK\x05\x06", 0, 0, here, 5, len(listing), offset, len(comment)
                )
                + comment
            )

        body, listing = built(self.members)
        (self.folder / "by-hand.zip").write_bytes(body + listing + end(listing, len(body)))
        self.assertEqual(
            reconciliation.read_bundle(self.folder / "by-hand.zip"),
            reconciliation.read_bundle(self.path),
        )
        unread = (
            "The bundle has bytes before or inside its ZIP archive, which a Studio bundle never has, so it was "
            "not read."
        )
        unlike = (
            "records/C3.json in the bundle has a local header that differs from its entry in the bundle's list "
            "of files, which Studio never writes, so it was not read."
        )
        cases = {}
        unicode_path = (
            struct.pack("<HHBL", 0x7075, 5 + 15, 1, zlib.crc32(b"records/C1.json"))
            + b"../../evil.json"
        )
        timestamp = struct.pack("<HHBL", 0x5455, 5, 1, 0)
        for name, field in (("records/C1.json", unicode_path), ("records/C2.json", timestamp)):
            local, local_listing = built(self.members, extra={name: field})
            cases[f"local extra field in {name}"] = (
                local + local_listing + end(local_listing, len(local)),
                f"{name} in the bundle has an extra ZIP field, which Studio never writes, so it was not read.",
            )
        data = self.path.read_bytes()
        with zipfile.ZipFile(self.path) as archive:
            header = archive.getinfo("records/C3.json").header_offset
        for field, at, value in (
            ("flags", 6, b"\x08"),
            ("method", 8, b"\0"),
            ("CRC", 14, bytes(4)),
            ("size", 22, bytes(4)),
            ("name", 30 + 9, b"9"),
        ):
            patched = bytearray(data)
            patched[header + at : header + at + len(value)] = value
            cases[f"local {field}"] = (bytes(patched), unlike)
        prefix = edited.read_bytes()
        shifted, shifted_listing = built(self.members, start=len(prefix))
        cases["a bundle before"] = (
            prefix + shifted + shifted_listing + end(shifted_listing, len(prefix) + len(shifted)),
            unread,
        )
        first, first_listing = built(self.members[:2])
        rest, rest_listing = built(self.members[2:], start=len(first) + 100)
        cases["a gap between members"] = (
            first
            + bytes(100)
            + rest
            + first_listing
            + rest_listing
            + end(first_listing + rest_listing, len(first) + 100 + len(rest)),
            unread,
        )
        cases["a gap before the list"] = (
            body + bytes(1000) + listing + end(listing, len(body) + 1000),
            unread,
        )
        # The edited bundle after this one's members, with this one's list and end record in its end record's comment.
        other_body, other_listing = built(other, start=len(body))
        at = len(body) + len(other_body)
        for label, here, message in (
            ("a list in a comment", 5, unread),
            (
                "two counts",
                0,
                "The bundle states both 0 and 5 as its number of files, so it was not read.",
            ),
        ):
            comment = listing + end(listing, at + len(other_listing) + 22, here)
            cases[label] = (
                body + other_body + other_listing + end(other_listing, at, comment=comment),
                message,
            )
        after = (
            "The bundle has a ZIP comment or bytes after its end, which a Studio bundle never has, so it was not "
            "read."
        )
        cases["a comment"] = (data[:-2] + struct.pack("<H", 6) + b"Hello.", after)
        cases["bytes after the end"] = (data + bytes(10), after)
        overrun = bytearray(data)
        struct.pack_into(
            "<H", overrun, overrun.rfind(b"PK\x01\x02") + 32, 2
        )  # a comment past the end of the list
        cases["an entry past the list"] = (bytes(overrun), unread)
        fewer = bytearray(data)
        struct.pack_into("<HH", fewer, fewer.rfind(b"PK\x05\x06") + 8, 4, 4)
        cases["fewer files stated"] = (
            bytes(fewer),
            "The bundle states that it holds 4 files but lists 5, so it was not read.",
        )
        for number, (label, (raw, message)) in enumerate(cases.items()):
            with self.subTest(label):
                path = self.folder / f"case-{number}.zip"
                path.write_bytes(raw)
                with patch.object(
                    reconciliation, "_member", side_effect=AssertionError("a member was opened")
                ):
                    code, out, err = self.run_main(path)
                self.assertEqual((code, out, err), (2, "", f"Cannot read {path}: {message}\n"))

    def test_errors_inside_the_zip_layer_are_refused_in_plain_words(self):
        with patch.object(
            zipfile.ZipExtFile, "read", side_effect=lzma.LZMAError("Corrupt input data")
        ):
            with self.assertRaisesRegex(
                ValueError,
                "^reconciliation.json in the bundle could not be read: Corrupt input data$",
            ):
                reconciliation.read_bundle(self.path)
        with patch.object(zipfile, "ZipFile", side_effect=RuntimeError):
            with self.assertRaisesRegex(ValueError, "^The bundle could not be read: RuntimeError$"):
                reconciliation.read_bundle(self.path)
        # A stored name marked as UTF-8 that is not, and text that cannot be encoded, are named plainly. Such a name
        # in the member's own header only differs from its entry in the list of files, and is refused as that.
        named = []
        for headers in (
            2,
            1,
        ):  # the name in the central directory and the member's header, then only the latter
            data = bytearray(
                self.path.read_bytes().replace(b"records/C1.json", b"records/C\xff.json", headers)
            )
            if headers == 2:
                flags = data.rfind(b"records/C\xff.json") - 46 + 9  # in the central directory entry
            else:
                flags = data.find(b"records/C\xff.json") - 30 + 7  # in the member's own header
            data[flags] |= 0x08  # general purpose flag bit 11: the name is UTF-8
            named.append(self.folder / f"named-{headers}.zip")
            named[-1].write_bytes(data)
        surrogate = self.edited(
            lambda report: report["results"].update(flag="\ud800"), rehash=False
        )
        for path, message in (
            (named[0], "A file name in the bundle is not valid UTF-8, so it was not read."),
            (
                named[1],
                "records/C1.json in the bundle has a local header that differs from its "
                "entry in the bundle's list of files, which Studio never writes, so it was "
                "not read.",
            ),
            (
                surrogate,
                "reconciliation.json contains text that is not valid Unicode, so it was not read.",
            ),
        ):
            with self.subTest(message):
                code, out, err = self.run_main(path)
                self.assertEqual((code, out, err), (2, "", f"Cannot read {path}: {message}\n"))

    def test_a_long_value_is_named_briefly(self):
        code, _, err = self.run_main(
            self.edited(lambda report: report.update(counting="x" * 100_000))
        )
        self.assertEqual(code, 2)
        self.assertIn("The report counts measurements as 'xxxxxxxx", err)
        self.assertLess(len(err), 400)
        check = self.check(
            self.edited(
                lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
                    key="drag" * 25_000
                )
            )
        )
        self.assertEqual(check.exit_code, 1)
        self.assertLess(max(len(line) for line in check.differences), 400)
        # So are field names: an unexpected one in the results, an unknown one in the report, and an unknown or
        # repeated one in a record, each 1,000,000 characters long.
        long = "x" * 1_000_000
        check = self.check(self.edited(lambda report: report["results"].update({long: 1})))
        self.assertEqual(check.exit_code, 1)
        self.assertIn("results: the bundle has an unexpected 'xxxxxxxx", check.differences[0])
        self.assertLess(max(len(line) for line in check.differences), 400)
        code, _, err = self.run_main(self.edited(lambda report: report.update({long: 1})))
        self.assertEqual(code, 2)
        self.assertIn("has an unknown field: 'xxxxxxxx", err)
        self.assertLess(len(err), 400)
        raw = dict(self.members)["records/C1.json"].decode()
        for name, fields in (
            ("unknown", f'"{long}": 1, '),
            ("repeated", f'"{long}": 1, "{long}": 2, '),
        ):
            with self.subTest(name):
                record = ("{" + fields + raw.lstrip()[1:]).encode()
                code, out, err = self.run_main(
                    self.bundle(
                        [
                            (member, record if member == "records/C1.json" else data)
                            for member, data in self.members
                        ]
                    )
                )
                self.assertEqual((code, err), (1, ""))
                self.assertIn("C1: records/C1.json does not load: ", out)
                self.assertLess(max(len(line) for line in out.splitlines()), 400)

    def test_a_repeated_field_is_found_in_one_pass(self):
        # 50,000 distinct fields and one repeat are refused quickly, not by comparing every pair.
        fields = ", ".join(f'"k{number}": {number}' for number in range(50_000))
        path = self.bundle(
            [
                (
                    INDEX_NAME,
                    f'{{"format": "{reconciliation.FORMAT}", {fields}, "k0": 0}}'.encode(),
                ),
                *self.members[1:],
            ]
        )
        start = time.perf_counter()
        with self.assertRaisesRegex(ValueError, "^reconciliation.json repeats the field 'k0'.$"):
            reconciliation.read_bundle(path)
        self.assertLess(time.perf_counter() - start, 5)

    def test_a_bundle_is_on_disk_before_it_replaces_the_target(self):
        calls = []
        fsync, replace_file = os.fsync, os.replace
        with (
            patch.object(os, "fsync", side_effect=lambda fd: (calls.append("fsync"), fsync(fd))[1]),
            patch.object(
                os,
                "replace",
                side_effect=lambda *paths: (calls.append("replace"), replace_file(*paths))[1],
            ),
        ):
            reconciliation.write_bundle(self.folder / "synced.zip", self.report)
        self.assertEqual(calls, ["fsync", "replace"])
        self.assertEqual(self.check(self.folder / "synced.zip").exit_code, 0)
        self.assertEqual([path.name for path in self.folder.iterdir()], ["synced.zip"])

    def test_every_member_is_a_regular_file_readable_by_everyone(self):
        """Through ZipFile.writestr every member was owner-only (0600), so a bundle unzipped on Linux or macOS was its
        owner's alone. Members are now written as study ZIP entries are (SC-09)."""
        with zipfile.ZipFile(self.path) as archive:
            self.assertEqual(
                [info.filename for info in archive.infolist()],
                [
                    INDEX_NAME,
                    *(f"records/C{number}.json" for number in range(1, len(self.conditions) + 1)),
                ],
            )
            for info in archive.infolist():
                with self.subTest(info.filename):
                    self.assertEqual(
                        (info.create_system, oct(info.external_attr >> 16), info.compress_type),
                        (3, "0o100644", zipfile.ZIP_DEFLATED),
                    )
                    self.assertGreater(info.date_time, (1980, 1, 1, 0, 0, 0))  # the export time

    @unittest.skipUnless(os.name == "posix", "Windows files have no POSIX permission bits")
    def test_export_keeps_the_file_mode_and_a_new_file_follows_the_umask(self):
        """Through tempfile, every exported bundle was owner-only (0600), unreadable to teammates (SC-09)."""
        self.addCleanup(os.umask, os.umask(0o027))
        path = self.folder / "shared.zip"
        reconciliation.write_bundle(path, self.report)
        self.assertEqual(oct(stat.S_IMODE(path.stat().st_mode)), "0o640")
        for mode in (0o644, 0o600):
            path.chmod(mode)
            reconciliation.write_bundle(path, self.report)
            self.assertEqual(oct(stat.S_IMODE(path.stat().st_mode)), oct(mode))
        self.assertEqual(os.listdir(self.folder), ["shared.zip"])

    def test_the_module_runs_as_a_command_in_the_console_encoding(self):
        environment = {
            key: value
            for key, value in os.environ.items()
            if key not in ("PYTHONIOENCODING", "PYTHONUTF8")
        }
        command = [sys.executable, "-m", "aerostudio.reconciliation"]
        good = subprocess.run(
            [*command, str(self.path)],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=environment,
        )
        self.assertEqual((good.returncode, good.stderr), (0, ""))
        self.assertIn("Everything matches", good.stdout)
        slip = self.bundle([*self.members, ("../evil.json", b"{}")])
        bad = subprocess.run(
            [*command, str(slip)],
            cwd=ROOT,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            env=environment,
        )
        self.assertEqual(bad.returncode, 2)
        self.assertIn("a path that leaves its folder", bad.stderr)
        self.assertNotIn("Traceback", bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()
