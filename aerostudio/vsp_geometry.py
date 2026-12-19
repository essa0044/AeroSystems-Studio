"""Read saved OpenVSP planform references and an optional Mass Properties text export.

Only direct parameters on a named Wing are used. Length and mass units come from the user.
The supported XML and report fields are documented in docs/openvsp-geometry.md.
"""

import hashlib
import re
import xml.etree.ElementTree as ET
from dataclasses import asdict, dataclass, fields
from math import isclose, isfinite

MAX_XML_BYTES = 8 * 1024 * 1024
MAX_REPORT_BYTES = 1024 * 1024
MAX_ELEMENTS = 150_000
MAX_DEPTH = 64
MAX_WINGS = 64
LENGTH_M = {"m": 1.0, "mm": 0.001, "cm": 0.01, "ft": 0.3048, "in": 0.0254}
MASS_KG = {"kg": 1.0, "g": 0.001, "lbm": 0.45359237, "slug": 0.45359237 * 9.80665 / 0.3048}
NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")
MAC_SAVED = "saved MAC"
MAC_SECTIONS = "trapezoidal planform MAC"


def _require(condition, explanation):
    if not condition:
        raise ValueError(explanation)


def _unit(values, key):
    _require(isinstance(key, str) and key in values, f"Choose a unit from {', '.join(values)}.")
    return values[key]


def _name(value):
    return (
        isinstance(value, str) and 0 < len(value) <= 255 and value.strip() and value.isprintable()
    )


def _source(name, digest):
    _require(_name(name) and not re.search(r"[/\\]", name), "Invalid source file name.")
    _require(
        isinstance(digest, str) and re.fullmatch("[a-f0-9]{64}", digest),
        "Invalid OpenVSP source SHA-256.",
    )


def _value(value, positive=True):
    _require(
        type(value) in (float, int) and -1e12 <= value <= 1e12 and (not positive or value > 0),
        "An OpenVSP dimension, mass or coordinate is invalid.",
    )


@dataclass(frozen=True)
class MassProperties:
    source_name: str
    source_sha256: str
    length_unit: str
    mass_unit: str
    mass_kg: float
    cg_x_m: float
    cg_y_m: float
    cg_z_m: float

    def __post_init__(self):
        _source(self.source_name, self.source_sha256)
        _unit(LENGTH_M, self.length_unit)
        _unit(MASS_KG, self.mass_unit)
        _value(self.mass_kg)
        for coordinate in (self.cg_x_m, self.cg_y_m, self.cg_z_m):
            _value(coordinate, positive=False)


@dataclass(frozen=True)
class Reference:
    source_name: str
    source_sha256: str
    version: int
    wing_id: str
    wing_name: str
    length_unit: str
    area_m2: float
    span_m: float
    mac_m: float
    mac_basis: str
    mass: MassProperties | None = None
    apply_mass: bool = False

    def __post_init__(self):
        _source(self.source_name, self.source_sha256)
        _unit(LENGTH_M, self.length_unit)
        _require(
            type(self.version) is int and self.version in (4, 5), "Unsupported OpenVSP XML version."
        )
        _require(_name(self.wing_id) and _name(self.wing_name), "Invalid OpenVSP wing name or ID.")
        _require(self.mac_basis in (MAC_SAVED, MAC_SECTIONS), "Unknown MAC source.")
        for value in (self.area_m2, self.span_m, self.mac_m):
            _value(value)
        _value(self.chord_m)
        _require(
            self.mass is None
            or isinstance(self.mass, MassProperties)
            and self.mass.length_unit == self.length_unit,
            "The mass report must use the model's length unit.",
        )
        _require(
            type(self.apply_mass) is bool and (not self.apply_mass or self.mass is not None),
            "A mass report is required to apply the imported mass.",
        )

    @property
    def chord_m(self):
        return self.area_m2 / self.span_m

    def summary(self):
        text = (
            f"OpenVSP reference · {self.wing_name} ({self.wing_id}) · {self.source_name} "
            f"({self.length_unit}) · SHA-256 {self.source_sha256[:12]}\n"
            f"Area {self.area_m2:.6g} m² · span {self.span_m:.6g} m · "
            f"{self.mac_basis} {self.mac_m:.6g} m"
        )
        if m := self.mass:
            use = "applied at import" if self.apply_mass else "reference only"
            text += (
                f"\n{m.source_name} ({m.mass_unit}) · SHA-256 {m.source_sha256[:12]} · "
                f"{m.mass_kg:.6g} kg ({use})\nCG in OpenVSP coordinates (x, y, z) "
                f"({m.cg_x_m:.6g}, {m.cg_y_m:.6g}, {m.cg_z_m:.6g}) m · reference only"
            )
        return text


def encode(reference: Reference | None) -> dict | None:
    return None if reference is None else asdict(reference)


def decode(data) -> Reference | None:
    """Reopen recorded SI inputs and source identities without reading any path."""
    if data is None:
        return None
    _require(
        isinstance(data, dict) and set(data) == {f.name for f in fields(Reference)},
        "Invalid OpenVSP reference.",
    )
    values = data.copy()
    if (mass := data["mass"]) is not None:
        _require(
            isinstance(mass, dict) and set(mass) == {f.name for f in fields(MassProperties)},
            "Invalid OpenVSP mass properties.",
        )
        values["mass"] = MassProperties(**mass)
    return Reference(**values)


def _text(raw, limit):
    _require(0 < len(raw) <= limit, f"Choose a non-empty OpenVSP file of at most {limit:,} bytes.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        raise ValueError("OpenVSP files must use UTF-8 text.") from exc
    _require("\x00" not in text, "Unexpected null character in OpenVSP file.")
    return text


class _Tree(ET.TreeBuilder):
    depth = count = 0

    def doctype(self, name, pubid, system):
        raise ValueError("XML document types and external entities are unsupported.")

    def start(self, tag, attrs):
        self.depth += 1
        self.count += 1
        _require(
            self.depth <= MAX_DEPTH and self.count <= MAX_ELEMENTS,
            "The OpenVSP XML is too large or deeply nested.",
        )
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def _one(parent, tag):
    nodes = parent.findall(tag)
    _require(len(nodes) == 1, f"Expected exactly one {tag} in the OpenVSP file.")
    return nodes[0]


def _number(text, label):
    _require(
        len(text) <= 48 and NUMBER.fullmatch(text) and isfinite(float(text)),
        f"Invalid OpenVSP {label}.",
    )
    return float(text)


def _parameter(node, name, positive=True):
    value = _number(_one(node, name).get("Value", ""), name)
    _require(not positive or value > 0, f"{name} must be positive.")
    return value


def _sections(geom):
    """The parameters of each station, and the span, root and tip chord of each panel. The first
    cross-section is the root station. Each subsequent station ends one panel."""
    surface = _one(_one(geom, "WingGeom"), "XSecSurf")
    stations = [_one(_one(s, "ParmContainer"), "XSec") for s in surface.findall("XSec")]
    _require(len(stations) >= 2, "The wing has no usable cross-sections.")
    panels = []
    for data in stations[1:]:
        width = _parameter(data, "Span")
        root, tip = (_parameter(data, key, False) for key in ("Root_Chord", "Tip_Chord"))
        _require(
            min(root, tip) >= 0 and root + tip > 0,
            "Root_Chord and Tip_Chord must not be negative or both zero.",
        )
        panels.append((width, root, tip))
    return stations, panels


def _check_totals(panels, area, span):
    panel_area = sum(width * (root + tip) / 2 for width, root, tip in panels)
    panel_span = sum(width for width, _, _ in panels)
    # Match either one side or a mirrored pair to both totals, never double a saved total.
    _require(
        any(
            isclose(panel_area * k, area, rel_tol=1e-6)
            and isclose(panel_span * k, span, rel_tol=1e-6)
            for k in (1, 2)
        ),
        "The wing sections disagree with TotalArea or TotalSpan. Open the model in OpenVSP and "
        "save it again.",
    )


def _section_mac(stations, panels):
    modes = ("InLEMode", "OutLEMode", "InTEMode", "OutTEMode")
    _require(
        all(_parameter(data, key, False) == 0 for data in stations for key in modes),
        "Blended wing sections require a saved MAC.",
    )
    _require(
        all(isclose(b[1], a[2], rel_tol=1e-6) for a, b in zip(panels, panels[1:])),
        "Wing chords do not meet at a section boundary.",
    )
    integral = sum(width * (r * r + r * t + t * t) / 3 for width, r, t in panels)
    return integral / sum(width * (r + t) / 2 for width, r, t in panels)


def read_wings(raw: bytes, name: str, length_unit: str) -> tuple[Reference, ...]:
    """Read planform totals from Wing Geoms only. No script, analysis or link is executed."""
    scale = _unit(LENGTH_M, length_unit)
    text = _text(raw, MAX_XML_BYTES)
    try:
        root = ET.fromstring(text, parser=ET.XMLParser(target=_Tree()))
    except ET.ParseError as exc:
        raise ValueError(f"Invalid OpenVSP XML. {exc}") from exc
    _require(root.tag == "Vsp_Geometry", "Expected an OpenVSP .vsp3 design.")
    version = _one(root, "Version").text
    _require(version in ("4", "5"), "Only OpenVSP XML versions 4 and 5 are supported.")
    digest = hashlib.sha256(raw).hexdigest()
    wings = []
    for geom in _one(root, "Vehicle").findall("Geom"):
        base = _one(geom, "GeomBase")
        if _one(base, "TypeName").text != "Wing":
            continue
        _require(len(wings) < MAX_WINGS, f"Choose a model with at most {MAX_WINGS} wings.")
        params = _one(geom, "ParmContainer")
        identifier = _one(params, "ID").text
        _require(all(w.wing_id != identifier for w in wings), "Duplicate OpenVSP wing ID.")
        dimensions = _one(params, "WingGeom")
        area = _parameter(dimensions, "TotalArea")
        span = _parameter(dimensions, "TotalSpan")
        stations, panels = _sections(geom)
        _check_totals(panels, area, span)
        if dimensions.find("MAC") is not None:
            mac, basis = _parameter(dimensions, "MAC"), MAC_SAVED
        else:
            mac, basis = _section_mac(stations, panels), MAC_SECTIONS
        wings.append(
            Reference(
                name,
                digest,
                int(version),
                identifier,
                _one(params, "Name").text,
                length_unit,
                area * scale**2,
                span * scale,
                mac * scale,
                basis,
            )
        )
    _require(wings, "The OpenVSP file contains no Wing geometry.")
    return tuple(wings)


def read_mass_properties(raw: bytes, name: str, length_unit: str, mass_unit: str) -> MassProperties:
    """Check the main Mass Properties summary against the repeated totals in OpenVSP's report."""
    length, weight = _unit(LENGTH_M, length_unit), _unit(MASS_KG, mass_unit)
    lines = [line.strip() for line in _text(raw, MAX_REPORT_BYTES).splitlines() if line.strip()]
    _require(
        lines and lines[0] == "...Mass Properties..." and lines.count(lines[0]) == 1,
        "Choose one OpenVSP Mass Properties report without mesh warnings.",
    )

    def numbers(label, count):
        rows = [line[: -len(label)].split() for line in lines if line.endswith(label)]
        _require(
            len(rows) == 1 and len(rows[0]) == count, f"Expected one {label} in the mass report."
        )
        return [_number(v, label) for v in rows[0]]

    (mass,) = numbers("Total Mass", 1)
    _require(mass > 0, "The OpenVSP report must give a positive total mass.")
    cg = numbers("Center of Gravity", 3)
    totals = [line.split()[1:] for line in lines if line.startswith(("Totals\t", "Totals "))]
    _require(
        len(totals) == 1 and len(totals[0]) == 11, "Missing or ambiguous Mass Properties totals."
    )
    values = [_number(v, "total") for v in totals[0]]
    _require(
        all(isclose(a, b, abs_tol=1e-10, rel_tol=1e-10) for a, b in zip([mass, *cg], values[:4])),
        "The mass report summary and totals disagree.",
    )
    return MassProperties(
        name,
        hashlib.sha256(raw).hexdigest(),
        length_unit,
        mass_unit,
        mass * weight,
        *(x * length for x in cg),
    )
