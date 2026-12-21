"""Low-speed E387 wing study with measured section polars and an ISA atmosphere."""

import hashlib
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
DATA_FILE = DATA_DIR / "E387C.DRG"
SA7035_FILE = DATA_DIR.parent / "uiuc_sa7035" / "SA7035.DRG"
DATA_URL = "https://m-selig.ae.illinois.edu/pd.html"
ATMOS_URL = "https://ntrs.nasa.gov/citations/19770009539"
# The section data of the wing study (roadmap 4.1 with 4.3): the bundled tunnel runs, or an imported XFOIL or XFLR5
# polar. A polar is computed at one chord Reynolds number and is used only within POLAR_REYNOLDS_TOLERANCE of it,
# a fraction; nothing is extrapolated in Reynolds number. Between the tunnel runs at Re 199,604 and 299,856 the
# measured drag falls as Re^-0.36 on average over the 15 angles both runs share (Re^-0.02 to Re^-0.60), so a 10 %
# mismatch moves the drag by about 4 % and at most about 7 %, within the tunnel interpolation's own hold-out
# error (RMSE 8.7 %); docs/aerodynamics-data.md gives the numbers.
TUNNEL_SECTION = "UIUC E387 tunnel data (measured)"
IMPORTED_SECTION = "Imported polar (computed)"
POLAR_REYNOLDS_TOLERANCE = 0.10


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
    temperature = 288.15 - 0.0065 * height_m
    pressure = 101325 * (temperature / 288.15) ** (G / (0.0065 * R_AIR))
    density = pressure / (R_AIR * temperature)
    viscosity = 1.458e-6 * temperature**1.5 / (temperature + 110.4)
    return Atmosphere(temperature, pressure, density, viscosity, sqrt(1.4 * R_AIR * temperature))


@dataclass(frozen=True)
class PolarPoint:
    alpha_deg: float
    cl: float
    cd: float


@dataclass(frozen=True)
class TunnelRun:
    reynolds: int
    points: tuple[PolarPoint, ...]


RUN_COUNT_LABEL = "Number of Reynolds #'s:"
RUN_LABEL = "Average Reynolds #:"
ANGLE_COUNT_LABEL = "Number of angles of attack:"


def _float(text):
    try:
        return float(text)
    except ValueError:
        return None


def parse_tunnel_runs(raw: bytes, name: str, *, sweep: str = "single") -> tuple[TunnelRun, ...]:
    """The runs of one UIUC drag-polar file: Reynolds number, then angle, lift and drag coefficient per row.

    Review finding ENG-AERO-7. The header's run count and each run's angle count must match the runs and
    rows that follow, and anything malformed raises ValueError naming the file, the line and the problem.
    By default each run must increase in angle. Specify "rising" or "falling" to select the same
    branch of a hysteresis sweep in every run. Validate both branches before returning either one.
    Points are always returned in increasing angle order for the interpolator.
    """

    def fail(problem, index=None):
        raise ValueError(f"{name}{'' if index is None else f', line {index + 1}'}: {problem}.")

    if sweep not in ("single", "rising", "falling"):
        fail("sweep must be 'single', 'rising' or 'falling'")

    def number_after(index, label):
        """The whole number on the first non-blank line after lines[index], which holds label."""
        following = next((i for i in range(index + 1, len(lines)) if lines[i].strip()), None)
        if following is None:
            fail(f"'{label}' must be followed by a whole number, but the file ends", index)
        text = lines[following].strip()
        if not re.fullmatch(r"[+-]?\d+", text):
            fail(f"'{label}' must be followed by a whole number, not '{text}'", following)
        return int(text), following

    if not raw.isascii():
        fail(
            "the file is not ASCII text",
            raw[: next(i for i, byte in enumerate(raw) if byte > 127)].count(b"\n"),
        )
    lines = raw.decode("ascii").splitlines()
    headers = [i for i, line in enumerate(lines) if line.strip() == RUN_COUNT_LABEL]
    if not headers:
        fail(f"the header has no '{RUN_COUNT_LABEL}' line")
    if len(headers) > 1:
        fail(
            f"the file has {len(headers)} '{RUN_COUNT_LABEL}' lines; the lab reads one airfoil per file"
        )
    declared, at = number_after(headers[0], RUN_COUNT_LABEL)
    starts = [i for i, line in enumerate(lines) if line.strip() == RUN_LABEL]
    if declared < 1:
        fail(f"the header declares {declared} Reynolds-number runs; a file needs at least one", at)
    if len(starts) != declared:
        fail(
            f"the header declares {declared} Reynolds-number runs, but the file holds {len(starts)}",
            at,
        )
    runs = []
    for start, end in zip(starts, [*starts[1:], len(lines)]):
        reynolds, at = number_after(start, RUN_LABEL)
        if reynolds <= 0:
            fail(f"Reynolds number {reynolds} is not positive", at)
        if runs and reynolds <= runs[-1].reynolds:
            fail(
                f"the run at Re {reynolds:,} follows the run at Re {runs[-1].reynolds:,}; runs must be in "
                "increasing Reynolds-number order",
                at,
            )
        label = next((i for i in range(at + 1, end) if lines[i].strip() == ANGLE_COUNT_LABEL), None)
        if label is None:
            fail(f"the run at Re {reynolds:,} has no '{ANGLE_COUNT_LABEL}' line", start)
        declared, at = number_after(label, ANGLE_COUNT_LABEL)
        if declared < 2:
            fail(
                f"the run at Re {reynolds:,} declares {declared} angle{'' if declared == 1 else 's'} of attack; "
                "a polar needs at least two",
                at,
            )
        header = next((i for i in range(at + 1, end) if lines[i].rstrip().endswith(">>>")), None)
        if header is None:
            fail(
                f"the run at Re {reynolds:,} has no column header ending in '>>>' after its angle count",
                at,
            )
        rows = []
        for i in range(header + 1, end):
            if not lines[i].strip() or lines[i].lstrip().startswith("Tabulated"):
                break
            rows.append(i)
        if len(rows) != declared:
            fail(
                f"the run at Re {reynolds:,} declares {declared} angles of attack but lists {len(rows)}",
                at,
            )
        points, previous = [], ""
        peak = None
        for i in rows:
            fields = lines[i].split()
            if len(fields) < 3:
                fail(
                    f"expected angle, lift coefficient and drag coefficient, found '{lines[i].strip()}'",
                    i,
                )
            values = [_float(field) for field in fields[:3]]
            for field, value in zip(fields, values):
                if value is None:
                    fail(f"'{field}' is not a number", i)
                if not isfinite(value):
                    fail(f"'{field}' is not a finite number", i)
            alpha, cl, cd = values
            if cd <= 0:
                fail(f"drag coefficient {fields[2]} is not positive", i)
            if peak is not None:
                if alpha >= points[-1].alpha_deg:
                    fail(f"the return sweep at Re {reynolds:,} must strictly decrease in angle", i)
            elif points and alpha <= points[-1].alpha_deg:
                if sweep == "single":
                    fail(
                        f"angle {fields[0]}° does not increase from {previous}° in the run at Re {reynolds:,}. "
                        "For a return sweep, select 'rising' or 'falling' explicitly",
                        i,
                    )
                if len(points) < 2:
                    fail(
                        f"the rising sweep at Re {reynolds:,} needs at least two distinct angles", i
                    )
                peak = len(points) - 1
                # A repeated peak gives each branch its own measurement. Otherwise share the turn.
                return_start = peak + int(alpha == points[-1].alpha_deg)
            points.append(PolarPoint(alpha, cl, cd))
            previous = fields[0]
        if peak is not None:
            if len(points) - return_start < 2:
                fail(
                    f"the return sweep at Re {reynolds:,} needs at least two distinct angles",
                    rows[-1],
                )
            points = points[: peak + 1] if sweep == "rising" else points[return_start:][::-1]
        elif sweep == "falling":
            fail(f"the run at Re {reynolds:,} has no return sweep", rows[-1])
        runs.append(TunnelRun(reynolds, tuple(points)))
    for a, b in zip(runs, runs[1:]):
        if max(a.points[0].alpha_deg, b.points[0].alpha_deg) >= min(
            a.points[-1].alpha_deg, b.points[-1].alpha_deg
        ):
            fail(
                f"the runs at Re {a.reynolds:,} and {b.reynolds:,} share no angle range, so no polar can be "
                "interpolated between them"
            )
    return tuple(runs)


def read_tunnel_runs(path, *, sweep: str = "single") -> tuple[TunnelRun, ...]:
    """The runs of a UIUC drag-polar file on disk; see parse_tunnel_runs."""
    path = Path(path)
    return parse_tunnel_runs(path.read_bytes(), path.name, sweep=sweep)


@lru_cache(maxsize=1)
def bundled_data() -> tuple[tuple[TunnelRun, ...], str]:
    """The runs of the bundled E387 (C) file and the SHA-256 of its bytes, read together once, so the hash an
    export records always describes the measurements it used (review finding ENG-AERO-8)."""
    raw = DATA_FILE.read_bytes()
    return parse_tunnel_runs(raw, DATA_FILE.name), hashlib.sha256(raw).hexdigest()


def tunnel_runs() -> tuple[TunnelRun, ...]:
    """The runs of the bundled E387 (C) file. Its header gives five."""
    return bundled_data()[0]


def data_sha256() -> str:
    """SHA-256 of the bundled E387C.DRG, which docs/aerodynamics-data.md quotes."""
    return bundled_data()[1]


def _lerp(a, b, t):
    return a + (b - a) * t


def _bracket(axis, target, label):
    if not axis[0] <= target <= axis[-1]:
        raise ValueError(
            f"{label} {target:,.2f} is outside the data range {axis[0]:,g} to {axis[-1]:,g}."
        )
    i = bisect_left(axis, target)
    if target == axis[i]:
        return i, i, 0
    return i - 1, i, (target - axis[i - 1]) / (axis[i] - axis[i - 1])


def section_point(points, alpha):
    lo, hi, t = _bracket([p.alpha_deg for p in points], alpha, "Effective angle (°)")
    return PolarPoint(
        alpha, _lerp(points[lo].cl, points[hi].cl, t), _lerp(points[lo].cd, points[hi].cd, t)
    )


def lift_point(points, cl):
    """The curve at the lowest angle that gives a lift coefficient, or None where it does not give it.

    The search runs from the lowest lift up to the highest. The measured lift rises all the way. A computed polar may
    fall towards its lowest lift first, and dip on its way to the highest.
    """
    top = max(range(len(points)), key=lambda i: points[i].cl)
    low = min(range(top + 1), key=lambda i: points[i].cl)
    for a, b in zip(points[low:top], points[low + 1 : top + 1]):
        if a.cl < b.cl and a.cl <= cl <= b.cl:
            alpha = _lerp(a.alpha_deg, b.alpha_deg, (cl - a.cl) / (b.cl - a.cl))
            return section_point(points, min(alpha, b.alpha_deg))  # rounding can pass the last row
    return None


def holdout_points(runs, reynolds, alpha_deg):
    """Compare an original tunnel measurement with a prediction made without its entire run."""
    for index, run in enumerate(runs):
        if run.reynolds == reynolds:
            break
    else:
        raise ValueError(f"No measured run at Re {reynolds}.")
    if index == 0 or index == len(runs) - 1:
        raise ValueError("A held-out run needs measured runs on both sides.")
    measured = next((point for point in run.points if point.alpha_deg == alpha_deg), None)
    if measured is None:
        raise ValueError(f"No measured point at {alpha_deg}° in the Re {reynolds} run.")
    curve, _ = polar_curve(reynolds, (*runs[:index], *runs[index + 1 :]))
    return measured, section_point(curve, alpha_deg)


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
        if slope > STEEP_LIFT_SLOPE_PER_DEG or abs(b.cd - a.cd) > STEEP_DRAG_CHANGE * min(
            a.cd, b.cd
        ):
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
    angles = sorted(
        {p.alpha_deg for p in (*a.points, *b.points) if minimum <= p.alpha_deg <= maximum}
    )
    curve = []
    for alpha in angles:
        ca, cb = section_point(a.points, alpha), section_point(b.points, alpha)
        cd = ca.cd if a is b else exp(_lerp(log(ca.cd), log(cb.cd), t))
        curve.append(PolarPoint(alpha, _lerp(ca.cl, cb.cl, t), cd))
    return tuple(curve), (a, b)


class OutsideData(ValueError):
    """A requested angle or Reynolds number outside the measurements (review finding ENG-AERO-6).

    It carries the measured polar a chart can keep showing: the polar at the requested Reynolds number when
    that lies inside the runs, otherwise the nearest run's own measurements. Nothing is evaluated at the
    requested point, so it carries no coefficient or force for it.
    """

    def __init__(self, message, reynolds, curve, bracket, alpha_deg, reynolds_range, polar=None):
        super().__init__(message)
        self.reynolds = reynolds  # the requested chord Reynolds number
        self.curve = curve  # the polar to show
        self.bracket = bracket  # the tunnel runs behind it, as in WingResult
        self.alpha_deg = (
            alpha_deg  # the requested effective angle; None when level-lift mode solves for it
        )
        self.reynolds_range = reynolds_range  # lowest and highest Reynolds number of the runs, or of the polar's tolerance
        self.polar = polar  # the imported polar shown instead of the runs, or None
        self.steep_ranges = steep_segments(curve)

    @property
    def reynolds_outside(self):
        """Whether the Reynolds number, and not only the angle, lies outside the runs."""
        low, high = self.reynolds_range
        return not low <= self.reynolds <= high


# Review finding ENG-AERO-5. The study range is inclusive, but area / chord² carries rounding error: 0.16 / 0.2**2
# is 3.999999999999999. A relative tolerance of 1e-9 admits such values, while three-decimal inputs, as the
# panel takes them, that really lie outside the range miss an end by at least 2.5e-7 of it.
ASPECT_RATIO_RANGE = (4, 25)
ASPECT_RATIO_TOLERANCE = 1e-9


@dataclass(frozen=True)
class WingCase:
    altitude_m: float = 0
    speed_m_s: float = 15
    chord_m: float = 0.20
    area_m2: float = 0.40
    mass_kg: float = 3.5
    effective_alpha_deg: float = 4
    span_efficiency: float = 0.85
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
    root_cl_ratio: float  # local cl at the root over wing CL, the highest local cl on this planform
    drag_efficiency: float  # e in CDi = CL^2 / (pi e AR)
    slope_efficiency: float  # e in CL_alpha = a0 / (1 + a0 / (pi e AR))


def rectangular_wing_loading(
    aspect_ratio, section_slope_per_rad=SECTION_LIFT_SLOPE_PER_RAD, terms=LIFTING_LINE_TERMS
):
    """Lifting-line loading of an untwisted rectangular wing, by Glauert's method with symmetric terms.

    The circulation is 2 b V sum(A_n sin n theta) over odd n, with y = -(b/2) cos theta across the span.
    Collocating sum A_n sin n theta (mu n + sin theta) = mu alpha sin theta, with mu = a0 c / (4 b) = a0 / (4 AR),
    on the half span gives the A_n for alpha = 1 rad. Then CL = pi AR A_1, CDi = pi AR sum n A_n^2 and the
    local cl = 4 AR sum A_n sin n theta, which peaks at the root (theta = pi / 2).
    """
    n = 2 * np.arange(terms) + 1
    theta = (np.arange(terms) + 1) * pi / (2 * terms)
    mu = section_slope_per_rad / (4 * aspect_ratio)
    a = np.linalg.solve(
        np.sin(np.outer(theta, n)) * (mu * n + np.sin(theta)[:, None]), mu * np.sin(theta)
    )
    ratios = a / a[0]
    cl_alpha = pi * aspect_ratio * a[0]
    return SpanLoading(
        root_cl_ratio=float(4 / pi * np.sum(ratios * np.sin(n * pi / 2))),
        drag_efficiency=float(1 / np.sum(n * ratios**2)),
        slope_efficiency=float(
            section_slope_per_rad / (pi * aspect_ratio * (section_slope_per_rad / cl_alpha - 1))
        ),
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
    loading: SpanLoading | None = None  # lifting-line loading of this planform
    cl_max_data: float = float("nan")  # highest lift coefficient of the curve
    end_of_data_speed_m_s: float = float(
        "nan"
    )  # level-lift speed that puts the root at cl_max_data
    polar: object = None  # the imported polar used as section data; None: the runs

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


def imported_curve(polar, reynolds, alpha_deg=None):
    """The section curve of an imported polar (polar_import.ImportedPolar) at a chord Reynolds number, or OutsideData.

    The polar holds one Reynolds number; it is used only within POLAR_REYNOLDS_TOLERANCE of it and never
    extrapolated. alpha_deg is the requested angle, for the refusal; None in level-lift mode.
    """
    curve = tuple(PolarPoint(p.alpha_deg, p.cl, p.cd) for p in polar.points)
    low, high = (
        polar.reynolds * (1 - POLAR_REYNOLDS_TOLERANCE),
        polar.reynolds * (1 + POLAR_REYNOLDS_TOLERANCE),
    )
    if not low <= reynolds <= high:
        raise OutsideData(
            f"The wing's chord Reynolds number, {reynolds:,.0f}, is {abs(reynolds / polar.reynolds - 1):.1%} from the "
            f"imported polar's Re {polar.reynolds:,.0f}, beyond the ±{POLAR_REYNOLDS_TOLERANCE:.0%} within which a "
            f"polar computed at one Reynolds number is used ({low:,.0f} to {high:,.0f}). It is not extrapolated in "
            f"Reynolds number: import a polar computed nearer Re {reynolds:,.0f}, or use the tunnel data.",
            reynolds,
            curve,
            (),
            alpha_deg,
            (low, high),
            polar,
        )
    return curve


def solve(case: WingCase, polar=None) -> WingResult:
    """The wing at one flight condition. polar, an imported polar_import.ImportedPolar, replaces the tunnel runs as
    the section data (roadmap 4.1 with 4.3); None keeps the runs. The lifting-line, root-section and end-of-data
    logic is the same for both."""
    atm = atmosphere(case.altitude_m)
    if not all(
        isfinite(x) and x > 0 for x in (case.speed_m_s, case.chord_m, case.area_m2, case.mass_kg)
    ):
        raise ValueError("Speed, chord, area and mass must be positive finite values.")
    if not 0 < case.span_efficiency <= 1:
        raise ValueError("Span efficiency must be greater than zero and at most one.")
    ar = case.area_m2 / case.chord_m**2  # b = S/c for a rectangular wing
    low, high = ASPECT_RATIO_RANGE
    if not low * (1 - ASPECT_RATIO_TOLERANCE) <= ar <= high * (1 + ASPECT_RATIO_TOLERANCE):
        shown = f"{ar:.2f}"
        if (
            float(shown) in ASPECT_RATIO_RANGE
        ):  # rounds onto the end it misses, so show the digits that miss it
            shown = f"{ar:.7g}"
        raise ValueError(
            f"Aspect ratio is {shown}. Choose area and chord for a study range of 4–25."
        )
    re_c = atm.density_kg_m3 * case.speed_m_s * case.chord_m / atm.viscosity_pa_s
    mach = case.speed_m_s / atm.sound_speed_m_s
    if mach >= 0.3:
        raise ValueError(f"Mach {mach:.3f} falls outside this low-speed model (M < 0.3).")
    requested_alpha = None if case.balance_lift else case.effective_alpha_deg
    if polar is None:
        runs = tunnel_runs()
        reynolds_range = (runs[0].reynolds, runs[-1].reynolds)
        try:
            curve, bracket = polar_curve(re_c, runs)
        except (
            ValueError
        ) as exc:  # with the runs read, only a Reynolds number outside them fails here
            nearest = runs[0] if re_c < runs[0].reynolds else runs[-1]
            raise OutsideData(
                str(exc), re_c, nearest.points, (nearest, nearest), requested_alpha, reynolds_range
            ) from None
        in_data, branch = f"in the data at Re {re_c:,.0f},", "the measured rising branch"
    else:
        curve, bracket = imported_curve(polar, re_c, requested_alpha), ()
        reynolds_range = (
            polar.reynolds * (1 - POLAR_REYNOLDS_TOLERANCE),
            polar.reynolds * (1 + POLAR_REYNOLDS_TOLERANCE),
        )
        in_data = f"in the imported polar, computed at Re {polar.reynolds:,.0f},"
        branch = "the imported polar's rising branch"
    q = 0.5 * atm.density_kg_m3 * case.speed_m_s**2
    qs = q * case.area_m2
    weight = G * case.mass_kg
    loading = rectangular_wing_loading(ar)
    cl_max = max(p.cl for p in curve)
    usable_cl = cl_max / loading.root_cl_ratio
    end_speed = sqrt(2 * weight / (atm.density_kg_m3 * case.area_m2 * usable_cl))
    if case.balance_lift:
        target = weight / qs
        if target > usable_cl:
            raise ValueError(
                f"Level lift needs CL {target:.3f}. On a rectangular wing of aspect ratio {ar:.2f} the root section "
                f"runs {loading.root_cl_ratio:.3f} times higher, at cl {target * loading.root_cl_ratio:.3f}, beyond the "
                f"highest lift coefficient {in_data} {cl_max:.3f}. The root reaches the end of "
                f"the data near {end_speed:.1f} m/s; at this speed the wing carries at most {qs * usable_cl / G:.2f} kg."
            )
        point = lift_point(curve, target)
        if point is None:
            raise ValueError(
                f"Level lift requires CL {target:.3f} outside {branch}. Adjust speed, area or mass."
            )
    else:
        try:
            point = section_point(curve, case.effective_alpha_deg)
        except ValueError as exc:  # an angle outside the polar's measured angles
            message = (
                str(exc)
                if polar is None
                else (
                    f"Effective angle {case.effective_alpha_deg:.2f}° is outside the imported polar's computed angles, "
                    f"{curve[0].alpha_deg:g}° to {curve[-1].alpha_deg:g}°; it is not extrapolated."
                )
            )
            raise OutsideData(
                message, re_c, curve, bracket, requested_alpha, reynolds_range, polar
            ) from None
    efficiency = pi * ar * case.span_efficiency
    induced_cd = point.cl**2 / efficiency
    return WingResult(
        atm,
        re_c,
        mach,
        q,
        ar,
        curve,
        bracket,
        point,
        point.alpha_deg + degrees(point.cl / efficiency),
        induced_cd,
        qs * point.cl,
        qs * point.cd,
        qs * induced_cd,
        weight,
        steep_segments(curve),
        loading,
        cl_max,
        end_speed,
        polar,
    )
