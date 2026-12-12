"""Low-speed E387 wing study with measured section polars and an ISA atmosphere."""

from bisect import bisect_left
from dataclasses import dataclass
from functools import lru_cache
from math import degrees, exp, isfinite, log, pi, sqrt

import numpy as np
from pathlib import Path
import re


G = 9.80665
R_AIR = 287.05287
DATA_DIR = Path(__file__).parent / "data" / "uiuc_e387"
DATA_URL = "https://m-selig.ae.illinois.edu/pd.html"
ATMOS_URL = "https://ntrs.nasa.gov/citations/19770009539"


@dataclass(frozen=True)
class Atmosphere:
    temperature_k: float
    pressure_pa: float
    density_kg_m3: float
    viscosity_pa_s: float
    sound_speed_m_s: float


def atmosphere(height_m: float) -> Atmosphere:
    """1976 US Standard Atmosphere within the geopotential troposphere."""
    if not 0 <= height_m <= 11000:
        raise ValueError("Geopotential altitude must be between 0 and 11,000 m.")
    temperature = 288.15 - .0065*height_m
    pressure = 101325 * (temperature / 288.15) ** (G / (.0065*R_AIR))
    density = pressure / (R_AIR * temperature)
    viscosity = 1.458e-6 * temperature**1.5 / (temperature + 110.4)
    return Atmosphere(temperature, pressure, density, viscosity, sqrt(1.4*R_AIR*temperature))


@dataclass(frozen=True)
class PolarPoint:
    alpha_deg: float
    cl: float
    cd: float


@dataclass(frozen=True)
class TunnelRun:
    reynolds: int
    points: tuple[PolarPoint, ...]


@lru_cache(maxsize=1)
def tunnel_runs() -> tuple[TunnelRun, ...]:
    content = (DATA_DIR / "E387C.DRG").read_text(encoding="ascii")
    runs = []
    for section in content.split("Average Reynolds #:")[1:]:
        reynolds = int(section.split()[0])
        points = []
        values = section.split(">>>", 1)[1].split("Tabulated", 1)[0]
        for line in values.splitlines():
            if line.strip():
                alpha, cl, cd, *_ = line.split()
                points.append(PolarPoint(float(alpha), float(cl), float(cd)))
        declared_count = int(re.search(r"Number of angles of attack:\s*(\d+)", section)[1])
        if len(points) != declared_count or any(a.alpha_deg >= b.alpha_deg for a,b in zip(points,points[1:])):
            raise ValueError("The bundled E387 angle table is incomplete or unordered.")
        runs.append(TunnelRun(reynolds, tuple(points)))
    if len(runs) != 5:
        raise ValueError("The bundled E387 dataset must contain five Reynolds-number runs.")
    return tuple(runs)


def _lerp(a, b, t):
    return a + (b-a)*t


def _bracket(axis, target, label):
    if not axis[0] <= target <= axis[-1]:
        raise ValueError(f"{label} {target:,.2f} is outside the data range {axis[0]:,g} to {axis[-1]:,g}.")
    i = bisect_left(axis, target)
    if target == axis[i]:
        return i,i,0
    return i-1, i, (target-axis[i-1])/(axis[i]-axis[i-1])


def section_point(points, alpha):
    lo, hi, t = _bracket([p.alpha_deg for p in points], alpha, "Effective angle (°)")
    return PolarPoint(alpha, _lerp(points[lo].cl, points[hi].cl, t),
                      _lerp(points[lo].cd, points[hi].cd, t))


# Review finding ENG-AERO-3. Between two measured angles, a lift slope above 0.15 per degree (about
# 1.4 times thin-airfoil theory's 2 pi per radian, 0.11 per degree) or a drag change of more than half
# the smaller value marks a change of flow regime rather than a smooth trend.
STEEP_LIFT_SLOPE_PER_DEG = 0.15
STEEP_DRAG_CHANGE = 0.5


def steep_segments(points):
    """Angle ranges where straight-line interpolation between measured angles cannot be trusted.

    At Re 59,885 a laminar separation bubble collapses between 7.11 and 8.29 deg: lift jumps from 0.760
    to 1.064 while drag falls from 0.0844 to 0.0356. Such changes are typically hysteretic, so values
    interpolated inside the range were never measured. Adjacent flagged segments merge into one range.
    """
    ranges = []
    for a, b in zip(points, points[1:]):
        slope = (b.cl - a.cl) / (b.alpha_deg - a.alpha_deg)
        if slope > STEEP_LIFT_SLOPE_PER_DEG or abs(b.cd - a.cd) > STEEP_DRAG_CHANGE * min(a.cd, b.cd):
            if ranges and ranges[-1][1] == a.alpha_deg:
                ranges[-1] = (ranges[-1][0], b.alpha_deg)
            else:
                ranges.append((a.alpha_deg, b.alpha_deg))
    return tuple(ranges)


def polar_curve(reynolds, runs=None):
    """Interpolate within common support, retaining both runs' angle knots.

    Between the bracketing runs the weight follows log Reynolds number and drag is interpolated in log
    space, which suits drag's power-law fall with Reynolds number (review finding ENG-AERO-2).
    """
    runs = tunnel_runs() if runs is None else runs
    lo, hi, _ = _bracket([r.reynolds for r in runs], reynolds, "Reynolds number")
    a, b = runs[lo], runs[hi]
    t = 0.0 if a is b else log(reynolds / a.reynolds) / log(b.reynolds / a.reynolds)
    minimum = max(a.points[0].alpha_deg, b.points[0].alpha_deg)
    maximum = min(a.points[-1].alpha_deg, b.points[-1].alpha_deg)
    angles = sorted({p.alpha_deg for p in (*a.points,*b.points) if minimum <= p.alpha_deg <= maximum})
    curve = []
    for alpha in angles:
        ca, cb = section_point(a.points, alpha), section_point(b.points, alpha)
        cd = ca.cd if a is b else exp(_lerp(log(ca.cd), log(cb.cd), t))
        curve.append(PolarPoint(alpha, _lerp(ca.cl, cb.cl, t), cd))
    return tuple(curve), (a,b)


@dataclass(frozen=True)
class WingCase:
    altitude_m: float = 0
    speed_m_s: float = 15
    chord_m: float = .20
    area_m2: float = .40
    mass_kg: float = 3.5
    effective_alpha_deg: float = 4
    span_efficiency: float = .85
    balance_lift: bool = False


# Review finding ENG-AERO-4. Prandtl's lifting line, solved by Glauert's method, gives the spanwise loading of
# the untwisted rectangular wing. The thin-airfoil section slope 2 pi per radian sets only the loading shape.
# The measured slopes between -2 and 5 deg run from 4.47 per radian at Re 59,885 to 6.28 at Re 458,992;
# 5.5 per radian would lower the root factor at aspect ratio 10 from 1.112 to 1.103, so 2 pi errs toward a
# smaller margin. Twenty odd harmonics converge the root factor to better than 1e-5.
SECTION_LIFT_SLOPE_PER_RAD = 2 * pi
LIFTING_LINE_TERMS = 20


@dataclass(frozen=True)
class SpanLoading:
    root_cl_ratio: float     # local cl at the root over wing CL, the highest local cl on this planform
    drag_efficiency: float   # e in CDi = CL^2 / (pi e AR)
    slope_efficiency: float  # e in CL_alpha = a0 / (1 + a0 / (pi e AR))


def rectangular_wing_loading(aspect_ratio, section_slope_per_rad=SECTION_LIFT_SLOPE_PER_RAD,
                             terms=LIFTING_LINE_TERMS):
    """Lifting-line loading of an untwisted rectangular wing, by Glauert's method with symmetric terms.

    The circulation is 2 b V sum(A_n sin n theta) over odd n, with y = -(b/2) cos theta across the span.
    Collocating sum A_n sin n theta (mu n + sin theta) = mu alpha sin theta, with mu = a0 c / (4 b) = a0 / (4 AR),
    on the half span gives the A_n for alpha = 1 rad. Then CL = pi AR A_1, CDi = pi AR sum n A_n^2 and the
    local cl = 4 AR sum A_n sin n theta, which peaks at the root (theta = pi / 2).
    """
    n = 2 * np.arange(terms) + 1
    theta = (np.arange(terms) + 1) * pi / (2 * terms)
    mu = section_slope_per_rad / (4 * aspect_ratio)
    a = np.linalg.solve(np.sin(np.outer(theta, n)) * (mu * n + np.sin(theta)[:, None]), mu * np.sin(theta))
    ratios = a / a[0]
    cl_alpha = pi * aspect_ratio * a[0]
    return SpanLoading(
        root_cl_ratio=float(4 / pi * np.sum(ratios * np.sin(n * pi / 2))),
        drag_efficiency=float(1 / np.sum(n * ratios**2)),
        slope_efficiency=float(section_slope_per_rad / (pi * aspect_ratio * (section_slope_per_rad / cl_alpha - 1))),
    )


@dataclass(frozen=True)
class WingResult:
    atmosphere: Atmosphere
    reynolds: float
    mach: float
    q_pa: float
    aspect_ratio: float
    curve: tuple[PolarPoint, ...]
    bracket: tuple[TunnelRun, TunnelRun]
    operating_point: PolarPoint
    geometric_alpha_deg: float
    induced_cd: float
    lift_n: float
    profile_drag_n: float
    induced_drag_n: float
    weight_n: float
    steep_ranges: tuple[tuple[float, float], ...] = ()  # from steep_segments(curve)
    loading: SpanLoading | None = None                  # lifting-line loading of this planform
    cl_max_data: float = float("nan")                   # highest lift coefficient of the curve
    end_of_data_speed_m_s: float = float("nan")         # level-lift speed that puts the root at cl_max_data

    @property
    def usable_cl(self):
        """The highest wing CL that keeps the root section inside the data."""
        return self.cl_max_data / self.loading.root_cl_ratio

    @property
    def root_cl(self):
        """Local lift coefficient at the root, the highest on an untwisted rectangular wing."""
        return self.loading.root_cl_ratio * self.operating_point.cl

    @property
    def root_beyond_data(self):
        return self.root_cl > self.cl_max_data

    @property
    def speed_margin(self):
        """Speed over end_of_data_speed_m_s. Below 1, level lift at this mass takes the root beyond the data."""
        return sqrt(2 * self.q_pa / self.atmosphere.density_kg_m3) / self.end_of_data_speed_m_s

    @property
    def steep_range(self):
        """The steep range that strictly contains the operating point, or None."""
        alpha = self.operating_point.alpha_deg
        return next(((lo, hi) for lo, hi in self.steep_ranges if lo < alpha < hi), None)


def solve(case: WingCase) -> WingResult:
    atm = atmosphere(case.altitude_m)
    if not all(isfinite(x) and x > 0 for x in (case.speed_m_s, case.chord_m, case.area_m2, case.mass_kg)):
        raise ValueError("Speed, chord, area and mass must be positive finite values.")
    if not 0 < case.span_efficiency <= 1:
        raise ValueError("Span efficiency must be greater than zero and at most one.")
    ar = case.area_m2 / case.chord_m**2  # b = S/c for a rectangular wing
    if not 4 <= ar <= 25:
        raise ValueError(f"Aspect ratio is {ar:.2f}. Choose area and chord for a study range of 4–25.")
    re_c = atm.density_kg_m3 * case.speed_m_s * case.chord_m / atm.viscosity_pa_s
    mach = case.speed_m_s / atm.sound_speed_m_s
    if mach >= .3:
        raise ValueError(f"Mach {mach:.3f} falls outside this low-speed model (M < 0.3).")
    curve, bracket = polar_curve(re_c)
    q = .5 * atm.density_kg_m3 * case.speed_m_s**2
    qs = q*case.area_m2
    weight = G*case.mass_kg
    loading = rectangular_wing_loading(ar)
    cl_max = max(p.cl for p in curve)
    usable_cl = cl_max / loading.root_cl_ratio
    end_speed = sqrt(2 * weight / (atm.density_kg_m3 * case.area_m2 * usable_cl))
    if case.balance_lift:
        target = weight / qs
        if target > usable_cl:
            raise ValueError(
                f"Level lift needs CL {target:.3f}. On a rectangular wing of aspect ratio {ar:.2f} the root section "
                f"runs {loading.root_cl_ratio:.3f} times higher, at cl {target*loading.root_cl_ratio:.3f}, beyond the "
                f"highest lift coefficient in the data at Re {re_c:,.0f}, {cl_max:.3f}. The root reaches the end of "
                f"the data near {end_speed:.1f} m/s; at this speed the wing carries at most {qs*usable_cl/G:.2f} kg.")
        # Restrict the inverse to the rising branch up to the first lift peak.
        point = None
        for a,b in zip(curve,curve[1:]):
            if b.cl <= a.cl:
                break
            if a.cl <= target <= b.cl:
                angle = _lerp(a.alpha_deg, b.alpha_deg, (target-a.cl)/(b.cl-a.cl))
                point = section_point(curve, angle)
                break
        if point is None:
            raise ValueError(f"Level lift requires CL {target:.3f} outside the measured rising branch. Adjust speed, area or mass.")
    else:
        point = section_point(curve, case.effective_alpha_deg)
    efficiency = pi*ar*case.span_efficiency
    induced_cd = point.cl ** 2 / efficiency
    return WingResult(atm, re_c, mach, q, ar, curve, bracket, point,
                      point.alpha_deg + degrees(point.cl/efficiency), induced_cd,
                      qs*point.cl, qs*point.cd, qs*induced_cd, weight, steep_segments(curve),
                      loading, cl_max, end_speed)
