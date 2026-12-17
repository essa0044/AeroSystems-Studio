"""A two-conductor DC feeder with a constant-power regulated load."""

from dataclasses import dataclass
from math import isfinite, sqrt


# International Annealed Copper Standard at 20 °C, in ohm mm²/m, with no temperature correction.
# NBS Circular 31, Copper Wire Tables. See docs/dc-feeder.md.
COPPER_RESISTIVITY = 1 / 58
RESISTIVITY_TEMPERATURE_C = 20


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
        raise ValueError(
            "Voltages and area must be positive. Demand and route length must be nonnegative."
        )
    if not 0 < case.efficiency <= 1 or not 0 < case.allowed_drop_fraction < 0.5:
        raise ValueError(
            "Use an efficiency above 0 and up to 100%, and a drop budget between 0 and 50%."
        )

    length_factor = 2 * case.one_way_m * COPPER_RESISTIVITY
    resistance = length_factor / case.area_mm2
    input_w = case.load_w / case.efficiency
    discriminant = case.source_v**2 - 4 * resistance * input_w
    allowed_v = case.source_v * case.allowed_drop_fraction
    minimum_area = length_factor * input_w / (allowed_v * (case.source_v - allowed_v))
    if discriminant < 0:
        # No operating point once R > V²/(4P), that is A < 8ρLP/V². At that limit the input is V/2.
        raise ValueError(
            "The feeder cannot supply this constant-power load: its "
            f"{resistance:.4g} Ω loop exceeds V²/(4P) = {case.source_v**2 / (4 * input_w):.4g} Ω, "
            "so no operating point exists. An operating point needs at least "
            f"{4 * length_factor * input_w / case.source_v**2:.4g} mm² per conductor, where the converter "
            f"input falls to V/2 = {case.source_v / 2:.4g} V. The {100 * case.allowed_drop_fraction:g}% "
            f"drop budget needs at least {minimum_area:.4g} mm² per conductor."
        )
    # Rationalized low-current root also handles an ideal zero-length feeder.
    amps = 2 * input_w / (case.source_v + sqrt(discriminant))
    return FeederResult(
        resistance,
        amps,
        case.load_w / case.rail_v,
        case.source_v - amps * resistance,
        amps * case.source_v,
        amps**2 * resistance,
        input_w - case.load_w,
        minimum_area,
    )


def export_rows(
    case: Feeder,
    result: FeederResult,
    circuit: str,
    source_id: str | None = None,
    load_id: str | None = None,
) -> list[tuple[str, object]]:
    """CSV rows for one solved branch: identifiers, inputs, assumptions and results.

    Each quantity name ends in its unit, as in the other CSV exports. Fractions are 0 to 1.
    """
    rows = [("quantity", "value"), ("circuit", circuit)]
    rows += [
        (name, value)
        for name, value in (("source_id", source_id), ("load_id", load_id))
        if value is not None
    ]
    return rows + [
        ("source_v", case.source_v),
        ("rail_v", case.rail_v),
        ("load_w", case.load_w),
        ("efficiency_fraction", case.efficiency),
        ("one_way_m", case.one_way_m),
        ("area_mm2", case.area_mm2),
        ("allowed_drop_fraction", case.allowed_drop_fraction),
        ("loop_length_rule", "2 x one_way_m: supply and return conductors"),
        ("loop_length_m", 2 * case.one_way_m),
        ("copper_resistivity_ohm_mm2_per_m", COPPER_RESISTIVITY),
        ("resistivity_temperature_c", RESISTIVITY_TEMPERATURE_C),
        ("temperature_correction", "none"),
        ("loop_ohm", result.loop_ohm),
        ("source_a", result.source_a),
        ("load_a", result.load_a),
        ("converter_input_v", result.converter_input_v),
        ("source_w", result.source_w),
        ("wire_loss_w", result.wire_loss_w),
        ("converter_loss_w", result.converter_loss_w),
        ("minimum_area_mm2", result.minimum_area_mm2),
    ]
