"""Build a Windows x64 FMI 2.0 Co-Simulation FMU of Studio's DC feeder bench."""

import argparse
import hashlib
import json
import platform
import subprocess
import sys
import tempfile
import uuid
import zipfile
from dataclasses import asdict
from pathlib import Path
from xml.etree import ElementTree as ET

from . import __version__, dc_feeder
from .atomic_file import atomic_write


MODEL_ID = "aerostudio_dc_feeder"
PROFILE_VERSION = 1
REFERENCE_CASE = dc_feeder.Feeder(
    source_v=12.0,
    rail_v=5.0,
    load_w=9.52,
    efficiency=0.8,
    one_way_m=1.0,
    area_mm2=20 * dc_feeder.COPPER_RESISTIVITY,
    allowed_drop_fraction=0.05,
)
INPUTS = {"source_v": ("V", 8.0, 20.0), "load_w": ("W", 0.0, 30.0)}
OUTPUTS = {
    "loop_ohm": "Ohm",
    "source_a": "A",
    "load_a": "A",
    "converter_input_v": "V",
    "source_w": "W",
    "wire_loss_w": "W",
    "converter_loss_w": "W",
    "minimum_area_mm2": "mm2",
}
DEPENDENCIES = {
    "loop_ohm": "",
    "load_a": "2",
    "converter_loss_w": "2",
}
BASE_UNITS = {
    "V": {"kg": "1", "m": "2", "s": "-3", "A": "-1"},
    "W": {"kg": "1", "m": "2", "s": "-3"},
    "Ohm": {"kg": "1", "m": "2", "s": "-3", "A": "-2"},
    "A": {"A": "1"},
    "mm2": {"m": "2", "factor": "0.000001"},
}
TEMPLATE = Path(__file__).with_name("fmi_feeder.c")


def _json(data) -> bytes:
    return (json.dumps(data, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")


def _profile() -> dict:
    return {
        "profile_version": PROFILE_VERSION,
        "model": "Studio high-voltage DC feeder operating point",
        "reference_case": asdict(REFERENCE_CASE),
        "fixed_units": {
            "rail_v": "V",
            "one_way_m": "m",
            "area_mm2": "mm²",
            "efficiency": "fraction",
            "allowed_drop_fraction": "fraction",
        },
        "input_bounds": {
            name: {"unit": unit, "min": lo, "max": hi} for name, (unit, lo, hi) in INPUTS.items()
        },
        "outputs": OUTPUTS,
        "copper_resistivity_ohm_mm2_per_m": dc_feeder.COPPER_RESISTIVITY,
        "resistivity_temperature_c": dc_feeder.RESISTIVITY_TEMPERATURE_C,
        "source": "docs/dc-feeder.md",
        "copper_evidence": "International Annealed Copper Standard, NBS Circular 31",
        "basis": "Steady, two-conductor copper model with assumed fixed efficiency and no temperature correction.",
        "c_template_sha256": hashlib.sha256(
            TEMPLATE.read_text(encoding="utf-8").encode()
        ).hexdigest(),
    }


def fingerprint() -> str:
    return hashlib.sha256(_json(_profile())).hexdigest()


def _guid(digest: str) -> str:
    return (
        "{"
        + str(
            uuid.uuid5(
                uuid.NAMESPACE_URL, f"https://github.com/essa0044/AeroSystems-Studio/fmi/{digest}"
            )
        )
        + "}"
    )


def binary_member() -> str:
    return f"binaries/win64/{MODEL_ID}.dll"


def model_description() -> bytes:
    digest = fingerprint()
    root = ET.Element(
        "fmiModelDescription",
        {
            "fmiVersion": "2.0",
            "modelName": "AeroSystems Studio DC feeder",
            "guid": _guid(digest),
            "version": str(PROFILE_VERSION),
            "description": f"Static DC feeder bench. Profile SHA-256 {digest}.",
            "generationTool": f"AeroSystems Studio {__version__}",
            "variableNamingConvention": "flat",
            "numberOfEventIndicators": "0",
        },
    )
    ET.SubElement(
        root,
        "CoSimulation",
        {
            "modelIdentifier": MODEL_ID,
            "canHandleVariableCommunicationStepSize": "true",
        },
    )
    units = ET.SubElement(root, "UnitDefinitions")
    for name, exponents in BASE_UNITS.items():
        ET.SubElement(ET.SubElement(units, "Unit", name=name), "BaseUnit", exponents)
    variables = ET.SubElement(root, "ModelVariables")
    for i, (name, (unit, low, high)) in enumerate(INPUTS.items()):
        symbol = ET.SubElement(
            variables,
            "ScalarVariable",
            name=name,
            valueReference=str(i),
            causality="input",
            variability="continuous",
        )
        ET.SubElement(
            symbol,
            "Real",
            unit=unit,
            start=str(getattr(REFERENCE_CASE, name)),
            min=str(low),
            max=str(high),
        )
    for i, (name, unit) in enumerate(OUTPUTS.items(), start=len(INPUTS)):
        symbol = ET.SubElement(
            variables,
            "ScalarVariable",
            name=name,
            valueReference=str(i),
            causality="output",
            variability="continuous",
            initial="calculated",
        )
        ET.SubElement(symbol, "Real", unit=unit)
    structure = ET.SubElement(root, "ModelStructure")
    for name in ("Outputs", "InitialUnknowns"):
        group = ET.SubElement(structure, name)
        for i, field in enumerate(OUTPUTS, start=len(INPUTS) + 1):
            ET.SubElement(
                group, "Unknown", index=str(i), dependencies=DEPENDENCIES.get(field, "1 2")
            )
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def _header() -> str:
    constants = {**asdict(REFERENCE_CASE), "copper_resistivity": dc_feeder.COPPER_RESISTIVITY}
    for name, (_, lo, hi) in INPUTS.items():
        constants[f"{name}_min"] = lo
        constants[f"{name}_max"] = hi
    defines = [f"#define {key.upper()} {value!r}" for key, value in constants.items()]
    return "\n".join([f'#define INSTANCE_GUID "{_guid(fingerprint())}"', *defines, ""])


def export(output: Path, *, headers: Path, compiler: str = "gcc") -> None:
    """Build and atomically write an FMI win64 Co-Simulation archive."""
    if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
        raise ValueError("This exporter builds only on Windows x64.")
    if output.suffix.lower() != ".fmu":
        raise ValueError("Choose an output filename ending in .fmu.")
    headers = headers.resolve()
    if not all(
        (headers / name).is_file()
        for name in ("fmi2Functions.h", "fmi2FunctionTypes.h", "fmi2TypesPlatform.h")
    ):
        raise ValueError("Provide the three official FMI 2.0 C headers in --headers.")
    with tempfile.TemporaryDirectory() as folder:
        build = Path(folder)
        binary = build / f"{MODEL_ID}.dll"
        (build / "bench.h").write_text(_header(), encoding="ascii")
        command = [
            compiler,
            "-m64",
            "-std=c99",
            "-O2",
            "-shared",
            "-static",
            "-DFMI2_BUILDING_DLL",
            "-Wall",
            "-Wextra",
            "-I",
            str(headers),
            "-I",
            str(build),
            str(TEMPLATE),
            "-o",
            str(binary),
        ]
        completed = subprocess.run(
            command, capture_output=True, timeout=60, encoding="utf-8", errors="replace"
        )
        if completed.returncode:
            raise ValueError(f"FMU compiler failed:\n{completed.stderr.strip()[:3000]}")
        evidence = _json({**_profile(), "profile_sha256": fingerprint()})
        with (
            atomic_write(output) as target,
            zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive,
        ):
            archive.writestr("modelDescription.xml", model_description())
            archive.writestr("resources/evidence.json", evidence)
            archive.writestr(binary_member(), binary.read_bytes())


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--headers", type=Path, required=True, help="FMI 2.0.4 headers directory.")
    parser.add_argument("--compiler", default="gcc", help="Path to MinGW-w64 gcc.")
    args = parser.parse_args(argv)
    try:
        export(args.output, headers=args.headers, compiler=args.compiler)
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(f"FMI export: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
