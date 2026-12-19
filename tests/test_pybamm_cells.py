"""Optional PyBaMM cell models beside the measured battery lab (roadmap 2.2).

The comparison, the run's conditions and the labels are tested without PyBaMM. The runs themselves need the
optional extra, which CI's coverage job installs; without it, those tests skip.
"""

import subprocess
import sys
import time
import tomllib
import unittest
from math import sqrt
from pathlib import Path
from unittest.mock import patch

import numpy as np

from aerostudio import measured_battery as lab, pybamm_cells as cells

ROOT = Path(__file__).resolve().parents[1]
SAMPLE_CITATION = "[1] A. Author. A cited paper. Journal, 2020."


def trace(times, volts, current=1.0, temperatures=None):
    temperatures = temperatures if temperatures is not None else [None] * len(times)
    samples = tuple(
        lab.Sample(float(t), float(v), float(i), c)
        for t, v, i, c in zip(times, volts, np.broadcast_to(current, len(times)), temperatures)
    )
    return lab.Trace("synthetic", samples, "0" * 64)


def run(times, volts, citations=(SAMPLE_CITATION,)):
    return cells.Discharge(
        cells.PARAMETER_SETS[0],
        tuple(times),
        tuple(volts),
        citations,
        1.0,
        24.0,
        "0.0",
    )


class CompareTests(unittest.TestCase):
    def test_a_constant_offset_on_different_samplings(self):
        model_t = np.arange(0, 12_001, 70.0)
        measured_t = np.arange(0, 12_001, 100.0)
        result = cells.compare(model_t, 4.2 - 1e-4 * model_t, measured_t, 4.19 - 1e-4 * measured_t)
        # PyBaMM crosses 3.20 V at 10,000 s, the measurement at 9,900 s, which ends the shared time.
        self.assertAlmostEqual(result.model_cutoff_s, 10_000, places=6)
        self.assertAlmostEqual(result.measured_cutoff_s, 9_900, places=6)
        self.assertAlmostEqual(result.cutoff_difference_s, 100, places=6)
        self.assertAlmostEqual(result.shared_s, 9_900, places=6)
        self.assertAlmostEqual(result.rmse_v, 0.010, places=9)
        self.assertAlmostEqual(result.bias_v, 0.010, places=9)

    def test_a_linear_residual_without_a_cutoff(self):
        times = np.linspace(0, 3_600, 7)
        result = cells.compare(times, np.full(7, 4.0), times, 4.0 - 0.03 * times / 3_600)
        self.assertAlmostEqual(result.rmse_v, 0.03 / sqrt(3), places=12)
        self.assertAlmostEqual(result.bias_v, 0.015, places=12)
        self.assertIsNone(result.cutoff_difference_s)
        self.assertEqual(result.shared_s, 3_600)

    def test_traces_without_shared_time_are_refused(self):
        with self.assertRaisesRegex(ValueError, "share no time"):
            cells.compare([0, 10], [3.0, 2.9], [0, 10], [4.0, 3.9])

    def test_a_discharge_against_a_lab_trace(self):
        times = np.arange(0, 9_001, 60.0)
        model = run(times, 4.15 - 0.95 * times / 9_000)
        measured = trace(times, 4.10 - 0.95 * times / 9_000)
        result = cells.compare_trace(model, measured)
        self.assertAlmostEqual(result.rmse_v, 0.05, places=9)
        self.assertAlmostEqual(result.cutoff_difference_s, 9_000 - measured.cutoff_s, places=6)


class ConditionsTests(unittest.TestCase):
    def test_time_weighted_current_and_temperature_up_to_the_cutoff(self):
        times = [0, 100, 200, 300]
        measured = trace(
            times,
            [4.1, 4.0, 3.9, 3.8],
            current=[1.0, 1.0, 1.03, 1.03],
            temperatures=[20.0, 22.0, 24.0, 26.0],
        )
        current, temperature, recorded = cells.conditions(measured)
        self.assertAlmostEqual(current, (1.0 * 100 + 1.015 * 100 + 1.03 * 100) / 300)
        self.assertAlmostEqual(temperature, 23.0)
        self.assertTrue(recorded)

    def test_an_unrecorded_temperature_runs_at_25_c(self):
        current, temperature, recorded = cells.conditions(trace([0, 60], [4.1, 4.0]))
        self.assertEqual(
            (current, temperature, recorded), (1.0, cells.DEFAULT_TEMPERATURE_C, False)
        )


class LabelTests(unittest.TestCase):
    def test_every_label_names_the_cell_and_says_it_is_a_different_one(self):
        for cell in cells.PARAMETER_SETS:
            with self.subTest(cell.key):
                self.assertIn(cell.key, cell.label)
                self.assertIn(cell.cell, cell.label)
                self.assertIn("a different cell", cell.label)
        times = np.arange(0, 9_001, 60.0)
        model = run(times, 4.15 - 0.95 * times / 9_000)
        result = cells.compare_trace(model, trace(times, 4.10 - 0.95 * times / 9_000))
        self.assertIn("A different cell from the measured one", cells.run_text(model))
        line = cells.result_text(model, result)
        self.assertTrue(line.startswith(model.cell.label))
        self.assertRegex(line, r"PyBaMM − measured \+\d+\.\d\d min · voltage RMSE 50\.0 mV")
        self.assertIn("not fitted to these runs", cells.limits_text(model))
        self.assertTrue(cells.limits_text(model).endswith(SAMPLE_CITATION))
        unreached = cells.compare([0, 60], [4.1, 4.0], [0, 60], [4.1, 3.9])
        self.assertIn("PyBaMM cutoff not reached", cells.result_text(model, unreached))


class ExtraTests(unittest.TestCase):
    def test_available_needs_pybamm_and_pybtex(self):
        with patch("importlib.util.find_spec", return_value=None):
            self.assertFalse(cells.available())

    def test_looking_for_the_extra_imports_nothing(self):
        code = (
            "import sys; from aerostudio import pybamm_cells; pybamm_cells.available(); "
            "print(sorted({'pybamm', 'pybtex'} & set(sys.modules)))"
        )
        out = subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True
        )
        self.assertEqual(out.stdout.strip(), "[]")

    def test_the_extra_is_pinned_optional_and_only_the_coverage_job_installs_it(self):
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        (requirement,) = project["project"]["optional-dependencies"][cells.EXTRA]
        self.assertRegex(requirement, r"^pybamm\[cite\]==\d+(\.\d+)+$")
        workflow = (ROOT / ".github/workflows/check.yml").read_text(encoding="utf-8")
        self.assertEqual(workflow.count(f'"{requirement}"'), 1)
        for path in ("requirements.txt", "tools/windows/studio.spec"):
            with self.subTest(path):
                self.assertNotIn("pybamm", (ROOT / path).read_text(encoding="utf-8").lower())


@unittest.skipUnless(cells.available(), "needs the optional pybamm extra")
class PyBaMMRunTests(unittest.TestCase):
    """The worked comparison in docs/pybamm-cells.md: each set against RW3 step 945."""

    # PyBaMM − measured cutoff (min) and voltage RMSE (mV) at RW3 step 945's 1.00 A and 24.2 °C.
    WORKED = {"Chen2020": (163.84, 280.0), "Ai2020": (31.79, 119.6)}
    AUTHORS = {"Chen2020": "Chang-Hui Chen", "Ai2020": "Weilong Ai"}

    def test_each_set_discharges_at_the_lab_current_to_the_cutoff(self):
        import pybamm

        measured = lab.reference_traces()["945"]
        current, temperature, recorded = cells.conditions(measured)
        self.assertTrue(recorded)
        self.assertAlmostEqual(current, lab.NOMINAL_A, delta=lab.CURRENT_TOLERANCE_A)
        for cell in cells.PARAMETER_SETS:
            with self.subTest(cell.key):
                started = time.perf_counter()
                result = cells.discharge(cell, current, temperature)
                self.assertLess(time.perf_counter() - started, 60)
                self.assertEqual((result.current_a, result.temperature_c), (current, temperature))
                self.assertEqual(result.version, pybamm.__version__)
                self.assertAlmostEqual(result.voltage_v[-1], lab.CUTOFF_V, places=3)
                nominal = pybamm.ParameterValues(cell.key)["Nominal cell capacity [A.h]"]
                self.assertEqual(cell.capacity_ah, nominal)
                # The charge to 3.20 V is within 10 % of PyBaMM's nominal capacity.
                delivered_ah = current * result.time_s[-1] / 3600
                self.assertLess(abs(delivered_ah / nominal - 1), 0.10)
                self.assertTrue(result.citations)
                self.assertTrue(any(self.AUTHORS[cell.key] in c for c in result.citations))
                comparison = cells.compare_trace(result, measured)
                difference_min, rmse_mv = self.WORKED[cell.key]
                self.assertAlmostEqual(
                    comparison.cutoff_difference_s / 60, difference_min, delta=0.1
                )
                self.assertAlmostEqual(comparison.rmse_v * 1000, rmse_mv, delta=1)
                self.assertAlmostEqual(comparison.shared_s, measured.cutoff_s, places=6)


if __name__ == "__main__":
    unittest.main()
