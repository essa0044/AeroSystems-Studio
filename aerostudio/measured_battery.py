"""Comparison of independently recorded constant-current Li-ion discharges."""

import csv
import hashlib
import io
import json
from dataclasses import asdict, dataclass
from math import isfinite, sqrt
from pathlib import Path

import numpy as np

from . import __version__

LAB_VERSION = 1
CUTOFF_V = 3.2
NOMINAL_A = 1.0
CURRENT_TOLERANCE_A = 0.05
DATA = Path(__file__).with_name("data") / "measured-battery-reference.csv"
SOURCE = "https://data.nasa.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk"
NASA_RUNS = {
    "3": "NASA RW3 step 3 (30 Dec 2013, 00:42:36)",
    "5": "NASA RW3 step 5 (30 Dec 2013, 05:43:27)",
    "945": "NASA RW3 step 945 (6 Jan 2014, 01:03:45)",
}
HEADER = ["time_s", "voltage_v", "current_a"]
TEMPERATURE = "temperature_c"
MAX_CSV_BYTES = 2_000_000
MAX_ROWS = 20_000
METHOD = "Piecewise-linear same-cell baseline from the earlier run, on elapsed loaded time."
BOUNDS = (
    "One cell, full-charge starts, room temperature, 1.00 A discharge and 3.20 V cutoff. "
    "Comparison covers shared time only, with no extrapolation or temperature/aging adjustment. "
    "One held-out run cannot establish a prediction interval."
)


@dataclass(frozen=True)
class Sample:
    time_s: float
    voltage_v: float
    current_a: float
    temperature_c: float | None = None


@dataclass(frozen=True)
class Trace:
    name: str
    samples: tuple[Sample, ...]
    sha256: str
    source: str = ""

    @property
    def cutoff_s(self) -> float | None:
        for before, after in zip(self.samples, self.samples[1:]):
            if after.voltage_v <= CUTOFF_V:
                fraction = (before.voltage_v - CUTOFF_V) / (before.voltage_v - after.voltage_v)
                return before.time_s + fraction * (after.time_s - before.time_s)
        return None

    @property
    def temperature(self) -> str:
        recorded = [point.temperature_c for point in self.samples if point.temperature_c is not None]
        if not recorded:
            return "cell temperature unrecorded"
        return f"cell sensor {min(recorded):.2f} to {max(recorded):.2f} °C"


@dataclass(frozen=True)
class Comparison:
    baseline: Trace
    measured: Trace
    common_s: float
    residual: tuple[tuple[float, float], ...]
    bias_v: float
    rmse_v: float
    max_error_v: float

    @property
    def cutoff_error_s(self) -> float | None:
        predicted = self.baseline.cutoff_s
        observed = self.measured.cutoff_s
        return None if predicted is None or observed is None else predicted - observed


def _trace(name, rows, sha256, source="") -> Trace:
    samples = []
    for number, row in enumerate(rows, start=2):
        if len(samples) >= MAX_ROWS:
            raise ValueError(f"{name} exceeds {MAX_ROWS:,} samples.")
        try:
            t, v, a, *temperature = map(float, row)
        except ValueError as exc:
            raise ValueError(f"{name}, row {number} requires numeric time, voltage, current and optional temperature.") from exc
        if len(row) not in (3, 4) or not all(isfinite(x) for x in (t, v, a, *temperature)):
            raise ValueError(f"{name}, row {number} has missing, extra or non-finite fields.")
        if t < 0 or t > 18_000 or (samples and t <= samples[-1].time_s) or (not samples and t != 0):
            raise ValueError(f"{name}, row {number} must use increasing seconds starting at zero; limit 18,000 s.")
        if not 3.0 <= v <= 4.25:
            raise ValueError(f"{name}, row {number} must have 3.00–4.25 V terminal voltage.")
        if not NOMINAL_A - CURRENT_TOLERANCE_A <= a <= NOMINAL_A + CURRENT_TOLERANCE_A:
            raise ValueError(f"{name}, row {number} must have 0.95–1.05 A (positive discharge current).")
        if temperature and not 15 <= temperature[0] <= 40:
            raise ValueError(f"{name}, row {number} is outside 15–40 °C for the cell sensor.")
        samples.append(Sample(t, v, a, *temperature))
    if len(samples) < 3 or not 3.95 <= samples[0].voltage_v <= 4.25:
        raise ValueError(f"{name} requires at least three samples and a full-charge loaded start (3.95–4.25 V).")
    if any(point.voltage_v <= CUTOFF_V for point in samples[:-1]):
        raise ValueError(f"{name} must end at the cutoff crossing or earlier; remove all post-cutoff samples.")
    return Trace(name, tuple(samples), sha256, source)


def load_csv(path: Path) -> Trace:
    with path.open("rb") as stream:
        raw = stream.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError("CSV exceeds the 2 MB import limit.")
    try:
        reader = csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
        header = next(reader, [])
        if header not in (HEADER, HEADER + [TEMPERATURE]):
            raise ValueError("CSV header must be time_s,voltage_v,current_a with optional ,temperature_c.")
        rows = []
        for number, row in enumerate(reader, start=2):
            if len(row) != len(header):
                raise ValueError(f"CSV row {number} must have {len(header)} fields.")
            if len(rows) == MAX_ROWS:
                raise ValueError(f"CSV exceeds {MAX_ROWS:,} samples.")
            rows.append(row)
        return _trace(path.name, rows, hashlib.sha256(raw).hexdigest())
    except (UnicodeError, csv.Error) as exc:
        raise ValueError("Use a UTF-8, comma-separated CSV.") from exc


def reference_traces() -> dict[str, Trace]:
    raw = DATA.read_bytes()
    groups = {key: [] for key in NASA_RUNS}
    reader = csv.reader(io.StringIO(raw.decode("ascii")))
    next(reader)
    for run, *sample in reader:
        groups[run].append(sample)
    return {
        run: _trace(name, groups[run], hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), SOURCE)
        for run, name in NASA_RUNS.items()
    }


def compare(baseline: Trace, measured: Trace) -> Comparison:
    if baseline.samples == measured.samples:
        raise ValueError("Choose distinct discharge runs for the baseline and measurement.")
    if baseline.cutoff_s is None:
        raise ValueError("The baseline must reach the 3.20 V cutoff.")
    baseline_t, baseline_v = _coordinates(baseline)
    measured_t, measured_v = _coordinates(measured)
    end = float(min(baseline_t[-1], measured_t[-1]))
    knots = np.union1d(baseline_t, measured_t)
    times = np.append(knots[knots < end], end)
    residual = np.interp(times, baseline_t, baseline_v) - np.interp(times, measured_t, measured_v)
    left, right = residual[:-1], residual[1:]
    intervals = np.diff(times)
    # Integrate the linear residual and its square exactly over each interval.
    bias = float(np.sum(intervals * (left + right) / 2) / end)
    rmse = sqrt(float(np.sum(intervals * (left**2 + left * right + right**2) / 3) / end))
    return Comparison(
        baseline, measured, end, tuple(zip(times.tolist(), residual.tolist())),
        bias, rmse, float(np.max(np.abs(residual))),
    )


def _coordinates(trace: Trace):
    times = np.array([s.time_s for s in trace.samples])
    voltage = np.array([s.voltage_v for s in trace.samples])
    cutoff = trace.cutoff_s
    if cutoff is None:
        return times, voltage
    before = times < cutoff
    return np.append(times[before], cutoff), np.append(voltage[before], CUTOFF_V)


def trace_curve(trace: Trace) -> tuple[tuple[float, float], ...]:
    time, voltage = _coordinates(trace)
    return tuple(zip(time.tolist(), voltage.tolist()))


def recipe(result: Comparison) -> str:
    return json.dumps({
        "format": "aerostudio.measured-battery.v1",
        "studio_version": __version__,
        "lab_version": LAB_VERSION,
        "method": METHOD,
        "bounds": BOUNDS,
        "nominal_current_a": NOMINAL_A,
        "current_tolerance_a": CURRENT_TOLERANCE_A,
        "cutoff_v": CUTOFF_V,
        "baseline": asdict(result.baseline),
        "measured": asdict(result.measured),
        "result": {
            "comparison_duration_s": result.common_s,
            "bias_v": result.bias_v,
            "rmse_v": result.rmse_v,
            "maximum_absolute_error_v": result.max_error_v,
            "predicted_cutoff_s": result.baseline.cutoff_s,
            "observed_cutoff_s": result.measured.cutoff_s,
            "predicted_minus_observed_cutoff_s": result.cutoff_error_s,
        },
    }, indent=2, allow_nan=False) + "\n"
