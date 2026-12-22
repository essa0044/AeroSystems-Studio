"""Run one operation from an inline, checksummed Aerodynamics experiment without Qt.

Each operation compares only its own saved results. The supplied data never
select a path. Bundled log identifiers are resolved by aero_experiment.read_source.
"""

from dataclasses import asdict, replace

from . import __version__, aero_codec, aero_lab, design_sweep, drive_limits, endurance, flight_power
from . import aero_experiment as ex
from . import flight_validation, measured_flights


UNITS = {
    "m/s": (
        "speed_m_s airspeed_m_s best_endurance_speed_m_s best_range_speed_m_s climb_m_s "
        "airspeed_band_m_s climb_limit_m_s lowest_airspeed_m_s"
    ),
    "s": "window_s",
    "deg": "roll_limit_deg",
    "rpm": "speed_rpm",
    "m": "altitude_m",
    "m²": "drag_area_m2 fitted_drag_area_m2 withheld_drag_area_m2",
    "min": "endurance_min",
    "km": "range_km min_range_km",
    "kg": "mass_kg max_mass_kg cell_mass_kg",
    "kg/m²": "wing_mass_kg_per_m2",
    "°C": "peak_bay_temperature_c max_bay_c motor_c motor_temperature_c controller_c max_motor_c max_controller_c",
    "K/W": "motor_k_per_w controller_k_per_w",
    "A": "peak_pack_current_a max_pack_a motor_a controller_a max_motor_a max_controller_a",
    "V": "voltage_v",
    "W": (
        "pack_power_w motor_loss_w controller_loss_w bias_w rmse_w fitted_rmse_w withheld_rmse_w "
        "measured_power_w predicted_power_w error_w fitted_power_w fitted_error_w withheld_power_w "
        "withheld_error_w avionics_power_w speed_power_w speed_bias_w speed_rmse_w"
    ),
    "%": "bias_pct error_pct",
}


def _bounded(value, low, high, name):
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low:g} and {high:g}.")


def _limits(kind, data, bounds):
    ex.fields(data, " ".join(bounds))
    for name, value in data.items():
        if value is not None:
            _bounded(value, *bounds[name], name)
    return kind(**data)


def _inputs(controls):
    optional_geometry = isinstance(controls, dict) and "vsp_geometry" in controls
    ex.fields(
        controls,
        "case wing overlay channel inspector chain_speed_m_s wing_parasite_m2 "
        "unlocked_diameter_m assumed_motor drive_limits design_sweep"
        + (" vsp_geometry" if optional_geometry else ""),
    )
    if optional_geometry:
        from . import vsp_geometry

        vsp_geometry.decode(controls["vsp_geometry"])
    case = aero_codec.decode(controls["case"], endurance.EnduranceCase)
    wing = aero_codec.decode(controls["wing"], aero_lab.WingCase)
    default = aero_lab.WingCase()
    if case.wing != replace(
        wing,
        speed_m_s=default.speed_m_s,
        effective_alpha_deg=default.effective_alpha_deg,
        balance_lift=False,
    ):
        raise ValueError("The wing study and endurance chain disagree on the wing.")
    if isinstance(case.propeller, endurance.ApcPropeller) and (
        case.propeller != endurance.apc_reference_propeller()
        or case.propeller_diameter_m != case.propeller.diameter_m
    ):
        raise ValueError("The saved APC propeller differs from the bundled measurements.")
    if isinstance(case.propeller, endurance.GenericPropeller) and (
        case.motor_fit is None or case.propeller != case.motor_fit.propeller()
    ):
        raise ValueError("The scaled propeller disagrees with the thrust-stand fit.")
    speed = controls["chain_speed_m_s"]
    _bounded(speed, 1, 60, "Chain speed (m/s)")
    drive = _limits(
        drive_limits.DriveLimits,
        controls["drive_limits"],
        {
            "motor_k_per_w": (0.01, 100),
            "controller_k_per_w": (0.01, 100),
            "max_motor_c": (-100, 500),
            "max_controller_c": (-100, 500),
            "max_motor_a": (0, 1000),
            "max_controller_a": (0, 1000),
        },
    )
    return case, speed, drive


def _verify(saved, results, keys, optimisation=None, extra=()):
    """Check only the named outcomes, with the desktop's tolerance and missing-value rules."""
    verified = []
    for key in keys:
        ex.verify(saved[key], results[key])
        verified.append(key)
    if "optimisation" in saved:
        for key in extra:
            ex.verify(saved["optimisation"][key], optimisation[key])
            verified.append(f"optimisation.{key}")
    return verified


def _drive(check):
    if check is None:
        return None
    return {**asdict(check), "violations": list(check.violations)}


def _endurance(case, speed, drive, saved):
    sweep = chain = None
    refusal = ""
    try:
        sweep = endurance.sweep(case)
        chain = endurance.chain(case, speed)
    except ValueError as exc:
        refusal = str(exc)
    verified = _verify(
        saved,
        ex.outcomes(None, chain, sweep, None, None),
        ("chain", "sweep"),
        ex.optimisation(case, drive, chain, sweep, None),
        ("operating_point", "airspeeds"),
    )

    def point(c, speed_m_s, reason):
        check = drive_limits.evaluate(case, c, drive) if c else None
        return {
            "speed_m_s": speed_m_s,
            "summary": ex.performance(c),
            "drive": _drive(check),
            "peak_pack_current_a": check.controller_a * case.motors if check else None,
            "warnings": list(c.warnings) if c else [],
            "refusal": reason,
        }

    return {
        "status": "evaluated" if chain else "refused",
        "verified": verified,
        **point(chain, speed, refusal),
        "steps": [asdict(step) for step in chain.steps] if chain else [],
        "drive_limits": asdict(drive),
        "sweep": [point(p.chain, p.speed_m_s, p.refusal) for p in sweep.points] if sweep else [],
        "best_endurance_speed_m_s": sweep.best_endurance_speed_m_s if sweep else None,
        "best_range_speed_m_s": sweep.best_range_speed_m_s if sweep else None,
    }


def _comparison(case, data, saved):
    flight = ex.fields(data["flight"], "own own_settings selected settings")
    own_settings = aero_codec.decode(flight["own_settings"], flight_power.Settings)
    settings = aero_codec.decode(flight["settings"], flight_power.Settings)
    log, key = None, ""
    if flight["own"] is not None:
        log, own_key = ex.read_source(flight["own"])
        if own_key:
            raise ValueError("Expected an embedded log for the user's own flight.")
    if flight["selected"] is not None:
        log, key = ex.read_source(flight["selected"])
        if not key:
            raise ValueError("Expected a bundled flight identifier.")
        case = measured_flights.flight(key).case
    elif own_settings != settings:
        raise ValueError("The two settings for the same flight disagree.")

    check = None
    refusal = ""
    if log is not None:
        try:
            check = flight_power.check(log, case, settings, max_points=flight_power.MOST_POINTS)
        except ValueError as exc:
            refusal = str(exc)
    saved, corrected = ex.with_corrections(saved, key, check)
    verified = _verify(saved, ex.outcomes(None, None, None, None, check), ("comparison",))
    comparison = flight_validation.check_result(check)
    if comparison:
        comparison.update(
            source_name=log.source_name,
            fit_refusal=check.fit_refusal,
            speed_count=check.speed_count,
            speed_bias_w=check.speed_bias_w,
            speed_rmse_w=check.speed_rmse_w,
        )
        for row, point in zip(comparison["points"], check.points, strict=True):
            row.update(
                speed_rpm=point.speed_rpm,
                speed_power_w=point.speed_power_w,
                speed_refusal=point.speed_refusal,
            )
    warnings = list(check.warnings if check else log.warnings if log else ())
    if corrected:
        warnings.append(corrected)
    record = ex.restore_validation(data["validation"])
    if record:
        verified.append("validation")
        if note := flight_validation.copy_note(record):
            warnings.append(note)
    return {
        "status": "no_log" if log is None else "refused" if check is None else "evaluated",
        "aircraft": key,
        "check_version": flight_power.CHECK_VERSION,
        "settings": asdict(settings),
        "refusal": refusal,
        "warnings": warnings,
        "comparison": comparison,
        "verified": verified,
        "prediction_sha256": data["validation"]["prediction_sha256"] if record else None,
        "validation": flight_validation.results(record) if record else None,
        "measurement_notes": flight_validation.measurement_notes(record) if record else [],
    }


def _sweep_inputs(options):
    ex.fields(
        options,
        "inputs values airspeed cell_mass_kg wing_mass_kg_per_m2 view recalculate objective limits",
    )
    names, values = options["inputs"], options["values"]
    objective, airspeed = options["objective"], options["airspeed"]
    if (
        type(names) is not list
        or len(names) != 2
        or not all(type(name) is str and name in design_sweep.INPUTS for name in names)
        or names[0] == names[1]
        or type(values) is not list
        or len(values) != 2
        or not all(type(v) is str and len(v.encode("utf-16-le")) <= 400 for v in values)
        or type(options["recalculate"]) is not bool
        or type(objective) is not str
        or objective not in design_sweep.OBJECTIVES
        or type(airspeed) is not str
        or airspeed not in design_sweep.AIRSPEEDS
        or objective not in ("auto", "mass")
        and airspeed not in ("chain", "range" if objective == "range" else "endurance")
    ):
        raise ValueError("Invalid design sweep inputs or speed choice.")
    _bounded(options["cell_mass_kg"], 0, 1, "Cell mass (kg)")
    _bounded(options["wing_mass_kg_per_m2"], 0, 50, "Wing mass (kg/m²)")
    limits = _limits(
        design_sweep.Limits,
        options["limits"],
        {
            "max_mass_kg": (0, 100),
            "min_range_km": (0, 100000),
            "max_bay_c": (-100, 500),
            "max_pack_a": (0, 10000),
        },
    )
    return names, values, objective, airspeed, limits


def _sweep(case, speed, drive, options, saved):
    names, values, objective, airspeed, limits = _sweep_inputs(options)
    draft = not options["recalculate"]
    if draft:
        _verify(
            saved,
            ex.outcomes(None, None, None, None, None),
            ("designs",),
            ex.optimisation(case, drive, None, None, None),
            ("best_values", "designs"),
        )
    try:
        first, second = [design_sweep.parse_values(name, text) for name, text in zip(names, values)]
        design_sweep.check_inputs(case, *names)
    except ValueError as exc:
        if not draft:
            raise
        return {
            "status": "draft",
            "refusal": str(exc),
            "verified": [],
            "fresh_run": False,
            "designs": [],
        }

    grid = design_sweep.sweep(
        case,
        names[0],
        first,
        names[1],
        second,
        cell_mass_kg=options["cell_mass_kg"],
        wing_mass_kg_per_m2=options["wing_mass_kg_per_m2"],
        airspeed=airspeed,
        speed_m_s=speed,
        limits=limits,
        drive=drive,
        objective=objective,
    )
    verified = (
        []
        if draft
        else _verify(
            saved,
            ex.outcomes(None, None, None, grid, None),
            ("designs",),
            ex.optimisation(case, drive, None, None, grid),
            ("best_values", "designs"),
        )
    )
    best = grid.best
    return {
        "status": "evaluated" if best else "no_feasible_design",
        "verified": verified,
        "fresh_run": draft,
        "objective": grid.objective,
        "speed_policy": grid.speed_policy,
        "limits": asdict(limits),
        "drive_limits": asdict(drive),
        "cell_mass_kg": grid.cell_mass_kg,
        "wing_mass_kg_per_m2": grid.wing_mass_kg_per_m2,
        "inputs": [{"name": item.name, "unit": item.unit} for item in grid.inputs],
        "best_values": list(best.values) if best else None,
        "summary": design_sweep.summary(grid),
        "designs": [
            {
                "values": list(d.values),
                "mass_kg": d.mass_kg,
                "best": d is best,
                "status": d.status,
                "feasible": d.feasible,
                "performance": ex.performance(d.chain),
                "drive": _drive(d.drive_check),
                "peak_pack_current_a": d.pack_a,
                "violations": list(d.violations),
                "warnings": list(d.chain.warnings) if d.chain else [],
                "tested_speeds": d.tested_speeds,
                "evaluated_speeds": d.evaluated_speeds,
                "feasible_speeds": d.feasible_speeds,
                "speed_note": d.speed_note,
                "refusal": d.refusal,
            }
            for d in grid.designs
        ],
    }


def invoke(operation, envelope):
    """Run a bounded model replay using only the supplied JSON and installed Studio data."""
    try:
        data, version = ex.check_envelope(envelope)
        legacy = version == ex.V1
        controls = ex.upgrade_controls(data["controls"]) if legacy else data["controls"]
        case, speed, drive = _inputs(ex.core_fields(controls))
        saved = ex.fields(
            data["results"] if legacy else ex.core_fields(data["results"]),
            "wing chain sweep designs comparison" + ("" if legacy else " optimisation"),
        )
        if not legacy:
            ex.fields(saved["optimisation"], "operating_point airspeeds best_values designs")
        if operation == "endurance":
            result = _endurance(case, speed, drive, saved)
            if "endurance_band" in controls:
                band = ex.replay_band(
                    case,
                    speed,
                    drive,
                    controls["endurance_band"],
                    data["results"]["endurance_band"],
                )
                result["endurance_band"] = band.to_dict()
                result["verified"].append("endurance_band")
        elif operation == "design_search":
            from . import design_search

            if "design_search" not in controls:
                raise ValueError("This experiment has no saved design search.")
            _sweep_inputs(controls["design_sweep"])
            spec = ex.search_spec(controls)
            fresh = design_search.replay_search(case, spec)
            ex.verify(data["results"]["design_search"], fresh.to_dict())
            result = {
                "status": "evaluated" if fresh.best else "no_feasible_design",
                "verified": ["design_search"],
                "settings": spec.to_dict(),
                "objective_unit": {"endurance": "min", "range": "km", "mass": "kg", "power": "W"}[
                    spec.objective
                ],
                "best_value": abs(fresh.best.score) if fresh.best else None,
                "design_search": fresh.to_dict(),
                "inputs": [
                    {"name": axis.name, "unit": design_sweep.INPUTS[axis.name].unit}
                    for axis in spec.axes
                ],
            }
        elif operation == "flight_power":
            result = _comparison(case, data, saved)
        elif operation == "design_sweep":
            result = _sweep(case, speed, drive, controls["design_sweep"], saved)
        else:
            raise ValueError("Unknown Aerodynamics operation.")
        return {
            "experiment_format": version,
            "experiment_sha256": envelope["sha256"],
            "studio_version": __version__,
            "units": {name: unit for unit, names in UNITS.items() for name in names.split()},
            **result,
        }
    except OSError as exc:
        raise ValueError("Studio could not read the required bundled measurements.") from exc
    except (TypeError, ArithmeticError, RecursionError) as exc:
        raise ValueError("Invalid structure or numeric value in the experiment.") from exc
