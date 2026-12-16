import csv
import os
import re
import tempfile
import time
import unittest
from dataclasses import fields, replace
from math import cos, radians, sqrt
from pathlib import Path
from unittest.mock import patch

import numpy as np

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from aerostudio import endurance, measured_import, polar_import, reconciliation
from aerostudio import flight_power as fp
from aerostudio.aero_lab import G, WingCase, atmosphere
from aerostudio.endurance import EnduranceCase, Refused, chain
from aerostudio.flight_power import Settings, check, check_csv, read_log, steady_windows
from aerostudio.measured_data import Dataset, Signal
from tests.test_endurance import XFOIL_SAMPLE, stand_fit
from tests.test_flight_logs import add, bat, data, dataflash, df, flags, fmt, gps, quaternion, ulog

ROOT = Path(__file__).resolve().parents[1]
FLIGHT_SAMPLE = ROOT / "examples" / "measured" / "flight-power.csv"
# The aircraft every test and the sample name themselves, whatever propeller the card starts with.
CASE = EnduranceCase(propeller=None, propeller_diameter_m=0.30)
# The synthetic flight's true values and noise (docs/flight-power.md).
TRUE_AREA_M2 = 0.0085
TRUE_AVIONICS_W = 5.0
FLIGHT_SPEEDS_M_S = (13.0, 16.0, 19.0, 22.0)
FLIGHT_STRETCHES = ((45, 0.0, 0.08), (14, 30.0, 0.0), (45, 0.0, -0.08))  # at each airspeed: s, bank deg, climb m/s
FLIGHT_CHANGE_S = 8
FLIGHT_VOLTS = (16.3, 14.9)
FLIGHT_NOISE = (0.15, 0.3, 1.0, 0.02, 0.12)  # standard deviations: m/s, m, deg, V, A
FLIGHT_DECIMALS = (2, 2, 1, 3, 3)            # as the file prints them
FLIGHT_SEED = 613
# The sample's results with 5 W of avionics, as the module's first version gave them.
PINNED_STARTS = [[0, 20, 59, 79], [107, 127, 171, 191], [220, 240, 283, 303], [333, 353, 395, 415]]
# At each airspeed: m/s, then the measured, predicted, fitted and withheld power in W.
PINNED_POINTS = ((12.973, 64.465, 59.671, 64.949, 64.965), (15.946, 88.298, 79.556, 88.561, 88.589),
                 (18.964, 125.465, 110.980, 125.586, 125.627), (21.992, 182.049, 159.053, 181.756, 181.285))
PINNED_STATISTICS = (-12.7541, 14.4742, 0.3174, 0.4857)  # W: bias, RMSE, fitted RMSE, withheld RMSE
PINNED_AREA_M2 = 0.008583


def true_power_w(speed, altitude, climb=0.0, acceleration=0.0, bank_deg=0.0, area=TRUE_AREA_M2,
                 avionics=TRUE_AVIONICS_W):
    """Battery power of the synthetic aircraft, from endurance.py alone: in a turn the wing lifts m g / cos(bank)."""
    wing = WingCase(altitude_m=altitude, mass_kg=CASE.wing.mass_kg / cos(radians(bank_deg)))
    d = endurance.drag(wing, speed, area)
    thrust = d.total_drag_n + CASE.wing.mass_kg * (G * climb / speed + acceleration)
    prop = endurance.propeller_point(endurance.GENERIC_PROPELLER, thrust, speed, CASE.propeller_diameter_m,
                                     d.density_kg_m3)
    motor = endurance.motor_point(prop.torque_n_m, prop.speed_rpm, 700.0, 0.6, 0.10)
    return motor.input_power_w / 0.95 + avionics


def flight_sample(seed=None):
    """The synthetic flight's true airspeed (m/s), altitude (m), roll (deg), battery voltage (V) and current (A).

    One row per second. Each of FLIGHT_SPEEDS_M_S is flown for 45 s in a slow climb, a 14 s turn at 30 deg of bank and
    45 s in a slow sink, with 8 s at a constant acceleration between airspeeds. The current is true_power_w() over the
    voltage. With a seed, NumPy's default_rng(seed) adds FLIGHT_NOISE. examples/measured/flight-power.csv holds
    flight_sample(FLIGHT_SEED), rounded to FLIGHT_DECIMALS.
    """
    states = []  # each second: airspeed, acceleration, bank, climb
    for i, speed in enumerate(FLIGHT_SPEEDS_M_S):
        if i:
            before = FLIGHT_SPEEDS_M_S[i - 1]
            rate = (speed - before) / FLIGHT_CHANGE_S
            states += [(before + rate * second, rate, 0.0, 0.0) for second in range(FLIGHT_CHANGE_S)]
        states += [(speed, 0.0, bank, climb) for seconds, bank, climb in FLIGHT_STRETCHES for _ in range(seconds)]
    rng = None if seed is None else np.random.default_rng(seed)
    rows, altitude = [], 120.0
    for second, (speed, acceleration, bank, climb) in enumerate(states):
        volts = FLIGHT_VOLTS[0] + (FLIGHT_VOLTS[1] - FLIGHT_VOLTS[0]) * second / (len(states) - 1)
        row = [speed, altitude, bank, volts, true_power_w(speed, altitude, climb, acceleration, bank) / volts]
        if rng is not None:
            row = [value + rng.normal(0, sigma) for value, sigma in zip(row, FLIGHT_NOISE)]
        rows.append(row)
        altitude += climb
    return rows


def write_flight_sample(path):
    """Write the synthetic flight as a CSV log (used once to make the example)."""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["Time (s)", "True airspeed (m/s)", "Altitude (m)", "Roll (deg)", "Battery voltage (V)",
                         "Battery current (A)", "Notes"])
        for second, row in enumerate(flight_sample(FLIGHT_SEED)):
            note = ("synthetic, not measured: made by flight_sample() in tests/test_flight_power.py from the endurance "
                    "chain with a parasite drag area of 0.0085 m2, 5 W of avionics, the default 3.5 kg wing and motor "
                    "and the generic propeller at 0.30 m, with seeded noise" if second == 0 else "")
            writer.writerow([f"{second:.1f}", *(f"{value:.{d}f}" for value, d in zip(row, FLIGHT_DECIMALS)), note])


def dataset(times, *columns, name="flight.csv"):
    """A measured_data.Dataset with one signal per (name, unit, values) or (name, unit, values, kind, times)."""
    signals = []
    for column, unit, values, *rest in columns:
        kind, own = rest[0] if rest else "measured", rest[1] if len(rest) > 1 else times
        values = np.broadcast_to(values, len(own)).tolist()
        signals.append(Signal(column, unit, kind, tuple(float(t) for t in own), tuple(float(v) for v in values),
                              column, "Derived." if kind == "estimated" else ""))
    return Dataset(name, "0" * 64, "csv", 1, tuple(signals))


def flight(seconds=41, airspeed=15.0, altitude=120.0, roll=0.0, volts=16.0, amps=6.0):
    """A 1 Hz log, steady unless a column says otherwise; roll None leaves the roll signal out."""
    columns = [("True airspeed", "m/s", airspeed), ("Altitude", "m", altitude), ("Roll", "deg", roll),
               ("Battery voltage", "V", volts), ("Battery current", "A", amps)]
    return read_log(dataset(np.arange(seconds), *(c for c in columns if c[2] is not None)))


def flown_at(speeds, area=TRUE_AREA_M2, volts=16.0, scale=1.0, seconds=40):
    """Noise-free level flight at 120 m at each airspeed in turn, changed in an instant, with the power that the drag
    area gives, times scale. Below 12 m/s, where endurance.py has no wing data, the power is 100 W."""
    speed = np.repeat(speeds, seconds)
    power = np.repeat([true_power_w(v, 120.0, area=area, avionics=0.0) if v >= 12 else 100.0 for v in speeds], seconds)
    power *= scale
    return flight(len(speed) + 1, np.append(speed, speed[-1]), volts=volts, amps=np.append(power, power[-1]) / volts)


def sample_log():
    return read_log(measured_import.import_file(FLIGHT_SAMPLE))


class SignalTests(unittest.TestCase):
    T = np.arange(41)
    ALTITUDE, VOLTS, AMPS = ("Altitude", "m", 120.0), ("Battery voltage", "V", 16.0), ("Battery current", "A", 6.0)
    SPEED = ("True airspeed", "m/s", 15.0)

    def refusal(self, *columns):
        with self.assertRaises(ValueError) as caught:
            read_log(dataset(self.T, *columns))
        return str(caught.exception)

    def test_airspeeds_are_offered_measured_first_then_true_first(self):
        log = dataset(self.T, ("airspeed_estimate_m_s", "m/s", 15.0, "estimated"), ("Ground speed", "m/s", 15.0),
                      ("true_airspeed_estimate_m_s", "m/s", 15.0, "estimated"),
                      ("Airspeed setpoint", "m/s", 15.0, "commanded"),
                      ("Untrue airspeed", "m/s", 15.0), ("Datastore airspeed", "m/s", 15.0),  # "true", "tas" in words
                      ("airspeed_m_s_instance_1", "m/s", 15.0),
                      ("TAS airspeed", "m/s", 15.0), self.ALTITUDE, self.VOLTS, self.AMPS)
        choices = fp.airspeed_choices(log)
        self.assertEqual([(choice.name, choice.true) for choice in choices], [
            ("TAS airspeed", True), ("Untrue airspeed", False), ("Datastore airspeed", False),
            ("airspeed_m_s_instance_1", False), ("true_airspeed_estimate_m_s", True),
            ("airspeed_estimate_m_s", False)])
        self.assertEqual(choices[4].label, "true_airspeed_estimate_m_s (estimated, true)")
        self.assertEqual(read_log(log).airspeed_choice, choices[0])
        self.assertEqual(read_log(log, "airspeed_estimate_m_s").airspeed_choice, choices[5])
        with self.assertRaisesRegex(ValueError, "no airspeed called 'Ground speed'. Choose one of TAS airspeed, "):
            read_log(log, "Ground speed")

    def test_each_missing_quantity_is_named_with_an_example_header(self):
        every = {"airspeed": self.SPEED, "altitude": self.ALTITUDE, "battery voltage": self.VOLTS,
                 "battery current": self.AMPS}
        headers = ("True airspeed (m/s)", "Altitude (m)", "Battery voltage (V)", "Battery current (A)")
        for (quantity, _), header in zip(every.items(), headers):
            text = self.refusal(*(column for what, column in every.items() if what != quantity))
            self.assertRegex(text, f"has no (measured )?{quantity}")
            self.assertIn(header, text)

    def test_the_battery_and_the_altitude_are_chosen_by_rule_or_refused_with_the_list(self):
        def names(*columns):
            return {what: name for what, name, _ in read_log(dataset(self.T, *columns)).signals}

        one = names(self.SPEED, ("Height above ground", "m", 5.0), ("Altitude GPS", "m", 120.0),
                    ("U", "V", 16.0), ("I", "A", 6.0))
        self.assertEqual((one["altitude"], one["battery voltage"], one["battery current"]), ("Altitude GPS", "U", "I"))
        several = names(self.SPEED, ("Altitude GPS", "m", 120.0), ("Baro altitude", "m", 120.0),
                        ("Servo rail", "V", 5.0), ("Pack", "V", 16.0), ("Servo", "A", 1.0), ("Battery", "A", 6.0),
                        ("battery_voltage_v_instance_1", "V", 12.0))
        self.assertEqual((several["altitude"], several["battery voltage"], several["battery current"]),
                         ("Baro altitude", "Pack", "Battery"))
        exact = names(self.SPEED, ("altitude_m", "m", 120.0), ("Baro altitude", "m", 120.0), ("Pack", "V", 5.0),
                      ("battery_voltage_v", "V", 16.0), ("battery_current_a", "A", 6.0), ("Battery two", "A", 1.0))
        self.assertEqual((exact["altitude"], exact["battery voltage"], exact["battery current"]),
                         ("altitude_m", "battery_voltage_v", "battery_current_a"))
        self.assertIn("2 signals that could be the battery voltage: Left, Right.",
                      self.refusal(self.SPEED, self.ALTITUDE, ("Left", "V", 16.0), ("Right", "V", 16.0), self.AMPS))
        self.assertIn("could be the battery current: Pack one, Pack two.",
                      self.refusal(self.SPEED, self.ALTITUDE, self.VOLTS, ("Pack one", "A", 6.0),
                                   ("Pack two", "A", 6.0)))
        self.assertIn("could be the altitude: Altitude GPS, Altitude laser.",
                      self.refusal(self.SPEED, ("Altitude GPS", "m", 1.0), ("Altitude laser", "m", 1.0),
                                   self.VOLTS, self.AMPS))

    def test_a_second_battery_is_warned_about_unless_it_reads_zero(self):
        def warnings(volts, amps):
            return read_log(dataset(
                self.T, self.SPEED, self.ALTITUDE, ("Roll", "deg", 0.0), ("battery_voltage_v", "V", 16.0),
                ("battery_current_a", "A", 3.0), ("battery_voltage_v_instance_1", "V", volts),
                ("battery_current_a_instance_1", "A", amps), ("airspeed_m_s_instance_1", "m/s", 15.0))).warnings

        warning, = warnings(16.0, 3.0)
        self.assertIn("second battery or battery sensor (battery_voltage_v_instance_1, battery_current_a_instance_1)",
                      warning)
        self.assertIn("measured power is battery_voltage_v x battery_current_a only", warning)
        self.assertEqual(warnings(0.0, 0.0), ())  # a monitor with nothing connected

    def test_roll_is_optional_and_a_commanded_roll_is_not_used(self):
        base = (self.SPEED, self.ALTITUDE, self.VOLTS, self.AMPS)
        log = read_log(dataset(self.T, *base, ("Bank angle", "deg", 3.0)))
        self.assertEqual((log.signals[-1], log.roll_deg[0]), (("roll", "Bank angle", "measured"), 3.0))
        self.assertEqual(log.warnings, ())
        without = read_log(dataset(self.T, *base, ("Roll setpoint", "deg", 30.0, "commanded")))
        self.assertIsNone(without.roll_deg)
        self.assertIn("no roll signal, so turns are not excluded", without.warnings[0])
        two = read_log(dataset(self.T, *base, ("Roll A", "deg", 0.0), ("Roll B", "deg", 0.0)))
        self.assertIn("more than one roll signal (Roll A, Roll B), so turns are not excluded", two.warnings[0])

    def test_the_current_is_interpolated_to_the_voltages_times_but_not_across_a_dropout(self):
        volts = Signal("V", "V", "measured", (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 9.0, 10.0), (10.0,) * 8, "V")
        amps = Signal("A", "A", "measured", (0.5, 1.5, 2.5, 4.0, 8.0, 9.5), (1.0, 3.0, 5.0, 8.0, 8.0, 2.0), "A")
        times, power = fp.battery_power(volts, amps)
        self.assertEqual(times.tolist(), [1.0, 2.0, 3.0, 4.0, 9.0])  # 5 s lies in the 4 s between current samples
        np.testing.assert_allclose(power, [20.0, 40.0, 60.0, 80.0, 40.0], rtol=1e-12)
        same = Signal("A", "A", "measured", volts.times_s, tuple(range(8)), "A")
        self.assertEqual(fp.battery_power(volts, same)[1].tolist(), [10.0 * i for i in range(8)])
        # Exactly 3 s between current samples is no dropout, although 4.4 - 1.4 is above 3 in floating point.
        volts = Signal("V", "V", "measured", (1.4, 2.0, 4.0), (10.0,) * 3, "V")
        amps = Signal("A", "A", "measured", (1.4, 4.4), (1.0, 4.0), "A")
        self.assertGreater(4.4 - 1.4, 3)
        times, power = fp.battery_power(volts, amps)
        self.assertEqual(times.tolist(), [1.4, 2.0, 4.0])
        np.testing.assert_allclose(power, [10.0, 16.0, 36.0], rtol=1e-12)

    def test_a_cell_is_the_mean_of_its_second_and_a_short_gap_is_interpolated_at_its_centre(self):
        times = np.array([0.2, 1.0, 1.5, 1.9, 4.5, 7.9, 8.1])
        cells = fp.one_second_cells(times, 10 * times, 1, 8)
        np.testing.assert_allclose(cells[[0, 1, 2, 3, 6, 7]], [10 * 4.4 / 3, 25, 35, 45, 79, 81], rtol=1e-12)
        self.assertTrue(np.isnan(cells[[4, 5]]).all())  # 4.5 to 7.9 s is 3.4 s
        self.assertEqual(fp.one_second_cells(np.array([0.1, 3.1]), np.array([0.0, 3.0]), 0, 3)[1:].round(9).tolist(),
                         [1.4, 2.4])  # exactly 3 s apart, centres at 1.5 and 2.5 s
        self.assertEqual(fp.one_second_cells(np.array([1.4, 4.4]), np.array([14.0, 44.0]), 1, 3)[1:].round(9).tolist(),
                         [25.0, 35.0])  # 4.4 - 1.4 is above 3 only in floating point

    def test_the_cells_cover_the_whole_seconds_that_every_signal_covers(self):
        log = read_log(dataset(self.T, self.SPEED, ("Altitude", "m", 120.0, "measured", np.arange(2.3, 39)),
                               self.VOLTS, self.AMPS))
        self.assertEqual((log.start_s, log.duration_s), (3, 35))  # 3 s to the floor of 38.3 s
        apart = ("Altitude", "m", 120.0, "measured", np.arange(50, 60))
        self.assertIn("do not overlap for a whole second: airspeed 0.0 to 40.0 s; altitude 50.0 to 59.0 s",
                      self.refusal(self.SPEED, apart, self.VOLTS, self.AMPS))
        with self.assertRaisesRegex(ValueError, "overlap for 15 s, less than one window of 20 s"):
            steady_windows(flight(16))
        with self.assertRaisesRegex(ValueError, "seven days"):
            read_log(dataset((0, 1e9), self.SPEED, self.ALTITUDE, self.VOLTS, self.AMPS))

    def test_indicated_airspeed_becomes_true_at_altitude(self):
        # By hand at 1,500 m: T/T0 = 278.40/288.15 = 0.966164, rho/rho0 = 0.966164^4.25588 = 0.86373 and
        # sqrt(1/0.86373) = 1.07600, so 15 m/s indicated is 16.140 m/s true.
        def airspeed(altitude, name="Indicated airspeed"):
            log = read_log(dataset(self.T, (name, "m/s", 15.0), ("Altitude", "m", altitude), self.VOLTS, self.AMPS))
            return log.airspeed_m_s[0], any("converted to true airspeed with the standard" in w for w in log.warnings)

        value, warned = airspeed(1500.0)
        self.assertAlmostEqual(value, 16.140, places=3)
        self.assertTrue(warned)
        self.assertEqual(airspeed(-50.0), (15.0, True))  # below 0 m counts as 0 m
        self.assertEqual(airspeed(1500.0, "True airspeed"), (15.0, False))

    def test_an_indicated_airspeed_above_the_atmosphere_model_is_left_out_with_that_reason(self):
        def log(altitude, name="Airspeed"):
            return read_log(dataset(self.T, (name, "m/s", 15.0), ("Altitude", "m", altitude), ("Roll", "deg", 0.0),
                                    self.VOLTS, self.AMPS))

        high = log(12_000.0)
        self.assertTrue(np.isnan(high.airspeed_m_s).all())
        self.assertIn("above 11,000 m for 40 s of 40 s", high.warnings[1])
        with self.assertRaises(ValueError) as caught:
            check(high, CASE)
        self.assertRegex(str(caught.exception), "excluded by an altitude above 11,000 m, .* an indicated airspeed "
                                                "cannot be converted: 21 of 21. Check that the altitude is in metres.")
        self.assertNotIn("missing samples", str(caught.exception))
        self.assertEqual(len(log(11_000.0).warnings), 1)  # the conversion only
        partly = log(np.where(self.T < 10, 12_000.0, 120.0))
        self.assertIn("above 11,000 m for 10 s of 40 s", partly.warnings[1])
        self.assertEqual([window.start_s for window in steady_windows(partly)], [10])
        true = log(12_000.0, "True airspeed")  # needs no conversion: the point itself is refused
        self.assertEqual(true.warnings, ())
        self.assertIn("above the 11,000 m", check(true, CASE).points[0].refusal)

    def test_dataflash_and_ulog_files_give_the_numbers_put_in(self):
        seconds = range(1, 43)
        speeds = [14.0 + 0.5 * (t % 2) for t in seconds]
        volts, amps = [16.0 - t / 64 for t in seconds], [5.0 + t / 32 for t in seconds]  # exact in single precision
        factor = sqrt(atmosphere(0).density_kg_m3 / atmosphere(102.5).density_kg_m3)
        dataflash_log = dataflash(10, 11, 12, 13) + b"".join(
            gps(t * 1_000_000, 0, 3, 45.0, 10.0) + bat(t * 1_000_000, u, i, 50)
            + df(12, "QccccCC", t * 1_000_000, 0, 400, 0, 0, 9000, 9000)
            + df(13, "QBff", t * 1_000_000, 0, v, 120.0) for t, v, u, i in zip(seconds, speeds, volts, amps))
        ulog_log = ulog(
            flags(),
            fmt("vehicle_gps_position:uint64_t timestamp;int32_t lat;int32_t lon;int32_t alt;uint8_t fix_type;"),
            fmt("vehicle_attitude:uint64_t timestamp;float[4] q;"),
            fmt("airspeed:uint64_t timestamp;float indicated_airspeed_m_s;float true_airspeed_m_s;"),
            fmt("airspeed_validated:uint64_t timestamp;float indicated_airspeed_m_s;float true_airspeed_m_s;"),
            fmt("battery_status:uint64_t timestamp;float voltage_v;float current_a;"),
            *(add(0, i, topic) for i, topic in enumerate(("vehicle_gps_position", "vehicle_attitude", "airspeed",
                                                          "airspeed_validated", "battery_status"))),
            *(part for t, v, u, i in zip(seconds, speeds, volts, amps) for part in (
                data(0, "QiiiB", (t + 5) * 1_000_000, 450_000_000, 100_000_000, 102_500, 3),
                data(1, "Q4f", (t + 5) * 1_000_000, *quaternion(4, 0, 90)),
                data(2, "Qff", (t + 5) * 1_000_000, v, 99.0), data(3, "Qff", (t + 5) * 1_000_000, v, v + 1),
                data(4, "Qff", (t + 5) * 1_000_000, u, i))))
        with tempfile.TemporaryDirectory() as folder:
            logs = []
            for name, raw in (("flight.bin", dataflash_log), ("flight.ulg", ulog_log)):
                path = Path(folder) / name
                path.write_bytes(raw)
                logs.append(measured_import.import_file(path))
        for imported in logs:
            log = read_log(imported)
            self.assertEqual((log.airspeed_choice.name, log.duration_s), ("airspeed_m_s", 41))
            np.testing.assert_allclose(log.airspeed_m_s, np.array(speeds[:41]) * factor, rtol=1e-12)
            np.testing.assert_allclose(log.power_w, np.multiply(volts, amps)[:41], rtol=1e-12)
            np.testing.assert_allclose(log.roll_deg, 4.0, atol=1e-5)
            self.assertEqual(len(steady_windows(log)), 2)
        estimated = read_log(logs[1], "true_airspeed_estimate_m_s")
        np.testing.assert_allclose(estimated.airspeed_m_s, np.array(speeds[:41]) + 1, rtol=1e-12)
        self.assertEqual(len(estimated.warnings), 1)
        self.assertIn("autopilot estimate", estimated.warnings[0])


class WindowTests(unittest.TestCase):
    def starts(self, log, **settings):
        return [window.start_s for window in steady_windows(log, Settings(**settings))]

    def test_steady_stretches_are_found_at_their_start_and_never_overlap(self):
        speed = np.full(131, 15.0)
        speed[:7] = 10.0       # steady from 7 s
        speed[60:65] = 20.0    # and again from 65 s
        roll = np.zeros(131)
        roll[90:104] = 30.0    # a turn: steady again from 104 s
        log = flight(131, speed, roll=roll)
        self.assertEqual(self.starts(log), [7, 27, 65, 104])
        self.assertEqual(self.starts(log, window_s=50), [7])
        window = steady_windows(log)[0]
        self.assertEqual((window.airspeed_m_s, window.altitude_m, window.voltage_v, window.power_w),
                         (15.0, 120.0, 16.0, 96.0))
        self.assertAlmostEqual(window.climb_m_s, 0.0, places=12)

    def test_each_limit_excludes_on_its_own_and_accepts_its_boundary(self):
        t = np.arange(41)
        cases = (  # what, the log at the limit, the log past it, what the refusal names
            ("band", {"airspeed": 14.1 + 2.0 * (t % 2)}, {"airspeed": 14.1 + 2.01 * (t % 2)}, "2 m/s airspeed band"),
            ("roll", {"roll": 10.0}, {"roll": 10.01}, "10 deg roll limit"),
            ("left roll", {"roll": -10.0}, {"roll": -10.01}, "10 deg roll limit"),
            ("climb", {"altitude": 120 + 0.3 * t}, {"altitude": 120 + 0.301 * t}, "0.3 m/s climb limit"),
            ("sink", {"altitude": 120 - 0.3 * t}, {"altitude": 120 - 0.301 * t}, "0.3 m/s climb limit"),
            ("lowest airspeed", {"airspeed": 8.0}, {"airspeed": 7.99}, "8 m/s lowest airspeed"),
            ("lowest mean, not minimum", {"airspeed": 7.5 + t % 2}, {"airspeed": 7.4 + t % 2}, "8 m/s lowest airspeed"),
            ("power", {"amps": 0.001}, {"amps": 0.0}, "mean battery power that is not positive"),
        )
        for what, at_limit, past_limit, named in cases:
            with self.subTest(what):
                self.assertEqual(self.starts(flight(**at_limit)), [0, 20])
                self.assertEqual(self.starts(flight(**past_limit)), [])
                with self.assertRaises(ValueError) as caught:
                    check(flight(**past_limit), CASE)
                self.assertIn("No steady window of 20 s was found in the 40 s searched", str(caught.exception))
                self.assertRegex(str(caught.exception), f"excluded by (the |a ){named}: 21 of 21")
        self.assertEqual(self.starts(flight(airspeed=13 + 2.5 * (t % 2)), airspeed_band_m_s=2.5), [0, 20])
        self.assertEqual(self.starts(flight(roll=25.0), roll_limit_deg=25.0), [0, 20])
        self.assertEqual(self.starts(flight(altitude=120 + t), climb_limit_m_s=1.0), [0, 20])
        self.assertEqual(self.starts(flight(airspeed=7.0), lowest_airspeed_m_s=7.0), [0, 20])
        # A value that passes its limit only in floating point is at the limit.
        self.assertGreater(0.1 + 0.2, 0.3)
        self.assertEqual(self.starts(flight(roll=0.1 + 0.2), roll_limit_deg=0.3), [0, 20])
        self.assertLess(np.full(20, 8.1).mean(), 8.1)
        self.assertEqual(self.starts(flight(airspeed=8.1), lowest_airspeed_m_s=8.1), [0, 20])

    def test_only_a_gap_of_more_than_three_seconds_breaks_a_window(self):
        def log(gap_s):
            times = np.concatenate([np.arange(11), np.arange(10 + gap_s, 41)])
            columns = [("True airspeed", "m/s", 15.0, "measured", times), ("Altitude", "m", 120.0),
                       ("Battery voltage", "V", 16.0), ("Battery current", "A", 6.0)]
            return read_log(dataset(np.arange(41), *columns))

        self.assertEqual(self.starts(log(3)), [0, 20])
        self.assertEqual(self.starts(log(4)), [14])  # cells 11, 12 and 13 are missing
        self.assertEqual(self.starts(log(3.5)), [13])
        roll = ("Roll", "deg", 0.0, "measured", np.r_[np.arange(11), np.arange(14, 41)])  # no cells 11, 12 and 13
        turning = read_log(dataset(np.arange(41), SignalTests.SPEED, SignalTests.ALTITUDE, SignalTests.VOLTS,
                                   SignalTests.AMPS, roll))
        self.assertEqual(self.starts(turning), [14])
        with self.assertRaisesRegex(ValueError, "missing samples, a gap of more than 3 s: 14 of"):
            check(turning, CASE, Settings(window_s=27))
        with self.assertRaisesRegex(ValueError, "missing samples, a gap of more than 3 s: 10 of 10"):
            check(replace(log(4), **{name: getattr(log(4), name)[:29] for name in (
                "airspeed_m_s", "altitude_m", "voltage_v", "power_w")}), CASE)

    def test_the_climb_rate_counts_a_change_of_speed(self):
        t = np.arange(21)
        window, = steady_windows(flight(21, 14 + 0.1 * t, 120 - 0.05 * t))
        self.assertAlmostEqual(window.climb_m_s, -0.05 + 14.95 * 0.1 / 9.80665, places=12)
        # The climb limit applies to the altitude alone: the 0.15 m/s of the speed change does not exclude a window.
        window, = steady_windows(flight(21, 14 + 0.1 * t), Settings(climb_limit_m_s=0.1))
        self.assertGreater(window.climb_m_s, 0.15)

    def test_groups_split_at_the_largest_gap_and_span_at_most_the_band(self):
        def groups(*speeds, band=2.0):
            windows = [fp.Window(20 * i, speed, 120.0, 0.0, 16.0, 90.0) for i, speed in enumerate(speeds)]
            return [[window.airspeed_m_s for window in group] for group in fp.speed_groups(windows, band)]

        self.assertEqual(groups(16.5, 13.0, 14.0, 15.0), [[13.0, 14.0, 15.0], [16.5]])
        self.assertEqual(groups(13.0, 10.0, 11.5), [[10.0], [13.0, 11.5]])  # equal gaps: the first; then by time
        self.assertEqual(groups(13.1, 15.1), [[13.1, 15.1]])  # exactly the band
        self.assertGreater(16.1 - 14.1, 2)
        self.assertEqual(groups(14.1, 16.1), [[14.1, 16.1]])  # and above it only in floating point
        self.assertEqual(groups(13.0, 15.01), [[13.0], [15.01]])
        speeds = np.random.default_rng(3).uniform(10, 25, 200).tolist()
        found = groups(*speeds)
        self.assertTrue(all(max(group) - min(group) <= 2.0 for group in found))
        self.assertEqual(sorted(speed for group in found for speed in group), sorted(speeds))
        self.assertTrue(all(max(a) < min(b) for a, b in zip(found, found[1:])))

    def test_ten_hours_are_searched_in_under_a_second(self):
        t = np.arange(36_001)
        log = flight(len(t), 16 + 4 * np.sin(t / 120), 120 + 0.2 * np.sin(t / 60), 12 * np.sin(t / 300))
        start = time.perf_counter()
        windows = steady_windows(log)
        self.assertLess(time.perf_counter() - start, 1.0)
        self.assertGreater(len(windows), 500)

    def test_settings_name_the_input_they_refuse(self):
        for name, value, words in (("window_s", 20.0, "window"), ("window_s", 1, "window"),
                                   ("airspeed_band_m_s", 0.0, "airspeed band"), ("climb_limit_m_s", -1.0, "climb limit"),
                                   ("roll_limit_deg", float("nan"), "roll limit"),
                                   ("lowest_airspeed_m_s", 0.0, "lowest airspeed"),
                                   ("avionics_power_w", -1.0, "avionics power"), ("window_s", True, "window"),
                                   ("window_s", None, "window"), ("airspeed_band_m_s", "2", "airspeed band"),
                                   ("climb_limit_m_s", None, "climb limit"), ("roll_limit_deg", True, "roll limit"),
                                   ("avionics_power_w", None, "avionics power")):
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"^The {words} must be "):
                Settings(**{name: value})
        self.assertEqual(self.starts(flight(), window_s=np.int64(20)), [0, 20])  # any whole number will do


class PredictionTests(unittest.TestCase):
    def test_level_flight_gives_the_chains_pack_power_exactly(self):
        high = replace(CASE, wing=WingCase(altitude_m=500.0), parasite_drag_area_m2=0.0085)
        polar = replace(CASE, section_polar=polar_import.load_polar(XFOIL_SAMPLE))
        for name, case, speeds in (("default", CASE, (12.0, 13.0, 16.5, 21.0)), ("at 500 m", high, (12.0, 18.0)),
                                   ("thrust-stand fit", replace(CASE, motor_fit=stand_fit()), (12.0, 16.0, 20.0)),
                                   ("imported polar", polar, (14.0, 15.0)),
                                   ("two motors", replace(CASE, motors=2), (12.0, 15.0, 18.0))):
            for speed in speeds:
                with self.subTest(name, speed=speed):
                    level = (case, speed, case.wing.altitude_m, 0.0, 15.0, case.parasite_drag_area_m2)
                    power = fp.battery_power_w(*level)
                    self.assertEqual(power, chain(case, speed).value("Pack power"))
                    self.assertEqual(fp.battery_power_w(*level, 5.0), power + 5.0)

    def test_the_cells_current_limit_does_not_stop_the_prediction(self):
        with self.assertRaisesRegex(Refused, r"cell.* A"):
            chain(CASE, 24.0)
        self.assertAlmostEqual(fp.battery_power_w(CASE, 24.0, 0.0, 0.0, 15.0, 0.006),
                               true_power_w(24.0, 0.0, area=0.006, avionics=0.0), places=9)

    def test_a_climb_adds_the_power_of_its_thrust(self):
        speed, climb, area = 16.0, 0.25, 0.006
        d = endurance.drag(WingCase(altitude_m=120.0), speed, area)
        thrust = d.total_drag_n + 3.5 * 9.80665 * climb / speed
        prop = endurance.propeller_point(endurance.GENERIC_PROPELLER, thrust, speed, 0.30, d.density_kg_m3)
        motor = endurance.motor_point(prop.torque_n_m, prop.speed_rpm, 700.0, 0.6, 0.10)
        power = fp.battery_power_w(CASE, speed, 120.0, climb, 15.0, area)
        self.assertAlmostEqual(power, motor.input_power_w / 0.95, places=9)
        self.assertGreater(power - fp.battery_power_w(CASE, speed, 120.0, 0.0, 15.0, area), 3.5 * 9.80665 * climb)

    def test_two_motors_share_the_thrust_of_a_climb(self):
        speed, climb, area = 16.0, 0.25, 0.006
        d = endurance.drag(WingCase(altitude_m=120.0), speed, area)
        thrust = (d.total_drag_n + 3.5 * 9.80665 * climb / speed) / 2
        prop = endurance.propeller_point(endurance.GENERIC_PROPELLER, thrust, speed, 0.30, d.density_kg_m3)
        motor = endurance.motor_point(prop.torque_n_m, prop.speed_rpm, 700.0, 0.6, 0.10)
        self.assertAlmostEqual(fp.battery_power_w(replace(CASE, motors=2), speed, 120.0, climb, 15.0, area, 5.0),
                               2 * motor.input_power_w / 0.95 + 5.0, places=9)

    def test_refusals_give_their_reason(self):
        for words, *arguments in (("propeller gives no thrust", 15.0, 120.0, -2.0, 15.0),
                                  ("that the flight's battery held on average", 20.0, 120.0, 0.0, 9.0),
                                  ("outside the wing data", 8.0, 120.0, 0.0, 15.0),
                                  ("advance ratio above", 15.0, 120.0, -1.0, 15.0),
                                  ("above the 11,000 m", 15.0, 11_500.0, 0.0, 15.0)):
            with self.subTest(words), self.assertRaisesRegex(Refused, words):
                fp.battery_power_w(CASE, *arguments, 0.006)
        self.assertEqual(fp.battery_power_w(CASE, 15.0, -30.0, 0.0, 15.0, 0.006),
                         fp.battery_power_w(CASE, 15.0, 0.0, 0.0, 15.0, 0.006))
        with self.assertRaisesRegex(ValueError, "drag area"):
            fp.battery_power_w(CASE, 15.0, 0.0, 0.0, 15.0, -0.001)
        with self.assertRaisesRegex(ValueError, "wing chord") as caught:  # an invalid input is not a refused airspeed
            check(flight(), replace(CASE, wing=WingCase(chord_m=0.0)))
        self.assertNotIsInstance(caught.exception, Refused)


class CheckTests(unittest.TestCase):
    def test_the_fit_recovers_the_drag_area_of_noise_free_flights(self):
        # Airspeed changed in an instant, level and at constant power: every window holds one exact condition, so only
        # the fit's own tolerance, 1e-9 m2, is left.
        result = check(flown_at((13.0, 16.0, 19.0)), CASE)
        self.assertAlmostEqual(result.fitted_drag_area_m2, TRUE_AREA_M2, delta=2e-9)
        self.assertLess(result.withheld_rmse_w, 1e-4)
        # With 8 s speed changes a window may start up to 2 m/s below the level airspeed, in the last 5 s of a change.
        # Its least-squares slopes then miss part of the kinetic energy gained, which counts as drag: 1.1 % here.
        samples = np.array(flight_sample())
        log = flight(len(samples), *samples.T)
        fitted = check(log, CASE, Settings(avionics_power_w=5.0)).fitted_drag_area_m2
        self.assertAlmostEqual(fitted / TRUE_AREA_M2, 1.0, delta=0.02)

    def test_errors_statistics_and_the_withheld_fit(self):
        log, settings = sample_log(), Settings(avionics_power_w=5.0)
        result = check(log, CASE, settings)
        for point in result.points:
            self.assertEqual(point.error_w, point.predicted_power_w - point.measured_power_w)
            self.assertAlmostEqual(point.error_pct, 100 * point.predicted_power_w / point.measured_power_w - 100, places=9)
            self.assertEqual(point.predicted_power_w, fp.battery_power_w(
                CASE, point.airspeed_m_s, point.altitude_m, point.climb_m_s, point.voltage_v, 0.006, 5.0))
        for count, bias, rmse, errors in (
                (result.count, result.bias_w, result.rmse_w, [p.error_w for p in result.points]),
                (result.fitted_count, None, result.fitted_rmse_w, [p.fitted_error_w for p in result.points]),
                (result.withheld_count, None, result.withheld_rmse_w, [p.withheld_error_w for p in result.points])):
            reference = reconciliation.error_statistics(errors)
            self.assertEqual(count, reference["n"])
            self.assertAlmostEqual(rmse, reference["rmse"], places=12)
            if bias is not None:
                self.assertAlmostEqual(bias, reference["bias"], places=12)

        def squares(area):
            return sum((fp.battery_power_w(CASE, p.airspeed_m_s, p.altitude_m, p.climb_m_s, p.voltage_v, area, 5.0)
                        - p.measured_power_w) ** 2 for p in result.points)

        best = result.fitted_drag_area_m2
        self.assertAlmostEqual(squares(best) / 4, result.fitted_rmse_w ** 2, places=9)
        self.assertLess(squares(best), min(squares(best - 1e-5), squares(best + 1e-5)))

        for i, point in enumerate(result.points):  # a separate check of a log without this airspeed
            speed = log.airspeed_m_s.copy()
            for window in point.windows:
                speed[window.start_s - log.start_s:][:20] = np.nan
            other = check(replace(log, airspeed_m_s=speed), CASE, settings)
            self.assertEqual([p.windows for p in other.points],
                             [p.windows for p in result.points[:i] + result.points[i + 1:]])
            self.assertEqual(other.fitted_drag_area_m2, point.withheld_drag_area_m2)
            power = fp.battery_power_w(CASE, point.airspeed_m_s, point.altitude_m, point.climb_m_s, point.voltage_v,
                                       other.fitted_drag_area_m2, 5.0)
            self.assertAlmostEqual(point.withheld_error_w, power - point.measured_power_w, places=12)

    def test_scatter_and_climb_allowance(self):
        result = check(sample_log(), CASE, Settings(avionics_power_w=5.0))
        for point in result.points:
            level = fp.battery_power_w(CASE, point.airspeed_m_s, point.altitude_m, 0.0, point.voltage_v, 0.006, 5.0)
            self.assertAlmostEqual(point.climb_allowance_w, point.predicted_power_w - level, places=12)
            self.assertAlmostEqual(level - point.level_power_w, point.error_w, places=12)
            differences = [w.power_w - fp.battery_power_w(CASE, w.airspeed_m_s, w.altitude_m, w.climb_m_s, w.voltage_v,
                                                          0.006, 5.0) for w in point.windows]
            mean = sum(differences) / 4
            self.assertAlmostEqual(point.scatter_w, sqrt(sum((d - mean) ** 2 for d in differences) / 3), places=12)
        self.assertIsNone(check(flight(21), CASE).points[0].scatter_w)

    def test_a_refused_airspeed_keeps_its_reason_and_is_left_out(self):
        result = check(flown_at((9.0, 14.0, 18.0)), CASE)
        slow, *flown = result.points
        self.assertIn("9.0 m/s is outside the wing data", slow.refusal)
        self.assertEqual((slow.measured_power_w, slow.predicted_power_w, slow.error_w, slow.error_pct, slow.scatter_w,
                          slow.climb_allowance_w, slow.level_power_w, slow.fitted_power_w, slow.withheld_error_w),
                         (100.0, *[None] * 8))
        self.assertEqual((result.count, result.fitted_count, result.withheld_count), (2, 2, 2))
        self.assertAlmostEqual(result.bias_w, sum(point.error_w for point in flown) / 2)
        self.assertAlmostEqual(result.fitted_drag_area_m2, TRUE_AREA_M2, delta=2e-9)
        alone = check(flown_at((9.0,)), CASE)
        self.assertEqual((len(alone.points), alone.count, alone.bias_w, alone.rmse_w, alone.fitted_drag_area_m2,
                          alone.fitted_rmse_w, alone.withheld_rmse_w), (1, 0, *[None] * 5))
        self.assertIn("nothing to fit", alone.fit_refusal)

    def test_one_airspeed_has_a_fit_but_no_withheld_error(self):
        result = check(flown_at((15.0,)), CASE)
        self.assertAlmostEqual(result.fitted_drag_area_m2, TRUE_AREA_M2, delta=2e-9)
        self.assertEqual((result.withheld_count, result.withheld_rmse_w, result.points[0].withheld_drag_area_m2),
                         (0, None, None))
        self.assertEqual(result.points[0].withheld_refusal, "There is no other airspeed to fit.")
        self.assertTrue(any("Only one airspeed has a prediction, so the fit is not checked" in w
                            for w in result.warnings))

    def test_less_power_than_no_parasite_drag_needs_has_no_fit(self):
        result = check(flown_at((13.0, 16.0, 19.0), area=0.0, scale=0.9), CASE)
        self.assertIsNone(result.fitted_drag_area_m2)
        self.assertIn("less power than the chain needs without any parasite drag, so another input is wrong",
                      result.fit_refusal)
        self.assertEqual((result.fitted_rmse_w, result.withheld_rmse_w, result.count), (None, None, 3))
        self.assertTrue(all(point.withheld_refusal == result.fit_refusal for point in result.points))
        at_zero = check(flown_at((13.0, 16.0, 19.0), area=0.0), CASE)  # the best area is zero itself
        self.assertAlmostEqual(at_zero.fitted_drag_area_m2, 0.0, delta=2e-9)

    def test_a_step_that_a_refusal_stops_is_halved(self):
        # From zero the first step overshoots the best area, 0.0300 m2, because the power rises faster than in
        # proportion to the drag. The battery voltage allows 0.0302 m2 and not the overshoot.
        case = replace(CASE, parasite_drag_area_m2=0.0)
        speed, area = 16.0, 0.03
        volts = next(v for v in np.arange(8.0, 16.0, 0.002)
                     if not isinstance(self.power(case, speed, v, 0.0302), Refused))
        self.assertIsInstance(self.power(case, speed, volts, 0.031), Refused)
        with patch.object(fp, "_power", wraps=fp._power) as spied:
            result = check(flown_at((speed,), area, volts), case)
        self.assertGreater(max(call.args[2] for call in spied.call_args_list), 0.031)
        self.assertAlmostEqual(result.fitted_drag_area_m2, area, delta=2e-9)
        stopped = check(flown_at((speed,), area, volts, scale=1.5), case)  # the best area lies past the limit
        self.assertIsNone(stopped.fitted_drag_area_m2)
        self.assertRegex(stopped.fit_refusal, r"stops at a drag area of 0\.030\d m².*flight's battery held on average")
        # It names the drag area the power asks for, and the voltage there, not the voltage at the limit itself.
        asked = float(re.search(r"asks for about (\d\.\d+) m²", stopped.fit_refusal)[1])
        needed, held = map(float, re.search(r"needs ([\d.]+) V, more than the ([\d.]+) V", stopped.fit_refusal).groups())
        self.assertGreater(asked, 0.035)
        self.assertGreater(needed, held + 0.1)
        self.assertIn("Check the measured voltage and current too.", stopped.fit_refusal)

    def power(self, case, speed, volts, area):
        try:
            return fp.battery_power_w(case, speed, 120.0, 0.0, float(volts), area)
        except Refused as exc:
            return exc

    def test_the_avionics_power_is_warned_about_only_when_it_is_zero(self):
        for power, warned in ((0.0, True), (5.0, False)):
            warnings = check(sample_log(), CASE, Settings(avionics_power_w=power)).warnings
            self.assertEqual(any("The avionics power is 0 W" in text for text in warnings), warned)

    def test_the_power_curve_is_level_flight_around_the_points(self):
        result = check(sample_log(), CASE, Settings(avionics_power_w=5.0))
        curve = fp.power_curve(result, 0.0085)
        speeds = [speed for speed, _ in curve]
        self.assertEqual(speeds[0], result.points[0].airspeed_m_s - 2.0)
        self.assertTrue(0 <= result.points[-1].airspeed_m_s + 2.0 - speeds[-1] < 0.25)
        np.testing.assert_allclose(np.diff(speeds), 0.25, atol=1e-12)
        altitude, voltage = (np.mean([getattr(point, name) for point in result.points])
                             for name in ("altitude_m", "voltage_v"))
        self.assertEqual(curve[20][1], fp.battery_power_w(CASE, speeds[20], altitude, 0.0, voltage, 0.0085, 5.0))
        self.assertIsNone(fp.power_curve(check(flown_at((9.0,)), CASE), 0.006)[0][1])


class SampleTests(unittest.TestCase):
    def test_the_sample_is_the_synthetic_flight_and_says_so(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "again.csv"
            write_flight_sample(path)
            self.assertEqual(path.read_text(encoding="utf-8"), FLIGHT_SAMPLE.read_text(encoding="utf-8"))
        with open(FLIGHT_SAMPLE, encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertTrue(rows[0]["Notes"].startswith("synthetic, not measured:"))
        self.assertTrue(420 <= len(rows) <= 480)

    def test_the_samples_results_are_pinned(self):
        result = check(sample_log(), CASE, Settings(avionics_power_w=5.0))
        self.assertEqual(result.warnings, ())
        self.assertEqual([[window.start_s for window in point.windows] for point in result.points], PINNED_STARTS)
        for point, pinned in zip(result.points, PINNED_POINTS, strict=True):
            values = (point.airspeed_m_s, point.measured_power_w, point.predicted_power_w, point.fitted_power_w,
                      point.withheld_power_w)
            np.testing.assert_allclose(values, pinned, rtol=0, atol=0.0006)
        np.testing.assert_allclose((result.bias_w, result.rmse_w, result.fitted_rmse_w, result.withheld_rmse_w),
                                   PINNED_STATISTICS, rtol=0, atol=0.0001)
        self.assertAlmostEqual(result.fitted_drag_area_m2, PINNED_AREA_M2, places=6)
        self.assertAlmostEqual(result.fitted_drag_area_m2 / TRUE_AREA_M2, 1.0, delta=0.05)

    def test_avionics_left_at_zero_show_in_the_withheld_error(self):
        right, wrong = (check(sample_log(), CASE, Settings(avionics_power_w=power)) for power in (5.0, 0.0))
        self.assertGreater(wrong.withheld_rmse_w, 4 * right.withheld_rmse_w)
        self.assertGreater(wrong.fitted_drag_area_m2, 1.08 * TRUE_AREA_M2)

    def test_the_csv_has_one_row_per_speed_point_and_units_in_every_numeric_header(self):
        result = check(sample_log(), CASE, Settings(avionics_power_w=5.0))
        rows = list(csv.DictReader(check_csv(result).splitlines()))
        self.assertEqual(len(rows), 4)
        self.assertEqual(list(rows[0])[:17], [
            "airspeed_m_s", "windows_count", "window_starts_s", "altitude_m", "climb_m_s", "battery_voltage_v",
            "measured_power_w", "scatter_w", "climb_allowance_w", "predicted_power_w", "error_w", "error_pct",
            "refusal", "fitted_power_w", "withheld_drag_area_m2", "withheld_power_w", "withheld_error_w"])
        units = ("_m_s", "_count", "_s", "_m", "_v", "_w", "_pct", "_m2", "_deg", "_kg", "_fraction",
                 "_rpm_per_v", "_a", "_ohm", "_version")
        for row, point in zip(rows, result.points):
            self.assertEqual(row["window_starts_s"], ";".join(str(window.start_s) for window in point.windows))
            self.assertEqual(float(row["withheld_error_w"]), point.withheld_error_w)
            for name, value in row.items():
                if value.replace(".", "", 1).replace("-", "", 1).replace("e", "", 1).isdigit():
                    self.assertTrue(name.endswith(units), name)
        first = rows[0]
        self.assertEqual([float(first[name]) for name in (
            "entered_drag_area_m2", "fitted_drag_area_m2", "bias_w", "rmse_w", "withheld_rmse_w")],
            [0.006, result.fitted_drag_area_m2, result.bias_w, result.rmse_w, result.withheld_rmse_w])
        for field in fields(Settings):
            self.assertEqual(float(first[field.name]), getattr(result.settings, field.name))
        self.assertEqual([first[name] for name in (
            "log_file", "log_sha256", "log_importer", "airspeed_signal", "airspeed_signal_kind", "roll_signal",
            "propeller", "propeller_basis", "motor_basis", "motor_kv_rpm_per_v", "check_version")],
            ["flight-power.csv", result.log.source_sha256, "csv", "True airspeed", "measured", "Roll",
             "Assumed generic propeller", "assumed", "assumed", "700.0", "1"])
        fitted = check(sample_log(), replace(CASE, motor_fit=stand_fit()))
        row = next(csv.DictReader(check_csv(fitted).splitlines()))
        self.assertEqual((row["motor_basis"], row["motor_fit_file"], row["controller_efficiency_fraction"]),
                         ("measured", "thrust-stand-sweep.csv", "1.0"))

    def test_a_csv_value_that_does_not_exist_is_empty(self):
        row, = csv.DictReader(check_csv(check(flown_at((9.0,)), CASE)).splitlines())
        for name in ("predicted_power_w", "error_w", "error_pct", "scatter_w", "fitted_power_w", "withheld_power_w",
                     "withheld_drag_area_m2", "bias_w", "rmse_w", "fitted_drag_area_m2", "withheld_rmse_w"):
            self.assertEqual(row[name], "", name)
        self.assertIn("outside the wing data", row["refusal"])
        self.assertEqual(row["rmse_count"], "0")


if __name__ == "__main__":
    unittest.main()
