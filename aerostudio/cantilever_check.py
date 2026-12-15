"""Measured static tip-load comparison with a three-ply poplar cantilever."""

import csv
from dataclasses import dataclass
from pathlib import Path

from . import structures

DATA = Path(__file__).with_name("data") / "poplar" / "measurements.csv"


@dataclass(frozen=True)
class Result:
    predicted_mm: float
    measured_mm: float
    error_percent: float


def equivalent_modulus_pa():
    """Equivalent EI of the P-oriented laminate, using published assumed properties."""
    core, glue, outer = 1.15, 1.20, 2.00  # distance from mid-plane, mm
    e_mpa = (
        9600 * core**3 + 1000 * (glue**3 - core**3) + 420 * (outer**3 - glue**3)
    ) / outer**3
    return e_mpa * 1e6


def held_out_check(path=DATA):
    """Predict P-orientation run 2 from geometry and literature stiffness, not run 1."""
    with Path(path).open(encoding="utf-8-sig", newline="") as handle:
        row = next(
            (
                r
                for r in csv.DictReader(handle)
                if r["run"] == "2" and r["orientation"] == "P"
            ),
            None,
        )
    if row is None:
        raise ValueError("The poplar dataset has no P-oriented run 2.")
    modulus = equivalent_modulus_pa()
    # Strength and shear modulus are placeholders required by solve; only tip deflection is used.
    material = structures.Material(
        name="Poplar P equivalent",
        modulus_pa=modulus,
        density_kg_m3=410,
        conditions="Three-ply P-oriented rectangular specimen, static end loading",
        source="Žiga and Kačmarčik (2023)",
        url="https://doi.org/10.5552/drvind.2023.0053",
        yield_pa=1e6,
        shear_modulus_pa=1e9,
        strength="Unused in this deflection comparison",
        strength_source="",
        strength_url="",
    )
    beam = structures.solve(
        float(row["span_mm"]) / 1000,
        float(row["width_mm"]) / 1000,
        float(row["depth_mm"]) / 1000,
        float(row["load_n"]) / structures.G,
        material,
        self_weight=False,
    )
    predicted, measured = beam.tip_m * 1000, float(row["measured_tip_mm"])
    return Result(predicted, measured, 100 * (predicted / measured - 1))


if __name__ == "__main__":
    print(held_out_check())
