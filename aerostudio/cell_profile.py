"""Fit effective resistance and loaded voltage to recorded constant-current cell runs (roadmap 6.2).

docs/cell-profile.md gives the method, its limits and a worked example. Pure model: no Qt.
"""

import csv
import hashlib
import json
from dataclasses import dataclass, replace
from functools import lru_cache
from math import floor, log10

import numpy as np

from . import battery_load_check


FIT_VERSION = 1
MIN_RUNS, MAX_RUNS = 2, 8
MAX_FILE_BYTES = 8_000_000
DMEGC_CUTOFF_V = 2.5
CENTRAL = 0.1, 0.9  # progress over which the fitted resistance is summarised and checked
HEAT_HOLD_PROGRESS = 0.95  # from here on, heat uses the resistance fitted here
RESISTANCE_TOLERANCE_OHM = 1e-9  # rounding, far below any cell's resistance
MAX_STEP_RATIO = 5  # a step between samples is a gap when it is longer than this many median steps
MIN_GAP_SHARE = (
    0.01  # and than this share of the discharge: a short pause changes nothing that matters
)


@dataclass(frozen=True, eq=False)
class Run:
    source: str
    sha256: str
    current_a: float
    time_s: np.ndarray
    charge_ah: np.ndarray
    voltage_v: np.ndarray
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class Withheld(battery_load_check.Result):
    """A recording predicted from a fit without it. Errors are predicted minus measured."""

    current_a: float

    @property
    def cutoff_error_percent(self):
        return 100 * self.cutoff_error_s / self.measured_cutoff_s

    @property
    def text(self):
        text = (
            f"{self.current_a:.2f} A withheld: time to cutoff {self.cutoff_error_s:+.1f} s "
            f"({self.cutoff_error_percent:+.2f} % of the measured {self.measured_cutoff_s:,.0f} s), "
            f"voltage RMSE {1000 * self.rmse_v:.1f} mV."
        )
        return text.replace("-", "−")


@dataclass(frozen=True, eq=False)
class CellProfile:
    name: str
    cutoff_v: float
    runs: tuple[Run, ...]
    progress: np.ndarray
    intercept_v: np.ndarray
    resistance_ohm: np.ndarray
    fingerprint: str  # of the fit's inputs (files' hashes and names, cutoff); no file has this hash
    withheld: tuple[Withheld, ...] = ()
    warnings: tuple[str, ...] = ()

    @property
    def current_range_a(self):
        return self.runs[0].current_a, self.runs[-1].current_a

    @property
    def mid_resistance_ohm(self):
        return float(np.median(self.resistance_ohm[_central(self.progress)]))

    def heat_resistance(self, progress):
        """The resistance (ohm) that heats the cell at a progress from 0 to 1.

        Every recording ends at the cutoff voltage, so at progress 1 the voltages are equal by
        construction and the fitted resistance falls to zero over the last few per cent. The cell
        still dissipates heat there, so the value at 95 % is held to the end. It is for heat only:
        the voltage fit needs the fall to reach the cutoff at the measured charge.
        """
        return np.interp(
            np.minimum(progress, HEAT_HOLD_PROGRESS), self.progress, self.resistance_ohm
        )

    @property
    def check_text(self):
        """The withheld loads in plain sentences, or what is needed to check the fit."""
        if not self.withheld:
            return (
                "The fit is not checked: add a third recording at a current between these two, "
                "and Studio will withhold it and predict it."
            )
        return "Each prediction comes from a fit without that load. " + " ".join(
            result.text for result in self.withheld
        )

    @property
    def label(self):
        lo, hi = self.current_range_a
        return (
            f"{self.name}, {lo:.2f}–{hi:.2f} A, cutoff {self.cutoff_v:.2f} V, "
            f"median fitted resistance {1000 * self.mid_resistance_ohm:.1f} mΩ, "
            f"fit fingerprint {self.fingerprint[:12]}…"
        )

    def capacity(self, current_a):
        lo, hi = self.current_range_a
        if not np.all((np.asarray(current_a) >= lo) & (np.asarray(current_a) <= hi)):
            raise ValueError(f"Cell current must stay inside the fitted {lo:.3g}–{hi:.3g} A range.")
        return np.interp(
            current_a,
            [run.current_a for run in self.runs],
            [run.charge_ah[-1] for run in self.runs],
        )

    def voltage(self, current_a):
        lo, hi = self.current_range_a
        if not lo <= current_a <= hi:
            raise ValueError(f"Cell current must stay inside the fitted {lo:.3g}–{hi:.3g} A range.")
        return self.intercept_v - self.resistance_ohm * current_a


def _central(progress):
    return (progress >= CENTRAL[0]) & (progress <= CENTRAL[1])


def _readonly(value):
    value.flags.writeable = False
    return value


def _gap_warnings(source, times_s):
    """A warning about the gap that matters most in the samples up to the first one at the cutoff.

    A gap that holds the cutoff comes first, because the capacity depends on it; otherwise the longest.
    """
    steps = np.diff(times_s)
    median = np.median(steps)
    shortest = max(MAX_STEP_RATIO * median, MIN_GAP_SHARE * (times_s[-1] - times_s[0]))
    gaps = np.flatnonzero(steps > shortest)
    if not gaps.size:
        return ()
    at_cutoff = gaps[-1] == len(steps) - 1
    k = gaps[-1] if at_cutoff else gaps[np.argmax(steps[gaps])]
    digits = max(0, 1 - floor(log10(median)))  # whole seconds for steps of 10 s and more
    first, last, gap, median = (
        f"{value:,.{digits}f}" for value in (times_s[k], times_s[k + 1], steps[k], median)
    )
    if at_cutoff:
        effect = (
            f"The cutoff falls inside the gap, so its time is uncertain by up to {gap} s, "
            f"which carries into the fitted capacity."
        )
    else:
        effect = (
            "The voltage and the current are interpolated across the gap, so the fit is uncertain "
            "there."
        )
    return (
        f"{source} has no samples from {first} to {last} s, a gap of {gap} s where the median "
        f"step is {median} s. {effect}",
    )


def _readings(source, sha256, readings, cutoff_v):
    data = np.asarray(readings, float)
    if (
        data.ndim != 2
        or data.shape[1] != 3
        or len(data) < 3
        or not np.isfinite(data).all()
        or np.any(np.diff(data[:, 0]) <= 0)
    ):
        raise ValueError(
            f"{source}: supply at least three finite, time-aligned samples with increasing time."
        )
    times, volts, amps = data.T
    if np.any((volts <= 0) | (volts > 6)) or np.any(amps < -0.02) or np.any(amps > 100):
        raise ValueError(
            f"{source}: expected a single cell's voltage above 0 V and at most 6 V, and a discharge "
            f"current from 0 to 100 A, positive on discharge. The file holds {volts.min():.2f} to "
            f"{volts.max():.2f} V and {amps.min():.2f} to {amps.max():.2f} A."
        )
    loaded = np.flatnonzero(amps > 0.05)
    if loaded.size < 3 or loaded.size != loaded[-1] - loaded[0] + 1:
        raise ValueError(
            f"{source}: expected one contiguous positive discharge of at least three samples."
        )
    start, stop = loaded[[0, -1]]
    recorded = times[start : stop + 1]
    times = recorded - recorded[0]
    volts, amps = volts[start : stop + 1], amps[start : stop + 1]
    cutoff = np.flatnonzero(volts <= cutoff_v)
    if not cutoff.size:
        raise ValueError(
            f"{source}: the discharge stops at {volts.min():.2f} V and does not reach the "
            f"{cutoff_v:.2f} V cutoff. Enter a cutoff that every recording reaches."
        )
    if cutoff[0] < 2:
        raise ValueError(
            f"{source}: the loaded voltage is {volts[0]:.2f} V at the start and at the "
            f"{cutoff_v:.2f} V cutoff by sample {cutoff[0] + 1}. Enter a lower cutoff."
        )
    k = cutoff[0]
    fraction = (volts[k - 1] - cutoff_v) / (volts[k - 1] - volts[k])
    times = np.r_[times[:k], times[k - 1] + fraction * (times[k] - times[k - 1])]
    amps = np.r_[amps[:k], amps[k - 1] + fraction * (amps[k] - amps[k - 1])]
    voltage = np.r_[volts[:k], cutoff_v]
    current = float(np.median(amps))
    if np.max(np.abs(amps - current)) > 0.05 * current:
        raise ValueError(
            f"{source}: the current runs from {amps.min():.3g} to {amps.max():.3g} A before the "
            f"cutoff, but must stay within 5 % of its median, {current:.3g} A. Record each "
            f"discharge at a constant current."
        )
    charge = np.r_[0.0, np.cumsum(np.diff(times) * (amps[:-1] + amps[1:]) / 7200)]
    return Run(
        source,
        sha256,
        current,
        *map(_readonly, (times, charge, voltage)),
        _gap_warnings(source, recorded[: k + 1]),
    )


def _solve(runs, cutoff_v, name):
    """The fit alone, with the resistance before negative values are set to zero."""
    currents = np.array([run.current_a for run in runs])
    progress = np.linspace(0.0, 1.0, 401)
    volts = np.array(
        [np.interp(progress, run.charge_ah / run.charge_ah[-1], run.voltage_v) for run in runs]
    )
    centered = currents - currents.mean()
    fitted = -(centered @ volts) / (centered @ centered)
    resistance = np.maximum(0, fitted)
    baseline = volts.mean(axis=0) + currents.mean() * resistance
    payload = (FIT_VERSION, cutoff_v, [(run.source, run.sha256) for run in runs])
    fingerprint = hashlib.sha256(json.dumps(payload, ensure_ascii=True).encode("ascii")).hexdigest()
    profile = CellProfile(
        name, cutoff_v, runs, *map(_readonly, (progress, baseline, resistance)), fingerprint
    )
    return profile, fitted


def predict_withheld(profile, run, cell=""):
    """Predict a recording that the profile was not fitted to, at its median current.

    The voltage error is integrated exactly between the knots of both traces over the shared time.
    """
    predicted_s = float(3600 * profile.capacity(run.current_a) / run.current_a)
    measured_s = float(run.time_s[-1])
    predicted_t = profile.progress * predicted_s
    common = min(predicted_s, measured_s)
    knots = np.union1d(np.union1d(predicted_t, run.time_s), [common])
    knots = knots[knots <= common]
    error = np.interp(knots, predicted_t, profile.voltage(run.current_a)) - np.interp(
        knots, run.time_s, run.voltage_v
    )
    a, b = error[:-1], error[1:]
    rmse = float(np.sqrt(np.sum(np.diff(knots) * (a * a + a * b + b * b) / 3) / common))
    return Withheld(
        cell or run.source,
        predicted_s,
        measured_s,
        predicted_s - measured_s,
        common,
        rmse,
        run.current_a,
    )


def _fit(runs, cutoff_v, name):
    runs = tuple(sorted(runs, key=lambda run: run.current_a))
    for low, high in zip(runs, runs[1:]):
        if high.current_a - low.current_a < 0.05:
            raise ValueError(
                f"{low.source} and {high.source} were recorded at {low.current_a:.3f} and "
                f"{high.current_a:.3f} A. The load currents must be at least 0.05 A apart."
            )
    profile, fitted = _solve(runs, cutoff_v, name)
    central = fitted[_central(profile.progress)]
    median = np.median(central)
    if median <= RESISTANCE_TOLERANCE_OHM:
        if 1000 * median > -0.05:
            problem = "The recordings hold the same voltage at every current"
            value = "zero to within 0.05 mΩ"
        else:
            problem = "The recording at the higher current holds the higher voltage"
            value = f"−{-1000 * median:.1f} mΩ"
        raise ValueError(
            f"{problem}: the fitted resistance is {value}, the median from 10 % to 90 % of the "
            f"discharge, and must be positive. Check that the recordings are of one cell, from the "
            f"same starting charge and temperature, and that each current belongs to its file."
        )
    warnings = [warning for run in runs for warning in run.warnings]
    clipped = np.mean(central < -RESISTANCE_TOLERANCE_OHM)
    if clipped:
        share = "less than 1 %" if clipped < 0.01 else f"{100 * clipped:.0f} %"
        warnings.append(
            f"The fitted resistance is negative over {share} of the range from 10 % "
            f"to 90 % of the discharge and is set to zero there: the temperature or the starting "
            f"charge may differ between the recordings."
        )
    for low, high in zip(runs, runs[1:]):
        if high.charge_ah[-1] > low.charge_ah[-1] * (1 + 1e-6):
            warnings.append(
                f"The {high.current_a:.2f} A recording delivered {high.charge_ah[-1]:.3f} Ah, more "
                f"than the {low.charge_ah[-1]:.3f} Ah at {low.current_a:.2f} A: the temperature or "
                f"the starting charge may differ between the recordings."
            )
    # The model does not extrapolate, so the lowest and the highest load cannot be withheld.
    withheld = tuple(
        predict_withheld(_solve(runs[:i] + runs[i + 1 :], cutoff_v, name)[0], runs[i])
        for i in range(1, len(runs) - 1)
    )
    return replace(profile, withheld=withheld, warnings=tuple(warnings))


def fit_datasets(datasets, cutoff_v, name=None):
    """Fit loaded voltage at the supplied common cutoff using measured CSV signals.

    With three or more recordings, the profile holds the error at each withheld interior load.
    """
    if not np.isfinite(cutoff_v) or not 1 <= cutoff_v <= 5:
        raise ValueError("Use a finite cell cutoff between 1 and 5 V.")
    if not MIN_RUNS <= len(datasets) <= MAX_RUNS:
        raise ValueError(
            f"Select {MIN_RUNS} to {MAX_RUNS} discharge recordings at distinct constant currents, "
            f"not {len(datasets)}."
        )
    runs = []
    for data in datasets:
        signals = [
            [signal for signal in data.signals if signal.unit == unit and signal.kind == "measured"]
            for unit in ("V", "A")
        ]
        if any(len(matches) != 1 for matches in signals):
            raise ValueError(
                f"{data.source_name}: supply one measured voltage and one measured current channel."
            )
        voltage, current = (matches[0] for matches in signals)
        if voltage.times_s != current.times_s:
            raise ValueError(
                f"{data.source_name}: voltage and current require samples at the same timestamps."
            )
        runs.append(
            _readings(
                data.source_name,
                data.source_sha256,
                list(zip(voltage.times_s, voltage.values, current.values)),
                cutoff_v,
            )
        )
    return _fit(runs, cutoff_v, name or f"Your cell, {len(runs)} recordings")


@lru_cache(maxsize=1)
def _dmegc_runs():
    raw = battery_load_check.DATA.read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    rows = {}
    for row in csv.DictReader(raw.decode("utf-8").splitlines()):
        key = row["cell"], row["nominal_rate"]
        rows.setdefault(key, []).append(
            tuple(float(row[field]) for field in ("time_s", "voltage_v", "current_a"))
        )
    return {
        key: _readings(f"DMEGC {key[0]} {key[1]}", digest, values, DMEGC_CUTOFF_V)
        for key, values in rows.items()
    }


@lru_cache(maxsize=4)
def dmegc_profile(cell="Exp25_R1"):
    """The 0.5C and 2C recordings of a bundled cell, checked against its withheld 1C recording."""
    runs = _dmegc_runs()
    profile = _fit([runs[cell, rate] for rate in ("0.5C", "2C")], DMEGC_CUTOFF_V, f"DMEGC {cell}")
    return replace(profile, withheld=(predict_withheld(profile, runs[cell, "1C"], cell),))


def dmegc_checks():
    """Withhold each registered 1C recording from the same fit used in endurance."""
    return tuple(
        result
        for cell in ("Exp25_R1", "Exp25_R2", "Exp25_R3", "Exp25_R4")
        for result in dmegc_profile(cell).withheld
    )


if __name__ == "__main__":
    for result in dmegc_checks():
        print(result)
