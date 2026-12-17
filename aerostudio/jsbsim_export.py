"""Portable, source-attributed JSBSim bundles for Studio's two civilian trainers."""

import hashlib
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
from math import isfinite
from pathlib import Path
from urllib.parse import quote

from . import __version__
from .atomic_file import atomic_write
from .flight import KG_PER_LB, MODEL_NAME, TRAINERS

UPSTREAM_VERSION = "1.3.3"
UPSTREAM = f"https://github.com/JSBSim-Team/jsbsim/blob/v{UPSTREAM_VERSION}/"
# Exact public data from the trainer models already shipped with Studio. No caller path,
# cross-airframe coefficient selection or ability to export an arbitrary JSBSim aircraft.
_FILES = {
    MODEL_NAME: {
        "aircraft/c172p/c172p.xml": "0af58c613f7bca7e1d85f4b2e178a4d7b0b14dda6d5f79b38c571d9911187aa4",
        "engine/eng_io320.xml": "0cedc1e356a7a572a175f351a4abb952ba91081219a37dc7192bce3a2181d8c6",
        "engine/prop_75in2f.xml": "6481edf1da940fdea5358913d226c3e25d3e6b8209b4805370258a9a65ca7403",
    },
    "J3Cub": {
        "aircraft/J3Cub/J3Cub.xml": "a0a0a59d7f914243ffa7dd84f4399fdc2b98f78175f39faf030489612ddd7ce5",
        "aircraft/J3Cub/Engines/CM7445 MCCauley.xml": "d4bfad7117da1a0d9ff1825ca63c0d1fbe8317b78e529433f32785af1ed4ce99",
        "aircraft/J3Cub/Engines/Continental A-65-8.xml": "9daad23f6bc1fbeef2cd128484469f154ab8fb3d902b6e786825d7f18df1bcdc",
        "aircraft/J3Cub/Systems/Conventional Controls.xml": "919ea79044bce091fb4668a655de1bbbffba51a3d0b31262fb15d60fc2f0dcdc",
    },
}
_README = """AeroSystems Studio civilian trainer export

Extract into an empty directory. Install JSBSim 1.3.3 separately.
In Python, replace the path with the extracted directory:

    import jsbsim
    sim = jsbsim.FGFDMExec(r"path/to/extracted/directory")
    if not sim.load_model({model!r}):
        raise RuntimeError("Trainer model could not be loaded")

The export includes the references required by this aircraft and the
upstream licence text, not the JSBSim executable. The source and a digest
for each aerodynamic function and table are in provenance.json. The aircraft
retains its upstream documentation and usage notices. It is an educational
simulation model, not an approved flight, design, or certification model.

No initial conditions, telemetry, autopilot, winds, or flight scenario
settings are exported. The C172P uses Studio's single baggage station;
the J-3 Cub retains its stock loading. See provenance.json for the selected load.
"""
_BAGGAGE = re.compile(rb'(<pointmass name="Baggage">\s*<weight unit="LBS">\s*)0(\s*</weight>)')


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _read_model_data(model):
    try:
        import jsbsim
    except ImportError as exc:
        raise RuntimeError("Install the project's JSBSim dependency to export a trainer.") from exc
    if jsbsim.__version__ != UPSTREAM_VERSION:
        raise ValueError(f"Trainer export requires the reviewed JSBSim {UPSTREAM_VERSION} data.")
    root = Path(jsbsim.__file__).resolve().parent
    data = {}
    for rel, expected in _FILES[model].items():
        raw = (root / rel).read_bytes()
        if _sha(raw.replace(b"\r\n", b"\n")) != expected:
            raise ValueError(
                f"JSBSim file {rel} differs from the reviewed version; no aircraft was exported."
            )
        data[rel] = raw
    data["LICENSE.txt"] = (root / "LICENSE.txt").read_bytes()
    return data


def _expression_sha(node):
    xml = ET.canonicalize(ET.tostring(node, encoding="unicode"), strip_text=True)
    return _sha(xml.encode("utf-8"))


def _aerodynamics(root):
    """List named aero expressions; a table or constant belongs to its unchanged upstream expression."""
    section = root.find("aerodynamics")
    if section is None:
        raise ValueError("The reviewed aircraft contains no aerodynamics section.")
    entries = []
    for group in (section, *section.findall("axis")):
        axis = group.get("name") if group.tag == "axis" else None
        for function in group.findall("function"):
            entries.append(
                {
                    "axis": axis,
                    "function": function.attrib["name"],
                    "source_xml_path": [
                        "aerodynamics",
                        *([f"axis:{axis}"] if axis else []),
                        f"function:{function.attrib['name']}",
                    ],
                    "status": "inherited, not independently validated by Studio",
                    "expression_sha256": _expression_sha(function),
                    "lookup_table_sha256": [
                        _expression_sha(table) for table in function.findall(".//table")
                    ],
                }
            )
    if not entries:
        raise ValueError("The reviewed aircraft contains no aerodynamic functions.")
    return entries


def aircraft_zip(aircraft: str, payload_kg: float) -> bytes:
    """Export a reviewed civilian trainer, applying the same baggage load as the Flight workspace."""
    if aircraft not in _FILES:
        raise ValueError("Choose the Cessna 172P or Piper J-3 Cub trainer.")
    if (
        type(payload_kg) not in (int, float)
        or not 0 <= payload_kg <= 54
        or not isfinite(payload_kg)
    ):
        raise ValueError("Choose 0 to 54 kg for the C172P baggage station.")
    if aircraft != MODEL_NAME and payload_kg != 0:
        raise ValueError(
            "The J-3 Cub export retains stock loading; it has no equipment loading station."
        )

    files = _read_model_data(aircraft)
    path = f"aircraft/{aircraft}/{aircraft}.xml"
    source = files[path]
    root = ET.fromstring(source)
    model = TRAINERS[aircraft]
    changed = {"payload_kg": payload_kg, "base_mass_and_inertia": "Unchanged upstream values"}
    if aircraft == MODEL_NAME:
        baggage = root.findall("./mass_balance/pointmass")[model.baggage_pointmass]
        if baggage.get("name") != "Baggage":
            raise ValueError("The reviewed C172P baggage station could not be found.")
        payload_lb = payload_kg / KG_PER_LB
        if payload_kg:
            out, count = _BAGGAGE.subn(
                lambda m: m[1] + repr(payload_lb).encode("ascii") + m[2], source
            )
            if count != 1:
                raise ValueError("The reviewed C172P baggage weight could not be updated.")
            files[path] = out
        changed.update(
            station="Baggage: 95 in aft of datum, y=0 in, z=24 in",
            payload_lb=payload_lb,
            source="Studio Flight workspace equipment or empty-load selection",
        )
    else:
        changed.update(station=None, source="Stock JSBSim J-3 Cub model; no equipment station")

    marker = b"<aerodynamics>"
    if files[path].count(marker) != 1:
        raise ValueError("The reviewed trainer's aerodynamics section could not be identified.")
    note = b"<!-- Aerodynamic terms unchanged from pinned JSBSim; see provenance.json for each expression. -->"
    files[path] = files[path].replace(marker, note + b"\n    " + marker, 1)
    evidence = {
        "format": "aerostudio.jsbsim-trainer.v1",
        "model": aircraft,
        "studio_version": __version__,
        "jsbsim_version": UPSTREAM_VERSION,
        "aircraft_xml": path,
        "aerodynamic_source": model.source,
        "upstream_aircraft_sha256": _sha(source),
        "aerodynamics": _aerodynamics(root),
        "loading": changed,
        "exported_files": {
            rel: {
                "sha256": _sha(raw),
                "upstream": UPSTREAM + quote("COPYING" if rel == "LICENSE.txt" else rel),
            }
            for rel, raw in sorted(files.items())
        },
    }
    files["provenance.json"] = (json.dumps(evidence, indent=2, sort_keys=True) + "\n").encode(
        "utf-8"
    )
    files["README.txt"] = _README.format(model=aircraft).encode("utf-8")
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for rel, raw in sorted(files.items()):
            # Fixed ZIP metadata makes unchanged exports byte-for-byte repeatable.
            info = zipfile.ZipInfo(rel)
            info.create_system = 3
            info.external_attr = 0o644 << 16
            archive.writestr(info, raw, compress_type=zipfile.ZIP_DEFLATED)
    return output.getvalue()


def save_aircraft(path, aircraft: str, payload_kg: float):
    """Write the ZIP atomically, leaving an existing file in place if export fails."""
    data = aircraft_zip(aircraft, payload_kg)
    with atomic_write(path) as output:
        output.write(data)
