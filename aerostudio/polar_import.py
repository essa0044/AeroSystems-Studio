"""Computed airfoil polars from XFOIL, XFLR5 and flow5, compared with the measured E387 polar (roadmap 4.3, part 2).

Two layouts are read, each derived from the tool's own source code (docs/polar-imports.md cites the files):

* the XFOIL polar save file that OPER's PACC command writes (iopol.f POLWRIT, with the default columns of
  xfoil.f and PINDEX.INC), in its 6.97 layout and its 6.99 layout, which adds a second Ncrit and the
  Top_Itr and Bot_Itr columns;
* the XFLR5 polar text export (Polar::ExportPolar in XFLR5 6.10.04), which flow5 7.53 to 7.59 writes too, with its
  own name in the first line (Polar::exportToString in polar.cpp, Polar::exportPolar in 7.53;
  github.com/techwinder/flow5 at its tags).

Sources, read on 2026-12-14 (src/iopol.f POLWRIT, src/xfoil.f and src/PINDEX.INC for XFOIL):

* XFOIL 6.97: github.com/RobotLocomotion/xfoil at d11a1544b53623c01bb3b0cceb5862311be0e1f8 (a CMake fork of
  Mark Drela's source; xfoil.f sets VERSION = 6.97; one Ncrit, JPOL holds only the transition location);
* XFOIL 6.99: github.com/nolankucd/Xfoil-for-Mac at bcf654079f0ad746be5d195fd417509068b5d57d (a macOS fork of
  Drela's source; xfoil.f sets VERSION = 6.99; POLWRIT writes ACRIT(1) and ACRIT(2) and JPOL adds JTI, the Itr
  columns). Neither is Drela's own distribution (web.mit.edu/drela/Public/web/xfoil/), which keeps no repository;
* XFLR5 6.10.04: github.com/subprotocol/xflr5 at dc0c97faf6ea7d156758dce10274146cee455c1f (the 2014-11-11
  "Initializing v6.10.04" commit; params.h VERSIONNAME "xflr5 v6.10.04"), xflr5-6.10/src/objects/Polar.cpp
  Polar::ExportPolar. The upstream project is on SourceForge; this GitHub mirror is not the official repository.

A computed polar is a model result, not a measurement. The comparison reports how far it lies from the wind-tunnel
polar at the same Reynolds number; it does not say which is right, and the wing study keeps using the tunnel data.
"""

import hashlib
import json
import re
from dataclasses import dataclass
from math import isfinite, sqrt
from pathlib import Path

from . import aero_lab as aero

MAX_BYTES = 2_000_000
# The default PACC columns of XFOIL (IPOL and JPOL in xfoil.f, names in PINDEX.INC), by the version that writes them.
XFOIL_COLUMNS = {
    ("alpha", "CL", "CD", "CDp", "CM", "Top_Xtr", "Bot_Xtr"): "6.97",
    ("alpha", "CL", "CD", "CDp", "CM", "Top_Xtr", "Bot_Xtr", "Top_Itr", "Bot_Itr"): "6.99",
}
# Polar::ExportPolar's text header; a row has the two transition columns only when they were computed.
XFLR5_HEADER = "alpha CL CD CDp Cm Top Xtr Bot Xtr Cpmin Chinge XCp"
XFLR5_ROW = ("alpha", "CL", "CD", "CDp", "Cm", "Top Xtr", "Bot Xtr", "Cpmin", "Chinge", "XCp")
XFLR5_ROW_NO_TRANSITION = ("alpha", "CL", "CD", "CDp", "Cm", "Cpmin", "Chinge", "XCp")
NUMBER = r"[^\s]+"
# XFOIL, which XFLR5 and flow5 contain, can converge to a false solution with almost no drag: flow5 7.58 gave the
# E387 a CD of 0.0034 at Re 60,000 and -3.75 degrees. An airfoil has more drag than laminar flow along both sides of
# a flat plate, 2 x 1.328 / sqrt(Re) (Blasius). Of 12,382 rows that flow5 computed for this, the 77 below it were all
# false, and every other row had at least 1.34 times as much.
PLATE_FRICTION = 2.656
LIFTS = (0.2, 0.4, 0.6, 0.8, 1.0)  # where the drag is compared at the same lift
REYNOLDS_ROUNDING = 500  # the three tools write Re in millions with three decimals


@dataclass(frozen=True)
class ComputedPoint:
    alpha_deg: float
    cl: float
    cd: float  # profile drag coefficient (XFOIL: Squire-Young at the end of the wake)
    cdp: float | None  # pressure drag coefficient, when the file has the column
    cm: float  # quarter-chord pitching moment coefficient
    xtr_top: float | None  # free-transition location x/c on the upper surface, when the file has it
    xtr_bottom: float | None  # and on the lower surface
    confidence: float | None = None  # NeuralFoil's own analysis-confidence indicator


@dataclass(frozen=True)
class ImportedPolar:
    tool: str  # "XFOIL", "XFLR5", "flow5" or "NeuralFoil"
    tool_version: str  # as the file states it, e.g. "6.99" or "6.10.04"
    airfoil: str  # the "Calculated polar for:" name
    reynolds: float  # chord Reynolds number, fixed for the whole polar (type 1)
    mach: float
    ncrit: float  # e^N amplification ratio (upper surface when XFOIL 6.99 gives one per side)
    ncrit_bottom: float  # equal to ncrit when the file gives one value
    xtr_forced_top: float  # forced transition (trip) x/c; 1 means none, so transition is free
    xtr_forced_bottom: float
    points: tuple[ComputedPoint, ...]  # in increasing angle
    alpha_range_deg: tuple[
        float, float
    ]  # the validity range: the lowest and highest computed angle
    source_name: str
    sha256: str
    warnings: tuple[str, ...] = ()

    def legend(self):
        """The chart's legend entry, e.g. "XFOIL 6.99 · Re 200,000 · Ncrit 9 · computed"."""
        ncrit = (
            f"{self.ncrit:g}"
            if self.ncrit == self.ncrit_bottom
            else f"{self.ncrit:g}/{self.ncrit_bottom:g}"
        )
        return (
            f"{self.tool} {self.tool_version} · Re {self.reynolds:,.0f} · Ncrit {ncrit} · computed"
        )


def _fail(name, line, problem):
    raise ValueError(f"{name}, line {line}: {problem}")


def _number(name, line, label, text):
    try:
        value = float(text)
    except ValueError:
        _fail(name, line, f"{label} is not a number ({text!r}).")
    if not isfinite(value):
        _fail(name, line, f"{label} is not a finite number ({text}).")
    return value


def read_polar(raw: bytes, name: str) -> ImportedPolar:
    """An XFOIL polar save file or an XFLR5 or flow5 polar text export. Every refusal names the file and the line."""
    if len(raw) > MAX_BYTES:
        raise ValueError(
            f"{name} is larger than the {MAX_BYTES // 1_000_000} MB limit for a polar file."
        )
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    if text.lstrip().startswith("{"):
        return _read_neuralfoil_bridge(text, raw, name)
    lines = text.splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), 0)
    head = lines[first].strip() if lines else ""
    if match := re.fullmatch(r"xflr5 v(\S+)", head):
        tool = "XFLR5"
    elif match := re.fullmatch(r"flow5 v(\S+)", head):
        tool = "flow5"
    elif match := re.fullmatch(r"XFOIL\s+Version\s+(\S+)", head):
        tool = "XFOIL"
    else:
        _fail(
            name,
            first + 1,
            "unknown format. Studio reads an XFOIL polar save file, which starts with "
            "'XFOIL Version', an XFLR5 polar text export, which starts with 'xflr5 v', "
            "or a flow5 polar text export, which starts with 'flow5 v'.",
        )
    version, warnings, found = match.group(1), [], {}
    for i in range(first + 1, len(lines)):
        line, words = lines[i], lines[i].split()
        if words[:1] == ["alpha"] or line.lstrip().startswith("alpha,"):
            table = i
            break
        if "Calculated polar for:" in line:
            found["name"] = i
            airfoil = line.split("Calculated polar for:", 1)[1].strip()
            if re.search(
                r"(?<!\d)\d+ elements$", airfoil
            ):  # one start per run of digits, not one per digit
                _fail(
                    name,
                    i + 1,
                    "a multi-element polar. Studio reads single-element airfoil polars.",
                )
        elif line.lstrip().startswith("xtrf"):
            found["xtrf"] = i
            trip = re.search(rf"xtrf\s*=\s*({NUMBER})\s*\(top\)\s*({NUMBER})\s*\(bottom\)", line)
            if trip is None or "element" in line:
                _fail(name, i + 1, "expected 'xtrf = … (top) … (bottom)' for one airfoil.")
            xtr_top, xtr_bottom = (_number(name, i + 1, "xtrf", v) for v in trip.groups())
        elif line.lstrip().startswith("Mach ="):
            found["flow"] = i
            mach = re.search(rf"Mach\s*=\s*({NUMBER})", line)
            mach = _number(name, i + 1, "Mach", mach.group(1) if mach else "")
            reynolds = re.search(rf"Re\s*=\s*({NUMBER})\s*e\s*6", line)
            if reynolds is None:
                _fail(name, i + 1, "no Reynolds number: expected 'Re = … e 6'.")
            millions = _number(name, i + 1, "Re", reynolds.group(1))
            if not isfinite(millions * 1e6):
                _fail(name, i + 1, f"Re = {millions:g} e 6 is too large to be a Reynolds number.")
            reynolds = float(round(millions * 1e6))
            if reynolds <= 0:
                _fail(
                    name,
                    i + 1,
                    "Re = 0, an inviscid polar. Studio compares viscous polars, which have a "
                    "Reynolds number.",
                )
            ncrit = re.search(r"Ncrit\s*=(.*)$", line)
            values = ncrit.group(1).split() if ncrit else []
            if len(values) not in (1, 2):
                _fail(name, i + 1, "expected one Ncrit, or one for each side.")
            ncrit, ncrit_bottom = (_number(name, i + 1, "Ncrit", v) for v in (values * 2)[:2])
        elif "Reynolds number" in line or "Mach number" in line:
            found["types"] = i
            types = re.match(r"\s*(\d)\s*(\d)\s", line)
            if types is None:
                _fail(name, i + 1, "expected the Reynolds-number and Mach-number types.")
            re_type, mach_type = int(types.group(1)), int(types.group(2))
            if re_type != 1:
                _fail(
                    name,
                    i + 1,
                    f"the Reynolds number varies with CL (type {re_type}), so the polar has no single "
                    "Reynolds number. Studio compares fixed-Reynolds-number polars (type 1).",
                )
    else:
        _fail(
            name,
            len(lines),
            "no column table: expected a line of column names starting with 'alpha'.",
        )
    for key, expected in (
        ("name", "Calculated polar for:"),
        ("types", "Reynolds number fixed"),
        ("xtrf", "xtrf = … (top) … (bottom)"),
        ("flow", "Mach = … Re = … e 6 … Ncrit = …"),
    ):
        if key not in found:
            _fail(name, table + 1, f"no '{expected}' line before the column table.")
    if mach_type != 1 and mach > 0:
        warnings.append(
            f"The Mach number varies with CL (type {mach_type}); {mach:g} is its value at CL = 1."
        )

    if tool == "XFOIL":
        columns = tuple(lines[table].split())
        if columns not in XFOIL_COLUMNS:
            _fail(
                name,
                table + 1,
                f"unexpected columns {' '.join(columns)}. Studio reads XFOIL's default PACC "
                "columns: alpha CL CD CDp CM Top_Xtr Bot_Xtr, and from 6.99 Top_Itr Bot_Itr.",
            )
        layouts = {len(columns): columns}
    else:
        header = " ".join(lines[table].split())
        if header != XFLR5_HEADER:
            reason = (
                "a fixed-angle (type 4) polar, which sweeps the Reynolds number"
                if header.split()[1:2] == ["Re"]
                else "the CSV export; export the polar as text"
                if "," in header
                else f"unexpected columns {header}"
            )
            _fail(
                name,
                table + 1,
                f"{reason}. Studio reads {tool}'s text export with the columns {XFLR5_HEADER}.",
            )
        layouts = {len(XFLR5_ROW): XFLR5_ROW, len(XFLR5_ROW_NO_TRANSITION): XFLR5_ROW_NO_TRANSITION}
    dashes = table + 1
    if dashes >= len(lines) or not lines[dashes].strip() or set(lines[dashes].strip()) - {"-", " "}:
        _fail(name, dashes + 1, "expected the dashed line under the column names.")

    points, seen = [], {}
    for i in range(dashes + 1, len(lines)):
        words = lines[i].split()
        if not words:
            continue
        columns = layouts.get(len(words))
        if columns is None:
            _fail(
                name,
                i + 1,
                f"{len(words)} values; the table has {' or '.join(map(str, sorted(layouts)))}.",
            )
        row = dict(
            zip(columns, (_number(name, i + 1, label, word) for label, word in zip(columns, words)))
        )
        alpha = row["alpha"]
        if alpha in seen:
            _fail(
                name,
                i + 1,
                f"alpha {alpha:g}° repeats line {seen[alpha]}. A polar has one point per angle.",
            )
        if row["CD"] <= 0:
            _fail(name, i + 1, f"CD {row['CD']:g} is not positive.")
        seen[alpha] = i + 1
        points.append(
            ComputedPoint(
                alpha,
                row["CL"],
                row["CD"],
                row.get("CDp"),
                row.get("CM", row.get("Cm")),
                row.get("Top_Xtr", row.get("Top Xtr")),
                row.get("Bot_Xtr", row.get("Bot Xtr")),
            )
        )
    if not points:
        _fail(name, dashes + 1, "the column table has no rows.")
    ordered = sorted(points, key=lambda p: p.alpha_deg)
    if ordered != points:
        warnings.append("The rows are not in increasing angle, so Studio sorted them.")
    plate = PLATE_FRICTION / sqrt(reynolds)
    if false := [point for point in ordered if point.cd < plate]:
        ordered = [point for point in ordered if point.cd >= plate]
        less = (
            f"less than the {plate:.5f} of laminar flow along a flat plate at Re {reynolds:,.0f}."
        )
        if not ordered:
            raise ValueError(f"{name}: every row's CD is {less} Compute the polar again.")
        first, last = _deg(false[0].alpha_deg), _deg(false[-1].alpha_deg)
        rows = (
            f"1 row at {first} is left out as a false solution: its CD, "
            if len(false) == 1
            else f"{len(false)} rows between {first} and {last} are left out as false solutions: their CD, as low as "
        )
        warnings.append(f"{rows}{min(point.cd for point in false):.5f}, is {less}")
    return ImportedPolar(
        tool,
        version,
        airfoil,
        reynolds,
        mach,
        ncrit,
        ncrit_bottom,
        xtr_top,
        xtr_bottom,
        tuple(ordered),
        (ordered[0].alpha_deg, ordered[-1].alpha_deg),
        name,
        hashlib.sha256(raw).hexdigest(),
        tuple(warnings),
    )


def _read_neuralfoil_bridge(text, raw, name):
    """Read Studio's bridge, not a purported native NeuralFoil file format."""

    def label(data, field):
        value = data[field]
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 160
            or not value.isprintable()
        ):
            raise ValueError(f"{field} must be a short printable name")
        return value

    def number(data, field):
        value = data[field]
        if type(value) not in (int, float) or not isfinite(value):
            raise ValueError(f"{field} must be a finite JSON number")
        return value

    try:
        data = json.loads(text)
        if data["format"] != "aerostudio.neuralfoil.v1":
            raise ValueError("unknown bridge format")
        version = label(data, "neuralfoil_version")
        model = label(data, "model_size")
        airfoil = label(data, "airfoil")
        aerosandbox_version = label(data, "aerosandbox_version")
        geometry_hash = data["geometry_sha256"]
        re_value = number(data, "reynolds")
        ncrit = number(data, "n_crit")
        top, bottom = number(data, "xtr_upper"), number(data, "xtr_lower")
        if (
            not isinstance(geometry_hash, str)
            or not re.fullmatch(r"[0-9a-f]{64}", geometry_hash)
            or re_value <= 0
            or ncrit <= 0
            or not 0 <= top <= 1
            or not 0 <= bottom <= 1
        ):
            raise ValueError("invalid metadata")
        points = []
        for row in data["rows"]:
            values = [
                number(row, k)
                for k in (
                    "alpha_deg",
                    "CL",
                    "CD",
                    "CM",
                    "Top_Xtr",
                    "Bot_Xtr",
                    "analysis_confidence",
                )
            ]
            if values[2] <= 0 or any(not 0 <= fraction <= 1 for fraction in values[4:]):
                raise ValueError("invalid output row")
            points.append(
                ComputedPoint(
                    values[0],
                    values[1],
                    values[2],
                    None,
                    values[3],
                    values[4],
                    values[5],
                    values[6],
                )
            )
        if not points or len({p.alpha_deg for p in points}) != len(points):
            raise ValueError("empty or duplicate angles")
        points.sort(key=lambda p: p.alpha_deg)
        warning = (
            f"NeuralFoil analysis confidence ranges from {min(p.confidence for p in points):.3f} "
            f"to {max(p.confidence for p in points):.3f}; all rows are retained. "
            "Confidence is a model indicator, not a measured error or probability."
        )
        return ImportedPolar(
            "NeuralFoil",
            f"{version} ({model})",
            airfoil,
            re_value,
            0.0,
            ncrit,
            ncrit,
            top,
            bottom,
            tuple(points),
            (points[0].alpha_deg, points[-1].alpha_deg),
            name,
            hashlib.sha256(raw).hexdigest(),
            (
                warning,
                f"Studio bridge; AeroSandbox {aerosandbox_version}; geometry SHA-256 {geometry_hash}. "
                "NeuralFoil output is incompressible (Mach 0).",
            ),
        )
    except (ValueError, KeyError, TypeError, OverflowError, RecursionError) as exc:
        raise ValueError(f"{name}: invalid Studio NeuralFoil bridge: {exc}") from exc


def load_polar(path) -> ImportedPolar:
    """Read a polar file, refusing one over MAX_BYTES without reading the rest of it."""
    path = Path(path)
    with path.open("rb") as stream:
        raw = stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError(
            f"{path.name} is larger than the {MAX_BYTES // 1_000_000} MB limit for a polar file."
        )
    return read_polar(raw, path.name)


@dataclass(frozen=True)
class Difference:
    """Computed minus measured over the compared angles: positive where the computed value is higher."""

    mean: float
    largest: float  # the difference of largest size, with its sign
    largest_alpha_deg: float  # the angle where it occurs (the first, if two are equally large)


@dataclass(frozen=True)
class TunnelComparison:
    reynolds: float
    tunnel_reynolds: tuple[int, int]  # the lowest and highest tunnel run
    bracket: tuple[int, int] | None  # the runs blended into the measured curve
    measured_alpha_deg: (
        tuple[float, float] | None
    )  # the measured curve's angles at this Reynolds number
    alpha_range_deg: tuple[float, float] | None  # the computed angles compared
    count: int
    cl: Difference | None
    cd: Difference | None
    warnings: tuple[str, ...]
    cd_at_lift: tuple[tuple[float, float], ...] = ()  # (CL, computed over measured CD minus 1)


def percent(ratio):
    return f"{round(100 * ratio):+} %".replace("-", "−")


def mentions_e387(airfoil):
    name = re.sub(r"[\s_-]", "", airfoil).upper()
    return "E387" in name or "EPPLER387" in name


def _deg(value):
    return f"{value:g}°".replace("-", "−")


def _signed(value, digits):
    return f"{value:+.{digits}f}".replace("-", "−")


def drag_at_lift(computed, measured, cl):
    """Computed over measured CD, minus 1, at one lift coefficient.

    None where one of the curves does not give that lift, or where the measured one jumps.
    """
    c, m = aero.lift_point(computed, cl), aero.lift_point(measured, cl)
    jumps = aero.steep_segments(measured)
    if c is None or m is None or any(start < m.alpha_deg < end for start, end in jumps):
        return None
    return c.cd / m.cd - 1


def compare_with_tunnel(polar: ImportedPolar, runs=None) -> TunnelComparison:
    """Computed minus measured at each computed angle inside the measured E387 polar at the polar's Reynolds number.

    The drag is also compared at the same lift, which is what a wing in level flight needs: at the same angle, too
    little drag in the middle of a polar and too much near its ends can cancel in the mean.

    The measured side is aero_lab.polar_curve(Re), interpolated linearly in angle as the lab does. Nothing is
    compared outside the tunnel runs or outside the measured curve's angles. A Reynolds number that only its rounding
    in the file puts beyond the first or last run counts as that run's.
    """
    runs = aero.tunnel_runs() if runs is None else runs
    low, high = runs[0].reynolds, runs[-1].reynolds
    warnings = (
        []
        if mentions_e387(polar.airfoil)
        else [
            f"The airfoil name, “{polar.airfoil}”, does not mention E387, so the measured polar may be of another section."
        ]
    )
    reynolds = min(max(polar.reynolds, low), high)
    if abs(reynolds - polar.reynolds) > REYNOLDS_ROUNDING:
        warnings.insert(
            0,
            f"Re {polar.reynolds:,.0f} is outside the tunnel runs, Re {low:,} to {high:,}, "
            "so nothing is compared.",
        )
        return TunnelComparison(
            polar.reynolds, (low, high), None, None, None, 0, None, None, tuple(warnings)
        )
    curve, (a, b) = aero.polar_curve(reynolds, runs)
    lo, hi = curve[0].alpha_deg, curve[-1].alpha_deg
    pairs = [
        (p, aero.section_point(curve, p.alpha_deg)) for p in polar.points if lo <= p.alpha_deg <= hi
    ]
    common = (polar.reynolds, (low, high), (a.reynolds, b.reynolds), (lo, hi))
    if not pairs:
        first, last = polar.alpha_range_deg
        warnings.insert(
            0,
            f"The computed angles, {_deg(first)} to {_deg(last)}, do not overlap the measured angles "
            f"at Re {polar.reynolds:,.0f}, {_deg(lo)} to {_deg(hi)}, so nothing is compared.",
        )
        return TunnelComparison(*common, None, 0, None, None, tuple(warnings))
    for start, end in aero.steep_segments(curve):
        if any(start < p.alpha_deg < end for p, _ in pairs):
            warnings.append(
                f"Between {_deg(start)} and {_deg(end)} the measured lift or drag changes too fast to "
                "interpolate, so the measured side there was never measured."
            )

    def difference(field):
        diffs = [(getattr(p, field) - getattr(m, field), p.alpha_deg) for p, m in pairs]
        largest = max(diffs, key=lambda d: abs(d[0]))
        return Difference(sum(d for d, _ in diffs) / len(diffs), *largest)

    return TunnelComparison(
        *common,
        (pairs[0][0].alpha_deg, pairs[-1][0].alpha_deg),
        len(pairs),
        difference("cl"),
        difference("cd"),
        tuple(warnings),
        tuple(
            (cl, ratio)
            for cl in LIFTS
            if (ratio := drag_at_lift(polar.points, curve, cl)) is not None
        ),
    )


def comparison_text(polar: ImportedPolar, c: TunnelComparison) -> str:
    """The comparison as the Aerodynamics workspace shows it below the chart, with any warnings."""
    lines = []
    if c.count:
        lo, hi = c.bracket
        runs = f"tunnel run {lo:,}" if lo == hi else f"tunnel runs {lo:,} and {hi:,}"
        first, last = c.alpha_range_deg
        at_lift = ", ".join(f"{percent(ratio)} at {cl:.1f}" for cl, ratio in c.cd_at_lift)
        if at_lift:
            at_lift = f"CD at the same CL: {at_lift}. "
        lines.append(
            f"Computed − measured at Re {c.reynolds:,.0f} ({runs}), over {c.count} computed angles from "
            f"{_deg(first)} to {_deg(last)}: CL mean {_signed(c.cl.mean, 4)}, largest "
            f"{_signed(c.cl.largest, 4)} at {_deg(c.cl.largest_alpha_deg)}. CD mean {_signed(c.cd.mean, 5)}, "
            f"largest {_signed(c.cd.largest, 5)} at {_deg(c.cd.largest_alpha_deg)}. {at_lift}Positive means the "
            f"computed value is higher. {polar.tool} computed {_deg(polar.alpha_range_deg[0])} to "
            f"{_deg(polar.alpha_range_deg[1])}, its validity range."
        )
    return "\n".join(lines + [f"Warning: {w}" for w in (*polar.warnings, *c.warnings)])
