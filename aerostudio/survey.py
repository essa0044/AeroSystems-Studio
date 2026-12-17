"""Kinematic wind-triangle experiment over straight civilian survey lines.

Local flat frame: east and north in metres. Lane centre lines run due north.
True heading h increases clockwise from north. Wind components point *toward*
east/north, in m/s. For constant airspeed V the ground velocity is
(V sin(h) + wind_east, V cos(h) + wind_north).

Steering strategies. The crab angle h_c = asin(-wind_east/V) is the northbound
heading that cancels the local eastward wind. Every correcting strategy assumes
perfect knowledge of the local wind.
- Heading hold sets h = 0.
- Wind correction (ideal) sets h = h_c at every instant.
- Gradual wind correction starts at h = 0 and follows h_c through a first-order
  response, dh/dt = (h_c - h) / HEADING_RESPONSE_S.
- Line tracking steers back to the lane. It aims at a point on the lane
  LINE_LOOKAHEAD_M ahead: h_cmd = h_c + atan2(-e, L), where e is the cross-track
  error east of the lane and L = 150 m. It starts at h = 0 and follows h_cmd
  through the same first-order response, limited to a standard-rate turn of
  MAX_TURN_RATE_DEG_S = 3 deg/s. The crab term is computed for the lane
  direction, so it cancels the wind exactly only on the lane. The response time,
  lookahead and rate limit are teaching assumptions, not measured autopilot data.

Wind fields are prescribed. WIND_PEAK_EAST_MPS gives the largest eastward
component each field can reach; a case is rejected unless that peak stays below
the airspeed, because no heading could then hold a northbound line.

Each aircraft samples the wind field at its own position. Samples are one
second apart. The first three strategies use a one-second explicit trapezoidal
(Heun) step. Line tracking reacts faster than the gradual response, so it uses
0.25 s Heun substeps between samples. Over 300 s every strategy and wind field
stays within 0.1 m of a fourth-order Runge-Kutta reference with a 0.05 s step
(tests/test_survey.py); a 0.01 s reference step changes that reference by less
than 1e-8 m.

Cross-track error is signed east of the aircraft's own line. The pooled
max/RMS values on SurveyResult include all aircraft and every sample including
t = 0. lane_metrics() reports the same quantities per aircraft, with tolerance
crossing times interpolated linearly between samples, and a settling time that
needs the error to stay inside the tolerance (settling_dwell_s). Survey layouts only set
initial offsets. Every track evolves independently under the same
fixed-altitude, constant-airspeed assumptions.
"""

from dataclasses import dataclass, replace
from math import asin, atan2, cos, degrees, fsum, hypot, isfinite, radians, sin, sqrt, tanh, tau


STRATEGIES = ("Heading hold", "Wind correction", "Gradual wind correction", "Line tracking")
WINDS = ("Calm", "Steady crosswind", "Variable wind", "Sheared crosswind")
LAYOUTS = ("Solo", "Line abreast", "Staggered")
STEP_S = 1.0
HEADING_RESPONSE_S = 8.0
LINE_TRACKING_STEP_S = 0.25
LINE_LOOKAHEAD_M = 150.0
MAX_TURN_RATE_DEG_S = 3.0
# A track counts as settled once its error stays inside the tolerance for this
# long to the end of the run: two heading time constants. The variable wind needs
# a full cycle of its gusts (60 s eastward and 45 s northward realign every 180 s),
# because a slow gust can carry the error back out after a shorter stay.
SETTLE_DWELL_S = 2 * HEADING_RESPONSE_S
WIND_CYCLE_S = {"Variable wind": 180.0}
# Largest |wind_east| of each field in m/s. The sheared field approaches 8 m/s
# far east of the origin without reaching it. Bump WIND_LAW_VERSION whenever a
# wind law in _wind changes. Scenario files of schema 2 record it through
# model_parameters(); schema 1 files predate it and carry no model settings.
WIND_PEAK_EAST_MPS = {
    "Calm": 0.0,
    "Steady crosswind": 6.0,
    "Variable wind": 8.0,
    "Sheared crosswind": 8.0,
}
WIND_LAW_VERSION = 1
COMPARISON_COLUMNS = (
    "strategy",
    "aircraft",
    "time_s",
    "east_m",
    "north_m",
    "heading_deg",
    "wind_east_mps",
    "wind_north_mps",
    "cross_track_m",
    "aircraft_peak_cross_track_m",
    "aircraft_rms_cross_track_m",
)


@dataclass(frozen=True)
class SurveyCase:
    strategy: str = "Heading hold"
    wind: str = "Steady crosswind"
    layout: str = "Solo"
    airspeed_mps: float = 35.0
    duration_s: int = 90
    spacing_m: float = 100.0


@dataclass(frozen=True)
class SurveySample:
    time_s: int
    east_m: float
    north_m: float
    heading_deg: float
    wind_east_mps: float
    wind_north_mps: float
    airspeed_mps: float
    groundspeed_mps: float
    cross_track_m: float


@dataclass(frozen=True)
class SurveyTrack:
    name: str
    lane_east_m: float
    start_north_m: float
    samples: tuple[SurveySample, ...]


@dataclass(frozen=True)
class SurveyResult:
    case: SurveyCase
    tracks: tuple[SurveyTrack, ...]
    max_cross_track_m: float  # pooled over all aircraft
    rms_cross_track_m: float  # pooled over all aircraft and samples, including t = 0

    @property
    def track_max_cross_track_m(self) -> tuple[float, ...]:
        """Peak absolute lane error of each aircraft in m, in track order."""
        return tuple(max(abs(s.cross_track_m) for s in track.samples) for track in self.tracks)

    @property
    def track_rms_cross_track_m(self) -> tuple[float, ...]:
        """RMS lane error of each aircraft in m over its own samples, including t = 0."""
        return tuple(
            sqrt(sum(s.cross_track_m**2 for s in track.samples) / len(track.samples))
            for track in self.tracks
        )


@dataclass(frozen=True)
class LaneMetrics:
    """Lane keeping of one aircraft. Distances in m, times in s, speeds in m/s."""

    tolerance_m: float
    peak_abs_m: float
    rms_m: float
    final_m: float
    time_outside_s: float
    settling_time_s: float | None
    inside_since_s: (
        float | None
    )  # when the error last entered the tolerance; None if outside at the end
    mean_ground_speed_mps: float
    along_track_m: float


def model_parameters():
    """Constants recorded with scenario files to detect changes in the model."""
    return {
        "step_s": STEP_S,
        "heading_response_s": HEADING_RESPONSE_S,
        "line_tracking_step_s": LINE_TRACKING_STEP_S,
        "line_tracking_lookahead_m": LINE_LOOKAHEAD_M,
        "line_tracking_turn_rate_deg_s": MAX_TURN_RATE_DEG_S,
        "wind_law_version": WIND_LAW_VERSION,
    }


def _validate(case):
    if not isinstance(case, SurveyCase):
        raise ValueError("Expected a survey case.")
    for selected, options, label in (
        (case.strategy, STRATEGIES, "strategy"),
        (case.wind, WINDS, "wind"),
        (case.layout, LAYOUTS, "layout"),
    ):
        if selected not in options:
            raise ValueError(f"Unknown survey {label}: {selected!r}")
    if type(case.duration_s) is not int or not 10 <= case.duration_s <= 300:
        raise ValueError("Survey duration must be a whole number between 10 and 300 seconds.")
    if type(case.airspeed_mps) not in (int, float) or not 15 <= case.airspeed_mps <= 75:
        raise ValueError("Survey airspeed must be between 15 and 75 m/s.")
    if type(case.spacing_m) not in (int, float) or not 10 <= case.spacing_m <= 500:
        raise ValueError("Survey lane spacing must be between 10 and 500 metres.")
    peak = WIND_PEAK_EAST_MPS[case.wind]
    if peak >= case.airspeed_mps:
        raise ValueError(
            f"The {case.wind.lower()} field reaches {peak:g} m/s toward the east, which is not below "
            f"the {case.airspeed_mps:g} m/s airspeed. No heading can then hold a northbound lane. "
            f"Choose an airspeed above {peak:g} m/s."
        )


def _wind(preset, t, east_m):
    if preset == "Calm":
        return 0.0, 0.0
    if preset == "Steady crosswind":
        return 6.0, 0.0
    if preset == "Sheared crosswind":
        return 5.0 + 3.0 * tanh(east_m / 120.0), 0.0
    # Smooth reproducible example: eastward wind with a small north/south oscillation.
    return 5.0 + 3.0 * sin(tau * t / 60), 1.5 * sin(tau * t / 45)


def _crab_angle(wind_east, airspeed):
    """Northbound heading in radians that cancels the eastward wind."""
    if abs(wind_east) >= airspeed:
        raise ValueError(
            f"The local eastward wind of {wind_east:.2f} m/s is not below the {airspeed:g} m/s airspeed."
        )
    return asin(-wind_east / airspeed)


def wind_mps(preset, time_s, east_m):
    """Wind of a field toward east and north in m/s, at a time in s and an east position in m."""
    return _wind(preset, time_s, east_m)


def lane_velocity(
    strategy, airspeed_mps, wind_cross_mps, wind_along_mps, cross_track_m, response_heading
):
    """Ground velocity and heading of one steering strategy on a lane, in the lane's own frame.

    The frame is the module's northbound lane: along the lane is "north" and cross-track
    is to the right of travel ("east"). Wind components point toward those axes, the
    cross-track error is positive to the right and headings are in radians from the lane
    direction, clockwise. Returns (cross speed, along speed, heading rate, heading).
    survey_mission flies lanes in any direction through this function.
    """
    heading_rate = 0.0
    if strategy == "Heading hold":
        heading = 0.0
    elif strategy == "Wind correction":
        heading = _crab_angle(wind_cross_mps, airspeed_mps)
    elif strategy == "Gradual wind correction":
        heading = response_heading
        heading_rate = (_crab_angle(wind_cross_mps, airspeed_mps) - heading) / HEADING_RESPONSE_S
    else:
        heading = response_heading
        command = _crab_angle(wind_cross_mps, airspeed_mps) + atan2(
            -cross_track_m, LINE_LOOKAHEAD_M
        )
        limit = radians(MAX_TURN_RATE_DEG_S)
        heading_rate = max(-limit, min(limit, (command - heading) / HEADING_RESPONSE_S))
    cross_speed = (
        0.0 if strategy == "Wind correction" else airspeed_mps * sin(heading) + wind_cross_mps
    )
    along_speed = airspeed_mps * cos(heading) + wind_along_mps
    return cross_speed, along_speed, heading_rate, heading


def _motion(case, t, east_m, response_heading, lane_east_m=0.0):
    wind_east, wind_north = _wind(case.wind, t, east_m)
    return (
        *lane_velocity(
            case.strategy,
            case.airspeed_mps,
            wind_east,
            wind_north,
            east_m - lane_east_m,
            response_heading,
        ),
        wind_east,
        wind_north,
    )


def _substeps(case, t, state, first, lane_east_m):
    """Advance line tracking by one sample interval with Heun substeps.

    Increments are summed with fsum, so uniform motion (calm air) reproduces the
    one-step result of the other strategies to the last bit.
    """
    dt = LINE_TRACKING_STEP_S
    east, north, heading = state
    ve, vn, dh = first
    increments = ([], [], [])
    for k in range(round(STEP_S / dt)):
        if k:
            ve, vn, dh, *_ = _motion(case, t + k * dt, east, heading, lane_east_m)
        next_ve, next_vn, next_dh, *_ = _motion(
            case, t + (k + 1) * dt, east + dt * ve, heading + dt * dh, lane_east_m
        )
        steps = (0.5 * (ve + next_ve) * dt, 0.5 * (vn + next_vn) * dt, 0.5 * (dh + next_dh) * dt)
        east, north, heading = east + steps[0], north + steps[1], heading + steps[2]
        for collected, step in zip(increments, steps):
            collected.append(step)
    return tuple(start + fsum(collected) for start, collected in zip(state, increments))


def _track(case, number, start_east, start_north):
    east, north, response_heading = start_east, start_north, 0.0
    samples = []
    for t in range(case.duration_s + 1):
        ve, vn, dh, h, we, wn = _motion(case, t, east, response_heading, start_east)
        samples.append(
            SurveySample(
                t,
                east,
                north,
                degrees(h) % 360,
                we,
                wn,
                case.airspeed_mps,
                hypot(ve, vn),
                east - start_east,
            )
        )
        if t < case.duration_s and case.strategy == "Line tracking":
            east, north, response_heading = _substeps(
                case, t, (east, north, response_heading), (ve, vn, dh), start_east
            )
        elif t < case.duration_s:
            # Heun integration with dt = 1 s. Sample the predicted wind separately
            # for each aircraft so a lateral gradient can affect lane spacing.
            next_ve, next_vn, next_dh, *_ = _motion(case, t + 1, east + ve, response_heading + dh)
            east += 0.5 * (ve + next_ve)
            north += 0.5 * (vn + next_vn)
            response_heading += 0.5 * (dh + next_dh)
    return SurveyTrack(f"Aircraft {number}", start_east, start_north, tuple(samples))


def run_survey(case: SurveyCase) -> SurveyResult:
    _validate(case)
    if case.layout == "Solo":
        starts = [(0.0, 0.0)]
    else:
        offset = case.spacing_m / 2
        starts = [(-offset, 0.0), (offset, -offset if case.layout == "Staggered" else 0.0)]

    tracks = tuple(_track(case, i, *start) for i, start in enumerate(starts, start=1))
    errors = [s.cross_track_m for track in tracks for s in track.samples]
    return SurveyResult(
        case, tracks, max(map(abs, errors)), sqrt(sum(e * e for e in errors) / len(errors))
    )


def compare_strategies(case: SurveyCase) -> dict[str, SurveyResult]:
    """Run every strategy with the case's airspeed, layout, spacing, wind field and duration.

    Only the strategy differs, so the starting positions and the wind field are
    identical. Under shear the sampled wind still differs where the tracks part.
    """
    _validate(case)
    return {strategy: run_survey(replace(case, strategy=strategy)) for strategy in STRATEGIES}


def _outside(t0, e0, t1, e1, tolerance):
    """Sub-intervals of [t0, t1] where the linearly interpolated |e| exceeds the tolerance."""
    spans = []
    for sign in (1.0, -1.0):
        a, b = sign * e0 - tolerance, sign * e1 - tolerance
        if a > 0 and b > 0:
            spans.append((t0, t1))
        elif a > 0 or b > 0:
            crossing = t0 + (t1 - t0) * a / (a - b)
            spans.append((t0, crossing) if a > 0 else (crossing, t1))
    return spans


def settling_dwell_s(wind):
    """Time in s the error must stay inside the tolerance before a track counts as settled."""
    return max(SETTLE_DWELL_S, WIND_CYCLE_S.get(wind, 0.0))


def lane_metrics(
    track: SurveyTrack, tolerance_m: float, dwell_s: float = SETTLE_DWELL_S
) -> LaneMetrics:
    """Peak, RMS and final lane error, time outside the tolerance and settling time.

    RMS uses every sample including t = 0. Tolerance crossings are interpolated
    linearly between samples. The settling time is 0 if the error never leaves
    the tolerance. Otherwise it is when the error last entered the tolerance,
    provided it then stays inside for at least dwell_s to the end of the run;
    pass settling_dwell_s(wind) for the case's wind field. It is None when the
    error is outside at the end, or inside for too short a time to tell: an
    oscillating error can be inside the band by chance when the run ends. A slow
    drift can still leave the band after the run ends. Mean ground speed is the
    trapezoidal time average; along-track progress is the northward distance flown.
    """
    if type(tolerance_m) not in (int, float) or not isfinite(tolerance_m) or tolerance_m <= 0:
        raise ValueError("Lane tolerance must be a positive distance in metres.")
    if type(dwell_s) not in (int, float) or not isfinite(dwell_s) or dwell_s < 0:
        raise ValueError("The settling dwell must be a time of zero or more seconds.")
    samples = track.samples
    errors = [s.cross_track_m for s in samples]
    spans = [
        span
        for a, b in zip(samples, samples[1:])
        for span in _outside(a.time_s, a.cross_track_m, b.time_s, b.cross_track_m, tolerance_m)
    ]
    inside_since = None
    if abs(errors[-1]) <= tolerance_m:
        inside_since = max((end for _, end in spans), default=float(samples[0].time_s))
    settled = inside_since is not None and (
        not spans or samples[-1].time_s - inside_since >= dwell_s
    )
    settling = inside_since if settled else None
    duration = samples[-1].time_s - samples[0].time_s
    distance = fsum(
        0.5 * (a.groundspeed_mps + b.groundspeed_mps) * (b.time_s - a.time_s)
        for a, b in zip(samples, samples[1:])
    )
    return LaneMetrics(
        tolerance_m=float(tolerance_m),
        peak_abs_m=max(map(abs, errors)),
        rms_m=sqrt(fsum(e * e for e in errors) / len(errors)),
        final_m=errors[-1],
        time_outside_s=fsum(end - start for start, end in spans),
        settling_time_s=settling,
        inside_since_s=inside_since,
        mean_ground_speed_mps=distance / duration if duration else samples[0].groundspeed_mps,
        along_track_m=samples[-1].north_m - track.start_north_m,
    )


def comparison_rows(results: dict[str, SurveyResult]):
    """Rows for COMPARISON_COLUMNS: one per strategy, aircraft and sample.

    The last two columns repeat that aircraft's own peak and RMS lane error on every row.
    """
    return [
        (
            strategy,
            track.name,
            s.time_s,
            s.east_m,
            s.north_m,
            s.heading_deg,
            s.wind_east_mps,
            s.wind_north_mps,
            s.cross_track_m,
            peak,
            rms,
        )
        for strategy, result in results.items()
        for track, peak, rms in zip(
            result.tracks, result.track_max_cross_track_m, result.track_rms_cross_track_m
        )
        for s in track.samples
    ]
