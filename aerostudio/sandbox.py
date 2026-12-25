"""One flight in the Sandbox: an aircraft, the person at the controls, and everything that can happen to them.

`Sandbox(craft, setup)` starts in steady flight or releases a balloon. Then `advance(seconds)` flies on. What `pilot` asks for,
the air and the aircraft itself can change at any moment in between. The same start and the same wishes give the
same flight, turbulence included, so that two flights can be compared.
"""

from collections import namedtuple
from dataclasses import replace
from math import cos, hypot, isfinite, pi, radians, sin

from .sandbox_airships import Airship, Balloon
from .sandbox_model import FT_PER_M, KT_PER_M_S, LB_PER_KG, Model
from .sandbox_rotors import Helicopter, Multirotor
from .sandbox_types import N_PER_LBF, Pilot, SandboxError, Setup, State
from .sandbox_units import UNITS
from .sandbox_wing import Wing

LAWS = {
    "wing": Wing,
    "helicopter": Helicopter,
    "multirotor": Multirotor,
    "airship": Airship,
    "balloon": Balloon,
}
RECORD_S = 0.1  # how often the flight goes into the history
MOST_RECORDS = 18_000  # half an hour; a longer flight keeps every second record, and so on
SETTLE_S = 45.0  # flown with the changes that the setup asks for, before the clock starts
CHECK_S = 5.0  # the last of these, in which the flight must be steady
SEED = 20  # of the turbulence
# Turbulence after MIL-F-8785C: the wind at 20 feet, 25, 50 and 75 ft/s for light, moderate and severe, and JSBSim's
# number for each of these on the standard's chart for greater heights.
SEVERE_FT_S = 75.0
SEVERITY = (3, 4, 6)
MILSPEC = "atmosphere/turbulence/milspec"
# Landing gear of airliners is made for 10 ft/s downwards, and for 6 ft/s at take-off mass (CS-25.473).
SOFT_M_S = 1.83
HARD_M_S = 3.05

Gust = namedtuple("Gust", "start_s length_s north east down")  # speeds in m/s
Change = namedtuple("Change", "wing power drag balance north east")  # the last two are the wind
AS_BUILT = Change(1.0, 1.0, 1.0, 0.0, 0.0, 0.0)
# How far each of them moves in a second. A strong wind that came all at once would stop a glider in the air.
PACE = Change(0.25, 0.5, 0.5, 0.05, 1.5, 1.5)


class Sandbox:
    def __init__(self, craft, setup, units=UNITS["metric"]):
        """Begin a flight, or raise SandboxError. The units are those of the sentences that a person reads."""
        self.craft, self.setup, self.units = craft, setup, units
        for name, (least, most, _), say in (
            ("altitude_m", craft.altitude_m, units.say_height),
            ("speed_m_s", craft.speed_m_s, units.say_speed),
        ):
            if not least <= getattr(setup, name) <= most:
                raise SandboxError(
                    f"The {craft.name} starts between {say(least)} and {say(most)} here."
                )
        self.model = Model(craft)
        fdm = self.fdm = self.model.fdm
        fdm["simulation/randomseed"] = SEED
        self.step_s = fdm.get_delta_t()
        names = {line.split(" ")[0] for line in fdm.query_property_catalog("").splitlines()}
        self.feet = [name for name in names if name.endswith("/WOW")]
        self.fuel = "propulsion/total-fuel-lbs" in names  # gliders have no tanks
        self.area, self.place = fdm["metrics/Sw-sqft"], fdm["metrics/aero-rp-x-in"]
        self.chord = fdm["metrics/cbarw-ft"] * 12  # in inches, as the place
        self.steps, self.until_s = 0, 0.0
        self.every = round(RECORD_S / self.step_s)  # steps from one record to the next
        self.time_s = self.north_m = self.east_m = 0.0
        self.gusts, self.load_kg = [], 0.0
        self.pushed = False
        self.over = ""  # why the flight has ended, in a sentence
        self.now = self.wish = AS_BUILT
        self.law = LAWS[craft.law](fdm, craft)
        try:
            self.law.begin(setup)
            self.pilot = self.holds()
            self._settle()
            self.state = self._read()
        except (RuntimeError, ArithmeticError, ValueError):
            changed = setup != Setup(setup.altitude_m, setup.speed_m_s)
            raise SandboxError(
                f"With these changes the {craft.name} cannot fly steadily at this height and speed. "
                "Take some of them back, or start at another height or speed."
                if changed
                else f"The {craft.name} cannot fly steadily at this height and speed. "
                "Start at another height or speed."
            ) from None
        self.history = [self.state]

    def holds(self):
        """The pilot who keeps the height, speed and heading of the start. Without engines the height has to go."""
        setup, engines = self.setup, self.craft.power != "none"
        if self.craft.law == "balloon":
            return Pilot(throttle=0)
        return Pilot(
            throttle=self.law.throttle,
            hold_altitude_m=setup.altitude_m if engines else None,
            hold_speed_m_s=setup.speed_m_s,
            hold_heading_deg=0.0,
        )

    def _settle(self):
        """Fly the changes that the setup asks for into steady flight, before the clock starts."""
        setup, fdm = self.setup, self.fdm
        self.carry(setup.load_kg)
        self.change(wing=setup.wing, power=setup.power, drag=setup.drag, balance=setup.balance)
        self.set_wind(setup.wind_m_s, setup.wind_from_deg)
        if self.craft.law == "balloon":
            # Start at the instant of release, before buoyancy has accelerated the balloon.
            fdm.run_ic()  # include the extra load in the first reading
            self.set_turbulence(setup.turbulence)
            return
        seconds = SETTLE_S if setup.load_kg or self.wish != self.now else CHECK_S
        while self.time_s < seconds:
            self._step(settling=True)
            # What it loses on the way comes back, so that it cannot meet the ground or thicker air.
            fdm["position/h-sl-ft"] = setup.altitude_m * FT_PER_M
            if self.time_s > seconds - CHECK_S and not self._steady():
                raise ValueError("this is no steady flight")
        self.set_turbulence(setup.turbulence)
        self.steps = 0
        self.time_s = self.north_m = self.east_m = 0.0

    def _steady(self):
        """Whether it flies upright and at the wished speed, and neither falls nor swings."""
        state = self._read()
        return (
            abs(self.law.missing(self.pilot, state)) < max(2.0, 0.05 * self.setup.speed_m_s)
            and abs(state.climb_m_s) < max(1.0, 0.5 * state.true_airspeed_m_s)
            and abs(state.load_factor_g - 1) < 0.3
            and abs(state.bank_deg) < 35
        )

    # Changes in the air
    def change(self, **wishes):
        """Change the wing, power or drag (times the real one), or the balance (chords further aft)."""
        self.wish = self.wish._replace(**wishes)

    def carry(self, load_kg):
        """Carry a load at the centre of gravity, or let it go."""
        self.load_kg = load_kg
        self.model.carry(load_kg)

    def set_wind(self, speed_m_s, from_deg):
        angle = radians(from_deg)
        self.change(north=-speed_m_s * cos(angle), east=-speed_m_s * sin(angle))

    def set_turbulence(self, share):
        """0 for calm air to 1 for severe, after MIL-F-8785C."""
        fdm, share = self.fdm, min(max(share, 0.0), 1.0)
        fdm["atmosphere/turb-type"] = 3 if share else 0
        fdm[f"{MILSPEC}/windspeed_at_20ft_AGL-fps"] = share * SEVERE_FT_S
        fdm[f"{MILSPEC}/severity"] = SEVERITY[max(0, round(3 * share) - 1)]

    def gust(self, up_m_s=0.0, from_right_m_s=0.0, length_s=2.0):
        """A gust that swells and fades, as in the rules for airliners: one minus a cosine."""
        heading = radians(self.fdm["attitude/psi-deg"])
        north, east = from_right_m_s * sin(heading), -from_right_m_s * cos(heading)
        self.gusts.append(Gust(self.time_s, length_s, north, east, -up_m_s))

    def fail(self, number=None):
        """Stop one engine, counted from 0, or all of them."""
        for engine in range(self.craft.engines) if number is None else [number]:
            self.law.fail(engine)

    def restart(self):
        self.law.restart()

    # Flight
    def advance(self, seconds):
        """Fly on for about this long and return the new state. Nothing moves after the end of the flight."""
        self.until_s += seconds
        last = int((self.until_s + 1e-9) / self.step_s)  # a rounding error must not cost a step
        while self.steps < last and not self.over:
            before = self.state
            try:
                self._step()
                due = self.steps % self.every == 0
                low = self.fdm["position/h-agl-ft"] < 200.0
                if due or low or self.steps == last:
                    self.state = self._read()
            except (RuntimeError, ArithmeticError, ValueError):
                self._end(
                    f"The flight model of the {self.craft.name} cannot go on from here. "
                    "This is further from normal flight than it was made for."
                )
                break
            if due:
                self._record()
            if low and self._touches():
                self._end(landing(self.craft, before, self.units))
        return self.state

    def _step(self, settling=False):
        fdm, dt, then = self.fdm, self.step_s, self.now
        self._air(dt)
        self.law.steer(self.pilot, dt)
        self._push(self._take_along(then) if settling else (0.0, 0.0, 0.0))
        fdm.run()
        self.steps += 1
        self.time_s = self.steps * dt
        self.north_m += fdm["velocities/v-north-fps"] / FT_PER_M * dt
        self.east_m += fdm["velocities/v-east-fps"] / FT_PER_M * dt

    def _record(self):
        self.history.append(self.state)
        if len(self.history) >= MOST_RECORDS:
            del self.history[1::2]
            self.every *= 2

    def _end(self, why):
        self.over = why
        if self.history[-1] is not self.state:
            self.history.append(self.state)

    def _air(self, dt):
        """Move the wind and the changes to the aircraft towards what is wished, and add the gusts."""
        fdm = self.fdm
        if self.now != self.wish:
            self.now = Change(
                *(
                    now + min(max(wish - now, -pace * dt), pace * dt)
                    for now, wish, pace in zip(self.now, self.wish, PACE)
                )
            )
            self.law.power = self.now.power
            fdm["metrics/Sw-sqft"] = self.area * self.now.wing
            # Moving the wing forward by an inch does the same as moving the centre of gravity aft by one.
            fdm["metrics/aero-rp-x-in"] = self.place - self.now.balance * self.chord
            fdm["atmosphere/wind-north-fps"] = self.now.north * FT_PER_M
            fdm["atmosphere/wind-east-fps"] = self.now.east * FT_PER_M
        if self.gusts:
            self.gusts = [g for g in self.gusts if self.time_s < g.start_s + g.length_s]
            for name in ("north", "east", "down"):
                fdm[f"atmosphere/gust-{name}-fps"] = FT_PER_M * sum(
                    getattr(g, name)
                    * (1 - cos(2 * pi * (self.time_s - g.start_s) / g.length_s))
                    / 2
                    for g in self.gusts
                )

    def _take_along(self, then):
        """The push, in pounds, with which the wind of the start takes the aircraft along while it gets up.

        That wind has always been there, so the aircraft must not feel it come. The nose points north.
        """
        fdm = self.fdm
        share = fdm["inertia/mass-slugs"] * FT_PER_M / self.step_s
        north, east = share * (self.now.north - then.north), share * (self.now.east - then.east)
        pitch = fdm["attitude/theta-rad"]
        return north * cos(pitch), east, north * sin(pitch)

    def _push(self, extra):
        """Push at the centre of gravity with what more or less power and drag give, and with this on top."""
        power, drag = self.now.power - 1, self.now.drag - 1
        push = any((power, drag, *extra))
        if push or self.pushed:
            fdm = self.fdm
            more = power * self.law.engines_lbf()
            back = drag * fdm["forces/fwx-aero-lbs"] / max(1.0, fdm["velocities/vt-fps"])
            through = (fdm[f"velocities/{axis}-aero-fps"] for axis in "uvw")
            force = (
                more * pull - back * moving + rest
                for pull, moving, rest in zip(self.law.PULL, through, extra)
            )
            self.model.push(force, (0.0, 0.0, 0.0))
        self.pushed = push

    def _read(self):
        return read_state(
            self.law, self.time_s, self.north_m, self.east_m, fuel=self.fuel, drag=self.now.drag
        )

    def _touches(self):
        return self.state.height_m <= 0 or any(self.fdm[foot] for foot in self.feet)


def read_state(law, time_s, north_m, east_m, *, fuel=True, drag=1.0):
    """Read the same instruments for a live flight and for the trimmed trainer comparison."""
    fdm = law.fdm
    elevator, aileron, rudder = law.stick()
    state = State(
        time_s=time_s,
        altitude_m=fdm["position/h-sl-ft"] / FT_PER_M,
        height_m=fdm["position/h-agl-ft"] / FT_PER_M,
        airspeed_m_s=fdm["velocities/vc-kts"] / KT_PER_M_S,
        true_airspeed_m_s=fdm["velocities/vt-fps"] / FT_PER_M,
        mach=fdm["velocities/mach"],
        ground_speed_m_s=fdm["velocities/vg-fps"] / FT_PER_M,
        climb_m_s=fdm["velocities/h-dot-fps"] / FT_PER_M,
        heading_deg=fdm["attitude/psi-deg"] % 360,
        pitch_deg=fdm["attitude/theta-deg"],
        bank_deg=fdm["attitude/phi-deg"],
        alpha_deg=fdm["aero/alpha-deg"],
        beta_deg=fdm["aero/beta-deg"],
        load_factor_g=fdm["accelerations/Nz"],
        north_m=north_m,
        east_m=east_m,
        mass_kg=fdm["inertia/weight-lbs"] / LB_PER_KG,
        fuel_kg=fdm["propulsion/total-fuel-lbs"] / LB_PER_KG if fuel else 0.0,
        thrust_n=law.thrust_n(),
        lift_n=fdm["forces/fwz-aero-lbs"] * N_PER_LBF,
        drag_n=fdm["forces/fwx-aero-lbs"] * N_PER_LBF * drag,
        throttle=law.throttle,
        elevator=elevator,
        aileron=aileron,
        rudder=rudder,
        flaps=fdm["fcs/flap-pos-norm"],
        gear=fdm["gear/gear-pos-norm"] if law.craft.gear else 1.0,
        engines=law.running(),
    )
    # A comparison with something that is not a number is never true, so this finds that as well.
    if not (abs(state.altitude_m) < 2e5 and state.mach < 30 and isfinite(state.bank_deg)):
        raise ValueError("the model has lost its numbers")
    return state


def landing(craft, before, units):
    """Say how the aircraft met the ground, from the moment before."""
    down, speed = max(0.0, -before.climb_m_s), before.ground_speed_m_s
    if down >= HARD_M_S:
        return (
            f"Hit the ground at {units.say_speed(hypot(speed, down))}, "
            f"sinking at {units.say_climb(down)}."
        )
    if abs(before.bank_deg) >= 10:
        return "Touched the ground on its side."
    if not -5 < before.pitch_deg < 20:
        return f"Touched the ground {'tail' if before.pitch_deg > 0 else 'nose'} first."
    if craft.gear and before.gear < 0.9:
        return f"Down without landing gear, at {units.say_speed(speed)}."
    if craft.law == "wing" and before.airspeed_m_s > craft.speed_m_s[0]:
        return (
            f"Touched down at {units.say_speed(before.airspeed_m_s)}. That is too fast for a landing, "
            "because at this speed it still flies."
        )
    if down < SOFT_M_S:
        return f"Landed softly, at {units.say_climb(down)} downwards."
    return f"Landed hard, at {units.say_climb(down)} downwards. A real aircraft would need a check."


def usual_setup(craft, **changes):
    """The setup with which an aircraft starts when nobody asks for anything else."""
    return replace(Setup(craft.altitude_m[2], craft.speed_m_s[2]), **changes)
