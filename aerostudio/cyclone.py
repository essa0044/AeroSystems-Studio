"""Predict the Cyclone's right ESC input from a separate wind-tunnel run (7.7).

The predictor sees only airspeed and measured rpm. Its output is electrical
power for one drive. See docs/cyclone.md for data provenance and limits.
"""

import argparse
import csv
import io
from bisect import bisect_left
from dataclasses import dataclass, replace
from math import fsum, isfinite, sqrt
from pathlib import Path

from .atomic_file import atomic_write

DATA = Path(__file__).with_name("data") / "measured_flights"
CREDIT = "E. Ntouros, P. Kelley and E. Smeur (2025), TU Delft Cyclone"
SOURCE = "https://doi.org/10.4121/8bcecbac-5478-4595-b629-4378feac6dcb"
LICENCE = "https://creativecommons.org/licenses/by/4.0/"
TERMS = "https://github.com/tudelft/propeller_airspeed_sensor/tree/6db5cc19327f0d6c31a4e51783a442704007dbc3#license"
FIELDS = ("start_s", "airspeed_m_s", "rpm", "esc_input_w")
# Labels are the authors' recording names. Neither flight is used to fit the tunnel map.
FLIGHTS = {"test": ("cyclone_flight.csv", 87), "training": ("cyclone_training.csv", 110)}


@dataclass(frozen=True)
class Sample:
    start_s: int
    airspeed_m_s: float
    rpm: float
    esc_input_w: float


@dataclass(frozen=True)
class Row:
    sample: Sample
    predicted_w: float | None
    exclusion: str = ""

    @property
    def error_w(self):
        if self.predicted_w is not None:
            return self.predicted_w - self.sample.esc_input_w
        return None


@dataclass(frozen=True)
class Report:
    rows: tuple[Row, ...]
    count: int
    bias_w: float
    rmse_w: float
    recording: str = ""


def _read(name):
    with (DATA / name).open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream)
        if tuple(next(reader, ())) != FIELDS:
            raise ValueError(f"{name} has unexpected columns.")
        return tuple(Sample(int(t), float(v), float(r), float(p)) for t, v, r, p in reader)


def _blend(x, x0, x1, y0, y1):
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


def _at_rpm(strip, rpm):
    for left, right in zip(strip, strip[1:]):
        if left.rpm <= rpm <= right.rpm:
            return _blend(rpm, left.rpm, right.rpm, left.esc_input_w, right.esc_input_w)
    return None


def _predict(speeds, strips, sample):
    v, rpm = sample.airspeed_m_s, sample.rpm
    if not speeds[0] <= v <= speeds[-1]:
        return Row(sample, None, "airspeed")
    if v in strips:
        estimate = _at_rpm(strips[v], rpm)
    else:
        i = bisect_left(speeds, v)
        lo, hi = speeds[i - 1], speeds[i]
        p0, p1 = _at_rpm(strips[lo], rpm), _at_rpm(strips[hi], rpm)
        estimate = None if p0 is None or p1 is None else _blend(v, lo, hi, p0, p1)
    return Row(sample, estimate, "rpm" if estimate is None else "")


def compare(tunnel, flight) -> Report:
    """Interpolate rpm on each bracketing tunnel strip, then interpolate airspeed."""
    tunnel, flight = tuple(tunnel), tuple(flight)
    for s in (*tunnel, *flight):
        if (
            not all(map(isfinite, (s.airspeed_m_s, s.rpm, s.esc_input_w)))
            or s.rpm < 0
            or s.esc_input_w < 0
        ):
            raise ValueError("Invalid Cyclone sample.")
    strips = {}
    for s in tunnel:
        strips.setdefault(s.airspeed_m_s, []).append(s)
    if len(strips) < 2:
        raise ValueError("At least two wind-tunnel speeds are required.")
    for strip in strips.values():
        strip.sort(key=lambda s: s.rpm)
        if len(strip) < 2 or any(a.rpm == b.rpm for a, b in zip(strip, strip[1:])):
            raise ValueError("Each tunnel speed needs two or more distinct rpm values.")
    speeds = sorted(strips)
    rows = tuple(_predict(speeds, strips, s) for s in flight)
    errors = [r.error_w for r in rows if r.predicted_w is not None]
    n = len(errors)
    if not n:
        raise ValueError("No flight samples lie inside the tunnel map.")
    return Report(rows, n, fsum(errors) / n, sqrt(fsum(e * e for e in errors) / n))


def check(flight: str = "test") -> Report:
    """Compare one complete recording against the same wind-tunnel reference."""
    if flight not in FLIGHTS:
        raise ValueError("Unknown Cyclone flight recording.")
    name, seconds = FLIGHTS[flight]
    samples = _read(name)
    if [s.start_s for s in samples] != list(range(seconds)):
        raise ValueError(f"{name} must contain {seconds} consecutive seconds starting at zero.")
    return replace(compare(_read("cyclone_tunnel.csv"), samples), recording=f"{flight}.mat")


def to_csv(report: Report) -> str:
    """Keep the original time order, including excluded observations."""
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            *FIELDS,
            "predicted_esc_input_w",
            "error_w",
            "exclusion",
            "source",
            "doi",
            "licence",
            "source_terms",
            "changes",
        ]
    )
    changes = "1 s means, offset correction, right ESC tunnel prediction"
    if report.recording:
        changes += f" for {report.recording}"
    for row in report.rows:
        s = row.sample
        writer.writerow(
            [
                s.start_s,
                f"{s.airspeed_m_s:.6f}",
                f"{s.rpm:.6f}",
                f"{s.esc_input_w:.6f}",
                "" if row.predicted_w is None else f"{row.predicted_w:.6f}",
                "" if row.error_w is None else f"{row.error_w:.6f}",
                row.exclusion,
                CREDIT,
                SOURCE,
                LICENCE,
                TERMS,
                changes,
            ]
        )
    return out.getvalue()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", type=Path, help="Save the comparison with excluded seconds.")
    parser.add_argument(
        "--flight",
        choices=FLIGHTS,
        default="test",
        help="Select the authors' recording (default test). Both use the tunnel map alone.",
    )
    args = parser.parse_args(argv)
    report = check(args.flight)
    print(
        f"Cyclone right ESC input, {report.recording}, "
        f"{report.count}/{len(report.rows)} flight seconds supported. "
        f"Bias {report.bias_w:+.3f} W, RMSE {report.rmse_w:.3f} W."
    )
    print(f"{CREDIT}. {SOURCE} | CC BY 4.0. Averaged and compared by Studio.")
    if args.csv:
        with atomic_write(args.csv) as stream:
            stream.write(to_csv(report).encode("utf-8"))


if __name__ == "__main__":
    main()
