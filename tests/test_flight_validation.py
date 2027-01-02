"""Frozen inputs, calibration on one flight and an independent power check on another."""

import csv
import io
import json
import tempfile
import unittest
from dataclasses import FrozenInstanceError, replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aerostudio import flight_power as fp, flight_validation as fv, measured_flights as mf
from aerostudio import endurance, measured_import
from tests.test_flight_power import (
    CASE,
    FLIGHT_SAMPLE,
    PINNED_AREA_M2,
    dataset,
    flight,
    flown_at,
    sample_log,
)

COPY = "Flight B has the same measured battery power as flight A."


def table(rows):
    header = "TAS (m/s),Battery power (W),Altitude (m),Climb (m/s),Battery voltage (V)\n"
    return fp.read_points((header + rows).encode(), "points.csv")


def log_from(raw):
    """The flight log in these bytes, read as Test on flight B… reads a file."""
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "copy.csv"
        path.write_bytes(raw)
        return fp.read_log(measured_import.import_file(path))


def bundled(key):
    source = mf.flight(key)
    frozen = fv.freeze(source.case, source.settings, key)
    return fv.calibrate(frozen, source.log, key)


class MeasurementTests(unittest.TestCase):
    def test_import_reports_all_missing_requirements(self):
        data = dataset(np.arange(41), ("Ground speed", "m/s", 15))
        with self.assertRaises(ValueError) as error:
            fp.read_log(data)
        for label in (
            "no airspeed",
            "no measured altitude",
            "no measured battery voltage",
            "no measured battery current",
        ):
            self.assertIn(label, str(error.exception))

    def test_simulation_estimates_roll_and_tables(self):
        frozen = fv.freeze(CASE, fp.Settings())
        self.assertEqual(fv.measurement_notes(frozen), [])
        raw = sample_log()
        voltage = raw.voltage_v.copy()
        voltage[:2] = np.nan
        log = replace(
            raw,
            voltage_v=voltage,
            simulator="SITL",
            roll_deg=None,
            signals=(
                ("airspeed", "TAS", "estimated"),
                ("battery current", "esc_1_current", "measured"),
            ),
        )
        first = fv.calibrate(frozen, log)
        other = table("15,100,360,0.2,15\n18,140,455,-0.1,14\n")
        pair = fv.test_flight(first, other)
        text = fv.summary(pair)
        for label in (
            "Incomplete matched-flight evidence",
            "simulated data",
            "missing roll",
            "2 s with incomplete signals",
            "airspeed is estimated",
            "battery current may cover only one drive",
            "shaft rpm",
            "Incompatible sources",
            "averaged table",
            "A table and a time log",
            "propeller model",
        ):
            self.assertIn(label, text)
        self.assertIn("repeated windows", fv.summary(fv.calibrate(frozen, other)))
        copied = fv.test_flight(first, replace(log, source_sha256="b" * 64), replay=True)
        self.assertIn("repeat the same measurements", fv.summary(copied))

    def test_only_shared_supported_repeated_speeds_count(self):
        self.assertEqual(fv._paired_speeds([12, 14, 17], [13, 16, 20], 1), 2)
        self.assertEqual(fv._paired_speeds([12, 15, 20], [14, 17, 20], 1), 2)
        speeds = [14, 18, 22, 26]
        first = fv.calibrate(fv.freeze(CASE, fp.Settings()), flown_at(speeds, seconds=60))
        pair = fv.test_flight(
            first, replace(flown_at(speeds, scale=1.05, seconds=60), source_sha256="b" * 64)
        )
        self.assertNotIn("Shared speed groups", fv.summary(pair))
        different = fv.test_flight(first, table("16,110,360,0,15\n20,145,360,0,14\n"))
        self.assertIn("Incompatible speed coverage", fv.summary(different))
        points = list(pair.baseline.points)
        points[0] = replace(points[0], predicted_power_w=None)
        limited = replace(pair, baseline=replace(pair.baseline, points=tuple(points)))
        self.assertIn("groups within 1 m/s · 3", fv.summary(limited))
        few = fv.test_flight(first, replace(flown_at(speeds, seconds=20), source_sha256="c" * 64))
        self.assertIn("windows on both flights · 0", fv.summary(few))

        def with_rpm(check):
            return replace(check, points=tuple(replace(p, speed_rpm=5000) for p in check.points))

        complete = replace(
            pair,
            case=replace(CASE, propeller=endurance.apc_reference_propeller()),
            first=with_rpm(pair.first),
            predicted=with_rpm(pair.predicted),
        )
        self.assertIn("Manual verification still required", fv.summary(complete))
        refused = replace(complete.first.points[0], speed_refusal="test")
        check = replace(complete.first, points=(refused, *complete.first.points[1:]))
        self.assertIn("outside the propulsion model", fv.summary(replace(complete, first=check)))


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

    def test_saving_a_flight_again_does_not_make_another_flight(self):
        head, *rows = csv.reader(io.StringIO(FLIGHT_SAMPLE.read_text(encoding="utf-8")))
        volts = head.index("Battery voltage (V)")

        def exported(volts_as=".17g", amps_as=""):
            """The sample log with long voltages, as many loggers write them, and both numbers in these formats."""
            out = io.StringIO()
            csv.writer(out).writerow(head)
            for row in rows:
                long = format(float(row[volts]) * 1.0123456789, volts_as)
                amps = format(float(row[volts + 1]), amps_as)
                csv.writer(out).writerow([*row[:volts], long, amps, *row[volts + 2 :]])
            return out.getvalue().encode()

        raw = exported()
        a = fv.calibrate(self.frozen, log_from(raw))
        for name, copy in (
            ("one more blank line", raw + b"\r\n"),
            ("other line ends", raw.replace(b"\r\n", b"\n")),
            ("a byte-order mark", b"\xef\xbb\xbf" + raw),
            ("another note", raw.replace(b"synthetic", b"flight B")),
            ("rounded by a spreadsheet", exported(".10g")),
            ("two decimals", exported(".2f", ".2f")),
            ("one decimal", exported(".1f", ".1f")),
        ):
            log = log_from(copy)
            with self.subTest(name):
                self.assertNotEqual(log.source_sha256, a.first.log.source_sha256)
                with self.assertRaises(ValueError) as refusal:
                    fv.test_flight(a, log)
                self.assertEqual(str(refusal.exception), f"{COPY} Choose a different flight for B.")
        # One second with 5 % more power, or a different voltage scale, is for a person to judge
        changed = np.array(a.first.log.power_w)
        changed[100] *= 1.05
        for log in (replace(a.first.log, power_w=changed), self.log):
            other = replace(log, source_sha256="0" * 64)
            self.assertIsNotNone(fv.test_flight(a, other).predicted)

    def test_an_excerpt_of_a_log_is_not_an_independent_flight_in_either_order(self):
        header, *rows = FLIGHT_SAMPLE.read_bytes().splitlines()
        for part in (rows[:-20], rows[20:], rows[20:-20]):
            cut = log_from(b"\n".join([header, *part]))
            self.assertNotEqual(cut.source_sha256, self.log.source_sha256)
            for first, second in ((self.log, cut), (cut, self.log)):
                with self.subTest(first=first.duration_s, second=second.duration_s):
                    a = fv.calibrate(self.frozen, first)
                    with self.assertRaisesRegex(ValueError, COPY):
                        fv.test_flight(a, second)
                    old = fv.test_flight(a, second, replay=True)
                    self.assertIn("not an independent test", fv.summary(old))

    def test_an_excerpt_needs_a_distinctive_trace_and_must_match_in_full(self):
        # A steady setting or a few matching seconds alone must not reject another flight.
        self.assertFalse(fv.same_measurements(flight(61), flight(81)))

        def trace(values):
            return replace(self.log, power_w=np.asarray(values, dtype=float))

        values = np.arange(60.0)
        values[11] = np.nan
        whole = trace(values)
        self.assertFalse(fv.same_measurements(whole, trace(values[:20])))
        self.assertTrue(fv.same_measurements(whole, trace(values[:21])))
        changed = values[:40].copy()
        changed[-1] += 0.01
        self.assertFalse(fv.same_measurements(whole, trace(changed)))
        changed = values[:40].copy()
        changed[11] = 11
        self.assertFalse(fv.same_measurements(whole, trace(changed)))
        # The same bytes across cell boundaries do not represent the same readings.
        shifted = np.frombuffer(b"\0" + values[20:].tobytes() + b"\0" * 7, dtype=float)
        self.assertFalse(fv.same_measurements(trace(shifted), trace(values[20:])))
        signed = values[:21].copy()
        signed[0], signed[11] = -0.0, -np.nan
        self.assertTrue(fv.same_measurements(whole, trace(signed)))

    def test_no_two_stretches_of_a_real_flight_count_as_the_same(self):
        # Every pair of separate 20 s of the Skywalker X8's flight: a true second flight is not refused by chance
        log = mf.flight("skywalker-x8").log
        power = np.array(log.power_w)
        starts = [s for s in range(len(power) - 19) if not np.isnan(power[s : s + 20]).any()]
        self.assertGreater(len(starts), 200)
        pieces = [(s, replace(log, power_w=power[s : s + 20])) for s in starts[::2]]
        for start, piece in pieces:
            self.assertTrue(fv.same_measurements(piece, piece))
            for other, second in pieces:
                if other >= start + 20:
                    self.assertFalse(fv.same_measurements(piece, second), (start, other))

    def test_a_table_in_another_order_is_not_another_flight(self):
        a = fv.calibrate(self.frozen, self.other)
        with self.assertRaisesRegex(ValueError, COPY):
            fv.test_flight(a, table("18,140,455,-0.1,14\n15,100,360,0.2,15\n"))
        for rows in ("15,100,360,0.2,15\n18,141,455,-0.1,14\n", "15,100,360,0.2,15\n"):
            with self.subTest(rows):
                self.assertIsNotNone(fv.test_flight(a, table(rows)).predicted)
        # Slightly rounded numbers are not another flight either. One with 1 % more power at each speed is
        a = fv.calibrate(self.frozen, table("15.004,100.04,360,0.2,15\n18,139.96,455,-0.1,14\n"))
        with self.assertRaisesRegex(ValueError, COPY):
            fv.test_flight(a, table("15.00,100.0,360,0.2,15\n18.0,140.0,455,-0.1,14\n"))
        repeat = table("15.00,101.0,360,0.2,15\n18.0,141.4,455,-0.1,14\n")
        self.assertIsNotNone(fv.test_flight(a, repeat).predicted)
        # A log and a table are never compared: a table of a log's own averages is for a person to judge
        self.assertFalse(fv.same_measurements(self.log, self.other))

    def test_repeated_speed_rows_can_be_reordered_but_keep_their_own_power(self):
        source = table("15,100,,,\n15,110,,,\n18,140,,,\n")
        reordered = table("15,110,,,\n18,140,,,\n15,100,,,\n")
        wrong_pair = table("15,140,,,\n18,110,,,\n15,100,,,\n")
        self.assertTrue(fv.same_measurements(source, reordered))
        self.assertFalse(fv.same_measurements(source, wrong_pair))
        a = fv.calibrate(self.frozen, source)
        with self.assertRaisesRegex(ValueError, COPY):
            fv.test_flight(a, reordered)
        # Compare each pair against its larger magnitude, regardless of which flight came first.
        close = table("15,100.10005,,,\n15,110,,,\n18,139.86005,,,\n")
        for first, second in ((source, close), (close, source)):
            self.assertTrue(fv.same_measurements(first, second))

    def test_a_saved_test_on_a_copy_is_replayed_and_not_called_independent(self):
        a = fv.calibrate(self.frozen, self.log)
        copy = replace(self.log, source_name="copy.csv", source_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, COPY):
            fv.test_flight(a, copy)
        again = fv.test_flight(a, copy, replay=True)
        self.assertEqual(again.predicted.count, 4)
        self.assertIn(f"{COPY} It is not an independent test.", fv.summary(again).splitlines())
        self.assertNotIn("not an independent", fv.summary(fv.test_flight(a, self.other)))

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
