"""A JSBSim aircraft from an electric design of the Aerodynamics workspace (roadmap 5.3).

The design is a saved Aerodynamics experiment (aero_experiment.load; its controls hold the endurance case in the
format that aero_codec defines and the airspeed set in Endurance, used as the cruise speed) or the workspace's default
design. bundle() returns a ZIP like jsbsim_export.aircraft_zip(): the aircraft, an electric engine, a propeller, a
README and provenance.json with the experiment file's SHA-256. Every aerodynamic function and table and every mass or
propulsion value names its basis and source, in its XML <description> and in provenance.json:

- measured: what the design holds: its section or whole-aircraft polar, the propeller's CT and CP against J, the mass;
- model: CL(alpha) and the drag build-up of the endurance chain at the cruise Reynolds number, the vortex lattice's
  CL_alpha, neutral point and Cm_alpha (stability.py), and the damping and lateral-directional derivatives;
- assumed: the tail, the CG at a static margin, dihedral, control surfaces, radii of gyration and the motor's power.

trim(), free_flight() and short_period() fly an extracted bundle in JSBSim 1.3.3. docs/jsbsim-airframe.md gives the
equations, the sources and the limits. Pure: no Qt. `python -m aerostudio.jsbsim_airframe (EXPERIMENT.json |
--default) OUT.zip` writes a bundle.
"""

import argparse
import hashlib
import io
import json
import sys
import zipfile
from dataclasses import dataclass, replace
from math import ceil, cos, degrees, isfinite, pi, radians, sin, sqrt, tan
from pathlib import Path
from xml.sax.saxutils import escape

import numpy as np

from . import __version__, aero_codec, aero_experiment, endurance, stability
from . import aero_lab as aero
from .atomic_file import atomic_write

FORMAT = "aerostudio.jsbsim-airframe.v1"
JSBSIM_VERSION = "1.3.3"
MODEL = "studio_electric"
ENGINE = "studio_electric_motor"
PROPELLER = "studio_electric_propeller"
STATIC_MARGIN = 0.10  # CG ahead of the neutral point, as a fraction of the wing MAC
CL_STEP = 0.02  # spacing of the drag tables in the wing's lift coefficient
TRIM_STEP_S = (
    0.5  # JSBSim 1.3.3 marches each engine to a steady state in 0.5 s steps while it trims
)
STEPS_PER_SECOND = 120  # JSBSim's own rate, and the least that a bundle asks for
WINDMILL_STEP = (
    0.05  # advance ratio beyond zero propeller power, the last, assumed row of the propeller tables
)
RPM_SETTLE = 0.5  # what remains of a propeller-speed error after one of JSBSim's trim steps at the cruise point
MARCH_MARGIN = (
    1.1  # propeller inertia over the least that survives the trim's tries of no and full throttle
)
START_TORQUE = (
    2  # the most torque, in cruise torques, with which the propeller is spun up in flight
)
SPIN_UP_S = 6.0  # how long
LAG_LIMIT = 0.35  # JSBSim could not trim some light designs from 0.41 (see _lag)
LEAST_DRAG = 0.005  # drag coefficient without lift that no aircraft betters; a polar may hold a row with none
LBF_N = 4.4482216152605
PSF_PA = 47.88025898033584
FT2_M2 = 0.09290304
HP_W = 745.7  # JSBSim's own watts per horsepower, which its electric engine uses

# Assumed values; SOURCES names where each comes from, and docs/jsbsim-airframe.md lists them.
H_TAIL_VOLUME = 0.50
V_TAIL_VOLUME = 0.04
TAIL_ARM_PER_MAC = 3.2  # wing quarter chord to tail quarter chord, in wing MACs
TAIL_ARM_PER_FUSELAGE = 0.60
H_TAIL_ASPECT_RATIO, H_TAIL_TAPER = 4.0, 0.5
V_TAIL_ASPECT_RATIO, V_TAIL_TAPER = 1.5, 0.5
DIHEDRAL_DEG = 3.0
CONTROL_CHORD = (
    0.30  # elevator and rudder, as a fraction of the tail chord, over the whole tail span
)
AILERON_CHORD = 0.25
AILERON_SPAN = (0.50, 0.90)  # inner and outer ends, as fractions of the semispan
CONTROL_EFFECTIVENESS = 0.5  # tau: the change in angle of attack per unit control deflection
ELEVATOR_DEG = (-28.0, 23.0)
AILERON_DEG = (-20.0, 15.0)
RUDDER_DEG = (-16.0, 16.0)
RADII_OF_GYRATION = (0.25, 0.38, 0.39)  # roll, pitch and yaw, nondimensional
PROPELLER_MASS_KG = 0.028
BLADES = 2

SOURCES = {
    "design": "The design: the wing study and Electric endurance chain inputs of the Aerodynamics workspace",
    "chain": "The Electric endurance chain at the cruise point (aerostudio.endurance), with the chain's own label",
    "lifting line": (
        "aero_lab.solve(): Prandtl's lifting line of the rectangular wing on the chain's section data at the cruise "
        "Reynolds number; alpha = alpha_eff + CL / (pi e AR)"
    ),
    "lattice": (
        "stability.py: one vortex lattice of the wing and the assumed horizontal tail, 32 spanwise by 8 chordwise "
        "panels per surface; linear, inviscid, no fuselage or propeller"
    ),
    "raymer volume": (
        "D. P. Raymer, Aircraft Design: A Conceptual Approach (AIAA), table of tail volume coefficients: "
        "homebuilt aircraft 0.50 horizontal and 0.04 vertical"
    ),
    "c172p": (
        "JSBSim 1.3.3 aircraft/c172p/c172p.xml (Cessna 172P): htailarm 15.7 ft over chord 4.9 ft, a tail arm of "
        "3.2 wing MACs; elevator -28 to +23 deg, aileron -20 to +15 deg, rudder -16 to +16 deg"
    ),
    "raymer tail shape": (
        "Raymer, table of tail aspect and taper ratios for most aircraft: horizontal 3 to 5 and 0.3 to 0.6, "
        "vertical 1.3 to 2.0 and 0.3 to 0.6"
    ),
    "raymer fuselage": "Raymer: the tail arm is about 60 % of the fuselage length for a front-engine aircraft",
    "raymer dihedral": "Raymer, table of dihedral guidelines: an unswept mid wing 2 to 4 deg",
    "raymer controls": (
        "Raymer, control-surface sizing: elevator and rudder chords 25 to 50 % of the tail chord; ailerons from "
        "about 50 to 90 % of the semispan, about a quarter of the wing chord"
    ),
    "nelson tau": (
        "R. C. Nelson, Flight Stability and Automatic Control, 2nd ed. (McGraw-Hill, 1998), flap-effectiveness "
        "chart: tau about 0.5 for a control surface of 25 to 30 % of the surface"
    ),
    "nelson derivatives": (
        "Nelson (1998), tail contributions: CLq = 2 a_t V_H, Cmq = -2 a_t V_H l_t / c, "
        "Cm_alphadot = Cmq d(epsilon)/d(alpha), CY_beta = -a_v S_v / S, Cn_beta = a_v V_V, "
        "Cnr = -2 a_v V_V l_v / b; and the short-period approximation"
    ),
    "strip theory": (
        "Strip theory of an untapered wing, as in B. Etkin and L. D. Reid, Dynamics of Flight: Stability and "
        "Control, 3rd ed. (Wiley, 1996): Clp = -CL_alpha,w / 6, Cl_beta = -CL_alpha,w Gamma / 4, "
        "Cl_da = CL_alpha,w tau c (y2^2 - y1^2) / (S b)"
    ),
    "helmbold": "Helmbold's lift slope of a thin unswept surface (stability.helmbold_lift_slope), fin aspect ratio",
    "roskam radii": (
        "J. Roskam, Airplane Design Part V, nondimensional radii of gyration of single-engine propeller "
        "aircraft, Rx 0.25, Ry 0.38, Rz 0.39, as tabulated in Raymer: Ixx = m (b Rx / 2)^2, "
        "Iyy = m (L Ry / 2)^2, Izz = m ((b + L) / 2 Rz / 2)^2"
    ),
    "propeller mass": (
        "APC Propellers' published weight of a 12x8 thin electric propeller, about 1 oz (28 g), as a uniform "
        "rod across the diameter, I = m D^2 / 12"
    ),
    "uiuc propellers": (
        "J. B. Brandt, R. W. Deters, G. K. Ananda, O. D. Dantsker and M. S. Selig, UIUC Propeller Database, "
        "Vols 1-4, University of Illinois at Urbana-Champaign"
    ),
}


class Refused(ValueError):
    """A design or flight condition that the bundle cannot represent, with the reason in plain words."""


@dataclass(frozen=True)
class Design:
    case: endurance.EnduranceCase
    cruise_speed_m_s: float  # the airspeed set in Endurance
    experiment_sha256: str | None = (
        None  # of the saved experiment file; None for a design built in memory
    )


@dataclass(frozen=True)
class Value:
    name: str
    value: float
    unit: str
    basis: str  # one of endurance.BASES
    source: str

    def text(self):
        unit = f" {self.unit}" if self.unit else ""
        return f"{self.name} = {self.value:.6g}{unit}. Basis: {self.basis}. Source: {self.source}"


def default_design() -> Design:
    """The Aerodynamics workspace's default: the wing study's and chain's defaults with the measured APC 12x8 and its
    diameter, cruising at the default airspeed of Endurance."""
    propeller = endurance.apc_reference_propeller()
    case = endurance.EnduranceCase(propeller=propeller, propeller_diameter_m=propeller.diameter_m)
    return Design(case, float(aero.WingCase().speed_m_s))


def load_design(path) -> Design:
    """The design of a saved Aerodynamics experiment, checked by aero_experiment.load() and aero_codec."""
    raw = Path(path).read_bytes()
    controls = aero_experiment.load(path)["controls"]
    if not isinstance(controls, dict) or not {"case", "chain_speed_m_s"} <= set(controls):
        raise ValueError("The experiment holds no design and airspeed from the Endurance step.")
    case = aero_codec.decode(controls["case"], endurance.EnduranceCase)
    speed = controls["chain_speed_m_s"]
    if type(speed) not in (int, float) or not 1 <= speed <= 60:
        raise ValueError(
            "The airspeed that the experiment sets in Endurance must be between 1 and 60 m/s."
        )
    return Design(case, float(speed), hashlib.sha256(raw).hexdigest())


def _cruise(case, speed):
    """The chain's own cruise point, or a refusal that says which part of the chain refuses it."""
    where = f"{speed:.1f} m/s at {case.wing.altitude_m:,.0f} m"
    try:
        drag = endurance.drag(
            case.wing, speed, case.parasite_drag_area_m2, case.section_polar, case.aircraft_polar
        )
        try:
            endurance.propeller_share(case, drag.total_drag_n, speed, drag.density_kg_m3)
        except endurance.Refused as exc:
            if exc.outside:
                raise Refused(
                    f"The propeller has no data at the advance ratio that the cruise point, {where}, "
                    f"needs. {exc}"
                ) from None
            raise
        return drag, endurance.chain(case, speed)
    except endurance.Refused as exc:
        raise Refused(f"The endurance chain refuses the cruise point, {where}. {exc}") from None


def _lift_curve(case, speed):
    """CL against the wing's geometric angle, from the chain's section data at the cruise Reynolds number."""
    try:
        wing = aero.solve(
            replace(case.wing, speed_m_s=speed, balance_lift=True), case.section_polar
        )
    except ValueError as exc:
        raise Refused(f"The wing study gives no lift curve at the cruise point. {exc}") from None
    efficiency = pi * wing.aspect_ratio * case.wing.span_efficiency
    alpha, lift = [], []
    for point in wing.curve:
        geometric = point.alpha_deg + degrees(point.cl / efficiency)
        if not alpha or geometric > alpha[-1] + 1e-6:  # JSBSim's breakpoints must increase
            alpha.append(float(geometric))
            lift.append(float(point.cl))
    return wing, alpha, lift


def _drag_tables(case, speed, area, top_cl, cruise_cl):
    """Profile and induced drag coefficients against the wing's CL at the cruise speed, from endurance.drag()."""
    q_pa = 0.5 * aero.atmosphere(case.wing.altitude_m).density_kg_m3 * speed**2
    grid = sorted(
        {round(CL_STEP * i, 6) for i in range(1, int(top_cl / CL_STEP) + 1)} | {cruise_cl}
    )
    rows = []
    for cl in grid:
        wing = replace(case.wing, mass_kg=cl * q_pa * area / aero.G)
        try:
            d = endurance.drag(wing, speed, 0.0, case.section_polar, case.aircraft_polar)
        except endurance.Refused:
            continue  # outside the section data or the polar: JSBSim holds the table's ends
        rows.append((float(cl), d.profile_drag_n / (q_pa * area), d.induced_drag_n / (q_pa * area)))
    return rows


def _propeller_rows(case, speed):
    propeller = endurance.GENERIC_PROPELLER if case.propeller is None else case.propeller
    if isinstance(propeller, endurance.ApcPropeller):
        knots, coefficients = propeller.bracket(speed, case.propeller_diameter_m)
        how = "interpolated in shaft speed at the cruise airspeed, as the chain does"
    else:
        knots, coefficients = sorted(propeller.knots()), propeller.coefficients
        how = "as the chain uses it"
    rows = [(float(j), *map(float, coefficients(j))) for j in knots]
    (j0, ct0, cp0), (j1, ct1, cp1) = rows[-2:]
    if cp1 > 0 and cp1 < cp0:  # extend to the windmilling state, where the air turns the propeller
        thrust_slope, power_slope = (ct1 - ct0) / (j1 - j0), (cp1 - cp0) / (j1 - j0)
        for j in (j1 - cp1 / power_slope, j1 - cp1 / power_slope + WINDMILL_STEP):
            rows.append((float(j), ct1 + thrust_slope * (j - j1), cp1 + power_slope * (j - j1)))
    source = f"{propeller.label}; {how}"
    if propeller.basis == "measured":
        source += f". {SOURCES['uiuc propellers']}"
    if len(rows) > len(knots):
        source += (
            f". The last {len(rows) - len(knots)} rows, above J {j1:.3f}, are assumed: the last two data rows "
            "extended in a straight line to zero power and beyond, so that JSBSim's trim can test the throttle from "
            "zero power without the propeller stopping; trimmed flight stays inside the data"
        )
    return propeller, rows, source


def _keeps_turning(inertia, jn, n_rps, js, cps, scale, shaft, max_power):
    """Whether the propeller still turns after the trim's tries of no and full throttle.

    JSBSim's trim marches the propeller speed in TRIM_STEP_S steps at a constant airspeed (jn is J times n, scale is
    rho D^5). With a motor many times stronger than the cruise needs, one step at full throttle can overshoot so far
    that the next one stops the propeller. At rest an electric engine's torque has no limit, so it never recovers."""
    n = n_rps
    for power in (0, max_power, shaft, max_power, 0, shaft):
        for _ in range(60):
            needed = float(np.interp(jn / n, js, cps)) * scale * n**3
            n += (power - needed) / n * TRIM_STEP_S / (4 * pi**2 * inertia)
            if n <= 0:
                return False
    return True


def _lag(cl_de, cm_de, cm_alphadot, rho, area, chord, mass):
    """The pitching moment that the elevator causes through the downwash lag, over the moment it causes directly.

    The elevator's lift accelerates the aircraft, and Cm_alphadot answers with a moment. In flight this only damps. But
    JSBSim's trim takes alphadot from its previous try, so the higher the ratio, the more rounds its search needs, and
    it gives up after a fixed number. Where that happens is a matter of luck: a design can fail at 0.41 and trim at
    0.42. LAG_LIMIT therefore keeps a margin. The ratio goes with the mass of the air around the wing over the
    aircraft's mass, whatever the speed."""
    return abs(cl_de / cm_de * cm_alphadot) * rho * area * chord / (4 * mass)


def _motions(speed, alpha, pitch, sideslip, rates, turning):
    """The matrix of small motions about level flight: the rates of alpha, q, beta, p, r and the bank angle.

    pitch holds Z_alpha, M_alpha, M_q and M_alphadot, sideslip Y, L and N per radian, rates L_p and N_r, and turning the
    propeller's angular momentum over Iyy and Izz: a yaw rate pitches the aircraft, and a pitch rate yaws it."""
    z, m, m_q, m_alphadot = pitch
    y, l_beta, n_beta = sideslip
    return np.array(
        [
            [z / speed, 1, 0, 0, 0, 0],
            [m + m_alphadot * z / speed, m_q + m_alphadot, 0, 0, turning[0], 0],
            [0, 0, y / speed, sin(alpha), -cos(alpha), aero.G / speed],
            [0, 0, l_beta, rates[0], 0, 0],
            [0, -turning[1], n_beta, 0, rates[1], 0],
            [0, 0, 0, 1, tan(alpha), 0],
        ]
    )


def _least_steps(motions):
    """The steps per second below which one of the motions grows in JSBSim, although in flight it decays.

    JSBSim multiplies a motion of eigenvalue s by 1 + s / N in each of N steps per second. That is below 1 in size from
    N = |s|^2 / (-2 Re s). At twice as many steps an oscillation keeps half of its damping, and a motion that only
    decays does not change sign."""
    return max(abs(s) ** 2 / (-2 * s.real) for s in np.linalg.eigvals(motions) if s.real < 0)


def _slope(alpha, lift, at_deg):
    """The lift table's slope per radian at an angle, as JSBSim interpolates it."""
    i = max(0, min(len(alpha) - 2, int(np.searchsorted(alpha, at_deg)) - 1))
    return (lift[i + 1] - lift[i]) / radians(alpha[i + 1] - alpha[i])


def airframe(design: Design, static_margin: float = STATIC_MARGIN) -> dict:
    """Every value, table and check of the bundle, labelled, as provenance.json records it."""
    case, speed = design.case, float(design.cruise_speed_m_s)
    if not (isfinite(static_margin) and 0 < static_margin < 0.5):
        raise ValueError("The static margin must be above 0 and below 0.5 of the wing MAC.")
    if case.motors != 1:
        raise Refused("The bundle holds one motor and propeller; this design has several.")
    drag, chain = _cruise(case, speed)
    wing_case = case.wing
    chord, area, mass = float(wing_case.chord_m), float(wing_case.area_m2), float(wing_case.mass_kg)
    span = area / chord
    plane = case.aircraft_polar
    if plane is not None and abs(plane.area_m2 - area) > 1e-9 * area:
        raise Refused(
            f"The whole-aircraft polar's reference area, {plane.area_m2:g} m², differs from the wing study's "
            f"planform area, {area:g} m². Make them equal, so the lift curve and the polar share one area."
        )
    wing, alpha, lift = _lift_curve(case, speed)
    cruise_cl = float(chain.value("Wing lift coefficient"))
    cruise_alpha = float(wing.geometric_alpha_deg)
    if not alpha[0] <= cruise_alpha <= alpha[-1]:
        raise Refused(
            f"The cruise trim angle, {cruise_alpha:.2f}°, is outside the polar's {alpha[0]:.2f}° to {alpha[-1]:.2f}°."
        )
    top_cl = wing.usable_cl if plane is None else 2.5
    drag_rows = _drag_tables(case, speed, area, top_cl, round(cruise_cl, 6))
    steps = {s.name: s for s in chain.steps}
    rho, q_pa = float(drag.density_kg_m3), float(drag.q_pa)

    # Assumed tail, sized by volume coefficients, and the vortex lattice of the wing and that tail.
    tail_arm = TAIL_ARM_PER_MAC * chord
    h_area = H_TAIL_VOLUME * area * chord / tail_arm
    h_span = sqrt(H_TAIL_ASPECT_RATIO * h_area)
    h_root = 2 * h_area / (h_span * (1 + H_TAIL_TAPER))
    h_tip = H_TAIL_TAPER * h_root
    h_mac = 2 / 3 * (h_root**2 + h_root * h_tip + h_tip**2) / (h_root + h_tip)
    tail_quarter = (
        chord / 4 + tail_arm
    )  # station of the tail's MAC quarter chord, aft of the wing leading edge
    lattice_wing = stability.Surface(span, chord, chord, 0.0, 0.0)
    lattice_tail = stability.Surface(h_span, h_root, h_tip, 0.0, tail_quarter - h_mac / 4)
    lattice = stability.solve((lattice_wing, lattice_tail))
    alone = stability.tail_volume_estimate(lattice_wing, lattice_tail)
    v_area = V_TAIL_VOLUME * area * span / tail_arm
    v_height = sqrt(V_TAIL_ASPECT_RATIO * v_area)
    v_mac_height = v_height / 3 * (1 + 2 * V_TAIL_TAPER) / (1 + V_TAIL_TAPER)
    x_np = lattice.neutral_point_m
    x_cg = x_np - static_margin * chord
    arm = tail_quarter - x_cg  # tail arm from the CG
    v_h, v_v = h_area * arm / (area * chord), v_area * arm / (area * span)
    a_w, a_t = alone.wing_lift_slope_per_rad, alone.tail_lift_slope_per_rad
    a_v = stability.helmbold_lift_slope(V_TAIL_ASPECT_RATIO)
    downwash, tau = alone.downwash_gradient, CONTROL_EFFECTIVENESS
    cm_alpha = lattice.moment_slope_per_rad(x_cg)
    cm_0 = -cm_alpha * radians(cruise_alpha)
    gamma = radians(DIHEDRAL_DEG)
    y1, y2 = (f * span / 2 for f in AILERON_SPAN)
    length = tail_arm / TAIL_ARM_PER_FUSELAGE
    tail_end = tail_quarter - h_mac / 4 + h_root
    nose = tail_end - length
    rx, ry, rz = RADII_OF_GYRATION

    # Propulsion: the design's propeller table at the cruise speed, and the motor's power at the pack's limits.
    propeller, prop_rows, prop_source = _propeller_rows(case, speed)
    diameter = float(case.propeller_diameter_m)
    kv, no_load_a, resistance = endurance.motor_constants(case)
    controller = endurance.controller_efficiency(case)
    cutoff_v = getattr(case.cell_profile, "cutoff_v", None) or endurance.CUTOFF_V
    pack_v = case.series_cells * cutoff_v
    motor_a = controller * case.parallel_cells * endurance.MAX_CELL_CURRENT_A
    max_power = (motor_a - no_load_a) * (pack_v - motor_a * resistance)
    shaft = float(chain.value("Shaft power"))
    if not max_power > shaft:
        raise Refused(
            f"At the pack's limits the motor gives {max_power:.1f} W of shaft power, not the {shaft:.1f} W that "
            "the cruise point needs."
        )
    j, ct, cp = (
        float(chain.value(n)) for n in ("Advance ratio", "Thrust coefficient", "Power coefficient")
    )
    n_rps = float(chain.value("Propeller speed")) / 60
    js, cps = [r[0] for r in prop_rows], [r[2] for r in prop_rows]
    k = max(0, min(len(js) - 2, int(np.searchsorted(js, j)) - 1))
    dcp_dj = (cps[k + 1] - cps[k]) / (js[k + 1] - js[k])
    dq_dn = (
        rho * diameter**5 * n_rps * (3 * cp - j * dcp_dj) / (2 * pi)
    )  # N·m per rev/s, at the cruise point
    rod = PROPELLER_MASS_KG * diameter**2 / 12
    settles = dq_dn * TRIM_STEP_S / (2 * pi * (1 - RPM_SETTLE))
    inertia = max(rod, settles)
    while not _keeps_turning(
        inertia / MARCH_MARGIN,
        speed / diameter,
        n_rps,
        js,
        cps,
        rho * diameter**5,
        shaft,
        max_power,
    ):
        inertia *= 1.05

    # The short-period approximation at the cruise point, from the coefficients JSBSim flies.
    ixx, rx_iyy, izz = (
        mass * (size * radius / 2) ** 2
        for size, radius in ((span, rx), (length, ry), ((span + length) / 2, rz))
    )
    cl_alpha = _slope(alpha, lift, cruise_alpha)
    cd = float(chain.value("Thrust")) / (q_pa * area)
    cm_q = -2 * a_t * v_h * arm / chord
    cm_alphadot = cm_q * downwash
    z_alpha = -q_pa * area * (cl_alpha + cd) / mass
    m_alpha = q_pa * area * chord * cm_alpha / rx_iyy
    m_q = q_pa * area * chord**2 * cm_q / (2 * speed * rx_iyy)
    m_alphadot = q_pa * area * chord**2 * cm_alphadot / (2 * speed * rx_iyy)
    cl_de, cm_de = a_t * tau * h_area / area, -a_t * tau * v_h
    lag = _lag(cl_de, cm_de, cm_alphadot, rho, area, chord, mass)
    if lag > LAG_LIMIT:
        raise Refused(
            f"The aircraft is too light for its wing: {mass:g} kg on {area:g} m². At this altitude JSBSim can trim "
            f"it from {ceil(1000 * mass * lag / LAG_LIMIT) / 1000:g} kg."
        )
    omega = sqrt(z_alpha * m_q / speed - m_alpha)
    zeta = -(m_q + m_alphadot + z_alpha / speed) / (2 * omega)

    cy_beta, cl_p = -a_v * v_area / area, -a_w / 6
    cl_beta = -a_w * gamma / 4 + cy_beta * v_mac_height / span
    cn_beta, cn_r = a_v * v_v, -2 * a_v * v_v * arm / span
    least_steps = _least_steps(
        _motions(
            speed,
            radians(cruise_alpha),
            (z_alpha, m_alpha, m_q, m_alphadot),
            q_pa * area * np.array([cy_beta / mass, span * cl_beta / ixx, span * cn_beta / izz]),
            q_pa * area * span**2 / (2 * speed) * np.array([cl_p / ixx, cn_r / izz]),
            rod * 2 * pi * n_rps / np.array([rx_iyy, izz]),
        )
    )
    # The motions speed up with the airspeed. Level flight ends where the drag without lift takes all the motor's power.
    least_cd = min(row[1] for row in drag_rows) + case.parasite_drag_area_m2 / area
    least_cd = max(least_cd, LEAST_DRAG)
    top_speed = (2 * max_power / (rho * area * least_cd)) ** (1 / 3)
    steps_per_second = STEPS_PER_SECOND * ceil(
        2 * least_steps * top_speed / speed / STEPS_PER_SECOND
    )

    design_source = SOURCES["design"]
    tail_note = f"{SOURCES['raymer volume']}; tail arm {SOURCES['c172p']}"
    rows = [
        # name, value, unit, basis, source
        ("Mass", mass, "kg", "measured", f"Supported mass of the wing study. {design_source}"),
        ("Wing area", area, "m²", "measured", f"Wing study planform area. {design_source}"),
        (
            "Wing chord",
            chord,
            "m",
            "measured",
            f"Wing study chord, the MAC of a rectangular wing. {design_source}",
        ),
        ("Wing span", span, "m", "measured", f"Planform area over chord. {design_source}"),
        ("Cruise speed", speed, "m/s", "measured", f"Airspeed set in Endurance. {design_source}"),
        (
            "Cruise altitude",
            float(wing_case.altitude_m),
            "m",
            "measured",
            f"Wing study altitude. {design_source}",
        ),
        ("Horizontal tail volume", H_TAIL_VOLUME, "", "assumed", SOURCES["raymer volume"]),
        ("Vertical tail volume", V_TAIL_VOLUME, "", "assumed", SOURCES["raymer volume"]),
        (
            "Tail arm",
            tail_arm,
            "m",
            "assumed",
            f"{TAIL_ARM_PER_MAC:g} wing MACs, quarter chord to quarter chord. {SOURCES['c172p']}",
        ),
        ("Horizontal tail area", h_area, "m²", "assumed", f"V_H S c / l_h. {tail_note}"),
        (
            "Horizontal tail span",
            h_span,
            "m",
            "assumed",
            f"Aspect ratio {H_TAIL_ASPECT_RATIO:g}, taper {H_TAIL_TAPER:g}. {SOURCES['raymer tail shape']}",
        ),
        ("Vertical tail area", v_area, "m²", "assumed", f"V_V S b / l_v, l_v = l_h. {tail_note}"),
        (
            "Vertical tail height",
            v_height,
            "m",
            "assumed",
            f"Aspect ratio {V_TAIL_ASPECT_RATIO:g}, taper {V_TAIL_TAPER:g}. {SOURCES['raymer tail shape']}",
        ),
        ("Wing lift slope (lattice)", a_w, "1/rad", "model", f"Wing alone. {SOURCES['lattice']}"),
        (
            "Tail lift slope (lattice)",
            a_t,
            "1/rad",
            "model",
            f"Horizontal tail alone, on its own area. {SOURCES['lattice']}",
        ),
        ("Fin lift slope", a_v, "1/rad", "model", SOURCES["helmbold"]),
        (
            "Downwash gradient at the tail",
            downwash,
            "",
            "model",
            f"Wing-alone lattice, averaged over the tail. {SOURCES['lattice']}",
        ),
        (
            "CL_alpha (lattice, wing and tail)",
            lattice.lift_slope_per_rad,
            "1/rad",
            "model",
            SOURCES["lattice"],
        ),
        ("Neutral point", x_np, "m aft of the wing leading edge", "model", SOURCES["lattice"]),
        (
            "Static margin",
            static_margin,
            "fraction of MAC",
            "assumed",
            "A stated design choice: 10 % MAC unless the caller sets another",
        ),
        (
            "CG",
            x_cg,
            "m aft of the wing leading edge",
            "assumed",
            "Neutral point less the static margin times the MAC",
        ),
        ("Dihedral", DIHEDRAL_DEG, "deg", "assumed", SOURCES["raymer dihedral"]),
        (
            "Elevator and rudder chord",
            CONTROL_CHORD,
            "fraction of tail chord",
            "assumed",
            SOURCES["raymer controls"],
        ),
        (
            "Aileron chord",
            AILERON_CHORD,
            "fraction of wing chord",
            "assumed",
            SOURCES["raymer controls"],
        ),
        (
            "Aileron inner end",
            AILERON_SPAN[0],
            "fraction of semispan",
            "assumed",
            SOURCES["raymer controls"],
        ),
        (
            "Aileron outer end",
            AILERON_SPAN[1],
            "fraction of semispan",
            "assumed",
            SOURCES["raymer controls"],
        ),
        ("Control effectiveness tau", tau, "", "assumed", SOURCES["nelson tau"]),
        (
            "Fuselage length",
            length,
            "m",
            "assumed",
            f"Tail arm / {TAIL_ARM_PER_FUSELAGE:g}. {SOURCES['raymer fuselage']}",
        ),
        ("Ixx", ixx, "kg·m²", "assumed", SOURCES["roskam radii"]),
        ("Iyy", rx_iyy, "kg·m²", "assumed", SOURCES["roskam radii"]),
        (
            "Izz",
            izz,
            "kg·m²",
            "assumed",
            SOURCES["roskam radii"],
        ),
        (
            "Ixz",
            0.0,
            "kg·m²",
            "assumed",
            "Principal axes along the body axes, a symmetric aircraft with no product of inertia",
        ),
        (
            "Cm0",
            cm_0,
            "",
            "assumed",
            f"Tail incidence rigged for zero elevator at the cruise point: Cm0 = -Cm_alpha alpha_cruise, alpha_cruise {cruise_alpha:.3f} deg from the lift table",
        ),
        (
            "Cm_alpha",
            cm_alpha,
            "1/rad",
            "model",
            f"-CL_alpha (x_np - x_cg) / c about the CG. {SOURCES['lattice']}",
        ),
        (
            "CLq",
            2 * a_t * v_h,
            "1/rad",
            "model",
            f"2 a_t V_H, V_H from the CG {v_h:.3f}. {SOURCES['nelson derivatives']}",
        ),
        ("Cmq", cm_q, "1/rad", "model", f"-2 a_t V_H l_t / c. {SOURCES['nelson derivatives']}"),
        (
            "Cm_alphadot",
            cm_alphadot,
            "1/rad",
            "model",
            f"Cmq d(epsilon)/d(alpha), the downwash lag. {SOURCES['nelson derivatives']}",
        ),
        (
            "CY_beta",
            cy_beta,
            "1/rad",
            "model",
            f"-a_v S_v / S, sidewash and fin efficiency 1. {SOURCES['nelson derivatives']}",
        ),
        (
            "Cn_beta",
            cn_beta,
            "1/rad",
            "model",
            f"a_v V_V, fin only: no fuselage. {SOURCES['nelson derivatives']}",
        ),
        (
            "Cnr",
            cn_r,
            "1/rad",
            "model",
            f"-2 a_v V_V l_v / b, fin only. {SOURCES['nelson derivatives']}",
        ),
        (
            "Clp",
            cl_p,
            "1/rad",
            "model",
            f"-CL_alpha,w / 6, the wing. {SOURCES['strip theory']}",
        ),
        (
            "Cl_beta",
            cl_beta,
            "1/rad",
            "model",
            f"-CL_alpha,w Gamma / 4 for the dihedral, less a_v (S_v / S)(z_v / b) for the fin, z_v {v_mac_height:.3f} m. {SOURCES['strip theory']}",
        ),
        (
            "CL_de",
            cl_de,
            "1/rad",
            "assumed",
            f"a_t tau S_h / S. {SOURCES['nelson tau']}",
        ),
        ("Cm_de", cm_de, "1/rad", "assumed", f"-a_t tau V_H. {SOURCES['nelson tau']}"),
        (
            "Cl_da",
            a_w * tau * chord * (y2**2 - y1**2) / (area * span),
            "1/rad",
            "assumed",
            f"{SOURCES['strip theory']}; {SOURCES['nelson tau']}",
        ),
        (
            "CY_dr",
            a_v * tau * v_area / area,
            "1/rad",
            "assumed",
            f"a_v tau S_v / S. {SOURCES['nelson tau']}",
        ),
        ("Cn_dr", -a_v * tau * v_v, "1/rad", "assumed", f"-a_v tau V_V. {SOURCES['nelson tau']}"),
        (
            "Cl_dr",
            a_v * tau * v_area / area * v_mac_height / span,
            "1/rad",
            "assumed",
            f"a_v tau (S_v / S)(z_v / b). {SOURCES['nelson tau']}",
        ),
        (
            "Parasite drag coefficient",
            case.parasite_drag_area_m2 / area,
            "",
            steps["Parasite drag"].basis,
            f"Drag area {case.parasite_drag_area_m2:g} m² over the wing area. {steps['Parasite drag'].source}",
        ),
        (
            "Engine maximum shaft power",
            max_power,
            "W",
            "assumed",
            f"(I - I0)(V - I Rm) at full duty: the pack at its {cutoff_v:.2f} V cutoff per cell ({case.series_cells}S), {endurance.MAX_CELL_CURRENT_A:g} A per cell ({case.parallel_cells}P), controller efficiency {controller:g}, Kv {kv:g} rpm/V, I0 {no_load_a:g} A, Rm {resistance:g} Ω. JSBSim's electric_engine gives this power times the throttle at any speed. {design_source}",
        ),
        (
            "Propeller diameter",
            diameter,
            "m",
            propeller.basis if propeller.basis == "measured" else "assumed",
            f"{propeller.label}. {design_source}",
        ),
        (
            "Propeller blades",
            float(BLADES),
            "",
            "assumed",
            "Two, as on the APC 12x8; JSBSim does not use the count",
        ),
        (
            "Propeller and rotor inertia",
            inertia,
            "kg·m²",
            "assumed",
            f"The largest of three: the propeller as a rod, {rod:.3g} kg·m² ({SOURCES['propeller mass']}); {settles:.3g} kg·m², which leaves {RPM_SETTLE:.0%} of a propeller-speed error after each of JSBSim's {TRIM_STEP_S:g} s trim steps at the cruise point; and what keeps the propeller turning when the trim tries no and full throttle in such steps",
        ),
        (
            "Inertia added for the trim",
            inertia - rod,
            "kg·m²",
            "assumed",
            "The propeller and rotor inertia less the propeller as a rod. Two functions take its gyroscopic moment off the airframe, -I ω r in pitch and I ω q in yaw, so that only the rod's is left",
        ),
    ]
    values = [Value(n, float(v), u, b, s) for n, v, u, b, s in rows]
    lift_source = f"{SOURCES['lifting line']}; section data: {steps['Wing profile drag'].source}"
    tables = [
        {
            "name": "CL",
            "file": "aircraft",
            "columns": ["alpha_deg", "cl"],
            "rows": [list(r) for r in zip(alpha, lift)],
            "basis": "model",
            "source": lift_source,
        },
        {
            "name": "CD profile",
            "file": "aircraft",
            "columns": ["cl", "cd"],
            "rows": [[r[0], r[1]] for r in drag_rows],
            "basis": steps["Wing profile drag"].basis,
            "source": f"endurance.drag() at the cruise speed. {steps['Wing profile drag'].source}",
        },
        {
            "name": "CD induced",
            "file": "aircraft",
            "columns": ["cl", "cd"],
            "rows": [[r[0], r[2]] for r in drag_rows],
            "basis": steps["Induced drag"].basis,
            "source": f"endurance.drag() at the cruise speed. {steps['Induced drag'].source}",
        },
        {
            "name": "C_THRUST",
            "file": "propeller",
            "columns": ["advance_ratio", "ct"],
            "rows": [[r[0], r[1]] for r in prop_rows],
            "basis": propeller.basis,
            "source": prop_source,
        },
        {
            "name": "C_POWER",
            "file": "propeller",
            "columns": ["advance_ratio", "cp"],
            "rows": [[r[0], r[2]] for r in prop_rows],
            "basis": propeller.basis,
            "source": prop_source,
        },
    ]
    return {
        "format": FORMAT,
        "studio_version": __version__,
        "jsbsim_version": JSBSIM_VERSION,
        "model": MODEL,
        "experiment_sha256": design.experiment_sha256,
        "design": {
            "cruise_speed_m_s": speed,
            "altitude_m": float(wing_case.altitude_m),
            "mass_kg": mass,
            "reference_area_m2": area,
            "static_margin_fraction_of_mac": float(static_margin),
        },
        "geometry_m": {
            "cg": [x_cg, 0.0, 0.0],
            "neutral_point": [x_np, 0.0, 0.0],
            "propeller": [nose, 0.0, 0.0],
            "tail_quarter_chord": [tail_quarter, 0.0, 0.0],
        },
        "limits_deg": {
            "elevator": list(ELEVATOR_DEG),
            "aileron": list(AILERON_DEG),
            "rudder": list(RUDDER_DEG),
        },
        "chain_point": {
            "lift_coefficient": cruise_cl,
            "geometric_alpha_deg": cruise_alpha,
            "drag_n": float(chain.value("Thrust")),
            "thrust_n": float(chain.value("Thrust")),
            "advance_ratio": j,
            "speed_rpm": float(chain.value("Propeller speed")),
            "shaft_power_w": shaft,
        },
        "short_period_estimate": {
            "natural_frequency_rad_s": omega,
            "damping_ratio": zeta,
            "formula": (
                "omega^2 = Z_alpha M_q / V - M_alpha, zeta = -(M_q + M_alphadot + Z_alpha / V) / (2 omega); "
                f"CL_alpha {cl_alpha:.4f} /rad, the lift table's slope at the cruise angle; {SOURCES['nelson derivatives']}"
            ),
        },
        "time_step": {
            "steps_per_second": steps_per_second,
            "least_at_cruise": least_steps,
            "top_speed_m_s": top_speed,
            "formula": (
                "least_at_cruise is the largest |s|^2 / (-2 Re s) over the eigenvalues s of the small motions in alpha, "
                "q, beta, p, r and bank at the cruise point: with fewer steps per second, a motion grows in JSBSim that "
                f"decays in flight. The steps are the next multiple of {STEPS_PER_SECOND} above twice that number times "
                "top_speed_m_s over the cruise speed. Level flight cannot be faster than top_speed_m_s: there the profile "
                "and parasite drag alone, at their least, take all of the maximum shaft power"
            ),
        },
        "values": [v.__dict__ for v in values],
        "tables": tables,
        "sources": SOURCES,
    }


def _description(text, indent):
    return f"{indent}<description>{escape(text)}</description>\n"


def _rows(rows, indent):
    return "".join(f"{indent}{'  '.join(f'{x:.7g}' for x in row)}\n" for row in rows)


def _table(variable, rows, indent):
    return (
        f'{indent}<table>\n{indent}  <independentVar lookup="row">{variable}</independentVar>\n'
        f"{indent}  <tableData>\n{_rows(rows, indent + '    ')}{indent}  </tableData>\n{indent}</table>\n"
    )


def _function(name, text, factors, indent="      ", value=None, table=None):
    body = "".join(f"{indent}    <property>{f}</property>\n" for f in factors)
    if value is not None:
        body += f"{indent}    <value>{value:.7g}</value>\n"
    if table is not None:
        body += _table(*table, indent + "    ")
    return (
        f'{indent}<function name="aero/coefficient/{name}">\n{_description(text, indent + "  ")}'
        f"{indent}  <product>\n{body}{indent}  </product>\n{indent}</function>\n"
    )


def _location(name, xyz, indent):
    x, y, z = xyz
    attr = f' name="{name}"' if name else ""
    return (
        f'{indent}<location{attr} unit="M">\n{indent}  <x>{x:.7g}</x>\n{indent}  <y>{y:.7g}</y>\n'
        f"{indent}  <z>{z:.7g}</z>\n{indent}</location>\n"
    )


def _control(channel, name, inputs, limits, output, indent="    "):
    summed = f"fcs/{inputs[1].split('/')[-1].replace('-cmd-norm', '-sum')}"
    lines = "".join(f"{indent}    <input>{i}</input>\n" for i in inputs)
    low, high = limits
    return (
        f'{indent}<channel name="{channel}">\n'
        f'{indent}  <summer name="{summed.split("/")[1].replace("-", " ").title()}">\n{lines}'
        f"{indent}    <clipto>\n{indent}      <min>-1</min>\n{indent}      <max>1</max>\n{indent}    </clipto>\n"
        f"{indent}  </summer>\n"
        f'{indent}  <aerosurface_scale name="{name}">\n{indent}    <input>{summed}</input>\n'
        f"{indent}    <range>\n{indent}      <min>{low:g}</min>\n{indent}      <max>{high:g}</max>\n"
        f"{indent}    </range>\n{indent}    <gain>0.0174533</gain>\n{indent}    <output>{output}</output>\n"
        f"{indent}  </aerosurface_scale>\n{indent}</channel>\n"
    )


def _aircraft_xml(record):
    v = {value["name"]: value for value in record["values"]}
    t = {table["name"]: table for table in record["tables"]}

    def text(name):
        item = v[name]
        return Value(**item).text()

    def number(name):
        return v[name]["value"]

    def table_text(name):
        item = t[name]
        return f"{name} table ({', '.join(item['columns'])}). Basis: {item['basis']}. Source: {item['source']}"

    geometry = record["geometry_m"]
    q, s, b, c = "aero/qbar-psf", "metrics/Sw-sqft", "metrics/bw-ft", "metrics/cbarw-ft"
    cl_wing = "aero/function/CL-wing"
    # In slug ft2 per rpm of propeller speed, so that times rpm and rad/s it is a moment in lbf ft.
    added = number("Inertia added for the trim") / (LBF_N * 0.3048) * 2 * pi / 60
    lift = (
        _function("CL_wing", f"Lift: q S CL(alpha). {table_text('CL')}", [q, s, cl_wing])
        + _function(
            "CLq",
            text("CLq"),
            [q, s, "aero/ci2vel", "velocities/q-aero-rad_sec"],
            value=number("CLq"),
        )
        + _function("CL_de", text("CL_de"), [q, s, "fcs/elevator-pos-rad"], value=number("CL_de"))
    )
    drag = (
        _function(
            "CD_profile", table_text("CD profile"), [q, s], table=(cl_wing, t["CD profile"]["rows"])
        )
        + _function(
            "CD_induced", table_text("CD induced"), [q, s], table=(cl_wing, t["CD induced"]["rows"])
        )
        + _function(
            "CD_parasite",
            text("Parasite drag coefficient"),
            [q, s],
            value=number("Parasite drag coefficient"),
        )
    )
    side = _function(
        "CY_beta", text("CY_beta"), [q, s, "aero/beta-rad"], value=number("CY_beta")
    ) + _function("CY_dr", text("CY_dr"), [q, s, "fcs/rudder-pos-rad"], value=number("CY_dr"))
    roll = (
        _function("Cl_beta", text("Cl_beta"), [q, s, b, "aero/beta-rad"], value=number("Cl_beta"))
        + _function(
            "Clp",
            text("Clp"),
            [q, s, b, "aero/bi2vel", "velocities/p-aero-rad_sec"],
            value=number("Clp"),
        )
        + _function(
            "Cl_da", text("Cl_da"), [q, s, b, "fcs/left-aileron-pos-rad"], value=number("Cl_da")
        )
        + _function("Cl_dr", text("Cl_dr"), [q, s, b, "fcs/rudder-pos-rad"], value=number("Cl_dr"))
    )
    pitch = (
        _function("Cm0", text("Cm0"), [q, s, c], value=number("Cm0"))
        + _function(
            "Cm_alpha", text("Cm_alpha"), [q, s, c, "aero/alpha-rad"], value=number("Cm_alpha")
        )
        + _function(
            "Cmq",
            text("Cmq"),
            [q, s, c, "aero/ci2vel", "velocities/q-aero-rad_sec"],
            value=number("Cmq"),
        )
        + _function(
            "Cm_alphadot",
            text("Cm_alphadot"),
            [q, s, c, "aero/ci2vel", "aero/alphadot-rad_sec"],
            value=number("Cm_alphadot"),
        )
        + _function(
            "Cm_de", text("Cm_de"), [q, s, c, "fcs/elevator-pos-rad"], value=number("Cm_de")
        )
        + _function(
            "Gyro_pitch",
            text("Inertia added for the trim"),
            ["propulsion/engine/propeller-rpm", "velocities/r-rad_sec"],
            value=-added,
        )
    )
    yaw = (
        _function("Cn_beta", text("Cn_beta"), [q, s, b, "aero/beta-rad"], value=number("Cn_beta"))
        + _function(
            "Cnr",
            text("Cnr"),
            [q, s, b, "aero/bi2vel", "velocities/r-aero-rad_sec"],
            value=number("Cnr"),
        )
        + _function("Cn_dr", text("Cn_dr"), [q, s, b, "fcs/rudder-pos-rad"], value=number("Cn_dr"))
        + _function(
            "Gyro_yaw",
            text("Inertia added for the trim"),
            ["propulsion/engine/propeller-rpm", "velocities/q-rad_sec"],
            value=added,
        )
    )
    limits = record["limits_deg"]
    cg = geometry["cg"]
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<fdm_config name="{MODEL}" version="2.0" release="BETA">
  <fileheader>
    <author>AeroSystems Studio {escape(__version__)}</author>
    <description>An electric aircraft generated from an Aerodynamics workspace design. Each function and value states its basis (measured, model or assumed) and source; provenance.json repeats them.</description>
    <limitation>Not validated against flight. Lateral-directional values and control power are model or assumed. The electric engine draws shaft power, not battery current: endurance stays with the Studio chain. No ground handling: the model has no contact points.</limitation>
  </fileheader>
  <metrics>
{_description(text("Wing area"), "    ")}    <wingarea unit="M2">{number("Wing area"):.7g}</wingarea>
{_description(text("Wing span"), "    ")}    <wingspan unit="M">{number("Wing span"):.7g}</wingspan>
{_description(text("Wing chord"), "    ")}    <chord unit="M">{number("Wing chord"):.7g}</chord>
{_description(text("Horizontal tail area"), "    ")}    <htailarea unit="M2">{number("Horizontal tail area"):.7g}</htailarea>
{_description(text("Tail arm"), "    ")}    <htailarm unit="M">{number("Tail arm"):.7g}</htailarm>
{_description(text("Vertical tail area"), "    ")}    <vtailarea unit="M2">{number("Vertical tail area"):.7g}</vtailarea>
{_description(text("Tail arm"), "    ")}    <vtailarm unit="M">{number("Tail arm"):.7g}</vtailarm>
{_description("AERORP at the CG: the pitching moment about the CG is the PITCH functions' sum. " + text("CG"), "    ")}{_location("AERORP", cg, "    ")}{_description("EYEPOINT at the propeller, the nose. " + text("Fuselage length"), "    ")}{_location("EYEPOINT", geometry["propeller"], "    ")}{_description("VRP at the wing root leading edge, the origin of every location here. Basis: assumed. Source: a convention of this generator", "    ")}{_location("VRP", (0.0, 0.0, 0.0), "    ")}  </metrics>
  <mass_balance>
{_description(text("Ixx"), "    ")}    <ixx unit="KG*M2">{number("Ixx"):.7g}</ixx>
{_description(text("Iyy"), "    ")}    <iyy unit="KG*M2">{number("Iyy"):.7g}</iyy>
{_description(text("Izz"), "    ")}    <izz unit="KG*M2">{number("Izz"):.7g}</izz>
{_description(text("Ixz"), "    ")}    <ixz unit="KG*M2">{number("Ixz"):.7g}</ixz>
{_description(text("Mass"), "    ")}    <emptywt unit="KG">{number("Mass"):.7g}</emptywt>
{_description(text("CG"), "    ")}{_location("CG", cg, "    ")}  </mass_balance>
  <ground_reactions>
  </ground_reactions>
  <propulsion>
    <engine file="{ENGINE}">
      <thruster file="{PROPELLER}">
{_description("Propeller at the nose on the thrust line through the CG, turning clockwise seen from behind. " + text("Fuselage length"), "        ")}        <sense>1</sense>
{_location(None, geometry["propeller"], "        ")}        <orient unit="DEG">
          <roll>0</roll>
          <pitch>0</pitch>
          <yaw>0</yaw>
        </orient>
      </thruster>
    </engine>
  </propulsion>
  <flight_control name="{MODEL} controls">
{_control("Pitch", "Elevator Control", ("fcs/elevator-cmd-norm", "fcs/pitch-trim-cmd-norm"), limits["elevator"], "fcs/elevator-pos-rad")}{_control("Roll", "Left Aileron Control", ("fcs/aileron-cmd-norm", "fcs/roll-trim-cmd-norm"), limits["aileron"], "fcs/left-aileron-pos-rad")}{_control("Yaw", "Rudder Control", ("fcs/rudder-cmd-norm", "fcs/yaw-trim-cmd-norm"), limits["rudder"], "fcs/rudder-pos-rad")}  </flight_control>
  <aerodynamics>
    <function name="{cl_wing}">
{_description(table_text("CL"), "      ")}{_table("aero/alpha-deg", t["CL"]["rows"], "      ")}    </function>
    <axis name="LIFT">
{lift}    </axis>
    <axis name="DRAG">
{drag}    </axis>
    <axis name="SIDE">
{side}    </axis>
    <axis name="ROLL">
{roll}    </axis>
    <axis name="PITCH">
{pitch}    </axis>
    <axis name="YAW">
{yaw}    </axis>
  </aerodynamics>
</fdm_config>
"""


def _engine_xml(record):
    power = next(v for v in record["values"] if v["name"] == "Engine maximum shaft power")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<electric_engine name="{ENGINE}">
{_description(Value(**power).text(), "  ")}  <power unit="WATTS">{power["value"]:.7g}</power>
</electric_engine>
"""


def _propeller_xml(record):
    v = {value["name"]: Value(**value) for value in record["values"]}
    t = {table["name"]: table for table in record["tables"]}

    def table(name):
        item = t[name]
        text = f"{name} table ({', '.join(item['columns'])}). Basis: {item['basis']}. Source: {item['source']}"
        return (
            f"{_description(text, '  ')}"
            f'  <table name="{name}" type="internal">\n    <tableData>\n{_rows(item["rows"], "      ")}'
            f"    </tableData>\n  </table>\n"
        )

    return f"""<?xml version="1.0" encoding="UTF-8"?>
<propeller name="{PROPELLER}">
{_description(v["Propeller and rotor inertia"].text(), "  ")}  <ixx unit="KG*M2">{v["Propeller and rotor inertia"].value:.7g}</ixx>
{_description(v["Propeller diameter"].text(), "  ")}  <diameter unit="M">{v["Propeller diameter"].value:.7g}</diameter>
{_description(v["Propeller blades"].text(), "  ")}  <numblades>{BLADES}</numblades>
{_description("gearratio = 1: direct drive, as the endurance chain's motor turns the propeller. Basis: assumed. Source: aerostudio.endurance motor_point()", "  ")}  <gearratio>1</gearratio>
{table("C_THRUST")}{table("C_POWER")}</propeller>
"""


README = """AeroSystems Studio electric aircraft for JSBSim {jsbsim}

Generated from an electric design of the Aerodynamics workspace. Extract into an
empty directory and install JSBSim {jsbsim} separately. In Python:

    import jsbsim
    fdm = jsbsim.FGFDMExec(r"path/to/extracted/directory")
    fdm.load_model("{model}")
    fdm.set_dt(1 / {steps})
    fdm["ic/h-sl-ft"] = {altitude_ft:.6g}
    fdm["ic/vt-fps"] = {speed_fps:.6g}
    fdm["ic/gamma-deg"] = 0
    fdm.run_ic()
    cruise = {throttle:.4f}  # throttle for the cruise shaft power
    for _ in range({spin_up}):  # 6 s: spin the propeller up before trimming
        rpm = max(fdm["propulsion/engine/propeller-rpm"], 0.1)
        fdm["fcs/throttle-cmd-norm"] = cruise * min(1, {torque} * rpm / {rpm:.0f})
        fdm.run()
    fdm["simulation/do_simple_trim"] = 1  # level flight at the design's cruise point

Keep to {steps} steps per second or more. With too few, one of the aircraft's
motions grows at every step until JSBSim gives no numbers at all. That starts
below {least:.0f} steps per second at the cruise point, and earlier at higher speed.
{steps} are enough for full throttle in level flight, with a factor of two to spare.

JSBSim trims an engine in 0.5 s steps from the propeller speed it holds; from
rest, the electric engine's constant power overshoots without end. The throttle
follows the propeller speed because JSBSim puts the engine's power, divided by
the propeller speed, on the airframe as torque: full cruise power from rest
would spin the aircraft about its roll axis, and some designs never recover.
With AeroSystems Studio installed, jsbsim_airframe.trim(directory) does all this.

Each aerodynamic function and table, and each mass and propulsion value, states
its basis (measured, model or assumed) and source in its <description>;
provenance.json repeats them, with the sources, the endurance chain's cruise
point and the experiment file's SHA-256 (null for a design built in memory).
The model is not validated against flight. Lateral-directional values and
control power are model or assumed. JSBSim's electric engine gives shaft power,
not battery current, so endurance stays with the Studio chain. There are no
contact points: the model has no ground handling. See docs/jsbsim-airframe.md.
"""


def _rounded(value):
    """Floats to 7 significant digits, as the XML writes them, in nested lists and dicts."""
    if isinstance(value, float):
        return float(f"{value:.7g}")
    if isinstance(value, dict):
        return {key: _rounded(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_rounded(item) for item in value]
    return value


def _provenance_json(record) -> bytes:
    """provenance.json. Written in full, the floats carried their last bits, which can differ between
    processes: on Windows the command line's bundle once differed from the test's in those digits only."""
    text = json.dumps(_rounded(record), indent=2, sort_keys=True, ensure_ascii=False)
    return (text + "\n").encode("utf-8")


def bundle(design: Design, static_margin: float = STATIC_MARGIN) -> bytes:
    """The ZIP for one design; only experiment_sha256 records where it came from.

    One process gives the same bytes for the same design. Every number is written to 7 significant
    digits, so another process or computer differs only where floating point moves the 7th digit.
    """
    record = airframe(design, static_margin)
    files = {
        f"aircraft/{MODEL}/{MODEL}.xml": _aircraft_xml(record).encode("utf-8"),
        f"engine/{ENGINE}.xml": _engine_xml(record).encode("utf-8"),
        f"engine/{PROPELLER}.xml": _propeller_xml(record).encode("utf-8"),
        "README.txt": README.format(
            jsbsim=JSBSIM_VERSION,
            model=MODEL,
            altitude_ft=record["design"]["altitude_m"] / 0.3048,
            speed_fps=record["design"]["cruise_speed_m_s"] / 0.3048,
            throttle=record["chain_point"]["shaft_power_w"]
            / next(
                v["value"] for v in record["values"] if v["name"] == "Engine maximum shaft power"
            ),
            torque=START_TORQUE,
            rpm=record["chain_point"]["speed_rpm"],
            steps=record["time_step"]["steps_per_second"],
            spin_up=round(SPIN_UP_S * record["time_step"]["steps_per_second"]),
            least=record["time_step"]["least_at_cruise"],
        ).encode("utf-8"),
    }
    record["files"] = {name: hashlib.sha256(raw).hexdigest() for name, raw in sorted(files.items())}
    files["provenance.json"] = _provenance_json(record)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, raw in sorted(files.items()):
            info = zipfile.ZipInfo(name)  # fixed metadata: an unchanged design gives the same bytes
            info.create_system = 3
            info.external_attr = 0o644 << 16
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def save_bundle(path, design: Design, static_margin: float = STATIC_MARGIN):
    """Write the ZIP atomically, leaving an existing file in place if generation fails."""
    data = bundle(design, static_margin)
    with atomic_write(path) as output:
        output.write(data)


@dataclass(frozen=True)
class TrimPoint:
    speed_m_s: float
    altitude_m: float
    alpha_deg: float
    elevator_deg: float
    throttle: float
    lift_coefficient: float
    drag_n: float
    thrust_n: float
    advance_ratio: float
    speed_rpm: float
    shaft_power_w: float


def open_bundle(directory):
    """An FGFDMExec with the extracted bundle loaded, at the bundle's step rate, without output files."""
    import jsbsim

    record = json.loads((Path(directory) / "provenance.json").read_text("utf-8"))
    step = record.get("time_step", {"steps_per_second": STEPS_PER_SECOND})  # not in older bundles
    fdm = jsbsim.FGFDMExec(str(directory))
    fdm.set_debug_level(0)
    if not fdm.load_model(MODEL):
        raise RuntimeError(f"JSBSim could not load {MODEL} from {directory}.")
    fdm.disable_output()
    fdm.set_dt(1 / step["steps_per_second"])
    return fdm


def trim(directory, speed_m_s=None, altitude_m=None):
    """(fdm, TrimPoint): level flight trimmed by JSBSim (simulation/do_simple_trim, full trim) at the design's
    cruise point unless another speed or altitude is given. Refused when level flight needs a lift coefficient beyond
    the lift table, when the trimmed angle is outside it, or when the elevator or throttle is beyond its limits."""
    import jsbsim

    record = json.loads((Path(directory) / "provenance.json").read_text("utf-8"))
    design = record["design"]
    speed = design["cruise_speed_m_s"] if speed_m_s is None else float(speed_m_s)
    altitude = design["altitude_m"] if altitude_m is None else float(altitude_m)
    alpha, lift = zip(*next(t for t in record["tables"] if t["name"] == "CL")["rows"])
    q_pa = 0.5 * aero.atmosphere(altitude).density_kg_m3 * speed**2
    needed = design["mass_kg"] * aero.G / (q_pa * design["reference_area_m2"])
    if not min(lift) < needed < max(lift):
        raise Refused(
            f"At {speed:.1f} m/s and {altitude:,.0f} m level flight needs CL {needed:.3f}, outside the lift table's "
            f"{min(lift):.3f} to {max(lift):.3f}: the trim angle of attack would be outside the polar "
            f"({alpha[0]:.2f}° to {alpha[-1]:.2f}°), where JSBSim holds the table's end values."
        )
    fdm = open_bundle(directory)
    for name, value in {
        "h-sl-ft": altitude / 0.3048,
        "terrain-elevation-ft": (altitude - 100) / 0.3048,
        "lat-geod-deg": 45,
        "long-gc-deg": 0,
        "vt-fps": speed / 0.3048,
        "alpha-deg": record["chain_point"]["geometric_alpha_deg"],
        "psi-true-deg": 0,
        "gamma-deg": 0,
    }.items():
        fdm[f"ic/{name}"] = value
    fdm.run_ic()
    spin_up(fdm, record)
    try:
        fdm["simulation/do_simple_trim"] = 1
    except jsbsim.TrimFailureError as exc:
        raise Refused(f"JSBSim could not trim level flight at {speed:.1f} m/s. {exc}") from None
    point = _point(fdm, speed, altitude)
    if not alpha[0] <= point.alpha_deg <= alpha[-1]:
        raise Refused(
            f"The trim angle of attack, {point.alpha_deg:.2f}°, is outside the polar, {alpha[0]:.2f}° to {alpha[-1]:.2f}°."
        )
    low, high = record["limits_deg"]["elevator"]
    if not low <= point.elevator_deg <= high:
        raise Refused(
            f"The trim elevator, {point.elevator_deg:.1f}°, is beyond its {low:g}° to {high:g}°."
        )
    if point.throttle > 1:
        raise Refused("Level flight needs more than the motor's maximum shaft power.")
    return fdm, point


def spin_up(fdm, record, seconds=SPIN_UP_S):
    """Run the propeller up to speed before trimming, in free flight to the cruise throttle.

    JSBSim's trim marches each engine in 0.5 s steps from the state it holds. From rest, an electric engine's
    constant power meets a propeller whose torque is P / omega with omega near zero, and the steps overshoot without
    end; from near its operating point they settle. The trim then restores the initial conditions, so the flight
    before it leaves no trace but the propeller speed.

    JSBSim puts the engine's power / max(omega, 0.01 rad/s) on the airframe as torque. The cruise power at once, from
    rest, would roll the aircraft at hundreds of rad/s, which some designs do not survive. So the throttle follows the
    propeller speed at START_TORQUE times the cruise torque, as a motor at its current limit does, until it reaches the
    cruise power."""
    chain = record["chain_point"]
    power = next(v["value"] for v in record["values"] if v["name"] == "Engine maximum shaft power")
    cruise = chain["shaft_power_w"] / power
    for _ in range(round(seconds / fdm.get_delta_t())):
        rpm = max(fdm["propulsion/engine/propeller-rpm"], 0.1)  # about JSBSim's 0.01 rad/s
        fdm["fcs/throttle-cmd-norm"] = cruise * min(1, START_TORQUE * rpm / chain["speed_rpm"])
        fdm.run()


def _point(fdm, speed, altitude):
    qbar_pa = fdm["aero/qbar-psf"] * PSF_PA
    area_m2 = fdm["metrics/Sw-sqft"] * FT2_M2
    return TrimPoint(
        speed,
        altitude,
        fdm["aero/alpha-deg"],
        degrees(fdm["fcs/elevator-pos-rad"]),
        fdm["fcs/throttle-pos-norm"],
        fdm["forces/fwz-aero-lbs"]
        * LBF_N
        / (qbar_pa * area_m2),  # wind axes: lift and drag positive
        fdm["forces/fwx-aero-lbs"] * LBF_N,
        fdm["propulsion/engine/thrust-lbs"] * LBF_N,
        fdm["propulsion/engine/advance-ratio"],
        fdm["propulsion/engine/propeller-rpm"],
        fdm["propulsion/engine/power-hp"] * HP_W,
    )


FLIGHT_COLUMNS = (
    "time_s",
    "alpha_rad",
    "q_rad_s",
    "elevator_rad",
    "theta_rad",
    "phi_rad",
    "beta_rad",
    "speed_m_s",
    "altitude_m",
)


def free_flight(fdm, seconds=30.0, doublet=0.05, pulse_s=0.5):
    """Fly on from a trim with an elevator doublet: +doublet of the command for pulse_s, -doublet for pulse_s, then
    hands off. Returns an array with FLIGHT_COLUMNS, one row per step."""
    rows = []
    start = fdm.get_sim_time()
    for _ in range(round(seconds / fdm.get_delta_t())):
        t = fdm.get_sim_time() - start
        fdm["fcs/elevator-cmd-norm"] = (
            doublet if t < pulse_s else -doublet if t < 2 * pulse_s else 0.0
        )
        fdm.run()
        rows.append(
            (
                fdm.get_sim_time() - start,
                fdm["aero/alpha-rad"],
                fdm["velocities/q-rad_sec"],
                fdm["fcs/elevator-pos-rad"],
                fdm["attitude/theta-rad"],
                fdm["attitude/phi-rad"],
                fdm["aero/beta-rad"],
                fdm["velocities/vt-fps"] * 0.3048,
                fdm["position/h-sl-ft"] * 0.3048,
            )
        )
    return np.array(rows)


def short_period(flight, window_s=3.0):
    """(natural frequency in rad/s, damping ratio) of the short period, measured from a free_flight() record: an
    equation-error least-squares fit of alpha' = a11 alpha + a12 q + b1 de and q' = a21 alpha + a22 q + b2 de over
    the first window_s, then the eigenvalues of [[a11, a12], [a21, a22]]."""
    t, alpha, q, elevator = (flight[:, i] for i in range(4))
    keep = t <= window_s
    t, alpha, q, elevator = t[keep], alpha[keep], q[keep], elevator[keep]
    x = np.column_stack((alpha - alpha[0], q - q[0], elevator - elevator[0], np.ones_like(t)))
    a = np.vstack([np.linalg.lstsq(x, np.gradient(y, t), rcond=None)[0][:2] for y in (alpha, q)])
    omega = sqrt(np.linalg.det(a))
    return float(omega), float(-np.trace(a) / (2 * omega))


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="python -m aerostudio.jsbsim_airframe",
        description="Write a JSBSim aircraft from a saved Aerodynamics experiment or the default design.",
    )
    parser.add_argument(
        "experiment", nargs="?", help="a saved Aerodynamics experiment (.aero or .json)"
    )
    parser.add_argument("output", help="the ZIP to write")
    parser.add_argument(
        "--default", action="store_true", help="use the Aerodynamics workspace's default design"
    )
    parser.add_argument(
        "--static-margin",
        type=float,
        default=STATIC_MARGIN,
        help="CG ahead of the neutral point, fraction of MAC",
    )
    args = parser.parse_args(argv)
    if (args.experiment is None) != args.default:
        parser.error("give either EXPERIMENT.json or --default")
    try:
        design = default_design() if args.default else load_design(args.experiment)
        save_bundle(args.output, design, args.static_margin)
    except (OSError, ValueError) as exc:
        print(f"Not written: {exc}", file=sys.stderr)
        return 1
    record = airframe(design, args.static_margin)
    point = record["chain_point"]
    print(
        f"Wrote {args.output}: cruise {record['design']['cruise_speed_m_s']:g} m/s, CL {point['lift_coefficient']:.3f}, "
        f"drag {point['drag_n']:.2f} N, {point['speed_rpm']:.0f} rpm, shaft power {point['shaft_power_w']:.1f} W."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
