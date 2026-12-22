"""Bounded, reproducible search of the endurance design space."""

from collections import Counter
from dataclasses import asdict, dataclass
from itertools import product
from math import ceil, floor, prod
import random
import re
from sys import float_info

from . import design_sweep as grid, drive_limits, endurance

SEARCH_VERSION = 3
DEFAULT_DESIGNS = 800
MAX_DESIGNS = 1200
DECIMALS = {
    "area_m2": 3,
    "chord_m": 3,
    "mass_kg": 2,
    "parasite_drag_area_m2": 4,
    "propeller_diameter_m": 4,
    "motor_kv_rpm_per_v": 0,
    "series_cells": 0,
    "parallel_cells": 0,
}


def _finite(value):
    return type(value) in (int, float) and -float_info.max <= value <= float_info.max


@dataclass(frozen=True)
class SearchAxis:
    name: str
    low: float
    high: float
    values: tuple = ()

    def __post_init__(self):
        if self.name not in grid.INPUTS:
            raise ValueError(f"Unknown design input: {self.name}.")
        item = grid.INPUTS[self.name]
        for x in (self.low, self.high):
            if isinstance(x, bool) or not _finite(x):
                raise ValueError(f"{item.text}: enter finite bounds.")
        if not item.lowest <= self.low <= self.high <= item.highest:
            raise ValueError(f"{item.text}: bounds must be ordered within the chain's range.")
        if item.whole and (int(self.low) != self.low or int(self.high) != self.high):
            raise ValueError(f"{item.text}: enter whole numbers.")
        if self.values:
            if any(not _finite(x) for x in self.values):
                raise ValueError(f"{item.text}: invalid allowed value.")
            if tuple(sorted(set(self.values))) != tuple(self.values):
                raise ValueError(f"{item.text}: allowed values must be distinct and ascending.")
            if any(
                not _finite(x) or not self.low <= x <= self.high or (item.whole and int(x) != x)
                for x in self.values
            ):
                raise ValueError(f"{item.text}: invalid allowed value.")
        elif ceil(self.low * self.scale - 1e-8) > floor(self.high * self.scale + 1e-8):
            raise ValueError(f"{item.text}: no values at the card's precision.")

    @property
    def scale(self):
        return 10 ** DECIMALS[self.name]

    @property
    def first(self):
        return ceil(self.low * self.scale - 1e-8)

    @property
    def size(self):
        return (
            len(self.values)
            if self.values
            else floor(self.high * self.scale + 1e-8) - self.first + 1
        )

    def value(self, index):
        if self.values:
            x = self.values[index]
        else:
            x = (self.first + index) / self.scale
        return int(x) if grid.INPUTS[self.name].whole else x


@dataclass(frozen=True)
class SearchSpec:
    axes: tuple[SearchAxis, ...]
    objective: str = "endurance"
    airspeed: str = "endurance"
    speed_m_s: float | None = None
    cell_mass_kg: float = grid.CELL_MASS_KG
    wing_mass_kg_per_m2: float = grid.WING_MASS_KG_PER_M2
    limits: grid.Limits = grid.Limits()
    drive: drive_limits.DriveLimits = drive_limits.DriveLimits()
    designs: int = DEFAULT_DESIGNS
    seed: int = 0
    version: int = SEARCH_VERSION

    def __post_init__(self):
        if type(self.version) is not int or self.version not in (1, 2, 3):
            raise ValueError(f"Unsupported design search version {self.version}.")
        if not 1 <= len(self.axes) <= 4 or len({a.name for a in self.axes}) != len(self.axes):
            raise ValueError("Choose one to four different design inputs.")
        if (
            self.objective not in ("endurance", "range", "mass", "power")
            or self.airspeed not in grid.AIRSPEEDS
        ):
            raise ValueError("Choose a supported objective and airspeed.")
        if self.airspeed == "chain" and not (_finite(self.speed_m_s) and 1 <= self.speed_m_s <= 60):
            raise ValueError("The airspeed set in Endurance must be between 1 and 60 m/s.")
        for x in (self.cell_mass_kg, self.wing_mass_kg_per_m2):
            if not _finite(x) or x < 0:
                raise ValueError("Mass assumptions must be finite and non-negative.")
        if type(self.designs) is not int or not 1 <= self.designs <= MAX_DESIGNS:
            raise ValueError(f"Design budget must be between 1 and {MAX_DESIGNS}.")
        if type(self.seed) is not int or not 0 <= self.seed <= 2147483647:
            raise ValueError("Seed must be an integer from 0 to 2147483647.")
        if not isinstance(self.limits, grid.Limits) or not isinstance(
            self.drive, drive_limits.DriveLimits
        ):
            raise ValueError("Supply design and drive limits.")

    def to_dict(self):
        return asdict(self)

    @classmethod
    def from_dict(cls, data):
        if (
            not isinstance(data, dict)
            or not isinstance(data.get("axes"), (tuple, list))
            or not all(isinstance(a, dict) for a in data["axes"])
        ):
            raise ValueError("Supply the saved design search settings and axes.")
        data = dict(data)
        data.setdefault("version", 1)
        data["axes"] = tuple(
            SearchAxis(**{**a, "values": tuple(a.get("values", ()))}) for a in data["axes"]
        )
        data["limits"] = grid.Limits(**data["limits"])
        data["drive"] = drive_limits.DriveLimits(**data["drive"])
        return cls(**data)


def check_case(case, spec):
    names = [a.name for a in spec.axes]
    grid.check_input_names(case, names)
    if case.motor_fit is not None and (
        spec.drive.max_motor_c is not None or spec.drive.max_controller_c is not None
    ):
        raise ValueError(
            "Motor and controller temperatures are unavailable from the combined thrust-stand fit. In the "
            "Endurance step, turn those limits off under Motor and controller limits, or press Clear fit under "
            "Use your own data."
        )


def _excess(design, spec):
    c, check, lim, drv = design.chain, design.drive_check, spec.limits, spec.drive
    if not c:
        return 0.0
    rows = (
        (design.mass_kg, lim.max_mass_kg, lim.max_mass_kg),
        (lim.min_range_km, c.range_km, lim.min_range_km),
        (c.peak_bay_temperature_c, lim.max_bay_c, 100),
        (design.pack_a, lim.max_pack_a, lim.max_pack_a),
        (check.motor_c, drv.max_motor_c, 100),
        (check.controller_c, drv.max_controller_c, 100),
        (check.motor_a, drv.max_motor_a, drv.max_motor_a),
        (check.controller_a, drv.max_controller_a, drv.max_controller_a),
    )
    return sum(
        (a - b) / (abs(scale) or 1)
        for a, b, scale in rows
        if a is not None and b is not None and drive_limits.exceeds(a, b)
    )


def _objective(design, objective):
    if objective == "mass":
        return -design.mass_kg
    if objective == "power":
        return -design.chain.value("Pack power")
    return design.chain.range_km if objective == "range" else design.chain.endurance_min


@dataclass(frozen=True)
class Evidence:
    values: tuple
    status: str
    score: float
    excess: float
    violations: tuple[str, ...]
    refusal: str
    speed_m_s: float | None

    @property
    def rank(self):
        return (
            {"refused": 0, "infeasible": 1, "feasible": 2}[self.status],
            -self.excess if self.status == "infeasible" else self.score,
        )


def _flight(design, spec, values):
    policy = grid._speed_policy(spec.airspeed, spec.objective)
    if policy == "chain":
        return grid._evaluate(values, design, policy, spec.speed_m_s, spec.limits, spec.drive)
    try:
        sweep = endurance.sweep(design)
        chains = [p.chain for p in sweep.points if p.chain is not None]
        if not chains:
            return grid.Design(values, design, None, None, endurance.no_flight_reason(sweep))
    except ValueError as exc:
        return grid.Design(values, design, None, None, str(exc))
    flights = []
    for chain in chains:
        check = drive_limits.evaluate(design, chain, spec.drive)
        violations = (
            spec.limits.violations(design.wing.mass_kg, chain, check.controller_a * design.motors)
            + check.violations
        )
        flights.append(
            grid.Design(
                values, design, chain.speed_m_s, chain, drive_check=check, violations=violations
            )
        )
    feasible = [f for f in flights if f.feasible]
    if feasible:
        return grid._winner(feasible, policy)
    # For diagnosis and ranking, find the least normalized excess across speeds.
    return min(flights, key=lambda f: (_excess(f, spec), -_objective(f, spec.objective)))


def evaluate(case, spec, values):
    design, mass = grid.design_case(
        case,
        dict(zip((a.name for a in spec.axes), values)),
        spec.cell_mass_kg,
        spec.wing_mass_kg_per_m2,
    )
    if not grid._mass_allowed(mass):
        return Evidence(tuple(values), "refused", 0, 0, (), "Mass outside the chain's range.", None)
    point = _flight(design, spec, tuple(values))
    if not point.chain:
        return Evidence(tuple(values), "refused", 0, 0, (), point.refusal, None)
    excess = _excess(point, spec)
    return Evidence(
        tuple(values),
        "infeasible" if point.violations else "feasible",
        _objective(point, spec.objective),
        excess,
        point.violations,
        "",
        point.airspeed_m_s,
    )


@dataclass(frozen=True)
class SearchResult:
    tried: int
    best: Evidence | None
    closest: Evidence | None
    counts: dict
    failures: dict
    refusals: dict
    blockers: tuple
    edges: tuple
    witnesses: tuple
    exhaustive: bool
    version: int = 1

    def to_dict(self):
        return asdict(self)


@dataclass(frozen=True)
class SearchStart:
    start: Evidence
    finish: Evidence
    evaluated: int


@dataclass(frozen=True)
class RestartResult(SearchResult):
    starts: tuple = ()
    version: int = 2


@dataclass
class _Restart:
    start: tuple
    at: tuple
    steps: list
    evaluated: int = 0
    converged: bool = False


def _restart_plan(budget):
    """Method 3: the sample size, the shared first allowance and the most starts."""
    n = min(budget, max(8, budget // 5))
    shared = (budget - n) * 2 // 3
    # Each start can evaluate at least two new designs in its first allowance.
    return n, shared, min(4, shared // 2)


# Where each method's starts take their first designs, which their counts of new designs leave out.
FIRST_DESIGNS = {
    2: "Each start's first design comes from the exploration sample.",
    3: "Each start's first design comes from the exploration sample, or from the designs tried after "
    "it if the sample held no usable design.",
}


def no_starts_reason(result):
    """Why a bounded search that is not exhaustive has no starts, for the card and the report."""
    if not isinstance(result, RestartResult) or result.starts or result.exhaustive:
        return None
    if result.version == 3 and _restart_plan(result.tried)[2]:
        # Method 3 starts only from a design the models did not refuse.
        return "No restarts: no usable design was found to start from."
    return "No restarts: the budget is too small."


def _limit_name(violation):
    if " is " in violation:
        return violation.split(" is ")[0]
    return re.sub(r"[-+]?\d+(?:\.\d+)?", "#", violation).split(" #")[0]


def _summary(spec, seen, exhaustive):
    rows = list(seen.values())
    feasible = [r for r in rows if r.status == "feasible"]
    best = max(feasible, key=lambda r: r.rank, default=None)
    closest = max((r for r in rows if r.status == "infeasible"), key=lambda r: r.rank, default=None)
    failures = Counter()
    examples = {}
    refusals = {}
    for r in rows:
        for violation in r.violations:
            name = _limit_name(violation)
            failures[name] += 1
            examples.setdefault(name, r)
        if r.refusal:
            key = re.sub(r"[-+]?\d+(?:\.\d+)?", "#", r.refusal)
            count, example = refusals.get(key, (0, r))
            refusals[key] = (count + 1, example)
    blockers = {}
    if best:
        for r in rows:
            if r.status == "infeasible" and r.score > best.score and len(r.violations) == 1:
                blockers.setdefault(_limit_name(r.violations[0]), r)
    edges = tuple(
        a.name
        for i, a in enumerate(spec.axes)
        if best and a.size > 1 and best.values[i] in (a.value(0), a.value(a.size - 1))
    )
    witnesses = []
    for r in [
        best,
        closest,
        *blockers.values(),
        *examples.values(),
        *(v[1] for v in refusals.values()),
    ]:
        if r and r not in witnesses:
            witnesses.append(r)
    return SearchResult(
        len(rows),
        best,
        closest,
        dict(Counter(r.status for r in rows)),
        dict(failures),
        {k: v[0] for k, v in refusals.items()},
        tuple(blockers),
        edges,
        tuple(witnesses),
        exhaustive,
    )


def _run_v1(case, spec, progress=None, cancelled=None):
    """Search at most the budget of distinct designs. Cancellation returns None."""
    check_case(case, spec)
    sizes = [a.size for a in spec.axes]
    budget = min(spec.designs, prod(sizes))
    seen = {}
    rng = random.Random(spec.seed)

    class Stop(Exception):
        pass

    def visit(pos):
        pos = tuple(pos)
        if cancelled and cancelled():
            raise Stop
        if pos not in seen:
            if len(seen) >= budget:
                raise Stop
            vals = tuple(a.value(i) for a, i in zip(spec.axes, pos))
            seen[pos] = evaluate(case, spec, vals)
            if progress:
                progress(len(seen), budget)
        return seen[pos].rank

    def position(xs):
        return tuple(min(n - 1, max(0, floor(x * n))) for x, n in zip(xs, sizes))

    try:
        if prod(sizes) <= spec.designs:
            for pos in product(*(range(n) for n in sizes)):
                visit(pos)
        else:
            dim = len(sizes)
            count = min(max(8, 8 * dim), budget)
            columns = []
            for _ in sizes:
                col = [(i + rng.random()) / count for i in range(count)]
                rng.shuffle(col)
                columns.append(col)
            pop = []
            for xs in zip(*columns):
                pop.append((visit(position(xs)), list(xs)))
            target = max(len(seen), budget // 2)
            quiet = 0
            while len(seen) < target and quiet < 12:
                before = len(seen)
                for i in range(count):
                    if len(seen) >= target:
                        break
                    b, c = rng.sample([j for j in range(count) if j != i], 2)
                    goal = pop[
                        rng.choice(
                            sorted(range(count), key=lambda j: pop[j][0], reverse=True)[
                                : max(2, count // 6)
                            ]
                        )
                    ][1]
                    f = 0.4 + 0.5 * rng.random()
                    xs = list(pop[i][1])
                    forced = rng.randrange(dim)
                    for j in range(dim):
                        if j == forced or rng.random() < 0.9:
                            xs[j] = min(
                                1 - 1e-12,
                                max(
                                    0.0,
                                    xs[j]
                                    + f * (goal[j] - xs[j])
                                    + f * (pop[b][1][j] - pop[c][1][j]),
                                ),
                            )
                    rank = visit(position(xs))
                    if rank >= pop[i][0]:
                        pop[i] = rank, xs
                quiet = quiet + 1 if len(seen) == before else 0
            # Pattern search, including paired moves to follow constrained edges.
            from itertools import combinations

            moves = [
                tuple(s if j == i else 0 for j in range(dim)) for i in range(dim) for s in (1, -1)
            ]
            for i, j in combinations(range(dim), 2):
                moves.extend(
                    tuple(a if k == i else b if k == j else 0 for k in range(dim))
                    for a, b in product((1, -1), repeat=2)
                )
            while len(seen) < budget:
                at = max(seen, key=lambda p: seen[p].rank)
                steps = [max(1, n // 8) for n in sizes]
                while True:
                    improved = False
                    for move in moves:
                        pos = tuple(
                            min(n - 1, max(0, x + m * s))
                            for x, m, s, n in zip(at, move, steps, sizes)
                        )
                        if visit(pos) > seen[at].rank:
                            at, improved = pos, True
                            break
                    if improved:
                        continue
                    if all(s == 1 for s in steps):
                        break
                    steps = [max(1, s // 2) for s in steps]
                # Restart at a new point if the local search cannot spend the budget.
                before = len(seen)
                for _ in range(100):
                    visit(tuple(rng.randrange(n) for n in sizes))
                    if len(seen) > before:
                        break
                if len(seen) == before:
                    break
    except Stop:
        if cancelled and cancelled():
            return None
    return _summary(spec, seen, prod(sizes) == len(seen))


def _run_v2(case, spec, progress=None, cancelled=None):
    """Stratified exploration followed by independently bounded pattern searches."""
    from itertools import combinations
    from math import exp, log, sqrt

    check_case(case, spec)
    sizes = [a.size for a in spec.axes]
    total = prod(sizes)
    budget = min(spec.designs, total)
    if total <= spec.designs:
        result = _run_v1(case, spec, progress, cancelled)
        return RestartResult(**{**result.__dict__, "version": 2}) if result else None
    rng = random.Random(spec.seed)
    seen = {}

    class Stop(Exception):
        pass

    def visit(pos):
        if cancelled and cancelled():
            raise Stop
        if pos not in seen:
            # Exploration is bounded by n, each refinement by its end, and the final loop by budget.
            assert len(seen) < budget
            seen[pos] = evaluate(case, spec, tuple(a.value(i) for a, i in zip(spec.axes, pos)))
            if progress:
                progress(len(seen), budget)
        return seen[pos].rank

    def index(axis, value):
        # Called only for regular lattices in the area and chord exploration below.
        return min(axis.size - 1, max(0, round(value * axis.scale) - axis.first))

    def distance(a, b):
        return sum(((x - y) / max(1, n - 1)) ** 2 for x, y, n in zip(a, b, sizes)) ** 0.5

    try:
        # A quarter of the budget samples the whole space. Log-area and
        # physically valid aspect ratios help cover small wings as well.
        n = min(budget, max(8, budget // 4))
        columns = []
        for _ in sizes:
            col = [(i + rng.random()) / n for i in range(n)]
            rng.shuffle(col)
            columns.append(col)
        names = [a.name for a in spec.axes]
        for fractions in zip(*columns):
            pos = [min(n - 1, int(f * n)) for f, n in zip(fractions, sizes)]
            if "area_m2" in names and "chord_m" in names:
                i, j = names.index("area_m2"), names.index("chord_m")
                area, chord = spec.axes[i], spec.axes[j]
                if not area.values and not chord.values:
                    pos[i] = index(
                        area, exp(log(area.low) + fractions[i] * log(area.high / area.low))
                    )
                    av = area.value(pos[i])
                    lo, hi = max(chord.low, sqrt(av / 25)), min(chord.high, sqrt(av / 4))
                    if lo <= hi:
                        pos[j] = index(chord, lo + fractions[j] * (hi - lo))
            visit(tuple(pos))

        candidates = sorted(seen, key=lambda p: seen[p].rank, reverse=True)
        dim = len(sizes)
        moves = [tuple(s if j == i else 0 for j in range(dim)) for i in range(dim) for s in (1, -1)]
        for i, j in combinations(range(dim), 2):
            moves.extend(
                tuple(a if k == i else b if k == j else 0 for k in range(dim))
                for a, b in product((1, -1), repeat=2)
            )
        starts = []
        used = []
        remaining = max(0, budget - len(seen))
        runs = min(4, remaining)
        reserve = remaining // 6 if runs == 4 else 0

        def refine(at, end):
            steps = [max(1, k // 8) for k in sizes]
            while len(seen) < end:
                improved = False
                for move in moves:
                    pos = tuple(
                        min(k - 1, max(0, x + m * s)) for x, m, s, k in zip(at, move, steps, sizes)
                    )
                    if pos not in seen and len(seen) >= end:
                        break
                    if visit(pos) > seen[at].rank:
                        at, improved = pos, True
                        break
                if improved:
                    continue
                if all(s == 1 for s in steps):
                    break
                steps = [max(1, s // 2) for s in steps]
            return at

        for run in range(runs):
            # At least one design was sampled, and the allowances leave room for subsequent runs.
            # Prefer high-ranked candidates while keeping starts separated.
            if not used:
                at = candidates[0]
            else:
                at = max(
                    (p for p in candidates if p not in used),
                    key=lambda p: (
                        min(distance(p, q) for q in used)
                        / (1 + candidates.index(p) / max(1, len(candidates) // 8))
                    ),
                    default=None,
                )
                if at is None:
                    break
            used.append(at)
            start = seen[at]
            before = len(seen)
            allowance = ceil(max(0, budget - reserve - before) / (runs - run))
            end = min(budget, before + allowance)
            at = refine(at, end)
            starts.append((start, at, len(seen) - before))
        if starts and len(seen) < budget:
            i = max(range(len(starts)), key=lambda j: seen[starts[j][1]].rank)
            start, at, count = starts[i]
            before = len(seen)
            at = refine(at, budget)
            starts[i] = start, at, count + len(seen) - before
        # Spend any unused allowance on further deterministic starts.
        while len(seen) < budget:
            pos = tuple(rng.randrange(n) for n in sizes)
            if pos not in seen:
                visit(pos)
    except Stop:
        return None
    result = _summary(spec, seen, len(seen) == total)
    return RestartResult(
        **{
            **result.__dict__,
            "version": 2,
            "starts": tuple(SearchStart(s, seen[p], n) for s, p, n in starts),
        }
    )


def _run_v3(case, spec, progress=None, cancelled=None):
    """Method 2's sample, then starts that share the budget and keep their step sizes."""
    from itertools import combinations
    from math import exp, log, sqrt

    check_case(case, spec)
    sizes = [a.size for a in spec.axes]
    total = prod(sizes)
    budget = min(spec.designs, total)
    if total <= spec.designs:
        result = _run_v1(case, spec, progress, cancelled)
        return RestartResult(**{**result.__dict__, "version": 3}) if result else None
    rng = random.Random(spec.seed)
    seen = {}

    class Stop(Exception):
        pass

    def visit(pos):
        if cancelled and cancelled():
            raise Stop
        if pos not in seen:
            # The sample is bounded by n, each refinement by its end and the other loops by budget.
            assert len(seen) < budget
            seen[pos] = evaluate(case, spec, tuple(a.value(i) for a, i in zip(spec.axes, pos)))
            if progress:
                progress(len(seen), budget)
        return seen[pos].rank

    def index(axis, value):
        # Called only for regular lattices in the area and chord sample below.
        return min(axis.size - 1, max(0, round(value * axis.scale) - axis.first))

    def distance(a, b):
        return sum(((x - y) / max(1, n - 1)) ** 2 for x, y, n in zip(a, b, sizes)) ** 0.5

    n, shared, most = _restart_plan(budget)
    try:
        # A fifth of the budget samples the whole space as method 2 does.
        columns = []
        for _ in sizes:
            col = [(i + rng.random()) / n for i in range(n)]
            rng.shuffle(col)
            columns.append(col)
        names = [a.name for a in spec.axes]
        for fractions in zip(*columns):
            pos = [min(k - 1, int(f * k)) for f, k in zip(fractions, sizes)]
            if "area_m2" in names and "chord_m" in names:
                i, j = names.index("area_m2"), names.index("chord_m")
                area, chord = spec.axes[i], spec.axes[j]
                if not area.values and not chord.values:
                    pos[i] = index(
                        area, exp(log(area.low) + fractions[i] * log(area.high / area.low))
                    )
                    av = area.value(pos[i])
                    lo, hi = max(chord.low, sqrt(av / 25)), min(chord.high, sqrt(av / 4))
                    if lo <= hi:
                        pos[j] = index(chord, lo + fractions[j] * (hi - lo))
            visit(tuple(pos))

        candidates = sorted(seen, key=lambda p: seen[p].rank, reverse=True)
        pool = [p for p in candidates if seen[p].status != "refused"]
        # Without a usable design in the sample, try further designs until one
        # is found while two designs remain to refine it.
        while most and not pool and len(seen) < budget - 2:
            pos = tuple(rng.randrange(k) for k in sizes)
            if pos not in seen and visit(pos)[0]:
                pool = [pos]
        dim = len(sizes)
        moves = [tuple(s if j == i else 0 for j in range(dim)) for i in range(dim) for s in (1, -1)]
        for i, j in combinations(range(dim), 2):
            moves.extend(
                tuple(a if k == i else b if k == j else 0 for k in range(dim))
                for a, b in product((1, -1), repeat=2)
            )
        runs = []
        for _ in range(min(most, len(pool))):
            # Prefer high-ranked designs while keeping starts separated.
            used = [r.start for r in runs]
            at = pool[0]
            if used:
                at = max(
                    (p for p in pool if p not in used),
                    key=lambda p: (
                        min(distance(p, q) for q in used)
                        / (1 + pool.index(p) / max(1, len(candidates) // 8))
                    ),
                )
            runs.append(_Restart(at, at, [max(1, k // 8) for k in sizes]))

        def refine(run, end):
            """Pattern search until end designs or single steps, keeping the step sizes."""
            before = len(seen)
            while len(seen) < end and not run.converged:
                for move in moves:
                    pos = tuple(
                        min(k - 1, max(0, x + m * s))
                        for x, m, s, k in zip(run.at, move, run.steps, sizes)
                    )
                    if pos not in seen and len(seen) >= end:
                        run.evaluated += len(seen) - before
                        return
                    if visit(pos) > seen[run.at].rank:
                        run.at = pos
                        break
                else:
                    if all(s == 1 for s in run.steps):
                        run.converged = True
                    else:
                        run.steps = [max(1, s // 2) for s in run.steps]
            run.evaluated += len(seen) - before

        # The starts take turns at the shared allowance. A start that
        # converges early leaves the rest of its share to the next.
        end = n + shared
        for i, run in enumerate(runs):
            left = end - len(seen)
            if left <= 0:
                break
            refine(run, len(seen) + ceil(left / (len(runs) - i)))
        # The best finish continues first, and each later start resumes its
        # own step sizes when the one before it converges.
        for run in sorted(runs, key=lambda r: seen[r.at].rank, reverse=True):
            refine(run, budget)
        # Spend any unused budget on further seeded designs.
        while len(seen) < budget:
            pos = tuple(rng.randrange(k) for k in sizes)
            if pos not in seen:
                visit(pos)
    except Stop:
        return None
    result = _summary(spec, seen, len(seen) == total)
    return RestartResult(
        **{
            **result.__dict__,
            "version": 3,
            "starts": tuple(SearchStart(seen[r.start], seen[r.at], r.evaluated) for r in runs),
        }
    )


def run_search(case, spec, progress=None, cancelled=None):
    """Run the selected method with a shared budget of distinct designs."""
    method = {1: _run_v1, 2: _run_v2, 3: _run_v3}[spec.version]
    return method(case, spec, progress, cancelled)


def verify_result(case, spec, record):
    """Check saved witnesses against the model without repeating the search."""
    from math import isclose

    check_case(case, spec)
    # A saved refusal may hold a sentence that Studio has since corrected.
    record = endurance.current_wording(record)
    result_type = SearchResult if spec.version == 1 else RestartResult
    keys = set(result_type.__dataclass_fields__)
    if (
        not isinstance(record, dict)
        or set(record) != keys
        or type(record["version"]) is not int
        or record["version"] != spec.version
    ):
        raise ValueError("Unsupported or incomplete design search result.")

    def matches(a, b):
        if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
            return len(a) == len(b) and all(matches(x, y) for x, y in zip(a, b))
        if isinstance(a, dict) and isinstance(b, dict):
            return a.keys() == b.keys() and all(matches(a[k], b[k]) for k in a)
        if type(a) in (float, int) and type(b) in (float, int):
            return _finite(a) and _finite(b) and isclose(a, b, rel_tol=1e-9, abs_tol=1e-9)
        return type(a) is type(b) and a == b

    def read_row(data):
        if data is None:
            return None
        if not isinstance(data, dict) or set(data) != set(Evidence.__dataclass_fields__):
            raise ValueError("Invalid search evidence.")
        values = data["values"]
        if not isinstance(values, (tuple, list)) or len(values) != len(spec.axes):
            raise ValueError("Invalid search evidence dimensions.")
        for a, v in zip(spec.axes, values):
            if not _finite(v) or not a.low <= v <= a.high:
                raise ValueError("Search evidence lies outside the input range.")
            if (
                a.values
                and v not in a.values
                or not a.values
                and abs(v * a.scale - round(v * a.scale)) > 1e-7
            ):
                raise ValueError("Search evidence is not on the input lattice.")
        row = evaluate(case, spec, tuple(values))
        if not matches(data, asdict(row)):
            raise ValueError("Design search evidence differs from the current model.")
        return row

    tried = record["tried"]
    total = prod(a.size for a in spec.axes)
    if type(tried) is not int or not 1 <= tried <= min(spec.designs, total):
        raise ValueError("Invalid design count.")
    if type(record["exhaustive"]) is not bool or record["exhaustive"] != (tried == total):
        raise ValueError("Invalid exhaustive search flag.")
    raw = record["witnesses"]
    if not isinstance(raw, (tuple, list)) or not 1 <= len(raw) <= tried:
        raise ValueError("Invalid search witnesses.")
    witnesses = tuple(read_row(r) for r in raw)
    if any(r is None for r in witnesses) or len({r.values for r in witnesses}) != len(witnesses):
        raise ValueError("Duplicate or empty search witnesses.")
    # Rebuild the summary of the saved subset. Every named reason needs an
    # actual example, and no example can beat the stated best or closest.
    subset = _summary(spec, {r.values: r for r in witnesses}, False)
    best, closest = subset.best, subset.closest
    if not matches(record["best"], asdict(best) if best else None):
        raise ValueError("Invalid best search evidence.")
    if not matches(record["closest"], asdict(closest) if closest else None):
        raise ValueError("Invalid closest search evidence.")
    counts, failures, refusals = (record[k] for k in ("counts", "failures", "refusals"))
    for mapping in (counts, failures, refusals):
        if not isinstance(mapping, dict) or any(
            type(k) is not str or type(v) is not int or not 1 <= v <= tried
            for k, v in mapping.items()
        ):
            raise ValueError("Invalid search counts.")
    if set(counts) - {"feasible", "infeasible", "refused"} or sum(counts.values()) != tried:
        raise ValueError("Invalid search outcome counts.")
    if (
        bool(best) != bool(counts.get("feasible"))
        or bool(closest) != bool(counts.get("infeasible"))
        or sum(refusals.values()) != counts.get("refused", 0)
    ):
        raise ValueError("Inconsistent search counts.")

    for saved, observed in (
        (counts, subset.counts),
        (failures, subset.failures),
        (refusals, subset.refusals),
    ):
        if saved.keys() != observed.keys() or any(saved[k] < n for k, n in observed.items()):
            raise ValueError("Search counts disagree with the saved examples.")
    # Each design can fail a particular limit at most once.
    infeasible = counts.get("infeasible", 0)
    unseen = infeasible - subset.counts.get("infeasible", 0)
    if sum(failures.values()) - sum(subset.failures.values()) < unseen or any(
        n > subset.failures[k] + unseen for k, n in failures.items()
    ):
        raise ValueError("Inconsistent limit evidence.")
    for name in ("edges", "blockers"):
        if not isinstance(record[name], (tuple, list)) or any(
            type(x) is not str for x in record[name]
        ):
            raise ValueError("Invalid search boundary evidence.")
    edges = subset.edges
    if tuple(record["edges"]) != edges or sorted(record["blockers"]) != sorted(subset.blockers):
        raise ValueError("Inconsistent search boundary evidence.")
    result = SearchResult(
        tried,
        best,
        closest,
        dict(counts),
        dict(failures),
        dict(refusals),
        tuple(record["blockers"]),
        edges,
        witnesses,
        record["exhaustive"],
    )
    if spec.version == 1:
        return result
    raw_starts = record["starts"]
    if (
        not isinstance(raw_starts, (list, tuple))
        or len(raw_starts) > 4
        or tried != min(total, spec.designs)
        or (record["exhaustive"] and raw_starts)
        or (spec.version == 2 and not record["exhaustive"] and tried > 8 and not raw_starts)
    ):
        raise ValueError("Invalid search starts.")
    if spec.version == 3 and not record["exhaustive"]:
        # Method 3 starts where each start can evaluate two new designs. It
        # makes none only when it found no usable design to refine.
        _, shared, most = _restart_plan(tried)
        if len(raw_starts) > most or (
            not raw_starts and shared >= 2 and counts.get("refused", 0) < tried - 2
        ):
            raise ValueError("Invalid search starts.")
    starts = []
    for entry in raw_starts:
        if not isinstance(entry, dict) or set(entry) != set(SearchStart.__dataclass_fields__):
            raise ValueError("Invalid search start evidence.")
        start, finish = read_row(entry["start"]), read_row(entry["finish"])
        count = entry["evaluated"]
        if (
            start is None
            or finish is None
            or type(count) is not int
            or not 0 <= count <= tried
            or finish.rank < start.rank
            or any(row.status not in counts for row in (start, finish))
            or any(row.status == "feasible" and row.rank > best.rank for row in (start, finish))
            or any(
                row.status == "infeasible" and row.rank > closest.rank for row in (start, finish)
            )
            or any(s.start.values == start.values for s in starts)
        ):
            raise ValueError("Inconsistent search start evidence.")
        starts.append(SearchStart(start, finish, count))
    # Method 3 begins at its best usable design and never at a refused one.
    if spec.version == 3 and any(
        s.start.status == "refused" or s.start.rank > starts[0].start.rank for s in starts
    ):
        raise ValueError("Inconsistent search start evidence.")
    # Each distinct start was evaluated before its restart, outside the
    # counts of new designs evaluated by the restarts.
    if len(starts) + sum(s.evaluated for s in starts) > tried:
        raise ValueError("Invalid restart evaluation count.")
    return RestartResult(**{**result.__dict__, "version": spec.version, "starts": tuple(starts)})


def replay_search(case, spec):
    """Repeat the complete seeded search."""
    return run_search(case, spec)
