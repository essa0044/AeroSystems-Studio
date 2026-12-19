"""Computed drag polars of a whole aircraft from XFLR5, flow5 and VSPAERO, for the endurance chain (roadmap 6.3).

Each layout is derived from the source code of the tool that writes it, read on 2026-12-16, and its columns are found
by name:

* XFLR5 6.62: Miarex::exportToTextStream in miarex.cpp, SourceForge SVN trunk at r1503 (2024-11-28), text and CSV;
* XFLR5 6.10: WPolar::Export in WPolar.cpp, github.com/subprotocol/xflr5 at
  dc0c97faf6ea7d156758dce10274146cee455c1f, the same with "Wing name" and no Beta column;
* flow5 7.53 to 7.59: PlanePolar::exportToString in planepolar.cpp (WPolar::getWPolarData in 7.53) and the separators
  of xplane.cpp, github.com/techwinder/flow5 at its tags and at 66031cf (7.59, not released). It writes no tool or
  version line. Its angles have Greek names, so they are taken by position: the first columns are always the control, alpha, beta and
  the bank angle. The control is 0 in every row except in control and stability polars (PlaneTask in planetask.cpp).
  7.53 has underscores for the spaces in its headings, and 7.57 leaves out the line break after them. A script run
  (flow5 -s, io::exportAllWPolars in flow5-io.cpp) writes the properties of the analysis above the same text; they
  end with the number of data points. Files that flow5 7.58 itself wrote were read on 2026-12-17
  (tools/flow5_polars.py), and files of 7.53 and 7.57 on 2026-12-18;
* VSPAERO of OpenVSP 3.35.0 to 3.41.1 (one header line, with CL) and VSPAERO 7.2.2 of OpenVSP 3.57.1 at
  db456f703b28991c9fe269a393a297ef12c030aa (two banner lines, with CLo, CLi and CLtot).

Files that people published show what the sources do not: XFLR5 writes "Freestream speed" on a fixed-lift CSV too, so
the kind of a polar is decided from its rows. XFLR5's QInf is always in m/s, whatever unit its header names. The
VSPAERO versions that print exponents end each row with one value more than the headings name. Only the files of a
flow5 script state their reference area; the user enters it.

One rule holds for every kind: at the flight's lift coefficient the polar must hold a drag coefficient that was
computed within aero.POLAR_REYNOLDS_TOLERANCE of the flight's Reynolds number. Between two polars of one aircraft that
are at most MAX_REYNOLDS_STEP apart, the drag is interpolated linearly in ln Re. Nothing is extrapolated.
docs/aircraft-polars.md gives the method and its limits.
"""

import hashlib
import re
from bisect import bisect_left
from dataclasses import dataclass
from math import ceil, floor, isfinite, log, sqrt
from statistics import median

from . import aero_lab as aero

MAX_BYTES = 1_000_000
MAX_FILES = 8
MIN_ROWS = 3  # usable rows of one lift curve
MAX_MACH = 0.3  # the low-speed limit of the wing study
MAX_REYNOLDS_STEP = 2.0  # no interpolation between polars further apart than this ratio
SPEED_SPREAD = 1e-3  # a fixed speed, or two equal ones, agree within this fraction
LIFT_SPREAD = 1e-2  # a fixed lift keeps CL V² within this fraction of its median
LIFT_MISSES = 1 / 4  # of the rows of a fixed-lift polar, at most
AREA_TOLERANCE = 0.02  # flow5's own reference area against the one entered
LIFT_ROUNDING = (
    1e-4  # a lift coefficient this close to the end of a curve, as printed, is at the end
)
LEVEL_DEG = 5e-4  # an angle that the tools print as zero
VSPAERO_DEFAULT_REYNOLDS = 1e7
CHAIN_SPEEDS_M_S = (6.0, 36.0)  # the ends of endurance.SWEEP_SPEEDS_M_S, for the advice on ReCref
COVERED_SPEEDS_M_S = (
    1.0,
    60.0,
)  # where covered_speeds() looks, as the chain's airspeed field allows
ROUNDING = 1e-9  # a value that passes its limit only by floating-point rounding is at the limit

FIXED_SPEED, FIXED_LIFT, FIXED_REYNOLDS = "fixed-speed", "fixed-lift", "fixed-Reynolds-number"
EXPORTS = "Export a plane polar from XFLR5 or flow5 as text or CSV, or take the .polar file that VSPAERO writes."
MORE_ANGLES = "for example −2° to 10° in steps of 0.5°"
OTHER_KIND = "Compute a fixed-lift (type 2) or a fixed-speed (type 1) polar."
FLOW5_FIXED = ("Ctrl", "Mass (kg)")  # one value each, except in polar types 6 and 7
STATED_VARYING = re.compile(r"\s*Type [67]:")  # in the header of a file that a flow5 script wrote
NUMBER = re.compile(r"[-+]?\d[-+.\de]*")  # a cell of a row, not a heading such as 1/sqrt(CL)
DRAG_COLUMNS = {
    "XFLR5": ("CL", "CD", "CDi", "CDv"),
    "flow5": ("CL", "CD", "CD_induced", "CD_viscous"),
}


class Outside(ValueError):
    """A flight condition that the polar does not cover. end, a key of endurance.WING_ENDS, says on which side."""

    def __init__(self, message, end):
        super().__init__(message)
        self.end = end


@dataclass(frozen=True)
class Row:
    alpha_deg: float
    cl: float
    cd: float
    induced_cd: float
    motion: (
        float  # the airspeed (m/s) in an XFLR5 or flow5 file, the Reynolds number in a VSPAERO file
    )


@dataclass(frozen=True)
class LiftCurve:
    """The rising part of one lift curve as a file gives it, before any reference value is known."""

    rows: tuple[Row, ...]
    mach: float = 0.0


@dataclass(frozen=True)
class PolarFile:
    """What one file says by itself."""

    tool: str  # "XFLR5", "flow5" or "VSPAERO"
    version: str  # "" when the file does not state it
    plane: str  # "" for VSPAERO, whose file names no aircraft
    polar: str
    kind: str  # FIXED_SPEED, FIXED_LIFT or FIXED_REYNOLDS
    source_name: str
    sha256: str
    curves: tuple[LiftCurve, ...]
    left_out: tuple[str, ...]  # the rows that are not used, in words
    density_area_kg_m: float | None = None  # flow5: ρ S, from the lift and its coefficient

    @property
    def speed_m_s(self):
        return median(row.motion for row in self.curves[0].rows)

    @property
    def lift_constant(self):
        """CL V² (m²/s²), which stands for the lift of a fixed-lift polar."""
        return median(row.cl * row.motion * row.motion for row in self.curves[0].rows)

    def describe(self):
        """One line on what was read, for the dialog."""
        if self.kind == FIXED_SPEED:
            what = f"fixed speed, {self.speed_m_s:.1f} m/s"
        elif self.kind == FIXED_LIFT:
            what = f"fixed lift, {_span([row.motion for row in self.curves[0].rows], '.1f')} m/s"
        else:
            what = (
                f"Reynolds number {_span([curve.rows[0].motion for curve in self.curves], ',.0f')}, "
                f"Mach {_span([curve.mach for curve in self.curves], 'g')}"
            )
        plane = f", plane {self.plane}" if self.plane else ""
        lift = _span([row.cl for curve in self.curves for row in curve.rows], ".2f")
        return (
            f"{self.source_name}: {self.tool}{f' {self.version}' if self.version else ''}{plane}, {what}, lift "
            f"coefficient {lift}."
            + (f" Left out: {', '.join(self.left_out)}." if self.left_out else "")
        )


def _span(values, form):
    low, high = f"{min(values):{form}}", f"{max(values):{form}}"
    return low if low == high else f"{low} to {high}"


def _rows_text(count, what):
    return f"{count} row{'s' * (count != 1)} {what}"


# The files


def read_file(raw: bytes, name: str) -> PolarFile:
    """One exported polar. A refusal names the file, what is wrong and what to do."""
    try:
        if len(raw) > MAX_BYTES:
            raise ValueError(
                f"the file is larger than the {MAX_BYTES // 1_000_000} MB limit for a polar. {EXPORTS}"
            )
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("latin-1")
        lines = text.splitlines()
        for index, line in enumerate(lines):
            for tool, needed, reader in _READERS:
                if needed[0] in line and set(needed) <= set(names := _fields(line)):
                    return reader(tool, lines, index, names, name, hashlib.sha256(raw).hexdigest())
            if "alpha" in line and "CDp" in line:
                raise ValueError(
                    f"this is the polar of an airfoil section, not of a whole aircraft. Load it under "
                    f"Computed polars in the wing study. {EXPORTS}"
                )
        raise ValueError(f"the column headings of a whole-aircraft polar were not found. {EXPORTS}")
    except ValueError as exc:
        raise ValueError(f"{name}: {exc}") from None


def _fields(line):
    """The cells of a line. flow5's names hold single spaces, so its headings are parted by two or more."""
    line = line.strip()
    if line.startswith("Ctrl"):
        line = line.replace("_(", " (")  # flow5 7.53 writes V_(m/s)
    for separator in ",;|":
        if separator in line:
            cells = [cell.strip() for cell in line.split(separator)]
            return cells[:-1] if cells[-1] == "" else cells  # flow5 ends each line with a separator
    return re.split(r"\s{2,}|\t", line) if line.startswith("Ctrl") else line.split()


def _table(lines, header, names, wanted, unnamed=0, first=()):
    """(line number, the wanted cells as numbers) of each row. Cells that are not used are not read: VSPAERO writes
    nan as the efficiency where the induced drag is zero. A row can end with up to unnamed values without a heading.
    first holds the cells of a row that follows the headings on their own line."""
    columns = [names.index(column) if isinstance(column, str) else column for column in wanted]
    rows = [(header + 1, first)] if first else []
    rows += [
        (number, _fields(line))
        for number, line in enumerate(lines[header + 1 :], header + 2)
        if line.strip()
    ]
    table = []
    for number, cells in rows:
        if not len(names) <= len(cells) <= len(names) + unnamed:
            raise ValueError(
                f"line {number} has {len(cells)} values under {len(names)} column headings. The file may "
                f"be cut or edited, so export it again."
            )
        table.append(
            (number, [_number(cells[column], names[column], number) for column in columns])
        )
    if not table:
        raise ValueError(
            f"the file holds no computed rows. Run the analysis over a range of angles of attack, "
            f"{MORE_ANGLES}, and export the polar again."
        )
    return table


def _number(text, column, line):
    try:
        if (
            "_" in text or not text.isascii()
        ):  # float() also reads 1_0 and the digits of other scripts
            raise ValueError
        value = float(text)
    except ValueError:
        value = float("nan")
    if not (isfinite(value) and abs(value) < 1e9):
        raise ValueError(
            f"line {line}: {column} is {text[:20]!r}, not a finite number. Remove the angle that did not "
            f"converge in the tool and export the polar again."
        )
    return value


def _level(table, columns):
    """The rows without a sideslip or bank angle, and how many were left out."""
    level = [
        (line, row)
        for line, row in table
        if all(abs(row[column]) < LEVEL_DEG for column in columns)
    ]
    if not level:
        raise ValueError(
            "every row has a sideslip or bank angle, and level flight has none. Run a range of angles of "
            "attack at zero sideslip and export that polar."
        )
    return level, len(table) - len(level)


def _rising(rows):
    """The rows from the lowest lift up to the highest in order of angle, each with more lift than the one before."""
    rows = sorted(rows, key=lambda row: (row.alpha_deg, row.cl))
    top = max(range(len(rows)), key=lambda i: rows[i].cl)
    start = min(range(top + 1), key=lambda i: (rows[i].cl, -i))
    kept = []
    for row in rows[start : top + 1]:
        if not kept or row.cl > kept[-1].cl:
            kept.append(row)
    return tuple(kept)


def _check_drag(level, viscous_name, remedy):
    """Refuse drag that cannot be used; level holds (line, (CL, CD, induced CD, viscous CD)) of each row."""
    if not any(viscous for _, (_, _, _, viscous) in level):
        raise ValueError(
            f"{viscous_name} is zero in every row, so the polar holds no viscous drag and would promise "
            f"far too much endurance. {remedy}"
        )
    for line, (_, cd, induced, _) in level:
        if cd <= 0 or cd < induced:
            wrong = "not positive" if cd <= 0 else f"below its induced part, {induced:g}"
            raise ValueError(
                f"line {line}: the drag coefficient {cd:g} is {wrong}. Check the analysis and export the "
                f"polar again."
            )


def _too_few(count):
    return ValueError(
        f"only {_rows_text(count, 'can be used')}, and the interpolation in lift needs at least "
        f"{MIN_ROWS}. Compute more angles of attack at zero sideslip, {MORE_ANGLES}."
    )


def _read_plane_polar(tool, lines, header, names, source_name, sha256):
    """An XFLR5 or flow5 plane polar: every row has its airspeed."""
    flow, first = tool == "flow5", []
    speed_name, angles = "QInf", ["alpha", *(["Beta"] if "Beta" in names else [])]
    if flow:
        count = next((i for i, name in enumerate(names) if NUMBER.fullmatch(name)), len(names))
        names, first = names[:count], names[count:]  # flow5 7.57 has no line break between them
        stated = next((line.strip() for line in lines[:header] if STATED_VARYING.match(line)), None)
        if stated:  # flow5 7.53 writes one row of a stability polar, too few to show what varies
            raise ValueError(
                f"the file says {stated}, and in a control (type 6) or stability (type 7) polar the rows "
                f"do not share one control setting and mass. {OTHER_KIND}"
            )
        for quantity, unit in (("V", "m/s"), ("Lift", "N"), ("Mass", "kg")):
            found = next((column for column in names if column.startswith(f"{quantity} (")), None)
            if found != f"{quantity} ({unit})":
                raise ValueError(
                    f"the column {found or quantity} is not in {unit}. In flow5's preferences choose m/s, "
                    f"N and kg as the units, and export the polar again."
                )
        speed_name, angles = "V (m/s)", [1, 2, 3]
    table = _table(
        lines,
        header,
        names,
        (
            *DRAG_COLUMNS[tool],
            speed_name,
            *(["Lift (N)"] if flow else ["CL"]),
            *angles,
            *(FLOW5_FIXED if flow else []),
        ),
        first=first,
    )
    level, sideslip = _level(table, range(7, 6 + len(angles)))
    _check_drag(
        [(line, row[:4]) for line, row in level],
        DRAG_COLUMNS[tool][3],
        f"In {tool} switch the viscous analysis on, run the polar again and export it.",
    )
    for line, row in level:
        if not 0 < row[4] < 1000:
            raise ValueError(
                f"line {line}: the airspeed {row[4]:g} m/s is not possible. Export the polar again."
            )
    for name, column in zip(FLOW5_FIXED if flow else (), (-2, -1)):
        values = [row[column] for _, row in level]
        if min(values) != max(values):
            raise ValueError(
                f"{name} runs from {min(values):g} to {max(values):g}, as in a control (type 6) or "
                f"stability (type 7) polar, so the rows do not share one control setting and mass. "
                f"{OTHER_KIND}"
            )
    rows = [
        Row(alpha, cl, cd, induced, speed) for _, (cl, cd, induced, _, speed, _, alpha, *_) in level
    ]
    if len(rows) < MIN_ROWS:
        raise _too_few(len(rows))
    kind, steady = _kind(rows)
    curve = _rising(steady)
    if len(curve) < MIN_ROWS:
        raise _too_few(len(curve))
    left_out = [
        _rows_text(count, what)
        for count, what in (
            (sideslip, "with sideslip or bank"),
            (len(rows) - len(steady), "whose lift is not that of the others"),
            (len(steady) - len(curve), "outside the rising part of the lift curve"),
        )
        if count
    ]
    density_area = None
    if flow:
        ratios = [
            2 * lift / (cl * speed * speed)
            for _, (cl, _, _, _, speed, lift, *_) in level
            if abs(cl) > 0.05 and lift
        ]
        density_area = median(ratios) if ratios else None
        start = next(  # in a script's file this line, with Nb. in flow5 7.53, comes before the two names
            (i for i in range(header) if re.match(r"Nbr?\. of data points =", lines[i])), -1
        )
        plane, polar, *_ = (*(line.strip() for line in lines[start + 1 : header]), "", "")
        version = ""
    else:
        head = "\n".join(lines[:header])
        found = re.search(r"xflr5[ _]*v(\S+)", head, re.IGNORECASE)
        version = found[1] if found else ""
        plane, polar = (
            found[1].strip() if (found := re.search(rf"^{what} name *:,?(.*)$", head, re.M)) else ""
            for what in ("(?:Plane|Wing)", "(?:Polar|Wing polar)")
        )
    return PolarFile(
        tool,
        version,
        plane,
        polar,
        kind,
        source_name,
        sha256,
        (LiftCurve(curve),),
        tuple(left_out),
        density_area,
    )


def _kind(rows):
    """Fixed speed or fixed lift, from the rows alone, as the header can name a speed on a fixed-lift polar; and the
    rows of that kind. The lifting-line method can end a row before its airspeed fits the fixed lift, above all at
    little lift: LLTTask::iterate in flow5 only waits for the induced angles."""
    angles, speeds = [row.alpha_deg for row in rows], [row.motion for row in rows]
    if max(angles) - min(angles) < LEVEL_DEG:
        raise ValueError(
            f"every row has the same angle of attack, {angles[0]:g}°, so this fixed-angle polar does not "
            f"say how the drag depends on the lift. {OTHER_KIND}"
        )
    if max(speeds) <= min(speeds) * (1 + SPEED_SPREAD):
        return FIXED_SPEED, rows
    lift = [row.cl * row.motion * row.motion for row in rows]
    middle = median(lift)
    steady = [row for row, value in zip(rows, lift) if abs(value - middle) <= LIFT_SPREAD * middle]
    if middle > 0 and len(rows) - len(steady) <= LIFT_MISSES * len(rows):
        return FIXED_LIFT, steady
    raise ValueError(
        f"the airspeed runs from {min(speeds):.1f} to {max(speeds):.1f} m/s and CL V² is not constant, so "
        f"this is neither a fixed-speed nor a fixed-lift polar. {OTHER_KIND}"
    )


def _read_vspaero(tool, lines, header, names, source_name, sha256):
    """A VSPAERO .polar file: a lift curve at each of its Reynolds and Mach numbers."""
    lift = "CLtot" if "CLtot" in names else "CL"
    if not {lift, "CDi", "CDo"} <= set(names):
        raise ValueError(
            "the columns CL or CLtot, CDo and CDi were not all found. Take the .polar file as VSPAERO "
            "writes it."
        )
    table = _table(
        lines,
        header,
        names,
        (lift, "CDtot", "CDi", "CDo", "AoA", "Beta", "Mach", "Re/1e6"),
        unnamed=1,
    )
    level, sideslip = _level(table, [5])
    slow = [(line, row) for line, row in level if 0 <= row[6] <= MAX_MACH + ROUNDING]
    if not slow:
        raise ValueError(
            f"the polar was computed at Mach {_span([row[6] for _, row in level], 'g')}, above the "
            f"{MAX_MACH:g} up to which Studio's low-speed chain holds. In VSPAERO set the Mach number of "
            f"the flight, or 0, and compute the polar again."
        )
    _check_drag(
        [(line, row[:4]) for line, row in slow],
        "CDo",
        "In VSPAERO enter the flight's Reynolds number (ReCref), compute the polar again and load it.",
    )
    groups = {}
    for line, (cl, cd, induced, _, alpha, _, mach, millions) in slow:
        if not 0 < millions < 1e5:
            raise ValueError(
                f"line {line}: the Reynolds number {millions:g} million is not possible. Enter ReCref in "
                f"VSPAERO and compute the polar again."
            )
        groups.setdefault((millions * 1e6, mach), []).append(
            Row(alpha, cl, cd, induced, millions * 1e6)
        )
    curves = {key: _rising(rows) for key, rows in groups.items()}
    kept = {key: rows for key, rows in curves.items() if len(rows) >= MIN_ROWS}
    if not kept:
        raise _too_few(max(map(len, curves.values())))
    left_out = tuple(
        _rows_text(count, what)
        for count, what in (
            (sideslip, "with sideslip"),
            (len(level) - len(slow), f"above Mach {MAX_MACH:g}"),
            (
                sum(len(rows) for key, rows in groups.items() if key not in kept),
                f"at a Reynolds or Mach number with under {MIN_ROWS} usable angles",
            ),
            (
                sum(len(groups[key]) - len(rows) for key, rows in kept.items()),
                "outside the rising part of the lift curve",
            ),
        )
        if count
    )
    return PolarFile(
        tool,
        "",
        "",
        "",
        FIXED_REYNOLDS,
        source_name,
        sha256,
        tuple(LiftCurve(kept[key], key[1]) for key in sorted(kept)),
        left_out,
    )


# A layout is known by its column headings; a version line is not needed.
_READERS = (
    ("VSPAERO", ("Re/1e6", "Beta", "Mach", "AoA", "CDtot"), _read_vspaero),
    ("flow5", ("Ctrl", *DRAG_COLUMNS["flow5"]), _read_plane_polar),
    ("XFLR5", ("alpha", *DRAG_COLUMNS["XFLR5"], "QInf"), _read_plane_polar),
)


def read_files(files) -> tuple[PolarFile, ...]:
    """One to MAX_FILES (raw bytes, name) pairs that together describe one aircraft."""
    files = list(files)
    if not 1 <= len(files) <= MAX_FILES:
        raise ValueError(
            f"{len(files)} files were chosen. Load one to {MAX_FILES} polars of one aircraft together."
        )
    first, *others = read = [read_file(raw, name) for raw, name in files]
    for other in others:
        for what, mine, theirs in (
            ("tool", first.tool, other.tool),
            ("plane", first.plane, other.plane),
            ("kind of polar", first.kind, other.kind),
        ):
            if mine != theirs:
                raise ValueError(
                    f"{first.source_name} and {other.source_name} differ in the {what}, "
                    f"{mine or 'not named'} and {theirs or 'not named'}. Load polars of one aircraft, one "
                    f"tool and one kind together."
                )
    return tuple(read)


def read_polars(
    files, reference_area_m2, altitude_m=0.0, reference_chord_m=None
) -> "AircraftPolar":
    """The polar of one aircraft from one to eight (raw bytes, name) pairs and the reference values they leave out:
    altitude_m is the altitude of an XFLR5 or flow5 analysis, reference_chord_m VSPAERO's Cref."""
    return with_references(read_files(files), reference_area_m2, altitude_m, reference_chord_m)


# The polar with its reference values


@dataclass(frozen=True)
class Curve:
    """A lift curve with its Reynolds numbers: per metre for XFLR5 and flow5, as the aircraft is the same, and with
    the reference chord for VSPAERO."""

    rows: tuple[Row, ...]  # in rising order of lift
    reynolds_rows: tuple[float, ...]  # one per row
    mach: float
    source_name: str
    mass_kg: float | None = None  # the mass that a fixed-lift polar stands for

    @property
    def reynolds(self):
        """The Reynolds number of a curve that has only one."""
        return self.reynolds_rows[0]

    @property
    def lift_range(self):
        return self.rows[0].cl, self.rows[-1].cl

    def holds(self, cl):
        low, high = self.lift_range
        return low - LIFT_ROUNDING <= cl <= high + LIFT_ROUNDING

    def at(self, cl):
        """(Reynolds number, CD, CDi): the drag is linear in CL, and all three are held at the curve's ends. Re^-2 is
        linear in CL, which is exact for a fixed lift, where CL V² is constant."""
        i = min(max(1, bisect_left(self.rows, cl, key=lambda row: row.cl)), len(self.rows) - 1)
        a, b = self.rows[i - 1], self.rows[i]
        t = min(1.0, max(0.0, (cl - a.cl) / (b.cl - a.cl)))
        slow, fast = self.reynolds_rows[i - 1], self.reynolds_rows[i]
        reynolds = slow if slow == fast else (slow**-2 + t * (fast**-2 - slow**-2)) ** -0.5
        return reynolds, a.cd + t * (b.cd - a.cd), a.induced_cd + t * (b.induced_cd - a.induced_cd)


@dataclass(frozen=True)
class Coefficients:
    cl: float
    cd: float
    induced_cd: float
    used: str  # how the polar was used, in words


@dataclass(frozen=True)
class _Miss:
    """Why the polar holds no drag for a flight condition."""

    end: str  # as in Outside
    cl: float
    reynolds: float  # the flight's
    limit: float = 0.0  # the end of the lift curve, when the lift is the reason
    nearest: float = 0.0  # the nearest Reynolds number of the polar, when that is the reason
    mass_kg: float | None = None


@dataclass(frozen=True)
class AircraftPolar:
    tool: str
    version: str
    plane: str
    kind: str
    files: tuple[PolarFile, ...]
    curves: tuple[Curve, ...]  # in rising order of mass, or of Reynolds number and Mach number
    area_m2: float  # the reference area of every coefficient
    altitude_m: float | None  # of an XFLR5 or flow5 analysis
    chord_m: float | None  # VSPAERO's reference chord

    basis = "model"  # of the chain's drag steps
    terms = (
        "(CD − CDi)",
        "CDi from the same polar",
    )  # the drag that is not induced, and the induced drag

    @property
    def title(self):
        """Tool, version and kind: "XFLR5 6.62 fixed-lift polar"."""
        return f"{self.tool}{f' {self.version}' if self.version else ''} {self.kind} polar"

    @property
    def source(self):
        """The title, then each file with its fingerprint and the reference area."""
        files = ", ".join(
            f"{item.source_name} (SHA-256 {item.sha256[:12]}…)" for item in self.files
        )
        return f"{self.title}, {files}, reference area {self.area_m2:g} m²"

    def _reynolds(self, speed_m_s, air):
        return air.density_kg_m3 * speed_m_s * (self.chord_m or 1.0) / air.viscosity_pa_s

    def _speed(self, reynolds, air):
        return reynolds * air.viscosity_pa_s / (air.density_kg_m3 * (self.chord_m or 1.0))

    def coefficients(self, mass_kg, speed_m_s, air: aero.Atmosphere) -> Coefficients:
        """The lift coefficient of level flight and the polar's drag there, or Outside: why not, and what to change."""
        found = self._find(mass_kg, speed_m_s, air)
        if isinstance(found, Coefficients):
            return found
        explain = (
            self._lift_text
            if found.end.endswith("lift")
            else self._mass_text
            if self.kind == FIXED_LIFT
            else self._speed_text
            if self.kind == FIXED_SPEED
            else self._recref_text
        )
        raise Outside(
            f"At {speed_m_s:.1f} m/s {explain(found, mass_kg, speed_m_s, air)}", found.end
        )

    def _find(self, mass_kg, speed_m_s, air):
        """Coefficients, or the _Miss that says why there are none."""
        cl = 2 * mass_kg * aero.G / (air.density_kg_m3 * speed_m_s * speed_m_s * self.area_m2)
        flight = self._reynolds(speed_m_s, air)
        curves = self.curves
        if (
            self.kind == FIXED_LIFT
        ):  # its Reynolds number depends on the lift, so the lift is looked up first
            curves = [curve for curve in curves if curve.holds(cl)]
            if not curves:
                return _lift_miss(cl, flight, self.curves)
        elif (
            self.kind == FIXED_REYNOLDS
        ):  # for each Reynolds number, the curve nearest to the flight's Mach number
            mach, nearest = speed_m_s / air.sound_speed_m_s, {}
            for curve in sorted(curves, key=lambda curve: -abs(curve.mach - mach)):
                nearest[curve.reynolds] = curve
            curves = nearest.values()
        points = sorted(((*curve.at(cl), curve) for curve in curves), key=lambda point: point[0])
        below = next((point for point in reversed(points) if point[0] <= flight), None)
        above = next((point for point in points if point[0] > flight), None)
        bridged = below and above and above[0] <= below[0] * MAX_REYNOLDS_STEP * (1 + ROUNDING)
        if bridged and below[3].holds(cl) and above[3].holds(cl):
            t = log(flight / below[0]) / log(above[0] / below[0])
            return Coefficients(
                cl,
                below[1] + t * (above[1] - below[1]),
                below[2] + t * (above[2] - below[2]),
                f"interpolated between a Reynolds number {1 - below[0] / flight:.0%} below and one "
                f"{above[0] / flight - 1:.0%} above the flight's",
            )
        near = sorted(
            (
                point
                for point in (below, above)
                if point and abs(flight / point[0] - 1) <= aero.POLAR_REYNOLDS_TOLERANCE + ROUNDING
            ),
            key=lambda point: abs(flight / point[0] - 1),
        )
        for point in near:
            if point[3].holds(cl):
                return Coefficients(
                    cl,
                    point[1],
                    point[2],
                    f"computed within {abs(flight / point[0] - 1):.1%} of the "
                    f"flight's Reynolds number",
                )
        if near or bridged:
            return _lift_miss(
                cl, flight, [point[3] for point in near or (below, above) if not point[3].holds(cl)]
            )
        nearest = min(
            (point for point in (below, above) if point),
            key=lambda point: abs(log(flight / point[0])),
        )
        side = "low" if above else "high"
        end = {
            FIXED_LIFT: "polar mass",
            FIXED_SPEED: f"polar {side} speed",
            FIXED_REYNOLDS: f"polar {side} ReCref",
        }
        return _Miss(end[self.kind], cl, flight, nearest=nearest[0], mass_kg=nearest[3].mass_kg)

    def _covers(self, mass_kg, speed_m_s, air):
        return (
            mass_kg > 0
            and speed_m_s > 0
            and isinstance(self._find(mass_kg, speed_m_s, air), Coefficients)
        )

    def _lift_text(self, miss, mass_kg, speed_m_s, air):
        high = miss.end == "polar high lift"
        up, down = (ceil, floor) if high else (floor, ceil)
        ratio = max(0.0, miss.limit / miss.cl)
        speed = up(speed_m_s / sqrt(ratio) * 10) / 10 if ratio else 0
        mass = down(mass_kg * ratio * 100) / 100
        ways = []
        if self._covers(mass_kg, speed, air):
            ways.append(f"fly at {speed:.1f} m/s or {'faster' if high else 'slower'}")
        if self._covers(mass, speed_m_s, air):
            ways.append(f"enter a mass of {mass:.2f} kg or {'less' if high else 'more'}")
        ways.append(f"compute the polar {'to higher' if high else 'from lower'} angles of attack")
        advice = ", or ".join(ways)
        return (
            f"level flight needs a lift coefficient of {miss.cl:.3f}, {'above' if high else 'below'} the "
            f"{miss.limit:.3f} at which the polar {'ends' if high else 'starts'}. {advice[0].upper()}{advice[1:]}."
        )

    def _mass_text(self, miss, mass_kg, speed_m_s, air):
        ratio = miss.reynolds / miss.nearest
        low, high = _accepted_masses(mass_kg, ratio)
        off = (
            ceil(abs(ratio - 1) * 1000) / 1000
        )  # rounded up, so that it never reads as the 10.0% that is accepted
        return (
            f"the Reynolds number is {off:.1%} {'above' if ratio > 1 else 'below'} that of the "
            f"fixed-lift polar, which stands for {miss.mass_kg:.2f} kg and covers {low:.2f} to {high:.2f} kg, not "
            f"{mass_kg:.2f} kg. Compute a fixed-lift polar for {mass_kg:.2f} kg, or enter a mass in this range. "
            f"The polar's mass follows from its reference area and altitude, so check these too."
        )

    def _speed_text(self, miss, mass_kg, speed_m_s, air):
        reynolds = sorted(curve.reynolds for curve in self.curves)
        wanted = speed_m_s
        if (
            reynolds[0] < miss.reynolds < reynolds[-1]
        ):  # in a gap: the speed that bridges it, or a first step into it
            below = max(value for value in reynolds if value <= miss.reynolds)
            above = min(value for value in reynolds if value > miss.reynolds)
            wanted = self._speed(min(sqrt(below * above), below * MAX_REYNOLDS_STEP), air)
        many = len(self.curves) > 1
        return (
            f"the flight is outside the {self._bands(air)} that the fixed-speed polar{'s cover' if many else ' covers'}"
            f" within {aero.POLAR_REYNOLDS_TOLERANCE:.0%} of {'their' if many else 'its'} Reynolds number"
            f"{f' and across gaps of at most a factor of {MAX_REYNOLDS_STEP:g}' if many else ''}. Compute the polar "
            f"at {wanted:.1f} m/s too and load the files together, or compute a fixed-lift polar for {mass_kg:.2f} "
            f"kg, which covers level flight with one file."
        )

    def _bands(self, air):
        """The airspeeds that the Reynolds numbers of fixed-speed polars cover, in unbroken ranges."""
        bands = []
        for reynolds in sorted({curve.reynolds for curve in self.curves}):
            low, high = (
                self._speed(reynolds * (1 + side * aero.POLAR_REYNOLDS_TOLERANCE), air)
                for side in (-1, 1)
            )
            if bands and reynolds <= bands[-1][2] * MAX_REYNOLDS_STEP * (1 + ROUNDING):
                bands[-1] = bands[-1][0], high, reynolds
            else:
                bands.append((low, high, reynolds))
        return " and ".join(
            f"{ceil(low * 10 - 1e-6) / 10:.1f} to {floor(high * 10 + 1e-6) / 10:.1f} m/s"
            for low, high, _ in bands
        )

    def _recref_text(self, miss, mass_kg, speed_m_s, air):
        computed = [curve.reynolds for curve in self.curves]
        default = any(abs(value / VSPAERO_DEFAULT_REYNOLDS - 1) < 1e-6 for value in computed)
        low, high = (float(f"{self._reynolds(speed, air):.3g}") for speed in CHAIN_SPEEDS_M_S)
        count = (
            ceil(high / low - 1) + 1
        )  # evenly spaced values, so the first step is the widest ratio
        return (
            f"and a reference chord of {self.chord_m:g} m the Reynolds number is {miss.reynolds:,.0f}, but VSPAERO "
            f"computed this polar at {_span(computed, ',.0f')}{', which is its default' if default else ''}. Enter "
            f"ReCref from {low:,.0f} to {high:,.0f} in {count} evenly spaced values, which covers the chain's "
            f"Reynolds numbers from {CHAIN_SPEEDS_M_S[0]:g} to {CHAIN_SPEEDS_M_S[1]:g} m/s, compute the "
            f"polar again and load it."
        )

    def covered_speeds(self, mass_kg, altitude_m):
        """The airspeeds at which this mass in level flight finds its drag in the polar, in words."""
        air, (low, high) = aero.atmosphere(altitude_m), COVERED_SPEEDS_M_S
        runs = []
        for tenth in range(round(low * 10), round(high * 10) + 1):
            if self._covers(mass_kg, tenth / 10, air):
                if runs and runs[-1][1] == tenth - 1:
                    runs[-1][1] = tenth
                else:
                    runs.append([tenth, tenth])
        return (
            " and ".join(f"{_span((a / 10, b / 10), '.1f')} m/s" for a, b in runs)
            or f"no airspeed from {low:g} to {high:g} m/s"
        )

    def mass_text(self):
        """The mass that each fixed-lift polar stands for and the masses that it covers; "" for the other kinds."""
        texts = []
        for curve in self.curves if self.kind == FIXED_LIFT else ():
            low, high = _accepted_masses(curve.mass_kg, 1.0)
            texts.append(
                f"Its fixed lift carries {curve.mass_kg:.2f} kg at {self.altitude_m:,.0f} m, so it stands for "
                f"masses of {low:.2f} to {high:.2f} kg there."
            )
        return " ".join(texts)

    def note(self, mass_kg, altitude_m):
        """What is loaded and what it covers, for the card. It can hold file and plane names: show it as plain text."""
        plane = f" of {self.plane}" if self.plane else ""
        reference = (
            f"reference chord {self.chord_m:g} m"
            if self.kind == FIXED_REYNOLDS
            else f"computed at {self.altitude_m:,.0f} m"
        )
        left_out = "; ".join(
            f"{item.source_name}, {', '.join(item.left_out)}"
            for item in self.files
            if item.left_out
        )
        return " ".join(
            filter(
                None,
                (
                    f"{self.title}{plane}: {', '.join(item.source_name for item in self.files)}. Reference area "
                    f"{self.area_m2:g} m², {reference}.",
                    self.mass_text(),
                    f"At {mass_kg:.2f} kg and {altitude_m:,.0f} m it covers {self.covered_speeds(mass_kg, altitude_m)}.",
                    f"Left out: {left_out}." if left_out else "",
                ),
            )
        )

    @property
    def narrow(self):
        """Why one fixed-speed polar covers so little, for the card's summary; "" for the other kinds."""
        if self.kind != FIXED_SPEED or len(self.curves) > 1:
            return ""
        return (
            f"One fixed-speed polar covers only the airspeeds within {aero.POLAR_REYNOLDS_TOLERANCE:.0%} of its "
            f"own, so these are the best of a narrow band. A fixed-lift polar, or polars at more airspeeds loaded "
            f"together, cover more."
        )

    def export_values(self):
        """The values of EXPORT_COLUMNS that this polar has."""

        def joined(items, form=""):
            return " | ".join(format(item, form) for item in items)

        values = {
            "tool": self.tool,
            "version": self.version,
            "plane": self.plane,
            "kind": self.kind,
            "names": joined(item.polar for item in self.files),
            "files": joined(item.source_name for item in self.files),
            "sha256": joined(item.sha256 for item in self.files),
            "reference_area_m2": self.area_m2,
            "basis": self.basis,
        }
        if self.kind == FIXED_REYNOLDS:
            return values | {
                "reference_chord_m": self.chord_m,
                "reynolds": joined(sorted({curve.reynolds for curve in self.curves}), ".9g"),
                "mach": joined(sorted({curve.mach for curve in self.curves}), "g"),
            }
        values["altitude_m"] = self.altitude_m
        return values | (
            {"masses_kg": joined((curve.mass_kg for curve in self.curves), ".6g")}
            if self.kind == FIXED_LIFT
            else {"speeds_m_s": joined((item.speed_m_s for item in self.files), "g")}
        )


def _lift_miss(cl, flight, curves):
    """The miss at the end of the lift curves that the flight needs to go beyond; none of the curves holds cl."""
    tops = [curve.lift_range[1] for curve in curves if cl > curve.lift_range[1] + LIFT_ROUNDING]
    if tops:
        return _Miss("polar high lift", cl, flight, limit=max(tops))
    return _Miss("polar low lift", cl, flight, limit=min(curve.lift_range[0] for curve in curves))


def _accepted_masses(mass_kg, ratio):
    """The masses that the Reynolds number rule accepts when mass_kg flies at ratio times the Reynolds number of a
    fixed-lift polar: at one lift coefficient the airspeed varies as the square root of the mass."""
    low, high = (
        mass_kg * ((1 + side * aero.POLAR_REYNOLDS_TOLERANCE) / ratio) ** 2 for side in (-1, 1)
    )
    return ceil(low * 100 - 1e-6) / 100, floor(high * 100 + 1e-6) / 100


def with_references(
    read, reference_area_m2, altitude_m=0.0, reference_chord_m=None
) -> AircraftPolar:
    """The polar from files that read_files() has read and the reference values they leave out."""
    kind, curves = read[0].kind, []
    if not (isfinite(reference_area_m2) and reference_area_m2 > 0):
        raise ValueError(
            f"The reference area must be a positive finite value, not {reference_area_m2:g} m²."
        )
    if kind == FIXED_REYNOLDS:
        altitude_m = None
        if reference_chord_m is None or not (isfinite(reference_chord_m) and reference_chord_m > 0):
            raise ValueError(
                "The reference chord, VSPAERO's Cref, must be a positive finite value in m."
            )
        curves = [
            Curve(curve.rows, tuple(row.motion for row in curve.rows), curve.mach, item.source_name)
            for item in read
            for curve in item.curves
        ]
    else:
        reference_chord_m = None
        if not (isfinite(altitude_m) and 0 <= altitude_m <= 11_000):
            raise ValueError(
                f"The altitude of the analysis must be between 0 and 11,000 m, not {altitude_m:,g} m."
            )
        air = aero.atmosphere(altitude_m)
        density_area, per_speed = (
            air.density_kg_m3 * reference_area_m2,
            air.density_kg_m3 / air.viscosity_pa_s,
        )
        for item in read:
            stated, rows = item.density_area_kg_m, item.curves[0].rows
            if stated is not None and abs(stated / density_area - 1) > AREA_TOLERANCE:
                raise ValueError(
                    f"{item.source_name}: the lift and the lift coefficient in the file give a reference area of "
                    f"{stated / air.density_kg_m3:.4g} m² at {altitude_m:,.0f} m, not {reference_area_m2:g} m². Enter "
                    f"that area, or the altitude and the area of the flow5 analysis."
                )
            if kind == FIXED_LIFT:
                curves.append(
                    Curve(
                        rows,
                        tuple(row.motion * per_speed for row in rows),
                        0.0,
                        item.source_name,
                        density_area * item.lift_constant / (2 * aero.G),
                    )
                )
            else:  # the printed airspeed is rounded, so one value stands for every row
                curves.append(
                    Curve(rows, (item.speed_m_s * per_speed,) * len(rows), 0.0, item.source_name)
                )
    curves.sort(key=lambda curve: (curve.mass_kg or 0, curve.reynolds, curve.mach))
    for a, b in zip(curves, curves[1:]):
        if (
            b.mass_kg <= a.mass_kg * (1 + LIFT_SPREAD)
            if kind == FIXED_LIFT
            else b.reynolds <= a.reynolds * (1 + SPEED_SPREAD) and a.mach == b.mach
        ):
            what = {
                FIXED_SPEED: "airspeed",
                FIXED_LIFT: "mass",
                FIXED_REYNOLDS: "Reynolds number and Mach number",
            }
            raise ValueError(
                f"{a.source_name} and {b.source_name} were computed at the same {what[kind]}. Load one "
                f"polar for each {what[kind]}."
            )
    return AircraftPolar(
        read[0].tool,
        " | ".join(dict.fromkeys(item.version for item in read if item.version)),
        read[0].plane,
        kind,
        tuple(read),
        tuple(curves),
        reference_area_m2,
        altitude_m,
        reference_chord_m,
    )


EXPORT_COLUMNS = (
    "tool",
    "version",
    "plane",
    "kind",
    "names",
    "files",
    "sha256",
    "reference_area_m2",
    "reference_chord_m",
    "altitude_m",
    "speeds_m_s",
    "masses_kg",
    "reynolds",
    "mach",
    "basis",
    "cd0",
    "k",
    "lift_coefficients",
)


def export_columns(polar) -> dict:
    """The columns that name the polar in the exports of the cards, empty without one."""
    values = {} if polar is None else polar.export_values()
    return {f"aircraft_polar_{name}": values.get(name, "") for name in EXPORT_COLUMNS}
