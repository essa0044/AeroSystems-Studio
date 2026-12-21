"""Reproducible environmental studies for the shared electrical/thermal model."""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import math
import sys
import time
import zipfile
from bisect import bisect_right
from copy import deepcopy
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from . import __version__, csv_import, measured_import, model
from .atomic_file import atomic_write
from .catalogue import provenance


CHANNELS = {
    "temp_c": ("Bay temperature", "°C"),
    "soc_pct": ("Battery charge", "%"),
    "unserved_w": ("Unserved electrical demand", "W"),
}
MAX_TRACE_BYTES = 4_000_000


@dataclass(frozen=True)
class Recipe:
    ambient_c: tuple[float, ...]
    fault_min: tuple[float, ...]
    fault: str = "Generator outage"
    max_temp_c: float = 45
    min_soc_pct: float = 20


@dataclass(frozen=True)
class Interval:
    condition: str
    start_min: float
    end_min: float


@dataclass
class Case:
    key: str
    scenario: model.Scenario
    run: model.Run
    intervals: tuple[Interval, ...]
    has_storage: bool


@dataclass
class Study:
    aircraft: model.Project
    recipe: Recipe
    cases: list[Case]
    fingerprint: str  # of the aircraft file: the project's identity, including its names
    model_fingerprint: str = ""  # of the model inputs: ratings, constants and solver version


def model_fingerprint(project, *, legacy=False, solver=None):
    """Fingerprint of the model inputs a study depends on (review finding SC-01).

    It covers the effective equipment ratings, solver constants and solver version, so a changed
    catalogue or solver is detected, and ignores names and number formatting. The recipe sets each
    case's ambient temperature, fault and onset, so only the duration counts from the scenario.
    `solver` gives the fingerprint an earlier solver gave the same project: solver 1, as `legacy`,
    without battery profiles, and solver 2 with the inputs of solver 3.
    """
    inputs = model.model_inputs(project, legacy=legacy or solver == 1)
    if solver is not None:
        inputs["solver_version"] = solver
    inputs["scenario"] = {"duration_min": inputs["scenario"]["duration_min"]}
    return hashlib.sha256(json.dumps(inputs, sort_keys=True).encode()).hexdigest()[:10]


def _project_fingerprint(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()[:10]


def _finite(x, lower, upper):
    return type(x) in (float, int) and lower <= x <= upper


def _axis(values, lower, upper, label):
    if not isinstance(values, (tuple, list)) or not 1 <= len(values) <= 8:
        raise ValueError(f"{label} needs 1–8 distinct values.")
    if not all(_finite(v, lower, upper) for v in values):
        raise ValueError(f"{label} must be between {lower:g} and {upper:g}.")
    if len(set(values)) != len(values):
        raise ValueError(f"{label} contains a repeated value.")
    return tuple(values)


def intervals(samples, field, limit):
    """Piecewise-linear continuous channels; unmet watts hold until the next event.

    Unmet watts open an interval only above the limit plus model.BALANCE_TOLERANCE_W, so a deficit that exceeds
    the battery limit by a rounding residue is not unserved demand (review finding SC-06).
    """
    if field not in CHANNELS:
        raise ValueError("Unknown study channel.")
    sign = -1 if field == "soc_pct" else 1
    windows = []
    for a, b in zip(samples, samples[1:]):
        left, right = a.time_min, b.time_min
        y = sign * (getattr(a, field) - limit)
        z = sign * (getattr(b, field) - limit)
        if field == "unserved_w":
            if y <= model.BALANCE_TOLERANCE_W:
                continue
            z = y
        if y <= 0 and z <= 0:
            continue
        if (y > 0) != (z > 0):
            crossing = left + (right - left) * y / (y - z)
            if y > 0:
                right = crossing
            else:
                left = crossing
        if right <= left:
            continue
        if windows and windows[-1].end_min == left:
            windows[-1] = replace(windows[-1], end_min=right)
        else:
            windows.append(Interval(field, left, right))
    return windows


def run_study(project, recipe):
    snapshot = deepcopy(project)
    static = model.analyze(snapshot)
    temps = _axis(recipe.ambient_c, -80, 80, "Ambient temperature (°C)")
    if recipe.fault not in model.FAULTS:
        raise ValueError("Unknown fault.")
    onsets = (
        (0.0,)
        if recipe.fault == "None"
        else _axis(recipe.fault_min, 0, snapshot.scenario.duration_min, "Fault onset (min)")
    )
    if not _finite(recipe.max_temp_c, -80, 250) or not _finite(recipe.min_soc_pct, 0, 100):
        raise ValueError("Temperature limit must be −80 to 250 °C and reserve must be 0 to 100%.")
    cases = []
    has_storage = static.battery_wh > 0
    for t in temps:
        for onset in onsets:
            scenario = replace(snapshot.scenario, fault=recipe.fault, ambient_c=t, fault_min=onset)
            run = model.simulate(replace(snapshot, scenario=scenario))
            windows = intervals(run.samples, "temp_c", recipe.max_temp_c)
            if has_storage:
                windows += intervals(run.samples, "soc_pct", recipe.min_soc_pct)
            windows += intervals(run.samples, "unserved_w", 0)
            cases.append(
                Case(
                    f"C{len(cases) + 1:02d}",
                    scenario,
                    run,
                    tuple(sorted(windows, key=lambda w: (w.start_min, w.condition))),
                    has_storage,
                )
            )
    return Study(
        snapshot,
        replace(recipe, ambient_c=temps, fault_min=onsets),
        cases,
        model.project_fingerprint(snapshot),
        model_fingerprint(snapshot),
    )


def _trace_reader(text, field):
    """A CSV reader past the header row, with its delimiter and stripped column names.

    The delimiter is the first of comma, semicolon and tab whose header row names both columns.
    """
    reader, delimiter, names = csv_import.read_header(
        text, lambda names: {"time_min", field} <= set(names)
    )
    if reader is None:
        found = ", ".join(name for name in names if name) or "no column names"
        hint = " Convert time_s to minutes in a time_min column." if "time_s" in names else ""
        raise ValueError(
            f"The trace needs columns named time_min and {field}; its header row has {found}.{hint}"
        )
    return reader, delimiter, names


def read_trace(path, field):
    """Read (time_min, value) pairs from a bench recording.

    Columns may be separated by commas, semicolons or tabs. Lines starting with # and rows of empty
    cells are skipped, and unnamed columns are ignored. A file separated by semicolons or tabs, such
    as Excel's Unicode Text, may use decimal commas, with one decimal mark throughout. In a
    tab-separated file a value such as 1,234 needs another, such as 21,5, to show that the comma is
    decimal. The file must be UTF-8, or UTF-16 with a byte-order mark.
    """
    if field not in CHANNELS:
        raise ValueError("Unknown measurement channel.")
    with Path(path).open("rb") as file:  # read(MAX_TRACE_BYTES + 1) allocates 4 MB for any file
        raw = measured_import.read_limited(file, MAX_TRACE_BYTES)
    return parse_trace(raw, field)


def parse_trace(raw, field):
    """Read (time_min, value) pairs from the bytes of a bench recording, as read_trace() reads its file."""
    if field not in CHANNELS:
        raise ValueError("Unknown measurement channel.")
    if len(raw) > MAX_TRACE_BYTES:
        raise ValueError("Trace exceeds 4 MB.")
    # Blank comment lines rather than removing them, so that messages give the right line numbers.
    text = "\n".join(
        "" if line.lstrip().startswith("#") else line for line in csv_import.decode(raw).split("\n")
    )
    reader, delimiter, names = _trace_reader(text, field)
    named = [name for name in names if name]
    repeated = sorted({name for name in named if named.count(name) > 1})
    if repeated:
        raise ValueError(f"The trace header names {', '.join(repeated)} more than once.")
    columns = (("time_min", names.index("time_min")), (field, names.index(field)))
    # A file separated by semicolons or tabs is read twice: a first pass decides once for the whole file.
    decimal_comma = csv_import.uses_decimal_comma(delimiter, _trace_reader(text, field)[0], columns)
    result = []
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if any(cell.strip() for cell in row[len(names) :]):
                hint = (
                    " If the file uses decimal commas, separate its columns with semicolons."
                    if delimiter == ","
                    else ""
                )
                raise ValueError(
                    f"Line {reader.line_num} has more values than the header has columns.{hint}"
                )
            values = []
            for name, index in columns:
                cell = row[index].strip() if index < len(row) else ""
                try:
                    values.append(csv_import.reading(cell, decimal_comma))
                except ValueError:
                    shown = f"'{cell}'" if cell else "an empty cell"
                    raise ValueError(
                        f"Expected a number for {name} on CSV line {reader.line_num}, "
                        f"found {shown}."
                    ) from None
            t, value = values
            if not math.isfinite(t) or not math.isfinite(value) or result and t <= result[-1][0]:
                raise ValueError(f"Line {reader.line_num} needs finite values and increasing time.")
            if field == "soc_pct" and not 0 <= value <= 100:
                raise ValueError(f"Charge on line {reader.line_num} must be 0 to 100 percent.")
            result.append((t, value))
    except csv.Error as error:
        raise ValueError(f"CSV line {reader.line_num} could not be read: {error}.") from None
    if len(result) < 2:
        raise ValueError("Provide at least two measured samples.")
    return result


@dataclass(frozen=True)
class Match:
    rows: tuple  # (time_min, measured, predicted, predicted - measured)
    rmse: float
    bias: float
    excluded: int
    observations: tuple


def match_trace(case, field, trace):
    return match_run_trace(case.run, field, trace, has_storage=case.has_storage)


def match_run_trace(run, field, trace, *, has_storage):
    """Compare bench observations with one deterministic run at the measured timestamps."""
    if field not in CHANNELS:
        raise ValueError("Unknown measurement channel.")
    if field == "soc_pct" and not has_storage:
        raise ValueError("This configuration has no connected battery.")
    samples = run.samples
    times = [s.time_min for s in samples]
    trace = tuple((float(t), float(v)) for t, v in trace)
    rows = []
    for t, measured in trace:
        if not times[0] <= t <= times[-1]:
            continue
        i = bisect_right(times, t) - 1
        value = getattr(samples[i], field)
        if i + 1 < len(samples) and field != "unserved_w":
            f = (t - times[i]) / (times[i + 1] - times[i])
            value += f * (getattr(samples[i + 1], field) - value)
        rows.append((t, measured, value, value - measured))
    if len(rows) < 2:
        raise ValueError("At least two measured samples must fall within the run.")
    residuals = [row[3] for row in rows]
    return Match(
        tuple(rows),
        math.hypot(*(e / math.sqrt(len(rows)) for e in residuals)),
        math.fsum(e / len(rows) for e in residuals),
        len(trace) - len(rows),
        tuple(trace),
    )


def _zip_entry(archive, name, date_time=(1980, 1, 1, 0, 0, 0)):
    """A bundle entry that unzips as a regular file readable by everyone (0644), wherever it was made (SC-09).

    CPython stores each entry as 0600, and on Windows as an MS-DOS file; Unix attributes (create_system 3) and an
    explicit mode give the same entry from every platform. The default date is the one `ZipFile.open()` gives.
    """
    entry = zipfile.ZipInfo(name, date_time)
    entry.create_system = 3
    entry.external_attr = 0o100644 << 16
    entry.compress_type = archive.compression
    return entry


def _write_csv(archive, name, headers, rows):
    with (
        archive.open(_zip_entry(archive, name), "w") as stream,
        io.TextIOWrapper(stream, encoding="utf-8", newline="") as file,
    ):
        writer = csv.writer(file)
        writer.writerow(headers)
        writer.writerows(rows)


def _installed_evidence(project):
    evidence = []
    for part in project.components:
        source = provenance(part.kind)
        effective = model.effective_spec(part)
        parameters = {}
        for key, record in source.fields.items():
            value = part.station_m if key == "station_m" else getattr(effective, key)
            # Mark a value the project supplies, so a reader does not credit it to the catalogue source (SC-08).
            basis = {"basis": "project override"} if value != record.value else {}
            if basis and part.override_note:  # the component's source for its overrides
                basis["note"] = part.override_note
            parameters[key] = {"installed_value": value, **basis, "catalogue": asdict(record)}
        entry = {
            "id": part.id,
            "label": part.label,
            "kind": part.kind,
            "connected": part.enabled,
            "source": source.title,
            "url": source.url,
            "parameters": parameters,
        }
        if part.enabled and (profile := model.installed_profile(effective)) is not None:
            entry["battery_profile"] = asdict(profile)
        evidence.append(entry)
    return evidence


def export_study(study, path, comparison=None):
    """Atomic portable bundle. A settings file plus the aircraft file reproduce every run."""
    with atomic_write(path) as handle:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as z:

            def write_json(name, data):
                z.writestr(
                    _zip_entry(z, name, time.localtime()[:6]),
                    json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                )

            aircraft_schema, aircraft = model.saved_fields(
                study.aircraft
            )  # schema 3 only with a note (SC-08)
            write_json("aircraft.json", {"schema_version": aircraft_schema, **aircraft})
            write_json("installed_equipment.json", _installed_evidence(study.aircraft))
            settings = {
                "format": "aerostudio.study.v1",
                "studio_version": __version__,
                "aircraft_schema_version": aircraft_schema,
                "solver_version": model.SOLVER_VERSION,
                "project_hash": study.fingerprint,
                "model_fingerprint": study.model_fingerprint,
                "recipe": asdict(study.recipe),
            }
            if comparison:
                settings["bench_trace"] = {"case": comparison[0], "channel": comparison[1]}
            warnings = {
                case.key: case.run.battery_warnings
                for case in study.cases
                if case.run.battery_warnings
            }
            if warnings:
                settings["battery_warnings"] = warnings
            write_json("study.json", settings)
            _write_csv(
                z,
                "cases.csv",
                [
                    "case",
                    "ambient_c",
                    "fault",
                    "fault_min",
                    "duration_min",
                    "peak_temp_c",
                    "final_soc_pct",
                    "energy_unserved_wh",
                    "storage_present",
                ],
                (
                    (
                        c.key,
                        c.scenario.ambient_c,
                        c.scenario.fault,
                        c.scenario.fault_min,
                        c.scenario.duration_min,
                        c.run.peak_temp_c,
                        c.run.final_soc_pct if c.has_storage else "",
                        c.run.energy_unserved_wh,
                        c.has_storage,
                    )
                    for c in study.cases
                ),
            )
            _write_csv(
                z,
                "intervals.csv",
                ["case", "channel", "start_min", "end_min", "duration_min"],
                (
                    (c.key, w.condition, w.start_min, w.end_min, w.end_min - w.start_min)
                    for c in study.cases
                    for w in c.intervals
                ),
            )
            names = [f.name for f in fields(model.Sample)]
            _write_csv(
                z,
                "samples.csv",
                ["case", *names],
                (
                    (
                        c.key,
                        *(
                            getattr(s, key) if key != "soc_pct" or c.has_storage else ""
                            for key in names
                        ),
                    )
                    for c in study.cases
                    for s in c.run.samples
                ),
            )
            if comparison:
                case_key, field, match = comparison
                _write_csv(z, "bench.csv", ["time_min", field], match.observations)
                _write_csv(
                    z,
                    "measurement_comparison.csv",
                    [
                        "case",
                        "time_min",
                        f"measured_{field}",
                        f"predicted_{field}",
                        f"residual_{field}",
                    ],
                    ((case_key, *row) for row in match.rows),
                )
                write_json(
                    "comparison.json",
                    {
                        "case": case_key,
                        "channel": field,
                        "unit": CHANNELS[field][1],
                        "rmse": match.rmse,
                        "mean_model_minus_measured": match.bias,
                        "excluded_samples": match.excluded,
                    },
                )


def _changed_ratings(read, project):
    """Readable lines for installed values that differ from an exported installed_equipment.json.

    `read` returns the parsed file; when it fails or returns something else, there is nothing to name.
    """
    try:
        recorded = read()
        before = {
            (entry["id"], key): item["installed_value"]
            for entry in recorded
            for key, item in entry["parameters"].items()
        }
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return []  # no readable record of the exported ratings

    def show(value, full=False):
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            return repr(value) if full else f"{value:g}"
        return str(value)

    lines = []
    for entry in _installed_evidence(project):
        for key, item in entry["parameters"].items():
            old, new = before.get((entry["id"], key)), item["installed_value"]
            if old is not None and old != new:
                # In full where :g shows both alike, as 2.8000000000000003 and 2.8 W (review finding SC-06).
                full = show(old) == show(new)
                lines.append(
                    f"{entry['label']} {key}: {show(old, full)} -> {show(new, full)} "
                    f"{item['catalogue']['unit']}"
                )
    return lines


SUMMARY_COLUMNS = (("peak_temp_c", "°C"), ("final_soc_pct", "%"), ("energy_unserved_wh", "Wh"))


def _exported_value(text):
    """A summary value of an exported cases.csv, which Studio writes as a finite number. A row shorter than its
    header gives None for the columns it lacks, and NaN would never be the largest difference (review finding
    R8-05)."""
    value = float(text) if isinstance(text, str) else math.nan
    if not math.isfinite(value):
        raise ValueError("The exported value is not a finite number.")
    return value


def _reproduction_report(path, study):
    """One line comparing the repeated case summaries with an exported cases.csv (review finding SHELL-14)."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as file:
            exported = {row["case"]: row for row in csv.DictReader(file)}
        worst = None  # (difference, case, column, unit)
        for case in study.cases:
            row = exported.pop(case.key)
            for column, unit in SUMMARY_COLUMNS:
                if column == "final_soc_pct" and not case.has_storage:
                    continue  # no battery: the export leaves charge blank
                difference = abs(_exported_value(row[column]) - getattr(case.run, column))
                if worst is None or difference > worst[0]:
                    worst = (difference, case.key, column, unit)
    except FileNotFoundError:
        return ""  # only the aircraft and settings were extracted
    except (OSError, ValueError, KeyError, csv.Error):
        return "The exported cases.csv could not be compared with the repeated cases."
    if exported:
        return "The exported cases.csv lists cases that the repeated study does not."
    if worst is None or worst[0] == 0:
        cases = (
            "The repeated case matches"
            if len(study.cases) == 1
            else f"All {len(study.cases)} cases match"
        )
        return f"{cases} the exported cases.csv exactly."
    difference, key, column, unit = worst
    return f"Largest difference from the exported cases.csv: {difference:.3g} {unit} in {key} {column}."


def _legacy_results_match(study):
    """Verify every recorded channel before accepting a solver 1 fingerprint."""

    def close(a, b):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-9)

    def distinct_samples(run):
        # A legacy pack event can fall a few floating-point ulps from a grid time.
        # Keep the right-hand state when a limit and the grid effectively coincide.
        unique = []
        for sample in run.samples:
            if unique and sample.time_min - unique[-1].time_min <= model.EVENT_TOLERANCE_MIN:
                unique[-1] = sample
            else:
                unique.append(sample)
        return unique

    specs = [model.effective_spec(part) for part in study.aircraft.components if part.enabled]
    sample_fields = [item.name for item in fields(model.Sample)]
    for case in study.cases:
        if not case.run.battery_flows_w:
            continue
        ideal = model._simulate_ideal(
            case.scenario, specs, model.THERMAL_CAPACITY_J_K, model.PASSIVE_COOLING_W_K
        )
        if any(
            not close(getattr(ideal, name), getattr(case.run, name)) for name, _ in SUMMARY_COLUMNS
        ):
            return False
        before, after = distinct_samples(ideal), distinct_samples(case.run)
        if len(before) != len(after) or any(
            not close(getattr(a, name), getattr(b, name))
            for a, b in zip(before, after)
            for name in sample_fields
        ):
            return False
    return True


def _residue_cases(study):
    """The keys of the cases whose results the balance tolerance of solver 3 changes (review finding SC-06).

    In them generation and demand differ by a rounding residue no larger than model.BALANCE_TOLERANCE_W, to which
    earlier solvers gave a battery flow or unmet demand, or unmet demand is such a residue, for which their intervals()
    opened an unserved-demand interval. Elsewhere solvers 2 and 3 give the same results to the last bit.
    """
    tolerance = model.BALANCE_TOLERANCE_W
    specs = [model.effective_spec(part) for part in study.aircraft.components if part.enabled]
    keys = []
    for case in study.cases:
        buses = (model.bus_state(specs, "None"), model.bus_state(specs, case.scenario.fault))
        if any(0 < abs(bus.generation - bus.demand) <= tolerance for bus in buses) or any(
            0 < sample.unserved_w <= tolerance for sample in case.run.samples
        ):
            keys.append(case.key)
    return keys


def _solver_change(study, solver):
    """Why this Studio's solver repeats a study of solver 1 or 2 with other results, or "" when they are the same."""
    if solver == 1 and not _legacy_results_match(study):
        return (
            "the installed battery profiles change its solver 1 results. Run a new study to use the "
            "current battery model."
        )
    if keys := _residue_cases(study):
        return (
            f"solver {model.SOLVER_VERSION} ignores rounding residues of up to "
            f"{model.BALANCE_TOLERANCE_W:g} W in the bus balance and in unserved demand (review finding "
            f"SC-06), which changes its solver {solver} results in {', '.join(keys)}. Run a new study to "
            "use the current solver."
        )
    return ""


def _settings_version(inputs):
    """The aircraft schema version of a parsed study.json, after checking it is a study this Studio repeats."""
    if not isinstance(inputs, dict) or inputs.get("format") != "aerostudio.study.v1":
        raise ValueError("Unsupported study format.")
    aircraft_version = inputs.get("aircraft_schema_version", 1)
    if type(aircraft_version) is not int or not 1 <= aircraft_version <= model.SCHEMA_VERSION:
        raise ValueError("Unsupported study aircraft file version.")
    return aircraft_version


def repeat_study(inputs, project, *, installed_equipment=None, read_bench=None):
    """Repeat an exported study in memory, with the checks `python -m aerostudio.studies` makes before it exports.

    `inputs` is the parsed study.json and `project` the study's aircraft. `installed_equipment()` returns the parsed
    installed_equipment.json, which only names changed ratings in a refusal, and `read_bench(channel)` returns the
    bundle's bench trace. Returns the study, its bench comparison or None, and notes for the reader. Raises
    ValueError, naming the setting, when the study cannot be repeated.
    """
    aircraft_version = _settings_version(inputs)
    recipe, names = inputs.get("recipe"), [item.name for item in fields(Recipe)]
    if not isinstance(recipe, dict) or not {"ambient_c", "fault_min"} <= recipe.keys() <= set(
        names
    ):
        raise ValueError(
            f"The study's recipe must be an object with the fields {', '.join(names)}; the last three "
            "may be left out."
        )
    bench = inputs.get("bench_trace")
    if "bench_trace" in inputs and (
        not isinstance(bench, dict)
        or bench.keys() != {"case", "channel"}
        or not isinstance(bench["case"], str)
        or not isinstance(bench["channel"], str)
        or bench["channel"] not in CHANNELS
    ):
        raise ValueError(
            f"The study's bench_trace must name a case and one of the channels {', '.join(CHANNELS)}."
        )
    study = run_study(project, Recipe(**recipe))
    recorded = inputs.get("model_fingerprint")
    model_changed = recorded is not None and recorded != study.model_fingerprint
    # The earlier solver whose fingerprint of this project was recorded: then only the solver differs.
    earlier = next(
        (
            solver
            for solver in (1, 2)
            if model_changed and recorded == model_fingerprint(project, solver=solver)
        ),
        None,
    )
    changes = "".join(
        f"\n  {line}"
        for line in (
            _changed_ratings(installed_equipment or (lambda: None), study.aircraft)
            if model_changed
            else ()
        )
    )
    repeated_hash = study.fingerprint
    if aircraft_version == 1:
        legacy_data = model.legacy_project_data(project)
        repeated_hash = _project_fingerprint(legacy_data) if legacy_data is not None else None
    if repeated_hash is None or inputs.get("project_hash") != repeated_hash:
        if recorded == study.model_fingerprint or earlier and not _solver_change(study, earlier):
            raise ValueError(
                "The aircraft file differs from the exported one, but not in anything the results "
                "depend on: only in names, IDs, override notes, number formatting, load worksheet settings, or "
                "the scenario's ambient temperature and fault, which each study case sets. "
                "Use the aircraft.json from the study to repeat it exactly."
            )
        raise ValueError("Aircraft configuration differs from the exported study." + changes)
    notes = []
    if earlier or recorded is None:  # a study exported before fingerprints is one of solver 1
        if reason := _solver_change(study, earlier or 1):
            raise ValueError(f"The study's results cannot be repeated because {reason}")
    if earlier:
        notes.append(
            f"Solver {earlier} was used to export this study. Its results match the current solver."
        )
    elif recorded is None:
        notes.append(
            "This study was exported before model fingerprints, so changed equipment ratings "
            "or solver constants cannot be detected."
        )
    elif model_changed:
        raise ValueError(
            "Equipment ratings, solver constants or the solver version differ from those that "
            "produced the study, or battery discharge evidence has changed. Its results cannot "
            "be repeated." + changes
        )
    if inputs.get("studio_version") != __version__:
        notes.append(
            f"The study was exported by Studio {inputs.get('studio_version', 'of unknown version')}; "
            f"this is Studio {__version__}."
        )
    comparison = None
    if "bench_trace" in inputs:
        bench = inputs["bench_trace"]
        case = next((c for c in study.cases if c.key == bench["case"]), None)
        if case is None:
            raise ValueError("Bench trace refers to an unknown case.")
        field = bench["channel"]
        if read_bench is None:
            raise ValueError("The study's bench trace is missing.")
        comparison = case.key, field, match_trace(case, field, read_bench(field))
    return study, comparison, notes


def _read_json(path):
    """A bundle's JSON file, refused with its name when it is not UTF-8 JSON."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (ValueError, RecursionError) as error:
        raise ValueError(f"{Path(path).name} is not valid UTF-8 JSON: {error}.") from None


def main():
    parser = argparse.ArgumentParser(description="Repeat an exported AeroSystems Studio study.")
    parser.add_argument("aircraft", type=Path)
    parser.add_argument("settings", type=Path, help="study.json from an exported study")
    parser.add_argument("output", type=Path, help="destination .zip")
    args = parser.parse_args()
    try:
        inputs = _read_json(args.settings)
        _settings_version(inputs)
        project = model.load_project(args.aircraft)
        folder = args.settings.parent
        study, comparison, notes = repeat_study(
            inputs,
            project,
            installed_equipment=lambda: _read_json(folder / "installed_equipment.json"),
            read_bench=lambda field: read_trace(folder / "bench.csv", field),
        )
        protected = [args.aircraft.resolve(), args.settings.resolve()]
        if comparison:
            protected.append((folder / "bench.csv").resolve())
        if args.output.resolve() in protected:
            raise ValueError("Choose an output path distinct from the inputs.")
        export_study(study, args.output, comparison)
        for note in notes:
            print(f"Note: {note}", file=sys.stderr)
        print(f"Exported {len(study.cases)} cases for {study.aircraft.name}.")
        report = _reproduction_report(folder / "cases.csv", study)
        if report:
            print(report)
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
