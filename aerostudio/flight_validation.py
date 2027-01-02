"""Freeze an aircraft, calibrate its extra drag on flight A and test both models on flight B."""

import re
from dataclasses import dataclass, replace
from math import isfinite

import numpy as np

from . import endurance, flight_power, measured_flights
from .flight_power import FlightLog, PointTable, PowerCheck, Settings

SAME_FLIGHT = "Flight B has the same measured battery power as flight A."
# How far a copy with rounded numbers may be from its flight. One decimal in volts and amperes changes the power of
# examples/measured/flight-power.csv, at 3.5 to 14 A, by 0.6 % of its largest value at most, but that of an aircraft at
# 1 A by more than 1 %. Two separate stretches of 20 s of the Skywalker X8's flight differ by 4.9 % or more somewhere.
SAME_LOG = 0.01  # of the largest power, at every second
SAME_TABLE = 0.001  # of each number: a table has few, and two true flights may agree to 1 %
EXCERPT_READINGS = 20  # distinct finite powers, one per second of the default steady window


@dataclass(frozen=True)
class Validation:
    case: endurance.EnduranceCase
    settings: Settings
    aircraft: str = ""  # the bundled flight that supplied the aircraft, or the user's own inputs
    first: PowerCheck | None = None
    baseline: PowerCheck | None = None
    predicted: PowerCheck | None = None


def _bundled(key):
    if not isinstance(key, str) or key not in measured_flights.BUILDERS:
        raise ValueError(f"Unknown bundled flight {key!r}.")
    return measured_flights.flight(key)


def freeze(case: endurance.EnduranceCase, settings: Settings, aircraft: str = "") -> Validation:
    """Retain the immutable inputs, before either flight is scored."""
    if aircraft != "" and _bundled(aircraft).case != case:
        raise ValueError("The frozen aircraft does not match the selected bundled flight.")
    if not isfinite(case.parasite_drag_area_m2) or case.parasite_drag_area_m2 < 0:
        raise ValueError("The parasite drag area must be zero or a positive finite value.")
    if case.aircraft_polar is None:
        endurance.check_wing(case.wing)
    else:
        endurance.check_flight(case.wing)
    return Validation(case, settings, aircraft)


def _check_source(record, log, aircraft):
    if not isinstance(log.source_sha256, str) or not re.fullmatch(
        r"[a-fA-F0-9]{64}", log.source_sha256
    ):
        raise ValueError("The flight needs a SHA-256 hash of its source.")
    digest = log.source_sha256.lower()
    if record.first and digest == record.first.log.source_sha256.lower():
        raise ValueError("Flights A and B have the same source. Choose a different flight for B.")
    if (aircraft == "") != (record.aircraft == ""):
        raise ValueError("A bundled flight and a flight of your own cannot be mixed.")
    if aircraft == "":
        if any(digest == item.log.source_sha256 for item in measured_flights.flights()):
            raise ValueError(
                "Choose this bundled flight from the Flight list with its own aircraft."
            )
        return
    source = _bundled(aircraft)
    if digest != source.log.source_sha256:
        raise ValueError("The source does not match the selected bundled flight.")
    if source.case != record.case:
        raise ValueError("Choose a flight of the same aircraft as the frozen prediction.")
    if record.first:
        # The dawn and nights tables are different extracts of one ETH Zurich log.
        if {aircraft, record.aircraft} == {"atlantiksolar-dawn", "atlantiksolar-nights"}:
            raise ValueError("Dawn and the three nights are part of the same 81-hour flight.")
    elif aircraft != record.aircraft:
        raise ValueError(
            "Use the bundled flight selected when freezing the prediction for flight A."
        )


def _power_excerpt(one: np.ndarray, other: np.ndarray) -> bool:
    """Look for the entire shorter trace at any whole-second offset in the longer one."""
    short, long = sorted((one, other), key=len)
    # A constant setting or a few repeated plateaux are weak evidence when the lengths differ.
    if np.unique(short[np.isfinite(short)]).size < EXCERPT_READINGS:
        return False

    def samples(values):
        # Canonicalise missing cells and signed zero before looking for an exact match.
        cells = values.copy()
        cells[np.isnan(cells)] = np.nan
        cells[cells == 0] = 0.0
        return cells.tobytes()

    # A seven-day log can have 604,800 cells. Avoid comparing a whole array at every offset.
    needle, haystack = samples(short), samples(long)
    offset = haystack.find(needle)
    while offset >= 0 and offset % short.itemsize:
        offset = haystack.find(needle, offset + 1)
    return offset >= 0


def same_measurements(first: FlightLog | PointTable, second: FlightLog | PointTable) -> bool:
    """Compare equal-length re-exports with rounding, or check for an exact excerpt of a log.
    For tables, keep each power paired with its airspeed even when equal-speed rows move.
    """
    if type(first) is not type(second):
        return False
    logs = isinstance(first, FlightLog)
    one, other = (
        np.asarray(
            flight.power_w if logs else sorted((w.airspeed_m_s, w.power_w) for w in flight.windows),
            dtype=float,
        )
        for flight in (first, second)
    )
    if one.shape != other.shape:
        return logs and _power_excerpt(one, other)
    if logs:
        near = SAME_LOG * np.nanmax(np.abs((one, other)), initial=0)
        return np.allclose(one, other, rtol=0, atol=near, equal_nan=True)
    tolerance = SAME_TABLE * np.maximum(np.abs(one), np.abs(other))
    return np.allclose(one, other, rtol=0, atol=tolerance, equal_nan=True)


def copy_note(record: Validation) -> str:
    """What to say of a saved test whose flight B repeats flight A, as an earlier Studio accepted it, or ""."""
    if record.predicted and same_measurements(record.first.log, record.predicted.log):
        return f"{SAME_FLIGHT} It is not an independent test."
    return ""


def calibrate(record: Validation, log: FlightLog | PointTable, aircraft: str = "") -> Validation:
    """Fit the extra drag area once, on at least two distinct supported airspeeds."""
    if record.first:
        raise ValueError("Flight A is already fitted. Freeze a new prediction to start again.")
    _check_source(record, log, aircraft)
    first = flight_power.check(
        log, record.case, record.settings, max_points=flight_power.MOST_POINTS
    )
    if first.fitted_drag_area_m2 is None:
        raise ValueError(f"Flight A could not calibrate the model. {first.fit_refusal}")
    if len({p.airspeed_m_s for p in first.points if p.predicted_power_w is not None}) < 2:
        raise ValueError("Flight A needs at least two distinct airspeeds with a prediction.")
    return replace(record, first=first)


def test_flight(
    record: Validation, log: FlightLog | PointTable, aircraft: str = "", *, replay: bool = False
) -> Validation:
    """Predict B at its logged conditions. Neither model is fitted to any part of B. A copy of flight A is refused,
    except in the replay of a saved test, whose summary() then says that B is not independent."""
    if record.first is None or record.first.fitted_drag_area_m2 is None:
        raise ValueError("Fit flight A before testing flight B.")
    if record.predicted:
        raise ValueError("Flight B is already tested. Freeze a new prediction to start again.")
    _check_source(record, log, aircraft)
    if not replay and same_measurements(record.first.log, log):
        raise ValueError(f"{SAME_FLIGHT} Choose a different flight for B.")
    calibrated = replace(record.case, parasite_drag_area_m2=record.first.fitted_drag_area_m2)

    def predict(case):
        return flight_power.check(
            log, case, record.settings, fit=False, max_points=flight_power.MOST_POINTS
        )

    baseline, predicted = predict(record.case), predict(calibrated)
    if not any(
        before.error_w is not None and after.error_w is not None
        for before, after in zip(baseline.points, predicted.points, strict=True)
    ):
        reason = next(
            (p.refusal for check in (baseline, predicted) for p in check.points if p.refusal),
            "There are no points to score.",
        )
        raise ValueError("Flight B has no airspeed that both models can predict. " + reason)
    return replace(record, baseline=baseline, predicted=predicted)


def _paired_speeds(first, second, tolerance):
    """Maximum one-to-one matches. Pair the lowest compatible speeds, discard an unmatched lower speed."""
    a, b = sorted(first), sorted(second)
    i = j = pairs = 0
    while i < len(a) and j < len(b):
        if abs(a[i] - b[j]) <= tolerance + flight_power.ROUNDING:
            pairs += 1
            i += 1
            j += 1
        elif a[i] < b[j]:
            i += 1
        else:
            j += 1
    return pairs


def measurement_notes(record: Validation) -> list[str]:
    """Screen the two-flight evidence without altering scores or the saved experiment schema."""
    if record.first is None:
        return []
    notes = []
    if record.case.propeller is None or isinstance(
        record.case.propeller, endurance.GenericPropeller
    ):
        notes.append("The propeller model lacks a measured curve across airspeeds.")
    if copy_note(record):
        notes.append("The two recordings repeat the same measurements.")
    supported = []
    repeated = []
    for label, check in (("A", record.first), ("B", record.predicted)):
        if check is None:
            continue
        log = check.log
        points = [
            p
            for i, p in enumerate(check.points)
            if p.error_w is not None
            and (label == "A" or record.baseline.points[i].error_w is not None)
        ]
        supported.append([p.airspeed_m_s for p in points])
        repeated.append([p.airspeed_m_s for p in points if p.count >= 2])
        issues = []
        if log.simulator:
            issues.append("simulated data")
        if isinstance(log, PointTable):
            issues.append("averaged table without synchronised raw channels")
        else:
            if log.roll_deg is None:
                issues.append("missing roll for turn rejection")
            # A gap can also mean that the author deliberately provided separate extracts.
            complete = np.ones(log.duration_s, dtype=bool)
            for channel in (
                log.airspeed_m_s,
                log.altitude_m,
                log.voltage_v,
                log.power_w,
                log.roll_deg,
            ):
                if channel is not None:
                    complete &= np.isfinite(channel)
            gaps = log.duration_s - np.count_nonzero(complete)
            if gaps:
                issues.append(f"{gaps} s with incomplete signals, check gaps between extracts")
            for quantity, name, kind in log.signals:
                if quantity in ("battery current", "battery voltage") and re.search(
                    r"(?<![a-z])(?:esc|motor|controller)(?![a-z])", name, re.IGNORECASE
                ):
                    issues.append(f"{quantity} may cover only one drive")
                if kind != "measured":
                    issues.append(f"{quantity} is {kind}")
        missing = sum(p.speed_rpm is None or p.speed_rpm <= 0 for p in points)
        if missing:
            issues.append(f"missing usable shaft rpm at {missing} of {len(points)} scored speeds")
        if any(p.speed_refusal for p in points):
            issues.append("measured rpm outside the propulsion model's support")
        if issues:
            notes.append(f"Flight {label} · " + ", ".join(issues) + ".")
    if record.predicted:
        a, b = record.first.log, record.predicted.log
        if bool(a.simulator) != bool(b.simulator):
            notes.append("Incompatible sources for validation. One flight is simulated.")
        if isinstance(a, PointTable) != isinstance(b, PointTable):
            notes.append("A table and a time log cannot establish matching measurement conditions.")
        tolerance = record.settings.airspeed_band_m_s / 2
        common = _paired_speeds(*supported, tolerance)
        repeats = _paired_speeds(*repeated, tolerance)
        if common == 0:
            notes.append("Incompatible speed coverage. No scored airspeeds match across flights.")
        if repeats < 4:
            notes.append(
                f"Shared speed groups within {tolerance:g} m/s · {common}. Groups with repeated "
                f"windows on both flights · {repeats}. Aim for at least 4 repeated groups."
            )
    elif len(repeated[0]) < 4:
        notes.append("Flight A needs repeated windows at four or more supported airspeeds.")
    status = (
        "Incomplete matched-flight evidence." if notes else "Manual verification still required."
    )
    return [
        status,
        *notes,
        "Confirm independent flights, identical aircraft configuration, whole-pack power and the exact flown propeller against the original records.",
    ]


def _bias_pct(check):
    """As in measured_flights.errors, relative to mean measured power on the scored points."""
    total_w = sum(p.measured_power_w for p in check.points if p.error_w is not None)
    return 100 * check.bias_w / (total_w / check.count)


def _score(label, check):
    return (
        f"{label} · {check.count} of {len(check.points)} points · "
        f"bias {check.bias_w:+.2f} W ({_bias_pct(check):+.1f}%) · RMSE {check.rmse_w:.2f} W"
    )


def summary(record: Validation, *, include_test_scores=True, include_notes=True) -> str:
    """The three stages in plain text, with the scope of each reported error."""
    lines = [
        f"Frozen drag area {record.case.parasite_drag_area_m2:.5f} m² · "
        f"avionics {record.settings.avionics_power_w:g} W"
    ]
    first = record.first
    if first is None:
        lines.append("Choose flight A to fit the drag area. Keep flight B separate for testing.")
        return "\n".join(lines)
    lines.append(_score("Flight A, original", first))
    lines.append(
        f"Fit on A · {first.fitted_drag_area_m2:.5f} m² · RMSE {first.fitted_rmse_w:.2f} W on "
        f"{first.fitted_count} points"
    )
    withheld = f"{first.withheld_rmse_w:.2f} W" if first.withheld_count else "unavailable"
    lines.append(
        f"One point withheld at a time on A · RMSE {withheld} "
        f"({first.withheld_count} of {first.count}). This tests only flight A."
    )
    if record.predicted:
        before, after = record.baseline, record.predicted
        if note := copy_note(record):
            lines.append(note)
        if include_test_scores:
            lines.append(_score("Flight B, original", before))
            lines.append(_score("Flight B, fit from A", after))
        if any(bool(p.refusal) != bool(q.refusal) for p, q in zip(before.points, after.points)):
            lines.append("The two B scores cover different points. Check the refused airspeeds.")
        speeds = [p.airspeed_m_s for p in first.points if p.error_w is not None]
        low, high = min(speeds), max(speeds)
        outside = sum(
            not low <= p.airspeed_m_s <= high for p in after.points if p.error_w is not None
        )
        if outside:
            lines.append(
                f"B points outside the speeds fitted on A "
                f"({low:.2f} to {high:.2f} m/s) · {outside} of {after.count}"
            )
    else:
        lines.append("Choose a different flight B to test both models without refitting.")
    lines.append(
        "Bias is predicted minus measured. The fit can absorb propulsion and other errors."
    )
    if include_notes:
        lines.extend(measurement_notes(record))
    for label, check in (("A", first), ("B", record.predicted)):
        if check and check.log.simulator:
            lines.append(f"Flight {label} is simulated by {check.log.simulator}.")
    return "\n".join(lines)


def check_result(check):
    if check is None:
        return None
    return {
        "source_sha256": check.log.source_sha256,
        "importer": check.log.importer,
        "importer_version": check.log.importer_version,
        "simulator": check.log.simulator,
        "drag_area_m2": check.case.parasite_drag_area_m2,
        "count": check.count,
        "bias_w": check.bias_w,
        "bias_pct": _bias_pct(check),
        "rmse_w": check.rmse_w,
        "fitted_drag_area_m2": check.fitted_drag_area_m2,
        "fitted_rmse_w": check.fitted_rmse_w,
        "fitted_count": check.fitted_count,
        "withheld_rmse_w": check.withheld_rmse_w,
        "withheld_count": check.withheld_count,
        "warnings": list(check.warnings),
        "points": [
            {
                "airspeed_m_s": p.airspeed_m_s,
                "altitude_m": p.altitude_m,
                "climb_m_s": p.climb_m_s,
                # The chain uses an unlimited voltage for a table without this measurement.
                "voltage_v": p.voltage_v if isfinite(p.voltage_v) else None,
                "windows": p.count,
                "measured_power_w": p.measured_power_w,
                "predicted_power_w": p.predicted_power_w,
                "error_w": p.error_w,
                "error_pct": p.error_pct,
                "refusal": p.refusal,
                "fitted_power_w": p.fitted_power_w,
                "fitted_error_w": p.fitted_error_w,
                "withheld_drag_area_m2": p.withheld_drag_area_m2,
                "withheld_power_w": p.withheld_power_w,
                "withheld_error_w": p.withheld_error_w,
                "withheld_refusal": p.withheld_refusal,
            }
            for p in check.points
        ],
    }


def results(record: Validation) -> dict:
    """JSON-ready scores alongside the experiment's frozen inputs and replayable source files."""
    return {
        "check_version": flight_power.CHECK_VERSION,
        "first": check_result(record.first),
        "baseline": check_result(record.baseline),
        "predicted": check_result(record.predicted),
    }
