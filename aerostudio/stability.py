"""Static margin of the synthetic airframe from a vortex-lattice model (roadmap item 4.2).

The assumed wing and horizontal tail (constants in model.py) are planar trapezoids carrying horseshoe vortices
in one lattice, so the tail sees the wing's downwash. Each panel's bound vortex lies on its quarter-chord line
and its trailing legs run aft to infinity, parallel to the x axis, in the surface's own plane. Flow tangency is
met at the panel's three-quarter-chord point. Strips are cosine spaced across the span, with each control point
at its strip's mid-angle. Where one surface lies in the plane of another's wake, it takes the upwash midway between
the trailing legs (_upwash_across). The model is linear in angle of attack, inviscid, low speed and incompressible. It
ignores the fuselage, nacelle and propeller. Stations are metres aft of the nose, on the axis of the CG.
The guide is docs/static-margin.md; `python -m aerostudio.stability` prints its tables.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import lru_cache

import numpy as np

from . import model

SPANWISE_PANELS = (
    32  # strips across each surface's whole span; even, so that a strip edge lies on the centreline
)
CHORDWISE_PANELS = 8
LOW_MARGIN = 0.05  # fraction of the wing MAC below which the Configuration workspace warns
SPACINGS = ("cosine", "uniform")
_ON_LINE = 1e-12  # squared distance (m²) or squared area (m⁴) under which a point counts as on a vortex line
_BLOCK = 256  # control points per block of the influence calculation, to bound memory


@dataclass(frozen=True)
class Surface:
    """A planar lifting surface, symmetric about the centreline, with straight leading and trailing edges.

    The leading-edge station is at the centreline, in metres aft of the nose. Sweep is of the leading edge,
    positive aft. Incidence is to the fuselage datum, nose up positive. Height is above the wing plane.
    """

    span_m: float
    root_chord_m: float
    tip_chord_m: float
    le_sweep_deg: float
    le_station_m: float
    incidence_deg: float = 0.0
    height_m: float = 0.0

    @property
    def area_m2(self) -> float:
        return (self.root_chord_m + self.tip_chord_m) * self.span_m / 2

    @property
    def aspect_ratio(self) -> float:
        return self.span_m**2 / self.area_m2

    @property
    def mac_m(self) -> float:
        """Mean aerodynamic chord of the trapezoid."""
        root, tip = self.root_chord_m, self.tip_chord_m
        return 2 / 3 * (root**2 + root * tip + tip**2) / (root + tip)

    @property
    def mac_le_station_m(self) -> float:
        """Station of the MAC's leading edge, which lies (b/6)(c_r + 2 c_t)/(c_r + c_t) from the centreline."""
        root, tip = self.root_chord_m, self.tip_chord_m
        offset = self.span_m / 6 * (root + 2 * tip) / (root + tip)
        return self.le_station_m + offset * math.tan(math.radians(self.le_sweep_deg))


@dataclass(frozen=True)
class Aerodynamics:
    """Linear lattice results. Coefficients use the first surface's area and MAC as reference."""

    lift_slope_per_rad: float  # dC_L/dα of the whole configuration
    neutral_point_m: float  # station about which dC_m/dα is zero
    surface_lift_slopes_per_rad: tuple[
        float, ...
    ]  # each surface's dC_L/dα on its own area, among the others
    zero_alpha_lift: float  # C_L with the datum at zero angle of attack, from the incidences
    neutral_point_moment: (
        float  # C_m about the neutral point, nose up positive; the same at every angle
    )
    reference_area_m2: float
    reference_chord_m: float
    panels: int

    def moment_slope_per_rad(self, station_m: float) -> float:
        """dC_m/dα about a station, nose up positive; negative (stable) for a station ahead of the neutral point."""
        return (
            -self.lift_slope_per_rad * (self.neutral_point_m - station_m) / self.reference_chord_m
        )


@dataclass(frozen=True)
class TailVolumeEstimate:
    """The classical x_ac,w + η V_H (a_t / a_w)(1 − dε/dα) c̄, from the lattice's own slopes and downwash."""

    wing_lift_slope_per_rad: float  # wing alone
    tail_lift_slope_per_rad: float  # tail alone, on its own area
    downwash_gradient: float
    wing_ac_m: float
    tail_ac_m: float
    tail_volume: float  # V_H = S_t (x_ac,t − x_ac,w) / (S c̄)
    neutral_point_m: float


def _lattice(surface: Surface, spanwise: int, chordwise: int, spacing: str):
    """Bound-vortex ends, control points, strip widths and panel areas of one surface, panel by panel."""
    if spanwise < 2 or spanwise % 2 or chordwise < 1:
        raise ValueError(
            "A lattice needs an even number of spanwise strips and at least one chordwise panel."
        )
    if spacing not in SPACINGS:
        raise ValueError(f"Unknown spanwise spacing: {spacing}")
    half = surface.span_m / 2
    if spacing == "cosine":
        angles = np.pi * np.arange(spanwise + 1) / spanwise
        edges = -half * np.cos(angles)
        middles = -half * np.cos((angles[:-1] + angles[1:]) / 2)
    else:
        edges = np.linspace(-half, half, spanwise + 1)
        middles = (edges[:-1] + edges[1:]) / 2
    edges[spanwise // 2] = 0.0
    tan_sweep = math.tan(math.radians(surface.le_sweep_deg))

    def chord(y):
        return (
            surface.root_chord_m + (surface.tip_chord_m - surface.root_chord_m) * np.abs(y) / half
        )

    def points(y, fractions):
        x = surface.le_station_m + np.abs(y)[:, None] * tan_sweep + chord(y)[:, None] * fractions
        return np.stack(np.broadcast_arrays(x, y[:, None], surface.height_m), axis=-1).reshape(
            -1, 3
        )

    panels = np.arange(chordwise)
    quarter, three_quarter = (panels + 0.25) / chordwise, (panels + 0.75) / chordwise
    widths = np.diff(edges)
    areas = widths * chord((edges[:-1] + edges[1:]) / 2) / chordwise
    return (
        points(edges[:-1], quarter),
        points(edges[1:], quarter),
        points(middles, three_quarter),
        np.repeat(widths, chordwise),
        np.repeat(areas, chordwise),
    )


def _trailing(r, length):
    """Upwash from a unit vortex running from the origin of r to +x infinity (Biot–Savart, semi-infinite)."""
    across = r[..., 1] ** 2 + r[..., 2] ** 2
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(
            across > _ON_LINE, r[..., 1] * (1 + r[..., 0] / length) / (4 * np.pi * across), 0.0
        )


def _upwash(points, starts, ends):
    """Upward velocity at each point (rows) from each unit horseshoe vortex (columns).

    Each horseshoe comes in from +x infinity to its start, is bound from start to end and leaves from its end.
    """
    blocks = []
    for first in range(0, len(points), _BLOCK):
        p = points[first : first + _BLOCK, None, :]
        r1, r2 = p - starts[None], p - ends[None]
        n1, n2 = (
            np.sqrt(np.einsum("ijk,ijk->ij", r1, r1)),
            np.sqrt(np.einsum("ijk,ijk->ij", r2, r2)),
        )
        cross = np.cross(r1, r2)
        cross2 = np.einsum("ijk,ijk->ij", cross, cross)
        with np.errstate(divide="ignore", invalid="ignore"):
            along = np.einsum("jk,ijk->ij", ends - starts, r1 / n1[..., None] - r2 / n2[..., None])
            bound = np.where(cross2 > _ON_LINE, along * cross[..., 2] / (4 * np.pi * cross2), 0.0)
        blocks.append(bound + _trailing(r2, n2) - _trailing(r1, n1))
    return np.concatenate(blocks)


def _upwash_across(points, lattice):
    """Upwash at another surface's control points from a lattice's unit horseshoe vortices.

    In the plane of those vortices the upwash of a trailing leg grows without limit towards the leg, so the sum over
    the legs means nothing at a point that happens to lie near one. It stands for the smooth wake only at the
    lattice's own control stations, midway between the legs. There, the upwash is taken at the two stations beside each
    point and interpolated. Beyond the lattice's tips there is nothing to interpolate, so a tail in the wing's plane
    must be no wider than the wing. Keep any other at least one strip width above or below it.
    """
    starts, ends, controls, _, _ = lattice
    if points[0, 2] != starts[0, 2]:
        return _upwash(points, starts, ends)
    stations, y = np.unique(controls[:, 1]), points[:, 1]
    right = np.searchsorted(stations, y).clip(1, len(stations) - 1)
    left, right = stations[right - 1], stations[right]
    share = (y - left) / (right - left)
    beyond = (share < 0) | (share > 1)  # past the outermost station there is nothing to interpolate
    left, share = np.where(beyond, y, left), np.where(beyond, 0.0, share)[:, None]

    def at(station):
        return _upwash(np.column_stack((points[:, 0], station, points[:, 2])), starts, ends)

    return (1 - share) * at(left) + share * at(right)


def solve(
    surfaces,
    *,
    spanwise: int = SPANWISE_PANELS,
    chordwise: int = CHORDWISE_PANELS,
    spacing: str = "cosine",
) -> Aerodynamics:
    """Solve one lattice of all the surfaces; the first is the reference for coefficients."""
    return _solve(tuple(surfaces), spanwise, chordwise, spacing)


@lru_cache(maxsize=32)
def _solve(surfaces, spanwise, chordwise, spacing):
    lattices = [_lattice(surface, spanwise, chordwise, spacing) for surface in surfaces]
    starts, ends, _, widths, _ = (np.concatenate(part) for part in zip(*lattices))
    owner = np.repeat(np.arange(len(surfaces)), [len(lattice[3]) for lattice in lattices])
    incidence = np.radians([surface.incidence_deg for surface in surfaces])[owner]
    upwash = np.block(
        [
            [_upwash(on[2], *of[:2]) if on is of else _upwash_across(on[2], of) for of in lattices]
            for on in lattices
        ]
    )
    # Flow tangency with a unit freestream: induced upwash + (α + incidence) = 0 at every control point.
    # Column 0 is the response to one radian of angle of attack; column 1 to the incidences at zero angle.
    gamma = np.linalg.solve(upwash, -np.column_stack((np.ones(len(owner)), incidence)))
    lift = gamma * widths[:, None]  # Kutta–Joukowski, ρ V Γ Δy at ρ = V = 1, so C_L = 2 Σ Γ Δy / S
    stations = (starts[:, 0] + ends[:, 0]) / 2
    reference = surfaces[0]
    area, chord = reference.area_m2, reference.mac_m
    neutral = float(lift[:, 0] @ stations / lift[:, 0].sum())
    return Aerodynamics(
        lift_slope_per_rad=float(2 * lift[:, 0].sum() / area),
        neutral_point_m=neutral,
        surface_lift_slopes_per_rad=tuple(
            float(2 * lift[owner == index, 0].sum() / surface.area_m2)
            for index, surface in enumerate(surfaces)
        ),
        zero_alpha_lift=float(2 * lift[:, 1].sum() / area),
        neutral_point_moment=float(2 * lift[:, 1] @ (neutral - stations) / (area * chord)),
        reference_area_m2=area,
        reference_chord_m=chord,
        panels=len(owner),
    )


def downwash_gradient(
    wing: Surface,
    tail: Surface,
    *,
    spanwise: int = SPANWISE_PANELS,
    chordwise: int = CHORDWISE_PANELS,
    spacing: str = "cosine",
) -> float:
    """dε/dα at the tail: the wing-alone lattice's downwash angle per radian, averaged over the tail panels by area."""
    lattice = starts, ends, controls, _, _ = _lattice(wing, spanwise, chordwise, spacing)
    gamma = np.linalg.solve(_upwash(controls, starts, ends), -np.ones(len(controls)))
    _, _, points, _, areas = _lattice(tail, spanwise, chordwise, spacing)
    return float(-(_upwash_across(points, lattice) @ gamma) @ areas / areas.sum())


def tail_volume_estimate(
    wing: Surface, tail: Surface, *, efficiency: float = 1.0, **lattice
) -> TailVolumeEstimate:
    """Neutral point from the tail-volume formula, with slopes, centres and downwash from isolated lattices."""
    alone_wing, alone_tail = solve([wing], **lattice), solve([tail], **lattice)
    downwash = downwash_gradient(wing, tail, **lattice)
    volume = (
        tail.area_m2
        * (alone_tail.neutral_point_m - alone_wing.neutral_point_m)
        / (wing.area_m2 * wing.mac_m)
    )
    neutral = (
        alone_wing.neutral_point_m
        + efficiency
        * volume
        * (alone_tail.lift_slope_per_rad / alone_wing.lift_slope_per_rad)
        * (1 - downwash)
        * wing.mac_m
    )
    return TailVolumeEstimate(
        alone_wing.lift_slope_per_rad,
        alone_tail.lift_slope_per_rad,
        downwash,
        alone_wing.neutral_point_m,
        alone_tail.neutral_point_m,
        volume,
        neutral,
    )


def helmbold_lift_slope(aspect_ratio: float) -> float:
    """Helmbold's lift-curve slope per radian for a thin unswept wing with a section slope of 2π."""
    return 2 * math.pi * aspect_ratio / (2 + math.sqrt(aspect_ratio**2 + 4))


def airframe_wing() -> Surface:
    """The synthetic airframe's assumed wing (model.py)."""
    return Surface(
        model.WING_SPAN_M,
        model.WING_ROOT_CHORD_M,
        model.WING_TIP_CHORD_M,
        model.WING_LE_SWEEP_DEG,
        model.WING_LE_STATION_M,
        model.WING_INCIDENCE_DEG,
    )


def airframe_tail() -> Surface:
    """The synthetic airframe's assumed horizontal tail (model.py)."""
    return Surface(
        model.HTAIL_SPAN_M,
        model.HTAIL_ROOT_CHORD_M,
        model.HTAIL_TIP_CHORD_M,
        model.HTAIL_LE_SWEEP_DEG,
        model.HTAIL_LE_STATION_M,
        model.HTAIL_INCIDENCE_DEG,
        model.HTAIL_HEIGHT_M,
    )


def airframe() -> Aerodynamics:
    """The synthetic airframe's wing and tail in one lattice, solved once and then cached."""
    return solve((airframe_wing(), airframe_tail()))


def static_margin(cg_m: float, neutral_point_m: float | None = None) -> float:
    """SM = (x_np − x_cg) / c̄, a fraction of the wing MAC; positive when the CG is ahead of the neutral point.

    x_np is the lattice's neutral point unless one is given, such as one imported from AVL or VSPAERO (roadmap 4.3).
    """
    result = airframe()
    neutral = result.neutral_point_m if neutral_point_m is None else neutral_point_m
    return (neutral - cg_m) / result.reference_chord_m


def margin_status(margin: float) -> str:
    """ "unstable" below zero, "low" below LOW_MARGIN and "stable" otherwise."""
    if margin < 0 and not math.isclose(margin, 0.0, abs_tol=1e-12):
        return "unstable"
    return "low" if margin < LOW_MARGIN else "stable"


# Validation cases quoted in docs/static-margin.md. Bertin and Cummings, Aerodynamics for Engineers, work a lattice
# for an untapered wing of aspect ratio 5 and 45° sweep, with four uniform strips a side and one chordwise panel:
# C_L alpha = 0.0601 per degree.
RECTANGLE = Surface(8.0, 1.0, 1.0, 0.0, 0.0)
TAPERED = Surface(8.0, 2 / 1.4, 0.8 / 1.4, 0.0, 0.0)  # aspect ratio 8, taper ratio 0.4
BERTIN_WING = Surface(5.0, 1.0, 1.0, 45.0, 0.0)
BERTIN_SLOPE_PER_RAD = 3.443
VALIDATION_LATTICES = ((8, 2), (16, 4), (32, 8), (64, 16))


def geometry_table() -> str:
    """The assumed wing and tail as a Markdown table."""
    wing, tail = airframe_wing(), airframe_tail()
    rows = (
        ("Span (m)", lambda s: f"{s.span_m:.2f}"),
        ("Root chord (m)", lambda s: f"{s.root_chord_m:.2f}"),
        ("Tip chord (m)", lambda s: f"{s.tip_chord_m:.2f}"),
        ("Leading-edge sweep (°)", lambda s: f"{s.le_sweep_deg:.1f}"),
        ("Root leading-edge station (m aft of the nose)", lambda s: f"{s.le_station_m:.2f}"),
        ("Incidence to the datum (°)", lambda s: f"{s.incidence_deg:+.1f}"),
        ("Height above the wing plane (m)", lambda s: f"{s.height_m:.2f}"),
        ("Area (m²)", lambda s: f"{s.area_m2:.2f}"),
        ("Aspect ratio", lambda s: f"{s.aspect_ratio:.2f}"),
        ("Mean aerodynamic chord (m)", lambda s: f"{s.mac_m:.3f}"),
        ("MAC leading-edge station (m)", lambda s: f"{s.mac_le_station_m:.3f}"),
    )
    lines = ["| Assumed value | Wing | Horizontal tail |", "| --- | ---: | ---: |"]
    lines += [f"| {name} | {cell(wing)} | {cell(tail)} |" for name, cell in rows]
    return "\n".join(lines)


def validation_report() -> str:
    """The guide's validation tables as Markdown, computed by this module."""
    helmbold = helmbold_lift_slope(8.0)
    rectangle, tapered = solve([RECTANGLE]), solve([TAPERED])
    bertin = solve([BERTIN_WING], spanwise=8, chordwise=1, spacing="uniform").lift_slope_per_rad
    lines = ["| Check | Lattice | Reference | Difference |", "| --- | ---: | ---: | ---: |"]
    for name, result in (
        ("Rectangular wing, aspect ratio 8", rectangle),
        ("Tapered wing, aspect ratio 8, taper ratio 0.4", tapered),
    ):
        lines.append(
            f"| {name}: lift-curve slope | {result.lift_slope_per_rad:.3f} /rad | {helmbold:.3f} /rad, "
            f"Helmbold | {100 * (result.lift_slope_per_rad / helmbold - 1):+.1f} % |"
        )
    lines += [
        f"| Rectangular wing, aspect ratio 8: aerodynamic centre | {100 * rectangle.neutral_point_m:.2f} % "
        f"chord | 25.00 % chord | {100 * rectangle.neutral_point_m - 25:+.2f} % chord |",
        f"| Bertin and Cummings' swept wing, 8 × 1 uniform panels: lift-curve slope | {bertin:.3f} /rad | "
        f"{BERTIN_SLOPE_PER_RAD:.3f} /rad, published lattice | {100 * (bertin / BERTIN_SLOPE_PER_RAD - 1):+.2f} % |",
        "",
        "| Panels per surface (spanwise × chordwise) | Rectangle: lift-curve slope (/rad) | "
        "Rectangle: aerodynamic centre (% chord) | Airframe: neutral point (m) |",
        "| --- | ---: | ---: | ---: |",
    ]
    surfaces = (airframe_wing(), airframe_tail())
    for spanwise, chordwise in VALIDATION_LATTICES:
        wing = solve([RECTANGLE], spanwise=spanwise, chordwise=chordwise)
        neutral = solve(surfaces, spanwise=spanwise, chordwise=chordwise).neutral_point_m
        default = (
            " (default)" if (spanwise, chordwise) == (SPANWISE_PANELS, CHORDWISE_PANELS) else ""
        )
        lines.append(
            f"| {spanwise} × {chordwise}{default} | {wing.lift_slope_per_rad:.4f} | "
            f"{100 * wing.neutral_point_m:.3f} | {neutral:.4f} |"
        )
    lines += [
        "",
        "| Leading-edge sweep of the rectangle (°) | Aerodynamic centre (m aft of the root leading edge) | "
        "Quarter chord of the MAC (m) |",
        "| --- | ---: | ---: |",
    ]
    for sweep in (0, 15, 30):
        wing = replace(RECTANGLE, le_sweep_deg=sweep)
        lines.append(
            f"| {sweep} | {solve([wing]).neutral_point_m:.3f} | {wing.mac_le_station_m + wing.mac_m / 4:.3f} |"
        )
    estimate, lattice, mac = tail_volume_estimate(*surfaces), airframe(), surfaces[0].mac_m
    lines += [
        "",
        "| Synthetic airframe | Value |",
        "| --- | ---: |",
        f"| Wing alone: lift-curve slope a_w (/rad) | {estimate.wing_lift_slope_per_rad:.3f} |",
        f"| Tail alone, on its own area: lift-curve slope a_t (/rad) | {estimate.tail_lift_slope_per_rad:.3f} |",
        f"| Downwash gradient at the tail, dε/dα | {estimate.downwash_gradient:.3f} |",
        f"| Wing aerodynamic centre x_ac,w (m) | {estimate.wing_ac_m:.3f} |",
        f"| Tail aerodynamic centre x_ac,t (m) | {estimate.tail_ac_m:.3f} |",
        f"| Tail volume V_H = S_t (x_ac,t − x_ac,w) / (S c̄) | {estimate.tail_volume:.3f} |",
        f"| Neutral point, tail-volume estimate with η = 1 (m) | {estimate.neutral_point_m:.3f} |",
        f"| Same estimate with the wing-and-tail slope in place of a_w (m) | {
            estimate.wing_ac_m
            + (estimate.neutral_point_m - estimate.wing_ac_m)
            * estimate.wing_lift_slope_per_rad
            / lattice.lift_slope_per_rad:.3f} |",
        f"| Neutral point, wing and tail in one lattice (m) | {lattice.neutral_point_m:.3f} |",
        f"| Lattice minus estimate (% MAC) | {100 * (lattice.neutral_point_m - estimate.neutral_point_m) / mac:+.1f} |",
        f"| Wing and tail: lift-curve slope on the wing area (/rad) | {lattice.lift_slope_per_rad:.3f} |",
        "",
        "| Loading | CG (m aft of the nose) | Static margin (% MAC) |",
        "| --- | ---: | ---: |",
    ]
    for name, cg in (
        ("Forward CG limit", model.CG_FORWARD_LIMIT_M),
        ("Empty airframe", model.AIRFRAME_CG_M),
        ("Aft CG limit", model.CG_AFT_LIMIT_M),
    ):
        lines.append(f"| {name} | {cg:.2f} | {100 * static_margin(cg):.1f} |")
    return "\n".join(lines)


if __name__ == "__main__":
    print(geometry_table(), validation_report(), sep="\n\n")
