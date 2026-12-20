import csv
import hashlib
import os
import tempfile
import unittest
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aerostudio import cell_profile, endurance, measured_import
from tests.aircraft_polar_files import without_polar_columns

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

MEASURED = Path(__file__).resolve().parents[1] / "examples" / "measured"
# The synthetic cell behind examples/measured/cell-discharge-*.csv: current (A) to capacity (Ah) and time step (s).
# The 2 A capacity lies 0.013 Ah above the line from 1 A to 4 A, so a withheld 2 A load shows an error.
CELL_LOADS = {1: (2.10, 60), 2: (2.06, 30), 4: (1.94, 30)}
CELL_RESISTANCE_OHM, CELL_CUTOFF_V, CELL_SEED = 0.060, 3.0, 6200
CELL_NOISE = 0.002, 0.005  # standard deviations, V and A


def cell_discharge(current, seed=None, step_s=None, resistance=CELL_RESISTANCE_OHM, capacity=None):
    """One synthetic discharge as rows of time (s), voltage (V) and current (A), to just past the 3.00 V cutoff.

    With s the delivered fraction of the capacity at this current, the voltage is b(s) - I R, where
    b(s) = 4.15 - 0.40 s - 0.25 s^2. Over the last 5 % it falls smoothly to the cutoff at s = 1, as a real cell's does:
    V = 3.00 + (b - I R - 3.00) (1 - ((s - 0.95) / 0.05)^2). With a seed, NumPy's default_rng([seed, current]) adds
    CELL_NOISE. The sample files hold cell_discharge(current, CELL_SEED), rounded to 3 decimals.
    """
    known, step = CELL_LOADS[current]
    duration = 3600 * (capacity or known) / current
    step = step_s or step
    time = step * np.arange(int(duration / step) + 2)
    s = time / duration
    tail = 1 - (np.maximum(0, s - 0.95) / 0.05) ** 2
    volts = (
        CELL_CUTOFF_V
        + (4.15 - 0.40 * s - 0.25 * s**2 - current * resistance - CELL_CUTOFF_V) * tail
    )
    amps = np.full(time.shape, float(current))
    if seed is not None:
        rng = np.random.default_rng([seed, current])
        volts = volts + rng.normal(0, CELL_NOISE[0], time.shape)
        amps = amps + rng.normal(0, CELL_NOISE[1], time.shape)
    return list(zip(time.tolist(), volts.tolist(), amps.tolist()))


def cell_path(current):
    return MEASURED / f"cell-discharge-{current}a.csv"


def write_cell_discharge(path, current):
    """Write one sample recording (used once to make the examples)."""
    with open(path, "w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["Time (s)", "Voltage (V)", "Current (A)", "Notes"])
        for i, (time, volts, amps) in enumerate(cell_discharge(current, CELL_SEED)):
            note = (
                "synthetic, not measured: made by cell_discharge() in tests/test_cell_profile.py from a resistance "
                "of 0.060 ohm and capacities to 3.00 V of 2.10 Ah at 1 A, 2.06 Ah at 2 A and 1.94 Ah at 4 A, with "
                "seeded noise"
                if i == 0
                else ""
            )
            writer.writerow([f"{time:.0f}", f"{volts:.3f}", f"{amps:.3f}", note])


def dataset(current, keep=lambda time: True, **changes):
    rows = [row for row in cell_discharge(current, **changes) if keep(row[0])]
    text = "\n".join(
        ["Time (s),Voltage (V),Current (A)", *(f"{t!r},{v!r},{i!r}" for t, v, i in rows)]
    )
    return measured_import.read_csv(text.encode(), f"cell-{current}.csv")


def samples():
    return [
        measured_import.read_csv(cell_path(current).read_bytes(), cell_path(current).name)
        for current in CELL_LOADS
    ]


def sample_profile():
    return cell_profile.fit_datasets(samples(), CELL_CUTOFF_V)


def generic_case(**changes):
    return endurance.EnduranceCase(**changes)


class FitTests(unittest.TestCase):
    def test_noise_free_recordings_return_the_true_resistance_and_capacities(self):
        fitted = cell_profile.fit_datasets([dataset(i, step_s=1) for i in (4, 1, 2)], CELL_CUTOFF_V)
        self.assertEqual([run.current_a for run in fitted.runs], [1, 2, 4])
        for run, (capacity, _) in zip(fitted.runs, CELL_LOADS.values(), strict=True):
            self.assertAlmostEqual(run.charge_ah[-1], capacity, places=6)
        self.assertAlmostEqual(fitted.mid_resistance_ohm, 0.060, places=7)
        central = fitted.progress <= 0.94
        np.testing.assert_allclose(fitted.resistance_ohm[central], 0.060, atol=1e-6)
        s = fitted.progress[central]
        np.testing.assert_allclose(
            fitted.voltage(3)[central], 4.15 - 0.40 * s - 0.25 * s**2 - 0.18, atol=1e-5
        )
        self.assertAlmostEqual(
            float(fitted.capacity(3)), 2.00, places=6
        )  # halfway from 2.06 to 1.94 Ah
        self.assertEqual(fitted.warnings, ())
        for outside in (0.9, 4.1):
            with self.assertRaisesRegex(ValueError, "fitted 1–4 A"):
                fitted.voltage(outside)
            with self.assertRaisesRegex(ValueError, "fitted 1–4 A"):
                fitted.capacity(outside)

    def test_each_interior_load_is_withheld_from_its_own_fit(self):
        data = {i: dataset(i, step_s=1) for i in CELL_LOADS}
        fitted = cell_profile.fit_datasets(list(data.values()), CELL_CUTOFF_V)
        (check,) = fitted.withheld
        self.assertEqual((check.current_a, check.cell), (2.0, "cell-2.csv"))
        # By hand: the line from 2.10 Ah at 1 A to 1.94 Ah at 4 A gives 2.10 - 0.16 / 3 Ah at 2 A.
        predicted_s = 1800 * (2.10 - 0.16 / 3)
        self.assertAlmostEqual(check.cutoff_error_s, predicted_s - 1800 * 2.06, places=2)
        self.assertAlmostEqual(check.cutoff_error_percent, 100 * (predicted_s / 3708 - 1), places=4)
        # An independent RMSE: the model voltage at each second on the predicted and on the true time scale.
        time = np.linspace(0, predicted_s, 200_001)

        def volts(duration):
            s = time / duration
            tail = 1 - (np.maximum(0, s - 0.95) / 0.05) ** 2
            return 3 + (1.15 - 0.40 * s - 0.25 * s**2 - 0.12) * tail

        rmse = np.sqrt(np.mean((volts(predicted_s) - volts(3708)) ** 2))
        self.assertAlmostEqual(check.rmse_v, rmse, delta=5e-5)
        # The check does not see the recording it predicts.
        pair = cell_profile.fit_datasets([data[1], data[4]], CELL_CUTOFF_V)
        self.assertEqual(cell_profile.predict_withheld(pair, fitted.runs[1]), check)
        self.assertNotEqual(
            cell_profile.predict_withheld(fitted, fitted.runs[1]).rmse_v, check.rmse_v
        )
        self.assertIn("2.00 A withheld: time to cutoff −24.0 s (−0.65 %", fitted.check_text)

    def test_four_recordings_withhold_both_interior_loads(self):
        runs = [self.run_at(current) for current in (1, 2, 3, 4)]
        fitted = cell_profile._fit(runs, 3.0, "four")
        self.assertEqual([check.current_a for check in fitted.withheld], [2, 3])
        for check in fitted.withheld:  # linear in the load, so the error is rounding
            self.assertAlmostEqual(check.cutoff_error_s, 0, places=6)
            self.assertAlmostEqual(check.rmse_v, 0, places=9)

    @staticmethod
    def run_at(current, shift_v=0.0, capacity=2.0, name=None):
        s = np.linspace(0, 1, 101)
        volts = 4.1 - 0.8 * s - 0.05 * current + shift_v
        volts[-1] = 3.0
        rows = np.column_stack((s * 3600 * capacity / current, volts, np.full(101, float(current))))
        return cell_profile._readings(name or f"{current} A", "0" * 64, rows, 3.0)

    def test_two_recordings_ask_for_a_third_between_them(self):
        fitted = cell_profile.fit_datasets([dataset(1), dataset(4)], CELL_CUTOFF_V)
        self.assertEqual(fitted.withheld, ())
        self.assertIn("add a third recording at a current between these two", fitted.check_text)
        self.assertEqual(fitted.name, "Your cell, 2 recordings")

    def test_a_non_positive_resistance_is_refused(self):
        cases = (  # 0.05 V at 2 A cancels the resistance exactly
            (
                0.2,
                "The recording at the higher current holds the higher voltage: the fitted resistance is −150.0 mΩ, .*"
                "must be positive",
            ),
            (
                0.05,
                "The recordings hold the same voltage at every current: the fitted resistance is zero to within "
                "0.05 mΩ, .*must be positive",
            ),
        )
        for shift, message in cases:
            with self.subTest(shift=shift), self.assertRaisesRegex(ValueError, message):
                cell_profile._fit([self.run_at(1), self.run_at(2, shift_v=shift)], 3.0, "swapped")

    def test_a_partly_negative_resistance_is_clipped_and_warned_about(self):
        odd = self.run_at(2)
        volts = np.where(np.linspace(0, 1, 101) < 0.295, odd.voltage_v + 0.1, odd.voltage_v)
        fitted = cell_profile._fit([self.run_at(1), replace(odd, voltage_v=volts)], 3.0, "odd")
        self.assertEqual(fitted.resistance_ohm[fitted.progress < 0.29].max(), 0)
        (warning,) = fitted.warnings
        self.assertRegex(warning, r"resistance is negative over 2\d % .* set to zero there")
        volts = odd.voltage_v + np.where(
            np.arange(101) == 40, 0.06, 0
        )  # one sample: 1 of the 321 points
        fitted = cell_profile._fit([self.run_at(1), replace(odd, voltage_v=volts)], 3.0, "spike")
        (warning,) = fitted.warnings
        self.assertIn("is negative over less than 1 % of the range", warning)

    def test_a_higher_load_that_delivers_more_charge_is_warned_about(self):
        fitted = cell_profile._fit([self.run_at(1), self.run_at(2, capacity=2.1)], 3.0, "warm")
        (warning,) = fitted.warnings
        self.assertIn(
            "The 2.00 A recording delivered 2.100 Ah, more than the 2.000 Ah at 1.00 A", warning
        )
        self.assertEqual(
            cell_profile._fit([self.run_at(1), self.run_at(2)], 3.0, "equal").warnings, ()
        )

    def test_a_gap_between_samples_is_warned_about(self):
        one, two = (
            dataset(1, step_s=30),
            dataset(2, step_s=30),
        )  # the 4 A recording reaches the cutoff at 1,746 s
        self.assertEqual(
            cell_profile.fit_datasets([one, two, dataset(4, step_s=30)], CELL_CUTOFF_V).warnings, ()
        )
        cases = (
            (
                lambda time: not 1470 < time < 1770,
                "cell-4.csv has no samples from 1,470 to 1,770 s, a gap of 300 s where the median step is 30 s. The cutoff "
                "falls inside the gap, so its time is uncertain by up to 300 s, which carries into the fitted capacity.",
            ),
            (
                lambda time: (
                    not (300 < time < 480 or 600 < time < 810)
                ),  # the longest gap; 180 s is the other
                "cell-4.csv has no samples from 600 to 810 s, a gap of 210 s where the median step is 30 s. The voltage and "
                "the current are interpolated across the gap, so the fit is uncertain there.",
            ),
            (
                lambda time: (
                    not (300 < time < 900 or 1590 < time < 1770)
                ),  # the cutoff comes before a longer gap
                "cell-4.csv has no samples from 1,590 to 1,770 s, a gap of 180 s where the median step is 30 s. The cutoff "
                "falls inside the gap, so its time is uncertain by up to 180 s, which carries into the fitted capacity.",
            ),
        )
        for keep, message in cases:
            fitted = cell_profile.fit_datasets(
                [one, two, dataset(4, keep, step_s=30)], CELL_CUTOFF_V
            )
            self.assertEqual(fitted.warnings, (message,))
        # Five steps in one, and a gap after the cutoff (3.50 V, reached at 1,240 s), are no reason to doubt the fit.
        for keep, cutoff in (
            (lambda time: not 300 < time < 450, 3.0),
            (lambda time: not 1500 < time < 1740, 3.5),
        ):
            fitted = cell_profile.fit_datasets([one, two, dataset(4, keep, step_s=30)], cutoff)
            self.assertEqual(fitted.warnings, ())
        # Short steps keep their decimals.
        # A 6 s pause in an hour recorded every second is no gap; a 60 s one is.
        for pause, count in ((6, 0), (60, 1)):
            times = np.r_[np.arange(1800), np.arange(1800 + pause, 3600)]
            self.assertEqual(len(cell_profile._gap_warnings("hour.csv", times)), count, pause)
        (warning,) = cell_profile._gap_warnings("fast.csv", np.r_[np.arange(0, 2, 0.5), 10, 10.5])
        self.assertIn(
            "from 1.50 to 10.00 s, a gap of 8.50 s where the median step is 0.50 s", warning
        )

    def test_refusals_say_what_is_wrong(self):
        fit = cell_profile.fit_datasets
        one, four = dataset(1), dataset(4)
        ramp = measured_import.read_csv(
            b"Time (s),Voltage (V),Current (A)\n0,4,1\n60,3.5,1.2\n120,2.9,1.4\n", "ramp.csv"
        )
        volts_only = measured_import.read_csv(b"Time (s),Voltage (V)\n0,4\n60,3.5\n", "volts.csv")
        charge = measured_import.read_csv(
            b"Time (s),Voltage (V),Current (A)\n0,4,-1\n60,3.5,-1\n120,2.9,-1\n", "sign.csv"
        )
        cases = (
            (([one], 3.0), "Select 2 to 8 .* not 1"),
            (
                ([one, four], 2.0),
                r"cell-1.csv: the discharge stops at 2\.\d\d V and does not reach the 2.00 V cutoff",
            ),
            (([one, four], 4.09), r"cell-1.csv: the loaded voltage is 4.09 V at the start"),
            (
                ([one, one], 3.0),
                "cell-1.csv and cell-1.csv were recorded at 1.000 and 1.000 A.* 0.05 A apart",
            ),
            (
                ([one, ramp], 3.0),
                r"ramp.csv: the current runs from 1 to 1.37 A .* within 5 % of its median, 1.2 A",
            ),
            (
                ([one, volts_only], 3.0),
                "volts.csv: supply one measured voltage and one measured current",
            ),
            (
                ([one, charge], 3.0),
                "sign.csv: .* positive on discharge. The file holds .* -1.00 to -1.00 A",
            ),
            (([one, four], float("nan")), "cutoff between 1 and 5 V"),
        )
        for arguments, message in cases:
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                fit(*arguments)

    def test_registered_cells_use_the_same_withheld_check(self):
        checks = cell_profile.dmegc_checks()
        self.assertEqual([check.cell for check in checks], [f"Exp25_R{i}" for i in (1, 2, 3, 4)])
        self.assertEqual(
            [round(check.cutoff_error_s, 2) for check in checks], [32.31, 26.29, 24.95, 46.90]
        )
        self.assertEqual(
            [round(1000 * check.rmse_v, 2) for check in checks], [22.08, 16.83, 16.63, 29.13]
        )
        profile = cell_profile.dmegc_profile()
        self.assertEqual(profile.withheld, checks[:1])
        self.assertEqual(
            checks[0],
            cell_profile.predict_withheld(
                profile, cell_profile._dmegc_runs()["Exp25_R1", "1C"], "Exp25_R1"
            ),
        )


class SampleTests(unittest.TestCase):
    """The sample recordings and the figures docs/cell-profile.md quotes for them."""

    def test_the_samples_are_the_documented_synthetic_recordings(self):
        for current in CELL_LOADS:
            rows = list(csv.reader(cell_path(current).read_text(encoding="utf-8").splitlines()))
            self.assertEqual(rows[0], ["Time (s)", "Voltage (V)", "Current (A)", "Notes"])
            self.assertTrue(rows[1][-1].startswith("synthetic, not measured:"))
            self.assertIn("0.060 ohm", rows[1][-1])
            for row, expected in zip(rows[1:], cell_discharge(current, CELL_SEED), strict=True):
                for text, value, places in zip(row, expected, (0.5, 0.00051, 0.00051)):
                    self.assertAlmostEqual(float(text), value, delta=places)

    def test_the_fit_gives_the_figures_in_the_guide(self):
        profile = sample_profile()
        self.assertAlmostEqual(profile.mid_resistance_ohm, 0.060, delta=0.001)
        for run, (capacity, _) in zip(profile.runs, CELL_LOADS.values(), strict=True):
            self.assertAlmostEqual(run.charge_ah[-1], capacity, delta=0.01)
        self.assertEqual(profile.warnings, ())
        guide = (Path(__file__).resolve().parents[1] / "docs" / "cell-profile.md").read_text(
            encoding="utf-8"
        )
        (check,) = profile.withheld
        for figure in (
            f"{1000 * profile.mid_resistance_ohm:.1f} mΩ",
            f"{check.cutoff_error_s:+.1f} s".replace("-", "−"),
            f"{check.cutoff_error_percent:+.2f} %".replace("-", "−"),
            f"{1000 * check.rmse_v:.1f} mV",
        ):
            self.assertIn(figure, guide)


class ChainTests(unittest.TestCase):
    def test_constant_power_matches_an_independent_integration(self):
        """DMEGC R1, 4S3P. The times come from a separate integration of the same equations."""
        profile = cell_profile.dmegc_profile()
        for power, seconds in ((90, 4423.60), (120, 3273.37), (150, 2582.87)):
            result = endurance.profile_discharge(power, 4, 3, profile)
            self.assertAlmostEqual(result.endurance_s, seconds, delta=0.01)
            self.assertAlmostEqual(result.pack_energy_wh, power * result.endurance_s / 3600)
            self.assertTrue(result.cutoff_reached)
            np.testing.assert_allclose(12 * result.cell_voltage_v * result.cell_current_a, power)

    def test_currents_outside_the_recordings_are_refused(self):
        profile = cell_profile.dmegc_profile()
        for power in (4, 80):
            with (
                self.subTest(power),
                self.assertRaisesRegex(
                    endurance.Refused, r"outside the fitted 1.30–5.20 A"
                ) as caught,
            ):
                endurance.profile_discharge(power, 4, 1, profile)
            self.assertFalse(
                caught.exception.outside
            )  # a limit of the cells, as the RW3 cell's 4.0 A is
        with self.assertRaisesRegex(
            endurance.Refused, r"give 250.00 W, more than the fitted cell sustains"
        ):
            endurance.profile_discharge(1000, 4, 1, profile)

    def test_heat_holds_the_resistance_over_the_last_five_per_cent(self):
        profile = cell_profile.dmegc_profile()
        at = np.interp(0.95, profile.progress, profile.resistance_ohm)
        self.assertAlmostEqual(at, 0.0487, places=4)
        self.assertLess(profile.resistance_ohm[-1], 1e-9)
        np.testing.assert_allclose(profile.heat_resistance([0.95, 0.97, 1.0]), at)
        np.testing.assert_allclose(
            profile.heat_resistance(profile.progress[:380]), profile.resistance_ohm[:380]
        )
        case = generic_case(cell_profile=profile)
        for speed, heat_w, peak_c in ((15, 6.16, 24.50), (18, 10.44, 29.72), (20, 15.41, 35.00)):
            chain = endurance.chain(case, speed)
            self.assertAlmostEqual(chain.value("Bay heat at cutoff"), heat_w, delta=0.005)
            self.assertAlmostEqual(chain.peak_bay_temperature_c, peak_c, delta=0.005)
            current = chain.value("Cell current at cutoff")
            self.assertAlmostEqual(
                chain.value("Bay heat at cutoff") - chain.value("Controller loss"),
                12 * current**2 * at,
            )
        self.assertIn("48.7 mΩ at 95 %", chain.step("Bay heat at cutoff").source)
        self.assertIn("2.50 V cutoff", chain.step("Endurance").source)

    def test_the_duty_uses_the_fitted_cells_own_cutoff(self):
        """4S of a cell cut off at 2.50 V leaves 10.00 V, not the 12.80 V of the NASA RW3 cutoff."""
        case = generic_case(cell_profile=cell_profile.dmegc_profile(), parallel_cells=2)
        chain = endurance.chain(case, 16)
        self.assertAlmostEqual(
            chain.value("Controller duty at cutoff"), chain.value("Motor voltage") / 10.0
        )
        self.assertIn("4 × 2.50 V", chain.step("Controller duty at cutoff").source)
        low_kv = replace(case, motor_kv_rpm_per_v=450)
        with self.assertRaisesRegex(
            endurance.Refused,
            r"needs 11.04 V, more than the 10.00 V the pack holds at its "
            r"cutoff \(duty 1.10\)",
        ):
            endurance.chain(low_kv, 16)

    def test_the_motor_keeps_its_own_resistance(self):
        case = generic_case(cell_profile=cell_profile.dmegc_profile())
        with_cell, without = endurance.chain(case, 15), endurance.chain(generic_case(), 15)
        for name in ("Motor current", "Motor voltage", "Pack power"):
            self.assertEqual(with_cell.value(name), without.value(name))
        row = next(
            csv.DictReader(endurance.sweep_csv(case, endurance.sweep(case, [15])).splitlines())
        )
        self.assertEqual(float(row["motor_resistance_ohm"]), endurance.MOTOR_RESISTANCE_OHM)

    def export(self, profile):
        case = generic_case(cell_profile=profile)
        return next(
            csv.DictReader(endurance.sweep_csv(case, endurance.sweep(case, [15])).splitlines())
        )

    def test_export_names_the_recordings_and_the_withheld_results(self):
        profile = sample_profile()
        row = self.export(profile)
        self.assertEqual(row["battery_run"], "Your cell, 3 recordings")
        self.assertEqual(row["battery_fit_fingerprint"], profile.fingerprint)
        self.assertEqual(float(row["cutoff_v"]), 3.0)
        self.assertEqual(
            row["battery_source_files"], " | ".join(cell_path(i).name for i in CELL_LOADS)
        )
        files = " | ".join(
            hashlib.sha256(cell_path(i).read_bytes()).hexdigest() for i in CELL_LOADS
        )
        self.assertEqual((row["battery_data_sha256"], row["battery_source_sha256"]), (files, files))
        (check,) = profile.withheld
        self.assertEqual(float(row["battery_withheld_current_a"]), check.current_a)
        self.assertEqual(float(row["battery_withheld_cutoff_error_s"]), check.cutoff_error_s)
        self.assertEqual(float(row["battery_withheld_voltage_rmse_mv"]), 1000 * check.rmse_v)
        self.assertIn("held from 95 % of the discharge", row["battery_heat_resistance_basis"])
        self.assertEqual(float(row["battery_heat_held_resistance_ohm"]), profile.heat_resistance(1))

    def test_export_joins_several_withheld_loads_and_leaves_none_empty(self):
        columns = (
            "battery_withheld_current_a",
            "battery_withheld_cutoff_error_s",
            "battery_withheld_voltage_rmse_mv",
        )
        four = cell_profile._fit(
            [FitTests.run_at(current) for current in (1, 2, 3, 4)], 3.0, "four"
        )
        row = self.export(four)
        self.assertEqual(row[columns[0]], "2.0 | 3.0")
        self.assertTrue(all(len(row[name].split(" | ")) == 2 for name in columns))
        row = self.export(cell_profile.fit_datasets([dataset(1), dataset(4)], CELL_CUTOFF_V))
        self.assertEqual([row[name] for name in columns], ["", "", ""])


# The sums over the default sweep's 61 rows of each step's column, and the SHA-256 of the header and of every other column
# except the Studio version. Pinned from main before roadmap 6.2 (f8ee65b). Measuring the cell's resistance, 0.12 ohm in
# place of an assumed 0.08, changed only the starting current, endurance, range, bay heat, bay temperature and texts.
# The motor-voltage advice of the 14 refused rows then asked for a higher Kv in place of a lower one (R4-03 of
# docs/review-2026-12.md); with the old sentence the digest is 5a3520b1….
MAIN_TEXT_SHA256 = "6070483ffe2643b375fdfd06de277f16ff906b192c40a93840719ff575d5c86c"
MAIN_SUMS = {
    "air_density_kg_m3": 25.72500038061,
    "wing_lift_coefficient": 12.01994908513,
    "wing_profile_drag_n": 16.0372112396,
    "induced_drag_n": 15.44978889322,
    "parasite_drag_n": 21.71833157133,
    "thrust_n": 53.20533170415,
    "power_required_w": 891.2942614429,
    "advance_ratio": 14.18648652461,
    "thrust_coefficient": 0.8460669175506,
    "power_coefficient": 0.8607455229683,
    "propeller_speed_rpm": 101865.2386011,
    "propeller_efficiency_fraction": 13.73433243996,
    "shaft_power_w": 1398.772834617,
    "shaft_torque_n_m": 2.677387232249,
    "motor_current_a": 208.8627347251,
    "motor_voltage_v": 166.4080429027,
    "motor_input_power_w": 1702.505007594,
    "motor_efficiency_fraction": 17.23031925783,
    "controller_duty_at_cutoff_fraction": 13.00062835177,
    "pack_power_w": 1792.110534309,
    "controller_loss_w": 89.60552671546,
    "cell_current_at_start_a": 37.43688770204,
    "cell_current_at_cutoff_a": 46.6695451643,
    "endurance_min": 1421.687931097,
    "range_km": 1313.916952787,
    "ambient_temperature_c": 315,
    "bay_heat_at_cutoff_w": 256.8480991366,
    "peak_bay_temperature_c": 747.1956305366,
}


def sweep_fingerprint(text):
    rows = list(csv.DictReader(text.splitlines()))
    sums = {
        name: sum(float(row[name]) for row in rows if row[name])
        for name in map(endurance.column, endurance.UNITS)
    }
    rest = [
        [name, *(row[name] for row in rows)]
        for name in rows[0]
        if name not in sums and name != "studio_version"
    ]
    rest.append(list(rows[0]))
    return sums, hashlib.sha256(repr(rest).encode()).hexdigest()


class DefaultSweepTests(unittest.TestCase):
    def test_without_a_fitted_cell_the_export_is_as_before(self):
        case = endurance.EnduranceCase()
        text = without_polar_columns(endurance.sweep_csv(case, endurance.sweep(case)))
        sums, digest = sweep_fingerprint(text)
        self.assertEqual(digest, MAIN_TEXT_SHA256)
        self.assertEqual(list(sums), list(MAIN_SUMS))
        for name, value in MAIN_SUMS.items():
            self.assertAlmostEqual(sums[name] / value, 1, places=10, msg=name)


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from PySide6.QtWidgets import QApplication

        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        from aerostudio import aero_lab, endurance_panel

        self.card = endurance_panel.EnduranceCard(aero_lab.WingCase())
        self.addCleanup(self.card.close)

    def load(self, paths, cutoff=CELL_CUTOFF_V, confirmed=True):
        from PySide6.QtWidgets import QFileDialog

        from aerostudio import endurance_panel

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(
                    QFileDialog, "getOpenFileNames", return_value=(list(map(str, paths)), "")
                )
            )
            asked = stack.enter_context(
                patch.object(
                    endurance_panel, "ask_number", return_value=cutoff if confirmed else None
                )
            )
            self.card.load_cell.click()
        return asked

    def choices(self):
        return [
            self.card.battery_choice.itemText(i) for i in range(self.card.battery_choice.count())
        ]

    def test_bundled_fit_shows_its_registered_check(self):
        self.assertEqual(self.choices(), ["NASA RW3 reference", "DMEGC R1 measured fit"])
        self.assertIsNone(self.card.case().cell_profile)
        self.assertIn(
            "moved to other currents by the 0.120 Ω that it showed", self.card.battery_note.text()
        )
        self.card.battery_choice.setCurrentIndex(1)
        lines = self.card.battery_note.text().splitlines()
        self.assertIn("median fitted resistance 37.8 mΩ", lines[0])
        self.assertIn("2.60 A withheld: time to cutoff +32.3 s (+0.93 %", lines[1])
        self.assertIn("voltage RMSE 22.1 mV", lines[1])

    def test_load_three_recordings_then_return_to_the_reference(self):
        self.card.chain_speed.setValue(15)
        before = self.card.chain.endurance_min
        self.load([cell_path(i) for i in CELL_LOADS])
        self.assertEqual(self.choices()[2:], ["Your cell, 3 recordings"])
        self.assertEqual(self.card.battery_choice.currentIndex(), 2)
        lines = self.card.battery_note.text().splitlines()
        self.assertEqual(len(lines), 2)  # no warnings
        self.assertIn(f"fit fingerprint {sample_profile().fingerprint[:12]}…", lines[0])
        self.assertNotIn("SHA-256", lines[0])  # it is no file's hash
        self.assertIn(
            "; recordings: cell-discharge-1a.csv, cell-discharge-2a.csv, cell-discharge-4a.csv.",
            lines[0],
        )
        self.assertIn(sample_profile().withheld[0].text, lines[1])
        self.assertNotEqual(self.card.chain.endurance_min, before)
        self.load([cell_path(1), cell_path(4)])
        self.load([cell_path(i) for i in CELL_LOADS], cutoff=3.2)
        self.assertEqual(
            self.choices()[2:],
            ["Your cell, 3 recordings", "Your cell, 2 recordings", "Your cell, 3 recordings (2)"],
        )
        self.load([cell_path(i) for i in CELL_LOADS])  # known: chosen again, not added again
        self.assertEqual(
            (self.card.battery_choice.currentIndex(), self.card.battery_choice.count()), (2, 5)
        )
        self.card.battery_choice.setCurrentIndex(0)
        self.assertIsNone(self.card.case().cell_profile)
        self.assertEqual(self.card.chain.endurance_min, before)

    def test_a_cell_that_refuses_the_airspeed_points_to_one_it_flies(self):
        self.assertEqual(self.card.chain_speed.value(), 11.5)
        self.load([cell_path(i) for i in CELL_LOADS])
        best = self.card.result.best_endurance_speed_m_s
        self.assertEqual(self.card.table.rowCount(), 0)
        self.assertRegex(
            self.card.status.text(),
            f"outside the fitted .* Press Best endurance speed for {best:.1f} m/s.$",
        )
        self.card.best.click()
        self.assertGreater(self.card.table.rowCount(), 0)
        self.assertNotIn("Press", self.card.status.text())
        self.card.inputs["motor_kv_rpm_per_v"].setValue(
            50
        )  # no airspeed is flown, so there is none to point to
        self.assertIn("The motor needs", self.card.status.text())
        self.assertNotIn("Press", self.card.status.text())

    def test_warnings_follow_the_check(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "warm.csv"
            rows = cell_discharge(4, capacity=2.2)
            path.write_text(
                "Time (s),Voltage (V),Current (A)\n"
                + "".join(f"{t},{v},{i}\n" for t, v, i in rows),
                encoding="utf-8",
            )
            self.load([cell_path(1), path])
        lines = self.card.battery_note.text().splitlines()
        self.assertIn("add a third recording", lines[1])
        self.assertRegex(lines[2], "^Warning: The 4.00 A recording delivered 2.2.. Ah, more than")

    def test_a_failed_or_cancelled_choice_changes_nothing(self):
        self.card.battery_choice.setCurrentIndex(1)
        before = self.card.case(), self.choices(), self.card.battery_note.text()
        paths = [cell_path(1), cell_path(4)]
        with tempfile.TemporaryDirectory() as folder:
            bad = Path(folder) / "bad.csv"
            bad.write_text("Time (s),Voltage (V),Current (A)\n0,4,1\n60,abc,1\n", encoding="utf-8")
            cases = (
                (([],), "No recordings were chosen."),
                ((paths, 3.0, False), "No cutoff was entered."),
                (([cell_path(1), bad],), "bad.csv, CSV line 3"),
                (([cell_path(1), Path(folder) / "gone.csv"],), "gone.csv could not be read"),
                ((paths[:1],), "Select 2 to 8"),
                ((paths, 2.0), "does not reach the 2.00 V cutoff"),
            )
            for arguments, message in cases:
                with self.subTest(message):
                    self.load(*arguments)
                    self.assertIn(message, self.card.status.text())
                    self.assertTrue(
                        self.card.status.text().endswith("The cell profile is unchanged.")
                    )
                    self.assertEqual(
                        (self.card.case(), self.choices(), self.card.battery_note.text()), before
                    )

    def test_export_holds_the_chosen_cell(self):
        from PySide6.QtWidgets import QFileDialog

        self.load([cell_path(i) for i in CELL_LOADS])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "sweep.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(path), "")):
                self.card.export.click()
            with path.open(encoding="utf-8", newline="") as handle:
                row = next(csv.DictReader(handle))
        self.assertEqual(row["battery_run"], "Your cell, 3 recordings")
        self.assertAlmostEqual(float(row["battery_withheld_current_a"]), 2, delta=0.01)

    def test_a_long_file_name_does_not_widen_the_card(self):
        self.app.processEvents()
        before = self.card.minimumSizeHint().width()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / ("a long name for a discharge at four amperes " * 2 + ".csv")
            path.write_bytes(cell_path(4).read_bytes())
            self.load([cell_path(1), path])
        self.app.processEvents()
        self.assertEqual(self.card.battery_choice.currentIndex(), 2)
        self.assertLessEqual(self.card.minimumSizeHint().width(), before)


if __name__ == "__main__":
    unittest.main()
