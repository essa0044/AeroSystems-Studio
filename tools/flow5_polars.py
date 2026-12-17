"""Compute polars with your own flow5 and check that Studio reads them. Run it for each new release of flow5.

    python tools/flow5_polars.py path/to/flow5.exe NEW_FOLDER

flow5 runs from an XML script (flow5 -s): its window opens and closes by itself, twice, for a minute or two in all.
Studio's importers then read every polar that flow5 wrote, as text and as CSV, and the drag that Studio interpolates
between the fixed-speed polars is compared with flow5's own fixed-lift polar. The exit code is the number of surprises.

On 2026-12-17 flow5 7.58 wrote two of the samples in examples/design-tools/ this way: txt/output/polars/Sample
aircraft/T2.txt is flow5-fixed-lift-plane-polar.txt, and Foil_polars/NACA 2412/T1-Re0.200-N9.0.txt beside it is
naca2412-flow5-polar.txt.

The sample aircraft has the size of the endurance chain's default one, 3.5 kg on 0.40 m²: a wing of 2.0 m by 0.20 m
with NACA 2412, a tailplane of 0.50 m by 0.12 m and a fin of 0.20 m by 0.12 m with NACA 0009, and no fuselage. The
long aircraft has a wing of 2.5 m by 0.16 m instead. The airfoils follow from the four-digit formula in NACA Report
460 (Jacobs, Ward and Pinkerton, 1933), with a closed trailing edge.
"""

import argparse
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from math import atan, cos, pi, sin, sqrt
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from aerostudio import aero_lab as aero, aircraft_polar, polar_import  # noqa: E402

MASS_KG, AREA_M2 = 3.5, 0.4
SPEEDS_M_S = (9, 12, 16, 22, 30)
REYNOLDS_THOUSANDS = (30, 45, 60, 80, 100, 130, 160, 200, 250, 320, 400, 500, 650, 850, 1100)
AIRFOILS = {"NACA 2412": (0.02, 0.4, 0.12), "NACA 0009": (0, 0, 0.09)}  # camber, place, thickness
PLANES = {"Sample aircraft": (2.0, 0.20), "Long aircraft": (2.5, 0.16)}  # wing span, chord (m)
# The analyses and what Studio makes of each: the kind of polar that it reads, or a part of its refusal.
ANALYSES = {
    **{f"T1-{speed}": ("FIXEDSPEEDPOLAR", aircraft_polar.FIXED_SPEED) for speed in SPEEDS_M_S},
    "T2": ("FIXEDLIFTPOLAR", aircraft_polar.FIXED_LIFT),
    "T2-LLT": ("FIXEDLIFTPOLAR", aircraft_polar.FIXED_LIFT),
    "T2-inviscid": ("FIXEDLIFTPOLAR", "holds no viscous drag"),
    "T3": ("GLIDEPOLAR", aircraft_polar.FIXED_LIFT),  # lift and drag carry the weight together
    "T5": ("BETAPOLAR", "at zero sideslip"),
    "T6": ("CONTROLPOLAR", "as in a control (type 6)"),
    "T7": ("STABILITYPOLAR", "or stability (type 7) polar"),
}
TOLERANCE = 0.01  # of the interpolated drag against flow5's own
LONGEST_RUN_S = 600


def node(tag, *children, **fields):
    """An XML element. Each field becomes a child element with the value as its text."""
    element = ET.Element(tag)
    for name, value in fields.items():
        text = str(value).lower() if isinstance(value, bool) else str(value)
        ET.SubElement(element, name).text = text
    element.extend(children)
    return element


def write(path, root):
    root.set("version", "1.0")
    ET.indent(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="UTF-8", xml_declaration=True)


def airfoil(camber, place, thickness, points=60):
    """(x, y) from the trailing edge over the upper surface and back, with the chord as the unit."""

    def surface(x, side):
        half = (
            5
            * thickness
            * (0.2969 * sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)
        )
        line = slope = 0.0
        if camber:
            part = place if x < place else 1 - place
            line = camber * (1 - ((x - place) / part) ** 2)
            slope = 2 * camber * (place - x) / part**2
        angle = atan(slope)
        return x - side * half * sin(angle), line + side * half * cos(angle)

    xs = [(1 - cos(pi * i / points)) / 2 for i in range(points + 1)]
    return [surface(x, 1) for x in reversed(xs)] + [surface(x, -1) for x in xs[1:]]


def wing(name, kind, position, chord, half_span, foil, panels, *, rx=0, ry=0, two_sided=True):
    sections = [
        node(
            "Section",
            y_position=y,
            Chord=chord,
            x_number_of_panels=panels[0],
            x_panel_distribution="COSINE",
            y_number_of_panels=count,
            y_panel_distribution="INV_EXP",
            Left_Side_FoilName=foil,
            Right_Side_FoilName=foil,
        )
        for y, count in ((0, panels[1]), (half_span, 0))
    ]
    return node(
        "wing",
        node("Sections", *sections),
        Name=name,
        Type=kind,
        Position=position,
        Rx_angle=rx,
        Ry_angle=ry,
        symmetric=True,
        Two_Sided=two_sided,
    )


def analysis(name, kind):
    """One analysis at sea level in the standard atmosphere."""
    air = aero.atmosphere(0)
    speed = name.removeprefix("T1-") if kind == "FIXEDSPEEDPOLAR" else 16
    extra = []
    if kind == "CONTROLPOLAR":
        extra = [
            node("Operating_range", Velocity="12 20", Alpha="0 8", Beta="0 0"),
            node("Inertia_range", Mass="3 4", CoG_x="0.06 0.06", CoG_z="0 0"),
        ]
    fluid = node(
        "Fluid", Viscosity=air.viscosity_pa_s / air.density_kg_m3, Density=air.density_kg_m3
    )
    return node(
        "xflPlanePolar",
        node(
            "Polar",
            node("Reference_Dimensions", Reference_Dimensions="PLANFORM"),
            fluid,
            node("Viscous_Analysis", Is_Viscous_Analysis=name != "T2-inviscid", From_CL=True),
            node("Inertia", Mass=MASS_KG, CoG="0.06, 0, 0"),
            *extra,
            Polar_Name=name,
            Type=kind,
            Method="LLT" if name.endswith("LLT") else "TRIUNIFORM",
            Thin_Surfaces=True,
            Use_plane_inertia=False,
            Fixed_Velocity=speed,
            Fixed_AOA=2,
        ),
    )


def foil_analysis(files, reynolds, sweeps, ncrit=9):
    """The airfoil part of a script: text polars at fixed Reynolds numbers, each sweep "first, last, step" in degrees.

    The points in an airfoil's file are the ends of its panels, and a sweep starts at its first angle. flow5 7.58 also
    reads the settings Repanel_Foils, Foil_Panels and From_Zero, but they change neither.
    """
    foils = node("Foil_Files")
    for name in files:
        ET.SubElement(foils, "Foil_File_Name").text = name
    angles = node("OpPoint_Range", Spec_Alpha=True)
    for sweep in sweeps:
        ET.SubElement(angles, "Alpha").text = sweep
    return node(
        "foil_analysis",
        foils,
        node(
            "Batch_Analysis_Data",
            node(
                "Batch_Range",
                Reynolds=", ".join(map(str, reynolds)),
                NCrit=", ".join(str(ncrit) for _ in reynolds),
                Mach=", ".join("0" for _ in reynolds),
            ),
            Polar_Type="FIXEDSPEEDPOLAR",
            Forced_Top_Transition=1,  # free transition: without these two flow5 trips the flow at the nose
            Forced_Bottom_Transition=1,
        ),
        angles,
        node("Output", make_polars_text_file=True),
        node("Options", Max_XFoil_Iterations=100),
    )


def write_inputs(folder, text_format):
    """The airfoils, aircraft, analyses and script in a folder. Returns the script."""
    for name, shape in AIRFOILS.items():
        path = folder / "airfoils" / f"{name}.dat"
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = "".join(f"{x:10.6f} {y:10.6f}\n" for x, y in airfoil(*shape))
        path.write_text(f"{name}\n{rows}", encoding="ascii")
    for name, (span, chord) in PLANES.items():
        plane = node(
            "Plane",
            node("Inertia", node("Point_Mass", Mass=MASS_KG, coordinates="0.06, 0, 0")),
            wing("Wing", "MAINWING", "0, 0, 0", chord, span / 2, "NACA 2412", (13, 19)),
            wing("Tail", "ELEVATOR", "0.8, 0, 0.05", 0.12, 0.25, "NACA 0009", (7, 9), ry=-1),
            wing(
                "Fin",
                "FIN",
                "0.8, 0, 0.06",
                0.12,
                0.2,
                "NACA 0009",
                (7, 9),
                rx=-90,
                two_sided=False,
            ),
            Name=name,
        )
        write(folder / "aircraft" / f"{name}.xml", node("xflplane", plane))
    for name, (kind, _) in ANALYSES.items():
        write(folder / "analyses" / f"{name}.xml", analysis(name, kind))
    everything = {"Process_All_Files": True}
    script = node(
        "xflscript",
        node(
            "Metadata",
            node(
                "Directories",
                output_dir=(folder / "output").as_posix(),
                foil_files_dir=(folder / "airfoils").as_posix(),
                plane_definition_xml_dir=(folder / "aircraft").as_posix(),
                plane_analysis_xml_dir=(folder / "analyses").as_posix(),
            ),
            project_file_name="polars.fl5",
            polar_text_output_format=text_format,
        ),
        foil_analysis(
            [f"{name}.dat" for name in AIRFOILS],
            [1000 * value for value in REYNOLDS_THOUSANDS],
            ["-8, 15, 0.5"],
        ),
        node(
            "Plane_analysis",
            node("Plane_Definition_Files", **everything),
            node("Plane_Analysis_Files", **everything),
            node(
                "Plane_Analysis_Data",
                T12_Range="-3, 11, 0.5",
                T3_Range="-2, 8, 1",
                T5_Range="-4, 4, 1",
                T6_Range="0, 1, 0.2",
                T7_Range="0, 1, 0.5",
            ),
            node("Plane_Analysis_Output", make_polars_text_file=True),
        ),
    )
    write(folder / "script.xml", script)
    return folder / "script.xml"


def found_in(path, read):
    """What a reader says of a file: its result, or the text of its refusal."""
    try:
        return read(path.read_bytes(), path.name)
    except ValueError as exc:
        return str(exc)


def check_polars(folder, text_format):
    """Print what Studio makes of every file of one run. Returns the surprises in words."""
    surprises = []
    airfoils = sorted((folder / "output" / "polars" / "Foil_polars").rglob(f"*.{text_format}"))
    read = [found_in(path, polar_import.read_polar) for path in airfoils]
    fits = [
        isinstance(item, polar_import.ImportedPolar) and item.airfoil in AIRFOILS
        if text_format == "txt"
        else "export the polar as text" in str(item)  # the CSV of an airfoil polar is refused
        for item in read
    ]
    print(f"{len(airfoils)} airfoil polars as {text_format}: {sum(fits)} as expected")
    if len(airfoils) != len(AIRFOILS) * len(REYNOLDS_THOUSANDS) or not all(fits):
        surprises.append(f"airfoil polars as {text_format}: {read[:1]}")
    for plane in PLANES:
        for name, (_, expected) in ANALYSES.items():
            path = folder / "output" / "polars" / plane / f"{name}.{text_format}"
            found = found_in(path, aircraft_polar.read_file) if path.exists() else "no such file"
            if isinstance(found, aircraft_polar.PolarFile):
                fits = (found.kind, found.plane, found.polar) == (expected, plane, name)
                text = found.describe()
            else:
                fits, text = expected in found, f"refused: {found}"
            print(f"{'  ' if fits else '! '}{plane}, {text}")
            if not fits:
                surprises.append(f"{plane}, {path.name}: {text}")
    return surprises


def compare_drag(folder, text_format):
    """Studio's drag from the fixed-speed polars against flow5's fixed-lift polar of the same aircraft and mass."""
    surprises, air = [], aero.atmosphere(0)
    for plane in PLANES:
        files = [
            folder / "output" / "polars" / plane / f"{name}.{text_format}" for name in ANALYSES
        ]
        files = {path.stem: (path.read_bytes(), path.name) for path in files}
        fixed_lift = aircraft_polar.read_polars([files["T2"]], AREA_M2)
        speeds = aircraft_polar.read_polars([files[f"T1-{v}"] for v in SPEEDS_M_S], AREA_M2)
        errors = []
        for row in fixed_lift.curves[0].rows:
            if SPEEDS_M_S[0] <= row.motion <= SPEEDS_M_S[-1]:
                found = speeds.coefficients(MASS_KG, row.motion, air)
                errors.append((found.cd / row.cd - 1, row.motion))
        worst, speed = max(errors, key=lambda error: abs(error[0]))
        print(
            f"{plane}: {fixed_lift.mass_text()} The drag interpolated between {len(SPEEDS_M_S)} fixed-speed "
            f"polars is within {abs(worst):.2%} of it at {len(errors)} airspeeds (largest at {speed:.1f} m/s)."
        )
        if abs(worst) > TOLERANCE:
            surprises.append(f"{plane}: the interpolated drag is off by {worst:+.2%}")
    return surprises


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("flow5", type=Path, help="the flow5 program")
    parser.add_argument("folder", type=Path, help="a new folder for the inputs and the polars")
    options = parser.parse_args()
    options.folder.mkdir(parents=True)
    surprises = []
    for text_format in ("txt", "csv"):
        folder = options.folder.resolve() / text_format
        script = write_inputs(folder, text_format)
        command = [str(options.flow5.resolve()), "-s", str(script)]
        subprocess.run(command, cwd=folder, timeout=LONGEST_RUN_S, check=True)
        log = (folder / "output" / "polars" / "polars.log").read_text(encoding="utf-8")
        version = re.search(r"flow5 v\S+", log)
        print(f"\n{version[0] if version else 'flow5, version not found'}, {text_format}")
        surprises += check_polars(folder, text_format) + compare_drag(folder, text_format)
    print("\nEverything as expected." if not surprises else "\nSurprises:", *surprises, sep="\n  ")
    return len(surprises)


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
