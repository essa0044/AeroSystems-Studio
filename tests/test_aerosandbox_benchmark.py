"""Rescore the independent aircraft calculator without installing it in Studio."""

import json
import unittest
from copy import deepcopy
from math import nan
from unittest.mock import patch

from tools import aerosandbox_benchmark as ab


class AeroSandboxBenchmarkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.record = json.loads(ab.RECORD.read_bytes())
        cls.inputs = ab.inputs()
        cls.results = ab.compare(cls.inputs, cls.record)

    def test_repeated_external_outputs_must_agree_before_recording(self):
        with patch.object(ab, "external", side_effect=[({"points": n}, 0.5) for n in (1, 1, 2)]):
            with self.assertRaisesRegex(ValueError, "disagree"):
                ab.run(None, self.inputs)
        self.assertEqual(len(self.record["external_seconds"]), 3)
        self.assertEqual(self.record["versions"]["aerosandbox"], "4.2.10")

    def test_mislabelling_an_excluded_second_is_refused(self):
        record = deepcopy(self.record)
        drive = record["points"]["cyclone-drive"]
        rejected = next(k for k, v in drive.items() if v == "airspeed")
        drive[rejected] = "rpm"
        with self.assertRaisesRegex(ValueError, "differs in support"):
            ab.compare(self.inputs, record)

    def test_existing_cases_reproduce_the_support_decisions_and_scores(self):
        for case, total, used, reason, bias, rmse in (
            ("cyclone-drive", 87, 70, "airspeed", -0.18545, 1.84599),
            ("x8-voltage", 1629, 1469, "reference", 0.0042559, 0.0311752),
        ):
            with self.subTest(case=case):
                original, other, largest = self.results[case]
                for score in original, other:
                    self.assertEqual((score.points, score.supported), (total, used))
                    self.assertEqual(score.rejected, ((reason, total - used),))
                    self.assertAlmostEqual(
                        score.bias, bias, delta=0.000005 if case == "cyclone-drive" else 0.00000005
                    )
                    self.assertAlmostEqual(
                        score.rmse, rmse, delta=0.000005 if case == "cyclone-drive" else 0.00000005
                    )
                self.assertLess(largest, 1e-8)
        self.assertAlmostEqual(self.record["resistance_ohm"], 0.0314530, places=7)

    def test_propulsion_uses_each_steady_window_without_the_observed_power(self):
        rows = self.inputs["windows"]
        self.assertEqual(len(rows), 65)
        self.assertEqual(
            set(rows[0]), {"start_s", "airspeed_m_s", "altitude_m", "voltage_v", "speed_rpm"}
        )
        self.assertEqual(len({w["start_s"] for w in rows}), 65)
        original, other, largest = self.results["x8-propulsion"]
        for score in original, other:
            self.assertEqual((score.points, score.supported), (65, 65))
            self.assertAlmostEqual(score.bias, 12.36, delta=0.02)
            self.assertAlmostEqual(score.rmse, 13.11, delta=0.02)
        # The independent ISA densities leave a small, measurable difference.
        self.assertAlmostEqual(largest, 0.00015624, delta=0.0000001)

    def test_controls_separate_density_from_uncertain_motor_current(self):
        metrics = ab.controls(self.record)
        self.assertLess(metrics["largest_difference_at_shared_density_w"], 1e-8)
        self.assertAlmostEqual(metrics["mean_change_at_minus_0.5_a_w"], -4.60547, places=5)
        self.assertAlmostEqual(metrics["mean_change_at_plus_0.5_a_w"], 4.61442, places=5)
        changed = deepcopy(self.record)
        changed["controls_w"]["shared_density"].popitem()
        with self.assertRaisesRegex(ValueError, "same X8 windows"):
            ab.controls(changed)

    def test_changed_window_or_worker_invalidates_the_record(self):
        inputs = deepcopy(self.inputs)
        inputs["windows"][0]["speed_rpm"] += 1
        with self.assertRaisesRegex(ValueError, "input"):
            ab.compare(inputs, self.record)
        with self.assertRaisesRegex(ValueError, "adapter"):
            ab.compare(self.inputs, dict(self.record, adapter_sha256="changed"))

    def test_every_point_needs_a_finite_prediction_or_matching_refusal(self):
        for value in (None, "rpm", True, nan):
            changed = dict(self.record["points"]["x8-propulsion"])
            key = next(iter(changed))
            if value is None:
                del changed[key]
            else:
                changed[key] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                ab.compare(
                    self.inputs,
                    dict(self.record, points={**self.record["points"], "x8-propulsion": changed}),
                )

    def test_changing_a_prediction_changes_its_score(self):
        record = deepcopy(self.record)
        points = record["points"]["x8-propulsion"]
        points[next(iter(points))] += 65
        baseline, scored, largest = ab.compare(self.inputs, record)["x8-propulsion"]
        self.assertEqual(baseline, self.results["x8-propulsion"][0])
        self.assertAlmostEqual(scored.bias, self.results["x8-propulsion"][1].bias + 1)
        self.assertGreater(largest, 64)
