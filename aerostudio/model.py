"""Civil research-aircraft systems experiment.

The generic airframe uses synthetic parameters. Equipment records include
manufacturer data, derived ratings and explicit assumptions. Each enabled component
connects to one ideal DC bus. Generators supply loads first, then the battery
serves any deficit up to its power and energy limits. Surplus generation can
recharge the battery. Storage begins fully charged. Synthetic storage is lossless;
evidenced packs use discharge capacity at the bus load and scenario ambient.

Electrical loads share available power in proportion to their demand. The
enclosure is one thermal mass at the scenario ambient temperature initially.
Its heat inputs come from the powered fraction of each load. Cooling from the
fan scales with the same fraction. Ambient stays constant throughout a run.

Mass includes disconnected equipment. Stations are metres aft of the nose.
The model excludes fuel burn, flight dynamics and thermal protection logic.
"""

from __future__ import annotations

import copy
import hashlib
import json
import math
import unicodedata
from dataclasses import MISSING, asdict, dataclass, field, fields, replace
from pathlib import Path
from uuid import uuid4

from .atomic_file import atomic_write
from .battery_pool import (
    BALANCE_TOLERANCE_W,
    EVENT_TOLERANCE_MIN,
    BatteryPool,
    installed_profile,
)
from .catalogue import CATALOG, Spec


# Schema 5 adds an optional shared electric aircraft. Keep the oldest sufficient schema.
SCHEMA_VERSION = 5
LOAD_BUSES = ("main", "essential")
LOAD_PHASES = (
    "ground",
    "engine_start",
    "taxi",
    "takeoff_climb",
    "cruise",
    "approach_landing",
    "emergency",
)
LOAD_TIME_BANDS = ("5s", "5min", "continuous")
DEFAULT_EMERGENCY_TARGET_MIN = 30.0
MIN_EMERGENCY_TARGET_MIN = 0.1
MAX_EMERGENCY_TARGET_MIN = 1440.0
AIRFRAME_MASS_KG = 690.0
AIRFRAME_CG_M = 3.15
AIRFRAME_LENGTH_M = 8.0
# Synthetic longitudinal envelope and empty-airframe pitch radius of gyration.
CG_FORWARD_LIMIT_M = 2.85
CG_AFT_LIMIT_M = 3.45
AIRFRAME_PITCH_RADIUS_M = 1.50
# Assumed planar wing and horizontal tail for the vortex-lattice static margin (roadmap item 4.2,
# aerostudio/stability.py, docs/static-margin.md). The CG limits above came first; this geometry was chosen to
# fit them, keeping about 6 % MAC of static margin at the aft limit and about 29 % at the forward limit. Spans,
# sweeps, stations and incidences are typical of a four-seat light aircraft of this length; the chords are
# larger than typical, because the 0.60 m envelope must span only about a quarter of the mean aerodynamic chord.
# Leading-edge stations are at the centreline root, in metres aft of the nose; sweep is of the leading edge,
# positive aft; incidence is to the fuselage datum, nose up positive. None of these enter simulate().
WING_SPAN_M = 11.0
WING_ROOT_CHORD_M = 2.9
WING_TIP_CHORD_M = 2.3
WING_LE_SWEEP_DEG = 0.0
WING_LE_STATION_M = 2.74
WING_INCIDENCE_DEG = 1.5
HTAIL_SPAN_M = 4.6
HTAIL_ROOT_CHORD_M = 1.5
HTAIL_TIP_CHORD_M = 1.0
HTAIL_LE_SWEEP_DEG = 5.0
HTAIL_LE_STATION_M = 6.5
HTAIL_INCIDENCE_DEG = -2.0
HTAIL_HEIGHT_M = 0.6  # tail plane above the wing plane
THERMAL_CAPACITY_J_K = 8000.0
PASSIVE_COOLING_W_K = 4.0
SAMPLE_STEP_MIN = 0.5
# Increase whenever simulate() can give different results for the same inputs, so that study
# fingerprints made by earlier versions no longer match (review finding SC-01). Solver 2 added battery
# profiles; solver 3 balances a bus whose generation and demand differ by no more than
# BALANCE_TOLERANCE_W (review finding SC-06).
SOLVER_VERSION = 3
FAULTS = ("None", "Generator outage", "Cooling failure")


@dataclass
class Component:
    id: str
    kind: str
    label: str
    station_m: float
    enabled: bool = True
    mass_kg: float | None = None
    power_w: float | None = None
    generation_w: float | None = None
    capacity_wh: float | None = None
    load_bus: str = "main"
    load_priority: int = 3
    load_phases: tuple[str, ...] = LOAD_PHASES
    load_time_band: str = "continuous"
    override_note: str = (
        ""  # where installed values come from, such as a datasheet (review finding SC-08)
    )


@dataclass
class Scenario:
    duration_min: float = 45.0
    ambient_c: float = 20.0
    fault: str = "None"
    fault_min: float = 15.0


@dataclass
class Project:
    name: str
    components: list[Component] = field(default_factory=list)
    scenario: Scenario = field(default_factory=Scenario)
    emergency_target_min: float = DEFAULT_EMERGENCY_TARGET_MIN
    # An AVL or VSPAERO neutral point for the static margin, as stability_import.record() writes it (roadmap 4.3).
    # None uses Studio's own vortex lattice. Saved only when present (schema 4); simulate() never reads it.
    imported_neutral_point: dict | None = None
    electric_aircraft: dict | None = None  # Aerodynamics design plus linked equipment IDs (7.5)


@dataclass(frozen=True)
class MassProperties:
    """Installed mass properties for the synthetic airframe.

    CG and first moment use the nose datum. Pitch inertia is about the
    installed CG. Margin is the signed distance to the nearest CG limit.
    """

    mass_kg: float
    moment_kg_m: float
    cg_m: float
    pitch_inertia_kg_m2: float
    margin_m: float
    status: str


@dataclass(frozen=True)
class Metrics:
    mass_kg: float
    cg_m: float
    load_w: float
    supply_w: float
    margin_w: float
    battery_wh: float


@dataclass(frozen=True)
class Sample:
    time_min: float
    soc_pct: float
    temp_c: float
    demand_w: float
    supply_w: float
    unserved_w: float


@dataclass
class Run:
    samples: list[Sample]
    peak_temp_c: float
    energy_unserved_wh: float
    final_soc_pct: float
    battery_flows_w: tuple[float, ...] = ()
    battery_warnings: tuple[str, ...] = ()


def make_component(kind: str) -> Component:
    if not isinstance(kind, str) or kind not in CATALOG:
        raise ValueError(f"Unknown component type: {kind!r}")
    spec = CATALOG[kind]
    bus, priority = _default_load_assignment(kind)
    return Component(
        uuid4().hex,
        kind,
        spec.name,
        spec.station_m,
        enabled=spec.connected_by_default,
        load_bus=bus,
        load_priority=priority,
    )


def _default_load_assignment(kind: str) -> tuple[str, int]:
    if kind in ("avionics", "radio"):
        return "essential", 1
    if kind == "cooling":
        return "essential", 2
    return "main", 3


def default_project() -> Project:
    parts = [
        make_component(kind)
        for kind in ("generator", "battery", "avionics", "sensor", "radio", "cooling")
    ]
    return Project("Survey aircraft", parts)


# Refused in names: Cc, Cf, Cs (unsavable as UTF-8), Zl and Zp; other spaces, such as a non-breaking space, are allowed.
_REFUSED_CATEGORIES = frozenset(("Cc", "Cf", "Cs", "Zl", "Zp"))


def check_name(value, label, max_length=160):
    """Raise ValueError unless a project file would accept the name; the editor and name dialog use it too (SC-07)."""
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{label} must contain 1–{max_length} characters.")
    if not value.isprintable() and any(
        unicodedata.category(c) in _REFUSED_CATEGORIES for c in value
    ):
        raise ValueError(f"{label} contains a control character.")


def _component_name(index: int, identifier, label) -> str:
    """Name a component in an error by its place in the list, its ID and its label (review finding SC-07)."""
    names = [
        f"{key} {(text if len(text) <= 80 else text[:79] + '…')!r}"
        for key, text in (("ID", identifier), ("label", label))
        if isinstance(text, str)
    ]
    return f"Component {index}" + (f" ({', '.join(names)})" if names else "")


def _number(value, label, lower, upper):
    if type(value) not in (int, float) or not lower <= value <= upper:
        raise ValueError(f"{label} must be a number from {lower} to {upper}.")


def effective_spec(part: Component) -> Spec:
    """Apply the installation's mass, load, generation and storage ratings."""
    if not isinstance(part.kind, str) or part.kind not in CATALOG:
        raise ValueError(f"Unknown component type: {part.kind!r}")
    base = CATALOG[part.kind]
    overrides = {}
    if part.mass_kg is not None:
        _number(part.mass_kg, "Installed mass (kg)", 0, 10000)
        overrides["mass_kg"] = part.mass_kg
    if part.power_w is not None:
        _number(part.power_w, "Installed load (W)", 0, 100000)
        overrides["power_w"] = part.power_w
    if part.generation_w is not None:
        if base.role != "source":
            raise ValueError(f"{base.name} has no generator rating.")
        _number(part.generation_w, "Installed generation (W)", 0, 100000)
        overrides["supply_w"] = part.generation_w
    if part.capacity_wh is not None:
        if base.role != "storage":
            raise ValueError(f"{base.name} has no battery capacity rating.")
        _number(part.capacity_wh, "Installed battery capacity (Wh)", 0, 100000)
        overrides["capacity_wh"] = part.capacity_wh
        if part.capacity_wh == 0:
            overrides["battery_limit_w"] = 0.0
    return replace(base, **overrides) if overrides else base


def validate(project: Project) -> None:
    if not isinstance(project, Project):
        raise ValueError("Expected an aircraft project.")
    check_name(project.name, "Project name")
    _number(
        project.emergency_target_min,
        "Emergency endurance target (min)",
        MIN_EMERGENCY_TARGET_MIN,
        MAX_EMERGENCY_TARGET_MIN,
    )
    if not isinstance(project.components, list) or len(project.components) > 500:
        raise ValueError("The component list must contain at most 500 installations.")
    identifiers = {}
    for index, part in enumerate(project.components, 1):
        if not isinstance(part, Component):
            raise ValueError("Invalid component installation.")
        try:
            _validate_component(part, identifiers)
        except ValueError as exc:
            raise ValueError(f"{_component_name(index, part.id, part.label)}: {exc}") from exc
        identifiers[part.id] = index
    if project.electric_aircraft is not None:
        from .electric_aircraft import unpack

        unpack(project.electric_aircraft)
    if project.imported_neutral_point is not None:
        from .stability_import import (
            from_record,
        )  # deferred: stability_import builds on this module

        from_record(project.imported_neutral_point)
    scene = project.scenario
    if not isinstance(scene, Scenario):
        raise ValueError("Invalid scenario.")
    _number(scene.duration_min, "Duration (min)", 0.1, 1440)
    _number(scene.ambient_c, "Ambient temperature (°C)", -80, 80)
    if scene.fault not in FAULTS:
        raise ValueError(f"Unknown fault: {scene.fault!r}")
    _number(scene.fault_min, "Fault time (min)", 0, 1440)


def _validate_component(part: Component, identifiers: dict[str, int]) -> None:
    check_name(part.id, "Component ID", 80)
    if part.id in identifiers:
        raise ValueError(f"Duplicate component ID, also used by component {identifiers[part.id]}.")
    effective_spec(part)
    check_name(part.label, "Component label")
    _number(part.station_m, "Station (m)", 0, AIRFRAME_LENGTH_M)
    if type(part.enabled) is not bool:
        raise ValueError("Component connection state must be true or false.")
    if part.load_bus not in LOAD_BUSES:
        raise ValueError(f"Unknown load bus: {part.load_bus!r}")
    if type(part.load_priority) is not int or not 1 <= part.load_priority <= 3:
        raise ValueError("Load priority must be an integer from 1 to 3.")
    if (
        not isinstance(part.load_phases, tuple)
        or len(part.load_phases) > len(LOAD_PHASES)
        or any(phase not in LOAD_PHASES for phase in part.load_phases)
        or len(set(part.load_phases)) != len(part.load_phases)
    ):
        raise ValueError("Load phases must be distinct known flight phases.")
    if part.load_time_band not in LOAD_TIME_BANDS:
        raise ValueError(f"Unknown load time band: {part.load_time_band!r}")
    if part.override_note != "":
        check_name(part.override_note, "Override note", 240)


def fault_after_run(scene: Scenario) -> bool:
    """Whether the fault is set after the run ends, so the run never reaches it (review finding SC-07).

    simulate() accepts such a scenario and leaves the fault out, as sample_times() does; panels warn instead."""
    return scene.fault != "None" and scene.fault_min > scene.duration_min


def _mass_properties(components: list[Component], specs: list[Spec]) -> MassProperties:
    mass = AIRFRAME_MASS_KG
    moment = mass * AIRFRAME_CG_M
    for part, spec in zip(components, specs):
        mass += spec.mass_kg
        moment += spec.mass_kg * part.station_m
    cg = moment / mass
    # Transfer the empty-airframe inertia to the installed CG and add equipment
    # as point masses at their installation stations.
    inertia = AIRFRAME_MASS_KG * (AIRFRAME_PITCH_RADIUS_M**2 + (AIRFRAME_CG_M - cg) ** 2)
    inertia += sum(
        spec.mass_kg * (part.station_m - cg) ** 2 for part, spec in zip(components, specs)
    )

    forward_margin = cg - CG_FORWARD_LIMIT_M
    aft_margin = CG_AFT_LIMIT_M - cg
    margin = min(forward_margin, aft_margin)
    status = "within"
    if math.isclose(margin, 0.0, abs_tol=1e-12):
        margin = 0.0
        status = "forward-limit" if forward_margin < aft_margin else "aft-limit"
    elif margin < 0:
        status = "forward" if forward_margin < aft_margin else "aft"
    return MassProperties(mass, moment, cg, inertia, margin, status)


def mass_properties(project: Project) -> MassProperties:
    """Calculate mass properties using all installed equipment, including disconnected parts."""
    validate(project)
    specs = [effective_spec(part) for part in project.components]
    return _mass_properties(project.components, specs)


def analyze(project: Project) -> Metrics:
    """Installed mass, longitudinal CG, and nominal pre-fault electrical budget."""
    validate(project)
    specs = [effective_spec(part) for part in project.components]
    properties = _mass_properties(project.components, specs)
    demand = generation = capacity = 0.0
    for part, spec in zip(project.components, specs):
        if part.enabled:
            demand += spec.power_w
            generation += spec.supply_w
            capacity += spec.capacity_wh
    margin = generation - demand
    if abs(margin) <= BALANCE_TOLERANCE_W:
        margin = 0.0  # a rounding residue: the bus is balanced (review finding SC-06)
    return Metrics(properties.mass_kg, properties.cg_m, demand, generation, margin, capacity)


@dataclass(frozen=True)
class BusState:
    """Total demand, generation and bay heat in watts, and cooling in W/K."""

    demand: float
    generation: float
    heat: float
    cooling: float


def bus_state(specs: list[Spec], fault: str) -> BusState:
    """Aggregate the enabled equipment after applying the named scenario fault."""
    active = [s for s in specs if not (fault == "Cooling failure" and s.cooling_w_k > 0)]
    generation = 0.0 if fault == "Generator outage" else sum(s.supply_w for s in active)
    return BusState(
        sum(s.power_w for s in active),
        generation,
        sum(s.heat_fraction * s.power_w for s in active),
        sum(s.cooling_w_k for s in active),
    )


def battery_flow(
    bus: BusState,
    charge: float,
    battery_limit: float,
    capacity: float,
) -> tuple[float, float]:
    """Return battery power (positive charging) and unmet demand, both in watts.

    Battery charge and capacity are in watt-hours and the power limit is in watts. Generation and
    demand that differ by no more than BALANCE_TOLERANCE_W balance the bus (review finding SC-06).
    """
    surplus = bus.generation - bus.demand
    if abs(surplus) <= BALANCE_TOLERANCE_W:
        return 0.0, 0.0
    if surplus > 0 and charge < capacity:
        return min(battery_limit, surplus), 0.0
    if surplus < 0:
        discharge = min(battery_limit, -surplus) if charge > 0 else 0.0
        return -discharge, -surplus - discharge
    return 0.0, 0.0


def thermal_terms(bus, missing_w, passive_cooling_w_k=None):
    """Return served fraction, effective bay heat (W), and conductance (W/K)."""
    if passive_cooling_w_k is None:
        passive_cooling_w_k = PASSIVE_COOLING_W_K
    fraction = 1.0 - missing_w / bus.demand if bus.demand else 0.0
    return fraction, bus.heat * fraction, passive_cooling_w_k + bus.cooling * fraction


def temperature_after(temp, ambient, heat, conductance, seconds, thermal_capacity_j_k=None):
    """Exact update over a constant-input segment of the bay model."""
    if thermal_capacity_j_k is None:
        thermal_capacity_j_k = THERMAL_CAPACITY_J_K
    equilibrium = ambient + heat / conductance
    return equilibrium + (temp - equilibrium) * math.exp(
        -conductance * seconds / thermal_capacity_j_k
    )


def model_inputs(project: Project, *, legacy: bool = False) -> dict:
    """Everything simulate() depends on, as plain data: effective ratings, constants and solver version.

    Names, labels and IDs are left out and numbers are floats, so renaming a part or writing 480 as
    480.0 gives the same inputs.
    """
    validate(project)
    scene = project.scenario
    equipment = []
    for part in project.components:
        spec = effective_spec(part)
        equipment.append(
            {
                "kind": part.kind,
                "connected": part.enabled,
                "station_m": float(part.station_m),
                "role": spec.role,
                **{
                    key: float(getattr(spec, key))
                    for key in (
                        "mass_kg",
                        "power_w",
                        "supply_w",
                        "capacity_wh",
                        "battery_limit_w",
                        "heat_fraction",
                        "cooling_w_k",
                    )
                },
            }
        )
        if not legacy and part.enabled and (profile := installed_profile(spec)) is not None:
            equipment[-1]["battery_profile"] = asdict(profile)
    return {
        "solver_version": 1 if legacy else SOLVER_VERSION,
        "constants": {
            "airframe_mass_kg": float(AIRFRAME_MASS_KG),
            "airframe_cg_m": float(AIRFRAME_CG_M),
            "thermal_capacity_j_k": float(THERMAL_CAPACITY_J_K),
            "passive_cooling_w_k": float(PASSIVE_COOLING_W_K),
            "sample_step_min": float(SAMPLE_STEP_MIN),
        },
        "scenario": {
            "duration_min": float(scene.duration_min),
            "ambient_c": float(scene.ambient_c),
            "fault": scene.fault,
            "fault_min": float(scene.fault_min),
        },
        "equipment": equipment,
    }


def simulate(project: Project) -> Run:
    """Sample every 30 s plus run endpoints, fault transitions and battery limits."""
    validate(project)
    specs = [effective_spec(p) for p in project.components if p.enabled]
    return simulate_resolved(project.scenario, specs, THERMAL_CAPACITY_J_K, PASSIVE_COOLING_W_K)


def sample_times(scene: Scenario) -> tuple[float, ...]:
    """Return the common time grid for a validated scenario, before battery events."""
    times = {
        index * SAMPLE_STEP_MIN for index in range(math.ceil(scene.duration_min / SAMPLE_STEP_MIN))
    }
    times.add(scene.duration_min)
    if scene.fault != "None" and scene.fault_min <= scene.duration_min:
        times.add(scene.fault_min)
    return tuple(sorted(times))


def simulate_resolved(
    scene: Scenario,
    specs: list[Spec],
    thermal_capacity_j_k: float,
    passive_cooling_w_k: float,
) -> Run:
    """Solve a validated scenario with enabled equipment and positive bay constants."""
    if any(installed_profile(spec) is not None for spec in specs):
        return _simulate_profiled(scene, specs, thermal_capacity_j_k, passive_cooling_w_k)
    return _simulate_ideal(scene, specs, thermal_capacity_j_k, passive_cooling_w_k)


def _simulate_ideal(
    scene: Scenario,
    specs: list[Spec],
    thermal_capacity_j_k: float,
    passive_cooling_w_k: float,
) -> Run:
    """Keep the original ideal storage path for synthetic packs and historical replay."""
    normal = bus_state(specs, "None")
    failed = bus_state(specs, scene.fault)
    limit = sum(s.battery_limit_w for s in specs)
    capacity = 0.0
    for spec in specs:
        capacity += spec.capacity_wh
    charge = capacity
    temp = peak = scene.ambient_c
    unserved_wh = 0.0
    now = 0.0
    samples = []

    def state():
        bus = failed if now >= scene.fault_min else normal
        rate, missing = battery_flow(bus, charge, limit, capacity)
        return bus, rate, missing

    def sample():
        bus, _, missing = state()
        soc = 100.0 * charge / capacity if capacity else 0.0
        samples.append(Sample(now, soc, temp, bus.demand, bus.generation, missing))

    for target in sample_times(scene):
        while now < target:
            bus, rate_w, missing_w = state()
            duration = target - now
            time_to_limit = math.inf
            if rate_w < 0:
                time_to_limit = 60 * charge / -rate_w
            elif rate_w > 0:
                time_to_limit = 60 * (capacity - charge) / rate_w
            duration = min(duration, time_to_limit)
            _, heat, conductance = thermal_terms(bus, missing_w, passive_cooling_w_k)
            temp = temperature_after(
                temp, scene.ambient_c, heat, conductance, duration * 60, thermal_capacity_j_k
            )
            peak = max(peak, temp)
            unserved_wh += missing_w * duration / 60
            if duration == time_to_limit:
                charge = 0.0 if rate_w < 0 else capacity
            else:
                charge = max(0.0, min(capacity, charge + rate_w * duration / 60))
            if duration >= target - now:
                now = target
            else:
                now += duration
                if now < target and now > samples[-1].time_min:
                    sample()
        sample()
    return Run(samples, peak, unserved_wh, samples[-1].soc_pct)


def _simulate_profiled(
    scene: Scenario,
    specs: list[Spec],
    thermal_capacity_j_k: float,
    passive_cooling_w_k: float,
) -> Run:
    normal = bus_state(specs, "None")
    failed = bus_state(specs, scene.fault)
    pool = BatteryPool(specs, scene.ambient_c)
    temp = peak = scene.ambient_c
    unserved_wh = 0.0
    now = 0.0
    samples = []
    flows = []
    warnings = {}

    def state():
        bus = failed if now >= scene.fault_min else normal
        return bus, pool.step(bus.demand - bus.generation)

    def sample():
        bus, step = state()
        samples.append(Sample(now, pool.soc_pct, temp, bus.demand, bus.generation, step.unmet_w))
        flows.append(step.flow_w)

    sample()
    for target in sample_times(scene)[1:]:
        while now < target:
            bus, step = state()
            remaining = target - now
            boundary = step.duration_min
            duration = remaining if boundary >= remaining - EVENT_TOLERANCE_MIN else boundary
            if duration > 0:
                warnings.update(dict.fromkeys(step.warnings))
            _, heat, conductance = thermal_terms(bus, step.unmet_w, passive_cooling_w_k)
            temp = temperature_after(
                temp, scene.ambient_c, heat, conductance, duration * 60, thermal_capacity_j_k
            )
            peak = max(peak, temp)
            unserved_wh += step.unmet_w * duration / 60
            pool.advance(step, duration)
            if duration >= remaining:
                now = target
            else:
                now += duration
                if samples[-1].time_min < now < target:
                    sample()
        sample()
    return Run(samples, peak, unserved_wh, samples[-1].soc_pct, tuple(flows), tuple(warnings))


def saved_fields(project: Project) -> tuple[int, dict]:
    """The schema version a project needs and the fields it saves, unvalidated: what files and hashes use.

    An empty override note is left out, so a project without notes saves as schema 2, exactly as before
    schema 3, and keeps its fingerprints; a project with a note needs schema 3 (review finding SC-08). In the
    same way, imported_neutral_point is saved only when present, and then needs schema 4 (roadmap 4.3).
    """
    data = asdict(project)
    for part in data["components"]:
        if part["override_note"] == "":
            del part["override_note"]
    version = 3 if any("override_note" in part for part in data["components"]) else 2
    for name, first in (("imported_neutral_point", 4), ("electric_aircraft", 5)):
        if data[name] is None:
            del data[name]
        else:
            version = first
    return version, data


def project_data(project: Project) -> dict:
    """The content of a project file: the schema version and every saved field, after validation."""
    validate(project)
    version, data = saved_fields(project)
    return {"schema_version": version, **data}


def project_fingerprint(project: Project) -> str:
    """Ten hex digits identifying a project, including its names, IDs, scenario and override notes.

    Study bundles record it as the project hash. Unlike the model fingerprint, renaming a part changes it.
    """
    return hashlib.sha256(
        json.dumps(saved_fields(project)[1], sort_keys=True).encode()
    ).hexdigest()[:10]


def save_project(project: Project, path: str | Path) -> None:
    """Save atomically so a failed write preserves the previous project."""
    payload = project_data(project)
    data = json.dumps(payload, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    raw = data.encode("utf-8")
    if len(raw) > 2_000_000:
        raise ValueError("Project file exceeds 2 MB. Reduce the embedded aircraft data.")
    with atomic_write(path) as handle:
        handle.write(raw)


_V1_COMPONENT_FIELDS = (
    "id",
    "kind",
    "label",
    "station_m",
    "enabled",
    "mass_kg",
    "power_w",
    "generation_w",
    "capacity_wh",
)
_V2_COMPONENT_FIELDS = (
    *_V1_COMPONENT_FIELDS,
    "load_bus",
    "load_priority",
    "load_phases",
    "load_time_band",
)


def legacy_project_data(project: Project) -> dict | None:
    """Return the version 1 project identity if its migrated worksheet defaults still match and it has no notes."""
    if (
        project.emergency_target_min != DEFAULT_EMERGENCY_TARGET_MIN
        or project.imported_neutral_point is not None
        or project.electric_aircraft is not None
        or any(part.override_note != "" for part in project.components)
    ):
        return None
    parts = []
    for part in project.components:
        bus, priority = _default_load_assignment(part.kind)
        if (
            part.load_bus != bus
            or part.load_priority != priority
            or part.load_phases != LOAD_PHASES
            or part.load_time_band != "continuous"
        ):
            return None
        parts.append({key: getattr(part, key) for key in _V1_COMPONENT_FIELDS})
    return {"name": project.name, "components": parts, "scenario": asdict(project.scenario)}


def _load_component(data: dict, version: int, index: int) -> Component:
    if not isinstance(data, dict):
        raise ValueError(f"Component {index} must be an object.")
    name = _component_name(index, data.get("id"), data.get("label"))
    known = {item.name for item in fields(Component)}
    available = {1: set(_V1_COMPONENT_FIELDS), 2: set(_V2_COMPONENT_FIELDS)}.get(version, known)
    if unknown := data.keys() - available:
        key = min(unknown, key=str)
        problem = (
            f"Field {key!r} is not available in schema {version}."
            if key in known
            else f"Unknown field {key!r}."
        )
        raise ValueError(f"{name}: {problem}")
    if (
        missing := {item.name for item in fields(Component) if item.default is MISSING}
        - data.keys()
    ):
        raise ValueError(f"{name}: Missing field {min(missing)!r}.")
    values = data.copy()
    if isinstance(values.get("load_phases"), list):
        values["load_phases"] = tuple(values["load_phases"])
    bus, priority = _default_load_assignment(values.get("kind"))
    values.setdefault("load_bus", bus)
    values.setdefault("load_priority", priority)
    return Component(**values)


def load_project(path: str | Path) -> Project:
    """Read a versioned project and reject incompatible or malformed input."""
    with Path(path).open("rb") as handle:
        raw = handle.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("Project file exceeds 2 MB.")
    try:
        data = json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("Project file must contain valid UTF-8 JSON.") from exc
    return project_from_data(data)


def project_from_data(data) -> Project:
    """Build a validated project from project-file content, migrating schema 1.

    The data is not modified, and the project keeps a copy of anything in it that can be modified, so callers need
    not copy it first: copy.deepcopy() raises RecursionError for a value nested a few hundred levels deep."""
    if (
        isinstance(data, dict) and data.get("type") == "aerostudio.survey"
    ):  # scenarios are .json too (SHELL-21)
        raise ValueError(
            "This file is a survey scenario, not an aircraft project. "
            "Open it in the Survey flight workspace with Scenario → Open survey scenario…"
        )
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int:
        raise ValueError("Unsupported project file version.")
    version = data["schema_version"]
    if version > SCHEMA_VERSION:
        raise ValueError(
            f"This project file has schema version {version}, newer than this Studio reads "
            f"(1 to {SCHEMA_VERSION}). Open it in a newer version of Studio."
        )
    if version < 1:
        raise ValueError(
            f"This project file has schema version {version}, older than this Studio reads "
            f"(1 to {SCHEMA_VERSION})."
        )
    required = {"schema_version", "name", "components", "scenario"}
    optional = {
        "emergency_target_min": 2,
        "imported_neutral_point": 4,
        "electric_aircraft": 5,
    }  # field: the first schema with it
    if (
        unknown := data.keys()
        - required
        - {key for key, first in optional.items() if version >= first}
    ):
        key = min(unknown, key=str)
        raise ValueError(
            f"Project field {key!r} is not available in schema {version}."
            if key in optional
            else f"Unknown project field {key!r}."
        )
    if not required <= data.keys():
        raise ValueError("Project must specify a name, components, and a scenario.")
    if not isinstance(data["components"], list) or len(data["components"]) > 500:
        raise ValueError("Invalid component list.")
    if not isinstance(data["scenario"], dict):
        raise ValueError("The scenario must be an object.")
    if unknown := data["scenario"].keys() - {item.name for item in fields(Scenario)}:
        raise ValueError(f"Unknown scenario field {min(unknown, key=str)!r}.")
    parts = [
        _load_component(part, version, index) for index, part in enumerate(data["components"], 1)
    ]
    project = Project(
        data["name"],
        parts,
        Scenario(**data["scenario"]),
        emergency_target_min=data.get("emergency_target_min", DEFAULT_EMERGENCY_TARGET_MIN),
        imported_neutral_point=data.get("imported_neutral_point"),
        electric_aircraft=data.get("electric_aircraft"),
    )
    validate(project)  # before copying, so a value nested too deeply for copy.deepcopy() is refused
    project.imported_neutral_point = copy.deepcopy(project.imported_neutral_point)
    project.electric_aircraft = copy.deepcopy(project.electric_aircraft)
    return project
