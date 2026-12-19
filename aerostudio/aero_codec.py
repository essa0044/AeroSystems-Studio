"""Strict JSON values for the inputs to an Aerodynamics experiment.

The schema is a closed, acyclic set of Studio dataclasses. A type tag identifies
a choice only within the types allowed for that particular field. Tuples and
one-dimensional arrays are lists on disk. A null sample means a gap in a log.
Source names are labels only. Reading a record never opens its source files.
"""

from itertools import pairwise
import re
from types import UnionType
from typing import get_args, get_origin, get_type_hints
from unicodedata import category

import numpy as np

from . import (
    aero_lab,
    aircraft_polar,
    cell_profile,
    endurance,
    flight_battery,
    flight_power,
    polar_import,
)
from .drag_coefficients import DragCoefficients

# A format change here (including a field added to any of these records) needs
# a corresponding decision about the experiment file version.
_FIELDS = {
    cls: get_type_hints(cls)
    for cls in (
        aero_lab.WingCase,
        polar_import.ImportedPolar,
        polar_import.ComputedPoint,
        aircraft_polar.AircraftPolar,
        aircraft_polar.PolarFile,
        aircraft_polar.LiftCurve,
        aircraft_polar.Curve,
        aircraft_polar.Row,
        DragCoefficients,
        endurance.EnduranceCase,
        endurance.GenericPropeller,
        endurance.PropellerTable,
        endurance.ApcPropeller,
        endurance.ThrustStandFit,
        cell_profile.CellProfile,
        cell_profile.Run,
        cell_profile.Withheld,
        flight_battery.FlightBattery,
        flight_power.Settings,
        flight_power.FlightLog,
        flight_power.AirspeedChoice,
        flight_power.PointTable,
        flight_power.Window,
    )
}
# EnduranceCase declares this as object to avoid an import cycle.
_FIELDS[endurance.EnduranceCase]["section_polar"] = polar_import.ImportedPolar | None

# Bound the work even for a caller passing an already parsed document. Six
# one-second signals of the longest supported flight fit in the sample budget.
MAX_SAMPLES = 6 * flight_power.LONGEST_LOG_S
MAX_ITEMS = 250_000  # fields, tuple elements and characters, excluding array samples
MAX_ROWS = 8_192
MAX_TEXT = 4_096
# Physical inputs, residuals and timestamps. Keep nonzero values well away
# from underflow when a solver squares or cubes a denominator.
MIN_MAGNITUDE = 1e-40
MAX_NUMBER = 10**12


def encode(value):
    """Return a JSON object for a supported input, refusing invalid data before saving."""
    return _Codec(loading=False).record(value, type(value))


def decode(payload, expected_class):
    """Restore one input of exactly expected_class or raise ValueError."""
    return _Codec(loading=True).record(payload, expected_class)


def _require(ok, where):
    if not ok:
        raise ValueError(f"Invalid aircraft experiment input in {where}.")


def _number(value):
    # A JSON boolean is never an integer. Compare before converting a potentially huge int.
    return type(value) in (int, float) and (value == 0 or MIN_MAGNITUDE <= abs(value) <= MAX_NUMBER)


def _storable(character):
    """Printable, or any space: operating systems write U+202F, U+00A0 and U+3000 in file names."""
    return character.isprintable() or category(character) == "Zs"


def _check_text(value, where, file_name):
    _require(type(value) is str and len(value) <= MAX_TEXT, where)
    refused = next((c for c in value if not _storable(c)), None)
    if refused is not None and file_name:
        raise ValueError(
            f"The file name {value!r} holds a character that cannot be stored (U+{ord(refused):04X}). "
            "Rename the file and import it again."
        )
    _require(refused is None, where)


class _Codec:
    def __init__(self, loading):
        self.loading = loading
        self.items = MAX_ITEMS
        self.samples = MAX_SAMPLES

    def _count(self, n):
        self.items -= n
        if self.items < 0:
            raise ValueError("Too many values in the aircraft experiment input.")

    def record(self, value, cls):
        _require(isinstance(cls, type) and cls in _FIELDS, "record type")
        fields = _FIELDS[cls]
        if self.loading:
            _require(
                type(value) is dict
                and len(value) == len(fields) + 1
                and value.get("type") == cls.__name__
                and fields.keys() <= value.keys(),
                cls.__name__,
            )
        else:
            _require(type(value) is cls, cls.__name__)
        self._count(len(fields))
        converted = {}
        for name, hint in fields.items():
            item = value[name] if self.loading else getattr(value, name)
            converted[name] = self._convert(item, hint, cls, name)
        record = cls(**converted) if self.loading else value
        _validate(record)
        return record if self.loading else {"type": cls.__name__, **converted}

    def _convert(self, value, hint, cls, name):
        where = f"{cls.__name__}.{name}"
        if get_origin(hint) is UnionType:
            options = get_args(hint)
            if value is None and type(None) in options:
                return None
            choices = [t for t in options if t is not type(None)]
            if len(choices) == 1:
                hint = choices[0]
            else:
                # The only nontrivial unions are propellers, aircraft polars and cells.
                tag = (
                    value.get("type")
                    if self.loading and type(value) is dict
                    else type(value).__name__
                )
                hint = next((t for t in choices if t.__name__ == tag), None)
                _require(hint is not None, where)
        if hint in _FIELDS:
            return self.record(value, hint)
        if hint is np.ndarray:
            return self._array(value, cls is flight_power.FlightLog, where)
        if get_origin(hint) is tuple:
            _require(
                type(value) is (list if self.loading else tuple) and len(value) <= MAX_ROWS, where
            )
            self._count(len(value))
            types = get_args(hint)
            if types[-1] is Ellipsis:
                types = (types[0],) * len(value)
            _require(len(value) == len(types), where)
            result = [self._convert(x, t, cls, name) for x, t in zip(value, types)]
            return tuple(result) if self.loading else result
        if not self.loading and isinstance(value, np.generic):
            value = value.item()
        if hint is str:
            _check_text(
                value,
                where,
                name in ("source_name", "source")
                or cls is endurance.PropellerTable
                and name == "name",
            )
            self._count(len(value))
            if name in ("source_name", "source", "importer", "signals"):
                _require(value.strip(), where)
            if name in ("sha256", "source_sha256", "fingerprint"):
                if value or cls is not endurance.GenericPropeller:
                    _require(re.fullmatch("[0-9a-f]{64}", value), where)
        elif hint is bool:
            _require(type(value) is bool, where)
        else:
            _require(
                _number(value) and (hint is float or hint is int and type(value) is int), where
            )
        return value

    def _array(self, value, gaps, where):
        if self.loading:
            _require(type(value) is list, where)
        else:
            _require(
                type(value) is np.ndarray and value.ndim == 1 and value.dtype.kind in "iuf", where
            )
        self.samples -= len(value)
        if len(value) > flight_power.LONGEST_LOG_S:
            raise ValueError(
                f"The recording is too long: it has more than {flight_power.LONGEST_LOG_S:,} samples "
                f"({flight_power.LONGEST_LOG_S / 86_400:g} days at 1 Hz)."
            )
        if self.samples < 0:
            raise ValueError(
                f"The recordings are too long: together they have more than {MAX_SAMPLES:,} samples."
            )
        _require(len(value), where)
        if self.loading:
            _require(all(_number(x) or gaps and x is None for x in value), where)
            result = np.asarray(value, dtype=float)
            result.flags.writeable = False
            return result
        values = value.astype(float, copy=False)
        absolute = np.abs(values)
        valid = (values == 0) | ((absolute >= MIN_MAGNITUDE) & (absolute <= MAX_NUMBER))
        if gaps:
            valid |= np.isnan(values)
        _require(valid.all(), where)
        result = values.tolist()
        if gaps:
            for i in np.flatnonzero(np.isnan(values)):
                result[i] = None
        return result


def _increasing(values):
    return all(a < b for a, b in pairwise(values))


def _validate(x):
    """Enforce the invariants normally established by the individual importers."""
    cls = type(x)
    where = cls.__name__
    if cls in (flight_power.FlightLog, flight_power.PointTable):
        used = {quantity: (name, kind) for quantity, name, kind in x.signals}
        _require(
            len(used) == len(x.signals)
            and used.get("airspeed") == (x.airspeed_choice.name, x.airspeed_choice.kind)
            and ("battery power" in used or {"battery voltage", "battery current"} <= used.keys()),
            f"{where}.signals",
        )
    if cls is aero_lab.WingCase:
        # Keep out-of-envelope points (e.g. aspect ratio) so the study can explain its refusal.
        endurance.check_flight(x)
        _require(
            0.001 <= x.speed_m_s <= 1_000
            and 0.001 <= x.chord_m <= 100
            and 0.001 <= x.area_m2 <= 100_000
            and 0.001 <= x.mass_kg <= 100_000
            and 0.001 <= x.span_efficiency <= 1
            and abs(x.effective_alpha_deg) <= 360,
            where,
        )
    elif cls is endurance.EnduranceCase:
        _require(
            1 <= x.motors <= endurance.MAX_MOTORS
            and 1 <= x.series_cells <= 1_000
            and 1 <= x.parallel_cells <= 1_000
            and 0 <= x.parasite_drag_area_m2 <= 100
            and 0.001 <= x.controller_efficiency <= 1
            and 0.001 <= x.propeller_diameter_m <= 100
            and 0.001 <= x.bay_conductance_w_per_k <= 1e6
            and 0.001 <= x.motor_kv_rpm_per_v <= 1e6
            and 0 <= x.motor_no_load_current_a <= 1e6
            and 0 <= x.motor_resistance_ohm <= 1e6,
            where,
        )
    elif cls is flight_power.Settings:
        # Bound the sliding windows to the largest one offered by Flight power.
        _require(x.window_s <= 120, where)
    elif cls is flight_power.AirspeedChoice:
        _require(x.name.strip() and x.kind in ("estimated", "measured"), where)
    elif cls is flight_power.FlightLog:
        signals = x.altitude_m, x.voltage_v, x.power_w, x.roll_deg, x.speed_rpm
        _require(
            x.importer_version >= 1
            and all(a is None or len(a) == x.duration_s for a in signals)
            and not np.any(np.abs(x.airspeed_m_s) > 1_000),
            where,
        )
    elif cls is flight_power.PointTable:
        speeds = [w.airspeed_m_s for w in x.windows]
        _require(
            1 <= len(speeds) <= flight_power.MOST_POINTS
            and speeds == sorted(speeds)
            and len(speeds) == len(x.scatter_w)
            and all(v is None or v >= 0 for v in x.scatter_w)
            # Published averages have no clock, the bundled nights retain their start times.
            and len({w.start_s is None for w in x.windows}) == 1,
            where,
        )
    elif cls is flight_power.Window:
        _require(
            0.001 <= x.airspeed_m_s <= 1_000
            and x.count >= 1
            and x.power_w > 0
            and (x.voltage_v is None or x.voltage_v > 0)
            and (x.speed_rpm is None or x.speed_rpm > 0),
            where,
        )
    elif cls in (
        cell_profile.Run,
        cell_profile.Withheld,
        cell_profile.CellProfile,
        flight_battery.FlightBattery,
    ):
        _validate_cell(x)
    elif cls in (
        endurance.GenericPropeller,
        endurance.PropellerTable,
        endurance.ApcPropeller,
        endurance.ThrustStandFit,
    ):
        _validate_propulsion(x)
    else:
        _validate_polar(x)


def _validate_cell(x):
    where = type(x).__name__
    if isinstance(x, cell_profile.Withheld):
        _require(
            min(x.current_a, x.measured_cutoff_s, x.predicted_cutoff_s, x.common_s) > 0
            and x.rmse_v >= 0,
            where,
        )
    elif isinstance(x, cell_profile.CellProfile):
        _require(
            1 <= x.cutoff_v <= 5
            and cell_profile.MIN_RUNS <= len(x.runs) <= cell_profile.MAX_RUNS
            and all(b.current_a - a.current_a >= 0.05 for a, b in pairwise(x.runs))
            and all(r.voltage_v[-1] == x.cutoff_v for r in x.runs)
            and len(x.progress) == len(x.intercept_v) == len(x.resistance_ohm) <= MAX_ROWS
            and x.progress[0] == 0
            and x.progress[-1] == 1
            and np.all(np.diff(x.progress) > 0)
            and np.all(x.intercept_v > 0)
            and np.all(x.resistance_ohm >= 0)
            and np.any(
                (x.progress >= cell_profile.CENTRAL[0]) & (x.progress <= cell_profile.CENTRAL[1])
            )
            and x.mid_resistance_ohm > cell_profile.RESISTANCE_TOLERANCE_OHM,
            where,
        )
    else:
        _require(
            len(x.charge_ah) == len(x.voltage_v) >= 3
            and x.charge_ah[0] == 0
            and np.all(np.diff(x.charge_ah) > 0)
            and np.all(x.voltage_v > 0)
            and x.current_a > 0,
            where,
        )
        if isinstance(x, cell_profile.Run):
            _require(
                len(x.time_s) == len(x.charge_ah)
                and x.time_s[0] == 0
                and np.all(np.diff(x.time_s) > 0)
                and x.current_a <= 100
                and np.all(x.voltage_v <= 6),
                where,
            )
        else:
            lo, hi = x.current_range_a
            _require(
                len(x.charge_ah) <= flight_battery.MOST_PIECES + 1
                and x.duration_s > 0
                and min(x.pack_cells) > 0
                and 0 <= lo < hi
                and x.resistance_ohm >= 0
                and x.rmse_v >= 0
                and x.left_out_ah >= 0,
                where,
            )


def _validate_propulsion(x):
    where = type(x).__name__
    if isinstance(x, endurance.PropellerTable):
        _require(
            len(x.advance_ratio) == len(x.thrust_coefficient) == len(x.power_coefficient) >= 2
            and _increasing(x.advance_ratio)
            and x.advance_ratio[0] >= 0
            and min(x.power_coefficient) > 0,
            where,
        )
    elif isinstance(x, endurance.ApcPropeller):
        _require(_increasing(x.advance_ratio_range), where)
    else:
        _require(min(x.static_thrust_coefficient, x.static_power_coefficient) >= 1e-10, where)
        if isinstance(x, endurance.GenericPropeller):
            lo, hi = x.advance_ratio_range
            _require(
                0 <= lo < hi <= x.zero_thrust_advance_ratio
                and x.zero_thrust_advance_ratio >= 1e-8
                and 0 <= x.power_fall < 1
                and (x.stand_diameter_m is None or x.stand_diameter_m > 0),
                where,
            )
        else:
            _require(
                x.rows >= 3
                and len(x.columns) == len(endurance.STAND_QUANTITIES)
                and x.kv_rpm_per_v >= 0.001
                and x.diameter_m >= 0.001
                and x.density_kg_m3 > 0
                and -50 <= x.temperature_c <= 60
                and 50_000 <= x.pressure_pa <= 110_000
                and x.current_range_a[0] <= x.current_range_a[1]
                and 0 < x.speed_range_rpm[0] <= x.speed_range_rpm[1]
                and min(
                    x.resistance_ohm,
                    x.no_load_current_a,
                    x.voltage_residual_v,
                    x.current_residual_a,
                    x.thrust_residual_n,
                    x.torque_residual_n_m,
                )
                >= 0,
                where,
            )


def _validate_polar(x):
    where = type(x).__name__
    if isinstance(x, polar_import.ComputedPoint):
        _require(
            x.cd > 0
            and all(v is None or 0 <= v <= 1 for v in (x.xtr_top, x.xtr_bottom, x.confidence)),
            where,
        )
    elif isinstance(x, polar_import.ImportedPolar):
        _require(
            x.points
            and x.tool in ("XFOIL", "XFLR5", "flow5", "NeuralFoil")
            and x.reynolds > 0
            and x.mach >= 0
            and 0 <= x.xtr_forced_top <= 1
            and 0 <= x.xtr_forced_bottom <= 1
            and max(p.cl for p in x.points) > 0
            and _increasing(p.alpha_deg for p in x.points)
            and x.alpha_range_deg == (x.points[0].alpha_deg, x.points[-1].alpha_deg),
            where,
        )
    elif isinstance(x, aircraft_polar.Row):
        _require(x.cd > 0 and x.cd >= x.induced_cd and x.motion >= 1e-6, where)
    elif isinstance(x, (aircraft_polar.Curve, aircraft_polar.LiftCurve)):
        _require(
            len(x.rows) >= aircraft_polar.MIN_ROWS
            and _increasing(r.cl for r in x.rows)
            and 0 <= x.mach <= aircraft_polar.MAX_MACH + aircraft_polar.ROUNDING,
            where,
        )
        if isinstance(x, aircraft_polar.Curve):
            _require(
                len(x.rows) == len(x.reynolds_rows)
                and min(x.reynolds_rows) > 0
                and (x.mass_kg is None or x.mass_kg > 0),
                where,
            )
    elif isinstance(x, aircraft_polar.PolarFile):
        _require(
            x.curves
            and x.tool in ("XFLR5", "flow5", "VSPAERO")
            and x.kind
            in (
                aircraft_polar.FIXED_SPEED,
                aircraft_polar.FIXED_LIFT,
                aircraft_polar.FIXED_REYNOLDS,
            )
            and (x.kind == aircraft_polar.FIXED_REYNOLDS or len(x.curves) == 1),
            where,
        )
    elif isinstance(x, aircraft_polar.AircraftPolar):
        # The solver interpolates the derived curves. Verify them against the
        # embedded file rows and references, never against a path on this machine.
        _require(
            1 <= len(x.files) <= aircraft_polar.MAX_FILES
            and x.area_m2 >= 1e-6
            and all((f.tool, f.kind, f.plane) == (x.tool, x.kind, x.plane) for f in x.files)
            and (
                (x.chord_m is not None and x.chord_m >= 1e-6)
                if x.kind == aircraft_polar.FIXED_REYNOLDS
                else x.altitude_m is not None
            )
            and x == aircraft_polar.with_references(x.files, x.area_m2, x.altitude_m, x.chord_m),
            where,
        )
    # DragCoefficients checks its own fields during construction.
