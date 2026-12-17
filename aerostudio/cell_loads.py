"""How well the endurance chain's reference cell holds away from the 1.00 A it was measured at (roadmap 3.4 and 4.1).

The chain moves the voltage of NASA cell RW3 from 1.00 A to another current I by (I - 1 A) R. Here R is fitted to the
voltage that RW3 itself held in six discharges under random loads of 0.5 to 4 A, and each discharge is predicted from
the other five. The same loads on cells RW4, RW5 and RW6, which take no part in the fit, show what another cell of the
set costs. tools/nasa_cells.py builds the data and docs/endurance.md gives the results.
"""

import csv
import io
from dataclasses import dataclass
from functools import lru_cache
from math import sqrt
from pathlib import Path

import numpy as np

from . import endurance

DATA = Path(__file__).with_name("data") / "measured-battery-loads.csv"
REFERENCE_CELL = "RW3"
LEAST_LOAD_A = 0.4  # below the smallest load: leaves out the moments without load between two loads


@dataclass(frozen=True, eq=False)
class LoadRun:
    """One discharge from a full charge under random loads, each held for 5 min, to the 3.20 V cutoff under load."""

    cell: str
    step: int  # of its first load, one-based as in MATLAB
    time_s: np.ndarray
    charge_ah: np.ndarray
    voltage_v: np.ndarray
    current_a: np.ndarray
    temperature_c: np.ndarray

    @property
    def cutoff_s(self):
        return float(self.time_s[-1])


@dataclass(frozen=True)
class LoadCheck:
    """A run's voltage predicted from the 1.00 A curve and a resistance; errors are predicted minus measured."""

    run: LoadRun
    resistance_ohm: float
    bias_v: float
    rmse_v: float
    charge_error_ah: float  # of the charge drawn by the cutoff


@lru_cache(maxsize=1)
def load_runs() -> dict[str, tuple[LoadRun, ...]]:
    groups = {}
    for cell, step, *sample in list(csv.reader(io.StringIO(DATA.read_text(encoding="ascii"))))[1:]:
        groups.setdefault((cell, int(step)), []).append([float(value) for value in sample])
    runs = {}
    for (cell, step), samples in groups.items():
        columns = np.array(samples).T
        columns.flags.writeable = False
        runs.setdefault(cell, []).append(LoadRun(cell, step, *columns))
    return {cell: tuple(found) for cell, found in runs.items()}


def _compared(run, curve):
    """Which samples are under load and inside the charge of the 1.00 A curve."""
    return (run.current_a > LEAST_LOAD_A) & (run.charge_ah <= curve.charge_ah[-1])


def _at_load(run, curve):
    """At each compared sample: I - 1 A, the voltage at 1.00 A for the same charge, the measured one and the time held."""
    kept = _compared(run, curve)
    reference = np.interp(run.charge_ah, curve.charge_ah, curve.voltage_v)
    return tuple(
        values[kept]
        for values in (
            run.current_a - curve.current_a,
            reference,
            run.voltage_v,
            np.gradient(run.time_s),
        )
    )


def fitted_resistance_ohm(runs, curve=None) -> float:
    """Least squares in time over the runs. The correction has no constant: it must vanish at 1.00 A."""
    curve = endurance.reference_cell_curve() if curve is None else curve
    above = square = 0.0
    for run in runs:
        shift, reference, voltage, held = _at_load(run, curve)
        above += float(np.sum(held * shift * (reference - voltage)))
        square += float(np.sum(held * shift**2))
    return above / square


def check(run, resistance_ohm, curve=None) -> LoadCheck:
    """The run's voltage under its measured currents, and the charge it would have given by the cutoff.

    A prediction that is still above the cutoff at the end of the run goes on at the last load until the 1.00 A curve,
    moved to that load, reaches the cutoff or ends. The error is in charge because the time would depend on that load:
    at a steady current or power, the endurance is off by about the same percentage as the charge.
    """
    curve = endurance.reference_cell_curve() if curve is None else curve
    shift, reference, voltage, held = _at_load(run, curve)
    predicted = reference - shift * resistance_ohm
    error = predicted - voltage
    reached = np.flatnonzero(predicted <= endurance.CUTOFF_V)
    drawn = float(run.charge_ah[-1])
    if reached.size:
        charge = run.charge_ah[_compared(run, curve)][reached[0]]
    else:
        load = run.current_a[run.current_a > LEAST_LOAD_A][-1]
        target = endurance.CUTOFF_V + (load - curve.current_a) * resistance_ohm
        below = np.flatnonzero(curve.voltage_v <= target)
        charge = curve.charge_ah[-1]
        if below.size:
            k = below[0]
            charge = np.interp(target, curve.voltage_v[[k, k - 1]], curve.charge_ah[[k, k - 1]])
        charge = max(drawn, charge)
    return LoadCheck(
        run,
        resistance_ohm,
        float(np.average(error, weights=held)),
        sqrt(float(np.average(error**2, weights=held))),
        float(charge - drawn),
    )


@lru_cache(maxsize=None)
def checks(cell) -> tuple[LoadCheck, ...]:
    """RW3's runs, each with the resistance fitted to the other five; another cell's with the chain's resistance."""
    runs = load_runs()[cell]
    if cell != REFERENCE_CELL:
        return tuple(check(run, endurance.CELL_RESISTANCE_OHM) for run in runs)
    return tuple(
        check(run, fitted_resistance_ohm([other for other in runs if other is not run]))
        for run in runs
    )


def errors(cell) -> dict[str, float]:
    """The statistics that the dataset registry pins, over the cell's six runs."""
    found = checks(cell)
    time = [result.run.cutoff_s for result in found]
    drawn = [result.run.charge_ah[-1] for result in found]
    return {
        "load_voltage_rmse_mv": 1000
        * sqrt(float(np.average([result.rmse_v**2 for result in found], weights=time))),
        "load_charge_error_percent": 100
        * float(sum(result.charge_error_ah for result in found) / sum(drawn)),
    }
