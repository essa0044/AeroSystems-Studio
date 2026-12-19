"""Aircraft experiment inputs survive a strict JSON round trip and reject damaged data."""

import json
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aerostudio import (
    aero_codec,
    aero_lab,
    aircraft_polar,
    cell_profile,
    endurance,
    flight_battery,
    flight_power,
    measured_flights,
    measured_import,
    polar_import,
)
from aerostudio.aero_codec import decode, encode

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
MEASURED = EXAMPLES / "measured"
TOOLS = EXAMPLES / "design-tools"


def log(name="flight-power.csv"):
    return flight_power.read_log(measured_import.import_file(MEASURED / name))


def section():
    return polar_import.load_polar(TOOLS / "e387-xfoil-polar-sample.txt")


def plane():
    path = TOOLS / "xflr5-synthetic-fixed-lift-plane-polar.txt"
    return aircraft_polar.read_polars([(path.read_bytes(), path.name)], 0.4)


def stand():
    return endurance.fit_thrust_stand(
        measured_import.import_file(MEASURED / "thrust-stand-sweep.csv"), 0.3
    )


def battery():
    return flight_battery.measure(flight_battery.trace_of(log("flight-battery-first.csv")), 4, 3)


class RoundTripTests(unittest.TestCase):
    def reopen(self, value):
        payload = json.loads(json.dumps(encode(value), allow_nan=False))
        result = decode(payload, type(value))
        self.assertEqual(encode(result), payload)
        return result

    def test_defaults_and_measured_aircraft(self):
        for value in (aero_lab.WingCase(), flight_power.Settings(), endurance.EnduranceCase()):
            self.assertEqual(self.reopen(value), value)
        for example in measured_flights.flights():
            with self.subTest(example=example.key):
                self.assertEqual(self.reopen(example.case), example.case)
                self.assertEqual(self.reopen(example.settings), example.settings)
                self.reopen(example.log)

    def test_missing_log_samples_only_are_null(self):
        first = log()
        airspeed = first.airspeed_m_s.copy()
        airspeed[0] = np.nan
        first = replace(first, airspeed_m_s=airspeed, roll_deg=None)
        self.assertIsNone(encode(first)["airspeed_m_s"][0])
        again = self.reopen(first)
        self.assertIsNone(again.roll_deg)
        self.assertIsInstance(again.signals[0], tuple)
        np.testing.assert_array_equal(again.airspeed_m_s, first.airspeed_m_s)
        self.assertFalse(again.airspeed_m_s.flags.writeable)
        self.assertEqual(flight_power.steady_windows(first), flight_power.steady_windows(again))

    def test_all_propellers_and_both_polar_types(self):
        path = EXAMPLES / "propellers" / "synthetic-12x8-uiuc-format.txt"
        table = endurance.read_uiuc_propeller(path.read_bytes(), path.name)
        fitted = stand()
        self.assertEqual(self.reopen(section()), section())
        for case in (
            endurance.EnduranceCase(section_polar=section(), propeller=table),
            endurance.EnduranceCase(
                propeller=endurance.apc_reference_propeller(),
                propeller_diameter_m=0.3048,
                aircraft_polar=plane(),
            ),
            endurance.EnduranceCase(motor_fit=fitted, propeller=fitted.propeller()),
        ):
            self.assertEqual(self.reopen(case), case)

    def test_fitted_cells_and_flight_battery(self):
        recordings = [
            measured_import.import_file(MEASURED / f"cell-discharge-{load}a.csv")
            for load in (1, 2, 4)
        ]
        for fit in (
            cell_profile.dmegc_profile(),
            cell_profile.fit_datasets(recordings, 3.0),
            battery(),
        ):
            case = endurance.EnduranceCase(cell_profile=fit)
            again = self.reopen(case)
            self.assertEqual(again.cell_profile.fingerprint, fit.fingerprint)
            self.assertEqual(
                endurance.chain(again, 15).endurance_min, endurance.chain(case, 15).endurance_min
            )

    def test_vspaero_keeps_chord_and_reynolds_knots(self):
        path = TOOLS / "vspaero-synthetic-aircraft.polar"
        polar = aircraft_polar.read_polars(
            [(path.read_bytes(), path.name)], 0.4, reference_chord_m=0.2
        )
        self.assertEqual(self.reopen(polar), polar)

    def test_file_names_with_a_unicode_space_keep_their_name(self):
        # macOS and phones write U+202F before "PM"; Japanese names often hold U+3000.
        points = b"True airspeed (m/s),Battery power (W)\n15,100\n20,150.5\n"
        propeller = (EXAMPLES / "propellers" / "synthetic-12x8-uiuc-format.txt").read_bytes()
        first, polar, aircraft, stand_fit, cell = log(), section(), plane(), stand(), battery()
        for space in "\u00a0\u202f\u3000":
            name = f"Flight 3.14{space}PM.csv"
            curve = replace(aircraft.curves[0], source_name=name)
            with self.subTest(ascii(name)):
                for value in (
                    replace(first, source_name=name, warnings=(f"{name} has a gap.",)),
                    flight_power.read_points(points, name),
                    replace(polar, source_name=name),
                    replace(aircraft.files[0], source_name=name),
                    curve,
                    replace(stand_fit, source_name=name),
                    replace(cell, source_name=name),
                    replace(cell_profile.dmegc_profile().runs[0], source=name),
                ):
                    again = self.reopen(value)
                    self.assertEqual(getattr(again, "source_name", None) or again.source, name)
                table = endurance.read_uiuc_propeller(propeller, name)
                self.assertEqual(self.reopen(table).name, name)

    def test_the_longest_recording_opens_and_a_longer_one_names_the_limit(self):
        most = flight_power.LONGEST_LOG_S
        first = replace(log(), roll_deg=None, speed_rpm=None)
        payload = encode(first)
        signals = ("airspeed_m_s", "altitude_m", "voltage_v", "power_w")
        week = decode({**payload, **dict.fromkeys(signals, [15.0] * most)}, flight_power.FlightLog)
        self.assertEqual(week.duration_s, most)
        self.assertEqual(len(encode(week)["power_w"]), most)
        limit = "too long.* more than 604,800 samples \\(7 days at 1 Hz\\)"
        with self.assertRaisesRegex(ValueError, limit):
            decode({**payload, "airspeed_m_s": [15.0] * (most + 1)}, flight_power.FlightLog)
        with self.assertRaisesRegex(ValueError, limit):
            encode(replace(first, airspeed_m_s=np.full(most + 1, 15.0)))
        # All signals share one budget, which only several long recordings can reach.
        with patch.object(aero_codec, "MAX_SAMPLES", 3 * len(first.power_w)):
            with self.assertRaisesRegex(
                ValueError, "too long: together .* more than [0-9,]+ samples"
            ):
                encode(first)


class InvalidDataTests(unittest.TestCase):
    def rejects(self, value, **changes):
        for key, bad in changes.items():
            with self.subTest(field=key), self.assertRaises(ValueError):
                decode({**encode(value), key: bad}, type(value))

    def test_unknown_record_wrong_class_extra_missing_and_wrong_nested_type(self):
        wing = encode(aero_lab.WingCase())
        for payload, cls in (
            (wing, flight_power.Settings),
            (wing, dict),
            ({**wing, "type": "pathlib.Path"}, aero_lab.WingCase),
            ({**wing, "type": []}, aero_lab.WingCase),
            ({**wing, "extra": None}, aero_lab.WingCase),
            ({k: v for k, v in wing.items() if k != "balance_lift"}, aero_lab.WingCase),
            (None, aero_lab.WingCase),
        ):
            with self.assertRaises(ValueError):
                decode(payload, cls)
        self.rejects(endurance.EnduranceCase(), propeller=wing, section_polar=wing, motor_fit={})
        for bad in (Path("flight.csv"), object(), replace(aero_lab.WingCase(), balance_lift=1)):
            with self.assertRaises(ValueError):
                encode(bad)

    def test_invalid_flight_and_endurance_inputs(self):
        for bad in (False, None, "1", float("inf"), float("nan"), 10**500, 1e-300, -1):
            self.rejects(aero_lab.WingCase(), chord_m=bad)
        self.rejects(aero_lab.WingCase(), speed_m_s=0, area_m2=0, altitude_m=-1, span_efficiency=2)
        self.rejects(
            endurance.EnduranceCase(),
            motors=9,
            parallel_cells=1.0,
            series_cells=True,
            controller_efficiency=0,
            motor_kv_rpm_per_v=0,
            motor_resistance_ohm=-1,
            bay_conductance_w_per_k=0,
            parasite_drag_area_m2=-1,
        )
        self.rejects(flight_power.Settings(), window_s=1000000, airspeed_band_m_s=0)

    def test_arrays_tuples_metadata_and_bounds(self):
        first = log()
        self.rejects(
            first,
            source_name="bad\x00name",
            simulator="\ud800",
            warnings=["x" * 100000],
            signals=[["one", "two"]],
            source_sha256="not a hash",
        )
        for bad in (
            [],
            [1],
            [[0]],
            [True],
            ["1"],
            [float("inf")],
            [float("nan")],
            [1] * (flight_power.LONGEST_LOG_S + 1),
            [1e11] * first.duration_s,
        ):
            self.rejects(first, airspeed_m_s=bad)
        for bad in (np.array([[1.0]]), np.array([np.inf]), np.array([object()])):
            with self.assertRaises(ValueError):
                encode(replace(first, airspeed_m_s=bad))

    def test_a_file_name_that_cannot_be_stored_is_named_with_what_to_do(self):
        points = b"True airspeed (m/s),Battery power (W)\n15,100\n20,150.5\n"
        propeller = (EXAMPLES / "propellers" / "synthetic-12x8-uiuc-format.txt").read_bytes()
        # A control, zero-width, directional or invisible character, a line separator and a private-use one.
        for bad in "\x07\u00ad\u200b\u200c\u200f\u202e\u2066\ufeff\u2028\uf8ff":
            name = f"flight{bad}2.csv"
            run = cell_profile.dmegc_profile().runs[0]
            for value in (
                flight_power.read_points(points, name),
                replace(section(), source_name=name, warnings=(f"{name} has a gap.",)),
                replace(run, source=name),
                endurance.read_uiuc_propeller(propeller, name),
                endurance.EnduranceCase(propeller=endurance.read_uiuc_propeller(propeller, name)),
            ):
                with self.subTest(ascii(name), type=type(value).__name__):
                    with self.assertRaises(ValueError) as caught:
                        encode(value)
                    message = str(caught.exception)
                    self.assertIn("file name", message)
                    self.assertIn("cannot be stored", message)
                    self.assertIn("Rename the file", message)
                    self.assertIn(f"U+{ord(bad):04X}", message)
                    self.assertNotIn(bad, message)  # the message itself stays readable
                    self.assertNotIn("experiment input in", message)

    def test_metadata_budget_and_signal_provenance(self):
        first = log()
        self.rejects(first, warnings=["x" * 4096] * 100, signals=[])
        self.rejects(first, warnings=[""] * 10000, source_name=" ")
        self.rejects(first, signals=[["airspeed", "other", "measured"]])

    def test_tiny_divisors_and_out_of_range_metadata(self):
        prop = endurance.apc_reference_propeller().low
        self.rejects(prop, advance_ratio=[1e-300, *prop.advance_ratio[1:]])
        self.rejects(section(), reynolds=1e-300, xtr_forced_top=2, tool="unknown")
        # Lifting-line end speed divides by the highest section lift.
        self.rejects(section(), points=[{**p, "cl": 0} for p in encode(section())["points"]])
        self.rejects(section().points[0], cd=1e-300, confidence=3)
        self.rejects(measured_flights.flight("skywalker-x8").case.aircraft_polar, area_m2=1e-320)
        self.rejects(plane().curves[0], mass_kg=-1)

    def test_steady_rows_and_scatter_stay_aligned(self):
        table = flight_power.read_points(
            b"True airspeed (m/s),Battery power (W)\n15,100\n20,150.5\n", "points.csv"
        )
        self.rejects(table, scatter_w=[1], windows=[], signals=[None])
        self.rejects(table, scatter_w=[-1, 2], windows=encode(table)["windows"][::-1])
        self.rejects(table.windows[0], count=0, airspeed_m_s=1e10, voltage_v=0, power_w=-1)

    def test_tables_have_ordered_aligned_curves(self):
        polar = section()
        self.rejects(polar, points=[], reynolds=0, alpha_range_deg=[0, 0])
        self.rejects(polar, points=encode(polar)["points"][::-1])
        self.rejects(polar.points[0], cd=0)
        prop = endurance.apc_reference_propeller()
        self.rejects(
            prop.low, power_coefficient=[1], advance_ratio=[0] * len(prop.low.advance_ratio)
        )
        self.rejects(endurance.GENERIC_PROPELLER, advance_ratio_range=[0, 0], power_fall=2)
        self.rejects(stand(), static_thrust_coefficient=0, columns=["RPM"], current_range_a=[2, 1])
        aircraft = plane()
        self.rejects(aircraft, files=[], area_m2=-1, kind="unknown")
        curves = encode(aircraft)["curves"]
        curves[0]["rows"][0]["cd"] *= 2
        self.rejects(aircraft, curves=curves)

    def test_discharge_vectors_and_ranges(self):
        cell = cell_profile.dmegc_profile()
        self.rejects(
            cell, runs=[], progress=[0, 1], cutoff_v=0, resistance_ohm=[None] * len(cell.progress)
        )
        self.rejects(cell.runs[0], charge_ah=[1, 2], voltage_v=[], current_a=-1)
        self.rejects(cell.withheld[0], measured_cutoff_s=0)
        self.rejects(
            battery(), pack_cells=[0, 3], voltage_v=[4], current_range_a=[4, 3], resistance_ohm=-1
        )
