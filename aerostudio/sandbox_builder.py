"""An aircraft of one's own: a few numbers in, a flight model that JSBSim can fly out.

estimate() says how the aircraft should fly, check() what will go wrong with it, and build() writes the files. All three
use one _Airframe, so they agree: trimmed in JSBSim, ten aircraft had the stalling speed, top speed and glide ratio of
estimate() within 2 %. A person gives the span, the wing area, the weight and the engines. What they are not asked for,
such as the length of the body, follows the habits of real aircraft of that kind (HABITS).

How near it comes to real aircraft, from nothing but their public numbers, as model / published figure:

    Aircraft            Stalls at, m/s     Glides              Reaches, m/s                 Climbs, m/s
    Cessna 172P         27.0 / 26.2        10.6 / about 9      63.3 / 63.3 at sea level     3.7 / 3.6
    Schweizer 2-33A     16.2 / 16.1        28.4 / 22.3         -                            sinks 0.78 / 0.85 to 0.94
    Learjet 35A         63.1 / not found   13.5 / not found    241 / 242 at 25,000 ft       22.9 / 23.0
    Boeing 737-800      89.3 / not found   17.9 / 17.7         238 at 35,000 ft, limit 243  23.1 / not found

The published figures are those that owners' and reference sites give from the handbooks. The glide and the limit of the
737 are from OpenAP, the open aircraft performance model of TU Delft. The extras in HABITS were chosen with these and
ten more aircraft in view, so this shows how well one set of habits fits them all. It is no test on aircraft never seen.
Outside such company it is worse: a Piper J-3 with its wires and struts comes out 18 % too fast, a modern sailplane of
the Discus class 18 % short of its glide, and the climb of light and turboprop aircraft up to 23 % too good.
"""

import json
import zlib
from dataclasses import asdict, dataclass, fields, replace
from math import cbrt, ceil, cos, exp, floor, inf, log10, pi, radians, sin, sqrt, tan
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

from . import settings
from .atomic_file import atomic_write
from .sandbox_types import Craft, SandboxError

G = 9.80665
SEA_LEVEL = 1.225  # kg/m³
VISCOSITY = 1.789e-5  # Pa s at sea level
LB_PER_KG = 1 / 0.45359237
LBF_PER_N = LB_PER_KG / G
FT_PER_M = 1 / 0.3048
DESIGN_KINDS = ("Glider", "Propeller aircraft", "Jet")
LIMITS = {  # the least and the most of each number in a design
    "span_m": (0.5, 90.0),
    "wing_area_m2": (0.05, 900.0),
    "mass_kg": (1.0, 400_000.0),
    "sweep_deg": (0.0, 45.0),
    "engines": (0, 4),
    "power_kw_each": (0.0, 12_000.0),
    "thrust_n_each": (0.0, 500_000.0),
    "tail": (0.3, 3.0),
    "balance": (0.0, 80.0),
}
NAMES = {
    "span_m": "The span in metres",
    "wing_area_m2": "The wing area in square metres",
    "mass_kg": "The mass in kilograms",
    "sweep_deg": "The sweep in degrees",
    "engines": "The number of engines",
    "power_kw_each": "The power of each engine in kilowatts",
    "thrust_n_each": "The thrust of each engine in newtons",
    "tail": "The size of the tail",
    "balance": "The balance in percent",
}


@dataclass(frozen=True)
class Design:
    """What a person chooses. Everything else follows from these numbers."""

    name: str
    kind: str  # one of DESIGN_KINDS
    span_m: float
    wing_area_m2: float
    mass_kg: float  # all up, with the people and the fuel
    sweep_deg: float = (
        0.0  # how far the wing leans back, along the line a quarter of the way into it
    )
    engines: int = 0  # a glider has none, whatever this says
    power_kw_each: float = 0.0  # at the shaft at sea level; for a propeller aircraft
    thrust_n_each: float = 0.0  # standing still at sea level; for a jet
    tail: float = 1.0  # the area of tailplane and fin over what is usual for the kind
    balance: float = 25.0  # the centre of gravity, in percent of the mean chord from its front

    def __post_init__(self):
        if not (self.name.strip() and self.name.isprintable()):
            raise SandboxError("Give the aircraft a name.")
        if self.kind not in DESIGN_KINDS:
            raise SandboxError(f"Choose one of these kinds: {', '.join(DESIGN_KINDS)}.")
        for field in fields(self)[2:]:
            value, (least, most) = getattr(self, field.name), LIMITS[field.name]
            if not least <= value <= most:  # so NaN is refused, too
                raise SandboxError(f"{NAMES[field.name]} must be from {least:,g} to {most:,g}.")
        if self.engines != int(self.engines):
            raise SandboxError("The number of engines must be a whole number.")


STARTS = (
    Design("Model glider", "Glider", 2.0, 0.36, 1.0, balance=33.0),
    Design("Ultralight", "Propeller aircraft", 9.5, 12.5, 450.0, engines=1, power_kw_each=60.0),
    Design(
        "Light aircraft", "Propeller aircraft", 11.0, 16.2, 1100.0, engines=1, power_kw_each=120.0
    ),
    Design("Sailplane", "Glider", 16.0, 15.0, 500.0, balance=33.0),
    Design("Business jet", "Jet", 12.0, 23.5, 8300.0, 13.0, 2, thrust_n_each=15_600.0),
    Design("Airliner", "Jet", 34.3, 125.0, 70_000.0, 25.0, 2, thrust_n_each=120_000.0),
)


@dataclass(frozen=True)
class Estimate:
    """How a design should fly at sea level, before anyone flies it."""

    stall_m_s: float  # the slowest it can fly level
    glide: float  # metres forward for each metre down, without power
    glide_m_s: float  # the speed that gives that
    top_m_s: float | None  # level at full power; None if it cannot hold its height
    climb_m_s: float  # the best it does at full power; below zero it sinks at least that fast
    neutral_point: float  # in percent of the mean chord; the balance has to be ahead of it


@dataclass(frozen=True)
class _Habits:
    """What aircraft of one kind have in common."""

    taper: float  # the chord at the tip over that at the root
    thickness: float  # of the wing over its chord
    lift: float  # most lift coefficient of the wing section at a Reynolds number of a million
    korn: float  # how well the wing section puts up with high speed (Korn's factor)
    laminar: float  # the part of the wing over which the air flows smoothly
    extras: float  # all drag over the friction on a smooth surface: wheels, struts, gaps, cooling
    length: float  # of the body over the square root of the wing area
    slenderness: float  # of the body, its length over its width
    fullness: float  # the skin of the body over that of a cylinder
    arm: float  # from wing to tail over the square root of the wing area
    tailplane: float  # tail volumes, the area of the tail times its arm over that of the wing times
    fin: float  # its chord (tailplane) or its span (fin)
    gyration: tuple[float, float]  # how far out the mass sits, in roll and in pitch
    pace: float  # the usual speed over that of the best glide


# Tail volumes: Raymer, "Aircraft Design: A Conceptual Approach", chapter 6. Radii of gyration: the same, chapter 16,
# and for gliders the Schweizer model that JSBSim ships. Lengths and arms: averages of the Cessna 172, ATR 72 and
# C-130, of the Schweizer 2-33, ASK 21 and Discus, and of the Boeing 737 and 747, Airbus A320 and Learjet 35. The
# extras are what brings the drag of those aircraft right on average.
HABITS = {
    "Glider": _Habits(
        *(0.5, 0.15, 1.5, 0.87, 0.4, 1.0),
        *(1.9, 9.5, 0.65, 1.15, 0.5, 0.02),
        (0.29, 0.40),
        1.1,
    ),
    "Propeller aircraft": _Habits(
        *(0.7, 0.14, 1.5, 0.87, 0.1, 2.2),
        *(2.1, 6.8, 0.70, 1.2, 0.7, 0.04),
        (0.25, 0.38),
        1.3,
    ),
    "Jet": _Habits(
        *(0.3, 0.115, 1.35, 0.92, 0.05, 1.4),
        *(3.1, 9.8, 0.82, 1.45, 0.9, 0.08),
        (0.24, 0.36),
        1.15,
    ),
}
TAIL_ASPECT, FIN_ASPECT = 4.0, 2.2  # the fin's counts the tailplane under it, which acts as a wall
TAIL_AIR = 0.9  # the dynamic pressure at the tail over that at the wing
TAIL_LIFT = 1.1  # the most lift coefficient of the tail
HINGE = 0.5  # how much of a turn of the whole surface one degree of its rear part is worth
TRAVEL = {"elevator": 25.0, "aileron": 20.0, "rudder": 25.0}  # degrees either way
LEVEL = radians(1)  # how far the body has its nose up at the usual speed
BEND = 0.85  # up to this share of the greatest lift, lift grows in proportion to the angle
BLADES = 0.8  # what the blades of a propeller leave of the ideal
MACHS = (0.0, 0.3, 0.5, 0.6, 0.7, 0.75, 0.8, 0.85, 0.9, 0.95)
ANGLES = (*range(-180, -30, 10), *range(-30, 42, 2), *range(50, 181, 10))
SAFE = 1.3  # the least speed for a start over that of the stall
STEP_S = 1 / 120  # JSBSim's own time step
HEIGHTS = tuple(range(0, 18_001, 2000))  # metres, for the tables of thrust
OUTS = ((), (0.0,), (-0.3, 0.3), (-0.3, 0.0, 0.3), (-0.6, -0.3, 0.3, 0.6))  # engines on each half


def _air(height):
    """Density, speed of sound and pressure over that at sea level: the US Standard Atmosphere of 1976."""
    warmth = 1 - 0.0065 * min(height, 11_000) / 288.15
    pressure = warmth**5.25588 * exp(-max(0.0, height - 11_000) / 6341.6)
    return SEA_LEVEL * pressure / warmth, 340.294 * sqrt(warmth), pressure


def _true(speed, height):
    """The true airspeed for a calibrated one, both in m/s."""
    _, sound, pressure = _air(height)
    pushed = ((1 + 0.2 * (speed / 340.294) ** 2) ** 3.5 - 1) / pressure
    return sound * sqrt(5 * ((pushed + 1) ** (2 / 7) - 1))


def _slope(aspect, sweep, mach):
    """Lift coefficient per radian of a wing (Raymer, chapter 12, from the USAF DATCOM)."""
    squeeze = 1 - min(mach, 0.9) ** 2
    return 2 * pi * aspect / (2 + sqrt(4 + (aspect / 0.95) ** 2 * (squeeze + tan(sweep) ** 2)))


def _polar(angle, slope, most, least, friction, induced, aspect):
    """Lift and drag coefficients of a wing at any angle to the air, in radians from where it gives no lift.

    Beyond the stall: Viterna and Corrigan, "Fixed Pitch Rotor Performance of Large Horizontal Axis Wind Turbines",
    1982. They blend the last value before the stall into a flat plate square to the air at 90 degrees.
    """
    if angle < 0:
        lift, drag = _polar(-angle, slope, least, least, friction, induced, aspect)
        return -lift, drag
    flat = 1.11 + 0.018 * min(aspect, 50.0)
    if angle > pi / 2:  # tail first
        return flat / 2 * sin(2 * angle), flat * sin(angle) ** 2 + friction * cos(angle) ** 2
    bend, stall = BEND * most / slope, (2 - BEND) * most / slope
    if angle <= stall:
        past = max(0.0, angle - bend) / (stall - bend)
        lift = slope * angle - (1 - BEND) * most * past**2
        return lift, friction + induced * lift**2 + 0.03 * past**2
    s, c = sin(stall), cos(stall)
    lift = (most - flat * s * c) * s / c**2 * cos(angle) ** 2 / sin(angle)
    drag = (friction + induced * most**2 + 0.03 - flat * s**2) / c * cos(angle)
    return flat / 2 * sin(2 * angle) + lift, flat * sin(angle) ** 2 + drag


class _Airframe:
    """The shape that a few numbers imply, and the forces of the air on it.

    Angles are in radians. An angle of attack counts from the body, which sits level at the usual speed.
    """

    def __init__(self, design):
        habits = HABITS[design.kind]
        self.design, self.habits = design, habits
        self.area, self.span = design.wing_area_m2, design.span_m
        self.weight, self.sweep = design.mass_kg * G, radians(design.sweep_deg)
        strong = {"Propeller aircraft": design.power_kw_each, "Jet": design.thrust_n_each}
        self.engines = int(design.engines) if strong.get(design.kind) else 0
        self.aspect = self.span**2 / self.area
        taper, size = habits.taper, sqrt(self.area)
        root = 2 * self.area / (self.span * (1 + taper))
        self.chord = 2 / 3 * root * (1 + taper + taper**2) / (1 + taper)
        self.length, self.arm = habits.length * size, habits.arm * size
        self.width = self.length / habits.slenderness
        self.tailplane = design.tail * habits.tailplane * self.area * self.chord / self.arm
        self.fin = design.tail * habits.fin * self.area * self.span / self.arm
        self._propellers()
        self._friction(root)
        self._most_lift()
        self._settings()
        self._reach()
        self._sideways()

    # Shape and drag
    def _propellers(self):
        """Raymer, chapter 10: the diameter in metres is 0.56 times the fourth root of the kilowatts."""
        turns = self.design.kind == "Propeller aircraft" and self.engines
        self.power = 1000 * self.design.power_kw_each if turns else 0.0
        self.disc = pi / 4 * (0.56 * (self.power / 1000) ** 0.25) ** 2
        # A stopped or windmilling propeller holds the aircraft back: 0.8 times the area of its blades, a fourteenth of
        # the disc (Raymer, chapter 12). With more than one engine the blades can be turned edge on to the air.
        self.windmill = 0.8 * 0.07 * self.disc if self.engines == 1 else 0.0

    def _friction(self, root):
        """The drag without lift: friction on every surface, times the habits of the kind."""
        habits, thickness = self.habits, self.habits.thickness
        self.pace = min(250.0, sqrt(4 * self.weight / (SEA_LEVEL * self.area)))  # at a lift of 0.5

        def rub(length, laminar):
            """Friction of a smooth plate (Raymer, chapter 12), part laminar and part turbulent."""
            reynolds = max(1e4, SEA_LEVEL * self.pace * length / VISCOSITY)
            squeeze = (1 + 0.144 * (self.pace / 340.3) ** 2) ** 0.65
            turbulent = 0.455 / (log10(reynolds) ** 2.58 * squeeze)
            return laminar * 1.328 / sqrt(reynolds) + (1 - laminar) * turbulent

        def wing_form(thick):  # Hoerner, "Fluid-Dynamic Drag", chapter 6, like the body's below
            return 1 + 2 * thick + 60 * thick**4

        slender = habits.slenderness
        body_form = 1 + 1.5 / slender**1.5 + 7 / slender**3
        exposed = max(0.4 * self.area, self.area - self.width * root)
        wing = (1.977 + 0.52 * thickness) * exposed  # Raymer, chapter 7
        body = pi * self.width * self.length * habits.fullness
        tail = 2.03 * (self.tailplane + self.fin)
        drag = rub(self.chord, habits.laminar) * wing_form(thickness) * wing
        drag += rub(self.length, habits.laminar / 2) * body_form * body
        drag += rub(sqrt(self.tailplane / TAIL_ASPECT), habits.laminar) * wing_form(0.1) * tail
        if self.design.kind == "Jet" and self.engines:
            # Skin of the engine pods, from those of the CFM56, TFE731 and GE90.
            pod = 0.0025 * self.design.thrust_n_each**0.8
            drag += self.engines * rub(max(0.1, sqrt(pod / 2)), 0.0) * 1.2 * pod
        self.friction = habits.extras * drag / self.area
        # What lift costs: the vortices of an almost elliptical wing with a body in its middle, and the friction that
        # grows with lift, with the factor 0.38 of Stanford's SUAVE and of Kroo, "Aircraft Design: Synthesis and
        # Analysis".
        middle = max(0.5, 1 - 2 * (self.width / self.span) ** 2)
        self.induced = 1 / (pi * self.aspect * 0.98 * middle) + 0.38 * self.friction

    def slope(self, mach):
        return _slope(self.aspect, self.sweep, mach)

    def _most_lift(self):
        """Raymer, chapter 12: nine tenths of the section's greatest lift, less with sweep. That of a section grows
        with the Reynolds number; 0.3 for ten times as much is about what Abbott and von Doenhoff, "Theory of Wing
        Sections", and the low-speed tunnel tests of model aircraft sections show."""
        slow = min(250.0, sqrt(2 * self.weight / (SEA_LEVEL * self.area * 1.3)))
        reynolds = SEA_LEVEL * slow * self.chord / VISCOSITY
        section = self.habits.lift + 0.3 * log10(reynolds / 1e6)
        section = min(self.habits.lift + 0.3, max(0.7, section))
        self.section = 0.9 * section * cos(self.sweep)

    def most(self, mach):
        """The greatest lift coefficient of the wing. How it falls with speed is a rule of thumb without a source, and
        the second limit only keeps the stall of a very stubby wing below 35 degrees."""
        return min(self.section / (1 + 1.1 * mach**2), 0.52 * self.slope(mach))

    def wave(self, lift, mach):
        """Drag from shock waves: Korn's equation for swept wings and Lock's fourth power, both as in Mason, "Analytic
        Models for Technology Integration in Aircraft Design", AIAA paper 90-3262."""
        lean = cos(self.sweep)
        rise = self.habits.korn / lean - self.habits.thickness / lean**2
        rise -= min(1.0, abs(lift)) / (10 * lean**3)
        return 20 * max(0.0, mach - (rise - 0.108)) ** 4

    # Balance
    def _settings(self):
        """The angles at which wing and tailplane sit on the body, so that the usual speed needs no elevator."""
        design, lever = self.design, self.arm / self.chord
        self.cg = design.balance / 100
        self.lever = lever + 0.25 - self.cg  # from the centre of gravity to the tail, in chords
        self.share = TAIL_AIR * self.tailplane / self.area
        self.wash = 2 / (pi * self.aspect)  # Etkin and Reid, "Dynamics of Flight", chapter 2
        self.twist = -0.05 * self.aspect / (self.aspect + 2)  # moment of the wing at no lift
        # The body turns the nose away from the wind: Gilruth and White, NACA report 711. Their curve is fitted as in
        # SUAVE. The wing sits this far down the body:
        place = 0.95 - self.arm / self.length
        self.body = (1.5012 * place**2 + 0.538 * place + 0.0331) * self.width**2
        self.body *= self.length / (self.area * self.chord)
        best = sqrt(self.friction / self.induced)
        self.usual_lift = min(best / self.habits.pace**2, 0.6 * self.section)
        self.usual = min(300.0, sqrt(2 * self.weight / (SEA_LEVEL * self.area * self.usual_lift)))
        mach = self.usual / 340.3
        self.set = self.tail_set = 0.0
        slope, tail_slope = self.slope(mach), _slope(TAIL_ASPECT, self.sweep, mach)
        wing = (self.lever * self.usual_lift - self.twist - self.body * LEVEL) / lever
        self.set = wing / slope - LEVEL
        needed = (self.usual_lift - wing) / self.share / tail_slope
        self.tail_set = needed - wing / slope + self.wash * wing
        feel = self.share * tail_slope * (1 - self.wash * slope)  # the tail's part of the slope
        self.steep = slope + feel
        self.neutral = (0.25 * slope + feel * (lever + 0.25) - self.body) / self.steep
        self.elevator_lift = self.share * tail_slope * HINGE
        # How far a tenth of the elevator's travel lifts the nose in the end, in degrees and times the margin of balance
        self.touch = 0.1 * TRAVEL["elevator"] * self.elevator_lift * self.lever / self.steep
        self.tail_slope = tail_slope

    def forces(self, alpha, mach):
        """The lift, drag and pitching moment coefficients with the controls centred."""
        angle = (alpha + self.set + pi) % (2 * pi) - pi
        slope, most = self.slope(mach), self.most(mach)
        lift, drag = _polar(
            angle, slope, most, 0.7 * most, self.friction, self.induced, self.aspect
        )
        drag += self.wave(lift, mach)
        behind = (angle - self.wash * lift + self.tail_set + pi) % (2 * pi) - pi
        tail_most = TAIL_LIFT / (1 + 1.1 * mach**2)
        tail_slope = _slope(TAIL_ASPECT, self.sweep, mach)
        tail_lift, tail_drag = _polar(
            behind, tail_slope, tail_most, tail_most, 0.0, 0.08, TAIL_ASPECT
        )
        # In a stall the centre of the lift moves back from a quarter of the chord to the middle.
        beyond = max(0.0, abs(angle) - (2 - BEND) * most / slope)
        centre = 0.5 - 0.25 * exp(-beyond / 0.26)
        moment = (lift * cos(angle) + drag * sin(angle)) * (self.cg - centre)
        moment += self.twist + self.body * sin(2 * alpha) / 2
        push = tail_lift * cos(behind) + tail_drag * sin(behind)
        moment -= self.share * self.lever * push
        return lift + self.share * tail_lift, drag + self.share * tail_drag, moment

    def _reach(self):
        """The greatest lift coefficient at low speed: with the elevator at its stops, and if it had none."""
        stall = (2 - BEND) * self.most(0.0) / self.slope(0.0) - self.set
        self.top_lift, self.free_lift = 1e-6, 1e-6
        for step in range(41):
            lift, _, moment = self.forces(LEVEL + (stall - LEVEL) * step / 40, 0.0)
            turned = moment / (self.elevator_lift * self.lever)  # radians, positive down
            lift += self.elevator_lift * turned
            self.free_lift = max(self.free_lift, lift)
            if abs(turned) <= radians(TRAVEL["elevator"]):
                self.top_lift = max(self.top_lift, lift)

    # Roll and yaw
    def _sideways(self):
        """What the fin and the body do in a sideslip, and the angle between the two halves of the wing.

        Etkin and Reid, chapters 3 and 5, and Raymer, chapter 16. The dihedral is what makes the spiral neither tighten
        nor open at the usual speed, as far as 4 degrees go. More would make a heavy glider swing from side to side.
        """
        habits, mach = self.habits, self.usual / 340.3
        taper = habits.taper
        self.for_rates = (1 + 3 * taper) / (12 * (1 + taper))  # integrals over a tapered wing
        self.for_angles = (1 + 2 * taper) / (6 * (1 + taper))
        # When only one half lifts, it acts like a wing of half the aspect ratio.
        self.halves = _slope(self.aspect / 2, self.sweep, mach) / self.slope(mach)
        self.fin_side = _slope(FIN_ASPECT, self.sweep, mach) * TAIL_AIR * self.fin / self.area
        self.back = self.arm / self.span
        self.up = (0.25 * self.width + 0.4 * sqrt(1.5 * self.fin)) / self.span
        volume = pi / 4 * self.width**2 * self.length * 0.9 * habits.fullness
        self.side = -self.fin_side - 2 * self.width**2 / self.area
        self.weathercock = self.fin_side * self.back - 1.3 * volume / (self.area * self.span)
        _, yaw, _, damping = self.rates(LEVEL)
        level = 1.15 * yaw * max(0.0, self.weathercock) / -damping
        level -= self.fin_side * self.up + self.swept(self.usual_lift)
        self.dihedral = level / (self.halves * self.slope(0.0) * self.for_angles)
        self.dihedral = min(radians(4), max(radians(-3), self.dihedral))
        self.aileron = self.slope(mach) * self.halves * HINGE
        self.aileron *= (0.3 - 0.23 * (1 - taper)) / (1 + taper)  # from 55 to 95 % of each half
        roll, pitch = habits.gyration
        mass = self.weight / G
        about_x, about_y = mass * (self.span * roll / 2) ** 2, mass * (self.length * pitch / 2) ** 2
        self.inertia = about_x, about_y, 0.9 * (about_x + about_y)  # nearly flat, so almost the sum

    def swept(self, lift):
        """In a sideslip the half that points into the wind lifts more."""
        return 2 * lift * tan(self.sweep) * self.for_angles

    def strip(self, alpha):
        """The coefficients of the force square to the body and along it, from the wing at low speed."""
        angle = (alpha + self.set + pi) % (2 * pi) - pi
        slope, most = self.slope(0.0), self.most(0.0)
        lift, drag = _polar(
            angle, slope, most, 0.7 * most, self.friction, self.induced, self.aspect
        )
        return lift * cos(alpha) + drag * sin(alpha), drag * cos(alpha) - lift * sin(alpha)

    def rates(self, alpha):
        """Roll from rolling, roll from yawing, yaw from rolling and yaw from yawing, per unit of pb/2V or rb/2V.

        Each strip of the wing meets the air at its own angle and speed. So beyond the stall a wing that drops loses
        lift and drops further.
        """
        step = radians(5)
        up, along = self.strip(alpha)
        (more_up, more_along), (less_up, less_along) = (
            self.strip(alpha + step),
            self.strip(alpha - step),
        )
        steep, steep_along = (
            (more_up - less_up) / (2 * step),
            (more_along - less_along) / (2 * step),
        )
        s, c, k = sin(alpha), cos(alpha), self.for_rates
        fin = 2 * self.fin_side
        return (
            -k * (self.halves * steep * c + 2 * up * s) - fin * self.up**2,
            k * (2 * up * c - steep * s) + fin * self.up * self.back,
            k * (steep_along * c + 2 * along * s) + fin * self.up * self.back,
            -k * (2 * along * c - steep_along * s) - fin * self.back**2,
        )

    def hold(self, alpha):
        """What is left at an angle of attack of the ailerons and of the tail with its elevator, from 0 to 1."""
        turn = radians(HINGE * TRAVEL["aileron"] / 2)
        aileron = (self.strip(alpha + turn)[0] - self.strip(alpha - turn)[0]) / (2 * turn)
        turn = radians(HINGE * TRAVEL["elevator"] / 2)
        lift, _, _ = self.forces(alpha, 0.0)
        behind = alpha + self.set - self.wash * lift + self.tail_set
        slope = _slope(TAIL_ASPECT, self.sweep, 0.0)
        ends = []
        for angle in (behind - turn, behind + turn):
            angle = (angle + pi) % (2 * pi) - pi
            up, along = _polar(angle, slope, TAIL_LIFT, TAIL_LIFT, 0.0, 0.08, TAIL_ASPECT)
            ends.append(up * cos(angle) + along * sin(angle))
        tail = (ends[1] - ends[0]) / (2 * turn) / slope
        return min(1.0, max(0.15, aileron / self.slope(0.0))), min(1.0, max(0.15, tail))

    def swing(self):
        """The damping of the swing from side to side, the Dutch roll, at the usual speed. Below zero it grows.

        Etkin and Reid, chapter 6: the lateral equations of motion, here for sideslip, roll rate, yaw rate and bank.
        """
        speed, mass = self.usual, self.weight / G
        push = SEA_LEVEL / 2 * speed**2 * self.area
        turns = self.span / (2 * speed)
        rolls, rolls_by_yaw, yaws_by_roll, yaws = (rate * turns for rate in self.rates(LEVEL))
        slip = -self.halves * self.slope(0.0) * self.for_angles * self.dihedral
        slip -= self.swept(self.usual_lift) + self.fin_side * self.up
        roll = push * self.span / self.inertia[0]
        yaw = push * self.span / self.inertia[2]
        modes = np.linalg.eigvals(
            [
                [push * self.side / (mass * speed), 0.0, -1.0, G / speed],
                [roll * slip, roll * rolls, roll * rolls_by_yaw, 0.0],
                [yaw * self.weathercock, yaw * yaws_by_roll, yaw * yaws, 0.0],
                [0.0, 1.0, 0.0, 0.0],
            ]
        )
        quickest = max(modes, key=lambda mode: abs(mode.imag))
        return -quickest.real / max(abs(quickest), 1e-9)

    # Engines
    def thrust(self, speed, height):
        """The thrust of one engine at full power in newtons, at a true airspeed in m/s."""
        density, sound, pressure = _air(height)
        if self.power:
            # Piston engines lose power with height as Gagg and Farrar found (Raymer, chapter 13). Beyond 350 kW they
            # are taken for turboprops, which lose less; the exponent is a rule of thumb.
            thin = density / SEA_LEVEL
            kept = thin**0.7 if self.power > 350_000 else max(0.0, 1.132 * thin - 0.132)
            power = BLADES * self.power * kept
            if self.power < 150_000:
                # The blades of a small propeller do not turn to suit the speed, and so they hold the engine back when
                # the aircraft flies slowly: by a tenth in a climb, as in the handbook of the Cessna 172.
                power *= min(1.0, 0.75 + 0.2 * speed / self.usual)
            # Momentum theory (McCormick, "Aerodynamics, Aeronautics, and Flight Mechanics", chapter 6): the propeller
            # gives its power to air that passes at w, so the thrust stays finite at rest.
            load = power / (2 * density * self.disc)
            w = speed + cbrt(load)
            for _ in range(6):
                w -= (w**3 - speed * w**2 - load) / (3 * w**2 - 2 * speed * w + 1e-9)
            return power / max(w, 1e-9)
        if self.engines:
            # A turbofan with much bypass air: Mattingly, Heiser and Pratt, "Aircraft Engine Design", chapter 2.
            mach = speed / sound
            heat = 1 + 0.2 * mach**2
            hot = max(0.0, heat * (sound / 340.294) ** 2 - 1)
            left = 1 - 0.49 * sqrt(mach) - 3 * hot / (1.5 + mach)
            return self.design.thrust_n_each * pressure * heat**3.5 * max(0.0, left)
        return 0.0

    # Level flight
    def drag(self, speed, height):
        """In level flight, in newtons, at a true airspeed in m/s."""
        density, sound, _ = _air(height)
        push, mach = density / 2 * speed**2 * self.area, speed / sound
        lift, slope = self.weight / push, self.slope(mach)
        wing = self.lever * lift - self.twist + self.body * self.set
        wing /= self.arm / self.chord + self.body / slope
        most = self.most(mach)
        past = min(1.0, max(0.0, 1 - sqrt(max(0.0, 1 - (wing / most - BEND) / (1 - BEND)))))
        lost = 0.03 * past**2 if wing > BEND * most else 0.0
        return push * (self.friction + self.induced * wing**2 + self.wave(wing, mach) + lost)

    def slowest(self, height, lift=None):
        """The true airspeed at the stall. A wing that is loaded too much never flies: that gives infinity."""
        density, sound, _ = _air(height)
        square = 2 * self.weight / (density * self.area * (lift or self.top_lift))
        room = 1 - 1.1 * square / sound**2  # the greatest lift falls with speed, see most()
        return sqrt(square / room) if room > 0.0 else inf

    def spare(self, speed, height):
        """Thrust less drag in newtons at full power."""
        return self.engines * self.thrust(speed, height) - self.drag(speed, height)

    def speeds(self, slowest):
        """From the stall to almost the speed of sound, each 2 % faster than the last."""
        speed, speeds = min(slowest, 320.0), []
        while speed < 330.0:
            speeds.append(speed)
            speed *= 1.02
        return speeds

    def estimate(self):
        """What the performance formulas say of flight at sea level."""
        speeds = self.speeds(self.slowest(0.0))
        back = SEA_LEVEL / 2 * self.windmill
        glide, best = max((self.weight / (self.drag(v, 0.0) + back * v * v), v) for v in speeds)
        spare = [(v, self.spare(v, 0.0)) for v in speeds]
        level = [v for v, more in spare if more >= 0.0]
        # A climb is flown at the usual speed or slower, whatever the engines could do at a higher one.
        most = max(self.usual, 1.2 * speeds[0])
        climb = max(more * v / self.weight for v, more in spare if v <= most)
        return Estimate(
            speeds[0], glide, best, level[-1] if level else None, climb, 100 * self.neutral
        )

    def band(self, height):
        """The lowest and highest calibrated speed at which it flies steadily at a height, with something to spare:
        1.3 times the stall, as pilots approach a runway, and a tenth more thrust than it needs."""
        slow, sound = self.slowest(height), _air(height)[1]
        fit = []
        for step in range(50):
            speed = 1.02**step * SAFE * min(250.0, self.slowest(0.0))
            true = _true(speed, height)
            strong = self.engines * self.thrust(true, height) > 1.1 * self.drag(true, height)
            if (strong or not self.engines) and SAFE * slow <= 1.001 * true and true < 0.85 * sound:
                fit.append(speed)
        return (fit[0], fit[-1]) if fit else None

    def ranges(self):
        """Where a flight may start: the heights, and the calibrated speeds that it can hold at all of them."""
        slow = min(250.0, self.slowest(0.0))
        least, highest, most = SAFE * slow, 2 * slow, 3000.0
        found = self.band(0.0) if self.engines else None
        if found:
            (least, highest), most = found, 500.0
            wished = min(self.usual, highest)
            while most < 12_000:
                above = self.band(most + 500)
                if not above or min(highest, above[1]) < max(wished, 1.3 * max(least, above[0])):
                    break
                least, highest, most = max(least, above[0]), min(highest, above[1]), most + 500
        least = ceil(10 * least) / 10
        highest = max(least, floor(10 * highest) / 10)
        usual = min(highest, max(least, round(self.usual, 1)))
        low = min(10 * usual, 0.3 * most)
        high = min(0.6 * most, 1.5 * low + usual**2)
        heights = float(ceil(low / 10) * 10), most, float(round(high / 10) * 10)
        return heights, (least, highest, usual)


def estimate(design) -> Estimate:
    """How the design should fly, in a few thousandths of a second."""
    return _Airframe(design).estimate()


# What will go wrong --------------------------------------------------------------------------------


def _about(value, up=True):
    """Two digits are enough for advice, rounded to the safe side."""
    unit = 10.0 ** (floor(log10(value)) - 1)
    return f"{(ceil if up else floor)(value / unit) * unit:,.10g}"


def _kmh(speed):
    return f"{3.6 * speed:,.0f} km/h"


def _enough(design, name, good):
    """The least value of one number of the design with which it is good, or None. More of it must be better."""

    def tried(value):
        return good(_Airframe(replace(design, **{name: value})))

    most = LIMITS[name][1]
    least = max(getattr(design, name), most / 1e5)
    if not tried(most):
        return None
    for _ in range(12):
        middle = sqrt(least * most)
        least, most = (least, middle) if tried(middle) else (middle, most)
    return most


def check(design) -> tuple[str, ...]:
    """What will go wrong with a design and what to change, in plain sentences. Nothing if it should fly well."""
    frame = _Airframe(design)
    return tuple(text for part in CHECKS for text in part(design, frame) if text)


def _check_wing(design, frame):
    if not 3 <= frame.aspect <= 40:
        yield (
            f"The wing is {frame.aspect:,.{0 if frame.aspect > 10 else 1}f} times as long as it is deep. The sums "
            "behind this model hold from 3 to 40 times. With this span, an area of "
            f"{_about(design.span_m**2 / 10)} m² is more usual."
        )
    stall = frame.slowest(0.0, frame.free_lift)
    if stall > FASTEST_STALL:
        # A fifth more than the sum says, because lift falls towards the speed of sound
        needed = 1.2 * 2 * frame.weight / (SEA_LEVEL * frame.free_lift * FASTEST_STALL**2)
        slowest = f"slower than {_kmh(stall)}" if stall < 300 else "at any speed"
        yield (
            f"It weighs so much for its wing that it cannot fly {slowest}. Airliners land at about 250 km/h. Take a "
            f"wing of at least {_about(needed)} m², or a mass of at most "
            f"{_about(design.mass_kg * frame.area / needed, up=False)} kg."
        )
    if stall < SLOWEST_STALL:
        light = (1.1 * SLOWEST_STALL / stall) ** 2
        yield (
            f"It weighs so little for its wing that it flies at {_kmh(stall)}, and a light breeze carries it away. "
            f"Take a wing of at most {_about(frame.area / light, up=False)} m², or a mass of at least "
            f"{_about(design.mass_kg * light)} kg."
        )


def _check_balance(design, frame):
    limit, now = 100 * frame.neutral, design.balance
    if limit - now < 100 * frame.touch / MOST_TOUCH:
        tail = _enough(design, "tail", lambda other: other.neutral - other.cg > other.touch / 4)
        ahead = limit - 100 * max(0.1, frame.touch / 4)
        yield (
            f"The balance is at {now:.0f} %. This aircraft steadies itself only with the balance ahead of "
            f"{limit:.0f} %, so "
            + (
                "it will tip over."
                if now >= limit
                else "a touch of the stick will throw its nose about."
            )
            + (f" Move the balance to {ahead:.0f} %." if ahead > 0 else "")
            + (f" A tail of {ceil(20 * tail) / 20:g} would do as well." if tail else "")
        )
    elif frame.top_lift < 0.8 * frame.free_lift:
        slow = frame.slowest(0.0, frame.free_lift)
        yield (
            f"The nose is so heavy that the elevator cannot hold it up below {_kmh(frame.slowest(0.0))}, although the "
            f"wing could still fly at {_kmh(slow)}. Move the balance back, or take a larger tail."
        )
    if frame.weathercock < LEAST_FIN or frame.swing() < 0.0:
        tail = _enough(
            design, "tail", lambda other: other.weathercock > LEAST_FIN and other.swing() > 0.01
        )
        yield (
            "The tail is too small: when the nose swings to the side, it "
            + (
                "does not come back. "
                if frame.weathercock < LEAST_FIN
                else "swings wider and wider. "
            )
            + (f"Take a tail of {ceil(20 * tail) / 20:g}." if tail else "Take a larger wing.")
        )


def _check_power(design, frame):
    if design.kind == "Glider":
        return
    name, unit = ("thrust_n_each", "N") if design.kind == "Jet" else ("power_kw_each", "kW")
    each = f"{unit} for each engine" if design.engines > 1 else unit
    if not (frame.engines and frame.band(0.0)):
        with_one = replace(design, engines=max(1, design.engines))
        enough = _enough(with_one, name, lambda other: other.band(0.0))
        yield (
            "It has no engine with any power, so it can only glide down."
            if not frame.engines
            else f"The engine{'s are' if frame.engines > 1 else ' is'} too weak to hold the height."
        ) + (f" It needs about {_about(enough)} {each}." if enough else " Make it lighter, too.")
        return
    push = frame.engines * frame.thrust(frame.usual, 0.0) / frame.weight
    if push > MOST_PUSH:
        much = getattr(design, name) * (MOST_PUSH / push) ** 1.5
        yield (
            f"The power pushes {push:,.2g} times as hard as the aircraft weighs, so a touch of the throttle shoots it "
            f"away. {_about(much, up=False)} {each} would be plenty."
        )
    elif frame.estimate().top_m_s > 320:
        yield (
            "At full power it would reach the speed of sound, and this flight model is not made for that. Take less "
            "power, or do not open the throttle all the way."
        )


FASTEST_STALL, SLOWEST_STALL = 115.0, 3.0  # m/s
MOST_TOUCH = 8.0  # degrees that the nose may rise for a tenth of the elevator's travel
LEAST_FIN = 0.02  # yawing moment coefficient for each radian of sideslip
MOST_PUSH = 1.5
CHECKS = (_check_wing, _check_balance, _check_power)


# JSBSim's files -----------------------------------------------------------------------------------


def _node(parent, tag, value=None, **attributes):
    node = ElementTree.SubElement(parent, tag, attributes)
    if value is not None:
        node.text = value if isinstance(value, str) else f"{value:.6g}"
    return node


def _place(parent, tag, x, y, z, **attributes):
    node = _node(parent, tag, unit="M", **attributes)
    for axis, value in zip("xyz", (x, y, z)):
        _node(node, axis, value)


def _table(parent, rows, values, columns=(), across="velocities/mach", down="aero/alpha-deg"):
    """A table of numbers: a row for each angle, and with columns a value for each of these too."""
    table = _node(parent, "table")
    _node(table, "independentVar", down, lookup="row")
    if columns:
        _node(table, "independentVar", across, lookup="column")
    lines = [" ".join(f"{column:g}" for column in columns)] if columns else []
    for row, value in zip(rows, values):
        numbers = value if columns else (value,)
        lines.append(" ".join([f"{row:g}", *(f"{number:.5g}" for number in numbers)]))
    _node(table, "tableData", "\n".join(["", *lines, ""]))


def _term(axis, name, *factors):
    """One part of a force or moment: a product of properties, numbers and functions of one property."""
    product = _node(_node(axis, "function", name=f"aero/own/{name}"), "product")
    for factor in factors:
        if isinstance(factor, tuple):
            _node(_node(product, factor[0]), "property", factor[1])
        else:
            _node(product, "property" if isinstance(factor, str) else "value", factor)
    return product


def _aerodynamics(root, frame):
    air = _node(root, "aerodynamics")
    lift, drag, side, roll, pitch, yaw = (
        _node(air, "axis", name=name) for name in ("LIFT", "DRAG", "SIDE", "ROLL", "PITCH", "YAW")
    )
    angles = [radians(angle) for angle in ANGLES]
    # Lift, drag and the pitching moment come from the air that moves in the aircraft's plane of symmetry. So they fade
    # when it flies sideways.
    ahead, wing = "aero/qbarUW-psf", "metrics/Sw-sqft"
    chord = "metrics/cbarw-ft"
    whole = [[frame.forces(angle, mach) for mach in MACHS] for angle in angles]
    for number, (axis, *arms) in enumerate(((lift,), (drag,), (pitch, chord))):
        product = _term(axis, ("lift", "drag", "pitch")[number], ahead, wing, *arms)
        values = [[forces[number] for forces in row] for row in whole]
        _table(product, ANGLES, values, MACHS)
    holds = [frame.hold(angle) for angle in angles]
    tail = [hold for _, hold in holds]
    power = frame.elevator_lift
    elevator = "fcs/elevator-pos-rad"
    _table(_term(lift, "lift-elevator", ahead, wing, power, elevator), ANGLES, tail)
    moment = -power * frame.lever
    _table(_term(pitch, "pitch-elevator", ahead, wing, chord, moment, elevator), ANGLES, tail)
    # A tail that swings down meets the air at a steeper angle (Etkin and Reid, chapter 5).
    swing = 2 * frame.share * frame.tail_slope * frame.lever
    turning = ("aero/ci2vel", "velocities/q-aero-rad_sec")
    lag = ("aero/ci2vel", "aero/alphadot-rad_sec", frame.wash * frame.slope(0.0))
    _term(lift, "lift-turning", ahead, wing, swing, *turning)
    _term(pitch, "pitch-turning", ahead, wing, chord, -swing * frame.lever, *turning)
    _term(pitch, "pitch-lag", ahead, wing, chord, -swing * frame.lever, *lag)
    # JSBSim turns the aircraft with the moments at the beginning of each time step. That feeds quick oscillations, and
    # a model aircraft would shake itself off course. These two parts add what the moments gain by the step's end.
    stiff = frame.steep * (frame.cg - frame.neutral) * STEP_S
    _term(pitch, "pitch-step", ahead, wing, chord, stiff, "velocities/q-aero-rad_sec")
    any_way, span = ("aero/qbar-psf", wing), "metrics/bw-ft"
    p, r = "velocities/p-aero-rad_sec", "velocities/r-aero-rad_sec"
    _term(yaw, "yaw-step", *any_way, span, -frame.weathercock * STEP_S, r)
    if frame.windmill:
        _term(drag, "drag-propeller", "aero/qbar-psf", frame.windmill * FT_PER_M**2)

    slip, straight = ("sin", "aero/beta-rad"), ("cos", "aero/beta-rad")
    _term(side, "side-slip", *any_way, frame.side, slip, straight)
    _term(drag, "drag-slip", *any_way, -frame.side, slip, slip)
    rudder, aileron = "fcs/rudder-pos-rad", "fcs/left-aileron-pos-rad"
    push = HINGE * frame.fin_side
    _term(side, "side-rudder", *any_way, push, rudder)
    _term(roll, "roll-rudder", *any_way, span, push * frame.up, rudder)
    _term(yaw, "yaw-rudder", *any_way, span, -push * frame.back, rudder)
    _term(yaw, "yaw-slip", *any_way, span, frame.weathercock, slip)
    ups = [frame.strip(angle)[0] for angle in angles]
    dihedral = frame.halves * frame.slope(0.0) * frame.for_angles * frame.dihedral
    fin = frame.fin_side * frame.up
    values = [-dihedral * hold - frame.swept(up) - fin for (hold, _), up in zip(holds, ups)]
    _table(_term(roll, "roll-slip", *any_way, span, slip), ANGLES, values)
    values = [frame.aileron * hold for hold, _ in holds]
    _table(_term(roll, "roll-aileron", *any_way, span, aileron), ANGLES, values)
    # The aileron that lifts one side also holds it back, by 0.2 to 0.3 of the lift in the DATCOM. Ailerons that go
    # further up than down, as nearly all do, take about half of that away.
    values = [-0.1 * up * value for up, value in zip(ups, values)]
    _table(_term(yaw, "yaw-aileron", *any_way, span, aileron), ANGLES, values)
    rates = zip(*(frame.rates(angle) for angle in angles))
    for axis, name, rate in (
        (roll, "roll-rolling", p),
        (roll, "roll-yawing", r),
        (yaw, "yaw-rolling", p),
        (yaw, "yaw-yawing", r),
    ):
        product = _term(axis, name, *any_way, span, "aero/bi2vel", rate)
        _table(product, ANGLES, next(rates))


def _controls(root, engines):
    controls = _node(root, "flight_control", name="Your own")
    for name, trim, output in (
        ("elevator", "pitch", "elevator"),
        ("aileron", "roll", "left-aileron"),
        ("rudder", "yaw", "rudder"),
    ):
        channel = _node(controls, "channel", name=name)
        total = _node(channel, "summer", name=f"fcs/{name}-sum")
        _node(total, "input", f"fcs/{name}-cmd-norm")
        _node(total, "input", f"fcs/{trim}-trim-cmd-norm")
        clip = _node(total, "clipto")
        _node(clip, "min", -1.0)
        _node(clip, "max", 1.0)
        gain = _node(channel, "pure_gain", name=f"fcs/{name}-turn")
        _node(gain, "input", f"fcs/{name}-sum")
        _node(gain, "gain", radians(TRAVEL[name]))
        _node(gain, "output", f"fcs/{output}-pos-rad")
    channel = _node(controls, "channel", name="engines")
    for number in range(engines):
        # JSBSim's turbine gives thrust with the square of its throttle. The root makes half the lever half the thrust.
        lever = _node(channel, "fcs_function", name=f"fcs/lever-{number}")
        inside = _node(_node(_node(lever, "function"), "sqrt"), "max")
        _node(inside, "value", 0.0)
        _node(inside, "property", f"fcs/throttle-cmd-norm[{number}]")
        clip = _node(lever, "clipto")
        _node(clip, "min", 0.0)
        _node(clip, "max", 1.0)
        _node(lever, "output", f"fcs/throttle-pos-norm[{number}]")
    # The engines use no fuel. JSBSim's turbine would burn as much as an airliner's even in a model aircraft.
    freeze = _node(channel, "fcs_function", name="fcs/no-fuel-used")
    _node(_node(freeze, "function"), "value", 1.0)
    _node(freeze, "output", "propulsion/fuel_freeze")


def _model(frame, key):
    """The aircraft's file. Places are in metres behind the nose, to the right and up."""
    design = frame.design
    root = ElementTree.Element("fdm_config", name=design.name, version="2.0", release="BETA")
    header = _node(root, "fileheader")
    _node(header, "author", "AeroSystems Studio")
    _node(header, "description", "Worked out from a few numbers by aerostudio/sandbox_builder.py")
    wing = 0.95 * frame.length - frame.arm
    middle = wing + (frame.cg - 0.25) * frame.chord, 0.0, 0.0
    metrics = _node(root, "metrics")
    for tag, unit, value in (
        ("wingarea", "M2", frame.area),
        ("wingspan", "M", frame.span),
        ("chord", "M", frame.chord),
        ("htailarea", "M2", frame.tailplane),
        ("htailarm", "M", frame.arm),
        ("vtailarea", "M2", frame.fin),
        ("vtailarm", "M", frame.arm),
    ):
        _node(metrics, tag, value, unit=unit)
    _place(metrics, "location", *middle, name="AERORP")
    _place(metrics, "location", 0.12 * frame.length, 0.0, 0.3 * frame.width, name="EYEPOINT")
    _place(metrics, "location", *middle, name="VRP")
    masses = _node(root, "mass_balance")
    for tag, value in zip(("ixx", "iyy", "izz"), frame.inertia):
        _node(masses, tag, value, unit="KG*M2")
    _node(masses, "emptywt", design.mass_kg, unit="KG")
    _place(masses, "location", *middle, name="CG")
    ground = _node(root, "ground_reactions")
    back = middle[0] + 0.06 * frame.length
    wheels = [("Nose wheel", 0.12 * frame.length, 0.0)]
    wheels += [
        (f"{side} wheel", back, out * frame.span) for side, out in (("Left", -0.1), ("Right", 0.1))
    ]
    if design.kind == "Glider":
        wheels = [("Main wheel", middle[0], 0.0), ("Tail wheel", 0.95 * frame.length, 0.0)]
    stiff = design.mass_kg * G / (0.1 * frame.width) / len(wheels)
    for name, x, y in wheels:
        contact = _node(ground, "contact", type="BOGEY", name=name)
        _place(contact, "location", x, y, -frame.width)
        for tag, value in (
            ("static_friction", 0.8),
            ("dynamic_friction", 0.5),
            ("rolling_friction", 0.02),
        ):
            _node(contact, tag, value)
        _node(contact, "spring_coeff", stiff, unit="N/M")
        _node(contact, "damping_coeff", stiff * sqrt(0.1 * frame.width / G), unit="N/M/SEC")
    engines = _node(root, "propulsion")
    for out in OUTS[frame.engines]:
        engine = _node(engines, "engine", file=key)
        thruster = _node(engine, "thruster", file="direct")
        _place(thruster, "location", middle[0], out * frame.span / 2, 0.0)
    _controls(root, frame.engines)
    _aerodynamics(root, frame)
    return root


def _engine(frame, key):
    """The engine's file: JSBSim's turbine, with the thrust from a table. It serves the propellers as well, because it
    is the only engine of JSBSim that takes its thrust from a table."""
    root = ElementTree.Element("turbine_engine", name=key)
    most = frame.thrust(0.0, 0.0)
    for tag, value in (
        ("milthrust", most * LBF_PER_N),
        ("bypassratio", 0.0 if frame.power else 6.0),  # sets only how fast it answers the throttle
        ("tsfc", 0.6),
        ("idlen1", 30.0),
        ("idlen2", 60.0),
        ("maxn1", 100.0),
        ("maxn2", 100.0),
    ):
        _node(root, tag, value)
    _node(_node(root, "function", name="IdleThrust"), "value", 0.0)
    function = _node(root, "function", name="MilThrust")
    if frame.power:
        # The drag of a stopped propeller is always part of the aircraft's. A running one makes up for it.
        name, rows = "velocities/u-aero-fps", [10.0 * step for step in range(33)]
        values = [
            [
                (frame.thrust(speed, height) + _air(height)[0] / 2 * speed**2 * frame.windmill)
                / most
                for height in HEIGHTS
            ]
            for speed in rows
        ]
        rows = [speed * FT_PER_M for speed in rows]
    else:
        name, rows = "velocities/mach", [0.05 * step for step in range(20)]
        values = [
            [frame.thrust(mach * _air(height)[1], height) / most for height in HEIGHTS]
            for mach in rows
        ]
    columns = [height * FT_PER_M for height in HEIGHTS]
    _table(function, rows, values, columns, "atmosphere/density-altitude", name)
    return root


def _key(name):
    """A folder's name for an aircraft's. Two names never share one, whatever signs they have."""
    plain = "".join(sign if sign.isascii() and sign.isalnum() else "_" for sign in name.lower())
    return f"own_{plain[:24]}_{zlib.crc32(name.encode()):08x}"


def build(design, folder) -> Craft:
    """Write the files of a design into a folder laid out as JSBSim's own, and return what the Sandbox flies."""
    frame, key, folder = _Airframe(design), _key(design.name), Path(folder)
    files = {Path("aircraft", key, f"{key}.xml"): _model(frame, key)}
    if frame.engines:
        files[Path("engine", f"{key}.xml")] = _engine(frame, key)
        files[Path("engine", "direct.xml")] = ElementTree.Element("direct", name="Direct")
    for place in ("engine", "systems"):
        (folder / place).mkdir(parents=True, exist_ok=True)
    for place, root in files.items():
        (folder / place).parent.mkdir(parents=True, exist_ok=True)
        ElementTree.indent(root)
        ElementTree.ElementTree(root).write(folder / place, encoding="utf-8", xml_declaration=True)
    heights, speeds = frame.ranges()
    kind = design.kind[0].lower() + design.kind[1:]
    return Craft(
        key=key,
        name=design.name,
        kind="Your own",
        about=f"Your own {kind}: {design.span_m:.3g} m across and {design.mass_kg:,.0f} kg. Change one number at a "
        "time and see what it does.",
        law="wing",
        power="none" if not frame.engines else "propeller" if frame.power else "jet",
        engines=frame.engines,
        altitude_m=heights,
        speed_m_s=speeds,
        credit="Worked out here from the numbers of its builder",
        note=NOTE,
        folder=folder,
        sweep_deg=design.sweep_deg,
        design_json=json.dumps(asdict(design), ensure_ascii=False, separators=(",", ":")),
    )


NOTE = (
    "A rough flight model, worked out from a few numbers with textbook formulas. It has no flaps, its engines use no "
    "fuel, and nothing breaks however hard you fly it."
)


# The designs that a person keeps ------------------------------------------------------------------


def _shelf():
    """The folder of the saved designs, next to Studio's settings."""
    return Path(settings.store().fileName()).parent / "aircraft"


def save(design):
    """Keep a design for the next time. One with the same name is replaced. Raises OSError if that is impossible."""
    folder = _shelf()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        with atomic_write(folder / f"{_key(design.name)}.json") as file:
            file.write(json.dumps(asdict(design), indent=2).encode())
    except OSError as error:
        raise OSError(f"Studio could not save the aircraft in {folder}.") from error


def saved() -> tuple[Design, ...]:
    """The kept designs by name. A file that is damaged or that something else put there is left out."""
    found = []
    for path in _shelf().glob("*.json"):
        try:
            design = Design(**json.loads(path.read_bytes()))
            if _key(design.name) == path.stem:  # not the copy of another
                found.append(design)
        except (OSError, ValueError, TypeError, AttributeError, RecursionError):
            continue
    return tuple(sorted(found, key=lambda design: design.name.casefold()))


def forget(name):
    """Delete a saved design. It is no error if there is none."""
    (_shelf() / f"{_key(name)}.json").unlink(missing_ok=True)
