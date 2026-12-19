"""Rebuild the checks in docs/measurement-checks.md from named upstream files.

Use python -m tools.measurement_checks from the checkout. Only supplied files
are read. For the MATLAB 7.3 recording install h5py in the extraction environment.
"""

import argparse
import csv
from datetime import datetime
import hashlib
from itertools import groupby
import io
from pathlib import Path
import zipfile

import numpy as np

MIT_SHA = "3bf4e17ee83a6f7962c5ecd667e5ba8cc930f2228d8b2c9b7f176940a5705057"
ETH_SHA = "4c713242a6addbf2b13762face9ac8e7ed8c130526319b9fa9b09cb559e08074"
MIT_MEMBERS = {
    13: "bat_num13_25c_168_cycle_control.csv",
    21: "bat_num21_25c_269_cycle_control_2.csv",
    22: "bat_num22_25c_400_cycle_control_3.csv",
}
# Official NTNU split and original SHA-256 per CSV, doi:10.18710/U4TLYV.
X8 = {
    "lateral_121_1.csv": (
        "training",
        "5110c3278c0e1710583397fb0742987a5734a3468d13fa940f372ad47138d5cd",
    ),
    "lateral_121_2.csv": (
        "training",
        "b9d9cb2fd2c68a83562d057ee11e899c95f917cb542b1ec541e87f39c4e22678",
    ),
    "lateral_121_3.csv": (
        "training",
        "9ca0354d3ce97a7b39158304dce06d1d63f5bed3aeb8178fccfb210bcb99b475",
    ),
    "lateral_121_4.csv": (
        "validation",
        "4755ebaf04ec3f3dd68fad11a730617495191783149a120b8c2350120ee9d916",
    ),
    "lateral_doublet_1.csv": (
        "training",
        "4c341ff3ca911cf961b72c22a5ee6e561a04b7978b3b286522ad7789273ef610",
    ),
    "lateral_doublet_2.csv": (
        "training",
        "838e08b6e972994f3ca8c3339a9286857ce4596fff4c3f490ed8903fd7172441",
    ),
    "lateral_doublet_3.csv": (
        "training",
        "e66eacf6f5cc4119a91730c2541645485f6a6efda15e190b2d15bb587454a783",
    ),
    "lateral_doublet_4.csv": (
        "validation",
        "cd1329d642f7b34afe4c227e7dbea40cee6985f1877d4366072d0b1158a25da2",
    ),
    "longitudinal_3211_1.csv": (
        "training",
        "7e97fa2508977b2de78f64acf6b9a241e6308cb4f42b5a5849f8ce841780871e",
    ),
    "longitudinal_3211_2.csv": (
        "training",
        "24cfe9056bb991d633c107213981b2432b94926c9ff9b69d0c44dc786f1438d2",
    ),
    "longitudinal_3211_3.csv": (
        "training",
        "72821abb3a8f6975aec275e5531e0601cc8ec986904e812e98c91853982dd883",
    ),
    "longitudinal_3211_4.csv": (
        "training",
        "41be754ee1b88975042c6466301d9fc6f052d9a813a33b1f2140bc20179bbc80",
    ),
    "longitudinal_3211_5.csv": (
        "validation",
        "36674dd64dcfa407b5420f90d15ee93fec5b352c823fc2ee7fb78d3f98573daf",
    ),
    "longitudinal_doublet_1.csv": (
        "training",
        "263a87a857753ea57d105a7d70e3ee420007c2daba53e3c412cbe59c821c7a4e",
    ),
    "longitudinal_doublet_2.csv": (
        "training",
        "bec1966dd95917fe9d4d93b1557107036624307f31081c8d4710dc75d8cfae81",
    ),
    "longitudinal_doublet_3.csv": (
        "training",
        "96fe35b0bc3cbe0969ec0f1ba7cc06c446637b68e08dba10d1d4c8073bb44879",
    ),
    "longitudinal_doublet_4.csv": (
        "validation",
        "5fac85cc4027b94509242ba95da85ace9398edd677f416d6f39be8f8070c4c87",
    ),
}
# Volume 3. Hashes of the UIUC text after normalising CRLF to LF.
CAM = {
    "ancf_11x10_0840od_3990.txt": "1d68147d41887282788bd0e7a2a5e3a56b51f06f496c1118fdee3f243bbdc694",
    "ancf_11x10_0841od_4039.txt": "a744995243c7313918bcd860d2109725b9b7f1c3f41b7fc77f68b95162f48def",
    "ancf_11x10_0842od_4987.txt": "72778b4177d50946b2272e1d7c27826be9a92f293eec9478e4f2ee8281d5b9ec",
    "ancf_11x10_0843od_5019.txt": "cd13bedafc71209ebb0edb348c956123f79cffc1833b6b14212fdf1aa8bbe5c4",
    "ancf_11x10_0844od_5980.txt": "cb9b9ad563fb939121ef8e39b4363f0a5926f898047fde00766618020394175b",
    "ancf_11x10_0845od_6040.txt": "33800aa8f84423067ee7e7781809ac66f4848acd2e74d318ee123bbd3c8cf549",
}


def verify(path, expected):
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != expected:
            raise ValueError(f"{path.name} differs from the original recording.")


def write_csv(path, columns, rows):
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def mit_controls(source, out, traces=None):
    """Use only discharge blocks 2 to 4, each following a recorded charge."""
    verify(source, MIT_SHA)
    summary = []
    if traces:
        traces.mkdir(exist_ok=True, parents=True)
    with zipfile.ZipFile(source) as archive:
        for battery, name in MIT_MEMBERS.items():
            with archive.open(name) as raw:
                reader = csv.reader(io.TextIOWrapper(raw, encoding="ascii", newline=""))
                for row in reader:
                    if row and row[0] == "Action":
                        break
                number = 0
                prior = None
                for action, block in groupby(reader, key=lambda r: r[0]):
                    if action == "Discharge(CC)":
                        number += 1
                        if number >= 2:
                            if prior != "Charge":
                                raise ValueError("Missing previous charge")
                            kept = []
                            for row in block:
                                stamp = datetime.strptime(row[-1], "%m/%d/%Y %I:%M:%S %p")
                                if not kept:
                                    start = stamp
                                t = int((stamp - start).total_seconds())
                                if not kept or t > kept[-1][0]:
                                    kept.append((t, *row[1:4]))
                                final = row
                            if abs(float(final[1]) - 10.5) > 0.01:
                                raise ValueError("Unexpected control voltage at shutdown")
                            summary.append(
                                [
                                    battery,
                                    number,
                                    len(kept),
                                    kept[-1][0],
                                    final[1],
                                    final[4],
                                    final[5],
                                ]
                            )
                            if traces:
                                write_csv(
                                    traces / f"bat_num{battery}-run{number}.csv",
                                    ("Time (s)", "Voltage (V)", "Current (A)", "Power (W)"),
                                    kept,
                                )
                        if number == 4:
                            break
                    prior = action
                if number != 4:
                    raise ValueError("Missing control discharges")
    write_csv(
        out / "mit-controls.csv",
        ("battery", "block", "samples", "duration_s", "end_v", "logged_ah", "logged_wh"),
        summary,
    )


def x8_voltage(source, out):
    """Keep terminal voltage/current only. Source data were synchronised at 40 Hz."""
    rows = []
    for name, (split, digest) in X8.items():
        path = source / split / name
        if not path.is_file():
            path = source / name
        verify(path, digest)
        with path.open(encoding="utf-8", newline="") as stream:
            for i, row in enumerate(csv.reader(stream)):
                if len(row) != 41 or abs(float(row[0]) - i / 40) > 1e-8:
                    raise ValueError("Expected 41 columns sampled at 40 Hz")
                rows.append([split, path.stem, row[0], row[37], row[38]])
    write_csv(
        out / "x8-2023-voltage.csv", ("split", "clip", "time_s", "current_a", "voltage_v"), rows
    )


def eth_nights(source, out):
    from tools.measured_flights import ordered_columns, NIGHT_S, NIGHT_MINUTES, DAY_S, NIGHTS

    verify(source, ETH_SHA)
    names = ["POWS_Main_Volt", "POWS_Main_Cur"]
    for b in range(3):
        names.extend([f"BAT{b}_V_bat", f"BAT{b}_I_bat", f"MPPT_Cur{b + 1}"])
    time, signals = ordered_columns(source, names)
    bus = signals["POWS_Main_Volt"] * signals["POWS_Main_Cur"]
    rows = []
    for night in range(NIGHTS):
        start = NIGHT_S + night * DAY_S
        keep = (time >= start) & (time < start + 60 * NIGHT_MINUTES)
        if np.max(np.diff(time[keep])) > 1:
            raise ValueError("Gap in overnight measurements")
        bins = ((time[keep] - start) // 600).astype(int)
        counts = np.bincount(bins, minlength=NIGHT_MINUTES // 10)
        if np.any(counts == 0):
            raise ValueError("Incomplete night")
        channels = []
        for b in range(3):
            current = signals[f"BAT{b}_I_bat"][keep]
            if np.any(current > 0) or np.any(signals[f"MPPT_Cur{b + 1}"][keep] != 0):
                raise ValueError("Unexpected charging or solar input")
            # Pack monitor reports mV and mA. Discharge is negative in this recording.
            channels.append(-signals[f"BAT{b}_V_bat"][keep] * current / 1e6)
        channels.append(bus[keep])
        means = [np.bincount(bins, weights=channel) / counts for channel in channels]
        for i, count in enumerate(counts):
            rows.append([night + 1, start + i * 600, count, *(f"{v[i]:.6f}" for v in means)])
    write_csv(
        out / "atlantiksolar-monitors.csv",
        ("night", "start_s", "samples", "pack0_w", "pack1_w", "pack2_w", "bus_w"),
        rows,
    )


def cam_sweeps(source, out):
    with zipfile.ZipFile(source) as archive:
        for name, expected in CAM.items():
            (member,) = [n for n in archive.namelist() if Path(n).name == name]
            raw = archive.read(member).replace(b"\r\n", b"\n")
            if hashlib.sha256(raw).hexdigest() != expected:
                raise ValueError(f"Unexpected data in {name}")
            (out / name).write_bytes(raw)


# McLay, Weishaeupl & Sobester, University of Southampton, DOI 10.5258/SOTON/D3042.
# The files are executable pickle streams. Never load them with pickle or pandas.
SOUTHAMPTON = {
    21: (
        "20220408_Flight21_df.pkl",
        16557,
        "d84e1f7f72ea436d138efdb8709a7f84faba22a6bcb1545e23a5290ce3604daa",
    ),
    421: (
        "20220429_Flight421_df.pkl",
        11700,
        "077655002116cc33c9fa184f4bc8ec5405700ee85831fb8d3b917c55253fe297",
    ),
    121: (
        "20220706_Flight121_df.pkl",
        23181,
        "2d20b5f220f92c17eba3c3fffc7e182f0ae9eb87fc5773207110441dc9d7d193",
    ),
}


def southampton_columns(path, rows, digest):
    """Read numeric literals only from the one column-major block of these three exact files."""
    import pickletools
    import struct

    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError(f"{path.name} differs from the original recording.")
    ops = pickletools.genops(raw)
    labels = []
    previous = None
    for op, arg, _ in ops:
        if op.name == "BINUNICODE":
            labels.append(arg)
        if op.name == "EMPTY_LIST" and previous == "NEWFALSE" and "step" in labels:
            break
        previous = op.name
    names = labels[4 : labels.index("name")]
    # The pinned object arrays use floats, integer zeros, 0-D arrays and NumPy
    # scalars. Read their little-endian float64 payloads, including references
    # to previously seen 0-D arrays. No imports or calls from the stream.
    numbers, seen = [], {}
    array = False
    reference = None
    batches = 0
    for op, arg, _ in ops:
        code = op.name
        if code == "BINGET" and arg == 11:  # start of one 0-D array
            array = True
        elif code == "BINFLOAT" or (code == "BININT1" and not array):
            numbers.append(arg)
        elif code == "SHORT_BINBYTES" and len(arg) == 8:
            numbers.append(struct.unpack("<d", arg)[0])
            if array:
                seen[reference] = numbers[-1]
                array = False
                reference = None
        elif (
            code in ("BINPUT", "LONG_BINPUT")
            and previous == "REDUCE"
            and array
            and reference is None
        ):
            reference = arg
        elif code in ("LONG_BINGET", "BINGET") and arg in seen:
            numbers.append(seen[arg])
        elif code == "APPENDS":
            batches += 1
            if len(numbers) != min(batches * 1000, rows * len(names)):
                raise ValueError("Unexpected Southampton numeric block length")
            if len(numbers) == rows * len(names):
                break
        previous = code
    columns = dict(zip(names, np.asarray(numbers).reshape(len(names), rows), strict=True))
    # Verify the archive's combined channels, but never score a doubled motor.
    v, i = columns["voltage_bat2_v"], columns["current_bat2_a"]
    for field, values in (
        ("total_voltage_V", v),
        ("total_current_A", 2 * i),
        ("power_battery_w", 2 * v * i),
        ("voltage_bat_combined_v", v),
        ("current_bat_combined_a", 2 * i),
    ):
        if field in columns and not np.array_equal(columns[field], values, equal_nan=True):
            raise ValueError(f"Unexpected calculation of {field}")
    return columns


def southampton(source, out):
    rows = []
    for flight, (name, length, digest) in SOUTHAMPTON.items():
        data = southampton_columns(source / name, length, digest)
        time = data["arsp_time_s"]
        if not np.all(np.diff(time) > 0):
            raise ValueError("Non-monotone flight clock")
        v, i = data["voltage_bat2_v"], data["current_bat2_a"]
        for start in range(0, length - 9, 10):
            block = slice(start, start + 10)
            dt = np.diff(time[block])
            speed, rpm, throttle = (
                data[k][block] for k in ("ias_mps", "speed_rpm", "throttle_percent")
            )
            watts = v[block] * i[block]
            if not np.isfinite([speed, rpm, throttle, watts]).all():
                continue
            if not (
                dt.min() >= 0.08
                and dt.max() <= 0.12
                and speed.min() >= 10
                and rpm.min() >= 1000
                and throttle.min() > 0
                and v[block].min() > 0
            ):
                continue
            rows.append(
                [flight, f"{time[start]:.6f}", *(f"{a.mean():.6f}" for a in (speed, rpm, watts))]
            )
    write_csv(
        out / "southampton-drive.csv", ("flight", "start_s", "ias_m_s", "rpm", "channel2_w"), rows
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mit", type=Path, help="extreme_cycle_data.zip")
    parser.add_argument("--traces", type=Path, help="Optional folder for nine full MIT traces")
    parser.add_argument("--ntnu", type=Path, help="May 2023 interoperability_files folder")
    parser.add_argument("--eth", type=Path, help="81-hour sysvector.mat")
    parser.add_argument("--uiuc", type=Path, help="UIUC-propDB.zip with Volume 3")
    parser.add_argument("--southampton", type=Path, help="Directory holding the three D3042 files")
    args = parser.parse_args()
    if not any([args.mit, args.ntnu, args.eth, args.uiuc, args.southampton]) or (
        args.traces and not args.mit
    ):
        parser.error("Choose at least one source. --traces requires --mit.")
    args.out.mkdir(exist_ok=True, parents=True)
    if args.southampton:
        southampton(args.southampton, args.out)
    if args.mit:
        mit_controls(args.mit, args.out, args.traces)
    if args.ntnu:
        x8_voltage(args.ntnu, args.out)
    if args.eth:
        eth_nights(args.eth, args.out)
    if args.uiuc:
        cam_sweeps(args.uiuc, args.out)


if __name__ == "__main__":
    main()
