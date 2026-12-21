"""Record or rescore the external AeroSandbox checks for roadmap 8.6.

python -m tools.aerosandbox_benchmark
python -m tools.aerosandbox_benchmark --python PATH_TO_SEPARATE_PYTHON [--record]
"""

import argparse
import hashlib
import json
import platform
import subprocess
from dataclasses import asdict
from math import isfinite
from pathlib import Path
from statistics import fmean, median
from time import perf_counter

from aerostudio import __version__, aero_lab, datasets, flight_power, measured_flights
from tools import benchmarks as b

ADAPTER = Path(__file__).with_name("aerosandbox_cases.py")
RECORD = b.ROOT / "benchmarks/results/aerosandbox.json"
PROPULSION = "x8-propulsion"


def inputs():
    """Verify every source and share a single selection of windows, with no target powers."""
    files = [f for case in b.CASES.values() for f in b.inputs(case)]
    for f in datasets.entry("skywalker-x8-flight")["files"]:
        if b.sha256(b.ROOT / f["path"]) != f["sha256"]:
            raise ValueError(f"{f['path']} differs from its registered SHA-256.")
        files.append({"dataset": "skywalker-x8-flight", "path": f["path"], "sha256": f["sha256"]})
    x8 = measured_flights.flight("skywalker-x8")
    fields = ("start_s", "airspeed_m_s", "altitude_m", "voltage_v", "speed_rpm")
    windows = flight_power.steady_windows(x8.log, x8.settings)
    case = x8.case
    if (
        case.motors != 1
        or x8.settings.avionics_power_w
        or any(w.speed_rpm is None for w in windows)
    ):
        raise ValueError("This benchmark requires one measured shaft speed and no auxiliary power.")
    return {
        "files": files,
        # The primary run uses AeroSandbox's own ISA. Supply a separate control at common density.
        "density_kg_m3": {
            str(w.start_s): round(aero_lab.atmosphere(w.altitude_m).density_kg_m3, 12)
            for w in windows
        },
        "drive": {
            "diameter_m": case.propeller_diameter_m,
            "kv_rpm_per_v": case.motor_kv_rpm_per_v,
            "no_load_current_a": case.motor_no_load_current_a,
            "resistance_ohm": case.motor_resistance_ohm,
            "controller_efficiency": case.controller_efficiency,
        },
        # Suppress platform differences well below the precision of the measured channels.
        "windows": [{k: round(getattr(w, k), 9) for k in fields} for w in windows],
    }


def digest(data):
    raw = json.dumps(data, sort_keys=True, allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def studio_power():
    x8 = measured_flights.flight("skywalker-x8")
    points = []
    for w in flight_power.steady_windows(x8.log, x8.settings):
        watts, _ = flight_power.power_from_speed(
            x8.case, w.airspeed_m_s, w.altitude_m, w.voltage_v, w.speed_rpm
        )
        points.append(b.Point(str(w.start_s), w.power_w, watts))
    return points


def compare(data, record):
    """Refuse different inputs, missing samples, changed support and invalid values."""
    if record["adapter_sha256"] != b.sha256(ADAPTER):
        raise ValueError("The AeroSandbox adapter changed. Repeat the external check.")
    if (
        record["inputs_sha256"] != digest(data)
        or record["files"] != data["files"]
        or record["drive"] != data["drive"]
    ):
        raise ValueError("The benchmark inputs changed. Repeat the external check.")
    studio = {k: b.studio(case).points for k, case in b.CASES.items()}
    studio[PROPULSION] = studio_power()
    if record["points"].keys() != studio.keys():
        raise ValueError("The set of cases changed.")
    results = {}
    for name, points in studio.items():
        raw = record["points"][name]
        if set(raw) != {p.key for p in points} or len(raw) != len(points):
            raise ValueError(f"{name} has missing or extra samples.")
        other = []
        for p in points:
            value = raw[p.key]
            if isinstance(value, str):
                if not value:
                    raise ValueError(f"{name} has an empty rejection reason.")
                other.append(b.Point(p.key, p.measured, None, value))
            elif type(value) in (float, int) and isfinite(value):
                other.append(b.Point(p.key, p.measured, value))
            else:
                raise ValueError(f"{name} sample {p.key} needs a finite prediction or reason.")
        largest, different = b.agreement(other, points)
        if different:
            raise ValueError(f"{name} differs in support at {different[0]}.")
        results[name] = b.score(points), b.score(other), largest
    return results


def controls(record):
    """Check all three one-variable controls over the very same X8 windows."""
    original = {p.key: p.predicted for p in studio_power()}
    independent = record["points"][PROPULSION]
    tests = record["controls_w"]
    for case in [independent, *tests.values()]:
        if case.keys() != original.keys() or not all(
            type(v) in (float, int) and isfinite(v) for v in case.values()
        ):
            raise ValueError("A propulsion control does not cover the same X8 windows.")
    return {
        "largest_difference_at_shared_density_w": max(
            abs(tests["shared_density"][k] - v) for k, v in original.items()
        ),
        "mean_change_at_minus_0.5_a_w": fmean(
            tests["current_minus_0.5_a"][k] - v for k, v in independent.items()
        ),
        "mean_change_at_plus_0.5_a_w": fmean(
            tests["current_plus_0.5_a"][k] - v for k, v in independent.items()
        ),
    }


def external(python, data):
    start = perf_counter()
    proc = subprocess.run(
        [python, "-I", str(ADAPTER)],
        input=json.dumps(data, allow_nan=False),
        text=True,
        stdout=subprocess.PIPE,
        timeout=180,
        check=True,
    )
    elapsed = perf_counter() - start
    return json.loads(proc.stdout), round(elapsed, 3)


def run(python, data):
    """Repeat in fresh processes. Keep the output only if all three runs agree."""
    results, times = zip(*(external(python, data) for _ in range(3)))
    if not all(item == results[0] for item in results):
        raise ValueError("The three AeroSandbox runs disagree.")
    sources = {}
    for key in sorted({item["dataset"] for item in data["files"]}):
        entry = datasets.entry(key)
        sources[key] = {
            "citation": entry["source"]["citation"],
            "links": entry["source"]["urls"],
            "terms": entry["terms"]["summary"],
        }
    return {
        "studio_version": __version__,
        "platform": platform.system() + " " + platform.machine(),
        "adapter_sha256": b.sha256(ADAPTER),
        "sources": sources,
        "inputs_sha256": digest(data),
        "files": data["files"],
        "drive": data["drive"],
        "external_seconds": times,
        **results[0],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--python", type=Path, help="Python in a separate AeroSandbox environment")
    parser.add_argument(
        "--record", action="store_true", help="Replace the checked-in external results"
    )
    args = parser.parse_args()
    if args.record and not args.python:
        parser.error("--record requires --python")
    data = inputs()
    record = run(args.python, data) if args.python else json.loads(RECORD.read_bytes())
    results = compare(data, record)
    print(
        record["versions"],
        "R (ohm)",
        record["resistance_ohm"],
        "median external process (s)",
        median(record["external_seconds"]),
    )
    for case, (studio, external, largest) in results.items():
        print(case, "V" if case == "x8-voltage" else "W")
        print("Studio", asdict(studio))
        print("AeroSandbox", asdict(external))
        print("Largest difference", largest)
    print("X8 controls", controls(record))
    if args.record:
        RECORD.write_text(
            json.dumps(record, indent=2, allow_nan=False) + "\n", encoding="utf-8", newline="\n"
        )


if __name__ == "__main__":
    main()
