"""Optional PyBaMM cell models beside a measured discharge (roadmap 2.2).

PyBaMM (BSD-3-Clause) is an optional extra that Studio never imports at start-up: `available()` only looks for it.
Each parameter set offered here describes a cell that PyBaMM parameterises from published measurements. None of
them is a NASA RW cell, so every label names the cell and says that it is a different one: the curve shows what a
published cell does under the lab's load, not a prediction of the measured cell. Times are in s, voltages in V,
currents in A, temperatures in °C and capacities in A·h.
"""

import importlib.util
import os
import re
import tempfile
import time
from dataclasses import dataclass
from math import sqrt
from pathlib import Path

import numpy as np

from . import measured_battery as lab

EXTRA = "pybamm"  # in pyproject.toml's [project.optional-dependencies]
INSTALL = (
    'python -m pip install -e ".[pybamm]"'  # from the repository root, in Studio's environment
)
MODEL = (
    "SPMe"  # PyBaMM's single-particle model with electrolyte; isothermal, so no thermal coupling
)
DEFAULT_TEMPERATURE_C = 25.0  # for a measured run without a temperature channel
STEP_S = 10.0  # output spacing of the PyBaMM discharge


@dataclass(frozen=True)
class CellSet:
    """One of PyBaMM's parameter sets, with the cell, chemistry, format and capacity that PyBaMM documents."""

    key: str  # PyBaMM's name for the set, as pybamm.ParameterValues takes it
    cell: str
    chemistry: str
    form: str
    capacity_ah: float  # the set's "Nominal cell capacity [A.h]"
    choice: str  # why it is offered beside the lab's 18650 cell

    @property
    def label(self) -> str:
        return f"PyBaMM {self.key}, {self.cell}: a different cell"


# The lab's guide and the dataset registry describe RW3 as an 18650 lithium-ion cell, without its maker or
# chemistry, and the lab ends its 1.00 A discharges at 3.20 V after about 2.0 A·h. No PyBaMM set is an 18650.
PARAMETER_SETS = (
    CellSet(
        "Chen2020",
        "LG M50",
        "NMC positive, graphite negative",
        "cylindrical 21700",
        5.0,
        "the closest format: cylindrical, though a 21700 of 5.0 A·h rather than an 18650",
    ),
    CellSet(
        "Ai2020",
        "Enertech cell",
        "LiCoO2 positive, graphite negative",
        "pouch",
        2.28,
        "the closest capacity and a layered-oxide positive, though a pouch rather than a cylinder",
    ),
)


@dataclass(frozen=True)
class Discharge:
    """A constant-current PyBaMM discharge from full charge to the cutoff, and the papers PyBaMM asks to cite."""

    cell: CellSet
    time_s: tuple[float, ...]
    voltage_v: tuple[float, ...]
    citations: tuple[str, ...]
    current_a: float
    temperature_c: float
    version: str = ""
    model: str = MODEL
    run_s: float = 0.0  # wall-clock time of the run, PyBaMM's import excluded


@dataclass(frozen=True)
class Comparison:
    """PyBaMM's discharge against a measured one over their shared time; residual means PyBaMM − measured."""

    model_cutoff_s: float | None
    measured_cutoff_s: float | None
    shared_s: float
    rmse_v: float
    bias_v: float

    @property
    def cutoff_difference_s(self) -> float | None:
        """PyBaMM's time to the cutoff minus the measured time, in s."""
        if self.model_cutoff_s is None or self.measured_cutoff_s is None:
            return None
        return self.model_cutoff_s - self.measured_cutoff_s


def available() -> bool:
    """Whether the optional extra is installed: PyBaMM, and pybtex, with which PyBaMM formats its citations.

    It finds the packages without importing them, so Studio starts as fast with the extra as without it."""
    return all(importlib.util.find_spec(name) is not None for name in ("pybamm", "pybtex"))


def _to_cutoff(times, volts, cutoff_v):
    """The trace up to its first crossing at or below `cutoff_v`, ending there, and the crossing time or None."""
    times, volts = np.asarray(times, dtype=float), np.asarray(volts, dtype=float)
    below = np.flatnonzero(volts[1:] <= cutoff_v)
    if not below.size:
        return times, volts, None
    i = below[0] + 1
    fraction = (volts[i - 1] - cutoff_v) / (volts[i - 1] - volts[i])
    crossing = float(times[i - 1] + fraction * (times[i] - times[i - 1]))
    return np.append(times[:i], crossing), np.append(volts[:i], cutoff_v), crossing


def compare(model_t, model_v, measured_t, measured_v, cutoff_v=lab.CUTOFF_V) -> Comparison:
    """Interpolate both traces linearly on their shared time and compare them, PyBaMM minus measured.

    Each trace ends at its first crossing of the cutoff, as in the lab. The RMSE and mean integrate the linear
    residual and its square exactly over the shared interval."""
    model_t, model_v, model_cutoff = _to_cutoff(model_t, model_v, cutoff_v)
    measured_t, measured_v, measured_cutoff = _to_cutoff(measured_t, measured_v, cutoff_v)
    start = max(model_t[0], measured_t[0])
    end = min(model_t[-1], measured_t[-1])
    if not end > start:
        raise ValueError("The PyBaMM and measured discharges share no time.")
    knots = np.union1d(model_t, measured_t)
    times = np.concatenate(([start], knots[(knots > start) & (knots < end)], [end]))
    residual = np.interp(times, model_t, model_v) - np.interp(times, measured_t, measured_v)
    left, right = residual[:-1], residual[1:]
    weights = np.diff(times) / (end - start)
    return Comparison(
        model_cutoff,
        measured_cutoff,
        float(end - start),
        sqrt(float(np.sum(weights * (left**2 + left * right + right**2) / 3))),
        float(np.sum(weights * (left + right) / 2)),
    )


def compare_trace(run: Discharge, trace: lab.Trace) -> Comparison:
    """`compare()` of a PyBaMM discharge with a lab trace."""
    return compare(
        run.time_s,
        run.voltage_v,
        [s.time_s for s in trace.samples],
        [s.voltage_v for s in trace.samples],
    )


def _mean(times, values):
    values = np.asarray(values, dtype=float)
    if times[-1] <= times[0]:
        return float(values.mean())
    return float(np.trapezoid(values, times) / (times[-1] - times[0]))


def conditions(trace: lab.Trace) -> tuple[float, float, bool]:
    """The measured run's time-weighted mean current (A) and cell temperature (°C) up to its cutoff, and whether
    it recorded the temperature; without it, PyBaMM runs at DEFAULT_TEMPERATURE_C."""
    end = trace.cutoff_s or trace.samples[-1].time_s
    samples = [s for s in trace.samples if s.time_s <= end]
    times = np.array([s.time_s for s in samples])
    current = _mean(times, [s.current_a for s in samples])
    readings = [s.temperature_c for s in samples]
    if None in readings:
        return current, DEFAULT_TEMPERATURE_C, False
    return current, _mean(times, readings), True


def discharge(
    cell: CellSet, current_a: float, temperature_c: float, cutoff_v: float = lab.CUTOFF_V
) -> Discharge:
    """PyBaMM's SPMe discharge of `cell` from full charge at a constant `current_a` and `temperature_c` to
    `cutoff_v`, with the citations that PyBaMM reports for this run. Needs the optional extra."""
    # Without this, PyBaMM's first import asks on the terminal whether to send usage data.
    os.environ.setdefault("PYBAMM_DISABLE_TELEMETRY", "true")
    import pybamm

    started = time.perf_counter()
    # PyBaMM's citation registry is global: reset it, so that what it lists afterwards is this run's.
    pybamm.citations._reset()
    values = pybamm.ParameterValues(cell.key)
    kelvin = temperature_c + 273.15
    values.update(
        {
            "Current function [A]": current_a,
            "Lower voltage cut-off [V]": cutoff_v,
            "Ambient temperature [K]": kelvin,
            "Initial temperature [K]": kelvin,
        }
    )
    simulation = pybamm.Simulation(getattr(pybamm.lithium_ion, MODEL)(), parameter_values=values)
    # Twice the nominal time: the voltage cut-off event ends the run first.
    end_s = 2 * 3600 * values["Nominal cell capacity [A.h]"] / current_a
    solution = simulation.solve(np.arange(0, end_s, STEP_S), initial_soc=1.0)
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "citations.txt"
        pybamm.citations.print(path)
        text = path.read_text(encoding="utf-8").strip()
    return Discharge(
        cell,
        tuple(solution["Time [s]"].entries.tolist()),
        tuple(solution["Voltage [V]"].entries.tolist()),
        tuple(re.split(r"\n(?=\[\d+\] )", text)) if text else (),
        current_a,
        temperature_c,
        pybamm.__version__,
        MODEL,
        time.perf_counter() - started,
    )


def run_text(run: Discharge) -> str:
    """The PyBaMM run's inputs, for the run details."""
    cell = run.cell
    return (
        f"PyBaMM  {cell.key}: {cell.cell}, {cell.form}, {cell.chemistry}, {cell.capacity_ah:.2f} A·h nominal. "
        f"A different cell from the measured one. {run.model} from full charge at {run.current_a:.3f} A and "
        f"{run.temperature_c:.1f} °C to {lab.CUTOFF_V:.2f} V, PyBaMM {run.version}"
    )


def result_text(run: Discharge, result: Comparison) -> str:
    """One line of results: the cutoff-time difference and the voltage RMSE over the shared time."""
    model = result.model_cutoff_s
    timing = (
        f"PyBaMM cutoff {model / 60:.2f} min" if model is not None else "PyBaMM cutoff not reached"
    )
    if result.cutoff_difference_s is not None:
        timing += (
            f" · {result.measured_cutoff_s / 60:.2f} min measured · "
            f"PyBaMM − measured {result.cutoff_difference_s / 60:+.2f} min"
        )
    return (
        f"{run.cell.label}. {timing} · voltage RMSE {result.rmse_v * 1000:.1f} mV, "
        f"mean {result.bias_v * 1000:+.1f} mV over {result.shared_s / 60:.2f} min shared"
    )


def limits_text(run: Discharge) -> str:
    """What the PyBaMM curve is not, and the papers that PyBaMM asks to cite for the run."""
    return (
        f"The PyBaMM curve is the {run.cell.cell}, a different cell, with parameters from the literature that "
        f"are not fitted to these runs. {run.model} is isothermal, without thermal coupling. "
        "PyBaMM asks you to cite, for this run:\n" + "\n".join(run.citations)
    )
