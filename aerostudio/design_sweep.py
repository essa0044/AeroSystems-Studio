"""Design sweeps of the electric endurance chain (roadmap item 6.4): two inputs varied, every combination evaluated.

Each design is a complete EnduranceCase with the mass of its own cells and wing area, flown at its own best airspeed or
at one airspeed for all. Every number comes from endurance.sweep() or endurance.chain() run on that case, so the chain's
bases and limits apply unchanged. docs/design-sweeps.md gives the method, the mass rule and the limits.
"""

import csv
import io
from dataclasses import dataclass, fields, replace
from itertools import product
from math import isfinite

from . import aero_lab as aero, endurance

MAX_VALUES = 8  # of each input, so at most 64 designs
CELL_MASS_KG = 0.046  # assumed: one 18650 cell, as behind endurance.CELL_HEAT_CAPACITY_J_PER_K
WING_MASS_KG_PER_M2 = 1.0  # assumed: the mass that each square metre of planform area brings
# How each design's airspeed is chosen, by the name in the card's Design airspeed box.
AIRSPEEDS = {
    "endurance": "Its best endurance",
    "range": "Its best range",
    "chain": "The chain's airspeed",
}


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

    def design(self, row, column):
        return self.designs[row * len(self.values[1]) + column]

    @property
    def best_endurance(self):
        return max(
            (d for d in self.designs if d.chain), key=lambda d: d.chain.endurance_min, default=None
        )

    @property
    def best_range(self):
        return max(
            (d for d in self.designs if d.chain), key=lambda d: d.chain.range_km, default=None
        )

    def edges(self, design):
        """The inputs whose value in this design is the lowest or highest of several entered."""
        return tuple(
            item
            for item, value, values in zip(self.inputs, design.values, self.values)
            if len(values) > 1 and value in (values[0], values[-1])
        )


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
    for name in (first, second):
        if name == "propeller_diameter_m" and isinstance(case.propeller, endurance.ApcPropeller):
            raise ValueError(
                f"The propeller diameter cannot vary with {case.propeller.name}, which was measured at "
                f"{case.propeller.diameter_m:g} m only. Under Propeller, choose the assumed generic "
                f"propeller or a loaded table, or vary another input."
            )
        if name == "motor_kv_rpm_per_v" and case.motor_fit is not None:
            raise ValueError(
                "The motor Kv cannot vary while a thrust-stand fit is loaded, because the chain takes Kv "
                "from the fit. Press Clear fit to return to the assumed motor, or vary another input."
            )
        if name in ("area_m2", "chord_m") and case.aircraft_polar is not None:
            raise ValueError(
                f"The {INPUTS[name].phrase} cannot vary while a whole-aircraft polar is loaded, because "
                f"the polar holds the drag of one aircraft. Press Clear whole-aircraft polar to return to "
                f"the wing study, load the polar of another wing instead, or vary another input."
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
        return (
            f"{speed_m_s:.1f} m/s is the {word} airspeed that the chain evaluates for this design, so its "
            f"true best-{goal} airspeed may be {'slower' if word == 'slowest' else 'faster'}. {reason}"
        )
    return ""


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
) -> DesignSweep:
    """Every combination of two inputs' values, each run through the chain as its own case.

    A design's mass is the entered mass (its own value when the mass varies), plus cell_mass_kg for each cell and
    wing_mass_kg_per_m2 for each square metre of wing that it has more than the case; a mass that the card could not
    hold refuses the design. airspeed is a key of AIRSPEEDS; "chain" flies every design at speed_m_s. A refused design
    keeps the reason and does not stop the sweep. A request that cannot be swept at all raises ValueError.
    """
    check_inputs(case, first, second)
    if airspeed not in AIRSPEEDS:
        raise ValueError(
            f"The airspeed choice must be one of {', '.join(AIRSPEEDS)}, not {airspeed}."
        )
    if airspeed == "chain" and not (
        speed_m_s is not None and isfinite(speed_m_s) and speed_m_s > 0
    ):
        raise ValueError("The chain's airspeed must be a positive finite value.")
    for text, value in (("cell mass", cell_mass_kg), ("wing mass", wing_mass_kg_per_m2)):
        if not (isfinite(value) and value >= 0):
            raise ValueError(f"The {text} must be zero or a positive finite value, not {value:g}.")
    inputs = INPUTS[first], INPUTS[second]
    values = _checked(inputs[0], first_values), _checked(inputs[1], second_values)
    designs = []
    for pair in product(*values):
        changes = dict(zip((first, second), pair))
        wing = replace(
            case.wing, **{name: value for name, value in changes.items() if name in WING_INPUTS}
        )
        design = replace(
            case,
            wing=wing,
            **{name: value for name, value in changes.items() if name not in WING_INPUTS},
        )
        mass = (
            wing.mass_kg
            + (_cells(design) - _cells(case)) * cell_mass_kg
            + (wing.area_m2 - case.wing.area_m2) * wing_mass_kg_per_m2
        )
        text = _mass_text(case, design, wing.mass_kg, cell_mass_kg, wing_mass_kg_per_m2)
        design = replace(design, wing=replace(wing, mass_kg=mass))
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
        designs.append(_evaluate(pair, design, airspeed, speed_m_s))
    return DesignSweep(
        case, inputs, values, tuple(designs), cell_mass_kg, wing_mass_kg_per_m2, airspeed
    )


def _evaluate(pair, case, airspeed, speed_m_s):
    try:
        if airspeed == "chain":
            return Design(pair, case, float(speed_m_s), endurance.chain(case, speed_m_s))
        result = endurance.sweep(case)
    except ValueError as exc:  # an invalid design, or the chain's airspeed refused
        return Design(pair, case, float(speed_m_s) if airspeed == "chain" else None, None, str(exc))
    best = (
        result.best_endurance_speed_m_s if airspeed == "endurance" else result.best_range_speed_m_s
    )
    if best is None:
        return Design(pair, case, None, None, endurance.no_flight_reason(result))
    chain = next(point.chain for point in result.points if point.speed_m_s == best)
    return Design(pair, case, best, chain, speed_note=_speed_note(result, best, airspeed))


def _described(result, design):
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
    goals = ("range", "endurance") if result.airspeed == "range" else ("endurance", "range")
    at = (
        "the chain's airspeed"
        if result.airspeed == "chain"
        else f"each design's best-{goals[0]} airspeed"
    )
    first, second = (
        result.best_range if goal == "range" else result.best_endurance for goal in goals
    )
    if first is second:
        return ((f"Best {goals[0]}, and best {goals[1]} at {at}", first),)
    return (f"Best {goals[0]}", first), (f"Best {goals[1]} at {at}", second)


def summary(result):
    """The best designs, whether they are at the edge of the values entered, and how many designs were refused."""
    total, refused = len(result.designs), sum(design.chain is None for design in result.designs)
    if refused == total:
        return (
            "The only design was refused. Select it to read the reason."
            if total == 1
            else f"All {total} designs were refused. Select one to read the reason."
        )
    lines = []
    for title, design in _best(result):
        line = f"{title}: {_described(result, design)}. {_performance(design)}."
        edges = result.edges(design)
        if edges:
            names = " and ".join(item.phrase for item in edges)
            line += (
                f" The {names} {'is' if len(edges) == 1 and not edges[0].whole else 'are'} at the edge of the "
                f"values entered, so the optimum may lie beyond."
            )
        lines.append(line)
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


def detail(result, design):
    """One design in full sentences: its performance and warnings, or why it was refused."""
    name = _described(result, design)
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
    for index, design in enumerate(result.designs):
        chain = design.chain
        row = {
            **{f"varied_{item.name}": value for item, value in zip(result.inputs, design.values)},
            "design_mass_kg": design.mass_kg,
            "airspeed_m_s": "" if design.airspeed_m_s is None else design.airspeed_m_s,
            **{endurance.column(name): chain.value(name) if chain else "" for name in CSV_STEPS},
            "status": "evaluated" if chain else "refused",
            "refusal": design.refusal,
            "warnings": " ".join(chain.warnings) if chain else "",
            "airspeed_note": design.speed_note,
            "assumed_mass_per_cell_kg": result.cell_mass_kg,
            "assumed_wing_mass_per_area_kg_m2": result.wing_mass_kg_per_m2,
            "airspeed_choice": AIRSPEEDS[result.airspeed],
            **endurance.case_columns(design.case),
        }
        if not index:
            writer.writerow(row)
        writer.writerow(row.values())
    return buffer.getvalue()
