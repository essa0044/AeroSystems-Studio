import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

from aerostudio import cell_loads, endurance

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "endurance.md"


def tool():
    spec = importlib.util.spec_from_file_location("nasa_cells", ROOT / "tools" / "nasa_cells.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_at(currents, seconds, resistance, extra_v=0.0):
    """A discharge of the reference curve under the given loads, with a known resistance."""
    curve = endurance.reference_cell_curve()
    time = np.arange(0, seconds + 1, 10.0)
    current = np.interp(time, np.linspace(0, seconds, len(currents)), currents)
    charge = (
        np.concatenate(([0.0], np.cumsum(np.diff(time) * (current[1:] + current[:-1]) / 2))) / 3600
    )
    voltage = (
        np.interp(charge, curve.charge_ah, curve.voltage_v) - (current - 1) * resistance + extra_v
    )
    return cell_loads.LoadRun("RW3", 1, time, charge, voltage, current, np.full(time.size, 25.0))


class DataTests(unittest.TestCase):
    def test_every_run_is_a_full_discharge_to_the_cutoff_inside_the_chains_currents(self):
        runs = cell_loads.load_runs()
        self.assertEqual(
            {cell: len(found) for cell, found in runs.items()},
            dict.fromkeys(("RW3", "RW4", "RW5", "RW6"), 6),
        )
        for run in (run for found in runs.values() for run in found):
            with self.subTest(cell=run.cell, step=run.step):
                self.assertEqual((run.time_s[0], run.charge_ah[0]), (0, 0))
                self.assertTrue(
                    np.all(np.diff(run.time_s) > 0) and np.all(np.diff(run.charge_ah) >= 0)
                )
                self.assertGreater(run.voltage_v[0], 4.19)
                self.assertLessEqual(run.voltage_v[-1], 3.201)
                loads = run.current_a[run.current_a > cell_loads.LEAST_LOAD_A]
                self.assertGreater(loads.min(), 0.49)
                self.assertLess(loads.max(), endurance.MAX_CELL_CURRENT_A + 0.02)
                self.assertGreater(run.temperature_c.min(), 19.8)
                self.assertLess(run.temperature_c.max(), 42.4)
                # The charge was integrated before the thinning, so it need only be close to this coarser integral.
                coarse = (
                    np.sum(np.diff(run.time_s) * (run.current_a[1:] + run.current_a[:-1]) / 2)
                    / 3600
                )
                self.assertAlmostEqual(run.charge_ah[-1], coarse, delta=0.03)


class ResistanceTests(unittest.TestCase):
    def test_a_known_resistance_is_recovered_and_predicts_without_error(self):
        runs = [run_at((2.0, 3.5, 1.5), 1800, 0.15), run_at((0.5, 1.0, 4.0), 1500, 0.15)]
        self.assertAlmostEqual(cell_loads.fitted_resistance_ohm(runs), 0.15, places=12)
        result = cell_loads.check(runs[0], 0.15)
        self.assertAlmostEqual(result.rmse_v, 0, places=12)
        # 0.05 ohm less than the cell's makes the prediction too high by (I - 1 A) of it.
        wrong = cell_loads.check(run_at((3.0, 3.0), 600, 0.15), 0.10)
        self.assertAlmostEqual(wrong.bias_v, 2 * 0.05, places=12)
        self.assertAlmostEqual(wrong.rmse_v, 2 * 0.05, places=12)

    def test_the_last_load_goes_on_until_the_cutoff(self):
        curve = endurance.reference_cell_curve()
        run = run_at((2.0, 2.0), 1200, 0.12)
        target = endurance.CUTOFF_V + 0.12
        k = int(np.argmax(curve.voltage_v <= target))
        share = (curve.voltage_v[k - 1] - target) / (curve.voltage_v[k - 1] - curve.voltage_v[k])
        charge = curve.charge_ah[k - 1] + share * (curve.charge_ah[k] - curve.charge_ah[k - 1])
        self.assertAlmostEqual(
            cell_loads.check(run, 0.12).charge_error_ah, charge - 2.0 * 1200 / 3600, places=9
        )

    def test_a_prediction_that_reaches_the_cutoff_first_gives_less_charge(self):
        run = run_at(
            (2.0, 2.0), 3600, 0.12, extra_v=0.05
        )  # the cell holds more than predicted, to the end
        predicted = (
            np.interp(
                run.charge_ah,
                (curve := endurance.reference_cell_curve()).charge_ah,
                curve.voltage_v,
            )
            - 0.12
        )
        result = cell_loads.check(run, 0.12)
        at_cutoff = run.charge_ah[np.argmax(predicted <= endurance.CUTOFF_V)]
        self.assertEqual(result.charge_error_ah, at_cutoff - run.charge_ah[-1])
        self.assertLess(result.charge_error_ah, 0)
        self.assertAlmostEqual(result.bias_v, -0.05, places=12)

    def test_the_chain_uses_the_resistance_measured_on_its_own_cell(self):
        runs = cell_loads.load_runs()[cell_loads.REFERENCE_CELL]
        self.assertAlmostEqual(cell_loads.fitted_resistance_ohm(runs), 0.1185, delta=5e-5)
        self.assertEqual(
            round(cell_loads.fitted_resistance_ohm(runs), 2), endurance.CELL_RESISTANCE_OHM
        )
        alone = [cell_loads.fitted_resistance_ohm([run]) for run in runs]
        self.assertEqual((round(min(alone), 3), round(max(alone), 3)), (0.113, 0.123))

    def test_one_resistance_holds_at_every_load(self):
        curve = endurance.reference_cell_curve()
        compared = [cell_loads._at_load(run, curve) for run in cell_loads.load_runs()["RW3"]]
        shift, reference, voltage, held = (np.concatenate(values) for values in zip(*compared))
        error = reference - shift * endurance.CELL_RESISTANCE_OHM - voltage
        loads = np.round(2 * (shift + 1)) / 2
        mean_mv = {
            load: 1000 * np.average(error[loads == load], weights=held[loads == load])
            for load in np.unique(loads)
        }
        self.assertEqual(list(mean_mv), [0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0])
        self.assertLess(
            max(map(abs, mean_mv.values())), 18
        )  # "within 18 mV of the mean at each load" in the guide

    def test_each_discharge_is_predicted_from_the_other_five(self):
        runs = cell_loads.load_runs()["RW3"]
        results = cell_loads.checks("RW3")
        for run, result in zip(runs, results, strict=True):
            others = [other for other in runs if other.step != run.step]
            self.assertEqual(result.resistance_ohm, cell_loads.fitted_resistance_ohm(others))
            self.assertIs(result.run, run)
        self.assertEqual(
            {result.resistance_ohm for result in cell_loads.checks("RW6")},
            {endurance.CELL_RESISTANCE_OHM},
        )


class GuideTests(unittest.TestCase):
    def test_the_guides_table(self):
        guide = GUIDE.read_text(encoding="utf-8")
        for cell, label in (
            ("RW3", "RW3, each discharge withheld"),
            ("RW4", "RW4"),
            ("RW5", "RW5"),
            ("RW6", "RW6"),
        ):
            errors = cell_loads.errors(cell)
            row = f"| {label} | {errors['load_voltage_rmse_mv']:.0f} mV | {errors['load_charge_error_percent']:+.1f} % |"
            self.assertTrue(row in guide, row)


class ToolTests(unittest.TestCase):
    def test_a_discharge_is_every_load_between_two_other_steps(self):
        module = tool()
        comments = (
            "reference discharge",
            "discharge (random walk)",
            "rest (random walk)",
            "discharge (random walk)",
            "charge (after random walk discharge)",
            "discharge (random walk)",
        )
        steps = [SimpleNamespace(comment=comment) for comment in comments]
        self.assertEqual(
            [(number, len(run)) for number, run in module.load_runs(steps)], [(2, 3), (6, 1)]
        )

    def test_the_charge_comes_from_every_sample_and_the_last_one_is_kept(self):
        module = tool()
        time = np.arange(0.0, 24.0)
        current = np.where(
            np.arange(24) % 2, 3.0, 1.0
        )  # thinned to every tenth sample, this would look like 1 A
        step = SimpleNamespace(
            comment="discharge (random walk)",
            time=100 + time,
            voltage=np.full(24, 3.7),
            current=current,
            temperature=np.full(24, 21.5),
        )
        rows = [row.split(",") for row in module.load_rows("RW9", [step])]
        self.assertEqual([row[2] for row in rows], ["0.00", "10.00", "20.00", "23.00"])
        self.assertAlmostEqual(float(rows[-1][3]), 23 * 2.0 / 3600, places=5)
        self.assertEqual(rows[-1][4:], ["3.700", "3.000", "21.50"])


if __name__ == "__main__":
    unittest.main()
