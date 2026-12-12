"""A two-conductor DC feeder with a constant-power regulated load."""
from dataclasses import dataclass
from math import isfinite, sqrt


# International Annealed Copper Standard at 20 °C, in ohm mm²/m.
# NBS Circular 31, Copper Wire Tables. See docs/dc-feeder.md.
COPPER_RESISTIVITY = 1 / 58


@dataclass(frozen=True)
class Feeder:
    source_v: float
    rail_v: float
    load_w: float
    efficiency: float
    one_way_m: float
    area_mm2: float
    allowed_drop_fraction: float


@dataclass(frozen=True)
class FeederResult:
    loop_ohm: float
    source_a: float
    load_a: float
    converter_input_v: float
    source_w: float
    wire_loss_w: float
    converter_loss_w: float
    minimum_area_mm2: float


def calculate_feeder(case: Feeder) -> FeederResult:
    """Solve the high-voltage operating point of P_in = I (V_source − I R_loop)."""
    for name, value in vars(case).items():
        if not isfinite(value):
            raise ValueError(f"{name} must be finite.")
    if min(case.source_v, case.rail_v, case.area_mm2) <= 0 or min(case.load_w, case.one_way_m) < 0:
        raise ValueError("Voltages and area must be positive. Demand and route length must be nonnegative.")
    if not 0 < case.efficiency <= 1 or not 0 < case.allowed_drop_fraction < 0.5:
        raise ValueError("Use an efficiency above 0 and up to 100%, and a drop budget between 0 and 50%.")

    length_factor = 2 * case.one_way_m * COPPER_RESISTIVITY
    resistance = length_factor / case.area_mm2
    input_w = case.load_w / case.efficiency
    discriminant = case.source_v ** 2 - 4 * resistance * input_w
    allowed_v = case.source_v * case.allowed_drop_fraction
    minimum_area = length_factor * input_w / (allowed_v * (case.source_v - allowed_v))
    if discriminant < 0:
        raise ValueError(f"The feeder cannot supply this constant-power load. "
                         f"The drop budget requires at least {minimum_area:.4g} mm² per conductor.")
    # Rationalized low-current root also handles an ideal zero-length feeder.
    amps = 2 * input_w / (case.source_v + sqrt(discriminant))
    return FeederResult(resistance, amps, case.load_w / case.rail_v, case.source_v - amps * resistance,
                        amps * case.source_v, amps ** 2 * resistance, input_w - case.load_w, minimum_area)
