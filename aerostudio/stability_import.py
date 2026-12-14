"""Stability results from design tools and the neutral point they give (roadmap item 4.3, part 1).

read_stability() reads two text outputs into a StabilityResult, each layout taken from the tool's own source
(docs/design-tool-imports.md):

- AVL's stability-derivative output, written by the ST command of its OPER menu: subroutines DERMATS and OUTTOT
  in src/aoutput.f of AVL 3.32 (github.com/RobotLocomotion/avl at b67837fa737afdf7a56655b044242619246b3ada).
- VSPAERO's <case>.stab file: CalculateStabilityDerivatives() in src/vsp_aero/Solver/vspaero.C and
  VSP_SOLVER::WriteCaseHeader() in VSP_Solver.C of VSPAERO 7.2.2 (github.com/OpenVSP/OpenVSP at
  db456f703b28991c9fe269a393a297ef12c030aa, OpenVSP 3.57.1).

Neither file states the tool version or the length unit, so Configuration → Import neutral point… asks for them.
Both tools measure X aft, so a Studio station is origin_station_m + X × metres per unit. The project saves the
import as one optional field, record(); from_record() checks it. Nothing here enters simulate().
"""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from dataclasses import asdict, dataclass, fields, replace
from pathlib import Path

from . import model, stability

MAX_BYTES = 2_000_000
UNITS = {"m": 1.0, "cm": 0.01, "mm": 0.001, "in": 0.0254, "ft": 0.3048}  # metres per unit, exact by definition
TOOLS = ("AVL", "VSPAERO")
METHODS = ("reported", "derived")
REFERENCE_LABEL = {"AVL": "Xref", "VSPAERO": "Xcg_"}  # the moment reference X each tool prints
MAX_MACH = 0.3  # above this, compressibility changes the derivatives; Studio's own lattice is incompressible
MAX_ALPHA_DEG = 10.0  # beyond this, a light aircraft's wing nears stall and linear derivatives stop holding
MAX_BETA_DEG = 5.0
REFERENCE_TOLERANCE = 0.05  # reference area, chord and span against the synthetic wing, as a fraction
NEUTRAL_POINT_TOLERANCE = 0.001  # reported against derived neutral point, as a fraction of the reference chord
MAX_TEXT = 300
_REFUSED = {"Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp"}
_REQUIRED = ("area", "chord", "span", "xref", "mach", "alpha", "beta", "cl", "cla", "cma")

AVL_HEADER = "Vortex Lattice Output -- Total Forces"  # OUTTOT, FORMAT 201
AVL_DERIVATIVES = "Stability-axis derivatives..."  # DERMATS, FORMAT 7004
_AVL_LABELS = {"area": "Sref =", "chord": "Cref =", "span": "Bref =", "xref": "Xref =", "mach": "Mach  =",
               "alpha": "Alpha =", "beta": "Beta  =", "cl": "CLtot =", "cla": "CLa =", "cma": "Cma =",
               "xnp": "Neutral point  Xnp ="}
_AVL_KEYS = {"Sref": "area", "Cref": "chord", "Bref": "span", "Xref": "xref", "Mach": "mach", "Alpha": "alpha",
             "Beta": "beta", "CLtot": "cl", "CLa": "cla", "Cma": "cma"}
_AVL_VALUE = re.compile(r"(?<![\w'])(Sref|Cref|Bref|Xref|Mach|Alpha|Beta|CLtot|CLa|Cma) *= *(\S+)")
_AVL_NEUTRAL_POINT = re.compile(r"Neutral point +Xnp *= *(\S+)")  # DERMATS, FORMAT 8401
_VSP_LABELS = {"area": "Sref_", "chord": "Cref_", "span": "Bref_", "xref": "Xcg_", "mach": "Mach_", "alpha": "AoA_",
               "beta": "Beta_", "cl": "CL (Total)", "cla": "CL (Alpha)", "cma": "CMm (Alpha)", "xnp": "X_np"}
_VSP_HEADER = {"Sref_": "area", "Cref_": "chord", "Bref_": "span", "Xcg_": "xref", "Mach_": "mach",
               "AoA_": "alpha", "Beta_": "beta"}


@dataclass(frozen=True)
class StabilityResult:
    """One stability run as the tool wrote it: X aft, in the tool's frame and length unit; derivatives per radian."""

    tool: str  # "AVL" or "VSPAERO"
    tool_version: str  # "" when the file does not state it, as neither format does
    title: str  # AVL's configuration title; VSPAERO writes none
    run_case: str  # AVL's run case; VSPAERO's case name, which is the .stab file's stem
    length_unit: str  # "" when the file does not state it; the unit chosen at import, from UNITS, once imported
    reference_area: float  # Sref, length_unit²
    reference_chord: float  # Cref, length_unit
    reference_span: float  # Bref, length_unit
    reference_x: float  # moment reference X (AVL Xref, VSPAERO Xcg_), length_unit
    mach: float
    alpha_deg: float
    beta_deg: float
    cl: float
    cl_alpha_per_rad: float
    cm_alpha_per_rad: float
    neutral_point_x: float  # length_unit, tool frame
    neutral_point_method: str  # "reported" by the tool, or "derived" here as Xref − (Cmα/CLα)·cref
    source_name: str
    source_sha256: str
    warnings: tuple[str, ...] = ()


@dataclass(frozen=True)
class NeutralPointImport:
    """An imported result with a length unit and the tool origin's station in Studio, metres aft of the nose."""

    result: StabilityResult
    origin_station_m: float

    @property
    def station_m(self) -> float:
        return to_station(self.result.neutral_point_x, self.result.length_unit, self.origin_station_m)

    def source(self) -> str:
        """For example "AVL 3.40, run 'cruise', Xnp 0.84 m"."""
        r = self.result
        parts = [f"{r.tool} {r.tool_version}".strip()] + ([f"run {r.run_case!r}"] if r.run_case else [])
        return ", ".join(parts + [f"Xnp {r.neutral_point_x:g} {r.length_unit}"])


def to_station(x: float, unit: str, origin_station_m: float) -> float:
    """A tool X (aft positive, in unit) as a Studio station in metres aft of the nose."""
    return origin_station_m + x * UNITS[unit]


def derive_neutral_point(reference_x: float, reference_chord: float, cl_alpha: float, cm_alpha: float) -> float:
    """Xnp = Xref − (Cmα/CLα)·cref, as AVL's DERMATS and VSPAERO's CalculateStabilityDerivatives compute it."""
    return reference_x - cm_alpha / cl_alpha * reference_chord


def _text(value: str) -> str:
    return "".join(" " if unicodedata.category(c) in _REFUSED else c for c in value).strip()[:MAX_TEXT]


def _number(name: str, number: int, label: str, token: str) -> float:
    try:
        value = float(token)
    except ValueError:
        raise ValueError(f"{name}, line {number}: {label!r} is not a number ({token!r}).") from None
    if not math.isfinite(value):
        raise ValueError(f"{name}, line {number}: {label!r} is not a finite number ({token!r}).")
    return value


def _numbered(lines, start, stop):
    """(line number, text) for lines[start:stop], made one at a time: a tuple for every line of a file of blank
    lines would take a hundred times the file's size."""
    return ((index + 1, lines[index]) for index in range(start, len(lines) if stop is None else stop))


def _read_avl(name, lines):
    starts = [index for index, text in enumerate(lines) if text.strip() == AVL_HEADER]
    block = (starts[0], starts[1] if len(starts) > 1 else None)
    warnings = [f"The file holds {len(starts)} AVL outputs; Studio read the first, from line {starts[0] + 1}."
                ] if len(starts) > 1 else []
    if not any(text.strip() == AVL_DERIVATIVES for _, text in _numbered(lines, *block)):
        raise ValueError(f"{name}: no {AVL_DERIVATIVES!r} section. Write AVL's stability derivatives with the ST "
                         "command of its OPER menu.")
    found, title, case = {}, "", ""
    for number, text in _numbered(lines, *block):
        stripped = text.strip()
        if stripped.startswith("Configuration:") and not title:
            title = _text(stripped.removeprefix("Configuration:"))
        elif stripped.startswith("Run case:") and not case:
            case = _text(stripped.removeprefix("Run case:"))
        for match in _AVL_VALUE.finditer(text):
            found.setdefault(_AVL_KEYS[match.group(1)], (number, match.group(2)))
        if match := _AVL_NEUTRAL_POINT.search(text):
            found.setdefault("xnp", (number, match.group(1)))
    return "AVL", title, case, found, _AVL_LABELS, warnings


def _read_vspaero(name, lines):
    banners = [index for index, text in enumerate(lines) if len(text.strip()) >= 20 and set(text.strip()) == {"*"}]
    block = (banners[0] + 1, banners[1] if len(banners) > 1 else None) if banners else (0, None)
    warnings = [f"The file holds {len(banners)} cases, one for each Mach number, angle of attack and sideslip; "
                "Studio read the first."] if len(banners) > 1 else []
    found, columns = {}, None
    for number, text in _numbered(lines, *block):
        tokens = text.split()
        if not tokens or tokens[0].startswith("#"):
            continue
        head = tokens[0]
        if head in _VSP_HEADER and len(tokens) >= 2:
            if head in ("AoA_", "Beta_") and tokens[2:3] != ["deg"]:
                raise ValueError(f"{name}, line {number}: {head} is not in degrees.")
            found.setdefault(_VSP_HEADER[head], (number, tokens[1]))
        elif head == "Coef" and columns is None:
            if "Total" not in tokens or "Alpha" not in tokens:
                raise ValueError(f"{name}, line {number}: the 'Coef' header has no 'Total' or 'Alpha' column.")
            columns = tokens
        elif head in ("CL", "CMm") and columns is not None:
            if len(tokens) < len(columns):
                raise ValueError(f"{name}, line {number}: the {head} row has fewer values than the 'Coef' header.")
            if head == "CL":
                found.setdefault("cl", (number, tokens[columns.index("Total")]))
            found.setdefault("cla" if head == "CL" else "cma", (number, tokens[columns.index("Alpha")]))
        elif head == "X_np" and len(tokens) >= 2:
            found.setdefault("xnp", (number, tokens[1]))
    return "VSPAERO", "", _text(Path(name).stem), found, _VSP_LABELS, warnings


def read_stability(raw: bytes, name: str) -> StabilityResult:
    """Read AVL stability-derivative output or a VSPAERO .stab file; refuse, naming the line, what Studio cannot use."""
    if len(raw) > MAX_BYTES:
        raise ValueError(f"{name} exceeds the {MAX_BYTES // 1_000_000} MB import limit.")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if any(line.strip() == AVL_HEADER for line in lines):
        tool, title, case, found, labels, warnings = _read_avl(name, lines)
    elif any(line.split()[:1] == ["Sref_"] for line in lines):
        tool, title, case, found, labels, warnings = _read_vspaero(name, lines)
    else:
        raise ValueError(f"{name}: unknown format. Studio reads AVL stability-derivative output (the ST command) "
                         "and VSPAERO .stab files.")
    for key in _REQUIRED:
        if key not in found:
            if key in ("cla", "cma") and "xnp" not in found:
                raise ValueError(f"{name}: no neutral point ({labels['xnp']!r}) and no {labels[key]!r} line to "
                                 "derive it from.")
            raise ValueError(f"{name}: no {labels[key]!r} line." + (
                " Studio needs both CLα and Cmα." if key in ("cla", "cma") else ""))
    v = {key: _number(name, number, labels[key], token) for key, (number, token) in found.items()}
    for key, what in (("area", "area"), ("chord", "chord"), ("span", "span"), ("cla", "lift slope")):
        if v[key] <= 0:
            raise ValueError(f"{name}, line {found[key][0]}: {labels[key]!r} is {v[key]:g}; the {what} must be "
                             "positive for a neutral point to exist.")
    derived = derive_neutral_point(v["xref"], v["chord"], v["cla"], v["cma"])
    if "xnp" in found:
        neutral, method = v["xnp"], "reported"
        if abs(neutral - derived) > NEUTRAL_POINT_TOLERANCE * v["chord"]:
            warnings.append(f"Line {found['xnp'][0]}: the reported neutral point {neutral:g} differs from "
                            f"Xref − (Cmα/CLα)·cref = {derived:.6g} by more than rounding. Check that the file "
                            "was not edited.")
    else:
        neutral, method = derived, "derived"
        warnings.append(f"The file reports no neutral point ({labels['xnp']!r}), so Studio derived "
                        f"Xnp = Xref − (Cmα/CLα)·cref = {derived:.6g}.")
    if v["mach"] > MAX_MACH:
        warnings.append(f"Mach {v['mach']:g} is above {MAX_MACH:g}: compressibility changes the derivatives, and "
                        "Studio's own lattice is incompressible.")
    if abs(v["alpha"]) > MAX_ALPHA_DEG:
        warnings.append(f"Alpha {v['alpha']:g}° is beyond ±{MAX_ALPHA_DEG:g}°: linear vortex-lattice derivatives "
                        "lose validity as the wing nears stall.")
    if abs(v["beta"]) > MAX_BETA_DEG:
        warnings.append(f"Beta {v['beta']:g}° is beyond ±{MAX_BETA_DEG:g}°: the derivatives describe a "
                        "sideslipping aircraft.")
    return StabilityResult(
        tool, "", title, case, "", v["area"], v["chord"], v["span"], v["xref"], v["mach"], v["alpha"], v["beta"],
        v["cl"], v["cla"], v["cma"], neutral, method, _text(name), hashlib.sha256(raw).hexdigest(), tuple(warnings))


def read_file(path: str | Path) -> StabilityResult:
    path = Path(path)
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    return read_stability(raw, path.name)


def reference_warnings(result: StabilityResult, unit: str) -> tuple[str, ...]:
    """Where the tool's reference values, in metres, differ from the synthetic wing by more than 5 %."""
    wing, scale = stability.airframe_wing(), UNITS[unit]
    warnings = []
    for name, value, expected, symbol, what in (
            ("area", result.reference_area * scale ** 2, wing.area_m2, "m²", "area"),
            ("chord", result.reference_chord * scale, wing.mac_m, "m", "mean aerodynamic chord"),
            ("span", result.reference_span * scale, wing.span_m, "m", "span")):
        if (difference := abs(value - expected) / expected) > REFERENCE_TOLERANCE:
            warnings.append(f"Reference {name} {value:.4g} {symbol} differs from the synthetic wing's {what} "
                            f"{expected:.4g} {symbol} by {100 * difference:.0f} %, more than "
                            f"{100 * REFERENCE_TOLERANCE:.0f} %.")
    return tuple(warnings)


_FIELDS = tuple(item.name for item in fields(StabilityResult)) + ("origin_station_m",)
_TEXT_FIELDS = ("tool", "tool_version", "title", "run_case", "length_unit", "neutral_point_method", "source_name",
                "source_sha256")
_NUMBER_FIELDS = tuple(key for key in _FIELDS if key not in _TEXT_FIELDS and key != "warnings")


def record(result: StabilityResult, unit: str, origin_station_m: float, tool_version: str | None = None) -> dict:
    """The project field for an import: the result with its chosen unit and version, and the origin's station."""
    version = result.tool_version if tool_version is None else tool_version
    data = asdict(replace(result, length_unit=unit, tool_version=_text(version)))
    data["warnings"] = list(result.warnings)
    data["origin_station_m"] = float(origin_station_m)
    from_record(data)
    return data


def from_record(data) -> NeutralPointImport:
    """Check a saved import and return it; raise ValueError naming the first problem."""
    prefix = "Imported neutral point: "
    if not isinstance(data, dict):
        raise ValueError(prefix + "it must be an object.")
    if unknown := data.keys() - set(_FIELDS):
        raise ValueError(f"{prefix}unknown field {min(unknown, key=str)!r}.")
    if missing := set(_FIELDS) - data.keys():
        raise ValueError(f"{prefix}missing field {min(missing)!r}.")
    for key in _TEXT_FIELDS:
        if not isinstance(data[key], str) or len(data[key]) > MAX_TEXT:
            raise ValueError(f"{prefix}{key!r} must be text of at most {MAX_TEXT} characters.")
        if any(unicodedata.category(c) in _REFUSED for c in data[key]):
            raise ValueError(f"{prefix}{key!r} contains a control character.")
    warnings = data["warnings"]
    if not isinstance(warnings, list) or len(warnings) > 50 or not all(
            isinstance(item, str) and len(item) <= 1000 for item in warnings):
        raise ValueError(f"{prefix}'warnings' must be a list of text.")
    for key in _NUMBER_FIELDS:
        if isinstance(data[key], bool) or not isinstance(data[key], (int, float)) or not math.isfinite(data[key]):
            raise ValueError(f"{prefix}{key!r} must be a finite number.")
    if data["tool"] not in TOOLS:
        raise ValueError(f"{prefix}unknown tool {data['tool']!r} ({' or '.join(TOOLS)}).")
    if data["length_unit"] not in UNITS:
        raise ValueError(f"{prefix}unknown length unit {data['length_unit']!r} ({', '.join(UNITS)}).")
    if data["neutral_point_method"] not in METHODS:
        raise ValueError(f"{prefix}'neutral_point_method' must be 'reported' or 'derived'.")
    if not re.fullmatch("[0-9a-f]{64}", data["source_sha256"]):
        raise ValueError(f"{prefix}'source_sha256' must be a SHA-256 in lower-case hex.")
    for key in ("reference_area", "reference_chord", "reference_span", "cl_alpha_per_rad"):
        if data[key] <= 0:
            raise ValueError(f"{prefix}{key!r} must be positive.")
    values = {key: float(data[key]) if key in _NUMBER_FIELDS else data[key] for key in _FIELDS}
    origin = values.pop("origin_station_m")
    imported = NeutralPointImport(StabilityResult(**{**values, "warnings": tuple(warnings)}), origin)
    if not 0 <= imported.station_m <= model.AIRFRAME_LENGTH_M:
        raise ValueError(f"{prefix}the neutral point station {imported.station_m:.3f} m is outside the "
                         f"{model.AIRFRAME_LENGTH_M:g} m airframe.")
    return imported


def project_import(project: model.Project) -> NeutralPointImport | None:
    """The project's imported neutral point, or None when it uses Studio's own lattice."""
    return None if project.imported_neutral_point is None else from_record(project.imported_neutral_point)
