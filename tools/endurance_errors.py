"""Measure how far the steps of the Electric endurance chain miss data that were withheld from them.

    python -m tools.endurance_errors

The uncertainty bands of the chain need these errors (docs/handover-endurance-bands.md). The script changes nothing
and reads only files of this repository, from its root.
"""

from dataclasses import replace
from math import sqrt
from pathlib import Path

import numpy as np

from aerostudio import aero_lab, cell_loads, cell_profile, endurance, polar_import

ROOT = Path(__file__).resolve().parents[1]
APC_RUNS = (
    "apce_12x8_0623od_3997.txt",
    "apce_12x8_0625od_4991.txt",
    "apce_12x8_0627od_5964.txt",
)
FLOW5 = ("060k", "100k", "200k", "300k", "459k")
DENSITY = 1.225  # kg/m3; it cancels in every error below


def scores(errors):
    errors = np.array(errors)
    return (
        f"n {len(errors):2d}, RMS {100 * sqrt(np.mean(errors**2)):5.2f} %, "
        f"mean {100 * np.mean(errors):+6.2f} %, largest {100 * max(abs(errors)):5.2f} %"
    )


def section_drag():
    """Each interior E387 run against the curve through the other four, as the chain interpolates it."""
    runs = aero_lab.tunnel_runs()
    for i, run in enumerate(runs[1:-1], 1):
        curve, _ = aero_lab.polar_curve(run.reynolds, (*runs[:i], *runs[i + 1 :]))
        lo, hi = curve[0].alpha_deg, curve[-1].alpha_deg
        angle = [
            aero_lab.section_point(curve, p.alpha_deg).cd / p.cd - 1
            for p in run.points
            if lo <= p.alpha_deg <= hi
        ]
        lift = [
            found.cd / p.cd - 1 for p in run.points if (found := aero_lab.lift_point(curve, p.cl))
        ]
        yield f"Re {run.reynolds:7,d} at equal lift:  {scores(lift)}"
        yield f"Re {run.reynolds:7,d} at equal angle: {scores(angle)}"


def computed_polars():
    """flow5's E387 polars against the tunnel's drag at equal lift."""
    for run, name in zip(aero_lab.tunnel_runs(), FLOW5):
        polar = polar_import.load_polar(
            ROOT / "examples" / "design-tools" / f"e387-flow5-re{name}.txt"
        )
        curve = tuple(aero_lab.PolarPoint(p.alpha_deg, p.cl, p.cd) for p in polar.points)
        errors = [
            found.cd / p.cd - 1 for p in run.points if (found := aero_lab.lift_point(curve, p.cl))
        ]
        yield f"Re {run.reynolds:7,d}: {scores(errors)}"


def power_errors(propeller, rows, rpm, diameter_m):
    """Shaft power at the measured thrust and airspeed, against the measured power; refused rows are counted."""
    n, errors, refused = rpm / 60, [], 0
    for j, ct, cp in rows:
        thrust, power = (
            DENSITY * n**2 * diameter_m**4 * ct,
            DENSITY * n**3 * diameter_m**5 * cp,
        )
        try:
            point = endurance.propeller_point(
                propeller, thrust, j * n * diameter_m, diameter_m, DENSITY
            )
            errors.append(point.shaft_power_w / power - 1)
        except ValueError:
            refused += 1
    return errors, refused


def propeller_power():
    """The two-speed APC model against whole sweeps at other speeds, then against rows withheld in one sweep."""
    apc = endurance.apc_reference_propeller()
    lo, hi = apc.advance_ratio_range
    for name in APC_RUNS:
        path = ROOT / "validation-source-intake" / "uiuc-apc-12in" / name
        table = endurance.read_uiuc_propeller(path.read_bytes(), name)
        rows = zip(table.advance_ratio, table.thrust_coefficient, table.power_coefficient)
        rpm = int(path.stem.split("_")[-1])
        errors, refused = power_errors(
            apc, [row for row in rows if lo <= row[0] <= hi], rpm, apc.diameter_m
        )
        yield f"sweep at {rpm} rpm:         {scores(errors)}; {refused} refused"
    for rpm, table in zip(apc.speed_range_rpm, (apc.low, apc.high)):
        rows = list(zip(table.advance_ratio, table.thrust_coefficient, table.power_coefficient))
        errors, refused = [], 0
        for i in range(1, len(rows) - 1):
            j, ct, cp = zip(*(rows[:i] + rows[i + 1 :]))
            rest = replace(table, advance_ratio=j, thrust_coefficient=ct, power_coefficient=cp)
            found, missed = power_errors(rest, [rows[i]], rpm, apc.diameter_m)
            errors, refused = errors + found, refused + missed
        yield f"one row out at {rpm} rpm:   {scores(errors)}; {refused} refused"


def propeller_draws():
    """What the 4,991 rpm coefficient errors do to the default design when they are drawn as offsets."""
    apc = endurance.apc_reference_propeller()
    case = endurance.EnduranceCase(propeller=apc, propeller_diameter_m=apc.diameter_m)
    today = endurance.chain(case, 15.0)
    yield "default design at 15 m/s: " + ", ".join(
        f"{name} {today.value(name)!r}" for name in ("Pack power", "Endurance", "Range")
    )

    def shifted(table, thrust, power):
        return replace(
            table,
            thrust_coefficient=tuple(x + thrust for x in table.thrust_coefficient),
            power_coefficient=tuple(x + power for x in table.power_coefficient),
        )

    for label, thrust, power in (
        ("both together", 0.004836, 0.002301),
        ("C_T alone", 0.004836, 0.0),
        ("C_P alone", 0.0, 0.002301),
    ):
        changes = []
        for sign in (-1, 1):
            moved = [shifted(t, sign * thrust, sign * power) for t in (apc.low, apc.high)]
            other = endurance.chain(
                replace(case, propeller=replace(apc, low=moved[0], high=moved[1])), 15.0
            )
            changes.append(100 * (other.value("Shaft power") / today.value("Shaft power") - 1))
        yield f"{label:13s} moved by -1 and +1 RMS error: shaft power {changes[0]:+.1f} % and {changes[1]:+.1f} %"


def battery():
    """The charge at each withheld random-load discharge, and fitted cells against a withheld recording."""
    for cell in cell_loads.load_runs():
        errors = [c.charge_error_ah / c.run.charge_ah[-1] for c in cell_loads.checks(cell)]
        yield f"NASA {cell}, charge:          {scores(errors)}"
    for check in cell_profile.dmegc_checks():
        yield f"fitted cell {check.cell}: {check.text}"


if __name__ == "__main__":
    for step in (
        section_drag,
        computed_polars,
        propeller_power,
        propeller_draws,
        battery,
    ):
        print(step.__doc__)
        for line in step():
            print("   ", line)
