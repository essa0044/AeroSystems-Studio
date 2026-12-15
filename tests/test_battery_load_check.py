import csv
import unittest
from aerostudio import battery_load_check as check


class BatteryLoadCheckTests(unittest.TestCase):
    def test_linear_interpolation_and_exact_rmse(self):
        low = [(0.0, 4.0), (20.0, 2.5)]
        high = [(0.0, 4.0), (5.0, 2.5)]
        measured = [(0.0, 4.1), (10.0, 2.6)]
        result = check.compare_traces(low, high, measured)
        self.assertAlmostEqual(result.predicted_cutoff_s, 10.0)
        self.assertAlmostEqual(result.cutoff_error_s, 0.0)
        self.assertAlmostEqual(result.rmse_v, 0.1)

    def test_reject_invalid_traces(self):
        with self.assertRaises(ValueError):
            check.compare_traces(
                [(0, 4), (0, 2.5)], [(0, 4), (5, 2.5)], [(0, 4), (10, 2.5)]
            )

    def test_four_measured_cells(self):
        results = check.all_checks()
        self.assertEqual([x.cell for x in results], ["R1", "R2", "R3", "R4"])
        self.assertTrue(all(abs(x.cutoff_error_s) < 200 for x in results))
        self.assertTrue(all(0 < x.rmse_v < 0.3 for x in results))

    def test_first_cutoff_sample_is_last_for_all_recordings(self):
        traces = {}
        with check.DATA.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                traces.setdefault((row["cell"], row["nominal_rate"]), []).append(
                    float(row["voltage_v"])
                )
        self.assertEqual(len(traces), 12)
        for key, voltages in traces.items():
            with self.subTest(trace=key):
                self.assertGreater(min(voltages[:-1]), 2.5)
                self.assertLessEqual(voltages[-1], 2.5)

    def test_prediction_does_not_depend_on_held_out_trace(self):
        low = [(0.0, 4.0), (20.0, 2.5)]
        high = [(0.0, 4.0), (5.0, 2.5)]
        first = check.compare_traces(low, high, [(0.0, 4.0), (10.0, 2.5)])
        altered = check.compare_traces(low, high, [(0.0, 3.8), (9.0, 2.5)])
        self.assertEqual(first.predicted_cutoff_s, altered.predicted_cutoff_s)
        self.assertNotEqual(first.cutoff_error_s, altered.cutoff_error_s)
        self.assertNotEqual(first.rmse_v, altered.rmse_v)


if __name__ == "__main__":
    unittest.main()
