"""Optional per-device checks on a solved endurance chain (roadmap 7.4).

The thermal resistances are illustrative assumptions, in K/W from one motor to ambient air
and one controller to bay air. They do not change the chain's power, bay heat or endurance.
"""

from dataclasses import asdict, dataclass
from math import isclose
from numbers import Real
from sys import float_info
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .endurance import Chain, EnduranceCase


@dataclass(frozen=True)
class DriveLimits:
    """An unset limit imposes no constraint. Resistances apply to one motor and one controller."""

    motor_k_per_w: float = 3.0
    controller_k_per_w: float = 4.0
    max_motor_c: float | None = None
    max_controller_c: float | None = None
    max_motor_a: float | None = None
    max_controller_a: float | None = None

    def __post_init__(self):
        def finite(x):
            return (
                isinstance(x, Real)
                and not isinstance(x, bool)
                and -float_info.max <= x <= float_info.max
            )

        for name, resistance, temperature, current in (
            ("Motor", self.motor_k_per_w, self.max_motor_c, self.max_motor_a),
            ("Controller", self.controller_k_per_w, self.max_controller_c, self.max_controller_a),
        ):
            if not finite(resistance) or resistance <= 0:
                raise ValueError(f"{name} thermal resistance must be positive and finite in K/W.")
            if temperature is not None and not finite(temperature):
                raise ValueError(f"{name} temperature limit must be finite in °C.")
            if current is not None and (not finite(current) or current < 0):
                raise ValueError(f"{name} current limit must be non-negative and finite in A.")


@dataclass(frozen=True)
class DriveCheck:
    motor_loss_w: float | None
    controller_loss_w: float | None
    motor_c: float | None
    controller_c: float | None
    motor_a: float
    controller_a: float
    violations: tuple[str, ...]
    note: str


def exceeds(actual: float, limit: float) -> bool:
    """Allow numerical round-off at a bound, independently of display precision."""
    return actual > limit and not isclose(actual, limit, rel_tol=1e-12, abs_tol=1e-12)


def evaluate(case: "EnduranceCase", chain: "Chain", limits: DriveLimits) -> DriveCheck:
    """Compare one of the identical drives with the chosen limits at constant power."""
    motor_a = chain.value("Motor current")
    controller_a = chain.peak_controller_current_a
    if case.motor_fit is None:
        # A lossless motor's two powers can differ by a rounding error.
        motor_loss = max(0.0, chain.value("Motor input power") - chain.value("Shaft power"))
        controller_loss = chain.value("Controller loss") / case.motors
        motor_c = chain.value("Ambient temperature") + limits.motor_k_per_w * motor_loss
        # The bay already receives every controller's heat. The local rise is for one device.
        controller_c = chain.peak_bay_temperature_c + limits.controller_k_per_w * controller_loss
        note = (
            "Assumed steady rise per motor above ambient and per controller above peak bay "
            "at constant losses. Controller current is peak DC input."
        )
    else:
        motor_loss = controller_loss = motor_c = controller_c = None
        note = (
            "The thrust-stand fit combines motor and controller losses. Their separate losses "
            "and temperatures are unavailable. Controller current is peak DC input."
        )

    violations = []
    for label, unit, value, limit in (
        ("Motor temperature", "°C", motor_c, limits.max_motor_c),
        ("Controller temperature", "°C", controller_c, limits.max_controller_c),
        ("Motor current", "A", motor_a, limits.max_motor_a),
        ("Peak controller DC input current", "A", controller_a, limits.max_controller_a),
    ):
        if limit is None:
            continue
        if value is None:
            violations.append(
                f"{label} unavailable from the combined thrust-stand fit (limit {limit:g} {unit})."
            )
        elif exceeds(value, limit):
            actual, bound = f"{value:.2f}", f"{limit:g}"
            if float(actual) <= float(bound):
                actual, bound = str(value), str(limit)
            violations.append(f"{label} {actual} {unit} exceeds {bound} {unit}.")
    return DriveCheck(
        motor_loss,
        controller_loss,
        motor_c,
        controller_c,
        motor_a,
        controller_a,
        tuple(violations),
        note,
    )


def columns(limits: DriveLimits, check: DriveCheck | None = None) -> dict:
    """Stable CSV fields even on a refused row. Missing numbers become empty CSV cells."""
    return {
        **asdict(limits),
        "motor_loss_w": check.motor_loss_w if check else None,
        "controller_loss_per_device_w": check.controller_loss_w if check else None,
        "motor_temperature_c": check.motor_c if check else None,
        "controller_temperature_c": check.controller_c if check else None,
        "motor_current_a": check.motor_a if check else None,
        "peak_controller_current_a": check.controller_a if check else None,
        "drive_violations": " ".join(check.violations) if check else "",
        "drive_basis": check.note if check else "",
    }
