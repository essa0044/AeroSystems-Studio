"""Static Euler–Bernoulli cantilever benchmark. SI units; downward deflection is positive."""
from dataclasses import dataclass
from math import isfinite


G = 9.80665  # conventional standard gravity, m/s²


@dataclass(frozen=True)
class Material:
    name: str
    modulus_pa: float
    density_kg_m3: float
    conditions: str
    source: str
    url: str


MATERIALS = {
    "al5052": Material("5052 aluminium", 69.3e9, 2680,
                       "Tensile modulus and density at 20 °C, 5052 physical properties.",
                       "Austral Wright Metals",
                       "https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/"),
    "steel304": Material("304 stainless steel", 200e9, 7900,
                         "Core 304/4301 physical properties, modulus at 20 °C.",
                         "Outokumpu", "https://otke-cdn.outokumpu.com/-/media/files/products/core/"
                         "outokumpu-core-range-datasheet.pdf#page=10"),
    "pomc": Material("Sustarin C natural (POM-C)", 2.8e9, 1410,
                     "Guideline tensile modulus per ISO 527 and density per ISO 1183-1. "
                     "The supplier table does not specify a test temperature. Long-term creep is omitted.",
                     "Röchling", "https://www.roechling.com/industrial/materials/thermoplastics/"
                     "engineering-plastics/pom-c/sustarin-c-natural-718470"),
}


@dataclass(frozen=True)
class BeamResult:
    inertia_m4: float
    load_n: float
    beam_kg: float
    weight_n_m: float
    moment_nm: float
    stress_pa: float
    tip_m: float
    points: tuple[tuple[float, float], ...]
    span_depth_ratio: float
    tip_span_ratio: float


def solve(span_m, width_m, depth_m, end_kg, material: Material, self_weight=True) -> BeamResult:
    values = (span_m, width_m, depth_m, end_kg, material.modulus_pa, material.density_kg_m3)
    if not all(isfinite(x) for x in values) or min(span_m, width_m, depth_m, material.modulus_pa,
                                                   material.density_kg_m3) <= 0 or end_kg < 0:
        raise ValueError("Beam dimensions and material properties must be positive; mass must be nonnegative.")
    inertia = width_m * depth_m**3 / 12
    load = end_kg * G
    beam_kg = material.density_kg_m3 * width_m * depth_m * span_m
    distributed = beam_kg * G / span_m if self_weight else 0
    moment = load * span_m + distributed * span_m**2 / 2
    stress = moment * depth_m / (2 * inertia)
    rigidity = material.modulus_pa * inertia
    points = []
    for i in range(81):
        x = span_m * i / 80
        point_load = load * x**2 * (3 * span_m - x) / (6 * rigidity)
        uniform_load = distributed * x**2 * (6 * span_m**2 - 4 * span_m * x + x**2) / (24 * rigidity)
        points.append((x, point_load + uniform_load))
    tip = points[-1][1]
    return BeamResult(inertia, load, beam_kg, distributed, moment, stress, tip, tuple(points),
                      span_m / depth_m, tip / span_m)
