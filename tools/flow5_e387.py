"""Compute the E387 with your own flow5 and compare it with the wind tunnel, at the tunnel's five Reynolds numbers.

    python tools/flow5_e387.py path/to/flow5.exe path/to/e387.dat NEW_FOLDER

e387.dat holds UIUC's coordinates, https://m-selig.ae.illinois.edu/ads/coord/e387.dat, which are not part of Studio. A
script makes every point of an airfoil's file the end of a panel, and 61 points are few. So flow5 computes the airfoil
twice: with its own points, and with 160 panels on the same outline. Its window opens and closes by itself, for about
a quarter of a minute.

On 2026-12-17 flow5 7.58 wrote examples/design-tools/e387-flow5-*.txt this way: the five polars with 160 panels, and
the one at Re 200,000 of a run with --ncrit 12. docs/polar-imports.md holds the two tables that this prints, and
tests/test_polar_import.py computes them from the samples again. The rows for other Ncrit values are from other runs.
"""

import argparse
import hashlib
import subprocess
import sys
from math import pi
from pathlib import Path

import numpy as np

sys.path[:0] = [str(Path(__file__).resolve().parent), str(Path(__file__).resolve().parents[1])]

from aerostudio import aero_lab as aero, polar_import  # noqa: E402
from flow5_polars import LONGEST_RUN_S, foil_analysis, node, write  # noqa: E402

COORDINATES_SHA256 = "98aa8a4076edbfd1c52e3a2d0cf17b1ef1cbc51ae5da3ab8e5361047b89ee523"
SWEEPS = "0, 13, 0.25", "-0.25, -6, 0.25"  # up and down from 0 degrees


def refine(points, panels):
    """The same outline with another number of panels, shortest at the nose and the trailing edge.

    It is a cubic spline along the outline, through every point, with no third derivative at its two ends.
    """
    points = np.asarray(points, dtype=float)
    h = np.hypot(*np.diff(points, axis=0).T)
    s, chords = np.concatenate([[0], np.cumsum(h)]), np.diff(points, axis=0) / h[:, None]
    matrix, right = np.zeros((len(s), len(s))), np.zeros_like(points)
    for i in range(1, len(s) - 1):
        matrix[i, i - 1 : i + 2] = h[i], 2 * (h[i - 1] + h[i]), h[i - 1]
        right[i] = 3 * (h[i] * chords[i - 1] + h[i - 1] * chords[i])
    matrix[0, :2] = matrix[-1, -2:] = 1
    right[0], right[-1] = 2 * chords[0], 2 * chords[-1]
    slopes = np.linalg.solve(matrix, right)

    nose = s[points[:, 0].argmin()]
    spread = (1 - np.cos(np.linspace(0, pi, panels // 2 + 1))) / 2
    at = np.concatenate([nose * spread, nose + (s[-1] - nose) * spread[1:]])
    i = np.clip(np.searchsorted(s, at, side="right") - 1, 0, len(h) - 1)
    t, step = ((at - s[i]) / h[i])[:, None], h[i][:, None]
    start = (1 - t) ** 2 * ((1 + 2 * t) * points[i] + t * step * slopes[i])
    return start + t**2 * ((3 - 2 * t) * points[i + 1] - (1 - t) * step * slopes[i + 1])


def write_inputs(folder, coordinates, panels, ncrit):
    """The two airfoils and the script in a folder. Returns the script."""
    airfoils = folder / "airfoils"
    airfoils.mkdir(parents=True)
    (airfoils / "E387.dat").write_bytes(coordinates)
    points = [line.split() for line in coordinates.decode("ascii").splitlines()[1:] if line.strip()]
    rows = "".join(f"{x:11.7f} {y:11.7f}\n" for x, y in refine(points, panels))
    name = f"E387 {panels} panels"
    (airfoils / f"{name}.dat").write_text(f"{name}\n{rows}", encoding="ascii")
    script = node(
        "xflscript",
        node(
            "Metadata",
            node(
                "Directories",
                output_dir=(folder / "output").as_posix(),
                foil_files_dir=airfoils.as_posix(),
            ),
            project_file_name="e387.fl5",
            polar_text_output_format="txt",
        ),
        foil_analysis(
            ["E387.dat", f"{name}.dat"],
            [run.reynolds for run in aero.tunnel_runs()],
            SWEEPS,
            ncrit,
        ),
    )
    write(folder / "script.xml", script)
    return folder / "script.xml"


def tunnel_run(polar):
    """The run whose Reynolds number the file rounds."""
    return min(aero.tunnel_runs(), key=lambda run: abs(run.reynolds - polar.reynolds))


def table(polars):
    """The comparison as a Markdown table, with a row for each polar at the Reynolds number of a tunnel run."""
    lifts = polar_import.LIFTS
    lines = [
        f"| Re | CL at the same angle: mean, largest | {' | '.join(f'CD at CL {cl:.1f}' for cl in lifts)} |",
        "| --- |" + " --- |" * (1 + len(lifts)),
    ]
    for polar in sorted(polars, key=lambda polar: polar.reynolds):
        run = tunnel_run(polar)
        low, high = polar.alpha_range_deg
        differences = [
            (aero.section_point(polar.points, point.alpha_deg).cl - point.cl, point.alpha_deg)
            for point in run.points
            if low <= point.alpha_deg <= high
        ]
        largest, alpha = max(differences, key=lambda difference: abs(difference[0]))
        mean = sum(difference for difference, _ in differences) / len(differences)
        cells = [
            f"{run.reynolds:,}",
            f"{mean:+.3f}, {largest:+.3f} at {alpha:.1f}°".replace("-", "−"),
        ]
        for cl in lifts:
            ratio = polar_import.drag_at_lift(polar.points, run.points, cl)
            cells.append("–" if ratio is None else polar_import.percent(ratio))
        lines.append(f"| {' | '.join(cells)} |")
    return "\n".join(lines)


def drag_range(computed, run):
    """The lowest and the highest error of the CD at the same CL, over every 0.01 from CL 0.3 to 1.0."""
    lifts = [cl / 100 for cl in range(30, 101)]
    ratios = [polar_import.drag_at_lift(computed.points, run.points, cl) for cl in lifts]
    ratios = [ratio for ratio in ratios if ratio is not None]
    return " to ".join(polar_import.percent(f(ratios)) for f in (min, max)) if ratios else "–"


def ranges(polars):
    """The drag's range at each Reynolds number, as a row of the guide's table of Ncrit values."""
    polars = sorted(polars, key=lambda polar: polar.reynolds)
    cells = [drag_range(polar, tunnel_run(polar)) for polar in polars]
    return f"| {polars[0].ncrit:g} | {' | '.join(cells)} |"


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("flow5", type=Path, help="the flow5 program")
    parser.add_argument("coordinates", type=Path, help="UIUC's e387.dat")
    parser.add_argument("folder", type=Path, help="a new folder for the inputs and the polars")
    parser.add_argument("--panels", type=int, default=160, help="an even number from 20 to 298")
    parser.add_argument("--ncrit", type=float, default=9, help="9 is an average wind tunnel")
    options = parser.parse_args()
    if options.panels not in range(20, 299, 2):
        parser.error("--panels must be an even number from 20 to 298")
    coordinates = options.coordinates.read_bytes()
    if hashlib.sha256(coordinates).hexdigest() != COORDINATES_SHA256:
        print(
            "These are not the coordinates of 2026-12-17, so the guide's table may not be repeated."
        )
    options.folder.mkdir(parents=True)
    folder = options.folder.resolve()
    script = write_inputs(folder, coordinates, options.panels, options.ncrit)
    command = [str(options.flow5.resolve()), "-s", str(script)]
    subprocess.run(command, cwd=folder, timeout=LONGEST_RUN_S, check=True)
    for airfoil in sorted((folder / "output" / "e387" / "Foil_polars").iterdir()):
        polars = [polar_import.load_polar(path) for path in sorted(airfoil.glob("*.txt"))]
        print(
            f"\n{polars[0].tool} {polars[0].tool_version}, {airfoil.name}, Ncrit {options.ncrit:g}"
        )
        print(table(polars))
        print("CD from CL 0.3 to 1.0, lowest to highest, after the Ncrit:")
        print(ranges(polars))
        for polar in polars:
            print(f"Re {polar.reynolds:,.0f}: {len(polar.points)} angles", *polar.warnings)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
