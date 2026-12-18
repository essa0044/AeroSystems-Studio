"""Frozen inputs, calibration on one flight and an independent power check on another."""

import json
import unittest
from dataclasses import FrozenInstanceError, replace
from unittest.mock import patch

import numpy as np

from aerostudio import flight_power as fp, flight_validation as fv, measured_flights as mf
from tests.test_flight_power import CASE, PINNED_AREA_M2, flight, sample_log


def table(rows):
    header = "TAS (m/s),Battery power (W),Altitude (m),Climb (m/s),Battery voltage (V)\n"
    return fp.read_points((header + rows).encode(), "points.csv")


def bundled(key):
    source = mf.flight(key)
    frozen = fv.freeze(source.case, source.settings, key)
    return fv.calibrate(frozen, source.log, key)


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.frozen = fv.freeze(CASE, fp.Settings(avionics_power_w=5))
        self.log = sample_log()
        self.other = table("15,100,360,0.2,15\n18,140,455,-0.1,14\n")

    def test_records_advance_once_without_changing_the_preceding_stage(self):
        self.assertIsNone(self.frozen.first)
        self.assertIsNone(fv.results(self.frozen)["first"])
        self.assertIn("frozen", fv.summary(self.frozen).lower())
        with self.assertRaises(FrozenInstanceError):
            self.frozen.case = replace(CASE, parasite_drag_area_m2=0.1)
        with self.assertRaisesRegex(ValueError, "flight A"):
            fv.test_flight(self.frozen, self.other)
        calibrated = fv.calibrate(self.frozen, self.log)
        self.assertIsNone(self.frozen.first)
        self.assertAlmostEqual(calibrated.first.fitted_drag_area_m2, PINNED_AREA_M2, places=6)
        self.assertIn("withheld", fv.summary(calibrated).lower())
        with self.assertRaisesRegex(ValueError, "already"):
            fv.calibrate(calibrated, self.other)
        tested = fv.test_flight(calibrated, self.other)
        self.assertIsNone(calibrated.baseline)
        self.assertIsNone(calibrated.predicted)
        self.assertIs(tested.first, calibrated.first)
        self.assertEqual(tested.case, CASE)
        with self.assertRaisesRegex(ValueError, "already"):
            fv.test_flight(tested, self.log)

    def test_neither_comparison_fits_b_and_only_its_conditions_drive_power(self):
        a = fv.calibrate(self.frozen, self.log)
        with patch.object(fp, "_fit", side_effect=AssertionError("B must never be fitted")):
            b = fv.test_flight(a, self.other)
            altered = fv.test_flight(a, table("15,110,360,0.2,15\n18,150,455,-0.1,14\n"))
        transferred = replace(CASE, parasite_drag_area_m2=a.first.fitted_drag_area_m2)
        for check, case in ((b.baseline, CASE), (b.predicted, transferred)):
            self.assertEqual(check.case, case)
            self.assertEqual(check.settings, a.settings)
            self.assertIs(check.log, self.other)
            self.assertIsNone(check.fitted_drag_area_m2)
            self.assertEqual((check.fitted_count, check.withheld_count), (0, 0))
            p = check.points[0]
            self.assertIsNone(p.fitted_power_w)
            self.assertIsNone(p.withheld_power_w)
            self.assertAlmostEqual(
                p.predicted_power_w,
                fp.battery_power_w(case, 15, 360, 0.2, 15, case.parasite_drag_area_m2, 5),
            )
        self.assertAlmostEqual(b.predicted.bias_w - altered.predicted.bias_w, 10.0)

    def test_report_and_json_preserve_refusals_and_missing_voltage(self):
        tested = fv.test_flight(fv.calibrate(self.frozen, self.log), table("5,80,,,\n15,100,,,\n"))
        report = fv.summary(tested)
        for label in ("Flight A", "Flight B", "1 of 2", "bias", "RMSE", " W", "m²", "%"):
            self.assertIn(label, report)
        saved = json.loads(json.dumps(fv.results(tested), allow_nan=False))
        self.assertEqual(saved["first"]["source_sha256"], self.log.source_sha256)
        self.assertEqual(saved["first"]["withheld_count"], 4)
        self.assertEqual(saved["predicted"]["source_sha256"], tested.predicted.log.source_sha256)
        self.assertEqual(saved["baseline"]["count"], 1)
        refused, scored = saved["predicted"]["points"]
        self.assertTrue(refused["refusal"])
        self.assertIsNone(refused["error_w"])
        self.assertEqual(scored["airspeed_m_s"], 15)
        self.assertIsNone(scored["voltage_v"])
        self.assertEqual(scored["error_w"], saved["predicted"]["bias_w"])
        self.assertEqual(abs(scored["error_w"]), saved["predicted"]["rmse_w"])

    def test_changes_in_voltage_coverage_are_visible(self):
        a = fv.calibrate(self.frozen, self.log)
        b = fv.test_flight(a, table("15,100,120,0,15\n20,150,120,0,9.4\n"))
        self.assertEqual((b.baseline.count, b.predicted.count), (2, 1))
        self.assertIn("motor needs", b.predicted.points[1].refusal)
        self.assertIn("different", fv.summary(b).lower())

    def test_requires_a_usable_fit_and_two_distinct_supported_airspeeds(self):
        for rows, reason in (
            ("15,100,,,\n", "two distinct"),
            ("15,100,,,\n15,110,,,\n5,99,,,\n", "two distinct"),
            ("15,1,,,\n18,2,,,\n", "No drag area fits"),
            ("5,100,,,\n", "no prediction|No airspeed"),
        ):
            with self.subTest(rows), self.assertRaisesRegex(ValueError, reason):
                fv.calibrate(self.frozen, table(rows))
        a = fv.calibrate(self.frozen, self.log)
        with self.assertRaisesRegex(ValueError, "flight B|Flight B"):
            fv.test_flight(a, table("5,70,,,\n"))

    def test_renaming_a_source_or_changing_hash_case_does_not_make_another_flight(self):
        a = fv.calibrate(self.frozen, self.log)
        renamed = replace(
            self.log, source_name="copy.csv", source_sha256=self.log.source_sha256.upper()
        )
        with self.assertRaisesRegex(ValueError, "same|different"):
            fv.test_flight(a, renamed)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            fv.calibrate(self.frozen, replace(self.log, source_sha256=""))

    def test_no_scores_for_missing_points_and_malformed_sources(self):
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            fv.calibrate(self.frozen, replace(self.log, source_sha256=None))
        with self.assertRaisesRegex(ValueError, "drag area"):
            fv.freeze(replace(CASE, parasite_drag_area_m2=float("nan")), fp.Settings())
        with self.assertRaisesRegex(ValueError, "at most 1"):
            fp.check(self.other, CASE, max_points=1)
        a = fv.calibrate(self.frozen, self.log)
        with self.assertRaisesRegex(ValueError, "Flight B"):
            fv.test_flight(a, replace(self.other, windows=(), scatter_w=()))

    def test_simulation_is_identified_in_the_score(self):
        a = fv.calibrate(self.frozen, replace(self.log, simulator="SITL"))
        self.assertIn("simulated by SITL", fv.summary(a))
        self.assertEqual(fv.results(a)["first"]["simulator"], "SITL")

    def test_validation_bounds_speed_groups_before_predicting_either_flight(self):
        speeds = np.repeat(np.arange(fp.MOST_POINTS + 1) * 3.0 + 12.0, 22)
        many = flight(seconds=len(speeds), airspeed=speeds)
        a = fv.calibrate(self.frozen, self.log)
        with patch.object(fp, "_predict", side_effect=AssertionError("too late")):
            for run, record in ((fv.calibrate, self.frozen), (fv.test_flight, a)):
                with self.subTest(run), self.assertRaisesRegex(ValueError, str(fp.MOST_POINTS)):
                    run(record, many)


class BundledTests(unittest.TestCase):
    def test_published_transfer_in_both_directions(self):
        for train, test, bias, count in (("curve", "dawn", 2.6, 7), ("dawn", "curve", -3.5, 16)):
            source = mf.flight("atlantiksolar-" + test)
            a = bundled("atlantiksolar-" + train)
            b = fv.test_flight(a, source.log, source.key)
            with self.subTest(train):
                self.assertEqual(b.predicted.count, count)
                self.assertAlmostEqual(fv.results(b)["predicted"]["bias_pct"], bias, places=1)
                self.assertEqual(b.predicted.rmse_w, mf.transfer(source.key, a.aircraft).rmse_w)
                self.assertIn(f"{bias:+.1f}%", fv.summary(b))
                self.assertIsNone(b.predicted.fitted_drag_area_m2)
                json.dumps(fv.results(b), allow_nan=False)

    def test_flight_a_must_match_the_selected_bundle_and_support_a_fit(self):
        curve, dawn = mf.flight("atlantiksolar-curve"), mf.flight("atlantiksolar-dawn")
        original = fv.freeze(curve.case, curve.settings, curve.key)
        with self.assertRaisesRegex(ValueError, "flight A"):
            fv.calibrate(original, dawn.log, dawn.key)
        with self.assertRaisesRegex(ValueError, "two distinct"):
            bundled("skywalker-x8")
        with self.assertRaisesRegex(ValueError, "No drag area fits"):
            bundled("atlantiksolar-nights")

    def test_rejects_mismatched_flights_and_a_second_table_from_the_same_log(self):
        dawn = bundled("atlantiksolar-dawn")
        for key in ("skywalker-x8", "atlantiksolar-nights", "atlantiksolar-dawn"):
            with self.subTest(key), self.assertRaises(ValueError):
                fv.test_flight(dawn, mf.flight(key).log, key)
        with self.assertRaises(ValueError):
            fv.test_flight(dawn, sample_log(), "atlantiksolar-curve")
        with self.assertRaises(ValueError):
            fv.test_flight(dawn, sample_log())
        with self.assertRaises(ValueError):
            fv.freeze(CASE, fp.Settings(), "unknown")
        with self.assertRaises(ValueError):
            fv.freeze(CASE, fp.Settings(), "atlantiksolar-dawn")
        custom = fv.calibrate(fv.freeze(CASE, fp.Settings()), sample_log())
        with self.assertRaises(ValueError):
            fv.test_flight(custom, dawn.first.log, dawn.aircraft)
        with self.assertRaises(ValueError):
            fv.test_flight(custom, dawn.first.log)
