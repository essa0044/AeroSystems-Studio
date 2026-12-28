"""Flight power check (roadmap item 6.1): battery power measured in flight against the endurance chain's.

The check finds the steady, level stretches of a flight log, averages the battery's measured voltage x current at each
airspeed and compares it with the power that endurance.py predicts for the aircraft entered. It then fits the one
aerodynamic input that the chain only assumes, the parasite drag area, and predicts each airspeed from a fit that
leaves that airspeed out. A table of steady points, averaged before Studio reads it, can take the log's place. Where the
propeller's speed was measured too, power is also predicted without the drag model. Comparing the two on common
airspeeds tests the predicted operating point without uniquely identifying its cause (roadmap item 6.5). This is pure and
deterministic.
"""

import csv
import hashlib
import io
import re
from dataclasses import dataclass, fields, replace
from math import inf, isfinite, pi, sqrt
from numbers import Integral, Real

import numpy as np

from . import __version__, aero_lab as aero, csv_import, endurance, flight_battery, measured_import
from .measured_data import UNITS, convert

CHECK_VERSION = 1  # increase when the results change for the same inputs
MAX_GAP_S = 3.0  # samples further apart than this are not joined by interpolation
ATMOSPHERE_TOP_M = 11_000  # the highest altitude of aero_lab's standard atmosphere
LONGEST_LOG_S = 604_800  # seven days: a longer overlap is a fault in the log's clock
ROUNDING = 1e-9  # a value that passes its limit only by floating-point rounding is at the limit
FIT_SLOPE_STEP_M2 = 1e-7  # the forward difference of the fit's slope
FIT_TOLERANCE_M2 = 1e-9  # the fit has converged when its next step is shorter
FIT_STEPS = 100
CURVE_MARGIN_M_S, CURVE_STEP_M_S = 2.0, 0.25
POINTS_VERSION = 1  # of read_points(): increase when it reads the same table differently
MOST_POINTS = 40  # a longer table is more likely a log without its time column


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
            raise ValueError(
                f"The window must be a whole number of seconds, at least 2, not {self.window_s!r}."
            )
        for name, value, unit in (
            ("airspeed band", self.airspeed_band_m_s, "m/s"),
            ("climb limit", self.climb_limit_m_s, "m/s"),
            ("roll limit", self.roll_limit_deg, "deg"),
            ("lowest airspeed", self.lowest_airspeed_m_s, "m/s"),
        ):
            if not (number(value) and isfinite(value) and value > 0):
                raise ValueError(
                    f"The {name} must be a positive finite value, not {shown(value, unit)}."
                )
        power = self.avionics_power_w
        if not (number(power) and isfinite(power) and power >= 0):
            raise ValueError(
                f"The avionics power must be zero or a positive finite value, not {shown(power, 'W')}."
            )


@dataclass(frozen=True)
class AirspeedChoice:
    name: str
    kind: str  # "measured" or "estimated"
    true: bool  # False: indicated, converted with the standard atmosphere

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
    airspeed_m_s: np.ndarray  # true airspeed
    altitude_m: np.ndarray
    roll_deg: np.ndarray | None  # None: the log has no roll signal
    voltage_v: np.ndarray
    power_w: np.ndarray
    warnings: tuple[str, ...] = ()
    speed_rpm: np.ndarray | None = None  # of the propeller; None: the log has no motor speed
    simulator: str | None = None  # what wrote the log when no aircraft flew, as Dataset.simulator

    @property
    def duration_s(self):
        return len(self.airspeed_m_s)


@dataclass(frozen=True)
class Window:
    """One steady window's means, or one row of a table. The climb rate is that of the energy height, so it counts a
    change of speed."""

    start_s: int | None  # None: a row of a table
    airspeed_m_s: float
    altitude_m: float | None  # None, in a table only: the altitude of the aircraft's inputs
    climb_m_s: float
    voltage_v: float | None  # None, in a table only: no voltage limits the motor
    power_w: float
    speed_rpm: float | None = None  # of the propeller; None: not measured throughout
    count: int = 1  # the windows that a table's row averages


@dataclass(frozen=True)
class PointTable:
    """Steady points that were averaged before Studio reads them, one row each: a test report's table, or the points of
    a published figure. It takes the place of a FlightLog."""

    source_name: str
    source_sha256: str
    airspeed_choice: AirspeedChoice
    signals: tuple[tuple[str, str, str], ...]  # (quantity, column name, kind) of each column used
    windows: tuple[Window, ...]  # in order of airspeed
    scatter_w: tuple[float | None, ...]  # the standard deviation that each row gives
    warnings: tuple[str, ...] = ()
    importer = "points"
    importer_version = POINTS_VERSION
    simulator = None


@dataclass(frozen=True)
class SpeedPoint:
    """The means over the windows at one airspeed, and the battery power predicted there. None: there is no value."""

    windows: tuple[Window, ...]
    airspeed_m_s: float
    altitude_m: float
    climb_m_s: float
    voltage_v: float
    measured_power_w: float
    predicted_power_w: float | None = None  # at the drag area entered
    refusal: str = ""  # why there is no prediction
    scatter_w: float | None = (
        None  # standard deviation over the windows of measured minus predicted
    )
    climb_allowance_w: float | None = None  # the part of the prediction that the climb rate causes
    fitted_power_w: float | None = None  # at the drag area fitted to every predicted point
    withheld_drag_area_m2: float | None = None  # fitted without this point
    withheld_power_w: float | None = None  # predicted here from that fit
    withheld_refusal: str = ""  # why there is no withheld prediction
    speed_rpm: float | None = None  # the propeller's measured speed
    speed_power_w: float | None = (
        None  # battery power predicted from that speed, without the drag model
    )
    speed_thrust_n: float | None = None  # the propellers' thrust at that speed
    needed_thrust_n: float | None = (
        None  # the thrust that the drag model asks for, at the drag area entered
    )
    speed_refusal: str = ""  # why the measured speed gives no power
    predicted_speed_rpm: float | None = None  # propeller speed at the entered drag area

    def _error(self, power_w):
        return None if power_w is None else power_w - self.measured_power_w

    @property
    def count(self):
        return sum(window.count for window in self.windows)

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
    def speed_error_w(self):
        return self._error(self.speed_power_w)

    @property
    def power_change_at_recorded_rpm_w(self):
        """Change in predicted power when the recorded rpm replaces the chain's own rpm."""
        if self.speed_power_w is None or self.predicted_power_w is None:
            return None
        return self.speed_power_w - self.predicted_power_w

    @property
    def level_power_w(self):
        """The measured power minus the climb allowance, to set beside a level-flight curve."""
        return (
            None
            if self.climb_allowance_w is None
            else self.measured_power_w - self.climb_allowance_w
        )


@dataclass(frozen=True)
class PowerCheck:
    """The comparison. Each statistic is None when its count of speed points is 0."""

    log: FlightLog | PointTable
    case: endurance.EnduranceCase
    settings: Settings
    points: tuple[SpeedPoint, ...]  # in order of airspeed
    bias_w: float | None  # mean of predicted minus measured, at the drag area entered
    rmse_w: float | None
    count: int
    fitted_drag_area_m2: float | None
    fit_refusal: str
    fitted_rmse_w: float | None
    fitted_count: int
    withheld_rmse_w: float | None
    withheld_count: int
    warnings: tuple[str, ...]
    speed_bias_w: float | None = (
        None  # mean of predicted from the measured propeller speed minus measured
    )
    speed_rmse_w: float | None = None
    speed_count: int = 0

    @property
    def paired_points(self):
        """Only airspeeds where both predictions exist. Either calculation can refuse a row."""
        return tuple(p for p in self.points if p.power_change_at_recorded_rpm_w is not None)


# Reading the log


def _plain(dataset):
    """The signals of first instances: a second sensor is a choice only for the airspeed."""
    return [signal for signal in dataset.signals if not re.search(r"_instance_\d+$", signal.name)]


def _contains(name, *words):
    return any(word in name.casefold() for word in words)


def _says_true(name):
    words = re.findall(r"[a-z]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name).casefold())
    return "true" in words or "tas" in words


def airspeed_choices(dataset) -> tuple[AirspeedChoice, ...]:
    """The log's airspeeds, the default first: measured before estimated, then true before indicated."""
    choices = [
        AirspeedChoice(signal.name, signal.kind, _says_true(signal.name))
        for signal in dataset.signals
        if signal.unit == "m/s"
        and signal.kind != "commanded"
        and _contains(signal.name, "airspeed")
    ]
    return tuple(sorted(choices, key=lambda choice: (choice.kind != "measured", not choice.true)))


def _find(dataset, quantity, unit, name, header, preferred, named=""):
    """The signal called name, else the only measured one in this unit, else the only one with a preferred word."""
    plain = _plain(dataset)
    exact = next((signal for signal in plain if signal.name == name), None)
    if exact is not None:
        return exact
    found = [
        s for s in plain if s.unit == unit and s.kind == "measured" and _contains(s.name, named)
    ]
    if not found:
        raise ValueError(
            f"{dataset.source_name} has no measured {quantity}. The flight power check needs a column "
            f"such as {header!r}."
        )
    best = (
        found
        if len(found) == 1
        else [signal for signal in found if _contains(signal.name, *preferred)]
    )
    if len(best) != 1:
        raise ValueError(
            f"{dataset.source_name} has {len(found)} signals that could be the {quantity}: "
            f"{', '.join(signal.name for signal in found)}. Name only one of them like {header!r}."
        )
    return best[0]


def _motor_speed(dataset):
    """(the signal of the propeller's speed or None, a warning when the log has several). The speed is optional, so a
    log without one is not warned about. A speed that stays at zero is that of a motor that never ran."""
    found = [
        signal
        for signal in dataset.signals
        if signal.unit == "rpm" and signal.kind == "measured" and any(signal.values)
    ]
    best = [signal for signal in found if signal.name == "motor_speed_rpm"] or (
        found
        if len(found) < 2
        else [signal for signal in found if _contains(signal.name, "motor", "propeller")]
    )
    names = ", ".join(signal.name for signal in found)
    if len(found) < 2:
        return found[0] if found else None, ""
    if len(best) == 1:
        return (
            best[0],
            f"The log has {len(found)} motor speeds ({names}). The check uses {best[0].name} for every motor.",
        )
    return None, (
        f"The log has {len(found)} signals that could be the propeller's speed ({names}), so none is used. "
        f"Name only one of them like 'Motor speed (rpm)'."
    )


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
    known = (current_times[after] - current_times[before] <= MAX_GAP_S + ROUNDING) | (
        times == current_times[before]
    )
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
    density = [
        aero.atmosphere(max(0.0, h)).density_kg_m3 if h <= ATMOSPHERE_TOP_M else np.nan
        for h in altitude_m
    ]
    return indicated_m_s * np.sqrt(aero.atmosphere(0).density_kg_m3 / np.array(density))


def read_log(dataset, airspeed=None) -> FlightLog:
    """The signals the check needs from an imported measured_data.Dataset, in one-second cells.

    airspeed names one of airspeed_choices(dataset); None takes the first. A missing or ambiguous signal is a
    ValueError that says which quantity it is.
    """
    choices = airspeed_choices(dataset)
    errors = []
    if not choices:
        errors.append(
            f"{dataset.source_name} has no airspeed. The flight power check needs a column such as "
            f"'True airspeed (m/s)'; a ground speed does not replace it, because it includes the wind."
        )
    else:
        choice = (
            choices[0]
            if airspeed is None
            else next((c for c in choices if c.name == airspeed), None)
        )
        if choice is None:
            raise ValueError(
                f"{dataset.source_name} has no airspeed called {airspeed!r}. Choose one of "
                f"{', '.join(c.name for c in choices)}."
            )
    pack = ("battery", "pack")
    used = {}
    if choices:
        used["airspeed"] = dataset.signal(choice.name)
    for quantity, unit, name, header, preferred, named in (
        ("altitude", "m", "altitude_m", "Altitude (m)", ("baro",), "altitude"),
        ("battery voltage", "V", "battery_voltage_v", "Battery voltage (V)", pack, ""),
        ("battery current", "A", "battery_current_a", "Battery current (A)", pack, ""),
    ):
        try:
            used[quantity] = _find(dataset, quantity, unit, name, header, preferred, named)
        except ValueError as exc:
            errors.append(str(exc))
    if errors:
        # The panel reserves the next line for the comparison already on screen.
        raise ValueError(" ".join(errors))
    warnings = []
    if dataset.simulator:
        warnings.append(
            f"The log comes from {dataset.simulator}. Its airspeed and battery power are the simulator's, not "
            f"measured in flight."
        )
    if choice.kind == "estimated":
        warnings.append(
            f"The airspeed {choice.name} is an autopilot estimate, not a sensor's measurement."
        )
    if not choice.true:
        warnings.append(
            f"The airspeed {choice.name} is indicated. It was converted to true airspeed with the standard "
            f"atmosphere's density at the logged altitude, not with the density on the day."
        )
    others = [
        s.name
        for s in dataset.signals
        if any(s.values)
        and re.fullmatch(
            f"({re.escape(used['battery voltage'].name)}|{re.escape(used['battery current'].name)})_instance_\\d+",
            s.name,
        )
    ]
    if others:
        warnings.append(
            f"The log has a second battery or battery sensor ({', '.join(others)}). The battery power is "
            f"{used['battery voltage'].name} x {used['battery current'].name} only. If the motor also drew "
            f"from another battery, that power is too low."
        )
    rolls = [s for s in _plain(dataset) if s.name == "roll_deg"] or [
        s
        for s in _plain(dataset)
        if s.unit == "deg" and s.kind != "commanded" and _contains(s.name, "roll", "bank")
    ]
    if len(rolls) == 1:
        used["roll"] = rolls[0]
    else:
        found = (
            f"more than one roll signal ({', '.join(s.name for s in rolls)})"
            if rolls
            else "no roll signal"
        )
        warnings.append(
            f"The log has {found}, so turns are not excluded. A turn needs more power than level flight."
        )

    motor, ambiguous = _motor_speed(dataset)
    if ambiguous:
        warnings.append(ambiguous)

    first = max(signal.times_s[0] for signal in used.values())
    last = min(signal.times_s[-1] for signal in used.values())
    start_s = int(np.ceil(first))
    count = int(np.floor(last)) - start_s
    if count < 1:
        spans = "; ".join(
            f"{what} {s.times_s[0]:,.1f} to {s.times_s[-1]:,.1f} s" for what, s in used.items()
        )
        raise ValueError(
            f"The signals of {dataset.source_name} do not overlap for a whole second: {spans}."
        )
    if count > LONGEST_LOG_S:
        raise ValueError(
            f"The signals of {dataset.source_name} overlap for {count:,} s, longer than the "
            f"{LONGEST_LOG_S:,} s (seven days) that the check reads. Check the log's time column."
        )

    cells = {
        what: one_second_cells(*_samples(signal), start_s, count) for what, signal in used.items()
    }
    power = one_second_cells(
        *battery_power(used["battery voltage"], used["battery current"]), start_s, count
    )
    speed = (
        cells["airspeed"] if choice.true else true_airspeed(cells["airspeed"], cells["altitude"])
    )
    high = 0 if choice.true else int(np.sum(cells["altitude"] > ATMOSPHERE_TOP_M))
    if high:
        warnings.append(
            f"The logged altitude is above {ATMOSPHERE_TOP_M:,} m for {high:,} s of {count:,} s. The "
            f"standard atmosphere model ends there, so the indicated airspeed has no true airspeed and "
            f"those seconds are left out. Check that the altitude is in metres."
        )
    turning = None
    if (
        motor is not None
    ):  # not in `used`: a shorter recording of it leaves the windows searched as they were
        used["motor speed"], turning = motor, one_second_cells(*_samples(motor), start_s, count)
    return FlightLog(
        dataset.source_name,
        dataset.source_sha256,
        dataset.importer,
        dataset.importer_version,
        choice,
        tuple((what, signal.name, signal.kind) for what, signal in used.items()),
        start_s,
        speed,
        cells["altitude"],
        cells.get("roll"),
        cells["battery voltage"],
        power,
        tuple(warnings),
        turning,
        dataset.simulator,
    )


# Reading a table of steady points

# quantity: its unit, the words of which a column's name must hold one, and those of which it must hold another to name
# the quantity whatever its unit. The battery's columns must say that they are the battery's, because a test report may
# also give the power, voltage or current of the motor.
POINT_COLUMNS = {
    "airspeed": ("m/s", ("airspeed", "tas"), ()),
    "battery power": ("W", ("battery", "pack"), ("power",)),
    "battery voltage": ("V", ("battery", "pack"), ("voltage",)),
    "battery current": ("A", ("battery", "pack"), ("current",)),
    "altitude": ("m", ("altitude",), ()),
    "climb": ("m/s", ("climb",), ()),
    "motor speed": ("rpm", ("motor", "propeller"), ("speed", "rpm")),
    "standard deviation": ("W", ("deviation",), ("power",)),
}
SIGNED = (
    "altitude",
    "climb",
)  # the other quantities are positive, and a standard deviation can be zero
CLOCK_WORDS = ("time", "clock", "epoch", "second")


def _point_columns(header, name):
    """{quantity: (column index, signal name, unit)} of a table's header, or a ValueError that says what it lacks. A
    column whose name says that it was commanded, estimated or calculated is not read."""
    named = [
        (index, *measured_import.column_unit(cell))
        for index, cell in enumerate(header)
        if measured_import.column_unit(cell)
    ]
    columns = {}

    def speaks_of(quantity, column):
        return (
            _contains(column, *POINT_COLUMNS[quantity][1])
            and _contains(column, "deviation") == (quantity == "standard deviation")
            and measured_import.column_kind(column) == "measured"
        )

    for quantity, (canonical, _, _) in POINT_COLUMNS.items():
        found = [
            column
            for column in named
            if UNITS[column[2]][0] == canonical and speaks_of(quantity, column[1])
        ]
        if quantity == "airspeed":  # an indicated airspeed beside the true one is no second choice
            found = [column for column in found if _says_true(column[1])] or found
        if len(found) > 1:
            raise ValueError(
                f"{name} has {len(found)} columns that could be the {quantity}: "
                f"{', '.join(repr(header[index]) for index, *_ in found)}. Keep only one of them."
            )
        if found:
            columns[quantity] = found[0]
    if "airspeed" not in columns or not (
        "battery power" in columns or {"battery voltage", "battery current"} <= columns.keys()
    ):
        raise ValueError(
            f"{name} is neither a log nor a table of steady points. A log needs a time column such as "
            f"'Time (s)'. A table has no time column: each row is one airspeed, with 'True airspeed (m/s)' "
            f"and either 'Battery power (W)' or both 'Battery voltage (V)' and 'Battery current (A)'."
        )
    if not _says_true(columns["airspeed"][1]):
        raise ValueError(
            f"{name} does not say that {columns['airspeed'][1]!r} is the true airspeed. Convert an "
            f"indicated airspeed with the air density of the test, then name the column "
            f"'True airspeed (m/s)'."
        )
    # Passed over without a word, a climb in ft/min would leave the thrust wrong.
    for quantity, (canonical, _, others) in POINT_COLUMNS.items():
        for cell in header if quantity not in columns else ():
            if speaks_of(quantity, cell) and (not others or _contains(cell, *others)):
                raise ValueError(
                    f"{name}: {cell!r} gives the {quantity} without a unit that Studio can convert to "
                    f"{canonical}. Write it as '{quantity.capitalize()} ({canonical})', or leave the "
                    f"column out."
                )
    return columns


def read_points(raw: bytes, name: str) -> PointTable:
    """A table of steady points: no time column, one row per airspeed, and a unit in every header that is used.

    It needs the true airspeed and the battery's power, or its voltage and current. The altitude, climb rate, voltage,
    motor speed, standard deviation of the power and number of windows behind a row are optional, and so is each of
    their cells. A log whose time column read_csv() does not know is refused: its rows are no averages.
    """
    text = csv_import.decode(raw, name)

    def accepts(names):  # with the wrong delimiter the whole row is one cell
        return sum(measured_import.column_unit(cell) is not None for cell in names) > 1

    reader, delimiter, header = csv_import.read_header(text, accepts)
    columns = _point_columns(header, name)  # refuses a header without two columns that have a unit
    counted = next(
        (i for i, cell in enumerate(header) if cell.strip().casefold() == "windows"), None
    )
    decimal_comma = csv_import.uses_decimal_comma(
        delimiter,
        csv_import.read_header(text, accepts)[0],
        [(header[i], i) for i, *_ in columns.values()],
        name,
    )

    def finite(cell, unit=None):
        """The cell's number in the canonical unit, or None."""
        try:
            number = (
                csv_import.reading(cell, decimal_comma)
                if csv_import.NUMBER.fullmatch(cell)
                else None
            )
            number = convert(number, unit) if unit and number is not None else number
        except (ValueError, OverflowError):  # such as 1,000 in a file with decimal points
            return None
        return number if number is not None and isfinite(number) else None

    def value(row, index, unit, line):
        cell = row[index].strip() if index < len(row) else ""
        number = finite(cell, unit)
        if cell and number is None:
            raise ValueError(
                f"{name}, CSV line {line}: {header[index]!r} is {cell!r}, which is not a finite number."
            )
        return number

    clocks = [
        index
        for index, cell in enumerate(header)
        if _contains(cell, *CLOCK_WORDS)
        or (unit := measured_import.column_unit(cell))
        and UNITS[unit[1]][0] == "s"
    ]
    found, stamps = [], []
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            line = reader.line_num
            if len(found) == MOST_POINTS:
                raise ValueError(
                    f"{name} has more than {MOST_POINTS} rows, the most that a table of steady points can "
                    f"have, one for each airspeed. If this is a log, give it a time column such as "
                    f"'Time (s)'."
                )
            if any(cell.strip() for cell in row[len(header) :]):
                raise ValueError(f"{name}, CSV line {line} has more fields than its header row.")
            stamps.append(
                [finite(row[index].strip()) if index < len(row) else None for index in clocks]
            )
            at = {
                quantity: value(row, index, unit, line)
                for quantity, (index, _, unit) in columns.items()
            }
            for quantity, number in at.items():
                if (
                    number is None
                    or quantity in SIGNED
                    or number > 0
                    or number == 0
                    and quantity == "standard deviation"
                ):
                    continue
                raise ValueError(
                    f"{name}, CSV line {line}: the {quantity} must be positive, not {number:g} "
                    f"{POINT_COLUMNS[quantity][0]}."
                )
            power = at.get("battery power")
            if power is None and None not in (
                volts := at.get("battery voltage"),
                amps := at.get("battery current"),
            ):
                power = volts * amps
            for quantity, needed in (("airspeed", at["airspeed"]), ("battery power", power)):
                if needed is None:
                    raise ValueError(f"{name}, CSV line {line} has no {quantity}.")
            windows = None if counted is None else value(row, counted, None, line)
            if windows is not None and (windows < 1 or windows != int(windows)):
                raise ValueError(
                    f"{name}, CSV line {line}: the number of windows must be a whole number from 1, not "
                    f"{windows:g}."
                )
            found.append(
                (
                    Window(
                        None,
                        at["airspeed"],
                        at.get("altitude"),
                        at.get("climb") or 0.0,
                        at.get("battery voltage"),
                        power,
                        at.get("motor speed"),
                        int(windows or 1),
                    ),
                    at.get("standard deviation"),
                )
            )
    except csv.Error as error:
        raise ValueError(
            f"{name}, CSV line {reader.line_num} could not be read: {error}."
        ) from None
    if not found:
        raise ValueError(f"{name} has no row below its header.")
    for index, times in zip(clocks, zip(*stamps)):
        if len(times) > 3 and None not in times and all(a < b for a, b in zip(times, times[1:])):
            raise ValueError(
                f"{name}: {header[index]!r} rises from row to row, as the clock of a log does. If this is "
                f"a log, name that column 'Time (s)'. If each row is the average of one airspeed, leave "
                f"the column out."
            )
    found.sort(key=lambda row: row[0].airspeed_m_s)
    windows, scatter = zip(*found)
    warnings = [
        "The table holds averages, so Studio cannot check that each row was steady, level flight."
    ]
    if any(window.voltage_v is None for window in windows):
        warnings.append(
            "The table does not give every battery voltage, so no voltage limits the motor there."
        )
    return PointTable(
        name,
        hashlib.sha256(raw).hexdigest(),
        AirspeedChoice(columns["airspeed"][1], "measured", True),
        tuple((quantity, text, "measured") for quantity, (_, text, _) in columns.items()),
        windows,
        scatter,
        tuple(warnings),
    )


# Steady windows and speed points


def _scan(log, settings):
    """The steady windows, then how many windows each limit excludes, as {limit in words: count}."""
    n = settings.window_s
    if log.duration_s < n:
        raise ValueError(
            f"The signals of {log.source_name} overlap for {log.duration_s} s, less than one window of "
            f"{n} s. Choose a shorter window or a longer log."
        )

    def windows(cells):
        return np.lib.stride_tricks.sliding_window_view(cells, n)

    centred = np.arange(n) - (n - 1) / 2
    weights = centred / (
        centred @ centred
    )  # the least-squares slope per second of n cells is cells @ weights
    signals = [log.airspeed_m_s, log.altitude_m, log.voltage_v, log.power_w]
    speed, altitude, voltage, power = map(windows, signals)
    bank = np.zeros(len(speed))
    if log.roll_deg is not None:
        signals.append(log.roll_deg)
        bank = windows(np.abs(log.roll_deg)).max(axis=1)
    complete = windows(np.isfinite(signals).all(axis=0)).all(axis=1)
    mean_speed, mean_power, rise = speed.mean(axis=1), power.mean(axis=1), altitude @ weights
    passed = {  # a comparison with NaN, a missing cell, is False
        f"the {settings.airspeed_band_m_s:g} m/s airspeed band": speed.max(axis=1)
        - speed.min(axis=1)
        <= settings.airspeed_band_m_s + ROUNDING,
        f"the {settings.roll_limit_deg:g} deg roll limit": bank
        <= settings.roll_limit_deg + ROUNDING,
        f"the {settings.climb_limit_m_s:g} m/s climb limit": np.abs(rise)
        <= settings.climb_limit_m_s + ROUNDING,
        f"the {settings.lowest_airspeed_m_s:g} m/s lowest airspeed": mean_speed
        >= settings.lowest_airspeed_m_s - ROUNDING,
        "a mean battery power that is not positive": mean_power > 0,
    }
    high = np.zeros(
        len(speed), bool
    )  # true_airspeed() leaves these cells out: no sample is missing from the log
    if not log.airspeed_choice.true:
        high = windows(log.altitude_m > ATMOSPHERE_TOP_M).any(axis=1)
    excluded = {
        f"missing samples, a gap of more than {MAX_GAP_S:g} s": int(np.sum(~complete & ~high)),
        f"an altitude above {ATMOSPHERE_TOP_M:,} m, where the standard atmosphere model ends and an indicated "
        f"airspeed cannot be converted": int(np.sum(high)),
    }
    excluded |= {limit: int(np.sum(complete & ~ok)) for limit, ok in passed.items()}
    steady = np.flatnonzero(complete & np.all(list(passed.values()), axis=0))
    found, at = [], 0
    while at < len(steady):
        k = int(steady[at])
        climb = rise[k] + mean_speed[k] * (speed[k] @ weights) / aero.G
        turning = np.nan if log.speed_rpm is None else float(log.speed_rpm[k : k + n].mean())
        found.append(
            Window(
                log.start_s + k,
                float(mean_speed[k]),
                float(altitude[k].mean()),
                float(climb),
                float(voltage[k].mean()),
                float(mean_power[k]),
                turning if turning > 0 else None,
            )
        )
        at = int(np.searchsorted(steady, k + n))
    return tuple(found), excluded


def steady_windows(log: FlightLog, settings: Settings = Settings()) -> tuple[Window, ...]:
    """The steady windows in order of time: none overlap, and each lasts settings.window_s."""
    return _scan(log, settings)[0]


def speed_groups(windows, band_m_s, *, max_points=None) -> list[tuple[Window, ...]]:
    """The windows grouped by airspeed, slowest first. A group that spans more than the band is split at its largest
    gap, the first of equal gaps, until none does."""
    waiting, groups = [sorted(windows, key=lambda window: window.airspeed_m_s)], []
    while waiting:
        # Even before all splits, each waiting group will add at least one point.
        if max_points is not None and len(groups) + len(waiting) > max_points:
            raise ValueError(
                f"This check allows at most {max_points} airspeed groups. "
                "Check the airspeed units or choose a wider airspeed band."
            )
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
    means = (
        float(np.mean([getattr(window, name) for window in windows]))
        for name in ("airspeed_m_s", "altitude_m", "climb_m_s", "voltage_v", "power_w")
    )
    turning = [window.speed_rpm for window in windows]
    return SpeedPoint(
        windows, *means, speed_rpm=None if None in turning else float(np.mean(turning))
    )


def _table_points(table, case):
    """A table's rows as speed points, each on its own however near the next airspeed is."""
    points = []
    for window, scatter in zip(table.windows, table.scatter_w):
        window = replace(
            window,
            altitude_m=case.wing.altitude_m if window.altitude_m is None else window.altitude_m,
            voltage_v=inf if window.voltage_v is None else window.voltage_v,
        )
        points.append(replace(_point((window,)), scatter_w=scatter))
    return points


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


def _model_altitude(altitude_m):
    """The altitude (m) for the standard atmosphere: one below 0 m counts as 0 m, and one above its top is refused."""
    if altitude_m > ATMOSPHERE_TOP_M:
        raise endurance.Refused(
            f"The logged altitude, {altitude_m:,.0f} m, is above the {ATMOSPHERE_TOP_M:,} m that "
            f"the standard atmosphere model covers.",
            outside=True,
        )
    return max(0.0, altitude_m)


def _condition(case, airspeed_m_s, altitude_m, climb_m_s, voltage_v):
    wing = replace(case.wing, altitude_m=_model_altitude(altitude_m))
    solved = endurance.drag(wing, airspeed_m_s, 0.0, case.section_polar, case.aircraft_polar)
    return _Condition(
        airspeed_m_s, climb_m_s, voltage_v, solved.total_drag_n, solved.q_pa, solved.density_kg_m3
    )


def _thrust(case, at, drag_area_m2):
    """The thrust (N) that the drag and the climb ask for."""
    return (
        at.wing_drag_n
        + at.q_pa * drag_area_m2
        + case.wing.mass_kg * aero.G * at.climb_m_s / at.airspeed_m_s
    )


def _power(case, at, drag_area_m2, avionics_power_w):
    """Battery power (W) at a solved condition: the chain's propeller, motor and controller, then the avionics."""
    return _power_and_speed(case, at, drag_area_m2, avionics_power_w)[0]


def _power_and_speed(case, at, drag_area_m2, avionics_power_w):
    """Keep the propeller rpm that produced the battery prediction, before any fit."""
    thrust_n = _thrust(case, at, drag_area_m2)
    if thrust_n <= 0:
        drag_n = at.wing_drag_n + at.q_pa * drag_area_m2
        raise endurance.Refused(
            f"At {at.airspeed_m_s:.1f} m/s a sink of {-at.climb_m_s:.2f} m/s balances more than "
            f"the {drag_n:.2f} N of drag, so the propeller gives no thrust ({thrust_n:.2f} N). "
            f"The chain has no windmilling propeller."
        )
    point = endurance.propeller_share(case, thrust_n, at.airspeed_m_s, at.density_kg_m3)
    power = _electrical(
        case, at.airspeed_m_s, at.voltage_v, point.torque_n_m, point.speed_rpm, avionics_power_w
    )
    return power, point.speed_rpm


def _electrical(case, airspeed_m_s, voltage_v, torque_n_m, speed_rpm, avionics_power_w):
    """Battery power (W) of the case's motors, each with this torque and speed, through their controllers."""
    motor = endurance.motor_point(torque_n_m, speed_rpm, *endurance.motor_constants(case))
    if motor.voltage_v > voltage_v:
        raise endurance.Refused(
            f"At {airspeed_m_s:.1f} m/s the motor needs {motor.voltage_v:.2f} V, more than the "
            f"{voltage_v:.2f} V that the flight's battery held on average. Check the propeller "
            f"and the motor's Kv."
        )
    controller = endurance.controller_point(
        motor.voltage_v, motor.input_power_w, endurance.controller_efficiency(case), voltage_v
    )
    return case.motors * controller.input_power_w + avionics_power_w


def power_from_speed(case, airspeed_m_s, altitude_m, voltage_v, speed_rpm, avionics_power_w=0.0):
    """(battery power W, thrust N of all the propellers) at a measured propeller speed, or endurance.Refused.

    The advance ratio J = V / (n D) gives C_T and C_P inside the propeller's data, and the torque goes through the
    chain's motor and controller. This bypasses drag but still depends on the measurements and the assumed loads.
    """
    propeller = endurance.GENERIC_PROPELLER if case.propeller is None else case.propeller
    diameter, n = case.propeller_diameter_m, speed_rpm / 60
    density = aero.atmosphere(_model_altitude(altitude_m)).density_kg_m3
    if isinstance(propeller, endurance.ApcPropeller):
        knots, coefficients = propeller.bracket(airspeed_m_s, diameter)
    else:
        knots, coefficients = sorted(propeller.knots()), propeller.coefficients
    ratio = airspeed_m_s / (n * diameter)
    if not knots[0] <= ratio <= knots[-1]:
        raise endurance.Refused(
            f"At {airspeed_m_s:.1f} m/s, {speed_rpm:,.0f} rpm gives the propeller an "
            f"advance ratio of J {ratio:.2f}, outside its data's {knots[0]:.2f} to "
            f"{knots[-1]:.2f}. The data are not extrapolated.",
            outside=True,
        )
    thrust, power = coefficients(ratio)
    torque = density * n**2 * diameter**5 * power / (2 * pi)
    return (
        _electrical(case, airspeed_m_s, voltage_v, torque, speed_rpm, avionics_power_w),
        case.motors * density * n**2 * diameter**4 * thrust,
    )


def battery_power_w(
    case, airspeed_m_s, altitude_m, climb_m_s, voltage_v, drag_area_m2, avionics_power_w=0.0
) -> float:
    """The battery power the chain predicts at one flight condition, or endurance.Refused.

    The thrust is the drag plus m g climb / V. With no climb, no avionics power and the case's own altitude and drag
    area this is the chain's pack power exactly, but it does not depend on the chain's battery: the only voltage limit
    is voltage_v, which the flight measured. Altitudes below 0 m count as 0 m.
    """
    if not (isfinite(drag_area_m2) and drag_area_m2 >= 0):
        raise ValueError("The parasite drag area must be zero or a positive finite value.")
    return _power(
        case,
        _condition(case, airspeed_m_s, altitude_m, climb_m_s, voltage_v),
        drag_area_m2,
        avionics_power_w,
    )


def _or_none(function, *arguments):
    try:
        return function(*arguments)
    except endurance.Refused:
        return None


def _predict(case, point, avionics_power_w):
    """(the point with its prediction, scatter and climb allowance at the drag area entered, its solved condition)."""
    area = case.parasite_drag_area_m2
    powers = [
        (
            window.power_w,
            _or_none(
                battery_power_w,
                case,
                window.airspeed_m_s,
                window.altitude_m,
                window.climb_m_s,
                window.voltage_v,
                area,
                avionics_power_w,
            ),
        )
        for window in point.windows
    ]
    differences = [measured - predicted for measured, predicted in powers if predicted is not None]
    scatter = float(np.std(differences, ddof=1)) if len(differences) > 1 else point.scatter_w
    if point.speed_rpm is not None:
        try:
            power, thrust = power_from_speed(
                case,
                point.airspeed_m_s,
                point.altitude_m,
                point.voltage_v,
                point.speed_rpm,
                avionics_power_w,
            )
            point = replace(point, speed_power_w=power, speed_thrust_n=thrust)
        except endurance.Refused as exc:
            point = replace(point, speed_refusal=str(exc))
    try:
        at = _condition(
            case, point.airspeed_m_s, point.altitude_m, point.climb_m_s, point.voltage_v
        )
        power, predicted_speed = _power_and_speed(case, at, area, avionics_power_w)
    except endurance.Refused as exc:
        return replace(point, refusal=str(exc), scatter_w=scatter), None
    level = _or_none(_power, case, replace(at, climb_m_s=0.0), area, avionics_power_w)
    return replace(
        point,
        predicted_power_w=power,
        predicted_speed_rpm=predicted_speed,
        scatter_w=scatter,
        needed_thrust_n=_thrust(case, at, area),
        climb_allowance_w=None if level is None else power - level,
    ), at


# The fit


def _fit(case, conditions, measured_w, avionics_power_w):
    """(drag area m², "") with the least sum of squared errors, or (None, why there is none).

    Gauss-Newton in the one unknown from the case's drag area, where every condition has a prediction. A step that a
    refusal stops is halved, and none goes below zero.
    """

    def powers(area):
        return np.array([_power(case, at, area, avionics_power_w) for at in conditions])

    def stopped(area, wanted, refusal):
        asked = (
            ""
            if wanted is None
            else (
                f" The logged power asks for about {wanted:.4f} m², where the chain has no "
                f"prediction."
            )
        )
        return None, (
            f"The fit stops at a drag area of {area:.4f} m² before it reaches its best value.{asked} "
            f"{refusal} Check the log's voltage and current too."
        )

    area, measured = case.parasite_drag_area_m2, np.array(measured_w)
    beyond = (
        None,
        None,
    )  # the last whole step that a refusal stopped: its drag area, and the refusal there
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
            return None, (
                "No drag area fits: the flight used less power than the chain needs without any parasite "
                "drag, so another input is wrong or rising air carried the aircraft. Check the mass, the "
                "propeller, the motor and the avionics power."
            )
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
        others = [other.measured_power_w for other in points[:i] + points[i + 1 :]]
        area, refusal = _fit(case, conditions[:i] + conditions[i + 1 :], others, avionics_power_w)
        power = None
        if area is not None:
            try:
                power = _power(case, at, area, avionics_power_w)
            except endurance.Refused as exc:
                refusal = str(exc)
        results.append(
            replace(
                point, withheld_drag_area_m2=area, withheld_power_w=power, withheld_refusal=refusal
            )
        )
    return results


def _log_points(log, settings, max_points):
    """The speed points of a log's steady windows, or a ValueError that says why it has none."""
    windows, excluded = _scan(log, settings)
    if not windows:
        limit, count = max(excluded.items(), key=lambda item: item[1])
        total = log.duration_s - settings.window_s + 1
        advice = (
            "Check that the altitude is in metres."
            if "altitude above" in limit
            else "Choose a shorter window or another limit, or fly longer level stretches at a constant airspeed."
        )
        raise ValueError(
            f"No steady window of {settings.window_s} s was found in the {log.duration_s:,} s searched. "
            f"Most windows were excluded by {limit}: {count:,} of {total:,}. {advice}"
        )
    return [
        _point(group)
        for group in speed_groups(windows, settings.airspeed_band_m_s, max_points=max_points)
    ]


def check(
    log: FlightLog | PointTable,
    case: endurance.EnduranceCase,
    settings: Settings = Settings(),
    *,
    fit: bool = True,
    max_points: int | None = None,
) -> PowerCheck:
    """Measured against predicted battery power at each airspeed flown, the fitted drag area and its withheld errors.

    Errors are predicted minus measured. A point that endurance.py refuses keeps the reason and is left out of the
    statistics and the fit. A log without a steady window, or an invalid input of the case, is a ValueError. Of the
    settings, a table of points uses only the avionics power: its rows were averaged before Studio read them.
    With fit=False a held-out flight never enters the fitter. max_points limits the work before prediction and
    the repeated fits, including the splitting of a log into airspeed groups.
    """
    avionics = settings.avionics_power_w
    if isinstance(log, PointTable):
        if max_points is not None and len(log.windows) > max_points:
            raise ValueError(f"This check allows at most {max_points} steady points.")
        flown = _table_points(log, case)
    else:
        flown = _log_points(log, settings, max_points)
    results = [_predict(case, point, avionics) for point in flown]
    points = [point for point, at in results if at is not None]
    conditions = [at for _, at in results if at is not None]
    refused = [point for point, at in results if at is None]
    errors = [point.error_w for point in points]
    area, fit_refusal = None, ""
    if fit and not points:
        fit_refusal = "No airspeed has a prediction, so there is nothing to fit."
    elif fit:
        area, fit_refusal = _fit(
            case, conditions, [point.measured_power_w for point in points], avionics
        )
    if area is not None:
        points = [
            replace(point, fitted_power_w=_power(case, at, area, avionics))
            for point, at in zip(points, conditions)
        ]
    warnings = list(log.warnings)
    if isinstance(log, PointTable) and any(window.altitude_m is None for window in log.windows):
        warnings.append(
            f"The table does not give every altitude. The check uses {case.wing.altitude_m:,.0f} m there, the "
            f"altitude of the aircraft's inputs."
        )
    if fit and len(points) > 1:
        points = _withhold(case, points, conditions, avionics)
    elif fit and points:
        warnings.append(
            "Only one airspeed has a prediction, so the fit is not checked: there is no withheld error."
        )
        points = [replace(points[0], withheld_refusal="There is no other airspeed to fit.")]
    if avionics == 0:
        warnings.append(
            "The avionics power is 0 W, so the power of the autopilot and the payload counts as drag."
        )
    fitted = [point.fitted_error_w for point in points if point.fitted_power_w is not None]
    withheld = [point.withheld_error_w for point in points if point.withheld_power_w is not None]
    turned = [point.speed_error_w for point in points + refused if point.speed_power_w is not None]
    return PowerCheck(
        log,
        case,
        settings,
        tuple(sorted(points + refused, key=lambda point: point.airspeed_m_s)),
        sum(errors) / len(errors) if errors else None,
        _rmse(errors),
        len(errors),
        area,
        fit_refusal,
        _rmse(fitted),
        len(fitted),
        _rmse(withheld),
        len(withheld),
        tuple(warnings),
        sum(turned) / len(turned) if turned else None,
        _rmse(turned),
        len(turned),
    )


def chain_ratio(points) -> float | None:
    """The power that the chain predicts over the power measured, over the windows of the points that have a
    prediction, or None without one."""
    found = [point for point in points if point.predicted_power_w is not None]
    if not found:
        return None
    return sum(point.count * point.predicted_power_w for point in found) / sum(
        point.count * point.measured_power_w for point in found
    )


def power_curve(result: PowerCheck, drag_area_m2: float) -> tuple[tuple[float, float | None], ...]:
    """(airspeed m/s, battery power W or None where it is refused) in level flight at the points' mean altitude and
    voltage, from 2 m/s below the slowest point to 2 m/s above the fastest."""
    altitude = float(np.mean([point.altitude_m for point in result.points]))
    voltage = float(np.mean([point.voltage_v for point in result.points]))
    low = result.points[0].airspeed_m_s - CURVE_MARGIN_M_S
    span = result.points[-1].airspeed_m_s + CURVE_MARGIN_M_S - low
    speeds = (low + CURVE_STEP_M_S * i for i in range(int(span / CURVE_STEP_M_S + ROUNDING) + 1))
    return tuple(
        (
            speed,
            _or_none(
                battery_power_w,
                result.case,
                speed,
                altitude,
                0.0,
                voltage,
                drag_area_m2,
                result.settings.avionics_power_w,
            ),
        )
        for speed in speeds
        if speed > 0
    )


def check_csv(result: PowerCheck, durations=()) -> str:
    """One row per speed point, then on every row the statistics, settings, log and inputs behind it. durations holds
    the flight_battery.DurationCheck of each point, or one for all of them."""
    lasted = [flight_battery.duration_columns(check) for check in durations] or [{}]
    if len(lasted) == 1:
        lasted *= len(result.points)
    log, case = result.log, result.case
    wing, polar, fit = case.wing, case.section_polar, case.motor_fit
    propeller = endurance.GENERIC_PROPELLER if case.propeller is None else case.propeller
    kv, no_load, resistance = endurance.motor_constants(case)
    settings = {field.name: getattr(result.settings, field.name) for field in fields(Settings)}
    if isinstance(log, PointTable):  # no window was searched for
        settings = {
            name: value if name == "avionics_power_w" else None for name, value in settings.items()
        }
    conditions = {
        "entered_drag_area_m2": case.parasite_drag_area_m2,
        "fitted_drag_area_m2": result.fitted_drag_area_m2,
        "fit_refusal": result.fit_refusal,
        "bias_w": result.bias_w,
        "rmse_w": result.rmse_w,
        "rmse_count": result.count,
        "fitted_rmse_w": result.fitted_rmse_w,
        "fitted_rmse_count": result.fitted_count,
        "withheld_rmse_w": result.withheld_rmse_w,
        "withheld_rmse_count": result.withheld_count,
        "power_from_speed_bias_w": result.speed_bias_w,
        "power_from_speed_rmse_w": result.speed_rmse_w,
        "power_from_speed_rmse_count": result.speed_count,
        **settings,
        "log_file": log.source_name,
        "log_sha256": log.source_sha256,
        "log_importer": log.importer,
        "log_importer_version": log.importer_version,
        "log_simulator": log.simulator,
        "airspeed_reference": "true" if log.airspeed_choice.true else "indicated",
    }
    used = {what: (name, kind) for what, name, kind in log.signals}
    for what in (
        "airspeed",
        "altitude",
        "battery voltage",
        "battery current",
        "roll",
        "motor speed",
    ):
        column = what.replace(" ", "_") + "_signal"
        conditions[column], conditions[column + "_kind"] = used.get(what, ("", ""))
    conditions |= {
        "mass_kg": wing.mass_kg,
        "area_m2": wing.area_m2,
        "chord_m": wing.chord_m,
        "span_efficiency_fraction": wing.span_efficiency,
        "section_data": aero.TUNNEL_SECTION if polar is None else aero.IMPORTED_SECTION,
        "airfoil_data_file": aero.DATA_FILE.name if polar is None else polar.source_name,
        "airfoil_data_sha256": aero.data_sha256() if polar is None else polar.sha256,
        "propeller": propeller.name,
        "propeller_basis": propeller.basis,
        "propeller_sha256": propeller.sha256,
        "propeller_diameter_m": case.propeller_diameter_m,
        "motor_kv_rpm_per_v": kv,
        "motor_no_load_current_a": no_load,
        "motor_resistance_ohm": resistance,
        "motor_basis": "assumed" if fit is None else "measured",
        "motor_fit_file": "" if fit is None else fit.source_name,
        "motor_fit_sha256": "" if fit is None else fit.sha256,
        "controller_efficiency_fraction": endurance.controller_efficiency(case),
        "check_version": CHECK_VERSION,
        "studio_version": __version__,
    }
    conditions = {
        **endurance.with_aircraft_polar(conditions, case.aircraft_polar),
        "motors_count": case.motors,
    }
    rows = [
        {
            "airspeed_m_s": point.airspeed_m_s,
            "windows_count": point.count,
            "window_starts_s": ";".join(
                str(window.start_s) for window in point.windows if window.start_s is not None
            ),
            "altitude_m": point.altitude_m,
            "climb_m_s": point.climb_m_s,
            "battery_voltage_v": point.voltage_v if isfinite(point.voltage_v) else None,
            "measured_power_w": point.measured_power_w,
            "scatter_w": point.scatter_w,
            "climb_allowance_w": point.climb_allowance_w,
            "predicted_power_w": point.predicted_power_w,
            "error_w": point.error_w,
            "error_pct": point.error_pct,
            "refusal": point.refusal,
            "fitted_power_w": point.fitted_power_w,
            "withheld_drag_area_m2": point.withheld_drag_area_m2,
            "withheld_power_w": point.withheld_power_w,
            "withheld_error_w": point.withheld_error_w,
            "withheld_refusal": point.withheld_refusal,
            "motor_speed_rpm": point.speed_rpm,
            "power_from_speed_w": point.speed_power_w,
            "power_from_speed_error_w": point.speed_error_w,
            "thrust_from_speed_n": point.speed_thrust_n,
            "thrust_needed_n": point.needed_thrust_n,
            "motor_speed_refusal": point.speed_refusal,
            **conditions,
            "predicted_motor_speed_rpm": point.predicted_speed_rpm,
            "power_change_at_recorded_rpm_w": point.power_change_at_recorded_rpm_w,
            **duration,
        }
        for point, duration in zip(result.points, lasted, strict=True)
    ]
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, list(rows[0]))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()
