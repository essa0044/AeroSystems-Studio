"""Comparison of independently recorded constant-current Li-ion discharges."""

import csv
import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass, field, replace
from math import isfinite, sqrt
from pathlib import Path

import numpy as np

from . import __version__, csv_import, measured_import, model

LAB_VERSION = 1
RUN_FORMAT = "aerostudio.measured-battery.v1"
CUTOFF_V = 3.2
NOMINAL_A = 1.0
CURRENT_TOLERANCE_A = 0.05
DATA = Path(__file__).with_name("data") / "measured-battery-reference.csv"
OTHER_CELLS = Path(__file__).with_name("data") / "measured-battery-cells.csv"
SOURCE = "https://data.nasa.gov/dataset/randomized-battery-usage-2-room-temperature-random-walk"
# Dataset credit as docs/third-party-notices.md records it; the notices also give the terms.
CREDIT = (
    "NASA Ames Research Center's Randomized Battery Usage Data Set, Part 2, "
    "by Brian Bole, Chetan S. Kulkarni and Matthew Daigle"
)
TERMS = "See docs/third-party-notices.md"
NASA_RUNS = {
    "3": "NASA RW3 step 3 (30 Dec 2013, 00:42:36)",
    "5": "NASA RW3 step 5 (30 Dec 2013, 05:43:27)",
    "945": "NASA RW3 step 945 (6 Jan 2014, 01:03:45)",
    "RW4-3": "NASA RW4 step 3 (30 Dec 2013, 00:59:13)",
    "RW5-3": "NASA RW5 step 3 (29 Dec 2013, 23:37:04)",
    "RW6-6": "NASA RW6 step 6 (26 Feb 2014, 22:35:26)",
}
BASELINE_RUN = "3"
HEADER = ["time_s", "voltage_v", "current_a"]
TEMPERATURE = "temperature_c"
MAX_CSV_BYTES = 2_000_000
MAX_RUN_BYTES = 10_000_000
MAX_ROWS = 20_000
METHOD = "Piecewise-linear same-cell baseline from the earlier run, on elapsed loaded time."
OTHER_CELL_METHOD = (
    "Piecewise-linear baseline from another cell of the same set, on elapsed loaded time."
)
BOUNDS = (
    "One cell, full-charge starts, room temperature, 1.00 A discharge and 3.20 V cutoff. "
    "Comparison covers shared time only, with no extrapolation or temperature/aging adjustment. "
    "One held-out run cannot establish a prediction interval."
)
OTHER_CELL_BOUNDS = (
    "Two cells of one set, full-charge starts, room temperature, 1.00 A discharge and 3.20 V cutoff. "
    "Comparison covers shared time only, with no extrapolation or temperature/aging adjustment. "
    "One other cell cannot establish the spread between cells."
)


@dataclass(frozen=True)
class Sample:
    time_s: float
    voltage_v: float
    current_a: float
    temperature_c: float | None = None


@dataclass(frozen=True)
class Trace:
    name: str
    samples: tuple[Sample, ...]
    sha256: str
    source: str = ""
    # How each column of a unit-annotated recording became a lab column. Shown, not saved or compared.
    provenance: tuple[str, ...] = field(default=(), compare=False)

    @property
    def cutoff_s(self) -> float | None:
        for before, after in zip(self.samples, self.samples[1:]):
            if after.voltage_v <= CUTOFF_V:
                fraction = (before.voltage_v - CUTOFF_V) / (before.voltage_v - after.voltage_v)
                return before.time_s + fraction * (after.time_s - before.time_s)
        return None

    @property
    def temperature(self) -> str:
        recorded = [
            point.temperature_c for point in self.samples if point.temperature_c is not None
        ]
        if not recorded:
            return "cell temperature unrecorded"
        return f"cell sensor {min(recorded):.2f} to {max(recorded):.2f} °C"


@dataclass(frozen=True)
class Comparison:
    baseline: Trace
    measured: Trace
    common_s: float
    residual: tuple[tuple[float, float], ...]
    bias_v: float
    rmse_v: float
    max_error_v: float

    @property
    def cutoff_error_s(self) -> float | None:
        predicted = self.baseline.cutoff_s
        observed = self.measured.cutoff_s
        return None if predicted is None or observed is None else predicted - observed


def of_another_cell(result: Comparison) -> bool:
    """Whether bundled runs of two cells were compared. Two imported files are one cell's, as the CSV format asks."""
    cells = [
        trace.name.split()[1] if trace.source else None
        for trace in (result.baseline, result.measured)
    ]
    return None not in cells and cells[0] != cells[1]


def method(result: Comparison) -> str:
    return OTHER_CELL_METHOD if of_another_cell(result) else METHOD


def bounds(result: Comparison) -> str:
    return OTHER_CELL_BOUNDS if of_another_cell(result) else BOUNDS


def _trace(name, rows, sha256, source="", *, parse=float, first=2) -> Trace:
    samples = []
    for number, row in enumerate(rows, start=first):
        if len(samples) >= MAX_ROWS:
            raise ValueError(f"{name} exceeds {MAX_ROWS:,} samples.")
        try:
            t, v, a, *temperature = map(parse, row)
        except ValueError as exc:
            raise ValueError(
                f"{name}, row {number} requires numeric time, voltage, current and optional temperature."
            ) from exc
        if len(row) not in (3, 4) or not all(isfinite(x) for x in (t, v, a, *temperature)):
            raise ValueError(f"{name}, row {number} has missing, extra or non-finite fields.")
        if t < 0 or t > 18_000 or (samples and t <= samples[-1].time_s) or (not samples and t != 0):
            raise ValueError(
                f"{name}, row {number} must use increasing seconds starting at zero; limit 18,000 s."
            )
        if not 3.0 <= v <= 4.25:
            raise ValueError(f"{name}, row {number} must have 3.00–4.25 V terminal voltage.")
        if not NOMINAL_A - CURRENT_TOLERANCE_A <= a <= NOMINAL_A + CURRENT_TOLERANCE_A:
            raise ValueError(
                f"{name}, row {number} must have 0.95–1.05 A (positive discharge current)."
            )
        if temperature and not 15 <= temperature[0] <= 40:
            raise ValueError(f"{name}, row {number} is outside 15–40 °C for the cell sensor.")
        samples.append(Sample(t, v, a, *temperature))
    if len(samples) < 3 or not 3.95 <= samples[0].voltage_v <= 4.25:
        raise ValueError(
            f"{name} requires at least three samples and a full-charge loaded start (3.95–4.25 V)."
        )
    if any(point.voltage_v <= CUTOFF_V for point in samples[:-1]):
        raise ValueError(
            f"{name} must end at the cutoff crossing or earlier; remove all post-cutoff samples."
        )
    return Trace(name, tuple(samples), sha256, source)


def _lab_header(names):
    return names in (HEADER, HEADER + [TEMPERATURE])


def _annotated_trace(raw, name, header):
    """A recording whose headers carry units, such as Voltage (mV), read by measured_import.read_csv."""
    try:
        dataset = measured_import.read_csv(raw, name)
    except measured_import.HeaderError:
        dataset = None
    chosen = {}
    for column, unit in (("voltage_v", "V"), ("current_a", "A"), (TEMPERATURE, "°C")):
        matches = [signal for signal in dataset.signals if signal.unit == unit] if dataset else []
        if len(matches) > 1:
            raise ValueError(
                f"{name} has {len(matches)} columns in {unit}: "
                f"{', '.join(repr(signal.source_column) for signal in matches)}. Keep one."
            )
        chosen[column] = matches[0] if matches else None
    if not (chosen["voltage_v"] and chosen["current_a"]):
        found = ", ".join(cell or "(blank)" for cell in header) or "no column names"
        raise ValueError(
            f"{name} needs the columns time_s, voltage_v and current_a in that order, optionally "
            "followed by temperature_c, or columns named with their units, such as Time (s), "
            f"Voltage (mV) and Current (mA); its header row has {found}."
        )
    voltage = chosen["voltage_v"]
    if voltage.kind != "measured":
        raise ValueError(
            f"{name}: the lab compares measured voltage, and {voltage.source_column!r} is {voltage.kind}."
        )
    used = {column: signal for column, signal in chosen.items() if signal}
    if any(signal.times_s != voltage.times_s for signal in used.values()):
        raise ValueError(
            f"{name} needs a reading on every row in "
            f"{', '.join(repr(signal.source_column) for signal in used.values())}."
        )
    metadata = dict(dataset.metadata)
    rows = zip(voltage.times_s, *(signal.values for signal in used.values()))
    trace = _trace(name, list(rows), dataset.source_sha256, first=int(metadata["header_line"]) + 1)
    provenance = (f"time_s from {metadata['time_column']!r}",) + tuple(
        f"{column} {signal.kind}, from {signal.source_column!r}" for column, signal in used.items()
    )
    return replace(trace, provenance=provenance)


def load_csv(path: Path) -> Trace:
    """Read a recording as the trade-study bench traces are read (review finding SC-16).

    It may be UTF-8 or UTF-16 text, such as Excel's CSV UTF-8 or Unicode Text, with columns
    separated by commas, semicolons or tabs and one decimal mark for the whole file. A file without
    the lab's own header may name its columns with units, such as Time (s), Voltage (mV), Current
    (mA) and Temperature (°C), in any order; they are converted to the lab's columns (roadmap 3.2).
    """
    with path.open("rb") as stream:
        raw = stream.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError("CSV exceeds the 2 MB import limit.")
    text = csv_import.decode(raw, path.name)
    reader, delimiter, header = csv_import.read_header(text, _lab_header)
    if reader is None:
        return _annotated_trace(raw, path.name, header)
    columns = [(name, index) for index, name in enumerate(header)]
    decimal_comma = csv_import.uses_decimal_comma(
        delimiter, csv_import.read_header(text, _lab_header)[0], columns, path.name
    )
    first = reader.line_num + 1  # number rows by their line, after any blank lines above the header
    rows = []
    try:
        for number, row in enumerate(reader, start=first):
            if len(row) != len(header):
                raise ValueError(f"CSV row {number} must have {len(header)} fields.")
            if len(rows) == MAX_ROWS:
                raise ValueError(f"CSV exceeds {MAX_ROWS:,} samples.")
            rows.append(row)
    except csv.Error as error:
        raise ValueError(
            f"{path.name}, CSV line {reader.line_num} could not be read: {error}."
        ) from None
    return _trace(
        path.name,
        rows,
        hashlib.sha256(raw).hexdigest(),
        parse=lambda cell: csv_import.reading(cell, decimal_comma),
        first=first,
    )


def reference_traces() -> dict[str, Trace]:
    """The bundled NASA runs under the keys of NASA_RUNS: three of cell RW3, then the first of each other cell."""
    traces = {}
    for path in (DATA, OTHER_CELLS):
        raw = path.read_bytes().replace(b"\r\n", b"\n")
        reader = csv.reader(io.StringIO(raw.decode("ascii")))
        next(reader)
        groups = {}
        for run, *sample in reader:
            groups.setdefault(run, []).append(sample)
        sha256 = hashlib.sha256(raw).hexdigest()
        traces |= {
            run: _trace(NASA_RUNS[run], rows, sha256, SOURCE) for run, rows in groups.items()
        }
    return traces


def compare(baseline: Trace, measured: Trace) -> Comparison:
    if baseline.samples == measured.samples:
        raise ValueError("Choose distinct discharge runs for the baseline and measurement.")
    if baseline.cutoff_s is None:
        raise ValueError("The baseline must reach the 3.20 V cutoff.")
    baseline_t, baseline_v = _coordinates(baseline)
    measured_t, measured_v = _coordinates(measured)
    end = float(min(baseline_t[-1], measured_t[-1]))
    knots = np.union1d(baseline_t, measured_t)
    times = np.append(knots[knots < end], end)
    residual = np.interp(times, baseline_t, baseline_v) - np.interp(times, measured_t, measured_v)
    if not np.isfinite(residual).all():
        raise ValueError("Sample times are too close for a finite voltage comparison.")
    left, right = residual[:-1], residual[1:]
    weights = np.diff(times) / end
    # Integrate the linear residual and its square exactly over each interval.
    bias = float(np.sum(weights * (left + right) / 2))
    rmse = sqrt(float(np.sum(weights * (left**2 + left * right + right**2) / 3)))
    return Comparison(
        baseline,
        measured,
        end,
        tuple(zip(times.tolist(), residual.tolist())),
        bias,
        rmse,
        float(np.max(np.abs(residual))),
    )


def _coordinates(trace: Trace):
    times = np.array([s.time_s for s in trace.samples])
    voltage = np.array([s.voltage_v for s in trace.samples])
    cutoff = trace.cutoff_s
    if cutoff is None:
        return times, voltage
    before = times < cutoff
    return np.append(times[before], cutoff), np.append(voltage[before], CUTOFF_V)


def trace_curve(trace: Trace) -> tuple[tuple[float, float], ...]:
    time, voltage = _coordinates(trace)
    return tuple(zip(time.tolist(), voltage.tolist()))


def recipe(result: Comparison) -> str:
    # Runs of the bundled NASA traces carry the dataset credit. Like the method, bounds and saved
    # metrics, it is for readers: load_run ignores it, so files written before it was added still open.
    nasa = SOURCE in (result.baseline.source, result.measured.source)
    credit = {"data_source": {"credit": CREDIT, "url": SOURCE, "terms": TERMS}} if nasa else {}
    return (
        json.dumps(
            {
                "format": RUN_FORMAT,
                "studio_version": __version__,
                "lab_version": LAB_VERSION,
                "method": method(result),
                "bounds": bounds(result),
                **credit,
                "nominal_current_a": NOMINAL_A,
                "current_tolerance_a": CURRENT_TOLERANCE_A,
                "cutoff_v": CUTOFF_V,
                "baseline": _saved(result.baseline),
                "measured": _saved(result.measured),
                "result": {
                    "comparison_duration_s": result.common_s,
                    "bias_v": result.bias_v,
                    "rmse_v": result.rmse_v,
                    "maximum_absolute_error_v": result.max_error_v,
                    "predicted_cutoff_s": result.baseline.cutoff_s,
                    "observed_cutoff_s": result.measured.cutoff_s,
                    "predicted_minus_observed_cutoff_s": result.cutoff_error_s,
                },
            },
            indent=2,
            allow_nan=False,
        )
        + "\n"
    )


def _saved(trace):
    return {key: value for key, value in asdict(trace).items() if key != "provenance"}


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("Run JSON contains duplicate fields.")
    return fields


def _finite_json_float(value):
    number = float(value)
    if not isfinite(number):
        raise ValueError("Run JSON contains a non-finite number.")
    return number


def _run_trace(entry, role):
    if not isinstance(entry, dict) or entry.keys() != {"name", "samples", "sha256", "source"}:
        raise ValueError(f"{role} must contain a trace name, samples, checksum and source.")
    name, samples, sha256, source = (entry[key] for key in ("name", "samples", "sha256", "source"))
    model.check_name(
        name, f"{role} trace name", 255
    )  # the project file's check: a non-breaking space is fine
    if not isinstance(sha256, str) or re.fullmatch(r"[a-f0-9]{64}", sha256) is None:
        raise ValueError(f"{role} has an invalid SHA-256 checksum.")
    if source not in ("", SOURCE) or (not source and name in NASA_RUNS.values()):
        raise ValueError(f"{role} has an unrecognized or missing data source.")
    if not isinstance(samples, list) or not 3 <= len(samples) <= MAX_ROWS:
        raise ValueError(f"{role} requires 3 to {MAX_ROWS:,} samples.")
    rows = []
    fields = set(HEADER + [TEMPERATURE])
    for sample in samples:
        if not isinstance(sample, dict) or sample.keys() != fields:
            raise ValueError(
                f"{role} sample must contain time, voltage, current and cell temperature."
            )
        values = [sample[key] for key in HEADER]
        if sample[TEMPERATURE] is not None:
            values.append(sample[TEMPERATURE])
        if any(type(value) not in (int, float) for value in values) or (
            rows and len(values) != len(rows[0])
        ):
            raise ValueError(
                f"{role} requires numeric samples and a consistently available or omitted temperature."
            )
        rows.append(values)
    try:
        return _trace(name, rows, sha256, source)
    except OverflowError as exc:
        raise ValueError(f"{role} contains an out-of-range number.") from exc


def load_run(path: Path) -> Comparison:
    """Recalculate a saved experiment from its inputs and verify bundled data attribution."""
    with path.open("rb") as stream:
        raw = measured_import.read_limited(stream, MAX_RUN_BYTES)
    if len(raw) > MAX_RUN_BYTES:
        raise ValueError("Run JSON exceeds the 10 MB import limit.")
    try:
        payload = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_fields,
            parse_float=_finite_json_float,
            parse_constant=_finite_json_float,
        )
    except (UnicodeError, json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("Choose a valid UTF-8 measured battery run JSON file.") from exc
    if (
        not isinstance(payload, dict)
        or payload.get("format") != RUN_FORMAT
        or type(payload.get("lab_version")) is not int
        or payload["lab_version"] != LAB_VERSION
    ):
        raise ValueError("This measured battery run format or lab version is unsupported.")
    for key, value in (
        ("nominal_current_a", NOMINAL_A),
        ("current_tolerance_a", CURRENT_TOLERANCE_A),
        ("cutoff_v", CUTOFF_V),
    ):
        saved = payload.get(key)
        if type(saved) not in (int, float) or saved != value:
            raise ValueError(
                "The saved test conditions differ from this lab's supported current and cutoff."
            )
    baseline = _run_trace(payload.get("baseline"), "Baseline")
    measured = _run_trace(payload.get("measured"), "Measurement")
    if baseline.source or measured.source:
        references = reference_traces()
        if baseline != references.pop(BASELINE_RUN) or measured not in references.values():
            raise ValueError(
                "The run's NASA attribution does not match the bundled NASA measurements."
            )
    return compare(baseline, measured)
