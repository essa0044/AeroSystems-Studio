"""Survey mission energy from the Electric endurance chain (roadmap item 7.3).

A selected design (an endurance.EnduranceCase) is evaluated at the mission's true airspeed V.
- Level power: P_level = the chain's pack power at V, plus a constant auxiliary load.
- Turn power: P_turn = the chain's pack power at V for a lift of n W, plus the auxiliary load, with
  n = 1 / cos(bank limit). The design's wing mass is multiplied by n, so the chain finds its own drag at
  that lift. This replaces survey_mission's assumed k_i law for this source.
- A line leg (its run-in included) takes E = P_level t. A turn leg takes P_turn t_bank + P_level (t - t_bank),
  where t_bank is the time at the bank limit (MissionLeg.bank_time_s) and the rest is its straight part.
- Usable energy: the design's battery discharged to its end (its cutoff, or the end of a battery measured in
  flight) at one constant power, the mission's mean battery power E_required / t_total, through the same three
  battery paths as endurance.chain().
- Reserve = usable - required, in Wh, as a fraction of usable and as minutes of level flight at P_level. When
  the mission needs more than the battery gives, the result is flagged and names the leg, and the time into the
  mission, where the cumulative energy passes the usable energy.
The assumptions are in ASSUMPTIONS and the guide, docs/survey-missions.md. Pure: no Qt.
"""

import csv
import hashlib
import io
import json
from dataclasses import dataclass, field, replace
from math import fsum, isfinite
from numbers import Real

import numpy as np

from . import __version__, endurance
from .survey_mission import INPUT_RANGES, MissionResult

CHAIN_SOURCE = "Electric endurance chain"
ASSUMED_SOURCE = "Assumed cruise power"
SOURCES = (ASSUMED_SOURCE, CHAIN_SOURCE)
ENERGY_VERSION = 1  # recorded in energy_csv(); increase it when the same inputs give other energies
USER_LOAD = "Entered by the user, constant over the mission"
SURVEY_SPEEDS_MPS = next(
    (low, high) for name, _, low, high, _ in INPUT_RANGES if name == "airspeed_mps"
)
ASSUMPTIONS = (
    "Turns are level at a lift of n times the weight, n = 1 / cos(bank limit), with no other cost of the bank.",
    "The usable energy is the battery discharged at the mission's mean battery power, as one constant-power "
    "discharge.",
    "The chain's air is the ISA at the design's altitude, not at the mission's height.",
    "Wind changes the leg times, not the airspeed.",
    "No climb, takeoff or landing: the mission starts on its first line at height.",
    "The auxiliary load is constant.",
)
LEG_COLUMNS = (
    "leg_number",
    "kind",
    "line_number",
    "direction",
    "ground_distance_m",
    "time_s",
    "bank_time_s",
    "mean_power_w",
    "energy_wh",
    "cumulative_energy_wh",
)


class EnergyRefused(ValueError):
    """The design cannot fly this mission: the sentence says what to change."""


@dataclass(frozen=True)
class EnergyLeg:
    leg_number: int
    kind: str  # "Line" or "Turn"
    line_number: int
    direction: str
    ground_distance_m: float
    time_s: float
    bank_time_s: float  # at the bank limit; 0 on a line
    mean_power_w: float
    energy_wh: float
    cumulative_energy_wh: float  # from the mission's start to this leg's end


@dataclass(frozen=True)
class MissionEnergy:
    airspeed_mps: float  # true airspeed
    bank_deg: float
    load_factor: float  # n in the turns
    auxiliary_power_w: float
    level_power_w: float  # battery power, auxiliary load included
    turn_power_w: float | None  # None: a mission without turns
    legs: tuple[EnergyLeg, ...]
    total_time_s: float
    required_energy_wh: float
    line_energy_wh: float
    turn_energy_wh: float
    mean_power_w: float
    usable_energy_wh: float
    reserve_wh: float  # negative when the mission needs more than the battery gives
    reserve_fraction: float  # of the usable energy
    reserve_min: float  # of level flight at the level power
    insufficient: bool
    shortfall_leg: int | None  # the leg where the cumulative energy passes the usable energy
    shortfall_time_s: float | None  # the time into the mission where it does
    shortfall: str  # the sentence that says so, "" with enough energy
    rows: tuple[endurance.Step, ...]  # name, value, unit, basis, source
    warnings: tuple[str, ...]
    flown_range_mps: tuple[
        float, float
    ]  # the design's lowest and highest flown speed in endurance.sweep()
    design_sha256: str
    design_columns: dict = field(compare=False, repr=False)
    assumptions: tuple[str, ...] = ASSUMPTIONS
    provenance: dict = field(default_factory=dict, compare=False, repr=False)  # more CSV columns

    def row(self, name):
        found = next((row for row in self.rows if row.name == name), None)
        if found is None:
            raise KeyError(name)
        return found


def _real(value):
    """A number that is not a bool: Python's or numpy's."""
    return isinstance(value, (Real, np.integer, np.floating)) and not isinstance(
        value, (bool, np.bool_)
    )


def _canonical(value):
    """Every number as a float, so that 0 and 0.0 (equal designs) give the same JSON; -0.0 as 0.0."""
    if _real(value):
        return float(value) + 0.0
    if isinstance(value, np.bool_):
        return bool(value)
    return value if isinstance(value, (str, bool, type(None))) else str(value)


def design_fingerprint(design: endurance.EnduranceCase) -> str:
    """SHA-256 of the canonical JSON of the design's case columns, Studio's version left out: the same design keeps
    its fingerprint from one release to the next. Numbers are written as floats, so a design whose columns compare
    equal has the same fingerprint whether a value came in as an int or a float."""
    columns = {
        k: _canonical(v) for k, v in endurance.case_columns(design).items() if k != "studio_version"
    }
    text = json.dumps(columns, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def flown_range(design: endurance.EnduranceCase):
    """(lowest, highest) flown airspeed of endurance.sweep(), in m/s, or None and why no airspeed flies."""
    result = endurance.sweep(design)
    flown = [point.speed_m_s for point in result.points if point.chain is not None]
    if not flown:
        return None, endurance.no_flight_reason(result)
    return (flown[0], flown[-1]), ""


def shared_range(flown):
    """The speeds that both the design and the survey fly, in m/s, or None."""
    low, high = max(flown[0], SURVEY_SPEEDS_MPS[0]), min(flown[1], SURVEY_SPEEDS_MPS[1])
    return (low, high) if low <= high else None


def turn_range(design: endurance.EnduranceCase, load_factor: float):
    """flown_range() of the design at a lift of load_factor times its weight, as in a level turn at the bank limit."""
    return flown_range(_turn_design(design, load_factor))


def describe_ranges(flown, reason="", turns=None):
    """The design's flown range, the survey's and the shared one, in a sentence or two. turns is (bank_deg,
    load_factor, turn_flown, turn_reason) for a mission with turns: a turn at the bank limit may fly a narrower range
    than level flight, so the speeds to set are those where both fly."""
    survey = f"the survey flies from {SURVEY_SPEEDS_MPS[0]:g} to {SURVEY_SPEEDS_MPS[1]:g} m/s"
    if flown is None:
        return f"The design flies at no airspeed, and {survey}. {reason}"
    text = f"The design flies from {flown[0]:.1f} to {flown[1]:.1f} m/s, and {survey}"
    if turns is None:
        shared = shared_range(flown)
    else:
        bank, n, turn_flown, turn_reason = turns
        at_bank = f"in a turn at the {bank:g}° bank limit (n = {n:.3f})"
        if turn_flown is None:
            return f"{text}, but {at_bank} it flies at no airspeed: choose a smaller bank limit. {turn_reason}"
        text += f"; {at_bank} it flies from {turn_flown[0]:.1f} to {turn_flown[1]:.1f} m/s"
        shared = shared_range((max(flown[0], turn_flown[0]), min(flown[1], turn_flown[1])))
    if shared is None:
        return f"{text}: these ranges do not overlap, so change the design in Aerodynamics."
    return f"{text}: set the true airspeed between {shared[0]:.1f} and {shared[1]:.1f} m/s."


def discharge(design: endurance.EnduranceCase, pack_power_w: float) -> endurance.Discharge:
    """The design's battery at a constant pack power, by the same paths and arguments as endurance.chain()."""
    profile, series, parallel = design.cell_profile, design.series_cells, design.parallel_cells
    if profile is None:
        return endurance.constant_power_discharge(
            pack_power_w, series, parallel, endurance.reference_cell_curve()
        )
    if isinstance(profile, endurance.FlightBattery):
        return endurance.flight_discharge(pack_power_w, series, parallel, profile)
    return endurance.profile_discharge(pack_power_w, series, parallel, profile)


def _turn_design(design, n):
    return replace(design, wing=replace(design.wing, mass_kg=design.wing.mass_kg * n))


def _leg_name(leg):
    return f"leg {leg.leg_number} ({'line' if leg.kind == 'Line' else 'turn to line'} {leg.line_number})"


def mission_energy(
    result: MissionResult,
    design: endurance.EnduranceCase,
    auxiliary_power_w: float = 0.0,
    *,
    auxiliary_source: str = USER_LOAD,
    provenance: dict | None = None,
) -> MissionEnergy:
    """The flown mission's power, energy per leg, usable battery energy and reserve for one design, or
    EnergyRefused (a ValueError) saying what to change. auxiliary_source says where the auxiliary load comes from.
    provenance adds columns to energy_csv(), such as the equipment whose mass the design includes."""
    if not isinstance(result, MissionResult):
        raise ValueError("Expected a flown survey mission.")
    if not isinstance(design, endurance.EnduranceCase):
        raise ValueError("Expected a design of the Electric endurance chain.")
    if not _real(auxiliary_power_w) or not isfinite(auxiliary_power_w):
        raise ValueError("The auxiliary load must be a finite number of watts.")
    if auxiliary_power_w < 0:
        raise ValueError("The auxiliary load must be zero or more watts.")
    aux = float(auxiliary_power_w)
    plan = result.plan
    speed, bank, n = plan.case.airspeed_mps, plan.case.max_bank_deg, plan.load_factor
    has_turns = any(leg.kind == "Turn" for leg in result.legs)

    def ranges():
        flown, reason = flown_range(design)
        turns = (bank, n, *turn_range(design, n)) if has_turns else None
        return describe_ranges(flown, reason, turns)

    try:
        level = endurance.chain(design, speed)
    except endurance.Refused as exc:
        raise EnergyRefused(
            f"The {CHAIN_SOURCE} refuses this design at the mission's true airspeed of {speed:.1f} m/s: {exc} "
            f"{ranges()}"
        ) from None
    turn = None
    if has_turns:
        try:
            turn = endurance.chain(_turn_design(design, n), speed)
        except endurance.Refused as exc:
            raise EnergyRefused(
                f"A turn at the {bank:g}° bank limit needs a lift of n = {n:.3f} times the weight at {speed:.1f} m/s, "
                f"and the {CHAIN_SOURCE} refuses it: {exc} {ranges()} A smaller bank limit brings the turns' range "
                f"closer to level flight's."
            ) from None
    level_w = level.value("Pack power") + aux
    turn_w = None if turn is None else turn.value("Pack power") + aux
    for power, where in ((level_w, "in level flight"), (turn_w, "in the turns")):
        if power is None:
            continue
        try:
            discharge(design, power)
        except endurance.Refused as exc:
            raise EnergyRefused(
                f"The battery would give {power:.1f} W {where} at {speed:.1f} m/s: {exc}"
            ) from None
    legs, total, start = [], 0.0, 0.0
    starts = []
    for leg in result.legs:
        bank_s = leg.bank_time_s if leg.kind == "Turn" else 0.0
        if leg.kind == "Turn":
            energy = (turn_w * bank_s + level_w * (leg.time_s - bank_s)) / 3600
        else:
            energy = level_w * leg.time_s / 3600
        total += energy
        starts.append(start)
        start += leg.time_s
        legs.append(
            EnergyLeg(
                leg.leg_number,
                leg.kind,
                leg.line_number,
                leg.direction,
                leg.ground_distance_m,
                leg.time_s,
                bank_s,
                energy * 3600 / leg.time_s if leg.time_s else level_w,
                energy,
                total,
            )
        )
    time_s = fsum(leg.time_s for leg in legs)
    required = fsum(leg.energy_wh for leg in legs)
    mean_w = required * 3600 / time_s
    try:
        battery = discharge(design, mean_w)
    except endurance.Refused as exc:
        raise EnergyRefused(
            f"At the mission's mean battery power of {mean_w:.1f} W the battery is refused: {exc}"
        ) from None
    usable = battery.pack_energy_wh
    reserve = usable - required
    insufficient = required > usable
    shortfall_leg = shortfall_time = None
    shortfall = ""
    if insufficient:
        index = next(i for i, leg in enumerate(legs) if leg.cumulative_energy_wh > usable)
        leg = legs[index]
        before = leg.cumulative_energy_wh - leg.energy_wh
        shortfall_leg = leg.leg_number
        shortfall_time = starts[index] + (usable - before) / leg.energy_wh * leg.time_s
        shortfall = (
            f"Insufficient energy: the mission needs {required:.1f} Wh and the battery gives {usable:.1f} Wh. "
            f"It runs out on {_leg_name(leg)}, {shortfall_time / 60:.1f} min into the mission. Fly a smaller area, "
            f"add cells in parallel in Aerodynamics, or lower the auxiliary load."
        )
    endurance_step = level.step("Endurance")
    pack = level.step("Pack power")
    rows = [
        endurance.Step(
            "Level power",
            level_w,
            "W",
            pack.basis,
            f"{CHAIN_SOURCE}: pack power {pack.value:.2f} W at {speed:.1f} m/s true airspeed ({pack.source}), "
            f"plus the auxiliary load",
        ),
    ]
    if turn is not None:
        rows.append(
            endurance.Step(
                "Turn power",
                turn_w,
                "W",
                turn.step("Pack power").basis,
                f"{CHAIN_SOURCE}: pack power {turn.value('Pack power'):.2f} W at {speed:.1f} m/s for a lift of n = "
                f"{n:.4f} times the weight ({bank:g}° bank), plus the auxiliary load",
            )
        )
    rows += [
        endurance.Step("Auxiliary load", aux, "W", "assumed", auxiliary_source),
        endurance.Step(
            "Required energy",
            required,
            "Wh",
            "model",
            "Lines: level power × time; turns: turn power × bank time + level power × the rest",
        ),
        endurance.Step(
            "Usable energy",
            usable,
            "Wh",
            endurance_step.basis,
            f"At {mean_w:.2f} W, the mission's mean battery power: {endurance_step.source}",
        ),
        endurance.Step("Reserve", reserve, "Wh", "model", "Usable energy − required energy"),
    ]
    warnings = [f"Level flight: {text}" for text in level.warnings]
    if turn is not None:
        warnings += [f"Turns at n = {n:.3f}: {text}" for text in turn.warnings]
    flown_ends = isinstance(design.cell_profile, endurance.FlightBattery)
    if not flown_ends and not battery.cutoff_reached:
        warnings.append(
            "At the mean power the cells stay above their cutoff to the end of the measured discharge, so the usable "
            "energy stops where the data end and may be more."
        )
    flown, _ = flown_range(design)
    return MissionEnergy(
        speed,
        bank,
        n,
        aux,
        level_w,
        turn_w,
        tuple(legs),
        time_s,
        required,
        fsum(leg.energy_wh for leg in legs if leg.kind == "Line"),
        fsum(leg.energy_wh for leg in legs if leg.kind == "Turn"),
        mean_w,
        usable,
        reserve,
        reserve / usable,
        reserve / level_w * 60,
        insufficient,
        shortfall_leg,
        shortfall_time,
        shortfall,
        tuple(rows),
        tuple(warnings),
        flown,
        design_fingerprint(design),
        endurance.case_columns(design),
        provenance=dict(provenance or {}),
    )


def energy_csv(energy: MissionEnergy) -> str:
    """One row per leg with LEG_COLUMNS, then on every row the totals, the provenance, the assumptions and the
    design's case columns with its SHA-256, as endurance.sweep_csv() carries its case. A linked design or one from a
    saved scenario also has the columns that mission_energy() was given."""
    totals = {
        "power_source": CHAIN_SOURCE,
        "energy_version": ENERGY_VERSION,
        "airspeed_true_mps": energy.airspeed_mps,
        "bank_limit_deg": energy.bank_deg,
        "turn_load_factor": energy.load_factor,
        "level_power_w": energy.level_power_w,
        "turn_power_w": "" if energy.turn_power_w is None else energy.turn_power_w,
        "auxiliary_power_w": energy.auxiliary_power_w,
        "mission_mean_power_w": energy.mean_power_w,
        "total_time_s": energy.total_time_s,
        "required_energy_wh": energy.required_energy_wh,
        "line_energy_wh": energy.line_energy_wh,
        "turn_energy_wh": energy.turn_energy_wh,
        "usable_energy_wh": energy.usable_energy_wh,
        "reserve_wh": energy.reserve_wh,
        "reserve_fraction": energy.reserve_fraction,
        "reserve_min": energy.reserve_min,
        "insufficient_energy": "yes" if energy.insufficient else "no",
        "shortfall_leg_number": "" if energy.shortfall_leg is None else energy.shortfall_leg,
        "shortfall_time_s": "" if energy.shortfall_time_s is None else energy.shortfall_time_s,
        "design_min_airspeed_mps": ""
        if energy.flown_range_mps is None
        else energy.flown_range_mps[0],
        "design_max_airspeed_mps": ""
        if energy.flown_range_mps is None
        else energy.flown_range_mps[1],
    }
    for row in energy.rows:
        key = row.name.lower().replace(" ", "_")
        totals[f"{key}_basis"] = row.basis
        totals[f"{key}_source"] = row.source
    totals["warnings"] = " | ".join(energy.warnings)
    totals["assumptions"] = " | ".join(energy.assumptions)
    totals["design_sha256"] = energy.design_sha256
    totals.update(energy.provenance)
    conditions = {f"design_{name}": value for name, value in energy.design_columns.items()}
    conditions["studio_version"] = __version__
    conditions.pop("design_studio_version", None)
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow([*LEG_COLUMNS, *totals, *conditions])
    for leg in energy.legs:
        writer.writerow(
            [*(getattr(leg, name) for name in LEG_COLUMNS), *totals.values(), *conditions.values()]
        )
    return buffer.getvalue()
