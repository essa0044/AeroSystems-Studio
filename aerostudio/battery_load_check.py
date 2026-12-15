"""Held-out 1C discharge comparison for four measured DMEGC cells."""

import csv
from dataclasses import dataclass
from math import isfinite, sqrt
from pathlib import Path

import numpy as np

DATA = Path(__file__).with_name("data") / "dmegc" / "constant-discharge.csv"
LOW_A, TARGET_A, HIGH_A = 1.3, 2.6, 5.2
WEIGHT = (TARGET_A - LOW_A) / (HIGH_A - LOW_A)


@dataclass(frozen=True)
class Result:
    cell: str
    predicted_cutoff_s: float
    measured_cutoff_s: float
    cutoff_error_s: float
    common_s: float
    rmse_v: float


def _trace(points):
    arr = np.asarray(points, dtype=float)
    if (
        arr.ndim != 2
        or arr.shape[1] != 2
        or len(arr) < 2
        or not np.isfinite(arr).all()
        or arr[0, 0] != 0
        or np.any(np.diff(arr[:, 0]) <= 0)
    ):
        raise ValueError(
            "Trace must contain finite, strictly increasing times starting at zero"
        )
    return arr


def compare_traces(low, high, measured, *, cell=""):
    """Predict at 2.6 A using only outer loads; compare with the held-out trace.

    Cutoff is the last sample of each source discharge, recorded at about 2.5 V.
    Predicted capacity and normalized-progress voltage vary linearly with current.
    """
    low, high, measured = map(_trace, (low, high, measured))
    predicted_s = (
        (1 - WEIGHT) * low[-1, 0] * LOW_A + WEIGHT * high[-1, 0] * HIGH_A
    ) / TARGET_A
    common_s = min(predicted_s, measured[-1, 0])
    # Merge every piecewise-linear breakpoint; integrate squared residual exactly.
    knots = np.unique(
        np.concatenate(
            (
                [0.0, common_s],
                low[:, 0] / low[-1, 0] * predicted_s,
                high[:, 0] / high[-1, 0] * predicted_s,
                measured[:, 0],
            )
        )
    )
    knots = knots[(knots >= 0) & (knots <= common_s)]
    frac = knots / predicted_s
    prediction = (1 - WEIGHT) * np.interp(
        frac, low[:, 0] / low[-1, 0], low[:, 1]
    ) + WEIGHT * np.interp(frac, high[:, 0] / high[-1, 0], high[:, 1])
    observed = np.interp(knots, measured[:, 0], measured[:, 1])
    residual = prediction - observed
    a, b = residual[:-1], residual[1:]
    mse = np.sum(np.diff(knots) * (a * a + a * b + b * b) / 3) / common_s
    return Result(
        cell,
        float(predicted_s),
        float(measured[-1, 0]),
        float(predicted_s - measured[-1, 0]),
        float(common_s),
        sqrt(mse),
    )


def all_checks(path=DATA):
    """Return comparisons for R1–R4 in fixed order from the bundled measured CSV."""
    traces = {}
    with Path(path).open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            key = row["cell"].removeprefix("Exp25_")
            rate = row["nominal_rate"]
            t, v = float(row["time_s"]), float(row["voltage_v"])
            if not (isfinite(t) and isfinite(v)):
                raise ValueError("Non-finite measurement")
            traces.setdefault((key, rate), []).append((t, v))
    return tuple(
        compare_traces(
            traces[(cell, "0.5C")],
            traces[(cell, "2C")],
            traces[(cell, "1C")],
            cell=cell,
        )
        for cell in ("R1", "R2", "R3", "R4")
    )


if __name__ == "__main__":
    for result in all_checks():
        print(result)
