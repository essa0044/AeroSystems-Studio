"""Rebuild the measured-flight tables in aerostudio/data/measured_flights from the published files (roadmap 6.5).

    python tools/measured_flights.py x8 FOLDER            the 53 clean manoeuvres of doi:10.18710/NNHVBP
    python tools/measured_flights.py propeller            NTNU's fit of the X8's propeller, from the same data set
    python tools/measured_flights.py atlantiksolar FILE   sysvector.mat of doi:10.3929/ethz-c-000787517; needs h5py
    python tools/measured_flights.py nights FILE          the three nights in the same file
    python tools/measured_flights.py curve                the points of Figure 13 of doi:10.1002/rob.21717

Add --out FOLDER to write somewhere else. docs/flight-power.md says what each table holds. Nothing is downloaded: get
the files from the links above first.
"""

import argparse
import csv
import io
import re
import sys
from math import ceil, degrees, pi
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aerostudio import flight_power  # noqa: E402

OUT = ROOT / "aerostudio" / "data" / "measured_flights"

# Skywalker X8. The samples come at about 20 Hz, and every manoeuvre's clock starts at zero.
X8_COLUMNS = (
    "Time (s)",
    "True airspeed (m/s)",
    "Altitude (m)",
    "Roll (deg)",
    "Battery voltage (V)",
    "Battery current (A)",
    "Motor speed (rpm)",
    "Manoeuvre",
)
X8_FILES = 53
X8_FEWEST_SAMPLES = 10  # a second with fewer is left out: the end of a manoeuvre
X8_PAUSE_S = 10  # between manoeuvres; longer than flight_power.MAX_GAP_S, so that no window joins two of them
# clean_params.json of the same data set: C_T = 0.1537 - 0.1059 J - 0.0967 J^2 and C_Q = 0.0084 + 0.01 J - 0.02 J^2.
X8_THRUST, X8_TORQUE = (0.1537, -0.1059, -0.0967), (0.0084, 0.0100, -0.0200)
# Their wind-tunnel steps ran at 18 m/s from about 3,650 to 7,350 rpm (Figure 5 of doi:10.1007/s13272-025-00816-3).
X8_ADVANCE_RATIOS = [round(0.41 + 0.02 * i, 2) for i in range(22)]

# AtlantikSolar. Seconds of the log's clock: about 03:53 to 06:30 local time on 15 July 2015, from the telemetry
# guide's "log start 981 s, 09:08 on 14 July". The crew stepped the commanded airspeed through this calm dawn.
DAWN_S = (68_500, 77_900)
DAWN_WINDOW_S = 60
DAWN_COLUMNS = (
    "Commanded airspeed (m/s)",
    "True airspeed (m/s)",
    "Altitude (m)",
    "Climb (m/s)",
    "Battery voltage (V)",
    "Battery power (W)",
    "Standard deviation (W)",
    "Windows",
)
AUTO_MODE = 5
GLIDE_S, GLIDE_EDGE_S = (
    30,
    10,
)  # a glide with the motor stopped: its least length, and what each end leaves out
# The nights, from 21:15 to 05:45 local time. The bus gives more than the battery until about 21:10 and again from about
# 05:45, so the sun still helps then.
NIGHT_S, NIGHTS, NIGHT_MINUTES, DAY_S = 44_580, 3, 510, 86_400
NIGHT_COLUMNS = (
    "Night",
    "Time (s)",
    "Battery voltage (V)",
    "Battery current (A)",
    "True airspeed (m/s)",
    "Altitude (m)",
)

# Figure 13's squares in pixels of the paper's own 2663 x 2105 image, centre by centre, slowest first. The second and
# third are partly hidden behind their neighbours, so their centres come from the edges that show.
FIGURE_PIXELS = (
    (403.3, 1302),
    (411.3, 1321.3),
    (437.3, 1333),
    (481, 1306),
    (539, 1406),
    (608, 1445),
    (713, 1468),
    (822, 1405),
    (981, 1353),
    (1125, 1342),
    (1252, 1233),
    (1473, 1163),
    (1709, 1001),
    (1728, 963),
    (1868, 790),
    (2052, 703),
    (2233, 572),
    (2259, 620),
    (2347, 474),
    (2452, 380),
)
# Its ticks: 8 to 13 m/s at x 603.5 to 2284.5, and 90 to 30 W at y 137 to 1725.
FIGURE_SPEED = (8.0, 603.5, (2284.5 - 603.5) / 5)
FIGURE_POWER = (90.0, 137.0, (1725.0 - 137.0) / 60)


def table(header, rows):
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def x8_table(folder):
    """One-second means of the manoeuvres, laid end to end."""
    files = sorted(Path(folder).glob("l*_ID_*.csv"))
    if len(files) != X8_FILES:
        raise SystemExit(
            f"{folder} holds {len(files)} manoeuvres; the clean flight has {X8_FILES}."
        )
    rows, start = [], 0
    for path in files:
        with path.open(newline="", encoding="utf-8") as stream:
            samples = np.array(
                [
                    [
                        float(row[name])
                        for name in (
                            "TIME",
                            "Va_meas",
                            "height",
                            "phi",
                            "voltage",
                            "current",
                            "RPS",
                        )
                    ]
                    for row in csv.DictReader(stream)
                ]
            )
        seconds = np.floor(samples[:, 0]).astype(int)
        for second in range(seconds[-1] + 1):
            inside = samples[seconds == second]
            if len(inside) < X8_FEWEST_SAMPLES:
                continue
            _, speed, height, roll, voltage, current, omega = inside.mean(axis=0)
            # The readme calls RPS revolutions per second, but the files' own advance ratio shows that it is rad/s.
            rows.append(
                (
                    f"{start + second + 0.5:.1f}",
                    f"{speed:.3f}",
                    f"{height:.2f}",
                    f"{degrees(roll):.2f}",
                    f"{voltage:.3f}",
                    f"{current:.3f}",
                    f"{omega * 30 / pi:.1f}",
                    path.stem,
                )
            )
        start += seconds[-1] + 1 + X8_PAUSE_S
    return table(X8_COLUMNS, rows)


def propeller_table():
    """NTNU's polynomials as a table in the UIUC layout, over the advance ratios of their tunnel test."""
    lines = ["J         CT        CP        eta"]
    for j in X8_ADVANCE_RATIOS:
        thrust = sum(c * j**i for i, c in enumerate(X8_THRUST))
        power = 2 * pi * sum(c * j**i for i, c in enumerate(X8_TORQUE))
        lines.append(f"{j:.6f}  {thrust:.6f}  {power:.6f}  {j * thrust / power:.6f}")
    return "\n".join(lines) + "\n"


def matlab_columns(path, names):
    """The named columns of the table in a MATLAB 7.3 file. MATLAB keeps its names and values in two cell arrays."""
    import h5py

    with h5py.File(path, "r") as file:
        cells = [
            [file[ref] for ref in file[file["#subsystem#/MCOS"][0][index]][:, 0]]
            for index in (4, 5)
        ]
        texts, values = sorted(cells, key=lambda group: group[0].size)
        found = ["".join(map(chr, np.asarray(text[()]).ravel())) for text in texts]
        return np.asarray(file["time"][0]), {
            name: np.asarray(values[found.index(name)][()]).ravel().astype(float) for name in names
        }


def ordered_columns(path, names):
    """matlab_columns() in order of time. The log repeats some times: the last row of each is kept."""
    time, signals = matlab_columns(path, names)
    order = np.argsort(time, kind="stable")
    kept = order[np.append(np.diff(time[order]) > 0, True)]
    return time[kept], {name: values[kept] for name, values in signals.items()}


def nights_table(path):
    """One-minute means of the three nights that the aircraft flew on its battery."""
    time, signals = ordered_columns(
        path, ("POWS_Main_Volt", "POWS_Main_Cur", "AIRS_TrueSpeed", "ASLD_h")
    )
    rows = []
    for night in range(NIGHTS):
        start = NIGHT_S + night * DAY_S
        minute = np.floor((time - start) / 60).astype(int)
        inside = (minute >= 0) & (minute < NIGHT_MINUTES)
        count = np.bincount(minute[inside], minlength=NIGHT_MINUTES)
        means = [
            np.bincount(minute[inside], weights=values[inside], minlength=NIGHT_MINUTES) / count
            for values in signals.values()
        ]
        rows += [
            (
                night + 1,
                start + 60 * i + 30,
                f"{volts:.3f}",
                f"{amps:.3f}",
                f"{speed:.2f}",
                f"{altitude:.1f}",
            )
            for i, (volts, amps, speed, altitude) in enumerate(zip(*means, strict=True))
        ]
    return table(NIGHT_COLUMNS, rows)


def atlantiksolar_table(path):
    """(the dawn's mean at each commanded airspeed, the power drawn with the motor stopped as a sentence)."""
    time, signals = ordered_columns(
        path,
        (
            "AIRS_TrueSpeed",
            "ASLD_h",
            "ASLD_R",
            "ASLD_TAS_R",
            "ASLD_uT",
            "ASLD_mode",
            "POWS_Main_Volt",
            "POWS_Main_Cur",
        ),
    )
    signals["power"] = signals["POWS_Main_Volt"] * signals["POWS_Main_Cur"]
    start, count = DAWN_S[0], DAWN_S[1] - DAWN_S[0]
    cells = {
        name: flight_power.one_second_cells(time, values, start, count)
        for name, values in signals.items()
    }
    log = flight_power.FlightLog(
        "sysvector.mat",
        "",
        "h5py",
        1,
        flight_power.AirspeedChoice("TAS", "measured", True),
        (),
        start,
        cells["AIRS_TrueSpeed"],
        cells["ASLD_h"],
        np.degrees(cells["ASLD_R"]),
        cells["POWS_Main_Volt"],
        cells["power"],
    )
    steps = {}
    settings = flight_power.Settings(window_s=DAWN_WINDOW_S, lowest_airspeed_m_s=7)
    for window in flight_power.steady_windows(log, settings):
        inside = slice(window.start_s - start, window.start_s - start + DAWN_WINDOW_S)
        command = cells["ASLD_TAS_R"][inside]
        if (
            (cells["ASLD_mode"][inside] == AUTO_MODE).all()
            and np.ptp(command) < 0.02
            and cells["ASLD_uT"][inside].min() > 0.1
        ):
            steps.setdefault(round(float(command.mean()), 1), []).append(window)
    rows = []
    for command, windows in sorted(steps.items()):
        means = np.array(
            [[w.airspeed_m_s, w.altitude_m, w.climb_m_s, w.voltage_v, w.power_w] for w in windows]
        )
        speed, altitude, climb, voltage, power = means.mean(axis=0)
        rows.append(
            (
                f"{command:.1f}",
                f"{speed:.3f}",
                f"{altitude:.1f}",
                f"{climb:.4f}",
                f"{voltage:.3f}",
                f"{power:.2f}",
                f"{means[:, 4].std(ddof=1):.2f}",
                len(windows),
            )
        )

    stopped = (
        (signals["ASLD_uT"] <= 0) & (time > 2_600) & (time < 295_500)
    )  # between the launch and the landing
    edges = np.flatnonzero(np.diff(np.r_[0, stopped.astype(int), 0]))
    glides = [
        (time >= time[a] + GLIDE_EDGE_S) & (time <= time[b - 1] - GLIDE_EDGE_S)
        for a, b in zip(edges[::2], edges[1::2])
        if time[b - 1] - time[a] > GLIDE_S
    ]
    glide = signals["power"][np.logical_or.reduce(glides)]
    return table(DAWN_COLUMNS, rows), (
        f"Motor stopped: mean {glide.mean():.2f} W, median {np.median(glide):.2f} W, "
        f"{len(glide):,} samples in {len(glides)} glides."
    )


def curve_table():
    """The figure's averaged points, read from their pixels: one pixel is 0.003 m/s and 0.04 W."""
    speed, x, per_speed = FIGURE_SPEED
    power, y, per_watt = FIGURE_POWER
    return table(
        ("True airspeed (m/s)", "Battery power (W)"),
        [
            (f"{speed + (px - x) / per_speed:.3f}", f"{power - (py - y) / per_watt:.2f}")
            for px, py in FIGURE_PIXELS
        ],
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=re.split(r"\n\n", __doc__)[0])
    parser.add_argument("what", choices=("x8", "propeller", "atlantiksolar", "nights", "curve"))
    parser.add_argument("source", nargs="?")
    parser.add_argument("--out", type=Path, default=OUT)
    args = parser.parse_args(argv)
    if args.what in ("x8", "atlantiksolar", "nights") and not args.source:
        parser.error(f"{args.what} needs the path of the downloaded data")
    note = ""
    if args.what == "x8":
        name, text = "skywalker-x8.csv", x8_table(args.source)
    elif args.what == "propeller":
        name, text = "ntnu-cam-14x8.txt", propeller_table()
    elif args.what == "atlantiksolar":
        (text, note), name = atlantiksolar_table(args.source), "atlantiksolar-dawn.csv"
    elif args.what == "nights":
        name, text = "atlantiksolar-nights.csv", nights_table(args.source)
    else:
        name, text = "atlantiksolar-power-curve.csv", curve_table()
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / name).write_bytes(text.encode("utf-8"))
    print(
        f"{args.out / name}: {ceil(len(text) / 1000)} kB, {text.count(chr(10)) - 1} rows. {note}".rstrip()
    )


if __name__ == "__main__":
    main()
