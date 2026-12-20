"""The numbers behind docs/handover-whole-flight-energy.md. Not part of Studio: leave it out of main.

Run it from the repository's root: python tools/whole_flight_limits.py
"""

import sys
from dataclasses import replace
from math import hypot, inf, sqrt
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aerostudio import endurance, flight_power, mission_energy  # noqa: E402
from aerostudio.survey_mission import fly_mission  # noqa: E402
from tests.test_mission_energy import EXAMPLE, desktop_design, fitted_profile  # noqa: E402

G = 9.80665  # m/s²


def drag_n(design, speed):
    area = design.parasite_drag_area_m2
    return endurance.drag(
        design.wing, speed, area, design.section_polar, design.aircraft_polar
    ).total_drag_n


def power_w(design, speed, climb, voltage=inf):
    """flight_power's steady climb, without its voltage limit unless a voltage is given."""
    return flight_power.battery_power_w(
        design, speed, design.wing.altitude_m, climb, voltage, design.parasite_drag_area_m2
    )


def limit(design, speed, climb):
    """What refuses this climb: the propeller data, the cells or the motor's voltage. Empty when it works."""
    profile = design.cell_profile
    cutoff_v = design.series_cells * (profile.cutoff_v if profile else endurance.CUTOFF_V)
    for name, check in (
        ("propeller data", lambda: power_w(design, speed, climb)),
        ("cells", lambda: mission_energy.discharge(design, power_w(design, speed, climb))),
        ("motor voltage", lambda: power_w(design, speed, climb, cutoff_v)),
    ):
        try:
            check()
        except endurance.Refused:
            return name
    return ""


def highest_climb(design, speed):
    """The highest climb rate that works, in steps of 0.1 m/s, and what stops the next step."""
    endurance.chain(design, speed)  # level flight has to work first
    for tenths in range(1, int(5 * speed) + 1):
        if stop := limit(design, speed, tenths / 10):
            return f"{(tenths - 1) / 10:.1f} m/s, then the {stop}"
    return "half the airspeed"


def usable_in_order(design, climb_w, climb_s, level_w):
    """(energy in Wh, time in s) to the cutoff when the climb comes first, in steps of 0.25 s."""
    curve, resistance = endurance.reference_cell_curve(), endurance.CELL_RESISTANCE_OHM
    cells = design.series_cells * design.parallel_cells
    charge_ah = energy_j = time_s = 0.0
    while charge_ah < curve.charge_ah[-1]:
        watts = climb_w if time_s < climb_s else level_w
        open_v = (
            np.interp(charge_ah, curve.charge_ah, curve.voltage_v) + curve.current_a * resistance
        )
        cell_v = (open_v + sqrt(open_v**2 - 4 * watts / cells * resistance)) / 2
        if cell_v <= endurance.CUTOFF_V:
            break
        charge_ah += watts / cells / cell_v * 0.25 / 3600
        energy_j += watts * 0.25
        time_s += 0.25
    return energy_j / 3600, time_s


base = desktop_design()
generic = endurance.EnduranceCase(parallel_cells=6)

print("Default design at 15 m/s")
level_w = endurance.chain(base, 15.0).value("Pack power")
print(f"  relation without climb equals the chain: {power_w(base, 15.0, 0.0) == level_w}")
for climb in (0.0, 0.5, 1.0, 1.5):
    thrust = drag_n(base, 15.0) + base.wing.mass_kg * G * climb / 15.0
    watts = power_w(base, 15.0, climb)
    amps = mission_energy.discharge(base, watts).cell_current_a.max()
    share = thrust * 15.0 / watts
    print(f"  {climb} m/s: {thrust:.2f} N, {watts:.1f} W, efficiency {share:.3f}, {amps:.2f} A")

print("Highest climb rate by airspeed, default design")
for speed in (15.0, 16.0, 17.0, 18.0, 19.0, 20.0, 20.4):
    print(f"  {speed} m/s: {highest_climb(base, speed)}")

print("Highest climb rate at 15 m/s, other designs")
for name, design in (
    ("6 cells in parallel", replace(base, parallel_cells=6)),
    ("generic propeller, 6 in parallel", generic),
    ("fitted cells", replace(base, cell_profile=fitted_profile())),
    ("3 in series, 8 in parallel", replace(base, series_cells=3, parallel_cells=8)),
    *(
        (
            f"{kv} rpm/V, 6 in parallel",
            replace(base, motor_kv_rpm_per_v=float(kv), parallel_cells=6),
        )
        for kv in (520, 480, 450, 430, 400)
    ),
):
    print(f"  {name}: {highest_climb(design, 15.0)}")

print("Descent at 15 m/s")
print(f"  glide: {drag_n(base, 15.0) * 15.0 / (base.wing.mass_kg * G):.3f} m/s")
for name, design, sinks in (("default", base, (0.5, 1.0)), ("generic", generic, (0.8, 0.9, 1.0))):
    for sink in sinks:
        try:
            print(f"  {name}, {sink} m/s: {power_w(design, 15.0, -sink):.1f} W")
        except endurance.Refused as reason:
            print(f"  {name}, {sink} m/s: refused. {str(reason)[:75]}")
try:
    mission_energy.discharge(base, 0.0)
    print("  discharge() accepts 0 W")
except (ValueError, ZeroDivisionError) as reason:
    print(f"  discharge() at 0 W: {type(reason).__name__}: {reason}")

print("The guide's example")
result, height = fly_mission(EXAMPLE), EXAMPLE.height_above_ground_m
first, last = result.paths[0].points[0], result.paths[-1].points[-1]
print(
    f"  corner to first line {hypot(*first[:2]):.0f} m, last line to corner {hypot(*last[:2]):.0f} m"
)
climb_s, climb_w = height / 1.5, power_w(base, 15.0, 1.5)
work_j = base.wing.mass_kg * G * height + drag_n(base, 15.0) * 15.0 * climb_s
share = (drag_n(base, 15.0) + base.wing.mass_kg * G * 1.5 / 15.0) * 15.0 / climb_w
print(
    f"  climb of {height:.0f} m at 1.5 m/s: {climb_s:.1f} s, {sqrt(15**2 - 1.5**2) * climb_s:.0f} m"
)
print(f"  {climb_w * climb_s / 3600:.2f} Wh; by hand {work_j / share / 3600:.2f} Wh")

print("Usable energy: the climb first, then level, against one discharge at the mean power")
for seconds in (0.0, climb_s, 600.0):
    energy_wh, time_s = usable_in_order(base, climb_w, seconds, level_w)
    once = mission_energy.discharge(base, energy_wh * 3600 / time_s).pack_energy_wh
    print(
        f"  climb of {seconds:.0f} s: {energy_wh:.2f} Wh, {once:.2f} Wh ({once / energy_wh - 1:+.2%})"
    )

print("Motor voltage with 2 cells in series and 8 in parallel at 15 m/s")
for kv in (500, 700, 800, 900):
    design = replace(base, series_cells=2, parallel_cells=8, motor_kv_rpm_per_v=float(kv))
    try:
        print(f"  {kv} rpm/V works: {endurance.chain(design, 15.0).value('Pack power'):.1f} W")
    except endurance.Refused as reason:
        print(f"  {kv} rpm/V: {reason}")
