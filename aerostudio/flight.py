"""Reproducible, offline cruise experiments with the JSBSim Cessna 172P."""

from dataclasses import dataclass
from math import isfinite
from pathlib import Path


MODEL_NAME = "c172p"
MODEL_SOURCE = "https://github.com/JSBSim-Team/jsbsim/blob/master/aircraft/c172p/c172p.xml"
DT_HZ = 60
KG_PER_LB = 0.45359237


@dataclass(frozen=True)
class FlightCase:
    payload_kg: float = 0.0
    altitude_ft: int = 4000
    airspeed_kcas: int = 95
    duration_s: int = 40
    power_step: bool = True


@dataclass(frozen=True)
class FlightSample:
    time_s: float
    altitude_ft: float
    airspeed_kcas: float
    pitch_deg: float
    bank_deg: float
    throttle: float


@dataclass(frozen=True)
class FlightResult:
    case: FlightCase
    samples: tuple[FlightSample, ...]
    mass_kg: float
    cg_in: float
    engine_version: str


def _sample(fdm):
    row = FlightSample(
        fdm.get_sim_time(),
        fdm["position/h-sl-ft"],
        fdm["velocities/vc-kts"],
        fdm["attitude/theta-deg"],
        fdm["attitude/phi-deg"],
        fdm["fcs/throttle-cmd-norm"],
    )
    if not all(isfinite(x) for x in vars(row).values()):
        raise ValueError("The simulation returned a non-finite result.")
    return row


def run_flight(case: FlightCase) -> FlightResult:
    """Trim in level cruise, freeze controls, then optionally reduce throttle."""
    if not (0 <= case.payload_kg <= 54):
        raise ValueError("The reference experiment accepts 0 to 54 kg at the baggage station.")
    if not (2000 <= case.altitude_ft <= 6000 and 80 <= case.airspeed_kcas <= 105):
        raise ValueError("Choose 2,000–6,000 ft and 80–105 KCAS for level cruise trim.")
    if type(case.duration_s) is not int or not (15 <= case.duration_s <= 90):
        raise ValueError("Choose a whole number of seconds between 15 and 90.")

    try:
        import jsbsim
    except ImportError as exc:
        raise RuntimeError("Install the project's JSBSim dependency to run the reference flight.") from exc

    fdm = jsbsim.FGFDMExec(str(Path(jsbsim.__file__).resolve().parent))
    fdm.set_debug_level(0)
    if not fdm.load_model(MODEL_NAME):
        raise RuntimeError("Unable to load the c172p aircraft from the JSBSim installation.")
    fdm.disable_output()
    fdm.set_dt(1 / DT_HZ)
    # The upstream model has a 180 lb pilot, two 100 lb fuel loads, and an
    # empty baggage point mass (index 4) at x=95 in, y=0 in, z=24 in.
    fdm["inertia/pointmass-weight-lbs[4]"] = case.payload_kg / KG_PER_LB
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
        raise ValueError("Level-flight trim did not converge. Try a lower speed or altitude.") from exc

    throttle = fdm["fcs/throttle-cmd-norm"]
    mass = fdm["inertia/weight-lbs"] * KG_PER_LB
    cg = fdm["inertia/cg-x-in"]
    samples = [_sample(fdm)]
    for step in range(1, case.duration_s * DT_HZ + 1):
        if case.power_step and step == 5 * DT_HZ + 1:
            fdm["fcs/throttle-cmd-norm"] = max(0.0, throttle - 0.15)
        if not fdm.run():
            raise RuntimeError("JSBSim stopped before the end of the experiment.")
        if step % DT_HZ == 0:
            samples.append(_sample(fdm))
            if fdm["position/h-agl-ft"] <= 0:
                raise ValueError("The reference aircraft reached the ground before the run ended.")
    return FlightResult(case, tuple(samples), mass, cg, jsbsim.__version__)
