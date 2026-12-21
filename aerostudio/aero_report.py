"""A standalone report of the current design and its separate frozen flight test."""

from base64 import b64encode
from dataclasses import fields
from hashlib import sha256
from html import escape
from itertools import groupby
from math import isfinite

from . import __version__, aero_experiment, aero_lab, design_sweep, drive_limits, endurance
from . import design_search, flight_power, flight_validation, measured_flights

DEFAULT = "assumed, Studio's default"
UNRECORDED = (
    "source not recorded"  # typed, or left by an import or a fit that the workspace no longer shows
)
# An input of a case or its wing, and what the lists of the measured flights call it. No list has the cells.
LISTED = {
    "mass_kg": ("Mass",),
    "altitude_m": ("Altitude",),
    "area_m2": ("Wing",),
    "chord_m": ("Wing",),
    "span_efficiency": ("Span efficiency",),
    "section_polar": ("Wing section",),
    "parasite_drag_area_m2": ("Parasite drag area",),
    "propeller": ("Propeller",),
    "propeller_diameter_m": ("Propeller",),
    "motor_kv_rpm_per_v": ("Motor and gearbox", "Motor"),
    "motor_no_load_current_a": ("Motor losses", "Motor no-load current"),
    "motor_resistance_ohm": ("Motor losses", "Motor"),
    "controller_efficiency": ("Controller efficiency",),
    "series_cells": (),
    "parallel_cells": (),
}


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
    """Where each input of a case comes from, by its name in the case or its wing: Studio's default, a measured
    flight's own list, or for the user's own aircraft what the workspace shows. It is empty where the text of the
    input already says so."""
    other = "not in the list below" if bundled else UNRECORDED
    start, cell = endurance.EnduranceCase(), case.cell_profile
    basis = {
        item.name: DEFAULT if getattr(given, item.name) == getattr(first, item.name) else other
        for given, first in ((case, start), (case.wing, start.wing))
        for item in fields(first)
    }
    if cell is None:
        basis["cell_profile"] = "measured, Studio's default"
    elif hasattr(cell, "runs"):
        basis["cell_profile"] = f"fitted on {len(cell.runs)} discharge recordings"
    else:  # a battery measured in flight
        basis["cell_profile"] = ""
    none_added = (
        "none added to the whole-aircraft drag"
        if case.aircraft_polar and not case.parasite_drag_area_m2
        else ""
    )
    if bundled:
        listed = {
            "Altitude": "reference, each point has its recorded altitude",
            "Parasite drag area": none_added or other,
            **{item.name: item.basis for item in bundled.inputs},
        }
        for name, titles in LISTED.items():
            basis[name] = next((listed[title] for title in titles if title in listed), other)
    else:
        basis |= _own_basis(panel, case)
        if none_added:
            basis["parasite_drag_area_m2"] = f"assumed, {none_added}"
    if case.aircraft_polar or case.section_polar:
        basis["section_polar"] = ""
    return basis


def _own_basis(panel, case):
    """What the workspace shows about the inputs of the user's own aircraft, beyond Studio's defaults."""
    propeller, fit, reference = case.propeller, case.motor_fit, getattr(panel, "vsp_geometry", None)
    basis = {"section_polar": "Studio's default", "propeller": ""}  # as for the generic propeller
    if isinstance(propeller, endurance.ApcPropeller):
        basis["propeller"] = "measured curve, Studio's default"
    elif isinstance(propeller, endurance.PropellerTable):
        basis["propeller"] = f"imported from {propeller.name}"
    if fit:
        for name in ("motor_kv_rpm_per_v", "motor_no_load_current_a", "motor_resistance_ohm"):
            basis[name] = f"combined thrust-stand fit from {fit.source_name}"
    found = []  # (input, value, basis): the basis counts where the input shows this value
    tested = getattr(propeller, "diameter_m", None) or getattr(propeller, "stand_diameter_m", None)
    found.append(("propeller_diameter_m", tested, "of the tested propeller"))
    if reference is not None:
        source = f"imported from {reference.source_name}"
        found += [("area_m2", reference.area_m2, source), ("chord_m", reference.chord_m, source)]
        if mass := reference.mass if reference.apply_mass else None:
            found.append(("mass_kg", mass.mass_kg, f"imported from {mass.source_name}"))
    if case.aircraft_polar or case.parasite_drag_area_m2 != endurance.PARASITE_DRAG_AREA_M2:
        basis["parasite_drag_area_m2"] = UNRECORDED
        record, card = panel.experiment.record, panel.flight_power
        for flight, check in (  # flight A is last, because it counts before the working flight
            ("the working flight", None if card.measured else card.result),
            ("flight A", record.first if record and not record.aircraft else None),
        ):
            if check:
                source = f"fitted on {flight}, {check.log.source_name}"
                found.append(("parasite_drag_area_m2", check.fitted_drag_area_m2, source))
    for name, value, source in found:
        box = panel.inputs.get(name) or panel.endurance.inputs[name]
        current = getattr(case.wing if name in panel.inputs else case, name)
        if value is not None and round(value, box.decimals()) == current:
            basis[name] = source
    if case.aircraft_polar:
        basis["area_m2"] = f"for the whole-aircraft drag, {UNRECORDED}"
    return basis


def _stated(basis, **inputs):
    """The inputs of a row with their bases. Neighbours with the same basis give it once, behind the last of them."""
    return "; ".join(
        " · ".join(inputs[name] for name in names) + (f" ({shared})" if shared else "")
        for shared, names in groupby(inputs, key=basis.__getitem__)
    )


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
        profile = case.cell_profile
        plane = case.aircraft_polar
        polar = case.section_polar
        basis = _basis(self.panel, case, bundled)
        loaded = isinstance(prop, endurance.PropellerTable) and not bundled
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
                    _stated(
                        basis,
                        mass_kg=f"{wing.mass_kg:g} kg",
                        altitude_m=f"altitude {wing.altitude_m:g} m",
                    ),
                ),
                ("Drag model", _stated(basis, section_polar=drag)),
                (
                    "Reference area",
                    _stated(basis, area_m2=f"{plane.area_m2:g} m²")
                    if plane
                    else _stated(
                        basis,
                        area_m2=f"{wing.area_m2:g} m²",
                        chord_m=f"chord {wing.chord_m:g} m",
                        span_efficiency=f"span efficiency {wing.span_efficiency:g}",
                    ),
                ),
                (
                    "Extra drag area",
                    _stated(basis, parasite_drag_area_m2=f"{case.parasite_drag_area_m2:.6f} m²"),
                ),
                (
                    "Propeller",
                    _stated(
                        basis,
                        propeller="Measured curve" if loaded else prop.name,
                        propeller_diameter_m=f"diameter {case.propeller_diameter_m:g} m",
                    ),
                ),
                (
                    "Motor",
                    _stated(
                        basis,
                        motors=f"{case.motors} motor{'s' if case.motors > 1 else ''}",
                        motor_kv_rpm_per_v=f"{kv:.6g} rpm/V",
                        motor_no_load_current_a=f"{idle:.5g} A no load",
                        motor_resistance_ohm=f"{resistance:.5g} Ω",
                    ),
                ),
                (
                    "Controller",
                    "Losses included in the combined motor fit"
                    if fit
                    else _stated(
                        basis,
                        controller_efficiency=f"Efficiency {case.controller_efficiency:.2%}",
                    ),
                ),
                (
                    "Battery",
                    _stated(
                        basis,
                        series_cells=f"{case.series_cells} in series",
                        parallel_cells=f"{case.parallel_cells} in parallel",
                        cell_profile=profile.label if profile else "NASA RW3 reference cell",
                    ),
                ),
                (
                    "Battery bay",
                    _stated(
                        basis,
                        bay_conductance_w_per_k=f"Conductance {case.bay_conductance_w_per_k:g} W/K",
                    ),
                ),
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
        start = drive_limits.DriveLimits()
        self.table(
            (
                "Device",
                "Thermal resistance (K/W)",
                "Loss (W)",
                "Temp (°C)",
                "Temp limit",
                "Current (A)",
                "Current limit",
            ),
            [
                (
                    name.title(),
                    f"{resistance:g} ({DEFAULT if resistance == default else UNRECORDED})",
                    _n(getattr(check, name + "_loss_w", None)),
                    _n(getattr(check, name + "_c", None)),
                    _limit(getattr(limits, "max_" + name + "_c"), "°C"),
                    _n(getattr(check, name + "_a", None)),
                    _limit(getattr(limits, "max_" + name + "_a"), "A"),
                )
                for name, resistance, default in (
                    ("motor", limits.motor_k_per_w, start.motor_k_per_w),
                    ("controller", limits.controller_k_per_w, start.controller_k_per_w),
                )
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
            self.text(card.limits_note.text())

    def uncertainty_band(self, result):
        from .endurance_uncertainty import OUTCOMES, refusal_groups

        if result is None:
            return
        self.text("Endurance uncertainty", "h2")
        self.text(
            f"{result.accepted} of {result.draws} draws accepted at {result.speed_m_s:g} m/s · "
            f"{result.refused} refused · seed {result.seed} · spread {result.spread:g}× · method {result.version}."
        )
        self.text(
            "Percentiles describe accepted draws under the chosen input assumptions. "
            "The strongest association is the largest absolute Spearman rank correlation."
        )
        self.table(
            ("Quantity", "5th", "Median", "95th", "Strongest association", "Rank correlation"),
            [
                (
                    f"{label} ({unit})",
                    _n(band.p05),
                    _n(band.p50),
                    _n(band.p95),
                    band.driver or "Unavailable",
                    _n(band.correlation, 3),
                )
                for key, (label, unit) in OUTCOMES.items()
                for band in [result.bands[key]]
            ],
        )
        self.table(
            ("Input", "Low", "Nominal", "High", "Basis"),
            [
                (
                    f"{i.label} ({i.unit})" if i.unit else i.label,
                    f"{i.lower:g}",
                    f"{i.nominal:g}",
                    f"{i.upper:g}",
                    i.basis,
                )
                for i in result.inputs
            ],
        )
        if result.refusals:
            groups = refusal_groups(result.refusals)
            if any(reasons > 1 for _, _, reasons in groups):
                self.text(
                    "Reasons that differ only in their numbers are counted together, and each row quotes one "
                    "of them."
                )
            self.table(("Reason for refusal", "Draws"), [(reason, n) for reason, n, _ in groups])

    def search(self, card):
        result = card.result
        if result is None:
            return
        spec = card.spec()
        self.text("Bounded design search", "h2")
        self.text(
            f"{design_sweep.OBJECTIVES[spec.objective]} · {result.tried} designs tried · "
            f"budget {spec.designs} · seed {spec.seed} · method {spec.version}."
        )
        self.text(
            "All combinations evaluated."
            if result.exhaustive
            else "The best design is the best found within this budget. A better design may exist."
        )
        if card.restored:
            self.text(
                "Reopened experiment. Selected designs were checked. The full search was not repeated."
                " Use command-line replay to verify all restart counts and their order."
            )
        self.text(
            " · ".join(
                f"{result.counts.get(key, 0)} {key}"
                for key in ("feasible", "infeasible", "refused")
            )
        )
        chosen = result.best or result.closest
        self.table(
            ("Input", "Lowest", "Highest", "Best feasible" if result.best else "Closest to limits"),
            [
                (
                    f"{field.text} ({field.unit})" if field.unit else field.text,
                    f"{axis.low:g}",
                    f"{axis.high:g}",
                    f"{chosen.values[i]:g}" if chosen else "—",
                )
                for i, axis in enumerate(spec.axes)
                for field in [design_sweep.INPUTS[axis.name]]
            ],
        )
        unit = {"endurance": "min", "range": "km", "power": "W", "mass": "kg"}[spec.objective]
        if reason := design_search.no_starts_reason(result):
            self.text(reason)
        if getattr(result, "starts", ()):
            self.text("Search starts", "h3")
            self.text(design_search.FIRST_DESIGNS[result.version])
            if any(start.evaluated < 2 for start in result.starts):
                self.text(
                    "Small budgets and previously evaluated designs can leave a start with few new designs."
                )

            def describe(point):
                if point.status != "feasible":
                    return point.status.capitalize()
                return f"{abs(point.score):.6g} {unit}"

            self.table(
                ("Run", "New designs", "First design", "Best result"),
                [
                    (str(n), str(run.evaluated), describe(run.start), describe(run.finish))
                    for n, run in enumerate(result.starts, 1)
                ],
            )
            scores = [
                abs(run.finish.score) for run in result.starts if run.finish.status == "feasible"
            ]
            self.text(f"Feasible restart finishes: {len(scores)} of {len(result.starts)} starts.")
            if len(scores) >= 2:
                self.text(
                    f"Spread between feasible results · {max(scores) - min(scores):.5g} {unit}. "
                    "The spread measures variation between starts, which may have stopped at their "
                    "budget. It gives no bound on the error."
                )
        if result.best:
            self.text(
                f"Best feasible result · {abs(result.best.score):.4g} {unit} at {result.best.speed_m_s:g} m/s."
            )
        else:
            self.text("No feasible design found.")
            if chosen:
                for violation in chosen.violations:
                    self.text(violation)
        if result.edges:
            self.text(
                "At a search boundary · "
                + ", ".join(design_sweep.INPUTS[k].text for k in result.edges)
            )
        if result.blockers:
            self.text("Limits blocking a better tested design · " + ", ".join(result.blockers))
        if result.failures:
            self.table(("Limit exceeded", "Designs"), sorted(result.failures.items()))
        if result.refusals:
            self.table(("Refusal group", "Designs"), sorted(result.refusals.items()))
            for witness in result.witnesses:
                if witness.refusal:
                    self.text(witness.refusal)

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
        self.text("Matched-flight evidence", "h3")
        for note in flight_validation.measurement_notes(record):
            self.text(note)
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
        if note := flight_validation.copy_note(record):
            self.text(note, style="warn")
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
            self.text(card.provenance.text().replace("\u200b", ""), style="digest")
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
    report.uncertainty_band(panel.endurance.band_card.band_result())
    report.sweep(panel.design_sweep)
    report.search(panel.design_search)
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
