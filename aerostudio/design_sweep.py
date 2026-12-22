"""Design sweeps and constrained optimisation of the electric endurance chain (6.4 and 7.4).

Each design is a complete EnduranceCase with the mass of its own cells and wing area, flown at its own best airspeed or
at one airspeed for all. Every number comes from endurance.sweep() or endurance.chain() run on that case, so the chain's
bases and limits apply unchanged. docs/design-sweeps.md gives the method, the mass rule and the limits.
"""

import csv
import io
from dataclasses import asdict, dataclass, fields, replace
from itertools import product
from math import isfinite
from numbers import Real
from sys import float_info

from . import aero_lab as aero, drive_limits, endurance

MAX_VALUES = 8  # of each input, so at most 64 designs
CELL_MASS_KG = 0.046  # assumed: one 18650 cell, as behind endurance.CELL_HEAT_CAPACITY_J_PER_K
WING_MASS_KG_PER_M2 = 1.0  # assumed: the mass that each square metre of planform area brings
# How each design's airspeed is chosen, by the name in the card's Design airspeed box.
AIRSPEEDS = {
    "endurance": "Its best endurance",
    "range": "Its best range",
    "chain": "The airspeed set in Endurance",
}
OBJECTIVES = {
    "auto": "Match design airspeed",
    "endurance": "Longest endurance",
    "range": "Greatest range",
    "mass": "Lowest mass",
    "power": "Lowest pack power",
}


@dataclass(frozen=True)
class Limits:
    """Optional design requirements. Equality satisfies each limit."""

    max_mass_kg: float | None = None
    min_range_km: float | None = None
    max_bay_c: float | None = None
    max_pack_a: float | None = None

    def __post_init__(self):
        for value, name, unit in (
            (self.max_mass_kg, "Maximum mass", "kg"),
            (self.min_range_km, "Minimum range", "km"),
            (self.max_bay_c, "Maximum bay temperature", "°C"),
            (self.max_pack_a, "Maximum pack current", "A"),
        ):
            if value is None:
                continue
            # Compare before converting a potentially very large integer to float.
            if (
                not isinstance(value, Real)
                or isinstance(value, bool)
                or not abs(value) <= float_info.max
            ):
                raise ValueError(f"{name} must be finite in {unit}.")
            if unit != "°C" and value < 0:
                raise ValueError(f"{name} must be at least 0 {unit}.")

    def violations(self, mass_kg, chain, pack_a):
        reasons = []
        for name, actual, bound, unit, minimum in (
            ("Mass", mass_kg, self.max_mass_kg, "kg", False),
            ("Range", chain.range_km, self.min_range_km, "km", True),
            ("Peak bay temperature", chain.peak_bay_temperature_c, self.max_bay_c, "°C", False),
            ("Peak pack current", pack_a, self.max_pack_a, "A", False),
        ):
            if bound is None:
                continue
            high, low = (bound, actual) if minimum else (actual, bound)
            if drive_limits.exceeds(high, low):
                relation = "below the minimum" if minimum else "above the maximum"
                shown, limit = f"{actual:g}", f"{bound:g}"
                if shown == limit:
                    shown, limit = str(actual), str(bound)
                reasons.append(f"{name} is {shown} {unit}, {relation} of {limit} {unit}.")
        return tuple(reasons)


@dataclass(frozen=True)
class SweptInput:
    """An input that can vary: its field in WingCase or EnduranceCase, its name and unit as on the card, and the range
    that its field on the card allows."""

    name: str
    text: str
    unit: str
    lowest: float
    highest: float
    whole: bool = False

    @property
    def phrase(self):
        """The name inside a sentence; "motor Kv" keeps its capital."""
        return self.text[0].lower() + self.text[1:]

    @property
    def title(self):
        return f"{self.text} ({self.unit})" if self.unit else self.text

    def heading(self, value):
        """A value as a row or column heading: "0.4 m²" or "3 cells"."""
        return f"{value} cell{'s' * (value != 1)}" if self.whole else f"{value:g} {self.unit}"

    def describe(self, value):
        """A value in words: "wing planform area 0.4 m²" or "1 cell in parallel"."""
        if self.whole:
            return f"{value} {self.phrase.replace('cells', 'cell') if value == 1 else self.phrase}"
        return f"{self.phrase} {value:g} {self.unit}"


INPUTS = {
    item.name: item
    for item in (
        SweptInput("area_m2", "Wing planform area", "m²", 0.01, 20),
        SweptInput("chord_m", "Wing chord", "m", 0.02, 2),
        SweptInput("mass_kg", "Supported mass", "kg", 0.01, 100),
        SweptInput("parasite_drag_area_m2", "Parasite drag area", "m²", 0, 0.1),
        SweptInput("propeller_diameter_m", "Propeller diameter", "m", 0.05, 2),
        SweptInput("motor_kv_rpm_per_v", "Motor Kv", "rpm/V", 10, 5000),
        SweptInput("series_cells", "Cells in series", "", 1, 24, True),
        SweptInput("parallel_cells", "Cells in parallel", "", 1, 24, True),
    )
}
WING_INPUTS = frozenset(field.name for field in fields(aero.WingCase)) & set(INPUTS)


@dataclass(frozen=True)
class Design:
    """One combination: what it is, and its chain or the reason it was refused."""

    values: tuple[float, float]  # in the order of DesignSweep.inputs
    case: endurance.EnduranceCase  # complete, with the design's own mass
    airspeed_m_s: float | None  # None when no airspeed could be chosen
    chain: endurance.Chain | None
    refusal: str = ""
    speed_note: str = ""  # its best airspeed is the slowest or fastest one evaluated, and why
    drive_check: drive_limits.DriveCheck | None = None
    violations: tuple[str, ...] = ()  # at the shown airspeed, including motor and controller limits
    tested_speeds: int = 0
    evaluated_speeds: int = 0  # those with a chain
    feasible_speeds: int = 0  # those passing every limit simultaneously

    @property
    def feasible(self):
        return self.chain is not None and not self.violations

    @property
    def status(self):
        if self.chain is None:
            return "refused"
        return "evaluated" if self.feasible else "infeasible"

    @property
    def pack_a(self):
        return (
            None if self.drive_check is None else self.drive_check.controller_a * self.case.motors
        )

    @property
    def mass_kg(self):
        return self.case.wing.mass_kg

    @property
    def aspect_ratio(self):
        return self.case.wing.area_m2 / self.case.wing.chord_m**2


@dataclass(frozen=True)
class DesignSweep:
    base: endurance.EnduranceCase
    inputs: tuple[SweptInput, SweptInput]
    values: tuple[tuple[float, ...], tuple[float, ...]]  # each ascending
    designs: tuple[Design, ...]  # row by row: the second input's values inside the first's
    cell_mass_kg: float
    wing_mass_kg_per_m2: float
    airspeed: str  # a key of AIRSPEEDS
    limits: Limits = Limits()
    drive: drive_limits.DriveLimits = drive_limits.DriveLimits()
    requested_objective: str = "auto"

    @property
    def objective(self):
        if self.requested_objective == "auto":
            return "range" if self.airspeed == "range" else "endurance"
        return self.requested_objective

    @property
    def speed_policy(self):
        return _speed_policy(self.airspeed, self.requested_objective)

    @property
    def best(self):
        """Best feasible design. Exact ties favour the first row, then the first column."""
        return _winner((d for d in self.designs if d.feasible), self.objective)

    @property
    def optimising(self):
        return (
            self.requested_objective != "auto"
            or self.limits != Limits()
            or self.drive != drive_limits.DriveLimits()
        )

    def design(self, row, column):
        return self.designs[row * len(self.values[1]) + column]

    @property
    def best_endurance(self):
        return _winner((d for d in self.designs if d.feasible), "endurance")

    @property
    def best_range(self):
        return _winner((d for d in self.designs if d.feasible), "range")

    def edges(self, design):
        """The inputs whose value in this design is the lowest or highest of several entered."""
        return tuple(
            item
            for item, value, values in zip(self.inputs, design.values, self.values)
            if len(values) > 1 and value in (values[0], values[-1])
        )


def _speed_policy(airspeed, objective):
    """A fixed speed is binding. For mass, airspeed chooses which flight to report."""
    return airspeed if airspeed == "chain" or objective in ("auto", "mass") else objective


def _winner(designs, goal):
    if goal == "mass":
        return min(designs, key=lambda d: d.mass_kg, default=None)
    if goal == "power":
        return min(designs, key=lambda d: d.chain.value("Pack power"), default=None)
    if goal == "range":
        return max(designs, key=lambda d: d.chain.range_km, default=None)
    return max(designs, key=lambda d: d.chain.endurance_min, default=None)


def value_of(case, name):
    """The case's own value of an input."""
    return getattr(case.wing if name in WING_INPUTS else case, name)


def suggested_values(case, name):
    """A few values around the case's own, inside the allowed range."""
    item, own = INPUTS[name], value_of(case, name)
    if item.whole:
        values = (own - 1, own, own + 1, own + 2)
    elif own == 0:
        values = [item.highest * share for share in (0, 0.02, 0.04, 0.06, 0.08)]
    else:
        values = (own, *(float(f"{own * factor:.3g}") for factor in (0.8, 0.9, 1.1, 1.2)))
    return tuple(sorted({value for value in values if item.lowest <= value <= item.highest}))


def parse_values(name, text):
    """The values in a comma-separated text, checked as sweep() checks them."""
    item, values = INPUTS[name], []
    for part in (part.strip() for part in text.split(",")):
        try:
            if (
                "_" in part or not part.isascii()
            ):  # float() also reads 1_0 and the digits of other scripts
                raise ValueError
            value = float(part)
        except ValueError:
            example = "2, 3, 4" if item.whole else "0.36, 0.4, 0.44"
            found = f"'{part[:20]}' is not a number" if part else "a value is missing"
            raise ValueError(
                f"{item.text}: {found}. Separate the values with commas and write decimals with a point, "
                f"such as {example}."
            ) from None
        values.append(int(value) if item.whole and value.is_integer() else value)
    return _checked(item, values)


def _checked(item, values):
    """The values in ascending order, or a ValueError that names the input and the value."""
    values = tuple(value + 0 for value in values)  # adding 0 turns -0.0 into 0.0
    if not 1 <= len(values) <= MAX_VALUES:
        raise ValueError(
            f"{item.text}: {len(values)} values were entered. Enter one to {MAX_VALUES}."
        )
    unit = f" {item.unit}" if item.unit else ""
    for value in values:
        if item.whole and not isinstance(value, int):
            raise ValueError(
                f"{item.text}: {value:g} is not a whole number. Enter whole numbers separated by commas, "
                f"such as 2, 3, 4."
            )
        if not item.lowest <= value <= item.highest:  # also refuses a value that is not a number
            raise ValueError(
                f"{item.text}: {value:g}{unit} is outside the {item.lowest:g} to {item.highest:g}{unit} "
                f"that the chain accepts. Write decimals with a point, not a comma."
            )
        if values.count(value) > 1:
            raise ValueError(
                f"{item.text}: {value:g}{unit} is entered twice. Enter each value once."
            )
    return tuple(sorted(values))


def check_inputs(case, first, second):
    """Refuse a pair of inputs that this case cannot vary, with the choice to change."""
    if first == second:
        raise ValueError(f"{INPUTS[first].text} is chosen twice. Choose two different inputs.")
    check_input_names(case, (first, second))


def check_input_names(case, names):
    """Check only the inputs actually selected for a study."""
    for name in names:
        if name == "propeller_diameter_m" and isinstance(case.propeller, endurance.ApcPropeller):
            raise ValueError(
                f"The propeller diameter cannot vary with {case.propeller.name}, which was measured at "
                f"{case.propeller.diameter_m:g} m only. Under Propeller in the Endurance step, choose the "
                f"assumed generic propeller or a loaded table, or vary another input."
            )
        if name == "motor_kv_rpm_per_v" and case.motor_fit is not None:
            raise ValueError(
                "The motor Kv cannot vary while a thrust-stand fit is loaded, because the chain takes Kv "
                "from the fit. Press Clear fit, under Use your own data in the Endurance step, to return to "
                "the assumed motor, or vary another input."
            )
        if name in ("area_m2", "chord_m") and case.aircraft_polar is not None:
            raise ValueError(
                f"The {INPUTS[name].phrase} cannot vary while a whole-aircraft polar is loaded, because "
                f"the polar holds the drag of one aircraft. Press Clear whole-aircraft polar, under Use your "
                f"own data in the Endurance step, to return to the wing study, load the polar of another wing "
                f"instead, or vary another input."
            )


def _mass_allowed(mass_kg):
    """Whether the chain's card could hold a design's mass; the mass rule leaves rounding error in it."""
    item = INPUTS["mass_kg"]
    return item.lowest <= round(mass_kg, 9) <= item.highest


def _cells(case):
    return case.series_cells * case.parallel_cells


def _mass_text(base, case, entered_kg, cell_mass_kg, wing_mass_kg_per_m2):
    """How the mass rule made a design's mass, as a phrase."""
    text = f"the {entered_kg:.2f} kg entered"
    cells, area = _cells(case) - _cells(base), case.wing.area_m2 - base.wing.area_m2
    parts = []
    if cells and cell_mass_kg:
        parts.append(
            (
                cells * cell_mass_kg,
                f"{abs(cells)} {'more' if cells > 0 else 'fewer'} cell{'s' * (abs(cells) != 1)}",
            )
        )
    if area and wing_mass_kg_per_m2:
        parts.append(
            (
                area * wing_mass_kg_per_m2,
                f"{abs(area):.3g} m² {'more' if area > 0 else 'less'} wing",
            )
        )
    return ", ".join(
        (
            text,
            *(
                f"{'plus' if mass > 0 else 'minus'} {abs(mass):.2f} kg for {what}"
                for mass, what in parts
            ),
        )
    )


def _speed_note(result, speed_m_s, goal):
    """Why the true best may lie beyond a best airspeed that is the slowest or the fastest one evaluated."""
    points = result.points
    index = next(i for i, point in enumerate(points) if point.speed_m_s == speed_m_s)
    for side, word in ((points[:index], "slowest"), (points[index + 1 :], "fastest")):
        if any(point.chain for point in side):
            continue
        nearest = side and (side[-1] if word == "slowest" else side[0])
        reason = (
            endurance.refusal_at(nearest)
            if nearest
            else f"The chain's sweep {'starts' if word == 'slowest' else 'ends'} there."
        )
        target = "lowest-power" if goal == "power" else f"best-{goal}"
        return (
            f"{speed_m_s:.1f} m/s is the {word} airspeed that the chain evaluates for this design, so its "
            f"true {target} airspeed may be {'slower' if word == 'slowest' else 'faster'}. {reason}"
        )
    return ""


def design_case(case, changes, cell_mass_kg=CELL_MASS_KG, wing_mass_kg_per_m2=WING_MASS_KG_PER_M2):
    """Build a design using the same installed-mass rule for grids and searches."""
    wing = replace(case.wing, **{k: v for k, v in changes.items() if k in WING_INPUTS})
    design = replace(case, wing=wing, **{k: v for k, v in changes.items() if k not in WING_INPUTS})
    mass = (
        wing.mass_kg
        + (_cells(design) - _cells(case)) * cell_mass_kg
        + (wing.area_m2 - case.wing.area_m2) * wing_mass_kg_per_m2
    )
    return replace(design, wing=replace(wing, mass_kg=mass)), mass


def sweep(
    case,
    first,
    first_values,
    second,
    second_values,
    *,
    cell_mass_kg=CELL_MASS_KG,
    wing_mass_kg_per_m2=WING_MASS_KG_PER_M2,
    airspeed="endurance",
    speed_m_s=None,
    limits=Limits(),
    drive=drive_limits.DriveLimits(),
    objective="auto",
) -> DesignSweep:
    """Every combination of two inputs' values, each run through the chain as its own case.

    A design's mass is the entered mass (its own value when the mass varies), plus cell_mass_kg for each cell and
    wing_mass_kg_per_m2 for each square metre of wing that it has more than the case; a mass that the card could not
    hold refuses the design. airspeed is a key of AIRSPEEDS; "chain" flies every design at speed_m_s. A refused design
    keeps the reason and does not stop the sweep. A request that cannot be swept at all raises ValueError.

    Every limit applies to the same flight. Unless speed is fixed, an explicit performance
    objective also chooses the speed. For lowest mass, airspeed chooses the reported flight.
    Tied speeds keep the slowest. Tied designs keep the first in ascending grid order.
    """
    check_inputs(case, first, second)
    if not isinstance(limits, Limits) or not isinstance(drive, drive_limits.DriveLimits):
        raise ValueError("Supply the design Limits and the motor and controller DriveLimits.")
    if not isinstance(objective, str) or objective not in OBJECTIVES:
        raise ValueError(f"The objective must be one of {', '.join(OBJECTIVES)}.")
    if airspeed not in AIRSPEEDS:
        raise ValueError(
            f"The airspeed choice must be one of {', '.join(AIRSPEEDS)}, not {airspeed}."
        )
    if airspeed == "chain" and not (
        speed_m_s is not None and isfinite(speed_m_s) and speed_m_s > 0
    ):
        raise ValueError("The airspeed set in Endurance must be a positive finite value.")
    for text, value in (("cell mass", cell_mass_kg), ("wing mass", wing_mass_kg_per_m2)):
        if not (isfinite(value) and value >= 0):
            raise ValueError(f"The {text} must be zero or a positive finite value, not {value:g}.")
    inputs = INPUTS[first], INPUTS[second]
    values = _checked(inputs[0], first_values), _checked(inputs[1], second_values)
    policy = _speed_policy(airspeed, objective)
    designs = []
    for pair in product(*values):
        changes = dict(zip((first, second), pair))
        design, mass = design_case(case, changes, cell_mass_kg, wing_mass_kg_per_m2)
        text = _mass_text(
            case,
            design,
            changes.get("mass_kg", case.wing.mass_kg),
            cell_mass_kg,
            wing_mass_kg_per_m2,
        )
        if not _mass_allowed(mass):
            item, shown = INPUTS["mass_kg"], f"{round(mass, 9) + 0:.7g}".replace("-", "−")
            remedy = (
                "a smaller cell mass or wing mass, or a larger supported mass"
                if mass < item.lowest
                else "a smaller supported mass, cell mass or wing mass"
            )
            designs.append(
                Design(
                    pair,
                    design,
                    None,
                    None,
                    f"The mass would be {shown} kg, outside the {item.lowest:g} to {item.highest:g} kg "
                    f"that the chain accepts: {text}. Enter {remedy}.",
                )
            )
            continue
        designs.append(_evaluate(pair, design, policy, speed_m_s, limits, drive))
    return DesignSweep(
        case,
        inputs,
        values,
        tuple(designs),
        cell_mass_kg,
        wing_mass_kg_per_m2,
        airspeed,
        limits,
        drive,
        objective,
    )


def _evaluate(pair, case, policy, speed_m_s, limits, drive):
    fixed = policy == "chain"
    try:
        if fixed:
            chains = [endurance.chain(case, speed_m_s)]
            tested = 1
        else:
            result = endurance.sweep(case)
            chains = [point.chain for point in result.points if point.chain is not None]
            tested = len(result.points)
            if not chains:
                return Design(
                    pair, case, None, None, endurance.no_flight_reason(result), tested_speeds=tested
                )
    except ValueError as exc:  # an invalid design, or the chain's airspeed refused
        return Design(
            pair,
            case,
            float(speed_m_s) if fixed else None,
            None,
            str(exc),
            tested_speeds=int(fixed),
        )

    flights = []
    for chain in chains:
        check = drive_limits.evaluate(case, chain, drive)
        pack_a = check.controller_a * case.motors
        violations = limits.violations(case.wing.mass_kg, chain, pack_a) + check.violations
        flights.append(
            Design(pair, case, chain.speed_m_s, chain, drive_check=check, violations=violations)
        )
    feasible = [flight for flight in flights if flight.feasible]
    # Keep one evaluated flight for diagnosis even if none meet every limit.
    unrestricted = flights[0] if fixed else _winner(flights, policy)
    selected = _winner(feasible, policy) if feasible and not fixed else unrestricted
    note = ""
    if selected is not unrestricted:
        note = (
            f"Without the limits, {unrestricted.airspeed_m_s:.1f} m/s would give the "
            f"{OBJECTIVES[policy].lower()}. {' '.join(unrestricted.violations)}"
        )
    elif not fixed and feasible:
        note = _speed_note(result, selected.airspeed_m_s, policy)
    return replace(
        selected,
        speed_note=note,
        tested_speeds=tested,
        evaluated_speeds=len(flights),
        feasible_speeds=len(feasible),
    )


def described(result, design):
    """A design in words, such as "wing planform area 0.4 m² with 3 cells in parallel"."""
    return " with ".join(item.describe(value) for item, value in zip(result.inputs, design.values))


def _performance(design):
    chain = design.chain
    return (
        f"{chain.endurance_min:.1f} min and {chain.range_km:.1f} km at {design.airspeed_m_s:.1f} m/s, "
        f"with a mass of {design.mass_kg:.2f} kg"
    )


def _best(result):
    """The best designs under their headings, the sweep's own goal first. The other quantity is compared at the same
    airspeeds, so its heading says which: a design's farthest flight may be at another speed than its longest."""
    if result.optimising:
        return ((f"Best feasible design ({OBJECTIVES[result.objective].lower()})", result.best),)
    goals = ("range", "endurance") if result.airspeed == "range" else ("endurance", "range")
    at = (
        "the airspeed set in Endurance"
        if result.airspeed == "chain"
        else f"each design's best-{goals[0]} airspeed"
    )
    first, second = (
        result.best_range if goal == "range" else result.best_endurance for goal in goals
    )
    if first is second:
        return ((f"Best {goals[0]}, and best {goals[1]} at {at}", first),)
    return (f"Best {goals[0]}", first), (f"Best {goals[1]} at {at}", second)


def _edge(result, design):
    """Which of a design's values are at the edge of those entered, as a better design may then lie beyond."""
    edges = result.edges(design)
    if not edges:
        return ""
    names = " and ".join(item.phrase for item in edges)
    verb = "is" if len(edges) == 1 and not edges[0].whole else "are"
    return f" The {names} {verb} at the edge of the values entered, so the optimum may lie beyond."


def summary(result, figures=True):
    """The best designs, whether they are at the edge of the values entered, and how many designs were refused. Without
    figures it names only the best design for the sweep's own goal, for a page that shows its figures beside it."""
    total, refused = len(result.designs), sum(design.chain is None for design in result.designs)
    if result.optimising:
        feasible = sum(d.feasible for d in result.designs)
        missed = total - refused - feasible
        if total == 1:
            counts = "The chain refused the only design." if refused else "One design tested."
        else:
            counts = (
                f"{feasible} feasible, {missed} infeasible under the limits and {refused} refused "
                "by the chain. Select a design for details."
            )
        if not feasible:
            return f"No feasible design. {counts}"
    if refused == total:
        return (
            "The only design was refused. Select it to read the reason."
            if total == 1
            else f"All {total} designs were refused. Select one to read the reason."
        )
    lines = []
    for title, design in _best(result):
        line = f"{title}: {described(result, design)}. {_performance(design)}."
        if result.objective == "power":
            line += f" Pack power is {design.chain.value('Pack power'):.2f} W."
        lines.append(line + _edge(result, design))
    if not figures:
        title = _best(result)[0][0] if result.optimising else f"Best {result.objective}"
        lines = [f"{title}: {described(result, result.best)}.{_edge(result, result.best)}"]
    if result.optimising:
        return "\n".join((*lines, counts))
    warned = sum(bool(design.chain and design.chain.warnings) for design in result.designs)
    if total == 1:
        return "\n".join(
            (
                *lines,
                f"The design was not refused.{' It carries a warning.' * warned}"
                " Select it to read about it.",
            )
        )
    lines.append(
        (
            f"{refused} of {total} designs {'was' if refused == 1 else 'were'} refused."
            if refused
            else f"None of the {total} designs was refused."
        )
        + (
            f" {warned} {'carries a warning' if warned == 1 else 'carry warnings'}."
            if warned
            else ""
        )
        + " Select a design to read about it."
    )
    return "\n".join(lines)


def _checks(result, design):
    """Say which flight the figures and the violations describe."""
    check = design.drive_check
    if result.speed_policy == "chain":
        text = [f"Only {design.airspeed_m_s:.1f} m/s was tested."]
    else:
        text = [
            f"The chain evaluated {design.evaluated_speeds} of {design.tested_speeds} airspeeds "
            f"tested. {design.feasible_speeds} met every limit."
        ]
        if not design.feasible:
            text.append(
                f"The grid shows {design.airspeed_m_s:.1f} m/s, the speed giving the "
                f"{OBJECTIVES[result.speed_policy].lower()} before applying the limits. "
                "These results apply to that speed."
            )
    text.extend(design.violations)
    text.append(
        f"Pack power {design.chain.value('Pack power'):.2f} W, peak pack current {design.pack_a:.2f} A, "
        f"peak bay temperature {design.chain.peak_bay_temperature_c:.1f} °C. "
        f"Each motor draws {check.motor_a:.2f} A and each controller draws up to {check.controller_a:.2f} A."
    )
    if check.motor_c is not None:
        text.append(
            f"Motor temperature {check.motor_c:.1f} °C, controller temperature {check.controller_c:.1f} °C."
        )
    text.append(check.note)
    return " ".join(text)


def detail(result, design):
    """One design in full sentences: its performance and warnings, or why it was refused."""
    name = described(result, design)
    name = name[0].upper() + name[1:]
    varied = dict(zip((item.name for item in result.inputs), design.values))
    entered = varied.get("mass_kg", result.base.wing.mass_kg)
    mass = _mass_text(
        result.base, design.case, entered, result.cell_mass_kg, result.wing_mass_kg_per_m2
    )
    if design.chain is None:  # a refusal of the mass itself gives it
        return f"{name}: refused. {design.refusal}" + (
            f" The mass is {design.mass_kg:.2f} kg: {mass}."
            if _mass_allowed(design.mass_kg)
            else ""
        )
    return " ".join(
        filter(
            None,
            (
                f"{name}: {_performance(design)}"
                + (
                    f" and an aspect ratio of {design.aspect_ratio:.1f}"
                    if design.case.aircraft_polar is None
                    else ""
                )
                + f". The mass is {mass}.",
                _checks(result, design) if result.optimising else "",
                design.speed_note,
                *design.chain.warnings,
            ),
        )
    )


CSV_STEPS = ("Endurance", "Range", "Pack power", "Cell current at cutoff", "Peak bay temperature")


def design_csv(result: DesignSweep) -> str:
    """One row per design: its two values and results, the sweep's assumptions, then its case's columns, as
    endurance.sweep_csv() writes them."""
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    best = result.best
    for index, design in enumerate(result.designs):
        chain = design.chain
        row = {
            **{f"varied_{item.name}": value for item, value in zip(result.inputs, design.values)},
            "design_mass_kg": design.mass_kg,
            "airspeed_m_s": "" if design.airspeed_m_s is None else design.airspeed_m_s,
            **{endurance.column(name): chain.value(name) if chain else "" for name in CSV_STEPS},
            "status": design.status,
            "refusal": design.refusal,
            "warnings": " ".join(chain.warnings) if chain else "",
            "airspeed_note": design.speed_note,
            "assumed_mass_per_cell_kg": result.cell_mass_kg,
            "assumed_wing_mass_per_area_kg_m2": result.wing_mass_kg_per_m2,
            "airspeed_choice": AIRSPEEDS.get(result.speed_policy, "Its lowest pack power"),
            "requested_airspeed": result.airspeed,
            "speed_policy": result.speed_policy,
            "requested_objective": result.requested_objective,
            "objective": result.objective,
            "best": design is best,
            "feasible": design.feasible,
            "tested_speeds": design.tested_speeds,
            "evaluated_speeds": design.evaluated_speeds,
            "feasible_speeds": design.feasible_speeds,
            "violations": " ".join(design.violations),
            "peak_pack_current_a": design.pack_a,
            **asdict(result.limits),
            **drive_limits.columns(result.drive, design.drive_check),
            **endurance.case_columns(design.case),
        }
        if not index:
            writer.writerow(row)
        writer.writerow(row.values())
    return buffer.getvalue()
