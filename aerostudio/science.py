"""Explore the current static design or the exact snapshot and samples of a systems run."""

from copy import deepcopy
from html import escape

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QSlider,
    QTabBar,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import model, stability, stability_import
from .battery_pool import BatteryPool, estimate_endurance, installed_profile
from .theme import label


TITLES = {
    "systems": "Electrical and thermal response",
    "balance": "Mass and balance",
    "bus": "Electrical power balance",
}
DEPTHS = ("Overview", "Engineering", "Equations")


def fixed(value, digits=1):
    """Fixed-point readout; a value that rounds to zero shows as plain zero (SC-06)."""
    return f"{round(value, digits) or 0.0:.{digits}f}"


def _n(x):
    x = round(x, 3) or 0.0
    return f"{x:,.3f}".rstrip("0").rstrip(".") if x else "0"


def _table(headers, rows):
    titles = "".join(f"<th>{escape(title)}</th>" for title in headers)
    entries = []
    for row in rows:
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in row)
        entries.append(f"<tr>{cells}</tr>")
    return f"<table cellspacing='0' cellpadding='5'><tr>{titles}</tr>{''.join(entries)}</table>"


def _stability(project, properties, depth):
    """Static margin from the neutral point in use: Studio's vortex lattice (roadmap 4.2) or one imported from AVL or
    VSPAERO (roadmap 4.3); docs/static-margin.md and docs/design-tool-imports.md."""
    lattice = stability.airframe()
    imported = stability_import.project_import(project)
    neutral = imported.station_m if imported else lattice.neutral_point_m
    chord, cg = stability.airframe_wing().mac_m, properties.cg_m
    margin = stability.static_margin(cg, neutral)
    shown = f"{fixed(100 * margin, 1)} % MAC"
    verdict = {
        "stable": "The loaded CG is at least 5 % MAC ahead of the neutral point, so the synthetic airframe is "
        "statically stable in pitch",
        "low": "The margin is below 5 % MAC, so the synthetic airframe is only weakly stable in pitch",
        "unstable": "The loaded CG is aft of the neutral point, so the synthetic airframe would be statically "
        "unstable in pitch",
    }[stability.margin_status(margin)]
    source = f"imported from {imported.source()}" if imported else "from Studio's vortex lattice"
    comparison = (
        f" Studio's own vortex lattice puts it at {_n(lattice.neutral_point_m)} m."
        if imported
        else ""
    )
    if depth == "Overview":
        return (
            f"<h3>Static margin</h3><p>The static margin is <b>{shown}</b>. {verdict}. The neutral point, "
            f"{_n(neutral)} m aft of the nose, {escape(source)}, is where the extra lift acts when the angle of "
            "attack grows. With the CG ahead of it, a gust that raises the nose meets a moment that lowers it "
            f"again. Moving equipment aft moves the CG toward the neutral point and shrinks the margin."
            f"{comparison}</p>"
        )
    method = (
        "<p>The neutral point comes from a vortex-lattice model of the assumed wing and horizontal tail: "
        f"{lattice.panels} horseshoe vortices in one lattice, so the tail sees the wing's downwash. The model "
        "is low speed and incompressible and ignores the fuselage and propeller.</p>"
    )
    if imported:
        result = imported.result
        method = (
            f"<p>The neutral point in use was imported from {escape(result.tool)}. Studio converts the tool's X, "
            "measured aft, to a station with x<sub>NP</sub> = x<sub>origin</sub> + X<sub>np</sub> × u, where "
            "x<sub>origin</sub> is the tool origin's station and u the tool's length unit in metres. Studio's "
            "own lattice, below, is kept for comparison.</p>"
            + method.replace(
                "The neutral point comes from", "Studio's own neutral point comes from"
            )
        )
        warnings = (
            *result.warnings,
            *stability_import.reference_warnings(result, result.length_unit),
        )
        if warnings:
            method += (
                "<p>Import warnings: " + " ".join(escape(warning) for warning in warnings) + "</p>"
            )
    if depth == "Engineering":
        rows = [
            ("Neutral point", f"{_n(neutral)} m"),
            (
                "Neutral point source",
                f"Imported: {imported.source()}" if imported else "Studio vortex lattice",
            ),
        ]
        if imported:
            result = imported.result
            how = (
                f"reported by {result.tool}"
                if result.neutral_point_method == "reported"
                else "derived by Studio as Xref − (Cmα/CLα)·cref"
            )
            rows += [
                (
                    "Tool neutral point",
                    f"Xnp {result.neutral_point_x:g} {result.length_unit}, {how}",
                ),
                ("Tool origin's station", f"{_n(imported.origin_station_m)} m"),
                (
                    "Tool run",
                    f"Mach {result.mach:g} · α {result.alpha_deg:g}° · β {result.beta_deg:g}° · "
                    f"CL {result.cl:g} · CLα {result.cl_alpha_per_rad:g} /rad · "
                    f"Cmα {result.cm_alpha_per_rad:g} /rad",
                ),
                ("Source file", f"{result.source_name} · SHA-256 {result.source_sha256[:12]}…"),
                ("Studio lattice neutral point", f"{_n(lattice.neutral_point_m)} m"),
            ]
        rows += [
            ("Loaded CG", f"{_n(cg)} m"),
            ("Wing mean aerodynamic chord", f"{_n(chord)} m"),
            ("Static margin", shown),
        ]
        return (
            "<h3>Static margin</h3>"
            + _table(("Quantity", "Value"), rows)
            + f"<p>{verdict}.</p>"
            + method
        )
    slope = lattice.lift_slope_per_rad
    sum_text = (
        "<p>x<sub>NP</sub> = Σ ΔL<sub>j</sub> x<sub>j</sub> / Σ ΔL<sub>j</sub> "
        f"= {_n(lattice.neutral_point_m)} m, where ΔL<sub>j</sub> is panel j's lift per radian of angle of "
        "attack and x<sub>j</sub> the station of its bound vortex.</p>"
    )
    if imported:
        result = imported.result
        unit = stability_import.UNITS[result.length_unit]
        derived = stability_import.derive_neutral_point(
            result.reference_x,
            result.reference_chord,
            result.cl_alpha_per_rad,
            result.cm_alpha_per_rad,
        )
        reported = (
            f"{escape(result.tool)} reported {result.neutral_point_x:g}"
            if result.neutral_point_method == "reported"
            else "Studio derived it, as the file reports none"
        )
        source_text = (
            f"<p>x<sub>NP</sub> = x<sub>origin</sub> + X<sub>np</sub> × u = {_n(imported.origin_station_m)} m "
            f"+ {result.neutral_point_x:g} × {unit:g} m = {_n(neutral)} m</p>"
            f"<p>X<sub>np</sub> = X<sub>ref</sub> − (C<sub>mα</sub> / C<sub>Lα</sub>) c<sub>ref</sub> = "
            f"{result.reference_x:g} − ({result.cm_alpha_per_rad:g} / {result.cl_alpha_per_rad:g}) × "
            f"{result.reference_chord:g} = {derived:.6g} {result.length_unit}; {reported}.</p>"
            "<p>Studio's own lattice, for comparison: " + sum_text[3:]
        )
        moment = ""
    else:
        source_text = sum_text
        moment = (
            f"dC<sub>m</sub>/dα = −C<sub>Lα</sub> SM = −{_n(slope)} × {fixed(margin, 3)} "
            f"= {_n(-slope * margin)} per radian about the CG; negative is stable. "
        )
    return (
        "<h3>Static margin</h3>"
        f"<p>SM = (x<sub>NP</sub> − x<sub>CG</sub>) / c̄ = ({_n(neutral)} − {_n(cg)}) m / {_n(chord)} m "
        f"= <b>{shown}</b></p>"
        + source_text
        + f"<p>{moment}Moving a mass m by Δx changes the static margin by −m Δx / (M c̄).</p>"
        + method
    )


def _balance(project, properties, depth):
    rows = [("Empty airframe", model.AIRFRAME_MASS_KG, model.AIRFRAME_CG_M)]
    rows.extend(
        (part.label, model.effective_spec(part).mass_kg, part.station_m)
        for part in project.components
    )
    lower = model.CG_FORWARD_LIMIT_M
    upper = model.CG_AFT_LIMIT_M
    cg = properties.cg_m
    margin = properties.margin_m
    displayed_margin = f"{margin:.3g}" if 0 < abs(margin) < 0.001 else _n(margin)
    inertia = properties.pitch_inertia_kg_m2
    radius = model.AIRFRAME_PITCH_RADIUS_M
    airframe_inertia = model.AIRFRAME_MASS_KG * radius**2
    status = {
        "within": "Within the synthetic CG envelope",
        "forward-limit": "At the synthetic forward CG limit",
        "aft-limit": "At the synthetic aft CG limit",
        "forward": "Forward of the synthetic CG envelope",
        "aft": "Aft of the synthetic CG envelope",
    }[properties.status]
    envelope = (
        f"<p><b>{status}</b>. Signed margin <b>{displayed_margin} m</b>. "
        f"The synthetic limits stay fixed at {_n(lower)}–{_n(upper)} m aft of the nose at every mass. "
        "These limits apply only to the synthetic loading exercise.</p>"
    )
    if depth == "Overview":
        return (
            f"<h2>{_n(cg)} m aft of the nose</h2>"
            f"<p>The centre of gravity is the balance point for <b>{_n(properties.mass_kg)} kg</b> "
            "of aircraft and installed equipment. A part farther aft pulls the balance point "
            "toward the tail. Disconnected equipment still counts toward mass and balance.</p>"
            + envelope
            + f"<p>Pitch inertia about the loaded centre of gravity is <b>{_n(inertia)} kg·m²</b>. "
            "Mass farther from that axis contributes more inertia and resists changes in pitch rate.</p>"
            + _stability(project, properties, depth)
        )
    if depth == "Engineering":
        contributions = [
            (
                name,
                _n(mass),
                _n(station),
                _n(mass * station),
                _n(station - cg),
                _n(mass * (station - cg) ** 2 + (airframe_inertia if index == 0 else 0)),
            )
            for index, (name, mass, station) in enumerate(rows)
        ]
        return (
            "<h2>Installed mass moments and pitch inertia</h2>"
            "<p>Each station is measured aft from the nose datum. "
            "A mass moment equals mass multiplied by station. The table includes disconnected equipment.</p>"
            + _table(
                (
                    "Installation",
                    "Mass (kg)",
                    "Station (m)",
                    "Moment (kg·m)",
                    "Offset from CG (m)",
                    "Pitch inertia (kg·m²)",
                ),
                contributions,
            )
            + f"<p>Total mass <b>{_n(properties.mass_kg)} kg</b> &nbsp; "
            f"Total moment <b>{_n(properties.moment_kg_m)} kg·m</b> &nbsp; "
            f"Pitch inertia <b>{_n(inertia)} kg·m²</b>.</p>"
            "<p>Installed equipment is modelled as point masses. The empty airframe contribution "
            f"includes its intrinsic {_n(airframe_inertia)} kg·m² plus its shift to the loaded axis.</p>"
            + envelope
            + _stability(project, properties, depth)
        )

    result = (
        f"<h2>Longitudinal centre of gravity</h2><p>M = Σ mᵢ = <b>{_n(properties.mass_kg)} kg</b></p>"
        f"<p>J = Σ mᵢ xᵢ = <b>{_n(properties.moment_kg_m)} kg·m</b></p>"
        f"<p>x<sub>CG</sub> = J / M = {_n(properties.moment_kg_m)} kg·m / "
        f"{_n(properties.mass_kg)} kg = <b>{_n(cg)} m</b></p>"
        "<h3>Signed envelope margin</h3>"
        f"<p>min(x<sub>CG</sub> − x<sub>forward</sub>, x<sub>aft</sub> − x<sub>CG</sub>) = "
        f"min(x<sub>CG</sub> − {_n(lower)}, {_n(upper)} − x<sub>CG</sub>) m = <b>{displayed_margin} m</b>. "
        "Positive is inside, zero is on a boundary and negative is outside.</p>"
        + envelope
        + "<h3>Pitch inertia about the loaded CG</h3>"
        "<p>The parallel-axis theorem shifts the empty airframe inertia from its own CG to "
        "the transverse pitch axis through the loaded CG. Each installed point mass contributes "
        "its mass times the square of its longitudinal offset from that axis.</p>"
        f"<p>I<sub>empty</sub> = m<sub>empty</sub> r² = {_n(model.AIRFRAME_MASS_KG)} kg "
        f"× ({_n(radius)} m)² = {_n(airframe_inertia)} kg·m².</p>"
        "<p>I<sub>pitch</sub> = I<sub>empty</sub> + Σ mᵢ (xᵢ − x<sub>CG</sub>)² "
        f"= <b>{_n(inertia)} kg·m²</b>. The sum includes the empty airframe and all installed equipment.</p>"
        + _stability(project, properties, depth)
    )
    installed = [row for row in rows[1:] if row[1] > 0]
    if installed:
        name, mass, station = max(installed, key=lambda row: row[1])
        delta = 0.1 if station <= model.AIRFRAME_LENGTH_M - 0.1 else -0.1
        result += (
            f"<h3>Move one installation</h3><p>Moving {escape(name)} from {_n(station)} m "
            f"to {_n(station + delta)} m would change CG by m Δx / M = "
            f"{_n(mass)} × {_n(delta)} / {_n(properties.mass_kg)} m = "
            f"<b>{_n(1000 * mass * delta / properties.mass_kg)} mm</b> and the static margin by "
            f"−m Δx / (M c̄) = <b>{fixed(-100 * mass * delta / (properties.mass_kg * stability.airframe_wing().mac_m), 2)}"
            " % MAC</b>. Positive shifts are aft.</p>"
        )
    return result


def _reserve(energy, limit, deficit):
    if deficit <= 0:
        return "Available generation covers the current demand."
    if not energy or not limit:
        return (
            f"The bus has no usable stored energy available to cover its {_n(deficit)} W deficit."
        )
    draw = min(limit, deficit)
    text = (
        f"At a steady {_n(draw)} W discharge, {_n(energy)} Wh / {_n(draw)} W × 60 "
        f"= <b>{_n(60 * energy / draw)} min</b> until the battery empties."
    )
    if draw < deficit:
        text += (
            f" The discharge limit leaves {_n(deficit - draw)} W unmet throughout that interval."
        )
    return text


def _profile_reserve(specs, power_w, ambient_c):
    estimate = estimate_endurance(specs, power_w, ambient_c)
    if estimate.endurance_min == 0:
        return "The installed battery power limits leave some demand unserved from the start."
    out = (
        f"The fully charged installation can cover the steady {_n(power_w)} W deficit for "
        f"<b>{_n(estimate.endurance_min)} min</b> at {_n(ambient_c)} °C ambient."
    )
    if estimate.warnings:
        out += " " + " ".join(escape(warning) for warning in estimate.warnings)
    return out


def _power(project, budget, samples, flows, index, mode, depth):
    specs = [model.effective_spec(p) for p in project.components if p.enabled]
    limit = sum(s.battery_limit_w for s in specs)
    scene = project.scenario
    s = samples[index] if samples else None
    fault = scene.fault if s and s.time_min >= scene.fault_min else "None"
    bus = model.bus_state(specs, fault)
    deficit = bus.demand - bus.generation
    if abs(deficit) <= model.BALANCE_TOLERANCE_W:
        deficit = 0.0  # a rounding residue: the bus is balanced, as the solver has it (SC-06)
    profiled = any(installed_profile(spec) is not None for spec in specs)
    energy = budget.battery_wh * s.soc_pct / 100 if s else budget.battery_wh
    if profiled and s and flows:
        flow, missing = flows[index], s.unserved_w
    elif profiled and not s:
        step = BatteryPool(specs, scene.ambient_c).step(deficit)
        flow, missing = step.flow_w, step.unmet_w
    else:
        flow, missing = model.battery_flow(bus, energy, limit, budget.battery_wh)
    served, heat, conductance = model.thermal_terms(bus, missing)
    reserve = _reserve(energy, limit, deficit)
    if profiled and deficit > 0 and energy:
        reserve = (
            _profile_reserve(specs, deficit, scene.ambient_c)
            if not s or s.soc_pct == 100
            else "Remaining endurance depends on each pack's charge and the power it supplies."
        )
    storage = f"{_n(energy)} Wh" if budget.battery_wh else "No connected storage capacity"
    stored_quantity = "Rated-equivalent charge" if profiled else "Stored energy"
    if samples:
        state = "Nominal" if fault == "None" else escape(fault)
        param = f"At {_n(s.time_min)} min · {state}"
    else:
        param = "Nominal configuration before faults"
    if depth == "Overview":
        body = (
            f"<h2>{param}</h2><p>Equipment requests <b>{_n(bus.demand)} W</b> and "
            f"the generators can supply <b>{_n(bus.generation)} W</b>. {reserve}</p>"
        )
        if s:
            body += (
                f"<p>{stored_quantity} <b>{storage}</b>. Unserved demand <b>{_n(s.unserved_w)} W</b>. "
                f"Equipment-bay temperature <b>{_n(s.temp_c)} °C</b>.</p>"
            )
        else:
            body += (
                "<p>These are static budget figures for the design open in the editor. "
                "Run a systems experiment to inspect temperatures and battery charge over time.</p>"
            )
        if budget.load_w > 0 and not (s and fault == "Generator outage"):
            backup = (
                _profile_reserve(specs, budget.load_w, scene.ambient_c)
                if profiled
                else _reserve(budget.battery_wh, limit, budget.load_w)
            )
            body += f"<h3>If all generation stops at full charge</h3><p>{backup}</p>"
        if mode == "systems":
            body += (
                "<p>As equipment draws power, part of that electrical energy warms the bay. "
                "Passive cooling and powered fans carry heat to the surrounding air.</p>"
            )
        return body

    if depth == "Engineering":
        rows = [
            ("Requested load", f"{_n(bus.demand)} W"),
            ("Available generation", f"{_n(bus.generation)} W"),
            ("Bus margin before storage", f"{_n(-deficit)} W"),
            ("Battery charge / discharge limit", f"{_n(limit)} W"),
            ("Battery flow (+ charging)", f"{_n(flow)} W"),
            (stored_quantity, storage),
            ("Unserved demand", f"{_n(missing)} W"),
        ]
        if mode == "systems":
            rows.extend(
                [
                    ("Power converted to bay heat", f"{_n(heat)} W"),
                    ("Bay conductance to ambient", f"{_n(conductance)} W/K"),
                    ("Thermal capacity", f"{_n(model.THERMAL_CAPACITY_J_K)} J/K"),
                    ("Ambient", f"{_n(scene.ambient_c)} °C"),
                ]
            )
        body = f"<h2>{param}</h2>" + _table(("Quantity", "Value"), rows)
        battery_basis = (
            "Batteries start fully charged. Active packs share bus power in proportion to their power "
            "limits. Profiled packs use scenario ambient as pack temperature."
            if profiled
            else "Connected batteries start fully charged and share a lossless store."
        )
        body += (
            f"<p>{battery_basis} Available power is distributed in proportion to load demand. "
            "All connected generators stop together in a generator "
            "outage. A cooling failure removes both fan draw and fan cooling.</p>"
        )
        return body

    body = (
        f"<h2>Power and energy at the selected state</h2>"
        f"<p>Margin = generation − demand = {_n(bus.generation)} − {_n(bus.demand)} "
        f"= <b>{_n(-deficit)} W</b>.</p>"
        f"<p>Unserved = max(0, demand − generation − battery discharge) = "
        f"max(0, {_n(bus.demand)} − {_n(bus.generation)} − {_n(max(0, -flow))}) "
        f"= <b>{_n(missing)} W</b>.</p>"
    )
    if s and profiled:
        body += (
            f"<p>Charge is the rated-capacity-weighted mean of the pack charge fractions "
            f"and is <b>{_n(s.soc_pct)}%</b> at this sample. At fixed dispatch power, each pack's "
            "fractional depletion is bus Wh drawn divided by that pack's usable Wh at the "
            "dispatched current and ambient temperature. Charging uses the greater of rated "
            "and low-current capacity as the energy required for a full refill.</p>"
        )
    elif s and budget.battery_wh:
        body += (
            f"<p>E = capacity × charge / 100 = {_n(budget.battery_wh)} Wh × "
            f"{_n(s.soc_pct)} / 100 = <b>{_n(energy)} Wh</b>.</p>"
        )
    if not budget.battery_wh:
        body += "<p>Storage capacity is zero. State of charge has no physical percentage for this configuration.</p>"
    body += f"<p>{reserve}</p>"
    if s and index < len(samples) - 1:
        nxt = samples[index + 1]
        minutes = nxt.time_min - s.time_min
        body += f"<h3>Step to the next recorded sample</h3><p>Δt = {_n(minutes)} min."
        if profiled:
            body += f" At the next recorded sample, the combined charge is <b>{_n(nxt.soc_pct)}%</b>.</p>"
        else:
            body += (
                f" E<sub>next</sub> = E + P<sub>battery</sub> Δt / 60 = {_n(energy)} + "
                f"({_n(flow)}) × {_n(minutes)} / 60 = <b>{_n(energy + flow * minutes / 60)} Wh</b>.</p>"
            )
        body += (
            f"<p>Unserved energy in this interval = {_n(missing)} W × {_n(minutes)} min / 60 "
            f"= <b>{_n(missing * minutes / 60)} Wh</b>.</p>"
        )
    elif s:
        body += "<p>This is the final recorded sample.</p>"
    if mode == "systems":
        equilibrium = scene.ambient_c + heat / conductance
        body += (
            f"<h3>Equipment-bay thermal response</h3><p>Served fraction f = "
            f"{_n(served)}. The solver uses zero when no load requests power. "
            f"Heat Q = f Σ(Pᵢ ηᵢ) = <b>{_n(heat)} W</b>, where ηᵢ is each load’s heat fraction.</p>"
            f"<p>Conductance G = {_n(model.PASSIVE_COOLING_W_K)} + f × {_n(bus.cooling)} "
            f"= <b>{_n(conductance)} W/K</b>. The time constant C / G = "
            f"<b>{_n(model.THERMAL_CAPACITY_J_K / conductance)} s</b>.</p>"
            f"<p>T<sub>eq</sub> = T<sub>ambient</sub> + Q / G = {_n(scene.ambient_c)} + "
            f"{_n(heat)} / {_n(conductance)} = <b>{_n(equilibrium)} °C</b>.</p>"
        )
        if s and index < len(samples) - 1:
            seconds = (samples[index + 1].time_min - s.time_min) * 60
            t_next = model.temperature_after(s.temp_c, scene.ambient_c, heat, conductance, seconds)
            body += (
                f"<p>T<sub>next</sub> = T<sub>eq</sub> + (T − T<sub>eq</sub>) exp(−G Δt / C). "
                f"Starting at {_n(s.temp_c)} °C for {_n(seconds)} s gives "
                f"<b>{_n(t_next)} °C</b> at the next recorded time.</p>"
            )
        body += (
            "<p>The bay uses one uniform temperature, fixed ambient and assumed heat-transfer coefficients. "
            "The component library lists the source and operating conditions for each nominal rating. "
            "The calculation uses the installed values, including project overrides.</p>"
        )
    return body


class ModelInspector(QDialog):
    def __init__(
        self,
        project,
        *,
        mode="systems",
        run: model.Run | None = None,
        sample_index: int | None = None,
        parent=None,
    ):
        super().__init__(parent)
        if mode not in TITLES:
            raise ValueError(f"Unknown inspector mode: {mode}")
        self.project = deepcopy(project)
        self.budget = model.analyze(self.project)
        self.mode = mode
        self.samples = tuple(run.samples) if run is not None else ()
        self.battery_flows = run.battery_flows_w if run is not None else ()
        self.battery_warnings = run.battery_warnings if run is not None else ()
        self.setWindowTitle(f"{TITLES[mode]} · Model inspector")
        screen = self.screen().availableGeometry()
        self.resize(min(750, int(screen.width() * 0.92)), min(675, int(screen.height() * 0.86)))
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 13, 16, 12)
        title = label(TITLES[mode], "title")
        title.setWordWrap(True)
        outer.addWidget(title)
        category = "Run snapshot" if run is not None else "Current configuration preview"
        context = f"{category} · {project.name}"
        scenario = self.project.scenario
        # A run never reaches a fault set after it ends, so no sample is the fault's (review finding SC-07).
        late = bool(self.samples) and model.fault_after_run(scenario)
        if self.samples:
            fault = (
                "Nominal"
                if scenario.fault == "None"
                else f"{scenario.fault} at {_n(scenario.fault_min)} min"
            )
            if late:
                fault += " (after the run ends)"
            context += (
                f"\n{fault} · {_n(scenario.duration_min)} min · {_n(scenario.ambient_c)} °C ambient"
            )
        provenance = label(context, "muted")
        provenance.setTextFormat(Qt.PlainText)
        provenance.setWordWrap(True)
        outer.addWidget(provenance)
        self.fault_warning = label(
            f"Warning: {scenario.fault} at {_n(scenario.fault_min)} min is after the run ends at "
            f"{_n(scenario.duration_min)} min, so it does not happen in this run. "
            "The run has no fault sample."
            if late
            else ""
        )
        self.fault_warning.setTextFormat(Qt.PlainText)
        self.fault_warning.setWordWrap(True)
        self.fault_warning.setHidden(not late)
        outer.addWidget(self.fault_warning)
        self.depth_tabs = QTabBar()
        self.depth_tabs.setAccessibleName("Explanation depth")
        self.depth_tabs.setExpanding(False)
        for value in DEPTHS:
            self.depth_tabs.addTab(value)
        outer.addWidget(self.depth_tabs)
        self.time_controls = QWidget()
        controls = QHBoxLayout(self.time_controls)
        controls.setContentsMargins(0, 0, 0, 0)
        controls.addWidget(QLabel("Run time"))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("Recorded run sample")
        self.slider.setRange(0, max(0, len(self.samples) - 1))
        controls.addWidget(self.slider, 1)
        self.time_label = label("", "eyebrow")
        controls.addWidget(self.time_label)
        outer.addWidget(self.time_controls)
        self.time_controls.setVisible(bool(self.samples) and mode != "balance")
        if sample_index is None and self.samples and scenario.fault != "None" and not late:
            sample_index = next(
                (i for i, s in enumerate(self.samples) if s.time_min >= scenario.fault_min), 0
            )
        self.slider.setValue(sample_index or 0)
        self.browser = QTextBrowser()
        self.browser.setAccessibleName("Model explanation")
        self.browser.setOpenLinks(False)
        self.browser.document().setDocumentMargin(15)
        self.browser.document().setDefaultStyleSheet(
            "body {color:#19343f;} h2 {font-size:17pt;color:#155e55;} "
            "h3 {font-size:12pt;color:#194743;} th {background:#dcece8;text-align:left;} "
            "td {background:#f0f5f4;} p {margin-top:7px;margin-bottom:8px;}"
        )
        outer.addWidget(self.browser, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        outer.addWidget(close)
        self.depth_tabs.currentChanged.connect(self._render)
        self.slider.valueChanged.connect(self._scrub)
        self._render()

    def _scrub(self):
        bar = self.browser.verticalScrollBar()
        position = bar.value()
        self._render()
        bar.setValue(position)

    def _render(self):
        depth = DEPTHS[self.depth_tabs.currentIndex()]
        index = self.slider.value()
        if self.samples:
            self.time_label.setText(f"{_n(self.samples[index].time_min)} min")
        if self.mode == "balance":
            body = _balance(self.project, model.mass_properties(self.project), depth)
        else:
            body = _power(
                self.project, self.budget, self.samples, self.battery_flows, index, self.mode, depth
            )
            if self.battery_warnings:
                warnings = "".join(f"<li>{escape(item)}</li>" for item in self.battery_warnings)
                body += f"<h3>Battery data limits during this run</h3><ul>{warnings}</ul>"
        if depth != DEPTHS[0]:
            fingerprint = model.project_fingerprint(self.project)
            body += f"<p>Configuration {fingerprint}, as an exported run names it.</p>"
        self.browser.setHtml(f"<html><body>{body}</body></html>")
