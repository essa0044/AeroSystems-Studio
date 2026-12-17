"""A whole aircraft's drag as two coefficients, CD = CD0 + K CL², for the endurance chain (roadmap 6.5).

Papers, wind-tunnel reports and glide tests state an aircraft's drag in this form, for a reference area and over the
lift coefficients and airspeeds of their data. DragCoefficients takes the place of a computed AircraftPolar in the chain
and keeps its rules: nothing is extrapolated in lift, and the flight's Reynolds number must lie within
aero.POLAR_REYNOLDS_TOLERANCE of those of the data. docs/aircraft-polars.md gives the method and its limits.
"""

from dataclasses import dataclass
from math import ceil, floor, inf, isfinite, sqrt

from . import aero_lab as aero
from .aircraft_polar import LIFT_ROUNDING, MAX_MACH, ROUNDING, Coefficients, Outside

ORIGINS = {  # how the coefficients were found, and the basis that the chain's table gives them
    "Measured in a wind tunnel": "measured",
    "Measured in flight": "measured",
    "Computed": "model",
    "Estimated": "assumed",
}
MAX_REFERENCE = 200  # characters


@dataclass(frozen=True)
class DragCoefficients:
    """It has the attributes and methods of an AircraftPolar that the chain, its exports and its card use."""

    zero_lift_cd: float  # CD0
    lift_factor: float  # K
    area_m2: float  # the reference area of every coefficient
    lift_range: tuple[float, float]
    speeds_m_s: tuple[float, float]  # true airspeeds of the data, at altitude_m
    altitude_m: float
    origin: str  # a key of ORIGINS
    reference: str  # where they are published or how they were found, in the user's words

    kind, narrow = "drag coefficients", ""

    def __post_init__(self):
        for name, value in (
            ("zero-lift drag coefficient CD0", self.zero_lift_cd),
            ("lift factor K", self.lift_factor),
        ):
            if not (isfinite(value) and 0 < value <= 1):
                raise ValueError(f"The {name} must be above 0 and at most 1, not {value:g}.")
        if not (isfinite(self.area_m2) and self.area_m2 > 0):
            raise ValueError(
                f"The reference area must be a positive finite value, not {self.area_m2:g} m²."
            )
        low, high = self.lift_range
        if not (isfinite(low) and isfinite(high) and low < high and high > 0):
            raise ValueError(
                f"The highest lift coefficient must be above 0 and above the lowest, not {high:g} with a "
                f"lowest of {low:g}."
            )
        low, high = self.speeds_m_s
        if not (isfinite(high) and 0 < low <= high):
            raise ValueError(
                f"The airspeeds of the data must be positive, the highest not below the lowest, not "
                f"{low:g} to {high:g} m/s."
            )
        if not (isfinite(self.altitude_m) and 0 <= self.altitude_m <= 11_000):
            raise ValueError(
                f"The altitude of the data must be between 0 and 11,000 m, not {self.altitude_m:,g} m."
            )
        if self.origin not in ORIGINS:
            raise ValueError(f"The basis must be one of {', '.join(ORIGINS)}, not {self.origin!r}.")
        if not (
            self.reference.strip()
            and self.reference.isprintable()
            and len(self.reference) <= MAX_REFERENCE
        ):
            raise ValueError(
                f"Enter the source of the coefficients in one line of up to {MAX_REFERENCE} characters, "
                f"such as a paper and its table."
            )

    @property
    def basis(self):
        return ORIGINS[self.origin]

    @property
    def terms(self):
        return "CD0", f"K CL², K {self.lift_factor:g} from the same source"

    @property
    def source(self):
        return f"{self.origin.lower()}: {self.reference}, reference area {self.area_m2:g} m²"

    def _covered(self, air):
        """The true airspeeds in this air whose Reynolds numbers are near enough to those of the data."""
        data = aero.atmosphere(self.altitude_m)
        scale = data.density_kg_m3 / data.viscosity_pa_s * air.viscosity_pa_s / air.density_kg_m3
        tolerance = aero.POLAR_REYNOLDS_TOLERANCE + ROUNDING
        return self.speeds_m_s[0] * scale * (1 - tolerance), self.speeds_m_s[1] * scale * (
            1 + tolerance
        )

    def coefficients(self, mass_kg, speed_m_s, air: aero.Atmosphere) -> Coefficients:
        """The lift coefficient of level flight and the drag there, or Outside: why not, and what to change."""
        low, high = self._covered(air)
        if not low <= speed_m_s <= high:
            raise Outside(
                f"At {speed_m_s:.1f} m/s the flight is outside the {_up(low):.1f} to {_down(high):.1f} m/s that the drag "
                f"coefficients cover, within {aero.POLAR_REYNOLDS_TOLERANCE:.0%} of the Reynolds numbers of their data "
                f"at {self.speeds_m_s[0]:.1f} to {self.speeds_m_s[1]:.1f} m/s and {self.altitude_m:,.0f} m. Fly inside "
                f"this range, or enter coefficients from data at this airspeed.",
                "polar low speed" if speed_m_s < low else "polar high speed",
            )
        cl = 2 * mass_kg * aero.G / (air.density_kg_m3 * speed_m_s * speed_m_s * self.area_m2)
        bottom, top = self.lift_range
        if not bottom - LIFT_ROUNDING <= cl <= top + LIFT_ROUNDING:
            above = cl > top
            raise Outside(
                f"At {speed_m_s:.1f} m/s level flight needs a lift coefficient of {cl:.3f}, "
                + (
                    f"above the {top:.3f} at which the data of the drag coefficients end. Fly faster, or enter a smaller "
                    f"mass."
                    if above
                    else f"below the {bottom:.3f} at which the data of the drag coefficients start. Fly slower, or enter a "
                    f"larger mass."
                ),
                "polar high lift" if above else "polar low lift",
            )
        induced = self.lift_factor * cl * cl
        return Coefficients(cl, self.zero_lift_cd + induced, induced, f"CD0 {self.zero_lift_cd:g}")

    def covered_speeds(self, mass_kg, altitude_m):
        """The airspeeds at which this mass in level flight finds its drag, in words."""
        air = aero.atmosphere(altitude_m)
        low, high = self._covered(air)
        weight = 2 * mass_kg * aero.G / (air.density_kg_m3 * self.area_m2)
        bottom, top = self.lift_range[0] - LIFT_ROUNDING, self.lift_range[1] + LIFT_ROUNDING
        low = _up(max(low, sqrt(weight / top)))
        high = _down(
            min(high, sqrt(weight / bottom) if bottom > 0 else inf, MAX_MACH * air.sound_speed_m_s)
        )
        return (
            f"{low:.1f} to {high:.1f} m/s"
            if low < high
            else f"{low:.1f} m/s"
            if low == high
            else "no airspeed"
        )

    def coverage(self, mass_kg, altitude_m):
        """The best glide of the coefficients, which shows a wrong entry, and the airspeeds they cover."""
        cl = min(
            max(sqrt(self.zero_lift_cd / self.lift_factor), self.lift_range[0]), self.lift_range[1]
        )
        ratio = cl / (self.zero_lift_cd + self.lift_factor * cl * cl)
        return (
            f"Their best lift-to-drag ratio is {ratio:.1f}, at a lift coefficient of {cl:.2f}. At {mass_kg:.2f} kg "
            f"and {altitude_m:,.0f} m they cover {self.covered_speeds(mass_kg, altitude_m)}."
        )

    def note(self, mass_kg, altitude_m):
        """What was entered and what it covers, for the card. It holds the user's words: show it as plain text."""
        return (
            f"Drag coefficients CD0 {self.zero_lift_cd:g} and K {self.lift_factor:g}, {self.source}. Data at lift "
            f"coefficients of {self.lift_range[0]:g} to {self.lift_range[1]:g} and {self.speeds_m_s[0]:g} to "
            f"{self.speeds_m_s[1]:g} m/s at {self.altitude_m:,.0f} m. {self.coverage(mass_kg, altitude_m)}"
        )

    def export_values(self):
        return {
            "tool": "",
            "kind": self.kind,
            "names": self.reference,
            "reference_area_m2": self.area_m2,
            "altitude_m": self.altitude_m,
            "speeds_m_s": "{:g} to {:g}".format(*self.speeds_m_s),
            "basis": self.basis,
            "cd0": self.zero_lift_cd,
            "k": self.lift_factor,
            "lift_coefficients": "{:g} to {:g}".format(*self.lift_range),
        }


def _up(speed):
    return ceil(speed * 10 - 1e-6) / 10


def _down(speed):
    return floor(speed * 10 + 1e-6) / 10
