"""Reproducible, offline cruise experiments with JSBSim trainers.

JSBSim trims the aircraft for level cruise, including the lateral axes, then
integrates at 60 Hz and records one sample per second. Sample times are the
step count divided by 60, so they are exact whole seconds. Unless the case asks
otherwise, every control stays at its trimmed position. The optional throttle
reduction at 5 s and the wind ramp from 5 to 10 s are the only inputs.

Lateral trim. The C172P propeller turns clockwise seen from behind, so its
torque reaction rolls the airframe to the left, and the 180 lb pilot sits in the
left seat, 14 in left of the centreline. Trim balances both with a small
right-roll aileron command (+0.036 at the default 95 KCAS and 4,000 ft) and a
little rudder. Ailerons and rudder that stay at their cruise-trim positions
keep those deflections after a throttle reduction. The torque reaction falls
with power, so the aircraft rolls and yaws into a gentle descending right turn:
in the default case, heading 31.7 deg and bank +8.6 deg at 40 s. The falling
torque is the main cause. With the pilot moved to the centreline, a check run
still turns right, to heading 28.0 deg and bank +7.6 deg.

Wings-level hold. When the case asks for it, a proportional-integral (PI) loop
replaces the fixed aileron command. It is evaluated before every 60 Hz step:

    command = trim command + KP * (0 deg - bank) + KI * integral of (0 deg - bank) dt

with bank in degrees, time in seconds and a positive command rolling right.
The command is limited to +/-1, the normalised range of the C172P roll channel,
and the integral stops accumulating while the command is limited. Elevator and
rudder stay at their trimmed positions.

Wind. ``crosswind_kt`` is the speed of the air moving toward true east, which
is a wind from 270 deg in the meteorological convention. It ramps linearly
from calm at 5 s to the target at 10 s.
"""

from dataclasses import dataclass
from math import atan2, degrees, isfinite
from pathlib import Path


MODEL_NAME = "c172p"
MODEL_SOURCE = "https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/c172p/c172p.xml"
THROTTLE_REDUCTION = 0.15  # fraction of full command, applied after 5 s
DT_HZ = 60
KG_PER_LB = 0.45359237
FT_PER_KNOT_SECOND = 6076.11548556 / 3600
CROSSWIND_RAMP_S = (5, 10)
# Wings-level hold gains, chosen for this teaching experiment rather than taken
# from a C172P autopilot. In the default throttle reduction the bank peaks at
# 0.14 deg and settles within 0.01 deg of level. In 90 s runs at the extremes of
# the accepted altitudes, airspeeds, loads and winds, with and without the
# throttle reduction, it stays within 0.7 deg. The hold moves the command at most
# 0.03 from trim, and the command never exceeds 0.08 against the limit of 1.
BANK_HOLD_KP_PER_DEG = 0.04  # normalised aileron command per degree of bank
BANK_HOLD_KI_PER_DEG_S = 0.01  # normalised aileron command per degree-second of bank
AILERON_LIMIT_NORM = 1.0  # full normalised aileron command


@dataclass(frozen=True)
class Trainer:
    model: str
    name: str
    description: str
    altitude_ft: tuple[int, int, int]  # minimum, maximum, default
    airspeed_kcas: tuple[int, int, int]
    baggage_pointmass: int | None
    loading_note: str

    @property
    def source(self):
        return f"https://github.com/JSBSim-Team/jsbsim/blob/v1.3.3/aircraft/{self.model}/{self.model}.xml"


TRAINERS = {
    MODEL_NAME: Trainer(
        MODEL_NAME,
        "Cessna 172P",
        "Tricycle-gear trainer",
        (2000, 6000, 4000),
        (80, 105, 95),
        4,
        "The left-seat pilot weighs 180 lb and the two tanks start with 200 lb of fuel in total.",
    ),
    "J3Cub": Trainer(
        "J3Cub",
        "Piper J-3 Cub",
        "Tailwheel trainer",
        (2500, 3500, 3000),
        (60, 67, 65),
        None,
        "The centreline pilot weighs 137.22 lb and the tank starts with 65 lb of fuel.",
    ),
}


@dataclass(frozen=True)
class FlightCase:
    payload_kg: float = 0.0
    altitude_ft: int = 4000
    airspeed_kcas: int = 95
    duration_s: int = 40
    power_step: bool = True
    crosswind_kt: int = 0  # wind toward true east (from 270 deg), ramped between 5 and 10 s
    wings_level: bool = False  # PI loop from bank angle to aileron command
    aircraft: str = MODEL_NAME


def comparison_case(aircraft: str, *, crosswind=False) -> FlightCase:
    """Trim a trainer at its own cruise speed for a throttle step or a 10 kt wind from the west."""
    profile = TRAINERS.get(aircraft)
    if profile is None:
        raise ValueError(f"Unknown reference aircraft {aircraft!r}.")
    return FlightCase(
        aircraft=aircraft,
        altitude_ft=3000,
        airspeed_kcas=profile.airspeed_kcas[2],
        duration_s=40,
        power_step=not crosswind,
        payload_kg=0.0,
        crosswind_kt=10 if crosswind else 0,
        wings_level=False,
    )


@dataclass(frozen=True)
class FlightSample:
    time_s: float
    altitude_ft: float
    airspeed_kcas: float
    pitch_deg: float
    bank_deg: float  # positive with the right wing down
    throttle: float
    latitude_deg: float
    longitude_deg: float
    heading_deg: float  # true heading, 0 to 360 deg
    vertical_speed_fpm: float
    true_airspeed_m_s: float
    density_kg_m3: float
    dynamic_pressure_pa: float
    alpha_deg: float
    elevator_deg: float
    east_wind_kt: float  # wind toward true east
    engine_rpm: float
    sideslip_deg: float  # positive when the airflow arrives from the right
    ground_track_deg: float  # direction of the ground velocity, true, 0 to 360 deg
    aileron_cmd_norm: float  # -1 to 1, positive rolls right


@dataclass(frozen=True)
class FlightResult:
    case: FlightCase
    samples: tuple[FlightSample, ...]
    mass_kg: float
    cg_in: float
    engine_version: str
    cg_y_in: float = 0.0  # lateral CG, positive to the right of the centreline


def compass_deg(angle_deg):
    """Return an angle in degrees within [0, 360)."""
    wrapped = angle_deg % 360.0
    return 0.0 if wrapped == 360.0 else wrapped


@dataclass
class WingsLevelHold:
    """PI loop from bank angle in degrees to the normalised aileron command."""

    trim_command: float
    integral_deg_s: float = 0.0

    def command(self, bank_deg):
        error_deg = -bank_deg  # the target is wings level, 0 deg of bank
        integral = self.integral_deg_s + error_deg / DT_HZ
        raw = (
            self.trim_command + BANK_HOLD_KP_PER_DEG * error_deg + BANK_HOLD_KI_PER_DEG_S * integral
        )
        if -AILERON_LIMIT_NORM <= raw <= AILERON_LIMIT_NORM:
            self.integral_deg_s = integral  # conditional integration prevents wind-up
        return max(-AILERON_LIMIT_NORM, min(AILERON_LIMIT_NORM, raw))


def _sample(fdm, time_s):
    row = FlightSample(
        time_s,
        fdm["position/h-sl-ft"],
        fdm["velocities/vc-kts"],
        fdm["attitude/theta-deg"],
        fdm["attitude/phi-deg"],
        fdm["fcs/throttle-cmd-norm"],
        fdm["position/lat-geod-deg"],
        fdm["position/long-gc-deg"],
        compass_deg(fdm["attitude/psi-deg"]),
        -60 * fdm["velocities/v-down-fps"],
        fdm["velocities/vtrue-fps"] * 0.3048,
        fdm["atmosphere/rho-slugs_ft3"] * 515.3788184,
        fdm["aero/qbar-psf"] * 47.88025898,
        fdm["aero/alpha-deg"],
        fdm["fcs/elevator-pos-deg"],
        fdm["atmosphere/total-wind-east-fps"] / FT_PER_KNOT_SECOND,
        fdm["propulsion/engine/engine-rpm"],
        fdm["aero/beta-deg"],
        # Earth-relative velocity in local north/east axes, at the same instant
        # as the recorded position and attitude.
        compass_deg(degrees(atan2(fdm["velocities/v-east-fps"], fdm["velocities/v-north-fps"]))),
        fdm["fcs/aileron-cmd-norm"],
    )
    if not all(isfinite(x) for x in vars(row).values()):
        raise ValueError("The simulation returned a non-finite result.")
    return row


def run_flight(case: FlightCase, *, observe_step=None) -> FlightResult:
    """Trim in level cruise, then optionally reduce throttle and hold the wings level.

    An observer may read the simulator with `observe_step(fdm, step)` after trim at
    step 0 and after each integration step, before recording the regular samples.
    """
    profile = TRAINERS.get(case.aircraft)
    if profile is None:
        raise ValueError(f"Unknown reference aircraft {case.aircraft!r}.")
    if profile.baggage_pointmass is None and case.payload_kg != 0:
        raise ValueError(f"The {profile.name} model has no equipment loading station.")
    if not (0 <= case.payload_kg <= 54):
        raise ValueError("The reference experiment accepts 0 to 54 kg at the baggage station.")
    low_alt, high_alt, _ = profile.altitude_ft
    low_speed, high_speed, _ = profile.airspeed_kcas
    if not (
        low_alt <= case.altitude_ft <= high_alt and low_speed <= case.airspeed_kcas <= high_speed
    ):
        raise ValueError(
            f"Choose {low_alt:,}–{high_alt:,} ft and {low_speed}–{high_speed} KCAS for level cruise trim."
        )
    if case.wings_level and case.aircraft != MODEL_NAME:
        raise ValueError("The wings-level controller is calibrated for the Cessna 172P only.")
    if type(case.duration_s) is not int or not (15 <= case.duration_s <= 90):
        raise ValueError("Choose a whole number of seconds between 15 and 90.")
    if not 0 <= case.crosswind_kt <= 15:
        raise ValueError("Choose a wind target of 0 to 15 kt toward the east (from 270°).")

    try:
        import jsbsim
    except ImportError as exc:
        raise RuntimeError(
            "Install the project's JSBSim dependency to run the reference flight."
        ) from exc

    fdm = jsbsim.FGFDMExec(str(Path(jsbsim.__file__).resolve().parent))
    fdm.set_debug_level(0)
    if not fdm.load_model(profile.model):
        raise RuntimeError(
            f"Unable to load {profile.name} ({profile.model}) from the JSBSim installation."
        )
    fdm.disable_output()
    fdm.set_dt(1 / DT_HZ)
    # The upstream model has a 180 lb pilot at y=-14 in (left seat), two 100 lb
    # fuel loads, and an empty baggage point mass (index 4) at x=95 in, y=0 in, z=24 in.
    if profile.baggage_pointmass is not None:
        fdm[f"inertia/pointmass-weight-lbs[{profile.baggage_pointmass}]"] = (
            case.payload_kg / KG_PER_LB
        )
    fdm["ic/h-sl-ft"] = case.altitude_ft
    fdm["ic/terrain-elevation-ft"] = 0
    fdm["ic/lat-geod-deg"] = 37
    fdm["ic/long-gc-deg"] = -120
    fdm["ic/psi-true-deg"] = 0
    fdm["ic/gamma-deg"] = 0
    fdm["ic/vc-kts"] = case.airspeed_kcas
    if not fdm.run_ic():
        raise RuntimeError("JSBSim could not initialize the requested flight.")
    fdm.get_propulsion().init_running(-1)
    try:
        fdm.do_trim(1)  # JSBSim full trim, including the lateral axes
    except RuntimeError as exc:
        raise ValueError(
            "Level-flight trim did not converge. Try a lower speed or altitude."
        ) from exc

    throttle = fdm["fcs/throttle-cmd-norm"]
    hold = WingsLevelHold(fdm["fcs/aileron-cmd-norm"]) if case.wings_level else None
    mass = fdm["inertia/weight-lbs"] * KG_PER_LB
    cg = fdm["inertia/cg-x-in"]
    cg_y = fdm["inertia/cg-y-in"]
    if observe_step is not None:
        observe_step(fdm, 0)
    samples = [_sample(fdm, 0.0)]
    wind_start, wind_end = (second * DT_HZ for second in CROSSWIND_RAMP_S)
    for step in range(1, case.duration_s * DT_HZ + 1):
        if case.power_step and step == 5 * DT_HZ + 1:
            fdm["fcs/throttle-cmd-norm"] = max(0.0, throttle - THROTTLE_REDUCTION)
        if case.crosswind_kt and wind_start < step <= wind_end:
            fraction = (step - wind_start) / (wind_end - wind_start)
            fdm["atmosphere/wind-east-fps"] = case.crosswind_kt * FT_PER_KNOT_SECOND * fraction
        if hold is not None:
            fdm["fcs/aileron-cmd-norm"] = hold.command(fdm["attitude/phi-deg"])
        if not fdm.run():
            raise RuntimeError("JSBSim stopped before the end of the experiment.")
        if observe_step is not None:
            observe_step(fdm, step)
        if step % DT_HZ == 0:
            # The step count gives exact whole-second times, free of accumulated rounding.
            samples.append(_sample(fdm, step / DT_HZ))
            if fdm["position/h-agl-ft"] <= 0:
                raise ValueError("The reference aircraft reached the ground before the run ended.")
    return FlightResult(case, tuple(samples), mass, cg, jsbsim.__version__, cg_y)
