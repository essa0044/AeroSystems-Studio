"""Reproduce the recorded-discharge holdout with Python's standard library."""

import argparse
import csv
import hashlib
import io
import json
import math
import statistics
import sys
from bisect import bisect_right
from itertools import pairwise
from pathlib import Path

HEADER = ["time (s)", "voltage (V)", "current (A)", "temperature (°C)"]
LOAD_THRESHOLD_A = 1.0
REST_LIMIT_A = 0.1
NAMES = ("discharge-1.csv", "discharge-2.csv", "discharge-3.csv")
DATA = Path(__file__).with_name("data") / "controlled_bench"
MAX_BYTES = 256 * 1024


def read_run(path):
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{path.name}: file exceeds {MAX_BYTES} bytes")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        if next(reader, None) != HEADER:
            raise ValueError(f"{path.name}: expected {HEADER}")
        rows = [tuple(map(float, row)) for row in reader]
    except (csv.Error, ValueError) as exc:
        raise ValueError(f"{path.name}: invalid trace CSV ({exc})") from exc
    if not rows or any(len(row) != 4 or not all(map(math.isfinite, row)) for row in rows):
        raise ValueError(f"{path.name}: expected four finite quantities per row")
    if rows[0][0] != 0 or any(
        not (0 <= t <= 86_400 and 0 <= v <= 5 and -5 <= i <= 5 and -40 <= temp <= 85)
        for t, v, i, temp in rows
    ):
        raise ValueError(f"{path.name}: measurements outside the PHET discharge reader bounds")
    if any(right[0] <= left[0] for left, right in pairwise(rows)):
        raise ValueError(f"{path.name}: times must be strictly increasing")
    loaded = [i for i, row in enumerate(rows) if row[2] > LOAD_THRESHOLD_A]
    if len(loaded) < 2:
        raise ValueError(f"{path.name}: expected at least two loaded rows")
    start, stop = loaded[0], loaded[-1]
    if start == 0 or stop == len(rows) - 1 or len(loaded) != stop - start + 1:
        raise ValueError(f"{path.name}: expected one contiguous discharge bracketed by rests")
    if any(abs(row[2]) > REST_LIMIT_A for row in (*rows[:start], *rows[stop + 1 :])):
        raise ValueError(f"{path.name}: discharge rests must be within {REST_LIMIT_A:g} A of zero")
    segment = rows[start : stop + 1]
    first_time = segment[0][0]
    time = [row[0] - first_time for row in segment]
    voltage = [row[1] for row in segment]
    summary = {
        "file": path.name,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "row_count": len(rows),
        "loaded_row_count": len(segment),
        "first_loaded_s_from_file_start": first_time,
        "first_loaded_voltage_v": voltage[0],
        "last_loaded_voltage_v": voltage[-1],
        "median_loaded_current_a": statistics.median(row[2] for row in segment),
        "loaded_temperature_range_c": [
            min(row[3] for row in segment),
            max(row[3] for row in segment),
        ],
        "cutoff_switch_bracket_s_from_first_loaded_sample": [
            time[-1],
            rows[stop + 1][0] - first_time,
        ],
    }
    return (time, voltage), summary


def voltage_at(curve, time):
    times, voltage = curve
    right = bisect_right(times, time)
    if time == times[-1]:
        return voltage[-1]
    if right == 0 or right == len(times):
        raise ValueError("Voltage interpolation outside measured support")
    left = right - 1
    fraction = (time - times[left]) / (times[right] - times[left])
    return voltage[left] + fraction * (voltage[right] - voltage[left])


def compare(reference, holdout):
    curves = [item[0] for item in (*reference, holdout)]
    common_end = min(times[-1] for times, _ in curves)
    knots = sorted({common_end} | {t for times, _ in curves for t in times if t <= common_end})
    errors = [
        statistics.fmean(voltage_at(curve, t) for curve in curves[:2]) - voltage_at(curves[2], t)
        for t in knots
    ]
    integral = math.fsum(
        (right_t - left_t) * (a * a + a * b + b * b) / 3
        for left_t, right_t, a, b in zip(knots, knots[1:], errors, errors[1:])
    )
    key = "cutoff_switch_bracket_s_from_first_loaded_sample"
    reference_bracket = [
        statistics.fmean(record[1][key][side] for record in reference) for side in (0, 1)
    ]
    observed_bracket = holdout[1][key]
    return {
        "reference_files": list(NAMES[:2]),
        "held_out_file": NAMES[2],
        "common_loaded_interval_s": [0.0, common_end],
        "reference_cutoff_switch_bracket_s": reference_bracket,
        "observed_cutoff_switch_bracket_s": observed_bracket,
        "cutoff_switch_time_error_s": (
            statistics.fmean(reference_bracket) - statistics.fmean(observed_bracket)
        ),
        "cutoff_switch_time_error_bracket_s": [
            reference_bracket[0] - observed_bracket[1],
            reference_bracket[1] - observed_bracket[0],
        ],
        "time_weighted_voltage_rmse_mv": 1000 * math.sqrt(integral / common_end),
    }


def report(directory=DATA):
    """Return the two-reference/one-holdout comparison from bundled or equivalent CSVs."""
    runs = [read_run(Path(directory) / name) for name in NAMES]
    return {"runs": [item[1] for item in runs], "holdout": compare(runs[:2], runs[2])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "input",
        type=Path,
        nargs="?",
        default=DATA,
        help="Directory holding the three discharge CSVs. Defaults to bundled evidence.",
    )
    args = parser.parse_args(argv)
    try:
        print(json.dumps(report(args.input), indent=2, allow_nan=False))
    except (OSError, ValueError) as exc:
        print(f"Controlled bench comparison: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
