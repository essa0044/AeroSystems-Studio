"""Prototype of a search over up to four design inputs (roadmap 7.4, extended). Not part of Studio.

It compares ways to search between a lowest and a highest value of each input, so that the method and its number of
designs can be chosen by measurement. docs/handover-design-search.md gives the results so far and what to do next.
From the checkout, in the Studio environment:

    python -m tools.design_search_prototype boxes                 # how much of each box is refused or over a limit
    python -m tools.design_search_prototype refusals              # each kind of refusal, with an example
    python -m tools.design_search_prototype run fixed4 400,800 8  # designs to try, then the number of seeds
    python -m tools.design_search_prototype run fixed4 800 8 several,de-best-8
    python -m tools.design_search_prototype report                # how far each method ends from the best design known

run adds its rows to design_search_prototype.csv beside this file, and report reads them. One design takes about 26 ms
at its best airspeed and about 1 ms at a fixed one (fixed4).
"""

import argparse
import csv
import random
import re
import time
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import combinations, product
from math import ceil, floor, inf
from pathlib import Path
from statistics import median

from aerostudio import design_sweep, drive_limits, endurance
from aerostudio.design_sweep import Limits
from aerostudio.drive_limits import DriveLimits

RESULTS = Path(__file__).with_suffix(".csv")
COLUMNS = "problem method designs seed outcome score values tried".split()
OUTCOMES = ("refused", "infeasible", "feasible")  # in ascending order of rank
# The decimals of each input's field on the chain card, so that the user can type the best design.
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
AREA, CHORD, MASS, DRAG, DIAMETER, KV, SERIES, PARALLEL = DECIMALS
GUIDE = Limits(max_mass_kg=5, min_range_km=100, max_bay_c=50, max_pack_a=6)
GUIDE_DRIVE = DriveLimits(
    max_motor_c=40, max_motor_a=8, max_controller_c=42, max_controller_a=6
)  # with GUIDE, the limits of the example in docs/design-sweeps.md
# Each problem: the range of every input, the objective, the limits, and a fixed airspeed if it has one.
PROBLEMS = {
    "guide2": ({AREA: (0.4, 1.2), PARALLEL: (3, 12)}, "endurance", GUIDE, GUIDE_DRIVE),
    "prop3": (
        {AREA: (0.3, 1.2), PARALLEL: (3, 12), DIAMETER: (0.2, 0.4)},
        "endurance",
        GUIDE,
        GUIDE_DRIVE,
    ),
    "wing3": (
        {AREA: (0.3, 1.2), CHORD: (0.12, 0.3), PARALLEL: (2, 12)},
        "endurance",
        Limits(),
        DriveLimits(),
    ),
    "wing4": (
        {AREA: (0.3, 1.2), CHORD: (0.12, 0.3), PARALLEL: (2, 12), DIAMETER: (0.2, 0.45)},
        "endurance",
        GUIDE,
        GUIDE_DRIVE,
    ),
    "drive4": (
        {KV: (300, 1500), SERIES: (2, 8), PARALLEL: (1, 12), DIAMETER: (0.15, 0.45)},
        "range",
        Limits(max_mass_kg=4.5),
        DriveLimits(),
    ),
    "mass4": (
        {AREA: (0.2, 1.0), CHORD: (0.1, 0.3), PARALLEL: (1, 12), SERIES: (2, 6)},
        "mass",
        Limits(min_range_km=150, max_bay_c=45),
        DriveLimits(),
    ),
    "power4": (
        {AREA: (0.2, 1.2), CHORD: (0.1, 0.3), KV: (300, 1500), DIAMETER: (0.15, 0.45)},
        "power",
        Limits(min_range_km=80),
        DriveLimits(),
    ),
    "wide4": (
        {AREA: (0.01, 20), CHORD: (0.02, 2), SERIES: (1, 24), PARALLEL: (1, 24)},
        "endurance",
        Limits(max_mass_kg=10),
        DriveLimits(),
    ),
    "fixed4": (
        {AREA: (0.2, 1.2), CHORD: (0.1, 0.3), PARALLEL: (1, 12), KV: (300, 1500)},
        "endurance",
        Limits(max_mass_kg=5),
        DriveLimits(),
        15.0,
    ),
    "narrow4": (
        {AREA: (0.2, 1.2), CHORD: (0.1, 0.3), PARALLEL: (1, 12), DIAMETER: (0.15, 0.45)},
        "endurance",
        Limits(max_mass_kg=4.2, min_range_km=165, max_pack_a=3),
        DriveLimits(),
    ),
    "none4": (
        {AREA: (0.2, 1.2), CHORD: (0.1, 0.3), PARALLEL: (1, 12), SERIES: (3, 6)},
        "endurance",
        Limits(max_mass_kg=4, min_range_km=400),
        DriveLimits(),
    ),
    "drag4": (
        {AREA: (0.2, 1.2), DRAG: (0.002, 0.02), PARALLEL: (1, 12), MASS: (2.0, 5.0)},
        "range",
        Limits(max_mass_kg=4.5, max_bay_c=30),
        DriveLimits(max_motor_a=6),
    ),
}


class Problem:
    """A box of designs on the lattice of the card's decimals. A design is a tuple of lattice positions."""

    def __init__(self, name):
        spans, self.objective, self.limits, self.drive, *speed = PROBLEMS[name]
        self.speed = speed[0] if speed else None
        self.names = tuple(spans)
        self.whole = [design_sweep.INPUTS[key].whole for key in spans]
        self.scale = [10 ** DECIMALS[key] for key in spans]
        self.first = [ceil(low * q - 1e-9) for (low, _), q in zip(spans.values(), self.scale)]
        last = [floor(high * q + 1e-9) for (_, high), q in zip(spans.values(), self.scale)]
        self.sizes = [b - a + 1 for a, b in zip(self.first, last)]
        self.base = endurance.EnduranceCase()
        self.known = {}

    def values(self, design):
        return tuple(
            first + at if whole else (first + at) / scale
            for first, at, scale, whole in zip(self.first, design, self.scale, self.whole)
        )

    def case(self, design):
        """The design's case with the mass rule of design_sweep.sweep(), and whether the card could hold its mass."""
        base, changes = self.base, dict(zip(self.names, self.values(design)))
        wing = replace(
            base.wing, **{k: v for k, v in changes.items() if k in design_sweep.WING_INPUTS}
        )
        case = replace(
            base,
            wing=wing,
            **{k: v for k, v in changes.items() if k not in design_sweep.WING_INPUTS},
        )
        mass = (
            wing.mass_kg
            + (design_sweep._cells(case) - design_sweep._cells(base)) * design_sweep.CELL_MASS_KG
            + (wing.area_m2 - base.wing.area_m2) * design_sweep.WING_MASS_KG_PER_M2
        )
        return replace(case, wing=replace(wing, mass_kg=mass)), design_sweep._mass_allowed(mass)

    def evaluate(self, design):
        """(rank, score), larger is better: a feasible design by its objective, an infeasible one by how little it is
        over the limits, then the refused ones."""
        if design not in self.known:
            rank, score = self._evaluate(design)
            self.known[design] = rank, float(f"{score:.10g}")
        return self.known[design]

    def _evaluate(self, design):
        case, allowed = self.case(design)
        if not allowed:
            return 0, 0.0
        try:
            if self.speed:
                chains = [endurance.chain(case, self.speed)]
            else:
                chains = [point.chain for point in endurance.sweep(case).points if point.chain]
        except ValueError:
            return 0, 0.0
        best = 0, 0.0
        for chain in chains:
            over = self.excess(case, chain)
            if over:
                best = max(best, (1, -over))
            elif self.objective == "mass":
                best = max(best, (2, -case.wing.mass_kg))
            elif self.objective == "power":
                best = max(best, (2, -chain.value("Pack power")))
            else:
                range_wanted = self.objective == "range"
                best = max(best, (2, chain.range_km if range_wanted else chain.endurance_min))
        return best

    def excess(self, case, chain):
        """How far a flight is over its limits: each as a share of its limit, and 1 K as 1 %."""
        limits, drive = self.limits, self.drive
        check = drive_limits.evaluate(case, chain, drive)
        total = 0.0
        for high, low, limit, share in (
            (case.wing.mass_kg, limits.max_mass_kg, limits.max_mass_kg, limits.max_mass_kg),
            (limits.min_range_km, chain.range_km, limits.min_range_km, limits.min_range_km),
            (chain.peak_bay_temperature_c, limits.max_bay_c, limits.max_bay_c, 100),
            (
                check.controller_a * case.motors,
                limits.max_pack_a,
                limits.max_pack_a,
                limits.max_pack_a,
            ),
            (check.motor_c, drive.max_motor_c, drive.max_motor_c, 100),
            (check.controller_c, drive.max_controller_c, drive.max_controller_c, 100),
            (check.motor_a, drive.max_motor_a, drive.max_motor_a, drive.max_motor_a),
            (
                check.controller_a,
                drive.max_controller_a,
                drive.max_controller_a,
                drive.max_controller_a,
            ),
        ):
            if limit is not None and drive_limits.exceeds(high, low):
                total += (high - low) / (share or 1)
        return total


class Spent(Exception):
    """The number of designs to try has been reached."""


class Run:
    """One search: counts the different designs that it tries and keeps the best."""

    def __init__(self, problem, designs, seed):
        self.problem, self.designs, self.random = problem, designs, random.Random(seed)
        self.sizes = problem.sizes
        self.seen = {}
        self.best = None

    def __call__(self, design):
        design = tuple(design)
        if design not in self.seen:
            if len(self.seen) >= self.designs:
                raise Spent
            self.seen[design] = self.problem.evaluate(design)
            if self.best is None or self.seen[design] > self.seen[self.best]:
                self.best = design
        return self.seen[design]

    def design_at(self, shares):
        return tuple(min(n - 1, max(0, floor(x * n))) for x, n in zip(shares, self.sizes))

    def sample(self, count):
        """A Latin hypercube: every input has one design in each of count equal parts of its range."""
        columns = []
        for _ in self.sizes:
            column = [(i + self.random.random()) / count for i in range(count)]
            self.random.shuffle(column)
            columns.append(column)
        return [list(shares) for shares in zip(*columns)]


def evolve(run, until, strategy, per_input=8):
    """Differential evolution. A feasible design beats an infeasible one, as Problem.evaluate() ranks them."""
    count, inputs = per_input * len(run.sizes), len(run.sizes)
    people = [(run(run.design_at(shares)), shares) for shares in run.sample(count)]
    quiet = 0
    while len(run.seen) < until:
        best, before = run.seen[run.best], len(run.seen)
        for i in range(count):
            if len(run.seen) >= until:
                break
            a, b, c = run.random.sample([j for j in range(count) if j != i], 3)
            factor = 0.4 + 0.5 * run.random.random()
            start = people[a][1]
            if strategy == "best":
                start = people[max(range(count), key=lambda j: people[j][0])][1]
            elif strategy == "tobest":  # from the design itself towards one of the best sixth
                order = sorted(range(count), key=lambda j: people[j][0], reverse=True)
                goal = people[run.random.choice(order[: max(2, count // 6)])][1]
                start = [x + factor * (g - x) for x, g in zip(people[i][1], goal)]
            shares, forced = list(people[i][1]), run.random.randrange(inputs)
            for j in range(inputs):
                if j == forced or run.random.random() < 0.9:
                    moved = start[j] + factor * (people[b][1][j] - people[c][1][j])
                    shares[j] = min(1 - 1e-12, max(0.0, moved))
            score = run(run.design_at(shares))
            if score >= people[i][0]:
                people[i] = score, shares
        quiet = 0 if run.seen[run.best] > best else quiet + 1
        if quiet > 5 and len(run.seen) == before:  # it only repeats designs that were tried
            break


def directions(inputs):
    """Every input alone, both ways, then every pair of inputs together."""
    moves = [
        tuple(sign if j == i else 0 for j in range(inputs))
        for i in range(inputs)
        for sign in (1, -1)
    ]
    for i, j in combinations(range(inputs), 2):
        for a, b in product((1, -1), repeat=2):
            moves.append(tuple(a if k == i else b if k == j else 0 for k in range(inputs)))
    return moves


def polish(run, at):
    """Pattern search from one design: the steps halve when no neighbour is better, down to one lattice step."""
    score = run(at)
    steps = [max(1, n // 8) for n in run.sizes]
    moves = directions(len(run.sizes))
    while True:
        for index, move in enumerate(moves):
            design = tuple(
                min(n - 1, max(0, x + m * s)) for x, m, s, n in zip(at, move, steps, run.sizes)
            )
            if design == at:
                continue
            new = run(design)
            if new > score:
                at, score = design, new
                moves.insert(0, moves.pop(index))
                break
        else:
            if all(step == 1 for step in steps):
                return
            steps = [max(1, step // 2) for step in steps]


def wander(run, at, radius=0.1):
    """Steps in random directions whose length adapts, for an edge that no pair of inputs follows."""
    score = run(at)
    while radius > 2e-4:
        better = False
        for _ in range(2 * len(run.sizes)):
            step = [run.random.gauss(0, 1) for _ in run.sizes]
            length = sum(s * s for s in step) ** 0.5
            design = tuple(
                min(n - 1, max(0, round(x + radius * n * s / length)))
                for x, s, n in zip(at, step, run.sizes)
            )
            if design == at:
                continue
            new = run(design)
            if new > score:
                at, score, better = design, new, True
                break
        radius = min(0.3, radius * 1.5) if better else radius * 0.8


def climb(run, at, first=8, last=1, elite=False, momentum=True):
    """polish() that repeats a helpful step with twice its length. elite also tries the differences between the best
    designs, which lie along the edge that holds them."""
    score = run(at)
    steps = [max(1, n / first) for n in run.sizes]
    moves = directions(len(run.sizes))

    def moved(step):
        return tuple(min(n - 1, max(0, round(x + s))) for x, s, n in zip(at, step, run.sizes))

    while True:
        tries = [[m * max(1, round(s)) if m else 0 for m, s in zip(move, steps)] for move in moves]
        if elite:
            top = sorted(run.seen, key=run.seen.get, reverse=True)[:12]
            size = max(step / n for step, n in zip(steps, run.sizes))
            for _ in range(2 * len(run.sizes)):
                a, b = run.random.sample(top, 2) if len(top) > 1 else (at, at)
                span = max(abs(x - y) / n for x, y, n in zip(a, b, run.sizes))
                if span:
                    tries.append([(x - y) * size / span for x, y in zip(a, b)])
        for index, step in enumerate(tries):
            design = moved(step)
            if design == at or not (new := run(design)) > score:
                continue
            at, score = design, new
            while momentum:
                step = [2 * s for s in step]
                design = moved(step)
                if design == at or not (new := run(design)) > score:
                    break
                at, score = design, new
            if index < len(moves):
                moves.insert(0, moves.pop(index))
            break
        else:
            if all(step <= last for step in steps):
                return
            steps = [max(1, step / 2) for step in steps]


def apart(run, a, b, gap=0.12):
    return max(abs(x - y) / n for x, y, n in zip(a, b, run.sizes)) >= gap


def evolution(strategy):
    return lambda run: evolve(run, inf, strategy)


def evolve_then_polish(strategy, random_steps=False):
    """Half the designs by evolution, then polish the best one."""

    def method(run):
        evolve(run, int(run.designs * 0.5), strategy)
        while True:
            before = len(run.seen)
            polish(run, run.best)
            if random_steps:
                wander(run, run.best)
            if len(run.seen) == before:
                evolve(run, run.designs, strategy)

    return method


def several(share=0.4, elite=False, momentum=True):
    """Evolution, then a climb from each good region in turn, and from the best design after each."""

    def method(run):
        evolve(run, int(run.designs * share), "tobest")
        done = []
        while True:
            before = len(run.seen)
            regions = []
            for design in sorted(run.seen, key=run.seen.get, reverse=True):
                if all(apart(run, design, other) for other in regions):
                    regions.append(design)
                    if len(regions) == 12:
                        break
            fresh = [d for d in regions if all(apart(run, d, other) for other in done)]
            if fresh:
                done.append(fresh[0])
                climb(run, fresh[0], 8, 1 if len(done) == 1 else 4, elite, momentum)
            climb(run, run.best, 16, 1, elite, momentum)
            if len(run.seen) == before:
                evolve(run, run.designs, "tobest")

    return method


METHODS = {
    "de-rand-8": evolution("rand"),
    "de-best-8": evolution("best"),
    "de-tobest-8": evolution("tobest"),
    "tobest+pattern": evolve_then_polish("tobest"),
    "rand+pattern": evolve_then_polish("rand"),
    "tobest+pattern+random": evolve_then_polish("tobest", random_steps=True),
    "several": several(),
    "several-nomom": several(momentum=False),
    "several-elite": several(elite=True),
    "several-20": several(share=0.2),
    "several-60": several(share=0.6),
    "several-elite-20": several(share=0.2, elite=True),
}


def search(problem, method, designs, seed):
    run = Run(problem, designs, seed)
    try:
        METHODS[method](run)
    except Spent:
        pass
    return run


def run_methods(name, designs, seeds, methods):
    """The rows of design_search_prototype.csv for one problem."""
    problem = Problem(name)
    for method in methods:
        for count in designs:
            for seed in range(1, seeds + 1):
                run = search(problem, method, count, seed)
                rank, score = run.seen[run.best]
                values = " ".join(f"{value:.10g}" for value in problem.values(run.best))
                yield name, method, count, seed, OUTCOMES[rank], score, values, len(run.seen)


def report():
    """The worst and the median shortfall of each method over its seeds, from the best design of all rows."""
    with RESULTS.open(encoding="utf-8", newline="") as source:
        rows = list(csv.DictReader(source))
    best, found = {}, defaultdict(list)
    for row in rows:
        result = OUTCOMES.index(row["outcome"]), float(row["score"])
        found[int(row["designs"]), row["method"], row["problem"]].append(result)
        if row["problem"] not in best or result > best[row["problem"]][0]:
            best[row["problem"]] = result, row["values"]
    print("Best design known:")
    for name, ((rank, score), values) in best.items():
        print(f"  {name:8s} {OUTCOMES[rank]} {score:.10g} at {values}")
    print("\nShortfall in %, the worst seed and (the median)")
    print(f"{'designs':>7s} {'method':22s}" + "".join(f"{name:>16s}" for name in best))
    for count, method in sorted({key[:2] for key in found}):
        cells = []
        for name, ((rank, score), _) in best.items():
            gaps = [
                100 * (score - s) / abs(score) if r == rank else inf
                for r, s in found.get((count, method, name), ())
            ]
            cells.append(f"{max(gaps):.2f} ({median(gaps):.2f})" if gaps else "-")
        print(f"{count:7d} {method:22s}" + "".join(f"{cell:>16s}" for cell in cells))


def boxes(count=150):
    """What becomes of random designs in each box."""
    for name in PROBLEMS:
        problem, chance, start = Problem(name), random.Random(5), time.perf_counter()
        outcomes = Counter(
            OUTCOMES[problem.evaluate(tuple(int(chance.random() * n) for n in problem.sizes))[0]]
            for _ in range(count)
        )
        spent = 1000 * (time.perf_counter() - start) / count
        shares = ", ".join(f"{outcomes[key]} {key}" for key in reversed(OUTCOMES))
        print(f"{name:8s} {shares}, {spent:.0f} ms each", flush=True)


def refusals(count=60):
    """Each kind of refusal, its numbers masked to group them, with one example."""
    kinds, example = Counter(), {}
    for name in PROBLEMS:
        problem, chance = Problem(name), random.Random(11)
        policy = "chain" if problem.speed else problem.objective
        for _ in range(count):
            at = tuple(int(chance.random() * n) for n in problem.sizes)
            case, allowed = problem.case(at)
            if not allowed:
                kinds["mass rule"] += 1
                continue
            design = design_sweep._evaluate(
                problem.values(at),
                case,
                "endurance" if policy == "mass" else policy,
                problem.speed,
                problem.limits,
                problem.drive,
            )
            if design.chain is None:
                kind = re.sub(r"\d[\d,.]*\d|\d", "#", design.refusal)
                kinds[kind] += 1
                example.setdefault(kind, design.refusal)
    for kind, number in kinds.most_common():
        print(f"{number:4d}  {example.get(kind, kind)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("boxes", "refusals", "report"):
        commands.add_parser(name)
    command = commands.add_parser("run")
    command.add_argument("problem", choices=PROBLEMS)
    command.add_argument("designs", help="numbers of designs to try, separated by commas")
    command.add_argument("seeds", type=int, help="the number of seeds, from 1")
    command.add_argument("methods", nargs="?", help="separated by commas (default: all)")
    command.add_argument("--print", action="store_true", help="print the rows, do not save them")
    options = parser.parse_args()
    if options.command != "run":
        {"boxes": boxes, "refusals": refusals, "report": report}[options.command]()
        return
    rows = run_methods(
        options.problem,
        [int(text) for text in options.designs.split(",")],
        options.seeds,
        options.methods.split(",") if options.methods else METHODS,
    )
    if options.print:
        for row in rows:
            print(*row, sep=",", flush=True)
        return
    rows = list(rows)
    new = not RESULTS.exists()
    with RESULTS.open("a", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        if new:
            writer.writerow(COLUMNS)
        writer.writerows(rows)


if __name__ == "__main__":
    main()
