"""Prediction records (roadmap 3.1): freeze an ensemble prediction before a test, then append measurements.

A record holds the aircraft, the ensemble settings, the sampled input ranges and the predicted outcomes,
with the SHA-256 of their canonical JSON. Measurements are appended later, each chained to the previous
hash. The hashes detect edits; they are not signatures, because anyone can recompute them.
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import __version__, measured_import, model, uncertainty
from .atomic_file import atomic_write
from .studies import model_fingerprint
from .uncertainty import OUTCOMES

FORMAT = "aerostudio.prediction.v1"
ORIGIN = "entered by student"
MAX_RECORD_BYTES = 4_000_000
MAX_MEASUREMENTS = 500
MAX_FILE_BYTES = 100_000_000
HYPOTHESIS_CHARACTERS = 2000
METHOD_NOTE_CHARACTERS = 500
FILE_NAME_CHARACTERS = 255
# Reproduced "within floating-point rounding" means every percentile agrees within this fraction of the
# recorded value, or within the absolute amount when the recorded value is near zero.
RELATIVE_TOLERANCE = 1e-9
ABSOLUTE_TOLERANCE = 1e-12
# Measured values are typed in the predicted unit and must lie in these ranges.
MEASURED_RANGES = {
    "time_to_empty_min": (0, 100000),
    "peak_temp_c": (-80, 250),
    "energy_unserved_wh": (0, 1000000),
    "final_soc_pct": (0, 100),
}
BATTERY_OUTCOMES = ("time_to_empty_min", "final_soc_pct")

_RECORD_FIELDS = ("format", "prediction", "prediction_sha256", "measurements")
_PREDICTION_FIELDS = (
    "created_utc",
    "versions",
    "environment",
    "aircraft",
    "aircraft_fingerprint",
    "model_fingerprint",
    "method",
    "sampled_inputs",
    "outcomes",
    "hypothesis",
)
_VERSION_FIELDS = ("studio", "solver", "ensemble", "aircraft_schema")
_ENVIRONMENT_FIELDS = ("python", "numpy", "os")
_METHOD_FIELDS = ("samples", "seed", "spread")
_INPUT_FIELDS = ("key", "component_id", "label", "basis", "nominal", "lower", "upper", "unit")
_OUTCOME_FIELDS = ("label", "unit", "p05", "p50", "p95", "observed")
_MEASUREMENT_FIELDS = (
    "outcome",
    "value",
    "unit",
    "recorded_utc",
    "origin",
    "method_note",
    "file",
    "sha256",
)
_FILE_FIELDS = ("name", "sha256", "size_bytes")
_PERCENTILES = {"p05": "5th percentile", "p50": "median", "p95": "95th percentile"}
_UTC_FORMAT = "%Y-%m-%dT%H:%M:%SZ"


@dataclass(frozen=True)
class Record:
    """A parsed record. Problems are integrity findings; a record with problems opens read-only."""

    data: dict
    problems: tuple[str, ...] = ()

    @property
    def prediction(self) -> dict:
        return self.data["prediction"]

    @property
    def prediction_sha256(self) -> str:
        return self.data["prediction_sha256"]

    @property
    def measurements(self) -> list:
        return self.data["measurements"]

    @property
    def verified(self) -> bool:
        return not self.problems


@dataclass(frozen=True)
class Comparison:
    """One measurement beside its predicted band. The error is predicted median minus measured value."""

    number: int
    outcome: str
    label: str
    unit: str
    value: float
    recorded_utc: str
    method_note: str
    file_name: str | None
    p05: float | None
    p50: float | None
    p95: float | None
    status: str
    error: float | None
    note: str


@dataclass(frozen=True)
class ReproductionPlan:
    """What a re-run would use, why it cannot run, and what differs from the recording environment."""

    project: model.Project | None
    samples: int
    seed: int
    spread: float
    reasons: tuple[str, ...]
    changes: tuple[str, ...]

    @property
    def runnable(self) -> bool:
        return self.project is not None and not self.reasons


@dataclass(frozen=True)
class Reproduction:
    status: str  # "exact", "rounding", "not reproduced" or "not run"
    message: str


class _Refused(ValueError):
    """A JSON value the strict loader refuses, reported as it is rather than as invalid JSON."""


def canonical_json(value) -> bytes:
    """The bytes that are hashed: sorted keys, no spaces, UTF-8 text and Python's shortest float form."""
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    ).encode("utf-8")


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).strftime(_UTC_FORMAT)


def _lower_first(text: str) -> str:
    return text[:1].lower() + text[1:]


def _input_entries(assumptions) -> list[dict]:
    return [
        {
            "key": item.key,
            "component_id": item.component_id,
            "label": item.label,
            "basis": item.basis,
            "nominal": item.nominal,
            "lower": item.lower,
            "upper": item.upper,
            "unit": item.unit,
        }
        for item in assumptions
    ]


def _aircraft_fingerprint(aircraft: dict) -> str:
    # Equals model.project_fingerprint() of the project this data describes, without loading it.
    fields = {key: value for key, value in aircraft.items() if key != "schema_version"}
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:10]


def _chain(previous: str, entry: dict) -> str:
    body = {key: value for key, value in entry.items() if key != "sha256"}
    return sha256_hex(canonical_json({"previous_sha256": previous, "measurement": body}))


def build_prediction(
    project: model.Project,
    result: uncertainty.UncertaintyResult,
    hypothesis: str | None = None,
    *,
    created_utc: str | None = None,
) -> dict:
    """The frozen part of a record. The result must come from this project at the result's spread."""
    aircraft = model.project_data(project)
    if uncertainty.assumptions_for(project, result.scale) != result.assumptions:
        raise ValueError(
            "This ensemble result was not produced from this aircraft. Run the ensemble again."
        )
    if isinstance(hypothesis, str):
        # A word processor's non-breaking, narrow no-break or thin space, as in "20 °C", is stored as a plain
        # space, as the Reconciliation workspace stores its text: the record's text check refuses them.
        hypothesis = (
            "".join(
                " " if unicodedata.category(character) == "Zs" else character
                for character in hypothesis
            ).strip()
            or None
        )
    prediction = {
        "created_utc": created_utc or _now(),
        "versions": {
            "studio": __version__,
            "solver": model.SOLVER_VERSION,
            "ensemble": uncertainty.ENSEMBLE_VERSION,
            "aircraft_schema": aircraft["schema_version"],
        },
        "environment": {
            "python": platform.python_version(),
            "numpy": np.__version__,
            "os": platform.system(),
        },
        "aircraft": aircraft,
        "aircraft_fingerprint": model.project_fingerprint(project),
        "model_fingerprint": model_fingerprint(project),
        "method": {"samples": result.samples, "seed": result.seed, "spread": float(result.scale)},
        "sampled_inputs": _input_entries(result.assumptions),
        "outcomes": {
            key: {
                "label": label,
                "unit": unit,
                "p05": result.outcomes[key].p05,
                "p50": result.outcomes[key].p50,
                "p95": result.outcomes[key].p95,
                "observed": result.outcomes[key].observed,
            }
            for key, (label, unit) in OUTCOMES.items()
        },
        "hypothesis": hypothesis,
    }
    # Hold exactly what a reader of the saved file gets back, such as lists in place of tuples.
    return json.loads(json.dumps(prediction, ensure_ascii=False, allow_nan=False))


def new_record(prediction: dict) -> dict:
    return {
        "format": FORMAT,
        "prediction": prediction,
        "prediction_sha256": sha256_hex(canonical_json(prediction)),
        "measurements": [],
    }


# Strict structure checks. Each raises ValueError naming the field.


def _clip(text: str, limit: int = 80) -> str:
    """Text as it is, or its first limit - 1 characters and "…", so that a refusal never echoes a huge name."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _fields(value, expected, where):
    if not isinstance(value, dict):
        raise ValueError(f"{where} must be a JSON object.")
    missing = [key for key in expected if key not in value]
    if missing:
        raise ValueError(f"{where} is missing {', '.join(missing)}.")
    unknown = [key for key in value if key not in expected]
    if unknown:
        raise ValueError(f"{where} has an unknown field: {_clip(repr(unknown[0]))}.")


def _number(value) -> bool:
    return type(value) is int or (type(value) is float and math.isfinite(value))


def _text(value, where, limit, *, multiline=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{where} must contain 1–{limit} characters.")
    lines = value.replace("\t", " ").split("\n") if multiline else [value]
    if not all(line.isprintable() for line in lines):
        raise ValueError(f"{where} contains a control character.")


def _hex(value, digits, where):
    if not isinstance(value, str) or not re.fullmatch(f"[0-9a-f]{{{digits}}}", value):
        raise ValueError(f"{where} must be {digits} lowercase hexadecimal digits.")


def _utc(value, where):
    try:
        valid = (
            isinstance(value, str)
            and bool(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", value))
            and bool(datetime.strptime(value, _UTC_FORMAT))
        )
    except ValueError:
        valid = False
    if not valid:
        raise ValueError(f"{where} must be a UTC time such as 2026-12-12T14:03:27Z.")


def _check_file(reference, where):
    _fields(reference, _FILE_FIELDS, where)
    name = reference["name"]
    _text(name, f"{where} name", FILE_NAME_CHARACTERS)
    if "/" in name or "\\" in name or name in (".", ".."):
        raise ValueError(f"{where} name must not include a folder.")
    _hex(reference["sha256"], 64, f"{where} SHA-256")
    size = reference["size_bytes"]
    if type(size) is not int or not 0 <= size <= MAX_FILE_BYTES:
        raise ValueError(
            f"{where} size must be a whole number of bytes from 0 to {MAX_FILE_BYTES}."
        )


def _check_measurement(entry, number):
    where = f"Measurement {number}"
    _fields(entry, _MEASUREMENT_FIELDS, where)
    key = entry["outcome"]
    if not isinstance(key, str) or key not in OUTCOMES:
        raise ValueError(f"{where} has an unknown outcome: {_clip(repr(key))}.")
    label, unit = OUTCOMES[key]
    if entry["unit"] != unit:
        raise ValueError(
            f"{where} is in {_clip(repr(entry['unit']))}, but {_lower_first(label)} is predicted in "
            f"{unit}."
        )
    lower, upper = MEASURED_RANGES[key]
    if not _number(entry["value"]) or not lower <= entry["value"] <= upper:
        raise ValueError(f"{where} value ({unit}) must be a number from {lower} to {upper}.")
    _utc(entry["recorded_utc"], f"{where} time")
    if entry["origin"] != ORIGIN:
        raise ValueError(f"{where} origin must be {ORIGIN!r}.")
    _text(entry["method_note"], f"{where} method note", METHOD_NOTE_CHARACTERS, multiline=True)
    if entry["file"] is not None:
        _check_file(entry["file"], f"{where} file")
    _hex(entry["sha256"], 64, f"{where} SHA-256")


def _check_outcome(key, outcome, samples):
    label, unit = OUTCOMES[key]
    _fields(outcome, _OUTCOME_FIELDS, f"Outcome {key}")
    _text(outcome["label"], f"Outcome {key} label", 80)
    if outcome["unit"] != unit:
        raise ValueError(f"{label} must be in {unit}, not {_clip(repr(outcome['unit']))}.")
    observed = outcome["observed"]
    if type(observed) is not int or not 0 <= observed <= samples:
        raise ValueError(
            f"The observed run count for {_lower_first(label)} must be a whole number from 0 to {samples}."
        )
    band = [outcome[name] for name in _PERCENTILES]
    if observed == 0:
        if any(value is not None for value in band):
            raise ValueError(f"{label} has percentiles but no observed runs.")
    elif not all(_number(value) for value in band):
        raise ValueError(f"{label} has observed runs but its percentiles are not all numbers.")
    elif not band[0] <= band[1] <= band[2]:
        raise ValueError(f"{label} percentiles must satisfy p05 ≤ p50 ≤ p95.")


def _check_inputs(inputs):
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 5000:
        raise ValueError("The sampled inputs must be a list of 1–5000 entries.")
    seen = set()
    for number, item in enumerate(inputs, 1):
        where = f"Sampled input {number}"
        _fields(item, _INPUT_FIELDS, where)
        _text(item["key"], f"{where} key", 40)
        if item["component_id"] is not None:
            _text(item["component_id"], f"{where} component ID", 80)
        _text(item["label"], f"{where} label", 400)
        _text(item["basis"], f"{where} basis", 40)
        _text(item["unit"], f"{where} unit", 20)
        values = [item[name] for name in ("lower", "nominal", "upper")]
        if (
            not all(_number(value) for value in values)
            or not 0 <= values[0] <= values[1] <= values[2]
        ):
            raise ValueError(f"{where} needs 0 ≤ lower ≤ nominal ≤ upper.")
        identity = (item["key"], item["component_id"])
        if identity in seen:
            raise ValueError(
                f"{where} repeats {item['key']} for {item['component_id'] or 'the bay'}."
            )
        seen.add(identity)


def _check_prediction(prediction):
    _fields(prediction, _PREDICTION_FIELDS, "The prediction")
    _utc(prediction["created_utc"], "The prediction time")
    versions = prediction["versions"]
    _fields(versions, _VERSION_FIELDS, "The version list")
    _text(versions["studio"], "The Studio version", 40)
    for key in ("solver", "ensemble", "aircraft_schema"):
        if type(versions[key]) is not int or not 1 <= versions[key] <= 1_000_000:
            raise ValueError(f"The {key.replace('_', ' ')} version must be a whole number from 1.")
    environment = prediction["environment"]
    _fields(environment, _ENVIRONMENT_FIELDS, "The environment")
    for key in _ENVIRONMENT_FIELDS:
        _text(environment[key], f"The recorded {key} version", 80)
    aircraft = prediction["aircraft"]
    if (
        not isinstance(aircraft, dict)
        or type(aircraft.get("schema_version")) is not int
        or aircraft["schema_version"] != versions["aircraft_schema"]
    ):
        raise ValueError(
            f"The recorded aircraft must have schema version {versions['aircraft_schema']}, "
            "as versions.aircraft_schema says."
        )
    scenario = aircraft.get("scenario")
    if (
        not isinstance(scenario, dict)
        or not _number(scenario.get("duration_min"))
        or not scenario["duration_min"] > 0
    ):
        raise ValueError("The recorded aircraft must have a scenario duration in minutes.")
    _hex(prediction["aircraft_fingerprint"], 10, "The aircraft fingerprint")
    _hex(prediction["model_fingerprint"], 10, "The model fingerprint")
    method = prediction["method"]
    _fields(method, _METHOD_FIELDS, "The method")
    samples, seed, spread = (method[key] for key in _METHOD_FIELDS)
    if (
        type(samples) is not int
        or not uncertainty.MIN_SAMPLES <= samples <= uncertainty.MAX_SAMPLES
    ):
        raise ValueError(
            f"The number of samples must be a whole number from {uncertainty.MIN_SAMPLES} "
            f"to {uncertainty.MAX_SAMPLES}."
        )
    if type(seed) is not int or not 0 <= seed <= uncertainty.MAX_SEED:
        raise ValueError(f"The seed must be a whole number from 0 to {uncertainty.MAX_SEED}.")
    if not _number(spread) or not 0 <= spread <= uncertainty.MAX_SCALE:
        raise ValueError(f"The spread must be a number from 0 to {uncertainty.MAX_SCALE:g}.")
    _check_inputs(prediction["sampled_inputs"])
    _fields(prediction["outcomes"], tuple(OUTCOMES), "The outcome list")
    for key, outcome in prediction["outcomes"].items():
        _check_outcome(key, outcome, samples)
    if prediction["hypothesis"] is not None:
        _text(prediction["hypothesis"], "The hypothesis", HYPOTHESIS_CHARACTERS, multiline=True)


def _integrity_problems(data) -> tuple[str, ...]:
    prediction = data["prediction"]
    problems = []
    try:
        digest = sha256_hex(canonical_json(prediction))
    except ValueError as exc:  # text that cannot be encoded, such as a lone surrogate
        raise ValueError("The prediction contains text that is not valid Unicode.") from exc
    if digest != data["prediction_sha256"]:
        problems.append(
            "The prediction has changed since it was saved: its SHA-256 no longer matches."
        )
    if _aircraft_fingerprint(prediction["aircraft"]) != prediction["aircraft_fingerprint"]:
        problems.append("The recorded aircraft does not match its aircraft fingerprint.")
    previous = data["prediction_sha256"]
    for number, entry in enumerate(data["measurements"], 1):
        if _chain(previous, entry) != entry["sha256"]:
            problems.append(
                f"Measurement {number} was changed, removed or reordered since it was attached."
            )
            break
        previous = entry["sha256"]
    return tuple(problems)


def parse_record(data) -> Record:
    """Check parsed record content strictly and verify its hashes."""
    if isinstance(data, dict) and "components" in data and "format" not in data:
        raise ValueError(
            "This file is an aircraft project, not a prediction record. "
            "Record a prediction in the Uncertainty workspace."
        )
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        raise ValueError(f"Choose a prediction record: this file is not in the {FORMAT} format.")
    _fields(data, _RECORD_FIELDS, "The record")
    _check_prediction(data["prediction"])
    _hex(data["prediction_sha256"], 64, "The prediction SHA-256")
    measurements = data["measurements"]
    if not isinstance(measurements, list):
        raise ValueError("The measurements must be a list.")
    if len(measurements) > MAX_MEASUREMENTS:
        raise ValueError(f"A record can hold at most {MAX_MEASUREMENTS} measurements.")
    for number, entry in enumerate(measurements, 1):
        _check_measurement(entry, number)
    return Record(data, _integrity_problems(data))


def _unique_fields(pairs):
    # One pass, naming the first field that appears a second time.
    fields = {}
    for key, value in pairs:
        if key in fields:
            raise _Refused(f"Prediction record repeats the field {_clip(repr(key))}.")
        fields[key] = value
    return fields


def _finite(text):
    number = float(text)
    if not math.isfinite(number):
        raise _Refused(f"Prediction record contains {text}, which is not a finite number.")
    return number


def load_record(path: str | Path) -> Record:
    with Path(path).open("rb") as handle:
        raw = measured_import.read_limited(handle, MAX_RECORD_BYTES)  # not 4 MB for any file
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("Prediction records must be 4 MB or smaller.")
    try:
        data = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique_fields,
            parse_constant=_finite,
            parse_float=_finite,
        )
    except _Refused:
        raise
    except (ValueError, RecursionError) as exc:
        raise ValueError("Prediction record must contain valid UTF-8 JSON.") from exc
    return parse_record(data)


def _write(data, path):
    encoded = (json.dumps(data, indent=2, ensure_ascii=False, allow_nan=False) + "\n").encode(
        "utf-8"
    )
    if len(encoded) > MAX_RECORD_BYTES:
        raise ValueError("The record would be larger than 4 MB, so it was not saved.")
    with atomic_write(path) as handle:
        handle.write(encoded)


def save_record(data: dict, path: str | Path) -> Record:
    """Write a record atomically after the same checks as loading; an unverified record is never written."""
    record = parse_record(data)
    if record.problems:
        raise ValueError(f"The record was not saved. {record.problems[0]}")
    _write(record.data, path)
    return record


def attachable_outcomes(prediction: dict) -> tuple[str, ...]:
    """Outcomes a measurement can be compared with: battery outcomes need a connected battery."""
    no_battery = prediction["outcomes"]["final_soc_pct"]["observed"] == 0
    return tuple(key for key in OUTCOMES if not (no_battery and key in BATTERY_OUTCOMES))


def file_reference(path: str | Path) -> dict:
    """Name, SHA-256 and size of a supporting file. The folder is not recorded."""
    source = Path(path)
    digest, size = hashlib.sha256(), 0
    with source.open("rb") as handle:
        while chunk := handle.read(1 << 20):
            size += len(chunk)
            if size > MAX_FILE_BYTES:
                raise ValueError("Supporting files must be 100 MB or smaller.")
            digest.update(chunk)
    reference = {"name": source.name, "sha256": digest.hexdigest(), "size_bytes": size}
    _check_file(reference, "The supporting file")
    return reference


def append_measurement(
    path: str | Path,
    *,
    expected_sha256: str,
    outcome: str,
    value: float,
    unit: str,
    method_note: str,
    file: dict | None = None,
    recorded_utc: str | None = None,
) -> Record:
    """Re-verify the file, append one chained measurement and write it atomically."""
    record = load_record(path)
    if record.prediction_sha256 != expected_sha256:
        raise ValueError(
            "The file now holds a different prediction, so nothing was attached. "
            "Open the record again."
        )
    if not record.verified:
        raise ValueError(
            f"This record cannot be verified, so measurements cannot be attached. {record.problems[0]}"
        )
    measurements = record.measurements
    if len(measurements) >= MAX_MEASUREMENTS:
        raise ValueError(f"A record can hold at most {MAX_MEASUREMENTS} measurements.")
    if outcome in BATTERY_OUTCOMES and outcome not in attachable_outcomes(record.prediction):
        raise ValueError(
            f"The recorded aircraft has no battery connected, so {_lower_first(OUTCOMES[outcome][0])} "
            "cannot be compared with this prediction."
        )
    entry = {
        "outcome": outcome,
        "value": float(value) if type(value) is int else value,
        "unit": unit,
        "recorded_utc": recorded_utc or _now(),
        "origin": ORIGIN,
        "method_note": method_note.strip() if isinstance(method_note, str) else method_note,
        "file": file,
        "sha256": "0" * 64,
    }
    _check_measurement(entry, len(measurements) + 1)
    entry["sha256"] = _chain(
        measurements[-1]["sha256"] if measurements else record.prediction_sha256, entry
    )
    return save_record({**record.data, "measurements": [*measurements, entry]}, path)


def _band_position(value, p05, p95) -> str:
    return "Below band" if value < p05 else "Above band" if value > p95 else "Inside band"


def _as_float(value) -> float:
    """A recorded number as a float. A whole number beyond the float range, which only a hand-edited record holds, is
    ±inf, so that such a record still opens."""
    try:
        return float(value)
    except OverflowError:
        return math.inf if value > 0 else -math.inf


def _scored(value, p05, p50, p95) -> tuple[str, float]:
    value, p05, p50, p95 = (_as_float(number) for number in (value, p05, p50, p95))
    return _band_position(value, p05, p95), p50 - value


def compare(record: Record) -> list[Comparison]:
    """Place each measurement against its predicted 5–95 % band, in the predicted unit.

    The band position and the error are computed in floating point, as for the floats Studio writes, so a whole number
    in a hand-edited record, such as a median just below the largest float, gives a float error, not an integer that
    no float can hold.
    """
    prediction = record.prediction
    samples = prediction["method"]["samples"]
    duration = prediction["aircraft"]["scenario"]["duration_min"]
    rows = []
    for number, entry in enumerate(record.measurements, 1):
        key, value = entry["outcome"], entry["value"]
        label, unit = OUTCOMES[key]
        outcome = prediction["outcomes"][key]
        p05, p50, p95, observed = (outcome[name] for name in ("p05", "p50", "p95", "observed"))
        status, error, note = "Not predicted", None, ""
        if key == "time_to_empty_min" and observed < samples:
            still = samples - observed
            if observed == 0:
                note = f"No run emptied within the {duration:g} min scenario"
                if value > duration:
                    status, note = "After scenario end", note + "; this battery also outlasted it."
                else:
                    note += ", so emptying within it was not predicted."
            elif value > duration:
                status = "After scenario end"
                note = (
                    f"{still} of {samples} runs were still charged at the end of the {duration:g} min scenario; "
                    "this battery also outlasted it, so no error is computed."
                )
            else:
                status, error = _scored(value, p05, p50, p95)
                note = (
                    f"The band covers the {observed} of {samples} runs that emptied within {duration:g} min; "
                    f"{still} were still charged at the end."
                )
        elif p05 is not None:
            status, error = _scored(value, p05, p50, p95)
        file = entry["file"]
        rows.append(
            Comparison(
                number,
                key,
                label,
                unit,
                value,
                entry["recorded_utc"],
                entry["method_note"],
                file["name"] if file else None,
                p05,
                p50,
                p95,
                status,
                error,
                note,
            )
        )
    return rows


def _environment_changes(prediction) -> tuple[str, ...]:
    recorded, environment = prediction["versions"], prediction["environment"]
    pairs = (
        ("Studio", recorded["studio"], __version__),
        ("Python", environment["python"], platform.python_version()),
        ("NumPy", environment["numpy"], np.__version__),
        ("OS", environment["os"], platform.system()),
    )
    return tuple(f"{name} {old} → {new}" for name, old, new in pairs if old != new)


def _describe(item, precise=False) -> str:
    def number(value):
        if not precise:
            try:
                return f"{value:g}"
            except OverflowError:  # an int beyond the float range, from a hand-edited record
                pass
        return repr(value)

    return f"{number(item['lower'])}–{number(item['upper'])} {item['unit']} ({item['basis']})"


def _input_changes(recorded, current) -> list[str]:
    old_inputs = {(item["key"], item["component_id"]): item for item in recorded}
    new_inputs = {(item["key"], item["component_id"]): item for item in current}
    changes = []
    for identity, old in old_inputs.items():
        new = new_inputs.get(identity)
        if new is None:
            changes.append(f"{old['label']} is no longer sampled.")
        elif (old["lower"], old["upper"]) != (new["lower"], new["upper"]):
            before, after = _describe(old), _describe(new)
            if before == after:
                before, after = _describe(old, True), _describe(new, True)
            changes.append(f"{old['label']}: {before} → {after}.")
    changes += [
        f"{new['label']} is now sampled."
        for identity, new in new_inputs.items()
        if identity not in old_inputs
    ]
    if not changes and list(old_inputs) != list(new_inputs):
        changes.append("The sampled inputs are drawn in a different order.")
    return changes


def reproduction_plan(record: Record) -> ReproductionPlan:
    """Decide whether this Studio can re-run the recorded ensemble, and explain any reason it cannot."""
    prediction = record.prediction
    method, versions = prediction["method"], prediction["versions"]
    reasons = []
    try:
        project = model.project_from_data(prediction["aircraft"])  # which copies what it keeps
    except ValueError as exc:
        project = None
        detail = str(exc)
        reasons.append(
            f"This Studio cannot load the recorded aircraft: {detail}{'' if detail.endswith('.') else '.'}"
        )
    if versions["solver"] != model.SOLVER_VERSION:
        reasons.append(f"Solver version {versions['solver']} → {model.SOLVER_VERSION}.")
    if versions["ensemble"] != uncertainty.ENSEMBLE_VERSION:
        reasons.append(
            f"Ensemble method version {versions['ensemble']} → {uncertainty.ENSEMBLE_VERSION}."
        )
    if project is not None:
        fingerprint = model_fingerprint(project)
        if fingerprint != prediction["model_fingerprint"]:
            reasons.append(f"Model fingerprint {prediction['model_fingerprint']} → {fingerprint}.")
        changes = _input_changes(
            prediction["sampled_inputs"],
            _input_entries(uncertainty.assumptions_for(project, method["spread"])),
        )
        reasons += changes[:3]
        if len(changes) > 3:
            extra = len(changes) - 3
            reasons.append(f"{extra} other sampled input{'s' if extra != 1 else ''} changed too.")
    return ReproductionPlan(
        project,
        method["samples"],
        method["seed"],
        method["spread"],
        tuple(reasons),
        _environment_changes(prediction),
    )


def rerun(plan: ReproductionPlan) -> uncertainty.UncertaintyResult:
    return uncertainty.run_uncertainty(
        plan.project, samples=plan.samples, seed=plan.seed, scale=plan.spread
    )


def not_run(plan: ReproductionPlan) -> Reproduction:
    return Reproduction(
        "not run", f"Not re-run: {' '.join(plan.reasons)} The prediction is shown as recorded."
    )


def assess(
    record: Record, plan: ReproductionPlan, result: uncertainty.UncertaintyResult
) -> Reproduction:
    """Compare a re-run with the record: exactly, within floating-point rounding, or not reproduced."""
    counts, differences = [], []
    for key, (label, unit) in OUTCOMES.items():
        old, new = record.prediction["outcomes"][key], result.outcomes[key]
        name = _lower_first(label)
        if old["observed"] != new.observed:
            counts.append(f"{name} {old['observed']} → {new.observed} runs")
        for field, words in _PERCENTILES.items():
            before, after = old[field], getattr(new, field)
            if before is None or after is None or before == after:
                continue
            difference = abs(after - before)
            tolerance = max(RELATIVE_TOLERANCE * abs(before), ABSOLUTE_TOLERANCE)
            differences.append((difference / tolerance, difference, unit, f"{name} {words}"))
    if not counts and not differences:
        message = (
            f"Reproduced exactly: re-running {plan.samples} samples with seed {plan.seed} gave identical "
            "percentiles and run counts."
        )
        if plan.changes:
            message += f" Changed since recording: {', '.join(plan.changes)}."
        return Reproduction("exact", message)
    context = (
        f"Changed since recording: {', '.join(plan.changes)}."
        if plan.changes
        else "Studio, Python, NumPy and OS match the recording."
    )
    largest = max(differences, default=None)
    detail = (
        f"largest difference {largest[1]:.3g} {largest[2]} in the {largest[3]}" if largest else ""
    )
    if not counts and largest[0] <= 1:
        return Reproduction(
            "rounding", f"Reproduced within floating-point rounding ({detail}). {context}"
        )
    parts = ([f"observed runs differ ({'; '.join(counts)})"] if counts else []) + (
        [detail] if detail else []
    )
    return Reproduction("not reproduced", f"Not reproduced: {'; '.join(parts)}. {context}")


def reproduce(record: Record) -> Reproduction:
    """Re-run the recorded ensemble in this thread and compare. The panel runs it in a worker instead."""
    plan = reproduction_plan(record)
    return assess(record, plan, rerun(plan)) if plan.runnable else not_run(plan)
