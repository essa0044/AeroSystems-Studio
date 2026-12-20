"""Verify MATLAB-generated benchmark CSVs against Studio without writing results to git."""

import argparse
import csv
import json
from statistics import fmean
from math import isclose, isfinite
from pathlib import Path

from tools import benchmarks as b

HEADERS = {
    "cyclone-drive": ["start_s", "predicted_w", "exclusion", "extrapolated_w"],
    "x8-voltage": ["key", "predicted_v", "reason"],
}
LIMIT = {"cyclone-drive": 1e-8, "x8-voltage": 1e-9}


def rows(text):
    return list(csv.reader(text.splitlines()))


def summary(text):
    data = rows(text)
    if not data or data[0] != ["quantity", "value"]:
        raise ValueError("Invalid benchmark summary header.")
    if any(len(row) != 2 or not all(row) for row in data[1:]):
        raise ValueError("Invalid benchmark summary row.")
    values = dict(data[1:])
    if len(values) != len(data) - 1:
        raise ValueError("Duplicate benchmark summary quantity.")
    return values


def compare(case, points_text, values, *, require_matlab=True):
    """Check all saved points, reasons and summaries before reporting aggregate parity."""
    if require_matlab and not values.get("interpreter", "").startswith("MATLAB "):
        raise ValueError("Expected output from MATLAB, not GNU Octave or an unidentified runtime.")

    header = HEADERS[case.key]
    data = rows(points_text)
    reference = b.studio(case)
    if not data or data[0] != header or any(len(row) != len(header) for row in data[1:]):
        raise ValueError(f"{case.key}: malformed points CSV.")
    if [row[0] for row in data[1:]] != [point.key for point in reference.points]:
        raise ValueError(f"{case.key}: point keys missing, repeated or out of order.")
    found = b.read_points("matlab" if require_matlab else "fixture", case, points_text, values)
    if any(point.predicted is not None and not isfinite(point.predicted) for point in found.points):
        raise ValueError(f"{case.key}: non-finite prediction.")
    largest, support_differences = b.agreement(found.points, reference.points)
    if support_differences or largest > LIMIT[case.key]:
        raise ValueError(
            f"{case.key}: prediction difference {largest:g}; "
            f"{len(support_differences)} support or reason mismatches."
        )

    score = b.score(found.points)
    rejected = dict(score.rejected)
    if case.key == "cyclone-drive":
        expected = {
            "seconds": score.points,
            "supported": score.supported,
            "rejected_airspeed": rejected.get("airspeed", 0),
            "rejected_rpm": rejected.get("rpm", 0),
            "mean_measured_w": fmean(p.measured for p in found.points if p.predicted is not None),
            "bias_w": score.bias,
            "rmse_w": score.rmse,
        }
    else:
        clips = b.measurement_checks.x8_clips()
        expected = {
            "training_clips": sum(clip.split == "training" for clip in clips),
            "validation_clips": sum(clip.split == "validation" for clip in clips),
            "scored": score.supported,
            "bias_v": score.bias,
            "rmse_v": score.rmse,
            **reference.summary,
        }
    for key, wanted in expected.items():
        try:
            actual = float(values[key])
        except (KeyError, ValueError) as error:
            raise ValueError(f"{case.key}: missing or invalid {key}.") from error
        if not isfinite(actual) or not isclose(
            actual, wanted, rel_tol=b.SUMMARY_TOLERANCE, abs_tol=1e-14
        ):
            raise ValueError(f"{case.key}: {key} mismatch ({actual:g} vs {wanted:g}).")

    return {
        "interpreter": values.get("interpreter"),
        "unit": "W" if case.key == "cyclone-drive" else "V",
        "points": score.points,
        "supported": score.supported,
        "rejected": rejected,
        "bias": score.bias,
        "rmse": score.rmse,
        "largest_difference_from_studio": largest,
        "max_allowed_difference": LIMIT[case.key],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "folder", type=Path, help="Directory holding the MATLAB points and summary CSVs"
    )
    args = parser.parse_args()
    result = {"format": "aerostudio.matlab-benchmark.v1", "commit": b._commit(), "cases": {}}
    for key, case in b.CASES.items():
        inputs = b.inputs(case)
        points = args.folder / f"{key}-points.csv"
        own = args.folder / f"{key}-summary.csv"
        metrics = compare(
            case, points.read_text(encoding="utf-8"), summary(own.read_text(encoding="utf-8"))
        )
        result["cases"][key] = {
            **metrics,
            "inputs": inputs,
            "attribution": b.attribution(case),
            "script_sha256": b.sha256(b.script_path(case)),
            "points_sha256": b.sha256(points),
            "summary_sha256": b.sha256(own),
        }
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
