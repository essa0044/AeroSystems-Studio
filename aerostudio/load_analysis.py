"""Steady-state electrical operating points for the main and essential buses."""

from __future__ import annotations

from dataclasses import dataclass
from math import fsum, inf, isclose

from .battery_pool import BatteryEndurance, estimate_endurance
from .catalogue import Spec
from .model import (
    LOAD_BUSES,
    LOAD_PHASES,
    LOAD_TIME_BANDS,
    Component,
    Project,
    effective_spec,
    validate,
)


LOAD_STATES = ("normal", "generator_failed", "emergency")
CONTINUOUS_UTILIZATION_GUIDELINE_PCT = 80.0
SUPPLY_ROLES = ("source", "storage")


@dataclass(frozen=True)
class LoadResult:
    component_id: str
    label: str
    bus: str
    priority: int
    requested_w: float
    served_w: float
    shed_w: float
    shortfall_w: float


@dataclass(frozen=True)
class BusResult:
    bus: str
    requested_w: float
    served_w: float
    shed_w: float
    shortfall_w: float


@dataclass(frozen=True)
class LoadAnalysis:
    loads: tuple[LoadResult, ...]
    buses: tuple[BusResult, ...]
    generation_limit_w: float
    battery_limit_w: float
    generation_used_w: float
    battery_used_w: float
    endurance_min: float | None
    target_min: float
    target_met: bool | None
    continuous_utilization_pct: float | None
    battery_endurance: BatteryEndurance | None = None


def failure_sources(project: Project) -> tuple[Component, ...]:
    """Return enabled generators and batteries in installation order."""
    validate(project)
    return tuple(
        part
        for part in project.components
        if part.enabled and effective_spec(part).role in SUPPLY_ROLES
    )


def _allocate_loads(
    installed: list[tuple[Component, Spec]], phase: str, band: str, state: str, available_w: float
) -> tuple[LoadResult, ...]:
    band_index = LOAD_TIME_BANDS.index(band)
    active = [
        (part, spec)
        for part, spec in installed
        if (spec.role == "load" or spec.power_w > 0)
        and phase in part.load_phases
        and LOAD_TIME_BANDS.index(part.load_time_band) >= band_index
    ]
    # Stable sorting preserves installation order for equal priorities.
    active.sort(key=lambda entry: (entry[0].load_bus != "essential", entry[0].load_priority))

    loads = []
    served_w = 0.0
    for part, spec in active:
        requested = spec.power_w
        combined = served_w + requested
        fits = combined <= available_w or isclose(combined, available_w, rel_tol=1e-12)
        main = part.load_bus == "main"
        served = shed = shortfall = 0.0
        if main and (state == "emergency" or not fits):
            shed = requested
        elif fits:
            served = requested
            served_w = combined
        else:
            shortfall = requested
        loads.append(
            LoadResult(
                part.id,
                part.label,
                part.load_bus,
                part.load_priority,
                requested,
                served,
                shed,
                shortfall,
            )
        )
    return tuple(loads)


def _bus_totals(bus: str, loads: tuple[LoadResult, ...]) -> BusResult:
    rows = [load for load in loads if load.bus == bus]
    return BusResult(
        bus,
        fsum(row.requested_w for row in rows),
        fsum(row.served_w for row in rows),
        fsum(row.shed_w for row in rows),
        fsum(row.shortfall_w for row in rows),
    )


def analyze_loads(
    project: Project, phase: str, band: str, state: str, failed_source_id: str | None = None
) -> LoadAnalysis:
    """Evaluate one phase, duration band and supply state at installed ratings.

    Shorter bands include longer loads. Non-emergency cases connect both buses
    to an ideal common supply. Emergency isolates the main bus and uses storage
    alone. A single-source failure removes one enabled source or battery; omitting
    the ID selects the first enabled supply in installation order.

    Loads are served whole, essential first, then by priority within each bus.
    Main loads that cannot fit are shed. Unserved essential loads are shortfall.
    Endurance uses the same pack model and dispatch as the systems experiment,
    starting fully charged at scenario ambient temperature. It is defined for
    continuous cases with all essential demand served, and is infinite if
    retained loads need no battery power.
    """
    validate(project)
    for value, options, name in (
        (phase, LOAD_PHASES, "flight phase"),
        (band, LOAD_TIME_BANDS, "time band"),
        (state, LOAD_STATES, "load state"),
    ):
        if value not in options:
            raise ValueError(f"Unknown {name}: {value!r}.")

    installed = [(part, effective_spec(part)) for part in project.components if part.enabled]
    if state == "generator_failed":
        source_ids = [part.id for part, spec in installed if spec.role in SUPPLY_ROLES]
        if failed_source_id is None:
            failed_source_id = next(iter(source_ids), None)
        elif failed_source_id not in source_ids:
            raise ValueError("Select an enabled generator or battery to fail.")
        installed = [(part, spec) for part, spec in installed if part.id != failed_source_id]

    generation_w = 0.0 if state == "emergency" else fsum(spec.supply_w for _, spec in installed)
    batteries = [spec for _, spec in installed if spec.capacity_wh > 0 and spec.battery_limit_w > 0]
    battery_limit_w = fsum(spec.battery_limit_w for spec in batteries)
    loads = _allocate_loads(installed, phase, band, state, generation_w + battery_limit_w)
    buses = tuple(_bus_totals(bus, loads) for bus in LOAD_BUSES)
    served_w = fsum(bus.served_w for bus in buses)
    generation_used_w = min(generation_w, served_w)
    battery_used_w = min(battery_limit_w, served_w - generation_used_w)
    endurance = target_met = utilization = battery_endurance = None
    if band == "continuous":
        if not any(bus.shortfall_w > 0 for bus in buses):
            if battery_used_w > 0:
                battery_endurance = estimate_endurance(
                    batteries, battery_used_w, project.scenario.ambient_c
                )
                endurance = battery_endurance.endurance_min
            else:
                endurance = inf
        if state == "emergency" and any(
            load.requested_w > 0 and load.bus == "essential" for load in loads
        ):
            target_met = endurance is not None and endurance >= project.emergency_target_min
        if state == "normal" and generation_w > 0:
            utilization = 100 * fsum(bus.requested_w for bus in buses) / generation_w
    return LoadAnalysis(
        loads,
        buses,
        generation_w,
        battery_limit_w,
        generation_used_w,
        battery_used_w,
        endurance,
        project.emergency_target_min,
        target_met,
        utilization,
        battery_endurance,
    )
