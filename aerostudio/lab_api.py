"""Headless Systems lab and Aerodynamics experiments."""

import argparse
import hashlib
import json
import math
import sys
from dataclasses import asdict
from pathlib import Path

from . import model, studies
from .measured_import import read_limited


API_VERSION = 1
MAX_REQUEST_BYTES = 1024 * 1024
SUMMARY_FIELDS = ("peak_temp_c", "energy_unserved_wh", "final_soc_pct")
UNITS = {
    "duration_min": "min",
    "ambient_c": "°C",
    "fault_min": "min",
    "thermal_capacity_j_k": "J/K",
    "passive_cooling_w_k": "W/K",
    "sample_step_min": "min",
    "peak_temp_c": "°C",
    "energy_unserved_wh": "Wh",
    "final_soc_pct": "%",
    "time_min": "min",
    "soc_pct": "%",
    "temp_c": "°C",
    "demand_w": "W",
    "supply_w": "W",
    "unserved_w": "W",
}

_PROJECT = {"type": "object", "description": "Inline AeroSystems Studio project JSON."}
_SAMPLES = {"type": "boolean", "default": False, "description": "Include the solver time series."}
_EXPERIMENT = {
    "type": ["object", "string"],
    "description": "Complete inline .aero JSON object or the original JSON text, including the checksum.",
}
AERODYNAMICS = {
    "endurance": "Replay the electric endurance chain and its airspeed sweep.",
    "flight_power": "Replay the selected flight comparison and any independent flight test.",
    "design_sweep": "Replay a constrained design sweep or run the entered values of a draft.",
    "design_search": "Repeat and verify the full bounded design search of a saved experiment.",
}
OPERATIONS = {
    "run": (
        "Run the electrical and thermal Systems lab once.",
        {"project": _PROJECT},
        {"include_samples": _SAMPLES},
    ),
    "compare": (
        "Run two projects and subtract the baseline summary from the candidate summary.",
        {"baseline": _PROJECT, "candidate": _PROJECT},
        {"include_samples": _SAMPLES},
    ),
    "evidence": (
        "Describe the Systems lab assumptions and installed sources for one project.",
        {"project": _PROJECT},
        {},
    ),
    **{
        name: (description, {"experiment": _EXPERIMENT}, {})
        for name, description in AERODYNAMICS.items()
    },
}


def json_text(value) -> str:
    """Canonical wire representation for this API."""
    return json.dumps(
        value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":")
    )


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("JSON numbers must be finite.")
    return number


def _unique_pairs(pairs) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON object key.")
        result[key] = value
    return result


def parse_json(raw: bytes, *, limit=MAX_REQUEST_BYTES):
    """Read bounded UTF-8 JSON with strict numeric and object semantics."""
    if len(raw) > limit:
        raise ValueError(f"Request exceeds {limit} bytes.")
    try:
        return json.loads(
            raw.decode("utf-8-sig"),
            parse_float=_finite_float,
            parse_constant=_finite_float,
            object_pairs_hook=_unique_pairs,
        )
    except (UnicodeDecodeError, RecursionError, json.JSONDecodeError) as exc:
        raise ValueError("Expected a valid UTF-8 JSON request.") from exc


def _project_info(data, include_samples: bool, solve: bool) -> dict:
    try:
        project = model.project_from_data(data)
    except (TypeError, RecursionError) as exc:
        raise ValueError("Invalid project field type or nesting.") from exc
    inputs = model.model_inputs(project)
    evidence = {
        "output_basis": "model prediction",
        "source": "docs/model-evidence.md#systems-lab-and-trade-studies",
        "assumptions": [
            "One ideal DC bus with proportional sharing and full initial battery charge.",
            "One lumped equipment-bay temperature and constant ambient temperature.",
            "Synthetic or assumed heat fractions and fan conductances.",
        ],
        "limits": [
            "The electrical transient does not model branch voltage or wiring losses.",
            "A battery rate model is bounded by the published ratings used in the fit.",
            "Independent validation needs recorded load, cutoff and pack temperature.",
        ],
        "scenario": inputs["scenario"],
        "thermal_constants": {
            key: inputs["constants"][key]
            for key in ("thermal_capacity_j_k", "passive_cooling_w_k", "sample_step_min")
        },
        "equipment": studies._installed_evidence(project),
    }
    storage_present = model.analyze(project).battery_wh > 0
    result = {
        "fingerprints": {
            "project": model.project_fingerprint(project),
            "study_model": studies.model_fingerprint(project),
            "model_sha256": hashlib.sha256(json_text(inputs).encode("ascii")).hexdigest(),
        },
        "solver_version": inputs["solver_version"],
        "storage_present": storage_present,
        "evidence": evidence,
    }
    if solve:
        run = model.simulate(project)
        result["summary"] = {field: getattr(run, field) for field in SUMMARY_FIELDS}
        if not storage_present:
            result["summary"]["final_soc_pct"] = None
        result["battery_warnings"] = list(run.battery_warnings)
        if include_samples:
            result["samples"] = [asdict(sample) for sample in run.samples]
            if not storage_present:
                for sample in result["samples"]:
                    sample["soc_pct"] = None
    return result


def invoke(operation: str, arguments) -> dict:
    """Run a documented operation on inline project or experiment data."""
    if operation not in OPERATIONS:
        raise ValueError("Unknown lab operation.")
    _, required, optional = OPERATIONS[operation]
    if not isinstance(arguments, dict) or not required.keys() <= arguments.keys():
        raise ValueError(f"{operation} requires an object with {', '.join(required)}.")
    if arguments.keys() - required.keys() - optional.keys():
        raise ValueError(f"Unknown argument for {operation}.")
    if operation in AERODYNAMICS:
        from . import aero_api

        experiment = arguments["experiment"]
        if isinstance(experiment, str):
            # Some clients turn 1.0 into 1. The source text preserves the checksummed numbers.
            experiment = parse_json(experiment.encode("utf-8"))
        payload = aero_api.invoke(operation, experiment)
        return {"api_version": API_VERSION, "operation": operation, **payload}
    samples = arguments.get("include_samples", False)
    if type(samples) is not bool:
        raise ValueError("include_samples must be true or false.")
    result = {"api_version": API_VERSION, "operation": operation, "units": dict(UNITS)}
    try:
        if operation != "compare":
            return {**result, **_project_info(arguments["project"], samples, operation == "run")}
        baseline = _project_info(arguments["baseline"], samples, True)
        candidate = _project_info(arguments["candidate"], samples, True)
    except OverflowError as exc:
        raise ValueError("A numeric project field exceeds the supported range.") from exc
    delta = {}
    for field in SUMMARY_FIELDS:
        before, after = baseline["summary"][field], candidate["summary"][field]
        delta[field] = None if before is None or after is None else after - before
    return {
        **result,
        "baseline": baseline,
        "candidate": candidate,
        "delta": delta,
        "delta_units": {
            field: ("percentage points" if field == "final_soc_pct" else UNITS[field])
            for field in SUMMARY_FIELDS
        },
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=OPERATIONS)
    parser.add_argument(
        "request",
        nargs="?",
        type=Path,
        help="Request JSON file or .aero experiment. Defaults to stdin.",
    )
    args = parser.parse_args(argv)
    try:
        limit = MAX_REQUEST_BYTES
        if (
            args.operation in AERODYNAMICS
            and args.request
            and args.request.suffix.lower() == ".aero"
        ):
            from .aero_experiment import MAX_BYTES

            limit = MAX_BYTES
        if args.request is None:
            raw = sys.stdin.buffer.read(limit + 1)
        else:
            with args.request.open("rb") as source:  # an experiment's limit is 64 MiB
                raw = read_limited(source, limit)
        request = parse_json(raw, limit=limit)
        if args.operation in AERODYNAMICS and isinstance(request, dict) and "format" in request:
            request = {"experiment": request}
        response = json_text(invoke(args.operation, request))
    except (OSError, ValueError) as exc:
        print(json_text({"error": str(exc)[:1000]}))
        return 2
    print(response)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
