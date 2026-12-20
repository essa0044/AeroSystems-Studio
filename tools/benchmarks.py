"""Compare Studio with a spreadsheet and a MATLAB-language script on registered measurements (roadmap 8.6).

From the checkout, in the Studio environment:

    python -m tools.benchmarks workbook          # write benchmarks/cyclone-drive.fods again
    python -m tools.benchmarks workbook --out D  # also write every workbook, the X8 one included, to D
    python -m tools.benchmarks run               # recalculate in LibreOffice, run GNU Octave, compare
    python -m tools.benchmarks run --record      # and save the outputs in benchmarks/results/
    python -m tools.benchmarks tables            # print the tables of docs/benchmarks.md
    python -m tools.benchmarks studio --case K   # print Studio's result for one case, as run times it

LibreOffice (soffice) and GNU Octave (octave-cli) run as separate programs, and nothing in aerostudio/
calls them. Studio's side, the scoring and the saved outputs need neither. The protocol, results and
unavailable comparisons are in docs/benchmarks.md.
"""

import argparse
import csv
import hashlib
import io
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import date
from math import fsum, sqrt, ulp
from pathlib import Path
from statistics import fmean, median
from xml.etree import ElementTree
from xml.sax.saxutils import escape, quoteattr

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from aerostudio import __version__, cyclone, datasets, measurement_checks  # noqa: E402

BENCHMARKS = ROOT / "benchmarks"
RESULTS = BENCHMARKS / "results"
RUNS = RESULTS / "runs.json"
FORMAT = "aerostudio.benchmarks.v1"
DATA = "aerostudio/data/measured_flights/"
TOOLS = ("libreoffice", "octave")
NAMES = {
    "studio": "Studio",
    "libreoffice": "Spreadsheet: LibreOffice Calc",
    "octave": "MATLAB language: GNU Octave",
}
# Each program runs this often. Its outputs must be identical, and the median time is kept.
REPEATS = 3
# Every sheet as UTF-8 CSV. The tokens: comma (44), double quote (34), UTF-8 (76), from line 1, no column
# formats, en-US (1033) so that a full stop separates decimals, text cells not all quoted, a token for
# import only, the stored values rather than those shown, no formulas, spaces kept, and -1 for each sheet
# in a file of its own. LibreOffice still writes at most 15 significant digits.
CSV_FILTER = "csv:Text - txt - csv (StarCalc):44,34,76,1,,1033,false,true,false,false,false,-1"
TIMEOUT_S = 900
# A tool's own bias and RMSE must equal those of its saved predictions to this relative difference. The
# spreadsheet's predictions are saved with 15 significant digits.
SUMMARY_TOLERANCE = 1e-11
# Doubling every measured value must double every prediction of the spreadsheet to this relative difference
DOUBLING_TOLERANCE = 1e-13
OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"
TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
STORED = ("value", "string-value", "boolean-value", "date-value", "time-value", "value-type")

# Comparisons that this slice could not make, listed separately in docs/benchmarks.md
UNAVAILABLE = (
    {
        "comparison": "MATLAB",
        "reason": "No MATLAB licence is available here. GNU Octave 8.4.0 ran the same MATLAB-language "
        "scripts instead, so MATLAB's own interp1, textscan and mean were not run.",
        "needed": "A MATLAB licence. Call each script in benchmarks/ with the paths that run gives "
        "Octave, then compare its points file with Studio as run does.",
    },
    {
        "comparison": "eCalc",
        "reason": "eCalc is closed and web-only, and its host cannot be reached from this environment, "
        "so it was not tried.",
        "needed": "An eCalc account on a computer that can reach it, the Cyclone's motor, propeller and "
        "controller in its database, and a record of every input typed and every output read, on the "
        "seconds that Studio supports.",
    },
    {
        "comparison": "Task time",
        "reason": "It needs the supervised trials of roadmap 8.7. Machine time, reported separately, is "
        "not task time.",
        "needed": "Time each participant from receiving a case's registered CSV and task sheet to a "
        "written supported count, bias and RMSE: in Studio, in a spreadsheet built from the CSV, and in "
        "a MATLAB-language script written or adapted for it, without installation. Record each "
        "participant's experience, interventions and errors.",
    },
)

# Core MATLAB functions that the scripts may call, each documented in MATLAB without a toolbox
MATLAB_FUNCTIONS = frozenset(
    """abs all any cell error exist false fclose fgetl find fopen fprintf interp1 isempty isnan mean
    numel size sortrows sprintf sqrt strcmp strtrim sum textscan true unique version zeros""".split()
)
KEYWORDS = frozenset("case else elseif for function if return switch while".split())
# Octave's own syntax, which MATLAB rejects or reads otherwise. Octave's parser refuses only the operators
# (!, !=, ++, +=), and only when its language-extension warning is an error: not end keywords, # comments,
# double-quoted strings or indexing an expression's result.
OCTAVE_ONLY = re.compile(
    r'#|"|!|\+\+|--|[-+*/^]=|\*\*|[)\]]\(|\b(?:endfunction|endif|endfor|endwhile|endswitch|'
    r"end_try_catch|end_unwind_protect|unwind_protect\w*|do|until)\b"
)


@dataclass(frozen=True)
class Case:
    key: str
    title: str
    dataset: str
    files: tuple[str, ...]
    script: str  # the MATLAB-language function in benchmarks/
    textscan: str  # the format with which the script reads each file
    command: str  # Studio's own command for the same result
    licence: str
    committed: bool  # whether benchmarks/ keeps its workbook; the X8 workbook is 7.7 MB


CASES = {
    "cyclone-drive": Case(
        "cyclone-drive",
        "Cyclone right drive: the tunnel map against the test.mat flight seconds",
        "cyclone-drive",
        (DATA + "cyclone_tunnel.csv", DATA + "cyclone_flight.csv"),
        "cyclone_drive",
        "%f %f %f %f",
        "python -m aerostudio.cyclone",
        cyclone.LICENCE,
        True,
    ),
    "x8-voltage": Case(
        "x8-voltage",
        "Skywalker X8 voltage: a resistance fitted on 13 manoeuvres, scored on 4 withheld clips",
        "x8-2023-voltage",
        (DATA + "x8-2023-voltage.csv",),
        "x8_voltage",
        "%s %s %f %f %f",
        "python -m aerostudio.measurement_checks",
        "https://creativecommons.org/publicdomain/zero/1.0/",
        False,
    ),
}


@dataclass(frozen=True)
class Point:
    key: str  # a Cyclone second, or an X8 clip and its sample number from 1
    measured: float
    predicted: float | None
    reason: str = (
        ""  # why there is no prediction: airspeed, rpm, or reference (an X8 clip's first second)
    )


@dataclass(frozen=True)
class Score:
    points: int
    supported: int
    rejected: tuple[tuple[str, int], ...]  # (reason, count), by reason
    bias: float
    rmse: float
    largest: float  # the largest absolute error


@dataclass(frozen=True)
class Output:
    """One tool's result for one case: a prediction or a reason for each point, and its own summary."""

    tool: str
    points: tuple[Point, ...]
    summary: dict


# Inputs


def sha256(path: Path) -> str:
    """As the registry hashes it: a checkout that turned LF into CRLF still gives the committed hash."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def inputs(case: Case) -> list[dict]:
    """The case's files with their dataset id and registered SHA-256, each checked against the file."""
    files = {f["path"]: f["sha256"] for f in datasets.entry(case.dataset)["files"] if "path" in f}
    found = []
    for path in case.files:
        if path not in files:
            raise ValueError(f"{path} is not registered under {case.dataset}.")
        if sha256(ROOT / path) != files[path]:
            raise ValueError(f"{path} differs from its registered SHA-256.")
        found.append({"dataset": case.dataset, "path": path, "sha256": files[path]})
    return found


def attribution(case: Case) -> dict:
    entry = datasets.entry(case.dataset)
    return {
        "citation": entry["source"]["citation"],
        "links": entry["source"]["urls"],
        "terms": entry["terms"]["summary"],
        "licence": case.licence,
        "notice": entry["terms"]["notice"],
    }


def table(path) -> list[list[str]]:
    with (ROOT / path).open(encoding="utf-8", newline="") as stream:
        return list(csv.reader(stream))


# Studio's side


def studio(case: Case) -> Output:
    if case.key == "cyclone-drive":
        report = cyclone.check("test")
        points = tuple(
            Point(str(r.sample.start_s), r.sample.esc_input_w, r.predicted_w, r.exclusion)
            for r in report.rows
        )
        summary = {"supported": report.count, "bias_w": report.bias_w, "rmse_w": report.rmse_w}
        return Output("studio", points, summary)
    clips = measurement_checks.x8_clips()
    ohms = measurement_checks.resistance(clips)
    first = measurement_checks.SAMPLES_PER_SECOND
    points, summary = [], {"resistance_ohm": ohms}
    for clip in clips:
        if clip.split != "validation":
            continue
        # Studio reports each clip's RMSE. The predictions it scores are V0 - R (I - I0), with V0 and I0 the
        # means of the first second, evaluated in the order of measurement_checks.voltage_errors().
        i0, v0 = fmean(clip.current_a[:first]), fmean(clip.voltage_v[:first])
        own = [
            Point(f"{clip.name}:{n}", v, None, "reference")
            if n <= first
            else Point(f"{clip.name}:{n}", v, v0 - ohms * (i - i0))
            for n, (i, v) in enumerate(zip(clip.current_a, clip.voltage_v, strict=True), 1)
        ]
        errors = measurement_checks.voltage_errors(clip, ohms)
        rmse = errors["x8_voltage_rmse_mv"] / 1000
        if _relative(score(own).rmse, rmse) > 1e-12:
            raise RuntimeError(f"The predictions do not give Studio's RMSE for {clip.name}.")
        points += own
        summary[f"rmse_v:{clip.name}"] = rmse
        summary[f"constant_rmse_v:{clip.name}"] = errors["x8_constant_rmse_mv"] / 1000
    return Output("studio", tuple(points), summary)


# Scores


def score(points) -> Score:
    errors = [p.predicted - p.measured for p in points if p.predicted is not None]
    if not errors:
        raise ValueError("No supported points.")
    reasons = {}
    for p in points:
        if p.predicted is None:
            reasons[p.reason] = reasons.get(p.reason, 0) + 1
    n = len(errors)
    return Score(
        len(points),
        n,
        tuple(sorted(reasons.items())),
        fsum(errors) / n,
        sqrt(fsum(e * e for e in errors) / n),
        max(map(abs, errors)),
    )


def agreement(points, reference) -> tuple[float, tuple[str, ...]]:
    """The largest absolute difference in prediction where both predict, and the points whose support or
    reason differs."""
    other = {p.key: p for p in reference}
    if len(other) != len(points) or set(other) != {p.key for p in points}:
        raise ValueError("The outputs cover different points.")
    largest, differ = 0.0, []
    for p in points:
        q = other[p.key]
        if (p.predicted is None) != (q.predicted is None) or p.reason != q.reason:
            differ.append(p.key)
        elif p.predicted is not None:
            largest = max(largest, abs(p.predicted - q.predicted))
    return largest, tuple(differ)


def common(outputs) -> set[str]:
    """The points that every output predicts: the common supported conditions."""
    keys = [{p.key for p in o.points if p.predicted is not None} for o in outputs]
    return set.intersection(*keys)


def own_summary_differences(case: Case, output: Output) -> dict[str, float]:
    """The relative difference between each statistic the tool computed itself and the same statistic of its
    saved predictions."""
    s = score(output.points)
    if case.key == "cyclone-drive":
        expected = {
            "supported": s.supported,
            "rejected_airspeed": dict(s.rejected).get("airspeed", 0),
            "rejected_rpm": dict(s.rejected).get("rpm", 0),
            "bias_w": s.bias,
            "rmse_w": s.rmse,
        }
    else:
        expected = {"scored": s.supported, "bias_v": s.bias, "rmse_v": s.rmse}
        for clip in {p.key.split(":")[0] for p in output.points}:
            own = [p for p in output.points if p.key.startswith(clip + ":")]
            expected[f"rmse_v:{clip}"] = score(own).rmse
    return {
        name: _relative(float(output.summary[name]), value)
        for name, value in expected.items()
        if name in output.summary
    }


def _relative(a, b):
    return 0.0 if a == b else abs(a - b) / max(abs(a), abs(b))


# The workbooks: flat ODF, every result a formula that stores no value


@dataclass(frozen=True)
class Formula:
    text: str  # OpenFormula after "of:=": references such as [.B2] and [Tunnel.$C$2:.$C$14], ";" between arguments


@dataclass(frozen=True)
class Number:
    text: str  # the decimal text of the registered CSV, unchanged


def _number(text, scale=1):
    value = float(text)  # refuses anything that is not a number
    return Number(text if scale == 1 else repr(scale * value))


def _cell(content) -> str:
    if isinstance(content, Formula):
        return f"<table:table-cell table:formula={quoteattr('of:=' + content.text)}/>"
    if isinstance(content, Number):
        return f'<table:table-cell office:value-type="float" office:value="{content.text}"/>'
    return (
        f'<table:table-cell office:value-type="string"><text:p>{escape(content)}</text:p>'
        "</table:table-cell>"
    )


def _document(body: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<office:document xmlns:office="{OFFICE}" xmlns:table="{TABLE}" xmlns:text="{TEXT}" '
        'xmlns:of="urn:oasis:names:tc:opendocument:xmlns:of:1.2" office:version="1.3" '
        'office:mimetype="application/vnd.oasis.opendocument.spreadsheet">\n'
        f"<office:body>\n<office:spreadsheet>\n{body}</office:spreadsheet>\n</office:body>\n"
        "</office:document>\n"
    )


def fods(sheets: dict[str, list[list]]) -> str:
    out = io.StringIO()
    for name, rows in sheets.items():
        out.write(f"<table:table table:name={quoteattr(name)}>\n")
        for row in rows:
            out.write("<table:table-row>" + "".join(map(_cell, row)) + "</table:table-row>\n")
        out.write("</table:table>\n")
    return _document(out.getvalue())


# Two formulas that store stale results: a number, and a text. Neither is a benchmark result.
STALE = (
    '<table:table table:name="Check"><table:table-row>'
    '<table:table-cell office:value-type="float" office:value="2"/>'
    '<table:table-cell table:formula="of:=[.A1]+1" office:value-type="float" office:value="99"/>'
    '<table:table-cell table:formula=\'of:=IF([.A1]=2;"new";"other")\' '
    'office:value-type="string" office:string-value="stale"><text:p>stale</text:p></table:table-cell>'
    "</table:table-row></table:table>\n"
)


def _about(case: Case, method: str, scale) -> list[list]:
    source = attribution(case)
    rows = [
        [f"AeroSystems Studio benchmark workbook (roadmap 8.6): {case.title}"],
        ["Dataset", case.dataset],
    ]
    rows += [[f"{Path(f['path']).name} SHA-256", f["sha256"]] for f in inputs(case)]
    rows += [
        ["Source", source["citation"]],
        ["Source links", " ".join(source["links"])],
        ["Terms", f"{source['terms']}: {case.licence}. Notice: {source['notice']}"],
        ["Changes", "The registered table's values, unchanged. The workbook adds the formulas."],
        ["Method", method],
        ["Recalculated by build", Formula('INFO("release")')],
        [
            "Made by",
            "python -m tools.benchmarks workbook. Every result is a formula that stores no value, so a "
            "spreadsheet must calculate it. See docs/benchmarks.md.",
        ],
    ]
    if scale != 1:
        rows.append(["Check copy", f"Every measured value multiplied by {scale}. Not a result."])
    return rows


def cyclone_workbook(scale=1) -> str:
    """The Cyclone case in formulas: the registered tunnel and flight tables, Studio's interpolation and
    support rules, and the counts, bias and RMSE. A scale other than 1 multiplies every measured power."""
    case = CASES["cyclone-drive"]
    tunnel_rows, flight_rows = (table(path) for path in case.files)
    header = ["start_s", "airspeed_m_s", "rpm", "esc_input_w"]
    if tunnel_rows[0] != header or flight_rows[0] != header:
        raise ValueError("Unexpected Cyclone columns.")
    # Studio groups the tunnel points by airspeed and sorts each strip by rpm
    tunnel = sorted(tunnel_rows[1:], key=lambda r: (float(r[1]), float(r[2])))
    airspeeds = [float(r[1]) for r in tunnel]
    first = [airspeeds.index(s) + 1 for s in sorted(set(airspeeds))]
    t_end, s_end, f_end = len(tunnel) + 1, len(first) + 1, len(flight_rows)
    speed = f"[Strips.$A$2:.$A${s_end}]"
    first_row, count = f"[Strips.$B$2:.$B${s_end}]", f"[Strips.$C$2:.$C${s_end}]"
    rpm_col, power_col = f"[Tunnel.$C$2:.$C${t_end}]", f"[Tunnel.$D$2:.$D${t_end}]"
    strips = [["speed_m_s", "first_row", "points", "lowest_rpm", "highest_rpm"]]
    for n, row in enumerate(first, 2):
        strips.append(
            [
                Formula(f"[Tunnel.B{row + 1}]"),
                Formula(f"MATCH([.A{n}];[Tunnel.$B$2:.$B${t_end}];0)"),
                Formula(f"COUNTIF([Tunnel.$B$2:.$B${t_end}];[.A{n}])"),
                Formula(f"INDEX({rpm_col};[.B{n}])"),
                Formula(f"INDEX({rpm_col};[.B{n}]+[.C{n}]-1)"),
            ]
        )

    def segment(r, strip):
        # The tunnel row that starts the rpm segment on that strip, or "" for an rpm outside the strip
        start, points = f"INDEX({first_row};[.{strip}{r}])", f"INDEX({count};[.{strip}{r}])"
        within = (
            f"AND([.C{r}]>=INDEX([Strips.$D$2:.$D${s_end}];[.{strip}{r}]);"
            f"[.C{r}]<=INDEX([Strips.$E$2:.$E${s_end}];[.{strip}{r}]))"
        )
        match = f"MATCH([.C{r}];OFFSET([Tunnel.$C$2];{start}-1;0;{points};1);1)"
        return Formula(f'IF([.{strip}{r}]="";"";IF({within};{start}-1+MIN({match};{points}-1);""))')

    def power(r, row):
        y0, y1 = f"INDEX({power_col};[.{row}{r}])", f"INDEX({power_col};[.{row}{r}]+1)"
        x0, x1 = f"INDEX({rpm_col};[.{row}{r}])", f"INDEX({rpm_col};[.{row}{r}]+1)"
        return Formula(f'IF([.{row}{r}]="";"";{y0}+({y1}-{y0})*([.C{r}]-{x0})/({x1}-{x0}))')

    columns = ["lower_strip", "upper_strip", "lower_row", "lower_power_w", "upper_row"]
    columns += ["upper_power_w", "predicted_w", "exclusion", "error_w"]
    flight = [header + columns]
    for r, values in enumerate(flight_rows[1:], 2):
        low, high = f"INDEX({speed};[.E{r}])", f"INDEX({speed};[.F{r}])"
        flight.append(
            [_number(v) for v in values[:3]]
            + [_number(values[3], scale)]
            + [
                Formula(
                    f"IF(AND([.B{r}]>=MIN({speed});[.B{r}]<=MAX({speed}));"
                    f'MATCH([.B{r}];{speed};1);"")'
                ),
                Formula(f'IF([.E{r}]="";"";IF({low}=[.B{r}];[.E{r}];[.E{r}]+1))'),
                segment(r, "E"),
                power(r, "G"),
                segment(r, "F"),
                power(r, "I"),
                Formula(
                    f'IF(OR([.H{r}]="";[.J{r}]="");"";IF([.E{r}]=[.F{r}];[.H{r}];'
                    f"[.H{r}]+([.J{r}]-[.H{r}])*([.B{r}]-{low})/({high}-{low})))"
                ),
                Formula(f'IF([.E{r}]="";"airspeed";IF([.K{r}]="";"rpm";""))'),
                Formula(f'IF([.K{r}]="";"";[.K{r}]-[.D{r}])'),
            ]
        )
    seconds, predicted = f"[Flight.$A$2:.$A${f_end}]", f"[Flight.$K$2:.$K${f_end}]"
    reasons, errors = f"[Flight.$L$2:.$L${f_end}]", f"[Flight.$M$2:.$M${f_end}]"
    summary = [
        ["quantity", "value", "unit"],
        ["seconds", Formula(f"COUNT({seconds})"), "s"],
        ["supported", Formula(f"COUNT({predicted})"), "s"],
        ["rejected_airspeed", Formula(f'COUNTIF({reasons};"airspeed")'), "s"],
        ["rejected_rpm", Formula(f'COUNTIF({reasons};"rpm")'), "s"],
        [
            "mean_measured_w",
            Formula(f"SUMPRODUCT(ISNUMBER({predicted})*[Flight.$D$2:.$D${f_end}])/[.B3]"),
            "W",
        ],
        ["bias_w", Formula(f"AVERAGE({errors})"), "W"],
        ["rmse_w", Formula(f"SQRT(SUMSQ({errors})/COUNT({errors}))"), "W"],
    ]
    method = (
        "Interpolate right ESC input power linearly in rpm on each tunnel airspeed, then linearly in "
        "airspeed between the two tunnel airspeeds around the flight's. A second on a tunnel airspeed uses "
        "that strip alone. No prediction for an airspeed outside the tunnel airspeeds or an rpm outside a "
        "strip that is needed. Error is predicted minus measured, as in docs/cyclone.md."
    )
    return fods(
        {
            "About": _about(case, method, scale),
            "Tunnel": [header] + [[*map(_number, r[:3]), _number(r[3], scale)] for r in tunnel],
            "Strips": strips,
            "Flight": flight,
            "Summary": summary,
        }
    )


def x8_workbook(scale=1) -> str:
    """The X8 case in formulas: the registered samples, the pooled within-manoeuvre fit on the training
    clips, and each withheld clip scored after its first second against a constant voltage. A scale other
    than 1 multiplies every measured voltage."""
    case = CASES["x8-voltage"]
    rows = table(case.files[0])
    if rows[0] != ["split", "clip", "time_s", "current_a", "voltage_v"]:
        raise ValueError("Unexpected X8 columns.")
    names = list(dict.fromkeys(r[1] for r in rows[1:]))
    end, c_end = len(rows), len(names) + 1
    first = measurement_checks.SAMPLES_PER_SECOND
    clips = f"[Clips.$A$2:.$F${c_end}]"
    columns = ["sample", "training_current_deviation_a", "training_voltage_deviation_v"]
    samples = [rows[0] + columns + ["predicted_v", "error_v", "constant_error_v"]]
    for r, (split, clip, time_s, current, voltage) in enumerate(rows[1:], 2):
        scored = f'AND([.A{r}]="validation";[.F{r}]>{first})'
        samples.append(
            [split, clip, _number(time_s), _number(current), _number(voltage, scale)]
            + [
                Formula(f"IF([.B{r}]=[.B{r - 1}];[.F{r - 1}]+1;1)"),
                Formula(f'IF([.A{r}]="training";[.D{r}]-VLOOKUP([.B{r}];{clips};3;0);0)'),
                Formula(f'IF([.A{r}]="training";[.E{r}]-VLOOKUP([.B{r}];{clips};4;0);0)'),
                Formula(
                    f"IF({scored};VLOOKUP([.B{r}];{clips};6;0)-[Fit.$B$2]*"
                    f'([.D{r}]-VLOOKUP([.B{r}];{clips};5;0));"")'
                ),
                Formula(f'IF([.I{r}]="";"";[.I{r}]-[.E{r}])'),
                Formula(f'IF([.I{r}]="";"";VLOOKUP([.B{r}];{clips};6;0)-[.E{r}])'),
            ]
        )
    header = ["clip", "split", "mean_current_a", "mean_voltage_v", "first_second_current_a"]
    header += ["first_second_voltage_v", "first_row", "samples", "scored", "bias_v", "rmse_v"]
    per_clip = [header + ["constant_rmse_v"]]

    def window(column, n, size):
        return f"OFFSET([Samples.${column}$2];[.G{n}]-1;0;{size};1)"

    for n, name in enumerate(names, 2):
        every = f"[.H{n}]"
        per_clip.append(
            [
                name,
                Formula(f"INDEX([Samples.$A$2:.$A${end}];[.G{n}])"),
                Formula(f"AVERAGE({window('D', n, every)})"),
                Formula(f"AVERAGE({window('E', n, every)})"),
                Formula(f"AVERAGE({window('D', n, first)})"),
                Formula(f"AVERAGE({window('E', n, first)})"),
                Formula(f"MATCH([.A{n}];[Samples.$B$2:.$B${end}];0)"),
                Formula(f"COUNTIF([Samples.$B$2:.$B${end}];[.A{n}])"),
                Formula(f"COUNT({window('I', n, every)})"),
                Formula(f'IF([.I{n}]=0;"";AVERAGE({window("J", n, every)}))'),
                Formula(f'IF([.I{n}]=0;"";SQRT(SUMSQ({window("J", n, every)})/[.I{n}]))'),
                Formula(f'IF([.I{n}]=0;"";SQRT(SUMSQ({window("K", n, every)})/[.I{n}]))'),
            ]
        )
    current, voltage = f"[Samples.$G$2:.$G${end}]", f"[Samples.$H$2:.$H${end}]"
    errors = f"[Samples.$J$2:.$J${end}]"
    fit = [
        ["quantity", "value", "unit"],
        ["resistance_ohm", Formula(f"-SUMPRODUCT({current};{voltage})/SUMSQ({current})"), "ohm"],
        ["training_clips", Formula(f'COUNTIF([Clips.$B$2:.$B${c_end}];"training")'), ""],
        ["validation_clips", Formula(f'COUNTIF([Clips.$B$2:.$B${c_end}];"validation")'), ""],
        ["scored", Formula(f"COUNT({errors})"), ""],
        ["bias_v", Formula(f"AVERAGE({errors})"), "V"],
        ["rmse_v", Formula(f"SQRT(SUMSQ({errors})/COUNT({errors}))"), "V"],
    ]
    method = (
        "Fit the slope of voltage against current after subtracting each training manoeuvre's own means; "
        "the resistance is minus that slope. On each validation clip take V0 and I0 from its first second "
        f"({first} samples) and predict V0 - R (I - I0) from measured current for the rest. Compare with "
        "holding V0. Error is predicted minus measured, as in docs/measurement-checks.md."
    )
    return fods(
        {"About": _about(case, method, scale), "Fit": fit, "Clips": per_clip, "Samples": samples}
    )


WORKBOOKS = {"cyclone-drive": cyclone_workbook, "x8-voltage": x8_workbook}


def workbook_path(case: Case) -> Path:
    return BENCHMARKS / f"{case.key}.fods"


def formula_cells(text: str) -> tuple[int, int]:
    """The number of formula cells, and how many of them store a result that a spreadsheet could show
    without calculating it."""
    cells = stored = 0
    for cell in ElementTree.fromstring(text).iter(f"{{{TABLE}}}table-cell"):
        if f"{{{TABLE}}}formula" in cell.attrib:
            cells += 1
            stored += any(f"{{{OFFICE}}}{name}" in cell.attrib for name in STORED) or len(cell) > 0
    return cells, stored


# The MATLAB-language scripts


def _code(line: str) -> str:
    """A line of MATLAB without its comment, each string reduced to ''."""
    out, i = [], 0
    while i < len(line):
        ch = line[i]
        if ch == "%":
            break
        # A quote after a name, a closing bracket, a full stop or another quote transposes
        if ch == "'" and not (out and (out[-1].isalnum() or out[-1] in "_)]}.'")):
            i += 1
            while i < len(line) and (line[i] != "'" or line[i + 1 : i + 2] == "'"):
                i += 2 if line[i] == "'" else 1
            out.append("''")
        else:
            out.append(ch)
        i += 1
    return "".join(out)


def matlab_problems(text: str) -> list[str]:
    """Octave's own syntax in a script, and calls of anything but a core MATLAB function, a function of the
    script's own or one of its variables."""
    lines = [_code(line) for line in text.splitlines()]
    own = set()
    for line in lines:
        declared = re.match(
            r"\s*function\s+(?:(?:\[([^\]]*)\]|(\w+))\s*=\s*)?(\w+)\s*(?:\(([^)]*)\))?", line
        )
        if declared:
            own.update(re.findall(r"\w+", " ".join(filter(None, declared.groups()))))
            continue
        assigned = re.match(r"\s*(?:for\s+)?(\w+)\s*(?:[({][^=]*[)}])?\s*=(?!=)", line)
        if assigned:
            own.add(assigned.group(1))
        several = re.match(r"\s*\[([\w\s,~]+)\]\s*=(?!=)", line)
        if several:
            own.update(re.findall(r"\w+", several.group(1)))
    problems = []
    for number, line in enumerate(lines, 1):
        problems += [f"line {number}: {m.group()}" for m in OCTAVE_ONLY.finditer(line)]
        for name in re.findall(r"\b([A-Za-z]\w*)\s*\(", line):
            if name not in own | MATLAB_FUNCTIONS | KEYWORDS:
                problems.append(f"line {number}: {name}()")
    return problems


def script_path(case: Case) -> Path:
    return BENCHMARKS / f"{case.script}.m"


# The comparators


def soffice():
    return shutil.which("soffice") or shutil.which("libreoffice")


def octave():
    return shutil.which("octave-cli") or shutil.which("octave")


FINDERS = {"libreoffice": soffice, "octave": octave}


def _run(command, folder) -> tuple[str, float]:
    """The program's standard output and its wall-clock time."""
    started = time.perf_counter()
    result = subprocess.run(
        command, cwd=folder, capture_output=True, text=True, timeout=TIMEOUT_S, check=False
    )
    seconds = time.perf_counter() - started
    if result.returncode:
        raise RuntimeError(f"{Path(command[0]).name} failed ({result.returncode}): {result.stderr}")
    return result.stdout, seconds


def recalculate(text: str, folder: Path, name: str) -> tuple[dict, float]:
    """Let LibreOffice calculate a workbook that stores no results, and read every sheet back.

    LibreOffice 24.2 keeps a stored text result when it converts a file without a window (stored_results()
    shows it), so a workbook that stores any result is refused.
    """
    cells, stored = formula_cells(text)
    if stored or not cells:
        raise ValueError(f"{stored} of {cells} formula cells store a result.")
    return _convert(text, folder, name)


def stored_results(folder: Path) -> dict:
    """What LibreOffice reads back from formulas that store stale results, a number and a text."""
    sheets, _ = _convert(_document(STALE), folder, "stored")
    _, number, text = sheets["Check"][0]
    return {
        "number": {"stored": "99", "calculated": "3", "read": number},
        "text": {"stored": "stale", "calculated": "new", "read": text},
    }


def _convert(text: str, folder: Path, name: str) -> tuple[dict, float]:
    """Convert a workbook to CSV with LibreOffice and read every sheet back."""
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / f"{name}.fods"
    source.write_text(text, encoding="utf-8", newline="\n")
    out = folder / f"{name}-csv"
    command = [
        soffice(),
        f"-env:UserInstallation={(folder / 'profile').as_uri()}",  # its own profile: no settings, no lock
        "--headless",
        "--norestore",
        "--convert-to",
        CSV_FILTER,
        "--outdir",
        str(out),
        str(source),
    ]
    _, seconds = _run(command, folder)
    sheets = {}
    for path in sorted(out.glob(f"{name}-*.csv")):
        with path.open(encoding="utf-8", newline="") as stream:
            sheets[path.stem[len(name) + 1 :]] = list(csv.reader(stream))
    if not sheets:
        raise RuntimeError("LibreOffice wrote no sheets.")
    return sheets, seconds


def _quote(text) -> str:
    return "'" + str(text).replace("'", "''") + "'"


def _octave(code: str, folder: Path) -> float:
    command = [octave(), "--norc", "--no-history", "--quiet", "--no-window-system", "--eval", code]
    return _run(command, folder)[1]


def run_octave(case: Case, folder: Path, arguments) -> float:
    """Refuse a script with syntax of Octave's own, then run it."""
    script = script_path(case)
    problems = matlab_problems(script.read_text(encoding="utf-8"))
    if problems:
        raise ValueError(f"{script.name} is not plain MATLAB: {'; '.join(problems)}")
    code = "; ".join(
        [
            f"addpath({_quote(BENCHMARKS)})",
            "warning('error', 'Octave:language-extension')",
            f"__parse_file__({_quote(script)})",
            "warning('off', 'Octave:language-extension')",
            f"{case.script}({', '.join(map(_quote, arguments))})",
        ]
    )
    return _octave(code, folder)


def textscan_reads(case: Case, folder: Path) -> dict:
    """How many numbers of the case's files Octave's textscan, with the script's format, reads as a double
    other than the nearest one, and by how many units in the last place at most."""
    folder.mkdir(parents=True, exist_ok=True)
    code = []
    for n, path in enumerate(case.files):
        code.append(
            f"fid = fopen({_quote(ROOT / path)}, 'r'); fgetl(fid); "
            f"c = textscan(fid, {_quote(case.textscan)}, 'Delimiter', ','); fclose(fid); "
            "c = c(cellfun(@isnumeric, c)); "
            f"out = fopen({_quote(folder / f'{n}.csv')}, 'w'); "
            "fprintf(out, [repmat('%.17g,', 1, numel(c) - 1) '%.17g\\n'], [c{:}]'); fclose(out);"
        )
    _octave(" ".join(code), folder)
    columns = [i for i, f in enumerate(case.textscan.split()) if f == "%f"]
    numbers = other = largest = 0
    for n, path in enumerate(case.files):
        with (folder / f"{n}.csv").open(encoding="utf-8", newline="") as stream:
            read = list(csv.reader(stream))
        for row, got in zip(table(path)[1:], read, strict=True):
            for text, value in zip((row[i] for i in columns), got, strict=True):
                nearest, found = float(text), float(value)
                numbers += 1
                if found != nearest:
                    other += 1
                    largest = max(largest, round(abs(found - nearest) / ulp(nearest)))
    return {"numbers": numbers, "not_nearest_double": other, "largest_ulps": largest}


def version(command) -> str:
    result = subprocess.run(
        [command, "--version"], capture_output=True, text=True, timeout=120, check=False
    )
    lines = result.stdout.strip().splitlines()
    return lines[0] if lines else ""


def _float(text):
    return None if text == "" else float(text)


def _summary(rows) -> dict:
    if not rows or rows[0][:2] != ["quantity", "value"]:
        raise ValueError("Unexpected summary.")
    return {r[0]: r[1] for r in rows[1:]}


def spreadsheet(case: Case, folder: Path, scale=1) -> tuple[Output, float]:
    sheets, seconds = recalculate(WORKBOOKS[case.key](scale), folder, case.key)
    if case.key == "cyclone-drive":
        points = tuple(Point(r[0], float(r[3]), _float(r[10]), r[11]) for r in sheets["Flight"][1:])
        summary = _summary([r[:2] for r in sheets["Summary"]])
    else:
        points = tuple(
            Point(f"{r[1]}:{r[5]}", float(r[4]), _float(r[8]), "" if r[8] else "reference")
            for r in sheets["Samples"][1:]
            if r[0] == "validation"
        )
        summary = _summary([r[:2] for r in sheets["Fit"]])
        for r in sheets["Clips"][1:]:
            if r[1] == "validation":
                summary[f"rmse_v:{r[0]}"] = r[10]
                summary[f"constant_rmse_v:{r[0]}"] = r[11]
    summary["build"] = next(r[1] for r in sheets["About"] if r[0] == "Recalculated by build")
    return Output("libreoffice", points, summary), seconds


def matlab_language(case: Case, folder: Path) -> tuple[Output, str, float]:
    """The script's output, the text of its points file and the run time."""
    folder.mkdir(parents=True, exist_ok=True)
    points_file, summary_file = folder / "points.csv", folder / "summary.csv"
    seconds = run_octave(case, folder, [*(ROOT / p for p in case.files), points_file, summary_file])
    text = points_file.read_text(encoding="utf-8")
    with summary_file.open(encoding="utf-8", newline="") as stream:
        summary = _summary(list(csv.reader(stream)))
    return read_points("octave", case, text, summary), text, seconds


def read_points(tool: str, case: Case, text: str, summary) -> Output:
    """Points as a tool saved them: key, prediction (empty if none) and reason. The measurements are the
    registered ones, as Studio reads them."""
    rows = list(csv.reader(io.StringIO(text.replace("\r\n", "\n"))))
    measured = {p.key: p.measured for p in studio(case).points}
    points = tuple(Point(r[0], measured[r[0]], _float(r[1]), r[2]) for r in rows[1:])
    return Output(tool, points, dict(summary))


def probe(text: str) -> dict[str, float]:
    """The predictions without support rules that the Cyclone script writes beside its own."""
    rows = list(csv.DictReader(io.StringIO(text.replace("\r\n", "\n"))))
    key = "start_s" if rows and "start_s" in rows[0] else "key"
    column = "extrapolated_w" if rows and "extrapolated_w" in rows[0] else "extrapolated"
    return {r[key]: float(r[column]) for r in rows if r.get(column)}


def studio_text(case: Case) -> str:
    """Studio's result for the case, as the studio command prints it."""
    output = studio(case)
    s = score(output.points)
    found = {"points": s.points, "supported": s.supported, "rejected": dict(s.rejected)}
    found.update(bias=s.bias, rmse=s.rmse, **output.summary)
    return json.dumps(found, sort_keys=True) + "\n"


def studio_run(case: Case) -> tuple[str, float]:
    """Studio's result for the case from a separate program, like the comparators."""
    command = [sys.executable, "-m", "tools.benchmarks", "studio", "--case", case.key]
    return _run(command, ROOT)


def _repeat(function):
    """Run a program REPEATS times: its output, which must be the same each time, and its times."""
    outputs, seconds = [], []
    for n in range(REPEATS):
        *output, took = function(n)
        outputs.append(output)
        seconds.append(round(took, 3))
    if any(o != outputs[0] for o in outputs):
        raise RuntimeError("A repeated run gave another output.")
    return outputs[0], seconds


def _timing(seconds) -> dict:
    return {"machine_seconds": round(median(seconds), 2), "machine_seconds_each": seconds}


def _commit():
    try:
        found = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    return found.stdout.strip() or None


# Saving and reading the recorded outputs


def points_text(output: Output, extrapolated=None) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(["key", "predicted", "reason"] + (["extrapolated"] if extrapolated else []))
    for p in output.points:
        row = [p.key, "" if p.predicted is None else repr(p.predicted), p.reason]
        writer.writerow(row + ([repr(extrapolated[p.key])] if extrapolated else []))
    return out.getvalue()


def result_path(case: Case, tool: str) -> Path:
    return RESULTS / f"{case.key}-{tool}.csv"


def record() -> dict:
    return json.loads(RUNS.read_text(encoding="utf-8"))


def recorded(case: Case, tool: str, runs=None) -> Output:
    """A saved comparator output, with the summary that the tool computed itself."""
    run = (runs or record())["cases"][case.key]["runs"][tool]
    text = result_path(case, tool).read_text(encoding="utf-8")
    return read_points(tool, case, text, run["summary"])


def run(cases=tuple(CASES), tools=TOOLS, save=False) -> dict:
    """Run each comparator on each case REPEATS times, check it and compare it with Studio. With save, keep
    the outputs and the run record in benchmarks/results/."""
    missing = [t for t in tools if not FINDERS[t]()]
    if missing:
        raise RuntimeError(f"Not installed: {', '.join(missing)}.")
    runs = {
        "format": FORMAT,
        "recorded": date.today().isoformat(),
        "studio": {"version": __version__, "commit": _commit()},
        "machine": {
            "system": platform.system(),
            "architecture": platform.machine(),
            "processors": os.cpu_count(),
            "python": platform.python_version(),
        },
        "repeats": REPEATS,
        "unavailable": list(UNAVAILABLE),
        "cases": {},
    }
    files = {}
    with tempfile.TemporaryDirectory(prefix="studio-benchmarks-") as name:
        folder = Path(name)
        if "libreoffice" in tools:
            runs["libreoffice_stored_results"] = stored_results(folder / "stored")
        for key in cases:
            case = CASES[key]
            reference = studio(case)
            text = WORKBOOKS[key]()
            cells, stored = formula_cells(text)
            (printed,), seconds = _repeat(lambda n, case=case: studio_run(case))
            if json.loads(printed) != json.loads(studio_text(case)):
                raise RuntimeError("Studio's command gave another result.")
            entry = {
                "title": case.title,
                "inputs": inputs(case),
                "attribution": attribution(case),
                "studio": {
                    "command": case.command,
                    "timed": f"python -m tools.benchmarks studio --case {key}",
                    **_timing(seconds),
                },
                "workbook": {
                    "path": workbook_path(case).relative_to(ROOT).as_posix()
                    if case.committed
                    else None,
                    "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                    "bytes": len(text.encode("utf-8")),
                    "formula_cells": cells,
                    "stored_results": stored,
                },
                "script": {
                    "path": script_path(case).relative_to(ROOT).as_posix(),
                    "sha256": sha256(script_path(case)),
                },
                "runs": {},
            }
            if "libreoffice" in tools:
                (output,), seconds = _repeat(
                    lambda n, case=case: spreadsheet(case, folder / f"{case.key}-calc-{n}")
                )
                doubled, _ = spreadsheet(case, folder / f"{key}-doubled", 2)
                deviation = max(
                    _relative(d.predicted, 2 * p.predicted)
                    for p, d in zip(output.points, doubled.points, strict=True)
                    if p.predicted is not None
                )
                same = [p.predicted is None for p in output.points] == [
                    d.predicted is None for d in doubled.points
                ]
                if deviation > DOUBLING_TOLERANCE or not same:
                    raise RuntimeError("Doubling the measurements did not double the predictions.")
                line = version(soffice())
                if output.summary["build"] not in line:
                    raise RuntimeError(f"The workbook reports build {output.summary['build']}.")
                entry["runs"]["libreoffice"] = {
                    "tool": "LibreOffice Calc",
                    "version": line.split()[1],
                    "version_output": line,
                    "command": f"soffice -env:UserInstallation=<new folder> --headless --norestore "
                    f"--convert-to '{CSV_FILTER}' --outdir <folder> {key}.fods",
                    **_timing(seconds),
                    "doubled_measurements_largest_relative_deviation": float(f"{deviation:.2g}"),
                    "summary": output.summary,
                    "points": result_path(case, "libreoffice").relative_to(ROOT).as_posix(),
                }
                files[result_path(case, "libreoffice")] = points_text(output)
            if "octave" in tools:
                (output, raw), seconds = _repeat(
                    lambda n, case=case: matlab_language(case, folder / f"{case.key}-octave-{n}")
                )
                line = version(octave())
                interpreter = output.summary["interpreter"]
                if not line.endswith(interpreter.split()[-1]):
                    raise RuntimeError(f"The script reports {interpreter}.")
                entry["runs"]["octave"] = {
                    "tool": "GNU Octave",
                    "version": interpreter.split()[-1],
                    "version_output": line,
                    "command": f"octave-cli --norc --no-history --quiet --no-window-system --eval "
                    f"\"{case.script}('<input>', ..., '<points.csv>', '<summary.csv>')\"",
                    **_timing(seconds),
                    "textscan": textscan_reads(case, folder / f"{key}-textscan"),
                    "summary": output.summary,
                    "points": result_path(case, "octave").relative_to(ROOT).as_posix(),
                }
                files[result_path(case, "octave")] = points_text(output, probe(raw) or None)
            for tool, item in entry["runs"].items():
                found = read_points(tool, case, files[result_path(case, tool)], item["summary"])
                differences = own_summary_differences(case, found)
                if max(differences.values()) > SUMMARY_TOLERANCE:
                    raise RuntimeError(f"{tool}'s own summary differs: {differences}")
                largest, differ = agreement(found.points, reference.points)
                item["largest_difference_from_studio"] = largest
                item["points_supported_differently"] = list(differ)
            runs["cases"][key] = entry
    if save:
        RESULTS.mkdir(parents=True, exist_ok=True)
        for path, text in files.items():
            path.write_text(text, encoding="utf-8", newline="\n")
        RUNS.write_text(json.dumps(runs, indent=2) + "\n", encoding="utf-8", newline="\n")
    return runs


# The tables in docs/benchmarks.md


def _signed(value, unit, places):
    text = f"{value:+.{places}f}"
    return ("+" + text[1:] if float(text) == 0 else text).replace("-", "−") + f" {unit}"


def _difference(value, unit):
    return f"0 {unit}" if value == 0 else f"{value:.1e} {unit}".replace("e-", "e−")


REASONS = {"airspeed": "for airspeed", "rpm": "for rpm", "reference": "in the first second"}


def _reasons(s: Score):
    return ", ".join(f"{n:,} {REASONS.get(reason, reason)}" for reason, n in s.rejected) or "none"


def _clip(name: str) -> str:
    """lateral_121_4 as lateral 121, run 4"""
    manoeuvre, run_number = name.rsplit("_", 1)
    return f"{manoeuvre.replace('_', ' ')}, run {run_number}"


def _outputs(case: Case, runs) -> dict[str, Output]:
    found = {"studio": studio(case)}
    found.update({tool: recorded(case, tool, runs) for tool in runs["cases"][case.key]["runs"]})
    return found


def _versions(case: Case, runs) -> dict[str, str]:
    found = {"studio": runs["studio"]["version"]}
    found.update({tool: item["version"] for tool, item in runs["cases"][case.key]["runs"].items()})
    return found


def _results(case: Case, runs) -> list[str]:
    """Each tool's support, and its bias, RMSE and largest difference from Studio on the points that every
    tool supports."""
    found, versions = _outputs(case, runs), _versions(case, runs)
    shared = common(found.values())
    reference = found["studio"]
    if case.key == "cyclone-drive":
        lines = [
            "| Tool | Version | Supported | Rejected | Bias | RMSE | Largest difference from Studio |",
            "| --- | --- | ---: | --- | ---: | ---: | ---: |",
        ]
    else:
        lines = [
            "| Tool | Version | Fitted resistance | Scored | Not scored | Bias | RMSE | "
            "Largest difference from Studio |",
            "| --- | --- | ---: | ---: | --- | ---: | ---: | ---: |",
        ]
    for tool, output in found.items():
        own = score(output.points)
        s = score([p for p in output.points if p.key in shared])
        largest, differ = agreement(output.points, reference.points)
        unit, scale = ("W", 1) if case.key == "cyclone-drive" else ("mV", 1000)
        difference = "—" if tool == "studio" else _difference(largest * scale, unit)
        if differ:
            difference += f"; {len(differ):,} points supported otherwise"
        if case.key == "cyclone-drive":
            lines.append(
                f"| {NAMES[tool]} | {versions[tool]} | {own.supported} of {own.points} | "
                f"{_reasons(own)} | {_signed(s.bias, 'W', 5)} | {s.rmse:.5f} W | {difference} |"
            )
        else:
            ohms = float(output.summary["resistance_ohm"])
            lines.append(
                f"| {NAMES[tool]} | {versions[tool]} | {ohms * 1000:.4f} mΩ | {own.supported:,} of "
                f"{own.points:,} | {_reasons(own)} | "
                f"{_signed(s.bias * 1000, 'mV', 4)} | {s.rmse * 1000:.4f} mV | {difference} |"
            )
    return lines


def _inputs(runs) -> list[str]:
    lines = ["| Case | Dataset | File | SHA-256 |", "| --- | --- | --- | --- |"]
    notes = []
    for key, entry in runs["cases"].items():
        for item in entry["inputs"]:
            lines.append(f"| {key} | `{item['dataset']}` | `{item['path']}` | `{item['sha256']}` |")
        source = entry["attribution"]
        notice = source["notice"].removeprefix("docs/")
        notes.append(
            f"- **{key}:** {source['citation']} {source['terms']}: <{source['licence']}>. "
            f"[Notice]({notice})."
        )
    return lines + [""] + notes


def _probe_table(case: Case, runs) -> list[str]:
    """The Cyclone script's predictions without the support rules, scored on every second."""
    reference = studio(case)
    extrapolated = probe(result_path(case, "octave").read_text(encoding="utf-8"))
    airspeed = {r[0]: float(r[1]) for r in table(case.files[1])[1:]}
    speeds = [float(r[1]) for r in table(case.files[0])[1:]]
    low, high = min(speeds), max(speeds)
    shared = common(_outputs(case, runs).values())
    points = [Point(p.key, p.measured, extrapolated[p.key], p.reason) for p in reference.points]
    groups = {
        "Supported by every tool": [p for p in points if p.key in shared],
        f"Rejected, airspeed below {low:.2f} m/s": [p for p in points if airspeed[p.key] < low],
        f"Rejected, airspeed above {high:.2f} m/s": [p for p in points if airspeed[p.key] > high],
        "Every second": points,
    }
    lines = [
        "| Seconds, all predicted with interp1's 'extrap' | Count | Bias | RMSE | Largest error |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for label, group in groups.items():
        if not group:
            continue
        s = score(group)
        lines.append(
            f"| {label} | {s.supported} | {_signed(s.bias, 'W', 2)} | {s.rmse:.2f} W | "
            f"{s.largest:.2f} W |"
        )
    return lines


def _clip_table(case: Case, runs) -> list[str]:
    found = _outputs(case, runs)
    summary = found["studio"].summary
    clips = [k.split(":", 1)[1] for k in summary if k.startswith("rmse_v:")]
    lines = [
        "| Withheld manoeuvre | Scored | Studio RMSE | Constant voltage RMSE | "
        "Largest difference between tools |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for clip in clips:
        scored = sum(
            p.predicted is not None for p in found["studio"].points if p.key.startswith(clip + ":")
        )
        largest = max(
            abs(float(o.summary[f"{name}:{clip}"]) - float(summary[f"{name}:{clip}"]))
            for o in found.values()
            for name in ("rmse_v", "constant_rmse_v")
        )
        lines.append(
            f"| {_clip(clip)} | {scored} | {float(summary[f'rmse_v:{clip}']) * 1000:.2f} mV | "
            f"{float(summary[f'constant_rmse_v:{clip}']) * 1000:.2f} mV | "
            f"{_difference(largest * 1000, 'mV')} |"
        )
    return lines


def _recalculation(runs) -> list[str]:
    lines = [
        "| Case | Formula cells | Results stored in them | Build that calculated | Doubled "
        "measurements: largest relative deviation from double the predictions |",
        "| --- | ---: | ---: | --- | ---: |",
    ]
    for key, entry in runs["cases"].items():
        calc = entry["runs"]["libreoffice"]
        deviation = calc["doubled_measurements_largest_relative_deviation"]
        lines.append(
            f"| {key} | {entry['workbook']['formula_cells']:,} | {entry['workbook']['stored_results']} | "
            f"{calc['summary']['build']} | {_difference(deviation, '').strip()} |"
        )
    return lines


def _stored(runs) -> list[str]:
    found = runs["libreoffice_stored_results"]
    lines = [
        "| Formula, with A1 = 2 | Stored result | Calculated result | Read back |",
        "| --- | --- | --- | --- |",
    ]
    for formula, kind in (("`=A1+1`", "number"), ('`=IF(A1=2; "new"; "other")`', "text")):
        item = found[kind]
        lines.append(f"| {formula} | {item['stored']} | {item['calculated']} | {item['read']} |")
    return lines


def _textscan(runs) -> list[str]:
    lines = [
        "| Case | Numbers read | Read as a double other than the nearest | Largest difference |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, entry in runs["cases"].items():
        read = entry["runs"]["octave"]["textscan"]
        lines.append(
            f"| {key} | {read['numbers']:,} | {read['not_nearest_double']:,} | "
            f"{read['largest_ulps']} units in the last place |"
        )
    return lines


def _times(runs) -> list[str]:
    lines = [
        "| Case | Studio | LibreOffice Calc | GNU Octave |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, entry in runs["cases"].items():
        times = [entry["studio"]["machine_seconds"]]
        times += [entry["runs"][tool]["machine_seconds"] for tool in TOOLS]
        lines.append(f"| {key} | " + " | ".join(f"{t:.2f} s" for t in times) + " |")
    return lines


def _unavailable(runs) -> list[str]:
    lines = ["| Comparison | Why it is unavailable | What it needs |", "| --- | --- | --- |"]
    # The Calc/Octave record describes the tools available at the time.
    # A separate MATLAB workflow now checks the same registered inputs.
    matlab = RESULTS / "matlab" / "comparison.json"
    for item in runs["unavailable"]:
        if item["comparison"] == "MATLAB" and matlab.is_file():
            continue
        lines.append(f"| {item['comparison']} | {item['reason']} | {item['needed']} |")
    return lines


def tables(runs=None) -> dict[str, str]:
    """The guide's tables by name: the recorded outputs, each compared with Studio as it computes now."""
    runs = runs or record()
    found = {
        "inputs": _inputs(runs),
        "cyclone-drive": _results(CASES["cyclone-drive"], runs),
        "cyclone-probe": _probe_table(CASES["cyclone-drive"], runs),
        "x8-voltage": _results(CASES["x8-voltage"], runs),
        "x8-clips": _clip_table(CASES["x8-voltage"], runs),
        "recalculation": _recalculation(runs),
        "stored-results": _stored(runs),
        "textscan": _textscan(runs),
        "machine-time": _times(runs),
        "unavailable": _unavailable(runs),
    }
    return {name: "\n".join(lines) + "\n" for name, lines in found.items()}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    commands = parser.add_subparsers(dest="command", required=True)
    write = commands.add_parser("workbook", help="Write the committed workbook again.")
    write.add_argument("--out", type=Path, help="Also write every workbook to this folder.")
    go = commands.add_parser(
        "run", help="Run the installed comparators and compare them with Studio."
    )
    go.add_argument("--case", choices=CASES, action="append")
    go.add_argument("--tool", choices=TOOLS, action="append")
    go.add_argument(
        "--record", action="store_true", help="Save the outputs in benchmarks/results/."
    )
    commands.add_parser("tables", help="Print the tables of docs/benchmarks.md.")
    own = commands.add_parser("studio", help="Print Studio's result for one case.")
    own.add_argument("--case", choices=CASES, required=True)
    args = parser.parse_args(argv)
    if args.command == "workbook":
        for case in CASES.values():
            text = WORKBOOKS[case.key]()
            if case.committed:
                workbook_path(case).write_text(text, encoding="utf-8", newline="\n")
            if args.out:
                args.out.mkdir(parents=True, exist_ok=True)
                (args.out / f"{case.key}.fods").write_text(text, encoding="utf-8", newline="\n")
    elif args.command == "run":
        if args.record and (args.case or args.tool):
            parser.error("--record saves every case and tool together.")
        runs = run(tuple(args.case or CASES), tuple(args.tool or TOOLS), args.record)
        for key, entry in runs["cases"].items():
            for tool, item in entry["runs"].items():
                print(
                    f"{key}: {item['version_output']}, {item['machine_seconds']} s, largest difference "
                    f"from Studio {item['largest_difference_from_studio']:.3g}, supported otherwise: "
                    f"{len(item['points_supported_differently'])}"
                )
    elif args.command == "studio":
        print(studio_text(CASES[args.case]), end="")
    else:
        for name, text in tables().items():
            print(f"<!-- {name} -->\n{text}")


if __name__ == "__main__":
    main()
