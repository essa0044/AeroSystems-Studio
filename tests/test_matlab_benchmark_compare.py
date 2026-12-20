"""Check recorded MATLAB outputs and exercise error cases with GNU Octave fixtures."""

import csv
import io
import json
import unittest

from tools import benchmarks as b
from tools import matlab_benchmark_compare as m


def fixture(key):
    case = b.CASES[key]
    recorded = b.record()["cases"][key]["runs"]["octave"]["summary"]
    rows = list(csv.reader(b.result_path(case, "octave").read_text(encoding="utf-8").splitlines()))
    rows[0] = m.HEADERS[key]
    return case, rows, dict(recorded)


def as_csv(rows):
    stream = io.StringIO(newline="")
    csv.writer(stream, lineterminator="\n").writerows(rows)
    return stream.getvalue()


class MatlabBenchmarkCompareTests(unittest.TestCase):
    def test_recorded_matlab_run_reproduces_the_comparison(self):
        folder = b.RESULTS / "matlab"
        saved = json.loads((folder / "comparison.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["commit"], "712f185340998710f8704c72f098d9def7b4e2fb")
        self.assertEqual(set(saved["cases"]), set(b.CASES))
        for key, case in b.CASES.items():
            run = saved["cases"][key]
            self.assertEqual(run["inputs"], b.inputs(case))
            self.assertEqual(run["script_sha256"], b.sha256(b.script_path(case)))
            points = folder / f"{key}-points.csv"
            own = folder / f"{key}-summary.csv"
            self.assertEqual(run["points_sha256"], b.sha256(points))
            self.assertEqual(run["summary_sha256"], b.sha256(own))
            result = m.compare(
                case, points.read_text(encoding="utf-8"), m.summary(own.read_text(encoding="utf-8"))
            )
            for metric, actual in result.items():
                with self.subTest(case=key, metric=metric):
                    if isinstance(actual, float):
                        self.assertAlmostEqual(actual, run[metric], delta=1e-12)
                    else:
                        self.assertEqual(actual, run[metric])

    def test_octave_fixture_matches_both_present_studio_cases(self):
        for key, counts in {"cyclone-drive": (70, 87), "x8-voltage": (1469, 1629)}.items():
            with self.subTest(case=key):
                case, rows, summary = fixture(key)
                found = m.compare(case, as_csv(rows), summary, require_matlab=False)
                self.assertEqual((found["supported"], found["points"]), counts)
                self.assertLess(found["largest_difference_from_studio"], 1e-10)
                self.assertTrue(found["interpreter"].startswith("GNU Octave "))

    def test_cli_checker_rejects_octave_as_matlab(self):
        case, rows, summary = fixture("cyclone-drive")
        with self.assertRaisesRegex(ValueError, "Expected output from MATLAB"):
            m.compare(case, as_csv(rows), summary)

    def test_catches_changed_rejection_reason(self):
        case, rows, summary = fixture("cyclone-drive")
        rejected = next(row for row in rows[1:] if row[2])
        rejected[2] = "rpm"
        with self.assertRaisesRegex(ValueError, "1 support or reason mismatches"):
            m.compare(case, as_csv(rows), summary, require_matlab=False)

    def test_catches_large_finite_error_and_nonfinite_prediction(self):
        case, rows, summary = fixture("x8-voltage")
        scored = next(row for row in rows[1:] if row[1])
        for number, error in [("42", "prediction difference"), ("NaN", "non-finite prediction")]:
            with self.subTest(number=number):
                scored[1] = number
                with self.assertRaisesRegex(ValueError, error):
                    m.compare(case, as_csv(rows), summary, require_matlab=False)

    def test_catches_repeated_or_misordered_keys(self):
        case, rows, summary = fixture("x8-voltage")
        rows[1], rows[2] = rows[2], rows[1]
        with self.assertRaisesRegex(ValueError, "point keys"):
            m.compare(case, as_csv(rows), summary, require_matlab=False)

    def test_rejects_missing_or_inaccurate_summaries(self):
        case, rows, summary = fixture("x8-voltage")
        del summary["rmse_v"]
        with self.assertRaisesRegex(ValueError, "missing or invalid rmse_v"):
            m.compare(case, as_csv(rows), summary, require_matlab=False)
        summary["rmse_v"] = "0.5"
        with self.assertRaisesRegex(ValueError, "rmse_v mismatch"):
            m.compare(case, as_csv(rows), summary, require_matlab=False)

    def test_rejects_duplicate_summary_metrics(self):
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            m.summary("quantity,value\nrmse_v,1\nrmse_v,2\n")


if __name__ == "__main__":
    unittest.main()
