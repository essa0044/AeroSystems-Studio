"""What the parts of the Sandbox tell one another: an aircraft, how a flight starts, what the pilot asks for and one
moment of the flight.

Everything is in SI units with angles in degrees. JSBSim's feet, pounds and slugs stay inside the modules that talk
to it. Aircraft axes: a positive bank has the right wing down, a positive pitch has the nose up, and a positive
sideslip has the air coming from the right.
"""

from dataclasses import dataclass, field
from pathlib import Path

N_PER_LBF = 4.4482216152605

# The groups in the list of aircraft, in this order.
KINDS = (
    "Light aircraft",
    "Gliders",
    "Airliners",
    "Transports and flying boats",
    "Fast jets",
    "Helicopters and drones",
    "Airships",
    "Balloons",
    "Historic aircraft",
    "Research and space",
    "Your own",
)


class SandboxError(ValueError):
    """Something that the person at the controls can read and act on, in one or two plain sentences."""


@dataclass(frozen=True)
class Craft:
    """One aircraft that can be flown."""

    key: str  # JSBSim's name for the model, which is also its folder
    name: str  # what people call it
    kind: str  # one of KINDS
    about: str  # one plain sentence: what it is and what is worth trying
    law: str  # which control law flies it: wing, helicopter, multirotor, airship or balloon
    power: str  # propeller, jet, rocket, electric or none
    engines: int
    altitude_m: tuple[float, float, float]  # at the start: least, most and usual, above sea level
    speed_m_s: tuple[float, float, float]  # calibrated, at the start: least, most and usual
    flaps: bool = False
    gear: bool = False  # whether the landing gear retracts
    speedbrake: bool = False
    credit: str = ""  # who made the flight model
    licence: str = ""  # an SPDX identifier
    note: str = ""  # what the model leaves out or is known to get wrong
    settings: tuple[tuple[str, float], ...] = ()  # JSBSim properties that this model needs set
    folder: Path | None = None  # has aircraft/, engine/ and systems/; None for JSBSim's own models
    sweep_deg: float | None = None  # quarter-chord sweep for a design of one's own
    design_json: str = ""  # the design used to generate this model, independent of later edits


@dataclass(frozen=True)
class Setup:
    """How a flight starts. What can also change in the air has a method on Sandbox."""

    altitude_m: float
    speed_m_s: float  # calibrated airspeed
    load_kg: float = 0.0  # carried on top of the usual weight, at the centre of gravity
    balance: float = 0.0  # how far the centre of gravity moves aft, over the wing's mean chord
    wing: float = 1.0  # the wing area over the real one
    power: float = 1.0  # the thrust over the real one
    drag: float = 1.0  # the drag over the real one
    wind_m_s: float = 0.0
    wind_from_deg: float = 0.0
    turbulence: float = 0.0  # 0 for calm air to 1 for severe


@dataclass
class Pilot:
    """What the person at the controls asks for. The control law turns it into deflections."""

    throttle: float = 0.5  # 0 to 1; the lift of all rotors where there are no throttles
    bank_deg: float = 0.0
    pitch_deg: float = 0.0
    rudder: float = 0.0  # -1 to 1, positive to the right, on top of what the law does
    flaps: float = 0.0  # 0 to 1
    gear_down: bool = False
    speedbrake: float = 0.0  # 0 to 1
    hold_altitude_m: float | None = None  # in place of pitch_deg
    hold_speed_m_s: float | None = None  # calibrated airspeed, in place of throttle
    hold_heading_deg: float | None = None  # in place of bank_deg
    direct: bool = False  # the stick moves the control surfaces: no help at all
    stick_pitch: float = 0.0  # -1 to 1, positive pulls the nose up; only with direct
    stick_roll: float = 0.0  # -1 to 1, positive rolls right; only with direct


@dataclass(frozen=True)
class State:
    """One moment of a flight."""

    time_s: float
    altitude_m: float  # above sea level
    height_m: float  # above the ground
    airspeed_m_s: float  # calibrated
    true_airspeed_m_s: float
    mach: float
    ground_speed_m_s: float
    climb_m_s: float  # positive up
    heading_deg: float  # 0 to 360, from true north
    pitch_deg: float
    bank_deg: float
    alpha_deg: float
    beta_deg: float
    load_factor_g: float  # 1 in steady level flight
    north_m: float  # from where the flight began, over the ground
    east_m: float
    mass_kg: float
    fuel_kg: float
    thrust_n: float  # of all engines or rotors
    lift_n: float
    drag_n: float
    throttle: float  # 0 to 1, what the engines are told
    elevator: float  # -1 to 1, the command; positive pulls the nose up
    aileron: float  # -1 to 1, positive rolls right
    rudder: float  # -1 to 1, positive yaws right
    flaps: float  # 0 to 1
    gear: float  # 0 up to 1 down
    engines: tuple[bool, ...] = field(default=())  # which of them are running


class Law:
    """Flies one family of aircraft. It reads the pilot's wishes and moves JSBSim's controls before every step."""

    PULL = (1.0, 0.0, 0.0)  # where the thrust points: ahead, to the right and down
    throttle = 0.0  # 0 to 1, what it tells the engines at the moment
    power = 1.0  # the thrust over that of the real engines, as the Sandbox changes it

    def __init__(self, fdm, craft):
        self.fdm, self.craft = fdm, craft
        self.stopped = set()  # the numbers of the engines that have failed

    def begin(self, setup):
        """Put the aircraft in steady flight at the height and speed of the setup, as well as it can fly there."""
        raise NotImplementedError

    def steer(self, pilot, dt_s):
        """Set the controls for the next step of dt_s seconds."""
        raise NotImplementedError

    def stick(self):
        """Where the controls are, each from -1 to 1: positive for nose up, right wing down and nose right."""
        raise NotImplementedError

    def missing(self, pilot, state):
        """How much faster the pilot asks to go, in m/s."""
        return pilot.hold_speed_m_s - state.airspeed_m_s

    # Engines. Drones and helicopters have ways of their own.
    def engines_lbf(self):
        """The thrust of the engines as built."""
        return sum(self.fdm[f"propulsion/engine[{n}]/thrust-lbs"] for n in self._all())

    def thrust_n(self):
        return self.power * self.engines_lbf() * N_PER_LBF

    def running(self):
        """Which engines run, in their order."""
        return tuple(self.fdm[f"propulsion/engine[{n}]/set-running"] > 0 for n in self._all())

    def fail(self, number):
        """Stop one engine for good. With others left, its propeller turns edge-on to the air, as a pilot sets it."""
        fdm = self.fdm
        self.stopped.add(number)
        fdm["propulsion/active_engine"] = number
        fdm["propulsion/cutoff_cmd"] = 1
        fdm["propulsion/magneto_cmd"] = 0
        fdm[f"propulsion/engine[{number}]/set-running"] = 0
        if self.craft.engines > 1:
            fdm[f"fcs/feather-cmd-norm[{number}]"] = 1

    def restart(self):
        """Let all engines run again.

        Each one starts by itself. JSBSim's start for all of them at once leaves the engine of the PA-28 dead, and on
        the Boeing 314 it stops those that still run.
        """
        fdm = self.fdm
        for number in self.stopped:
            fdm["propulsion/active_engine"] = number
            fdm["propulsion/cutoff_cmd"] = 0
            fdm["propulsion/magneto_cmd"] = 3
            fdm[f"fcs/feather-cmd-norm[{number}]"] = 0
            fdm.get_propulsion().get_engine(number).init_running()
        self.stopped.clear()

    def _all(self):
        return range(self.craft.engines)
