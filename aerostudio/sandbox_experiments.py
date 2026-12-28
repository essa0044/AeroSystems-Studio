"""Experiments that the Sandbox does at the press of a button, and what came of them in a sentence or two.

Each experiment is a script. It asks something of the pilot, waits for the aircraft to do it, measures and says what it
saw. The scripts are generators that hand back control while they wait, so that the page can draw the flight in
between. What they say is the answer of the flight model, and no judgement of the real aircraft.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from math import asin, degrees, hypot, pi

from .flight import CROSSWIND_RAMP_S, DT_HZ, FT_PER_KNOT_SECOND, comparison_case, run_flight
from .sandbox import RECORD_S, SEVERE_FT_S, Sandbox, read_state
from .sandbox_model import FT_PER_M
from .sandbox_types import Craft, Law, SandboxError, Setup, State
from .sandbox_units import UNITS

G = 9.80665
KM_PER_NAUTICAL_MILE = 1.852
GUST_M_S = 10.0  # up; the rules for light aircraft ask for 15 m/s and for less at height
RISING_M_S = 3.0  # a good thermal on a summer day
SLOWING_S = 200.0  # at most, until it stalls; the Concorde needs nearly all of it
FLARE_M = (
    40.0  # above the ground; below it a helicopter slows down to land, which is no glide any more
)
PART = {  # what carries each family of aircraft
    "wing": "wing",
    "helicopter": "rotor",
    "multirotor": "propellers",
    "airship": "hull",
    "balloon": "envelope",
}


@dataclass(frozen=True)
class Experiment:
    """One button."""

    key: str
    name: str  # what the button says
    about: str  # what happens and what to watch
    most_s: float  # it is over by then


@dataclass(frozen=True)
class Comparison:
    """The actual inputs of this run, independent of the current controls."""

    experiment: Experiment
    setup: Setup
    wind_ramp_s: tuple[float, float] | None = None


@dataclass(frozen=True)
class Flight:
    """A whole flight with one experiment in it, to lay beside another."""

    label: str
    craft: Craft
    history: tuple[State, ...]
    result: str
    values: dict[str, tuple[float, str]]
    comparison: Comparison | None = None


class Ended(Exception):
    """The flight is over, so there is nothing left to wait for."""


# What the scripts do with the aircraft
def ask(box, **wishes):
    """Change what the pilot asks for. The page may hold on to the pilot, so it stays the same one."""
    for name, value in wishes.items():
        setattr(box.pilot, name, value)


def level(box, **wishes):
    """Ask for steady flight at the present height. Flaps, gear and brakes stay as they are."""
    pilot, now = box.pilot, box.state
    least, most, _ = box.craft.speed_m_s
    speed = now.airspeed_m_s if pilot.hold_speed_m_s is None else pilot.hold_speed_m_s
    heading = now.heading_deg if pilot.hold_heading_deg is None else pilot.hold_heading_deg
    holds = replace(
        box.holds(),
        hold_speed_m_s=min(max(speed, least), most),
        hold_heading_deg=heading,
        flaps=pilot.flaps,
        gear_down=pilot.gear_down,
        speedbrake=pilot.speedbrake,
    )
    if holds.hold_altitude_m is not None:
        holds.hold_altitude_m = now.altitude_m
    ask(box, **vars(holds) | wishes)


def wait(box, seconds, until=None):
    """Fly on for some seconds, or until something is true. Return whether it became true."""
    end = box.time_s + seconds - 1e-6
    while box.time_s < end:
        yield
        if box.over:
            raise Ended
        if until is not None and until(box.state):
            return True
    return False


def since(box, time_s):
    return [state for state in box.history if state.time_s >= time_s] or [box.state]


def calm(box):
    """Whether it flies steadily for two seconds now: hardly any bank, and the speed and climb as wished."""
    now, climbs = box.state, [state.climb_m_s for state in box.history[-21:]]
    return (
        len(climbs) > 20
        and abs(now.bank_deg) < 2
        and abs(now.airspeed_m_s - box.pilot.hold_speed_m_s) < 1
        and max(climbs) - min(climbs) < 0.5
    )


def steady(box, engines=True, **wishes):
    """Bring the aircraft into steady flight, from whatever it is doing."""
    if box.craft.law == "balloon":
        return  # the weather balloon has no controls
    if engines and box.craft.engines and not any(box.state.engines):
        box.restart()
    level(box, **wishes)
    if not calm(box):
        yield from wait(box, 30, lambda state: calm(box))


def turned(before, after):
    """From one heading to the other the short way round, in degrees and positive to the right."""
    return (after.heading_deg - before.heading_deg + 180) % 360 - 180


# How numbers read in a sentence
def short(value):
    """One digit after the point below ten, and none above."""
    value = round(value, 1) + 0.0  # which turns -0.0 into 0.0
    return f"{value:.1f}" if abs(value) < 9.95 else f"{value:,.0f}"


def far(units, metres):
    """A distance over the ground."""
    if units is UNITS["metric"]:
        return f"{short(metres / 1000)} km" if metres >= 995 else f"{metres:,.0f} m"
    return f"{short(metres / 1000 / KM_PER_NAUTICAL_MILE)} nautical miles"


def of_speed(units, value):
    return value * units.per_m_s, units.speed


def of_height(units, value):
    return value * units.per_m, units.height


def of_climb(units, value):
    return value * units.climb_per_m_s, units.climb


# The experiments
def engines(box, units):
    yield from steady(box, engines=False)
    start = box.state
    box.fail()
    try:
        yield from wait(box, 55)
    except Ended:
        pass
    flown = since(box, start.time_s)
    end = flown[-1]
    if box.craft.law == "airship":
        higher = end.altitude_m - start.altitude_m
        where = (
            "at the same height"
            if abs(higher) < 0.5
            else f"{units.say_height(abs(higher))} {'higher' if higher > 0 else 'lower'}"
        )
        return (
            f"Its gas keeps it up. After {end.time_s - start.time_s:.0f} s it is {where} and has slowed to "
            f"{units.say_speed(end.airspeed_m_s)}.",
            {
                "Sink": of_climb(units, -higher / max(end.time_s - start.time_s, 0.1)),
                "Speed at the end": of_speed(units, end.airspeed_m_s),
            },
        )
    # The first part is the change from flight with engines to a steady glide.
    flown = [state for state in flown if state.height_m > FLARE_M] or flown
    before, after = flown[len(flown) * 5 // 11], flown[-1]
    down = max(before.altitude_m - after.altitude_m, 0.1)
    ratio = hypot(after.north_m - before.north_m, after.east_m - before.east_m) / down
    sink = down / max(after.time_s - before.time_s, 0.1)
    values = {
        "Glide ratio": (ratio, f"{units.height} per {units.height}"),
        "Sink": of_climb(units, sink),
    }
    if ratio < 0.5:
        said = (
            f"It does not glide. It fell {units.say_height(start.altitude_m - end.altitude_m)} in "
            f"{end.time_s - start.time_s:.1f} s."
        )
    else:
        said = f"It glides {short(ratio)} times as far as it comes down, and sinks at {units.say_climb(sink)}."
        if not box.over:
            said += f" From here that is {far(units, end.height_m * ratio)}."
    return f"{said} {box.over}".strip(), values


def propeller(box, units):
    yield from steady(box)
    start = box.state
    box.fail(0)
    try:
        yield from wait(box, 15)
    except Ended:
        pass
    finally:
        box.restart()
    seen = since(box, start.time_s)
    end = seen[-1]
    tipped = max(abs(state.bank_deg) for state in seen)
    fallen = start.altitude_m - end.altitude_m
    if not box.over:
        level(box, hold_heading_deg=start.heading_deg)
    said = (
        f"Three propellers cannot keep it level. It tipped by {tipped:.0f}° and fell "
        f"{units.say_height(fallen)} in {end.time_s - start.time_s:.1f} s. {box.over}"
    )
    return said.strip(), {
        "Tipped by": (tipped, "°"),
        "Height lost": of_height(units, fallen),
    }


def one_engine(box, units):
    box.restart()
    yield from steady(box)
    start = box.state
    box.fail(0)
    try:
        yield from wait(box, 40)
    finally:
        box.restart()
    now = box.state
    swing = max((turned(start, state) for state in since(box, start.time_s)), key=abs)
    rudder = abs(now.rudder - start.rudder)
    level(box)
    side = "left" if swing < 0 else "right"
    keeps = (
        "and the others hold the height"
        if now.climb_m_s > -0.5
        else f"but it sinks at {units.say_climb(-now.climb_m_s)}"
    )
    return (
        f"The nose swung {short(abs(swing))}° to the {side}. With {100 * rudder:.0f} % of the rudder it flies "
        f"straight on, {keeps}.",
        {
            "Nose swing": (abs(swing), "°"),
            "Rudder needed": (100 * rudder, "%"),
            "Climb": of_climb(units, now.climb_m_s),
        },
    )


def gust(box, units):
    yield from steady(box)
    if not box.craft.engines:  # its sinking settles later, and the lift is measured against that
        yield from wait(box, 10)
    start = box.state
    chord = box.chord * 0.0254
    length = min(max(25 * chord / max(start.true_airspeed_m_s, 1.0), 1.0), 5.0)
    box.gust(up_m_s=GUST_M_S, length_s=length)
    yield from wait(box, length + 5)
    if box.craft.law == "airship":  # it goes on rising for a while
        yield from wait(box, 60, lambda state: state.climb_m_s < 0)
    seen = since(box, start.time_s)
    loads = [state.load_factor_g for state in seen]
    # Without the gust it would have gone on as before, which for a glider is down.
    lifted = max(
        state.altitude_m - start.altitude_m - start.climb_m_s * (state.time_s - start.time_s)
        for state in seen
    )
    return (
        f"The {PART[box.craft.law]} carried {max(loads):.1f} times the aircraft's weight for a moment, "
        f"and the gust lifted it by {units.say_height(lifted)}.",
        {
            "Highest load": (max(loads), "g"),
            "Lowest load": (min(loads), "g"),
            "Lifted by": of_height(units, lifted),
        },
    )


def stall(box, units):
    yield from steady(box)
    start = box.state
    ask(box, throttle=0.0, hold_speed_m_s=None, hold_altitude_m=start.altitude_m)
    pulls = False
    if box.craft.power == "propeller":
        yield from wait(box, 5)
        # The Camel's engine pulls so hard when it idles that the speed never runs out.
        pulls = box.state.thrust_n > 0.5 * box.state.drag_n
        if pulls:
            box.fail()
    best, held_s = box.state, box.time_s
    stalled = False

    def lift(state):
        """The lift for the present speed: it grows as the nose comes up, until the wing stalls."""
        return state.lift_n / state.airspeed_m_s**2

    def gives_up(state):
        """Whether the wing has stalled, or gives no more lift for some seconds although it sinks."""
        nonlocal best, held_s, stalled
        past = state.alpha_deg - best.alpha_deg
        stalled = past > 5 or past > 0.5 and lift(state) < 0.97 * lift(best)
        more = lift(state) > 1.001 * lift(best)
        if more:
            best = state
        if more or state.climb_m_s > -0.5:
            held_s = state.time_s
        return stalled or state.time_s - held_s > 5

    try:
        gave_up = yield from wait(box, SLOWING_S, gives_up)
    finally:
        if pulls:
            box.restart()
    broke = box.state
    up = max(state.pitch_deg for state in since(box, start.time_s))
    # As a pilot does: first the nose down and the throttle open, and only with speed back to level flight.
    ask(box, throttle=1.0, hold_altitude_m=None, pitch_deg=-8.0)
    yield from wait(
        box,
        25,
        lambda state: state.airspeed_m_s > 1.3 * broke.airspeed_m_s and state.alpha_deg < 10,
    )
    level(box, hold_speed_m_s=start.airspeed_m_s)
    if box.craft.engines:
        ask(box, hold_altitude_m=start.altitude_m)
    yield from wait(box, 25, lambda state: state.climb_m_s > min(-1, 2 * start.climb_m_s))
    seen = since(box, start.time_s)
    slowest = min(state.airspeed_m_s for state in seen)
    lost = start.altitude_m - min(state.altitude_m for state in seen)
    speed = units.say_speed(slowest)
    if stalled:
        said = f"The wing gave up at {speed}, with the nose {up:.0f}° up."
    elif gave_up:
        said = f"It did not stall, but at {speed} it could not hold its height any more."
    else:
        said = f"It did not stall. At {speed} it still held its height."
    if gave_up:
        said += f" It lost {units.say_height(lost)} until it flew on."
    return said, {
        "Lowest speed": of_speed(units, slowest),
        "Nose up": (up, "°"),
        "Height lost": of_height(units, lost),
    }


def round_in(seen):
    """How long a full circle takes at the rate of these states, and how far it is across."""
    around = abs(sum(turned(a, b) for a, b in zip(seen, seen[1:])))
    seconds = 360 * (seen[-1].time_s - seen[0].time_s) / max(around, 0.1)
    speed = sum(state.true_airspeed_m_s for state in seen) / len(seen)
    return seconds, speed * seconds / pi


def turn(box, units):
    yield from steady(box)
    start = box.state
    if not box.craft.engines:  # near its slowest speed a wing has no lift to spare for a turn
        yield from steady(box, hold_speed_m_s=box.craft.speed_m_s[1])

    def too_much(state):
        """Whether the stick was all the way back for two seconds, so that it cannot turn any more tightly."""
        return min(each.elevator for each in since(box, state.time_s - 2)) > 0.98

    entry, bank = box.state, 45.0
    ask(box, bank_deg=bank, hold_heading_deg=None)
    yield from wait(box, 8)
    while bank < 60:
        ask(box, bank_deg=bank + 5)
        if (yield from wait(box, 5, too_much)):
            ask(box, bank_deg=bank)
            break
        bank += 5
    yield from wait(box, 6)
    before = box.state
    yield from wait(box, 10)
    after = box.state
    seen = since(box, before.time_s)
    load = sum(state.load_factor_g for state in seen) / len(seen)
    leant = sum(state.bank_deg for state in seen) / len(seen)
    seconds, across = round_in(seen)
    lost = max(entry.altitude_m - after.altitude_m, 0.0)
    level(box, hold_speed_m_s=start.airspeed_m_s, hold_heading_deg=after.heading_deg)
    said = (
        f"Banked {leant:.0f}°, the {PART[box.craft.law]} carries {load:.1f} times the weight. "
        f"A full circle takes {seconds:.0f} s and is {far(units, across)} across."
    )
    if lost > 10:
        said += f" It lost {units.say_height(lost)} on the way."
    return said, {
        "Bank": (leant, "°"),
        "Load": (load, "g"),
        "Circle across": of_height(units, across),
        "Time for a circle": (seconds, "s"),
        "Height lost": of_height(units, lost),
    }


def circle(box, units):
    yield from steady(box)
    ask(box, bank_deg=60.0, hold_heading_deg=None)  # more than the fins can do: all the way over
    yield from wait(box, 25)
    before = box.state
    yield from wait(box, 35)
    after = box.state
    seconds, across = round_in(since(box, before.time_s))
    level(box, hold_heading_deg=after.heading_deg)
    return (
        f"A full circle takes {seconds:.0f} s and is {far(units, across)} across.",
        {"Circle across": of_height(units, across), "Time for a circle": (seconds, "s")},
    )


def top_speed(box, units):
    yield from steady(box)
    start = box.state
    ask(box, throttle=1.0, hold_speed_m_s=None)
    yield from wait(box, 10)
    done = yield from wait(
        box,
        110,
        lambda state: abs(state.airspeed_m_s - box.history[-50:][0].airspeed_m_s) < 0.15,
    )
    now = box.state
    level(box, hold_speed_m_s=start.airspeed_m_s)
    sound = ", faster than sound" if now.mach > 1 else ""
    more = "" if done else " It was still speeding up."
    return (
        f"At full throttle it reaches {units.say_speed(now.airspeed_m_s)} in level flight{sound}.{more}",
        {
            "Top speed": of_speed(units, now.airspeed_m_s),
            "Times the speed of sound": (now.mach, ""),
        },
    )


def climb(box, units):
    yield from steady(box)
    start = box.state
    ask(box, throttle=1.0, hold_altitude_m=None)

    def nose(state):
        """Point the nose where the thrust to spare goes into height, and none into speed."""
        # With the drag and the angle of attack of this moment the nose would chase its own swings.
        spare = (state.thrust_n - start.drag_n) / (state.mass_kg * G)
        up = start.alpha_deg + degrees(asin(min(max(spare, -0.5), 0.9)))
        slow = min(max(start.airspeed_m_s - state.airspeed_m_s, -10), 10)
        ask(box, hold_speed_m_s=None, pitch_deg=up - slow)

    steer = nose if box.craft.law == "wing" else None  # a drone goes straight up
    yield from wait(box, 15, steer)
    before = box.state
    yield from wait(box, 15, steer)
    now = box.state
    rate = (now.altitude_m - before.altitude_m) / (now.time_s - before.time_s)
    level(box, hold_speed_m_s=start.airspeed_m_s)
    return (
        f"At full throttle it climbs at {units.say_climb(rate)}.",
        {"Climb": of_climb(units, rate)},
    )


def storm(box, units):
    yield from steady(box)
    start = box.state
    before = box.fdm["atmosphere/turbulence/milspec/windspeed_at_20ft_AGL-fps"] / SEVERE_FT_S
    box.set_turbulence(1.0)
    try:
        yield from wait(box, 45)
    finally:
        box.set_turbulence(before)
    seen = since(box, start.time_s)
    loads = [state.load_factor_g for state in seen]
    bank = max(abs(state.bank_deg) for state in seen)
    values = {
        "Highest load": (max(loads), "g"),
        "Lowest load": (min(loads), "g"),
        "Largest bank": (bank, "°"),
    }
    if box.craft.law == "airship":  # hardly any load, but the air takes it along
        heights = [state.altitude_m for state in seen]
        moved = max(heights) - min(heights)
        return (
            f"The storm carried it up and down by {units.say_height(moved)} and tipped it by up to "
            f"{bank:.0f}°.",
            values | {"Height swings by": of_height(units, moved)},
        )
    return (
        f"The load on the {PART[box.craft.law]} jumped between {min(loads):.1f} and {max(loads):.1f} times "
        f"the weight, and the storm tipped the aircraft by up to {bank:.0f}°.",
        values,
    )


def let_go(box, units):
    yield from steady(box)
    start = box.state
    # The stick of the helicopter counts from where the controls are in steady flight, and that of a wing from zero.
    there = 0.0 if box.craft.law == "helicopter" else 1.0
    pitch, roll, yaw = (there * at for at in (start.elevator, start.aileron, start.rudder))
    ask(box, direct=True, stick_pitch=pitch + 0.1, stick_roll=roll, rudder=yaw)
    ask(box, throttle=start.throttle)
    try:
        yield from wait(box, 1)
        ask(box, stick_pitch=pitch)
        yield from wait(
            box, 110, lambda state: abs(state.bank_deg) > 45 or abs(state.pitch_deg) > 45
        )
    finally:
        ask(box, direct=False, stick_pitch=0.0, stick_roll=0.0, rudder=0.0)
    now = box.state
    level(box, hold_speed_m_s=start.airspeed_m_s)
    last = since(box, max(start.time_s, now.time_s - 60))
    seconds = now.time_s - last[0].time_s
    rate = (now.altitude_m - last[0].altitude_m) / seconds
    off = [s.altitude_m - last[0].altitude_m - rate * (s.time_s - last[0].time_s) for s in last]
    swing, bank = max(off) - min(off), abs(now.bank_deg)
    values = {
        "Height swings by": of_height(units, swing),
        "Bank at the end": (bank, "°"),
        "Climb at the end": of_climb(units, rate),
    }
    wrong = [f"banked {bank:.0f}°"] if bank > 5 else []
    if abs(rate - start.climb_m_s) > 0.02 * start.true_airspeed_m_s:
        wrong.append(f"{'climbed' if rate > 0 else 'sank'} at {units.say_climb(abs(rate))}")
    if wrong:
        return (
            f"It did not come back to steady flight by itself. After {now.time_s - start.time_s:.0f} s it "
            f"{' and '.join(wrong)}.",
            values,
        )
    said = "It came back to steady flight by itself within two minutes."
    if swing >= 1:
        said += f" At the end its height still swung by {units.say_height(swing)}."
    return said, values


def drift(box, units):
    """Measure ground displacement, including the aircraft's own motion through the air."""
    if box.craft.law != "balloon":
        level(box)
    start = box.state
    yield from wait(box, 60)
    north = box.state.north_m - start.north_m
    east = box.state.east_m - start.east_m
    height = box.state.altitude_m - start.altitude_m

    def direction(distance, positive, negative):
        if not round(distance * units.per_m):
            return ""
        return f"{units.say_height(abs(distance))} {positive if distance > 0 else negative}"

    travel = [
        direction(north, "north", "south"),
        direction(east, "east", "west"),
        direction(height, "up", "down"),
    ]
    moved = ", ".join(filter(None, travel)) or f"less than 1 {units.height}"
    return (
        f"In one minute it moved {moved}.",
        {
            "North": of_height(units, north),
            "East": of_height(units, east),
            "Height change": of_height(units, height),
        },
    )


def rising_air(box, units):
    yield from steady(box)
    start = box.state
    box.gust(up_m_s=RISING_M_S, length_s=60.0)
    yield from wait(box, 60)
    best = max(state.climb_m_s for state in since(box, start.time_s))
    gained = box.state.altitude_m - start.altitude_m
    return (
        f"In the rising air it climbed at up to {units.say_climb(best)} and "
        f"{'gained' if gained > 0 else 'lost'} {units.say_height(abs(gained))} in a minute.",
        {"Climb": of_climb(units, best), "Height gained": of_height(units, gained)},
    )


# Each script with the chart in CHARTS that tells most about it
SCRIPTS = {
    "engines": (engines, "Height"),
    "glide": (engines, "Height"),
    "propeller": (propeller, "Bank"),
    "stall": (stall, "Speed"),
    "gust": (gust, "Load"),
    "turn": (turn, "Load"),
    "circle": (circle, "Bank"),
    "one_engine": (one_engine, "Bank"),
    "climb": (climb, "Height"),
    "top_speed": (top_speed, "Speed"),
    "storm": (storm, "Load"),
    "let_go": (let_go, "Height"),
    "rising_air": (rising_air, "Height"),
    "drift": (drift, "East"),
}
EXPERIMENTS = (
    Experiment(
        "engines",
        "Cut the power",
        "The power goes off. Watch how far it still gets, and how it comes down.",
        90,
    ),
    Experiment(
        "glide",
        "See how far it glides",
        "It glides on at this speed. Watch how much height it pays for the distance.",
        90,
    ),
    Experiment(
        "propeller",
        "Stop one propeller",
        "One of the four propellers stops. Watch whether the other three can keep it level.",
        50,
    ),
    Experiment(
        "stall",
        "Stall it",
        "It slows down and the nose comes up, until the wing cannot carry it any more.",
        290,
    ),
    Experiment(
        "gust",
        "Hit a gust",
        "It flies into a strong gust from below. Watch the load and the height.",
        105,
    ),
    Experiment(
        "turn",
        "Turn steeply",
        "It banks up to 60° and flies a circle. Watch the load grow.",
        105,
    ),
    Experiment(
        "circle",
        "Turn tightly",
        "The rudder goes over as far as it can. Watch how much room it takes to turn.",
        95,
    ),
    Experiment(
        "one_engine",
        "Cut one engine",
        "The left engine stops. Watch the nose swing and the rudder work against it.",
        75,
    ),
    Experiment(
        "climb",
        "Climb",
        "Full throttle at the present speed. Watch how fast the height grows.",
        65,
    ),
    Experiment(
        "top_speed",
        "Open the throttle",
        "Full throttle at the present height. Watch the speed grow, and where it stops.",
        155,
    ),
    Experiment(
        "storm",
        "Fly into a storm",
        "Severe turbulence for 45 seconds. Watch the load and the bank.",
        80,
    ),
    Experiment(
        "let_go",
        "Let go of the stick",
        "A short pull, then nobody touches the controls. Does it come back to steady flight?",
        145,
    ),
    Experiment(
        "rising_air",
        "Find rising air",
        "The air rises for a minute. Watch the height.",
        95,
    ),
    Experiment(
        "drift",
        "Drift",
        "Set a wind from the west in Change. See how far east it travels in one minute.",
        95,
    ),
)
# For a helicopter and a drone, speed and climb at full power would be what the autopilot allows and not what the
# aircraft can do.
FITS = {
    "helicopter": ("engines", "gust", "turn", "storm", "let_go", "drift"),
    "multirotor": ("engines", "propeller", "climb", "storm", "drift"),
    "airship": ("engines", "gust", "circle", "top_speed", "storm", "drift"),
    "balloon": ("drift", "gust", "rising_air"),
}
LEFT_OUT = {  # where the answer of the model is nonsense
    "turn": ("Shuttle",),  # the stick is all the way back at once, and it only dives
    "stall": ("Shuttle", "X15", "x24b"),  # their lift grows however high the nose is
    "let_go": ("Shuttle", "X15", "x24b"),  # they are too low before there is an answer
    # They fly through the speed of sound as if it were nothing.
    "top_speed": ("A320", "737", "B747", "787-8", "MD11"),
}


def fitting(craft) -> tuple[Experiment, ...]:
    """The experiments that make sense for this aircraft."""
    if craft.law in FITS:
        return tuple(each for each in EXPERIMENTS if each.key in FITS[craft.law])
    fits = {
        "engines": craft.engines > 0,
        "glide": craft.engines == 0,
        "propeller": False,
        "circle": False,
        "one_engine": craft.engines > 1,
        "climb": craft.engines > 0,
        "top_speed": craft.engines > 0,
        "rising_air": craft.engines == 0 and craft.speed_m_s[0] < 50,
    }
    return tuple(
        each
        for each in EXPERIMENTS
        if fits.get(each.key, True) and craft.key not in LEFT_OUT.get(each.key, ())
    )


class Run:
    """One experiment under way, from the present state of the flight."""

    def __init__(self, experiment, sandbox, units=UNITS["metric"]):
        self.experiment, self.sandbox = experiment, sandbox
        self.done = False
        self.result = ""  # one or two sentences, once it is done
        self.values = {}  # the numbers in it with their units, under the same names for every aircraft
        self._script = SCRIPTS[experiment.key][0](sandbox, units)
        self.step()

    def step(self):
        """Look at the flight and move the pilot when it is time. Call it after every advance() of at most 0.1 s."""
        if self.done:
            return
        try:
            next(self._script)
        except StopIteration as end:
            self.done = True
            self.result, self.values = end.value
        except Ended:
            self.done = True
            self.result = f"The flight ended before there was an answer. {self.sandbox.over}"

    def stop(self):
        """The person has taken over. Turbulence and engines go back to what they were, but not after "Cut the power"."""
        self._script.close()
        self.done = True


def fly(experiment, craft, setup, label, units=UNITS["metric"]) -> Flight:
    """Fly one experiment from the start of a new flight, as fast as it computes."""
    box = Sandbox(craft, setup, units)
    run = Run(experiment, box, units)
    while not run.done:
        box.advance(0.1)
        run.step()
    return Flight(
        label, craft, tuple(box.history), run.result, run.values, Comparison(experiment, setup)
    )


# The trainer trims both aircraft itself. These comparisons cannot start from
# the live aircraft in Try or accept changes from the Sandbox.
TRAINER_STEP = Experiment(
    "trainer_step",
    "Trainer throttle step",
    "Both start at 3,000 ft in calm air. Throttle drops 15 percentage points after 5 s.",
    40,
)
TRAINER_WIND = Experiment(
    "trainer_wind",
    "Trainer crosswind",
    "Both start at 3,000 ft. Wind from the west rises from calm to 10 kt between 5 and 10 s.",
    40,
)
TRAINER_CHARTS = {TRAINER_STEP: "Height", TRAINER_WIND: "Bank"}


class _TrainerControls(Law):
    """Read the fixed commands of either trimmed trainer in the Sandbox stick directions."""

    def stick(self):
        return (
            -self.fdm["fcs/elevator-cmd-norm"],
            self.fdm["fcs/aileron-cmd-norm"],
            -self.fdm["fcs/rudder-cmd-norm"],
        )


def trainer_step(craft, units) -> Flight:
    """Run the original throttle comparison."""
    return trainer_comparison(craft, units, TRAINER_STEP)


def trainer_comparison(craft, units, experiment) -> Flight:
    """Record the Trainer flight comparison at the same cadence as other Sandbox flights."""
    history = []
    north_m = east_m = 0.0
    every = round(RECORD_S * DT_HZ)

    def record(fdm, step):
        nonlocal north_m, east_m
        if step:
            north_m += fdm["velocities/v-north-fps"] / (FT_PER_M * DT_HZ)
            east_m += fdm["velocities/v-east-fps"] / (FT_PER_M * DT_HZ)
        if step % every == 0:
            controls = _TrainerControls(fdm, craft)
            controls.throttle = fdm["fcs/throttle-cmd-norm"]
            history.append(read_state(controls, step / DT_HZ, north_m, east_m))

    try:
        case = comparison_case(craft.key, crosswind=experiment == TRAINER_WIND)
        run_flight(case, observe_step=record)
    except (ValueError, RuntimeError) as error:
        raise SandboxError(str(error)) from error
    first, last = history[0], history[-1]
    # These exercises use the trainer's fixed trim and weather, never the Sandbox sliders.
    setup = Setup(
        altitude_m=case.altitude_ft / FT_PER_M,
        speed_m_s=case.airspeed_kcas * FT_PER_KNOT_SECOND / FT_PER_M,
        wind_m_s=case.crosswind_kt * FT_PER_KNOT_SECOND / FT_PER_M,
        wind_from_deg=270 if case.crosswind_kt else 0,
    )
    if experiment == TRAINER_WIND:
        peak = max(abs(state.bank_deg) for state in history)
        return Flight(
            craft.name,
            craft,
            tuple(history),
            f"With controls held at trim, the bank reached {peak:.1f}°.",
            {
                "Peak bank": (peak, "°"),
                "Final bank": (last.bank_deg, "°"),
                "Heading change": (turned(first, last), "°"),
                "East": of_height(units, last.east_m),
            },
            Comparison(experiment, setup, CROSSWIND_RAMP_S),
        )
    height = last.altitude_m - first.altitude_m
    speed = last.airspeed_m_s - first.airspeed_m_s
    return Flight(
        craft.name,
        craft,
        tuple(history),
        f"Throttle went from {first.throttle:.1%} to {last.throttle:.1%}.",
        {
            "Height change": of_height(units, height),
            "Speed change": of_speed(units, speed),
            "Final bank": (last.bank_deg, "°"),
            "Final heading": (last.heading_deg, "°"),
        },
        Comparison(experiment, setup),
    )


# What a comparison can draw over time: a title, a unit, and the number for a state and the first one of its flight, in
# SI. "speed", "height" and "climb" stand for the units that the person has chosen.
CHARTS: dict[str, tuple[str, str, Callable[[State, State], float]]] = {
    # Aircraft start at 300 m and at 13,000 m. On one axis only the change says something.
    "Height": (
        "Height from the start",
        "height",
        lambda state, first: state.altitude_m - first.altitude_m,
    ),
    "Speed": ("Speed", "speed", lambda state, first: state.airspeed_m_s),
    "Climb": ("Climb", "climb", lambda state, first: state.climb_m_s),
    "North": ("North from the start", "height", lambda state, first: state.north_m - first.north_m),
    "East": ("East from the start", "height", lambda state, first: state.east_m - first.east_m),
    "Bank": ("Bank", "°", lambda state, first: state.bank_deg),
    "Load": ("Load in times the weight", "g", lambda state, first: state.load_factor_g),
    "Throttle": ("Throttle", "%", lambda state, first: 100 * state.throttle),
    "Angle of attack": ("Angle of attack", "°", lambda state, first: state.alpha_deg),
}


def chart_for(experiment) -> str:
    """The key in CHARTS of what tells most about this experiment."""
    if experiment in TRAINER_CHARTS:
        return TRAINER_CHARTS[experiment]
    return SCRIPTS[experiment.key][1]
