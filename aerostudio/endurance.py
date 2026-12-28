"""Electric endurance chain (roadmap item 4.1): drag, propeller, motor, controller, battery and bay temperature.

Each step carries its basis. "measured": interpolated in measurements and never extrapolated (the E387 tunnel
runs, a loaded UIUC-format propeller table, the NASA RW3 cell, a cell fitted to its recordings or a battery measured in
flight, a motor fitted to a thrust-stand file), except that the NASA cell keeps its resistance below
LEAST_CELL_CURRENT_A, with a warning. "model": an equation applied to earlier steps, with no new parameter. "assumed":
the step brings in an assumed parameter. A basis grades the step's own contribution, not its inputs. docs/endurance.md
gives every equation, assumption, reason and limit.
"""

import csv
import hashlib
import io
import re
from bisect import bisect_right
from pathlib import Path
from dataclasses import KW_ONLY, dataclass, replace
from functools import lru_cache
from math import inf, isfinite, isnan, pi, sqrt

import numpy as np

from . import (
    __version__,
    aero_lab as aero,
    aircraft_polar as plane_polar,
    drive_limits,
    measured_battery,
)
from .aircraft_polar import AircraftPolar
from .drag_coefficients import DragCoefficients
from .cell_profile import FIT_VERSION, HEAT_HOLD_PROGRESS, CellProfile
from .flight_battery import BATTERY_VERSION, FlightBattery

BASES = ("measured", "model", "assumed")

# Assumed defaults for the 3.5 kg, 2 m span airframe of the wing study; docs/endurance.md gives the reasons.
PARASITE_DRAG_AREA_M2 = 0.006  # fuselage 0.003 + tail 0.001 + fixed gear 0.002
PROPELLER_DIAMETER_M = 0.30  # 12 in
MOTOR_KV_RPM_PER_V = 700.0
MOTOR_NO_LOAD_CURRENT_A = 0.6
MOTOR_RESISTANCE_OHM = 0.10
MAX_MOTORS = 8
CONTROLLER_EFFICIENCY = 0.95
SERIES_CELLS = 4
PARALLEL_CELLS = 3
BAY_CONDUCTANCE_W_PER_K = 0.5
CELL_HEAT_CAPACITY_J_PER_K = (
    45.0  # one 18650 cell, about 46 g at about 1 J/(g K); the lumped bay is the cells
)
CELL_TEMPERATURE_LIMIT_C = 60.0

# Measured on the reference cell under random loads of 0.5 to 4 A: cell_loads.py fits it and checks it on withheld loads.
CELL_RESISTANCE_OHM = 0.12  # moves the measured 1.00 A voltage to another current
LEAST_CELL_CURRENT_A = 0.5  # the lowest of those loads; the chain warns below it
MAX_CELL_CURRENT_A = 4.0  # the highest, about 2C for the 2.0 Ah measured to cutoff

CUTOFF_V = measured_battery.CUTOFF_V
REFERENCE_CURRENT_A = measured_battery.NOMINAL_A
REFERENCE_RUN = measured_battery.BASELINE_RUN  # the first full 1.00 A discharge of RW3
SWEEP_SPEEDS_M_S = tuple(6 + 0.5 * i for i in range(61))  # 6 to 36 m/s
CORRECTION = "measured at 1.00 A, corrected by the cell's measured resistance"
MAX_PROPELLER_BYTES = 1_000_000
ETA_TOLERANCE = 0.02  # UIUC tables print four decimals, so eta and J CT/CP agree to about 0.003
NUMBER = re.compile(r"[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?")

# The chain's steps in order, with their units; "" is a dimensionless coefficient or ratio.
UNITS = {
    "Air density": "kg/m³",
    "Wing lift coefficient": "",
    "Wing profile drag": "N",
    "Induced drag": "N",
    "Parasite drag": "N",
    "Thrust": "N",
    "Power required": "W",
    "Advance ratio": "",
    "Thrust coefficient": "",
    "Power coefficient": "",
    "Propeller speed": "rpm",
    "Propeller efficiency": "fraction",
    "Shaft power": "W",
    "Shaft torque": "N·m",
    "Motor current": "A",
    "Motor voltage": "V",
    "Motor input power": "W",
    "Motor efficiency": "fraction",
    "Controller duty at cutoff": "fraction",
    "Pack power": "W",
    "Controller loss": "W",
    "Cell current at start": "A",
    "Cell current at cutoff": "A",
    "Endurance": "min",
    "Range": "km",
    "Ambient temperature": "°C",
    "Bay heat at cutoff": "W",
    "Peak bay temperature": "°C",
}
SUFFIXES = {
    "": "",
    "kg/m³": "_kg_m3",
    "N": "_n",
    "W": "_w",
    "rpm": "_rpm",
    "fraction": "_fraction",
    "N·m": "_n_m",
    "A": "_a",
    "V": "_v",
    "min": "_min",
    "km": "_km",
    "°C": "_c",
}


@dataclass(frozen=True)
class Step:
    name: str
    value: float
    unit: str
    basis: str  # one of BASES
    source: str


class Refused(ValueError):
    """A speed the chain does not evaluate: outside the wing, aircraft polar or propeller data (outside=True), or over
    a limit. wing says which end of the wing data or aircraft polar the speed is beyond, as a key of WING_ENDS; "" when
    they reach it."""

    def __init__(self, message, outside=False, wing=""):
        super().__init__(message)
        self.outside, self.wing = outside, wing


@dataclass(frozen=True)
class Drag:
    speed_m_s: float
    wing: aero.WingResult
    parasite_drag_n: float

    @property
    def atmosphere(self):
        return self.wing.atmosphere

    @property
    def density_kg_m3(self):
        return self.wing.atmosphere.density_kg_m3

    @property
    def q_pa(self):
        return self.wing.q_pa

    @property
    def lift_coefficient(self):
        return self.wing.operating_point.cl

    @property
    def profile_drag_n(self):
        return self.wing.profile_drag_n

    @property
    def induced_drag_n(self):
        return self.wing.induced_drag_n

    @property
    def total_drag_n(self):
        return self.profile_drag_n + self.induced_drag_n + self.parasite_drag_n


@dataclass(frozen=True)
class AircraftDrag:
    """Drag from a whole-aircraft polar, under the names of Drag. profile_drag_n is everything in the polar that is not
    induced drag, for the whole aircraft."""

    speed_m_s: float
    atmosphere: aero.Atmosphere
    q_pa: float
    lift_coefficient: float
    profile_drag_n: float
    induced_drag_n: float
    parasite_drag_n: float
    used: str  # how the polar was used, in words

    @property
    def density_kg_m3(self):
        return self.atmosphere.density_kg_m3

    @property
    def total_drag_n(self):
        return self.profile_drag_n + self.induced_drag_n + self.parasite_drag_n


@dataclass(frozen=True)
class ModelErrors:
    """Relative errors in profile drag, shaft power, and available charge."""

    profile_drag_fraction: float = 0.0
    shaft_power_fraction: float = 0.0
    charge_fraction: float = 0.0

    def __post_init__(self):
        if not all(
            isfinite(x) and x > -1
            for x in (self.profile_drag_fraction, self.shaft_power_fraction, self.charge_fraction)
        ):
            raise ValueError("Model errors must be finite and greater than −1.")


def check_flight(wing: aero.WingCase):
    """The inputs of a WingCase that an aircraft polar still needs, as check_wing() checks them."""
    if not (isfinite(wing.altitude_m) and 0 <= wing.altitude_m <= 11_000):
        raise ValueError(
            f"The geopotential altitude must be between 0 and 11,000 m, not {wing.altitude_m:,g} m."
        )
    if not (isfinite(wing.mass_kg) and wing.mass_kg > 0):
        raise ValueError(
            f"The supported mass must be a positive finite value, not {wing.mass_kg:g} kg."
        )


def check_wing(wing: aero.WingCase):
    """The wing study's inputs that do not depend on the airspeed: a ValueError that names the input, never Refused.

    These are aero_lab.solve()'s own checks of the altitude, chord, area, mass, span efficiency and aspect ratio. Made
    up front, they keep an invalid input from being swept as speeds outside the wing data. What solve() refuses after
    them, the Reynolds number, the lift coefficient or the Mach number at one airspeed, is outside the data.
    """
    if not (isfinite(wing.altitude_m) and 0 <= wing.altitude_m <= 11_000):
        raise ValueError(
            f"The geopotential altitude must be between 0 and 11,000 m, not {wing.altitude_m:,g} m."
        )
    for name, value, unit in (
        ("wing chord", wing.chord_m, "m"),
        ("wing planform area", wing.area_m2, "m²"),
        ("supported mass", wing.mass_kg, "kg"),
    ):
        if not (isfinite(value) and value > 0):
            raise ValueError(f"The {name} must be a positive finite value, not {value:g} {unit}.")
    if not 0 < wing.span_efficiency <= 1:
        raise ValueError(
            f"The span efficiency must be greater than zero and at most one, not {wing.span_efficiency:g}."
        )
    aspect_ratio, (low, high) = wing.area_m2 / wing.chord_m**2, aero.ASPECT_RATIO_RANGE
    if (
        not low * (1 - aero.ASPECT_RATIO_TOLERANCE)
        <= aspect_ratio
        <= high * (1 + aero.ASPECT_RATIO_TOLERANCE)
    ):
        raise ValueError(
            f"The wing's aspect ratio, planform area over chord squared, is {aspect_ratio:.2f}, outside "
            f"the wing study's {low:g}–{high:g}. Change the wing planform area or chord."
        )


def drag(
    wing: aero.WingCase,
    speed_m_s: float,
    parasite_drag_area_m2: float,
    polar=None,
    aircraft_polar: AircraftPolar | DragCoefficients | None = None,
    errors: ModelErrors = ModelErrors(),
) -> Drag | AircraftDrag:
    """Level-flight drag: the wing study in level-lift mode at speed_m_s, plus q times the parasite drag area.

    polar, an imported polar_import.ImportedPolar, is the section data in place of the tunnel runs (aero.solve).
    aircraft_polar replaces the wing study: the drag is then q times its reference area times its CD, plus q times the
    parasite drag area, which holds what the polar leaves out. Of the wing, only the mass and the altitude are used.
    An invalid input raises ValueError; only a speed outside the wing data or the polar is Refused(outside=True)."""
    (check_wing if aircraft_polar is None else check_flight)(wing)
    if not (isfinite(speed_m_s) and speed_m_s > 0):
        raise ValueError("The airspeed must be a positive finite value.")
    if not (isfinite(parasite_drag_area_m2) and parasite_drag_area_m2 >= 0):
        raise ValueError("The parasite drag area must be zero or a positive finite value.")
    if aircraft_polar is not None:
        found = _aircraft_drag(wing, speed_m_s, parasite_drag_area_m2, aircraft_polar)
        return replace(
            found, profile_drag_n=found.profile_drag_n * (1 + errors.profile_drag_fraction)
        )
    try:
        result = aero.solve(replace(wing, speed_m_s=speed_m_s, balance_lift=True), polar)
    except (
        ValueError
    ) as exc:  # with the inputs checked: the Reynolds number, the root's lift or Mach at this speed
        if isinstance(exc, aero.OutsideData):  # in level lift, only a Reynolds number
            end = (
                "low Reynolds number"
                if exc.reynolds < exc.reynolds_range[0]
                else "high Reynolds number"
            )
        else:
            end = "lift" if str(exc).startswith("Level lift needs") else "other"
        raise Refused(
            f"{speed_m_s:.1f} m/s is outside the wing data. {exc}", outside=True, wing=end
        ) from None
    found = Drag(speed_m_s, result, result.q_pa * parasite_drag_area_m2)
    return (
        replace(
            found,
            wing=replace(
                result, profile_drag_n=result.profile_drag_n * (1 + errors.profile_drag_fraction)
            ),
        )
        if errors.profile_drag_fraction
        else found
    )


def _aircraft_drag(wing, speed_m_s, parasite_drag_area_m2, polar):
    air = aero.atmosphere(wing.altitude_m)
    mach = speed_m_s / air.sound_speed_m_s
    if mach >= plane_polar.MAX_MACH:
        raise Refused(
            f"At {speed_m_s:.1f} m/s the Mach number is {mach:.2f}, outside this low-speed chain, which holds "
            f"below {plane_polar.MAX_MACH:g}.",
            outside=True,
            wing="other",
        )
    try:
        found = polar.coefficients(wing.mass_kg, speed_m_s, air)
    except plane_polar.Outside as exc:
        raise Refused(str(exc), outside=True, wing=exc.end) from None
    q_pa = air.density_kg_m3 * speed_m_s**2 / 2
    scale = q_pa * polar.area_m2
    return AircraftDrag(
        speed_m_s,
        air,
        q_pa,
        found.cl,
        scale * (found.cd - found.induced_cd),
        scale * found.induced_cd,
        q_pa * parasite_drag_area_m2,
        found.used,
    )


@dataclass(frozen=True)
class GenericPropeller:
    """The assumed generic propeller: CT = CT0 (1 - (J/J0)^2), CP = CP0 (1 - k (J/J0)^2), J0 at zero thrust."""

    name: str = "Assumed generic propeller"
    static_thrust_coefficient: float = 0.11
    static_power_coefficient: float = 0.06
    zero_thrust_advance_ratio: float = 0.85
    power_fall: float = 0.5
    advance_ratio_range: tuple[float, float] = (0.10, 0.80)
    sha256: str = ""  # the thrust-stand file of a measured static point; "" when assumed
    static_point: str = ""  # where the static coefficients were measured, for the label
    stand_diameter_m: float | None = None  # the diameter they were measured at
    basis = "assumed"  # the shape stays assumed even with a measured static point

    def coefficients(self, advance_ratio):
        x2 = (advance_ratio / self.zero_thrust_advance_ratio) ** 2
        return self.static_thrust_coefficient * (1 - x2), self.static_power_coefficient * (
            1 - self.power_fall * x2
        )

    def knots(self):
        lo, hi = self.advance_ratio_range
        return tuple(lo + (hi - lo) * i / 70 for i in range(71))

    @property
    def label(self):
        ct, cp, j0, k = (
            self.static_thrust_coefficient,
            self.static_power_coefficient,
            self.zero_thrust_advance_ratio,
            self.power_fall,
        )
        lo, hi = self.advance_ratio_range
        text = (
            f"{self.name}: CT = {ct:.4g} (1 − (J/{j0:.4g})²), CP = {cp:.4g} (1 − {k:g} (J/{j0:.4g})²), "
            f"J {lo:.2f}–{hi:.2f}"
        )
        if not self.static_point:
            return text
        generic = GENERIC_PROPELLER
        return (
            f"{text}; static point measured on {self.static_point}; pitch scaled to it: J0 and the J range are the "
            f"generic's times {j0 / generic.zero_thrust_advance_ratio:.3f} = ({generic.static_thrust_coefficient:g}/"
            f"{generic.static_power_coefficient:g})/(CT0/CP0), which keeps the generic peak efficiency"
        )


GENERIC_PROPELLER = GenericPropeller()


@dataclass(frozen=True)
class PropellerTable:
    """Measured CT(J) and CP(J) of one propeller, read from a UIUC-format file by read_uiuc_propeller()."""

    name: str
    advance_ratio: tuple[float, ...]
    thrust_coefficient: tuple[float, ...]
    power_coefficient: tuple[float, ...]
    sha256: str
    basis = "measured"

    @property
    def advance_ratio_range(self):
        return self.advance_ratio[0], self.advance_ratio[-1]

    def coefficients(self, advance_ratio):
        """One knot search for both coefficients. Keep numpy.interp's endpoints and slope order."""
        j = float(advance_ratio)
        if isnan(j):
            return j, j
        ratios, ct, cp = self.advance_ratio, self.thrust_coefficient, self.power_coefficient
        hi = bisect_right(ratios, j)
        if hi == 0:
            return ct[0], cp[0]
        lo = hi - 1
        if hi == len(ratios) or j == ratios[lo]:
            return ct[lo], cp[lo]
        span, offset = ratios[hi] - ratios[lo], j - ratios[lo]
        return (
            ct[lo] + (ct[hi] - ct[lo]) / span * offset,
            cp[lo] + (cp[hi] - cp[lo]) / span * offset,
        )

    def knots(self):
        return self.advance_ratio

    @property
    def label(self):
        lo, hi = self.advance_ratio_range
        return f"{self.name}, SHA-256 {self.sha256[:12]}…, J {lo:.2f}–{hi:.2f}"


APC_SWEEPS = {
    3026: "apce_12x8_0622od_3026.txt",
    6024: "apce_12x8_0628od_6024.txt",
}
APC_SOURCE_URL = "https://m-selig.ae.illinois.edu/props/volume-4/propDB-volume-4.html"


@dataclass(frozen=True)
class ApcPropeller:
    """Two measured 12×8 sweeps with interpolation bounded in J and shaft speed."""

    low: PropellerTable
    high: PropellerTable
    name = "UIUC APC Thin Electric 12×8"
    basis = "measured"
    diameter_m = 0.3048
    speed_range_rpm = tuple(APC_SWEEPS)

    @property
    def advance_ratio_range(self):
        return (
            max(self.low.advance_ratio_range[0], self.high.advance_ratio_range[0]),
            min(self.low.advance_ratio_range[1], self.high.advance_ratio_range[1]),
        )

    @property
    def sha256(self):
        return hashlib.sha256(
            f"{self.low.sha256}\n{self.high.sha256}\n".encode("ascii")
        ).hexdigest()

    @property
    def label(self):
        low, high = self.speed_range_rpm
        lo, hi = self.advance_ratio_range
        return (
            f"{self.name}, {low}–{high} rpm, J {lo:.3f}–{hi:.3f}; "
            f"UIUC Vol. 4, profile SHA-256 {self.sha256[:12]}…"
        )

    def bracket(self, speed_m_s, diameter_m):
        if abs(diameter_m - self.diameter_m) > 1e-8:
            raise Refused(
                "The measured APC reference requires its 0.3048 m diameter.", outside=True
            )
        rpm_factor = 60 * speed_m_s / diameter_m
        rpm_low, rpm_high = self.speed_range_rpm
        lo, hi = self.advance_ratio_range
        lo, hi = max(lo, rpm_factor / rpm_high), min(hi, rpm_factor / rpm_low)
        if lo >= hi:
            raise Refused(
                f"At {speed_m_s:.1f} m/s there is no overlap with the measured APC "
                "advance-ratio and shaft-speed range.",
                outside=True,
            )
        knots = sorted(
            {lo, hi, *(j for j in (*self.low.knots(), *self.high.knots()) if lo < j < hi)}
        )

        def coefficients(j):
            weight = (rpm_factor / j - rpm_low) / (rpm_high - rpm_low)
            weight = min(1.0, max(0.0, weight))  # endpoint roundoff only
            return tuple(
                a + weight * (b - a)
                for a, b in zip(self.low.coefficients(j), self.high.coefficients(j))
            )

        return knots, coefficients


def _apc_sweep(rpm):
    name = APC_SWEEPS[rpm]
    path = Path(__file__).with_name("data") / "uiuc_apc" / name
    return read_uiuc_propeller(path.read_bytes(), name)


def apc_reference_propeller() -> ApcPropeller:
    return ApcPropeller(*(_apc_sweep(rpm) for rpm in APC_SWEEPS))


def apc_holdout(rpm, row):
    """Signed CT and CP errors when an interior row is withheld from its own sweep."""
    data = _apc_sweep(rpm)
    if not 0 < row < len(data.advance_ratio) - 1:
        raise ValueError("An APC holdout must be an interior data row.")
    j = data.advance_ratio
    fraction = (j[row] - j[row - 1]) / (j[row + 1] - j[row - 1])
    return tuple(
        values[row - 1] + fraction * (values[row + 1] - values[row - 1]) - values[row]
        for values in (data.thrust_coefficient, data.power_coefficient)
    )


def read_uiuc_propeller(raw: bytes, name: str) -> PropellerTable:
    """A propeller table in the UIUC Propeller Data Site's layout: whitespace columns J CT CP eta under a header.

    Blank lines and lines starting with # are skipped. Every refusal names the line.
    """

    def fail(problem, index=None):
        raise ValueError(f"{name}{'' if index is None else f', line {index + 1}'}: {problem}.")

    if len(raw) > MAX_PROPELLER_BYTES:
        fail(
            f"the file is larger than {MAX_PROPELLER_BYTES:,} bytes, too large for a propeller table"
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        fail("the file is not UTF-8 text; save the table as plain text")
    header, rows = None, []
    for index, line in enumerate(text.splitlines()):
        fields = line.split()
        if not fields or fields[0].startswith("#"):
            continue
        if header is None:
            if [field.lower() for field in fields] != ["j", "ct", "cp", "eta"]:
                fail(f"expected the header 'J CT CP eta', found '{' '.join(fields)[:60]}'", index)
            header = index
            continue
        if len(fields) != 4:
            fail(f"expected 4 columns J CT CP eta, found {len(fields)}", index)
        for field in fields:
            if not NUMBER.fullmatch(field):
                fail(f"'{field[:20]}' is not a number", index)
            if not isfinite(float(field)):
                fail(f"'{field[:20]}' is too large to be a number", index)
        j, ct, cp, eta = (float(field) for field in fields)
        if j < 0:
            fail("the advance ratio J must not be negative", index)
        if rows and j <= rows[-1][0]:
            fail(f"J {j:g} does not increase from {rows[-1][0]:g} on the row before", index)
        if cp <= 0:
            fail("the power coefficient CP must be positive", index)
        if abs(eta - j * ct / cp) > ETA_TOLERANCE:
            fail(
                f"eta {eta:g} disagrees with J·CT/CP = {j * ct / cp:.4f}; check the column order",
                index,
            )
        rows.append((j, ct, cp))
    if header is None:
        fail("no 'J CT CP eta' header line")
    if len(rows) < 2:
        fail("a propeller table needs at least two rows of J CT CP eta")
    j, ct, cp = zip(*rows)
    return PropellerTable(name, j, ct, cp, hashlib.sha256(raw).hexdigest())


@dataclass(frozen=True)
class PropellerPoint:
    advance_ratio: float
    thrust_coefficient: float
    power_coefficient: float
    speed_rpm: float
    shaft_power_w: float
    torque_n_m: float
    efficiency: float


def propeller_point(propeller, thrust_n, speed_m_s, diameter_m, density_kg_m3) -> PropellerPoint:
    """The rpm that gives thrust_n at speed_m_s: T = rho n^2 D^4 CT(J) with J = V/(n D), inside the data only.

    With n = V/(J D) the balance reads rho V^2 D^2 CT(J)/J^2 = T. It is bracketed between the propeller's knots
    and bisected; where a table has several roots, the highest J, the lowest rpm, is taken. A point more efficient
    than momentum theory allows, ideal_efficiency(), is refused for every propeller: a refusal of the model, not of
    the data's range, so not outside.
    """
    if not all(isfinite(x) and x > 0 for x in (thrust_n, speed_m_s, diameter_m, density_kg_m3)):
        raise ValueError(
            "Thrust, airspeed, diameter and air density must be positive finite values."
        )
    scale = density_kg_m3 * speed_m_s**2 * diameter_m**2
    if isinstance(propeller, ApcPropeller):
        knots, coefficients = propeller.bracket(speed_m_s, diameter_m)
    else:
        knots, coefficients = sorted(propeller.knots()), propeller.coefficients

    def excess(j):  # thrust at advance ratio j over the thrust needed, minus one
        return scale * coefficients(j)[0] / j**2 / thrust_n - 1 if j > 0 else float("inf")

    def thrust_at(j):
        return (excess(j) + 1) * thrust_n

    values = [excess(j) for j in knots]
    lo, hi = knots[0], knots[-1]
    bracket = next(
        (
            (knots[k - 1], knots[k])
            for k in range(len(knots) - 1, 0, -1)
            if values[k - 1] >= 0 >= values[k]
        ),
        None,
    )
    if isinstance(propeller, ApcPropeller) and (values[-1] > 0 or bracket is None):
        raise Refused(
            f"At {speed_m_s:.1f} m/s the required {thrust_n:.2f} N has no operating point "
            "inside the joint APC advance-ratio and shaft-speed range.",
            outside=True,
        )
    if values[-1] > 0:
        raise Refused(
            f"At {speed_m_s:.1f} m/s, {thrust_n:.2f} N of thrust needs an advance ratio above the "
            f"propeller data's highest, J {hi:.2f}, where it gives {thrust_at(hi):.2f} N. The data are "
            f"not extrapolated.",
            outside=True,
        )
    if bracket is None:
        given = "" if lo == 0 else f", where it gives {thrust_at(lo):.2f} N"
        raise Refused(
            f"At {speed_m_s:.1f} m/s, {thrust_n:.2f} N of thrust needs an advance ratio below the "
            f"propeller data's lowest, J {lo:.2f}{given}. The data are not extrapolated.",
            outside=True,
        )
    a, b = bracket
    for _ in range(200):
        middle = (a + b) / 2
        if not a < middle < b:
            break
        if excess(middle) >= 0:
            a = middle
        else:
            b = middle
    j = (a + b) / 2
    ct, cp = coefficients(j)
    efficiency, limit = j * ct / cp, ideal_efficiency(ct, j)
    if efficiency > limit:
        raise Refused(
            f"At {speed_m_s:.1f} m/s the propeller efficiency {efficiency:.3f} exceeds the momentum-theory "
            f"limit {limit:.3f} at J {j:.2f}: the propeller model is not physical here."
        )
    n = speed_m_s / (j * diameter_m)  # rev/s
    power = density_kg_m3 * n**3 * diameter_m**5 * cp
    return PropellerPoint(j, ct, cp, 60 * n, power, power / (2 * pi * n), efficiency)


def propeller_share(case, thrust_n, speed_m_s, density_kg_m3) -> PropellerPoint:
    """The operating point of one of the case's propellers: its motors are alike and share the thrust equally."""
    propeller = GENERIC_PROPELLER if case.propeller is None else case.propeller
    thrust = thrust_n / case.motors
    try:
        return propeller_point(
            propeller, thrust, speed_m_s, case.propeller_diameter_m, density_kg_m3
        )
    except Refused as exc:
        text = str(exc)
        if case.motors == 1 or f"{thrust:.2f} N" not in text:
            raise
        first = first_sentence(
            text
        )  # the card shows only this one, so it says whose thrust it names
        raise Refused(
            f"{first[:-1]}, for each of {case.motors} propellers.{text[len(first) :]}",
            exc.outside,
            exc.wing,
        ) from None


def ideal_efficiency(thrust_coefficient, advance_ratio):
    """The momentum-theory limit: the efficiency of an actuator disk of the same diameter giving the same thrust at the
    same speed, 2 / (1 + sqrt(1 + Tc)), with the thrust loading Tc = T / (q π D²/4) = 8 CT / (π J²).

    Rankine–Froude momentum theory; a real propeller also loses swirl and profile power, so it stays below.
    """
    return 2 / (1 + sqrt(1 + 8 * thrust_coefficient / (pi * advance_ratio**2)))


@dataclass(frozen=True)
class MotorPoint:
    torque_constant_n_m_per_a: float
    current_a: float
    voltage_v: float
    input_power_w: float
    efficiency: float


def motor_point(
    torque_n_m, speed_rpm, kv_rpm_per_v, no_load_current_a, resistance_ohm
) -> MotorPoint:
    """First-order DC motor: Kt = 60/(2 pi Kv), I = Q/Kt + I0, V = omega Kt + I Rm."""
    if not (
        isfinite(kv_rpm_per_v)
        and kv_rpm_per_v > 0
        and no_load_current_a >= 0
        and resistance_ohm >= 0
    ):
        raise ValueError(
            "Kv must be positive, and the no-load current and winding resistance not negative."
        )
    kt = 60 / (2 * pi * kv_rpm_per_v)  # N·m/A, the same number as the back-EMF constant in V·s/rad
    omega = 2 * pi * speed_rpm / 60
    current = torque_n_m / kt + no_load_current_a
    voltage = omega * kt + current * resistance_ohm
    return MotorPoint(
        kt, current, voltage, voltage * current, torque_n_m * omega / (voltage * current)
    )


# Thrust-stand fit (roadmap 4.1 with 3.2); docs/endurance.md gives the equations, limits and a worked example.
# Each quantity: its label, its canonical unit and words that name it in a column, preferred among several.
STAND_QUANTITIES = (
    ("thrust (N)", "N", ("thrust",)),
    ("torque (N·m)", "N·m", ("torque",)),
    ("rpm", "rpm", ("optical", "speed", "rpm")),
    ("voltage (V)", "V", ("volt",)),
    ("current (A)", "A", ("current",)),
)
STAND_TEMPERATURE_C = 15.0  # ISA sea level, the default air at the stand
STAND_PRESSURE_PA = 101325.0
STAND_RESIDUAL_LIMIT = (
    0.02  # an RMS voltage residual above this share of the mean voltage is warned about
)


@dataclass(frozen=True)
class ThrustStandFit:
    """A motor and a static propeller point fitted to a thrust-stand file by fit_thrust_stand()."""

    source_name: str
    sha256: str
    columns: tuple[str, ...]  # the file's thrust, torque, rpm, voltage and current columns
    rows: int  # rows with all five readings and the motor turning
    kv_rpm_per_v: float
    resistance_ohm: float
    no_load_current_a: float
    voltage_residual_v: float  # RMS of V − (ω Kt + I Rm)
    current_residual_a: float  # RMS of I − (Q / Kt + I0)
    current_range_a: tuple[float, float]  # the currents and speeds the fit used
    speed_range_rpm: tuple[float, float]
    diameter_m: float
    temperature_c: float
    pressure_pa: float
    density_kg_m3: float
    static_thrust_coefficient: float  # CT0 = T / (ρ n² D⁴), least squares over the rows
    static_power_coefficient: float  # CP0 = 2π Q / (ρ n² D⁵)
    thrust_residual_n: float  # RMS of T − CT0 ρ n² D⁴
    torque_residual_n_m: float  # RMS of Q − CP0 ρ n² D⁵ / (2π)
    warnings: tuple[str, ...] = ()

    @property
    def label(self):
        return f"{self.source_name}, SHA-256 {self.sha256[:12]}…"

    def propeller(self) -> GenericPropeller:
        """The assumed generic propeller scaled to the measured static point: its shape stays assumed.

        Both measured coefficients are kept, and the zero-thrust advance ratio J0, the pitch, is scaled by
        (0.11/0.06) / (CT0/CP0), with the advance-ratio range, because the shape is defined in J/J0. The shape's
        efficiency J CT/CP is J0 CT0/CP0 times a function of J/J0, so its peak stays the generic 0.742. On the
        generic J0 the peak would rise with CT0/CP0, beyond the momentum-theory limit. Real propellers agree: a
        lower pitch gives a higher static CT/CP and zero thrust at a lower J. docs/endurance.md gives the example.
        """
        generic = GENERIC_PROPELLER
        scale = (generic.static_thrust_coefficient / generic.static_power_coefficient) / (
            self.static_thrust_coefficient / self.static_power_coefficient
        )
        return replace(
            generic,
            name="Generic propeller (assumed shape, measured static point)",
            static_thrust_coefficient=self.static_thrust_coefficient,
            static_power_coefficient=self.static_power_coefficient,
            zero_thrust_advance_ratio=generic.zero_thrust_advance_ratio * scale,
            advance_ratio_range=tuple(j * scale for j in generic.advance_ratio_range),
            sha256=self.sha256,
            static_point=f"{self.label} at D {self.diameter_m:.3f} m",
            stand_diameter_m=self.diameter_m,
        )

    def summary(self):
        (i_lo, i_hi), (n_lo, n_hi) = self.current_range_a, self.speed_range_rpm
        return (
            f"Motor fitted to {self.label}: Kv {self.kv_rpm_per_v:,.1f} rpm/V, Rm {self.resistance_ohm:.4f} Ω, "
            f"I0 {self.no_load_current_a:.3f} A, from {self.rows} rows at {i_lo:.2f}–{i_hi:.2f} A and "
            f"{n_lo:,.0f}–{n_hi:,.0f} rpm; RMS residuals {self.voltage_residual_v:.3f} V and "
            f"{self.current_residual_a:.3f} A. Static point at D {self.diameter_m:.3f} m and ρ "
            f"{self.density_kg_m3:.4f} kg/m³ ({self.temperature_c:.1f} °C, {self.pressure_pa:,.0f} Pa): CT0 "
            f"{self.static_thrust_coefficient:.4f}, CP0 {self.static_power_coefficient:.4f}, RMS residuals "
            f"{self.thrust_residual_n:.3f} N and {self.torque_residual_n_m:.4f} N·m. "
            + " ".join(self.warnings)
        ).strip()


def _listed(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _rms(values):
    return float(np.sqrt(np.mean(np.square(values))))


def stand_readings(dataset):
    """The source columns and the thrust (N), torque (N·m), rpm, voltage (V) and current (A) rows of a thrust-stand
    dataset (measured_data.Dataset from measured_import.read_csv).

    Each quantity is the first measured signal in its unit, preferring one whose name says what it is. Rows are the
    readings at the times all five have one. A dataset without them is refused, naming the missing columns.
    """
    chosen, missing = [], []
    for label, unit, words in STAND_QUANTITIES:
        candidates = [s for s in dataset.signals if s.unit == unit and s.kind == "measured"]
        named = [s for s in candidates if any(word in s.name.casefold() for word in words)]
        if candidates:
            chosen.append((named or candidates)[0])
        else:
            missing.append(label)
    if missing:
        raise ValueError(
            f"{dataset.source_name} has no measured {_listed(missing)} column. The thrust-stand fit needs "
            f"thrust, torque, rpm, voltage and current, each with its unit in the header, such as "
            f"'Thrust (kgf)', 'Torque (N·m)', 'Motor Optical Speed (RPM)', 'Voltage (V)' and 'Current (A)'."
        )
    if all(signal.times_s == chosen[0].times_s for signal in chosen):
        values = np.array([signal.values for signal in chosen], float)
    else:  # blank cells: keep the times at which every quantity has a reading
        readings = [dict(zip(signal.times_s, signal.values)) for signal in chosen]
        times = sorted(set(readings[0]).intersection(*readings[1:]))
        values = np.array([[reading[t] for t in times] for reading in readings], float).reshape(
            5, len(times)
        )
    return tuple(signal.source_column for signal in chosen), values


def fit_thrust_stand(
    dataset, diameter_m, temperature_c=STAND_TEMPERATURE_C, pressure_pa=STAND_PRESSURE_PA
) -> ThrustStandFit:
    """Fit the first-order motor and the static propeller point to a thrust-stand dataset.

    Motor: Kt and Rm by least squares from V = ω Kt + I Rm, so Kv = 60 / (2π Kt); then I0 as the mean of
    I − Q / Kt, the torque balance's least-squares value. Propeller: CT0 and CP0 by least squares through the
    origin of T = CT0 ρ n² D⁴ and Q = CP0 ρ n² D⁵ / (2π), with ρ = p / (R T) from the air at the stand. Rows with
    the motor stopped are left out. The voltage and current must be the motor's, as at full throttle.
    """
    if not (isfinite(diameter_m) and diameter_m > 0):
        raise ValueError("The propeller diameter must be a positive finite value.")
    if not (isfinite(temperature_c) and -50 <= temperature_c <= 60):
        raise ValueError("The air temperature at the stand must be between −50 and 60 °C.")
    if not (isfinite(pressure_pa) and 50_000 <= pressure_pa <= 110_000):
        raise ValueError("The air pressure at the stand must be between 50,000 and 110,000 Pa.")
    name = dataset.source_name
    columns, values = stand_readings(dataset)
    turning = values[2] > 0
    if turning.sum() < 3:
        raise ValueError(
            f"{name} has {int(turning.sum())} rows with the motor turning and all five readings; the "
            f"fit needs at least three."
        )
    thrust, torque, rpm, voltage, current = values[:, turning]
    omega = 2 * pi * rpm / 60
    design = np.column_stack((omega, current))
    if np.linalg.matrix_rank(design) < 2:
        raise ValueError(
            f"{name}: the rpm and current change in proportion, so Kv and Rm cannot be told apart. "
            f"Step the supply voltage at full throttle with a propeller fitted."
        )
    (kt, rm), *_ = np.linalg.lstsq(design, voltage, rcond=None)
    if not (kt > 0 and rm >= 0):
        raise ValueError(
            f"{name}: V = ω Kt + I Rm fits these readings only with Kt {kt:.5f} N·m/A and Rm {rm:.4f} Ω, "
            f"which no motor has. The voltage and current must be the motor's: at part throttle the "
            f"controller stands between them and the supply the stand records. Record a sweep at full "
            f"throttle, stepping the supply voltage."
        )
    no_load = float(np.mean(current - torque / kt))
    if no_load < 0:
        raise ValueError(
            f"{name}: the torque balance I = Q / Kt + I0 gives a negative no-load current, "
            f"{no_load:.3f} A. Check the torque and current columns and their units."
        )
    density = pressure_pa / (aero.R_AIR * (temperature_c + 273.15))
    n = rpm / 60
    x, y = density * n**2 * diameter_m**4, density * n**2 * diameter_m**5 / (2 * pi)
    ct0, cp0 = float(thrust @ x / (x @ x)), float(torque @ y / (y @ y))
    if not (ct0 > 0 and cp0 > 0):
        raise ValueError(
            f"{name}: the thrust and torque must rise with rpm to give a static point."
        )
    voltage_residual = _rms(voltage - design @ (kt, rm))
    warnings = ()
    if voltage_residual > STAND_RESIDUAL_LIMIT * float(np.mean(voltage)):
        warnings = (
            f"The voltage residual, {voltage_residual:.3f} V RMS, is above {STAND_RESIDUAL_LIMIT:.0%} of the "
            f"mean voltage: the first-order motor fits these readings poorly.",
        )
    return ThrustStandFit(
        name,
        dataset.source_sha256,
        columns,
        int(turning.sum()),
        60 / (2 * pi * float(kt)),
        float(rm),
        no_load,
        voltage_residual,
        _rms(current - torque / kt - no_load),
        (float(current.min()), float(current.max())),
        (float(rpm.min()), float(rpm.max())),
        float(diameter_m),
        float(temperature_c),
        float(pressure_pa),
        float(density),
        ct0,
        cp0,
        _rms(thrust - ct0 * x),
        _rms(torque - cp0 * y),
        warnings,
    )


def motor_constants(case):
    """Kv (rpm/V), I0 (A) and Rm (Ω): the thrust-stand fit's when the case has one, else the assumed inputs."""
    fit = case.motor_fit
    if fit is None:
        return case.motor_kv_rpm_per_v, case.motor_no_load_current_a, case.motor_resistance_ohm
    return fit.kv_rpm_per_v, fit.no_load_current_a, fit.resistance_ohm


def controller_efficiency(case):
    """The controller efficiency the chain uses: the assumed input, or 1 with a thrust-stand fit. The fit takes the
    stand's supply voltage and current at full throttle, so the fitted Rm and I0 already hold the controller's losses.
    """
    return case.controller_efficiency if case.motor_fit is None else 1.0


@dataclass(frozen=True)
class ControllerPoint:
    duty: float
    input_power_w: float
    loss_w: float


# Sentences that Studio no longer writes, each with the one it writes now. Saved endurance bands and design
# searches compare their refusal sentences exactly, so a corrected sentence is listed here and a file that holds
# the old one still reopens.
RETIRED_WORDING = {
    # A lower Kv needs more voltage for the same speed; a higher one, or more cells in series, needs less.
    "Add cells in series or choose a lower Kv.": "Add cells in series or choose a higher Kv.",
}


def current_wording(value):
    """value with every retired sentence replaced, through the strings, keys and items of dicts, lists and tuples."""
    if isinstance(value, str):
        for old, new in RETIRED_WORDING.items():
            value = value.replace(old, new)
        return value
    if isinstance(value, dict):
        return {current_wording(k): current_wording(v) for k, v in value.items()}
    if isinstance(value, list):
        return [current_wording(v) for v in value]
    if isinstance(value, tuple):
        return tuple(current_wording(v) for v in value)
    return value


def controller_point(
    motor_voltage_v, motor_input_power_w, efficiency, pack_voltage_v, when="at its cutoff"
) -> ControllerPoint:
    """Duty = motor voltage / pack voltage, at most 1; the pack supplies the motor's input over the efficiency."""
    if not 0 < efficiency <= 1:
        raise ValueError("The controller efficiency must be greater than zero and at most one.")
    duty = motor_voltage_v / pack_voltage_v
    if duty > 1:
        raise Refused(
            f"The motor needs {motor_voltage_v:.2f} V, more than the {pack_voltage_v:.2f} V the pack "
            f"holds {when} (duty {duty:.2f}). Add cells in series or choose a higher Kv."
        )
    power = motor_input_power_w / efficiency
    return ControllerPoint(duty, power, power - motor_input_power_w)


@dataclass(frozen=True, eq=False)
class CellCurve:
    """One cell's measured voltage against the charge drawn, at a constant current."""

    name: str
    charge_ah: np.ndarray
    voltage_v: np.ndarray
    sha256: str
    current_a: float = REFERENCE_CURRENT_A


@lru_cache(maxsize=1)
def reference_cell_curve() -> CellCurve:
    """NASA RW3's first 1.00 A discharge, with the charge integrated from its measured current."""
    trace = measured_battery.reference_traces()[REFERENCE_RUN]
    time_s, voltage, current = (
        np.array([getattr(s, key) for s in trace.samples])
        for key in ("time_s", "voltage_v", "current_a")
    )
    charge = (
        np.concatenate(([0.0], np.cumsum(np.diff(time_s) * (current[1:] + current[:-1]) / 2)))
        / 3600
    )
    for array in (charge, voltage):
        array.flags.writeable = False
    return CellCurve(trace.name, charge, voltage, trace.sha256)


def corrected_cell_voltage_v(measured_v, cell_current_a, resistance_ohm=CELL_RESISTANCE_OHM):
    """The voltage measured at 1.00 A moved to another current: v = v_1A - (I - 1 A) R."""
    return measured_v - (cell_current_a - REFERENCE_CURRENT_A) * resistance_ohm


@dataclass(frozen=True, eq=False)
class Discharge:
    time_s: np.ndarray
    charge_ah: np.ndarray  # drawn from each cell
    cell_voltage_v: np.ndarray  # loaded
    cell_current_a: np.ndarray
    cutoff_reached: bool
    pack_energy_wh: float
    heat_resistance_ohm: np.ndarray | None = None  # at each point; None: CELL_RESISTANCE_OHM

    @property
    def endurance_s(self):
        return float(self.time_s[-1])


def constant_power_discharge(
    pack_power_w,
    series_cells,
    parallel_cells,
    curve=None,
    resistance_ohm=CELL_RESISTANCE_OHM,
    max_cell_current_a=MAX_CELL_CURRENT_A,
) -> Discharge:
    """A constant-power discharge integrated over charge, to the 3.20 V cutoff or the end of the measured curve.

    Each cell gives p = P/(nS mP) at I = p/v, with v = v_measured(q) - (I - 1 A) R. Together they make
    v^2 - (v_measured + 1 A R) v + p R = 0, whose larger root is the loaded voltage. Time follows dt = dq / I.
    """
    curve = reference_cell_curve() if curve is None else curve
    cells = series_cells * parallel_cells
    power = pack_power_w / cells  # W per cell
    if not (isfinite(power) and power > 0):
        raise ValueError("The pack power must be a positive finite value.")

    def over_limit(current):
        return Refused(
            f"The cells would carry {current:.2f} A each, above the {max_cell_current_a:.1f} A maximum "
            f"cell current for a discharge {CORRECTION}. Add cells in parallel or fly slower."
        )

    if power * resistance_ohm >= CUTOFF_V**2:  # beyond the stable branch at the cutoff
        raise over_limit(power / CUTOFF_V)
    charge, measured = curve.charge_ah, curve.voltage_v
    # The measured voltage at which the loaded voltage reaches the cutoff.
    target = CUTOFF_V + (power / CUTOFF_V - curve.current_a) * resistance_ohm
    below = np.flatnonzero(measured <= target)
    if below.size:
        k = below[0]
        if k == 0:
            raise over_limit(power / CUTOFF_V)
        fraction = (measured[k - 1] - target) / (measured[k - 1] - measured[k])
        charge = np.append(charge[:k], charge[k - 1] + fraction * (charge[k] - charge[k - 1]))
        measured = np.append(measured[:k], target)
    b = measured + curve.current_a * resistance_ohm
    voltage = (b + np.sqrt(b * b - 4 * power * resistance_ohm)) / 2
    current = power / voltage
    if current.max() > max_cell_current_a:
        raise over_limit(float(current.max()))
    energy_wh = np.concatenate(
        ([0.0], np.cumsum(np.diff(charge) * (voltage[1:] + voltage[:-1]) / 2))
    )
    return Discharge(
        energy_wh / power * 3600,
        charge,
        voltage,
        current,
        bool(below.size),
        float(energy_wh[-1] * cells),
    )


def profile_discharge(
    pack_power_w, series_cells, parallel_cells, profile: CellProfile
) -> Discharge:
    """A constant-power discharge on a fitted cell, to its cutoff, inside the recorded currents only.

    At each progress (the fraction of the charge delivered by the cutoff) each cell gives p = v I with v = b - I R,
    so v is the larger root of v^2 - b v + p R = 0. Time follows dt = capacity(I) / I d(progress).
    """
    cells = series_cells * parallel_cells
    power = pack_power_w / cells
    if not (isfinite(power) and power > 0):
        raise ValueError("The pack power must be a positive finite value.")
    cutoff = profile.cutoff_v
    resistance = profile.resistance_ohm
    intercept = profile.intercept_v
    discriminant = intercept**2 - 4 * power * resistance
    # Check only the prefix up to the first cutoff or branch loss.
    voltage = (intercept + np.sqrt(np.maximum(0, discriminant))) / 2
    events = np.flatnonzero((voltage <= cutoff + 1e-12) | (discriminant <= 0))
    progress = profile.progress
    if events.size:
        k = events[0]
        if k == 0 or discriminant[k] <= 0 or power * resistance[k] >= cutoff**2:
            raise Refused(
                f"Each cell would have to give {power:.2f} W, more than the fitted cell sustains to its "
                f"{cutoff:.2f} V cutoff. Add cells or fly slower."
            )
        fraction = min(1.0, (voltage[k - 1] - cutoff) / (voltage[k - 1] - voltage[k]))
        progress = np.r_[progress[:k], progress[k - 1] + fraction * (progress[k] - progress[k - 1])]
        voltage = np.r_[voltage[:k], cutoff]
    current = power / voltage
    lo, hi = profile.current_range_a
    if current.min() < lo or current.max() > hi:
        raise Refused(
            f"The cells would draw {current.min():.2f}–{current.max():.2f} A, outside the fitted "
            f"{lo:.2f}–{hi:.2f} A range. Change the number of cells in parallel or choose another airspeed."
        )
    capacity = profile.capacity(current)
    charge = np.r_[0.0, np.cumsum(np.diff(progress) * (capacity[1:] + capacity[:-1]) / 2)]
    seconds_per_progress = 3600 * capacity / current
    time = np.r_[
        0.0,
        np.cumsum(np.diff(progress) * (seconds_per_progress[1:] + seconds_per_progress[:-1]) / 2),
    ]
    return Discharge(
        time,
        charge,
        voltage,
        current,
        bool(events.size),
        float(pack_power_w * time[-1] / 3600),
        profile.heat_resistance(progress),
    )


def flight_discharge(
    pack_power_w, series_cells, parallel_cells, battery: FlightBattery
) -> Discharge:
    """A constant-power discharge on a battery measured in flight, over the charge that the flight drew."""
    cells = series_cells * parallel_cells
    power = pack_power_w / cells
    if not (isfinite(power) and power > 0):
        raise ValueError("The pack power must be a positive finite value.")
    try:
        time, charge, voltage, current = battery.discharge(power)
    except ValueError as exc:
        raise Refused(str(exc)) from None
    return Discharge(
        time,
        charge,
        voltage,
        current,
        False,
        float(pack_power_w * time[-1] / 3600),
        np.full(len(time), battery.resistance_ohm),
    )


def bay_temperature_c(time_s, heat_w, ambient_c, conductance_w_per_k, heat_capacity_j_per_k):
    """Lumped bay from the ambient at take-off: C dT/dt = Q - G (T - T_ambient).

    Each interval holds its mean heat and is advanced by the exact solution for a constant heat, so a constant
    heat gives T = T_ambient + Q/G (1 - exp(-G t / C)) at every sample.
    """
    if not (conductance_w_per_k > 0 and heat_capacity_j_per_k > 0):
        raise ValueError("The bay conductance and heat capacity must be positive.")
    time_s, heat_w = np.asarray(time_s, float), np.asarray(heat_w, float)
    decay = np.exp(-np.diff(time_s) * conductance_w_per_k / heat_capacity_j_per_k)
    steady = ambient_c + (heat_w[1:] + heat_w[:-1]) / 2 / conductance_w_per_k
    temperature = np.empty(time_s.shape)
    temperature[0] = ambient_c
    for k in range(1, len(time_s)):
        temperature[k] = steady[k - 1] + (temperature[k - 1] - steady[k - 1]) * decay[k - 1]
    return temperature


@dataclass(frozen=True)
class EnduranceCase:
    wing: aero.WingCase = aero.WingCase()  # its speed, angle and mode are ignored
    section_polar: object = (
        None  # an imported polar_import.ImportedPolar as the section data; None: the tunnel runs
    )
    parasite_drag_area_m2: float = PARASITE_DRAG_AREA_M2
    propeller: PropellerTable | ApcPropeller | GenericPropeller | None = None
    propeller_diameter_m: float = PROPELLER_DIAMETER_M
    motor_kv_rpm_per_v: float = MOTOR_KV_RPM_PER_V
    motor_no_load_current_a: float = MOTOR_NO_LOAD_CURRENT_A
    motor_resistance_ohm: float = MOTOR_RESISTANCE_OHM
    controller_efficiency: float = CONTROLLER_EFFICIENCY
    series_cells: int = SERIES_CELLS
    parallel_cells: int = PARALLEL_CELLS
    bay_conductance_w_per_k: float = BAY_CONDUCTANCE_W_PER_K
    motor_fit: ThrustStandFit | None = None  # a thrust-stand fit replaces the assumed Kv, I0 and Rm
    # A cell fitted to its recordings, or a battery measured in flight; None: the NASA RW3 curve.
    cell_profile: CellProfile | FlightBattery | None = None
    motors: int = 1  # alike, each with its own propeller and controller: they share the thrust and the battery
    aircraft_polar: AircraftPolar | DragCoefficients | None = (
        None  # a whole-aircraft polar in place of the wing study's drag
    )


@dataclass(frozen=True)
class Chain:
    speed_m_s: float
    steps: tuple[Step, ...]
    warnings: tuple[str, ...] = ()
    _: KW_ONLY
    peak_controller_current_a: float  # DC input to one controller

    def step(self, name):
        found = next((step for step in self.steps if step.name == name), None)
        if found is None:
            raise KeyError(name)
        return found

    def value(self, name):
        return self.step(name).value

    @property
    def endurance_min(self):
        return self.value("Endurance")

    @property
    def range_km(self):
        return self.value("Range")

    @property
    def peak_bay_temperature_c(self):
        return self.value("Peak bay temperature")


def _check(case):
    (check_wing if case.aircraft_polar is None else check_flight)(case.wing)
    if not all(isinstance(n, int) and n >= 1 for n in (case.series_cells, case.parallel_cells)):
        raise ValueError("The cells in series and in parallel must be whole numbers, at least one.")
    if not (isinstance(case.motors, int) and 1 <= case.motors <= MAX_MOTORS):
        raise ValueError(f"The number of motors must be a whole number from 1 to {MAX_MOTORS}.")
    if not all(
        isfinite(x) and x > 0 for x in (case.propeller_diameter_m, case.bay_conductance_w_per_k)
    ):
        raise ValueError(
            "The propeller diameter and bay conductance must be positive finite values."
        )


def _drag_steps(case, d):
    """(basis, source) of the chain's lift coefficient, profile, induced, parasite and total drag."""
    if plane := case.aircraft_polar:
        profile, induced = plane.terms
        return (
            ("model", f"Level flight: CL = m g / (q Sref), Sref {plane.area_m2:g} m²"),
            (
                plane.basis,
                f"Whole aircraft, not the wing alone: q Sref {profile}, {d.used}; {plane.source}",
            ),
            (plane.basis, f"Whole aircraft: q Sref {induced}"),
            (
                "assumed",
                f"Drag that the polar leaves out: drag area {case.parasite_drag_area_m2:.4f} m², times q",
            ),
            ("model", "Level flight: T = D, q Sref CD of the polar + parasite"),
        )
    result = d.wing
    polar = result.polar
    if polar is None:
        lower, upper = result.bracket
        runs = (
            f"{lower.reynolds:,.0f}"
            if lower is upper
            else f"{lower.reynolds:,.0f} and {upper.reynolds:,.0f}"
        )
        section = (
            "measured",
            f"UIUC E387 tunnel data at Re {result.reynolds:,.0f}, interpolated in Reynolds number "
            f"between the runs at Re {runs}",
        )
    else:
        section = (
            "model",
            f"Computed by {polar.tool} {polar.tool_version} at Re {polar.reynolds:,.0f}, used at Re "
            f"{result.reynolds:,.0f} (within ±{aero.POLAR_REYNOLDS_TOLERANCE:.0%}); "
            f"{polar.source_name}, SHA-256 {polar.sha256[:12]}…",
        )
    return (
        ("model", "Level flight: CL = m g / (q S)"),
        section,
        (
            "model",
            f"Prandtl lifting line: CDi = CL² / (π e AR), e {case.wing.span_efficiency:.2f}, "
            f"AR {result.aspect_ratio:.2f}",
        ),
        (
            "assumed",
            f"Fuselage, tail and gear drag area {case.parasite_drag_area_m2:.4f} m², times q",
        ),
        ("model", "Level flight: T = D, profile + induced + parasite"),
    )


def chain(
    case: EnduranceCase,
    speed_m_s: float,
    curve: CellCurve | None = None,
    errors: ModelErrors = ModelErrors(),
) -> Chain:
    """Every step from drag to bay temperature at one airspeed, or Refused."""
    _check(case)
    cell_profile = case.cell_profile
    if curve is None and cell_profile is None:
        curve = reference_cell_curve()
    flown = isinstance(cell_profile, FlightBattery)
    when = "at the end of the discharge" if flown else "at its cutoff"
    if cell_profile is None:
        cutoff = CUTOFF_V
        cell_resistance_label = f"{CELL_RESISTANCE_OHM:.3f} Ω measured"
    elif flown:  # it has no cutoff: the discharge gives the lowest voltage below
        cell_resistance_label = (
            f"{cell_profile.resistance_ohm:.3f} Ω measured in flight, the wiring's share included"
        )
    else:
        cutoff = cell_profile.cutoff_v
        cell_resistance_label = (
            f"from the cell fit, assumed to hold its {1000 * cell_profile.heat_resistance(1.0):.1f} mΩ at "
            f"{100 * HEAT_HOLD_PROGRESS:.0f} % of the discharge from there to the cutoff"
        )
    propeller = GENERIC_PROPELLER if case.propeller is None else case.propeller
    wing = case.wing
    d = drag(
        wing, speed_m_s, case.parasite_drag_area_m2, case.section_polar, case.aircraft_polar, errors
    )
    atm = d.atmosphere
    lift, profile, induced, parasite, total = _drag_steps(case, d)
    motors = case.motors  # the texts stay as they are for one motor
    times, share, one, shared = (
        ("", "T", "", "")
        if motors == 1
        else (
            f"{motors} × ",
            f"T / {motors}",
            f", for one of {motors} motors",
            f", shared by {motors} propellers",
        )
    )
    motor_power = f"{times}motor input power" if times else "Motor input power"
    loss_source = f"Pack power − {times}motor input power"
    prop = propeller_share(case, d.total_drag_n, speed_m_s, atm.density_kg_m3)
    if errors.shaft_power_fraction:
        factor = 1 + errors.shaft_power_fraction
        efficiency = prop.efficiency / factor
        if efficiency > ideal_efficiency(prop.thrust_coefficient, prop.advance_ratio):
            raise Refused("The perturbed propeller exceeds the momentum-theory limit.")
        prop = replace(
            prop,
            shaft_power_w=prop.shaft_power_w * factor,
            torque_n_m=prop.torque_n_m * factor,
            efficiency=efficiency,
        )
    kv, no_load, resistance = motor_constants(case)
    motor = motor_point(prop.torque_n_m, prop.speed_rpm, kv, no_load, resistance)
    fit = case.motor_fit
    if fit is None:
        motor_steps = (
            (
                "assumed",
                f"I = Q / Kt + I0; Kv {kv:,.0f} rpm/V (Kt {motor.torque_constant_n_m_per_a:.5f} "
                f"N·m/A) and I0 {no_load:.2f} A assumed",
            ),
            ("assumed", f"V = ω Kt + I Rm; Rm {resistance:.3f} Ω assumed"),
        )
        pack_source = (
            f"{motor_power} / controller efficiency {case.controller_efficiency:.2f} assumed"
        )
        heat_source = f"Cells' I² R with R {cell_resistance_label}, plus the controller loss"
    else:
        fitted = (
            f"fitted to {fit.label} over {fit.current_range_a[0]:.2f}–{fit.current_range_a[1]:.2f} A and "
            f"{fit.speed_range_rpm[0]:,.0f}–{fit.speed_range_rpm[1]:,.0f} rpm"
        )
        motor_steps = (
            (
                "measured",
                f"I = Q / Kt + I0; Kv {kv:,.1f} rpm/V (Kt {motor.torque_constant_n_m_per_a:.5f} "
                f"N·m/A) and I0 {no_load:.3f} A {fitted}",
            ),
            ("measured", f"V = ω Kt + I Rm; Rm {resistance:.4f} Ω {fitted}"),
        )
        pack_source = (
            f"{motor_power}, controller efficiency 1: the controller losses are inside the fitted Rm "
            "and I0, as the stand recorded the supply at full throttle; part-throttle switching losses "
            "assumed small"
        )
        loss_source += (
            "; 0 W means not separated: the controller losses are inside the fitted Rm and I0"
        )
        heat_source = (
            f"Cells' I² R with R {cell_resistance_label}; the controller's heat is in the "
            f"motor's fitted losses, outside the bay"
        )
    motor_input = motor.voltage_v, motor.input_power_w, controller_efficiency(case)
    controller = controller_point(*motor_input, inf if flown else case.series_cells * cutoff)
    pack_power_w = motors * controller.input_power_w
    if cell_profile is None:
        discharge = constant_power_discharge(
            pack_power_w, case.series_cells, case.parallel_cells, curve
        )
        cell_resistance = CELL_RESISTANCE_OHM
        battery_label = f"{curve.name}, {CORRECTION} of {CELL_RESISTANCE_OHM:.3f} Ω"
    else:
        discharge = (flight_discharge if flown else profile_discharge)(
            pack_power_w, case.series_cells, case.parallel_cells, cell_profile
        )
        cell_resistance = discharge.heat_resistance_ohm
        battery_label = cell_profile.label
    if flown:
        cutoff = float(discharge.cell_voltage_v.min())
        controller = controller_point(*motor_input, case.series_cells * cutoff, when)
        until = f"until each cell has given the {cell_profile.charge_ah[-1]:.2f} Ah that it gave in that flight"
    else:
        until = f"to the {cutoff:.2f} V cutoff"
    if errors.charge_fraction:
        factor = 1 + errors.charge_fraction
        discharge = replace(
            discharge,
            time_s=discharge.time_s * factor,
            charge_ah=discharge.charge_ah * factor,
            pack_energy_wh=discharge.pack_energy_wh * factor,
        )
    cells = case.series_cells * case.parallel_cells
    heat_w = cells * discharge.cell_current_a**2 * cell_resistance + motors * controller.loss_w
    ambient_c = atm.temperature_k - 273.15
    heat_capacity = cells * CELL_HEAT_CAPACITY_J_PER_K
    temperature = bay_temperature_c(
        discharge.time_s, heat_w, ambient_c, case.bay_conductance_w_per_k, heat_capacity
    )
    peak = float(temperature.max())
    measured_cell = f"{case.series_cells}S{case.parallel_cells}P of {battery_label}"
    within = f"J {propeller.advance_ratio_range[0]:.2f}–{propeller.advance_ratio_range[1]:.2f}"
    values = (
        (atm.density_kg_m3, "model", f"1976 U.S. Standard Atmosphere at {wing.altitude_m:,.0f} m"),
        (d.lift_coefficient, *lift),
        (d.profile_drag_n, *profile),
        (d.induced_drag_n, *induced),
        (d.parasite_drag_n, *parasite),
        (d.total_drag_n, total[0], total[1] + shared),
        (d.total_drag_n * speed_m_s, "model", "D × V"),
        (
            prop.advance_ratio,
            propeller.basis,
            f"Root of {share} = ρ n² D⁴ CT(J), J = V/(n D), within {within}; {propeller.label}",
        ),
        (prop.thrust_coefficient, propeller.basis, propeller.label),
        (prop.power_coefficient, propeller.basis, propeller.label),
        (prop.speed_rpm, "model", f"n = V / (J D), D {case.propeller_diameter_m:.3f} m"),
        (prop.efficiency, propeller.basis, "J × CT / CP"),
        (prop.shaft_power_w, "model", f"P = ρ n³ D⁵ CP{one}"),
        (prop.torque_n_m, "model", f"Q = P / (2π n){one}"),
        (motor.current_a, *motor_steps[0]),
        (motor.voltage_v, *motor_steps[1]),
        (motor.input_power_w, "model", f"V × I{one}"),
        (motor.efficiency, "model", "Shaft power / motor input power"),
        (
            controller.duty,
            "model",
            f"Motor voltage / ({case.series_cells} × {cutoff:.2f} V), the pack {when}; at most 1",
        ),
        (pack_power_w, "assumed", pack_source),
        (motors * controller.loss_w, "model", loss_source),
        (float(discharge.cell_current_a[0]), "measured", f"I = P / (nS mP v); {measured_cell}"),
        (float(discharge.cell_current_a[-1]), "measured", f"I = P / (nS mP v); {measured_cell}"),
        (discharge.endurance_s / 60, "measured", f"Constant power {until}; {measured_cell}"),
        (speed_m_s * discharge.endurance_s / 1000, "model", "V × endurance"),
        (ambient_c, "model", f"1976 U.S. Standard Atmosphere at {wing.altitude_m:,.0f} m"),
        (float(heat_w[-1]), "assumed", heat_source),
        (
            peak,
            "assumed",
            f"Lumped bay from ambient: G {case.bay_conductance_w_per_k:.2f} W/K and C "
            f"{heat_capacity:,.0f} J/K ({cells} cells × {CELL_HEAT_CAPACITY_J_PER_K:.0f} J/K) assumed",
        ),
    )
    steps = tuple(
        Step(name, float(value), unit, basis, source)
        for (name, unit), (value, basis, source) in zip(UNITS.items(), values, strict=True)
    )
    warnings = []
    if fit is not None and not (
        fit.current_range_a[0] <= motor.current_a <= fit.current_range_a[1]
        and fit.speed_range_rpm[0] <= prop.speed_rpm <= fit.speed_range_rpm[1]
    ):
        warnings.append(
            f"The motor runs at {motor.current_a:.2f} A and {prop.speed_rpm:,.0f} rpm, outside the "
            f"thrust-stand fit's {fit.current_range_a[0]:.2f}–{fit.current_range_a[1]:.2f} A and "
            f"{fit.speed_range_rpm[0]:,.0f}–{fit.speed_range_rpm[1]:,.0f} rpm, so its constants are "
            f"extrapolated."
        )
    stand_diameter = getattr(propeller, "stand_diameter_m", None)
    if stand_diameter is not None and abs(case.propeller_diameter_m - stand_diameter) > 5e-4:
        warnings.append(
            f"The propeller's static point was measured at D {stand_diameter:.3f} m, but the chain flies "
            f"D {case.propeller_diameter_m:.3f} m; fit again at the diameter flown."
        )
    if peak > CELL_TEMPERATURE_LIMIT_C:
        warnings.append(
            f"The bay reaches {peak:.1f} °C, above the assumed {CELL_TEMPERATURE_LIMIT_C:.0f} °C cell "
            f"limit."
        )
    least = float(discharge.cell_current_a.min())
    if cell_profile is None and least < LEAST_CELL_CURRENT_A:
        warnings.append(
            f"The cells draw {least:.2f} to {discharge.cell_current_a.max():.2f} A each. Their resistance was "
            f"measured from {LEAST_CELL_CURRENT_A:.1f} A up, and the chain goes on with it below that. At "
            f"0.04 A the real cell held more voltage than this gives, so the endurance is probably longer."
        )
    if flown:
        warnings.append(
            f"The endurance is the time from where the flight in {cell_profile.source_name} began to where it "
            f"ended, here at {cutoff:.2f} V per cell under load. A full battery may last longer."
        )
    elif not discharge.cutoff_reached:
        warnings.append(
            f"The corrected cell voltage stays above {cutoff:.2f} V to the end of the measured "
            f"discharge, so the endurance stops where the data end and may be longer."
        )
    # In a measured discharge the largest current need not be at the final sample.
    peak_input_a = float(discharge.cell_current_a.max()) * case.parallel_cells / motors
    return Chain(speed_m_s, steps, tuple(warnings), peak_controller_current_a=peak_input_a)


@dataclass(frozen=True)
class SweepPoint:
    speed_m_s: float
    chain: Chain | None
    refusal: str = ""
    outside: bool = False
    wing: str = ""  # the end of the wing data that this speed is beyond, as in Refused


@dataclass(frozen=True)
class Sweep:
    points: tuple[SweepPoint, ...]
    best_endurance_speed_m_s: float | None
    best_range_speed_m_s: float | None


def sweep(
    case: EnduranceCase, speeds_m_s=SWEEP_SPEEDS_M_S, curve: CellCurve | None = None
) -> Sweep:
    """The chain at each speed, and the best-endurance and best-range speeds among those not refused."""
    if curve is None and case.cell_profile is None:
        curve = reference_cell_curve()
    points = []
    for speed in speeds_m_s:
        try:
            points.append(SweepPoint(float(speed), chain(case, float(speed), curve)))
        except Refused as exc:
            points.append(SweepPoint(float(speed), None, str(exc), exc.outside, exc.wing))
    flown = [point for point in points if point.chain is not None]
    endurance = max(flown, key=lambda point: point.chain.endurance_min, default=None)
    distance = max(flown, key=lambda point: point.chain.range_km, default=None)
    return Sweep(
        tuple(points),
        None if endurance is None else endurance.speed_m_s,
        None if distance is None else distance.speed_m_s,
    )


def first_sentence(text):
    return text.split(". ")[0].rstrip(".") + "."


def refusal_at(point: SweepPoint) -> str:
    """The first sentence of a refused point's reason, with the airspeed that it is about."""
    reason, speed = first_sentence(point.refusal), f"{point.speed_m_s:.1f} m/s"
    return reason if reason.removeprefix("At ").startswith(speed) else f"At {speed}: {reason}"


# What brings a wing or an aircraft polar back inside its data, by the end of the data that refuses it.
WING_ENDS = {
    "lift": " A smaller mass or a larger wing lowers the lift coefficient that level flight needs.",
    "low Reynolds number": " A larger wing chord raises the Reynolds number.",
    "high Reynolds number": " A smaller wing chord lowers the Reynolds number.",
    "other": "",  # the refusal itself says it
    "polar high lift": " A larger wing, with a polar of its own, lowers the lift coefficient that is needed.",
    "polar low lift": " A smaller wing, with a polar of its own, raises the lift coefficient that is needed.",
    "polar mass": "",
    "polar low speed": "",
    "polar high speed": "",
    "polar low ReCref": " Check too that the reference chord is the Cref of the VSPAERO analysis.",
    "polar high ReCref": " Check too that the reference chord is the Cref of the VSPAERO analysis.",
}
# The ends of an aircraft polar from the nearest miss to the farthest, each with the side on which its nearest speed
# lies: lift and Reynolds number are checked in an order that leaves the last reason the nearest one.
POLAR_ENDS = (
    ("polar mass", -1),
    ("polar high lift", -1),
    ("polar low lift", 0),
    ("polar low speed", -1),
    ("polar high speed", 0),
    ("polar low ReCref", -1),
    ("polar high ReCref", 0),
)


def no_flight_reason(result: Sweep) -> str:
    """Why a sweep evaluates no airspeed, with the limit: one that applies inside the data when there is one, else the
    end of the propeller data, else the end of the wing data at the speed nearest to them, and what to change."""
    points = result.points
    point = next((point for point in points if not point.outside), None) or next(
        (point for point in points if not point.wing), None
    )
    if point:
        reason = refusal_at(point)
    elif at_end := next(
        (
            found[side]
            for end, side in POLAR_ENDS
            if (found := [point for point in points if point.wing == end])
        ),
        None,
    ):
        reason = at_end.refusal + WING_ENDS[at_end.wing]
    else:  # the lift that is needed falls with speed, so the fastest speed that it refuses is the nearest to the data
        point = next(
            (point for end in ("lift", "other") for point in reversed(points) if point.wing == end),
            points[-1] if points[-1].wing == "low Reynolds number" else points[0],
        )
        reason = point.refusal + WING_ENDS[point.wing]
    return f"No airspeed from {points[0].speed_m_s:.1f} to {points[-1].speed_m_s:.1f} m/s can be evaluated. {reason}"


def column(name):
    """The export column of a step: its name in snake case, then its unit."""
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") + SUFFIXES[UNITS[name]]


def _joined(values):
    return " | ".join(map(str, values))


def case_columns(case: EnduranceCase) -> dict:
    """The export columns of a case, the same for every row of it: each input, then the data behind it."""
    propeller = GENERIC_PROPELLER if case.propeller is None else case.propeller
    wing, polar, fit = case.wing, case.section_polar, case.motor_fit
    kv, no_load, resistance = motor_constants(case)
    static = isinstance(propeller, GenericPropeller)
    apc = propeller if isinstance(propeller, ApcPropeller) else None
    profile = case.cell_profile
    flown = isinstance(profile, FlightBattery)
    battery = reference_cell_curve() if profile is None else profile
    conditions = {
        "altitude_m": wing.altitude_m,
        "chord_m": wing.chord_m,
        "area_m2": wing.area_m2,
        "mass_kg": wing.mass_kg,
        "span_efficiency_fraction": wing.span_efficiency,
        "parasite_drag_area_m2": case.parasite_drag_area_m2,
        "propeller": propeller.name,
        "propeller_basis": propeller.basis,
        "propeller_sha256": propeller.sha256,
        "propeller_static_thrust_coefficient": propeller.static_thrust_coefficient
        if static
        else "",
        "propeller_static_power_coefficient": propeller.static_power_coefficient if static else "",
        "propeller_zero_thrust_advance_ratio": propeller.zero_thrust_advance_ratio
        if static
        else "",
        "propeller_diameter_m": case.propeller_diameter_m,
        "motor_kv_rpm_per_v": kv,
        "motor_no_load_current_a": no_load,
        "motor_resistance_ohm": resistance,
        "motor_basis": "assumed" if fit is None else "measured",
        "motor_fit_file": "" if fit is None else fit.source_name,
        "motor_fit_sha256": "" if fit is None else fit.sha256,
        "controller_efficiency_fraction": controller_efficiency(case),
        "series_cells": case.series_cells,
        "parallel_cells": case.parallel_cells,
        "cell_resistance_ohm": (
            CELL_RESISTANCE_OHM
            if profile is None
            else profile.resistance_ohm
            if flown
            else profile.mid_resistance_ohm
        ),
        "max_cell_current_a": MAX_CELL_CURRENT_A if profile is None else profile.current_range_a[1],
        "cutoff_v": CUTOFF_V if profile is None else "" if flown else profile.cutoff_v,
        "bay_conductance_w_per_k": case.bay_conductance_w_per_k,
        "cell_heat_capacity_j_per_k": CELL_HEAT_CAPACITY_J_PER_K,
        "cell_temperature_limit_c": CELL_TEMPERATURE_LIMIT_C,
        "battery_run": battery.name,
        "battery_data_sha256": (
            battery.sha256
            if profile is None or flown
            else _joined(run.sha256 for run in profile.runs)
        ),
        "section_data": aero.TUNNEL_SECTION if polar is None else aero.IMPORTED_SECTION,
        "airfoil_data_file": aero.DATA_FILE.name if polar is None else polar.source_name,
        "airfoil_data_sha256": aero.data_sha256() if polar is None else polar.sha256,
        "section_polar_reynolds": "" if polar is None else polar.reynolds,
        "studio_version": __version__,
    }
    if flown:
        conditions.update(
            battery_flight_version=BATTERY_VERSION,
            battery_flight_fingerprint=profile.fingerprint,
            battery_min_current_a=profile.current_range_a[0],
            battery_flight_pack=profile.pack,
            battery_flight_duration_s=profile.duration_s,
            battery_flight_charge_ah=float(profile.charge_ah[-1]),
            battery_flight_current_a=profile.current_a,
            battery_flight_start_v=float(profile.voltage_v[0]),
            battery_flight_end_v=float(profile.voltage_v[-1]),
            battery_flight_voltage_rmse_mv=1000 * profile.rmse_v,
        )
    elif profile is not None:
        conditions.update(
            battery_fit_version=FIT_VERSION,
            battery_fit_fingerprint=profile.fingerprint,
            battery_min_current_a=profile.current_range_a[0],
            battery_resistance_basis="median effective resistance from 10 % to 90 % of the discharge",
            battery_heat_resistance_basis=f"fitted resistance, held from {100 * HEAT_HOLD_PROGRESS:.0f} % of the "
            f"discharge to the cutoff",
            battery_heat_held_resistance_ohm=float(profile.heat_resistance(1.0)),
            battery_source_files=_joined(run.source for run in profile.runs),
            battery_source_sha256=_joined(run.sha256 for run in profile.runs),
            battery_withheld_current_a=_joined(result.current_a for result in profile.withheld),
            battery_withheld_cutoff_error_s=_joined(
                result.cutoff_error_s for result in profile.withheld
            ),
            battery_withheld_voltage_rmse_mv=_joined(
                1000 * result.rmse_v for result in profile.withheld
            ),
        )
    if apc is not None:
        conditions.update(
            propeller_source_url=APC_SOURCE_URL,
            propeller_low_sweep_file=apc.low.name,
            propeller_high_sweep_file=apc.high.name,
            propeller_low_sweep_sha256=apc.low.sha256,
            propeller_high_sweep_sha256=apc.high.sha256,
            propeller_min_rpm=apc.speed_range_rpm[0],
            propeller_max_rpm=apc.speed_range_rpm[1],
            propeller_min_j_fraction=apc.advance_ratio_range[0],
            propeller_max_j_fraction=apc.advance_ratio_range[1],
        )
    return {**with_aircraft_polar(conditions, case.aircraft_polar), "motors_count": case.motors}


# The export columns of the wing study's inputs, which an aircraft polar replaces.
REPLACED_COLUMNS = (
    "chord_m",
    "area_m2",
    "span_efficiency_fraction",
    "section_data",
    "airfoil_data_file",
    "airfoil_data_sha256",
    "section_polar_reynolds",
)


def with_aircraft_polar(columns: dict, polar: AircraftPolar | DragCoefficients | None) -> dict:
    """Export columns with those that name the aircraft polar at the end; the inputs that it replaces are empty then."""
    replaced = {} if polar is None else {name: "" for name in REPLACED_COLUMNS if name in columns}
    return columns | replaced | plane_polar.export_columns(polar)


def sweep_csv(
    case: EnduranceCase,
    result: Sweep,
    *,
    limits: drive_limits.DriveLimits = drive_limits.DriveLimits(),
) -> str:
    """One row per swept speed: every step's value and basis, then the case and the data behind it."""

    def drive_columns(chain=None):
        check = drive_limits.evaluate(case, chain, limits) if chain else None
        values = drive_limits.columns(limits, check)
        del values["motor_current_a"]  # already a step, with its own basis
        return values

    conditions = case_columns(case)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "airspeed_m_s",
            "status",
            "refusal",
            *map(column, UNITS),
            *(column(name) + "_basis" for name in UNITS),
            *drive_columns(),
            *conditions,
        ]
    )
    for point in result.points:
        status = "flown" if point.chain else "outside" if point.outside else "refused"
        steps = point.chain.steps if point.chain else ()
        writer.writerow(
            [
                point.speed_m_s,
                status,
                point.refusal,
                *([step.value for step in steps] or [""] * len(UNITS)),
                *([step.basis for step in steps] or [""] * len(UNITS)),
                *drive_columns(point.chain).values(),
                *conditions.values(),
            ]
        )
    return buffer.getvalue()
