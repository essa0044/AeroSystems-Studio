"""Kinematic wind-triangle experiment over straight civilian survey lines.

Local flat frame: east and north in metres. Lane centre lines run due north.
True heading h increases clockwise from north. Wind components point *toward*
east/north, in m/s. For constant airspeed V the ground velocity is
(V sin(h) + wind_east, V cos(h) + wind_north). Heading hold sets h = 0.
Ideal wind correction sets sin(h) = -wind_east/V and selects the northbound
solution. Gradual wind correction approaches the same ideal heading with
a first-order lag. All corrections assume perfect knowledge of local wind.

Each aircraft samples the wind field at its own position. The integrator uses
a one-second explicit trapezoidal step. Cross-track error is signed east of
the aircraft's own line. RMS includes all aircraft and samples including t = 0.
Survey layouts only set initial offsets. Every track evolves independently
under the same fixed-altitude, constant-airspeed assumptions.
"""

from dataclasses import dataclass
from math import asin, cos, degrees, hypot, sin, sqrt, tanh, tau


STRATEGIES = ("Heading hold", "Wind correction", "Gradual wind correction")
WINDS = ("Calm", "Steady crosswind", "Variable wind", "Sheared crosswind")
LAYOUTS = ("Solo", "Line abreast", "Staggered")
HEADING_RESPONSE_S = 8.0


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
    max_cross_track_m: float
    rms_cross_track_m: float


def _validate(case):
    if not isinstance(case, SurveyCase):
        raise ValueError("Expected a survey case.")
    for selected, options, label in ((case.strategy, STRATEGIES, "strategy"),
                                     (case.wind, WINDS, "wind"), (case.layout, LAYOUTS, "layout")):
        if selected not in options:
            raise ValueError(f"Unknown survey {label}: {selected!r}")
    if type(case.duration_s) is not int or not 10 <= case.duration_s <= 300:
        raise ValueError("Survey duration must be a whole number between 10 and 300 seconds.")
    if type(case.airspeed_mps) not in (int, float) or not 15 <= case.airspeed_mps <= 75:
        raise ValueError("Survey airspeed must be between 15 and 75 m/s.")
    if type(case.spacing_m) not in (int, float) or not 10 <= case.spacing_m <= 500:
        raise ValueError("Survey lane spacing must be between 10 and 500 metres.")


def _wind(preset, t, east_m):
    if preset == "Calm":
        return 0.0, 0.0
    if preset == "Steady crosswind":
        return 6.0, 0.0
    if preset == "Sheared crosswind":
        return 5.0 + 3.0 * tanh(east_m / 120.0), 0.0
    # Smooth reproducible example: eastward wind with a small north/south oscillation.
    return 5.0 + 3.0 * sin(tau * t / 60), 1.5 * sin(tau * t / 45)


def _motion(case, t, east_m, response_heading):
    wind_east, wind_north = _wind(case.wind, t, east_m)
    target = asin(-wind_east / case.airspeed_mps)
    heading_rate = 0.0
    if case.strategy == "Heading hold":
        heading = 0.0
    elif case.strategy == "Wind correction":
        heading = target
    else:
        heading = response_heading
        heading_rate = (target - heading) / HEADING_RESPONSE_S
    east_speed = 0.0 if case.strategy == "Wind correction" else case.airspeed_mps * sin(heading) + wind_east
    north_speed = case.airspeed_mps * cos(heading) + wind_north
    return east_speed, north_speed, heading_rate, heading, wind_east, wind_north


def _track(case, number, start_east, start_north):
    east, north, response_heading = start_east, start_north, 0.0
    samples = []
    for t in range(case.duration_s + 1):
        ve, vn, dh, h, we, wn = _motion(case, t, east, response_heading)
        samples.append(SurveySample(t, east, north, degrees(h) % 360, we, wn, case.airspeed_mps,
                                    hypot(ve, vn), east - start_east))
        if t < case.duration_s:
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
    return SurveyResult(case, tracks, max(map(abs, errors)), sqrt(sum(e*e for e in errors) / len(errors)))
