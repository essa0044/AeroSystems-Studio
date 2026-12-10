"""Civil research-aircraft systems experiment.

All component and airframe parameters are synthetic. Each enabled component
connects to one ideal DC bus. Generators supply loads first, then the battery
serves any deficit up to its power and energy limits. Surplus generation can
recharge the battery. Storage is lossless and begins fully charged.

Electrical loads share available power in proportion to their demand. The
enclosure is one thermal mass at the scenario ambient temperature initially.
Its heat inputs come from the powered fraction of each load. Cooling from the
fan scales with the same fraction. Ambient stays constant throughout a run.

Mass includes disconnected equipment. Stations are metres aft of the nose.
The model excludes fuel burn, flight dynamics and thermal protection logic.
"""

from __future__ import annotations

import json
import math
import os
import tempfile
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from uuid import uuid4


SCHEMA_VERSION = 1
AIRFRAME_MASS_KG = 690.0
AIRFRAME_CG_M = 3.15
AIRFRAME_LENGTH_M = 8.0
THERMAL_CAPACITY_J_K = 8000.0
PASSIVE_COOLING_W_K = 4.0
FAULTS = ("None", "Generator outage", "Cooling failure")


@dataclass(frozen=True)
class Spec:
    name: str
    category: str
    mass_kg: float
    station_m: float
    power_w: float = 0.0
    supply_w: float = 0.0
    capacity_wh: float = 0.0
    battery_limit_w: float = 0.0
    heat_fraction: float = 0.0
    cooling_w_k: float = 0.0


CATALOG = {
    "generator": Spec("DC generator", "Power", 16.0, 1.15, supply_w=900),
    "battery": Spec("Backup battery", "Power", 8.4, 2.45, capacity_wh=180, battery_limit_w=600),
    "avionics": Spec("Avionics computer", "Avionics", 4.8, 2.80, power_w=145, heat_fraction=0.90),
    "sensor": Spec("Survey sensor", "Instruments", 7.5, 3.85, power_w=135, heat_fraction=0.66),
    "radio": Spec("Communications radio", "Avionics", 3.1, 3.10, power_w=65, heat_fraction=0.58),
    "cooling": Spec("Bay ventilation fan", "Thermal", 2.4, 4.60, power_w=45,
                    heat_fraction=0.15, cooling_w_k=13),
    "recorder": Spec("Flight data recorder", "Instruments", 2.8, 5.85, power_w=55, heat_fraction=0.85),
}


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


def make_component(kind: str) -> Component:
    if not isinstance(kind, str) or kind not in CATALOG:
        raise ValueError(f"Unknown component type: {kind!r}")
    spec = CATALOG[kind]
    return Component(uuid4().hex, kind, spec.name, spec.station_m)


def default_project() -> Project:
    parts = [make_component(kind) for kind in ("generator", "battery", "avionics", "sensor", "radio", "cooling")]
    return Project("Survey aircraft", parts)


def _text(value, label, max_length=160):
    if not isinstance(value, str) or not value.strip() or len(value) > max_length:
        raise ValueError(f"{label} must contain 1–{max_length} characters.")
    if not value.isprintable():
        raise ValueError(f"{label} contains a control character.")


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
        if not base.supply_w:
            raise ValueError(f"{base.name} has no generator rating.")
        _number(part.generation_w, "Installed generation (W)", 0, 100000)
        overrides["supply_w"] = part.generation_w
    if part.capacity_wh is not None:
        if not base.capacity_wh:
            raise ValueError(f"{base.name} has no battery capacity rating.")
        _number(part.capacity_wh, "Installed battery capacity (Wh)", 0, 100000)
        overrides["capacity_wh"] = part.capacity_wh
        if part.capacity_wh == 0:
            overrides["battery_limit_w"] = 0.0
    return replace(base, **overrides) if overrides else base


def validate(project: Project) -> None:
    if not isinstance(project, Project):
        raise ValueError("Expected an aircraft project.")
    _text(project.name, "Project name")
    if not isinstance(project.components, list) or len(project.components) > 500:
        raise ValueError("The component list must contain at most 500 installations.")
    identifiers = set()
    for part in project.components:
        if not isinstance(part, Component):
            raise ValueError("Invalid component installation.")
        _text(part.id, "Component ID", 80)
        if part.id in identifiers:
            raise ValueError(f"Duplicate component ID: {part.id}")
        identifiers.add(part.id)
        effective_spec(part)
        _text(part.label, "Component label")
        _number(part.station_m, "Station (m)", 0, AIRFRAME_LENGTH_M)
        if type(part.enabled) is not bool:
            raise ValueError("Component connection state must be true or false.")
    scene = project.scenario
    if not isinstance(scene, Scenario):
        raise ValueError("Invalid scenario.")
    _number(scene.duration_min, "Duration (min)", 0.1, 1440)
    _number(scene.ambient_c, "Ambient temperature (°C)", -80, 80)
    if scene.fault not in FAULTS:
        raise ValueError(f"Unknown fault: {scene.fault!r}")
    _number(scene.fault_min, "Fault time (min)", 0, 1440)


def analyze(project: Project) -> Metrics:
    """Installed mass, longitudinal CG, and nominal pre-fault electrical budget."""
    validate(project)
    mass = AIRFRAME_MASS_KG
    moment = mass * AIRFRAME_CG_M
    demand = generation = capacity = 0.0
    for part in project.components:
        spec = effective_spec(part)
        mass += spec.mass_kg
        moment += spec.mass_kg * part.station_m
        if part.enabled:
            demand += spec.power_w
            generation += spec.supply_w
            capacity += spec.capacity_wh
    return Metrics(mass, moment / mass, demand, generation, generation - demand, capacity)


@dataclass(frozen=True)
class _Bus:
    demand: float
    generation: float
    heat: float
    cooling: float


def _bus(specs: list[Spec], fault: str) -> _Bus:
    active = [s for s in specs if not (fault == "Cooling failure" and s.cooling_w_k > 0)]
    generation = 0.0 if fault == "Generator outage" else sum(s.supply_w for s in active)
    return _Bus(sum(s.power_w for s in active), generation,
                sum(s.heat_fraction * s.power_w for s in active), sum(s.cooling_w_k for s in active))


def _flow(bus: _Bus, charge: float, battery_limit: float, capacity: float) -> tuple[float, float]:
    """Return battery watts (positive charging) and unmet watts."""
    surplus = bus.generation - bus.demand
    if surplus > 0 and charge < capacity:
        return min(battery_limit, surplus), 0.0
    if surplus < 0:
        discharge = min(battery_limit, -surplus) if charge > 0 else 0.0
        return -discharge, -surplus - discharge
    return 0.0, 0.0


def thermal_terms(bus, missing_w):
    """Return served fraction, effective bay heat (W), and conductance (W/K)."""
    fraction = 1.0 - missing_w / bus.demand if bus.demand else 0.0
    return fraction, bus.heat * fraction, PASSIVE_COOLING_W_K + bus.cooling * fraction


def temperature_after(temp, ambient, heat, conductance, seconds):
    """Exact update over a constant-input segment of the bay model."""
    equilibrium = ambient + heat / conductance
    return equilibrium + (temp - equilibrium) * math.exp(
        -conductance * seconds / THERMAL_CAPACITY_J_K)


def simulate(project: Project) -> Run:
    """Sample every 30 s plus run endpoints, fault transitions and battery limits."""
    budget = analyze(project)
    scene = project.scenario
    specs = [effective_spec(p) for p in project.components if p.enabled]
    normal = _bus(specs, "None")
    failed = _bus(specs, scene.fault)
    limit = sum(s.battery_limit_w for s in specs)
    capacity = budget.battery_wh
    times = {index * 0.5 for index in range(math.ceil(scene.duration_min * 2))}
    times.add(scene.duration_min)
    if scene.fault != "None" and scene.fault_min <= scene.duration_min:
        times.add(scene.fault_min)

    charge = capacity
    temp = peak = scene.ambient_c
    unserved_wh = 0.0
    now = 0.0
    samples = []

    def state():
        bus = failed if now >= scene.fault_min else normal
        rate, missing = _flow(bus, charge, limit, capacity)
        return bus, rate, missing

    def sample():
        bus, _, missing = state()
        soc = 100.0 * charge / capacity if capacity else 0.0
        samples.append(Sample(now, soc, temp, bus.demand, bus.generation, missing))

    for target in sorted(times):
        while now < target:
            bus, rate_w, missing_w = state()
            duration = target - now
            time_to_limit = math.inf
            if rate_w < 0:
                time_to_limit = 60 * charge / -rate_w
            elif rate_w > 0:
                time_to_limit = 60 * (capacity - charge) / rate_w
            duration = min(duration, time_to_limit)
            _, heat, conductance = thermal_terms(bus, missing_w)
            temp = temperature_after(temp, scene.ambient_c, heat, conductance, duration * 60)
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


def save_project(project: Project, path: str | Path) -> None:
    """Save atomically so a failed write preserves the previous project."""
    validate(project)
    target = Path(path)
    payload = {"schema_version": SCHEMA_VERSION, **asdict(project)}
    data = json.dumps(payload, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", dir=target.parent,
                                         prefix=".aerostudio-", suffix=".tmp", delete=False) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    finally:
        if tmp_path:
            tmp_path.unlink(missing_ok=True)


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
    if not isinstance(data, dict) or type(data.get("schema_version")) is not int or data["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unsupported project file version.")
    if set(data) != {"schema_version", "name", "components", "scenario"}:
        raise ValueError("Project must specify a name, components, and a scenario.")
    if not isinstance(data["components"], list) or len(data["components"]) > 500:
        raise ValueError("Invalid component list.")
    try:
        parts = [Component(**part) for part in data["components"]]
        project = Project(data["name"], parts, Scenario(**data["scenario"]))
    except TypeError as exc:
        raise ValueError(f"Invalid project field: {exc}") from exc
    validate(project)
    return project
