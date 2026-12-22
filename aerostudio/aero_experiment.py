"""Versioned, self-contained Aerodynamics experiments (roadmap 7.1, 7.2 and 7.4).

A checksum catches accidental edits. It is not a signature or proof of when a prediction was made.
The independent flight test has a separate fingerprint that is unchanged when evidence is added.
"""

import hashlib
import json
from dataclasses import asdict
from math import inf, isclose, isfinite
from pathlib import Path

from . import __version__, aero_codec, endurance, flight_power, flight_validation, measured_flights
from . import design_sweep, drive_limits, measured_import
from .atomic_file import atomic_write

V1 = "aerostudio.aerodynamics.v1"
FORMAT = "aerostudio.aerodynamics.v2"
MAX_BYTES = 64 * 1024 * 1024
MAX_DEPTH = 64  # lists and objects; an experiment that Studio saves nests 7 deep
BAD_NUMBER = "A number in the experiment is not finite or is too large."


def _bytes(value):
    try:
        text = json.dumps(
            value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")
        )
    except ValueError:  # NaN, an infinity such as 1e999, or more digits than Python converts
        raise ValueError(BAD_NUMBER) from None
    return text.encode("utf-8")


def fingerprint(value):
    return hashlib.sha256(_bytes(value)).hexdigest()


def fields(data, keys):
    if not isinstance(data, dict) or set(data) != set(keys.split()):
        raise ValueError(f"Unexpected fields in the experiment. Expected {keys}.")
    return data


def _unique(pairs):
    items = dict(pairs)
    if len(items) != len(pairs):
        raise ValueError("A field occurs twice in the experiment.")
    return items


def _invalid_number(value):
    raise ValueError(BAD_NUMBER)


def _integer(text):
    return int(text) if isfinite(float(text)) else _invalid_number(text)


def _size(n):
    if n > MAX_BYTES:
        raise ValueError("This experiment exceeds the 64 MiB limit.")


def dumps(data):
    body = {"format": FORMAT, "studio": __version__, "data": data}
    raw = _bytes({**body, "sha256": fingerprint(body)}) + b"\n"
    _size(len(raw))
    return raw


def save(path, data):
    raw = dumps(data)
    with atomic_write(path) as output:
        output.write(raw)


def load(path):
    """Check the envelope and return its original data without altering either schema."""
    return read_for_replay(path)[0]


def read_for_replay(path):
    """Return the version too, so a v2 file can never opt out of verifying its extra results."""
    return read_file(path, check_envelope)


def read_file(path, check):
    """What check() makes of the JSON in an experiment file. Anything wrong with the file is a ValueError that says
    what it is. The grader reads a submission with its own check (grader._read_experiment())."""
    with Path(path).open("rb") as source:  # read(MAX_BYTES + 1) would allocate 64 MiB for any file
        raw = measured_import.read_limited(source, MAX_BYTES)
    _size(len(raw))
    try:
        body = json.loads(
            raw.decode("utf-8-sig"),
            object_pairs_hook=_unique,
            parse_constant=_invalid_number,
            parse_int=_integer,
        )
        return check(body)
    except UnicodeError as error:
        # A file cut between the bytes of one character is incomplete, not wrongly encoded.
        if getattr(error, "reason", "") != "unexpected end of data":
            raise ValueError("The file is not valid UTF-8 experiment JSON.") from error
    except (RecursionError, OverflowError, json.JSONDecodeError):
        pass
    raise ValueError("The file is incomplete or is not valid experiment JSON.")


def _check_nesting(body):
    """Refuse lists and objects nested more than MAX_DEPTH deep, without recursing. json.loads() reads a list nested
    1,000 deep, and the checks and comparisons that follow recurse in Python, so Open experiment… showed "maximum
    recursion depth exceeded" for one of a few hundred (review finding R8-06)."""
    pending = [iter((body,))]  # one iterator per open list or object, at most MAX_DEPTH + 1
    while pending:
        for value in pending[-1]:
            if isinstance(value, (dict, list)):
                if len(pending) > MAX_DEPTH:
                    raise ValueError(
                        f"The experiment nests lists or objects more than {MAX_DEPTH} deep, which no saved "
                        "experiment does."
                    )
                pending.append(iter(value.values() if isinstance(value, dict) else value))
                break
        else:
            pending.pop()


def check_envelope(body):
    _check_nesting(body)  # first, as the checksum's json.dumps() recurses too
    fields(body, "format studio data sha256")
    if body["format"] not in (V1, FORMAT) or not isinstance(body["studio"], str):
        raise ValueError("This file is not a supported Aerodynamics experiment version.")
    body = body.copy()
    checksum = body.pop("sha256")
    if fingerprint(body) != checksum:
        raise ValueError("The experiment checksum does not match. The file may have changed.")
    data = fields(body["data"], "controls flight validation results")
    if body["format"] == FORMAT:
        for key in EXTENSIONS:
            if (isinstance(data["controls"], dict) and key in data["controls"]) != (
                isinstance(data["results"], dict) and key in data["results"]
            ):
                raise ValueError(f"{key} must have both inputs and results.")
    return data, body["format"]


# Optional v2 records. Old experiments omit both halves and retain the same JSON.
EXTENSIONS = ("endurance_band", "design_search")


def core_fields(data):
    if not isinstance(data, dict):
        raise ValueError("Expected experiment data as an object.")
    return {key: value for key, value in data.items() if key not in EXTENSIONS}


def replay_band(case, speed, drive, options, saved, *, cancelled=None):
    """Derive the band from the aircraft and settings, never from saved percentiles."""
    from . import endurance_uncertainty as eu

    fields(options, "version draws seed spread")
    if type(options["version"]) is not int or options["version"] not in eu.SUPPORTED_VERSIONS:
        raise ValueError("Unsupported endurance band version.")
    fresh = eu.run(
        case,
        speed,
        version=options["version"],
        draws=options["draws"],
        seed=options["seed"],
        spread=options["spread"],
        limits=drive,
        cancelled=cancelled,
    )
    verify(saved, fresh.to_dict())
    return fresh


def search_spec(controls):
    """Search and sweep share one set of aircraft, mass, speed and limit controls."""
    from . import design_search

    raw = controls["design_search"]
    try:
        spec = design_search.SearchSpec.from_dict(raw)
        verify({"version": 1, **raw}, spec.to_dict())
        sweep = controls["design_sweep"]
        objective = sweep["objective"]
        if objective == "auto":
            objective = "range" if sweep["airspeed"] == "range" else "endurance"
        verify(
            [
                spec.objective,
                spec.airspeed,
                spec.speed_m_s,
                spec.cell_mass_kg,
                spec.wing_mass_kg_per_m2,
                asdict(spec.limits),
                asdict(spec.drive),
            ],
            [
                objective,
                sweep["airspeed"],
                controls["chain_speed_m_s"],
                sweep["cell_mass_kg"],
                sweep["wing_mass_kg_per_m2"],
                sweep["limits"],
                controls["drive_limits"],
            ],
        )
    except (AttributeError, KeyError, TypeError, IndexError, ArithmeticError, ValueError) as error:
        raise ValueError(
            f"Invalid design search or inconsistent sweep settings. {error}"
        ) from error
    return spec


def upgrade_controls(data):
    """The first schema had four views, the airspeed objective and no optional limits."""
    fields(
        data,
        "case wing overlay channel inspector chain_speed_m_s wing_parasite_m2 "
        "unlocked_diameter_m assumed_motor design_sweep",
    )
    old = fields(
        data["design_sweep"],
        "inputs values airspeed cell_mass_kg wing_mass_kg_per_m2 view recalculate",
    )
    if type(old["view"]) is not int or not 0 <= old["view"] < 4:
        raise ValueError("Invalid view in the earlier design sweep.")
    return {
        **data,
        "drive_limits": asdict(drive_limits.DriveLimits()),
        "design_sweep": {**old, "objective": "auto", "limits": asdict(design_sweep.Limits())},
    }


def _matches(a, b):
    if type(a) is dict:
        return type(b) is dict and a.keys() == b.keys() and all(_matches(a[k], b[k]) for k in a)
    if type(a) in (tuple, list):
        return (
            type(b) in (tuple, list)
            and len(a) == len(b)
            and all(_matches(x, y) for x, y in zip(a, b))
        )
    if type(a) in (int, float) and type(b) in (int, float):
        return isclose(a, b, abs_tol=1e-9, rel_tol=1e-9)
    return type(a) is type(b) and a == b


def verify(saved, current):
    # A saved refusal may hold a sentence that Studio has since corrected (endurance.RETIRED_WORDING).
    if not _matches(endurance.current_wording(saved), current):
        raise ValueError(
            "The current model cannot reproduce the saved experiment. Check the Studio version and data sources."
        )


def with_corrections(saved, key, check):
    """The saved results for verify() to judge, and a note. When Studio has corrected the bundled aircraft of flight
    key since, and the earlier input gives the saved comparison, that comparison becomes the fresh one, check."""
    if check is None or key not in measured_flights.CORRECTED or not isinstance(saved, dict):
        return saved, ""

    def comparison(check):
        return outcomes(None, None, None, None, check)["comparison"]

    earlier = flight_power.check(
        check.log,
        measured_flights.before_correction(key),
        check.settings,
        max_points=flight_power.MOST_POINTS,
    )
    if not _matches(saved.get("comparison"), comparison(earlier)):
        return saved, ""
    return {**saved, "comparison": comparison(check)}, measured_flights.CORRECTED[key][1]


def flight_source(log, aircraft=""):
    """Keep the one-second signals or table actually used. Bundled flights are pinned to their source."""
    if log is None:
        return None
    return {
        "aircraft": aircraft,
        "sha256": log.source_sha256,
        "log": None if aircraft else aero_codec.encode(log),
    }


def read_source(data):
    fields(data, "aircraft sha256 log")
    key = data["aircraft"]
    if not isinstance(key, str) or (key and key not in measured_flights.BUILDERS):
        raise ValueError("Unknown aircraft in the experiment.")
    if key:
        if data["log"] is not None:
            raise ValueError("A bundled flight cannot replace its own data.")
        log = measured_flights.flight(key).log
    else:
        raw = data["log"]
        if not isinstance(raw, dict):
            raise ValueError("The experiment is missing its flight data.")
        cls = flight_power.FlightLog if raw.get("type") == "FlightLog" else flight_power.PointTable
        log = aero_codec.decode(raw, cls)
    if log.source_sha256 != data["sha256"]:
        raise ValueError("The flight source has changed since this experiment was saved.")
    return log, key


def level_power(case, settings):
    """Reference curve at the frozen altitude and zero climb, before flight voltage is known.

    As for a table without battery voltage, no voltage limit is imposed. The scored flights
    use each observed condition and its own voltage when available.
    """
    points = []
    for speed in endurance.SWEEP_SPEEDS_M_S:
        try:
            power = flight_power.battery_power_w(
                case,
                speed,
                case.wing.altitude_m,
                0.0,
                inf,
                case.parasite_drag_area_m2,
                settings.avionics_power_w,
            )
        except endurance.Refused:
            continue
        points.append({"airspeed_m_s": speed, "power_w": float(power)})
    return points


def prediction(record):
    return {
        "aircraft": record.aircraft,
        "case": aero_codec.encode(record.case),
        "settings": aero_codec.encode(record.settings),
        "check_version": flight_power.CHECK_VERSION,
        "level_power": level_power(record.case, record.settings),
    }


def prediction_id(frozen):
    """Fingerprint model inputs only. The reference powers are checked with a numerical tolerance."""
    return fingerprint({k: v for k, v in frozen.items() if k != "level_power"})


def _evidence(check, bundled):
    if check is None:
        return None
    key = ""
    if bundled:
        key = next(
            (
                f.key
                for f in measured_flights.flights()
                if f.log.source_sha256 == check.log.source_sha256
            ),
            "",
        )
        if not key:
            raise ValueError("The bundled flight source cannot be identified.")
    return flight_source(check.log, key)


def validation_data(record):
    if record is None:
        return None
    frozen = prediction(record)
    return {
        "prediction": frozen,
        "prediction_sha256": prediction_id(frozen),
        "first": _evidence(record.first, record.aircraft),
        "second": _evidence(record.baseline, record.aircraft),
        "scores": flight_validation.results(record),
    }


def restore_validation(data):
    if data is None:
        return None
    fields(data, "prediction prediction_sha256 first second scores")
    frozen = fields(data["prediction"], "aircraft case settings check_version level_power")
    if (
        prediction_id(frozen) != data["prediction_sha256"]
        or frozen["check_version"] != flight_power.CHECK_VERSION
    ):
        raise ValueError("The frozen prediction or its model version has changed.")
    if not isinstance(frozen["aircraft"], str):
        raise ValueError("Invalid prediction aircraft.")
    case = aero_codec.decode(frozen["case"], endurance.EnduranceCase)
    settings = aero_codec.decode(frozen["settings"], flight_power.Settings)
    record = flight_validation.freeze(case, settings, frozen["aircraft"])
    verify(frozen["level_power"], level_power(case, settings))
    if data["first"] is not None:
        record = flight_validation.calibrate(record, *read_source(data["first"]))
    if data["second"] is not None:
        record = flight_validation.test_flight(record, *read_source(data["second"]), replay=True)
    verify(data["scores"], flight_validation.results(record))
    return record


def performance(chain):
    if chain is None:
        return None
    return {
        "speed_m_s": chain.speed_m_s,
        "pack_power_w": chain.value("Pack power"),
        "endurance_min": chain.endurance_min,
        "range_km": chain.range_km,
        "peak_bay_temperature_c": chain.peak_bay_temperature_c,
    }


def _drive_values(check):
    if check is None:
        return None
    return {
        "motor_a": check.motor_a,
        "controller_a": check.controller_a,
        "motor_c": check.motor_c,
        "controller_c": check.controller_c,
        "motor_loss_w": check.motor_loss_w,
        "controller_loss_w": check.controller_loss_w,
        "within_limits": not check.violations,
    }


def optimisation(case, limits, chain, sweep, grid):
    """Pin calculated values and the selected design without binding replay to UI wording."""

    def at(point):
        return None if point is None else _drive_values(drive_limits.evaluate(case, point, limits))

    return {
        "operating_point": at(chain),
        "airspeeds": None if sweep is None else [at(p.chain) for p in sweep.points],
        "best_values": None if grid is None or grid.best is None else list(grid.best.values),
        "designs": None
        if grid is None
        else [
            {
                "mass_kg": d.mass_kg,
                "drive": _drive_values(d.drive_check),
                "feasible": d.feasible,
                "feasible_speeds": d.feasible_speeds,
            }
            for d in grid.designs
        ],
    }


def outcomes(wing, chain, sweep, grid, check):
    """Quantities to recompute before replacing a workspace. Missing points stay missing."""
    return {
        "wing": None
        if wing is None
        else {
            "lift_n": wing.lift_n,
            "profile_drag_n": wing.profile_drag_n,
            "induced_drag_n": wing.induced_drag_n,
        },
        "chain": performance(chain),
        "sweep": None if sweep is None else [performance(p.chain) for p in sweep.points],
        "designs": None if grid is None else [performance(d.chain) for d in grid.designs],
        "comparison": None
        if check is None
        else {
            "bias_w": check.bias_w,
            "rmse_w": check.rmse_w,
            "fitted_drag_area_m2": check.fitted_drag_area_m2,
            "withheld_rmse_w": check.withheld_rmse_w,
            "points": [
                {
                    "speed_m_s": p.airspeed_m_s,
                    "measured_w": p.measured_power_w,
                    "predicted_w": p.predicted_power_w,
                    "withheld_w": p.withheld_power_w,
                }
                for p in check.points
            ],
        },
    }
