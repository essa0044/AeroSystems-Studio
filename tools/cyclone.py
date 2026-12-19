"""Reduce TU Delft Cyclone measurements into time-ordered mean right ESC inputs.

Data © 2025 E. Ntouros, P. Kelley and E. Smeur. CC BY 4.0
https://creativecommons.org/licenses/by/4.0/
https://doi.org/10.4121/8bcecbac-5478-4595-b629-4378feac6dcb
https://github.com/tudelft/propeller_airspeed_sensor/tree/6db5cc19327f0d6c31a4e51783a442704007dbc3/data/input

Run python tools/cyclone.py PATH_TO_DATA_INPUT --output DIRECTORY with SciPy
installed. The default inputs are wt.mat and test.mat. Add --include-training
to also reduce training.mat as a separate recording.
Uses measurements and equation 4 from https://arxiv.org/pdf/2507.03456
(no upstream source code). Input power is the mean of simultaneous voltage
times current samples. No motor efficiency, scaling to two motors, simulation,
or fitting on flight data. No claim of whole-aircraft power.
"""

import argparse
import csv
import hashlib
from pathlib import Path

import numpy as np
from scipy.io import loadmat

DIGESTS = {
    "wt.mat": "fabae0e80111b44310a53c1011ebbb68001f9f17e6dd8ed120d1e0e76cee2e3c",
    "test.mat": "74375bfddd68c4ba7443e06110fcc5b9e86ad92e58a4bc3ce4e0d2a0fce10462",
    "training.mat": "ced530ccc2325882f701dad240c427af888daac287bfe0f325901e4f95bbade2",
}

# Nine seconds inside each 10 s throttle step. The three series begin
# 5, 185 and 420 seconds after the first sample in wt.mat.
STARTS = (5, 185, 420)
PLATEAUS = tuple(base + step * 10 for base in STARTS for step in range(8))
RATE = 500


def reduce_file(source, filename, outfile):
    file = source / filename
    if hashlib.sha256(file.read_bytes()).hexdigest() != DIGESTS[filename]:
        raise ValueError(f"{filename} differs from the reference recording")
    data = loadmat(file, simplify_cells=True)["data"]
    # Each flight has its own zero-based time axis. Tunnel times are relative
    # to its first sample (680.0009 s), independently of the flight clocks.
    flight = filename != "wt.mat"
    seconds = {"test.mat": 87, "training.mat": 110, "wt.mat": 509}[filename]
    size = seconds * RATE
    if (
        data["fs"] != RATE
        or data["t"].shape != (size,)
        or not np.allclose(
            data["t"], np.arange(size) / RATE + (0 if flight else 680.0009), atol=1e-8, rtol=0
        )
    ):
        raise ValueError("Unexpected time axis")
    starts, duration = (range(seconds), 1) if flight else (PLATEAUS, 9)
    power = data["voltage"] * data["current"]
    airspeed = data["airspeed"] - 0.24 * data["gyrop"] if flight else data["airspeed"]
    rows = []
    for start in starts:
        interval = slice(start * RATE, (start + duration) * RATE)
        watts = power[interval]
        speeds = data["rpm"][interval]
        if not flight:
            if np.ptp(airspeed[interval]) > 1e-8:
                raise ValueError("Tunnel airspeed changed inside a selected plateau")
            # Keep stable power below the paper’s rpm ceiling. No flight data in this filter.
            if speeds.max() > 10000 or watts.std() > 0.1 * watts.mean():
                continue
        row = [np.mean(x) for x in (airspeed[interval], speeds, watts)]
        if not np.all(np.isfinite(row)):
            raise ValueError("Missing or non-finite measurements")
        rows.append([start, *(f"{value:.6f}" for value in row)])
    with outfile.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, lineterminator="\n")
        writer.writerow(["start_s", "airspeed_m_s", "rpm", "esc_input_w"])
        writer.writerows(rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path.cwd())
    parser.add_argument(
        "--include-training",
        action="store_true",
        help="Also write cyclone_training.csv from the authors' training.mat recording.",
    )
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    reduce_file(args.source, "wt.mat", args.output / "cyclone_tunnel.csv")
    reduce_file(args.source, "test.mat", args.output / "cyclone_flight.csv")
    if args.include_training:
        reduce_file(args.source, "training.mat", args.output / "cyclone_training.csv")
