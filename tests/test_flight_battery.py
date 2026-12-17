import csv
import io
import tempfile
import unittest
from dataclasses import replace
from functools import lru_cache
from math import sqrt
from pathlib import Path

import numpy as np

from aerostudio import (
    design_sweep,
    endurance,
    flight_battery as fb,
    flight_power as fp,
    measured_import,
)
from aerostudio import measured_flights as mf
from aerostudio.flight_power import Settings
from aerostudio.flight_power_panel import _signed
from tests.test_flight_power import (
    CASE,
    FLIGHT_DECIMALS,
    FLIGHT_NOISE,
    TRUE_AREA_M2,
    TRUE_AVIONICS_W,
    true_power_w,
)

ROOT = Path(__file__).resolve().parents[1]
GUIDE = (ROOT / "docs" / "flight-power.md").read_text(encoding="utf-8")
EXAMPLES = ROOT / "examples" / "measured"
CELLS = CASE.series_cells, CASE.parallel_cells  # 4S3P
STEP_S = 2
ACCELERATIONS_M_S2 = -0.2, 0.25
FIRST, SECOND = "flight-battery-first.csv", "flight-battery-second.csv"
FLIGHTS = {  # seed, then the length (s), airspeed (m/s) and climb (m/s) of each stretch
    FIRST: (
        614,
        (
            (120, 15.0, 1.0),
            *((400, 13.0, 0.0), (90, 16.0, 1.0), (400, 15.0, 0.0), (150, 14.0, -0.6)) * 3,
        ),
    ),
    SECOND: (
        615,
        (
            (120, 16.0, 1.0),
            *((300, 18.0, 0.0), (90, 17.0, 1.0), (300, 16.0, 0.0), (120, 15.0, -0.6)) * 2,
        ),
    ),
}


@lru_cache(maxsize=None)
def battery_flight(name, noise=True):
    """A synthetic flight's airspeed (m/s), altitude (m), roll (deg), battery voltage (V) and current (A), every 2 s.

    The aircraft draws true_power_w() from 4S3P cells like NASA RW3: their measured discharge, moved to each current by
    the chain's cell resistance. Both flights start on the same full battery. examples/measured holds both of them,
    rounded to FLIGHT_DECIMALS.
    """
    seed, stretches = FLIGHTS[name]
    curve, resistance = endurance.reference_cell_curve(), endurance.CELL_RESISTANCE_OHM
    series, parallel = CELLS
    rng = np.random.default_rng(seed)
    rows, speed, altitude, charge = [], stretches[0][1], 100.0, 0.0
    for seconds, target, climb in stretches:
        for _ in range(0, seconds, STEP_S):
            rate = min(max((target - speed) / STEP_S, ACCELERATIONS_M_S2[0]), ACCELERATIONS_M_S2[1])
            power = true_power_w(speed, altitude, climb, rate) / (series * parallel)
            source = (
                np.interp(charge, curve.charge_ah, curve.voltage_v) + curve.current_a * resistance
            )
            volts = (source + sqrt(source**2 - 4 * power * resistance)) / 2
            row = [speed, altitude, 0.0, volts * series, power / volts * parallel]
            rows.append(
                [value + rng.normal(0, sigma) * noise for value, sigma in zip(row, FLIGHT_NOISE)]
            )
            charge += power / volts * STEP_S / 3600
            speed += rate * STEP_S
            altitude += climb * STEP_S
    return rows


def write_battery_flight(name, path):
    """Write one of the two flights as a CSV log (used once to make the examples)."""
    note = (
        "synthetic, not measured: made by battery_flight() in tests/test_flight_battery.py from the endurance chain with "
        f"a parasite drag area of {TRUE_AREA_M2} m2 and {TRUE_AVIONICS_W:g} W of avionics, on 4S3P cells like NASA RW3 "
        f"with {endurance.CELL_RESISTANCE_OHM} ohm each, with seeded noise"
    )
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(
            [
                "Time (s)",
                "True airspeed (m/s)",
                "Altitude (m)",
                "Roll (deg)",
                "Battery voltage (V)",
                "Battery current (A)",
                "Notes",
            ]
        )
        for i, row in enumerate(battery_flight(name)):
            writer.writerow(
                [
                    i * STEP_S,
                    *(f"{value:.{d}f}" for value, d in zip(row, FLIGHT_DECIMALS)),
                    "" if i else note,
                ]
            )


def log(name):
    return fp.read_log(measured_import.import_file(EXAMPLES / name))


def trace(time_s, voltage_v, current_a, name="flight.csv"):
    return fb.PackTrace(
        name, "a" * 64, *(np.asarray(values, float) for values in (time_s, voltage_v, current_a))
    )


def line_pack(
    seconds=1200, volts=(16.0, 14.0), ohm=0.1, amps=lambda t: 6 + 3 * np.sin(t / 40), noise=0.0
):
    """A pack whose voltage falls in a straight line with the charge drawn, and its trace."""
    t = np.arange(seconds + 1.0)
    current = np.broadcast_to(amps(t), t.shape)
    charge = fb._running(current, t)
    mean = charge[-1] / seconds
    curve = volts[0] + (volts[1] - volts[0]) * charge / charge[-1]
    return trace(
        t,
        curve - (current - mean) * ohm + np.random.default_rng(1).normal(0, 1, t.shape) * noise,
        current,
    )


def percent(value):
    text = _signed(value, 1)
    return f"{'0.0' if float(text.replace('−', '-')) == 0 else text} %"


class SampleTests(unittest.TestCase):
    def test_the_samples_are_the_synthetic_flights_and_say_so(self):
        for name in FLIGHTS:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / name
                write_battery_flight(name, path)
                self.assertEqual(
                    path.read_text(encoding="utf-8"), (EXAMPLES / name).read_text(encoding="utf-8")
                )
            with open(EXAMPLES / name, encoding="utf-8", newline="") as handle:
                self.assertTrue(
                    next(csv.DictReader(handle))["Notes"].startswith("synthetic, not measured:")
                )

    def test_the_first_flight_measures_the_battery_that_flew(self):
        battery = fb.measure(fb.trace_of(log(FIRST)), *CELLS)
        self.assertEqual(battery.pack, "4S3P")
        self.assertAlmostEqual(battery.resistance_ohm, endurance.CELL_RESISTANCE_OHM, delta=0.004)
        # The true curve at the flight's mean current, a few millivolts from the fit except where it bends at the start.
        true = endurance.reference_cell_curve()
        moved = (
            np.interp(battery.charge_ah, true.charge_ah, true.voltage_v)
            - (battery.current_a - true.current_a) * endurance.CELL_RESISTANCE_OHM
        )
        np.testing.assert_allclose(battery.voltage_v[1:], moved[1:], atol=0.008)
        drawn = sum(row[4] for row in battery_flight(FIRST, noise=False)) * STEP_S / 3600 / CELLS[1]
        self.assertAlmostEqual(battery.charge_ah[-1], drawn, delta=0.01)

    def test_it_predicts_how_long_the_second_flight_lasts(self):
        battery = fb.measure(fb.trace_of(log(FIRST)), *CELLS)
        second = log(SECOND)
        settings = Settings(avionics_power_w=TRUE_AVIONICS_W)
        entered = fp.check(second, CASE, settings)
        right = fp.check(second, replace(CASE, parasite_drag_area_m2=TRUE_AREA_M2), settings)
        checks = [
            fb.check_duration(fb.trace_of(second), battery, *CELLS, fp.chain_ratio(result.points))
            for result in (entered, right)
        ]
        for check in checks:
            self.assertGreater(check.share, 0.9)
            self.assertLess(abs(check.error_pct), 1.5)
        self.assertGreater(
            checks[0].chain_error_pct, 8
        )  # the assumed drag area is too small, so it lasts too long
        self.assertLess(abs(checks[1].chain_error_pct), 2.5)

    def test_the_guides_worked_example(self):
        battery = fb.measure(fb.trace_of(log(FIRST)), *CELLS)
        second, settings = log(SECOND), Settings(avionics_power_w=TRUE_AVIONICS_W)
        entered = fp.check(second, CASE, settings)
        fitted = fp.check(
            second,
            replace(CASE, parasite_drag_area_m2=round(entered.fitted_drag_area_m2, 4)),
            settings,
        )
        wrong, right = (
            fb.check_duration(fb.trace_of(second), battery, *CELLS, fp.chain_ratio(result.points))
            for result in (entered, fitted)
        )
        nasa, flown = (
            endurance.chain(case, 15.0).endurance_min
            for case in (CASE, replace(CASE, cell_profile=battery))
        )
        for text in (
            f"In {fb.spoken_time(battery.duration_s)} each cell gave {battery.charge_ah[-1]:.2f} Ah, from "
            f"{battery.voltage_v[0]:.2f} to {battery.voltage_v[-1]:.2f} V, with a resistance of "
            f"{1000 * battery.resistance_ohm:.0f} mΩ.",
            f"The endurance at 15.0 m/s falls from {nasa:.1f} to {flown:.1f} min",
            f"The battery was between {wrong.states_v[0]:.2f} and {wrong.states_v[1]:.2f} V per cell in both flights, and "
            f"the second one took {fb.spoken_time(wrong.measured_s)} from one to the other. The first flight's battery "
            f"gives {fb.spoken_time(wrong.predicted_s)} ({percent(wrong.error_pct)}) at the second flight's own power, "
            f"{wrong.power_w:.1f} W on average, but {fb.spoken_time(wrong.chain_s)} ({percent(wrong.chain_error_pct)}) at "
            f"the power that the chain predicts, {wrong.chain_power_w:.1f} W on average.",
            f"The chain now predicts {right.chain_power_w:.1f} W, and that gives {fb.spoken_time(right.chain_s)} "
            f"({percent(right.chain_error_pct)}).",
            f"the {wrong.chain_error_pct:.1f} % came from the drag area",
        ):
            with self.subTest(text):
                self.assertIn(text, GUIDE)

    def test_other_noise_gives_the_same_answer(self):
        flights = {name: np.array(battery_flight(name, noise=False)) for name in FLIGHTS}

        def flown(name, seed):
            rows = flights[name]
            if seed is not None:
                rows = rows + np.random.default_rng(seed).normal(0, FLIGHT_NOISE, rows.shape)
            return trace(np.arange(len(rows)) * STEP_S, rows[:, 3], rows[:, 4], name)

        def error(*seeds):
            battery = fb.measure(flown(FIRST, seeds[0]), *CELLS)
            return fb.check_duration(flown(SECOND, seeds[1]), battery, *CELLS).error_pct

        errors = [error(2 * i, 2 * i + 1) for i in range(40)]
        text = (
            f"drawn again {len(errors)} times, the first error is {percent(np.mean(errors))} on average, with a standard "
            f"deviation of {np.std(errors, ddof=1):.1f} %. Without noise it is {percent(error(None, None))}"
        )
        self.assertTrue(text in GUIDE, text)


class TraceTests(unittest.TestCase):
    def test_a_log_gives_its_own_charge_and_energy(self):
        flight = log(FIRST)
        found = fb.trace_of(flight)
        self.assertEqual((found.name, found.sha256), (FIRST, flight.source_sha256))
        known = np.isfinite(flight.power_w)
        self.assertEqual(len(found.time_s), known.sum())  # this flight has no idle ends
        self.assertAlmostEqual(found.energy_wh[-1], flight.power_w[known].sum() / 3600, delta=0.05)
        self.assertAlmostEqual(
            found.charge_ah[-1],
            (flight.power_w / flight.voltage_v)[known].sum() / 3600,
            delta=0.005,
        )

    def test_idle_time_before_and_after_the_flight_is_left_out(self):
        # Ten minutes on the ground at each end, with a noisy 2 W. The voltage recovers by 0.3 V after the landing.
        flight, ground = log(FIRST), np.arange(600.0)
        idle_w = 2 + np.random.default_rng(3).normal(0, 4, (2, 600))
        before, after = (
            flight.voltage_v[k] + 0.16 * flight.power_w[k] / flight.voltage_v[k] for k in (0, -1)
        )
        longer = replace(
            flight,
            power_w=np.concatenate((idle_w[0], flight.power_w, idle_w[1])),
            voltage_v=np.concatenate(
                (before + 0 * ground, flight.voltage_v, after + 0.3 * (1 - np.exp(-ground / 100)))
            ),
        )
        short, long = fb.trace_of(flight), fb.trace_of(longer)
        self.assertLessEqual(short.time_s[0] + 600 - long.time_s[0], fb.SMOOTH_S)
        self.assertLessEqual(long.duration_s - short.duration_s, 2 * fb.SMOOTH_S)
        self.assertAlmostEqual(
            fb.measure(long, *CELLS).resistance_ohm,
            fb.measure(short, *CELLS).resistance_ohm,
            delta=0.001,
        )

    def test_charge_that_counts_as_idle_is_named_when_it_is_more_than_a_little(self):
        # After the flight the battery gives 6 W, less than a tenth of a strong load: for 10 minutes, or for an hour. Then
        # it may be charged, which does not give back what was left out.
        flight = log(FIRST)
        alone = fb.measure(fb.trace_of(flight), *CELLS)
        for seconds, charged, named in ((600, 0, False), (3600, 0, True), (3600, 600, True)):
            volts = np.linspace(flight.voltage_v[-1], flight.voltage_v[-1] - 0.1, seconds)
            longer = replace(
                flight,
                power_w=np.concatenate(
                    (flight.power_w, np.full(seconds, 6.0), np.full(charged, -60.0))
                ),
                voltage_v=np.concatenate((flight.voltage_v, volts, np.full(charged, 16.0))),
            )
            battery = fb.measure(fb.trace_of(longer), *CELLS)
            with self.subTest(seconds=seconds, charged=charged):
                self.assertAlmostEqual(battery.duration_s, alone.duration_s, delta=fb.SMOOTH_S)
                more = (
                    f"Before or after that time each gave another {(6 / volts).sum() / 3600 / CELLS[1]:.2f} Ah at less "
                    f"than a tenth of the strong current. That counts as idle time and is left out."
                )
                self.assertEqual(more in battery.measured_text, named, battery.measured_text)
                self.assertIn(battery.measured_text, battery.note)

    def test_a_short_gap_is_bridged_and_a_long_one_is_refused(self):
        flight = log(FIRST)
        whole = fb.trace_of(flight).charge_ah[-1]
        for seconds in (10, 11):
            power = flight.power_w.copy()
            power[1000 : 1000 + seconds] = np.nan
            broken = replace(flight, power_w=power)
            if seconds == 10:
                self.assertAlmostEqual(fb.trace_of(broken).charge_ah[-1], whole, delta=0.01)
            else:
                with self.assertRaisesRegex(ValueError, "missing for 11 s after 1,000 s"):
                    fb.trace_of(broken)

    def test_a_simulators_battery_is_not_measured(self):
        flown = log("flight-battery-first.csv")
        self.assertGreater(fb.trace_of(flown).duration_s, 600)
        with self.assertRaisesRegex(
            ValueError,
            r"^It comes from PX4's simulator \(hardware PX4_SITL\), so no battery was measured in flight\.$",
        ):
            fb.trace_of(replace(flown, simulator="PX4's simulator (hardware PX4_SITL)"))

    def test_what_is_not_a_discharge_is_refused(self):
        t = np.arange(300.0)
        for volts, amps, reason in (
            (np.full(300, 15.0), np.full(300, -5.0), "Ah flowed back into it"),
            (np.full(300, 15.0), np.where(t < 30, -5.0, 5.0), "Ah flowed back into it"),
            (np.full(300, 15.0), np.zeros(300), "Ah flowed back into it"),
            (np.where(t < 3, 0.0, 15.0), np.full(300, 5.0), "not always positive"),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                trace(t, volts, amps)
        with self.assertRaisesRegex(ValueError, "less than 120 s"):
            trace(t[:120], np.full(120, 15.0), np.full(120, 5.0))
        trace(
            t, np.full(300, 15.0), np.where(t < 3, -0.1, 5.0)
        )  # the noise of a sensor near zero is no charging


class FitTests(unittest.TestCase):
    def test_a_known_pack_is_recovered(self):
        fit = line_pack().fit
        self.assertAlmostEqual(fit.resistance_ohm, 0.1, places=9)
        self.assertAlmostEqual(fit.current_a, 6.0, delta=0.2)
        np.testing.assert_allclose(
            fit.voltage_v, np.linspace(16, 14, len(fit.voltage_v)), atol=1e-9
        )
        self.assertLess(fit.rmse_v, 1e-9)
        self.assertEqual(len(fit.charge_ah), fb.MOST_PIECES + 1)

    def test_the_standard_error_covers_the_resistance(self):
        pack = line_pack(noise=0.02)
        self.assertLess(abs(pack.fit.resistance_ohm - 0.1), 3 * pack.fit.resistance_error_ohm)
        self.assertLess(pack.fit.resistance_error_ohm, 0.01)

    def test_noise_in_the_current_does_not_lower_the_resistance(self):
        # The slope against the noisy current itself would be 0.1 x 4.5 / (4.5 + 1) = 0.08 ohm.
        pack = line_pack(4800)
        noisy = trace(
            pack.time_s,
            pack.voltage_v,
            pack.current_a + np.random.default_rng(2).normal(0, 1, 4801),
        )
        self.assertAlmostEqual(noisy.fit.resistance_ohm, 0.1, delta=0.004)
        # A log's one-second cells are interpolated between samples up to MAX_GAP_S apart, and then share their noise.
        self.assertGreaterEqual(fb.APART_S, 2 * fp.MAX_GAP_S)

    def test_a_flight_that_does_not_show_the_battery_is_refused(self):
        for pack, reason in (
            (
                line_pack(amps=lambda t: 6.0),
                "does not show the battery's resistance",
            ),  # one constant current
            (
                line_pack(ohm=0.0, noise=0.02),
                "does not show the battery's resistance",
            ),  # no sag under load
            (line_pack(ohm=-0.1), "rose with its current"),
            (line_pack(volts=(15.0, 14.9), noise=0.02), "hardly fell"),
            (
                line_pack(ohm=1e-4, amps=lambda t: np.where(t > 1197, 5000.0, 1.0)),
                "too few samples",
            ),
        ):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                pack.fit

    def test_the_bundled_flight_without_a_real_battery_is_refused(self):
        # Its voltage falls in a straight line, whatever the current does.
        with self.assertRaisesRegex(ValueError, "does not show the battery's resistance"):
            fb.measure(fb.trace_of(log("flight-power.csv")), *CELLS)


class FlightBatteryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.battery = fb.measure(line_pack(), 4, 3)

    def test_a_cell_carries_its_share_of_the_pack(self):
        fit = line_pack().fit
        self.assertEqual(self.battery.pack, "4S3P")
        self.assertAlmostEqual(self.battery.resistance_ohm, fit.resistance_ohm * 3 / 4)
        self.assertAlmostEqual(self.battery.current_a, fit.current_a / 3)
        np.testing.assert_allclose(self.battery.charge_ah, fit.charge_ah / 3)
        np.testing.assert_allclose(self.battery.voltage_v, fit.voltage_v / 4)
        low, high = self.battery.current_range_a
        self.assertTrue(1.0 < low < 1.01 and 2.99 < high < 3.0)  # 3 to 9 A of the pack
        for values in (self.battery.charge_ah, self.battery.voltage_v):
            self.assertFalse(values.flags.writeable)

    def test_the_wrong_number_of_cells_in_series_is_refused(self):
        for series in (3, 6):
            with (
                self.subTest(series=series),
                self.assertRaisesRegex(ValueError, "Set Cells in series"),
            ):
                fb.measure(line_pack(), series, 3)

    def test_the_fingerprint_is_that_of_the_results(self):
        self.assertEqual(fb.measure(line_pack(), 4, 3).fingerprint, self.battery.fingerprint)
        for other in (fb.measure(line_pack(), 4, 4), fb.measure(line_pack(ohm=0.11), 4, 3)):
            self.assertNotEqual(other.fingerprint, self.battery.fingerprint)

    def test_a_discharge_gives_the_power_and_follows_the_charge(self):
        time, charge, volts, amps = self.battery.discharge(6.5)
        np.testing.assert_allclose(volts * amps, 6.5)
        np.testing.assert_allclose(
            volts,
            np.interp(charge, self.battery.charge_ah, self.battery.voltage_v)
            - (amps - self.battery.current_a) * self.battery.resistance_ohm,
        )
        self.assertEqual((time[0], charge[0]), (0.0, 0.0))
        self.assertAlmostEqual(charge[-1], self.battery.charge_ah[-1])
        self.assertAlmostEqual(time[-1], float(np.trapezoid(3600 / amps, charge)), delta=0.01)

    def test_currents_that_the_flight_did_not_have_are_refused(self):
        for power, shown in ((3.0, "0.7"), (14.0, "3.6")):
            with (
                self.subTest(power=power),
                self.assertRaisesRegex(ValueError, f"would draw {shown}.* outside the 1.00–3.00 A"),
            ):
                self.battery.discharge(power)
        with self.assertRaisesRegex(ValueError, "more than the battery of flight.csv can"):
            self.battery.discharge(60.0)

    def test_it_agrees_with_the_chains_own_battery(self):
        # NASA RW3's curve as if a flight had measured it, against endurance.py's discharge of that curve.
        curve = endurance.reference_cell_curve()
        battery = fb.FlightBattery(
            "cell",
            "0" * 64,
            (1, 1),
            7200.0,
            curve.charge_ah,
            curve.voltage_v,
            curve.current_a,
            endurance.CELL_RESISTANCE_OHM,
            (0.5, 4.0),
            0.0,
        )
        chain = endurance.constant_power_discharge(5.0, 1, 1)
        time, charge, *_ = battery.discharge(5.0)
        self.assertAlmostEqual(
            np.interp(chain.charge_ah[-1], charge, time), chain.endurance_s, delta=0.5
        )


class DurationTests(unittest.TestCase):
    def test_a_flight_predicts_itself(self):
        pack = line_pack(amps=lambda t: 6 + 0.5 * np.sin(t / 40))
        check = fb.check_duration(pack, fb.measure(pack, 4, 3), 4, 3)
        self.assertLess(abs(check.error_pct), 0.05)
        self.assertAlmostEqual(
            check.share, 1 - 1 / fb.MOST_PIECES, delta=0.002
        )  # half a piece off each end
        self.assertIsNone(check.chain_s)
        self.assertIsNone(check.chain_error_pct)

    def test_a_battery_with_less_charge_lasts_shorter(self):
        # The second battery falls between the same voltages within 90 % of the charge.
        steady = {"amps": lambda t: 6 + 0.5 * np.sin(t / 40)}
        long, short = line_pack(1200, **steady), line_pack(1080, **steady)
        self.assertAlmostEqual(
            fb.check_duration(long, fb.measure(short, 4, 3), 4, 3).error_pct, -10, delta=0.5
        )
        self.assertAlmostEqual(
            fb.check_duration(short, fb.measure(long, 4, 3), 4, 3).error_pct, 100 / 9, delta=0.5
        )

    def test_a_voltage_that_first_rises_counts_from_its_peak(self):
        # A cold battery's voltage rises while it warms up, even from below the voltage at the end. The second flight
        # takes off when the first had drawn a tenth.
        t = np.arange(3601.0)
        amps = 6 + 0.5 * np.sin(t / 40)
        drawn = fb._running(amps, t) / fb._running(amps, t)[-1]
        for rise_v in (0.1, 0.6, 2.4):
            volts = 16 - 2 * drawn - rise_v * np.exp(-drawn / 0.03) - (amps - 6) * 0.1
            later = drawn >= 0.1
            first, second = (
                trace(t, volts, amps, "first.csv"),
                trace(t[later], volts[later], amps[later], "second.csv"),
            )
            for flight, by in ((second, first), (first, second), (first, first)):
                with self.subTest(rise_v=rise_v, flight=flight.name, by=by.name):
                    check = fb.check_duration(flight, fb.measure(by, 4, 3), 4, 3)
                    self.assertLess(abs(check.error_pct), 1)
                    self.assertGreater(check.measured_s, 0.8 * 3240)
        self.assertRegex(
            fb.measure(first, 4, 3).measured_text,
            r"gave 2\.00 Ah, from 3\.4\d up to 3\.9\d and down to 3\.50 V at",
        )
        self.assertRegex(
            fb.measure(second, 4, 3).measured_text, r"gave 1\.80 Ah, from 3\.9\d to 3\.50 V at"
        )

    def test_a_landing_between_the_states_changes_nothing(self):
        # The same flight with the motor off for 15 minutes in the middle. At the mean power, the time would be wrong.
        pack, rest = line_pack(amps=lambda t: 6 + 2 * np.sin(t / 40)), np.zeros(900)
        battery = fb.measure(pack, 4, 3)
        idle_v = pack.voltage_v[600] + 0.1 * pack.current_a[600]
        landed = trace(
            np.arange(2101.0),
            np.insert(pack.voltage_v, 600, rest + idle_v),
            np.insert(pack.current_a, 600, rest),
        )
        whole, check = (fb.check_duration(flight, battery, 4, 3) for flight in (pack, landed))
        self.assertAlmostEqual(check.measured_s, whole.measured_s + 900, delta=3)
        self.assertLess(abs(check.error_pct), 0.1)

    def test_the_chains_power_gives_a_second_time(self):
        pack = line_pack(amps=lambda t: 6 + 2 * np.sin(t / 40))
        battery = fb.measure(pack, 4, 3)
        more = fb.check_duration(pack, battery, 4, 3, 1.1)
        self.assertAlmostEqual(more.chain_power_w, 1.1 * more.power_w)
        self.assertAlmostEqual(more.chain_s / more.predicted_s, 1 / 1.1, delta=0.005)
        refused = fb.check_duration(pack, battery, 4, 3, 2.0)
        self.assertIsNone(refused.chain_s)
        self.assertIn("outside the", refused.chain_refusal)
        self.assertLess(abs(refused.error_pct), 0.5)

    def test_the_chains_ratio_leaves_out_airspeeds_without_a_prediction(self):
        windows = fp.check(log(SECOND), CASE).points[0].windows

        def point(measured, predicted, count):
            return fp.SpeedPoint(windows[:1] * count, 15.0, 100.0, 0.0, 15.0, measured, predicted)

        points = [point(100.0, 90.0, 3), point(200.0, 260.0, 1), point(500.0, None, 5)]
        self.assertAlmostEqual(fp.chain_ratio(points), (3 * 90 + 260) / (3 * 100 + 200))
        self.assertIsNone(fp.chain_ratio(points[2:]))

    def test_flights_without_a_common_charge_are_refused(self):
        full, empty = line_pack(volts=(16.4, 15.4)), line_pack(volts=(14.5, 13.0))
        with self.assertRaisesRegex(
            ValueError, "too little of the battery's charge in common.*from 4.09 to 3.86 V in"
        ):
            fb.check_duration(full, fb.measure(empty, 4, 3), 4, 3)

    def test_the_export_columns(self):
        pack = line_pack(amps=lambda t: 6 + 2 * np.sin(t / 40))
        battery = fb.measure(pack, 4, 3)
        columns = fb.duration_columns(fb.check_duration(pack, battery, 4, 3, 1.1))
        self.assertEqual(columns["duration_battery"], "flight.csv (4S3P)")
        self.assertEqual(columns["duration_battery_fingerprint"], battery.fingerprint)
        self.assertEqual(
            fb.duration_columns(fb.check_duration(pack, battery, 4, 4))["duration_pack"], "4S4P"
        )
        self.assertAlmostEqual(
            columns["duration_error_pct"],
            100 * columns["duration_predicted_s"] / columns["duration_measured_s"] - 100,
        )
        result = fp.check(log(SECOND), CASE)
        plain, longer = (
            list(csv.DictReader(io.StringIO(fp.check_csv(result, checks))))
            for checks in ((), (fb.check_duration(pack, battery, 4, 3),))
        )
        self.assertEqual([*plain[0], *columns], list(longer[0]))
        self.assertEqual({row["duration_battery"] for row in longer}, {"flight.csv (4S3P)"})


class ChainTests(unittest.TestCase):
    """The endurance chain on a battery measured in flight."""

    @classmethod
    def setUpClass(cls):
        cls.battery = fb.measure(fb.trace_of(log(FIRST)), *CELLS)
        cls.case = replace(CASE, cell_profile=cls.battery)

    def test_the_endurance_ends_where_the_flight_did(self):
        chain = endurance.chain(self.case, 15.0)
        time, charge, volts, amps = self.battery.discharge(chain.value("Pack power") / 12)
        self.assertAlmostEqual(chain.endurance_min, time[-1] / 60)
        self.assertAlmostEqual(chain.value("Cell current at cutoff"), amps[-1])
        self.assertAlmostEqual(
            chain.value("Controller duty at cutoff"),
            chain.value("Motor voltage") / (4 * volts.min()),
        )
        heat = 12 * amps[-1] ** 2 * self.battery.resistance_ohm + chain.value("Controller loss")
        self.assertAlmostEqual(chain.value("Bay heat at cutoff"), heat)
        self.assertIn(
            f"The endurance is the time from where the flight in {FIRST} began to where it ended, here at "
            f"{volts.min():.2f} V per cell under load. A full battery may last longer.",
            " ".join(chain.warnings),
        )
        self.assertIn("so a full battery may last longer", self.battery.note)
        self.assertIn("until each cell has given the 1.55 Ah", chain.step("Endurance").source)
        self.assertNotIn("cutoff", " ".join(step.source for step in chain.steps))
        # The flight drew most of what NASA RW3 gives to its cutoff, at the same power.
        self.assertTrue(
            0.75 < chain.endurance_min / endurance.chain(CASE, 15.0).endurance_min < 0.9
        )

    def test_airspeeds_beyond_the_flights_currents_are_refused(self):
        result = endurance.sweep(self.case)
        fast = [point for point in result.points if not point.chain and not point.outside]
        self.assertIn("outside the 0.88–3.60 A of the flight that measured them", fast[0].refusal)
        self.assertIn(f"more than the battery of {FIRST} can", fast[-1].refusal)
        self.assertIsNotNone(result.best_endurance_speed_m_s)

    def test_the_motor_must_have_enough_voltage_at_the_end(self):
        with self.assertRaisesRegex(
            endurance.Refused, "the pack holds at the end of the discharge"
        ):
            endurance.chain(replace(self.case, motor_kv_rpm_per_v=320.0), 15.0)

    def test_the_export_names_the_flight(self):
        columns = endurance.case_columns(self.case)
        self.assertEqual(
            (columns["battery_run"], columns["battery_flight_pack"]), (f"{FIRST} (4S3P)", "4S3P")
        )
        self.assertEqual(columns["battery_data_sha256"], log(FIRST).source_sha256)
        self.assertEqual(columns["cell_resistance_ohm"], self.battery.resistance_ohm)
        self.assertEqual(columns["cutoff_v"], "")
        battery = self.battery
        expected = {
            "battery_min_current_a": battery.current_range_a[0],
            "max_cell_current_a": battery.current_range_a[1],
            "battery_flight_version": fb.BATTERY_VERSION,
            "battery_flight_fingerprint": battery.fingerprint,
            "battery_flight_duration_s": battery.duration_s,
            "battery_flight_charge_ah": battery.charge_ah[-1],
            "battery_flight_current_a": battery.current_a,
            "battery_flight_start_v": battery.voltage_v[0],
            "battery_flight_end_v": battery.voltage_v[-1],
            "battery_flight_voltage_rmse_mv": 1000 * battery.rmse_v,
        }
        self.assertEqual({name: columns[name] for name in expected}, expected)
        self.assertEqual(
            {name for name in columns if name.startswith("battery_flight_")} - set(expected),
            {"battery_flight_pack"},
        )
        self.assertNotIn("battery_fit_version", columns)
        header = endurance.sweep_csv(self.case, endurance.sweep(self.case, (15.0,))).splitlines()[0]
        self.assertIn("battery_flight_fingerprint", header)

    def test_a_design_sweep_can_use_it(self):
        swept = design_sweep.sweep(
            self.case,
            "area_m2",
            (0.6, 0.7),
            "parallel_cells",
            (3, 4),
            airspeed="chain",
            speed_m_s=16.0,
        )
        self.assertEqual([design.refusal for design in swept.designs], [""] * 4)
        lasting = [design.chain.endurance_min for design in swept.designs]
        self.assertGreater(lasting[1], lasting[0])  # four cells in parallel against three


class NightTests(unittest.TestCase):
    """AtlantikSolar's three nights: each is predicted from the battery that another one measured."""

    @classmethod
    def setUpClass(cls):
        cls.flight = mf.flight("atlantiksolar-nights")
        cls.traces = {night.number: night.trace for night in cls.flight.nights}

    def test_every_night_is_one_discharge_of_510_minutes(self):
        for number, trace_ in self.traces.items():
            self.assertEqual((len(trace_.time_s), trace_.duration_s), (510, 509 * 60))
            self.assertEqual(trace_.time_s[0], 44_610 + 86_400 * (number - 1))
            battery = fb.measure(trace_, 6, 10)
            self.assertAlmostEqual(battery.resistance_ohm, 0.225, delta=0.003)
            row = (
                f"| {number} | {trace_.charge_ah[-1]:.2f} Ah | {battery.voltage_v[0]:.2f} to "
                f"{battery.voltage_v[-1]:.2f} V at {battery.current_a:.3f} A | {1000 * battery.resistance_ohm:.0f} mΩ | "
                f"{1000 * battery.rmse_v:.1f} mV |"
            )
            self.assertTrue(row in GUIDE, row)

    def test_each_battery_gives_the_other_nights_durations(self):
        for on, trace_ in self.traces.items():
            for by in self.traces:
                if on == by:
                    continue
                check = fb.check_duration(trace_, fb.measure(self.traces[by], 6, 10), 6, 10)
                with self.subTest(night=on, battery=by):
                    self.assertLess(abs(check.error_pct), 0.4)
                    row = (
                        f"| {on} | {by} | {check.states_v[0]:.2f} to {check.states_v[1]:.2f} V | "
                        f"{check.measured_s / 3600:.2f} h | {check.predicted_s / 3600:.2f} h | "
                        f"{percent(check.error_pct)} |"
                    )
                    self.assertTrue(row in GUIDE, row)

    def test_the_chains_durations(self):
        errors = {"published": [], "atlantiksolar-curve": []}
        for night, point in zip(self.flight.nights, mf.result(self.flight.key).points, strict=True):
            for drag, found in errors.items():
                found.append(mf.duration_errors(night.number, drag)["chain_duration_error_percent"])
            row = (
                f"| {night.number} | {point.airspeed_m_s:.2f} m/s | {point.measured_power_w:.1f} W | "
                f"{point.predicted_power_w:.1f} W, {percent(point.error_pct)} | {percent(errors['published'][-1])} | "
                f"{percent(errors['atlantiksolar-curve'][-1])} |"
            )
            self.assertTrue(row in GUIDE, row)
        published, fitted = (
            f"{-max(found):.0f} to {-min(found):.0f} %" for found in errors.values()
        )
        text = f"At the power that the chain predicts, that time is {published} too short, or {fitted} with the drag area"
        self.assertTrue(text in GUIDE, text)
        for name in (
            "CHANGELOG.md",
            "docs/endurance.md",
            "docs/model-evidence.md",
            "docs/next-steps.md",
            "docs/roadmap.md",
        ):
            self.assertIn(f"{published} too short", (ROOT / name).read_text(encoding="utf-8"), name)

    def test_the_first_night_had_rising_air(self):
        with open(mf.DATA / "atlantiksolar-nights.csv", encoding="utf-8", newline="") as handle:
            rows = np.array(
                [[float(value) for value in row] for row in list(csv.reader(handle))[1:]]
            )
        stopped = []
        for number in (1, 2, 3):
            _, _, volts, amps, _, altitude = rows[rows[:, 0] == number].T
            idle = volts * amps < 8
            stopped.append(int(idle.sum()))
            if number == 1:
                self.assertIn(
                    f"sank by only {-np.gradient(altitude, 60)[idle].mean():.2f} m/s on average",
                    GUIDE,
                )
        self.assertEqual(stopped, [49, 0, 9])


if __name__ == "__main__":
    unittest.main()
