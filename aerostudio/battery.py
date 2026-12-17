"""Manufacturer discharge evidence and bounded constant-current AGM estimates."""

from dataclasses import dataclass
from math import isfinite, log


VICTRON_SOURCE = (
    "https://www.victronenergy.com/upload/documents/Datasheet-AGM-Super-Cycle-battery-EN.pdf"
)
CSPOWER_SOURCE = "https://www.cspbattery.com/uploads/CSPower-CS12-15-Durable-VRLA-AGM-Battery.pdf"
CSPOWER_TEMPERATURE_SOURCE = (
    "https://www.cspbattery.com/cspower-cs12-15-durable-vrla-agm-battery-product/"
)


@dataclass(frozen=True)
class BatteryRate:
    duration_h: float
    current_a: float
    used_for_fit: bool

    @property
    def capacity_ah(self) -> float:
        return self.duration_h * self.current_a


@dataclass(frozen=True)
class TemperaturePoint:
    temperature_c: float
    capacity_fraction: float


@dataclass(frozen=True)
class BatteryProfile:
    id: str
    name: str
    nominal_voltage_v: float
    cutoff_voltage_v: float
    rated_capacity_ah: float
    reference_temperature_c: float | None
    rates: tuple[BatteryRate, ...]
    source_url: str
    evidence_status: str
    temperature_points: tuple[TemperaturePoint, ...] = ()
    temperature_source_url: str | None = None

    @property
    def fit_rates(self) -> tuple[BatteryRate, ...]:
        """Points used to fit adjacent rate segments, sorted by current."""
        return tuple(
            sorted(
                (rate for rate in self.rates if rate.used_for_fit), key=lambda rate: rate.current_a
            )
        )

    @property
    def peukert_exponents(self) -> tuple[float, ...]:
        fit_rates = self.fit_rates
        return tuple(
            log(low.duration_h / high.duration_h) / log(high.current_a / low.current_a)
            for low, high in zip(fit_rates, fit_rates[1:])
        )


@dataclass(frozen=True)
class BatteryEstimate:
    runtime_h: float | None
    available_capacity_ah: float
    rate_factor: float
    temperature_factor: float
    warnings: tuple[str, ...]


def _victron(rated_ah: int, c10_ah: int, c5_ah: int) -> BatteryProfile:
    return BatteryProfile(
        id=f"victron_agm_{rated_ah}ah",
        name=f"Victron Super Cycle {rated_ah} Ah",
        nominal_voltage_v=12.0,
        cutoff_voltage_v=10.8,
        rated_capacity_ah=rated_ah,
        reference_temperature_c=None,
        rates=(
            BatteryRate(20.0, rated_ah / 20.0, True),
            BatteryRate(10.0, c10_ah / 10.0, False),
            BatteryRate(5.0, c5_ah / 5.0, True),
        ),
        source_url=VICTRON_SOURCE,
        evidence_status="Manufacturer rate specifications; discharge temperature data unavailable.",
    )


BATTERY_PROFILES = (
    _victron(15, 14, 13),
    _victron(25, 24, 22),
    _victron(38, 36, 34),
    BatteryProfile(
        id="cspower_cs12_15",
        name="CSPower CS12-15 15 Ah AGM",
        nominal_voltage_v=12.0,
        cutoff_voltage_v=10.8,
        rated_capacity_ah=15.0,
        reference_temperature_c=25.0,
        rates=(
            BatteryRate(20.0, 0.75, True),
            BatteryRate(10.0, 1.38, True),
            BatteryRate(8.0, 1.67, False),
            BatteryRate(5.0, 2.48, True),
        ),
        source_url=CSPOWER_SOURCE,
        evidence_status="Manufacturer rate and 10-hour temperature specifications.",
        temperature_points=(
            TemperaturePoint(-15.0, 0.65),
            TemperaturePoint(0.0, 0.85),
            TemperaturePoint(25.0, 1.0),
            TemperaturePoint(40.0, 1.02),
        ),
        temperature_source_url=CSPOWER_TEMPERATURE_SOURCE,
    ),
)

_PROFILES_BY_ID = {profile.id: profile for profile in BATTERY_PROFILES}


def battery_profile_for_catalogue_id(catalogue_id: str | None) -> BatteryProfile | None:
    return _PROFILES_BY_ID.get(catalogue_id) if catalogue_id is not None else None


def _temperature_factor(
    profile: BatteryProfile,
    temperature_c: float | None,
    warnings: list[str],
) -> float:
    if temperature_c is None:
        return 1.0
    points = profile.temperature_points
    if not points:
        warnings.append("Discharge-temperature capacity data unavailable for this battery.")
        return 1.0
    low, high = points[0].temperature_c, points[-1].temperature_c
    if not low <= temperature_c <= high:
        warnings.append(
            f"Battery temperature outside the {low:g} to {high:g} °C data range. "
            "Capacity factor limited to the nearest boundary."
        )
    bounded_temperature = min(max(temperature_c, low), high)
    for left, right in zip(points, points[1:]):
        if bounded_temperature <= right.temperature_c:
            fraction = (bounded_temperature - left.temperature_c) / (
                right.temperature_c - left.temperature_c
            )
            return left.capacity_fraction + fraction * (
                right.capacity_fraction - left.capacity_fraction
            )
    return points[-1].capacity_fraction


def evaluate_battery(
    profile: BatteryProfile,
    current_a: float,
    temperature_c: float | None = None,
) -> BatteryEstimate:
    """Estimate delivered charge and duration to the profile's DC cutoff.

    Rate and temperature corrections stop at the nearest stated boundary.
    Runtime uses the requested current including outside the fitted range.
    At zero current, available charge uses the lower-current fit boundary
    and runtime is undefined. Omitted temperature uses the baseline curve.
    """
    if not isfinite(current_a) or current_a < 0.0:
        raise ValueError("Battery current must be finite and nonnegative.")
    if temperature_c is not None and not isfinite(temperature_c):
        raise ValueError("Battery temperature must be finite.")
    warnings: list[str] = []
    fit_rates = profile.fit_rates
    low, high = fit_rates[0], fit_rates[-1]
    if current_a and not low.current_a <= current_a <= high.current_a:
        warnings.append(
            f"Battery current outside the {low.current_a:g} to {high.current_a:g} A fitted range. "
            f"Rate correction limited to the nearest boundary. Above {high.current_a:g} A, runtime may be overestimated."
        )
    bounded_current = min(max(current_a, low.current_a), high.current_a)
    left, exponent = next(
        (left, exponent)
        for left, right, exponent in zip(fit_rates, fit_rates[1:], profile.peukert_exponents)
        if bounded_current <= right.current_a
    )
    rate_capacity_ah = left.capacity_ah * (bounded_current / left.current_a) ** (1.0 - exponent)
    temperature_factor = _temperature_factor(profile, temperature_c, warnings)
    available_ah = rate_capacity_ah * temperature_factor
    return BatteryEstimate(
        runtime_h=available_ah / current_a if current_a else None,
        available_capacity_ah=available_ah,
        rate_factor=rate_capacity_ah / profile.rated_capacity_ah,
        temperature_factor=temperature_factor,
        warnings=tuple(warnings),
    )
