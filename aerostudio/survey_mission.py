"""Lawnmower survey missions over a rectangular area: plan, fly, coverage and energy (roadmap item 4.4).

Frames. survey.py's flat frame (east and north in metres, wind toward east and north) holds the
area with its centre at the origin. The mission frame measures "across" from the area's left edge,
facing the line heading, and "along" from its start edge. Headings in the mission frame are
clockwise from the line heading, as true headings are clockwise from north.

Plan. The camera's cross-track footprint on flat ground is F = 2 h tan(FOV / 2). Lines are
s = F (1 - sidelap) apart and centred across the area, so the outer swaths reach both edges. A
coordinated turn at the bank limit has radius R = V^2 / (g tan(phi_max)). Every line runs past the
area by a capture margin of F / 2, where the camera still records so that a crabbed footprint still
reaches the edge, and by a run-in of RUN_IN_S = 20 s at the airspeed more with the camera off, so the
steering can settle after a turn. Linearised, line tracking's error decays inside an envelope
exp(-t / 2 tau) with tau = HEADING_RESPONSE_S = 8 s at any airspeed, so 20 s leaves under 30 % of the
drift a turn left. The run-in is a teaching assumption, like survey.py's steering constants.
- s >= 2R: the lines are flown in order and neighbours are joined by U-turns (a lawnmower).
- s < 2R: the lines are flown out of order, k = ceil(2R / s) apart, so every turn spans at least
  2R (a skip pattern): ascending passes over every k-th line when there are 3k - 1 lines or more,
  or a racetrack that alternates between the two halves of the area for 2k to 3k - 2 lines.
- Fewer than 2k lines: no order keeps every turn 2R wide. The lines are flown in order and joined
  by bulb turns: away from the next line by alpha, back through 180 deg + 2 alpha and away by alpha
  again, all at radius R, with cos(alpha) = (D + 2R) / 4R for lines D apart.
A U-turn spanning D >= 2R is a quarter circle, a straight of D - 2R and a quarter circle.

Fly. Each line is flown with a survey.py steering strategy in a survey.py wind field through
survey.lane_velocity() in the line's own frame, with survey.py's one-second Heun step and 0.25 s
substeps for line tracking. The aircraft enters each line where the turn left it, heading along
the line. Turns are flown at the bank limit in the air mass: heading and air-relative position
follow exact circles, and the wind's drift is added with 0.25 s Heun steps, which gives a
trochoidal ground track in wind. The straight part of a turn holds its heading. The camera records
only on lines, between the capture margins. Its footprint is a segment of width F across the
aircraft's heading, centred below it: the camera is stabilised in roll and pitch but fixed in yaw,
so a crab angle turns the footprint against the track.

Coverage. The area is rasterised into square cells of 1 m or F / 20, whichever is smaller; a large
area takes larger cells to stay within MAX_CELLS, up to F / 10. A cell is covered when
its centre lies inside the region its footprint sweeps along a captured line. Gaps are the
uncovered cells; the largest gap is the largest 4-connected group of them. Achieved sidelap
compares neighbouring swaths row by row: their overlap across the lines over F, negative where
they leave a gap.

Energy. E = P t. Lines and the straight part of a turn use the cruise power. Arcs at the bank limit
use P = P_cruise (1 + k_i (n^2 - 1)) with n = 1 / cos(phi_max): at the same airspeed the induced
drag, a share k_i of the cruise drag, grows with n^2. Cruise power and k_i are assumptions entered
by the user, not data of a particular aircraft. Each turn leg keeps its time at the bank limit as
MissionLeg.bank_time_s, so mission_energy can price the turns with the Electric endurance chain instead (7.3).

Flight logs. compare_log() sets a log's measured position fixes beside the plan and the simulated
flight. The anchor is the latitude and longitude of the plan's origin: the area's start-left corner
(across 0, along 0), which is the south-west corner for lines heading 000 deg true. Each fix's east
and north from the log's origin are moved by measured_import.east_north() from the anchor to that
origin, then turned by the line heading into across and along. Each straight run of the log goes to the
planned line flown its way that it lies beside, and a line keeps its runs' fixes between its run-in
start and run-out end. A way out or home belongs to no line that was flown (_match_lines). Per line
the logged maximum, RMS and mean cross-track error (right of the planned direction positive) and the
time between consecutive fixes on the line stand beside the simulated line's. Coverage sweeps the
plan's footprint along the fixes on each line, between the capture margins, square to the logged
track (GPS fixes carry no yaw, so crab is unknown), and does not sweep across a dropout: an interval
over LOG_DROPOUT_FACTOR times the log's median interval. Then the same raster as the simulated
flight gives coverage, gaps and achieved sidelap. The footprint keeps the plan's height above
ground: logged altitude is not used.
"""

import csv
import io
from dataclasses import asdict, dataclass, field, fields
from math import acos, ceil, cos, degrees, fsum, hypot, isfinite, pi, radians, sin, sqrt, tan

import numpy as np

from .measured_import import east_north
from .survey import (
    LINE_TRACKING_STEP_S,
    STEP_S,
    STRATEGIES,
    WIND_PEAK_EAST_MPS,
    WINDS,
    SurveySample,
    SurveyTrack,
    lane_metrics,
    lane_velocity,
    wind_mps,
)

G_MPS2 = 9.80665  # standard gravity
RUN_IN_S = 20.0  # camera-off approach to each line, in s at the airspeed: 2.5 heading time constants (assumed)
TURN_STEP_S = LINE_TRACKING_STEP_S
MAX_LINES = 60
MAX_CELLS = 4_000_000
EDGE_TOLERANCE_M = 1e-6  # a cell centre this close outside a swath edge still counts as covered
LEG_COLUMNS = (
    "leg_number",
    "kind",
    "line_number",
    "direction",
    "heading_deg",
    "ground_speed_mps",
    "ground_distance_m",
    "time_s",
    "mean_power_w",
    "energy_wh",
    "peak_cross_track_m",
)


@dataclass(frozen=True)
class MissionCase:
    area_width_m: float = 800.0
    area_length_m: float = 1000.0
    line_heading_deg: float = (
        0.0  # true heading of the first line; lines alternate with the reciprocal
    )
    height_above_ground_m: float = 200.0
    cross_track_fov_deg: float = 60.0
    sidelap_percent: float = 30.0
    airspeed_mps: float = 25.0  # true airspeed
    max_bank_deg: float = 30.0
    wind: str = "Steady crosswind"
    strategy: str = "Line tracking"  # steering on lines
    cruise_power_w: float = 600.0  # assumed
    induced_drag_fraction: float = 0.4  # k_i: induced share of cruise drag, assumed


@dataclass(frozen=True)
class PlannedLine:
    number: int  # 1 is nearest the area's left edge, facing the line heading
    across_m: float  # centre line from the left edge
    outbound: bool  # flown along the line heading; otherwise along its reciprocal
    heading_deg: float  # true heading flown


@dataclass(frozen=True)
class PlannedTurn:
    from_line: int
    to_line: int
    kind: str  # "U-turn" or "Bulb turn"
    side: str  # "right" or "left": the side of the next line
    span_m: float  # distance across the lines between the two lines
    radius_m: float
    segments: tuple  # ("arc", side +1/-1, end heading from the line heading in rad) or ("straight", 0, length m)


@dataclass(frozen=True)
class MissionPlan:
    case: MissionCase
    footprint_m: float
    spacing_m: float
    turn_radius_m: float
    load_factor: float  # n = 1 / cos(bank) in the turns
    turn_power_w: float
    skip: int  # k: lines between consecutive flown lines, 1 in a lawnmower
    pattern: str
    run_in_m: float
    capture_margin_m: float
    line_length_m: float  # each line from its run-in to its run-out
    lines: tuple[PlannedLine, ...]  # in flight order
    turns: tuple[PlannedTurn, ...]


@dataclass(frozen=True)
class MissionLeg:
    leg_number: int
    kind: str  # "Line" or "Turn"
    line_number: int  # the line flown, or the line a turn leads to
    direction: str  # a line's heading, such as "090°", or the turn, such as "U-turn right"
    heading_deg: float  # heading flown on a line, or at the end of a turn
    ground_speed_mps: float  # mean over the leg
    ground_distance_m: float
    time_s: float
    mean_power_w: float
    energy_wh: float
    peak_cross_track_m: float | None  # lines only
    # A turn's time at the bank limit, in s (0 on a line and in legs read from a file). Not in LEG_COLUMNS and not
    # compared, so legs and their CSV stay as before; mission_energy prices it at the turn's power.
    bank_time_s: float = field(default=0.0, compare=False)


@dataclass(frozen=True)
class FlownPath:
    kind: str  # "Line" or "Turn"
    line_number: int
    points: tuple  # (across m, along m) ground positions in the mission frame
    captured: tuple = ()  # the camera's part of a line, as points


@dataclass(frozen=True)
class Coverage:
    cell_across_m: float
    cell_along_m: float
    coverage_percent: float
    gap_area_m2: float
    largest_gap_m2: float
    sidelap_min_percent: float | None  # None with a single line
    sidelap_mean_percent: float | None
    covered: np.ndarray = field(
        compare=False, repr=False
    )  # rows from the start edge, columns from the left


@dataclass(frozen=True)
class MissionResult:
    plan: MissionPlan
    legs: tuple[MissionLeg, ...]
    paths: tuple[FlownPath, ...]
    line_tracks: tuple[
        SurveyTrack, ...
    ]  # each line in its own frame, as survey.py's northbound lane
    coverage: Coverage
    total_time_s: float
    total_distance_m: float
    total_energy_wh: float
    line_energy_wh: float
    turn_energy_wh: float


def footprint_width_m(height_m, fov_deg):
    """Cross-track footprint of a nadir camera over flat ground, in m."""
    return 2 * height_m * tan(radians(fov_deg) / 2)


def turn_radius_m(airspeed_mps, bank_deg):
    """Radius of a coordinated level turn in the air mass, in m."""
    return airspeed_mps**2 / (G_MPS2 * tan(radians(bank_deg)))


def turn_power_w(cruise_power_w, induced_drag_fraction, bank_deg):
    """Power in a level turn at the cruise airspeed: the induced drag grows with n^2."""
    n = 1 / cos(radians(bank_deg))
    return cruise_power_w * (1 + induced_drag_fraction * (n * n - 1))


INPUT_RANGES = (  # MissionCase field, label, low, high, unit; the panel's spin boxes use the same limits
    ("area_width_m", "Area width", 50.0, 2000.0, "m"),
    ("area_length_m", "Area length", 50.0, 3000.0, "m"),
    ("height_above_ground_m", "Height above ground", 10.0, 3000.0, "m"),
    ("cross_track_fov_deg", "The camera's cross-track field of view", 5.0, 140.0, "degrees"),
    ("sidelap_percent", "Sidelap", 0.0, 90.0, "%"),
    ("airspeed_mps", "True airspeed", 15.0, 75.0, "m/s"),
    ("max_bank_deg", "The maximum bank angle", 10.0, 60.0, "degrees"),
    ("cruise_power_w", "Cruise power", 10.0, 500_000.0, "W"),
    ("induced_drag_fraction", "The induced-drag share k_i", 0.0, 1.0, ""),
)


def _validate(case):
    if not isinstance(case, MissionCase):
        raise ValueError("Expected a survey mission case.")
    numbers = [(name, label) for name, label, *_ in INPUT_RANGES] + [
        ("line_heading_deg", "Line heading")
    ]
    for name, label in numbers:
        value = getattr(case, name)
        if type(value) not in (int, float) or not isfinite(value):
            raise ValueError(f"{label} must be a number.")
    for name, label, low, high, unit in INPUT_RANGES:
        if not low <= getattr(case, name) <= high:
            raise ValueError(
                f"{label} must be between {low:,g} and {high:,g}{' ' + unit if unit else ''}."
            )
    if not 0 <= case.line_heading_deg < 360:
        raise ValueError("Line heading must be at least 0 and below 360 degrees true.")
    if case.wind not in WINDS:
        raise ValueError(f"Unknown wind field: {case.wind!r}.")
    if case.strategy not in STRATEGIES:
        raise ValueError(f"Unknown steering strategy: {case.strategy!r}.")
    peak = WIND_PEAK_EAST_MPS[case.wind]
    if peak >= case.airspeed_mps:
        raise ValueError(
            f"The {case.wind.lower()} reaches {peak:g} m/s, which is not below the airspeed."
        )


def _cell_m(width_m, length_m, footprint_m):
    """Side of a coverage cell in m: 1 m or F / 20, or larger for a large area so it needs at most MAX_CELLS."""
    return max(min(1.0, footprint_m / 20), sqrt(width_m * length_m / MAX_CELLS))


def _order(n, k):
    """Flight order of n lines numbered across the area, with consecutive lines at least k apart."""
    if n == 1:
        return list(range(n)), "one line"
    if k == 1:
        return list(range(n)), "lawnmower in order"
    if n >= 3 * k - 1:
        return [
            i for start in range(k) for i in range(start, n, k)
        ], f"skip pattern, every {k} lines"
    if n >= 2 * k:
        half = (n + 1) // 2
        if n % 2 == 0:
            order = [i for j in range(half) for i in (half - 1 - j, 2 * half - 1 - j)]
        else:
            order = [i for j in range(half - 1) for i in (j, half + j)] + [half - 1]
        return order, "racetrack skip pattern"
    return list(range(n)), "too few lines to skip, bulb turns"


def _turn(radius, span, side):
    """Segments of a turn to a line `span` m away on `side` (+1 right, -1 left), radius `radius`."""
    if span >= 2 * radius * (1 - 1e-12):
        return "U-turn", (
            ("arc", side, side * pi / 2),
            ("straight", 0, max(0.0, span - 2 * radius)),
            ("arc", side, side * pi),
        )
    alpha = acos((span + 2 * radius) / (4 * radius))
    return "Bulb turn", (
        ("arc", -side, -side * alpha),
        ("arc", side, side * (pi + alpha)),
        ("arc", -side, side * pi),
    )


def plan_mission(case: MissionCase) -> MissionPlan:
    _validate(case)
    footprint = footprint_width_m(case.height_above_ground_m, case.cross_track_fov_deg)
    spacing = footprint * (1 - case.sidelap_percent / 100)
    radius = turn_radius_m(case.airspeed_mps, case.max_bank_deg)
    width, length = case.area_width_m, case.area_length_m
    count = 1 if width <= footprint else ceil((width - footprint) / spacing - 1e-9) + 1
    if count > MAX_LINES:
        raise ValueError(
            f"This plan needs {count} lines; the limit is {MAX_LINES}. Fly higher, widen the field of view, "
            "lower the sidelap or narrow the area."
        )
    cell = _cell_m(width, length, footprint)
    if cell > footprint / 10:
        raise ValueError(
            f"The {footprint:.1f} m footprint is too narrow to map coverage over this area: the coverage grid "
            f"would need cells of {cell:.2f} m, more than a tenth of the footprint. Fly higher, widen the field "
            "of view or use a smaller area."
        )
    first = (width - (count - 1) * spacing) / 2
    skip = 1 if spacing >= 2 * radius * (1 - 1e-12) else ceil(2 * radius / spacing - 1e-9)
    order, pattern = _order(count, skip)
    lines = tuple(
        PlannedLine(
            i + 1,
            first + i * spacing,
            outbound=position % 2 == 0,
            heading_deg=(case.line_heading_deg + (0.0 if position % 2 == 0 else 180.0)) % 360,
        )
        for position, i in enumerate(order)
    )
    turns = []
    for a, b in zip(lines, lines[1:]):
        offset = (b.across_m - a.across_m) * (
            1 if a.outbound else -1
        )  # positive: to the right of travel
        side = 1 if offset > 0 else -1
        kind, segments = _turn(radius, abs(offset), side)
        turns.append(
            PlannedTurn(
                a.number,
                b.number,
                kind,
                "right" if side > 0 else "left",
                abs(offset),
                radius,
                segments,
            )
        )
    margin, run_in = footprint / 2, RUN_IN_S * case.airspeed_mps
    return MissionPlan(
        case,
        footprint,
        spacing,
        radius,
        1 / cos(radians(case.max_bank_deg)),
        turn_power_w(case.cruise_power_w, case.induced_drag_fraction, case.max_bank_deg),
        skip,
        pattern,
        run_in,
        margin,
        length + 2 * (margin + run_in),
        lines,
        tuple(turns),
    )


def _line_frame(plan, line):
    """Sign, start along the area, east of the start, and the line's right and along unit vectors (east, north)."""
    case = plan.case
    psi = radians(case.line_heading_deg)
    ce, se = cos(psi), sin(psi)
    sign = 1.0 if line.outbound else -1.0
    reach = plan.capture_margin_m + plan.run_in_m
    start = -reach if line.outbound else case.area_length_m + reach
    east0 = (line.across_m - case.area_width_m / 2) * ce + (start - case.area_length_m / 2) * se
    return sign, start, east0, (sign * ce, -sign * se), (sign * se, sign * ce)


def _substeps(motion, t, state, first):
    """Line tracking over one sample interval with Heun substeps, as survey._substeps."""
    dt = LINE_TRACKING_STEP_S
    x, y, d = state
    vx, vy, dd = first
    increments = ([], [], [])
    for k in range(round(STEP_S / dt)):
        if k:
            vx, vy, dd, *_ = motion(t + k * dt, x, y, d)
        nvx, nvy, ndd, *_ = motion(t + (k + 1) * dt, x + dt * vx, y + dt * vy, d + dt * dd)
        steps = (0.5 * (vx + nvx) * dt, 0.5 * (vy + nvy) * dt, 0.5 * (dd + ndd) * dt)
        x, y, d = x + steps[0], y + steps[1], d + steps[2]
        for collected, step in zip(increments, steps):
            collected.append(step)
    return tuple(start + fsum(collected) for start, collected in zip(state, increments))


def _fly_line(plan, frame, x, y, t):
    """Samples of one line in its own frame from (x, y) at time t until it reaches the run-out end."""
    case = plan.case
    _, _, east0, right, along = frame
    end = plan.line_length_m

    def motion(time, cross, ahead, heading):
        wind_east, wind_north = wind_mps(
            case.wind, time, east0 + cross * right[0] + ahead * along[0]
        )
        wind_x = wind_east * right[0] + wind_north * right[1]
        wind_y = wind_east * along[0] + wind_north * along[1]
        return (
            *lane_velocity(case.strategy, case.airspeed_mps, wind_x, wind_y, cross, heading),
            wind_x,
            wind_y,
        )

    samples, headings = [], []

    def record(time, cross, ahead, response):
        vx, vy, dd, heading, wind_x, wind_y = motion(time, cross, ahead, response)
        samples.append(
            SurveySample(
                time,
                cross,
                ahead,
                degrees(heading) % 360,
                wind_x,
                wind_y,
                case.airspeed_mps,
                hypot(vx, vy),
                cross,
            )
        )
        headings.append(heading)
        return vx, vy, dd

    d = 0.0
    first = record(t, x, y, d)
    limit = t + 20 * end / case.airspeed_mps + 600
    while y < end:
        if case.strategy == "Line tracking":
            nx, ny, nd = _substeps(motion, t, (x, y, d), first)
        else:
            vx, vy, dd = first
            nvx, nvy, ndd, *_ = motion(
                t + STEP_S, x + STEP_S * vx, y + STEP_S * vy, d + STEP_S * dd
            )
            nx, ny, nd = (
                x + 0.5 * (vx + nvx) * STEP_S,
                y + 0.5 * (vy + nvy) * STEP_S,
                d + 0.5 * (dd + ndd) * STEP_S,
            )
        if ny >= end:
            f = (end - y) / (ny - y)
            record(t + f * STEP_S, x + f * (nx - x), end, d + f * (nd - d))
            break
        t, x, y, d = t + STEP_S, nx, ny, nd
        if t > limit:
            raise ValueError("The aircraft could not finish a line in this wind.")
        first = record(t, x, y, d)
    return samples, headings


def _fly_turn(plan, turn, line_heading, state, t, wind):
    """Fly a planned turn from (across, along, heading) at time t. Returns the new state, time and path."""
    case = plan.case
    speed, radius = case.airspeed_mps, plan.turn_radius_m
    c, u, theta = state
    w = wind(t, c, u)
    points, times = [(c, u)], [t]
    speeds = [hypot(speed * sin(theta) + w[0], speed * cos(theta) + w[1])]
    arc_s = straight_s = 0.0
    for kind, side, value in turn.segments:
        if kind == "arc":
            target = line_heading + value
            duration = max(0.0, side * (target - theta)) * radius / speed
        else:
            target, duration = theta, value / speed
        if duration <= 0:
            continue
        steps = max(1, ceil(duration / TURN_STEP_S - 1e-9))
        dt = duration / steps
        c0, u0, t0, theta0, drift_c, drift_u = c, u, t, theta, 0.0, 0.0
        rate = side * speed / radius if kind == "arc" else 0.0
        for k in range(1, steps + 1):
            tau = k * dt
            if kind == "arc":
                heading = theta0 + rate * tau
                air_c = side * radius * (cos(theta0) - cos(heading))
                air_u = side * radius * (sin(heading) - sin(theta0))
            else:
                heading, air_c, air_u = theta0, speed * tau * sin(theta0), speed * tau * cos(theta0)
            predicted = wind(
                t0 + tau, c0 + air_c + drift_c + dt * w[0], u0 + air_u + drift_u + dt * w[1]
            )
            drift_c += 0.5 * dt * (w[0] + predicted[0])
            drift_u += 0.5 * dt * (w[1] + predicted[1])
            c, u = c0 + air_c + drift_c, u0 + air_u + drift_u
            w = wind(t0 + tau, c, u)
            points.append((c, u))
            times.append(t0 + tau)
            speeds.append(hypot(speed * sin(heading) + w[0], speed * cos(heading) + w[1]))
        t, theta = t0 + duration, target
        if kind == "arc":
            arc_s += duration
        else:
            straight_s += duration
    distance = fsum(
        0.5 * (a + b) * (tb - ta) for a, b, ta, tb in zip(speeds, speeds[1:], times, times[1:])
    )
    return (c, u, theta), t, tuple(points), arc_s, straight_s, distance


def _captured(plan, samples, headings, frame, line):
    """The camera's part of a line: centre points and the footprint's two edges, in the mission frame."""
    sign, start = frame[0], frame[1]
    ys = np.array([s.north_m for s in samples])
    low, high = plan.run_in_m, plan.line_length_m - plan.run_in_m
    if len(samples) < 2 or ys[-1] <= low or ys[0] >= high:
        return (), None
    begin = max(low, ys[0])
    ahead = np.concatenate(([begin], ys[(ys > begin) & (ys < high)], [high]))
    cross = np.interp(ahead, ys, [s.cross_track_m for s in samples])
    heading = np.interp(ahead, ys, headings) + (0.0 if line.outbound else pi)
    across = line.across_m + sign * cross
    along = start + sign * ahead
    half = plan.footprint_m / 2
    right_c, right_u = half * np.cos(heading), -half * np.sin(heading)
    polygon = (
        np.concatenate((across - right_c, (across + right_c)[::-1])),
        np.concatenate((along - right_u, (along + right_u)[::-1])),
    )
    return tuple(zip(across.tolist(), along.tolist())), polygon


def _crossings(polygon, rows_m):
    """Rows of cell centres a closed polygon crosses, and where across: half-open in the along direction."""
    pc, pu = polygon
    rows, places = [], []
    for a_c, a_u, b_c, b_u in zip(
        pc.tolist(), pu.tolist(), np.roll(pc, -1).tolist(), np.roll(pu, -1).tolist()
    ):
        if a_u == b_u:
            continue
        j0, j1 = np.searchsorted(rows_m, (min(a_u, b_u), max(a_u, b_u)))
        if j1 > j0:
            rows.append(np.arange(j0, j1))
            places.append(a_c + (rows_m[j0:j1] - a_u) * ((b_c - a_c) / (b_u - a_u)))
    if not rows:
        return np.zeros(0, int), np.zeros(0)
    rows, places = np.concatenate(rows), np.concatenate(places)
    order = np.lexsort((places, rows))
    return rows[order], places[order]


def _largest_group(gap):
    """Cells in the largest 4-connected group of True cells, by runs along each row."""
    parent, size, previous = [], [], []

    def root(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for row in gap:
        if not row.any():
            previous = []
            continue
        edges = np.flatnonzero(np.diff(np.concatenate(([0], row.astype(np.int8), [0])))).tolist()
        runs = []
        for start, end in zip(edges[::2], edges[1::2]):
            label = len(parent)
            parent.append(label)
            size.append(end - start)
            for p_start, p_end, p_label in previous:
                if p_start < end and start < p_end:
                    a, b = root(label), root(p_label)
                    if a != b:
                        parent[a] = b
            runs.append((start, end, label))
        previous = runs
    totals = {}
    for label, cells in enumerate(size):
        key = root(label)
        totals[key] = totals.get(key, 0) + cells
    return max(totals.values(), default=0)


def _coverage(plan, swaths):
    """Raster coverage of the area by the swept footprints of every line, with achieved sidelap."""
    case = plan.case
    cell = _cell_m(case.area_width_m, case.area_length_m, plan.footprint_m)
    nx, ny = ceil(case.area_width_m / cell - 1e-9), ceil(case.area_length_m / cell - 1e-9)
    cw, ch = case.area_width_m / nx, case.area_length_m / ny
    rows_m = (np.arange(ny) + 0.5) * ch
    count = np.zeros((ny, nx + 1), np.int32)
    edges = {}
    for number, polygon in swaths:
        rows, places = _crossings(polygon, rows_m)
        if not len(rows):
            continue
        rank = np.arange(len(rows)) - np.maximum.accumulate(
            np.where(np.r_[True, rows[1:] != rows[:-1]], np.arange(len(rows)), 0)
        )
        starts = np.flatnonzero((rank % 2 == 0)[:-1] & (rows[1:] == rows[:-1]))
        lo = np.clip(np.ceil((places[starts] - EDGE_TOLERANCE_M) / cw - 0.5), 0, nx).astype(int)
        hi = np.clip(
            np.floor((places[starts + 1] + EDGE_TOLERANCE_M) / cw - 0.5) + 1, 0, nx
        ).astype(int)
        keep = hi > lo
        np.add.at(count, (rows[starts][keep], lo[keep]), 1)
        np.add.at(count, (rows[starts][keep], hi[keep]), -1)
        left, right = np.full(ny, np.inf), np.full(ny, -np.inf)
        np.minimum.at(left, rows, places)
        np.maximum.at(right, rows, places)
        if number in edges:  # a logged line can have several swaths, split by dropouts
            left, right = np.minimum(left, edges[number][0]), np.maximum(right, edges[number][1])
        edges[number] = (left, right)
    covered = np.cumsum(count[:, :nx], axis=1) > 0
    overlaps = []
    numbers = sorted(
        edges, key=lambda n: next(line.across_m for line in plan.lines if line.number == n)
    )
    for a, b in zip(numbers, numbers[1:]):
        right, left = edges[a][1], edges[b][0]
        both = np.isfinite(right) & np.isfinite(left)
        overlaps.append(100 * (right[both] - left[both]) / plan.footprint_m)
    sidelap = np.concatenate(overlaps) if overlaps else np.zeros(0)
    gaps = int(covered.size - np.count_nonzero(covered))
    return Coverage(
        cw,
        ch,
        100 * (covered.size - gaps) / covered.size,
        gaps * cw * ch,
        _largest_group(~covered) * cw * ch if gaps else 0.0,
        float(sidelap.min()) if len(sidelap) else None,
        float(sidelap.mean()) if len(sidelap) else None,
        covered,
    )


def fly_mission(case: MissionCase) -> MissionResult:
    """Plan the mission, fly every line and turn in the wind, and measure coverage and energy."""
    plan = plan_mission(case)
    psi = radians(case.line_heading_deg)
    ce, se = cos(psi), sin(psi)
    half_width, half_length = case.area_width_m / 2, case.area_length_m / 2

    def wind(time, across, along):
        east, north = wind_mps(
            case.wind, time, (across - half_width) * ce + (along - half_length) * se
        )
        return east * ce - north * se, east * se + north * ce

    legs, paths, tracks, swaths = [], [], [], []
    t, x, y, state = 0.0, 0.0, 0.0, None
    for index, line in enumerate(plan.lines):
        frame = _line_frame(plan, line)
        sign, start = frame[0], frame[1]
        if state is not None:
            x, y = sign * (state[0] - line.across_m), sign * (state[1] - start)
        samples, headings = _fly_line(plan, frame, x, y, t)
        track = SurveyTrack(f"Line {line.number}", 0.0, samples[0].north_m, tuple(samples))
        lane = lane_metrics(track, plan.footprint_m / 2)
        duration = samples[-1].time_s - samples[0].time_s
        tracks.append(track)
        legs.append(
            MissionLeg(
                len(legs) + 1,
                "Line",
                line.number,
                f"{round(line.heading_deg) % 360:03d}°",
                line.heading_deg,
                lane.mean_ground_speed_mps,
                lane.mean_ground_speed_mps * duration,
                duration,
                case.cruise_power_w,
                case.cruise_power_w * duration / 3600,
                lane.peak_abs_m,
            )
        )
        points = tuple((line.across_m + sign * s.east_m, start + sign * s.north_m) for s in samples)
        captured, polygon = _captured(plan, samples, headings, frame, line)
        if polygon is not None:
            swaths.append((line.number, polygon))
        paths.append(FlownPath("Line", line.number, points, captured))
        t = samples[-1].time_s
        if index < len(plan.turns):
            turn = plan.turns[index]
            line_heading = 0.0 if line.outbound else pi
            state, end, turn_points, arc_s, straight_s, distance = _fly_turn(
                plan, turn, line_heading, (*points[-1], line_heading + headings[-1]), t, wind
            )
            energy = (plan.turn_power_w * arc_s + case.cruise_power_w * straight_s) / 3600
            duration = end - t
            following = plan.lines[index + 1]
            legs.append(
                MissionLeg(
                    len(legs) + 1,
                    "Turn",
                    turn.to_line,
                    f"{turn.kind} {turn.side}",
                    following.heading_deg,
                    distance / duration if duration else 0.0,
                    distance,
                    duration,
                    energy * 3600 / duration if duration else plan.turn_power_w,
                    energy,
                    None,
                    arc_s,
                )
            )
            paths.append(FlownPath("Turn", turn.to_line, turn_points))
            t = end
    line_energy = fsum(leg.energy_wh for leg in legs if leg.kind == "Line")
    turn_energy = fsum(leg.energy_wh for leg in legs if leg.kind == "Turn")
    return MissionResult(
        plan,
        tuple(legs),
        tuple(paths),
        tuple(tracks),
        _coverage(plan, swaths),
        fsum(leg.time_s for leg in legs),
        fsum(leg.ground_distance_m for leg in legs),
        fsum(leg.energy_wh for leg in legs),
        line_energy,
        turn_energy,
    )


def legs_csv(legs) -> str:
    """The legs as CSV text with LEG_COLUMNS; numbers keep every digit, so the file reads back exactly."""
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(LEG_COLUMNS)
    for leg in legs:
        writer.writerow(
            [
                "" if value is None else value
                for value in (getattr(leg, name) for name in LEG_COLUMNS)
            ]
        )
    return text.getvalue()


def read_legs_csv(text) -> tuple[MissionLeg, ...]:
    """Legs from legs_csv() text."""
    rows = list(csv.reader(io.StringIO(text)))
    if not rows or tuple(rows[0]) != LEG_COLUMNS:
        raise ValueError("This is not a survey mission legs file.")
    legs = []
    for row in rows[1:]:
        if len(row) != len(LEG_COLUMNS):
            raise ValueError(
                "A row of the survey mission legs file has the wrong number of columns."
            )
        number, kind, line, direction, *values, peak = row
        legs.append(
            MissionLeg(
                int(number),
                kind,
                int(line),
                direction,
                *map(float, values),
                float(peak) if peak else None,
            )
        )
    return tuple(legs)


# Survey scenario files (survey_panel's Save survey scenario…) keep the mission inputs as `mission`.
MISSION_CHOICES = {"wind": WINDS, "strategy": STRATEGIES}
MISSION_LABELS = {name: label for name, label, *_ in INPUT_RANGES} | {
    "line_heading_deg": "Line heading",
    "wind": "Wind field",
    "strategy": "Steering on lines",
}


def mission_settings(case: MissionCase) -> dict:
    """A mission case as a scenario file's `mission` object."""
    return asdict(case)


def _number(value):
    """A JSON number: an int, exact at any size, or a finite float. isfinite() raises OverflowError for an int
    beyond the float range, which JSON reads from a long run of digits; the range checks refuse it."""
    return type(value) is int or (type(value) is float and isfinite(value))


def mission_case_from_settings(settings) -> MissionCase:
    """The MissionCase in a scenario file's `mission` object. Every refusal names the field."""
    if not isinstance(settings, dict):
        raise ValueError("The survey mission inputs (mission) must be an object of named inputs.")
    names = [f.name for f in fields(MissionCase)]
    for key in settings:
        if key not in names:
            raise ValueError(f"Unknown survey mission input mission.{key}.")
    for name in names:
        where = f"Survey mission input mission.{name} ({MISSION_LABELS[name]})"
        if name not in settings:
            raise ValueError(f"{where} is missing.")
        value = settings[name]
        if name in MISSION_CHOICES:
            if not isinstance(value, str) or value not in MISSION_CHOICES[name]:
                raise ValueError(
                    f"{where} must be one of {', '.join(MISSION_CHOICES[name])}; it is {value!r}."
                )
        elif not _number(value):
            raise ValueError(f"{where} must be a number; it is {value!r}.")
    for name, label, low, high, unit in INPUT_RANGES:
        if not low <= settings[name] <= high:
            raise ValueError(
                f"Survey mission input mission.{name} ({label}) must be between {low:,g} and "
                f"{high:,g}{' ' + unit if unit else ''}; it is {settings[name]!r}."
            )
    if not 0 <= settings["line_heading_deg"] < 360:
        raise ValueError(
            "Survey mission input mission.line_heading_deg (Line heading) must be at least 0 and "
            f"below 360 degrees true; it is {settings['line_heading_deg']!r}."
        )
    return MissionCase(
        **{
            name: settings[name] if name in MISSION_CHOICES else float(settings[name])
            for name in names
        }
    )


def check_anchor(anchor, where="The anchor"):
    """(latitude, longitude) in degrees, north and east positive, checked."""
    if not isinstance(anchor, (list, tuple)) or len(anchor) != 2:
        raise ValueError(f"{where} must be a latitude and a longitude.")
    for value, name, limit in ((anchor[0], "latitude", 90), (anchor[1], "longitude", 180)):
        if not _number(value) or abs(value) > limit:
            raise ValueError(
                f"{where}'s {name} must be a number from -{limit} to {limit} degrees; it is {value!r}."
            )
    return float(anchor[0]), float(anchor[1])


def anchor_from_settings(settings):
    """The anchor in a scenario file's `mission_anchor` object, or None when the file has none."""
    if settings is None:
        return None
    keys = {"latitude_deg", "longitude_deg"}
    if not isinstance(settings, dict) or set(settings) != keys:
        raise ValueError(
            "The survey mission anchor (mission_anchor) must hold latitude_deg and longitude_deg, "
            "or be null."
        )
    return check_anchor(
        (settings["latitude_deg"], settings["longitude_deg"]),
        "The survey mission anchor (mission_anchor)",
    )


# Flight-log comparison: measured position fixes beside the plan and the simulated flight (module docstring).
LOG_MIN_FIXES = 10  # fixes on the planned lines needed to assess a log
LOG_DROPOUT_FACTOR = (
    3.0  # an interval over 3 x the median between fixes is a dropout: no swath across it
)
LOG_COURSE_S = (
    0.9  # a fix's course is taken over this long either way: one fix at 1 Hz, about ten at 10 Hz
)
LOG_STRAIGHT_DEG = (
    45.0  # a course within this of the line axis is straight; a run matches lines flown its way
)
LOG_MIN_RUN_M = (
    20.0  # a pass is at least this long: the fixes of a parked aircraft wander by metres
)
LOG_REPEAT_SPACINGS = (
    0.25  # every pass this near a line's centre, in line spacings, counts on it: see _match_lines
)
LOG_BEND_SPACINGS = 0.1  # a way joins or leaves a line at a bend this far out, in line spacings,
LOG_WAY_SLOPE = 0.1  # and at over this slope, about 6°: see _before_way
LOG_EDGE_TOLERANCE_M = (
    0.1  # this close past a line's run-in start or run-out end still counts: see _within_line
)
NO_LINE, IN_TURN = -1, -2  # a fix on a straight run beside no line, and one on no straight run
LOG_COLUMNS = (
    "line_number",
    "logged_fixes_count",
    "excluded_turn_count",
    "excluded_outside_count",
    "excluded_unmatched_count",
    "simulated_max_cross_track_m",
    "logged_max_cross_track_m",
    "simulated_rms_cross_track_m",
    "logged_rms_cross_track_m",
    "simulated_mean_cross_track_m",
    "logged_mean_cross_track_m",
    "simulated_time_on_line_s",
    "logged_time_on_line_s",
    "simulated_coverage_percent",
    "logged_coverage_percent",
    "simulated_gap_area_m2",
    "logged_gap_area_m2",
    "simulated_largest_gap_m2",
    "logged_largest_gap_m2",
    "simulated_sidelap_min_percent",
    "logged_sidelap_min_percent",
    "simulated_sidelap_mean_percent",
    "logged_sidelap_mean_percent",
)


@dataclass(frozen=True)
class LineComparison:
    line_number: int  # 0 for every line pooled
    logged_fixes: int
    simulated_max_m: float
    logged_max_m: float | None  # None when no fix lies on the line
    simulated_rms_m: float
    logged_rms_m: float | None
    simulated_mean_m: float  # signed: right of the planned direction of flight is positive
    logged_mean_m: float | None
    simulated_time_s: float
    logged_time_s: float
    excluded_turn: int = (
        0  # fixes left out: in the turn that leads to the line (after the last line: to it)
    )
    excluded_outside: int = (
        0  # fixes left out: in the line's runs, but before its run-in start or past its run-out end
    )
    excluded_unmatched: int | None = (
        None  # fixes left out: in runs that match no line; for every line pooled only
    )


@dataclass(frozen=True)
class LogComparison:
    source_name: str
    source_sha256: str
    anchor: tuple  # latitude and longitude of the plan's origin, degrees
    origin: tuple  # latitude and longitude of the log's east and north
    fixes: int
    on_lines: int
    dropouts: int
    lines: tuple[LineComparison, ...]  # by line number
    total: LineComparison  # every line pooled
    coverage: Coverage  # of the logged track
    simulated: Coverage  # of the simulated flight
    pieces: tuple  # the logged track as (across m, along m) points, split at dropouts
    simulator: str | None = None  # what wrote the log when no aircraft flew, as Dataset.simulator


def log_positions(dataset):
    """Times (s), east and north (m) of a log's position fixes from its origin, and the origin (lat, lon)."""
    name = dataset.source_name
    signals = {signal.name: signal for signal in dataset.signals}
    if "east_m" not in signals or "north_m" not in signals:
        raise ValueError(
            f"{name} has no position signals (east_m and north_m), so it cannot be compared with "
            "the plan. Use a GPS track, such as a GPX file."
        )
    metadata = dict(dataset.metadata)
    try:
        origin = check_anchor(
            (float(metadata["origin_latitude_deg"]), float(metadata["origin_longitude_deg"]))
        )
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            f"{name} gives positions but not the latitude and longitude of their origin, so they "
            "cannot be placed on the plan."
        ) from None
    east, north = signals["east_m"], signals["north_m"]
    times, e = np.array(east.times_s, float), np.array(east.values, float)
    if tuple(north.times_s) == tuple(east.times_s):
        n = np.array(north.values, float)
    else:  # readers that log east and north apart: north at the east times they share
        keep = (times >= north.times_s[0]) & (times <= north.times_s[-1])
        times, e = times[keep], e[keep]
        n = np.interp(times, north.times_s, north.values)
    return times, e, n, origin


def plan_frame(case, anchor, origin, east, north):
    """Across and along (m) in the mission frame of fixes east and north (m) of a log's origin.

    east_north() gives the origin's place east and north of the anchor, the plan's origin, on the
    anchor's local plane; the sum is then turned by the line heading."""
    de, dn = east_north(anchor[0], anchor[1], origin[0], origin[1])
    e, n = np.asarray(east, float) + de, np.asarray(north, float) + dn
    psi = radians(case.line_heading_deg)
    return e * cos(psi) - n * sin(psi), e * sin(psi) + n * cos(psi)


def _rms(values):
    return float(np.sqrt(np.mean(np.square(values)))) if len(values) else None


def _line_comparison(
    number, simulated, logged, simulated_time, logged_time, turn, outside, unmatched=None
):
    simulated = np.asarray(simulated, float)
    return LineComparison(
        number,
        len(logged),
        float(np.abs(simulated).max()),
        float(np.abs(logged).max()) if len(logged) else None,
        _rms(simulated),
        _rms(logged),
        float(simulated.mean()),
        float(np.mean(logged)) if len(logged) else None,
        float(simulated_time),
        float(logged_time),
        int(turn),
        int(outside),
        unmatched,
    )


def _within_line(plan, along):
    """Whether points lie between a line's run-in start and run-out end, as the dashed lines are drawn.

    Both columns of a log comparison use this window. A simulated line ends exactly at its run-out end, and a log's
    chain of local planes moves a fix by centimetres, so LOG_EDGE_TOLERANCE_M past either end still counts."""
    reach = plan.capture_margin_m + plan.run_in_m + LOG_EDGE_TOLERANCE_M
    along = np.asarray(along, float)
    return (along >= -reach) & (along <= plan.case.area_length_m + reach)


def _straight_runs(times, across, along, dropout):
    """A log's straight runs as (first, end, way): fixes first to end - 1, flown along the line heading (way 1) or
    against it (way -1).

    A fix's course runs from the last fix at least LOG_COURSE_S before it to the first one as long after it, never
    across a dropout. So noise or rounding that sets single fixes of a fast log back does not turn it. Consecutive
    fixes that move the same way along the lines, with no dropout between them, make one stretch: a turn of 90° or more
    reverses the course's along part and so ends it. A stretch's run goes from its first to its last fix whose course
    lies within LOG_STRAIGHT_DEG of the line axis, so a steep intercept inside it stays on it. Fixes outside every run
    are in a turn."""
    count = len(across)
    piece = np.concatenate([[0], np.cumsum(dropout)])
    before = np.searchsorted(times, times - LOG_COURSE_S, "right") - 1
    after = np.searchsorted(times, times + LOG_COURSE_S)
    before = np.maximum(before, np.searchsorted(piece, piece))  # the first fix after a dropout
    after = np.minimum(after, np.searchsorted(piece, piece, "right") - 1)  # the last one before
    dc, du = across[after] - across[before], along[after] - along[before]
    way = np.sign(du).astype(
        int
    )  # 0 for a fix with no course: alone between dropouts, or standing still
    straight = (way != 0) & (np.abs(du) >= cos(radians(LOG_STRAIGHT_DEG)) * np.hypot(dc, du))
    key = np.where(way != 0, 2 * piece + (way > 0), -1)
    bounds = [0, *(np.flatnonzero(np.diff(key)) + 1).tolist(), count]
    runs = []
    for first, end in zip(bounds, bounds[1:]):
        found = np.flatnonzero(straight[first:end])
        if len(found):
            runs.append((first + int(found[0]), first + int(found[-1]) + 1, int(way[first])))
    return runs


def _survey_passes(lines, weights, count):
    """Which passes of a log are the survey itself, given the line and the weight of each pass as flown.

    They are the series that takes the most of the plan's count lines, each once and in the plan's order, with the
    fewest breaks, where other passes lie between two of them. The survey's own passes follow each other directly. A
    way out beside the first line or a way home beside the last has the survey's pass of that line in between, so it
    takes no line's place, however near to the line it runs. Of series that are equal in both, the heaviest is taken."""
    nothing = (0, 0, 0.0), ()  # the lines taken, minus the breaks, the weight; the passes
    best = [nothing] * (count + 1)  # for each line, the best series on the lines before it
    ended = nothing  # the best series that ends with the pass before
    for number, (line, weight) in enumerate(zip(lines, weights)):
        ways = []
        for (taken, breaks, total), series in (best[line], ended):
            if not series or lines[series[-1]] < line:
                breaks -= bool(series) and series[-1] != number - 1
                ways.append(((taken + 1, breaks, total + weight), (*series, number)))
        ended = max(ways)
        best[line + 1 :] = [max(item, ended) for item in best[line + 1 :]]
    return best[-1][1]


def _before_way(path):
    """How many fixes of a path flown on a line come before a straight way leads off from it: all where none does.

    path holds each fix's offset from the line's centre and its along, both in line spacings. The way starts at the
    last bend: the fix over LOG_BEND_SPACINGS from the straight line between the bend before it and the path's end.
    It leads away from the line, by as far as it moves across from the bend, so a way across the line counts whole, and
    at a slope over LOG_WAY_SLOPE, so a slow drift, or a survey beside a wrong anchor, is no way."""
    bend = 0
    while True:
        across, along = (path[bend:] - path[bend]).T
        chord = max(hypot(across[-1], along[-1]), 1e-9)
        away = np.abs(across * along[-1] - along * across[-1]) / chord
        if away.max() <= LOG_BEND_SPACINGS:
            break
        bend += int(away.argmax())
    end, turn = path[-1, 0], path[bend, 0]
    off = abs(end - turn) if abs(end) > abs(turn) else 0.0
    steep = off > LOG_WAY_SLOPE * abs(path[-1, 1] - path[bend, 1])
    return bend + 1 if bend and steep and off > LOG_BEND_SPACINGS else len(path)


def _flown_on_line(path, begun, goes_on, area):
    """Which fixes of a pass were flown on its line, as a slice: a straight way out of the line or into it is left out.

    path is as for _before_way(), with along on the line's way, and area holds the along of the area's two edges, with
    their capture margins, on that way. Nothing is left out at the start of a pass that has begun as planned, after the line before, because its
    turn may end late, nor at the end of one that goes_on as planned. A way into the line that ends before the area
    stays too, like the run-in of any other line. Offsets count from where the line was flown, the median of the
    fixes within half a spacing of its centre, when three quarters of those lie within LOG_BEND_SPACINGS of it: so a
    line flown to one side leaves as much room for a way as one flown on its centre, and one that drifts across its
    half spacing, flown at no one offset, keeps its centre. A way out that begins past the area stays only if the
    pass ends within half a spacing of both, like the run-out of any other line."""
    beside = path[np.abs(path[:, 0]) <= 0.5, 0]
    middle = np.median(beside)
    flown = middle if np.percentile(np.abs(beside - middle), 75) <= LOG_BEND_SPACINGS else 0.0
    leaves = max(abs(path[-1, 0]), abs(path[-1, 0] - flown)) > 0.5  # the pass ends off the line
    path = path - (flown, 0.0)
    near = np.flatnonzero(np.abs(path[:, 0]) <= 0.5)
    came, left = int(near[0]), int(near[-1])
    start, stop = 0, len(path)
    if not goes_on:
        ahead = path[came : left + 2]
        count = _before_way(ahead)
        if count < len(ahead) and (leaves or path[came + count - 1, 1] < area[1]):
            stop = came + count
    if not begun:
        back = path[max(came - 1, 0) : stop][::-1]
        count = _before_way(back)
        if count < len(back) and path[stop - count, 1] > area[0]:
            start = stop - count
    return slice(start, stop)


def _leads_across(offset):
    """Whether a run, by its fixes' offset from a line's centre in line spacings, leads straight across the line
    instead of along it: from the first fifth of its fixes to the last the median offset changes steadily, by over
    half a spacing."""
    if len(offset) < 5:
        return False
    medians = [np.median(fifth) for fifth in np.array_split(offset, 5)]
    steady = np.linspace(medians[0], medians[-1], 5)
    return abs(medians[-1] - medians[0]) > 0.5 and (
        np.abs(medians - steady).max() <= LOG_BEND_SPACINGS
    )


def _line_passes(plan, times, across, along, dropout):
    """Every fix's owner as its own straight run tells it, and the passes of lines, each as its line and its fixes.

    A run goes to the line flown its way that has the most of its fixes beside it: within half a spacing of its
    centre, and between the lines' ends, because the ways out and home are straight too. Runs on one line with only a
    dropout between them are one pass of it. A pass that moves less than LOG_MIN_RUN_M along the lines is none: the
    fixes of a parked aircraft wander."""
    owner = np.full(len(along), IN_TURN)
    inside = _within_line(plan, along)
    runs = []  # [line, first fix, end]
    for first, end, way in _straight_runs(times, across, along, dropout):
        within = across[first:end][inside[first:end]]
        beside = [
            np.count_nonzero(np.abs(within - line.across_m) <= plan.spacing_m / 2)
            if line.outbound == (way > 0)
            else 0
            for line in plan.lines
        ]
        line = int(np.argmax(beside)) if any(beside) else NO_LINE
        owner[first:end] = line
        if runs and runs[-1][0] == line and dropout[runs[-1][2] - 1 : first].any():
            runs[-1][2] = end
        else:
            runs.append([line, first, end])
    passes = []
    for line, first, end in runs:
        fixes = first + np.flatnonzero(owner[first:end] == line)
        if np.ptp(along[fixes]) < LOG_MIN_RUN_M:
            owner[fixes] = IN_TURN
        elif line != NO_LINE:
            passes.append((line, fixes))
    return owner, passes


def _follows_plan(plan, times, passes, counted):
    """For each pass, whether it has begun as planned and whether it goes on as planned: whether the counted pass
    before it lies on the plan's line before, and the counted pass after it on the next line, each within the time
    that two circles at the plan's radius and twice the way across to that line take."""

    def next_line(earlier, later):
        (line, fixes), (following, later_fixes) = earlier, later
        if following != line + 1:
            return False
        turn = plan.turns[line]
        pause_m = plan.case.airspeed_mps * (times[later_fixes[0]] - times[fixes[-1]])
        return pause_m <= 2 * (2 * pi * turn.radius_m + turn.span_m)

    order = sorted(counted)
    begun, goes_on = [], []
    for number, item in enumerate(passes):
        before = [k for k in order if k < number]
        after = [k for k in order if k > number]
        begun.append(bool(before) and next_line(passes[before[-1]], item))
        goes_on.append(bool(after) and next_line(item, passes[after[0]]))
    return begun, goes_on


def _match_lines(plan, times, across, along, dropout):
    """The line each fix of a log belongs to, as its index in the flight order: NO_LINE on a straight run beside no
    line, IN_TURN in a turn or parked.

    The passes of lines (_line_passes) are judged (_judge_passes) again until the passes that count stay the same, and
    every pass is judged each time, so each follows only passes of their lines. Where they go round instead, as in a
    log that zigzags over the area, only the passes that count every time do. A way home that crosses the plan's line before is no pass of it, so the way
    back after it was not flown as planned. A worse attempt at a line that does not count is still a pass of it."""
    owner, passes = _line_passes(plan, times, across, along, dropout)
    counted, seen = set(range(len(passes))), []
    for _ in range(len(passes) + 1):  # the passes that count repeat long before that
        judged, refused = _judge_passes(plan, times, owner.copy(), passes, across, along, counted)
        now = set(range(len(passes))) - set(refused)
        if now == counted:
            break
        if now in seen:  # they go round: only those that count every time do
            counted = set.intersection(*seen[seen.index(now) :], counted)
            judged, _ = _judge_passes(plan, times, owner.copy(), passes, across, along, counted)
            break
        seen.append(counted)
        counted = now
    return judged


def _judge_passes(plan, times, owner, passes, across, along, counted):
    """Which fixes of the passes count on their lines, marked in owner as for _match_lines(), and which passes are none
    of their lines: the numbers of those that are too short, lie off the line or lead across it. Each pass follows
    the counted passes around it (_follows_plan).

    A pass that follows the plan's line before, and is followed by the next one, was flown as planned.
    It counts as it is: a turn may end late, and wind may carry the aircraft off its line. Elsewhere the survey was
    broken off or taken up again, or the pass is a way out or home. There a straight way into or out of the line is
    left out (_flown_on_line). And a pass that leads straight across its line (_leads_across) does not count, unless
    it lies beside the line all over the area and its capture margins, and no other pass flies along that line: then
    the survey itself may lie at an angle to the plan. The median offset of every pass must lie within half a spacing, and it must move LOG_MIN_RUN_M along
    the line within the area: one that circles near a line's end flies no line.

    The survey's own pass of each line counts, however far off it was flown: hiding it would hide the error. So does
    every other pass with three quarters of its fixes within LOG_REPEAT_SPACINGS of its line, because lines are flown
    again. One farther off counts only if at most half of its fixes lie beside a pass of the line that counts already.
    Otherwise it is the way out or home, or a worse attempt."""
    begun_as_planned, goes_on_as_planned = _follows_plan(plan, times, passes, counted)
    inside = _within_line(plan, along)
    edges = np.array([-plan.capture_margin_m, plan.case.area_length_m + plan.capture_margin_m])
    found = []  # each pass: its line and fixes, the along and the offset of those flown on it,
    crosses = []  # whether it leads straight across the line,
    numbers = []  # and its number
    refused = []
    for number, (line, fixes) in enumerate(passes):
        within = fixes[inside[fixes]]
        way = 1 if plan.lines[line].outbound else -1
        offset = (across[within] - plan.lines[line].across_m) / plan.spacing_m
        path = np.column_stack((offset, way * along[within] / plan.spacing_m))
        area = np.sort(way * edges) / plan.spacing_m
        begun, goes_on = begun_as_planned[number], goes_on_as_planned[number]
        first = not any(k < number for k in counted)
        last = not any(k > number for k in counted)
        part = _flown_on_line(path, begun, goes_on, area)
        as_planned = (begun or (first and line == 0)) and (
            goes_on or (last and line == len(plan.lines) - 1)
        )
        leads = not as_planned and _leads_across(offset)
        beside = path[np.abs(offset) <= 0.5, 1]
        covered = along[within[part]]
        over = covered[(covered >= edges[0]) & (covered <= edges[1])]
        if (
            len(over) == 0
            or np.ptp(over) < LOG_MIN_RUN_M
            or abs(np.median(offset[part])) > 0.5
            or (leads and (beside[0] > area[0] or beside[-1] < area[1]))
        ):
            owner[fixes] = NO_LINE
            refused.append(number)
            continue
        if part.start:
            owner[fixes[fixes < within[part.start]]] = NO_LINE
        if part.stop < len(within):
            owner[fixes[fixes >= within[part.stop]]] = NO_LINE
        found.append((line, fixes, covered, offset[part]))
        crosses.append(leads)
        numbers.append(number)
    flown = {line for (line, *_), leads in zip(found, crosses) if not leads}
    for (line, fixes, *_), leads, number in zip(found, crosses, numbers):
        if leads and line in flown:
            owner[fixes] = NO_LINE
            refused.append(number)
    found = [item for item, leads in zip(found, crosses) if not (leads and item[0] in flown)]
    # Of two passes of a line that fit as well, the longer one and the one that lies beside its line as most passes do
    # weighs more: a wrong anchor moves the whole survey alike.
    offsets = np.array([np.median(offset) for *_, offset in found])
    lengths = np.array([np.ptp(covered) for _, _, covered, _ in found])
    weights = lengths * (1 - np.abs(offsets - np.median(offsets))) if found else ()
    survey = _survey_passes([line for line, *_ in found], weights, len(plan.lines))
    far = [np.percentile(np.abs(offset), 75) > LOG_REPEAT_SPACINGS for *_, offset in found]
    flown = [[] for _ in plan.lines]  # the stretches of each line that its passes cover
    # The survey's own passes first, then the near ones, then those far off.
    for number in sorted(range(len(found)), key=lambda k: (k not in survey, far[k])):
        line, fixes, covered, _ = found[number]
        if far[number]:
            again = np.any(
                [(low <= covered) & (covered <= high) for low, high in flown[line]], axis=0
            )
            if 2 * np.count_nonzero(again) > len(covered):
                owner[fixes] = NO_LINE
                continue
        flown[line].append((covered.min(), covered.max()))
    return owner, refused


def _log_swaths(plan, across, along, line_of, sweep):
    """Footprint quadrilaterals between consecutive fixes on a line, clipped to the capture margins."""
    case, half = plan.case, plan.footprint_m / 2
    low, high = -plan.capture_margin_m, case.area_length_m + plan.capture_margin_m
    vc, vu = np.diff(across), np.diff(along)
    length = np.hypot(vc, vu)
    sweep = sweep & (length > 0)
    uc, uu = (
        np.where(sweep, vc / np.where(sweep, length, 1), 0),
        np.where(sweep, vu / np.where(sweep, length, 1), 0),
    )
    dc, du = (
        np.zeros(len(across)),
        np.zeros(len(across)),
    )  # each fix's direction: its swept segments' mean
    for target, unit in ((dc, uc), (du, uu)):
        target[:-1] += unit
        target[1:] += unit
    swaths = []
    for k in np.flatnonzero(sweep).tolist():
        u0, u1 = along[k], along[k + 1]
        if u1 != u0:
            s0, s1 = sorted(((low - u0) / (u1 - u0), (high - u0) / (u1 - u0)))
            s0, s1 = max(0.0, s0), min(1.0, s1)
        else:
            s0, s1 = (0.0, 1.0) if low <= u0 <= high else (1.0, 0.0)
        if s1 <= s0:
            continue
        ends = []
        for s in (s0, s1):
            c, u = across[k] + s * vc[k], u0 + s * vu[k]
            ac = (1 - s) * dc[k] + s * dc[k + 1]
            au = (1 - s) * du[k] + s * du[k + 1]
            norm = hypot(ac, au)
            ac, au = (ac / norm, au / norm) if norm > 1e-9 else (uc[k], uu[k])
            ends.append(
                (c, u, half * au, -half * ac)
            )  # the right of the direction (ac, au) is (au, -ac)
        (c0, w0, r0c, r0u), (c1, w1, r1c, r1u) = ends
        swaths.append(
            (
                plan.lines[line_of[k]].number,
                (
                    np.array([c0 - r0c, c1 - r1c, c1 + r1c, c0 + r0c]),
                    np.array([w0 - r0u, w1 - r1u, w1 + r1u, w0 + r0u]),
                ),
            )
        )
    return swaths


def compare_log(result: MissionResult, dataset, anchor=None) -> LogComparison:
    """Compare a flight log's measured position fixes with the planned lines and the simulated flight.

    Fixes go to lines by flight sequence, not by position alone. The log splits into straight runs at its turns
    (_straight_runs), and each run goes to the line flown its way that has most of its fixes beside it, or to none
    (_match_lines). A line keeps its runs' fixes between its run-in start and run-out end, and its simulated columns
    use the same window (_within_line). So a perfect log of the simulated flight gives the simulated numbers of every
    line that was flown within about half a spacing of its centre. Each line counts the fixes it left out, and why.

    anchor: the plan's origin as (latitude, longitude) in degrees; None takes the log's origin."""
    plan, case = result.plan, result.plan.case
    name = dataset.source_name
    times, east, north, origin = log_positions(dataset)
    anchor = origin if anchor is None else check_anchor(anchor)
    across, along = plan_frame(case, anchor, origin, east, north)
    width, length = case.area_width_m, case.area_length_m
    away = np.hypot(
        np.maximum(np.maximum(-across, across - width), 0),
        np.maximum(np.maximum(-along, along - length), 0),
    )
    if away.min() > 0:
        raise ValueError(
            f"{name} lies entirely outside the survey area: with the anchor at {anchor[0]:.7f}°, "
            f"{anchor[1]:.7f}°, its nearest fix is {away.min():,.0f} m from the area. Check the anchor "
            "(the area's start-left corner) and the line heading."
        )
    dt = np.diff(times)
    positive = dt[dt > 0]
    dropout = dt > LOG_DROPOUT_FACTOR * (float(np.median(positive)) if len(positive) else 0.0)
    centres = np.array([line.across_m for line in plan.lines])
    ways = np.array([1 if line.outbound else -1 for line in plan.lines])
    owner = _match_lines(plan, times, across, along, dropout)
    inside = _within_line(plan, along)
    line_of = np.where(inside, owner, NO_LINE)
    count = int((line_of >= 0).sum())
    if count < LOG_MIN_FIXES:
        raise ValueError(
            f"{name} is too short to assess: {count} of its {len(times)} fixes lie on the planned "
            f"lines (on a straight run of at least {LOG_MIN_RUN_M:.0f} m flown the line's way, between its "
            "run-in start and run-out end), "
            f"and Studio needs at least {LOG_MIN_FIXES}."
        )
    # A turn's fixes count against the line it leads to, as in the legs; fixes after the last line, against it.
    later = np.where(owner >= 0, np.arange(len(times)), len(times))
    later = np.minimum.accumulate(later[::-1])[::-1]
    turn_line = np.where(
        later < len(times), owner[np.minimum(later, len(times) - 1)], owner[owner >= 0][-1]
    )
    turns = np.bincount(turn_line[owner == IN_TURN], minlength=len(plan.lines))
    outside = np.bincount(owner[(owner >= 0) & ~inside], minlength=len(plan.lines))
    on = np.maximum(line_of, 0)
    signed = (across - centres[on]) * ways[on]
    stay = (line_of[:-1] >= 0) & (line_of[:-1] == line_of[1:])
    lines, simulated_all, logged_all = [], [], []
    for index, line in enumerate(plan.lines):
        samples = result.line_tracks[index].samples
        sign, start = _line_frame(plan, line)[:2]
        kept = _within_line(
            plan, [start + sign * s.north_m for s in samples]
        )  # the logged fixes' window
        simulated = np.array([s.cross_track_m for s in samples])[kept]
        logged = signed[line_of == index]
        simulated_all.append(simulated)
        logged_all.append(logged)
        lines.append(
            _line_comparison(
                line.number,
                simulated,
                logged,
                fsum(np.diff([s.time_s for s in samples])[kept[:-1] & kept[1:]]),
                fsum(dt[stay & (line_of[:-1] == index)]),
                turns[index],
                outside[index],
            )
        )
    lines.sort(key=lambda item: item.line_number)
    total = _line_comparison(
        0,
        np.concatenate(simulated_all),
        np.concatenate(logged_all),
        fsum(item.simulated_time_s for item in lines),
        fsum(item.logged_time_s for item in lines),
        turns.sum(),
        outside.sum(),
        np.count_nonzero(owner == NO_LINE),
    )
    coverage = _coverage(plan, _log_swaths(plan, across, along, line_of, stay & ~dropout))
    points = list(zip(across.tolist(), along.tolist()))
    cuts = [0, *(np.flatnonzero(dropout) + 1).tolist(), len(points)]
    pieces = tuple(tuple(points[a:b]) for a, b in zip(cuts, cuts[1:]) if b - a >= 2)
    return LogComparison(
        name,
        dataset.source_sha256,
        anchor,
        origin,
        len(times),
        count,
        int(dropout.sum()),
        tuple(lines),
        total,
        coverage,
        result.coverage,
        pieces,
        dataset.simulator,
    )


def log_comparison_csv(comparison: LogComparison) -> str:
    """Per line, then `all` for every line with the coverage: LOG_COLUMNS, every digit kept, blank for none."""
    text = io.StringIO(newline="")
    writer = csv.writer(text)
    writer.writerow(LOG_COLUMNS)
    for item in (*comparison.lines, comparison.total):
        row = [
            "all" if item.line_number == 0 else item.line_number,
            item.logged_fixes,
            item.excluded_turn,
            item.excluded_outside,
            item.excluded_unmatched,
        ]
        for name in ("max", "rms", "mean"):
            row += [getattr(item, f"simulated_{name}_m"), getattr(item, f"logged_{name}_m")]
        row += [item.simulated_time_s, item.logged_time_s]
        for name in (
            "coverage_percent",
            "gap_area_m2",
            "largest_gap_m2",
            "sidelap_min_percent",
            "sidelap_mean_percent",
        ):
            row += (
                [getattr(comparison.simulated, name), getattr(comparison.coverage, name)]
                if item.line_number == 0
                else [None, None]
            )
        writer.writerow(["" if value is None else value for value in row])
    return text.getvalue()
