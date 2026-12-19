"""Files in the exact layouts of XFLR5, flow5 and VSPAERO, for the tests of aircraft_polar.py.

Every format string is the tool's own, from the sources that aircraft_polar.py names: Miarex::exportToTextStream,
WPolar::Export, PlanePolar::exportToString and VSPAERO's two blocks that write the .polar file.

    python tests/aircraft_polar_files.py

writes the two synthetic samples in examples/design-tools/, which come from the endurance chain's own drag.
"""

import csv as csv_text
import io
import sys
from dataclasses import replace
from math import pi, sqrt
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))

from aerostudio import aero_lab as aero, aircraft_polar, endurance  # noqa: E402

FIXED_LIFT_SAMPLE = (
    ROOT / "examples" / "design-tools" / "xflr5-synthetic-fixed-lift-plane-polar.txt"
)
VSPAERO_SAMPLE = ROOT / "examples" / "design-tools" / "vspaero-synthetic-aircraft.polar"
FLOW5_SAMPLE = ROOT / "examples" / "design-tools" / "flow5-fixed-lift-plane-polar.txt"


def xflr5(
    rows,
    *,
    kind="speed",
    csv=False,
    version="6.62",
    plane="Test plane",
    polar="T1-15.0 m/s-VLM2",
    speed=15.0,
    unit="m/s",
    beta=True,
    ends="\n",
):
    """An XFLR5 plane polar. rows hold (alpha, CL, CDi, CDv, QInf) and, if given, beta; kind is speed, lift or angle.
    version 6.10 and 6.14 write "Wing name". speed and unit are the header's, as in the tool."""
    wing = version.startswith("6.1")
    text = f"xflr5 v{version}\n\n"
    if csv:
        text += f"{'Wing' if wing else 'Plane'} name :, {plane}\n{'Wing polar' if wing else 'Polar'} name :, {polar}\n"
        text += f"Freestream speed :, {speed:3.1f} {unit}\n\n"  # for every kind of polar
    else:
        text += (
            f"Wing name :        {plane}\nWing polar name :  {polar}\n"
            if wing
            else f"Plane name :        {plane}\nPolar name :        {polar}\n"
        )
        text += {
            "speed": f"Freestream speed : {speed:7.3f} {unit}\n\n\n",
            "angle": "Alpha = 4°\n",
            "lift": "\n",
        }[kind]
    names = ["alpha", *["Beta"] * beta, *"CL CDi CDv CD CY Cl Cm Cn Cni QInf XCP".split()]
    if csv:
        text += ", ".join(names) + "\n"
    else:
        text += (
            "   alpha      Beta       CL          CDi        CDv        CD         CY         Cl         Cm         Cn"
            "        Cni       QInf        XCP\n"
            if beta
            else "   alpha      CL          CDi        CDv        CD         CY         Cl         Cm         Cn        Cni"
            "       QInf        XCP\n"
        )
    for alpha, cl, induced, viscous, qinf, *sideslip in rows:
        cells = [
            f"{alpha:8.3f}",
            *[f"{(sideslip or [0])[0]:8.3f}"] * beta,
            f"{cl:9.6f}",
            f"{induced:9.6f}",
            f"{viscous:9.6f}",
            f"{induced + viscous:9.6f}",
            *[f"{0:9.6f}"] * 5,
            f"{qinf:8.4f}",
            f"{0.05:9.4f}",
        ]
        text += " " + (",  " if csv else "  ").join(cells) + "\n"
    return (text + "\n\n").replace("\n", ends).encode()


FLOW5_PROPERTIES = """Type 2: Fixed lift
Triangles/Uniform doublet densities
Wings as thin surfaces
B.C.: Dirichlet
Lift & drag: in the far field plane
Viscous drag: interpolated from Cl
Viscous loop: disabled
Ref. dimensions = Planform
   Area  =    0.400 m²
   Span  =    2.000 m
   Chord =    0.200 m
Fluid properties:
   ρ =     1.225 kg/m³
   ν = 1.4607e-05 m²/s
Inertia:
   Mass =  3.500 kg
   CoG = (0.060, 0.000, 0.000)m
Flat panel wake:
   Nb. of wake panels = 5
   Length             = 30 x MAC
   Progression factor =    1.10

XNP = d(XCp.Cl)/dCl =     0.10 m
Static margin       = 22.198
Nbr. of data points = 24
"""  # written by flow5 7.58 itself, above the plane's name in the files of a script run


def flow5_names(speed_unit="m/s", mass_unit="kg", force_unit="N"):
    return [
        "Ctrl",
        "α (°)",
        "β (°)",
        "φ (°)",
        "CL",
        "CD",
        "CD_viscous",
        "CD_induced",
        "CY",
        "Cm",
        "Cm_viscous",
        "Cm_pressure",
        "Cl",
        "Cn",
        "Cn_viscous",
        "Cn_pressure",
        "CL/CD",
        "CL^(3/2)/CD",
        "1/sqrt(CL)",
        f"Lift ({force_unit})",
        f"Drag ({force_unit})",
        f"Fx_FF_wind ({force_unit})",
        f"Fy_FF_wind ({force_unit})",
        f"Fz_FF_wind ({force_unit})",
        f"Fx_sum_wind ({force_unit})",
        f"Fy_sum_wind ({force_unit})",
        f"Fz_sum_wind ({force_unit})",
        f"Extra drag ({force_unit})",
        f"Fuse drag ({force_unit})",
        "Cf_Fuse",
        f"Vx ({speed_unit})",
        f"Vz ({speed_unit})",
        f"V ({speed_unit})",
        "Gamma",
        "L (N.m)",
        "M (N.m)",
        "N (N.m)",
        "CPx (m)",
        "CPy (m)",
        "CPz (m)",
        "BM (N.m)",
        "m.g.Vz (W)",
        "Drag x V (W)",
        "Efficiency",
        "XCp.Cl",
        "XNP (m)",
        "Phugoid Freq. (Hz)",
        "Phugoid Damping",
        "Short Period Freq. (Hz)",
        "Short Period Damping Ratio",
        "Dutch Roll Freq. (Hz)",
        "Dutch Roll Damping",
        "Roll Damping",
        "Spiral Damping",
        f"Mass ({mass_unit})",
        "CoG_x (m)",
        "CoG_z (m)",
    ]


def flow5(
    rows,
    *,
    kind="speed",
    separator="  ",
    plane="Test plane",
    polar="T1-15.0 m/s",
    speed=15.0,
    area=0.4,
    density=1.225,
    mass=3.5,
    controls=None,
    masses=None,
    version="7.58",
    properties="",
    **units,
):
    """A flow5 plane polar; separator is two spaces for text, or the user's CSV separator and a space. controls and
    masses give each row's own value, which only control (type 6) and stability (type 7) polars have. properties go
    above the names, as in the files of a script run. Version 7.53 has underscores in its headings, and 7.57 no line
    break after them."""
    text = f"{properties}{plane}\n{polar}\n"
    text += {
        "speed": f"Freestream speed = {speed:.3f} m/s\n\n\n",
        "angle": f"Alpha = {4:.3f}°\n",
        "lift": "\n\n",
    }[kind]
    names = flow5_names(**units)
    for index, name in enumerate(names):
        name = " " * (index == 0) + (name.replace(" ", "_") if version == "7.53" else name)
        text += name + " " * (11 - len(name.encode())) + separator
    text += "\n" * (version != "7.57")
    for i, (alpha, cl, induced, viscous, v, *sideslip) in enumerate(rows):
        lift = density * v * v / 2 * area * cl
        known = {
            "α (°)": alpha,
            "β (°)": (sideslip or [0])[0],
            "CL": cl,
            "CD": induced + viscous,
            "CD_viscous": viscous,
            "CD_induced": induced,
            names[19]: lift,
            names[32]: v,
            names[0]: controls[i] if controls else 0.0,
            names[54]: masses[i] if masses else mass,
            "Cf_Fuse": float("nan"),
        }  # a column that is not used
        text += "".join(f"{known.get(name, 0.0):11.5g}{separator}" for name in names) + "\n"
    return text.encode()


VSPAERO_3_NAMES = (
    "Beta Mach AoA Re/1e6 CL CDo CDi CDtot CDt CDtot_t CS L/D E CFx CFy CFz CMx CMy CMz CMl CMm CMn "
    "FOpt"
).split()
VSPAERO_3_HEADER = (
    "      Beta             Mach             AoA             Re/1e6             CL              CDo              CDi     "
    "        CDtot             CDt            CDtot_t             CS              L/D               E               CFx  "
    "            CFy              CFz              CMx              CMy              CMz              CMl              "
    "CMm              CMn              FOpt \n"
)
VSPAERO_7_NAMES = (
    "Beta Mach AoA Re/1e6 CLo CLi CLtot CDo CDi CDtot CSo CSi CStot L/D E CMox CMoy CMoz CMix CMiy CMiz CMxtot CMytot "
    "CMztot CFox CFoy CFoz CFix CFiy CFiz CFxtot CFytot CFztot CLwtot CDwtot CSwtot CLiw CDiw CSiw CFwxtot CFwytot "
    "CFwztot CFiwx CFiwy CFiwz LoDw Ew StallFactor"
).split()


def vspaero(rows, *, layout="3.41"):
    """A .polar file. rows hold (Re, Mach, alpha, CL, CDo, CDi) and, if given, beta. Layouts: 3.41 (OpenVSP 3.35.0 to
    3.41.1), 7.2.2, and two of published files: old, five decimals without CDt and CDtot_t, and exponents, whose rows
    end with a value that has no heading."""
    if layout == "7.2.2":
        names = VSPAERO_7_NAMES
        text = (
            " " * 68
            + "Surface Integration Forces and Moments -->"
            + " " * 40
            + "Wake Induced Forces -->  \n"
            + " " * 68
            + "Surf-" * 98
            + "Su "
            + "Wake-" * 47
            + "Wake \n"
            + "      "
            + "             ".join(names)
            + " \n"
        )
    elif layout == "3.41":
        names, text = VSPAERO_3_NAMES, VSPAERO_3_HEADER
    else:
        names = [name for name in VSPAERO_3_NAMES if name not in ("CDt", "CDtot_t", "FOpt")]
        text = "  " + "      ".join(names) + " \n"
    form = {"7.2.2": "16.12f", "3.41": "16.12f", "old": "9.5f", "exponents": "13.6E"}[layout]
    for reynolds, mach, alpha, cl, parasite, induced, *beta in rows:
        total = parasite + induced
        known = {
            "Beta": (beta or [0])[0],
            "Mach": mach,
            "AoA": alpha,
            "Re/1e6": reynolds / 1e6,
            "CL": cl,
            "CLi": cl,
            "CLtot": cl,
            "CDo": parasite,
            "CDi": induced,
            "CDtot": total,
            "CDt": induced * 0.9,
            "CDtot_t": parasite + induced * 0.9,
            "L/D": cl / total if total else float("nan"),
            "CDwtot": total * 1.1,
            "E": cl * cl / (pi * 10 * induced) if induced else float("nan"),
        }
        values = [known.get(name, 0.0) for name in names] + [3.8] * (layout == "exponents")
        text += " ".join(f"{value:{form}}" for value in values) + " \n"
    return text.encode()


# The samples: the endurance chain's own drag, its wing with the E387 tunnel data and its parasite drag area.

CASE = endurance.EnduranceCase()
SAMPLE_RECREFS = (90_000, 162_000, 234_000, 306_000, 378_000, 450_000)


def level_flight(case=CASE):
    """(airspeed, drag) at every speed of the chain's sweep that the wing data cover, the slowest first."""
    found = []
    for speed in endurance.SWEEP_SPEEDS_M_S:
        try:
            found.append((speed, endurance.drag(case.wing, speed, case.parasite_drag_area_m2)))
        except endurance.Refused:
            continue
    return found


def fixed_lift_rows(case=CASE):
    """The chain's drag as XFLR5 rows in rising order of angle, with the whole of it as coefficients."""
    rows = []
    for speed, d in reversed(level_flight(case)):
        scale = d.q_pa * case.wing.area_m2
        rows.append(
            (
                d.wing.geometric_alpha_deg,
                d.lift_coefficient,
                d.induced_drag_n / scale,
                (d.profile_drag_n + d.parasite_drag_n) / scale,
                speed,
            )
        )
    return rows


def fixed_lift_sample():
    return xflr5(
        fixed_lift_rows(),
        kind="lift",
        plane="Synthetic sample written for AeroSystems Studio, not XFLR5 output",
        polar="T2-3.5kg-Studio",
    )


def vspaero_rows(recrefs=SAMPLE_RECREFS, case=CASE):
    """The same aircraft at fixed Reynolds numbers, over the wing study's angles."""
    air, rows = aero.atmosphere(0), []
    for reynolds in recrefs:
        speed = reynolds * air.viscosity_pa_s / (air.density_kg_m3 * case.wing.chord_m)
        for half in range(-4, 19):
            try:
                wing = aero.solve(
                    replace(
                        case.wing, speed_m_s=speed, effective_alpha_deg=half / 2, balance_lift=False
                    )
                )
            except ValueError:
                continue
            scale = wing.q_pa * case.wing.area_m2
            rows.append(
                (
                    reynolds,
                    0.0,
                    wing.geometric_alpha_deg,
                    wing.operating_point.cl,
                    wing.profile_drag_n / scale + case.parasite_drag_area_m2 / case.wing.area_m2,
                    wing.induced_drag_n / scale,
                )
            )
    return rows


def vspaero_sample():
    return vspaero(vspaero_rows())


def without_polar_columns(text):
    """Return the pinned single-motor sweep columns. Check the added columns before removing them."""
    names = [f"aircraft_polar_{name}" for name in aircraft_polar.EXPORT_COLUMNS]
    header, *rows = csv_text.reader(io.StringIO(text))
    # Keep the original motor_current_a and total controller_loss_w in the fingerprint.
    # test_drive_limits checks the values of these additional per-device fields.
    drive = [
        "motor_k_per_w",
        "controller_k_per_w",
        "max_motor_c",
        "max_controller_c",
        "max_motor_a",
        "max_controller_a",
        "motor_loss_w",
        "controller_loss_per_device_w",
        "motor_temperature_c",
        "controller_temperature_c",
        "peak_controller_current_a",
        "drive_violations",
        "drive_basis",
    ]
    start = header.index(drive[0])
    if header[start : start + len(drive)] != drive:
        raise AssertionError("unexpected drive limit columns")
    for row in (header, *rows):
        del row[start : start + len(drive)]
    if header.pop() != "motors_count" or any(row.pop() != "1" for row in rows):
        raise AssertionError("the number of motors is not last, or not 1")
    if header[-len(names) :] != names or any(any(row[-len(names) :]) for row in rows):
        raise AssertionError(
            "the aircraft polar's columns are not last, or not empty without a polar"
        )
    out = io.StringIO()
    csv_text.writer(out).writerows(row[: -len(names)] for row in (header, *rows))
    return out.getvalue()


def simple_rows(speed=15.0, cls=(0.1, 0.3, 0.5, 0.7, 0.9, 1.1), parasite=0.02, lift_constant=None):
    """A parabolic polar for XFLR5 and flow5: CD = parasite + 0.04 CL², at one airspeed or at one lift."""
    return [
        (
            10 * cl,
            cl,
            0.04 * cl * cl,
            parasite,
            sqrt(lift_constant / cl) if lift_constant else speed,
        )
        for cl in cls
    ]


if __name__ == "__main__":
    FIXED_LIFT_SAMPLE.write_bytes(fixed_lift_sample())
    VSPAERO_SAMPLE.write_bytes(vspaero_sample())
