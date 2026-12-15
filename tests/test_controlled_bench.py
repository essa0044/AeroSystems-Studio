import csv
import tempfile
import unittest
from pathlib import Path

from aerostudio import controlled_bench


class ControlledBenchTests(unittest.TestCase):
    def test_bundled_reference_reproduces_the_recorded_holdout(self):
        report = controlled_bench.report()
        held = report["holdout"]
        self.assertEqual(held["held_out_file"], "discharge-3.csv")
        self.assertEqual([run["row_count"] for run in report["runs"]], [390, 390, 390])
        self.assertEqual(held["common_loaded_interval_s"], [0.0, 2405.9212])
        self.assertAlmostEqual(held["time_weighted_voltage_rmse_mv"], 2.1066799989, places=9)
        self.assertAlmostEqual(held["cutoff_switch_time_error_s"], -0.1047, places=9)

    def test_voltage_interpolation_refuses_extrapolation(self):
        curve = ([0.0, 2.0], [3.2, 2.2])
        self.assertAlmostEqual(controlled_bench.voltage_at(curve, 1.0), 2.7)
        for time in (-0.01, 2.01):
            with self.assertRaisesRegex(ValueError, "outside"):
                controlled_bench.voltage_at(curve, time)

    def test_refuses_a_second_loaded_block(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "trace.csv"
            with path.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(controlled_bench.HEADER)
                writer.writerows((t, 3.2, i, 25) for t, i in enumerate((0, 1.6, 0, 1.6, 0)))
            with self.assertRaisesRegex(ValueError, "one contiguous"):
                controlled_bench.read_run(path)
