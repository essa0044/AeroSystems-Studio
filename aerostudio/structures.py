"""Static Euler–Bernoulli cantilever benchmark. SI units; downward deflection is positive."""

from dataclasses import dataclass
from math import inf, isfinite, sqrt


G = 9.80665  # conventional standard gravity, m/s²
# Review finding ENG-STR-1. The lab flags yield and lateral-torsional buckling margins below the conventional
# aircraft factor of safety, 1.5, as teaching cues.
SAFETY_THRESHOLD = 1.5
# Timoshenko and Gere, Theory of Elastic Stability, lateral buckling of a narrow rectangular cantilever loaded
# at the centroid: an end load alone buckles it at 4.013 sqrt(E Iy G J) / L², and a uniform load alone when its
# total reaches 12.85 sqrt(E Iy G J) / L².
LTB_END_LOAD = 4.013
LTB_UNIFORM_LOAD = 12.85


@dataclass(frozen=True)
class Material:
    name: str
    modulus_pa: float
    density_kg_m3: float
    conditions: str
    source: str
    url: str
    yield_pa: float  # 0.2% proof or yield stress used for the safety factor
    shear_modulus_pa: float  # for the torsional stiffness in the lateral-torsional buckling check
    strength: str  # basis of yield_pa and shear_modulus_pa
    strength_source: str
    strength_url: str


POM_POISSON = (
    0.35  # assumed: Röchling lists none. Buckling scales with sqrt(G), so ±0.05 moves it under 2%.
)

MATERIALS = {
    "al5052": Material(
        "5052-H32 aluminium",
        69.3e9,
        2680,
        "Tensile modulus and density at 20 °C, 5052 physical properties.",
        "Austral Wright Metals",
        "https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/",
        160e6,
        25.9e9,
        "H32 temper: specified minimum 0.2% proof stress under AS/NZS 1734, which the source gives "
        "for information only. Torsion modulus at 20 °C.",
        "Austral Wright Metals",
        "https://www.australwright.com.au/products/aluminium/aluminium-data-sheet/",
    ),
    "steel304": Material(
        "304 stainless steel",
        200e9,
        7900,
        "Core 304/4301 physical properties, modulus at 20 °C.",
        "Outokumpu",
        "https://otke-cdn.outokumpu.com/-/media/files/products/core/"
        "outokumpu-core-range-datasheet.pdf#page=10",
        205e6,
        77e9,
        "Specification minimum 0.2% proof stress for flat products under AS 1449 and ASTM A240; "
        "typical values are 240–260 MPa. Typical annealed shear modulus at 20 °C.",
        "Austral Wright Metals",
        "https://www.australwright.com.au/technical-data/alloys/stainless-steel/304-stainless-steel",
    ),
    "pomc": Material(
        "Sustarin C natural (POM-C)",
        2.8e9,
        1410,
        "Guideline tensile modulus per ISO 527 and density per ISO 1183-1. "
        "The supplier table does not specify a test temperature. Long-term creep is omitted.",
        "Röchling",
        "https://www.roechling.com/industrial/materials/thermoplastics/"
        "engineering-plastics/pom-c/sustarin-c-natural-718470",
        67e6,
        2.8e9 / (2 * (1 + POM_POISSON)),
        "Guideline yield stress per DIN EN ISO 527 from the Sustarin C orange sheet, which lists the "
        "natural grade's modulus and density; the natural grade's own sheet was not available. A "
        "short-term value: sustained load makes POM-C creep. Shear modulus from E / (2(1 + ν)) with an "
        "assumed Poisson's ratio of 0.35.",
        "Röchling",
        "https://www.roechling.com/fileadmin/assets/Technical%20Data%"
        "20Sheet%20Sustarin%C2%AE%20C%20orange%20591422%20ES.pdf",
    ),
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
    safety_factor: float  # yield stress over root stress, infinite without load
    buckling_end_load_n: (
        float  # tip load that alone buckles the beam sideways, infinite unless depth > width
    )
    buckling_weight_n: float  # total uniform load that alone buckles it
    buckling_utilisation: float  # P / P_cr + W / W_cr, a linear interaction of the two loads


def solve(span_m, width_m, depth_m, end_kg, material: Material, self_weight=True) -> BeamResult:
    values = (
        span_m,
        width_m,
        depth_m,
        end_kg,
        material.modulus_pa,
        material.density_kg_m3,
        material.yield_pa,
        material.shear_modulus_pa,
    )
    if (
        not all(isfinite(x) for x in values)
        or min(span_m, width_m, depth_m, *values[4:]) <= 0
        or end_kg < 0
    ):
        raise ValueError(
            "Beam dimensions and material properties must be positive; mass must be nonnegative."
        )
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
        uniform_load = (
            distributed * x**2 * (6 * span_m**2 - 4 * span_m * x + x**2) / (24 * rigidity)
        )
        points.append((x, point_load + uniform_load))
    tip = points[-1][1]
    if (
        depth_m > width_m
    ):  # only a section deeper than it is wide buckles sideways under a vertical load
        ratio = width_m / depth_m
        lateral = depth_m * width_m**3 / 12
        torsion = (
            depth_m * width_m**3 * (1 / 3 - 0.21 * ratio * (1 - ratio**4 / 12))
        )  # Roark, solid rectangle
        stiffness = (
            sqrt(material.modulus_pa * lateral * material.shear_modulus_pa * torsion) / span_m**2
        )
        end_cr, weight_cr = LTB_END_LOAD * stiffness, LTB_UNIFORM_LOAD * stiffness
        utilisation = load / end_cr + distributed * span_m / weight_cr
    else:
        end_cr = weight_cr = inf
        utilisation = 0.0
    return BeamResult(
        inertia,
        load,
        beam_kg,
        distributed,
        moment,
        stress,
        tip,
        tuple(points),
        span_m / depth_m,
        tip / span_m,
        material.yield_pa / stress if stress > 0 else inf,
        end_cr,
        weight_cr,
        utilisation,
    )
