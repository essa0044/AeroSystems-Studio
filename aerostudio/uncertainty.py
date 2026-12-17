"""Propagate evidence-based teaching assumptions through the shared systems solver."""

from dataclasses import dataclass, replace

import numpy as np

from . import model
from .catalogue import Spec, provenance


MIN_SAMPLES = 1
DEFAULT_SAMPLES = 256
MAX_SAMPLES = 1024
MAX_SCALE = 3.0
MAX_SEED = 2**64 - 1
# Increase whenever run_uncertainty() can give different results for the same inputs and seed, so that
# prediction records made by earlier versions are not reported as reproduced (roadmap 3.1).
ENSEMBLE_VERSION = 1
# Scalar outcomes with their display names and units, in reporting order.
OUTCOMES = {
    "time_to_empty_min": ("Time to empty", "min"),
    "peak_temp_c": ("Peak bay temperature", "°C"),
    "energy_unserved_wh": ("Unserved energy", "Wh"),
    "final_soc_pct": ("Final battery charge", "%"),
}

# These are assumed relative half-widths, not measured tolerances or confidence levels.
EVIDENCE_HALF_WIDTHS = {
    "manufacturer": 0.05,
    "derived": 0.10,
    "assumed": 0.20,
    "synthetic": 0.30,
    "instance override": 0.25,
}

_FIELDS = {
    "power_w": (
        "load power",
        "Log installed bus voltage and current in the modelled operating mode.",
    ),
    "supply_w": (
        "generator output",
        "Load-test the installed source at the modelled operating condition.",
    ),
    "capacity_wh": (
        "usable battery capacity",
        "Integrate watt-hours to cutoff at representative load and temperature.",
    ),
    "battery_limit_w": (
        "battery charge/discharge limit",
        "Measure the battery and controller power limit in both directions.",
    ),
    "heat_fraction": (
        "heat fraction",
        "Compare the equipment's heat rejected into the bay with its input watts.",
    ),
    "cooling_w_k": (
        "cooling conductance",
        "Measure the change in bay conductance with the fan on and off.",
    ),
}
_OVERRIDES = {"power_w": "power_w", "supply_w": "generation_w", "capacity_wh": "capacity_wh"}
_PROBABILITIES = (0.05, 0.5, 0.95)
_CHANNELS = ("soc_pct", "temp_c", "unserved_w")
_OUTCOMES = tuple(OUTCOMES)


@dataclass(frozen=True)
class Assumption:
    key: str
    component_id: str | None
    label: str
    basis: str
    nominal: float
    lower: float
    upper: float
    unit: str
    source: str
    measurement: str


@dataclass(frozen=True)
class Band:
    p05: tuple[float, ...]
    p50: tuple[float, ...]
    p95: tuple[float, ...]


@dataclass(frozen=True)
class Sensitivity:
    assumption: Assumption
    correlation: float


@dataclass(frozen=True)
class Outcome:
    p05: float | None
    p50: float | None
    p95: float | None
    observed: int
    sensitivity: tuple[Sensitivity, ...]


@dataclass(frozen=True)
class UncertaintyResult:
    samples: int
    seed: int
    scale: float
    times_min: tuple[float, ...]
    soc_pct: Band
    temp_c: Band
    unserved_w: Band
    outcomes: dict[str, Outcome]
    assumptions: tuple[Assumption, ...]


def _validate_scale(scale: float) -> None:
    if type(scale) not in (int, float) or not 0 <= scale <= MAX_SCALE:
        raise ValueError(f"Uncertainty scale must be from 0 to {MAX_SCALE:g}.")


def _assumption(key, component_id, label, nominal, unit, basis, source, measurement, scale):
    spread = nominal * EVIDENCE_HALF_WIDTHS[basis] * scale
    upper = min(nominal + spread, 1.0) if key == "heat_fraction" else nominal + spread
    return Assumption(
        key,
        component_id,
        label,
        basis,
        nominal,
        max(0.0, nominal - spread),
        upper,
        unit,
        source,
        measurement,
    )


def _equipment_assumptions(part: model.Component, spec: Spec, scale: float):
    fields = provenance(part.kind).fields
    for key, (label, measurement) in _FIELDS.items():
        nominal = float(getattr(spec, key))
        if nominal == 0:
            continue
        field = fields[key]
        override = _OVERRIDES.get(key)
        if override is not None and getattr(part, override) is not None:
            basis = "instance override"
            source = "Rating entered for this installation in the project."
        else:
            basis = field.status
            source = f"{field.note} {field.url}".strip()
        if key == "capacity_wh" and model.installed_profile(spec) is not None:
            label = "rated battery capacity"
            source += " The sampled rating scales the profile's usable energy at all currents and temperatures."
        yield _assumption(
            key,
            part.id,
            f"{part.label} — {label}",
            nominal,
            field.unit,
            basis,
            source,
            measurement,
            scale,
        )


def _thermal_assumptions(scale: float) -> tuple[Assumption, Assumption]:
    return (
        _assumption(
            "thermal_capacity_j_k",
            None,
            "Bay thermal capacity",
            model.THERMAL_CAPACITY_J_K,
            "J/K",
            "synthetic",
            "Single-mass teaching model for the generic equipment bay.",
            "Fit thermal capacity from the bay temperature response to a known heat step.",
            scale,
        ),
        _assumption(
            "passive_cooling_w_k",
            None,
            "Bay passive cooling",
            model.PASSIVE_COOLING_W_K,
            "W/K",
            "synthetic",
            "Natural heat rejection in the generic equipment bay teaching model.",
            "Measure steady bay temperature rise under known heat input with the fan off.",
            scale,
        ),
    )


def _prepare(project: model.Project, scale: float):
    model.validate(project)
    installed = [(part, model.effective_spec(part)) for part in project.components if part.enabled]
    per_part = tuple(tuple(_equipment_assumptions(part, spec, scale)) for part, spec in installed)
    assumptions = tuple(
        item for part_items in per_part for item in part_items
    ) + _thermal_assumptions(scale)
    return [spec for _, spec in installed], per_part, assumptions


def assumptions_for(project: model.Project, scale: float = 1.0) -> tuple[Assumption, ...]:
    """Return bounded independent uniform priors for the enabled equipment and bay."""
    _validate_scale(scale)
    return _prepare(project, scale)[2]


def _sample_inputs(specs, per_part, draws):
    values = iter(draws)
    sampled_specs = [
        replace(spec, **{item.key: float(next(values)) for item in items}) if items else spec
        for spec, items in zip(specs, per_part)
    ]
    return sampled_specs, float(next(values)), float(next(values))


def _ranks(values: np.ndarray) -> np.ndarray:
    # Average the occupied ranks for ties before computing Spearman correlations.
    _, indices, counts = np.unique(values, return_inverse=True, return_counts=True)
    return (np.cumsum(counts) - (counts - 1) / 2)[indices]


def _sensitivity(values, draws, assumptions):
    if len(values) < 3 or np.all(values == values[0]):
        return ()
    target = _ranks(values)
    target -= target.mean()
    norm = np.linalg.norm(target)
    scores = []
    for assumption, column in zip(assumptions, draws.T):
        if np.all(column == column[0]):
            continue
        ranks = _ranks(column)
        ranks -= ranks.mean()
        correlation = float(np.clip(np.dot(target, ranks) / (norm * np.linalg.norm(ranks)), -1, 1))
        if correlation:
            scores.append(Sensitivity(assumption, correlation))
    return tuple(sorted(scores, key=lambda score: -abs(score.correlation)))


def _run_values(run: model.Run, has_storage: bool) -> tuple[float | None, ...]:
    first_empty = (
        next((point.time_min for point in run.samples if point.soc_pct == 0), None)
        if has_storage
        else None
    )
    return (
        first_empty,
        run.peak_temp_c,
        run.energy_unserved_wh,
        run.final_soc_pct if has_storage else None,
    )


def _summarize(values, draws, assumptions) -> dict[str, Outcome]:
    outcomes = {}
    for key, column in zip(_OUTCOMES, values.T):
        observed = np.isfinite(column)
        observations = column[observed]
        if len(observations):
            quantiles = np.quantile(observations, _PROBABILITIES).tolist()
            outcomes[key] = Outcome(
                *quantiles,
                len(observations),
                _sensitivity(observations, draws[observed], assumptions),
            )
        else:
            outcomes[key] = Outcome(None, None, None, 0, ())
    return outcomes


def run_uncertainty(
    project: model.Project,
    *,
    samples: int = DEFAULT_SAMPLES,
    seed: int = 0,
    scale: float = 1.0,
) -> UncertaintyResult:
    """Run seeded Monte Carlo; depletion statistics use only trajectories reaching empty.

    All trajectories contribute to the pointwise bands on the shared solver time grid.
    Exact battery-event samples are also retained when the distribution is deterministic.
    """
    _validate_scale(scale)
    if type(samples) is not int or not MIN_SAMPLES <= samples <= MAX_SAMPLES:
        raise ValueError(f"Sample count must be an integer from {MIN_SAMPLES} to {MAX_SAMPLES}.")
    if type(seed) is not int or not 0 <= seed <= MAX_SEED:
        raise ValueError(f"Seed must be an integer from 0 to {MAX_SEED}.")
    specs, per_part, assumptions = _prepare(project, scale)
    scene = project.scenario
    has_storage = any(spec.capacity_wh > 0 for spec in specs)
    if scale == 0:
        nominal = model.simulate(project)
        times = tuple(point.time_min for point in nominal.samples)
        bands = []
        for key in _CHANNELS:
            trajectory = tuple(getattr(point, key) for point in nominal.samples)
            bands.append(Band(trajectory, trajectory, trajectory))
        outcomes = {
            key: Outcome(value, value, value, samples if value is not None else 0, ())
            for key, value in zip(_OUTCOMES, _run_values(nominal, has_storage))
        }
        return UncertaintyResult(samples, seed, scale, times, *bands, outcomes, assumptions)

    times = model.sample_times(scene)
    time_set = set(times)
    rng = np.random.default_rng(seed)
    draws = rng.uniform(
        [item.lower for item in assumptions],
        [item.upper for item in assumptions],
        size=(samples, len(assumptions)),
    )
    histories = np.empty((len(_CHANNELS), samples, len(times)))
    outcome_values = np.empty((samples, len(_OUTCOMES)))
    for index, row in enumerate(draws):
        sampled_specs, capacity, cooling = _sample_inputs(specs, per_part, row)
        run = model.simulate_resolved(scene, sampled_specs, capacity, cooling)
        trajectory = [point for point in run.samples if point.time_min in time_set]
        for channel, key in enumerate(_CHANNELS):
            histories[channel, index] = [getattr(point, key) for point in trajectory]
        outcome_values[index] = _run_values(run, has_storage)

    bands = [
        Band(
            *(
                tuple(row)
                for row in np.quantile(
                    history, _PROBABILITIES, axis=0, overwrite_input=True
                ).tolist()
            )
        )
        for history in histories
    ]
    outcomes = _summarize(outcome_values, draws, assumptions)
    return UncertaintyResult(samples, seed, scale, times, *bands, outcomes, assumptions)
