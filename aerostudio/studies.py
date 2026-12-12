"""Reproducible environmental studies for the shared electrical/thermal model."""
from __future__ import annotations

import argparse
import codecs
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import tempfile
import zipfile
from bisect import bisect_right
from copy import deepcopy
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from . import __version__, model
from .catalogue import provenance


CHANNELS = {"temp_c": ("Bay temperature", "°C"), "soc_pct": ("Battery charge", "%"),
            "unserved_w": ("Unserved electrical demand", "W")}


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


def model_fingerprint(project, *, legacy=False):
    """Fingerprint of the model inputs a study depends on (review finding SC-01).

    It covers the effective equipment ratings, solver constants and solver version, so a changed
    catalogue or solver is detected, and ignores names and number formatting. The recipe sets each
    case's ambient temperature, fault and onset, so only the duration counts from the scenario.
    """
    inputs = model.model_inputs(project, legacy=legacy)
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
    """Piecewise-linear continuous channels; unmet watts hold until the next event."""
    if field not in CHANNELS:
        raise ValueError("Unknown study channel.")
    sign = -1 if field == "soc_pct" else 1
    windows = []
    for a, b in zip(samples, samples[1:]):
        left, right = a.time_min, b.time_min
        y = sign * (getattr(a, field) - limit)
        z = sign * (getattr(b, field) - limit)
        if field == "unserved_w":
            z = y
        if y <= 0 and z <= 0:
            continue
        if (y > 0) != (z > 0):
            crossing = left + (right-left) * y / (y-z)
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
    onsets = ((0.0,) if recipe.fault == "None" else
              _axis(recipe.fault_min, 0, snapshot.scenario.duration_min, "Fault onset (min)"))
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
            cases.append(Case(f"C{len(cases)+1:02d}", scenario, run,
                              tuple(sorted(windows, key=lambda w: (w.start_min, w.condition))), has_storage))
    return Study(snapshot, replace(recipe, ambient_c=temps, fault_min=onsets), cases,
                 _project_fingerprint(asdict(snapshot)), model_fingerprint(snapshot))


TRACE_DELIMITERS = (",", ";", "\t")
SAVE_AS_UTF8 = "Save it as CSV UTF-8 and import it again."
TRACE_NUMBER = re.compile(r"[+-]?(?:\d+[.,]?\d*|[.,]\d+)(?:[eE][+-]?\d+)?")  # at most one decimal mark
AMBIGUOUS_COMMA = re.compile(r"[+-]?(?!0,)\d{1,3},\d{3}")  # 1,234 could be 1234 or 1.234


def _trace_text(raw):
    """Decode a bench trace, or say how to save it so that it can be read (review finding SC-03)."""
    if raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):  # Excel's "Unicode Text" format
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            raise ValueError(f"The trace is not valid UTF-16 text. {SAVE_AS_UTF8}") from None
    if b"\x00" in raw[:4096]:
        raise ValueError(f"The trace looks like UTF-16 text without a byte-order mark. {SAVE_AS_UTF8}")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"The trace is not UTF-8 text: byte {error.start + 1} is 0x{raw[error.start]:02X}, which "
                         f"suggests a Windows code page. {SAVE_AS_UTF8}") from None


def _trace_reader(text, field):
    """A CSV reader past the header row, with its delimiter and stripped column names.

    The delimiter is the first of comma, semicolon and tab whose header row names both columns.
    """
    widest = []
    for delimiter in TRACE_DELIMITERS:
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        try:
            header = next((row for row in reader if any(cell.strip() for cell in row)), [])
        except csv.Error:
            continue
        names = [cell.strip() for cell in header]
        if {"time_min", field} <= set(names):
            return reader, delimiter, names
        widest = max(widest, names, key=len)
    found = ", ".join(name for name in widest if name) or "no column names"
    hint = " Convert time_s to minutes in a time_min column." if "time_s" in widest else ""
    raise ValueError(f"The trace needs columns named time_min and {field}; its header row has {found}.{hint}")


def _decimal_comma(reader, columns):
    """Whether a tab-separated trace writes decimal commas, decided once for the whole file (SC-10).

    Excel's Unicode Text export writes the Windows decimal mark, such as 21,5 in German or French.
    Only numbers in the imported columns count. A '.' shows a decimal point. A comma shows a decimal
    comma unless it could also separate thousands: it can in 1,234, but not in 21,5, 1,2345 or 0,125.
    A file that mixes '.' and ',', or whose only commas are like 1,234, is rejected.
    """
    point = comma = ambiguous = None
    proven = False
    try:
        for row in reader:
            for name, index in columns:
                cell = row[index].strip() if index < len(row) else ""
                if not TRACE_NUMBER.fullmatch(cell):
                    continue  # read_trace rejects it, whatever the decimal mark
                if "." in cell:
                    point = point or (reader.line_num, cell)
                elif "," in cell:
                    comma = comma or (reader.line_num, cell)
                    if not AMBIGUOUS_COMMA.fullmatch(cell):
                        proven = True
                    elif not ambiguous:
                        ambiguous = reader.line_num, name, cell
    except csv.Error:
        pass  # read_trace reports the line that cannot be read
    if point and comma:
        (line, first), (later, second) = sorted((point, comma), key=lambda found: found[0])
        raise ValueError(f"The trace mixes '.' and ',' in its numbers: '{first}' on CSV line {line} and '{second}' "
                         f"on CSV line {later}. Use one decimal mark throughout, without thousands separators.")
    if ambiguous and not proven:
        line, name, cell = ambiguous
        raise ValueError(f"On CSV line {line}, {name} is '{cell}', which could mean {cell.replace(',', '')} or "
                         f"{cell.replace(',', '.')}. Remove any thousands separators. If the comma is the decimal "
                         "mark, save the file with semicolons as the separator.")
    return proven


def _reading(cell, decimal_comma):
    text = cell.strip()
    if decimal_comma and text.count(",") == 1 and "." not in text:
        text = text.replace(",", ".")
    return float(text)


def read_trace(path, field):
    """Read (time_min, value) pairs from a bench recording.

    Columns may be separated by commas, semicolons or tabs. Lines starting with # and rows of empty
    cells are skipped, and unnamed columns are ignored. A file separated by semicolons or tabs, such
    as Excel's Unicode Text, may use decimal commas. A tab-separated file must use one decimal mark
    throughout, and a value such as 1,234 there needs another, such as 21,5, to show that the comma
    is decimal. The file must be UTF-8, or UTF-16 with a byte-order mark.
    """
    if field not in CHANNELS:
        raise ValueError("Unknown measurement channel.")
    with Path(path).open("rb") as file:
        raw = file.read(4_000_001)
    if len(raw) > 4_000_000:
        raise ValueError("Trace exceeds 4 MB.")
    # Blank comment lines rather than removing them, so that messages give the right line numbers.
    text = "\n".join("" if line.lstrip().startswith("#") else line for line in _trace_text(raw).split("\n"))
    reader, delimiter, names = _trace_reader(text, field)
    named = [name for name in names if name]
    repeated = sorted({name for name in named if named.count(name) > 1})
    if repeated:
        raise ValueError(f"The trace header names {', '.join(repeated)} more than once.")
    columns = (("time_min", names.index("time_min")), (field, names.index(field)))
    decimal_comma = delimiter == ";"  # in a semicolon-separated file a comma is a decimal mark
    if delimiter == "\t":  # a first pass over the rows decides once for the whole file
        decimal_comma = _decimal_comma(_trace_reader(text, field)[0], columns)
    result = []
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            if any(cell.strip() for cell in row[len(names):]):
                hint = " If the file uses decimal commas, separate its columns with semicolons." if delimiter == "," else ""
                raise ValueError(f"Line {reader.line_num} has more values than the header has columns.{hint}")
            values = []
            for name, index in columns:
                cell = row[index].strip() if index < len(row) else ""
                try:
                    values.append(_reading(cell, decimal_comma))
                except ValueError:
                    shown = f"'{cell}'" if cell else "an empty cell"
                    raise ValueError(f"Expected a number for {name} on CSV line {reader.line_num}, "
                                     f"found {shown}.") from None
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
    if field not in CHANNELS:
        raise ValueError("Unknown measurement channel.")
    if field == "soc_pct" and not case.has_storage:
        raise ValueError("This configuration has no connected battery.")
    samples = case.run.samples
    times = [s.time_min for s in samples]
    trace = tuple((float(t), float(v)) for t, v in trace)
    rows = []
    for t, measured in trace:
        if not times[0] <= t <= times[-1]:
            continue
        i = bisect_right(times, t) - 1
        value = getattr(samples[i], field)
        if i+1 < len(samples) and field != "unserved_w":
            f = (t - times[i]) / (times[i+1] - times[i])
            value += f * (getattr(samples[i+1], field) - value)
        rows.append((t, measured, value, value-measured))
    if len(rows) < 2:
        raise ValueError("At least two measured samples must fall within the run.")
    residuals = [row[3] for row in rows]
    return Match(tuple(rows), math.hypot(*(e / math.sqrt(len(rows)) for e in residuals)),
                 math.fsum(e / len(rows) for e in residuals), len(trace)-len(rows), tuple(trace))


def _write_csv(archive, name, headers, rows):
    with archive.open(name, "w") as stream, io.TextIOWrapper(stream, encoding="utf-8", newline="") as file:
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
            parameters[key] = {"installed_value": value, "catalogue": asdict(record)}
        entry = {"id": part.id, "label": part.label, "kind": part.kind,
                 "connected": part.enabled, "source": source.title, "url": source.url,
                 "parameters": parameters}
        if part.enabled and (profile := model.installed_profile(effective)) is not None:
            entry["battery_profile"] = asdict(profile)
        evidence.append(entry)
    return evidence


def export_study(study, path, comparison=None):
    """Atomic portable bundle. A settings file plus the aircraft file reproduce every run."""
    target = Path(path)
    with tempfile.NamedTemporaryFile(prefix=".study-", suffix=".tmp", dir=target.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED) as z:
            def write_json(name, data):
                z.writestr(name, json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n")
            write_json("aircraft.json", {"schema_version": model.SCHEMA_VERSION, **asdict(study.aircraft)})
            write_json("installed_equipment.json", _installed_evidence(study.aircraft))
            settings = {"format": "aerostudio.study.v1", "studio_version": __version__,
                        "aircraft_schema_version": model.SCHEMA_VERSION,
                        "solver_version": model.SOLVER_VERSION,
                        "project_hash": study.fingerprint, "model_fingerprint": study.model_fingerprint,
                        "recipe": asdict(study.recipe)}
            if comparison:
                settings["bench_trace"] = {"case": comparison[0], "channel": comparison[1]}
            warnings = {case.key: case.run.battery_warnings for case in study.cases if case.run.battery_warnings}
            if warnings:
                settings["battery_warnings"] = warnings
            write_json("study.json", settings)
            _write_csv(z, "cases.csv", ["case", "ambient_c", "fault", "fault_min", "duration_min",
                                        "peak_temp_c", "final_soc_pct", "energy_unserved_wh", "storage_present"],
                       ((c.key, c.scenario.ambient_c, c.scenario.fault, c.scenario.fault_min,
                         c.scenario.duration_min, c.run.peak_temp_c, c.run.final_soc_pct if c.has_storage else "",
                         c.run.energy_unserved_wh, c.has_storage) for c in study.cases))
            _write_csv(z, "intervals.csv", ["case", "channel", "start_min", "end_min", "duration_min"],
                       ((c.key, w.condition, w.start_min, w.end_min, w.end_min-w.start_min)
                        for c in study.cases for w in c.intervals))
            names = [f.name for f in fields(model.Sample)]
            _write_csv(z, "samples.csv", ["case", *names],
                       ((c.key, *(getattr(s, key) if key != "soc_pct" or c.has_storage else "" for key in names))
                        for c in study.cases for s in c.run.samples))
            if comparison:
                case_key, field, match = comparison
                _write_csv(z, "bench.csv", ["time_min", field], match.observations)
                _write_csv(z, "measurement_comparison.csv", ["case", "time_min", f"measured_{field}",
                                                             f"predicted_{field}", f"residual_{field}"],
                           ((case_key, *row) for row in match.rows))
                write_json("comparison.json", {"case": case_key, "channel": field, "unit": CHANNELS[field][1],
                                               "rmse": match.rmse, "mean_model_minus_measured": match.bias,
                                               "excluded_samples": match.excluded})
        os.replace(temp, target)
    finally:
        temp.unlink(missing_ok=True)


def _changed_ratings(path, project):
    """Readable lines for installed values that differ from an exported installed_equipment.json."""
    try:
        recorded = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        before = {(entry["id"], key): item["installed_value"]
                  for entry in recorded for key, item in entry["parameters"].items()}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return []  # no readable record of the exported ratings
    def show(value):
        return f"{value:g}" if isinstance(value, (int, float)) and not isinstance(value, bool) else str(value)

    lines = []
    for entry in _installed_evidence(project):
        for key, item in entry["parameters"].items():
            old, new = before.get((entry["id"], key)), item["installed_value"]
            if old is not None and old != new:
                lines.append(f"{entry['label']} {key}: {show(old)} -> {show(new)} {item['catalogue']['unit']}")
    return lines


SUMMARY_COLUMNS = (("peak_temp_c", "°C"), ("final_soc_pct", "%"), ("energy_unserved_wh", "Wh"))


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
                difference = abs(float(row[column]) - getattr(case.run, column))
                if worst is None or difference > worst[0]:
                    worst = (difference, case.key, column, unit)
    except FileNotFoundError:
        return ""  # only the aircraft and settings were extracted
    except (OSError, ValueError, KeyError, csv.Error):
        return "The exported cases.csv could not be compared with the repeated cases."
    if exported:
        return "The exported cases.csv lists cases that the repeated study does not."
    if worst is None or worst[0] == 0:
        cases = "The repeated case matches" if len(study.cases) == 1 else f"All {len(study.cases)} cases match"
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
        ideal = model._simulate_ideal(case.scenario, specs, model.THERMAL_CAPACITY_J_K, model.PASSIVE_COOLING_W_K)
        if any(not close(getattr(ideal, name), getattr(case.run, name)) for name, _ in SUMMARY_COLUMNS):
            return False
        before, after = distinct_samples(ideal), distinct_samples(case.run)
        if len(before) != len(after) or any(
            not close(getattr(a, name), getattr(b, name))
            for a, b in zip(before, after) for name in sample_fields
        ):
            return False
    return True


def main():
    parser = argparse.ArgumentParser(description="Repeat an exported AeroSystems Studio study.")
    parser.add_argument("aircraft", type=Path)
    parser.add_argument("settings", type=Path, help="study.json from an exported study")
    parser.add_argument("output", type=Path, help="destination .zip")
    args = parser.parse_args()
    try:
        inputs = json.loads(args.settings.read_text(encoding="utf-8-sig"))
        if not isinstance(inputs, dict) or inputs.get("format") != "aerostudio.study.v1":
            raise ValueError("Unsupported study format.")
        aircraft_version = inputs.get("aircraft_schema_version", 1)
        if type(aircraft_version) is not int or aircraft_version not in (1, model.SCHEMA_VERSION):
            raise ValueError("Unsupported study aircraft file version.")
        project = model.load_project(args.aircraft)
        study = run_study(project, Recipe(**inputs["recipe"]))
        recorded = inputs.get("model_fingerprint")
        legacy_model = (recorded is not None and recorded != study.model_fingerprint
                        and recorded == model_fingerprint(project, legacy=True))
        model_changed = recorded is not None and recorded != study.model_fingerprint
        changes = "".join(f"\n  {line}" for line in (
            _changed_ratings(args.settings.parent / "installed_equipment.json", study.aircraft) if model_changed else ()))
        repeated_hash = study.fingerprint
        if aircraft_version == 1:
            legacy_data = model.legacy_project_data(project)
            repeated_hash = _project_fingerprint(legacy_data) if legacy_data is not None else None
        if repeated_hash is None or inputs.get("project_hash") != repeated_hash:
            if recorded == study.model_fingerprint or legacy_model and _legacy_results_match(study):
                raise ValueError("The aircraft file differs from the exported one, but not in anything the results "
                                 "depend on: only in names, IDs, number formatting, load worksheet settings, or "
                                 "the scenario's ambient temperature and fault, which each study case sets. "
                                 "Use the aircraft.json from the study to repeat it exactly.")
            raise ValueError("Aircraft configuration differs from the exported study." + changes)
        notes = []
        if legacy_model or recorded is None:
            if not _legacy_results_match(study):
                raise ValueError("The study's results cannot be repeated because the installed battery profiles "
                                 "change its solver 1 results. Run a new study to use the current battery model.")
        if legacy_model:
            notes.append("Solver 1 was used to export this study. Its results match the current solver.")
        elif recorded is None:
            notes.append("This study was exported before model fingerprints, so changed equipment ratings "
                         "or solver constants cannot be detected.")
        elif model_changed:
            raise ValueError("Equipment ratings, solver constants or the solver version differ from those that "
                             "produced the study, or battery discharge evidence has changed. Its results cannot "
                             "be repeated." + changes)
        if inputs.get("studio_version") != __version__:
            notes.append(f"The study was exported by Studio {inputs.get('studio_version', 'of unknown version')}; "
                         f"this is Studio {__version__}.")
        protected = [args.aircraft.resolve(), args.settings.resolve()]
        comparison = None
        if "bench_trace" in inputs:
            bench = inputs["bench_trace"]
            trace_path = args.settings.parent / "bench.csv"
            protected.append(trace_path.resolve())
            case = next((c for c in study.cases if c.key == bench["case"]), None)
            if case is None:
                raise ValueError("Bench trace refers to an unknown case.")
            field = bench["channel"]
            comparison = case.key, field, match_trace(case, field, read_trace(trace_path, field))
        if args.output.resolve() in protected:
            raise ValueError("Choose an output path distinct from the inputs.")
        export_study(study, args.output, comparison)
        for note in notes:
            print(f"Note: {note}", file=sys.stderr)
        print(f"Exported {len(study.cases)} cases for {study.aircraft.name}.")
        report = _reproduction_report(args.settings.parent / "cases.csv", study)
        if report:
            print(report)
    except (OSError, ValueError, TypeError, KeyError, csv.Error) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
