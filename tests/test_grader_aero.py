"""Aerodynamics experiments graded as an assignment's `.aero` deliverable (roadmap 8.4).

Each experiment gets one row per check: the file reads, the rest of its saved results recompute, its frozen prediction's
ID recomputes, a calibration flight A and an independent flight B are present, and the support and scores recomputed
from its frozen inputs and flights match the saved ones. The fixtures are what the Aerodynamics workspace saves, with records built as tests/test_aero_experiment.py
builds them and the complete controls and results of tests/test_aero_api.py, then changed as a student might change
them. `missing` tells incomplete work apart from a changed model or a reused flight (`mismatch`) and a damaged file
(`error`)."""

import contextlib
import copy
import hashlib
import io
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aerostudio import (
    aero_experiment as ex,
    endurance,
    flight_power,
    flight_validation as fv,
    grader,
    measured_flights,
    measured_import,
)
from tests.test_aero_api import EARLIER, experiment
from tests.test_aero_extensions import completed
from tests.test_aero_experiment import SAMPLE
from tests.test_flight_validation import table
from tests.test_grader import report, write_roster

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "examples" / "assignment-aero.json"
OUTAGE = ROOT / "examples" / "assignment-outage.json"
CHECKS = [
    "experiment file",
    "saved results",
    "frozen prediction",
    "calibration",
    "independent flight",
    "support",
    "scores",
]


def own_log(path=SAMPLE):
    """A log of the user's own flight, as Compare with flight log… reads it."""
    return flight_power.read_log(measured_import.import_file(path))


def bundled(*, test=True):
    """The worked example of docs/flight-power.md: AtlantikSolar frozen and fitted on its speed curve as flight A, then
    tested on the dawn flight as flight B."""
    a = measured_flights.flight("atlantiksolar-curve")
    b = measured_flights.flight("atlantiksolar-dawn")
    record = fv.calibrate(fv.freeze(a.case, a.settings, a.key), a.log, a.key)
    return fv.test_flight(record, b.log, b.key) if test else record


def own(second=None, *, fit=True, replay=False):
    """The user's own aircraft frozen with 5 W of avionics and fitted on examples/measured/flight-power.csv as flight
    A, as tests/test_aero_experiment.py does, then tested on `second` if given. With replay, `second` may be a copy of
    flight A, which an earlier Studio accepted."""
    record = fv.freeze(endurance.EnduranceCase(), flight_power.Settings(avionics_power_w=5))
    if fit:
        record = fv.calibrate(record, own_log())
    return record if second is None else fv.test_flight(record, second, replay=replay)


def second_table():
    """A separate flight B of the user's own aircraft: a table of two steady points."""
    return table("15,100,360,0.2,15\n18,140,455,-0.1,14\n")


def resaved(folder):
    """flight-power.csv saved again under another name: another source hash, the same measurements. Studio refuses it
    as flight B, and replays a saved test on it."""
    path = folder / "flight-power-copy.csv"
    path.write_bytes(SAMPLE.read_bytes() + b"\n")
    return own_log(path)


def save(path, record, edit=None, *, resign=True):
    """What Save experiment… writes, with `record` as the independent flight test (None: nothing frozen). `edit` changes
    the saved data as a student might: with `resign` they also recompute the checksum, as anyone who edits the file
    can; without it the file keeps the checksum of what Studio saved."""
    data = experiment()["data"]
    data["validation"] = ex.validation_data(record)
    if edit is not None and resign:
        edit(data)
    raw = ex.dumps(data)
    if edit is not None and not resign:
        envelope = json.loads(raw)
        edit(envelope["data"])
        raw = json.dumps(envelope).encode("utf-8")
    path.write_bytes(raw)
    return path


def better_score(data):
    """The calibrated model's RMSE on flight B, typed over."""
    data["validation"]["scores"]["predicted"]["rmse_w"] = 0.0


def more_avionics(data):
    """A frozen input changed after the flights."""
    data["validation"]["prediction"]["settings"]["avionics_power_w"] = 6.0


def same_source(data):
    """Flight A's source put in flight B's place."""
    data["validation"]["second"] = copy.deepcopy(data["validation"]["first"])


def grade_alone(*paths, students=("s1",)):
    """Grade copies of the files with the example assignment: their rows by file, then by check."""
    assignment = grader.load_assignment(SPEC)
    with tempfile.TemporaryDirectory() as folder:
        for path in paths:
            shutil.copy(path, folder)
        rows = grader.grade(assignment, students, Path(folder))
    graded = {}
    for row in rows:
        graded.setdefault(row.file, {})[row.check] = row
    return graded


class AssignmentTest(unittest.TestCase):
    def test_the_example_asks_only_for_experiments_and_gives_no_values(self):
        assignment = grader.load_assignment(SPEC)
        self.assertEqual(assignment.deliverables, ("aero",))
        self.assertEqual(assignment.parameters, ())
        self.assertEqual(grader.assigned_values(assignment, "s1"), {})
        self.assertEqual(grader.DELIVERABLES["aero"], ("Aerodynamics experiment", ".aero"))

    def test_only_an_assignment_that_asks_for_nothing_but_experiments_may_list_no_parameters(self):
        base = json.loads(OUTAGE.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as folder:
            shutil.copy(ROOT / "examples" / "survey-generator-outage.json", folder)
            path = Path(folder) / "spec.json"
            for deliverables, refused in (
                (["aero"], False),
                (["study", "aero"], True),
                (["prediction"], True),
            ):
                spec = {**base, "parameters": [], "deliverables": deliverables, "tolerances": {}}
                path.write_text(json.dumps(spec), encoding="utf-8")
                with self.subTest(deliverables=deliverables):
                    if refused:
                        with self.assertRaisesRegex(
                            ValueError,
                            r"'parameters' must list 1–20 parameters\. Only an assignment that asks for "
                            r"nothing but Aerodynamics experiments may list none\.",
                        ):
                            grader.load_assignment(path)
                    else:
                        self.assertEqual(grader.load_assignment(path).parameters, ())
            # An experiment can be asked for beside the Systems deliverables, whose parameters stay as they were
            spec = {**base, "deliverables": ["study", "prediction", "aero"]}
            path.write_text(json.dumps(spec), encoding="utf-8")
            loaded = grader.load_assignment(path)
            self.assertEqual(loaded.deliverables, ("study", "prediction", "aero"))
            self.assertEqual(len(loaded.parameters), 2)
            spec["deliverables"] = ["Aero"]
            path.write_text(json.dumps(spec), encoding="utf-8")
            with self.assertRaisesRegex(
                ValueError,
                r"'Aero', which is not \"study\", \"prediction\", \"reconciliation\" or \"aero\"",
            ):
                grader.load_assignment(path)

    def test_assign_without_parameters_gives_each_student_the_base_aircraft(self):
        assignment = grader.load_assignment(SPEC)
        with tempfile.TemporaryDirectory() as folder:
            written = grader.assign(assignment, ("s1", "s2"), Path(folder))
            self.assertEqual(
                [list(row) for row in report(written)],
                [["student_id", "file", "project_fingerprint"]] * 2,
            )
            self.assertEqual(report(written)[0]["file"], "s1.json")


class ClassSetTest(unittest.TestCase):
    """Fourteen students hand in experiments: complete with bundled flights (s01) and with their own (s02); frozen
    only (s03), calibrated only (s04), nothing frozen (s05) or no file (s06); flight A saved again as flight B (s07) or
    flight A's source in flight B's place (s08); an edited score (s09), an edited frozen input (s10) or a hand edit that
    keeps the old checksum (s11); a damaged file (s12); an experiment frozen by another flight check version (s13); and
    a flight A that Studio cannot decode (s14)."""

    EXPECTED = {
        "s01-curve-dawn.aero": ["pass"] * 7,
        "s02-own.aero": ["pass"] * 7,
        "s03-frozen.aero": ["pass", "pass", "pass", "missing", "missing", "missing", "missing"],
        "s04-calibrated.aero": ["pass", "pass", "pass", "pass", "missing", "pass", "pass"],
        "s05-nothing-frozen.aero": [
            "pass",
            "pass",
            "missing",
            "missing",
            "missing",
            "missing",
            "missing",
        ],
        "s07-reused.aero": ["pass", "pass", "pass", "pass", "mismatch", "pass", "pass"],
        "s08-same-source.aero": [
            "pass",
            "pass",
            "pass",
            "pass",
            "mismatch",
            "mismatch",
            "mismatch",
        ],
        "s09-score.aero": ["pass", "pass", "pass", "pass", "pass", "pass", "mismatch"],
        "s10-input.aero": ["pass", "pass", "mismatch", "pass", "pass", "pass", "mismatch"],
        "s11-hand-edit.aero": ["mismatch", "pass", "pass", "pass", "pass", "pass", "mismatch"],
        "s12-damaged.aero": ["error"],
        "s13-next-check.aero": ["pass", "pass", "pass", "pass", "pass", "error", "error"],
        "s14-unreadable.aero": ["pass", "pass", "pass", "error", "error", "error", "error"],
    }
    RESULTS = {
        "s01": "pass",
        "s02": "pass",
        "s03": "missing",
        "s04": "missing",
        "s05": "missing",
        "s06": "missing",
        "s07": "mismatch",
        "s08": "mismatch",
        "s09": "mismatch",
        "s10": "mismatch",
        "s11": "mismatch",
        "s12": "error",
        "s13": "error",
        "s14": "error",
    }

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        root = Path(cls.folder.name)
        folder = cls.submissions = root / "submissions"
        folder.mkdir()
        mine = own(second_table())
        save(folder / "s01-curve-dawn.aero", bundled())
        save(folder / "s02-own.aero", mine)
        save(folder / "s03-frozen.aero", own(fit=False))
        save(folder / "s04-calibrated.aero", own())
        save(folder / "s05-nothing-frozen.aero", None)
        save(folder / "s07-reused.aero", own(resaved(root), replay=True))
        save(folder / "s08-same-source.aero", mine, same_source)
        save(folder / "s09-score.aero", mine, better_score)
        save(folder / "s10-input.aero", mine, more_avionics)
        save(folder / "s11-hand-edit.aero", mine, better_score, resign=False)
        whole = save(root / "whole.aero", mine).read_bytes()
        (folder / "s12-damaged.aero").write_bytes(whole[: len(whole) // 2])
        with patch.object(flight_power, "CHECK_VERSION", flight_power.CHECK_VERSION + 1):
            save(folder / "s13-next-check.aero", mine)
        save(
            folder / "s14-unreadable.aero",
            mine,
            lambda data: data["validation"]["first"]["log"].update(type="Popen"),
        )
        cls.before = {path.name: path.read_bytes() for path in folder.iterdir()}
        write_roster(root / "roster.csv", *cls.RESULTS)
        cls.roster = root / "roster.csv"
        cls.assignment = grader.load_assignment(SPEC)
        cls.students = grader.read_roster(cls.roster)
        cls.rows = grader.grade(cls.assignment, cls.students, folder)
        cls.summary = {
            line["student_id"]: line for line in grader.summarise(cls.rows, cls.students)
        }

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def rows_for(self, file):
        return {row.check: row for row in self.rows if row.file == file}

    def test_each_file_has_one_row_per_check_with_the_expected_status(self):
        for file, statuses in self.EXPECTED.items():
            rows = [row for row in self.rows if row.file == file]
            with self.subTest(file=file):
                self.assertEqual(
                    [row.check for row in rows], CHECKS[: len(statuses)], [shown(r) for r in rows]
                )
                self.assertEqual([row.status for row in rows], statuses, [shown(r) for r in rows])

    def test_the_summary_tells_incomplete_work_from_a_changed_model_a_reused_flight_and_a_damaged_file(
        self,
    ):
        self.assertEqual(
            {student: line["result"] for student, line in self.summary.items()}, self.RESULTS
        )
        self.assertEqual(
            [
                (row.check, row.expected, row.found, row.status)
                for row in self.rows
                if row.student_id == "s06"
            ],
            [("Aerodynamics experiment", "s06*.aero", "no file", "missing")],
        )
        self.assertEqual(self.summary["s03"]["missing"], 4)
        self.assertEqual(self.summary["s07"]["mismatch"], 1)
        self.assertEqual(self.summary["s12"]["checks"], 1)

    def test_grading_reads_the_files_without_changing_them_and_gives_the_same_rows_again(self):
        self.assertEqual(
            {path.name: path.read_bytes() for path in self.submissions.iterdir()}, self.before
        )
        self.assertEqual(grader.grade(self.assignment, self.students, self.submissions), self.rows)

    def test_a_complete_experiment_shows_what_was_checked(self):
        rows = self.rows_for("s01-curve-dawn.aero")
        saved = json.loads((self.submissions / "s01-curve-dawn.aero").read_bytes())
        identifier = saved["data"]["validation"]["prediction_sha256"]
        self.assertEqual(
            rows["experiment file"].expected,
            "aerostudio.aerodynamics.v2 or v1, at most 64 MiB, its SHA-256 checksum verifies",
        )
        self.assertRegex(
            rows["experiment file"].found,
            r"^aerostudio\.aerodynamics\.v2 from Studio [0-9.]+, [0-9,]+ bytes, its SHA-256 checksum verifies$",
        )
        self.assertEqual(
            (rows["frozen prediction"].expected, rows["frozen prediction"].found),
            (identifier, identifier),
        )
        self.assertEqual(
            rows["calibration"].found,
            "flight A: bundled flight atlantiksolar-curve, SHA-256 5aeaf2d04a0f…",
        )
        self.assertEqual(
            rows["independent flight"].found,
            "flight B: bundled flight atlantiksolar-dawn, SHA-256 0b4e775642fd…",
        )
        support = "A: 16 of 20 points supported; B original: 7 of 7; B fit from A: 7 of 7"
        self.assertEqual((rows["support"].expected, rows["support"].found), (support, support))
        scores = rows["scores"]
        self.assertEqual(scores.expected, scores.found)
        self.assertEqual(
            scores.found,
            "A: bias +10.10 W, RMSE 10.57 W, fitted drag area 0.00342 m², withheld RMSE 2.61 W; "
            "B original: bias +6.04 W, RMSE 6.97 W; B fit from A: bias +1.13 W, RMSE 2.89 W",
        )
        self.assertEqual(scores.tolerance, "1e-09")

    def test_own_flights_are_named_by_their_file(self):
        rows = self.rows_for("s02-own.aero")
        # An own-flight ID covers the imported bytes, including the checkout's line endings.
        digest = hashlib.sha256(SAMPLE.read_bytes()).hexdigest()[:12]
        self.assertEqual(
            rows["calibration"].found,
            f"flight A: own flight flight-power.csv, SHA-256 {digest}…",
        )
        self.assertRegex(
            rows["independent flight"].found, r"^flight B: own flight points\.csv, SHA-256 "
        )
        self.assertEqual(
            rows["support"].found,
            "A: 4 of 4 points supported; B original: 2 of 2; B fit from A: 2 of 2",
        )

    def test_incomplete_work_names_the_missing_stage(self):
        frozen = self.rows_for("s03-frozen.aero")
        self.assertEqual(frozen["calibration"].found, "none")
        self.assertEqual(frozen["independent flight"].found, "none")
        self.assertEqual(frozen["support"].found, "none: no flight is scored")
        calibrated = self.rows_for("s04-calibrated.aero")
        self.assertEqual(calibrated["support"].found, "A: 4 of 4 points supported")
        nothing = self.rows_for("s05-nothing-frozen.aero")
        self.assertEqual(nothing["frozen prediction"].found, "none")

    def test_a_flight_saved_again_under_another_name_is_a_reused_flight(self):
        row = self.rows_for("s07-reused.aero")["independent flight"]
        self.assertEqual(
            row.found,
            "flight B: own flight flight-power-copy.csv, SHA-256 "
            f"{own_log(self.submissions.parent / 'flight-power-copy.csv').source_sha256[:12]}…: "
            "the same measured battery power as flight A",
        )
        self.assertEqual(row.expected, "a flight B other than flight A")

    def test_flight_a_in_flight_bs_place_is_a_reused_flight_that_studio_refuses(self):
        rows = self.rows_for("s08-same-source.aero")
        self.assertTrue(rows["independent flight"].found.endswith(": the same source as flight A"))
        for check in ("support", "scores"):
            self.assertIn(
                "Studio refuses flight B: Flights A and B have the same source.",
                rows[check].expected,
            )

    def test_an_edited_score_names_the_value_and_its_recomputation(self):
        row = self.rows_for("s09-score.aero")["scores"]
        rmse = own(second_table()).predicted.rmse_w
        self.assertEqual(row.expected, f"B fit from A › rmse_w {rmse!r}")
        self.assertEqual(row.found, "B fit from A › rmse_w 0.0")
        self.assertEqual((row.unit, row.tolerance), ("W", "1e-09"))

    def test_an_edited_frozen_input_changes_the_prediction_id_and_the_scores(self):
        rows = self.rows_for("s10-input.aero")
        saved = json.loads((self.submissions / "s10-input.aero").read_bytes())["data"]["validation"]
        self.assertEqual(rows["frozen prediction"].expected, ex.prediction_id(saved["prediction"]))
        self.assertEqual(rows["frozen prediction"].found, saved["prediction_sha256"])
        self.assertNotEqual(rows["frozen prediction"].expected, rows["frozen prediction"].found)
        self.assertRegex(rows["scores"].found, r"; [0-9]+ more differences$")

    def test_a_hand_edit_fails_the_checksum_and_is_still_recomputed(self):
        rows = self.rows_for("s11-hand-edit.aero")
        self.assertTrue(
            rows["experiment file"].found.endswith(
                "its SHA-256 checksum does not match: the file changed after Studio saved it"
            )
        )
        self.assertEqual(rows["scores"].found, "B fit from A › rmse_w 0.0")

    def test_a_damaged_file_is_one_error_row_with_studios_reason(self):
        (row,) = self.rows_for("s12-damaged.aero").values()
        self.assertEqual(row.found, "The file is incomplete or is not valid experiment JSON.")

    def test_an_experiment_of_another_flight_check_version_is_not_recomputed(self):
        rows = self.rows_for("s13-next-check.aero")
        version = flight_power.CHECK_VERSION
        self.assertEqual(
            rows["scores"].found,
            f"not recomputed: the prediction was frozen with flight check version {version + 1}, and this "
            f"Studio has version {version}",
        )

    def test_a_flight_studio_cannot_decode_is_an_error_and_nothing_in_it_runs(self):
        rows = self.rows_for("s14-unreadable.aero")
        self.assertEqual(
            rows["calibration"].found,
            "flight A cannot be read: Invalid aircraft experiment input in PointTable.",
        )
        self.assertEqual(
            rows["independent flight"].found,
            "flight B: own flight points.csv, SHA-256 8321a199801b…; not compared with flight A, which "
            "cannot be read",
        )
        self.assertEqual(rows["support"].found, "not recomputed: flight A cannot be read")

    def test_the_command_line_writes_the_rows_and_summary(self):
        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder) / "report.csv"
            printed = io.StringIO()
            with contextlib.redirect_stdout(printed):
                grader.main(
                    ["grade", str(SPEC), str(self.roster), str(self.submissions), str(output)]
                )
            with tempfile.TemporaryDirectory() as other:
                grader.write_report(self.rows, Path(other) / "r.csv")
                self.assertEqual(output.read_bytes(), (Path(other) / "r.csv").read_bytes())
            summary = {
                row["student_id"]: row for row in report(output.with_name("report-summary.csv"))
            }
            self.assertEqual(summary["s07"]["result"], "mismatch")
            self.assertIn("s01: pass (7 pass; 1 files)", printed.getvalue())
            self.assertIn("s03: missing (3 pass, 4 missing; 1 files)", printed.getvalue())


class FileTest(unittest.TestCase):
    def test_a_file_over_studios_limit_is_refused_before_it_is_parsed(self):
        assignment = grader.load_assignment(SPEC)
        with tempfile.TemporaryDirectory() as folder:
            save(Path(folder) / "s1.aero", own())
            with (
                patch.object(ex, "MAX_BYTES", 1000),
                patch.object(json, "loads", side_effect=AssertionError("parsed")) as parsed,
            ):
                rows = grader.grade(assignment, ("s1",), Path(folder))
            parsed.assert_not_called()
        (row,) = rows
        self.assertEqual(row.check, "experiment file")
        self.assertEqual(row.status, "error")
        self.assertRegex(
            row.found,
            r"^The file holds [0-9,]+ bytes, more than the 1,000 bytes that Studio opens\.$",
        )

    def test_documents_that_are_not_experiments_are_errors_with_studios_reason(self):
        incomplete = "The file is incomplete or is not valid experiment JSON."
        encoding = "The file is not valid UTF-8 experiment JSON."
        number = "A number in the experiment is not finite or is too large."
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s1.aero"
            whole = save(path, own()).read_bytes()

            def holding(value):
                field = b'"bay_conductance_w_per_k":'
                return whole.replace(field + b"0.5", field + value, 1)

            for raw, reason in (
                (b"[]", "Unexpected fields in the experiment."),
                (b'{"format": 1, "format": 2}', "A field occurs twice in the experiment."),
                (b"", incomplete),
                (b"hello", incomplete),
                (whole[:-40], incomplete),
                (b"[" * 100_000, incomplete),
                (holding(b"NaN"), number),
                (holding(b"1e999"), number),
                (holding(b"9" * 5000), number),  # more digits than Python converts
                (b"\xff", encoding),
                (whole.decode("utf-8").encode("utf-16"), encoding),
                (holding(b'"\\ud800"'), encoding),
            ):
                path.write_bytes(raw)
                with self.subTest(raw=raw[:60]):
                    (row,) = grade_alone(path)["s1.aero"].values()
                    self.assertEqual(row.status, "error")
                    self.assertTrue(row.found.startswith(reason), row.found)
                    with self.assertRaises(ValueError) as refusal:  # as Open experiment… gives it
                        ex.load(path)
                    self.assertEqual(row.found, str(refusal.exception))
            envelope = json.loads(save(path, own()).read_bytes())
            envelope["format"] = "aerostudio.aerodynamics.v9"
            path.write_text(json.dumps(envelope), encoding="utf-8")
            (row,) = grade_alone(path)["s1.aero"].values()
            self.assertEqual(
                (row.status, row.found),
                ("error", "This file is not a supported Aerodynamics experiment version."),
            )

    def test_flight_b_cannot_pass_independence_without_flight_a(self):
        def remove_a(data):
            data["validation"]["first"] = None

        with tempfile.TemporaryDirectory() as folder:
            path = save(Path(folder) / "s1.aero", bundled(), remove_a)
            rows = grade_alone(path)["s1.aero"]
        self.assertEqual(rows["calibration"].status, "missing")
        self.assertEqual(rows["independent flight"].status, "missing")
        self.assertIn("without flight A", rows["independent flight"].found)
        self.assertEqual(rows["scores"].status, "mismatch")

    def test_bundled_extracts_of_one_recording_are_one_flight(self):
        """Studio refuses AtlantikSolar's dawn and nights tables as flights A and B: both come from one 81-hour log."""
        dawn = measured_flights.flight("atlantiksolar-dawn")
        curve = measured_flights.flight("atlantiksolar-curve")
        nights = measured_flights.flight("atlantiksolar-nights")
        record = fv.calibrate(fv.freeze(dawn.case, dawn.settings, dawn.key), dawn.log, dawn.key)
        record = fv.test_flight(record, curve.log, curve.key)

        def nights_as_b(data):
            data["validation"]["second"] = ex.flight_source(nights.log, nights.key)

        with tempfile.TemporaryDirectory() as folder:
            path = save(Path(folder) / "s1.aero", record, nights_as_b)
            rows = grade_alone(path)["s1.aero"]
        self.assertEqual(rows["independent flight"].status, "mismatch")
        self.assertTrue(
            rows["independent flight"].found.endswith(
                ": part of the same recording as flight A, atlantiksolar-dawn"
            ),
            rows["independent flight"].found,
        )
        self.assertEqual(rows["scores"].status, "mismatch")

    def test_the_differences_follow_studios_own_replay(self):
        """A score within Studio's tolerance of its recomputation passes; one beyond it does not."""
        recomputed = own(second_table()).predicted.rmse_w
        with tempfile.TemporaryDirectory() as folder:
            for change, status in ((1e-12, "pass"), (1e-6, "mismatch")):

                def nudge(data, change=change):
                    data["validation"]["scores"]["predicted"]["rmse_w"] = recomputed + change

                path = save(Path(folder) / "s1.aero", own(second_table()), nudge)
                with self.subTest(change=change):
                    self.assertEqual(grade_alone(path)["s1.aero"]["scores"].status, status)


class SavedResultsTest(unittest.TestCase):
    """The rest of what Aerodynamics saves, which Studio recomputes when it opens the experiment (R6-02): an edit to it
    is a mismatch in the saved results row, while the rows of the flight test, which it does not touch, still pass."""

    PASSED = (
        "recomputed as saved: wing study, endurance chain, speed sweep, optimisation, flight power check, "
        "design sweep"
    )
    CANNOT = "The current model cannot reproduce the saved experiment. Check the Studio version and data sources."
    ENDURANCE = "the endurance chain, speed sweep or optimisation"

    @classmethod
    def setUpClass(cls):
        cls.record = own(second_table())

    def grade(self, edit=None):
        with tempfile.TemporaryDirectory() as folder:
            return grade_alone(save(Path(folder) / "s1.aero", self.record, edit))["s1.aero"]

    def assertOnlySavedResultsDiffer(self, rows, found):
        self.assertEqual(list(rows), CHECKS)
        self.assertEqual((rows["saved results"].status, rows["saved results"].found), found)
        self.assertEqual(
            [rows[check].status for check in CHECKS if check != "saved results"], ["pass"] * 6
        )

    def test_a_complete_experiment_names_the_results_it_recomputed(self):
        for name, record in (
            ("bundled flights", bundled()),
            ("own flights", self.record),
            ("nothing frozen", None),
        ):
            with tempfile.TemporaryDirectory() as folder:
                rows = grade_alone(save(Path(folder) / "s1.aero", record))["s1.aero"]
            row = rows["saved results"]
            with self.subTest(name):
                self.assertEqual(
                    (row.expected, row.found, row.status, row.unit, row.tolerance),
                    (
                        "the saved results, recomputed as Studio does when it opens the file",
                        self.PASSED,
                        "pass",
                        "",
                        "1e-09",
                    ),
                )

    def test_an_edited_result_is_a_mismatch_that_names_what_studio_cannot_reproduce(self):
        def results(key, change):
            return lambda data: data["results"].update({key: change(data["results"][key])})

        design = "the design sweep or optimisation"
        for name, edit, part in (
            (
                "lift",
                results("wing", lambda w: {**w, "lift_n": w["lift_n"] * 1.01}),
                "the wing study",
            ),
            (
                "endurance",
                results("chain", lambda c: {**c, "endurance_min": c["endurance_min"] + 1}),
                self.ENDURANCE,
            ),
            ("speed sweep", results("sweep", lambda sweep: sweep[:-1]), self.ENDURANCE),
            ("designs", results("designs", lambda designs: designs[:1]), design),
            # The best design named as the sweep's other design.
            (
                "best design",
                results("optimisation", lambda o: {**o, "best_values": [0.4, 3]}),
                design,
            ),
            (
                "flight power check",
                results("comparison", lambda _: {"points": []}),
                "the flight power check",
            ),
        ):
            with self.subTest(name):
                self.assertOnlySavedResultsDiffer(
                    self.grade(edit), ("mismatch", f"Studio cannot reproduce {part}: {self.CANNOT}")
                )

    def test_a_changed_or_refused_input_is_a_mismatch_with_studios_reason(self):
        for name, edit, found in (
            (
                "chain speed",
                lambda data: data["controls"].update(chain_speed_m_s=16.0),
                f"{self.ENDURANCE}: {self.CANNOT}",
            ),
            (
                "aircraft",
                lambda data: data["controls"].update(case=None),
                f"{self.ENDURANCE}: Invalid aircraft experiment input in EnduranceCase.",
            ),
            (
                "flight panel",
                lambda data: data.update(flight=None),
                "the flight power check: Unexpected fields in the experiment. Expected own own_settings "
                "selected settings.",
            ),
        ):
            with self.subTest(name):
                self.assertOnlySavedResultsDiffer(
                    self.grade(edit), ("mismatch", f"Studio cannot reproduce {found}")
                )

    def test_the_flight_power_check_is_recomputed_on_the_flight_it_was_made_on(self):
        data = experiment(flight="atlantiksolar-curve")["data"]
        data["validation"] = ex.validation_data(bundled())
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s1.aero"
            path.write_bytes(ex.dumps(data))
            passed = grade_alone(path)["s1.aero"]
            data["results"]["comparison"]["points"][0]["measured_w"] += 1.0
            path.write_bytes(ex.dumps(data))
            edited = grade_alone(path)["s1.aero"]
        self.assertEqual([row.status for row in passed.values()], ["pass"] * 7)
        self.assertEqual(passed["saved results"].found, self.PASSED)
        self.assertOnlySavedResultsDiffer(
            edited, ("mismatch", f"Studio cannot reproduce the flight power check: {self.CANNOT}")
        )

    def test_an_experiment_saved_before_a_correction_of_its_aircraft_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s1.aero"
            path.write_bytes(EARLIER.read_bytes())
            row = grade_alone(path)["s1.aero"]["saved results"]
        self.assertEqual(
            (row.status, row.found),
            (
                "pass",
                "recomputed as saved: wing study, endurance chain, speed sweep, optimisation, "
                "flight power check",
            ),
        )

    def test_an_endurance_band_and_a_design_search_are_recomputed_with_the_rest(self):
        data = completed()["data"]
        data["validation"] = ex.validation_data(self.record)
        band = "the endurance chain, speed sweep, optimisation or endurance band"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s1.aero"
            path.write_bytes(ex.dumps(data))
            rows = {"as saved": grade_alone(path)["s1.aero"]}
            for name, key, field in (
                ("band", "endurance_band", "seed"),
                ("search", "design_search", "tried"),
            ):
                changed = copy.deepcopy(data)
                changed["results"][key][field] += 1
                path.write_bytes(ex.dumps(changed))
                rows[name] = grade_alone(path)["s1.aero"]
        self.assertEqual(  # its design sweep was never run, so Studio checks only that it has no designs
            rows["as saved"]["saved results"].found,
            "recomputed as saved: wing study, endurance chain, speed sweep, optimisation, endurance band, "
            "flight power check, design search",
        )
        self.assertOnlySavedResultsDiffer(
            rows["band"], ("mismatch", f"Studio cannot reproduce {band}: {self.CANNOT}")
        )
        self.assertOnlySavedResultsDiffer(
            rows["search"],
            ("mismatch", f"Studio cannot reproduce the design search: {self.CANNOT}"),
        )

    def test_an_experiment_of_the_first_format_is_recomputed_as_studio_upgrades_it(self):
        body = experiment(version=ex.V1)
        rows = {}
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "s1.aero"
            for name in ("as saved", "lift"):
                if name == "lift":
                    body["data"]["results"]["wing"]["lift_n"] += 1.0
                path.write_text(
                    json.dumps({**body, "sha256": ex.fingerprint(body)}), encoding="utf-8"
                )
                rows[name] = grade_alone(path)["s1.aero"]["saved results"]
        self.assertEqual(
            (rows["as saved"].status, rows["as saved"].found),
            (
                "pass",
                "recomputed as saved: wing study, endurance chain, speed sweep, flight power check, "
                "design sweep",
            ),
        )
        self.assertEqual(
            (rows["lift"].status, rows["lift"].found),
            ("mismatch", f"Studio cannot reproduce the wing study: {self.CANNOT}"),
        )

    def test_a_part_that_cannot_be_recomputed_is_an_error_and_the_other_rows_still_run(self):
        with tempfile.TemporaryDirectory() as folder:
            path = save(Path(folder) / "s1.aero", self.record)
            with patch.object(endurance, "sweep", side_effect=OSError("disk")):
                unreadable = grade_alone(path)["s1.aero"]
            with patch.object(grader, "_saved_results", side_effect=RuntimeError("boom")):
                failed = grade_alone(path)["s1.aero"]
        self.assertOnlySavedResultsDiffer(
            unreadable,
            ("error", "not recomputed: Studio could not read the required bundled measurements."),
        )
        self.assertOnlySavedResultsDiffer(failed, ("error", "not recomputed: RuntimeError: boom"))


class ScoresTextTest(unittest.TestCase):
    """The scores row names the first place where the saved values differ from their recomputation, with texts that
    show the difference (R6-10), and compares a sentence that Studio has since corrected as its replay does (R6-11)."""

    @classmethod
    def setUpClass(cls):
        cls.record = bundled()
        points = ex.validation_data(cls.record)["scores"]["first"]["points"]
        cls.index, cls.point = next((i, p) for i, p in enumerate(points) if p.get("refusal"))
        cls.place = f"A › points › {cls.point['airspeed_m_s']:.2f} m/s"

    def grade(self, change):
        def edit(data):
            change(data["validation"]["scores"]["first"]["points"][self.index])

        with tempfile.TemporaryDirectory() as folder:
            row = grade_alone(save(Path(folder) / "s1.aero", self.record, edit))["s1.aero"][
                "scores"
            ]
        self.assertEqual(row.status, "mismatch")
        self.assertNotEqual(row.expected, row.found)
        return row.expected, row.found

    def test_a_deleted_or_added_field_is_named(self):
        refusal = json.dumps(self.point["refusal"], ensure_ascii=False)
        self.assertEqual(
            self.grade(lambda point: point.pop("refusal")),
            (f"{self.place} › refusal {refusal[:79]}…", f"{self.place} › refusal absent"),
        )
        self.assertEqual(
            self.grade(lambda point: point.update(note="mine")),
            (f"{self.place} › note absent", f'{self.place} › note "mine"'),
        )

    def test_a_long_text_edited_past_the_cut_is_shown_from_where_it_differs(self):
        tail = self.point["refusal"][-30:]
        self.assertGreater(len(json.dumps(self.point["refusal"], ensure_ascii=False)), 80)
        self.assertEqual(
            self.grade(lambda point: point.update(refusal=point["refusal"] + " EDITED")),
            (f'{self.place} › refusal "…{tail}"', f'{self.place} › refusal "…{tail} EDITED"'),
        )

    def test_a_corrected_sentence_does_not_hide_the_real_difference(self):
        ((retired, current),) = endurance.RETIRED_WORDING.items()
        stages = {"first": None, "baseline": None, "predicted": None, "check_version": 1}
        saved = {"curve": [], "scores": {**stages, "aa": f"Refused. {retired}", "zz": 1.0}}
        fresh = {"curve": [], "scores": {**stages, "aa": f"Refused. {current}", "zz": 2.0}}
        report = grader._Report("s1", "s1.aero", {})
        grader._compare_scores(saved, fresh, {}, report)
        ((check, expected, found, status),) = [
            (r.check, r.expected, r.found, r.status) for r in report
        ]
        self.assertEqual(
            (check, expected, found, status), ("scores", "zz 2.0", "zz 1.0", "mismatch")
        )
        saved["scores"]["zz"] = (
            2.0  # only the corrected sentence differs: Studio's replay accepts it
        )
        report = grader._Report("s1", "s1.aero", {})
        grader._compare_scores(saved, fresh, {}, report)
        self.assertEqual([r.status for r in report], ["pass"])


def shown(row):
    return (row.check, row.expected, row.found, row.status)


if __name__ == "__main__":
    unittest.main()
