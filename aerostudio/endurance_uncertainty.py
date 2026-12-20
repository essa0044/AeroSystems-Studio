"""Seeded uncertainty bands for the civilian electric endurance chain."""

from dataclasses import asdict, dataclass, fields, is_dataclass, replace
import hashlib
import json
from math import isfinite, log, sqrt
import re
from sys import float_info

import numpy as np

from . import aero_lab, drive_limits, endurance
from .uncertainty import EVIDENCE_HALF_WIDTHS, _ranks

VERSION = 2
SUPPORTED_VERSIONS = (1, 2)
DEFAULT_DRAWS = 256
MAX_DRAWS = 2048
MAX_SEED = 2**64 - 1
MAX_SPREAD = 3.0
OUTCOMES = {
    "endurance_min": ("Endurance", "min"),
    "range_km": ("Range", "km"),
    "pack_power_w": ("Pack power", "W"),
    "motor_temperature_c": ("Motor temperature", "°C"),
}
SECTION_RE = (99744, 199604, 299856)
SECTION_RMS = (0.268, 0.101, 0.068)
# √3 × the 1.6 % RMS error of the shaft power at equal thrust over the withheld 4,991 rpm APC run. The register
# holds it as propeller_power_rmse_percent of uiuc-apc-4991 (data/registry.json); a test ties the two.
APC_POWER_WIDTH = sqrt(3) * 0.016
NASA_CHARGE_WIDTH = sqrt(3) * 0.046
COMPUTED_SECTION_WIDTH = 0.21


class Cancelled(Exception):
    """The caller cancelled a run before it completed."""


@dataclass(frozen=True)
class Input:
    key: str
    label: str
    nominal: float
    lower: float
    upper: float
    basis: str
    unit: str


@dataclass(frozen=True)
class Band:
    p05: float | None
    p50: float | None
    p95: float | None
    driver: str | None
    correlation: float | None


@dataclass(frozen=True)
class BandResult:
    version: int
    fingerprint: str
    speed_m_s: float
    draws: int
    seed: int
    spread: float
    limits: drive_limits.DriveLimits
    accepted: int
    refused: int
    refusals: tuple[tuple[str, int], ...]
    bands: dict[str, Band]
    inputs: tuple[Input, ...]

    def to_dict(self):
        return {
            "version": self.version,
            "fingerprint": self.fingerprint,
            "speed_m_s": self.speed_m_s,
            "draws": self.draws,
            "seed": self.seed,
            "spread": self.spread,
            "limits": asdict(self.limits),
            "accepted": self.accepted,
            "refused": self.refused,
            "refusals": [list(r) for r in self.refusals],
            "bands": {key: asdict(value) for key, value in self.bands.items()},
            "inputs": [asdict(item) for item in self.inputs],
        }

    @classmethod
    def from_dict(cls, data):
        """Read a saved result, validating settings before any replay is possible."""
        if not isinstance(data, dict) or set(data) != {f.name for f in fields(cls)}:
            raise ValueError("Invalid endurance band record.")
        _settings(data["speed_m_s"], data["draws"], data["seed"], data["spread"])
        if type(data["version"]) is not int or data["version"] not in SUPPORTED_VERSIONS:
            raise ValueError("The endurance band version is unsupported.")
        if not isinstance(data["fingerprint"], str) or len(data["fingerprint"]) != 64:
            raise ValueError("Invalid endurance band fingerprint.")
        if any(c not in "0123456789abcdef" for c in data["fingerprint"]):
            raise ValueError("Invalid endurance band fingerprint.")
        for key in ("accepted", "refused"):
            if type(data[key]) is not int or not 0 <= data[key] <= data["draws"]:
                raise ValueError("Invalid endurance band counts.")
        if data["accepted"] + data["refused"] != data["draws"]:
            raise ValueError("Endurance band counts do not sum to the draws.")
        try:
            limits = drive_limits.DriveLimits(**data["limits"])
            if not isinstance(data["bands"], dict) or set(data["bands"]) != set(OUTCOMES):
                raise ValueError("Invalid endurance band outcomes.")
            bands = {key: Band(**value) for key, value in data["bands"].items()}
            for band in bands.values():
                values = (band.p05, band.p50, band.p95)
                if any(v is not None and not _finite(v) for v in values):
                    raise ValueError("Invalid endurance percentiles.")
                if any(v is None for v in values) and not all(v is None for v in values):
                    raise ValueError("Incomplete endurance percentiles.")
                if values[0] is not None and not values[0] <= values[1] <= values[2]:
                    raise ValueError("Unordered endurance percentiles.")
                if band.driver is not None and not isinstance(band.driver, str):
                    raise ValueError("Invalid endurance sensitivity.")
                if band.correlation is not None and not (
                    _finite(band.correlation) and -1 <= band.correlation <= 1
                ):
                    raise ValueError("Invalid endurance correlation.")
            inputs = tuple(Input(**item) for item in data["inputs"])
            if len(inputs) > 32 or any(
                not all(isinstance(s, str) for s in (i.key, i.label, i.basis, i.unit))
                or not all(_finite(v) for v in (i.nominal, i.lower, i.upper))
                or not i.lower <= i.nominal <= i.upper
                for i in inputs
            ):
                raise ValueError("Invalid endurance inputs.")
            refusals = tuple(tuple(item) for item in data["refusals"])
            if any(
                len(r) != 2 or not isinstance(r[0], str) or type(r[1]) is not int or r[1] < 1
                for r in refusals
            ):
                raise ValueError("Invalid endurance refusals.")
            if sum(r[1] for r in refusals) != data["refused"]:
                raise ValueError("Invalid endurance refusal count.")
        except (TypeError, KeyError) as exc:
            raise ValueError("Invalid endurance band record.") from exc
        return cls(
            **{**data, "limits": limits, "bands": bands, "inputs": inputs, "refusals": refusals}
        )


def _finite(value):
    return (
        type(value) in (int, float)
        and -float_info.max <= value <= float_info.max
        and isfinite(value)
    )


def _settings(speed, draws, seed, spread):
    if not (_finite(speed) and 0 < speed <= 100):
        raise ValueError("Airspeed must be finite and between 0 and 100 m/s.")
    if type(draws) is not int or not 1 <= draws <= MAX_DRAWS:
        raise ValueError(f"Draws must be a whole number from 1 to {MAX_DRAWS}.")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError("Seed must be an unsigned 64-bit integer.")
    if not (_finite(spread) and 0 <= spread <= MAX_SPREAD):
        raise ValueError(f"Spread must be between 0 and {MAX_SPREAD:g}.")


def _canonical(value):
    if is_dataclass(value):
        return {f.name: _canonical(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, np.ndarray):
        return {
            "shape": value.shape,
            "sha256": hashlib.sha256(value.astype("<f8").tobytes()).hexdigest(),
        }
    if isinstance(value, (tuple, list)):
        return [_canonical(item) for item in value]
    if isinstance(value, dict):
        return {k: _canonical(v) for k, v in value.items()}
    return value


def _version(version):
    if type(version) is not int or version not in SUPPORTED_VERSIONS:
        raise ValueError("The endurance band version is unsupported.")


def fingerprint(case, speed_m_s, limits=drive_limits.DriveLimits(), *, version=VERSION):
    """Hash all model inputs, excluding the wing study's unused flight controls."""
    _version(version)
    wing = replace(case.wing, speed_m_s=15, effective_alpha_deg=4, balance_lift=False)
    payload = _canonical((version, replace(case, wing=wing), float(speed_m_s), limits))
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, allow_nan=False, separators=(",", ":")).encode()
    ).hexdigest()


def assumptions(case, speed_m_s, spread=1.0, *, limits=drive_limits.DriveLimits(), version=VERSION):
    """Uniform input ranges. Fixed design choices are intentionally excluded."""
    _settings(speed_m_s, 1, 0, spread)
    _version(version)
    if not isinstance(limits, drive_limits.DriveLimits):
        raise ValueError("Invalid drive thermal settings.")
    result = []

    def add(key, label, nominal, width, basis, lower=0, upper=float("inf")):
        half = abs(nominal) * width * spread
        unit = {"parasite": "m²", "kv": "rpm/V", "i0": "A", "rm": "Ω", "motor_thermal": "K/W"}.get(
            key, "fraction"
        )
        result.append(
            Input(
                key,
                label,
                float(nominal),
                float(max(lower, nominal - half)),
                float(min(upper, nominal + half)),
                basis,
                unit,
            )
        )

    assumed = EVIDENCE_HALF_WIDTHS["assumed"]
    add("parasite", "Parasite drag area", case.parasite_drag_area_m2, assumed, "assumed")
    if case.aircraft_polar is None:
        add(
            "span",
            "Span efficiency",
            case.wing.span_efficiency,
            0.10 / case.wing.span_efficiency,
            "assumed",
            1e-12,
            1,
        )
    if case.aircraft_polar is not None:
        section_width, basis = assumed, "assumed whole-aircraft polar"
    elif case.section_polar is not None:
        section_width, basis = (
            COMPUTED_SECTION_WIDTH,
            "flow5 E387 comparison; assumed for other sections",
        )
    else:
        air = aero_lab.atmosphere(case.wing.altitude_m)
        re = air.density_kg_m3 * speed_m_s * case.wing.chord_m / air.viscosity_pa_s
        section_width = sqrt(3) * float(np.interp(log(max(re, 1)), np.log(SECTION_RE), SECTION_RMS))
        basis = "E387 equal-lift withheld RMS"
    # This input is a multiplicative model error, centred on one.
    add(
        "section",
        "Section drag" if case.aircraft_polar is None else "Aircraft profile drag",
        1,
        section_width,
        basis,
        1e-12,
    )
    prop = case.propeller or endurance.GENERIC_PROPELLER
    if isinstance(prop, endurance.GenericPropeller):
        add("ct", "Generic propeller thrust coefficient", 1, assumed, "assumed")
        add("cp", "Generic propeller power coefficient", 1, assumed, "assumed")
    else:
        add(
            "shaft",
            "Propeller shaft power at equal thrust",
            1,
            APC_POWER_WIDTH if isinstance(prop, endurance.ApcPropeller) else assumed,
            "APC equal-thrust withheld RMS"
            if isinstance(prop, endurance.ApcPropeller)
            else "assumed",
        )
    if case.motor_fit is None:
        add("kv", "Motor Kv", case.motor_kv_rpm_per_v, assumed, "assumed")
        add("i0", "Motor no-load current", case.motor_no_load_current_a, assumed, "assumed")
        add("rm", "Motor resistance", case.motor_resistance_ohm, assumed, "assumed")
        add(
            "controller",
            "Controller efficiency",
            case.controller_efficiency,
            0.05 / case.controller_efficiency,
            "assumed",
            1e-12,
            1,
        )
    profile = case.cell_profile
    if profile is not None and getattr(profile, "withheld", ()):
        errors = [w.cutoff_error_s / w.measured_cutoff_s for w in profile.withheld]
        width, basis = (
            sqrt(3 * float(np.mean(np.square(errors)))),
            "fitted cell withheld cutoff RMS",
        )
    elif profile is None:
        width, basis = NASA_CHARGE_WIDTH, "NASA RW3 withheld charge RMS; other cells miss by more"
    else:
        width, basis = assumed, "assumed; no withheld cell recording"
    add("charge", "Available cell charge", 1, width, basis, 1e-12)
    # Method 1 held this setting fixed. A combined motor/controller fit has no
    # separate motor temperature, so this resistance cannot affect its outcomes.
    if version >= 2 and case.motor_fit is None:
        add(
            "motor_thermal",
            "Motor thermal resistance",
            limits.motor_k_per_w,
            assumed,
            "assumed",
            min(1e-12, limits.motor_k_per_w),
        )
    return tuple(result)


@dataclass(frozen=True)
class _GenericDraw:
    base: endurance.GenericPropeller
    ct: float
    cp: float

    @property
    def advance_ratio_range(self):
        return self.base.advance_ratio_range

    @property
    def basis(self):
        return self.base.basis

    @property
    def label(self):
        return self.base.label

    def knots(self):
        return self.base.knots()

    def coefficients(self, j):
        ct, cp = self.base.coefficients(j)
        return ct * self.ct, cp * self.cp


def _draw_case(case, row):
    changes = {}
    if "parasite" in row:
        changes["parasite_drag_area_m2"] = row["parasite"]
    if "span" in row and case.aircraft_polar is None:
        changes["wing"] = replace(case.wing, span_efficiency=row["span"])
    for key, name in (
        ("kv", "motor_kv_rpm_per_v"),
        ("i0", "motor_no_load_current_a"),
        ("rm", "motor_resistance_ohm"),
        ("controller", "controller_efficiency"),
    ):
        if key in row:
            changes[name] = row[key]
    if "ct" in row:
        changes["propeller"] = _GenericDraw(
            case.propeller or endurance.GENERIC_PROPELLER, row["ct"], row["cp"]
        )
    return replace(case, **changes), endurance.ModelErrors(
        row["section"] - 1, row.get("shaft", 1) - 1, row["charge"] - 1
    )


def refusal_groups(refusals):
    """(one of the reasons, draws, reasons) for each group of refusal reasons that differ only in their numbers,
    most draws first. Each draw's own numbers stay in the result; this only shortens what Studio shows."""
    groups = {}
    for reason, count in refusals:
        key = re.sub(r"[-+]?\d+(?:\.\d+)?", "#", reason)
        example, draws, reasons = groups.get(key, (reason, 0, 0))
        groups[key] = (example, draws + count, reasons + 1)
    return sorted(groups.values(), key=lambda group: (-group[1], group[0]))


def _band(values, draws, inputs):
    if not values:
        return Band(None, None, None, None, None)
    a, b, c = map(float, np.quantile(values, (0.05, 0.5, 0.95)))
    best, corr = None, None
    if len(values) >= 3 and np.ptp(values) > 0:
        target = _ranks(np.asarray(values))
        target -= target.mean()
        for item, col in zip(inputs, np.asarray(draws).T):
            ranks = _ranks(col)
            ranks -= ranks.mean()
            norm = np.linalg.norm(ranks) * np.linalg.norm(target)
            if norm:
                r = float(np.clip(np.dot(target, ranks) / norm, -1, 1))
                if corr is None or abs(r) > abs(corr):
                    best, corr = item.label, r
    return Band(a, b, c, best, corr)


def run(
    case,
    speed_m_s,
    *,
    draws=DEFAULT_DRAWS,
    seed=57,
    spread=1.0,
    limits=drive_limits.DriveLimits(),
    cancelled=None,
    version=VERSION,
):
    """Run independent uniform draws. Refused draws are excluded from percentiles."""
    _settings(speed_m_s, draws, seed, spread)
    if not isinstance(limits, drive_limits.DriveLimits):
        raise ValueError("Invalid drive thermal settings.")
    inputs = assumptions(case, speed_m_s, spread, limits=limits, version=version)
    identity = fingerprint(case, speed_m_s, limits, version=version)
    rng = np.random.default_rng(seed)
    lows = np.array([i.lower for i in inputs])
    highs = np.array([i.upper for i in inputs])
    # Keep method 1's random stream for the shared inputs. Method 2 draws
    # motor thermal resistance from the subsequent part of the stream.
    if version == 2 and inputs[-1].key == "motor_thermal":
        shared = rng.uniform(lows[:-1], highs[:-1], size=(draws, len(inputs) - 1))
        thermal = rng.uniform(lows[-1], highs[-1], size=draws)
        samples = np.column_stack((shared, thermal))
    else:
        samples = rng.uniform(lows, highs, size=(draws, len(inputs)))
    values = {key: [] for key in OUTCOMES}
    accepted_rows, refusals = [], {}
    for sample in samples:
        if cancelled is not None and cancelled():
            raise Cancelled()
        row = dict(zip((i.key for i in inputs), sample))
        sampled_case, errors = _draw_case(case, row)
        try:
            chain = endurance.chain(sampled_case, speed_m_s, errors=errors)
            sampled_limits = (
                replace(limits, motor_k_per_w=row["motor_thermal"])
                if "motor_thermal" in row
                else limits
            )
            motor = drive_limits.evaluate(sampled_case, chain, sampled_limits).motor_c
        except endurance.Refused as exc:
            reason = str(exc)
            refusals[reason] = refusals.get(reason, 0) + 1
            continue
        accepted_rows.append(sample)
        for key, value in (
            ("endurance_min", chain.endurance_min),
            ("range_km", chain.range_km),
            ("pack_power_w", chain.value("Pack power")),
            ("motor_temperature_c", motor),
        ):
            if value is not None:
                values[key].append(value)
    bands = {key: _band(column, accepted_rows, inputs) for key, column in values.items()}
    return BandResult(
        version,
        identity,
        float(speed_m_s),
        draws,
        seed,
        float(spread),
        limits,
        len(accepted_rows),
        draws - len(accepted_rows),
        tuple(sorted(refusals.items())),
        bands,
        inputs,
    )


def replay(case, result, *, limits=None, cancelled=None):
    """Recompute a saved band after checking its version and input identity."""
    if not isinstance(result, BandResult):
        raise ValueError("Invalid endurance band record.")
    # Validate even records constructed directly rather than read from JSON.
    result = BandResult.from_dict(result.to_dict())
    limits = result.limits if limits is None else limits
    if fingerprint(case, result.speed_m_s, limits, version=result.version) != result.fingerprint:
        raise ValueError("The endurance band belongs to different inputs.")
    return run(
        case,
        result.speed_m_s,
        draws=result.draws,
        seed=result.seed,
        spread=result.spread,
        limits=limits,
        cancelled=cancelled,
        version=result.version,
    )
