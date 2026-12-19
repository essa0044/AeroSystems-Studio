"""Assignments with per-student parameters, and headless grading of a class set (roadmap item 3.5).

`python -m aerostudio.grader assign SPEC ROSTER.csv OUT_DIR` writes each student's aircraft and assignment.csv.
`python -m aerostudio.grader grade SPEC ROSTER.csv SUBMISSIONS_DIR OUT.csv` re-runs every submission (study
bundles, prediction records and reconciliation bundles) and writes a report with one row per check, and
OUT-summary.csv with one row per student. Student files are untrusted: they are read with size limits, ZIP entries
are read in memory, and nothing in them is executed. The instructor's guide is docs/grader.md.
"""

from __future__ import annotations

import argparse
import copy
import csv
import io
import json
import math
import os
import random
import re
import tempfile
import zipfile
import zlib
from dataclasses import astuple, dataclass
from decimal import Decimal
from pathlib import Path

from . import csv_import, model, predictions, reconciliation, studies
from .atomic_file import atomic_write
from .uncertainty import OUTCOMES

FORMAT = "aerostudio.assignment.v1"
MAX_SPEC_BYTES = 1_000_000
MAX_ROSTER_BYTES = 1_000_000
MAX_STUDENTS = 2000
MAX_PARAMETERS = 20
MAX_BUNDLE_BYTES = 100_000_000
MAX_BUNDLE_ENTRIES = 64
MAX_ENTRY_BYTES = 64_000_000
# The limits the Studio loaders use for the same files.
ENTRY_LIMITS = {
    "study.json": 1_000_000,
    "aircraft.json": 2_000_000,
    "installed_equipment.json": 2_000_000,
    "bench.csv": 4_000_000,
}
INPUT_ENTRIES = (
    "aircraft.json",
    "study.json",
    "bench.csv",
)  # what the re-run reads; it checks them itself
RELATIVE_TOLERANCE = 1e-9  # floating-point rounding, allowed on top of every tolerance
COLUMNS = ("student_id", "file", "check", "expected", "found", "unit", "tolerance", "status")
SUMMARY_COLUMNS = (
    "student_id",
    "files",
    "checks",
    "pass",
    "mismatch",
    "missing",
    "error",
    "result",
)
STATUSES = ("pass", "mismatch", "missing", "error")
UNKNOWN = "(no roster ID)"
DELIVERABLES = {
    "study": ("study bundle", ".zip"),
    "prediction": ("prediction record", ".json"),
    "reconciliation": ("reconciliation bundle", ".zip"),
}
_CHOICES = (
    ", ".join(f'"{name}"' for name in list(DELIVERABLES)[:-1]) + f' or "{list(DELIVERABLES)[-1]}"'
)
# The headless check's exit status (reconciliation.EXIT_STATUS): its meaning, and the status of its report row.
EXIT_MEANINGS = {
    0: (
        "every record verifies, every number matches its recomputation and every ensemble reproduces",
        "pass",
    ),
    1: ("something differs", "mismatch"),
    2: ("nothing checked differs, but the check is incomplete", "error"),
}
MAX_LISTED = 5  # findings named in the headless check's row; python -m aerostudio.reconciliation lists them all
RERUN_STATUSES = {"reproduced": "pass", "not reproduced": "mismatch", "not run": "error"}
# A bundle's statistics for each outcome, which the check recomputes exactly from the records, and their units.
STATISTICS = {
    "n": "conditions",
    "inside": "conditions",
    "bias": None,
    "rmse": None,
    "withheld_rmse": None,
}
_INDEX = reconciliation.INDEX_NAME.encode()
_LOCAL_HEADER = 30  # bytes of a ZIP member's local header before its name
SCENARIO_UNITS = {"ambient_c": "°C", "fault_min": "min", "duration_min": "min"}
COMPONENT_UNITS = {
    "mass_kg": "kg",
    "power_w": "W",
    "generation_w": "W",
    "capacity_wh": "Wh",
    "station_m": "m",
}
_EFFECTIVE = {
    "mass_kg": "mass_kg",
    "power_w": "power_w",
    "generation_w": "supply_w",
    "capacity_wh": "capacity_wh",
}
# Units of the numbers that submissions report, by column or outcome name. A tolerance names one of these or a
# parameter path. Columns such as measured_temp_c and residual_temp_c use the tolerance of their channel.
QUANTITY_UNITS = {
    "ambient_c": "°C",
    "fault_min": "min",
    "duration_min": "min",
    "peak_temp_c": "°C",
    "final_soc_pct": "%",
    "energy_unserved_wh": "Wh",
    "start_min": "min",
    "end_min": "min",
    "time_min": "min",
    "demand_w": "W",
    "supply_w": "W",
    **{name: unit for name, (_, unit) in studies.CHANNELS.items()},
    **{name: unit for name, (_, unit) in OUTCOMES.items()},
}
_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}")
_RESERVED = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{n}" for n in range(10)),
    *(f"LPT{n}" for n in range(10)),
}


@dataclass(frozen=True)
class Parameter:
    path: str
    low: float
    high: float
    step: float
    unit: str


@dataclass(frozen=True)
class Tolerance:
    absolute: float
    unit: str


@dataclass(frozen=True)
class Assignment:
    title: str
    path: Path
    aircraft_path: Path
    aircraft: model.Project
    seed: int | str
    parameters: tuple[Parameter, ...]
    deliverables: tuple[str, ...]
    tolerances: dict[str, Tolerance]


@dataclass(frozen=True)
class Row:
    """One check of the report. Expected and found are text, as the CSV holds them."""

    student_id: str
    file: str
    check: str
    expected: str
    found: str
    unit: str
    tolerance: str
    status: str


# Assignment specification ------------------------------------------------------------------------------------


def _clip(text, limit=80):
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _read(path, limit, subject):
    with Path(path).open("rb") as handle:
        raw = handle.read(limit + 1)
    if len(raw) > limit:
        raise ValueError(f"{subject} exceeds {limit // 1_000_000} MB.")
    return raw


def _is_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _component(project, identifier):
    return next((part for part in project.components if part.id == identifier), None)


def _split(path):
    group, _, rest = path.partition(".")
    if group == "scenario":
        return group, None, rest
    identifier, _, field = rest.rpartition(".")
    return group, identifier, field


def _set(project, path, value):
    group, identifier, field = _split(path)
    setattr(
        project.scenario if group == "scenario" else _component(project, identifier), field, value
    )


def _value(project, path):
    """What an aircraft carries at a parameter path: its scenario value, or a component's installed rating."""
    group, identifier, field = _split(path)
    if group == "scenario":
        return getattr(project.scenario, field)
    part = _component(project, identifier)
    if part is None:
        return None
    return (
        part.station_m
        if field == "station_m"
        else getattr(model.effective_spec(part), _EFFECTIVE[field])
    )


def _path_unit(project, path, where):
    if isinstance(path, str):
        group, identifier, field = _split(path)
        if group == "scenario" and field in SCENARIO_UNITS:
            return SCENARIO_UNITS[field]
        if group == "components" and identifier and field in COMPONENT_UNITS:
            if _component(project, identifier) is None:
                raise ValueError(f"{where}: the aircraft has no component with ID {identifier!r}.")
            return COMPONENT_UNITS[field]
    raise ValueError(
        f"{where}: 'path' must be scenario.ambient_c, scenario.fault_min, scenario.duration_min or "
        f"components.<id>.<field>, where the field is one of {', '.join(COMPONENT_UNITS)}."
    )


def _parameter(entry, number, project, earlier):
    where = f"Parameter {number}"
    if not isinstance(entry, dict):
        raise ValueError(f"{where} must be an object with path, low, high, step and unit.")
    if isinstance(entry.get("path"), str):
        where += f" ({entry['path']})"
    keys = ("path", "low", "high", "step", "unit")
    if unknown := entry.keys() - set(keys):
        raise ValueError(f"{where}: unknown field {min(unknown, key=str)!r}.")
    if missing := [key for key in keys if key not in entry]:
        raise ValueError(f"{where}: missing field {missing[0]!r}.")
    path = entry["path"]
    unit = _path_unit(project, path, where)
    if path in earlier:
        raise ValueError(f"{where}: this path is already a parameter.")
    for key in ("low", "high", "step"):
        if not _is_number(entry[key]):
            raise ValueError(f"{where}: {key!r} must be a finite number.")
    if entry["step"] <= 0:
        raise ValueError(f"{where}: 'step' must be greater than 0.")
    if entry["high"] < entry["low"]:
        raise ValueError(f"{where}: 'high' must not be below 'low'.")
    if entry["unit"] != unit:
        raise ValueError(f"{where}: 'unit' must be {unit!r}.")
    for key in ("low", "high"):
        trial = copy.deepcopy(project)
        _set(trial, path, float(entry[key]))
        try:
            model.validate(trial)
        except ValueError as exc:
            raise ValueError(
                f"{where}: {key!r} is outside what the aircraft accepts. {exc}"
            ) from None
    return Parameter(path, float(entry["low"]), float(entry["high"]), float(entry["step"]), unit)


def _tolerances(entries, parameters):
    if not isinstance(entries, dict):
        raise ValueError(
            'The field \'tolerances\' must map quantities to {"absolute": number, "unit": text}.'
        )
    units = {**QUANTITY_UNITS, **{parameter.path: parameter.unit for parameter in parameters}}
    tolerances = {}
    for name, entry in entries.items():
        where = f"tolerances.{name}"
        if name not in units:
            raise ValueError(
                f"{where}: unknown quantity. Name a parameter path or one of "
                f"{', '.join(sorted(QUANTITY_UNITS))}."
            )
        if not isinstance(entry, dict) or set(entry) != {"absolute", "unit"}:
            raise ValueError(
                f"{where} must be an object with exactly the fields 'absolute' and 'unit'."
            )
        if not _is_number(entry["absolute"]) or entry["absolute"] < 0:
            raise ValueError(f"{where}.absolute must be a finite number of at least 0.")
        if entry["unit"] != units[name]:
            raise ValueError(f"{where}.unit must be {units[name]!r}.")
        tolerances[name] = Tolerance(float(entry["absolute"]), units[name])
    return tolerances


def parse_assignment(data, path) -> Assignment:
    """Check parsed assignment content strictly. Each refusal names the field. `path` locates the aircraft."""
    path = Path(path)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f'The assignment file needs "format": "{FORMAT}".')
    names = ("format", "title", "aircraft", "seed", "parameters", "deliverables", "tolerances")
    if unknown := data.keys() - set(names):
        raise ValueError(f"Unknown assignment field {min(unknown, key=str)!r}.")
    if missing := [name for name in names if name not in data]:
        raise ValueError(f"The assignment needs the field {missing[0]!r}.")
    model.check_name(data["title"], "The field 'title'")
    aircraft = data["aircraft"]
    if (
        not isinstance(aircraft, str)
        or not aircraft.strip()
        or re.match(r"[A-Za-z]:|[/\\]", aircraft)
    ):
        raise ValueError(
            "The field 'aircraft' must be the aircraft project's path relative to the assignment file."
        )
    aircraft_path = path.parent / aircraft
    try:
        project = model.load_project(aircraft_path)
    except (OSError, ValueError) as exc:
        reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else str(exc)
        raise ValueError(
            f"The field 'aircraft' names {aircraft}, which cannot be loaded: {reason}"
        ) from None
    seed = data["seed"]
    if not (
        type(seed) is int or isinstance(seed, str) and 1 <= len(seed) <= 200 and seed.isprintable()
    ):
        raise ValueError("The field 'seed' must be a whole number or a text of 1–200 characters.")
    entries = data["parameters"]
    if not isinstance(entries, list) or not 1 <= len(entries) <= MAX_PARAMETERS:
        raise ValueError(f"The field 'parameters' must list 1–{MAX_PARAMETERS} parameters.")
    parameters = []
    for number, entry in enumerate(entries, 1):
        parameters.append(
            _parameter(entry, number, project, {parameter.path for parameter in parameters})
        )
    deliverables = data["deliverables"]
    if not isinstance(deliverables, list) or not deliverables:
        raise ValueError(f"The field 'deliverables' must list one or more of {_CHOICES}.")
    for item in deliverables:
        if not isinstance(item, str) or item not in DELIVERABLES:
            raise ValueError(
                f"The field 'deliverables' lists {_clip(repr(item))}, which is not {_CHOICES}."
            )
    if repeated := next((item for item in deliverables if deliverables.count(item) > 1), None):
        raise ValueError(f"The field 'deliverables' lists {repeated!r} twice.")
    return Assignment(
        data["title"],
        path,
        aircraft_path,
        project,
        seed,
        tuple(parameters),
        tuple(deliverables),
        _tolerances(data["tolerances"], parameters),
    )


def read_assignment_data(path):
    """An assignment file's parsed JSON, read within the size limit, before any of its fields is checked."""
    raw = _read(path, MAX_SPEC_BYTES, "The assignment file")
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError) as exc:
        raise ValueError("The assignment file must contain valid UTF-8 JSON.") from exc


def load_assignment(path) -> Assignment:
    return parse_assignment(read_assignment_data(path), path)


def parameter_paths(project) -> dict[str, str]:
    """The parameter paths an assignment can give for this aircraft, with their units: the scenario's, then each
    component's mass and station and each rating it has (an installed power, generation or capacity above 0)."""
    paths = {f"scenario.{field}": unit for field, unit in SCENARIO_UNITS.items()}
    for part in project.components:
        spec = model.effective_spec(part)
        for field, unit in COMPONENT_UNITS.items():
            if field in ("mass_kg", "station_m") or getattr(spec, _EFFECTIVE[field]) > 0:
                paths[f"components.{part.id}.{field}"] = unit
    return paths


def parameter_unit(path) -> str:
    """The unit of a parameter path's quantity, or "" for text that names none."""
    if not isinstance(path, str):
        return ""
    group, identifier, field = _split(path)
    if group == "scenario":
        return SCENARIO_UNITS.get(field, "")
    if group == "components" and identifier:
        return COMPONENT_UNITS.get(field, "")
    return ""


def aircraft_reference(aircraft, spec) -> str:
    """How an assignment saved at `spec` names its aircraft: the path relative to the assignment, with forward slashes,
    which Windows reads too."""
    try:
        relative = os.path.relpath(Path(aircraft).resolve(), Path(spec).resolve().parent)
    except ValueError:  # Windows: another drive
        raise ValueError(
            "Save the assignment on the same drive as its aircraft: it names the aircraft by a path relative to "
            "itself."
        ) from None
    return Path(relative).as_posix()


def assignment_text(data) -> str:
    """Assignment content as JSON laid out as the examples are, with one line for each parameter and tolerance."""

    def dumps(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False)

    fields = []
    for key, value in data.items():
        if key == "parameters" and isinstance(value, list) and value:
            text = "[\n" + ",\n".join(f"    {dumps(item)}" for item in value) + "\n  ]"
        elif key == "tolerances" and isinstance(value, dict) and value:
            lines = (f"    {dumps(name)}: {dumps(entry)}" for name, entry in value.items())
            text = "{\n" + ",\n".join(lines) + "\n  }"
        else:
            text = dumps(value)
        fields.append(f"  {dumps(key)}: {text}")
    return "{\n" + ",\n".join(fields) + "\n}\n"


def save_assignment(data, path) -> Assignment:
    """Check assignment content as load_assignment() reads it from `path`, then write it there atomically. Content
    that the grader would refuse is not written, and the refusal names the field."""
    assignment = parse_assignment(data, path)
    if Path(path).resolve() == assignment.aircraft_path.resolve():
        raise ValueError("Save the assignment under another name: this file is its aircraft.")
    raw = assignment_text(data).encode("utf-8")
    if len(raw) > MAX_SPEC_BYTES:
        raise ValueError(f"The assignment file exceeds {MAX_SPEC_BYTES // 1_000_000} MB.")
    with atomic_write(path) as handle:
        handle.write(raw)
    return assignment


# Roster and per-student parameters -----------------------------------------------------------------------------


def _safe(identifier):
    return (
        _SAFE_ID.fullmatch(identifier) is not None
        and not identifier.endswith(".")
        and identifier.split(".")[0].upper() not in _RESERVED
    )


def read_roster(path) -> tuple[str, ...]:
    """Student IDs from the roster's student_id column. They name files, so they must be safe and distinct."""
    text = csv_import.decode(_read(path, MAX_ROSTER_BYTES, "The roster"), "The roster")
    reader, _, names = csv_import.read_header(text, lambda names: "student_id" in names)
    if reader is None:
        found = ", ".join(name for name in names if name) or "no column names"
        raise ValueError(f"The roster needs a student_id column; its header row has {found}.")
    column, students, lines = names.index("student_id"), [], {}
    try:
        for row in reader:
            if not any(cell.strip() for cell in row):
                continue
            identifier, line = (row[column].strip() if column < len(row) else ""), reader.line_num
            if not identifier:
                raise ValueError(f"Roster line {line} has no student_id.")
            if not _safe(identifier):
                raise ValueError(
                    f"Roster line {line}: student_id {identifier!r} cannot name a file. Use 1–64 "
                    "letters, digits, '.', '_' or '-', starting with a letter or digit."
                )
            if (key := identifier.casefold()) in lines:
                raise ValueError(
                    f"Roster line {line} repeats student_id {identifier!r} from line {lines[key]}. "
                    "IDs must differ by more than letter case."
                )
            lines[key] = line
            students.append(identifier)
    except csv.Error as error:
        raise ValueError(f"Roster line {reader.line_num} could not be read: {error}.") from None
    if not 1 <= len(students) <= MAX_STUDENTS:
        raise ValueError(f"The roster must list 1–{MAX_STUDENTS} students.")
    return tuple(students)


def _places(number):
    return min(max(-Decimal(repr(number)).as_tuple().exponent, 0), 12)


def assigned_values(assignment, student_id) -> dict[str, float]:
    """Each parameter's value for one student, from the string seed "<seed>:<student_id>", on the step grid."""
    generator = random.Random(f"{assignment.seed}:{student_id}")
    values = {}
    for parameter in assignment.parameters:
        steps = math.floor((parameter.high - parameter.low) / parameter.step + 1e-9)
        value = parameter.low + generator.randint(0, steps) * parameter.step
        value = round(value, max(_places(parameter.low), _places(parameter.step)))
        values[parameter.path] = min(max(value, parameter.low), parameter.high)
    return values


def student_project(assignment, student_id) -> model.Project:
    """The base aircraft with the student's values, named after the student when the name fits."""
    project = copy.deepcopy(assignment.aircraft)
    for path, value in assigned_values(assignment, student_id).items():
        _set(project, path, value)
    name = f"{project.name} ({student_id})"
    if len(name) <= 160:
        project.name = name
    model.validate(project)
    return project


def _write_csv(path, header, rows):
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(header)
    writer.writerows(rows)
    with atomic_write(path) as handle:
        handle.write(text.getvalue().encode("utf-8"))


def assign(assignment, students, folder, protected=()) -> Path:
    """Write <student_id>.json for each student and assignment.csv into `folder`. Returns assignment.csv's path."""
    folder = Path(folder)
    inputs = {
        Path(path).resolve() for path in (assignment.path, assignment.aircraft_path, *protected)
    }
    targets = [folder / f"{student}.json" for student in students] + [folder / "assignment.csv"]
    if any(target.resolve() in inputs for target in targets):
        raise ValueError("Choose an output folder where no student file would replace an input.")
    folder.mkdir(parents=True, exist_ok=True)
    rows = []
    for student in students:
        project = student_project(assignment, student)
        model.save_project(project, folder / f"{student}.json")
        values = assigned_values(assignment, student)
        rows.append(
            (
                student,
                f"{student}.json",
                *(repr(values[p.path]) for p in assignment.parameters),
                model.project_fingerprint(project),
            )
        )
    header = (
        "student_id",
        "file",
        *(f"{p.path} ({p.unit})" for p in assignment.parameters),
        "project_fingerprint",
    )
    _write_csv(targets[-1], header, rows)
    return targets[-1]


# Grading -------------------------------------------------------------------------------------------------------


def _show(value):
    if value is None:
        return "none"
    return repr(value) if isinstance(value, float) else str(value)


def _float(cell):
    try:
        return float(cell)
    except (TypeError, ValueError):
        return None


def _close(expected, found, absolute):
    if expected is None or found is None:
        return expected is None and found is None
    if not all(type(value) in (int, float) for value in (expected, found)):
        return False
    return math.isclose(found, expected, rel_tol=RELATIVE_TOLERANCE, abs_tol=max(absolute, 1e-12))


def _quantity(column):
    for prefix in ("measured_", "predicted_", "residual_"):
        column = column.removeprefix(prefix)
    return column


class _Report(list):
    """The rows for one file, with helpers that compare a found value with the expected one."""

    def __init__(self, student, file, tolerances):
        super().__init__()
        self.student, self.file, self.tolerances = student, file, tolerances
        self.kind = None  # the deliverable the file is graded as

    def row(self, check, expected, found, status, unit="", tolerance=""):
        self.append(
            Row(
                self.student,
                self.file,
                check,
                _show(expected),
                _show(found),
                unit,
                tolerance,
                status,
            )
        )

    def absolute(self, quantity):
        tolerance = self.tolerances.get(quantity)
        return tolerance.absolute if tolerance else 0.0

    def number(self, check, expected, found, unit, quantity=None):
        absolute = self.absolute(quantity)
        self.row(
            check,
            expected,
            found,
            "pass" if _close(expected, found, absolute) else "mismatch",
            unit,
            _show(absolute),
        )

    def text(self, check, expected, found):
        self.row(check, expected, found, "pass" if expected == found else "mismatch")

    def exact(self, check, expected, found, unit):
        """A number recomputed exactly from the submission, compared as the headless check compares it."""
        same = type(found) is type(expected) and found == expected
        if found is not None and type(found) not in (int, float):
            found = _clip(json.dumps(found, ensure_ascii=False))
        self.row(check, expected, found, "pass" if same else "mismatch", unit, "exact")

    def judge(self, column, expected, found):
        """Whether two CSV cells agree, and how far apart they are."""
        number = _float(expected)
        if number is None:
            return expected == found, 0.0 if expected == found else math.inf
        value = _float(found)
        if value is None or not math.isfinite(value):
            return False, math.inf
        return _close(number, value, self.absolute(_quantity(column))), abs(value - number)

    def cell(self, check, column, expected, found):
        number, quantity = _float(expected), _quantity(column)
        if number is None:
            self.text(check, expected, found)
        else:
            value = _float(found)
            self.number(
                check,
                number,
                found if value is None else value,
                QUANTITY_UNITS.get(quantity, ""),
                quantity,
            )


def _check_parameters(assignment, values, project, report, prefix=""):
    for parameter in assignment.parameters:
        report.number(
            f"{prefix}parameter {parameter.path}",
            values[parameter.path],
            _value(project, parameter.path),
            parameter.unit,
            parameter.path,
        )


def _check_record_parameters(assignment, values, record, report, prefix=""):
    """The student's values must be in the aircraft of a prediction record."""
    project = model.project_from_data(copy.deepcopy(record.prediction["aircraft"]))
    _check_parameters(assignment, values, project, report, prefix)


def _json(raw, name):
    try:
        return json.loads(raw.decode("utf-8-sig"))
    except (ValueError, RecursionError):
        raise ValueError(f"{name} in the bundle is not valid UTF-8 JSON.") from None


def _table(raw, name):
    try:
        rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"), newline="")))
    except (UnicodeDecodeError, csv.Error):
        raise ValueError(f"{name} in the bundle is not a readable UTF-8 CSV file.") from None
    return (rows[0], rows[1:]) if rows else ([], [])


def _bundle_entries(archive):
    """Entries by name, after refusing absolute, '..' and repeated names. Nothing is extracted."""
    infos = archive.infolist()
    if len(infos) > MAX_BUNDLE_ENTRIES:
        raise ValueError(f"The bundle holds more than {MAX_BUNDLE_ENTRIES} entries.")
    entries = {}
    for info in infos:
        name = info.filename
        if re.match(r"[A-Za-z]:|[/\\]", name) or ".." in re.split(r"[/\\]", name):
            raise ValueError(
                f"The bundle holds an entry with an absolute or '..' path, {name!r}, so it was not read."
            )
        if name in entries:
            raise ValueError(f"The bundle holds {name!r} twice.")
        entries[name] = info
    return entries


def _compare_table(name, expected, found, report):
    (header, rows), (found_header, found_rows) = expected, found
    if found_header != header:
        report.text(f"{name} columns", ", ".join(header), ", ".join(found_header))
        return
    if name == "cases.csv":  # one row per case and column
        submitted = {row[0]: row for row in found_rows if row}
        for row in rows:
            other = submitted.pop(row[0], None)
            if other is None:
                report.text(f"{row[0]} case", "present", "absent")
                continue
            for index, column in enumerate(header[1:], 1):
                report.cell(
                    f"{row[0]} {column}",
                    column,
                    row[index],
                    other[index] if index < len(other) else "",
                )
        for key in submitted:
            report.text(f"{key} case", "absent", "present")
        return
    report.number(f"{name} rows", len(rows), len(found_rows), "rows")
    if len(rows) != len(found_rows) or not rows:
        return
    for index, column in enumerate(
        header
    ):  # one row per column: the first disagreement, or the largest gap
        pairs = [
            (row[index], other[index] if index < len(other) else "")
            for row, other in zip(rows, found_rows)
        ]
        verdicts = [report.judge(column, *pair) for pair in pairs]
        worst = next((i for i, (agrees, _) in enumerate(verdicts) if not agrees), None)
        if worst is None:
            worst = max(range(len(pairs)), key=lambda i: verdicts[i][1])
        where = (
            "" if pairs[worst][0] == pairs[worst][1] else f" ({rows[worst][0]}, row {worst + 1})"
        )
        report.cell(f"{name} {column}{where}", column, *pairs[worst])


def _difference(expected, found, where="the top level"):
    """Where two parsed JSON values first differ, or None."""
    if isinstance(expected, dict) and isinstance(found, dict) and expected.keys() == found.keys():
        return next(
            (
                place
                for key in expected
                if (place := _difference(expected[key], found[key], f"{where}/{key}"))
            ),
            None,
        )
    if isinstance(expected, list) and isinstance(found, list) and len(expected) == len(found):
        return next(
            (
                place
                for index, (a, b) in enumerate(zip(expected, found))
                if (place := _difference(a, b, f"{where}/{index}"))
            ),
            None,
        )
    return None if expected == found and type(expected) is type(found) else where


def _compare_bundle(expected, read, report, comparison):
    for name, data in expected.items():
        if name in INPUT_ENTRIES:
            continue
        found = read(name, data)
        if found is None:
            report.text(name, "present", "absent")
        elif name.endswith(".csv"):
            _compare_table(name, _table(data, name), _table(found, name), report)
        elif name == "comparison.json":
            channel = comparison[1]
            found = _json(found, name)
            for key, value in _json(data, name).items():
                other = found.get(key) if isinstance(found, dict) else None
                if type(value) in (int, float):
                    unit, quantity = (
                        ("samples", None)
                        if key == "excluded_samples"
                        else (QUANTITY_UNITS[channel], channel)
                    )
                    report.number(f"{name} {key}", value, other, unit, quantity)
                else:
                    report.text(f"{name} {key}", value, other)
        else:
            place = _difference(_json(data, name), _json(found, name))
            report.text(name, "as re-run", "as re-run" if place is None else f"differs at {place}")


def _grade_study(assignment, values, entry, report):
    if entry.stat().st_size > MAX_BUNDLE_BYTES:
        raise ValueError(f"The bundle exceeds {MAX_BUNDLE_BYTES // 1_000_000} MB.")
    try:
        archive = zipfile.ZipFile(entry)
    except (zipfile.BadZipFile, EOFError, OSError, ValueError, NotImplementedError) as error:
        detail = "" if isinstance(error, zipfile.BadZipFile) else f" ({error})"
        raise ValueError(
            f"This file is not a readable ZIP archive{detail}, so it is not an exported study."
        ) from None
    with archive:
        infos = _bundle_entries(archive)
        size = entry.stat().st_size

        def read(name, rerun=None):
            """The member's bytes, or None. A member compared with the re-run's may be at most twice its size."""
            if name not in infos:
                return None
            info, limit = infos[name], ENTRY_LIMITS.get(name, MAX_ENTRY_BYTES)
            if rerun is not None and 2 * len(rerun) + 65_536 < limit:
                limit = 2 * len(rerun) + 65_536
            if info.compress_size > size:
                raise ValueError(
                    f"{name} in the bundle claims {info.compress_size:,} compressed bytes, more than "
                    f"the bundle's {size:,}, so the bundle is damaged."
                )
            if info.file_size > limit:
                raise ValueError(
                    f"{name} in the bundle holds {info.file_size:,} bytes, over its limit of {limit:,}"
                    + ("." if rerun is None else ", twice the re-run's size.")
                )
            try:
                with archive.open(info) as stream:
                    data = stream.read(limit + 1)
            except (
                zipfile.BadZipFile,
                zlib.error,
                EOFError,
                OSError,
                RuntimeError,
                NotImplementedError,
            ) as error:
                raise ValueError(f"{name} in the bundle cannot be read: {error}.") from None
            if len(data) > limit:
                raise ValueError(f"{name} in the bundle holds over {limit:,} bytes.")
            return data

        settings, aircraft = read("study.json"), read("aircraft.json")
        if settings is None or aircraft is None:
            raise ValueError(
                "The bundle has no study.json or aircraft.json, so it is not an exported study."
            )
        project = model.project_from_data(_json(aircraft, "aircraft.json"))
        _check_parameters(assignment, values, project, report)
        installed, bench = read("installed_equipment.json"), read("bench.csv")
        try:
            study, comparison, _ = studies.repeat_study(
                _json(settings, "study.json"),
                project,
                installed_equipment=lambda: _json(installed, "installed_equipment.json"),
                read_bench=None
                if bench is None
                else (lambda field: studies.parse_trace(bench, field)),
            )
        except (ValueError, TypeError, KeyError, csv.Error) as exc:
            report.row("re-run", "repeatable", _reason(exc), "error")
            return
        with tempfile.TemporaryDirectory(prefix="aerostudio-grader-") as folder:
            path = Path(folder) / "re-run.zip"
            studies.export_study(study, path, comparison)
            with zipfile.ZipFile(path) as rerun:
                expected = {name: rerun.read(name) for name in rerun.namelist()}
        _compare_bundle(expected, read, report, comparison)


def _grade_prediction(assignment, values, entry, report):
    record = predictions.load_record(entry)
    report.text(
        "hash chain", "verified", "verified" if record.verified else " ".join(record.problems)
    )
    _check_record_parameters(assignment, values, record, report)
    plan = predictions.reproduction_plan(
        record
    )  # predictions.reproduce(), keeping the re-run's numbers
    if not plan.runnable:
        report.row("re-run", "repeatable", " ".join(plan.reasons), "error")
        return
    result = predictions.rerun(plan)
    for key, (_, unit) in OUTCOMES.items():
        recorded, repeated = record.prediction["outcomes"][key], result.outcomes[key]
        for field in ("p05", "p50", "p95"):
            report.number(f"{key} {field}", getattr(repeated, field), recorded[field], unit, key)
        report.number(f"{key} observed", repeated.observed, recorded["observed"], "runs")


def _grade_reconciliation(assignment, values, entry, report):
    """The headless check's exit status, each condition's re-run and parameters, and the recomputed statistics.

    The rows use the records as the check parsed them and the re-runs it used, under the index's condition IDs, which
    the bundle reader requires to be C1, C2… in order. A re-run row gives the re-run's reason uncut: what differs, in
    the Predictions workspace's words, or why it was not run or failed. Unlike the headless check's findings, which
    MAX_LISTED limits, a reason is one message of a few clauses, and cutting it would drop what moved.
    """
    bundle = reconciliation.read_bundle(
        entry
    )  # with the reader's own size, layout and member limits
    check = reconciliation.check_bundle(
        bundle
    )  # as python -m aerostudio.reconciliation, re-running each ensemble
    meaning, status = EXIT_MEANINGS[check.exit_code]
    findings = check.differences or check.unchecked or check.notes
    listed = " ".join(findings[:MAX_LISTED])
    if len(findings) > MAX_LISTED:
        listed += f" ({len(findings) - MAX_LISTED} more: python -m aerostudio.reconciliation lists them all.)"
    report.row(
        "headless check",
        "exit 0",
        f"exit {check.exit_code}: {meaning}" + (f". {listed}" if listed else ""),
        status,
    )
    stored = bundle.index["report"]
    for listing, condition in zip(stored["conditions"], check.conditions):  # both in index order
        identifier = listing["id"]
        rerun = check.reruns.get(identifier)
        if (
            check.report is None
        ):  # a record does not load or cannot join a report, so nothing was re-run
            report.row(
                f"{identifier} re-run", "reproduced", f"not run: {check.unchecked[0]}", "error"
            )
        elif (
            rerun is None
        ):  # never from check_bundle, which names each re-run by its condition's index ID
            report.row(
                f"{identifier} re-run",
                "reproduced",
                "not run: the check has no re-run for this condition ID.",
                "error",
            )
        else:
            found = rerun.status
            if (
                found == "not reproduced"
            ):  # Predictions words it "Not reproduced: <what differs>. <environment>"
                found += ": " + rerun.message.removeprefix("Not reproduced: ")
            elif found == "not run":
                found += ": " + " ".join(rerun.reasons)
            report.row(
                f"{identifier} re-run",
                "reproduced",
                found,
                RERUN_STATUSES.get(rerun.status, "error"),
            )
        if condition is None:
            continue
        try:
            _check_record_parameters(assignment, values, condition.record, report, f"{identifier} ")
        except (ValueError, TypeError, KeyError, RecursionError) as exc:
            report.row(f"{identifier} aircraft", "loads", _reason(exc), "error")
    if check.report is None:
        return
    outcomes = stored["results"].get("outcomes")
    for fresh in check.report.results["outcomes"]:
        key = fresh["outcome"]
        old = (
            next(
                (
                    item
                    for item in outcomes
                    if isinstance(item, dict) and item.get("outcome") == key
                ),
                None,
            )
            if isinstance(outcomes, list)
            else None
        )
        for field, unit in STATISTICS.items():
            unit = unit or OUTCOMES[key][1]
            if isinstance(old, dict) and field in old:
                report.exact(f"{key} {field}", fresh[field], old[field], unit)
            else:
                report.row(f"{key} {field}", fresh[field], "absent", "mismatch", unit, "exact")


def _zip_kind(entry, deliverables):
    """Which bundle a .zip is, by its content: a reconciliation bundle holds reconciliation.json, which Studio writes
    as its first member, and anything else is a study bundle. Only that member's header and, within the study
    limit, the list of files are read. A file that shows neither, such as a damaged or unreadable one, is the
    assignment's only kind of bundle, if it asks for one kind."""
    try:
        if entry is not None:
            with entry.open("rb") as handle:
                head = handle.read(_LOCAL_HEADER + len(_INDEX))
            if (
                head[:4] == b"PK\x03\x04"
                and int.from_bytes(head[26:28], "little") == len(_INDEX)
                and head[_LOCAL_HEADER:] == _INDEX
            ):
                return "reconciliation"
            if entry.stat().st_size <= MAX_BUNDLE_BYTES:
                with zipfile.ZipFile(entry) as archive:
                    return (
                        "reconciliation"
                        if reconciliation.INDEX_NAME in archive.namelist()
                        else "study"
                    )
    except Exception:  # the grading of the file names what is wrong with it
        pass
    asked = [kind for kind in ("study", "reconciliation") if kind in deliverables]
    return asked[0] if len(asked) == 1 else "study"


def _reason(exc):
    if isinstance(exc, (ValueError, OSError)) and str(exc):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


_GRADERS = {
    "study": _grade_study,
    "prediction": _grade_prediction,
    "reconciliation": _grade_reconciliation,
}


def _grade_file(assignment, student, values, entry):
    """The rows for one file. Its report's kind names the deliverable it is graded as, or None."""
    report = _Report(student, entry.name, assignment.tolerances)
    suffix = entry.suffix.lower()
    regular = entry.is_file() and not entry.is_symlink()
    if suffix == ".json":
        report.kind = "prediction"
    elif suffix == ".zip":
        report.kind = _zip_kind(entry if regular else None, assignment.deliverables)
    if not regular:
        report.row("file", "a file", "not a regular file, so it was not read", "error")
    elif report.kind is None:
        report.row(
            "file",
            ".zip study or reconciliation bundle, or .json prediction record",
            f"a {suffix or 'nameless'} file",
            "error",
        )
    else:
        try:
            _GRADERS[report.kind](assignment, values, entry, report)
        except Exception as exc:  # one bad file never stops the run
            report.row(DELIVERABLES[report.kind][0], "readable", _reason(exc), "error")
    return report


def grade(assignment, students, folder, progress=None) -> list[Row]:
    """Check every file in `folder` against its student's values and a re-run. Files start with the student ID.

    A deliverable is missing when no file of the student's is graded as it, so a study bundle does not stand in
    for a reconciliation bundle. `progress`, if given, is called before each file with the number of files graded so
    far, the number to grade and the file's name; an exception it raises stops grading and reaches the caller.
    """
    folder = Path(folder)
    owners, unknown = {}, []
    longest_first = sorted(students, key=len, reverse=True)
    for entry in sorted(folder.iterdir(), key=lambda item: item.name):
        if entry.name.startswith("."):  # system and temporary files
            continue
        owner = next((student for student in longest_first if entry.name.startswith(student)), None)
        (owners.setdefault(owner, []) if owner else unknown).append(entry)
    rows, graded, total = [], 0, sum(len(files) for files in owners.values())
    for student in students:
        files, values, kinds = owners.get(student, []), assigned_values(assignment, student), set()
        for entry in files:
            if progress is not None:
                progress(graded, total, entry.name)
            graded += 1
            report = _grade_file(assignment, student, values, entry)
            kinds.add(report.kind)
            rows += report
        for deliverable in assignment.deliverables:
            label, suffix = DELIVERABLES[deliverable]
            if deliverable not in kinds:
                rows.append(
                    Row(student, "", label, f"{student}*{suffix}", "no file", "", "", "missing")
                )
    rows += [
        Row(
            "",
            entry.name,
            "student ID",
            "a roster student_id at the start of the name",
            "none",
            "",
            "",
            "error",
        )
        for entry in unknown
    ]
    return rows


def summarise(rows, students) -> list[dict]:
    """One line per student, and one for files that match no student: counts by status and the worst status."""
    groups = [(student, student) for student in students]
    if any(row.student_id == "" for row in rows):
        groups.append((UNKNOWN, ""))
    lines = []
    for label, key in groups:
        mine = [row for row in rows if row.student_id == key]
        counts = {status: sum(row.status == status for row in mine) for status in STATUSES}
        result = next(
            (status for status in ("error", "mismatch", "missing") if counts[status]), "pass"
        )
        lines.append(
            {
                "student_id": label,
                "files": len({row.file for row in mine if row.file}),
                "checks": len(mine),
                **counts,
                "result": result,
            }
        )
    return lines


def report_paths(output, spec, roster, assignment, submissions) -> tuple[Path, Path]:
    """The report's path and its summary's, OUT-summary.csv beside OUT.csv. Refuses a path that would replace an
    input: the assignment, the roster, the aircraft or a file in the submissions folder."""
    output = Path(output)
    summary = output.with_name(f"{output.stem}-summary.csv")
    inputs = {
        Path(path).resolve()
        for path in (spec, roster, assignment.aircraft_path, *Path(submissions).iterdir())
    }
    if output.resolve() in inputs or summary.resolve() in inputs:
        raise ValueError("Choose a report path distinct from the inputs.")
    return output, summary


def write_report(rows, path):
    _write_csv(path, COLUMNS, (astuple(row) for row in rows))


def write_summary(lines, path):
    _write_csv(
        path, SUMMARY_COLUMNS, ([line[column] for column in SUMMARY_COLUMNS] for line in lines)
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m aerostudio.grader",
        description="Give each student their own parameters, then re-run and check "
        "their study bundles, prediction records and reconciliation "
        "bundles.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    command = commands.add_parser("assign", help="write each student's aircraft and assignment.csv")
    for name, text in (
        ("spec", "assignment .json"),
        ("roster", "CSV with a student_id column"),
        ("out_dir", "folder for the students' aircraft"),
    ):
        command.add_argument(name, type=Path, help=text)
    command = commands.add_parser("grade", help="re-run every submission and write a report")
    for name, text in (
        ("spec", "assignment .json"),
        ("roster", "CSV with a student_id column"),
        ("submissions", "folder of files named <student_id>…"),
        ("output", "report .csv"),
    ):
        command.add_argument(name, type=Path, help=text)
    args = parser.parse_args(argv)
    try:
        assignment = load_assignment(args.spec)
        students = read_roster(args.roster)
        if args.command == "assign":
            path = assign(assignment, students, args.out_dir, protected=(args.roster,))
            print(f"Wrote {len(students)} student aircraft and {path.name} to {args.out_dir}.")
            return
        if not args.submissions.is_dir():
            raise ValueError(f"The submissions folder {args.submissions} does not exist.")
        _, summary = report_paths(args.output, args.spec, args.roster, assignment, args.submissions)
        rows = grade(assignment, students, args.submissions)
        lines = summarise(rows, students)
        write_report(rows, args.output)
        write_summary(lines, summary)
        for line in lines:
            counts = ", ".join(f"{line[status]} {status}" for status in STATUSES if line[status])
            print(
                f"{line['student_id']}: {line['result']} ({counts or 'no checks'}; {line['files']} files)"
            )
        print(f"Report: {args.output}. Summary: {summary}.")
    except (OSError, ValueError, csv.Error) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
