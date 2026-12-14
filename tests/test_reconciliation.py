"""Reconciliation report (roadmap 3.3): statistics across prediction records and the checkable bundle."""
import contextlib
import functools
import io
import itertools
import json
import math
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
import zipfile
from dataclasses import replace
from fractions import Fraction
from pathlib import Path
from unittest.mock import patch

from aerostudio import model, predictions, reconciliation, uncertainty
from aerostudio.reconciliation import INDEX_NAME, Condition, Rerun

ROOT = Path(__file__).resolve().parents[1]
OUTAGE = ROOT / "examples" / "survey-generator-outage.json"
SAMPLES = 16  # small ensembles keep these tests fast; the statistics do not depend on the sample count
PEAK, EMPTY = "peak_temp_c", "time_to_empty_min"
MAIN = ("outage-15C.json", "outage-20C.json", "outage-25C.json", "outage-30C.json")
# Median − measured of peak bay temperature in C1–C4. Every typed value here is illustrative, not a measurement.
PEAK_ERRORS = (4.0, 3.5, 4.5, 3.0)
NOTE = "Illustrative value typed for a test, not a measurement."
TEXT = {PEAK: {"explanation": "  The bay ran <hotter> than the fan model assumes.  ", "improvement": ""},
        EMPTY: {"explanation": " ", "improvement": ""}}


def outage(ambient_c):
    project = model.load_project(OUTAGE)
    return replace(project, scenario=replace(project.scenario, ambient_c=float(ambient_c)))


def median(path, outcome):
    return predictions.load_record(path).prediction["outcomes"][outcome]["p50"]


@functools.cache
def record_files() -> dict:
    """File name → bytes of every test record, built once with the predictions API."""
    files = {}
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        log = folder / "bench-log.csv"
        log.write_bytes(b"time_min,temp_c\n0,20.0\n")

        def make(name, ambient_c, day, measurements=(), *, seed=57, spread=1.0, change=None, file=None):
            path = folder / name
            project = outage(ambient_c)
            result = uncertainty.run_uncertainty(project, samples=SAMPLES, seed=seed, scale=spread)
            prediction = predictions.build_prediction(project, result, None, created_utc=f"2026-12-{day:02d}T09:00:00Z")
            if change:
                change(prediction["outcomes"])
            predictions.save_record(predictions.new_record(prediction), path)
            for outcome, value in measurements:
                predictions.append_measurement(
                    path, expected_sha256=predictions.load_record(path).prediction_sha256, outcome=outcome,
                    value=value(path) if callable(value) else value, unit=uncertainty.OUTCOMES[outcome][1],
                    method_note=NOTE, file=file, recorded_utc="2026-12-14T10:00:00Z")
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
        make("edited-band.json", 10, 9, [(PEAK, 25.0)],
             change=lambda outcomes: outcomes[PEAK].update(p50=outcomes[PEAK]["p50"] + 0.01))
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
        self.assertAlmostEqual(statistics["held_out_rms"], math.sqrt(sum(value * value for value in held_out) / 4),
                               places=15)
        self.assertAlmostEqual(statistics["held_out_rms"], 4 / 3 * math.sqrt(14.375 - 3.75 ** 2), places=15)

    def test_three_conditions_with_mixed_signs(self):
        statistics = reconciliation.error_statistics([2.17, -1.40, 0.65])
        self.assertAlmostEqual(statistics["bias"], 0.47333, places=5)
        self.assertAlmostEqual(statistics["rmse"], 1.5375, places=4)
        self.assertAlmostEqual(statistics["held_out_rms"], 2.19419, places=5)  # 2.1941 to four figures, truncated
        for value, expected in zip(statistics["held_out"], (2.545, -2.81, 0.265)):
            self.assertAlmostEqual(value, expected, places=12)

    def test_one_condition_has_no_held_out_value_and_none_has_no_statistics(self):
        self.assertEqual(reconciliation.error_statistics([2.0]),
                         {"n": 1, "bias": 2.0, "rmse": 2.0, "others_bias": None, "held_out": None,
                          "held_out_rms": None})
        self.assertEqual(reconciliation.error_statistics([]),
                         {"n": 0, "bias": None, "rmse": None, "others_bias": None, "held_out": None,
                          "held_out_rms": None})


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
        cls.conditions, cls.refusals = reconciliation.add_records((), [cls.folder / name for name in reversed(MAIN)])
        cls.reruns = reconciliation.rerun_all(cls.conditions)
        cls.report = reconciliation.build_report("  Generator outage at four bay temperatures ", cls.conditions, TEXT,
                                                 cls.reruns)

    def test_conditions_are_numbered_by_prediction_time_and_reproduce(self):
        self.assertEqual(self.refusals, ())
        self.assertEqual([(item.id, item.name) for item in self.conditions],
                         [("C1", MAIN[0]), ("C2", MAIN[1]), ("C3", MAIN[2]), ("C4", MAIN[3])])
        self.assertEqual([item.raw for item in self.conditions], [self.files[name] for name in MAIN])
        self.assertEqual(self.report.title, "Generator outage at four bay temperatures")
        self.assertEqual([entry["reproduction"] for entry in self.report.results["conditions"]], ["reproduced"] * 4)
        self.assertIsNone(self.report.results["flag"])
        self.assertEqual(self.report.text, {PEAK: {"explanation": "The bay ran <hotter> than the fan model assumes.",
                                                   "improvement": ""}})

    def test_statistics_of_typed_values_match_the_pinned_errors(self):
        entry = self.report.outcome_results(PEAK)
        self.assertEqual((entry["counted"], entry["n"], entry["inside"], entry["below"], entry["above"]),
                         (4, 4, 3, ["C3"], []))
        self.assertEqual([item["error"] for item in entry["withheld"]], list(PEAK_ERRORS))
        self.assertEqual([item["condition"] for item in entry["withheld"]], ["C1", "C2", "C3", "C4"])
        self.assertEqual((entry["bias"], entry["rmse"]), (3.75, math.sqrt(14.375)))
        self.assertAlmostEqual(entry["withheld_rmse"], 0.7454, places=4)
        self.assertEqual(entry["largest"], {"condition": "C3", "error": 4.5})
        self.assertEqual(reconciliation.agreement_cells(entry),
                         ("Peak bay temperature (°C)", "4", "4", "3 of 4", "+3.75 °C (n = 4)", "3.79 °C (n = 4)",
                          "0.745 °C (n = 4)", "C3: +4.5 °C"))

    def test_the_latest_entry_for_each_outcome_counts(self):
        rows = [entry for entry in self.report.results["measurements"] if entry["condition"] == "C1"]
        self.assertEqual([(entry["number"], entry["outcome"], entry["error"], entry["superseded_by"]) for entry in rows],
                         [(1, PEAK, 10.0, 2), (2, PEAK, 4.0, None), (3, EMPTY, None, None)])
        self.assertEqual(reconciliation.condition_measurements(self.report, self.conditions[0]),
                         "3 (2 counted, 1 superseded)")
        cells = reconciliation.measurement_cells(self.report)
        self.assertEqual([row[8] for row in cells[:3]], ["Superseded by measurement 2", "Counted", "Counted"])

    def test_unscored_rows_count_and_one_scored_condition_has_no_held_out_value(self):
        entry = self.report.outcome_results(EMPTY)
        self.assertEqual((entry["counted"], entry["n"], entry["after_end"], entry["bias"], entry["withheld"],
                          entry["withheld_rmse"]), (2, 1, ["C1"], 2.0, None, None))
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
            ("edited.json", json.dumps(data).encode(), "edited.json cannot be verified, so it was not added. "
                                                       "Measurement 1 was changed, removed or reordered"),
            ("no-measurements.json", self.files["no-measurements.json"], "no-measurements.json has no measurements"),
            ("copy.json", self.files[MAIN[1]], f"copy.json holds the same prediction as {MAIN[1]} (C2)"),
            ("same-aircraft.json", self.files["same-aircraft.json"],
             f"same-aircraft.json and {MAIN[1]} (C2) describe the same aircraft and scenario"),
            ("notes.json", b"not JSON", "notes.json is not a prediction record Studio can read, so it was not added. "
                                        "Prediction record must contain valid UTF-8 JSON."),
            ("aircraft.json", OUTAGE.read_bytes(), "aircraft.json is not a prediction record Studio can read"),
        ]
        for name, raw, message in cases:
            with self.subTest(name):
                with self.assertRaises(ValueError) as caught:
                    reconciliation.admit(self.conditions, name, raw)
                self.assertIn(message, str(caught.exception))
        for raw, message in ((b" " * (predictions.MAX_RECORD_BYTES + 1), "Prediction records must be 4 MB or smaller."),
                             (b'{"format": 1, "format": 2}', "Prediction record repeats the field 'format'.")):
            with self.assertRaisesRegex(ValueError, f"^big.json is not a prediction record Studio can read, so it "
                                                    f"was not added. {message}$"):
                reconciliation.admit(self.conditions, "big.json", raw)
        full = self.conditions[:1] * reconciliation.MAX_CONDITIONS
        with self.assertRaisesRegex(ValueError, "^A report can hold at most 40 conditions, so extra.json was not "):
            reconciliation.admit(full, "extra.json", self.files["half-spread.json"])
        conditions, refusals = reconciliation.add_records(self.conditions, [
            self.folder / "missing.json", self.folder / "same-aircraft.json", self.folder / "half-spread.json"])
        self.assertEqual([item.name for item in conditions], [*MAIN, "half-spread.json"])
        self.assertEqual(len(refusals), 2)
        self.assertRegex(refusals[0], r"^missing\.json could not be read, so it was not added\. .+\.$")
        self.assertIn(f"same-aircraft.json and {MAIN[1]} (C2)", refusals[1])
        self.assertEqual(reconciliation.record_name(Path("folder") / "a\tb.json"), "a?b.json")

    def test_mixed_model_versions_and_spreads_are_flagged_not_refused(self):
        conditions, refusals = reconciliation.add_records(
            self.conditions, [self.folder / "half-spread.json", self.folder / "next-solver.json"])
        self.assertEqual(refusals, ())
        reruns = {**self.reruns, **reconciliation.rerun_all(conditions[4:])}
        self.assertEqual([reruns[item.record.prediction_sha256].status for item in conditions[4:]],
                         ["reproduced", "not run"])
        report = reconciliation.build_report("Mixed", conditions, None, reruns)
        solver = model.SOLVER_VERSION
        flag = report.results["flag"]
        self.assertEqual(flag, f"Conditions were predicted with different model versions and spreads: C1–C5 solver "
                               f"{solver}, C6 solver {solver + 1}; C1–C4, C6 spread 1×, C5 spread 0.5×.")
        self.assertIn(flag, reconciliation.summary_lines(report))
        self.assertIn(f'<p class="flag">{flag}</p>', reconciliation.report_html(report))
        self.assertEqual(report.index()["report"]["results"]["flag"], flag)

    def test_input_rankings_need_a_rerun_that_reproduces_the_record(self):
        entry = self.report.outcome_results(PEAK)
        self.assertEqual(entry["sensitivity"]["condition"], "C3")
        ranked = self.reruns[self.conditions[2].record.prediction_sha256].sensitivity[PEAK]
        self.assertEqual([(item["key"], item["component_id"], item["correlation"])
                          for item in entry["sensitivity"]["inputs"]],
                         [(score.assumption.key, score.assumption.component_id, score.correlation)
                          for score in ranked[:reconciliation.TOP_INPUTS]])
        text = reconciliation.improvement_summary(self.report, entry)
        self.assertIn("Inputs most associated with C3's predicted peak bay temperature (Spearman ρ: association "
                      "within the ensemble, not the cause of the difference):", text)
        self.assertIn(f"Suggested measurement: {ranked[0].assumption.measurement}", text)
        version = uncertainty.ENSEMBLE_VERSION
        with patch.object(uncertainty, "ENSEMBLE_VERSION", version + 1):
            not_run = reconciliation.rerun_condition(self.conditions[2].record)
        self.assertEqual((not_run.status, not_run.sensitivity), ("not run", None))
        report = reconciliation.build_report("", self.conditions, None,
                                             {**self.reruns, self.conditions[2].record.prediction_sha256: not_run})
        entry = report.outcome_results(PEAK)
        self.assertIsNone(entry["sensitivity"]["inputs"])
        self.assertIn(f"C3's ensemble was not re-run, so the inputs behind C3's predicted peak bay temperature are not "
                      f"ranked. Ensemble method version {version} → {version + 1}.",
                      reconciliation.improvement_summary(report, entry))
        conditions, _ = reconciliation.add_records((), [self.folder / "edited-band.json"])
        rerun = reconciliation.rerun_condition(conditions[0].record)
        self.assertEqual((rerun.status, rerun.sensitivity), ("not reproduced", None))
        self.assertIn("peak bay temperature median", rerun.message)
        report = reconciliation.build_report("", conditions, None, {conditions[0].record.prediction_sha256: rerun})
        entry = report.outcome_results(PEAK)
        self.assertIsNone(entry["sensitivity"]["inputs"])
        self.assertIn("C1's ensemble was not reproduced, so the inputs", reconciliation.improvement_summary(report, entry))
        # A suggested measurement appears only where the input carries its text.
        stored = dict(self.report.outcome_results(PEAK)["sensitivity"]["inputs"][0], measurement="")
        entry = {**self.report.outcome_results(PEAK), "sensitivity": {"condition": "C3", "inputs": [stored]}}
        self.assertNotIn("Suggested measurement", reconciliation.improvement_summary(self.report, entry))
        entry["sensitivity"]["inputs"] = []
        self.assertEqual(reconciliation.improvement_summary(self.report, entry),
                         "No sampled input is associated with C3's predicted peak bay temperature.")
        # A re-run that cannot start or that fails is reported, not raised.
        record = self.conditions[0].record
        with patch.object(predictions, "reproduction_plan", side_effect=RecursionError("nested too deeply")):
            self.assertEqual(reconciliation.rerun_condition(record).reasons,
                             ("This Studio cannot load the recorded aircraft: nested too deeply",))
        with patch.object(predictions, "rerun", side_effect=ValueError("Sample count must be an integer.")):
            failed = reconciliation.rerun_condition(record)
        self.assertEqual((failed.status, failed.message),
                         ("not reproduced", "The re-run failed: Sample count must be an integer."))

    def test_unscored_pending_and_unchecked_states_read_plainly(self):
        entry = {"outcome": EMPTY, "counted": 2, "n": 0, "inside": 0, "below": [], "above": [],
                 "not_predicted": ["C1"], "after_end": ["C2"], "bias": None, "rmse": None, "largest": None,
                 "withheld": None, "withheld_rmse": None, "sensitivity": None}
        self.assertEqual(reconciliation.agreement_cells(entry),
                         ("Time to empty (min)", "2 (2 not scored)", "0", "—", "No scored measurement", "—", "—", "—"))
        self.assertEqual(reconciliation.difference_summary(entry),
                         "No scored measurement. Below band: none. Above band: none. Not predicted: C1. After scenario "
                         "end, not scored: C2.")
        self.assertEqual(reconciliation.improvement_summary(self.report, entry),
                         "No scored measurement, so no condition's ensemble is examined.")
        only = reconciliation.numbered(parsed(MAIN[0]))  # its time to empty outlasted the scenario
        report = reconciliation.build_report("", only, None, reconciliation.rerun_all(only))
        self.assertEqual(report.outcome_results(EMPTY)["n"], 0)
        self.assertEqual(reconciliation.chart_description(report, EMPTY), "No scored measurement of time to empty to plot.")
        self.assertNotIn("<h3>Time to empty (min)</h3>", reconciliation.report_html(report))
        self.assertEqual(report.sha256, report.index()["report_sha256"])
        pending = reconciliation.build_report("", self.conditions)
        unchecked = reconciliation.build_report("", self.conditions, None,
                                                {sha256: Rerun("not checked", "") for sha256 in self.reruns})
        for report, status, improvement in (
                (pending, "Re-running…", "Re-running C3's ensemble to rank the inputs behind C3's predicted peak bay "
                                         "temperature…"),
                (unchecked, "Not re-run here", "C3's ensemble was not re-run here, so the inputs behind C3's predicted "
                                               "peak bay temperature are not ranked.")):
            self.assertEqual(reconciliation.condition_rows(report)[0][6], status)
            self.assertEqual(reconciliation.improvement_summary(report, report.outcome_results(PEAK)), improvement)
        calm = predictions.Record({"prediction": {"aircraft": {"name": "Bench", "scenario": {
            "duration_min": 30.0, "ambient_c": 18.5, "fault": "None", "fault_min": 10.0}}}})
        self.assertEqual(reconciliation.condition_scenario(calm), "Bench: 18.5 °C ambient, no fault, 30 min scenario")

    def test_html_marks_measured_values_as_entered_by_student(self):
        page = reconciliation.report_html(self.report, {PEAK: b"\x89PNG\r\n\x1a\n"})
        self.assertTrue(page.startswith("<!DOCTYPE html>"))
        self.assertIn("<th>Measured (entered by student)</th>", page)
        self.assertIn("Measured values were typed by students and are marked &quot;entered by student&quot;", page)
        value = self.conditions[2].record.measurements[0]["value"]
        p50 = self.conditions[2].record.prediction["outcomes"][PEAK]["p50"]
        self.assertIn(f"<tr><td>C3</td><td>1</td><td>Peak bay temperature</td><td>{value:.6g} °C</td>", page)
        self.assertIn(f"<td>{p50:.4g} °C</td><td>Below band</td><td>+4.5 °C</td>", page)
        self.assertIn(self.report.index()["report_sha256"], page)
        self.assertIn("The bay ran &lt;hotter&gt; than the fan model assumes.", page)
        self.assertIn('<img src="data:image/png;base64,iVBORw0KGgo=" width="640" alt="Predicted median against '
                      'measured peak bay temperature in °C for C1–C4', page)
        self.assertNotIn("http://", page)
        self.assertNotIn('src="http', page)
        self.assertIn("Rubric items are Studio&#x27;s mapping to two items of the AIAA Design/Build/Fly 2026–27 "
                      "rubric", page)
        self.assertNotRegex(page, r"\b(pts|points)\b")
        self.assertIn("C4 measurement 1: bench-log.csv · 23 bytes · SHA-256 ", page)

    def test_export_waits_for_reruns_and_checks_the_text(self):
        pending = reconciliation.build_report("", self.conditions)
        self.assertTrue(pending.pending)
        with self.assertRaisesRegex(ValueError, "still re-running"):
            pending.index()
        unchecked = reconciliation.build_report("", self.conditions, None,
                                                {sha256: Rerun("not checked", "") for sha256 in self.reruns})
        with self.assertRaisesRegex(ValueError, "were not re-run"):
            unchecked.index()
        with self.assertRaisesRegex(ValueError, "title contains a control character"):
            reconciliation.check_text("Two\nlines", {})
        with self.assertRaisesRegex(ValueError, "The planned improvement for peak bay temperature must contain"):
            reconciliation.check_text("", {PEAK: {"improvement": "x" * 2001}})
        with self.assertRaisesRegex(ValueError, "The explanation for peak bay temperature must be text."):
            reconciliation.check_text("", {PEAK: {"explanation": 3}})
        with self.assertRaisesRegex(ValueError, "names an unknown outcome: 'drag'"):
            reconciliation.check_text("", {"drag": {}})
        reconciliation.check_text("  ", {PEAK: {"explanation": " ", "improvement": None}})
        with self.assertRaisesRegex(ValueError, "larger than 8 MB"), \
                patch.object(reconciliation, "MAX_INDEX_BYTES", 100):
            reconciliation.write_bundle(self.folder / "too-big.zip", self.report)
        self.assertFalse((self.folder / "too-big.zip").exists())


class BundleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.conditions = reconciliation.numbered(parsed(*MAIN))
        report = reconciliation.build_report("Outage", cls.conditions, TEXT, reconciliation.rerun_all(cls.conditions))
        cls.path = Path(folder.name) / "bundle.zip"
        cls.index = reconciliation.write_bundle(cls.path, report)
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
                    archive.writestr(member, data)
        return path

    def edited(self, change, *, rehash=True):
        """The bundle with reconciliation.json's report changed, and its SHA-256 recomputed unless rehash=False."""
        index = json.loads(dict(self.members)[INDEX_NAME])
        change(index["report"])
        if rehash:
            index["report_sha256"] = predictions.sha256_hex(predictions.canonical_json(index["report"]))
        return self.bundle([(name, json.dumps(index).encode() if name == INDEX_NAME else data)
                            for name, data in self.members])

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
            "key": item.key, "component_id": item.component_id, "label": item.label, "basis": item.basis,
            "correlation": score.correlation, "measurement": item.measurement}

    def test_an_untouched_bundle_recomputes_and_reproduces(self):
        self.assertEqual([name for name, _ in self.members], [INDEX_NAME, *(f"records/C{n}.json" for n in range(1, 5))])
        self.assertEqual([data for _, data in self.members[1:]], [record_files()[name] for name in MAIN])
        self.assertEqual(list(self.index), ["format", "report", "report_sha256"])
        self.assertEqual(self.index["format"], "aerostudio.reconciliation.v1")
        self.assertEqual(self.index["report"]["conditions"][0],
                         {"id": "C1", "file": "records/C1.json", "name": MAIN[0],
                          "prediction_sha256": self.conditions[0].record.prediction_sha256, "measurements": 3,
                          "last_measurement_sha256": self.conditions[0].record.measurements[-1]["sha256"]})
        code, out, err = self.run_main(self.path)
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"Report SHA-256 {self.index['report_sha256']}", out)
        self.assertIn("Peak bay temperature (°C): 4 counted, scored 4; inside band 3 of 4; bias +3.75 °C (n = 4); "
                      "RMSE 3.79 °C (n = 4); held-out RMSE 0.745 °C (n = 4); largest C3: +4.5 °C", out)
        self.assertIn('marked "entered by student" in each record', out)
        self.assertTrue(out.rstrip().endswith("including the re-run ensembles."))
        # Within 3.1's tolerance, a stored correlation still matches another machine's re-run.
        nudged = self.edited(lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(
            correlation=self.peak(report)["sensitivity"]["inputs"][0]["correlation"] * (1 + 1e-12)))
        self.assertEqual(self.check(nudged).exit_code, 0)

    def test_an_edited_number_or_text_is_named(self):
        for rehash in (False, True):
            with self.subTest(rehash=rehash):
                code, out, _ = self.run_main(self.edited(lambda report: self.peak(report).update(bias=3.5),
                                                         rehash=rehash))
                self.assertEqual(code, 1)
                self.assertIn("results › outcomes › peak_temp_c › bias: bundle 3.5, recomputed 3.75.", out)
                self.assertEqual("its report SHA-256 no longer matches" in out, not rehash)
        cases = {
            "held-out": (lambda report: self.peak(report)["withheld"][2].update(corrected=1.25),
                         "results › outcomes › peak_temp_c › withheld › C3 › corrected: bundle 1.25, recomputed 1.0."),
            "counting": (lambda report: report["results"]["measurements"][0].update(superseded_by=None),
                         "results › measurements › C1 measurement 1 › superseded_by: bundle null, recomputed 2."),
            "correlation": (lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(correlation=0.5),
                            "sensitivity › inputs › input 1 › correlation: bundle 0.5, recomputed "),
            "ranking order": (lambda report: self.peak(report)["sensitivity"]["inputs"].reverse(),
                              "sensitivity › inputs: input 2 has a larger |ρ| than input 1."),
            "dropped input": (lambda report: self.peak(report)["sensitivity"]["inputs"].pop(),
                              "sensitivity › inputs: the bundle lists 2 inputs, recomputed 3."),
            "input key": (lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(key=["capacity_wh"]),
                          "sensitivity › inputs › input 1: the key and component ID must be text."),
            "text": (lambda report: report["text"].update({"energy_unserved_wh": {"explanation": "Why", "improvement": ""}}),
                     "The report text names unserved energy, which has no counted measurement."),
            "listed record": (lambda report: report["conditions"][0].update(
                prediction_sha256=report["conditions"][1]["prediction_sha256"]), "C1: the record holds prediction "
                                                                                  "SHA-256"),
            "count": (lambda report: report["conditions"][0].update(measurements=2),
                      "C1: the record holds 3 measurements, but the index lists 2, so measurements were added or "
                      "removed."),
            "last measurement": (lambda report: report["conditions"][0].update(last_measurement_sha256="0" * 64),
                                 "C1: the record's last measurement differs from the one the index lists."),
            "unstripped text": (lambda report: report["text"][PEAK].update(explanation=" Padded"),
                                "The report text is not stored as Studio stores it"),
            "object": (lambda report: self.peak(report).update(largest=5),
                       "results › outcomes › peak_temp_c › largest: the bundle holds 5, not an object."),
            "missing field": (lambda report: report["results"].pop("flag"), "results: the bundle has no 'flag'."),
            "extra field": (lambda report: report["results"].update(note="x"),
                            "results: the bundle has an unexpected 'note'."),
            "entries": (lambda report: report["results"]["measurements"].pop(),
                        "results › measurements: the bundle holds 6 entries, recomputed 7 entries."),
            "outcomes": (lambda report: report["results"].update(outcomes={}),
                         "results › outcomes: the bundle holds {}, recomputed 2 entries."),
            "outcome order": (lambda report: report["results"]["outcomes"].reverse(),
                              'results › outcomes › time_to_empty_min › outcome: bundle "peak_temp_c", recomputed '
                              '"time_to_empty_min".'),
            "no ranking": (lambda report: self.peak(report)["sensitivity"].update(inputs=None),
                           "sensitivity › inputs: bundle null, recomputed [{"),
            "input fields": (lambda report: self.peak(report)["sensitivity"]["inputs"][0].clear(),
                             "input 1: the entry must have the fields key, component_id, label, basis, correlation, "
                             "measurement."),
            "unknown input": (lambda report: self.peak(report)["sensitivity"]["inputs"][0].update(key="drag_n"),
                              "is not among the re-run's associated inputs."),
            "repeated input": (lambda report: self.peak(report)["sensitivity"]["inputs"][1].update(
                self.peak(report)["sensitivity"]["inputs"][0]), "sensitivity › inputs › input 2: listed twice."),
            "skipped input": (self.list_fourth_input, "ranks above a listed input."),
        }
        for name, (change, message) in cases.items():
            with self.subTest(name):
                check = self.check(self.edited(change))
                self.assertEqual(check.exit_code, 1)
                self.assertTrue(any(message in line for line in check.differences), check.differences)

    def test_an_edited_or_unreadable_record_is_named(self):
        raw = dict(self.members)["records/C2.json"]
        at = raw.index(b"Illustrative")
        cases = {
            "one byte": (raw[:at] + b"i" + raw[at + 1:], "C2: the record no longer verifies: Measurement 1 was "
                                                         "changed, removed or reordered since it was attached."),
            "not JSON": (b"{", "C2: records/C2.json does not load: Prediction record must contain valid UTF-8 JSON."),
        }
        for name, (data, message) in cases.items():
            with self.subTest(name):
                path = self.bundle([(member, data if member == "records/C2.json" else original)
                                    for member, original in self.members])
                code, out, err = self.run_main(path)
                self.assertEqual((code, err), (1, ""))
                self.assertIn(message, out)

    def test_another_solver_or_ensemble_version_leaves_reproduction_unchecked(self):
        solver, ensemble = model.SOLVER_VERSION, uncertainty.ENSEMBLE_VERSION
        for change, reason in ((patch.object(model, "SOLVER_VERSION", solver + 1),
                                f"Solver version {solver} → {solver + 1}."),
                               (patch.object(uncertainty, "ENSEMBLE_VERSION", ensemble + 1),
                                f"Ensemble method version {ensemble} → {ensemble + 1}.")):
            with self.subTest(reason), change:
                check = self.check()
                self.assertEqual((check.exit_code, check.differences, len(check.unchecked)), (2, (), 4))
                self.assertIn(f"C1's ensemble cannot be re-run here, so its reproduction and input rankings are not "
                              f"checked. {reason}", check.unchecked[0])
                code, out, _ = self.run_main(self.path)
                self.assertEqual(code, 2)
                self.assertIn("Nothing checked differs, but the check is incomplete", out)
                # The statistics are still recomputed and compared.
                changed = self.edited(lambda report: self.peak(report).update(rmse=3.0))
                self.assertEqual(self.check(changed).exit_code, 1)
        check = reconciliation.check_bundle(reconciliation.read_bundle(self.path), rerun=False)
        self.assertEqual((check.exit_code, check.differences), (2, ()))
        self.assertEqual(check.report.results["conditions"][0]["reproduction"], "not checked")

    def test_reproduction_failures_and_refused_contents_are_reported(self):
        cases = [
            ((MAIN[0], "edited-band.json"), 1, "C2: re-running its ensemble does not reproduce the record. "
                                               "Not reproduced: largest difference"),
            ((MAIN[0], "next-solver.json"), 2, "C2's ensemble cannot be re-run here"),
            ((MAIN[1], "same-aircraft.json"), 1, "C2: the record holds the same aircraft and scenario as C1"),
        ]
        for names, code, message in cases:
            with self.subTest(names):
                conditions = reconciliation.numbered(parsed(*names))
                report = reconciliation.build_report("", conditions, None, reconciliation.rerun_all(conditions))
                reconciliation.write_bundle(self.folder / "bundle.zip", report)
                check = self.check(self.folder / "bundle.zip")
                self.assertEqual(check.exit_code, code)
                self.assertTrue(any(message in line for line in check.differences + check.unchecked),
                                check.differences + check.unchecked)
        # Records listed out of time order are a difference too.
        swapped = tuple(Condition(f"C{number}", item.name, item.raw, item.record)
                        for number, item in enumerate(reversed(self.conditions[:2]), 1))
        report = reconciliation.build_report("", swapped, None, reconciliation.rerun_all(swapped))
        reconciliation.write_bundle(self.folder / "swapped.zip", report)
        self.assertIn("The conditions are not numbered in order of prediction time, as Studio numbers them.",
                      self.check(self.folder / "swapped.zip").differences)

    def test_unsafe_unexpected_or_unreadable_bundles_exit_2_without_a_traceback(self):
        index, records = self.members[0], self.members[1:]
        cases = {
            "zip slip": ([*self.members, ("records/../../evil.json", b"{}")], "a path that leaves its folder"),
            "absolute": ([*self.members, ("/evil.json", b"{}")], "an absolute path, '/evil.json'"),
            "drive": ([*self.members, ("C:/evil.json", b"{}")], "an absolute path, 'C:/evil.json'"),
            "duplicate": ([*self.members, records[0]], "two files with the same name"),
            "extra": ([*self.members, ("notes.txt", b"Hello")], "an unexpected file, 'notes.txt'"),
            "missing": (self.members[:-1], "The bundle is missing records/C4.json."),
            "oversize": ([index, ("records/C1.json", b" " * (predictions.MAX_RECORD_BYTES + 1)), *records[1:]],
                         "records/C1.json in the bundle is larger than 4 MB."),
            "too many": ([*self.members, *((f"extra-{n}.json", b"{}") for n in range(40))], "holds 45 files"),
            "not JSON": ([(INDEX_NAME, b"{not JSON"), *records], "reconciliation.json must contain valid UTF-8 JSON."),
            "repeated field": ([(INDEX_NAME, b'{"format": 1, "format": 2}'), *records], "repeats the field 'format'"),
            "not finite": ([(INDEX_NAME, b'{"format": NaN}'), *records], "contains NaN, which is not a finite number."),
            "other format": ([(INDEX_NAME, b'{"format": "aerostudio.prediction.v1"}'), *records],
                             "not in the aerostudio.reconciliation.v1 format"),
            "no index": (records, "has no reconciliation.json"),
        }
        paths = {name: (self.bundle(members), message) for name, (members, message) in cases.items()}
        refused_index = {
            "counting": (lambda report: report.update(counting="mean"), "The report counts measurements as 'mean'"),
            "numbering": (lambda report: report["conditions"].reverse(),
                          "Condition 1 must have ID C1 and file records/C1.json."),
            "no conditions": (lambda report: report.update(conditions=[]), "The report must list 1–40 conditions."),
            "folder name": (lambda report: report["conditions"][0].update(name="folder/x.json"),
                            "Condition 1 file name must not include a folder."),
            "no measurement": (lambda report: report["conditions"][0].update(measurements=0),
                               "Condition 1 measurement count must be a whole number from 1 to 500."),
            "version": (lambda report: report["versions"].update(solver=0),
                        "The report's solver version must be a whole number from 1."),
            "text": (lambda report: report.update(text=[]), "The report text must be a JSON object."),
            "text outcome": (lambda report: report["text"].update(drag={"explanation": "", "improvement": ""}),
                             "The report text names an unknown outcome: 'drag'."),
            "results": (lambda report: report.update(results=[]), "The report results must be a JSON object."),
        }
        paths.update({name: (self.edited(change), message) for name, (change, message) in refused_index.items()})
        damaged = {}
        with zipfile.ZipFile(self.path) as archive:
            damaged["encrypted"] = bytearray(self.path.read_bytes())
            damaged["encrypted"][archive.start_dir + 8] |= 1  # the first central directory entry's encryption flag
            damaged["corrupt"] = bytearray(self.path.read_bytes())
            start = archive.getinfo("records/C1.json").header_offset
            data = start + 30 + int.from_bytes(damaged["corrupt"][start + 26:start + 28], "little") + int.from_bytes(
                damaged["corrupt"][start + 28:start + 30], "little")
            damaged["corrupt"][data + 20:data + 40] = bytes(20)
        for name, data in damaged.items():
            (self.folder / f"{name}.zip").write_bytes(data)
        (self.folder / "text.zip").write_text("Not a ZIP file.", encoding="utf-8")
        paths.update({"encrypted": (self.folder / "encrypted.zip", "is encrypted, so it was not read."),
                      "corrupt": (self.folder / "corrupt.zip", f"Cannot read {self.folder / 'corrupt.zip'}: "),
                      "not a ZIP": (self.folder / "text.zip", "This file is not a readable ZIP bundle"),
                      "absent": (self.folder / "absent.zip", f"Cannot read {self.folder / 'absent.zip'}: "),
                      "folder": (self.folder, f"Cannot read {self.folder}: ")})
        for name, (path, message) in paths.items():
            with self.subTest(name):
                code, out, err = self.run_main(path)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(message, err)
                self.assertNotIn("Traceback", err)
        for constant, message in (("MAX_ARCHIVE_BYTES", "Reconciliation bundles must be 0 MB or smaller."),
                                  ("MAX_BUNDLE_BYTES", "at most 1,000 are read.")):
            with self.subTest(constant), patch.object(reconciliation, constant, 1000):
                code, _, err = self.run_main(self.path)
                self.assertEqual(code, 2)
                self.assertIn(message, err)
        with patch.object(reconciliation, "check_bundle", side_effect=KeyError("results")):
            code, out, err = self.run_main(self.path)
        self.assertEqual((code, out, err), (2, "", f"Cannot check {self.path}: 'results'\n"))

    def test_the_module_runs_as_a_command_in_the_console_encoding(self):
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("PYTHONIOENCODING", "PYTHONUTF8")}
        command = [sys.executable, "-m", "aerostudio.reconciliation"]
        good = subprocess.run([*command, str(self.path)], cwd=ROOT, capture_output=True, encoding="utf-8",
                              errors="replace", timeout=120, env=environment)
        self.assertEqual((good.returncode, good.stderr), (0, ""))
        self.assertIn("Everything matches", good.stdout)
        slip = self.bundle([*self.members, ("../evil.json", b"{}")])
        bad = subprocess.run([*command, str(slip)], cwd=ROOT, capture_output=True, encoding="utf-8",
                             errors="replace", timeout=120, env=environment)
        self.assertEqual(bad.returncode, 2)
        self.assertIn("a path that leaves its folder", bad.stderr)
        self.assertNotIn("Traceback", bad.stdout + bad.stderr)


if __name__ == "__main__":
    unittest.main()
