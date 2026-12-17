"""Rebuild the NASA tables of cells RW4 to RW6 and of the random loads (roadmap 3.4 and 4.1).

    python tools/nasa_cells.py ARCHIVE.zip [--out FOLDER]

ARCHIVE.zip is Part 2 of NASA's Randomized Battery Usage Data Set, which tools/nasa_archives.py checks or fetches.
Reading its MATLAB files needs SciPy, which Studio itself does not. The tables are

    measured-battery-cells.csv   the first 1.00 A discharge of cells RW4, RW5 and RW6: every sample;
    measured-battery-loads.csv   the first six discharges of cells RW3 to RW6 under random loads of 0.5 to 4 A: every
                                 tenth sample and the last one, with the charge integrated from all samples.

docs/measured-battery-lab.md gives the source, its terms and what each table is for.
"""

import argparse
import hashlib
import io
import zipfile
from pathlib import Path

import numpy as np

OUT = Path(__file__).resolve().parents[1] / "aerostudio" / "data"
MATLAB_SHA256 = {
    "RW3": "f396291daf142d0cf9b59c6fa1344adb4156e4259a6e1129a8486fda2cfa60a4",
    "RW4": "8505a7734995c89487be9769403011d5643f0b025631b2cd707fa11f32177437",
    "RW5": "b6c63d59cccf30b397ab1e4ccf00edf68d46026765c748b9a82b123209148ded",
    "RW6": "81b5a55896ad7dffa8f4124fc3b27c83b185f238d53fb95f78acd7da70887b92",
}
OTHER_CELLS = ("RW4", "RW5", "RW6")
RANDOM_LOADS = ("discharge (random walk)", "rest (random walk)")
LOAD_RUNS = 6
KEEP_EVERY = 10  # the loads are sampled each second, the reference discharges every 10 s


def read_steps(archive, cell):
    """The cell's steps in order; their numbers in the tables are one-based, as in MATLAB."""
    from scipy.io import loadmat

    with zipfile.ZipFile(archive) as bundle:
        name = next(name for name in bundle.namelist() if name.endswith(f"/Matlab/{cell}.mat"))
        raw = bundle.read(name)
    if hashlib.sha256(raw).hexdigest() != MATLAB_SHA256[cell]:
        raise SystemExit(f"{name} is not the file that Studio's tables come from.")
    return loadmat(io.BytesIO(raw), squeeze_me=True, struct_as_record=False)["data"].step


def column(step, name):
    return np.atleast_1d(np.asarray(getattr(step, name), float))


def reference_rows(cell, steps):
    """Every sample of the cell's first reference discharge, from its first loaded sample."""
    number = next(
        i for i, step in enumerate(steps, start=1) if step.comment.strip() == "reference discharge"
    )
    time_s, voltage, current, temperature = (
        column(steps[number - 1], name)
        for name in ("relativeTime", "voltage", "current", "temperature")
    )
    return [
        f"{cell}-{number},{t - time_s[0]:.2f},{v:.3f},{a:.3f},{c:.5f}"
        for t, v, a, c in zip(time_s, voltage, current, temperature)
    ]


def load_runs(steps):
    """(one-based number of the first load, steps) of each discharge under random loads, in order."""
    runs, open_run = [], None
    for number, step in enumerate(steps, start=1):
        if step.comment.strip() not in RANDOM_LOADS:
            open_run = None
        elif open_run is None:
            open_run = [step]
            runs.append((number, open_run))
        else:
            open_run.append(step)
    return runs


def load_rows(cell, steps):
    rows = []
    for number, run in load_runs(steps)[:LOAD_RUNS]:
        time_s, voltage, current, temperature = (
            np.concatenate([column(step, name) for step in run])
            for name in ("time", "voltage", "current", "temperature")
        )
        if not np.all(np.diff(time_s) > 0):
            raise SystemExit(f"{cell} step {number}: the samples are not in time order.")
        time_s = time_s - time_s[0]
        charge = (
            np.concatenate(([0.0], np.cumsum(np.diff(time_s) * (current[1:] + current[:-1]) / 2)))
            / 3600
        )
        kept = np.unique(
            np.append(np.arange(0, time_s.size, KEEP_EVERY), time_s.size - 1)
        )  # and the cutoff
        rows += [
            f"{cell},{number},{time_s[i]:.2f},{charge[i]:.5f},{voltage[i]:.3f},{current[i]:.3f},"
            f"{temperature[i]:.2f}"
            for i in kept
        ]
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--out", type=Path, default=OUT)
    options = parser.parse_args(argv)
    cells = ["run,time_s,voltage_v,current_a,temperature_c"]
    loads = ["cell,step,time_s,charge_ah,voltage_v,current_a,temperature_c"]
    for cell in MATLAB_SHA256:
        steps = read_steps(options.archive, cell)
        if cell in OTHER_CELLS:
            cells += reference_rows(cell, steps)
        loads += load_rows(cell, steps)
    for name, rows in (
        ("measured-battery-cells.csv", cells),
        ("measured-battery-loads.csv", loads),
    ):
        raw = ("\n".join(rows) + "\n").encode("ascii")
        (options.out / name).write_bytes(raw)
        print(f"{name}: {len(rows) - 1:,} rows, SHA-256 {hashlib.sha256(raw).hexdigest()}")


if __name__ == "__main__":
    main()
