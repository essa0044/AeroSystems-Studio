"""Aerodynamics grader failure rows name each independently assessed stage."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aerostudio import grader, aero_experiment, flight_validation
from tests.test_grader_aero import SPEC, own, save, second_table


class AeroGraderEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.assignment = grader.load_assignment(SPEC)
        cls.record = own(second_table())

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "s1.aero"

    def grade(self, change=None):
        save(self.path, self.record, change)
        report = grader._Report("s1", self.path.name, {})
        # The existing saved-results tests exercise that full replay. The cases here change only independent-flight validation.
        with patch.object(grader, "_saved_results", return_value=("pass", "recomputed")):
            grader._grade_experiment(self.assignment, {}, self.path, report)
        return {row.check: row for row in report}

    def test_bad_validation_fields_and_frozen_aircraft(self):
        rows = self.grade(lambda d: d["validation"].pop("prediction"))
        self.assertIn("cannot read the independent flight test", rows["frozen prediction"].found)
        self.assertEqual(rows["frozen prediction"].status, "error")
        rows = self.grade(lambda d: d["validation"]["prediction"].update(aircraft=42))
        self.assertEqual(rows["frozen prediction"].status, "error")
        self.assertIn("Invalid prediction aircraft", rows["frozen prediction"].found)
        self.assertIn("frozen inputs cannot be read", rows["support"].found)

    def test_missing_flight_files_and_unreadable_inputs(self):
        rows = self.grade(lambda d: d["validation"].update(second={"malformed": True}))
        self.assertIn("flight B cannot be read", rows["independent flight"].found)
        self.assertEqual(rows["scores"].status, "error")
        rows = self.grade(lambda d: d["validation"].update(first={"malformed": True}))
        self.assertIn("which cannot be read", rows["independent flight"].found)
        self.assertEqual(rows["independent flight"].status, "error")
        with patch.object(
            aero_experiment, "read_source", side_effect=OSError("missing bundled data")
        ):
            rows = self.grade()
        self.assertIn("could not read its bundled flight data", rows["calibration"].found)

    def test_refused_frozen_inputs_and_replay_exceptions(self):
        with patch.object(
            flight_validation, "freeze", side_effect=ValueError("unsupported frozen wing")
        ):
            rows = self.grade()
        self.assertEqual(rows["frozen prediction"].status, "mismatch")
        self.assertIn("unsupported frozen wing", rows["frozen prediction"].found)
        self.assertIn("unsupported frozen wing", rows["support"].expected)
        with patch.object(
            flight_validation, "test_flight", side_effect=ArithmeticError("overflow")
        ):
            rows = self.grade()
        self.assertEqual(rows["scores"].status, "error")
        self.assertIn("could not recompute", rows["scores"].found)
        with patch.object(
            flight_validation, "calibrate", side_effect=ValueError("no measured steady points")
        ):
            rows = self.grade()
        self.assertIn("no measured steady points", rows["scores"].expected)
        self.assertIn("not tested", rows["support"].expected)

    def test_invalid_prediction_id_and_invalid_saved_score_shape(self):
        rows = self.grade(lambda d: d["validation"].update(prediction_sha256={"not": "a digest"}))
        self.assertIn("not an ID", rows["frozen prediction"].found)
        self.assertIn("fields not", rows["frozen prediction"].found)
        rows = self.grade(lambda d: d["validation"]["scores"].update(first="not a stage"))
        self.assertIn("saved points cannot be read", rows["support"].found)
        self.assertEqual(rows["scores"].status, "mismatch")

    def test_saved_score_labels_for_missing_fields(self):
        missing = grader._ABSENT
        for value, expected in (
            (missing, "absent"),
            ({"x": 1}, "fields x"),
            ([4, 5], "2 items"),
            (True, "true"),
            (1.25, "1.25"),
            ("sample", '"sample"'),
        ):
            with self.subTest(value=value):
                self.assertEqual(grader._value_text(value), expected)
        self.assertEqual(grader._number_text(None), "null")
        self.assertEqual(grader._unit(("scores", "first", "count")), "points")
        self.assertEqual(grader._headline({"first": {"bias_w": None}}, {}), "A: no point scored")
        self.assertEqual(grader._stage_points("bad"), "the saved points cannot be read")
        self.assertEqual(grader._differences([], [1]), [()])
        self.assertIs(grader._at({}, ("missing",)), missing)
        self.assertEqual(
            grader._point_note((None, False, "unavailable"), True), "null m/s excluded: unavailable"
        )
        self.assertEqual(grader._place(("curve", 0), {"curve": [None]}), "reference curve › item 1")
        report = grader._Report("s1", "s1.aero", {})
        data = {"scores": {}, "curve": []}
        with patch.object(
            aero_experiment, "verify", side_effect=ValueError("new replay requirement")
        ):
            grader._compare_scores(data, data, {}, report)
        self.assertIn("differs from Studio's recomputation", report[0].found)

    def test_support_first_difference_marks_point_and_score_shape(self):
        old = grader._support(
            {"first": {"points": [{"airspeed_m_s": 12, "predicted_power_w": 4}]}}, {}
        )
        new = grader._support(
            {
                "first": {
                    "points": [
                        {
                            "airspeed_m_s": 12,
                            "predicted_power_w": None,
                            "refusal": "outside support",
                        }
                    ]
                }
            },
            {},
        )
        same, before, after = grader._compare_support(old, new)
        self.assertFalse(same)
        self.assertIn("supported", before["first"])
        self.assertIn("outside support", after["first"])
        self.assertIn('"wrong"', grader._headline({"first": "wrong"}, {}))
        self.assertEqual(grader._differences({"x": 1}, []), [()])

    def test_refused_wing_replay_represents_absence(self):
        from tests.test_aero_api import experiment
        from aerostudio import aero_api, aero_lab

        body = experiment()
        body["data"]["results"]["wing"] = None
        # Other saved results are independent of this wing study and have their own replay tests.
        with (
            patch.object(aero_api, "invoke", return_value={"verified": []}),
            patch.object(aero_lab, "solve", side_effect=ValueError("outside section support")),
        ):
            status, found = grader._saved_results(body)
        self.assertEqual(status, "pass")
        self.assertIn("wing", found)
