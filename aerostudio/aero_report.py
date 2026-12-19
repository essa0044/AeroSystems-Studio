"""A standalone report of the current design and its separate frozen flight test."""

from base64 import b64encode
from hashlib import sha256
from html import escape
from math import isfinite

from . import __version__, aero_experiment, aero_lab, design_sweep, drive_limits, endurance
from . import flight_power, flight_validation, measured_flights


_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>Aerodynamics engineering report · AeroSystems Studio</title>
<style>
*{box-sizing:border-box}
body{margin:0;background:#eef3f5;color:#183541;font:16px/1.5 system-ui,sans-serif}
main{max-width:68rem;margin:2.5rem auto;background:white;box-shadow:0 6px 40px #18354114}
header,article,footer{padding:2rem clamp(1rem,5vw,4rem)}
header{background:#113640;color:white;border-top:7px solid #45c5b0}
header small{letter-spacing:.13em;text-transform:uppercase;font-weight:bold;color:#a6e5dc}
h1,h2,h3{line-height:1.2;break-after:avoid}
h1{font-size:clamp(2rem,4vw,3rem);margin:.5rem 0 1rem}
h2{color:#115e58;border-top:2px solid #bed9d5;padding-top:1rem;margin:2.3rem 0 1rem}
article>h2:first-child{margin-top:0;border:0;padding:0}
h3{margin:1.7rem 0 .45rem;font-size:1.1rem}
p{margin:.5rem 0;overflow-wrap:anywhere;white-space:pre-line}
.key,.warn{border-left:4px solid #11756d;background:#e6f5f2;padding:.75rem 1rem;font-weight:600}
.warn{background:#fff4db;border-color:#bb7617;color:#714300}
.digest{font: .84em/1.5 monospace;color:#415969}
.scroll{overflow-x:auto;margin:.8rem 0 1.2rem}
table{width:100%;border-collapse:collapse;font-size:.88rem;font-variant-numeric:tabular-nums}
th,td{text-align:right;vertical-align:top;padding:.45rem .6rem;border-bottom:1px solid #d5e0e3}
thead th{color:#174952;background:#dbedef}
th:first-child{text-align:left}
tbody tr:nth-child(even){background:#f3f7f8}
td{white-space:nowrap}
.facts td,.facts th{text-align:left;overflow-wrap:anywhere;white-space:normal}
.facts tbody th{width:24%}
footer{background:#f0f8f6;border-top:2px solid #11675e}
footer h2{margin:0;border:0;padding:0}
a{display:inline-block;background:#11675e;color:white;font-weight:bold;padding:.7rem 1rem;border-radius:.3rem}
@page{margin:15mm}
@media print{
 body{font-size:10pt}main{max-width:none;margin:0;box-shadow:none}
 header,article,footer{padding:0}header,body,header small,footer{background:white;color:#183541}
 header{padding:.5rem 0 1rem}footer{margin-top:1rem;padding-top:1rem}
 .scroll{overflow:visible}table{font-size:8pt}th,td{padding:3pt;white-space:normal;overflow-wrap:anywhere}
 thead{display:table-header-group}tr,.warn,.key{break-inside:avoid}
 a{display:none}
}
</style></head><body><main>"""


def _n(value, decimals=2):
    return "—" if value is None or not isfinite(value) else f"{value:.{decimals}f}"


def _limit(value, unit):
    return "Off" if value is None else f"{value:g} {unit}"


def _bias(check):
    """The mean error in W and, as the independent flight test shows it, in percent of the mean measured power."""
    if not check.count:
        return "—"
    percent = flight_validation.check_result(check)["bias_pct"]
    return f"{check.bias_w:+.2f} W ({percent:+.1f}%)"


def _basis(panel, case, bundled=None):
    """Where the mass, altitude and extra drag area come from: a measured flight's own list, or for the user's own
    aircraft what the workspace shows. A fit counts when it gives the area as the input shows it."""
    wing, area = case.wing, case.parasite_drag_area_m2
    none_added = "none added to the whole-aircraft drag" if case.aircraft_polar and not area else ""
    if bundled:
        listed = {item.name: item.basis for item in bundled.inputs}
        return (
            listed["Mass"],
            listed.get("Altitude", "reference, each point has its recorded altitude"),
            listed.get("Parasite drag area", none_added),
        )
    default, entered = "assumed, Studio's default", "entered by the user"
    reference = getattr(panel, "vsp_geometry", None)
    mass = default if wing.mass_kg == panel.defaults.mass_kg else entered
    if reference is not None and reference.apply_mass:
        if round(reference.mass.mass_kg, panel.inputs["mass_kg"].decimals()) == wing.mass_kg:
            mass = f"imported from {reference.mass.source_name}"
    altitude = default if wing.altitude_m == panel.defaults.altitude_m else entered
    if none_added:
        return mass, altitude, f"assumed, {none_added}"
    if area == endurance.PARASITE_DRAG_AREA_M2 and not case.aircraft_polar:
        return mass, altitude, default
    decimals = panel.endurance.inputs["parasite_drag_area_m2"].decimals()
    record, card = panel.experiment.record, panel.flight_power
    for flight, check in (
        ("flight A", record.first if record and not record.aircraft else None),
        ("the working flight", None if card.measured else card.result),
    ):
        fitted = check.fitted_drag_area_m2 if check else None
        if fitted is not None and round(fitted, decimals) == area:
            return mass, altitude, f"fitted on {flight}, {check.log.source_name}"
    return mass, altitude, f"{entered} or from an earlier fit"


class _Report:
    """Keep every field from the experiment in escaped text nodes."""

    def __init__(self, panel):
        self.panel = panel
        self.html = [_HEAD]

    def text(self, value, tag="p", style=""):
        if value:
            self.html.append(f'<{tag} class="{style}">{escape(str(value))}</{tag}>')

    def table(self, headers, rows, *, facts=False):
        style = "facts" if facts else ""
        self.html.append(f'<div class="scroll"><table class="{style}"><thead><tr>')
        for heading in headers:
            self.html.append(f'<th scope="col">{escape(heading)}</th>')
        self.html.append("</tr></thead><tbody>")
        for name, *cells in rows:
            self.html.append(f'<tr><th scope="row">{escape(str(name))}</th>')
            self.html.extend(f"<td>{escape(str(value))}</td>" for value in cells)
            self.html.append("</tr>")
        self.html.append("</tbody></table></div>")

    def case(self, case, bundled=None):
        wing = case.wing
        prop = case.propeller or endurance.GENERIC_PROPELLER
        kv, idle, resistance = endurance.motor_constants(case)
        fit = case.motor_fit
        motor = "See aircraft sources below" if bundled else "Assumed"
        if fit:
            motor = f"Combined thrust-stand fit from {fit.source_name}"
        profile = case.cell_profile
        plane = case.aircraft_polar
        polar = case.section_polar
        mass_basis, altitude_basis, area_basis = _basis(self.panel, case, bundled)
        if plane:
            drag = plane.note(wing.mass_kg, wing.altitude_m)
        elif polar:
            drag = f"Computed section from {polar.source_name} at Re {polar.reynolds:g}"
        else:
            drag = "UIUC wind-tunnel measurements of the clean E387 section"
        self.table(
            ("Model input", "Value and basis"),
            [
                (
                    "Aircraft",
                    f"{wing.mass_kg:g} kg ({mass_basis}) at {wing.altitude_m:g} m ({altitude_basis})",
                ),
                ("Drag model", drag),
                (
                    "Reference area",
                    f"{plane.area_m2:g} m²"
                    if plane
                    else f"{wing.area_m2:g} m² · chord {wing.chord_m:g} m · span efficiency {wing.span_efficiency:g}",
                ),
                ("Extra drag area", f"{case.parasite_drag_area_m2:.6f} m² ({area_basis})"),
                (
                    "Propeller",
                    f"{prop.name} · {prop.basis} · diameter {case.propeller_diameter_m:g} m",
                ),
                (
                    "Motor",
                    f"{case.motors} × {kv:.6g} rpm/V · {idle:.5g} A no load · {resistance:.5g} Ω · {motor}",
                ),
                (
                    "Controller",
                    f"Assumed efficiency {case.controller_efficiency:.2%}"
                    if not fit
                    else "Losses included in the combined motor fit",
                ),
                (
                    "Battery",
                    f"{case.series_cells} in series × {case.parallel_cells} in parallel · "
                    + (profile.label if profile else "NASA RW3 reference cell"),
                ),
                ("Battery bay", f"Assumed conductance {case.bay_conductance_w_per_k:g} W/K"),
            ],
            facts=True,
        )
        if fit:
            self.text(fit.summary())
        if bundled:
            self.table(
                ("Aircraft input", "Published basis", "Source or assumption"),
                [(item.name, item.basis, item.source) for item in bundled.inputs],
                facts=True,
            )
        sources = []
        if plane:
            sources.extend((item.source_name, item.sha256) for item in getattr(plane, "files", ()))
        elif polar:
            sources.append((polar.source_name, polar.sha256))
        else:
            try:
                sources.append((aero_lab.DATA_FILE.name, aero_lab.data_sha256()))
            except (ValueError, OSError) as exc:
                self.text(exc, style="warn")
        for component in (prop, fit, profile):
            if getattr(component, "sha256", None):
                sources.append(
                    (getattr(component, "name", None) or component.source_name, component.sha256)
                )
        if profile is None:
            try:
                battery = endurance.reference_cell_curve()
                sources.append((battery.name, battery.sha256))
            except (ValueError, OSError) as exc:
                self.text(exc, style="warn")
        elif hasattr(profile, "runs"):
            sources.extend((run.source, run.sha256) for run in profile.runs)
            self.text(profile.check_text)
        for source, digest in sources:
            self.text(f"{source} · SHA-256 {digest}", style="digest")

    def active(self, panel):
        self.text("01   Active design", "h2")
        card, wing = panel.endurance, panel.case()
        self.case(card.case())
        self.text("Wing study", "h3")
        self.text(
            f"{panel.mode.currentText()} · {wing.speed_m_s:g} m/s · {wing.area_m2:g} m² · "
            f"chord {wing.chord_m:g} m · span efficiency {wing.span_efficiency:g}"
        )
        if panel.plot.imported:
            polar = panel.plot.imported
            role = "Selected section" if panel.section_polar() else "Overlay only"
            self.text(f"{role} · {polar.source_name} · SHA-256 {polar.sha256}", style="digest")
        result = panel.result
        if result is None:
            self.text(panel.condition.text(), style="warn")
        else:
            self.text(
                f"Effective angle {result.operating_point.alpha_deg:.2f}° · Re {result.reynolds:,.0f} · "
                f"lift {result.lift_n:.2f} N · profile drag {result.profile_drag_n:.2f} N · "
                f"induced drag {result.induced_drag_n:.2f} N"
            )
        self.text("Endurance at the selected airspeed", "h3")
        limits, chain = card.drive_limits(), card.chain
        if chain:
            self.text(
                f"{chain.speed_m_s:g} m/s · {chain.value('Pack power'):.2f} W · "
                f"{chain.endurance_min:.2f} min · {chain.range_km:.2f} km · "
                f"peak bay temperature {chain.peak_bay_temperature_c:.2f} °C",
                style="key",
            )
            for warning in chain.warnings:
                self.text(warning, style="warn")
        else:
            self.text(f"{card.chain_speed.value():g} m/s · {card.status.text()}", style="warn")
        check = drive_limits.evaluate(card.case(), chain, limits) if chain else None
        self.table(
            (
                "Device",
                "Assumed K/W",
                "Loss (W)",
                "Temp (°C)",
                "Temp limit",
                "Current (A)",
                "Current limit",
            ),
            [
                (
                    name.title(),
                    f"{getattr(limits, name + '_k_per_w'):g}",
                    _n(getattr(check, name + "_loss_w", None)),
                    _n(getattr(check, name + "_c", None)),
                    _limit(getattr(limits, "max_" + name + "_c"), "°C"),
                    _n(getattr(check, name + "_a", None)),
                    _limit(getattr(limits, "max_" + name + "_a"), "A"),
                )
                for name in ("motor", "controller")
            ],
        )
        if check:
            self.text(check.note)
            for violation in check.violations:
                self.text(violation, style="warn")
        if card.result:
            n = sum(p.chain is not None for p in card.result.points)
            self.text(
                f"The chain solved {n} of {len(card.result.points)} sampled speeds. "
                "Drive limits warn here and constrain the design sweep."
            )
            self.text(card.summary.text())

    def sweep(self, card):
        self.text("02   Design sweep", "h2")
        limits, grid = card.limits(), card.result
        inputs = [design_sweep.INPUTS[name].title for name in card.chosen]
        self.table(
            ("Search", "Setting"),
            [
                ("Objective", card.objective.currentText()),
                ("Airspeed", card.airspeed.currentText()),
                *[(name, field.text()) for name, field in zip(inputs, card.value_fields)],
                (
                    "Mass adjustment",
                    f"{card.cell_mass.value():g} kg per added cell · "
                    f"{card.wing_mass.value():g} kg/m² of added wing area",
                ),
                ("Maximum mass", _limit(limits.max_mass_kg, "kg")),
                ("Minimum range", _limit(limits.min_range_km, "km")),
                ("Maximum bay temperature", _limit(limits.max_bay_c, "°C")),
                ("Maximum pack current", _limit(limits.max_pack_a, "A")),
            ],
            facts=True,
        )
        if grid is None:
            self.text("No current design sweep. " + card.status.text())
            return
        best = grid.best
        if best is None:
            self.text("No feasible design met all the limits.", style="warn")
        else:
            choice = " · ".join(item.describe(v) for item, v in zip(grid.inputs, best.values))
            self.text(
                f"Best feasible design · {design_sweep.OBJECTIVES[grid.objective]} · "
                f"{choice} · {best.airspeed_m_s:g} m/s",
                style="key",
            )
        self.text(
            "Only the entered grid and tested speeds compete. Equal scores favour the first "
            "row, then the first column. An infeasible row shows one speed for diagnosis."
        )
        rows, thermal, reasons = [], [], []
        for i, d in enumerate(grid.designs, 1):
            chain, check = d.chain, d.drive_check
            status = "Best" if d is best else "Feasible" if d.feasible else d.status.title()
            rows.append(
                (
                    i,
                    *d.values,
                    _n(d.mass_kg, 3),
                    _n(d.airspeed_m_s, 1),
                    _n(chain.value("Pack power") if chain else None),
                    _n(chain.endurance_min if chain else None),
                    _n(chain.range_km if chain else None),
                    status,
                )
            )
            if chain:
                thermal.append(
                    (
                        i,
                        f"{d.feasible_speeds}/{d.evaluated_speeds}/{d.tested_speeds}",
                        _n(chain.peak_bay_temperature_c),
                        _n(d.pack_a),
                        _n(check.motor_c),
                        _n(check.motor_a),
                        _n(check.controller_c),
                        _n(check.controller_a),
                    )
                )
            for reason in (
                d.refusal,
                *d.violations,
                d.speed_note,
                *(chain.warnings if chain else ()),
            ):
                if reason:
                    reasons.append((i, reason))
        self.table(("#", *inputs, "kg", "m/s", "Pack W", "min", "km", "Result"), rows)
        if thermal:
            self.text(
                "Speed counts show feasible, evaluated and tested speeds in that order. "
                "Pack and controller currents are peaks."
            )
            self.table(
                (
                    "#",
                    "Speeds",
                    "Bay °C",
                    "Pack A",
                    "Motor °C",
                    "Motor A",
                    "Controller °C",
                    "Controller A",
                ),
                thermal,
            )
        if reasons:
            self.table(("#", "Limits, refusals and warnings"), reasons, facts=True)

    def settings(self, settings):
        self.text(
            f"Avionics {settings.avionics_power_w:g} W. For time series, steady windows last "
            f"{settings.window_s} s with airspeed bands of {settings.airspeed_band_m_s:g} m/s, "
            f"minimum airspeed {settings.lowest_airspeed_m_s:g} m/s, absolute climb limit "
            f"{settings.climb_limit_m_s:g} m/s and roll limit {settings.roll_limit_deg:g}°."
        )

    def points(self, check, after=None, fitted_on="A"):
        """A single check fitted in place, or two unchanged predictions on flight B."""
        log = check.log
        is_table = isinstance(log, flight_power.PointTable)
        self.text(
            f"{log.source_name} · {log.importer} v{log.importer_version} · {log.airspeed_choice.label}"
        )
        self.text(f"Source SHA-256 {log.source_sha256}", style="digest")
        if log.simulator:
            self.text(
                f"Simulated by {log.simulator}. These values come from a simulation.", style="warn"
            )
        if is_table:
            self.text(
                "The table contains averages. Studio uses its rows directly without window selection."
            )
        else:
            self.text(f"Studio searched {log.duration_s:,} s for steady flight.")
        for warning in check.warnings:
            self.text(warning)
        rows, conditions, excluded = [], [], []
        for i, point in enumerate(check.points, 1):
            if after:
                other = after.points[i - 1]
                fitted, error = other.predicted_power_w, other.error_w
                refusal = other.refusal
            else:
                fitted, error = point.fitted_power_w, point.fitted_error_w
                refusal = point.withheld_refusal
            row = (
                i,
                _n(point.airspeed_m_s),
                _n(point.measured_power_w),
                _n(point.predicted_power_w),
                _n(point.error_w),
                _n(fitted),
                _n(error),
            )
            details = (
                i,
                point.count,
                _n(point.altitude_m),
                _n(point.climb_m_s),
                _n(point.voltage_v),
            )
            if after is None:
                row += (_n(point.withheld_power_w),)
                details += (_n(point.withheld_drag_area_m2, 6), _n(point.withheld_error_w))
            rows.append(row)
            conditions.append(details)
            if point.refusal:
                excluded.append((i, "Original", point.refusal))
            if refusal:
                excluded.append((i, "Fitted on A" if after else "Withheld", refusal))
        observed = "Simulated" if log.simulator else "Measured"
        headers = (
            "#",
            "Airspeed (m/s)",
            f"{observed} (W)",
            "Predicted, original (W)",
            "Error, original (W)",
            f"Predicted, fitted on {fitted_on} (W)",
            f"Error, fitted on {fitted_on} (W)",
        )
        context = ("#", "Count", "Altitude (m)", "Climb (m/s)", "Voltage (V)")
        if after is None:
            headers += ("Predicted, withheld (W)",)
            context += ("Withheld fit (m²)", "Withheld error (W)")
        self.table(headers, rows)
        self.text(
            "Each number below refers to the same point above. Missing voltage leaves "
            "the voltage check off. Counts preserve the contributing observations."
        )
        self.table(context, conditions)
        if excluded:
            self.table(("#", "Excluded from", "Reason"), excluded, facts=True)
        self.text(check.fit_refusal, style="warn")

    def validation(self, record, frozen):
        self.text("03   Independent flight test", "h2")
        if record is None:
            self.text(
                "No frozen prediction. The current design and any working comparison remain editable."
            )
            return
        self.text("Original prediction", "h3")
        self.text(
            "These frozen inputs are separate from the active design. Editing the wing or "
            "using a live fit leaves this prediction unchanged."
        )
        self.text(f"Prediction SHA-256 {aero_experiment.prediction_id(frozen)}", style="digest")
        source = measured_flights.flight(record.aircraft) if record.aircraft else None
        if source:
            self.text(source.title, style="key")
            self.text(source.about)
            self.text(source.credit)
            for limit in source.limits:
                self.text(limit)
        self.case(record.case, source)
        self.settings(record.settings)
        curve = frozen["level_power"]
        self.text(
            f"Level-flight reference at {record.case.wing.altitude_m:g} m before observing voltage. "
            f"The model returned power for {len(curve)} of {len(endurance.SWEEP_SPEEDS_M_S)} "
            "speeds. Flight scores use each recorded condition instead."
        )
        if curve:
            pairs = [(f"{p['airspeed_m_s']:g}", _n(p["power_w"])) for p in curve]
            self.table(
                ("m/s", "Power W") * 4, [sum(pairs[i : i + 4], ()) for i in range(0, len(pairs), 4)]
            )
        first, before, after = record.first, record.baseline, record.predicted
        if first is None:
            self.text("Flight A pending. The frozen model has no calibration yet.")
            return
        self.text("Flight A · Calibration", "h3")
        self.text(
            f"Extra drag area changed from {record.case.parasite_drag_area_m2:.6f} m² "
            f"to {first.fitted_drag_area_m2:.6f} m² using flight A.",
            style="key",
        )
        self.text(
            "Withheld predictions fit the other points on A and predict the omitted point. "
            "They test sensitivity within one flight. The fit can absorb propulsion and other model errors."
        )
        self.scores(first)
        self.points(first)
        self.text("Flight B · Independent test", "h3")
        if after is None:
            self.text("Flight B pending. An independent flight has yet to test the calibration.")
            return
        self.text(
            "Both models predict the same flight B conditions. Neither model uses B to fit the drag area."
        )
        self.scores(before, after)
        common = sum(
            p.error_w is not None and q.error_w is not None
            for p, q in zip(before.points, after.points, strict=True)
        )
        if common != before.count or common != after.count:
            self.text(
                f"The two scores cover different points. Only {common} points have both predictions. "
                "Compare errors on the common points before drawing conclusions.",
                style="warn",
            )
        speeds = [p.airspeed_m_s for p in first.points if p.predicted_power_w is not None]
        low, high = min(speeds), max(speeds)
        outside = sum(
            not low <= p.airspeed_m_s <= high for p in after.points if p.error_w is not None
        )
        self.text(
            f"Flight A covered {low:.2f} to {high:.2f} m/s. Of {after.count} scored B points "
            f"after calibration, {outside} fall outside that range.",
            style="warn" if outside else "",
        )
        self.points(before, after)
        self.text(
            "Different file hashes alone cannot establish independence. Confirm the two sources "
            "represent separate flights of the same aircraft."
        )

    def scores(self, check, after=None):
        def score(name, result):
            return (
                name,
                f"{result.count} of {len(result.points)}",
                _bias(result),
                f"{_n(result.rmse_w)} W",
            )

        rows = [score("Original", check)]
        if after:
            rows.append(score("Calibrated on A", after))
        else:
            rows.extend(
                [
                    (
                        "Fitted",
                        f"{check.fitted_count} of {check.count}",
                        "—",
                        f"{_n(check.fitted_rmse_w)} W",
                    ),
                    (
                        "Withheld",
                        f"{check.withheld_count} of {check.count}",
                        "—",
                        f"{_n(check.withheld_rmse_w)} W",
                    ),
                ]
            )
        self.table(("Model", "Scored points", "Bias", "RMSE"), rows)

    def working(self, card):
        if card.log is None and card.dataset is None:
            return
        self.text("04   Working flight comparison", "h2")
        self.text(
            "This editable comparison fits the selected data separately. Its fit is exploratory "
            "and supplies no independent score."
        )
        if card.result is None:
            self.text(card.description, style="warn")
            return
        if card.measured:
            self.text(card.measured.title)
            self.case(card.result.case, card.measured)
            for limit in card.measured.limits:
                self.text(limit)
        else:
            self.text("This comparison uses the active design.")
        self.settings(card.result.settings)
        if card.result.fitted_drag_area_m2 is not None:
            self.text(f"Working fitted drag area {_n(card.result.fitted_drag_area_m2, 6)} m²")
        self.scores(card.result)
        self.points(card.result, fitted_on="this flight")


def render(panel, *, include_experiment=False) -> str:
    """Render the current workspace without changing it or writing files.

    Only an attachment needs a workspace that can be saved as an experiment. The report alone shows
    everything and says why the workspace cannot be saved.
    """
    record = panel.experiment.record
    try:
        data, refusal = panel.experiment.data(), ""
        digest = aero_experiment.fingerprint(data)
        raw = aero_experiment.dumps(data) if include_experiment else b""
    except (ValueError, OSError, ArithmeticError) as error:
        if include_experiment:
            raise ValueError(
                f"The attached experiment file cannot hold this workspace. {error} "
                "You can still export the report alone, without the experiment data."
            ) from error
        data, refusal = None, str(error)
    if record is None:
        frozen = None
    else:
        frozen = data["validation"]["prediction"] if data else aero_experiment.prediction(record)
    report = _Report(panel)
    report.html.append("<header>")
    report.text(f"AeroSystems Studio {__version__}  /  Engineering report", "small")
    report.text("Aerodynamics experiment", "h1")
    if record and record.predicted:
        before, after = record.baseline, record.predicted
        report.text(
            f"Flight B RMSE   ·   Original {before.rmse_w:.2f} W over {before.count} points   ·   "
            f"Calibrated on A {after.rmse_w:.2f} W over {after.count} points"
        )
    else:
        report.text("Steady flight   ·   Electric endurance   ·   Flight evidence")
    report.html.append("</header><article>")
    report.active(panel)
    if getattr(panel, "vsp_geometry", None) is not None:
        report.text("OpenVSP reference at import", "h3")
        report.text(panel.vsp_geometry.summary())
    report.sweep(panel.design_sweep)
    report.text("Reading the flight evidence", "h3")
    report.text(
        "Power error is predicted minus recorded battery power. Bias is the mean error, also given in "
        "percent of the mean measured power. RMSE is the root mean square error. A dash means "
        "unavailable. Refused points stay visible and contribute no error. Scores use unrounded values."
    )
    report.validation(record, frozen)
    report.working(panel.flight_power)
    report.html.append("</article><footer>")
    report.text("Reproducing the experiment", "h2")
    report.text(
        f"Studio {__version__} · {aero_experiment.FORMAT} · flight check {flight_power.CHECK_VERSION}"
    )
    if data:
        report.text(f"Experiment data SHA-256 {digest}", style="digest")
    if include_experiment:
        report.text(
            "Save the attached file and select Open experiment… in Aerodynamics. "
            "Studio checks the recorded results against its calculations."
        )
        report.text(f"Attachment SHA-256 {sha256(raw).hexdigest()}", style="digest")
        report.html.append(
            '<a download="experiment.aero" href="data:application/octet-stream;base64,'
            + b64encode(raw).decode("ascii")
            + '">Download experiment.aero</a>'
        )
    elif refusal:
        report.text(
            f"No experiment file is attached, and this workspace cannot be saved as one. {refusal}",
            style="warn",
        )
    else:
        report.text(
            "No experiment file is attached. Request the matching .aero file to repeat "
            "the full calculations in Aerodynamics."
        )
    report.text(
        "Checksums help detect changes. They cannot establish authorship or when a prediction was made."
    )
    report.html.append("</footer></main></body></html>")
    return "\n".join(report.html)
