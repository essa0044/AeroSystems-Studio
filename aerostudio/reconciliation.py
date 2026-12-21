"""Reconciliation report (roadmap 3.3): compare measurements with predictions across test conditions.

A condition is one prediction record: one aircraft and scenario, predicted before one test. For each outcome,
the latest measurement attached to each record counts, and earlier ones are listed as superseded. Its error is
the predicted median minus the value the student entered, in the outcome's unit. The statistics use only
correctly rounded operations (IEEE arithmetic, math.fsum and math.sqrt), so a recomputation from the exported
bundle matches exactly on any machine.

A bundle is a ZIP holding each record's exact bytes and reconciliation.json, which holds the report title, the
student's text and every computed result with the SHA-256 of their canonical JSON. Like a record's hashes, it
detects edits but is not a signature: anyone can edit a bundle and recompute its hashes. So a check that finds no
difference shows that a bundle is internally consistent and that its ensembles reproduce, not that it is the one
handed in; for that, compare the report and prediction SHA-256s the check prints with those handed in.
`python -m aerostudio.reconciliation bundle.zip` checks a bundle and exits with the status EXIT_STATUS describes.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import math
import re
import struct
import sys
import time
import zipfile
from dataclasses import dataclass, field as dataclass_field, replace
from pathlib import Path

from . import __version__, atomic_file, measured_import, model, predictions, studies, uncertainty
from .uncertainty import OUTCOMES

FORMAT = "aerostudio.reconciliation.v1"
COUNTING = "latest"
INDEX_NAME = "reconciliation.json"
MAX_CONDITIONS = 40
TITLE_CHARACTERS = 160
TEXT_CHARACTERS = predictions.HYPOTHESIS_CHARACTERS
DEFAULT_TITLE = "Reconciliation report"
# reconciliation.json holds a few short entries per measurement; this allowance covers 40 full records.
MAX_INDEX_BYTES = 8_000_000
MAX_BUNDLE_BYTES = MAX_CONDITIONS * predictions.MAX_RECORD_BYTES + MAX_INDEX_BYTES
MAX_ARCHIVE_BYTES = MAX_BUNDLE_BYTES + 1_000_000  # ZIP headers can add a little to stored data
MAX_DIRECTORY_BYTES = (
    65_536  # a ZIP central directory of MAX_CONDITIONS + 1 short names needs a few kB
)
TOP_INPUTS = 3
RESIDUE = 1e-12  # a statistic below this fraction of its outcome's largest |error| is shown as 0
# A record joins a report only if every predicted percentile lies within ±MAX_PREDICTED in its outcome's unit. No
# Studio prediction comes near it, and with the measured ranges it bounds every error. RESIDUE then clears
# floating-point residue; only a crafted record near that bound can make it show a true statistic of under about
# 1e-3 of the unit as 0.
MAX_PREDICTED = 1e9
_FILE_ATTRIBUTES = (
    0o100644 << 16
)  # a regular file readable by everyone, as studies._zip_entry writes (SC-09)
SCORED = ("Inside band", "Below band", "Above band")
TEXT_FIELDS = ("explanation", "improvement")
TEXT_NAMES = {"explanation": "explanation", "improvement": "planned improvement"}
# Studio's mapping to the two rubric items its market study documents. Points are left out on purpose.
RUBRIC_YEAR = "2026–27"
RUBRIC = {
    "explanation": "Performance Results: comparing tests with predictions",
    "improvement": "Preliminary Design: prediction methods with uncertainties",
}
RUBRIC_SOURCE = "https://aiaa.org/wp-content/uploads/2026/10/DBF-2027-Rules-Final.pdf"
RUBRIC_NOTE = (
    f"Rubric items are Studio's mapping to two items of the AIAA Design/Build/Fly {RUBRIC_YEAR} rubric, "
    f"as summarised in Studio's market study from the rules at {RUBRIC_SOURCE}. They are not the rules' "
    "wording, and the rules change every year: check the current rules."
)
ASSOCIATION = "association within the ensemble, not the cause of the difference"
NOT_WITHHELD = "Not computed: needs at least 2 scored conditions"
STATISTIC_NAMES = {"bias": "bias", "rmse": "RMSE", "withheld_rmse": "held-out RMSE"}
EXIT_STATUS = (
    "Exit status 0: the bundle is internally consistent. Every record verifies, every number matches a "
    "recomputation from the records exactly, and every ensemble re-runs here and reproduces its record with the "
    "listed input rankings. An exporting Studio of other versions that could not re-run a condition stores it as "
    "not run, with its reasons and no input ranking from it; when this Studio reproduces such a condition, a note "
    "says so, and exit 0 then says that no input ranking from it was compared. A bundle has no signature, so this "
    "cannot show that nobody edited the report or a record and recomputed its hashes: compare the report and "
    "prediction SHA-256s that the check prints with those handed in. 1: something "
    "differs, and each difference is named, such as a report that no longer matches its SHA-256, a number that "
    "does not match its recomputation, a record that no longer verifies, or an ensemble that re-runs here but does "
    "not reproduce its record. 2: the bundle cannot be read or is refused, or nothing differs but an ensemble "
    "cannot be re-run here, for example because its record names another solver or ensemble method version; the "
    "numbers are still recomputed and compared."
)
NO_SIGNATURE = (
    "A bundle has no signature, so no check can show that nobody edited it and recomputed its hashes: "
    "compare these SHA-256s with the ones handed in."
)

_INDEX_FIELDS = ("format", "report", "report_sha256")
_REPORT_FIELDS = ("title", "versions", "counting", "conditions", "text", "results")
_VERSION_FIELDS = ("studio", "solver", "ensemble")
_CONDITION_FIELDS = (
    "id",
    "file",
    "name",
    "prediction_sha256",
    "measurements",
    "last_measurement_sha256",
)
_INPUT_FIELDS = ("key", "component_id", "label", "basis", "correlation", "measurement")


@dataclass(frozen=True)
class Condition:
    """One record in the report. The name is the record's file name, a label only."""

    id: str
    name: str
    raw: bytes
    record: predictions.Record


@dataclass(frozen=True)
class Rerun:
    """A condition's re-run: "reproduced" (exactly or within rounding), "not reproduced" or "not run".

    The message is the Predictions wording, or the error of a re-run that fails or cannot be compared with its
    record; it can vary by machine, so only the status is reported. A check made without re-running shows "not
    checked", and Report.index() refuses to export it, as it refuses a pending re-run.
    """

    status: str
    message: str
    reasons: tuple[str, ...] = ()
    sensitivity: dict | None = None  # outcome key -> the ensemble's ranked inputs, when reproduced


@dataclass(frozen=True)
class Report:
    title: str
    conditions: tuple[Condition, ...]
    text: dict
    results: dict
    versions: dict

    @property
    def pending(self) -> bool:
        return any(entry["reproduction"] == "pending" for entry in self.results["conditions"])

    def data(self) -> dict:
        """The hashed part of reconciliation.json."""
        conditions = [
            {
                "id": item.id,
                "file": f"records/{item.id}.json",
                "name": item.name,
                "prediction_sha256": item.record.prediction_sha256,
                "measurements": len(item.record.measurements),
                "last_measurement_sha256": item.record.measurements[-1]["sha256"],
            }
            for item in self.conditions
        ]
        return {
            "title": self.title,
            "versions": self.versions,
            "counting": COUNTING,
            "conditions": conditions,
            "text": self.text,
            "results": self.results,
        }

    @property
    def sha256(self) -> str:
        return predictions.sha256_hex(predictions.canonical_json(self.data()))

    def index(self) -> dict:
        """The content of reconciliation.json. Refused while re-runs are pending or text is invalid."""
        if self.pending:
            raise ValueError(
                "Studio is still re-running the conditions' ensembles. Export when it finishes."
            )
        if any(entry["reproduction"] == "not checked" for entry in self.results["conditions"]):
            raise ValueError(
                "The conditions' ensembles were not re-run, so this report cannot be exported."
            )
        where = _not_finite(self.results, ("results",))
        if where:
            raise ValueError(f"The report cannot be exported: {where} is not a finite number.")
        data = self.data()
        index = {
            "format": FORMAT,
            "report": data,
            "report_sha256": predictions.sha256_hex(predictions.canonical_json(data)),
        }
        _check_index(index)
        return index

    def condition(self, condition_id) -> Condition:
        return next(item for item in self.conditions if item.id == condition_id)

    def condition_results(self, condition_id) -> dict:
        return next(item for item in self.results["conditions"] if item["id"] == condition_id)

    def outcome_results(self, key) -> dict | None:
        return next((item for item in self.results["outcomes"] if item["outcome"] == key), None)


@dataclass(frozen=True)
class Bundle:
    index: dict
    records: tuple[bytes, ...]


@dataclass(frozen=True)
class Check:
    """What a bundle check found. Differences are definite; unchecked items could not be checked here; notes,
    such as a condition re-run here that the exporting Studio could not re-run, change no exit status.

    Conditions are the bundled records as parsed, in index order, with None for one that does not load or cannot
    join a report; they are there even when no results were recomputed. Re-runs map each condition ID, in condition
    order, to the re-run the check used: one given, one made here, or, with rerun False and none given, one that is
    "not checked". They are empty when no results were recomputed, as nothing was re-run.
    """

    report: Report | None
    differences: tuple[str, ...]
    unchecked: tuple[str, ...]
    notes: tuple[str, ...] = ()
    conditions: tuple[Condition | None, ...] = ()
    reruns: dict[str, Rerun] = dataclass_field(default_factory=dict)

    @property
    def exit_code(self) -> int:
        return 1 if self.differences else 2 if self.unchecked else 0


class _Refused(ValueError):
    """A JSON value the strict loader refuses, reported as it is rather than as invalid JSON."""


def _not_finite(value, path) -> str | None:
    """The place of the first float in value that is infinite or NaN, such as "results › outcomes › peak_temp_c ›
    rmse", or None. JSON cannot hold such a number, so an export refuses it in plain words."""
    stack = [(value, path)]
    while stack:
        item, where = stack.pop()
        if isinstance(item, dict):
            stack += [(entry, (*where, str(key))) for key, entry in reversed(item.items())]
        elif isinstance(item, list):
            stack += [
                (entry, (*where, _label(entry, index)))
                for index, entry in reversed(list(enumerate(item)))
            ]
        elif type(item) is float and not math.isfinite(item):
            return " › ".join(where)
    return None


# Conditions


def parse_record_bytes(raw: bytes) -> predictions.Record:
    """Parse a record's bytes exactly as predictions.load_record() parses a file."""
    if len(raw) > predictions.MAX_RECORD_BYTES:
        raise ValueError("Prediction records must be 4 MB or smaller.")
    try:
        data = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=predictions._unique_fields,
            parse_constant=predictions._finite,
            parse_float=predictions._finite,
        )
    except predictions._Refused:
        raise
    except (ValueError, RecursionError) as exc:
        raise ValueError("Prediction record must contain valid UTF-8 JSON.") from exc
    try:
        return predictions.parse_record(data)
    except RecursionError as exc:  # hashing a value nested deeper than json.dumps allows
        raise ValueError("Prediction record is nested too deeply.") from exc


def read_record_file(path) -> bytes:
    with Path(path).open("rb") as handle:
        raw = measured_import.read_limited(
            handle, predictions.MAX_RECORD_BYTES
        )  # not 4 MB for any file
    if len(raw) > predictions.MAX_RECORD_BYTES:
        raise ValueError("Prediction records must be 4 MB or smaller.")
    return raw


def record_name(path) -> str:
    """A file name that is safe to store and show: printable, without a folder, at most 255 characters."""
    name = "".join(
        char if char.isprintable() and char not in "/\\" else "?" for char in Path(path).name
    )
    return name[: predictions.FILE_NAME_CHARACTERS].strip() or "record.json"


def _same_as(conditions, record):
    """The first condition holding the same prediction or the same aircraft and scenario, with which, or None."""
    for other in conditions:
        if other.record.prediction_sha256 == record.prediction_sha256:
            return other, "prediction"
        if (
            other.record.prediction["aircraft_fingerprint"]
            == record.prediction["aircraft_fingerprint"]
        ):
            return other, "aircraft"
    return None


def _whole_number_problem(data, label=lambda item, index: str(index + 1)) -> str | None:
    """Where JSON data holds a whole number too large for a float, which no statistic can use, or None.

    JSON numbers with a fraction or exponent are already finite floats; a whole number such as 10**400 parses as
    an exact integer. A list entry is named by label(entry, index).
    """
    stack = [(data, ())]
    while stack:  # without recursion: JSON may nest as deeply as the parser allows
        value, path = stack.pop()
        if isinstance(value, dict):
            stack += [(item, (*path, str(key))) for key, item in reversed(value.items())]
        elif isinstance(value, list):
            stack += [
                (item, (*path, label(item, index)))
                for index, item in reversed(list(enumerate(value)))
            ]
        elif type(value) is int:
            try:
                float(value)
            except OverflowError:
                return (
                    f"a {len(str(abs(value)))}-digit whole number at {_clip(' › '.join(path), 200)}, too large "
                    "for Studio to compute with"
                )
    return None


def _number_problem(record) -> str | None:
    """Where a record holds a whole number too large for a float, or None. Such a record still loads in the
    Predictions workspace, so only a report refuses it."""
    return _whole_number_problem(record.data)


def _band_problem(record) -> str | None:
    """The first predicted percentile beyond ±MAX_PREDICTED in its outcome's unit, described, or None.

    Only a hand-edited record holds one. Refusing it bounds every error, so no statistic shows a residue that
    hides a measured value, and no error is too large for floating point.
    """
    for key, outcome in record.prediction["outcomes"].items():
        label, unit = OUTCOMES[key]
        for field, name in predictions._PERCENTILES.items():
            value = outcome[field]
            if value is not None and not abs(value) <= MAX_PREDICTED:
                return (
                    f"a {_lower(label)} {name} of {_clip(repr(value), 40)} {unit}, outside the "
                    f"±{MAX_PREDICTED:,.0f} {unit} a report accepts"
                )
    return None


def _unusable(record) -> str | None:
    """Why no statistic can use a record that loads, worded to follow its file name, or None."""
    problem = _number_problem(record)
    if problem:
        return f"holds {problem}"
    problem = _band_problem(record)
    return f"predicts {problem}" if problem else None


def admit(conditions, name, raw) -> predictions.Record:
    """Check that a record can join the report, or raise ValueError naming the file and saying why not."""
    if len(conditions) >= MAX_CONDITIONS:
        raise ValueError(
            f"A report can hold at most {MAX_CONDITIONS} conditions, so {name} was not added."
        )
    try:
        record = parse_record_bytes(raw)
    except ValueError as err:
        raise ValueError(
            f"{name} is not a prediction record Studio can read, so it was not added. {err}"
        ) from err
    problem = _unusable(record)
    if problem:
        raise ValueError(f"{name} {problem}, so it was not added.")
    if not record.verified:
        raise ValueError(f"{name} cannot be verified, so it was not added. {record.problems[0]}")
    if not record.measurements:
        raise ValueError(
            f"{name} has no measurements yet. Attach what you measured in the Predictions workspace, "
            "then add the record."
        )
    same = _same_as(conditions, record)
    if same and same[1] == "prediction":
        other = same[0]
        raise ValueError(
            f"{name} holds the same prediction as {other.name} ({other.id}), which is already in "
            "the report."
        )
    if same:
        other = same[0]
        raise ValueError(
            f"{name} and {other.name} ({other.id}) describe the same aircraft and scenario. "
            f"Repeated tests of one condition belong in one record: attach each measurement to "
            f"{other.name}."
        )
    return record


def numbered(items) -> tuple[Condition, ...]:
    """Number (name, raw, record) items C1… by prediction time, then prediction SHA-256, whatever the order."""
    ordered = sorted(
        items, key=lambda item: (item[2].prediction["created_utc"], item[2].prediction_sha256)
    )
    return tuple(
        Condition(f"C{number}", name, raw, record)
        for number, (name, raw, record) in enumerate(ordered, 1)
    )


def add_records(conditions, paths) -> tuple[tuple[Condition, ...], tuple[str, ...]]:
    """Admit record files in turn to the conditions.

    Returns every condition, renumbered, and one plain message naming each refused file.
    """
    items = [(item.name, item.raw, item.record) for item in conditions]
    refusals = []
    for path in paths:
        name = record_name(path)
        try:
            raw = read_record_file(path)
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            refusals.append(
                f"{name} could not be read, so it was not added. {reason}"
                f"{'' if reason.endswith('.') else '.'}"
            )
            continue
        try:
            record = admit(numbered(items), name, raw)
        except ValueError as err:
            refusals.append(str(err))
            continue
        items.append((name, raw, record))
    return numbered(items), tuple(refusals)


def rerun_condition(record: predictions.Record) -> Rerun:
    """Re-run a record's ensemble as the Predictions workspace does and keep its input ranking if reproduced."""
    try:
        plan = predictions.reproduction_plan(record)
    except (
        ValueError,
        TypeError,
        KeyError,
        RecursionError,
    ) as err:  # an aircraft no loader anticipates
        reason = f"This Studio cannot load the recorded aircraft: {err}"
        return Rerun("not run", f"Not re-run: {reason}", (reason,))
    if not plan.runnable:
        return Rerun("not run", predictions.not_run(plan).message, plan.reasons)
    try:
        result = predictions.rerun(plan)
    except (ValueError, ArithmeticError) as err:
        return Rerun("not reproduced", f"The re-run failed: {err}")
    try:
        reproduction = predictions.assess(record, plan, result)
    except (
        ValueError,
        ArithmeticError,
    ) as err:  # a recorded number too large to compare, such as 10**400
        return Rerun("not reproduced", f"The re-run could not be compared with the record: {err}")
    if reproduction.status in ("exact", "rounding"):
        return Rerun(
            "reproduced",
            reproduction.message,
            (),
            {key: result.outcomes[key].sensitivity for key in OUTCOMES},
        )
    return Rerun("not reproduced", reproduction.message)


def rerun_all(conditions) -> dict:
    return {item.record.prediction_sha256: rerun_condition(item.record) for item in conditions}


# Results


def _ranges(numbers) -> str:
    """Condition numbers as compact ranges: [1, 2, 3, 5] gives "C1–C3, C5"."""
    parts, start = [], None
    for index, number in enumerate(numbers):
        start = number if start is None else start
        if index + 1 == len(numbers) or numbers[index + 1] != number + 1:
            parts.append(f"C{start}" if start == number else f"C{start}–C{number}")
            start = None
    return ", ".join(parts)


def _grouped(values, describe) -> str:
    groups = {}
    for number, value in enumerate(values, 1):
        groups.setdefault(value, []).append(number)
    return ", ".join(f"{_ranges(numbers)} {describe(value)}" for value, numbers in groups.items())


def _spread_format(spreads):
    """How to show spreads side by side: with :g, or with repr when two different spreads would read the same."""
    distinct = set(spreads)
    if len({f"{value:g}" for value in distinct}) < len(distinct):
        return repr
    return lambda value: f"{value:g}"


def version_flag(conditions) -> str | None:
    """One plain line naming conditions predicted with different model versions or spreads, or None."""
    parts, mixed = [], []
    for field in ("solver", "ensemble"):
        values = [item.record.prediction["versions"][field] for item in conditions]
        if len(set(values)) > 1:
            parts.append(_grouped(values, lambda value, field=field: f"{field} {value}"))
    if parts:
        mixed.append("model versions")
    spreads = [item.record.prediction["method"]["spread"] for item in conditions]
    if len(set(spreads)) > 1:
        shown = _spread_format(spreads)
        parts.append(_grouped(spreads, lambda value: f"spread {shown(value)}×"))
        mixed.append("spreads")
    if not parts:
        return None
    return f"Conditions were predicted with different {' and '.join(mixed)}: {'; '.join(parts)}."


def _latest(record) -> dict:
    latest = {}
    for number, entry in enumerate(record.measurements, 1):
        latest[entry["outcome"]] = number
    return latest


def _input_entry(record, score) -> dict:
    # The suggested measurement is the running Studio's wording, for display only, so a check does not compare it.
    assumption = score.assumption
    recorded = next(
        (
            item
            for item in record.prediction["sampled_inputs"]
            if (item["key"], item["component_id"]) == (assumption.key, assumption.component_id)
        ),
        {},
    )
    return {
        "key": assumption.key,
        "component_id": assumption.component_id,
        "label": recorded.get("label", assumption.label),
        "basis": recorded.get("basis", assumption.basis),
        "correlation": score.correlation,
        "measurement": assumption.measurement,
    }


def _close(stored, fresh) -> bool:
    """Within 3.1's reproduction tolerance of the stored value."""
    return abs(fresh - stored) <= max(
        predictions.RELATIVE_TOLERANCE * abs(stored), predictions.ABSOLUTE_TOLERANCE
    )


def _top_scores(ranked) -> list:
    """The TOP_INPUTS inputs with the largest |ρ|, then every other input whose |ρ| ties the last of them."""
    top = list(ranked[:TOP_INPUTS])
    if len(top) == TOP_INPUTS:
        last = abs(top[-1].correlation)
        top += [score for score in ranked[TOP_INPUTS:] if _close(last, abs(score.correlation))]
    return top


def _tie_numbers(magnitudes) -> list[int]:
    """Rank numbers for |ρ| in ranked order, numbering an input whose |ρ| ties the one before alike: 1, 2, 2, 4."""
    numbers = []
    for index, magnitude in enumerate(magnitudes):
        numbers.append(
            numbers[-1] if index and _close(magnitudes[index - 1], magnitude) else index + 1
        )
    return numbers


def _inputs(condition, key, rerun):
    if rerun is None or rerun.status != "reproduced":
        return None
    return [_input_entry(condition.record, score) for score in _top_scores(rerun.sensitivity[key])]


def _mean(values) -> float | None:
    """fsum(values) / len(values), or None when the sum overflows."""
    try:
        mean = math.fsum(values) / len(values)
    except OverflowError:  # "intermediate overflow in fsum"
        return None
    return mean if math.isfinite(mean) else None


def _root_mean_square(values) -> tuple[float | None, str | None]:
    """sqrt(fsum(v²) / len(values)), or None with why not: "overflow" when a square or the sum is too large, or
    "underflow" when values that are not all 0 give a mean square below the smallest normal float, 0 or subnormal,
    whose lost precision would show an RMS below |mean|."""
    try:
        mean_square = math.fsum(value * value for value in values) / len(values)
    except OverflowError:
        return None, "overflow"
    if not math.isfinite(mean_square):  # a square overflowed to infinity
        return None, "overflow"
    if mean_square < sys.float_info.min and any(values):
        return None, "underflow"
    return math.sqrt(mean_square), None


def error_statistics(errors) -> dict:
    """Bias, RMSE and the leave-one-out held-out errors of errors (median − measured), in condition order.

    Withholding each condition in turn, its held-out error is its error minus the mean error of the others: what a
    bias correction estimated without it leaves. Held-out values need at least 2 errors and are None otherwise.
    Only correctly rounded operations are used, so any machine recomputes the same values.

    A statistic that floating point cannot hold is not computed: it is None, and "not_computed" maps its name to
    "overflow" (a sum or square too large) or "underflow" (squares of errors that are not all 0 too small for
    floating point to hold precisely).
    "not_computed" is present only then, so ordinary errors give exactly the result they always have.
    """
    errors = list(errors)
    n = len(errors)
    result = {
        "n": n,
        "bias": None,
        "rmse": None,
        "others_bias": None,
        "held_out": None,
        "held_out_rms": None,
    }
    failed = {}
    if n:
        result["bias"] = _mean(errors)
        if result["bias"] is None:
            failed["bias"] = "overflow"
        result["rmse"], cause = _root_mean_square(errors)
        if cause:
            failed["rmse"] = cause
    if n >= 2:
        others = [_mean(errors[:index] + errors[index + 1 :]) for index in range(n)]
        held_out = [None if bias is None else error - bias for error, bias in zip(errors, others)]
        if all(value is not None and math.isfinite(value) for value in held_out):
            result.update(others_bias=others, held_out=held_out)
            result["held_out_rms"], cause = _root_mean_square(held_out)
            if cause:
                failed["held_out_rms"] = cause
        else:
            failed.update(held_out="overflow", held_out_rms="overflow")
    if failed:
        result["not_computed"] = failed
    return result


# error_statistics() names → the names of an outcome's results
_RESULT_NAMES = {
    "bias": "bias",
    "rmse": "rmse",
    "held_out": "withheld",
    "held_out_rms": "withheld_rmse",
}


def _outcome_results(key, rows, reruns) -> dict:
    """Statistics for one outcome from (condition, counted comparison) pairs in condition order."""
    scored = [(condition, row.error) for condition, row in rows if row.error is not None]
    statistics = error_statistics(error for _, error in scored)
    n = statistics["n"]

    def having(status):
        return [condition.id for condition, row in rows if row.status == status]

    entry = {
        "outcome": key,
        "counted": len(rows),
        "n": n,
        "inside": len(having("Inside band")),
        "below": having("Below band"),
        "above": having("Above band"),
        "not_predicted": having("Not predicted"),
        "after_end": having("After scenario end"),
        "bias": statistics["bias"],
        "rmse": statistics["rmse"],
        "largest": None,
        "withheld": None,
        "withheld_rmse": statistics["held_out_rms"],
        "sensitivity": None,
    }
    if statistics.get("not_computed"):  # only then, so that ordinary results keep their exact form
        entry["not_computed"] = {
            _RESULT_NAMES[name]: cause for name, cause in statistics["not_computed"].items()
        }
    if n:
        largest, error = max(scored, key=lambda item: abs(item[1]))  # the first condition on a tie
        entry["largest"] = {"condition": largest.id, "error": error}
        entry["sensitivity"] = {
            "condition": largest.id,
            "inputs": _inputs(largest, key, reruns.get(largest.record.prediction_sha256)),
        }
    if n >= 2 and statistics["held_out"] is not None:
        entry["withheld"] = [
            {"condition": condition.id, "error": error, "others_bias": others, "corrected": held}
            for (condition, error), others, held in zip(
                scored, statistics["others_bias"], statistics["held_out"]
            )
        ]
    return entry


def compute_results(conditions, reruns=None) -> dict:
    """Every computed result of a report. Re-runs map prediction SHA-256 to Rerun; missing ones are pending."""
    reruns = reruns or {}
    measurements, counted = [], {}
    for condition in conditions:
        latest = _latest(condition.record)
        for row in predictions.compare(condition.record):
            last = latest[row.outcome]
            measurements.append(
                {
                    "condition": condition.id,
                    "number": row.number,
                    "outcome": row.outcome,
                    "status": row.status,
                    "error": row.error,
                    "superseded_by": None if row.number == last else last,
                }
            )
            if row.number == last:
                counted[condition.id, row.outcome] = row
    outcomes = []
    for key in OUTCOMES:
        rows = [
            (condition, counted[condition.id, key])
            for condition in conditions
            if (condition.id, key) in counted
        ]
        if rows:
            outcomes.append(_outcome_results(key, rows, reruns))
    statuses = []
    for condition in conditions:
        rerun = reruns.get(condition.record.prediction_sha256)
        statuses.append(
            {
                "id": condition.id,
                "reproduction": rerun.status if rerun else "pending",
                "not_run_reasons": list(rerun.reasons)
                if rerun and rerun.status == "not run"
                else [],
            }
        )
    return {
        "flag": version_flag(conditions),
        "conditions": statuses,
        "measurements": measurements,
        "outcomes": outcomes,
    }


def current_versions() -> dict:
    return {
        "studio": __version__,
        "solver": model.SOLVER_VERSION,
        "ensemble": uncertainty.ENSEMBLE_VERSION,
    }


def _report_text(text, results) -> dict:
    """The student's text for the outcomes in the table, stripped, leaving out outcomes with none."""
    kept = {}
    for entry in results["outcomes"]:
        fields = (text or {}).get(entry["outcome"]) or {}
        values = {field: (fields.get(field) or "").strip() for field in TEXT_FIELDS}
        if any(values.values()):
            kept[entry["outcome"]] = values
    return kept


def build_report(title, conditions, text=None, reruns=None) -> Report:
    results = compute_results(conditions, reruns)
    title = title.strip() if isinstance(title, str) else ""
    return Report(
        title or DEFAULT_TITLE,
        tuple(conditions),
        _report_text(text, results),
        results,
        current_versions(),
    )


def with_text(report: Report, title, text) -> Report:
    """The report with another title and student text, stored as build_report() stores them, and the same results.

    Nothing is recomputed, so the Reconciliation workspace can follow typing, and a report that check_bundle()
    recomputed keeps the results of the re-runs it made.
    """
    title = title.strip() if isinstance(title, str) else ""
    return replace(report, title=title or DEFAULT_TITLE, text=_report_text(text, report.results))


# Display text shared by the panel, the HTML and the headless check


def outcome_title(key) -> str:
    label, unit = OUTCOMES[key]
    return f"{label} ({unit})"


def _lower(text) -> str:
    return text[:1].lower() + text[1:]


def _clip(text, limit=80) -> str:
    text = " ".join(str(text).split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _signed(value) -> str:
    return (
        f"{value:+.3g}" if value else "0"
    )  # zero, or a residue _shown() clears, reads as plain 0 (SC-06)


def _plain(value) -> str:
    return f"{(value or 0.0):.3g}"


def _join(words) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _capital(text) -> str:
    return text[:1].upper() + text[1:]


def _shown(entry, value):
    """A statistic as shown: 0 when |value| < RESIDUE × the outcome's largest |error|, such as the 1.4e-17 that
    four identical errors of 0.1 leave. Display only: the stored value is unchanged."""
    largest = entry.get("largest")
    if value is None or not largest:
        return value
    return 0.0 if abs(value) < RESIDUE * abs(largest["error"]) else value


def _not_computed(entry, field) -> str | None:
    """Why floating point could not hold an outcome's statistic, naming the outcome, or None if it was computed."""
    cause = (entry.get("not_computed") or {}).get(field)
    if cause is None:
        return None
    what = _lower(OUTCOMES[entry["outcome"]][0])
    if cause == "underflow":
        return f"the {what} errors are too small for floating point to square precisely"
    return f"the {what} errors are too large for floating point"


def _statistic(entry, field) -> str:
    """Bias as "+3.75 °C", RMSE or held-out RMSE as "3.79 °C"."""
    value = _shown(entry, entry[field])
    return f"{_signed(value) if field == 'bias' else _plain(value)} {OUTCOMES[entry['outcome']][1]}"


def _statistic_cell(entry, field) -> str:
    reason = _not_computed(entry, field)
    return f"Not computed: {reason}" if reason else f"{_statistic(entry, field)} (n = {entry['n']})"


def _statistics_text(entry, fields) -> list[str]:
    """Sentences for the statistics in fields: those computed with n, then those not computed, with why."""
    computed = [
        f"{STATISTIC_NAMES[field]} {_statistic(entry, field)}"
        for field in fields
        if not _not_computed(entry, field)
    ]
    sentences = [f"{_join(computed)} (n = {entry['n']})."] if computed else []
    reasons = {}
    for field in fields:
        reason = _not_computed(entry, field)
        if reason:
            reasons.setdefault(reason, []).append(STATISTIC_NAMES[field])
    return sentences + [
        f"{_join(names)} not computed: {reason}." for reason, names in reasons.items()
    ]


def condition_scenario(record) -> str:
    aircraft = record.prediction["aircraft"]
    name = aircraft.get("name")
    scenario = aircraft["scenario"]
    parts = []
    if predictions._number(scenario.get("ambient_c")):
        parts.append(f"{scenario['ambient_c']:g} °C ambient")
    fault = scenario.get("fault")
    if fault == "None":
        parts.append("no fault")
    elif isinstance(fault, str):
        at = scenario.get("fault_min")
        parts.append(
            f"{_lower(_clip(fault, 40))} at {at:g} min"
            if predictions._number(at)
            else _clip(fault, 40)
        )
    parts.append(f"{scenario['duration_min']:g} min scenario")
    return f"{_clip(name) if isinstance(name, str) else 'Unnamed aircraft'}: {', '.join(parts)}"


def condition_ensemble(record, spread_text=None) -> str:
    """The ensemble settings. spread_text formats the spread; condition_rows() passes one that tells apart
    spreads that :g would show alike."""
    prediction = record.prediction
    method, versions = prediction["method"], prediction["versions"]
    spread = (spread_text or _spread_format([method["spread"]]))(method["spread"])
    return (
        f"{method['samples']} samples · seed {method['seed']} · spread {spread}× · "
        f"solver {versions['solver']} · ensemble {versions['ensemble']}"
    )


def condition_measurements(report, condition) -> str:
    rows = [entry for entry in report.results["measurements"] if entry["condition"] == condition.id]
    superseded = sum(entry["superseded_by"] is not None for entry in rows)
    return f"{len(rows)} ({len(rows) - superseded} counted, {superseded} superseded)"


def reproduction_text(entry) -> str:
    status = entry["reproduction"]
    if status == "pending":
        return "Re-running…"
    if status == "not checked":
        return "Not re-run here"
    if status == "not run":
        return f"Not re-run: {' '.join(entry['not_run_reasons'])}"
    return status.capitalize()


def agreement_cells(entry) -> tuple[str, ...]:
    """Outcome, counted, scored n, inside band, bias, RMSE, held-out RMSE and largest discrepancy."""
    key, n = entry["outcome"], entry["n"]
    unit = OUTCOMES[key][1]
    unscored = entry["counted"] - n
    counted = f"{entry['counted']}" + (f" ({unscored} not scored)" if unscored else "")
    if not n:
        return (outcome_title(key), counted, "0", "—", "No scored measurement", "—", "—", "—")
    largest = entry["largest"]
    return (
        outcome_title(key),
        counted,
        "1 (one condition)" if n == 1 else str(n),
        f"{entry['inside']} of {n}",
        _statistic_cell(entry, "bias"),
        _statistic_cell(entry, "rmse"),
        _statistic_cell(entry, "withheld_rmse") if n >= 2 else NOT_WITHHELD,
        f"{largest['condition']}: {_signed(largest['error'])} {unit}",
    )


def difference_summary(entry) -> str:
    """Studio's part of the Difference row."""
    key, n = entry["outcome"], entry["n"]
    unit = OUTCOMES[key][1]
    if n:
        largest = entry["largest"]
        parts = [
            f"Largest discrepancy: {largest['condition']}, median − measured {_signed(largest['error'])} {unit}."
        ]
        parts += [
            f"{words}: {', '.join(entry[field]) or 'none'}."
            for field, words in (("below", "Below band"), ("above", "Above band"))
        ]
    else:
        parts = [
            "No scored measurement."
        ]  # nothing was compared with a band, so no band position is listed
    if entry["not_predicted"]:
        parts.append(f"Not predicted: {', '.join(entry['not_predicted'])}.")
    if entry["after_end"]:
        parts.append(f"After scenario end, not scored: {', '.join(entry['after_end'])}.")
    if n >= 2:
        parts += [
            _capital(sentence)
            for sentence in _statistics_text(entry, ("bias", "rmse", "withheld_rmse"))
        ]
    elif n == 1:
        sentences = _statistics_text(entry, ("bias", "rmse"))
        parts += [
            f"One condition: {sentences[0]}",
            *(_capital(sentence) for sentence in sentences[1:]),
            f"Held-out RMSE: {_lower(NOT_WITHHELD)}.",
        ]
    return " ".join(parts)


def _unranked(report, condition_id, key, what) -> str:
    """Why a reproduced ensemble ranks no input for an outcome.

    Spearman ρ needs inputs that vary, at least 3 runs and runs that differ. With all three it is computed for every
    sampled input, and with continuous inputs it is practically never exactly 0 for all of them, so equal 5th and
    95th percentiles with nothing ranked mean that every run gave the same value.
    """
    prediction = report.condition(condition_id).record.prediction
    outcome, samples = prediction["outcomes"][key], prediction["method"]["samples"]
    emptied = key == "time_to_empty_min" and outcome["observed"] < samples
    if prediction["method"]["spread"] == 0:
        return f"{condition_id}'s ensemble has spread 0, so no input was varied and none is ranked for {what}."
    if outcome["observed"] < 3:
        runs = (
            f"only {outcome['observed']} of {samples} runs emptied"
            if emptied
            else f"its ensemble has only {outcome['observed']} run{'s' if outcome['observed'] != 1 else ''}"
        )
        return f"No input is ranked for {what}: {runs}, too few to rank inputs (needs 3)."
    if outcome["p05"] == outcome["p95"]:
        return (
            f"Every run{' that emptied' if emptied else ''} gives the same value for {what}, so no input is "
            "ranked."
        )
    return f"No sampled input is associated with {what}."  # ρ was computed, and no input's was other than 0


def improvement_summary(report, entry) -> str:
    """Studio's part of the Improvement row: the inputs most associated with the largest discrepancy's spread."""
    key = entry["outcome"]
    sensitivity = entry["sensitivity"]
    if sensitivity is None:
        return "No scored measurement, so no condition's ensemble is examined."
    condition_id, inputs = sensitivity["condition"], sensitivity["inputs"]
    what = f"{condition_id}'s predicted {_lower(OUTCOMES[key][0])}"
    status = report.condition_results(condition_id)
    if inputs is None:
        if status["reproduction"] == "pending":
            return f"Re-running {condition_id}'s ensemble to rank the inputs behind {what}…"
        if status["reproduction"] == "not checked":
            return f"{condition_id}'s ensemble was not re-run here, so the inputs behind {what} are not ranked."
        if status["reproduction"] == "not run":
            return (
                f"{condition_id}'s ensemble was not re-run, so the inputs behind {what} are not ranked. "
                + " ".join(status["not_run_reasons"])
            )
        return f"{condition_id}'s ensemble was not reproduced, so the inputs behind {what} are not ranked."
    if not inputs:
        return _unranked(report, condition_id, key, what)
    lines = [f"Inputs most associated with {what} (Spearman ρ: {ASSOCIATION}):"]
    # Every input whose |ρ| ties the third is listed, and tied inputs share a number.
    for number, item in zip(_tie_numbers([abs(item["correlation"]) for item in inputs]), inputs):
        measurement = item["measurement"]
        suggestion = (
            f" Suggested measurement: {measurement}"
            if isinstance(measurement, str) and measurement.strip()
            else ""
        )  # only where the input carries the text, never made up here
        lines.append(
            f"{number}. {item['label']}: ρ {item['correlation']:+.2f}, evidence basis {item['basis']}."
            f"{suggestion}"
        )
    outcome = report.condition(condition_id).record.prediction["outcomes"][key]
    samples = report.condition(condition_id).record.prediction["method"]["samples"]
    if outcome["observed"] < samples:
        lines.append(f"Ranked over the {outcome['observed']} of {samples} runs that emptied.")
    return "\n".join(lines)


def comparisons(report) -> dict:
    """compare() rows of every condition, keyed by (condition ID, measurement number)."""
    return {
        (condition.id, row.number): row
        for condition in report.conditions
        for row in predictions.compare(condition.record)
    }


def measurement_cells(report, rows=None) -> list[tuple[str, ...]]:
    """Condition, #, outcome, measured, band, median, position, error, counting and method, for every entry."""
    rows = rows if rows is not None else comparisons(report)
    cells = []
    for entry in report.results["measurements"]:
        row = rows[entry["condition"], entry["number"]]
        unit = row.unit
        cells.append(
            (
                entry["condition"],
                str(entry["number"]),
                row.label,
                f"{row.value:.6g} {unit}",
                f"{row.p05:.4g}–{row.p95:.4g} {unit}" if row.p05 is not None else "—",
                f"{row.p50:.4g} {unit}" if row.p50 is not None else "—",
                row.status,
                f"{_signed(row.error)} {unit}" if row.error is not None else "—",
                "Counted"
                if entry["superseded_by"] is None
                else f"Superseded by measurement {entry['superseded_by']}",
                " ".join(row.method_note.split()),
            )
        )
    return cells


def measurement_notes(report, rows=None) -> list[str]:
    """Each measurement's compare() note, such as how a time-to-empty band was formed, as "C1 measurement 1: …"."""
    rows = rows if rows is not None else comparisons(report)
    return [
        f"{entry['condition']} measurement {entry['number']}: {rows[entry['condition'], entry['number']].note}"
        for entry in report.results["measurements"]
        if rows[entry["condition"], entry["number"]].note
    ]


def chart_points(report, key) -> list[tuple[str, float, float, float, float]]:
    """(condition, measured, p05, p50, p95) for each scored counted measurement of an outcome."""
    rows = comparisons(report)
    return [
        (entry["condition"], row.value, row.p05, row.p50, row.p95)
        for entry in report.results["measurements"]
        if entry["outcome"] == key and entry["superseded_by"] is None and entry["error"] is not None
        for row in (rows[entry["condition"], entry["number"]],)
    ]


def chart_description(report, key) -> str:
    entry = report.outcome_results(key)
    label, unit = OUTCOMES[key]
    points = chart_points(report, key)
    if not points:
        return f"No scored measurement of {_lower(label)} to plot."
    statistics = " ".join(
        _capital(sentence) for sentence in _statistics_text(entry, ("bias", "rmse"))
    )
    return (
        f"Predicted median against measured {_lower(label)} in {unit} for {_ranges_of(points)}, with 5th–95th "
        f"percentile bars and a dashed 1:1 line. Points above the line are over-predicted. {statistics}"
    )


def _ranges_of(points) -> str:
    return _ranges([int(point[0][1:]) for point in points])


def chart_caption(report, key) -> str | None:
    """The conditions an outcome's predicted-versus-measured chart leaves out, each with why, such as "Left out: C1
    (after scenario end); C3–C4 (no time to empty measured).", or None when it plots every condition."""
    counted = {
        entry["condition"]: entry
        for entry in report.results["measurements"]
        if entry["outcome"] == key and entry["superseded_by"] is None
    }
    reasons = {}
    for condition in report.conditions:
        entry = counted.get(condition.id)
        if entry is not None and entry["error"] is not None:
            continue  # plotted
        reason = (
            f"no {_lower(OUTCOMES[key][0])} measured" if entry is None else _lower(entry["status"])
        )  # "after scenario end" or "not predicted", as compare() places it
        reasons.setdefault(reason, []).append(int(condition.id[1:]))
    if not reasons:
        return None
    return (
        "Left out: "
        + "; ".join(f"{_ranges(numbers)} ({reason})" for reason, numbers in reasons.items())
        + "."
    )


def supporting_files(report) -> list[str]:
    lines = []
    for condition in report.conditions:
        for number, entry in enumerate(condition.record.measurements, 1):
            file = entry["file"]
            if file:
                lines.append(
                    f"{condition.id} measurement {number}: {file['name']} · {file['size_bytes']:,} bytes · "
                    f"SHA-256 {file['sha256']}"
                )
    return lines


# HTML

_STYLE = """body { font-family: sans-serif; color: #172d37; }
h1 { font-size: 20pt; } h2 { font-size: 14pt; margin-top: 18px; } h3 { font-size: 11pt; }
table { border-collapse: collapse; margin-bottom: 10px; }
th, td { border: 1px solid #9fb1b8; padding: 3px 5px; text-align: left; vertical-align: top; }
th { background-color: #eef3f4; }
.note { color: #46616a; }
.flag { font-weight: bold; }
code { font-family: monospace; }"""


def _cell(text) -> str:
    return html.escape(str(text)).replace("\n", "<br>")


def _table(headers, rows) -> str:
    head = "".join(f"<th>{_cell(header)}</th>" for header in headers)
    body = "".join(
        "<tr>" + "".join(f"<td>{_cell(value)}</td>" for value in row) + "</tr>" for row in rows
    )
    return f'<table border="1" cellspacing="0" cellpadding="3"><tr>{head}</tr>{body}</table>'


def _paragraph(text, kind="") -> str:
    style = f' class="{kind}"' if kind else ""
    return f"<p{style}>{_cell(text)}</p>"


CONDITION_HEADERS = (
    "Condition",
    "Record file",
    "Aircraft and scenario",
    "Predicted (UTC)",
    "Ensemble",
    "Measurements",
    "Reproduction",
)
AGREEMENT_HEADERS = (
    "Outcome",
    "Conditions counted",
    "Scored (n)",
    "Inside band",
    "Bias (median − measured)",
    "RMSE",
    "Held-out RMSE after bias correction",
    "Largest discrepancy",
)
MEASUREMENT_HEADERS = (
    "Condition",
    "#",
    "Outcome",
    f"Measured ({predictions.ORIGIN})",
    "Predicted band",
    "Median",
    "Position",
    "Median − measured",
    "Counting",
    "How it was measured",
)
DIFFERENCE_HEADERS = (
    "Outcome",
    "Row",
    "Studio's summary",
    "Student's text",
    f"Rubric item (DBF {RUBRIC_YEAR})",
)
WITHHELD_HEADERS = (
    "Withheld condition",
    "Median − measured",
    "Bias from the other conditions",
    "Error after correcting by that bias",
)
STATISTICS_NOTE = (
    "For each outcome, the latest measurement in each record counts. Its error is the predicted median minus the "
    "measured value, in the outcome's unit; positive means over-predicted. Bias is the mean error and RMSE the root "
    "mean square error over the n scored conditions. Withholding one condition at a time, the bias estimated from "
    "the other conditions is subtracted from the withheld condition's error, and the held-out RMSE is the RMSE of "
    "those corrected errors. Uncorrected errors involve no fitting; corrected ones show whether a bias correction "
    "carries to a condition it was not estimated from. Bands are 5th to 95th percentiles of each record's ensemble "
    "under its assumed input ranges, not confidence intervals."
)
MEASURED_NOTE = (
    f'Measured values were typed by students and are marked "{predictions.ORIGIN}" in each record. '
    "Predicted values come from each record's frozen ensemble."
)


def condition_rows(report) -> list[tuple[str, ...]]:
    spread = _spread_format(
        [condition.record.prediction["method"]["spread"] for condition in report.conditions]
    )
    return [
        (
            condition.id,
            condition.name,
            condition_scenario(condition.record),
            condition.record.prediction["created_utc"],
            condition_ensemble(condition.record, spread),
            condition_measurements(report, condition),
            reproduction_text(report.condition_results(condition.id)),
        )
        for condition in report.conditions
    ]


def withheld_cells(entry) -> list[tuple[str, ...]]:
    """Each withheld condition with its error, the bias from the other conditions and its error after correcting by
    that bias, as report_html() shows them under the outcome's chart. Empty below 2 scored conditions."""
    unit = OUTCOMES[entry["outcome"]][1]
    return [
        (
            item["condition"],
            f"{_signed(item['error'])} {unit}",
            f"{_signed(_shown(entry, item['others_bias']))} {unit}",
            f"{_signed(_shown(entry, item['corrected']))} {unit}",
        )
        for item in entry["withheld"] or ()
    ]


def difference_rows(report) -> list[tuple[str, ...]]:
    rows = []
    for entry in report.results["outcomes"]:
        text = report.text.get(entry["outcome"], {})
        title = outcome_title(entry["outcome"])
        rows.append(
            (
                title,
                "Difference",
                difference_summary(entry),
                text.get("explanation") or "—",
                RUBRIC["explanation"],
            )
        )
        rows.append(
            (
                title,
                "Improvement",
                improvement_summary(report, entry),
                text.get("improvement") or "—",
                RUBRIC["improvement"],
            )
        )
    return rows


def report_html(report: Report, charts=None) -> str:
    """One self-contained HTML page. Charts are PNG bytes keyed by outcome, inlined as data URIs."""
    index = report.index()
    charts = charts or {}
    versions = report.versions
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8">',
        f"<title>{_cell(report.title)}</title><style>{_STYLE}</style></head><body>",
        f"<h1>{_cell(report.title)}</h1>",
        f"<p>Report SHA-256 <code>{index['report_sha256']}</code>. Running <code>python -m "
        "aerostudio.reconciliation</code> on the bundle prints the same SHA-256 and recomputes every number "
        "from its records.</p>",
        _paragraph(
            f"Made with AeroSystems Studio {versions['studio']}, solver version {versions['solver']} and "
            f"ensemble method version {versions['ensemble']}. {MEASURED_NOTE}",
            "note",
        ),
        "<h2>Conditions</h2>",
        _table(CONDITION_HEADERS, condition_rows(report)),
        _paragraph(
            "Prediction SHA-256 of each record, as submitted before its test:\n"
            + "\n".join(
                f"{condition.id} {condition.record.prediction_sha256}"
                for condition in report.conditions
            ),
            "note",
        ),
        "<h2>Agreement by outcome</h2>",
    ]
    if report.results["flag"]:
        parts.append(_paragraph(report.results["flag"], "flag"))
    parts += [
        _table(AGREEMENT_HEADERS, [agreement_cells(entry) for entry in report.results["outcomes"]]),
        _paragraph(STATISTICS_NOTE, "note"),
    ]
    for entry in report.results["outcomes"]:
        if not entry["n"]:
            continue
        key = entry["outcome"]
        parts.append(f"<h3>{_cell(outcome_title(key))}</h3>")
        png = charts.get(key)
        if png:
            parts.append(
                f'<p><img src="data:image/png;base64,{base64.b64encode(png).decode("ascii")}" width="640" '
                f'alt="{html.escape(chart_description(report, key), quote=True)}"></p>'
            )
        if entry["withheld"]:
            parts.append(_table(WITHHELD_HEADERS, withheld_cells(entry)))
    rows = comparisons(report)
    notes = measurement_notes(report, rows)
    parts += [
        "<h2>Counted and superseded measurements</h2>",
        _table(MEASUREMENT_HEADERS, measurement_cells(report, rows)),
    ]
    if notes:
        parts.append(_paragraph("\n".join(notes), "note"))
    parts += [
        "<h2>Differences and improvements</h2>",
        _table(DIFFERENCE_HEADERS, difference_rows(report)),
        _paragraph(RUBRIC_NOTE, "note"),
    ]
    files = supporting_files(report)
    parts += [
        "<h2>Supporting files</h2>",
        _paragraph(
            (
                "Hand these in alongside the bundle. Each SHA-256 lets a teammate check the file:\n"
                + "\n".join(files)
            )
            if files
            else "No measurement names a supporting file.",
            "note",
        ),
        "</body></html>",
    ]
    return "\n".join(parts) + "\n"


def summary_lines(report: Report) -> list[str]:
    """The report as plain text, for the headless check."""
    lines = [report.title, "", "Conditions"]
    lines += [
        f"  {row[0]}  {row[1]} · {row[2]} · {row[4]} · {row[5]} · {row[6]}"
        for row in condition_rows(report)
    ]
    lines += [MEASURED_NOTE, "", "Agreement by outcome (median − measured, in each outcome's unit)"]
    if report.results["flag"]:
        lines.append(report.results["flag"])
    for entry in report.results["outcomes"]:
        cells = agreement_cells(entry)
        lines.append(
            f"  {cells[0]}: {cells[1]} counted, scored {cells[2]}; inside band {cells[3]}; bias {cells[4]}; "
            f"RMSE {cells[5]}; held-out RMSE {cells[6]}; largest {cells[7]}"
        )
    lines += ["", "Differences and improvements"]
    for row in difference_rows(report):
        lines.append(f"  {row[0]}, {row[1].lower()} ({row[4]}):")
        lines += [f"    {line}" for line in row[2].split("\n")]
        lines += [f"    Student: {line}" for line in row[3].split("\n")]
    lines.append(RUBRIC_NOTE)
    return lines


# Bundles


def _unique(pairs):
    # One pass, naming the first field that appears a second time.
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise _Refused(f"{INDEX_NAME} repeats the field {_clip(repr(key))}.")
        fields[key] = value
    return fields


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        raise _Refused(f"{INDEX_NAME} contains {text}, which is not a finite number.")
    return number


def _check_name(name, where):
    predictions._text(name, where, predictions.FILE_NAME_CHARACTERS)
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"{where} must not include a folder.")


def _check_index(index):
    """Strict structure checks of reconciliation.json, except the results, which a check recomputes."""
    if not isinstance(index, dict) or index.get("format") != FORMAT:
        raise ValueError(
            f"Choose a reconciliation bundle: its {INDEX_NAME} is not in the {FORMAT} format."
        )
    predictions._fields(index, _INDEX_FIELDS, INDEX_NAME)
    report = index["report"]
    predictions._fields(report, _REPORT_FIELDS, "The report")
    predictions._text(report["title"], "The report title", TITLE_CHARACTERS)
    versions = report["versions"]
    predictions._fields(versions, _VERSION_FIELDS, "The report's version list")
    predictions._text(versions["studio"], "The report's Studio version", 40)
    for key in ("solver", "ensemble"):
        if type(versions[key]) is not int or not 1 <= versions[key] <= 1_000_000:
            raise ValueError(f"The report's {key} version must be a whole number from 1.")
    if report["counting"] != COUNTING:
        raise ValueError(
            f"The report counts measurements as {_clip(repr(report['counting']))}; Studio counts the "
            "latest entry for each outcome."
        )
    conditions = report["conditions"]
    if not isinstance(conditions, list) or not 1 <= len(conditions) <= MAX_CONDITIONS:
        raise ValueError(f"The report must list 1–{MAX_CONDITIONS} conditions.")
    for number, entry in enumerate(conditions, 1):
        where = f"Condition {number}"
        predictions._fields(entry, _CONDITION_FIELDS, where)
        if entry["id"] != f"C{number}" or entry["file"] != f"records/C{number}.json":
            raise ValueError(f"{where} must have ID C{number} and file records/C{number}.json.")
        _check_name(entry["name"], f"{where} file name")
        predictions._hex(entry["prediction_sha256"], 64, f"{where} prediction SHA-256")
        count = entry["measurements"]
        if type(count) is not int or not 1 <= count <= predictions.MAX_MEASUREMENTS:
            raise ValueError(
                f"{where} measurement count must be a whole number from 1 to "
                f"{predictions.MAX_MEASUREMENTS}."
            )
        predictions._hex(entry["last_measurement_sha256"], 64, f"{where} last measurement SHA-256")
    text = report["text"]
    if not isinstance(text, dict):
        raise ValueError("The report text must be a JSON object.")
    for key, entry in text.items():
        if key not in OUTCOMES:
            raise ValueError(f"The report text names an unknown outcome: {_clip(repr(key))}.")
        predictions._fields(entry, TEXT_FIELDS, f"The report text for {key}")
        for field in TEXT_FIELDS:
            where = f"The {TEXT_NAMES[field]} for {_lower(OUTCOMES[key][0])}"
            if entry[field] != "":
                predictions._text(entry[field], where, TEXT_CHARACTERS, multiline=True)
    if not isinstance(report["results"], dict):
        raise ValueError("The report results must be a JSON object.")
    predictions._hex(index["report_sha256"], 64, "The report SHA-256")


def check_text(title, text):
    """Raise ValueError naming the first title or text entry that cannot be exported, as build_report stores it."""
    title = title.strip() if isinstance(title, str) else ""
    predictions._text(title or DEFAULT_TITLE, "The report title", TITLE_CHARACTERS)
    for key, entry in (text or {}).items():
        if key not in OUTCOMES:
            raise ValueError(f"The report text names an unknown outcome: {key!r}.")
        for field in TEXT_FIELDS:
            value = (entry or {}).get(field)
            if value is not None and not isinstance(value, str):
                raise ValueError(
                    f"The {TEXT_NAMES[field]} for {_lower(OUTCOMES[key][0])} must be text."
                )
            if value and value.strip():
                predictions._text(
                    value.strip(),
                    f"The {TEXT_NAMES[field]} for {_lower(OUTCOMES[key][0])}",
                    TEXT_CHARACTERS,
                    multiline=True,
                )


def write_bundle(path, report: Report) -> dict:
    """Write the bundle atomically: reconciliation.json and each record's exact bytes.

    As saved projects, records and study ZIPs are (SC-09), the file goes through the shared atomic writer, which
    keeps the replaced file's permissions, and each member is a regular file readable by everyone (0644).
    """
    index = report.index()
    encoded = (json.dumps(index, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    if len(encoded) > MAX_INDEX_BYTES:
        raise ValueError("The report would be larger than 8 MB, so it was not exported.")
    written = time.localtime()[:6]  # the export time, as ZipFile.writestr gave each member
    with atomic_file.atomic_write(path) as handle:
        with zipfile.ZipFile(handle, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(studies._zip_entry(archive, INDEX_NAME, written), encoded)
            for condition, entry in zip(report.conditions, index["report"]["conditions"]):
                archive.writestr(studies._zip_entry(archive, entry["file"], written), condition.raw)
    return index


_END = struct.Struct("<4s4H2LH")  # a ZIP's end of central directory record
_ENTRY = struct.Struct(
    "<8x2H4x3L3H8xL"
)  # a central directory entry's flags, method, CRC, sizes, lengths and offset
_LOCAL = struct.Struct(
    "<4s2x2H4x3L2H"
)  # a member's local header, without its version, time and date
_END_SIGNATURE, _ZIP64_LOCATOR, _LOCAL_SIGNATURE = b"PK\x05\x06", b"PK\x06\x07", b"PK\x03\x04"
_MEMBER_NAME = re.compile(r"records/C([1-9][0-9]?)\.json")
_METHODS = {zipfile.ZIP_BZIP2: "BZIP2", zipfile.ZIP_LZMA: "LZMA"}
_UNREAD = "The bundle has bytes before or inside its ZIP archive, which a Studio bundle never has, so it was not read."


def _check_directory(handle, size) -> tuple[int, int, int]:
    """Refuse a ZIP whose end record or central directory is unlike a bundle's, before zipfile parses it, and return
    the number of files the end record states, where the central directory starts and its size.

    zipfile makes an entry for every record in the central directory, whatever count the archive states, so the
    stated count and the directory's size are limited here, and ZIP64, which no bundle needs, is refused. The end
    record is found as zipfile finds it: in the last 22 bytes, or else as the last signature in the final 64 kB.
    Studio writes it as the last 22 bytes, on one disk, with no comment and the same number of files twice, just
    after the directory, so anything else is refused: a comment or bytes after it, two numbers of files, a second
    disk, or a directory that does not end where it starts, which means bytes before or inside the archive, such
    as a second bundle appended to a first.
    """
    handle.seek(max(size - (1 << 16) - _END.size, 0))
    tail = handle.read()
    start = len(tail) - _END.size
    if start < 0 or tail[start : start + 4] != _END_SIGNATURE or tail[-2:] != b"\0\0":
        start = tail.rfind(_END_SIGNATURE)
    if start < 0 or len(tail) - start < _END.size:
        raise zipfile.BadZipFile("File is not a zip file")
    _, disk, first_disk, here, total, directory, offset, comment = _END.unpack_from(tail, start)
    position = size - len(tail) + start
    if position >= 20:
        handle.seek(position - 20)
        if handle.read(4) == _ZIP64_LOCATOR:
            raise ValueError(
                "The bundle uses ZIP64, which a reconciliation bundle never needs, so it was not read."
            )
    count = max(here, total)
    if count > MAX_CONDITIONS + 1:
        raise ValueError(
            f"The bundle holds {count} files; a reconciliation bundle holds at most "
            f"{MAX_CONDITIONS + 1}."
        )
    if directory > MAX_DIRECTORY_BYTES:
        raise ValueError(
            f"The bundle's list of files takes {directory:,} bytes; a reconciliation bundle's takes at "
            f"most {MAX_DIRECTORY_BYTES:,}, so it was not read."
        )
    if comment or position != size - _END.size:
        raise ValueError(
            "The bundle has a ZIP comment or bytes after its end, which a Studio bundle never has, so it "
            "was not read."
        )
    if here != total:
        raise ValueError(
            f"The bundle states both {here} and {total} as its number of files, so it was not read."
        )
    if disk or first_disk:
        raise ValueError(
            "The bundle says it spans more than one disk, which a Studio bundle never does, so it was "
            "not read."
        )
    if offset + directory != position:
        raise ValueError(_UNREAD)
    return total, offset, directory


def _check_layout(handle, infos, start, length):
    """Refuse a bundle with a byte that its list of files does not account for, or a member whose local header
    differs from its entry in the list, before any member is opened.

    zipfile finds members through the list, the central directory, and checks only the name in a member's local
    header, but Windows tar reads the rest of it too, where a Unicode Path field can show records/C1.json as
    ../../evil.json. Studio writes each member's local header and data one after another from the first byte,
    then the list, whose entries fill it exactly, and each local header repeats its entry's name, flags, method,
    CRC and sizes with no extra field. So every byte belongs to a member, the list or the end record, and every ZIP
    tool finds the same members. Bytes after a member's compressed data but inside its stated size are not inflated.
    """
    handle.seek(start)
    listing = handle.read(length)
    at = end = 0  # where the next entry in the list, and the next member, should start
    for info in infos:
        flags, method, crc, packed, size, names, extras, comments, offset = _ENTRY.unpack_from(
            listing, at
        )
        at += _ENTRY.size
        stored, at = listing[at : at + names], at + names + extras + comments
        if offset != end:
            raise ValueError(_UNREAD)
        handle.seek(offset)
        header = handle.read(_LOCAL.size + names)
        fields = _LOCAL.unpack_from(header) if len(header) == _LOCAL.size + names else ()
        if (
            fields[:7] != (_LOCAL_SIGNATURE, flags, method, crc, packed, size, names)
            or header[_LOCAL.size :] != stored
        ):
            raise ValueError(
                f"{info.orig_filename} in the bundle has a local header that differs from its entry in "
                "the bundle's list of files, which Studio never writes, so it was not read."
            )
        if fields[7]:
            raise ValueError(
                f"{info.orig_filename} in the bundle has an extra ZIP field, which Studio never writes, "
                "so it was not read."
            )
        end = offset + len(header) + packed
    if at != length or end != start:
        raise ValueError(_UNREAD)


def _extra_ids(extra) -> list[int]:
    """The IDs of a ZIP entry's extra fields."""
    ids, index = [], 0
    while index + 4 <= len(extra):
        kind, length = struct.unpack_from("<HH", extra, index)
        ids.append(kind)
        index += 4 + length
    return ids


def _member_problem(name) -> str | None:
    """Why a member name, exactly as the archive stores it, is refused, or None.

    A backslash or NUL is refused outright: zipfile and some unzip tools read "records\\C1.json" as a folder on
    Windows, and cut a name at NUL. Otherwise only reconciliation.json and records/C1.json… are accepted.
    """
    shown = _clip(repr(name))
    if "\\" in name or "\0" in name:
        return f"The bundle holds a file name with a backslash or NUL character, {shown}, so it was not read."
    if name.startswith("/") or re.match(r"[A-Za-z]:", name):
        return f"The bundle holds a file with an absolute path, {shown}, so it was not read."
    if ".." in name.split("/"):
        return f"The bundle holds a path that leaves its folder, {shown}, so it was not read."
    if name != INDEX_NAME and not _MEMBER_NAME.fullmatch(name):
        return f"The bundle holds an unexpected file, {shown}, so it was not read."
    return None


def _member(archive, info, limit) -> bytes:
    name = info.orig_filename
    if info.file_size > limit:
        raise ValueError(f"{name} in the bundle is larger than {limit // 1_000_000} MB.")
    try:
        with archive.open(info) as handle:
            data = handle.read(limit + 1)
    except Exception as exc:  # a damaged member, such as a bad CRC or deflate stream
        raise ValueError(
            f"{name} in the bundle could not be read: {str(exc) or type(exc).__name__}"
        ) from exc
    if len(data) > limit:
        raise ValueError(f"{name} in the bundle is larger than {limit // 1_000_000} MB.")
    return data


def _parse_index(raw) -> dict:
    try:
        data = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_finite,
            parse_float=_finite,
        )
    except _Refused:
        raise
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"{INDEX_NAME} must contain valid UTF-8 JSON.") from exc
    _check_index(data)
    problem = _whole_number_problem(data, _label)
    if problem:  # no comparison could use it
        raise ValueError(f"{INDEX_NAME} holds {problem}, so it was not read.")
    try:
        predictions.canonical_json(data)
    except (
        UnicodeEncodeError
    ) as exc:  # a lone surrogate escape such as "\ud800" parses but cannot be hashed
        raise ValueError(
            f"{INDEX_NAME} contains text that is not valid Unicode, so it was not read."
        ) from exc
    return data


def _read_archive(archive, handle, stated, start, length) -> Bundle:
    """The bundle's index and records, by the names exactly as the archive stores them.

    zipfile also offers a cleaned-up name, cut at NUL, with backslashes turned into slashes on Windows or taken
    from a Unicode path field, so two different stored names could otherwise pass as one expected name. A member
    whose cleaned-up name differs, which other ZIP tools show too, or that has any extra field is refused: Studio
    writes neither. So are a list of files that holds another number of files than the end record states, and
    anything _check_layout() refuses, all before any member is opened.
    """
    infos = archive.infolist()
    if len(infos) > MAX_CONDITIONS + 1:
        raise ValueError(
            f"The bundle holds {len(infos)} files; a reconciliation bundle holds at most "
            f"{MAX_CONDITIONS + 1}."
        )
    if len(infos) != stated:
        raise ValueError(
            f"The bundle states that it holds {stated} files but lists {len(infos)}, so it was not "
            "read."
        )
    members = {}
    for info in infos:
        name = info.orig_filename
        problem = _member_problem(name)
        if problem:
            raise ValueError(problem)
        if info.filename != name:  # a Unicode Path extra field names it otherwise
            raise ValueError(
                f"{name} in the bundle carries a second name, {_clip(repr(info.filename))}, that zipfile "
                "and other ZIP tools show in its place, so it was not read."
            )
        if name in members:
            raise ValueError("The bundle holds two files with the same name, so it was not read.")
        members[name] = info
    for name, info in members.items():  # before any member is opened
        if info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            method = _METHODS.get(info.compress_type, f"method {info.compress_type}")
            raise ValueError(
                f"{name} in the bundle is compressed with {method}; Studio reads only bundles stored "
                "or deflated, as it writes them."
            )
        if info.extract_version >= 45 or 1 in _extra_ids(info.extra):
            raise ValueError(
                f"{name} in the bundle uses ZIP64, which a reconciliation bundle never needs, so it was "
                "not read."
            )
        if info.flag_bits & 0x1:
            raise ValueError(f"{name} in the bundle is encrypted, so it was not read.")
        if info.extra:
            raise ValueError(
                f"{name} in the bundle has an extra ZIP field, which Studio never writes, so it was not "
                "read."
            )
        if (info.external_attr, info.internal_attr, info.volume, info.comment) != (
            _FILE_ATTRIBUTES,
            0,
            0,
            b"",
        ):
            # Windows tar shows a member flagged as an MS-DOS folder as a folder, whatever this check read from it.
            raise ValueError(
                f"{name} in the bundle has file attributes or a comment that Studio never writes, such "
                "as a folder's, so it was not read."
            )
    _check_layout(handle, infos, start, length)
    total = sum(info.file_size for info in infos)
    if total > MAX_BUNDLE_BYTES:
        raise ValueError(
            f"The bundle's files would take {total:,} bytes; at most {MAX_BUNDLE_BYTES:,} are read."
        )
    if INDEX_NAME not in members:
        raise ValueError(f"The bundle has no {INDEX_NAME}, so it is not a reconciliation bundle.")
    index = _parse_index(_member(archive, members[INDEX_NAME], MAX_INDEX_BYTES))
    expected = [INDEX_NAME] + [entry["file"] for entry in index["report"]["conditions"]]
    unexpected = next((name for name in members if name not in expected), None)
    if unexpected:
        raise ValueError(
            f"The bundle holds an unexpected file, {unexpected!r}, so it was not read."
        )
    missing = next((name for name in expected if name not in members), None)
    if missing:
        raise ValueError(f"The bundle is missing {missing}.")
    return Bundle(
        index,
        tuple(
            _member(archive, members[name], predictions.MAX_RECORD_BYTES) for name in expected[1:]
        ),
    )


def read_bundle(path) -> Bundle:
    """Read a bundle in place, accepting only the expected member names, compression, sizes and layout.

    Every error of the ZIP layer, such as a damaged member, becomes a ValueError in plain words.
    """
    source = Path(path)
    size = source.stat().st_size
    if size > MAX_ARCHIVE_BYTES:
        raise ValueError(
            f"Reconciliation bundles must be {MAX_ARCHIVE_BYTES // 1_000_000} MB or smaller."
        )
    with source.open("rb") as handle:
        try:
            stated, start, length = _check_directory(handle, size)
            with zipfile.ZipFile(handle) as archive:
                return _read_archive(archive, handle, stated, start, length)
        except zipfile.BadZipFile as exc:
            raise ValueError(f"This file is not a readable ZIP bundle: {exc}") from exc
        except UnicodeDecodeError as exc:  # a name marked as UTF-8 that is not
            raise ValueError(
                "A file name in the bundle is not valid UTF-8, so it was not read."
            ) from exc
        except ValueError:
            raise
        except Exception as exc:  # zlib, EOF and other errors from inside the ZIP layer
            raise ValueError(
                f"The bundle could not be read: {str(exc) or type(exc).__name__}"
            ) from exc


# Checks


def _label(item, index) -> str:
    if isinstance(item, dict):
        if {"condition", "number"} <= item.keys():
            return f"{item['condition']} measurement {item['number']}"
        for field in ("id", "outcome", "condition"):
            if isinstance(item.get(field), str):
                return item[field]
    return str(index + 1)


def _skipped(path, unchecked) -> bool:
    """Whether the walk leaves a path out: input rankings, and the reproduction of conditions not re-run here."""
    if path[-2:] == ("sensitivity", "inputs"):
        return True  # compared separately, with ties
    return (
        len(path) == 4
        and path[1] == "conditions"
        and path[2] in unchecked
        and path[3] in ("reproduction", "not_run_reasons")
    )


def _walk(stored, fresh, path, found, unchecked):
    if _skipped(path, unchecked):
        return
    where = " › ".join(path)
    if isinstance(fresh, dict):
        if not isinstance(stored, dict):
            found.append(f"{where}: the bundle holds {json.dumps(stored)[:80]}, not an object.")
            return
        for key in fresh:
            if key not in stored:
                found.append(f"{where}: the bundle has no {key!r}.")
            else:
                _walk(stored[key], fresh[key], (*path, key), found, unchecked)
        found += [
            f"{where}: the bundle has an unexpected {predictions._clip(repr(key))}."
            for key in stored
            if key not in fresh
        ]
    elif isinstance(fresh, list):
        if not isinstance(stored, list) or len(stored) != len(fresh):
            size = f"{len(stored)} entries" if isinstance(stored, list) else json.dumps(stored)[:80]
            found.append(f"{where}: the bundle holds {size}, recomputed {len(fresh)} entries.")
            return
        for index, (old, new) in enumerate(zip(stored, fresh)):
            _walk(old, new, (*path, _label(new, index)), found, unchecked)
    elif type(stored) is not type(fresh) or stored != fresh:
        found.append(
            f"{where}: bundle {json.dumps(stored)[:200]}, recomputed {json.dumps(fresh)[:200]}."
        )


def _compare_inputs(stored, ranked, record, where) -> list[str]:
    """Stored inputs against a fresh ranking, with |ρ| agreeing within tolerance counted as tied.

    As _top_scores() lists them: the TOP_INPUTS largest |ρ|, then every input tied with the last of those. The
    suggested measurement is display text from the exporting Studio: it must be text or null, and its wording is not
    compared.
    """
    expected = len(_top_scores(ranked))
    if not isinstance(stored, list) or len(stored) != expected:
        return [
            f"{where}: the bundle lists {len(stored) if isinstance(stored, list) else 'no'} inputs, "
            f"recomputed {expected}."
        ]
    fresh = {(score.assumption.key, score.assumption.component_id): score for score in ranked}
    found, magnitudes, listed = [], [], set()
    for number, entry in enumerate(stored, 1):
        place = f"{where} › input {number}"
        if not isinstance(entry, dict) or set(entry) != set(_INPUT_FIELDS):
            found.append(f"{place}: the entry must have the fields {', '.join(_INPUT_FIELDS)}.")
            continue
        if not isinstance(entry["key"], str) or not isinstance(
            entry["component_id"], (str, type(None))
        ):
            found.append(f"{place}: the key and component ID must be text.")
            continue
        identity = (entry["key"], entry["component_id"])
        score = fresh.get(identity)
        if score is None or identity in listed:
            found.append(
                f"{place}: {_clip(entry['key'])} for {_clip(entry['component_id'] or 'the bay')} is not "
                "among the re-run's associated inputs."
                if score is None
                else f"{place}: listed twice."
            )
            continue
        listed.add(identity)
        recomputed = _input_entry(record, score)
        found += [
            f"{place} › {field}: bundle {_clip(json.dumps(entry[field]), 200)}, recomputed "
            f"{json.dumps(recomputed[field])}."
            for field in ("label", "basis")
            if entry[field] != recomputed[field]
        ]
        if not isinstance(entry["measurement"], (str, type(None))):
            found.append(
                f"{place} › measurement: bundle {_clip(json.dumps(entry['measurement']), 80)}, but a "
                "suggested measurement is text or null."
            )
        rho = entry["correlation"]
        if not predictions._number(rho) or not _close(rho, score.correlation):
            found.append(
                f"{place} › correlation: bundle {_clip(json.dumps(rho), 80)}, recomputed "
                f"{score.correlation!r}."
            )
        magnitudes.append(abs(score.correlation))
    if found:
        return found
    for number, (before, after) in enumerate(zip(magnitudes, magnitudes[1:]), 1):
        if before < after and not _close(before, after):
            found.append(f"{where}: input {number + 1} has a larger |ρ| than input {number}.")
    last = magnitudes[min(TOP_INPUTS, len(magnitudes)) - 1] if magnitudes else 0.0
    found += [
        f"{where}: input {number} is listed, but its |ρ| does not tie input {TOP_INPUTS}'s."
        for number, magnitude in enumerate(magnitudes[TOP_INPUTS:], TOP_INPUTS + 1)
        if not _close(last, magnitude)
    ]
    smallest = min(magnitudes, default=0.0)
    for identity, score in fresh.items():
        magnitude = abs(score.correlation)
        if identity in listed:
            continue
        if magnitude > smallest and not _close(smallest, magnitude):
            found.append(
                f"{where}: {score.assumption.label} (ρ {score.correlation:+.3f}) ranks above a listed input."
            )
            break
        if magnitudes and _close(last, magnitude):
            found.append(
                f"{where}: {score.assumption.label} (ρ {score.correlation:+.3f}) ties input "
                f"{min(TOP_INPUTS, len(magnitudes))} in |ρ| but is not listed."
            )
            break
    return found


def compare_results(
    stored, report: Report, reruns, unchecked=frozenset(), noted=frozenset()
) -> list[str]:
    """Differences between stored results and a recomputed report.

    Re-runs map prediction SHA-256 to Rerun. The reproduction and input rankings of the conditions whose IDs are
    in unchecked, which were not re-run here, are not compared. Those in noted reproduce here, but the bundle stores
    them as not run by an exporting Studio that could not re-run them, so it must hold what such a Studio stores:
    its reasons as text, and no input ranking from them. Anything else is a difference.
    """
    found = []
    _walk(stored, report.results, ("results",), found, {*unchecked, *noted})
    if not isinstance(stored, dict):
        return found
    conditions = stored.get("conditions")
    for entry in conditions if isinstance(conditions, list) else ():
        if not (
            isinstance(entry, dict)
            and isinstance(entry.get("id"), str)
            and entry["id"] in noted
            and "not_run_reasons" in entry
        ):  # the walk names a missing field
            continue
        reasons = entry["not_run_reasons"]
        if not (
            isinstance(reasons, list)
            and reasons
            and all(isinstance(reason, str) and reason.strip() for reason in reasons)
        ):
            found.append(
                f"results › conditions › {entry['id']} › not_run_reasons: bundle "
                f"{_clip(json.dumps(reasons), 80)}, but a Studio that stores a condition as not run gives its "
                "reasons as text."
            )
    if not isinstance(stored.get("outcomes"), list):
        return found
    for old, new in zip(stored["outcomes"], report.results["outcomes"]):
        if not isinstance(old, dict) or old.get("outcome") != new["outcome"]:
            continue  # the walk has reported the difference
        old_sensitivity, sensitivity = old.get("sensitivity"), new["sensitivity"]
        if (
            not isinstance(old_sensitivity, dict)
            or sensitivity is None
            or sensitivity["condition"] in unchecked
        ):
            continue
        where = f"results › outcomes › {new['outcome']} › sensitivity › inputs"
        old_inputs, inputs = old_sensitivity.get("inputs"), sensitivity["inputs"]
        if sensitivity["condition"] in noted:
            if old_inputs is not None:
                found.append(
                    f"{where}: bundle {_clip(json.dumps(old_inputs), 80)}, expected null: the bundle stores "
                    f"{sensitivity['condition']} as not run, and a Studio that could not re-run it ranks no "
                    "inputs from it."
                )
            continue
        if inputs is None or old_inputs is None:
            if inputs != old_inputs:
                found.append(
                    f"{where}: bundle {json.dumps(old_inputs)[:200]}, recomputed {json.dumps(inputs)[:200]}."
                )
            continue
        condition = report.condition(sensitivity["condition"])
        ranked = reruns[condition.record.prediction_sha256].sensitivity[new["outcome"]]
        found += _compare_inputs(old_inputs, ranked, condition.record, where)
    return found


def bundle_conditions(bundle) -> tuple[list, list[str]]:
    """Each bundled record parsed in index order as (condition or None), and what differs from the index."""
    found, conditions = [], []
    for entry, raw in zip(bundle.index["report"]["conditions"], bundle.records):
        where = entry["id"]
        try:
            record = parse_record_bytes(raw)
        except ValueError as err:
            found.append(f"{where}: {entry['file']} does not load: {err}")
            conditions.append(None)
            continue
        problem = _unusable(record)
        if problem:  # Studio refuses to add such a record, and no statistic could use it
            found.append(
                f"{where}: {entry['file']} {problem}, and Studio does not add such a record to a report."
            )
            conditions.append(None)
            continue
        if not record.verified:
            found.append(f"{where}: the record no longer verifies: {record.problems[0]}")
        if record.prediction_sha256 != entry["prediction_sha256"]:
            found.append(
                f"{where}: the record holds prediction SHA-256 {record.prediction_sha256}, but the index "
                f"lists {entry['prediction_sha256']}."
            )
        count = len(record.measurements)
        if count != entry["measurements"]:
            found.append(
                f"{where}: the record holds {count} measurements, but the index lists "
                f"{entry['measurements']}, so measurements were added or removed."
            )
        elif record.measurements[-1]["sha256"] != entry["last_measurement_sha256"]:
            found.append(
                f"{where}: the record's last measurement differs from the one the index lists."
            )
        same = _same_as([item for item in conditions if item is not None], record)
        if same:
            shared = "prediction" if same[1] == "prediction" else "aircraft and scenario"
            found.append(
                f"{where}: the record holds the same {shared} as {same[0].id}, and Studio does not add such "
                "a record to a report."
            )
        conditions.append(Condition(entry["id"], entry["name"], raw, record))
    return conditions, found


def _stored_statuses(results) -> dict:
    """Condition ID → the reproduction status the bundle stores, read without trusting the results' structure."""
    conditions = results.get("conditions") if isinstance(results, dict) else None
    return (
        {
            entry["id"]: entry.get("reproduction")
            for entry in conditions or ()
            if isinstance(entry, dict) and isinstance(entry.get("id"), str)
        }
        if isinstance(conditions, list)
        else {}
    )


def check_bundle(bundle: Bundle, rerun=True, *, reruns=None) -> Check:
    """Verify the records against the index and recompute every result, re-running each ensemble.

    A condition re-run here that does not reproduce its record is a difference. One this Studio cannot re-run, such
    as a record of another solver or ensemble method version, is unchecked, and so is every one when rerun is
    False; their reproduction and input rankings are not compared. A condition that reproduces here but was stored
    as not run by an exporting Studio of other versions, which could not re-run it, is a note: the bundle must still
    hold what such a Studio stores, its reasons and no input ranking from it, and anything else is a difference.
    With the exporter's versions equal to this Studio's, "not run" is itself a difference, as the exporter would
    have re-run it too. Pure Python: the panel can run it in a worker.

    Re-runs, when given, map prediction SHA-256 to what rerun_condition() gave for this bundle's records, as
    rerun_all() returns them. The check uses them in place of rerun and re-runs any condition they leave out, so the
    Reconciliation workspace, which re-runs one condition at a time so that it can stop between them, re-runs none
    twice.
    """
    stored = bundle.index["report"]
    found, unchecked = [], []
    if predictions.sha256_hex(predictions.canonical_json(stored)) != bundle.index["report_sha256"]:
        found.append(f"{INDEX_NAME} was edited after export: its report SHA-256 no longer matches.")
    conditions, problems = bundle_conditions(bundle)
    found += problems
    if any(condition is None for condition in conditions):
        return Check(
            None,
            tuple(found),
            (
                "The results were not recomputed, because a record does not load or "
                "cannot join a report.",
            ),
            conditions=tuple(conditions),
        )
    expected = numbered([(item.name, item.raw, item.record) for item in conditions])
    if [item.record.prediction_sha256 for item in expected] != [
        item.record.prediction_sha256 for item in conditions
    ]:
        found.append(
            "The conditions are not numbered in order of prediction time, as Studio numbers them."
        )
    if reruns is not None:
        made, reruns = reruns, {}
        for item in conditions:  # in condition order, as rerun_all() re-runs them
            key = item.record.prediction_sha256
            reruns[key] = made[key] if key in made else rerun_condition(item.record)
    elif rerun:
        reruns = rerun_all(conditions)
    else:
        reruns = {
            item.record.prediction_sha256: Rerun("not checked", "The ensembles were not re-run.")
            for item in conditions
        }
        unchecked.append(
            "The ensembles were not re-run, so reproduction and input rankings are not checked."
        )
    skipped, noted, notes = set(), set(), []
    statuses, exporter = _stored_statuses(stored["results"]), stored["versions"]
    for item in conditions:
        outcome = reruns[item.record.prediction_sha256]
        if outcome.status in ("not run", "not checked"):
            skipped.add(item.id)
        if outcome.status == "not run":
            unchecked.append(
                f"{item.id}'s ensemble cannot be re-run here, so its reproduction and input rankings "
                f"are not checked. {' '.join(outcome.reasons)}"
            )
        elif outcome.status == "not reproduced":
            found.append(
                f"{item.id}: re-running its ensemble does not reproduce the record. {outcome.message}"
            )
        elif (
            outcome.status == "reproduced"
            and statuses.get(item.id) == "not run"
            and exporter != current_versions()
        ):
            noted.add(item.id)
            notes.append(
                f"{item.id} was re-run here and reproduces its record. The exporting Studio "
                f"{json.dumps(exporter['studio'])} (solver {exporter['solver']}, ensemble "
                f"{exporter['ensemble']}) stored "
                "it as not run, so no input ranking from it is compared with this re-run."
            )
    report = build_report(stored["title"], conditions, stored["text"], reruns)
    found += compare_results(stored["results"], report, reruns, skipped, noted)
    shown = {entry["outcome"] for entry in report.results["outcomes"]}
    found += [
        f"The report text names {_lower(OUTCOMES[key][0])}, which has no counted measurement."
        for key in stored["text"]
        if key not in shown
    ]
    if any(entry != report.text.get(key) for key, entry in stored["text"].items() if key in shown):
        found.append(
            "The report text is not stored as Studio stores it: stripped, and only where written."
        )
    return Check(
        report,
        tuple(found),
        tuple(unchecked),
        tuple(notes),
        report.conditions,
        {item.id: reruns[item.record.prediction_sha256] for item in conditions},
    )


def check_lines(path, bundle: Bundle, check: Check) -> list[str]:
    """The headless check's output: the hashes to compare with those handed in, the report and what was found."""
    lines = [
        f"Reconciliation bundle {path}",
        f"Report SHA-256 {predictions.sha256_hex(predictions.canonical_json(bundle.index['report']))}",
        "Prediction SHA-256 of each condition:",
    ]
    lines += [
        f"  {entry['id']} {entry['prediction_sha256']}"
        for entry in bundle.index["report"]["conditions"]
    ]
    lines.append(NO_SIGNATURE)
    if check.report is not None:
        lines += ["", *summary_lines(check.report)]
    lines.append("")
    if check.differences:
        lines.append(f"Differences ({len(check.differences)}):")
        lines += [f"  - {line}" for line in check.differences]
    lines += [f"Not checked: {line}" for line in check.unchecked]
    lines += [f"Note: {line}" for line in check.notes]
    if check.exit_code == 0 and check.notes:  # a noted condition's ranking was not compared
        lines.append(
            "Everything checked matches: every record verifies, every number in the bundle matches a "
            "recomputation from the records, and every ensemble re-runs here and reproduces its record. "
            "No input ranking from a condition noted above was compared: see the note."
        )
    elif check.exit_code == 0:
        lines.append(
            "Everything matches: every record verifies, and every number matches a recomputation from the "
            "records, including the re-run ensembles."
        )
    elif check.exit_code == 2:
        lines.append(
            "Nothing checked differs, but the check is incomplete: see what was not checked above."
        )
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m aerostudio.reconciliation",
        description="Check a reconciliation bundle: verify its records, recompute every number in its report and "
        "re-run its ensembles. A bundle has no signature, so compare the SHA-256s the check prints with "
        "those handed in.",
        epilog=EXIT_STATUS,
    )
    parser.add_argument(
        "bundle", type=Path, help="a reconciliation bundle (.zip) exported by Studio"
    )
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(
                errors="replace"
            )  # a console that cannot show a character prints "?"
    try:
        bundle = read_bundle(args.bundle)
    except (
        Exception
    ) as err:  # read_bundle() refuses in plain words; anything else still ends without a traceback
        print(f"Cannot read {args.bundle}: {str(err) or type(err).__name__}", file=sys.stderr)
        return 2
    try:  # the whole output is built first, so a failure prints no partial report
        check = check_bundle(bundle)
        lines = check_lines(args.bundle, bundle, check)
    except (
        Exception
    ) as err:  # content no check anticipates, such as a number too large: no traceback
        print(f"Cannot check {args.bundle}: {str(err) or type(err).__name__}", file=sys.stderr)
        return 2
    print("\n".join(lines))
    return check.exit_code


if __name__ == "__main__":
    sys.exit(main())
