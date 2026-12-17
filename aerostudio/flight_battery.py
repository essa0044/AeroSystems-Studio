"""A battery measured in flight, and how long it lasts in another flight (roadmap items 6.2 and 6.5).

A flight's battery voltage V and current I give the pack's voltage against the charge drawn, u(q), at the flight's mean
current, and one resistance R that moves it to another current: V = u(q) - (I - mean I) R. endurance.py can fly on that
battery, over the charge that the flight drew and no further. A second flight of the same cells tests it: the time that
it took between two states of charge is compared with the time that the first flight's battery gives there at the same
power. Everything here is pure and deterministic. docs/flight-power.md gives the method, its evidence and its limits.
"""

import hashlib
from dataclasses import dataclass
from functools import cached_property
from math import sqrt

import numpy as np

BATTERY_VERSION = 2  # increase when the results change for the same inputs
SMOOTH_S = 10  # the current is averaged over this much to find where the flight begins and ends
STRONG = 0.9  # the quantile of that average that counts as a strong current
IDLE_SHARE = 0.1  # of a strong current: the flight runs from the first to the last average above it
LEFT_OUT_SHARE = 0.05  # of the flight's charge: more than this, left out as idle time, is named
LEAST_FLIGHT_S = 120  # a shorter discharge has too few pieces of the curve
LONGEST_GAP_S = (
    10  # without the battery's current: after a longer one, the charge drawn is not known
)
LEAST_PIECE_S = 30  # each straight piece of the curve covers this much of the flight on average
MOST_PIECES = 23
FEWEST_SAMPLES = 5  # in any piece
CHARGED_SHARE = (
    0.01  # of the charge drawn that may flow back: the noise of a current sensor near zero
)
APART_S = (
    6.0  # two cells of a flight_power.FlightLog this far apart share no logged sample, so no noise
)
CORRELATION_S = 30.0  # the voltage's departures from the fit last about this long, so each such stretch counts once
RESISTANCE_DOUBT = 0.25  # the largest standard error of the resistance, as a share of it
CURRENTS = 0.01, 0.99  # the quantiles of the logged current between which the battery is used
MOST_OUTSIDE = 0.5  # of another flight's charge that may be drawn at currents outside them
CELL_VOLTS = (
    2.8,
    4.4,
)  # a lithium cell's median voltage in flight: outside it, the series count must be wrong
CLEAR_FALL = 10  # times the fit's RMSE that the voltage falls between two states of charge
POINTS = 401  # along a predicted discharge


def _running(values, steps):
    """The trapezoidal integral of the values from the first to each of them."""
    return np.concatenate(([0.0], np.cumsum(np.diff(steps) * (values[1:] + values[:-1]) / 2)))


def spoken_time(seconds):
    return f"{seconds / 60:.1f} min" if seconds < 7200 else f"{seconds / 3600:.2f} h"


@dataclass(frozen=True, eq=False)
class Fit:
    """The straight pieces of u(q), given at the knots charge_ah, and the resistance: both of the whole pack."""

    charge_ah: np.ndarray
    voltage_v: np.ndarray
    current_a: float  # the flight's mean, at which voltage_v holds
    resistance_ohm: float
    resistance_error_ohm: float  # its standard error
    rmse_v: float


@dataclass(frozen=True, eq=False)
class PackTrace:
    """A pack's voltage and current (positive on discharge) at increasing times of one flight, or a ValueError that
    says why they do not show a discharge."""

    name: str
    sha256: str
    time_s: np.ndarray
    voltage_v: np.ndarray
    current_a: np.ndarray
    left_out_ah: float = 0.0  # the charge that the log has before and after these times

    def __post_init__(self):
        if len(self.time_s) < 2 or self.duration_s < LEAST_FLIGHT_S:
            raise ValueError(
                f"The battery's voltage and current cover less than {LEAST_FLIGHT_S} s, too little to "
                f"measure the battery."
            )
        if np.any(self.voltage_v <= 0):
            raise ValueError("The battery's voltage is not always positive.")
        back = _running(np.maximum(0.0, -self.current_a), self.time_s)[-1] / 3600
        if self.charge_ah[-1] <= 0 or back > CHARGED_SHARE * self.charge_ah[-1]:
            raise ValueError(
                f"The battery was not only discharged: {back:.2f} Ah flowed back into it. Check the sign of "
                f"the current, or use a flight without charging."
            )

    @property
    def duration_s(self):
        return float(self.time_s[-1] - self.time_s[0])

    @cached_property
    def charge_ah(self):
        return _running(self.current_a, self.time_s) / 3600

    @cached_property
    def energy_wh(self):
        return _running(self.voltage_v * self.current_a, self.time_s) / 3600

    @cached_property
    def fit(self) -> Fit:
        """The pack's voltage curve and resistance, or a ValueError that says what the flight does not show."""
        return _fit(self)


def trace_of(log) -> PackTrace:
    """The battery's trace in a flight_power.FlightLog, or a ValueError that says why the log gives none.

    It leaves out the idle time before and after the flight, when the voltage recovers slowly at almost no charge drawn:
    the fit would take that for resistance. A long cruise at a small current can count as idle too, so the trace keeps
    the charge that the battery gave then. What a charger put back afterwards does not make that less.
    """
    if log.simulator:
        raise ValueError(f"It comes from {log.simulator}, so no battery was measured in flight.")
    with np.errstate(divide="ignore", invalid="ignore"):
        current = log.power_w / log.voltage_v
    known = np.flatnonzero(np.isfinite(current))
    left_out_ah = 0.0
    if known.size:
        average = np.convolve(current[known], np.ones(SMOOTH_S) / SMOOTH_S, "same")
        flying = np.flatnonzero(average > IDLE_SHARE * abs(np.quantile(average, STRONG)))
        if flying.size:
            first, after = flying[0], flying[-1] + 1
            given = np.where(average > 0, current[known], 0.0)
            left_out_ah = float(given[:first].sum() + given[after:].sum()) / 3600
            known = known[first:after]
    missing = np.diff(known) - 1
    if missing.size and missing.max() > LONGEST_GAP_S:
        at = int(np.argmax(missing))
        raise ValueError(
            f"The battery's voltage or current is missing for {missing[at]:,} s after "
            f"{log.start_s + known[at] + 1:,} s, so the charge drawn is not known."
        )
    return PackTrace(
        log.source_name,
        log.source_sha256,
        log.start_s + known + 0.5,
        log.voltage_v[known],
        current[known],
        left_out_ah,
    )


def _pieces(charge_ah, duration_s):
    """How many straight pieces of equal charge the samples support."""
    for pieces in range(min(MOST_PIECES, int(duration_s // LEAST_PIECE_S)), 1, -1):
        edges = np.linspace(charge_ah[0], charge_ah[-1], pieces + 1)
        if np.histogram(charge_ah, edges)[0].min() >= FEWEST_SAMPLES:
            return pieces
    raise ValueError(
        "The battery gave too much of its charge in too few samples to show its voltage curve."
    )


def _curve(charge_ah, pieces, values):
    """(the knots, the least-squares straight pieces through each column of values there, what they leave)."""
    knots = np.linspace(charge_ah[0], charge_ah[-1], pieces + 1)
    left = np.clip(np.searchsorted(knots, charge_ah, "right") - 1, 0, pieces - 1)
    share = (charge_ah - knots[left]) / (knots[left + 1] - knots[left])
    rows = np.arange(len(charge_ah))
    shape = np.zeros((len(charge_ah), pieces + 1))
    shape[rows, left], shape[rows, left + 1] = 1 - share, share
    found = np.linalg.lstsq(shape, values, rcond=None)[0]
    return knots, found, values - shape @ found


def _fit(trace):
    """Least squares for u(q) and R together: R is the slope of what the curve leaves of the voltage against what it
    leaves of the current (Frisch and Waugh).

    Noise in the current would make that slope too small. The current APART_S later is therefore the instrument: it
    changes with the battery's current, not with this sample's noise. One-minute averages hold little noise, and there
    the instrument is the current itself.
    """
    duration, samples = trace.duration_s, len(trace.time_s)
    mean = float(trace.charge_ah[-1] * 3600 / duration)
    pieces = _pieces(trace.charge_ah, duration)
    amps = trace.current_a - mean
    later = np.arange(samples) + int(APART_S // float(np.median(np.diff(trace.time_s))))
    signals = np.column_stack((trace.voltage_v, amps, amps[np.minimum(later, samples - 1)]))
    knots, curves, left = _curve(trace.charge_ah, pieces, signals)
    volts, amps, instrument = left.T
    varied = float(instrument @ amps)
    resistance = -float(instrument @ volts) / varied if varied > 0 else 0.0
    left_over = volts + amps * resistance
    # A sample every second does not say something new every second, so the error is that of fewer samples.
    repeats = max(1.0, CORRELATION_S * (samples - 1) / duration)
    noise = float(left_over @ left_over) / max(1, samples - pieces - 2)
    error = sqrt(noise * repeats * float(instrument @ instrument)) / varied if varied > 0 else 0.0
    if varied <= 0 or error > RESISTANCE_DOUBT * abs(resistance):
        raise ValueError(
            "The current changed too little, or the voltage did not follow it, so the flight does not show "
            "the battery's resistance. A climb, or half a minute of more throttle, helps."
        )
    if resistance < 0:
        raise ValueError(
            "The battery's voltage rose with its current, which no battery does. Check the two signals."
        )
    voltage = curves[:, 0] + curves[:, 1] * resistance
    rmse = sqrt(float(left_over @ left_over) / samples)
    peak = int(np.argmax(voltage))  # a cold battery's voltage rises at first
    if voltage[peak] - voltage[peak:].min() <= CLEAR_FALL * rmse:
        raise ValueError(
            "The battery's voltage hardly fell over the flight, so the log does not show its charge."
        )
    return Fit(knots, voltage, mean, resistance, error, rmse)


@dataclass(frozen=True, eq=False)
class FlightBattery:
    """The cells of a pack as one flight measured them. Charge, voltage, current and resistance are those of one cell."""

    source_name: str
    sha256: str
    pack_cells: tuple[int, int]  # in series and in parallel, of the pack that flew
    duration_s: float
    charge_ah: np.ndarray
    voltage_v: np.ndarray  # at current_a
    current_a: float
    resistance_ohm: float  # with the cell's share of the wiring
    current_range_a: tuple[float, float]
    rmse_v: float
    left_out_ah: float = 0.0  # that the log has before and after the flight

    @property
    def pack(self):
        return "{}S{}P".format(*self.pack_cells)

    @property
    def name(self):
        return f"{self.source_name} ({self.pack})"

    @cached_property
    def fingerprint(self):
        """Of everything that the battery predicts with, so that the same flight and pack give the same one."""
        numbers = (
            *self.charge_ah,
            *self.voltage_v,
            self.current_a,
            self.resistance_ohm,
            *self.current_range_a,
        )
        return hashlib.sha256(
            repr((BATTERY_VERSION, self.sha256, self.pack_cells, *map(float, numbers))).encode()
        ).hexdigest()

    @property
    def label(self):
        return (
            f"the cells of the {self.pack} pack in {self.source_name}, SHA-256 {self.sha256[:12]}…, measured in flight "
            f"at {self.current_a:.2f} A and corrected by their measured resistance of {self.resistance_ohm:.3f} Ω"
        )

    @property
    def measured_text(self):
        """What the flight measured, and the charge that it leaves out when that is more than a little."""
        more = (
            f" Before or after that time each gave another {self.left_out_ah:.2f} Ah at less than a tenth of the strong "
            f"current. That counts as idle time and is left out."
            if self.left_out_ah > LEFT_OUT_SHARE * self.charge_ah[-1]
            else ""
        )
        first, peak, last = self.voltage_v[0], self.voltage_v.max(), self.voltage_v[-1]
        rise = f" up to {peak:.2f} and down" if peak - first > CLEAR_FALL * self.rmse_v else ""
        return (
            f"In {spoken_time(self.duration_s)} each cell of the {self.pack} pack gave {self.charge_ah[-1]:.2f} Ah, "
            f"from {first:.2f}{rise} to {last:.2f} V at its mean {self.current_a:.2f} A, with a resistance of "
            f"{1000 * self.resistance_ohm:.0f} mΩ.{more}"
        )

    @property
    def note(self):
        low, high = self.current_range_a
        return (
            f"Measured in flight, in {self.source_name}. {self.measured_text} The endurance is the time from where "
            f"that flight began to where it ended, so a full battery may last longer. It is used only from {low:.2f} "
            f"to {high:.2f} A per cell, the currents of that flight."
        )

    def give(self, power_w, charge_ah):
        """(voltage V, current A) of a cell that gives a power at a charge, or a ValueError where it cannot.

        With v = u(q) - (p / v - I0) R, v is the larger root of v^2 - (u + I0 R) v + p R = 0.
        """
        source = (
            np.interp(charge_ah, self.charge_ah, self.voltage_v)
            + self.current_a * self.resistance_ohm
        )
        inside = source**2 - 4 * power_w * self.resistance_ohm
        if np.min(inside) <= 0:
            raise ValueError(
                f"Each cell would have to give {np.max(power_w):.2f} W, more than the battery of "
                f"{self.source_name} can. Add cells or fly slower."
            )
        voltage = (source + np.sqrt(inside)) / 2
        return voltage, power_w / voltage

    def discharge(self, power_w):
        """(time s, charge Ah, voltage V, current A) of a cell that gives a constant power until the charge at which the
        flight ended, or a ValueError where that needs a current that the flight did not have."""
        charge = np.linspace(0, self.charge_ah[-1], POINTS)
        voltage, current = self.give(power_w, charge)
        low, high = self.current_range_a
        if current.min() < low or current.max() > high:
            raise ValueError(
                f"The cells would draw {current.min():.2f}–{current.max():.2f} A, outside the "
                f"{low:.2f}–{high:.2f} A of the flight that measured them. Change the number of cells in "
                f"parallel or choose another airspeed."
            )
        return _running(voltage, charge) * 3600 / power_w, charge, voltage, current


def _check_series(trace, series_cells):
    middle = float(np.median(trace.voltage_v)) / series_cells
    if not CELL_VOLTS[0] <= middle <= CELL_VOLTS[1]:
        raise ValueError(
            f"{np.median(trace.voltage_v):.1f} V over {series_cells} cells in series is {middle:.2f} V a cell, "
            f"which no lithium cell holds in flight. Set Cells in series, in the endurance chain, to the pack "
            f"that flew."
        )


def measure(trace: PackTrace, series_cells: int, parallel_cells: int) -> FlightBattery:
    """The battery that a flight measured, as the cells of the pack that flew, or a ValueError that says why not."""
    _check_series(trace, series_cells)
    fit = trace.fit
    charge, voltage = fit.charge_ah / parallel_cells, fit.voltage_v / series_cells
    for values in (charge, voltage):
        values.flags.writeable = False
    low, high = np.quantile(trace.current_a, CURRENTS) / parallel_cells
    return FlightBattery(
        trace.name,
        trace.sha256,
        (series_cells, parallel_cells),
        trace.duration_s,
        charge,
        voltage,
        fit.current_a / parallel_cells,
        fit.resistance_ohm * parallel_cells / series_cells,
        (max(0.0, float(low)), float(high)),
        fit.rmse_v / series_cells,
        trace.left_out_ah / parallel_cells,
    )


@dataclass(frozen=True)
class DurationCheck:
    """The time one flight took between two states of charge, and the time that another flight's battery gives there."""

    battery: FlightBattery
    pack_cells: tuple[int, int]  # in series and in parallel, of the flight tested
    states_v: tuple[
        float, float
    ]  # a cell's voltage at the battery's mean current, at the start and at the end
    measured_s: float
    share: float  # of the flight's time that lies between the two states
    power_w: float  # the flight's mean there
    predicted_s: float  # the battery's time at the flight's own power, moment by moment
    chain_power_w: float | None = None
    chain_s: float | None = (
        None  # the battery's time at that power times the endurance chain's predicted over measured
    )
    chain_refusal: str = ""

    @property
    def error_pct(self):
        return 100 * (self.predicted_s / self.measured_s - 1)

    @property
    def chain_error_pct(self):
        return None if self.chain_s is None else 100 * (self.chain_s / self.measured_s - 1)


def _states(voltage_v):
    """The highest and the lowest voltage that count as states of charge: at the middle of the first falling piece of
    the curve and of the lowest one after it. The ends of a least-squares curve are its least certain points. Before its
    peak the voltage rises, as a cold battery's does while it warms up, and does not show the charge."""
    middles = (voltage_v[1:] + voltage_v[:-1]) / 2
    middles = middles[min(int(np.argmax(voltage_v)), len(middles) - 1) :]
    return float(middles[0]), float(middles.min())


def _charge_at(charge_ah, voltage_v, target_v):
    """The first charge from the curve's peak on at which its straight pieces fall to a voltage that they reach."""
    peak = int(np.argmax(voltage_v))
    k = peak + int(np.argmax(voltage_v[peak:] <= target_v))
    if k == peak:
        return float(charge_ah[peak])
    share = (voltage_v[k - 1] - target_v) / (voltage_v[k - 1] - voltage_v[k])
    return float(charge_ah[k - 1] + share * (charge_ah[k] - charge_ah[k - 1]))


def check_duration(
    trace: PackTrace,
    battery: FlightBattery,
    series_cells: int,
    parallel_cells: int,
    chain_ratio: float | None = None,
) -> DurationCheck:
    """One flight's time between two states of charge against the battery that another flight measured.

    A state of charge is a cell's voltage moved to the battery's mean current by the battery's resistance, so this
    flight adds nothing to the battery that predicts it. The two states are the highest and the lowest of _states() that
    both flights had. The battery gives this flight's own power at every moment between them, so a landing or a climb in
    between changes nothing. The time predicted is the time measured, times the charge that the battery holds between the
    states over the charge that it would have given. chain_ratio is the power that the endurance chain predicts over the
    power measured, in the flight's steady stretches; it scales the power for a second prediction. A ValueError says why
    two flights cannot be compared.
    """
    _check_series(trace, series_cells)
    charge = trace.charge_ah / parallel_cells
    moved = (
        trace.voltage_v / series_cells
        + (trace.current_a / parallel_cells - battery.current_a) * battery.resistance_ohm
    )
    knots, volts, left_over = _curve(charge, _pieces(charge, trace.duration_s), moved)
    (high, low), (battery_high, battery_low) = _states(volts), _states(battery.voltage_v)
    start, end = min(battery_high, high), max(battery_low, low)
    scatter = max(battery.rmse_v, float(np.sqrt(np.mean(left_over**2))))
    if start - end <= CLEAR_FALL * scatter:
        raise ValueError(
            f"The two flights have too little of the battery's charge in common, for voltages that scatter by "
            f"{1000 * scatter:.0f} mV around their curves. At {battery.current_a:.2f} A a cell falls from "
            f"{high:.2f} to {low:.2f} V in {trace.name}, and from {battery_high:.2f} to {battery_low:.2f} V "
            f"in {battery.source_name}."
        )
    own = [_charge_at(knots, volts, state) for state in (start, end)]
    first, last = (
        _charge_at(battery.charge_ah, battery.voltage_v, state) for state in (start, end)
    )
    drawn = np.maximum.accumulate(charge)  # a sensor's noise near zero can step back
    times = np.interp(own, drawn, trace.time_s)
    measured_s = float(times[1] - times[0])
    between = (times[0] < trace.time_s) & (trace.time_s < times[1])
    moments = np.concatenate((times[:1], trace.time_s[between], times[1:]))
    cells = series_cells * parallel_cells
    power = np.interp(moments, trace.time_s, trace.voltage_v * trace.current_a) / cells
    reached = np.interp(np.interp(moments, trace.time_s, drawn), own, (first, last))

    def lasts(scale):
        current = battery.give(scale * power, reached)[1]
        low, high = battery.current_range_a
        given = _running(current, moments)[-1]
        if (
            _running(np.where((low <= current) & (current <= high), 0, current), moments)[-1]
            > MOST_OUTSIDE * given
        ):
            raise ValueError(
                f"Most of the charge would be drawn at currents outside the {low:.2f}–{high:.2f} A per cell of "
                f"the flight that measured the battery."
            )
        return measured_s * float((last - first) * 3600 / given)

    mean, predicted_s = cells * float(_running(power, moments)[-1]) / measured_s, lasts(1)
    chain_s, refusal = None, ""
    if chain_ratio is not None:
        try:
            chain_s = lasts(chain_ratio)
        except ValueError as exc:
            refusal = str(exc)
    return DurationCheck(
        battery,
        (series_cells, parallel_cells),
        (start, end),
        measured_s,
        measured_s / trace.duration_s,
        mean,
        predicted_s,
        None if chain_ratio is None else mean * chain_ratio,
        chain_s,
        refusal,
    )


def duration_columns(check: DurationCheck) -> dict:
    """The export columns of a duration check."""
    return {
        "duration_battery": check.battery.name,
        "duration_battery_sha256": check.battery.sha256,
        "duration_battery_fingerprint": check.battery.fingerprint,
        "duration_battery_version": BATTERY_VERSION,
        "duration_pack": "{}S{}P".format(*check.pack_cells),
        "duration_state_current_a": check.battery.current_a,
        "duration_state_start_v": check.states_v[0],
        "duration_state_end_v": check.states_v[1],
        "duration_measured_s": check.measured_s,
        "duration_share_fraction": check.share,
        "duration_power_w": check.power_w,
        "duration_predicted_s": check.predicted_s,
        "duration_error_pct": check.error_pct,
        "duration_chain_power_w": check.chain_power_w,
        "duration_chain_s": check.chain_s,
        "duration_chain_error_pct": check.chain_error_pct,
        "duration_chain_refusal": check.chain_refusal,
    }
