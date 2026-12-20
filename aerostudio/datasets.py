"""Registry of the bundled datasets (roadmap 3.4, part 1; review finding ENG-AERO-7).

``aerostudio/data/registry.json`` records every bundled dataset: its files with their SHA-256 (or the code
location of data kept in code), source, terms, quantities and units, the workspaces that use it, the range
it supports and its error on a withheld condition, with the code that computes that error.
``python -m aerostudio.datasets`` prints the registry, recomputes every withheld error and exits 1 on a
mismatch; ``--markdown`` prints the tables of docs/datasets.md. The guide is docs/datasets.md.
"""

import argparse
import hashlib
import importlib
import json
import re
import sys
from math import isfinite, log10, sqrt
from pathlib import Path
from typing import Callable, NamedTuple

from . import resources
from .workspaces import START_WORKSPACE, WORKSPACES

ROOT = Path(__file__).resolve().parents[1]
REGISTRY = Path(__file__).with_name("data") / "registry.json"
# Files in the data folders that index other files and hold no data of their own
INDEXES = ("aerostudio/data/registry.json", "aerostudio/data/tutor-manifest.json")
FORMAT = "aerostudio.dataset-registry.v1"
NOTICES = "docs/third-party-notices.md"
DATA_FOLDERS = ("aerostudio/data", "tests/data")  # every file under these must be registered
APC_VALIDATION = "validation-source-intake/uiuc-apc-12in/apce_12x8_0625od_4991.txt"
DENSITY = 1.225  # kg/m³, for the propeller's power at equal thrust; the ratio does not depend on it
EVIDENCE = ("measured", "manufacturer", "catalogue", "simulated")
ROLES = ("data", "terms")
ENTRY_FIELDS = (
    "id",
    "title",
    "subject",
    "evidence",
    "files",
    "source",
    "terms",
    "quantities",
    "workspaces",
    "range",
    "withheld",
)
CHECK_FIELDS = ("condition", "function", "inputs", "statistic", "error", "unit", "precision")
STATISTICS = {
    "channel_bias_w": "mean Flight 21 bin power minus measured channel 2 power",
    "channel_rmse_w": "RMS error in channel 2 input power",
    "repeat_time_error_s": "mean duration of blocks 2 and 3 minus block 4 duration",
    "repeat_energy_error_wh": "mean logged energy of blocks 2 and 3 minus block 4 energy",
    "solar_bias_w": "mean sum of pack discharge powers minus main bus power",
    "solar_rmse_w": "RMS of the differences between pack sum and main bus power",
    "x8_voltage_rmse_mv": "RMS voltage error after a one-second initial reference",
    "x8_constant_rmse_mv": "RMS voltage error holding the initial mean voltage constant",
    "section_drag_rmse_percent": "RMS of 100 × (predicted drag at measured lift ÷ measured drag − 1) over supported points",
    "load_charge_rmse_percent": "RMS of 100 × charge error ÷ measured charge over six discharges",
    "cl_relative_error_percent": "100 × (c_l interpolated without the run ÷ measured c_l − 1)",
    "cd_relative_error_percent": "100 × (c_d interpolated without the run ÷ measured c_d − 1)",
    "cutoff_error_s": "predicted minus observed time to the 3.20 V cutoff",
    "voltage_rmse_mv": "time-weighted RMS of predicted minus measured voltage over the shared loaded time",
    "cell_cutoff_error_s": "predicted minus recorded time to the 2.5 V cutoff",
    "cell_voltage_rmse_mv": "time-weighted RMS voltage error over the shared discharge interval",
    "load_voltage_rmse_mv": "time-weighted RMS of predicted minus measured voltage under load, over six discharges",
    "load_charge_error_percent": "100 × predicted minus measured charge drawn by the 3.20 V cutoff ÷ measured charge, "
    "over six discharges",
    "fitted_cell_cutoff_error_s": "fitted profile minus withheld loaded time to cutoff",
    "fitted_cell_voltage_rmse_mv": "fitted profile time-weighted RMS voltage error",
    "tip_error_percent": "100 × (predicted tip deflection ÷ measured tip deflection − 1)",
    "propeller_ct_error": "interpolated C_T minus withheld C_T",
    "propeller_cp_error": "interpolated C_P minus withheld C_P",
    "propeller_ct_rmse": "RMS of predicted minus measured C_T across supported rows",
    "propeller_cp_rmse": "RMS of predicted minus measured C_P across supported rows",
    "propeller_power_rmse_percent": "RMS of 100 × (shaft power the model needs for the measured thrust ÷ measured "
    "shaft power − 1) across supported rows",
    "bench_switch_time_error_s": "mean reference shutoff midpoint minus withheld shutoff midpoint",
    "bench_voltage_rmse_mv": "time-weighted RMS voltage error over shared loaded time",
    "esc_bias_w": "mean predicted minus measured right ESC input power",
    "esc_rmse_w": "RMS error in right ESC input power",
    "flight_power_bias_percent": "100 × mean predicted minus measured battery power ÷ mean measured battery power",
    "flight_power_withheld_rmse_w": "RMS of predicted minus measured battery power, each airspeed predicted with the "
    "drag area fitted to the other airspeeds",
    "motor_speed_power_bias_percent": "100 × mean battery power computed from the measured motor speed minus measured "
    "battery power ÷ mean measured battery power",
    "battery_duration_error_percent": "100 × (time that another night's battery gives at the night's own power ÷ "
    "measured time − 1)",
    "chain_duration_error_percent": "100 × (time that another night's battery gives at the power the endurance chain "
    "predicts ÷ measured time − 1)",
    "runtime_relative_error_percent": "100 × (estimated runtime at the withheld rating's current ÷ its published "
    "duration − 1)",
}
SHA256 = re.compile(r"[0-9a-f]{64}")
ENTRY_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class RegistryError(ValueError):
    """A malformed registry; the message starts with the entry id and names the field."""


class Mismatch(NamedTuple):
    entry: str
    location: str  # a repository path, or a code location
    expected: str
    found: str  # the file's SHA-256, or "missing"


class Method(NamedTuple):
    inputs: tuple[str, ...]
    statistics: tuple[str, ...]
    compute: Callable  # (the named function, the check's inputs) -> {statistic: value}


def _airfoil_holdout(holdout_check, inputs):
    from . import aero_lab_panel  # Qt widgets module; imported only to recompute this check

    lab = (aero_lab_panel.HOLDOUT_RE, aero_lab_panel.HOLDOUT_ALPHA_DEG)
    if lab != (inputs["reynolds"], inputs["alpha_deg"]):
        raise RegistryError(
            f"uiuc-e387: the Aerodynamics hold-out is now Re {lab[0]} at {lab[1]}°; update the registry"
        )
    measured, held_out = holdout_check()
    return {
        "cl_relative_error_percent": 100 * (held_out.cl / measured.cl - 1),
        "cd_relative_error_percent": 100 * (held_out.cd / measured.cd - 1),
    }


def _section_holdout(holdout_points, inputs):
    from . import aero_lab

    files = {"uiuc-sa7035": aero_lab.SA7035_FILE, "uiuc-e387": aero_lab.DATA_FILE}
    runs = aero_lab.read_tunnel_runs(files[inputs["section"]])
    measured, predicted = holdout_points(runs, inputs["reynolds"], inputs["alpha_deg"])
    return {
        "cl_relative_error_percent": 100 * (predicted.cl / measured.cl - 1),
        "cd_relative_error_percent": 100 * (predicted.cd / measured.cd - 1),
    }


def _section_equal_lift(polar_curve, inputs):
    """Withhold a whole E387 run and compare drag at each supported measured lift."""
    from . import aero_lab

    runs = aero_lab.tunnel_runs()
    index = next((i for i, run in enumerate(runs) if run.reynolds == inputs["reynolds"]), None)
    if index is None or index == 0 or index == len(runs) - 1:
        raise RegistryError("The E387 hold-out needs measured runs on both sides.")
    held = runs[index]
    curve, _ = polar_curve(held.reynolds, (*runs[:index], *runs[index + 1 :]))
    errors = []
    for measured in held.points:
        predicted = aero_lab.lift_point(curve, measured.cl)
        if predicted is not None:
            errors.append(100 * (predicted.cd / measured.cd - 1))
    if len(errors) != inputs["supported_points"] or not errors:
        raise RegistryError("The number of supported E387 equal-lift points has changed.")
    return {"section_drag_rmse_percent": sqrt(sum(error**2 for error in errors) / len(errors))}


def _load_charge_rms(checks, inputs):
    """RMS of individual relative charge errors, with each discharge weighted equally."""
    found = checks(inputs["cell"])
    if len(found) != inputs["discharges"] or not found:
        raise RegistryError("The number of random-load discharges has changed.")
    errors = [100 * result.charge_error_ah / result.run.charge_ah[-1] for result in found]
    return {"load_charge_rmse_percent": sqrt(sum(error**2 for error in errors) / len(errors))}


def _held_out_discharge(compare, inputs):
    from . import measured_battery

    traces = measured_battery.reference_traces()
    result = compare(traces[inputs["baseline_run"]], traces[inputs["measured_run"]])
    return {"cutoff_error_s": result.cutoff_error_s, "voltage_rmse_mv": 1000 * result.rmse_v}


def _random_loads(errors, inputs):
    return errors(inputs["cell"])


def _withheld_rating(evaluate_battery, inputs):
    from . import battery

    profile = battery.battery_profile_for_catalogue_id(inputs["profile"])
    rate = (
        next((rate for rate in profile.rates if rate.duration_h == inputs["duration_h"]), None)
        if profile
        else None
    )
    if rate is None or rate.used_for_fit:
        raise RegistryError(
            f"{inputs['profile']} has no {inputs['duration_h']:g} h rating withheld from its fit"
        )
    runtime_h = evaluate_battery(profile, rate.current_a).runtime_h
    return {"runtime_relative_error_percent": 100 * (runtime_h / rate.duration_h - 1)}


def _withheld_load(all_checks, inputs):
    results = {result.cell: result for result in all_checks()}
    result = results[inputs["cell"]]
    return {
        "cell_cutoff_error_s": result.cutoff_error_s,
        "cell_voltage_rmse_mv": 1000 * result.rmse_v,
    }


def _fitted_cell_load(checks, inputs):
    result = next(result for result in checks() if result.cell == inputs["cell"])
    return {
        "fitted_cell_cutoff_error_s": result.cutoff_error_s,
        "fitted_cell_voltage_rmse_mv": 1000 * result.rmse_v,
    }


def _cantilever_tip(held_out_check, inputs):
    return {"tip_error_percent": held_out_check().error_percent}


def _propeller_coefficients(holdout, inputs):
    ct, cp = holdout(inputs["rpm"], inputs["row"])
    return {"propeller_ct_error": ct, "propeller_cp_error": cp}


def _propeller_sweep(reference, inputs):
    """Test interpolation in rpm on an entire run withheld from the two-sweep APC model."""
    from . import endurance

    path = resources.path(APC_VALIDATION)
    held = endurance.read_uiuc_propeller(path.read_bytes(), path.name)
    model = reference()
    rpm = inputs["rpm"]
    if rpm != 4991 or not model.speed_range_rpm[0] < rpm < model.speed_range_rpm[1]:
        raise RegistryError("The 4991 rpm run must lie strictly between the two APC model speeds.")
    if held.sha256 in (model.low.sha256, model.high.sha256):
        raise RegistryError("The withheld APC run is part of the model.")
    low, high = model.advance_ratio_range
    n, d = rpm / 60, model.diameter_m
    residuals = []
    for j in held.knots():
        if low <= j <= high:
            speed_m_s = j * n * d
            _, coefficients = model.bracket(speed_m_s, d)
            ct, cp = coefficients(j)
            measured_ct, measured_cp = held.coefficients(j)
            # The endurance band draws this error: the shaft power that the model needs for the measured thrust
            # at the row's airspeed. Thrust and power both scale with the air density, so the ratio does not
            # depend on it.
            thrust_n = DENSITY * n**2 * d**4 * measured_ct
            try:
                point = endurance.propeller_point(model, thrust_n, speed_m_s, d, DENSITY)
            except endurance.Refused as error:
                raise RegistryError(
                    f"The model refuses a supported row of the 4991 rpm run: {error}"
                ) from error
            power = 100 * (point.shaft_power_w / (DENSITY * n**3 * d**5 * measured_cp) - 1)
            residuals.append((ct - measured_ct, cp - measured_cp, power))
    if not residuals or len(residuals) != inputs["supported_rows"]:
        raise RegistryError("The number of supported rows in the withheld APC run has changed.")
    return {
        key: sqrt(sum(row[i] ** 2 for row in residuals) / len(residuals))
        for i, key in enumerate(
            ("propeller_ct_rmse", "propeller_cp_rmse", "propeller_power_rmse_percent")
        )
    }


def _controlled_bench(report, inputs):
    held = report()["holdout"]
    return {
        "bench_switch_time_error_s": held["cutoff_switch_time_error_s"],
        "bench_voltage_rmse_mv": held["time_weighted_voltage_rmse_mv"],
    }


def _measurement(function, inputs):
    return function(**inputs)


def _cyclone(check, inputs):
    report = check(**inputs)
    return {"esc_bias_w": report.bias_w, "esc_rmse_w": report.rmse_w}


def _measured_flight(errors, inputs):
    return errors(inputs["flight"], inputs["drag_from"])


def _measured_night(duration_errors, inputs):
    return duration_errors(inputs["night"], inputs["drag_from"])


# The only code a withheld check may name, with its inputs and the statistics it gives.
METHODS = {
    "aerostudio.cell_profile.dmegc_checks": Method(
        ("cell",),
        ("fitted_cell_cutoff_error_s", "fitted_cell_voltage_rmse_mv"),
        _fitted_cell_load,
    ),
    "aerostudio.cell_loads.errors": Method(
        ("cell",),
        ("load_voltage_rmse_mv", "load_charge_error_percent"),
        _random_loads,
    ),
    "aerostudio.controlled_bench.report": Method(
        (),
        ("bench_switch_time_error_s", "bench_voltage_rmse_mv"),
        _controlled_bench,
    ),
    "aerostudio.endurance.apc_holdout": Method(
        ("rpm", "row"),
        ("propeller_ct_error", "propeller_cp_error"),
        _propeller_coefficients,
    ),
    "aerostudio.endurance.apc_reference_propeller": Method(
        ("rpm", "supported_rows"),
        ("propeller_ct_rmse", "propeller_cp_rmse", "propeller_power_rmse_percent"),
        _propeller_sweep,
    ),
    "aerostudio.cantilever_check.held_out_check": Method(
        (), ("tip_error_percent",), _cantilever_tip
    ),
    "aerostudio.battery_load_check.all_checks": Method(
        ("cell",),
        ("cell_cutoff_error_s", "cell_voltage_rmse_mv"),
        _withheld_load,
    ),
    "aerostudio.aero_lab.polar_curve": Method(
        ("reynolds", "supported_points"), ("section_drag_rmse_percent",), _section_equal_lift
    ),
    "aerostudio.cell_loads.checks": Method(
        ("cell", "discharges"), ("load_charge_rmse_percent",), _load_charge_rms
    ),
    "aerostudio.aero_lab.holdout_points": Method(
        ("section", "reynolds", "alpha_deg"),
        ("cl_relative_error_percent", "cd_relative_error_percent"),
        _section_holdout,
    ),
    "aerostudio.aero_lab_panel.holdout_check": Method(
        ("reynolds", "alpha_deg"),
        ("cl_relative_error_percent", "cd_relative_error_percent"),
        _airfoil_holdout,
    ),
    "aerostudio.measured_battery.compare": Method(
        ("baseline_run", "measured_run"),
        ("cutoff_error_s", "voltage_rmse_mv"),
        _held_out_discharge,
    ),
    "aerostudio.measurement_checks.battery_repeat": Method(
        ("battery",), ("repeat_time_error_s", "repeat_energy_error_wh"), _measurement
    ),
    "aerostudio.measurement_checks.x8_voltage": Method(
        ("clip",), ("x8_voltage_rmse_mv", "x8_constant_rmse_mv"), _measurement
    ),
    "aerostudio.measurement_checks.solar_night": Method(
        ("night",), ("solar_bias_w", "solar_rmse_w"), _measurement
    ),
    "aerostudio.measurement_checks.southampton_drive": Method(
        ("flight",), ("channel_bias_w", "channel_rmse_w"), _measurement
    ),
    "aerostudio.measurement_checks.cam_sweep": Method(
        ("rpm",), ("propeller_ct_rmse", "propeller_cp_rmse"), _measurement
    ),
    "aerostudio.cyclone.check": Method(("flight",), ("esc_bias_w", "esc_rmse_w"), _cyclone),
    "aerostudio.measured_flights.errors": Method(
        ("flight", "drag_from"),
        (
            "flight_power_bias_percent",
            "flight_power_withheld_rmse_w",
            "motor_speed_power_bias_percent",
        ),
        _measured_flight,
    ),
    "aerostudio.measured_flights.duration_errors": Method(
        ("night", "drag_from"),
        ("battery_duration_error_percent", "chain_duration_error_percent"),
        _measured_night,
    ),
    "aerostudio.battery.evaluate_battery": Method(
        ("profile", "duration_h"),
        ("runtime_relative_error_percent",),
        _withheld_rating,
    ),
}


def _fields(where, item, required, optional=()):
    if not isinstance(item, dict):
        raise RegistryError(f"{where}: expected an object")
    unknown = sorted(set(item) - set(required) - set(optional))
    missing = sorted(set(required) - set(item))
    if unknown:
        raise RegistryError(f"{where}: unknown field {', '.join(map(repr, unknown))}")
    if missing:
        raise RegistryError(f"{where}: missing field {', '.join(map(repr, missing))}")


def _text(where, value, name):
    if not isinstance(value, str) or not value.strip():
        raise RegistryError(f"{where}: {name} must be non-empty text")


def _number(where, value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not isfinite(value):
        raise RegistryError(f"{where}: {name} must be a finite number")
    return float(value)


def _files(where, files, seen):
    if not isinstance(files, list) or not files:
        raise RegistryError(f"{where}: files must be a non-empty list")
    for index, item in enumerate(files):
        place = f"{where}: files[{index}]"
        if isinstance(item, dict) and "code" in item:
            _fields(place, item, ("code", "role"))
            module, _, name = str(item["code"]).partition(":")
            if not module.startswith("aerostudio.") or not name.isidentifier():
                raise RegistryError(f"{place}: code must be 'aerostudio.module:NAME'")
            location = item["code"]
        else:
            _fields(place, item, ("path", "sha256", "role"))
            location = item["path"]
            if (
                not isinstance(location, str)
                or not location
                or location.startswith("/")
                or "\\" in location
                or ".." in location.split("/")
            ):
                raise RegistryError(f"{place}: path must be a repository path with forward slashes")
            if not isinstance(item["sha256"], str) or not SHA256.fullmatch(item["sha256"]):
                raise RegistryError(f"{place}: sha256 must be 64 lowercase hexadecimal digits")
        if item["role"] not in ROLES:
            raise RegistryError(f"{place}: role must be one of {', '.join(ROLES)}")
        if location in seen:
            raise RegistryError(f"{place}: {location} is registered twice")
        seen.add(location)


def _check(place, check):
    _fields(place, check, CHECK_FIELDS)
    _text(place, check["condition"], "condition")
    method = METHODS.get(check["function"])
    if method is None:
        raise RegistryError(f"{place}: unknown function {check['function']!r}")
    if not isinstance(check["inputs"], dict) or set(check["inputs"]) != set(method.inputs):
        raise RegistryError(f"{place}: inputs must be {', '.join(method.inputs)}")
    if check["statistic"] not in method.statistics:
        raise RegistryError(
            f"{place}: {check['function']} gives no statistic {check['statistic']!r}"
        )
    _text(place, check["unit"], "unit")
    error = _number(place, check["error"], "error")
    precision = _number(place, check["precision"], "precision")
    if precision <= 0 or abs(round(error / precision) * precision - error) > precision * 1e-6:
        raise RegistryError(f"{place}: error must be rounded to its precision")


def validate(data) -> tuple[dict, ...]:
    """Check a loaded registry and return its entries; a RegistryError names the entry and the field."""
    _fields("registry", data, ("format", "datasets"))
    if data["format"] != FORMAT:
        raise RegistryError(f"registry: format must be {FORMAT!r}")
    if not isinstance(data["datasets"], list) or not data["datasets"]:
        raise RegistryError("registry: datasets must be a non-empty list")
    labels = {workspace.label for workspace in WORKSPACES}
    ids, locations = set(), set()
    for index, entry in enumerate(data["datasets"]):
        named = isinstance(entry, dict) and isinstance(entry.get("id"), str) and entry["id"]
        where = entry["id"] if named else f"datasets[{index}]"
        no_check = isinstance(entry, dict) and "withheld" in entry and entry["withheld"] is None
        _fields(where, entry, ENTRY_FIELDS + (("withheld_reason",) if no_check else ()))
        if not named or not ENTRY_ID.fullmatch(entry["id"]) or entry["id"] in ids:
            raise RegistryError(f"{where}: id must be unique lowercase words joined by hyphens")
        ids.add(entry["id"])
        for name in ("title", "subject", "range") + (("withheld_reason",) if no_check else ()):
            _text(where, entry[name], name)
        if entry["evidence"] not in EVIDENCE:
            raise RegistryError(f"{where}: evidence must be one of {', '.join(EVIDENCE)}")
        _files(where, entry["files"], locations)
        _fields(f"{where}: source", entry["source"], ("urls", "citation"))
        urls = entry["source"]["urls"]
        if not isinstance(urls, list) or not all(
            isinstance(url, str) and url.startswith("https://") for url in urls
        ):
            raise RegistryError(f"{where}: source urls must be a list of https URLs")
        _text(where, entry["source"]["citation"], "source citation")
        _fields(f"{where}: terms", entry["terms"], ("summary", "notice"))
        _text(where, entry["terms"]["summary"], "terms summary")
        notice = entry["terms"]["notice"]
        if (
            not isinstance(notice, str)
            or not notice.startswith(NOTICES + "#")
            or notice == NOTICES + "#"
        ):
            raise RegistryError(f"{where}: terms notice must link a section of {NOTICES}")
        if not isinstance(entry["quantities"], list) or not entry["quantities"]:
            raise RegistryError(f"{where}: quantities must be a non-empty list")
        for position, quantity in enumerate(entry["quantities"]):
            _fields(f"{where}: quantities[{position}]", quantity, ("name", "unit"))
            _text(where, quantity["name"], "quantity name")
            _text(where, quantity["unit"], "quantity unit")
        if not isinstance(entry["workspaces"], list):
            raise RegistryError(f"{where}: workspaces must be a list of workspace labels")
        for label in entry["workspaces"]:
            if label not in labels:
                raise RegistryError(f"{where}: unknown workspace label {label!r}")
        if not no_check:
            if not isinstance(entry["withheld"], list) or not entry["withheld"]:
                raise RegistryError(
                    f"{where}: withheld must be a non-empty list, or null with a withheld_reason"
                )
            for position, check in enumerate(entry["withheld"]):
                _check(f"{where}: withheld[{position}]", check)
    return tuple(data["datasets"])


def registry(path: Path = REGISTRY) -> tuple[dict, ...]:
    """Load and validate the registry; refuse unknown or missing fields, naming the entry."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RegistryError(f"registry: cannot read {path}: {error}") from error
    return validate(data)


def entry(entry_id: str, entries=None) -> dict:
    for item in registry() if entries is None else entries:
        if item["id"] == entry_id:
            return item
    raise KeyError(entry_id)


def _resolve(code):
    module, _, name = code.partition(":")
    return getattr(importlib.import_module(module), name)


def verify(entries=None, root: Path | None = None) -> list[Mismatch]:
    """Hash every registered file and resolve every code location; return the mismatches.

    A checkout that turned the committed LF line endings into CRLF still matches; tests/test_licence.py
    checks the UIUC files byte for byte.
    """
    mismatches = []
    for item in registry() if entries is None else entries:
        for file in item["files"]:
            if "code" in file:
                try:
                    _resolve(file["code"])
                except (ImportError, AttributeError):
                    mismatches.append(Mismatch(item["id"], file["code"], "defined", "missing"))
                continue
            try:
                path = resources.path(file["path"]) if root is None else Path(root) / file["path"]
                raw = path.read_bytes()
            except OSError as error:
                # Only the test fixtures and this source-only run are intentionally left out.
                omitted = (
                    root is None
                    and isinstance(error, resources.NotInstalled)
                    and (file["path"].startswith("tests/data/") or file["path"] == APC_VALIDATION)
                )
                mismatches.append(
                    Mismatch(
                        item["id"],
                        file["path"],
                        file["sha256"],
                        "not installed" if omitted else "missing",
                    )
                )
                continue
            found = hashlib.sha256(raw).hexdigest()
            if file["sha256"] not in (
                found,
                hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
            ):
                mismatches.append(Mismatch(item["id"], file["path"], file["sha256"], found))
    return mismatches


def unregistered(entries=None, root: Path | None = None) -> list[str]:
    """Files under aerostudio/data and tests/data that no entry registers, apart from INDEXES."""
    registered = {
        file["path"]
        for item in (registry() if entries is None else entries)
        for file in item["files"]
        if "path" in file
    }
    registered.update(INDEXES)
    found = []
    for folder in DATA_FOLDERS:
        if root is None:
            try:
                directory = resources.path(folder)
            except OSError:
                continue
        else:
            directory = Path(root) / folder
        for path in sorted(directory.rglob("*")):
            relative = f"{folder}/{path.relative_to(directory).as_posix()}"
            if path.is_file() and "__pycache__" not in path.parts and relative not in registered:
                found.append(relative)
    return found


def withheld_error(entry_id: str, entries=None) -> tuple[float, ...] | None:
    """Recompute an entry's withheld-condition errors, in order, with the code each check names.

    None when the entry has no withheld condition (its withheld_reason says why).
    """
    item = entry(entry_id, entries)
    if item["withheld"] is None:
        return None
    values = []
    for check in item["withheld"]:
        module, _, name = check["function"].rpartition(".")
        function = getattr(importlib.import_module(module), name)
        values.append(
            float(METHODS[check["function"]].compute(function, check["inputs"])[check["statistic"]])
        )
    return tuple(values)


def workspaces_without_measured_comparison(entries=None) -> tuple[str, ...]:
    """Workspace labels that no measured dataset with a withheld condition covers, in WORKSPACES order."""
    covered = {
        label
        for item in (registry() if entries is None else entries)
        if item["evidence"] == "measured" and item["withheld"]
        for label in item["workspaces"]
    }
    return tuple(
        workspace.label
        for workspace in WORKSPACES
        if workspace.key != START_WORKSPACE and workspace.label not in covered
    )


def anchor(heading: str) -> str:
    """The GitHub anchor of a Markdown heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def _decimals(precision):
    return max(0, round(-log10(precision)))


def _error_text(check):
    text = f"{check['error']:+.{_decimals(check['precision'])}f}".replace("-", "−")
    return f"{text} {check['unit']}"


def markdown_table(entries=None) -> str:
    """The tables of docs/datasets.md, rendered from the registry; links are relative to docs/."""
    entries = registry() if entries is None else entries
    lines = [
        "| Dataset | Evidence | Files and SHA-256 | Terms | Workspaces | Range it supports |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for item in entries:
        files = "<br>".join(
            f"`{file['path']}` `{file['sha256'][:12]}…`"
            if "path" in file
            else f"`{file['code']}` (in code)"
            for file in item["files"]
        )
        terms = f"[{item['terms']['summary']}]({item['terms']['notice'].removeprefix('docs/')})"
        lines.append(
            f"| `{item['id']}`: {item['title']} | {item['evidence']} | {files} | {terms} | "
            f"{', '.join(item['workspaces']) or 'none'} | {item['range']} |"
        )
    lines += [
        "",
        "| Dataset | Withheld condition | Computed by | Statistic | Error |",
        "| --- | --- | --- | --- | ---: |",
    ]
    for item in entries:
        if item["withheld"] is None:
            lines.append(f"| `{item['id']}` | None: {item['withheld_reason']} | | | |")
        for check in item["withheld"] or ():
            inputs = ", ".join(f"{name} {value}" for name, value in check["inputs"].items())
            detail = f"; {inputs}" if inputs else ""
            lines.append(
                f"| `{item['id']}` | {check['condition']} | `{check['function']}`{detail} | "
                f"{STATISTICS[check['statistic']]} | {_error_text(check)} |"
            )
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m aerostudio.datasets",
        description="Check every bundled dataset's hashes and recompute its withheld-condition errors.",
    )
    parser.add_argument(
        "--markdown", action="store_true", help="print the tables of docs/datasets.md"
    )
    args = parser.parse_args(argv)
    try:
        entries = registry()
    except RegistryError as error:
        print(f"Registry error: {error}")
        return 1
    if args.markdown:
        print(markdown_table(entries))
        return 0
    mismatches = verify(entries)
    failures = sum(mismatch.found != "not installed" for mismatch in mismatches)
    print(f"{'Dataset':<26}{'Evidence':<14}{'Files':>5}  Hashes")
    for item in entries:
        own = [mismatch for mismatch in mismatches if mismatch.entry == item["id"]]
        status = (
            "ok"
            if not own
            else "not installed"
            if all(m.found == "not installed" for m in own)
            else "MISMATCH"
        )
        print(f"{item['id']:<26}{item['evidence']:<14}{len(item['files']):>5}  {status}")
        for mismatch in own:
            print(f"    {mismatch.location}: expected {mismatch.expected}, found {mismatch.found}")
        if item["withheld"] is None:
            print(f"    No withheld condition: {item['withheld_reason']}")
            continue
        if status == "not installed":
            print("    Withheld errors require a source checkout.")
            continue
        if own:
            print("    Withheld errors not recomputed: registered input is missing or mismatched.")
            continue
        try:
            values = withheld_error(item["id"], entries)
        except (ValueError, ArithmeticError, LookupError, TypeError, OSError) as error:
            print(f"    Withheld errors could not be recomputed: {error}")
            failures += 1
            continue
        for check, value in zip(item["withheld"], values):
            agrees = abs(value - check["error"]) <= check["precision"] / 2 + 1e-9
            failures += not agrees
            digits = _decimals(check["precision"]) + 2
            print(
                f"    {check['statistic']}: stored {check['error']} {check['unit']}, recomputed {value:.{digits}f} "
                f"{'ok' if agrees else 'MISMATCH'} ({check['condition']})"
            )
    for path in unregistered(entries):
        print(f"Unregistered file: {path}")
        failures += 1
    return 1 if failures else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(
            errors="replace"
        )  # condition texts use α and °; keep a narrow console working
    sys.exit(main())
