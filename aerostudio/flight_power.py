"""Flight power check (roadmap item 6.1): battery power measured in flight against the endurance chain's.

The check finds the steady, level stretches of a flight log, averages the battery's measured voltage x current at each
airspeed and compares it with the power that endurance.py predicts for the aircraft entered. It then fits the one
aerodynamic input that the chain only assumes, the parasite drag area, and predicts each airspeed from a fit that
leaves that airspeed out. Everything here is pure and deterministic.
"""

import csv
import io
import re
from dataclasses import dataclass, fields, replace
from math import isfinite, sqrt
from numbers import Integral, Real

import numpy as np

from . import __version__, aero_lab as aero, endurance

CHECK_VERSION = 1          # increase when the results change for the same inputs
MAX_GAP_S = 3.0            # samples further apart than this are not joined by interpolation
ATMOSPHERE_TOP_M = 11_000  # the highest altitude of aero_lab's standard atmosphere
LONGEST_LOG_S = 604_800    # seven days: a longer overlap is a fault in the log's clock
ROUNDING = 1e-9            # a value that passes its limit only by floating-point rounding is at the limit
FIT_SLOPE_STEP_M2 = 1e-7   # the forward difference of the fit's slope
FIT_TOLERANCE_M2 = 1e-9    # the fit has converged when its next step is shorter
FIT_STEPS = 100
CURVE_MARGIN_M_S, CURVE_STEP_M_S = 2.0, 0.25


@dataclass(frozen=True)
class Settings:
    """What counts as steady, level flight, and the power drawn by everything except the motor."""
    window_s: int = 20
    airspeed_band_m_s: float = 2.0
    climb_limit_m_s: float = 0.3
    roll_limit_deg: float = 10.0
    lowest_airspeed_m_s: float = 8.0
    avionics_power_w: float = 0.0

    def __post_init__(self):
        def number(value, kind=Real):
            return isinstance(value, kind) and not isinstance(value, bool)

        def shown(value, unit):
            return f"{value:g} {unit}" if number(value) else repr(value)

        if not number(self.window_s, Integral) or self.window_s < 2:
            raise ValueError(f"The window must be a whole number of seconds, at least 2, not {self.window_s!r}.")
        for name, value, unit in (("airspeed band", self.airspeed_band_m_s, "m/s"),
                                  ("climb limit", self.climb_limit_m_s, "m/s"),
                                  ("roll limit", self.roll_limit_deg, "deg"),
                                  ("lowest airspeed", self.lowest_airspeed_m_s, "m/s")):
            if not (number(value) and isfinite(value) and value > 0):
                raise ValueError(f"The {name} must be a positive finite value, not {shown(value, unit)}.")
        power = self.avionics_power_w
        if not (number(power) and isfinite(power) and power >= 0):
            raise ValueError(f"The avionics power must be zero or a positive finite value, not {shown(power, 'W')}.")


@dataclass(frozen=True)
class AirspeedChoice:
    name: str
    kind: str    # "measured" or "estimated"
    true: bool   # False: indicated, converted with the standard atmosphere

    @property
    def label(self):
        return f"{self.name} ({self.kind}, {'true' if self.true else 'indicated'})"


@dataclass(frozen=True, eq=False)
class FlightLog:
    """A log's signals in one-second cells: cell k covers start_s + k to start_s + k + 1; NaN is a missing cell."""
    source_name: str
    source_sha256: str
    importer: str
    importer_version: int
    airspeed_choice: AirspeedChoice
    signals: tuple[tuple[str, str, str], ...]  # (quantity, signal name, kind) of each signal used
    start_s: int
    airspeed_m_s: np.ndarray     # true airspeed
    altitude_m: np.ndarray
    roll_deg: np.ndarray | None  # None: the log has no roll signal
    voltage_v: np.ndarray
    power_w: np.ndarray
    warnings: tuple[str, ...] = ()

    @property
    def duration_s(self):
        return len(self.airspeed_m_s)


@dataclass(frozen=True)
class Window:
    """One steady window's means. The climb rate is that of the energy height, so it counts a change of speed."""
    start_s: int
    airspeed_m_s: float
    altitude_m: float
    climb_m_s: float
    voltage_v: float
    power_w: float


@dataclass(frozen=True)
class SpeedPoint:
    """The means over the windows at one airspeed, and the battery power predicted there. None: there is no value."""
    windows: tuple[Window, ...]
    airspeed_m_s: float
    altitude_m: float
    climb_m_s: float
    voltage_v: float
    measured_power_w: float
    predicted_power_w: float | None = None      # at the drag area entered
    refusal: str = ""                           # why there is no prediction
    scatter_w: float | None = None              # standard deviation over the windows of measured minus predicted
    climb_allowance_w: float | None = None      # the part of the prediction that the climb rate causes
    fitted_power_w: float | None = None         # at the drag area fitted to every predicted point
    withheld_drag_area_m2: float | None = None  # fitted without this point
    withheld_power_w: float | None = None       # predicted here from that fit
    withheld_refusal: str = ""                  # why there is no withheld prediction

    def _error(self, power_w):
        return None if power_w is None else power_w - self.measured_power_w

    @property
    def error_w(self):
        return self._error(self.predicted_power_w)

    @property
    def error_pct(self):
        return None if self.error_w is None else 100 * self.error_w / self.measured_power_w

    @property
    def fitted_error_w(self):
        return self._error(self.fitted_power_w)

    @property
    def withheld_error_w(self):
        return self._error(self.withheld_power_w)

    @property
    def level_power_w(self):
        """The measured power minus the climb allowance, to set beside a level-flight curve."""
        return None if self.climb_allowance_w is None else self.measured_power_w - self.climb_allowance_w


@dataclass(frozen=True)
class PowerCheck:
    """The comparison. Each statistic is None when its count of speed points is 0."""
    log: FlightLog
    case: endurance.EnduranceCase
    settings: Settings
    points: tuple[SpeedPoint, ...]  # in order of airspeed
    bias_w: float | None            # mean of predicted minus measured, at the drag area entered
    rmse_w: float | None
    count: int
    fitted_drag_area_m2: float | None
    fit_refusal: str
    fitted_rmse_w: float | None
    fitted_count: int
    withheld_rmse_w: float | None
    withheld_count: int
    warnings: tuple[str, ...]


# Reading the log

def _plain(dataset):
    """The signals of first instances: a second sensor is a choice only for the airspeed."""
    return [signal for signal in dataset.signals if not re.search(r"_instance_\d+$", signal.name)]


def _contains(name, *words):
    return any(word in name.casefold() for word in words)


def airspeed_choices(dataset) -> tuple[AirspeedChoice, ...]:
    """The log's airspeeds, the default first: measured before estimated, then true before indicated."""
    choices = []
    for signal in dataset.signals:
        if signal.unit == "m/s" and signal.kind != "commanded" and _contains(signal.name, "airspeed"):
            words = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", signal.name).casefold())
            choices.append(AirspeedChoice(signal.name, signal.kind, "true" in words or "tas" in words))
    return tuple(sorted(choices, key=lambda choice: (choice.kind != "measured", not choice.true)))


def _find(dataset, quantity, unit, name, header, preferred, named=""):
    """The signal called name, else the only measured one in this unit, else the only one with a preferred word."""
    plain = _plain(dataset)
    exact = next((signal for signal in plain if signal.name == name), None)
    if exact is not None:
        return exact
    found = [s for s in plain if s.unit == unit and s.kind == "measured" and _contains(s.name, named)]
    if not found:
        raise ValueError(f"{dataset.source_name} has no measured {quantity}. The flight power check needs a column "
                         f"such as {header!r}.")
    best = found if len(found) == 1 else [signal for signal in found if _contains(signal.name, *preferred)]
    if len(best) != 1:
        raise ValueError(f"{dataset.source_name} has {len(found)} signals that could be the {quantity}: "
                         f"{', '.join(signal.name for signal in found)}. Name only one of them like {header!r}.")
    return best[0]


def _samples(signal):
    return np.array(signal.times_s), np.array(signal.values)


def battery_power(voltage, current):
    """(times, W) of voltage x current, sample by sample, at the voltage's times.

    Where the two signals' times differ, the current is interpolated linearly to the voltage's times inside its own
    span, but not between samples more than MAX_GAP_S apart: that would invent the current of a dropout.
    """
    (times, volts), (current_times, amps) = _samples(voltage), _samples(current)
    if voltage.times_s == current.times_s:
        return times, volts * amps
    inside = (times >= current_times[0]) & (times <= current_times[-1])
    times, volts = times[inside], volts[inside]
    before = np.searchsorted(current_times, times, "right") - 1
    after = np.minimum(before + 1, len(current_times) - 1)
    known = (current_times[after] - current_times[before] <= MAX_GAP_S + ROUNDING) | (times == current_times[before])
    return times[known], volts[known] * np.interp(times[known], current_times, amps)


def one_second_cells(times, values, start_s, count):
    """The mean of the samples in each second from start_s. A second without one is interpolated at its centre between
    its neighbouring samples if they are at most MAX_GAP_S apart, and is otherwise NaN."""
    index = np.floor(times).astype(np.int64) - start_s
    inside = (index >= 0) & (index < count)
    number = np.bincount(index[inside], minlength=count)
    total = np.bincount(index[inside], weights=values[inside], minlength=count)
    cells = np.full(count, np.nan)
    np.divide(total, number, out=cells, where=number > 0)
    empty = np.flatnonzero(number == 0)
    after = np.searchsorted(times, start_s + empty)
    between = (after > 0) & (after < len(times))
    empty, after = empty[between], after[between]
    near = times[after] - times[after - 1] <= MAX_GAP_S + ROUNDING
    empty, after = empty[near], after[near]
    t0, t1, v0, v1 = times[after - 1], times[after], values[after - 1], values[after]
    cells[empty] = v0 + (v1 - v0) * (start_s + empty + 0.5 - t0) / (t1 - t0)
    return cells


def true_airspeed(indicated_m_s, altitude_m):
    """V_true = V_ind sqrt(rho0 / rho(h)) in the 1976 ISA. Altitudes below 0 m count as 0 m; one above the model's
    11,000 m gives NaN, a missing cell."""
    density = [aero.atmosphere(max(0.0, h)).density_kg_m3 if h <= ATMOSPHERE_TOP_M else np.nan
               for h in altitude_m]
    return indicated_m_s * np.sqrt(aero.atmosphere(0).density_kg_m3 / np.array(density))


def read_log(dataset, airspeed=None) -> FlightLog:
    """The signals the check needs from an imported measured_data.Dataset, in one-second cells.

    airspeed names one of airspeed_choices(dataset); None takes the first. A missing or ambiguous signal is a
    ValueError that says which quantity it is.
    """
    choices = airspeed_choices(dataset)
    if not choices:
        raise ValueError(f"{dataset.source_name} has no airspeed. The flight power check needs a column such as "
                         f"'True airspeed (m/s)'; a ground speed does not replace it, because it includes the wind.")
    choice = choices[0] if airspeed is None else next((c for c in choices if c.name == airspeed), None)
    if choice is None:
        raise ValueError(f"{dataset.source_name} has no airspeed called {airspeed!r}. Choose one of "
                         f"{', '.join(c.name for c in choices)}.")
    pack = ("battery", "pack")
    used = {
        "airspeed": dataset.signal(choice.name),
        "altitude": _find(dataset, "altitude", "m", "altitude_m", "Altitude (m)", ("baro",), "altitude"),
        "battery voltage": _find(dataset, "battery voltage", "V", "battery_voltage_v", "Battery voltage (V)", pack),
        "battery current": _find(dataset, "battery current", "A", "battery_current_a", "Battery current (A)", pack),
    }
    warnings = []
    if choice.kind == "estimated":
        warnings.append(f"The airspeed {choice.name} is an autopilot estimate, not a sensor's measurement.")
    if not choice.true:
        warnings.append(f"The airspeed {choice.name} is indicated. It was converted to true airspeed with the standard "
                        f"atmosphere's density at the logged altitude, not with the density on the day.")
    others = [s.name for s in dataset.signals if any(s.values) and re.fullmatch(
        f"({re.escape(used['battery voltage'].name)}|{re.escape(used['battery current'].name)})_instance_\\d+", s.name)]
    if others:
        warnings.append(f"The log has a second battery or battery sensor ({', '.join(others)}). The measured power is "
                        f"{used['battery voltage'].name} x {used['battery current'].name} only. If the motor also drew "
                        f"from another battery, the measured power is too low.")
    rolls = [s for s in _plain(dataset) if s.name == "roll_deg"] or [
        s for s in _plain(dataset) if s.unit == "deg" and s.kind != "commanded" and _contains(s.name, "roll", "bank")]
    if len(rolls) == 1:
        used["roll"] = rolls[0]
    else:
        found = f"more than one roll signal ({', '.join(s.name for s in rolls)})" if rolls else "no roll signal"
        warnings.append(f"The log has {found}, so turns are not excluded. A turn needs more power than level flight.")

    first = max(signal.times_s[0] for signal in used.values())
    last = min(signal.times_s[-1] for signal in used.values())
    start_s = int(np.ceil(first))
    count = int(np.floor(last)) - start_s
    if count < 1:
        spans = "; ".join(f"{what} {s.times_s[0]:,.1f} to {s.times_s[-1]:,.1f} s" for what, s in used.items())
        raise ValueError(f"The signals of {dataset.source_name} do not overlap for a whole second: {spans}.")
    if count > LONGEST_LOG_S:
        raise ValueError(f"The signals of {dataset.source_name} overlap for {count:,} s, longer than the "
                         f"{LONGEST_LOG_S:,} s (seven days) that the check reads. Check the log's time column.")

    cells = {what: one_second_cells(*_samples(signal), start_s, count) for what, signal in used.items()}
    power = one_second_cells(*battery_power(used["battery voltage"], used["battery current"]), start_s, count)
    speed = cells["airspeed"] if choice.true else true_airspeed(cells["airspeed"], cells["altitude"])
    high = 0 if choice.true else int(np.sum(cells["altitude"] > ATMOSPHERE_TOP_M))
    if high:
        warnings.append(f"The logged altitude is above {ATMOSPHERE_TOP_M:,} m for {high:,} s of {count:,} s. The "
                        f"standard atmosphere model ends there, so the indicated airspeed has no true airspeed and "
                        f"those seconds are left out. Check that the altitude is in metres.")
    return FlightLog(dataset.source_name, dataset.source_sha256, dataset.importer, dataset.importer_version, choice,
                     tuple((what, signal.name, signal.kind) for what, signal in used.items()), start_s, speed,
                     cells["altitude"], cells.get("roll"), cells["battery voltage"], power, tuple(warnings))


# Steady windows and speed points

def _scan(log, settings):
    """The steady windows, then how many windows each limit excludes, as {limit in words: count}."""
    n = settings.window_s
    if log.duration_s < n:
        raise ValueError(f"The signals of {log.source_name} overlap for {log.duration_s} s, less than one window of "
                         f"{n} s. Choose a shorter window or a longer log.")

    def windows(cells):
        return np.lib.stride_tricks.sliding_window_view(cells, n)

    centred = np.arange(n) - (n - 1) / 2
    weights = centred / (centred @ centred)  # the least-squares slope per second of n cells is cells @ weights
    signals = [log.airspeed_m_s, log.altitude_m, log.voltage_v, log.power_w]
    speed, altitude, voltage, power = map(windows, signals)
    bank = np.zeros(len(speed))
    if log.roll_deg is not None:
        signals.append(log.roll_deg)
        bank = windows(np.abs(log.roll_deg)).max(axis=1)
    complete = windows(np.isfinite(signals).all(axis=0)).all(axis=1)
    mean_speed, mean_power, rise = speed.mean(axis=1), power.mean(axis=1), altitude @ weights
    passed = {  # a comparison with NaN, a missing cell, is False
        f"the {settings.airspeed_band_m_s:g} m/s airspeed band":
            speed.max(axis=1) - speed.min(axis=1) <= settings.airspeed_band_m_s + ROUNDING,
        f"the {settings.roll_limit_deg:g} deg roll limit": bank <= settings.roll_limit_deg + ROUNDING,
        f"the {settings.climb_limit_m_s:g} m/s climb limit": np.abs(rise) <= settings.climb_limit_m_s + ROUNDING,
        f"the {settings.lowest_airspeed_m_s:g} m/s lowest airspeed":
            mean_speed >= settings.lowest_airspeed_m_s - ROUNDING,
        "a mean battery power that is not positive": mean_power > 0,
    }
    high = np.zeros(len(speed), bool)  # true_airspeed() leaves these cells out: no sample is missing from the log
    if not log.airspeed_choice.true:
        high = windows(log.altitude_m > ATMOSPHERE_TOP_M).any(axis=1)
    excluded = {f"missing samples, a gap of more than {MAX_GAP_S:g} s": int(np.sum(~complete & ~high)),
                f"an altitude above {ATMOSPHERE_TOP_M:,} m, where the standard atmosphere model ends and an indicated "
                f"airspeed cannot be converted": int(np.sum(high))}
    excluded |= {limit: int(np.sum(complete & ~ok)) for limit, ok in passed.items()}
    steady = np.flatnonzero(complete & np.all(list(passed.values()), axis=0))
    found, at = [], 0
    while at < len(steady):
        k = int(steady[at])
        climb = rise[k] + mean_speed[k] * (speed[k] @ weights) / aero.G
        found.append(Window(log.start_s + k, float(mean_speed[k]), float(altitude[k].mean()), float(climb),
                            float(voltage[k].mean()), float(mean_power[k])))
        at = int(np.searchsorted(steady, k + n))
    return tuple(found), excluded


def steady_windows(log: FlightLog, settings: Settings = Settings()) -> tuple[Window, ...]:
    """The steady windows in order of time: none overlap, and each lasts settings.window_s."""
    return _scan(log, settings)[0]


def speed_groups(windows, band_m_s) -> list[tuple[Window, ...]]:
    """The windows grouped by airspeed, slowest first. A group that spans more than the band is split at its largest
    gap, the first of equal gaps, until none does."""
    waiting, groups = [sorted(windows, key=lambda window: window.airspeed_m_s)], []
    while waiting:
        group = waiting.pop()
        speeds = np.array([window.airspeed_m_s for window in group])
        if speeds[-1] - speeds[0] <= band_m_s + ROUNDING:
            groups.append(tuple(sorted(group, key=lambda window: window.start_s)))
            continue
        gaps = np.diff(speeds)
        cut = int(np.argmax(gaps >= gaps.max() - ROUNDING)) + 1
        waiting += [group[cut:], group[:cut]]  # the slower part is taken next
    return groups


def _point(windows):
    means = (float(np.mean([getattr(window, name) for window in windows]))
             for name in ("airspeed_m_s", "altitude_m", "climb_m_s", "voltage_v", "power_w"))
    return SpeedPoint(windows, *means)


# Predicted power

@dataclass(frozen=True)
class _Condition:
    """One flight condition with the wing or the aircraft polar solved. Nothing here depends on the parasite drag area."""
    airspeed_m_s: float
    climb_m_s: float
    voltage_v: float
    wing_drag_n: float
    q_pa: float
    density_kg_m3: float


def _condition(case, airspeed_m_s, altitude_m, climb_m_s, voltage_v):
    if altitude_m > ATMOSPHERE_TOP_M:
        raise endurance.Refused(f"The logged altitude, {altitude_m:,.0f} m, is above the {ATMOSPHERE_TOP_M:,} m that "
                                f"the standard atmosphere model covers.", outside=True)
    wing = replace(case.wing, altitude_m=max(0.0, altitude_m))
    solved = endurance.drag(wing, airspeed_m_s, 0.0, case.section_polar, case.aircraft_polar)
    return _Condition(airspeed_m_s, climb_m_s, voltage_v, solved.total_drag_n, solved.q_pa, solved.density_kg_m3)


def _power(case, at, drag_area_m2, avionics_power_w):
    """Battery power (W) at a solved condition: the chain's propeller, motor and controller, then the avionics."""
    drag_n = at.wing_drag_n + at.q_pa * drag_area_m2
    thrust_n = drag_n + case.wing.mass_kg * aero.G * at.climb_m_s / at.airspeed_m_s
    if thrust_n <= 0:
        raise endurance.Refused(f"At {at.airspeed_m_s:.1f} m/s a sink of {-at.climb_m_s:.2f} m/s balances more than "
                                f"the {drag_n:.2f} N of drag, so the propeller gives no thrust ({thrust_n:.2f} N). "
                                f"The chain has no windmilling propeller.")
    propeller = endurance.GENERIC_PROPELLER if case.propeller is None else case.propeller
    point = endurance.propeller_point(propeller, thrust_n, at.airspeed_m_s, case.propeller_diameter_m,
                                      at.density_kg_m3)
    motor = endurance.motor_point(point.torque_n_m, point.speed_rpm, *endurance.motor_constants(case))
    if motor.voltage_v > at.voltage_v:
        raise endurance.Refused(f"At {at.airspeed_m_s:.1f} m/s the motor needs {motor.voltage_v:.2f} V, more than the "
                                f"{at.voltage_v:.2f} V that the flight's battery held on average. Check the propeller "
                                f"and the motor's Kv.")
    controller = endurance.controller_point(motor.voltage_v, motor.input_power_w,
                                            endurance.controller_efficiency(case), at.voltage_v)
    return controller.input_power_w + avionics_power_w


def battery_power_w(case, airspeed_m_s, altitude_m, climb_m_s, voltage_v, drag_area_m2, avionics_power_w=0.0) -> float:
    """The battery power the chain predicts at one flight condition, or endurance.Refused.

    The thrust is the drag plus m g climb / V. With no climb, no avionics power and the case's own altitude and drag
    area this is the chain's pack power exactly, but it does not depend on the chain's battery: the only voltage limit
    is voltage_v, which the flight measured. Altitudes below 0 m count as 0 m.
    """
    if not (isfinite(drag_area_m2) and drag_area_m2 >= 0):
        raise ValueError("The parasite drag area must be zero or a positive finite value.")
    return _power(case, _condition(case, airspeed_m_s, altitude_m, climb_m_s, voltage_v), drag_area_m2,
                  avionics_power_w)


def _or_none(function, *arguments):
    try:
        return function(*arguments)
    except endurance.Refused:
        return None


def _predict(case, point, avionics_power_w):
    """(the point with its prediction, scatter and climb allowance at the drag area entered, its solved condition)."""
    area = case.parasite_drag_area_m2
    powers = [(window.power_w, _or_none(battery_power_w, case, window.airspeed_m_s, window.altitude_m,
                                        window.climb_m_s, window.voltage_v, area, avionics_power_w))
              for window in point.windows]
    differences = [measured - predicted for measured, predicted in powers if predicted is not None]
    scatter = float(np.std(differences, ddof=1)) if len(differences) > 1 else None
    try:
        at = _condition(case, point.airspeed_m_s, point.altitude_m, point.climb_m_s, point.voltage_v)
        power = _power(case, at, area, avionics_power_w)
    except endurance.Refused as exc:
        return replace(point, refusal=str(exc), scatter_w=scatter), None
    level = _or_none(_power, case, replace(at, climb_m_s=0.0), area, avionics_power_w)
    return replace(point, predicted_power_w=power, scatter_w=scatter,
                   climb_allowance_w=None if level is None else power - level), at


# The fit

def _fit(case, conditions, measured_w, avionics_power_w):
    """(drag area m², "") with the least sum of squared errors, or (None, why there is none).

    Gauss-Newton in the one unknown from the case's drag area, where every condition has a prediction. A step that a
    refusal stops is halved, and none goes below zero.
    """
    def powers(area):
        return np.array([_power(case, at, area, avionics_power_w) for at in conditions])

    def stopped(area, wanted, refusal):
        asked = "" if wanted is None else (f" The measured power asks for about {wanted:.4f} m², where the chain has no "
                                           f"prediction.")
        return None, (f"The fit stops at a drag area of {area:.4f} m² before it reaches its best value.{asked} "
                      f"{refusal} Check the measured voltage and current too.")

    area, measured = case.parasite_drag_area_m2, np.array(measured_w)
    beyond = None, None  # the last whole step that a refusal stopped: its drag area, and the refusal there
    predicted = powers(area)
    for _ in range(FIT_STEPS):
        try:
            slope = (powers(area + FIT_SLOPE_STEP_M2) - predicted) / FIT_SLOPE_STEP_M2
        except endurance.Refused as exc:
            return stopped(area, *(beyond if beyond[1] else (None, exc)))
        step = float((measured - predicted) @ slope / (slope @ slope))
        if abs(step) <= FIT_TOLERANCE_M2:
            return area, ""
        if area == 0 and step < 0:
            return None, ("No drag area fits: the flight used less power than the chain needs without any parasite "
                          "drag, so another input is wrong. Check the mass, the propeller, the motor and the avionics "
                          "power.")
        step = max(step, -area)
        whole = area + step
        while True:
            try:
                predicted = powers(area + step)
                break
            except endurance.Refused as exc:
                if area + step == whole:
                    beyond = whole, exc
                step /= 2
                if abs(step) <= FIT_TOLERANCE_M2:
                    return stopped(area, *beyond)
        area += step
    return None, f"The fit of the drag area did not settle in {FIT_STEPS} steps."


def _rmse(errors):
    return sqrt(sum(error**2 for error in errors) / len(errors)) if errors else None


def _withhold(case, points, conditions, avionics_power_w):
    """The points, each with the drag area fitted to the others and the power predicted from it."""
    results = []
    for i, (point, at) in enumerate(zip(points, conditions)):
        others = [other.measured_power_w for other in points[:i] + points[i + 1:]]
        area, refusal = _fit(case, conditions[:i] + conditions[i + 1:], others, avionics_power_w)
        power = None
        if area is not None:
            try:
                power = _power(case, at, area, avionics_power_w)
            except endurance.Refused as exc:
                refusal = str(exc)
        results.append(replace(point, withheld_drag_area_m2=area, withheld_power_w=power, withheld_refusal=refusal))
    return results


def check(log: FlightLog, case: endurance.EnduranceCase, settings: Settings = Settings()) -> PowerCheck:
    """Measured against predicted battery power at each airspeed flown, the fitted drag area and its withheld errors.

    Errors are predicted minus measured. A point that endurance.py refuses keeps the reason and is left out of the
    statistics and the fit. A log without a steady window, or an invalid input of the case, is a ValueError.
    """
    windows, excluded = _scan(log, settings)
    if not windows:
        limit, count = max(excluded.items(), key=lambda item: item[1])
        total = log.duration_s - settings.window_s + 1
        advice = ("Check that the altitude is in metres." if "altitude above" in limit else
                  "Choose a shorter window or another limit, or fly longer level stretches at a constant airspeed.")
        raise ValueError(f"No steady window of {settings.window_s} s was found in the {log.duration_s:,} s searched. "
                         f"Most windows were excluded by {limit}: {count:,} of {total:,}. {advice}")
    avionics = settings.avionics_power_w
    results = [_predict(case, _point(group), avionics) for group in speed_groups(windows, settings.airspeed_band_m_s)]
    points = [point for point, at in results if at is not None]
    conditions = [at for _, at in results if at is not None]
    refused = [point for point, at in results if at is None]
    errors = [point.error_w for point in points]
    area, fit_refusal = None, "No airspeed has a prediction, so there is nothing to fit."
    if points:
        area, fit_refusal = _fit(case, conditions, [point.measured_power_w for point in points], avionics)
    if area is not None:
        points = [replace(point, fitted_power_w=_power(case, at, area, avionics))
                  for point, at in zip(points, conditions)]
    warnings = list(log.warnings)
    if len(points) > 1:
        points = _withhold(case, points, conditions, avionics)
    elif points:
        warnings.append("Only one airspeed has a prediction, so the fit is not checked: there is no withheld error.")
        points = [replace(points[0], withheld_refusal="There is no other airspeed to fit.")]
    if avionics == 0:
        warnings.append("The avionics power is 0 W, so the power of the autopilot and the payload counts as drag.")
    fitted = [point.fitted_error_w for point in points if point.fitted_power_w is not None]
    withheld = [point.withheld_error_w for point in points if point.withheld_power_w is not None]
    return PowerCheck(log, case, settings, tuple(sorted(points + refused, key=lambda point: point.airspeed_m_s)),
                      sum(errors) / len(errors) if errors else None, _rmse(errors), len(errors), area, fit_refusal,
                      _rmse(fitted), len(fitted), _rmse(withheld), len(withheld), tuple(warnings))


def power_curve(result: PowerCheck, drag_area_m2: float) -> tuple[tuple[float, float | None], ...]:
    """(airspeed m/s, battery power W or None where it is refused) in level flight at the points' mean altitude and
    voltage, from 2 m/s below the slowest point to 2 m/s above the fastest."""
    altitude = float(np.mean([point.altitude_m for point in result.points]))
    voltage = float(np.mean([point.voltage_v for point in result.points]))
    low = result.points[0].airspeed_m_s - CURVE_MARGIN_M_S
    span = result.points[-1].airspeed_m_s + CURVE_MARGIN_M_S - low
    speeds = (low + CURVE_STEP_M_S * i for i in range(int(span / CURVE_STEP_M_S + ROUNDING) + 1))
    return tuple((speed, _or_none(battery_power_w, result.case, speed, altitude, 0.0, voltage, drag_area_m2,
                                  result.settings.avionics_power_w)) for speed in speeds if speed > 0)


def check_csv(result: PowerCheck) -> str:
    """One row per speed point, then on every row the statistics, settings, log and inputs behind it."""
    log, case = result.log, result.case
    wing, polar, fit = case.wing, case.section_polar, case.motor_fit
    propeller = endurance.GENERIC_PROPELLER if case.propeller is None else case.propeller
    kv, no_load, resistance = endurance.motor_constants(case)
    conditions = {
        "entered_drag_area_m2": case.parasite_drag_area_m2, "fitted_drag_area_m2": result.fitted_drag_area_m2,
        "fit_refusal": result.fit_refusal, "bias_w": result.bias_w, "rmse_w": result.rmse_w,
        "rmse_count": result.count, "fitted_rmse_w": result.fitted_rmse_w, "fitted_rmse_count": result.fitted_count,
        "withheld_rmse_w": result.withheld_rmse_w, "withheld_rmse_count": result.withheld_count,
        **{field.name: getattr(result.settings, field.name) for field in fields(Settings)},
        "log_file": log.source_name, "log_sha256": log.source_sha256, "log_importer": log.importer,
        "log_importer_version": log.importer_version,
        "airspeed_reference": "true" if log.airspeed_choice.true else "indicated",
    }
    used = {what: (name, kind) for what, name, kind in log.signals}
    for what in ("airspeed", "altitude", "battery voltage", "battery current", "roll"):
        column = what.replace(" ", "_") + "_signal"
        conditions[column], conditions[column + "_kind"] = used.get(what, ("", ""))
    conditions |= {
        "mass_kg": wing.mass_kg, "area_m2": wing.area_m2, "chord_m": wing.chord_m,
        "span_efficiency_fraction": wing.span_efficiency,
        "section_data": aero.TUNNEL_SECTION if polar is None else aero.IMPORTED_SECTION,
        "airfoil_data_file": aero.DATA_FILE.name if polar is None else polar.source_name,
        "airfoil_data_sha256": aero.data_sha256() if polar is None else polar.sha256,
        "propeller": propeller.name, "propeller_basis": propeller.basis, "propeller_sha256": propeller.sha256,
        "propeller_diameter_m": case.propeller_diameter_m, "motor_kv_rpm_per_v": kv,
        "motor_no_load_current_a": no_load, "motor_resistance_ohm": resistance,
        "motor_basis": "assumed" if fit is None else "measured",
        "motor_fit_file": "" if fit is None else fit.source_name, "motor_fit_sha256": "" if fit is None else fit.sha256,
        "controller_efficiency_fraction": endurance.controller_efficiency(case),
        "check_version": CHECK_VERSION, "studio_version": __version__,
    }
    conditions = endurance.with_aircraft_polar(conditions, case.aircraft_polar)
    rows = [{
        "airspeed_m_s": point.airspeed_m_s, "windows_count": len(point.windows),
        "window_starts_s": ";".join(str(window.start_s) for window in point.windows), "altitude_m": point.altitude_m,
        "climb_m_s": point.climb_m_s, "battery_voltage_v": point.voltage_v, "measured_power_w": point.measured_power_w,
        "scatter_w": point.scatter_w, "climb_allowance_w": point.climb_allowance_w,
        "predicted_power_w": point.predicted_power_w, "error_w": point.error_w, "error_pct": point.error_pct,
        "refusal": point.refusal, "fitted_power_w": point.fitted_power_w,
        "withheld_drag_area_m2": point.withheld_drag_area_m2, "withheld_power_w": point.withheld_power_w,
        "withheld_error_w": point.withheld_error_w, "withheld_refusal": point.withheld_refusal, **conditions,
    } for point in result.points]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()
