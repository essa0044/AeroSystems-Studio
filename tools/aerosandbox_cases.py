"""Run with the separate AeroSandbox interpreter via tools.aerosandbox_benchmark.

No Studio imports. The two existing benchmarks read the same CSVs as the other
tools. The new propulsion comparison shares only the selected input windows.
"""

import csv
import json
import platform
import sys
from bisect import bisect_left
from importlib.metadata import version
from itertools import groupby
from math import pi
from pathlib import Path

import aerosandbox as asb
import numpy as np
from aerosandbox.library.propulsion_electric import motor_electric_performance

DATA = Path(__file__).resolve().parents[1] / "aerostudio/data/measured_flights"


def rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def linear(x, y):
    return asb.InterpolatedModel(np.array(x), np.array(y), method="linear")


def cyclone_drive():
    """Power at the right ESC. Every airspeed has its own set of measured rpm."""
    curves = {}
    for speed, strip in groupby(
        rows("cyclone_tunnel.csv"), key=lambda row: float(row["airspeed_m_s"])
    ):
        rpm, power = zip(*[(float(r["rpm"]), float(r["esc_input_w"])) for r in strip])
        curves[speed] = rpm[0], rpm[-1], linear(rpm, power)
    speeds = sorted(curves)
    result = {}
    for row in rows("cyclone_flight.csv"):
        key, speed, rpm = row["start_s"], float(row["airspeed_m_s"]), float(row["rpm"])
        if speed < speeds[0] or speed > speeds[-1]:
            result[key] = "airspeed"
            continue
        i = bisect_left(speeds, speed)
        bracket = [speed] if speed in curves else speeds[i - 1 : i + 1]
        powers = []
        for v in bracket:
            low, high, curve = curves[v]
            if not low <= rpm <= high:
                result[key] = "rpm"
                break
            powers.append(float(curve(rpm).item()))
        else:
            result[key] = (
                powers[0] if len(bracket) == 1 else float(linear(bracket, powers)(speed).item())
            )
    return result


def voltage():
    """One free resistance. Demeaning removes the intercept of each training manoeuvre."""
    training_i, training_v = [], []
    withheld = {}
    for name, group in groupby(rows("x8-2023-voltage.csv"), key=lambda row: row["clip"]):
        clip = list(group)
        current, volts = np.array([(float(r["current_a"]), float(r["voltage_v"])) for r in clip]).T
        if clip[0]["split"] == "training":
            training_i.extend(current - current.mean())
            training_v.extend(volts - volts.mean())
        else:
            # At 40 Hz, only these first 40 readings supply the voltage reference.
            withheld[name] = current, volts[:40].mean()
    fit = asb.FittedModel(
        model=lambda amps, p: -p["R"] * amps,
        x_data=np.array(training_i),
        y_data=np.array(training_v),
        parameter_guesses={"R": 0.01},
        residual_norm_type="L2",
        verbose=False,
    )
    result = {}
    for name, (current, initial_v) in withheld.items():
        prediction = initial_v + fit(current - current[:40].mean())
        for n, v in enumerate(prediction, 1):
            result[f"{name}:{n}"] = "reference" if n <= 40 else float(v)
    return float(fit.parameters["R"]), result


def propulsion(windows, drive, shared_density=None):
    """NTNU 2024 X8. The wind-tunnel power coefficient sets the shaft torque."""
    ratio, cp = np.loadtxt(DATA / "ntnu-cam-14x8.txt", skiprows=1, usecols=(0, 2), unpack=True)
    power = linear(ratio, cp)
    diameter = drive["diameter_m"]
    result = {}
    for w in windows:
        key = str(w["start_s"])
        n = w["speed_rpm"] / 60
        j = w["airspeed_m_s"] / (n * diameter)
        if not ratio[0] <= j <= ratio[-1]:
            result[key] = "advance ratio"
            continue
        rho = (
            asb.Atmosphere(altitude=w["altitude_m"], method="isa").density()
            if shared_density is None
            else shared_density[key]
        )
        torque = rho * n**2 * diameter**5 * power(j).item() / (2 * pi)
        motor = motor_electric_performance(
            torque=torque,
            rpm=w["speed_rpm"],
            kv=drive["kv_rpm_per_v"],
            resistance=drive["resistance_ohm"],
            no_load_current=drive["no_load_current_a"],
        )
        if motor["voltage"] > w["voltage_v"]:
            result[key] = "voltage"
        else:
            result[key] = float(motor["electrical power"] / drive["controller_efficiency"])
    return result


if __name__ == "__main__":
    inputs = json.load(sys.stdin)
    resistance, volts = voltage()
    windows, drive = inputs["windows"], inputs["drive"]
    # Hold the selected observations fixed. Vary only the source of air density or the
    # assumed no-load current, as in the X8 sensitivity check in docs/flight-power.md.
    current = drive["no_load_current_a"]
    controls = {
        "shared_density": propulsion(windows, drive, inputs["density_kg_m3"]),
        "current_minus_0.5_a": propulsion(windows, dict(drive, no_load_current_a=current - 0.5)),
        "current_plus_0.5_a": propulsion(windows, dict(drive, no_load_current_a=current + 0.5)),
    }
    json.dump(
        {
            "versions": {
                "python": platform.python_version(),
                **{p: version(p) for p in ("aerosandbox", "numpy", "casadi", "scipy")},
            },
            "resistance_ohm": resistance,
            "controls_w": controls,
            "points": {
                "cyclone-drive": cyclone_drive(),
                "x8-voltage": volts,
                "x8-propulsion": propulsion(inputs["windows"], inputs["drive"]),
            },
        },
        sys.stdout,
        allow_nan=False,
    )
