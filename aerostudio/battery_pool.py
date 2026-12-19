"""Power sharing and charge bookkeeping for the ideal DC bus."""

from dataclasses import dataclass
from math import fsum, inf
from typing import Iterable

from .battery import (
    BatteryEstimate,
    BatteryProfile,
    battery_profile_for_catalogue_id,
    evaluate_battery,
)
from .catalogue import Spec


EVENT_TOLERANCE_MIN = 1e-9
# Generation and demand that differ by no more than this many watts balance the bus: no battery flow and no unmet
# demand (review finding SC-06). Sums of ratings carry floating-point rounding: 0.095 + 2.8000000000000003 + 1.25 W
# of loads is 4.1450000000000005 W, not the 4.145 W a source can be set to. On a bus of 20 parts whose generation
# and demand are each up to 100 kW, rounding stays below 5e-10 W, and a nanowatt is far below any rating (the
# smallest catalogue load is 0.095 W). Both solver paths (model.battery_flow() and BatteryPool.step()),
# model.analyze(), studies.intervals() and the model inspector share it.
BALANCE_TOLERANCE_W = 1e-9


def installed_profile(spec: Spec) -> BatteryProfile | None:
    if spec.capacity_wh > 0 and spec.battery_limit_w > 0:
        return battery_profile_for_catalogue_id(spec.catalogue_id)
    return None


@dataclass(frozen=True)
class BatteryDispatch:
    name: str
    rated_wh: float
    power_w: float  # signed: positive discharges to the bus
    usable_wh: float  # from full, at the dispatched load
    profile: BatteryProfile | None
    estimate: BatteryEstimate | None


@dataclass(frozen=True)
class BatteryEndurance:
    endurance_min: float
    delivered_wh: float
    initial_dispatch: tuple[BatteryDispatch, ...]
    warnings: tuple[str, ...]


@dataclass
class _Pack:
    name: str
    rated_wh: float
    limit_w: float
    profile: BatteryProfile | None
    recharge_wh: float
    soc: float = 1.0

    def usable_wh(self, estimate: BatteryEstimate) -> float:
        # A project capacity override scales energy at every rate; current still uses
        # the nominal pack voltage and the actual bus power allocated to this pack.
        return self.rated_wh * (estimate.available_capacity_ah / self.profile.rated_capacity_ah)


@dataclass(frozen=True)
class BatteryStep:
    dispatch: tuple[BatteryDispatch, ...]
    unmet_w: float
    flow_w: float  # signed: positive charges from the bus
    soc_per_min: tuple[float, ...]
    boundary_min: tuple[float, ...]
    warnings: tuple[str, ...]

    @property
    def duration_min(self) -> float:
        return min(self.boundary_min, default=inf)


class BatteryPool:
    """Keep installed profiles separate, with one ideal aggregate for synthetic storage.

    Active packs share bus power in proportion to their limits. An empty pack leaves
    discharge dispatch and a full pack leaves charge dispatch. At each dispatch,
    fractional depletion advances by bus Wh divided by the full-pack usable Wh
    at that current and fixed ambient. A change of load never changes SOC instantly.
    """

    def __init__(self, specs: Iterable[Spec], ambient_c: float):
        self.ambient_c = ambient_c
        self.packs = []
        ideal_specs = []
        for spec in specs:
            if spec.capacity_wh <= 0:
                continue
            profile = installed_profile(spec)
            if profile is None:
                ideal_specs.append(spec)
                continue
            pack = _Pack(
                spec.name, spec.capacity_wh, spec.battery_limit_w, profile, spec.capacity_wh
            )
            # Use at least the largest discharge capacity allowed by the low-current
            # boundary for charging. Refilling a fraction cannot supply more bus Wh
            # on a subsequent discharge, even when the discharge rate changes.
            low_rate = evaluate_battery(profile, 0.0, ambient_c)
            pack.recharge_wh = max(pack.rated_wh, pack.usable_wh(low_rate))
            self.packs.append(pack)
        if ideal_specs:
            rated = fsum(spec.capacity_wh for spec in ideal_specs)
            name = ideal_specs[0].name if len(ideal_specs) == 1 else "Ideal battery pool"
            self.packs.append(
                _Pack(name, rated, fsum(spec.battery_limit_w for spec in ideal_specs), None, rated)
            )
        self.rated_wh = fsum(pack.rated_wh for pack in self.packs)
        self._last_step = None

    @property
    def soc_pct(self) -> float:
        if not self.rated_wh:
            return 0.0
        return 100 * fsum(pack.rated_wh * pack.soc for pack in self.packs) / self.rated_wh

    def step(self, deficit_w: float) -> BatteryStep:
        if abs(deficit_w) <= BALANCE_TOLERANCE_W:
            deficit_w = 0.0  # a rounding residue: the bus is balanced (review finding SC-06)
        discharging = deficit_w > 0
        limits = tuple(
            pack.limit_w if (pack.soc > 0 if discharging else pack.soc < 1) else 0.0
            for pack in self.packs
        )
        key = (deficit_w, limits)
        if self._last_step is not None and key == self._last_step[0]:
            dispatch, unmet, flow, rates, warnings = self._last_step[1]
        else:
            dispatch, unmet, flow, rates, warnings = self._allocate(deficit_w, limits)
            self._last_step = (key, (dispatch, unmet, flow, rates, warnings))
        times = tuple(
            pack.soc / -rate if rate < 0 else (1 - pack.soc) / rate if rate > 0 else inf
            for pack, rate in zip(self.packs, rates)
        )
        return BatteryStep(dispatch, unmet, flow, rates, times, warnings)

    def _allocate(self, deficit_w, limits):
        total_limit = fsum(limits)
        total_w = min(total_limit, max(-total_limit, deficit_w))
        dispatch = []
        rates = []
        warnings = {}
        for pack, limit in zip(self.packs, limits):
            power = total_w * (limit / total_limit) if total_limit else 0.0
            estimate = None
            usable_wh = pack.rated_wh
            if power > 0 and pack.profile is not None:
                estimate = evaluate_battery(
                    pack.profile, power / pack.profile.nominal_voltage_v, self.ambient_c
                )
                usable_wh = pack.usable_wh(estimate)
                warnings.update(
                    dict.fromkeys(f"{pack.name}: {warning}" for warning in estimate.warnings)
                )
            if power:
                dispatch.append(
                    BatteryDispatch(
                        pack.name, pack.rated_wh, power, usable_wh, pack.profile, estimate
                    )
                )
            rates.append(-power / (60 * (usable_wh if power > 0 else pack.recharge_wh)))
        return (
            tuple(dispatch),
            max(0.0, deficit_w - total_w),
            -total_w,
            tuple(rates),
            tuple(warnings),
        )

    def advance(self, step: BatteryStep, minutes: float) -> None:
        for pack, rate, boundary in zip(self.packs, step.soc_per_min, step.boundary_min):
            if boundary - minutes <= EVENT_TOLERANCE_MIN:
                pack.soc = 0.0 if rate < 0 else 1.0
            else:
                pack.soc = max(0.0, min(1.0, pack.soc + rate * minutes))


def estimate_endurance(
    batteries: Iterable[Spec], power_w: float, ambient_c: float
) -> BatteryEndurance:
    """Time from full until the pool first fails to supply a constant bus deficit."""
    if power_w <= BALANCE_TOLERANCE_W:  # no deficit, or a rounding residue that step() balances
        return BatteryEndurance(inf, 0.0, (), ())

    pool = BatteryPool(batteries, ambient_c)
    step = pool.step(power_w)
    initial = step.dispatch
    minutes = 0.0
    warnings = {}
    while True:
        warnings.update(dict.fromkeys(step.warnings))
        if step.unmet_w > 0 or step.duration_min == inf:
            return BatteryEndurance(minutes, power_w * minutes / 60, initial, tuple(warnings))
        minutes += step.duration_min
        pool.advance(step, step.duration_min)
        step = pool.step(power_w)
