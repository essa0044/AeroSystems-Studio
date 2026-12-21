"""Assignments with per-student parameters, and headless grading of a class set (roadmap items 3.5 and 8.4).

`python -m aerostudio.grader assign SPEC ROSTER.csv OUT_DIR` writes each student's aircraft and assignment.csv.
`python -m aerostudio.grader grade SPEC ROSTER.csv SUBMISSIONS_DIR OUT.csv` re-runs every submission (study
bundles, prediction records and reconciliation bundles) or recomputes it (Aerodynamics experiments) and writes a report
with one row per check, and OUT-summary.csv with one row per student. Student files are untrusted: they are read with
size limits, ZIP entries are read in memory, and nothing in them is executed. The instructor's guide is docs/grader.md.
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


from . import (
    aero_api,
    aero_codec,
    aero_experiment,
    aero_lab,
    csv_import,
    endurance,
    flight_power,
    flight_validation,
    model,
    predictions,
    reconciliation,
    studies,
)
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
    "aero": ("Aerodynamics experiment", ".aero"),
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
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:  # an integer too large for a float
        return False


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
    entries, deliverables = data["parameters"], data["deliverables"]
    # An experiment has no per-student values yet (8.4), so an assignment that asks for nothing else needs none.
    least = int(
        not isinstance(deliverables, list)
        or not deliverables
        or any(item != "aero" for item in deliverables)
    )
    if not isinstance(entries, list) or not least <= len(entries) <= MAX_PARAMETERS:
        hint = (
            " Only an assignment that asks for nothing but Aerodynamics experiments may list none."
            if entries == []
            else ""
        )
        raise ValueError(f"The field 'parameters' must list 1–{MAX_PARAMETERS} parameters.{hint}")
    parameters = []
    for number, entry in enumerate(entries, 1):
        parameters.append(
            _parameter(entry, number, project, {parameter.path for parameter in parameters})
        )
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
                    "letters, digits, '.', '_' or '-', starting with a letter or digit and not "
                    "ending with '.', and not a Windows device name such as CON, NUL or COM1, "
                    "alone or before a '.'."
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


_FORMULA = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_NUMBER = re.compile(r"[+-]?(?:(?:[0-9]+\.?[0-9]*|\.[0-9]+)(?:[eE][+-]?[0-9]+)?|inf|nan)")


def _cell(value):
    """A spreadsheet reads a cell that starts with =, +, -, @, a tab or a carriage return as a formula. Such text,
    which can come from a submission's file name or content, is written with an apostrophe first. Numbers stay."""
    if isinstance(value, str) and value.startswith(_FORMULA) and not _PLAIN_NUMBER.fullmatch(value):
        return "'" + value
    return value


def _write_csv(path, header, rows):
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(header)
    writer.writerows([_cell(value) for value in row] for row in rows)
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
    try:
        return math.isclose(
            found, expected, rel_tol=RELATIVE_TOLERANCE, abs_tol=max(absolute, 1e-12)
        )
    except OverflowError:  # an int beyond the float range, which only an edited file holds
        return found == expected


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
    project = model.project_from_data(record.prediction["aircraft"])  # which copies what it keeps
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
        submitted = {}
        for other in found_rows:
            if other:
                submitted.setdefault(other[0], []).append(other)
        for row in rows:
            others = submitted.pop(row[0], [])
            if not others:
                report.text(f"{row[0]} case", "present", "absent")
                continue
            if len(others) > 1:  # a repeated row must not hide an edited one
                report.text(f"{row[0]} case", "one row", f"{len(others)} rows")
            other = others[0]
            for index, column in enumerate(header[1:], 1):
                report.cell(
                    f"{row[0]} {column}",
                    column,
                    row[index],
                    other[index] if index < len(other) else "",
                )
        for key, others in submitted.items():
            report.text(
                f"{key} case", "absent", "present" if len(others) == 1 else f"{len(others)} rows"
            )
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


# Aerodynamics experiments (roadmap 8.4) ----------------------------------------------------------------------------

# The stages of an experiment's independent flight test that score a flight (flight_validation.results()): flight A
# with the frozen model, and flight B with the frozen model and with the model calibrated on A.
STAGES = {"first": "A", "baseline": "B original", "predicted": "B fit from A"}
EXPERIMENT_TOLERANCE = 1e-9  # aero_experiment.verify(): an absolute or a relative 1e-9
# Bundled flights that are extracts of one recording, which Studio refuses as flights A and B of one experiment
# (flight_validation): the dawn and night tables come from one ETH Zurich log of AtlantikSolar's 81-hour flight.
ONE_RECORDING = (frozenset({"atlantiksolar-dawn", "atlantiksolar-nights"}),)
EXPERIMENT_CHECKS = {
    "experiment file": "",
    "saved results": "the saved results, recomputed as Studio does when it opens the file",
    "frozen prediction": "a prediction frozen with Freeze prediction",
    "calibration": "a flight A, fitted with Fit current flight as A",
    "independent flight": "a flight B other than flight A",
    "support": "the points of each flight that the model supports",
    "scores": "the reference curve and the scores of each flight",
}
_COUNTS = {
    "count": "points",
    "fitted_count": "points",
    "withheld_count": "points",
    "windows": "windows",
}
_SUFFIX_UNITS = (
    ("_m_s", "m/s"),
    ("_m2", "m²"),
    ("_pct", "%"),
    ("_w", "W"),
    ("_v", "V"),
    ("_m", "m"),
)
_ABSENT = object()  # no value at a place in the saved scores


def _size_text(count):
    return f"{count // 2**20} MiB" if count % 2**20 == 0 else f"{count:,} bytes"


def _label(text, limit=80):
    """Text from a submission on one line: as it is when it is printable, otherwise as JSON."""
    return _clip(text if text.isprintable() else json.dumps(text), limit)


def _read_experiment(entry):
    """The data, format, Studio version, size, checksum verdict and body of an experiment, read as Studio reads one
    (aero_experiment.read_file() and check_envelope()) but going on when only the checksum fails, so that the other
    checks say what changed: the body then carries the checksum of its content. Anything else Studio refuses is a
    ValueError with Studio's reason."""
    limit, size = aero_experiment.MAX_BYTES, entry.stat().st_size
    if size > limit:
        raise ValueError(
            f"The file holds {size:,} bytes, more than the {_size_text(limit)} that Studio opens."
        )

    def check(body):
        try:
            return *aero_experiment.check_envelope(body), body["studio"], size, True, body
        except ValueError as refusal:
            if not isinstance(body, dict) or "sha256" not in body:
                raise
            unsigned = {key: value for key, value in body.items() if key != "sha256"}
            signed = {**unsigned, "sha256": aero_experiment.fingerprint(unsigned)}
            try:  # Studio's check of everything else, with the checksum that the content has
                data, version = aero_experiment.check_envelope(signed)
            except ValueError:
                raise refusal from None
            return data, version, body["studio"], size, False, signed

    return aero_experiment.read_file(entry, check)


def _frozen_inputs(frozen):
    """The frozen aircraft, settings and bundled flight key, decoded as aero_experiment.restore_validation() does."""
    if not isinstance(frozen["aircraft"], str):
        raise ValueError("Invalid prediction aircraft.")
    return (
        aero_codec.decode(frozen["case"], endurance.EnduranceCase),
        aero_codec.decode(frozen["settings"], flight_power.Settings),
        frozen["aircraft"],
    )


def _flight(source):
    """A flight as Studio reads it (aero_experiment.read_source()): (log, key, ""), or (None, "", reason) when Studio
    cannot read it, or None when the experiment has none. Bundled flights are Studio's own data, found by key."""
    if source is None:
        return None
    try:
        log, key = aero_experiment.read_source(source)
    except OSError:
        return None, "", "Studio could not read its bundled flight data."
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        return None, "", _reason(exc)
    return log, key, ""


def _flight_name(log, key):
    if key:
        return f"bundled flight {key}, SHA-256 {log.source_sha256[:12]}…"
    return f"own flight {_label(log.source_name, 60)}, SHA-256 {log.source_sha256[:12]}…"


def _reused(first, second):
    """Why flight B is flight A again, or "": the same source by its SHA-256, two extracts of one bundled recording, or
    the same measurements saved again, such as the same log under another name."""
    (log_a, key_a, _), (log_b, key_b, _) = first, second
    if log_a.source_sha256.lower() == log_b.source_sha256.lower():
        return "the same source as flight A"
    if frozenset((key_a, key_b)) in ONE_RECORDING:
        return f"part of the same recording as flight A, {key_a}"
    if flight_validation.same_measurements(log_a, log_b):
        return "the same measured battery power as flight A"
    return ""


def _replay(record, first, second):
    """Calibrate on flight A and test on flight B with Studio's own steps, as it does when it reopens the experiment
    (aero_experiment.restore_validation()). Returns the record and Studio's reason for refusing each flight it
    refuses, by "A" and "B"."""
    refusals = {}
    if first is not None:
        try:
            record = flight_validation.calibrate(record, *first[:2])
        except ValueError as exc:
            refusals["A"] = str(exc)
    if second is not None:
        if "A" in refusals:
            refusals["B"] = "not tested, as Studio refuses flight A"
        else:
            try:
                record = flight_validation.test_flight(record, *second[:2], replay=True)
            except ValueError as exc:
                refusals["B"] = str(exc)
    return record, refusals


def _number_text(value, places=2, signed=False):
    if type(value) in (int, float):
        return f"{value:+.{places}f}" if signed else f"{value:.{places}f}"
    return _value_text(value)


def _value_text(value):
    """A saved or recomputed value as the report shows it."""
    if value is _ABSENT:
        return "absent"
    if isinstance(value, dict):
        return _clip("fields " + ", ".join(sorted(str(key) for key in value)))
    if isinstance(value, list):
        return f"{len(value)} items"
    if value is None or type(value) is bool:
        return json.dumps(value)
    if type(value) in (int, float):
        return repr(value)
    return _clip(json.dumps(value, ensure_ascii=False))


def _pair_text(fresh, saved):
    """The recomputed and the saved value as the report shows them. Two texts that differ only after the cut are shown
    from shortly before their first difference, so that the row says what changed."""
    shown = _value_text(fresh), _value_text(saved)
    if shown[0] != shown[1] or type(fresh) is not str or type(saved) is not str:
        return shown
    first = next(
        (i for i, (a, b) in enumerate(zip(fresh, saved)) if a != b), min(len(fresh), len(saved))
    )
    start = max(first - 30, 1)
    return tuple(
        _clip(json.dumps("…" + text[start:], ensure_ascii=False)) for text in (fresh, saved)
    )


def _stage_points(stage):
    """A scored stage's points as (airspeed, supported, why excluded), or a text when they cannot be read."""
    if stage is None:
        return None
    points = stage.get("points") if isinstance(stage, dict) else None
    if not isinstance(points, list) or not all(isinstance(point, dict) for point in points):
        return "the saved points cannot be read"
    return [
        (
            point.get("airspeed_m_s"),
            point.get("predicted_power_w") is not None,
            point.get("refusal"),
        )
        for point in points
    ]


def _point_note(point, recomputed):
    speed, supported, why = point
    text = f"{_number_text(speed)} m/s {'supported' if supported else 'excluded'}"
    return text + (
        f": {_clip(why)}" if recomputed and not supported and isinstance(why, str) and why else ""
    )


def _support(scores, refusals):
    """Each stage's points, or Studio's reason for refusing its flight."""
    side = {}
    for stage in STAGES:
        refusal = refusals.get("A" if stage == "first" else "B")
        if refusal:
            side[stage] = f"Studio refuses flight {'A' if stage == 'first' else 'B'}: {refusal}"
        else:
            side[stage] = _stage_points(scores.get(stage)) if isinstance(scores, dict) else None
    return side


def _support_text(side, notes):
    parts, counted = [], False
    for stage, label in STAGES.items():
        value = side[stage]
        if (
            value is None
            or stage == "predicted"
            and isinstance(value, str)
            and value == side["baseline"]
        ):
            continue
        if isinstance(value, str):
            refused_b = stage == "baseline" and value == side["predicted"]
            parts.append(f"{'B' if refused_b else label}: {value}")
            continue
        text = f"{label}: {sum(supported for _, supported, _ in value)} of {len(value)}"
        text += "" if counted else " points supported"
        counted = True
        parts.append(text + (f" ({notes[stage]})" if stage in notes else ""))
    return "; ".join(parts) or "none"


def _compare_support(saved, fresh):
    """Whether each stage supports the same points, with a note on each side's first point that differs."""
    same, saved_notes, fresh_notes = True, {}, {}
    for stage in STAGES:
        old, new = saved[stage], fresh[stage]
        if old is None and new is None:
            continue
        if not (isinstance(old, list) and isinstance(new, list) and len(old) == len(new)):
            same = False
            continue
        for before, after in zip(old, new):
            if before[1] != after[1] or not (
                type(before[0]) in (int, float)
                and math.isclose(
                    before[0], after[0], rel_tol=EXPERIMENT_TOLERANCE, abs_tol=EXPERIMENT_TOLERANCE
                )
            ):
                same = False
                saved_notes[stage] = _point_note(before, False)
                fresh_notes[stage] = _point_note(after, True)
                break
    return same, saved_notes, fresh_notes


def _headline(scores, refusals):
    """Each scored flight's bias and RMSE, and the fit on flight A, rounded, or Studio's reason for refusing it."""
    parts = []
    for stage, label in STAGES.items():
        refusal = refusals.get("A" if stage == "first" else "B")
        if refusal:
            if stage != "predicted":
                parts.append(
                    f"{'A' if stage == 'first' else 'B'}: Studio refuses flight {label[0]}: {refusal}"
                )
            continue
        check = scores.get(stage) if isinstance(scores, dict) else None
        if check is None:
            continue
        if not isinstance(check, dict):
            parts.append(f"{label}: {_value_text(check)}")
            continue
        if check.get("bias_w") is None:
            parts.append(f"{label}: no point scored")
            continue
        text = (
            f"{label}: bias {_number_text(check.get('bias_w'), signed=True)} W, "
            f"RMSE {_number_text(check.get('rmse_w'))} W"
        )
        if stage == "first":
            fitted, withheld = check.get("fitted_drag_area_m2"), check.get("withheld_rmse_w")
            text += (
                ", no fitted drag area"
                if fitted is None
                else f", fitted drag area {_number_text(fitted, 5)} m²"
            )
            text += (
                ", no withheld RMSE"
                if withheld is None
                else f", withheld RMSE {_number_text(withheld)} W"
            )
        parts.append(text)
    return "; ".join(parts) or "none"


def _differences(saved, fresh, place=()):
    """Where saved values differ from their recomputation, compared as aero_experiment.verify() compares them: the same
    structure, and numbers within an absolute or a relative 1e-9. A field that only one side has is named itself."""
    if type(saved) is dict:
        if type(fresh) is dict and saved.keys() == fresh.keys():
            return [
                found
                for key in saved
                for found in _differences(saved[key], fresh[key], (*place, key))
            ]
        if type(fresh) is dict:
            return [(*place, key) for key in sorted(saved.keys() ^ fresh.keys(), key=str)]
        return [place]
    if type(saved) in (list, tuple):
        if type(fresh) in (list, tuple) and len(saved) == len(fresh):
            return [
                found
                for index, (old, new) in enumerate(zip(saved, fresh))
                for found in _differences(old, new, (*place, index))
            ]
        return [place]
    if type(saved) in (int, float) and type(fresh) in (int, float):
        return (
            []
            if math.isclose(
                saved, fresh, rel_tol=EXPERIMENT_TOLERANCE, abs_tol=EXPERIMENT_TOLERANCE
            )
            else [place]
        )
    return [] if type(saved) is type(fresh) and saved == fresh else [place]


def _at(value, place):
    for step in place:
        if isinstance(value, dict) and step in value:
            value = value[step]
        elif isinstance(value, list) and isinstance(step, int) and step < len(value):
            value = value[step]
        else:
            return _ABSENT
    return value


def _place(place, fresh):
    """A place in the compared values in words: the stage or the reference curve, then each field, with a point named
    by its airspeed."""
    head, *rest = place
    words, node = (["reference curve"] if head == "curve" else []), fresh[head]
    for number, step in enumerate(rest):
        node = _at(node, (step,))
        if isinstance(step, int):
            speed = node.get("airspeed_m_s") if isinstance(node, dict) else None
            words.append(f"{speed:.2f} m/s" if type(speed) in (int, float) else f"item {step + 1}")
        else:
            words.append(
                STAGES[step] if head == "scores" and number == 0 and step in STAGES else step
            )
    return " › ".join(words) or "scores"


def _unit(place):
    name = next((step for step in reversed(place) if isinstance(step, str)), "")
    if name in _COUNTS:
        return _COUNTS[name]
    return next((unit for suffix, unit in _SUFFIX_UNITS if name.endswith(suffix)), "")


def _compare_scores(saved, fresh, refusals, report):
    """The scores row: the saved reference curve and scores against their recomputation. Studio's own replay
    (aero_experiment.verify()) decides whether they match; the row names the first place that differs."""
    tolerance = _show(EXPERIMENT_TOLERANCE)
    expected = _headline(fresh["scores"], refusals)
    if refusals:
        report.row("scores", expected, _headline(saved["scores"], {}), "mismatch", "", tolerance)
        return
    try:
        aero_experiment.verify(saved, fresh)
    except ValueError:
        pass
    else:
        report.row("scores", expected, _headline(saved["scores"], {}), "pass", "", tolerance)
        return
    differences = _differences(endurance.current_wording(saved), fresh)  # as verify() compares
    if not differences:  # verify() compares in a way this report does not know
        report.row(
            "scores", expected, "differs from Studio's recomputation", "mismatch", "", tolerance
        )
        return
    place = differences[0]
    where, more = _place(place, fresh), len(differences) - 1
    recomputed, kept = _pair_text(_at(fresh, place), _at(saved, place))
    found = f"{where} {kept}"
    if more:
        found += f"; {more} more difference{'s' if more > 1 else ''}"
    report.row(
        "scores",
        f"{where} {recomputed}",
        found,
        "mismatch",
        _unit(place),
        tolerance,
    )


def _scored(scores):
    """Whether saved scores hold a scored flight, or something else that a recomputation could not give."""
    return not isinstance(scores, dict) or any(scores.get(stage) is not None for stage in STAGES)


_REPLAYS = (  # what Aerodynamics recomputes when it opens an experiment, replayed as aero_api replays it
    ("endurance", ("chain", "sweep", "optimisation")),
    ("flight_power", ("comparison",)),
    ("design_sweep", ("designs", "optimisation")),
    ("design_search", ("design_search",)),
)
_RESULT_NAMES = {
    "wing": "wing study",
    "chain": "endurance chain",
    "sweep": "speed sweep",
    "optimisation": "optimisation",
    "endurance_band": "endurance band",
    "comparison": "flight power check",
    "designs": "design sweep",
    "design_search": "design search",
}


def _result_names(keys):
    """The saved results that aero_api names as verified ("optimisation.designs" is the optimisation), in order."""
    return list(
        dict.fromkeys(_RESULT_NAMES.get(root, root) for root in (k.split(".")[0] for k in keys))
    )


def _saved_results(body):
    """(status, found) for the saved results that Aerodynamics recomputes when it opens the experiment, other than the
    independent flight test, which the other rows check. Each part is replayed without Qt, as aero_api replays it, and
    the wing study's forces, which no operation returns, as the workspace computes them. A part that Studio cannot
    reproduce, or whose inputs it refuses, is a mismatch; bundled measurements that cannot be read are an error."""
    data = body["data"]
    rest = {key: value for key, value in body.items() if key != "sha256"}
    rest["data"] = {**data, "validation": None}
    rest["sha256"] = aero_experiment.fingerprint(rest)
    controls = data["controls"]
    if body["format"] == aero_experiment.V1:
        controls = aero_experiment.upgrade_controls(controls)
    verified = ["wing"]
    for operation, keys in _REPLAYS:
        if operation == "design_search" and "design_search" not in controls:
            continue
        if operation == "endurance" and "endurance_band" in controls:
            keys = (*keys, "endurance_band")
        try:
            verified += aero_api.invoke(operation, rest)["verified"]
        except ValueError as exc:
            if isinstance(exc.__cause__, OSError):
                return "error", f"not recomputed: {exc}"
            names = _result_names(keys)
            either = " or ".join((", ".join(names[:-1]), names[-1])) if len(names) > 1 else names[0]
            return "mismatch", f"Studio cannot reproduce the {either}: {exc}"
    core = aero_experiment.core_fields(controls)
    case = aero_codec.decode(core["case"], endurance.EnduranceCase)
    wing = aero_codec.decode(core["wing"], aero_lab.WingCase)
    try:
        result = aero_lab.solve(wing, case.section_polar)
    except ValueError:  # outside the data: the workspace shows no wing result
        result = None
    try:
        aero_experiment.verify(
            data["results"]["wing"],
            aero_experiment.outcomes(result, None, None, None, None)["wing"],
        )
    except ValueError as exc:
        return "mismatch", f"Studio cannot reproduce the wing study: {exc}"
    return "pass", f"recomputed as saved: {', '.join(_result_names(verified))}"


def _grade_experiment(assignment, values, entry, report):
    """One row per check of an Aerodynamics experiment (.aero): the file reads; the rest of its saved results recompute;
    its frozen prediction's ID recomputes; it holds a calibration flight A and an independent flight B that is not A
    again; and the support and scores that Studio recomputes from its frozen inputs and flights match the saved ones.
    `missing` is a stage the experiment lacks, `mismatch` a value that differs or a stage that Studio refuses, `error`
    a check that cannot be made.

    Nothing is fitted or recomputed beyond what Studio does when it reopens the experiment, with the same functions.
    An experiment carries no per-student values yet, so `values` is not used.
    """
    checks = EXPERIMENT_CHECKS
    expected = (
        f"{aero_experiment.FORMAT} or v1, at most {_size_text(aero_experiment.MAX_BYTES)}, its SHA-256 checksum "
        "verifies"
    )
    try:
        data, version, studio, size, verified, body = _read_experiment(entry)
    except ValueError as exc:
        report.row("experiment file", expected, str(exc), "error")
        return
    verdict = "verifies" if verified else "does not match: the file changed after Studio saved it"
    report.row(
        "experiment file",
        expected,
        f"{version} from Studio {_label(studio, 40)}, {size:,} bytes, its SHA-256 checksum {verdict}",
        "pass" if verified else "mismatch",
    )
    try:
        status, found = _saved_results(body)
    except Exception as exc:  # a part that cannot be recomputed leaves the other rows
        status, found = "error", f"not recomputed: {_reason(exc)}"
    report.row(
        "saved results",
        checks["saved results"],
        found,
        status,
        "",
        _show(EXPERIMENT_TOLERANCE),
    )
    validation = data["validation"]
    if validation is None:
        report.row("frozen prediction", checks["frozen prediction"], "none", "missing")
        for check in ("calibration", "independent flight"):
            report.row(check, checks[check], "none", "missing")
        for check in ("support", "scores"):
            report.row(check, checks[check], "none: no flight is scored", "missing")
        return
    try:
        aero_experiment.fields(validation, "prediction prediction_sha256 first second scores")
        frozen = aero_experiment.fields(
            validation["prediction"], "aircraft case settings check_version level_power"
        )
    except ValueError as exc:
        report.row(
            "frozen prediction",
            checks["frozen prediction"],
            f"Studio cannot read the independent flight test: {exc}",
            "error",
        )
        return

    # Frozen prediction: its inputs as Studio decodes and freezes them, and its ID recomputed from them
    identifier, saved_id = aero_experiment.prediction_id(frozen), validation["prediction_sha256"]
    shown = (
        saved_id
        if isinstance(saved_id, str) and re.fullmatch("[0-9a-f]{64}", saved_id)
        else f"not an ID: {_value_text(saved_id)}"
    )
    record = curve = None
    problem = refused = ""
    try:
        case, settings, aircraft = _frozen_inputs(frozen)
    except (ValueError, TypeError, ArithmeticError, RecursionError) as exc:
        problem = _reason(exc)
    else:
        try:
            record = flight_validation.freeze(case, settings, aircraft)
            curve = aero_experiment.level_power(case, settings)
        except ValueError as exc:
            refused = str(exc)
    if problem:
        report.row(
            "frozen prediction",
            "frozen inputs that Studio can read",
            f"Studio cannot read the frozen inputs: {problem}",
            "error",
        )
    elif saved_id != identifier:
        report.row("frozen prediction", identifier, shown, "mismatch")
    elif refused:
        report.row(
            "frozen prediction",
            identifier,
            f"{shown}; Studio refuses these inputs: {refused}",
            "mismatch",
        )
    else:
        report.row("frozen prediction", identifier, shown, "pass")

    # The two flights, as Studio reads them
    first, second = _flight(validation["first"]), _flight(validation["second"])
    if first is None:
        report.row("calibration", checks["calibration"], "none", "missing")
    elif first[2]:
        report.row(
            "calibration", checks["calibration"], f"flight A cannot be read: {first[2]}", "error"
        )
    else:
        report.row(
            "calibration", checks["calibration"], f"flight A: {_flight_name(*first[:2])}", "pass"
        )
    check = "independent flight"
    if second is None:
        report.row(check, checks[check], "none", "missing")
    elif second[2]:
        report.row(check, checks[check], f"flight B cannot be read: {second[2]}", "error")
    else:
        name = f"flight B: {_flight_name(*second[:2])}"
        if first is None:
            report.row(check, checks[check], f"{name}; cannot compare without flight A", "missing")
        elif first[2]:
            report.row(
                check,
                checks[check],
                f"{name}; not compared with flight A, which cannot be read",
                "error",
            )
        elif reuse := _reused(first, second):
            report.row(check, checks[check], f"{name}: {reuse}", "mismatch")
        else:
            report.row(check, checks[check], name, "pass")

    # Support and scores, recomputed with Studio's own steps
    saved_scores = validation["scores"]
    version = frozen["check_version"]
    reason = ""
    if first is None and second is None and not _scored(saved_scores):
        for check in ("support", "scores"):
            report.row(check, checks[check], "none: no flight is scored", "missing")
        return
    if problem:
        reason = "the frozen inputs cannot be read"
    elif type(version) is not int or version != flight_power.CHECK_VERSION:
        reason = (
            f"the prediction was frozen with flight check version {_value_text(version)}, and this Studio has "
            f"version {flight_power.CHECK_VERSION}"
        )
    elif first is not None and first[2]:
        reason = "flight A cannot be read"
    elif second is not None and second[2]:
        reason = "flight B cannot be read"
    if not reason and not refused:
        try:
            record, refusals = _replay(record, first, second)
            fresh_scores = flight_validation.results(record)
        except (TypeError, ArithmeticError, RecursionError, OSError) as exc:
            reason = f"Studio could not recompute it: {_reason(exc)}"
    if reason:
        for check in ("support", "scores"):
            report.row(check, checks[check], f"not recomputed: {reason}", "error")
        return
    if refused:  # Studio refuses the frozen inputs, so it scores no flight with them
        refusal = f"Studio refuses the frozen inputs: {refused}"
        report.row("support", refusal, _support_text(_support(saved_scores, {}), {}), "mismatch")
        report.row(
            "scores",
            refusal,
            _headline(saved_scores, {}),
            "mismatch",
            "",
            _show(EXPERIMENT_TOLERANCE),
        )
        return
    saved_points, fresh_points = _support(saved_scores, {}), _support(fresh_scores, refusals)
    same, saved_notes, fresh_notes = _compare_support(saved_points, fresh_points)
    report.row(
        "support",
        _support_text(fresh_points, fresh_notes),
        _support_text(saved_points, saved_notes),
        "pass" if same else "mismatch",
        "",
        _show(EXPERIMENT_TOLERANCE),
    )
    _compare_scores(
        {"curve": frozen["level_power"], "scores": saved_scores},
        {"curve": curve, "scores": fresh_scores},
        refusals,
        report,
    )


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


def _owns(student, name):
    """Whether a file name starts with the student's ID, and the ID ends there: no letter or digit follows it. So
    ada-study.zip and ada_v2.zip are ada's, and adam-study.zip is not."""
    return name.startswith(student) and not name[len(student) : len(student) + 1].isalnum()


def _file_name(entry):
    """The name as the report gives it. Bytes that are not UTF-8 are written as escapes such as \\xff, so that one
    such name does not stop the report from being written."""
    return os.fsencode(entry.name).decode("utf-8", "backslashreplace")


def _reason(exc):
    if isinstance(exc, (ValueError, OSError)) and str(exc):
        return str(exc)
    return f"{type(exc).__name__}: {exc}"


_GRADERS = {
    "study": _grade_study,
    "prediction": _grade_prediction,
    "reconciliation": _grade_reconciliation,
    "aero": _grade_experiment,
}


def _grade_file(assignment, student, values, entry):
    """The rows for one file. Its report's kind names the deliverable it is graded as, or None."""
    report = _Report(student, _file_name(entry), assignment.tolerances)
    suffix = entry.suffix.lower()
    regular = entry.is_file() and not entry.is_symlink()
    if suffix == ".json":
        report.kind = "prediction"
    elif suffix == ".aero":
        report.kind = "aero"
    elif suffix == ".zip":
        report.kind = _zip_kind(entry if regular else None, assignment.deliverables)
    if not regular:
        report.row("file", "a file", "not a regular file, so it was not read", "error")
    elif report.kind is None:
        report.row(
            "file",
            ".zip study or reconciliation bundle, .json prediction record or .aero Aerodynamics experiment",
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
    """Check every file in `folder` against its student's values and a re-run. A file belongs to the student whose
    ID starts its name with no letter or digit after it, the longest such ID first.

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
        owner = next((student for student in longest_first if _owns(student, entry.name)), None)
        (owners.setdefault(owner, []) if owner else unknown).append(entry)
    rows, graded, total = [], 0, sum(len(files) for files in owners.values())
    for student in students:
        files, values, kinds = owners.get(student, []), assigned_values(assignment, student), set()
        for entry in files:
            if progress is not None:
                progress(graded, total, _file_name(entry))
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
            _file_name(entry),
            "student ID",
            "a roster student_id at the start of the name, with no letter or digit after it",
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


def summary_path(output) -> Path:
    """The summary written beside a report: OUT-summary.csv beside OUT.csv."""
    output = Path(output)
    return output.with_name(f"{output.stem}-summary.csv")


def report_paths(output, spec, roster, assignment, submissions) -> tuple[Path, Path]:
    """The report's path and its summary's, OUT-summary.csv beside OUT.csv. Refuses a path that would replace an
    input: the assignment, the roster, the aircraft or a file in the submissions folder."""
    output = Path(output)
    summary = summary_path(output)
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
        "their study bundles, prediction records, reconciliation bundles "
        "and Aerodynamics experiments.",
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
