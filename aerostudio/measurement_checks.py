"""Independent measurement checks. See docs/measurement-checks.md for the protocols."""

import csv
from dataclasses import dataclass
from itertools import groupby
from math import fsum, isfinite, sqrt
from pathlib import Path
from statistics import fmean

from . import endurance

DATA = Path(__file__).with_name("data") / "measured_flights"
CAM = {
    3990: "ancf_11x10_0840od_3990.txt",
    4039: "ancf_11x10_0841od_4039.txt",
    4987: "ancf_11x10_0842od_4987.txt",
    5019: "ancf_11x10_0843od_5019.txt",
    5980: "ancf_11x10_0844od_5980.txt",
    6040: "ancf_11x10_0845od_6040.txt",
}
BRACKETS = {4987: (3990, 5980), 5019: (4039, 6040)}
SAMPLES_PER_SECOND = 40


def _rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as stream:
        return list(csv.DictReader(stream))


def _rms(values):
    return sqrt(fmean(x * x for x in values))


@dataclass(frozen=True)
class Discharge:
    battery: int
    block: int
    duration_s: float
    energy_wh: float


def repeat(discharges):
    """Same specimen, same protocol. Predict the last block without using it in the mean."""
    known = sorted(discharges, key=lambda d: d.block)
    if [d.block for d in known] != [2, 3, 4] or len({d.battery for d in known}) != 1:
        raise ValueError("Expected blocks 2 to 4 of one MIT battery.")
    a, b, test = known
    return {
        "repeat_time_error_s": (a.duration_s + b.duration_s) / 2 - test.duration_s,
        "repeat_energy_error_wh": (a.energy_wh + b.energy_wh) / 2 - test.energy_wh,
    }


def battery_repeat(battery):
    return repeat(
        Discharge(battery, int(r["block"]), float(r["duration_s"]), float(r["logged_wh"]))
        for r in _rows("mit-controls.csv")
        if int(r["battery"]) == battery
    )


@dataclass(frozen=True)
class Clip:
    name: str
    split: str
    current_a: tuple[float, ...]
    voltage_v: tuple[float, ...]


def x8_clips():
    rows = _rows("x8-2023-voltage.csv")
    clips = []
    for name, group in groupby(rows, lambda r: r["clip"]):
        samples = list(group)
        split = samples[0]["split"]
        if split not in ("training", "validation") or any(
            row["split"] != split or float(row["time_s"]) != i / SAMPLES_PER_SECOND
            for i, row in enumerate(samples)
        ):
            raise ValueError("Unexpected X8 time axis or split.")
        clips.append(
            Clip(
                name,
                split,
                tuple(float(r["current_a"]) for r in samples),
                tuple(float(r["voltage_v"]) for r in samples),
            )
        )
    if len({c.name for c in clips}) != len(clips):
        raise ValueError("Duplicate X8 manoeuvre.")
    return tuple(clips)


def resistance(clips):
    """Fit V = intercept per training manoeuvre minus R times measured current."""
    cross, spread = [], []
    for clip in clips:
        if clip.split != "training":
            continue
        i0, v0 = fmean(clip.current_a), fmean(clip.voltage_v)
        for i, v in zip(clip.current_a, clip.voltage_v, strict=True):
            cross.append((i - i0) * (v - v0))
            spread.append((i - i0) ** 2)
    if not fsum(spread) > 0:
        raise ValueError("Training data have no current variation.")
    return -fsum(cross) / fsum(spread)


def voltage_errors(clip, ohms):
    """Reference only the first second, score all remaining resampled telemetry."""
    n = SAMPLES_PER_SECOND
    if clip.split != "validation" or len(clip.current_a) <= n or not isfinite(ohms):
        raise ValueError("Need a validation clip longer than one second and a finite fit.")
    i0, v0 = fmean(clip.current_a[:n]), fmean(clip.voltage_v[:n])
    errors = [
        v0 - ohms * (i - i0) - v
        for i, v in zip(clip.current_a[n:], clip.voltage_v[n:], strict=True)
    ]
    return {
        "x8_voltage_rmse_mv": 1000 * _rms(errors),
        "x8_constant_rmse_mv": 1000 * _rms(v0 - v for v in clip.voltage_v[n:]),
    }


def x8_voltage(clip):
    clips = x8_clips()
    for c in clips:
        if c.name == clip:
            return voltage_errors(c, resistance(clips))
    raise ValueError("Unknown NTNU manoeuvre.")


def solar_night(night):
    """Compare simultaneous electrical channels at night, without fitting a correction."""
    rows = [r for r in _rows("atlantiksolar-monitors.csv") if int(r["night"]) == night]
    if len(rows) != 51 or any(int(r["samples"]) <= 0 for r in rows):
        raise ValueError("Expected one complete 8.5 hour night.")
    differences = [fsum(float(r[f"pack{k}_w"]) for k in range(3)) - float(r["bus_w"]) for r in rows]
    return {"solar_bias_w": fmean(differences), "solar_rmse_w": _rms(differences)}


def _cam(rpm):
    name = CAM[rpm]
    raw = (DATA / name).read_bytes()
    if rpm == 4039:
        # The source repeats the identical last line. Keep the original file intact.
        lines = raw.splitlines()
        while len(lines) > 2 and lines[-1] == lines[-2]:
            lines.pop()
        raw = b"\n".join(lines)
    return endurance.read_uiuc_propeller(raw, name)


def cam_errors(rpm):
    """Hold out one complete CAM run. Never interpolate outside either adjacent J range."""
    if rpm not in BRACKETS:
        raise ValueError("Choose the 4987 or 5019 rpm run.")
    lo, hi = BRACKETS[rpm]
    a, b, test = _cam(lo), _cam(hi), _cam(rpm)
    weight = (rpm - lo) / (hi - lo)
    low = max(a.advance_ratio_range[0], b.advance_ratio_range[0])
    high = min(a.advance_ratio_range[1], b.advance_ratio_range[1])
    rows = []
    for j, ct, cp in zip(
        test.advance_ratio, test.thrust_coefficient, test.power_coefficient, strict=True
    ):
        if low <= j <= high:
            values = tuple(
                x + weight * (y - x) - obs
                for x, y, obs in zip(a.coefficients(j), b.coefficients(j), (ct, cp), strict=True)
            )
            rows.append((j, *values))
    if not rows:
        raise ValueError("No matching advance ratios in both reference runs.")
    return rows


def cam_sweep(rpm):
    rows = cam_errors(rpm)
    return {
        "propeller_ct_rmse": _rms(r[1] for r in rows),
        "propeller_cp_rmse": _rms(r[2] for r in rows),
    }


def southampton_pairs(flight):
    """Match separate recordings to the mean channel-2 power of Flight 21 in each bin."""
    if flight not in (421, 121):
        raise ValueError("Flight 21 is the reference. Choose Flight 421 or 121.")
    bins = {}
    target = []
    for row in _rows("southampton-drive.csv"):
        key = (int(float(row["ias_m_s"]) // 2), int(float(row["rpm"]) // 500))
        watts = float(row["channel2_w"])
        if int(row["flight"]) == 21:
            bins.setdefault(key, []).append(watts)
        elif int(row["flight"]) == flight:
            target.append((key, watts))
    return [(fmean(bins[key]), watts) for key, watts in target if len(bins.get(key, ())) >= 5]


def southampton_drive(flight):
    differences = [predicted - measured for predicted, measured in southampton_pairs(flight)]
    if not differences:
        raise ValueError("No matching Flight 21 bins.")
    return {"channel_bias_w": fmean(differences), "channel_rmse_w": _rms(differences)}


def main():
    for flight in (421, 121):
        result = southampton_drive(flight)
        print(
            f"Southampton {flight} channel 2, {len(southampton_pairs(flight))} matches, "
            f"bias {result['channel_bias_w']:+.3f} W, RMSE {result['channel_rmse_w']:.3f} W"
        )
    for battery in (13, 21, 22):
        result = battery_repeat(battery)
        print(
            f"MIT battery {battery} block 4, predicted minus logged "
            f"{result['repeat_time_error_s']:+.1f} s, {result['repeat_energy_error_wh']:+.5f} Wh"
        )
    clips = x8_clips()
    r = resistance(clips)
    print(f"NTNU X8 apparent resistance from training clips {r * 1000:.3f} milliohm")
    for clip in clips:
        if clip.split == "validation":
            result = voltage_errors(clip, r)
            print(
                f"  {clip.name} RMSE {result['x8_voltage_rmse_mv']:.2f} mV, "
                f"constant baseline {result['x8_constant_rmse_mv']:.2f} mV"
            )
    for night in (1, 2, 3):
        result = solar_night(night)
        print(
            f"ETH night {night} packs minus bus {result['solar_bias_w']:+.3f} W, "
            f"RMS difference {result['solar_rmse_w']:.3f} W"
        )
    for rpm in BRACKETS:
        result = cam_sweep(rpm)
        print(
            f"UIUC CAM {rpm} rpm, {len(cam_errors(rpm))}/{len(_cam(rpm).advance_ratio)} supported, "
            f"RMSE CT {result['propeller_ct_rmse']:.6f}, CP {result['propeller_cp_rmse']:.6f}"
        )


if __name__ == "__main__":
    main()
