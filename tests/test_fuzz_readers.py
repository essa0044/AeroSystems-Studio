"""Fuzz every file reader with mutated real samples: a malformed file gets a plain refusal (importer robustness).

Each reader is fed mutations of real samples, from a fixed seed: byte flips, truncations, insertions,
deletions, repeated chunks and huge sizes or counts in binary headers, and for text formats deleted,
duplicated or swapped fields, wrong types, NaN, infinity and integers too large for a float, very long
strings, deep nesting, XML DTDs and entities, byte-order marks and other encodings. Every call must
return, or raise the reader's documented error, within TIME_LIMIT_S, with its peak traced memory under
MEMORY_FACTOR times the input's size plus MEMORY_SLACK_BYTES.

CI runs a few iterations per reader, about 2 s in all. To fuzz longer, set the iteration count per reader:
    AEROSTUDIO_FUZZ_ITERATIONS=20000 python -m unittest tests/test_fuzz_readers.py
A failure names the reader, the iteration and the mutations, which the seed reproduces.
"""

import codecs
import contextlib
import copy
import io
import json
import os
import random
import re
import signal
import struct
import sys
import tempfile
import threading
import time
import tracemalloc
import unittest
import zipfile
from dataclasses import asdict
from pathlib import Path
from unittest.mock import patch

from aerostudio import (
    aero_experiment,
    aero_lab,
    aircraft_polar,
    controlled_bench,
    electric_aircraft,
    endurance,
    flight_logs,
    flight_power,
    grader,
    lab_api,
    measured_battery,
    measured_data,
    measured_import,
    mission_energy,
    model,
    polar_import,
    predictions,
    quarc_import,
    reconciliation,
    stability_import,
    studies,
    survey,
    survey_mission,
    uncertainty,
    vdas_import,
    vsp_geometry,
)
from aerostudio.survey_panel import _expected_errors, read_scenario
from tests import aircraft_polar_files, test_aero_api, test_aero_lab, test_quarc_import
from tests import test_grader, test_grader_aero, test_reconciliation
from tests import test_stability_import, test_vdas_import, test_vsp_geometry

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
SEED = 20261214
ITERATIONS = int(
    os.environ.get("AEROSTUDIO_FUZZ_ITERATIONS") or 0
)  # 0: each reader's small CI count
TIME_LIMIT_S = 2.0
HANG_S = 30.0  # an alarm stops a call that hangs, so that the test can report it
MEMORY_FACTOR = 50
MEMORY_SLACK_BYTES = 4_000_000
RECONCILIATION_LIMITS = {  # the members that a reconciliation bundle's reader reads whole, within these sizes
    reconciliation.INDEX_NAME: reconciliation.MAX_INDEX_BYTES,
    **{
        f"records/C{number}.json": predictions.MAX_RECORD_BYTES
        for number in range(1, reconciliation.MAX_CONDITIONS + 1)
    },
}

# Mutations -----------------------------------------------------------------------------------------------------

BOUNDARIES = (
    0,
    1,
    0x7F,
    0x80,
    0xFF,
    0x7FFF,
    0x8000,
    0xFFFF,
    0x7FFF_FFFF,
    0x8000_0000,
    0xFFFF_FFFF,
    2**63 - 1,
    2**64 - 1,
)
ODD_NUMBERS = (
    "nan",
    "NaN",
    "-inf",
    "inf",
    "Infinity",
    "1e999",
    "-1e999",
    "1e-999",
    "0x1F",
    "1,5",
    "1.2.3",
    "١٢٣",
    "1_000",
    "+",
    "-",
    ".",
    "e5",
    "",
    "true",
    "null",
    "abc",
    "-0",
    "1e308",
    "9" * 5000,
    "9" * 400,  # JSON reads it exactly, as an int too large for a float
)
WRONG_VALUES = (
    None,
    True,
    False,
    0,
    -1,
    1.5,
    -0.0,
    2**64,
    -(2**63),
    1e308,
    5e-324,
    float("nan"),
    float("inf"),
    float("-inf"),
    "",
    "x",
    "nan",
    "1",
    [],
    {},
    [1, 2],
    {"a": 1},
    [None],
    "A" * 50_000,
)
RUNS = ("A", " ", "9", ",", ";", "\n", "\r\n", "(", "\t", "é", '"', "<a>", "[", "{")
ODD_BYTES = (
    b"\xff",
    b"\xc3",
    b"\xed\xa0\x80",
    b"\x00",
    b"\r",
    b"\xe2\x80\xa8",
    b"\x1a",
    codecs.BOM_UTF8,
    b"\x85",
)
BOMS = (
    codecs.BOM_UTF8,
    codecs.BOM_UTF16_LE,
    codecs.BOM_UTF16_BE,
    codecs.BOM_UTF32_LE,
    codecs.BOM_UTF8 * 2,
)
CODECS = ("utf-16", "utf-16-le", "utf-16-be", "utf-32", "latin-1", "cp1252", "cp500", "shift_jis")
FIELD = re.compile(r"[^\s,;=<>\"'{}\[\]:()]+")
NUMBER = re.compile(r"[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?")
LAUGHS = '<!ENTITY a0 "lol">' + "".join(
    f'<!ENTITY a{i} "{f"&a{i - 1};" * 10}">' for i in range(1, 10)
)
DTDS = (
    f"<!DOCTYPE gpx [{LAUGHS}]>",
    '<!DOCTYPE gpx SYSTEM "http://example.invalid/gpx.dtd">',
    '<!DOCTYPE gpx [<!ENTITY e SYSTEM "file:///etc/passwd">]>',
    "<!DOCTYPE gpx [<!ELEMENT gpx ANY>]>",
)


def _text(data):
    return data.decode("utf-8", "surrogateescape")


def _bytes(text):
    return text.encode("utf-8", "surrogateescape")


def flip(rng, data, fuzz):
    data = bytearray(data)
    for _ in range(rng.randint(1, 8) if data else 0):
        data[rng.randrange(len(data))] ^= 1 << rng.randrange(8)
    return bytes(data)


def truncate(rng, data, fuzz):
    return data[: rng.randrange(len(data) + 1)]


def insert(rng, data, fuzz):
    at = rng.randrange(len(data) + 1)
    chunk = rng.choice(
        (
            rng.randbytes(rng.randint(1, 64)),
            b"\x00" * rng.randint(1, 16),
            b"\xff" * rng.randint(1, 16),
        )
    )
    return data[:at] + chunk + data[at:]


def delete(rng, data, fuzz):
    start = rng.randrange(len(data) + 1)
    return data[:start] + data[start + rng.choice((1, 2, 4, 8, 64, 1024)) :]


def repeat(rng, data, fuzz):
    start = rng.randrange(len(data) + 1)
    chunk = data[start : start + rng.choice((1, 3, 16, 100, 4096))]
    count = max(2, min(rng.choice((2, 10, 100, 1000)), 1_000_000 // max(1, len(chunk))))
    return data[:start] + chunk * count + data[start + len(chunk) :]


def huge(rng, data, fuzz):
    """A boundary value, such as 0xFFFF or 2**63 - 1, written over a size, count or type near a record header."""
    offsets = fuzz.offsets(data)
    at = (
        rng.choice(offsets) + rng.randrange(12)
        if offsets and rng.random() < 0.8
        else rng.randrange(len(data) + 1)
    )
    width = rng.choice((1, 2, 4, 8))
    value = rng.choice(BOUNDARIES) & ((1 << 8 * width) - 1)
    return data[:at] + value.to_bytes(width, rng.choice(("little", "big"))) + data[at + width :]


def splice(rng, data, fuzz):
    other = rng.choice(fuzz.samples)
    return data[: rng.randrange(len(data) + 1)] + other[rng.randrange(len(other) + 1) :]


def fields(rng, data, fuzz):
    """Delete, duplicate or swap a field, or give it a wrong type, NaN or infinity."""
    text = _text(data)
    spans = [match.span() for match in FIELD.finditer(text)]
    if not spans:
        return data
    (a, b), (c, d) = sorted((rng.choice(spans), rng.choice(spans)))
    operation = rng.randrange(4)
    if operation == 0:
        text = text[:a] + text[b:]
    elif operation == 1:
        text = text[:b] + rng.choice(", ;\t") + text[a:b] + text[b:]
    elif operation == 2 and b <= c:
        text = text[:a] + text[c:d] + text[b:c] + text[a:b] + text[d:]
    else:
        text = text[:a] + rng.choice(ODD_NUMBERS) + text[b:]
    return _bytes(text)


def lines(rng, data, fuzz):
    rows = data.split(b"\n")
    i, j = rng.randrange(len(rows)), rng.randrange(len(rows))
    operation = rng.randrange(3)
    if operation == 0:
        del rows[i]
    elif operation == 1:
        rows[i:i] = [rows[j]] * rng.choice((1, 1, 2, 1000))
    else:
        rows[i], rows[j] = rows[j], rows[i]
    return b"\n".join(rows)


def numbers(rng, data, fuzz):
    """Numbers replaced by NaN, infinity, overflowing or malformed numbers, words or blanks."""
    text = _text(data)
    spans = [match.span() for match in NUMBER.finditer(text)]
    chosen = sorted(rng.sample(spans, min(len(spans), rng.choice((1, 1, 3, 30)))), reverse=True)
    for a, b in chosen:
        text = text[:a] + rng.choice(ODD_NUMBERS) + text[b:]
    return _bytes(text)


def long_runs(rng, data, fuzz):
    at = rng.randrange(len(data) + 1)
    return data[:at] + _bytes(rng.choice(RUNS) * rng.choice((1_000, 20_000, 100_000))) + data[at:]


def encodings(rng, data, fuzz):
    """Byte-order marks, other encodings, invalid UTF-8, NUL and odd line ends."""
    operation = rng.randrange(4)
    if operation == 0:
        return rng.choice(BOMS) + data
    if operation == 1:
        return _text(data).encode(rng.choice(CODECS), "replace")
    if operation == 2:
        at = rng.randrange(len(data) + 1)
        return data[:at] + rng.choice(ODD_BYTES) + data[at:]
    return data.replace(b"\n", rng.choice((b"\r", b"\r\n", b"\n\n", b"\x0b", b"\xe2\x80\xa8")))


def xml(rng, data, fuzz):
    """A DTD or entity declaration in several encodings, deep nesting, references, or another namespace."""
    text = _text(data)
    body = re.sub(r"^﻿?<\?xml[^>]*\?>", "", text)
    root = max(body.find("<gpx"), 0)
    point = body.find(">", body.find("<trkpt")) + 1 or root
    operation = rng.randrange(4)
    if operation == 0:
        body = body[:root] + rng.choice(DTDS) + body[root:]
        body = body.replace("<ele>", "<ele>&a9;&e;", 1)
        codec = rng.choice(("utf-8", "utf-16", "cp500", "latin-1", "utf-16-be"))
        declaration = f'<?xml version="1.0" encoding="{codec}"?>'
        if codec.startswith("utf-16"):
            return (declaration + body).encode(codec, "replace")
        return declaration.encode() + body.encode(
            codec, "replace"
        )  # the declaration is read before the encoding
    if operation == 1:
        depth = rng.choice((100, 10_000, 200_000))
        return _bytes(body[:point] + "<x>" * depth + "</x>" * depth + body[point:])
    if operation == 2:
        reference = rng.choice(
            ("&amp;", "&#0;", "&#x110000;", "&undefined;", "<![CDATA[1]]>", "<?pi x?>", "<!-- -->")
        )
        return _bytes(body[:point] + reference + body[point:])
    namespace = rng.choice(
        ("", "x", "http://www.topografix.com/GPX/1/0", "http://www.topografix.com/GPX/1/1")
    )
    return _bytes(re.sub(r"http://www\.topografix\.com/GPX/1/[01]", namespace, text, count=1))


def json_tree(rng, data, fuzz):
    """In parsed JSON: delete, duplicate or swap a field, give it a wrong type, NaN or infinity, or nest it deeply."""
    try:
        return _json_tree(rng, json.loads(data.decode("utf-8-sig")))
    except (
        ValueError,
        RecursionError,
    ):  # not JSON, or nested too deeply by an earlier mutation to copy or write
        return fields(rng, data, fuzz)


def _json_tree(rng, tree):
    slots, stack = [], [tree]
    while stack:
        node = stack.pop()
        items = (
            node.items()
            if isinstance(node, dict)
            else enumerate(node)
            if isinstance(node, list)
            else ()
        )
        for key, value in items:
            slots.append((node, key))
            stack.append(value)
    if not slots:
        return _bytes(json.dumps(rng.choice(WRONG_VALUES)))
    node, key = rng.choice(slots)
    operation, nest, twice = rng.randrange(6), "\x00nest\x00", None
    if operation == 0:
        del node[key]
    elif operation == 1:
        node[key] = copy.deepcopy(rng.choice(WRONG_VALUES))
    elif operation == 2:
        other, other_key = rng.choice(slots)
        mine, theirs = copy.deepcopy(node[key]), copy.deepcopy(other[other_key])
        node[key] = theirs
        other[other_key] = mine
    elif operation == 3:
        node[key] = nest
    elif operation == 4:
        if isinstance(node, list):
            node.insert(key, copy.deepcopy(node[key]))
        else:
            twice = key
    else:
        tree = rng.choice(([tree], {"x": tree}, copy.deepcopy(rng.choice(WRONG_VALUES))))
    text = json.dumps(tree)
    if operation == 3:
        depth = rng.choice((50, 2_000, 20_000, 100_000))
        text = text.replace(json.dumps(nest), "[" * depth + "]" * depth, 1)
    if twice is not None:
        name = json.dumps(twice)
        text = text.replace(
            f"{name}: ", f"{name}: {json.dumps(rng.choice(WRONG_VALUES))}, {name}: ", 1
        )
    return _bytes(text)


def members(rng, data, fuzz):
    """In a ZIP bundle: one member mutated as text or JSON, removed, repeated, or replaced by a bomb."""
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            entries = [(info.filename, archive.read(info)) for info in archive.infolist()]
    except Exception:  # an earlier mutation broke the archive
        return flip(rng, data, fuzz)
    if not entries:
        return data
    inputs = [index for index, (name, _) in enumerate(entries) if name in fuzz.inputs]
    index = rng.choice(inputs) if inputs and rng.random() < 0.7 else rng.randrange(len(entries))
    name, content = entries[index]
    operation = rng.randrange(5)
    if operation <= 1:
        mutation = rng.choice(fuzz.member_mutations.get(Path(name).suffix, TEXT))
        entries[index] = (name, mutation(rng, content, fuzz))
    elif operation == 2:
        del entries[index]
    elif operation == 3:
        entries.append((name, content))
    else:
        entries[index] = (name, b" " * rng.choice((5_000_000, 70_000_000)))
    output = io.BytesIO()
    with warnings_ignored(), zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for (
            name,
            content,
        ) in entries:  # with Studio's file attributes, which a reconciliation bundle must have
            archive.writestr(studies._zip_entry(archive, name), content)
    return output.getvalue()


@contextlib.contextmanager
def warnings_ignored():
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        yield


BINARY = (flip, truncate, insert, delete, repeat, huge, splice)
TEXT = (
    flip,
    truncate,
    insert,
    delete,
    repeat,
    splice,
    fields,
    fields,
    lines,
    numbers,
    numbers,
    long_runs,
    encodings,
)
XML = TEXT + (xml, xml, xml)
JSON = TEXT + (json_tree, json_tree, json_tree, json_tree)
ZIP = BINARY + (members, members, members, members, members, members)


def ulog_offsets(data):
    """The start of each ULog message: its size, then its type."""
    offsets, position = [], 16
    while position + 3 <= len(data) and len(offsets) < 4096:
        offsets.append(position)
        position += 3 + int.from_bytes(data[position : position + 2], "little")
    return offsets


def signature_offsets(*signatures):
    def offsets(data):
        return sorted(
            match.start()
            for signature in signatures
            for match in re.finditer(re.escape(signature), data[:2_000_000])
        )[:4096]

    return offsets


# Samples ---------------------------------------------------------------------------------------------------------


def ulog_sample():
    """A small ULog with battery and GPS topics, after the PX4 ULog specification (as tests/test_flight_logs.py)."""

    def message(letter, payload):
        return struct.pack("<HB", len(payload), ord(letter)) + payload

    def keyed(letter, key, value):
        return message(letter, bytes([len(key)]) + key.encode() + value)

    battery = (
        "battery_status:uint64_t timestamp;float voltage_v;float current_a;float remaining;uint8_t connected;"
        "uint8_t[3] _padding0;"
    )
    gps = "vehicle_gps_position:uint64_t timestamp;int32_t lat;int32_t lon;int32_t alt;uint8_t fix_type;"
    body = [
        message("B", bytes(40)),
        keyed("I", "char[3] sys_name", b"PX4"),
        keyed("P", "int32_t MAV_TYPE", struct.pack("<i", 1)),
        message("F", battery.encode()),
        message("F", gps.encode()),
        message("A", struct.pack("<BH", 0, 0) + b"battery_status"),
        message("A", struct.pack("<BH", 0, 1) + b"vehicle_gps_position"),
    ]
    for step in range(30):
        time_us = 5_000_000 + 100_000 * step
        body.append(
            message("D", struct.pack("<HQfffB3x", 0, time_us, 12.5 - 0.01 * step, 2.0, 0.9, 1))
        )
        body.append(
            message(
                "D",
                struct.pack(
                    "<HQiiiB", 1, time_us, 520_000_000 + 30 * step, -12_000_000, 100_000, 3
                ),
            )
        )
        body.append(message("L", struct.pack("<BQ", ord("6"), time_us) + b"step"))
    return b"ULog\x01\x12\x35\x01" + struct.pack("<Q", 5_000_000) + b"".join(body)


def ulog_prefix(raw, size):
    """The pyulog sample cut at the first message boundary past `size` bytes."""
    return raw[: next((offset for offset in ulog_offsets(raw) if offset >= size), len(raw))]


def dataflash_sample():
    """A small ArduPilot DataFlash log with battery, GPS and attitude messages (as tests/test_flight_logs.py)."""
    codes = {
        "B": "B",
        "I": "I",
        "H": "H",
        "f": "f",
        "n": "4s",
        "N": "16s",
        "Z": "64s",
        "c": "h",
        "C": "H",
        "e": "i",
        "L": "i",
        "Q": "Q",
    }
    formats = {
        11: ("BAT", "QBfffffcfB", "TimeUS,Inst,Volt,VoltR,Curr,CurrTot,EnrgTot,Temp,Res,RemPct"),
        10: (
            "GPS",
            "QBBIHBcLLeffffB",
            "TimeUS,I,Status,GMS,GWk,NSats,HDop,Lat,Lng,Alt,Spd,GCrs,VZ,Yaw,U",
        ),
        12: ("ATT", "QccccCC", "TimeUS,DesRoll,Roll,DesPitch,Pitch,DesYaw,Yaw"),
    }

    def message(type_id, chars, *values):
        return (
            b"\xa3\x95"
            + bytes([type_id])
            + struct.pack("<" + "".join(codes[char] for char in chars), *values)
        )

    def declare(type_id, name, chars, columns):
        length = 3 + struct.calcsize("<" + "".join(codes[char] for char in chars))
        return message(
            128, "BBnNZ", type_id, length, name.encode(), chars.encode(), columns.encode()
        )

    log = [declare(128, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")]
    log += [declare(type_id, *layout) for type_id, layout in formats.items()]
    for step in range(30):
        time_us = 1_000_000 + 200_000 * step
        log.append(
            message(
                11,
                "QBfffffcfB",
                time_us,
                0,
                12.5 - 0.01 * step,
                12.6,
                2.0,
                100.0,
                1.2,
                2500,
                0.01,
                90,
            )
        )
        log.append(
            message(
                10,
                "QBBIHBcLLeffffB",
                time_us,
                0,
                3,
                345_600_000 + 200 * step,
                2370,
                12,
                80,
                520_000_000 + 30 * step,
                -12_000_000,
                10_250,
                15.0,
                90.0,
                0.0,
                0.0,
                1,
            )
        )
        log.append(message(12, "QccccCC", time_us, 100, 110, -50, -40, 9000, 9010))
    return b"".join(log)


def lab_csv(trace, annotated=False):
    if annotated:
        rows = ["Time (s),Voltage (mV),Current (mA)"]
        rows += [
            f"{s.time_s!r},{s.voltage_v * 1000:.1f},{s.current_a * 1000:.1f}" for s in trace.samples
        ]
    else:
        rows = ["time_s,voltage_v,current_a,temperature_c"]
        rows += [
            f"{s.time_s!r},{s.voltage_v!r},{s.current_a!r},{s.temperature_c!r}"
            for s in trace.samples
        ]
    return ("\n".join(rows) + "\n").encode()


def scenario_v3():
    """A schema 3 survey scenario, as Scenario → Save survey scenario… writes it."""
    data = json.loads((EXAMPLES / "survey-crosswind-comparison.json").read_bytes())
    runs = {key: survey.run_survey(survey.SurveyCase(**data[key])) for key in ("case", "baseline")}
    data.update(
        schema_version=3,
        model=survey.model_parameters(),
        expected={key: _expected_errors(run) for key, run in runs.items()},
        mission=survey_mission.mission_settings(survey_mission.MissionCase()),
        mission_anchor={"latitude_deg": 52.0, "longitude_deg": -1.25},
    )
    return json.dumps(data, indent=2).encode()


def scenario_v5():
    """A schema 5 survey scenario: an electric snapshot (schema 4) and whole-flight inputs (schema 5), as Scenario →
    Save survey scenario… writes them when the battery power comes from the chain. No example holds either."""
    data = json.loads(scenario_v3())
    aircraft = electric_aircraft.Aircraft(endurance.EnduranceCase(), 12.0, "Aerodynamics")
    data.update(
        schema_version=5,
        electric_snapshot=electric_aircraft.snapshot(aircraft),
        mission_flight=asdict(mission_energy.WholeFlight()),
    )
    return json.dumps(data, indent=2).encode()


def return_sweeps():
    """A UIUC drag-polar file whose runs each rise and then fall, as test_aero_lab builds one."""
    text = test_aero_lab.SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n5\n")
    text = text.replace(
        test_aero_lab.LAST_ROW, test_aero_lab.LAST_ROW + "2 0.41 0.03\n0 0.25 0.025\n"
    )
    return text.replace(
        "Tabulated from data in file test2",
        "1 0.4 0.02\n-1 0.23 0.03\nTabulated from data in file test2",
    ).encode()


def each_refuses(call, options):
    """Call call(option) for each option; raise the first refusal if every option is refused."""
    messages = []
    for option in options:
        try:
            call(option)
        except ValueError as exc:
            messages.append(str(exc))
    if not all(messages):
        raise ValueError("")  # call() reports an empty message
    if len(messages) == len(options):
        raise ValueError(messages[0])


def project_v5():
    """A schema 5 project with an imported neutral point (schema 4) and an electric aircraft (schema 5), as Studio
    saves them. No example holds either field, so the fuzzer did not reach their checks (R8-03, R8-04)."""
    project = model.load_project(EXAMPLES / "survey-generator-outage.json")
    project.imported_neutral_point = stability_import.record(
        test_stability_import.read(test_stability_import.AVL), "ft", 0.0, "3.40"
    )
    linked = [part.id for part in project.components if electric_aircraft.compatible(part)]
    project.electric_aircraft = electric_aircraft.record(endurance.EnduranceCase(), linked[:2])
    return json.dumps(model.project_data(project), indent=2).encode()


def prediction_record(folder, project=None):
    """A prediction record with one measurement, as the Predictions workspace writes it, of the example aircraft
    or of `project`, such as a student's."""
    project = project or model.load_project(EXAMPLES / "survey-generator-outage.json")
    result = uncertainty.run_uncertainty(project, samples=8, seed=57, scale=1.0)
    prediction = predictions.build_prediction(project, result, "Capacity sets the time to empty.")
    path = folder / "sample-record.json"
    record = predictions.save_record(predictions.new_record(prediction), path)
    predictions.append_measurement(
        path,
        expected_sha256=record.prediction_sha256,
        outcome="time_to_empty_min",
        value=38.0,
        unit="min",
        method_note="Bench discharge to the cutoff.",
    )
    return path.read_bytes()


def read_prediction(path):
    """As the Predictions workspace opens a record: it compares the measurements and plans the re-run."""
    record = predictions.load_record(path)
    predictions.compare(record)
    predictions.reproduction_plan(record)


def study_bundle(project, path):
    """What a student exports after one study case, with a bench trace compared on its temperature."""
    study = studies.run_study(
        project, studies.Recipe((project.scenario.ambient_c,), (project.scenario.fault_min,))
    )
    case = study.cases[0]
    trace = [(sample.time_min, sample.temp_c + 0.5) for sample in case.run.samples[::5]]
    studies.export_study(
        study, path, (case.key, "temp_c", studies.match_trace(case, "temp_c", trace))
    )


def number_places(tree, place=()):
    """The place of each number in parsed JSON, as the keys and indexes from the root, in document order."""
    if isinstance(tree, (dict, list)):
        for key, value in tree.items() if isinstance(tree, dict) else enumerate(tree):
            yield from number_places(value, (*place, key))
    elif type(tree) in (int, float):
        yield place


def value_places(tree, place=()):
    """The place of each value below the root of parsed JSON, containers before what they hold."""
    if isinstance(tree, (dict, list)):
        for key, value in tree.items() if isinstance(tree, dict) else enumerate(tree):
            yield (*place, key)
            yield from value_places(value, (*place, key))


def put(tree, place, value):
    """Set the value at a place from number_places(), and return the value it replaces."""
    *path, last = place
    for key in path:
        tree = tree[key]
    old = tree[last]
    tree[last] = value
    return old


# The fuzzer --------------------------------------------------------------------------------------------------------


class Hang(BaseException):
    """Raised by the alarm. Not an Exception, so that a reader's own `except Exception` cannot hide a hang."""


@contextlib.contextmanager
def deadline(seconds):
    if (
        not hasattr(signal, "setitimer")
        or threading.current_thread() is not threading.main_thread()
    ):
        yield
        return

    def alarm(signum, frame):
        raise Hang()

    previous = signal.signal(signal.SIGALRM, alarm)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


class Fuzz:
    def __init__(self, samples, mutations, offsets=None, member_mutations=None):
        self.samples, self.mutations = samples, mutations
        self.offsets = offsets or (lambda data: [])
        self.member_mutations = member_mutations or {}
        self.inputs = (
            "study.json",
            "aircraft.json",
            "installed_equipment.json",
            "bench.csv",
        )  # mutated more often

    def mutate(self, rng):
        data, names = rng.choice(self.samples), []
        for _ in range(rng.choice((1, 1, 1, 2, 3))):
            mutation = rng.choice(self.mutations)
            names.append(mutation.__name__)
            data = mutation(rng, data, self)
        return data, names


class FuzzReaders(unittest.TestCase):
    """Every reader refuses malformed input with its documented error, promptly and in bounded memory."""

    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory()
        cls.root = Path(cls.folder.name)
        cls.summary = []

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()
        if ITERATIONS:
            print("\n" + "\n".join(cls.summary), file=sys.stderr)

    def fuzz(
        self,
        reader,
        fuzz,
        iterations,
        expected=(ValueError,),
        slack=MEMORY_SLACK_BYTES,
        prepare=None,
    ):
        """Call reader(data) on mutated samples; collect any other error, slow call or memory overrun.

        `prepare(data)` gives the reader's argument, such as a file holding the data, and the input's size. A call
        over the time limit is timed again without tracemalloc, which slows a reader that allocates often by up to
        80 times.
        """
        iterations = ITERATIONS or iterations
        prepare = prepare or (lambda data: (data, len(data)))
        rng = random.Random(f"{SEED}/{self._testMethodName}")
        accepted = [
            sample
            for sample in fuzz.samples
            if self.call(reader, prepare(sample)[0], expected) is None
        ]
        self.assertTrue(accepted, "No unmutated sample is read.")
        failures, refused, read, slowest, largest = [], 0, 0, 0.0, 0.0
        tracemalloc.start()
        try:
            for number in range(iterations):
                data, names = fuzz.mutate(rng)
                argument, size = prepare(data)
                tracemalloc.reset_peak()
                base = tracemalloc.get_traced_memory()[0]
                start = time.perf_counter()
                problem = self.call(reader, argument, expected)
                elapsed = time.perf_counter() - start
                peak = tracemalloc.get_traced_memory()[1] - base
                if TIME_LIMIT_S < elapsed < HANG_S:
                    tracemalloc.stop()
                    start = time.perf_counter()
                    self.call(reader, argument, expected)
                    elapsed = time.perf_counter() - start
                    tracemalloc.start()
                bound = MEMORY_FACTOR * size + slack
                refused += problem is False
                read += problem is None
                slowest, largest = max(slowest, elapsed), max(largest, peak / bound)
                for failed, text in (
                    (problem not in (None, False), problem),
                    (elapsed > TIME_LIMIT_S, f"took {elapsed:.2f} s"),
                    (peak > bound, f"peak traced memory {peak:,} B over {bound:,} B"),
                ):
                    if failed:
                        failures.append(
                            f"iteration {number} ({'+'.join(names)}, {size:,} B): {text}"
                        )
        finally:
            tracemalloc.stop()
        self.summary.append(
            f"{self._testMethodName}: {iterations} iterations, {refused} refused, "
            f"{read} read, slowest {slowest:.3f} s, "
            f"peak memory {largest:.0%} of the bound, {len(failures)} failures"
        )
        unique = {}  # the first iteration of each kind of failure
        for failure in failures:
            unique.setdefault(re.sub(r"[\d,.]+", "#", failure.partition("): ")[2])[:60], failure)
        self.assertFalse(
            failures,
            f"{len(failures)} failures, {len(unique)} kinds:\n"
            + "\n".join(list(unique.values())[:12]),
        )

    @staticmethod
    def call(reader, data, expected):
        """None when read, False when refused with an expected error, else what went wrong."""
        try:
            with deadline(HANG_S):
                reader(data)
        except expected as exc:
            return False if str(exc) else f"{type(exc).__name__} without a message"
        except Hang:
            return f"no result after {HANG_S:g} s"
        except Exception as exc:
            return f"{type(exc).__name__}: {str(exc)[:200]}"
        return None

    def file(self, name, data):
        path = self.root / name
        path.write_bytes(data)
        return path

    def as_file(self, name):
        return lambda data: (self.file(name, data), len(data))

    def test_read_csv(self):
        samples = [path.read_bytes() for path in sorted((EXAMPLES / "measured").glob("*.csv"))]
        samples.append(lab_csv(measured_battery.reference_traces()["945"]))
        self.fuzz(lambda data: measured_import.read_csv(data, "fuzz.csv"), Fuzz(samples, TEXT), 20)

    def test_read_gpx(self):
        samples = [path.read_bytes() for path in sorted((EXAMPLES / "measured").glob("*.gpx"))]
        self.fuzz(lambda data: measured_import.read_gpx(data, "fuzz.gpx"), Fuzz(samples, XML), 12)

    def test_import_file(self):
        samples = {
            path.read_bytes(): path.suffix for path in sorted((EXAMPLES / "measured").iterdir())
        }
        samples.update({ulog_sample(): ".ulg", dataflash_sample(): ".bin"})
        suffixes = [".csv", ".gpx", ".ulg", ".bin", ".txt", ""]

        def prepare(data):
            return self.file(
                f"import{samples.get(data) or suffixes[len(data) % len(suffixes)]}", data
            ), len(data)

        self.fuzz(
            measured_import.import_file, Fuzz(list(samples), TEXT + BINARY), 15, prepare=prepare
        )

    def test_read_ulog(self):
        sample = (ROOT / "tests" / "data" / "pyulog" / "sample_px4_events.ulg").read_bytes()
        fuzz = Fuzz(
            [ulog_sample(), ulog_prefix(sample, 150_000), ulog_sample()], BINARY, ulog_offsets
        )
        if ITERATIONS:
            fuzz.samples.append(sample)
        self.fuzz(lambda data: flight_logs.read_ulog(data, "fuzz.ulg"), fuzz, 15)

    def test_read_dataflash(self):
        fuzz = Fuzz([dataflash_sample()], BINARY, signature_offsets(b"\xa3\x95"))
        self.fuzz(lambda data: flight_logs.read_dataflash(data, "fuzz.bin"), fuzz, 20)

    def test_read_stability(self):
        samples = [
            (EXAMPLES / "design-tools" / name).read_bytes()
            for name in ("avl-synthetic-airframe.st", "vspaero-synthetic-airframe.stab")
        ]
        self.fuzz(
            lambda data: stability_import.read_stability(data, "fuzz.st"), Fuzz(samples, TEXT), 40
        )

    def test_read_polar(self):
        samples = [
            (EXAMPLES / "design-tools" / name).read_bytes()
            for name in (
                "e387-xfoil-polar-sample.txt",
                "e387-xflr5-polar-sample.txt",
                "naca2412-flow5-polar.txt",
            )
        ]
        # At a tenth of the Reynolds number some rows have less drag than a flat plate and are left out.
        samples.append(samples[-1].replace(b"0.200 e 6", b"0.020 e 6"))
        self.assertTrue(polar_import.read_polar(samples[-1], "fuzz.txt").warnings)
        self.fuzz(lambda data: polar_import.read_polar(data, "fuzz.txt"), Fuzz(samples, TEXT), 30)

    def test_read_aircraft_polars(self):
        rows = aircraft_polar_files.simple_rows()
        samples = [
            aircraft_polar_files.xflr5(rows, csv=True),
            aircraft_polar_files.flow5(rows),
            aircraft_polar_files.flow5(rows, separator="; "),
            aircraft_polar_files.flow5(rows, version="7.57"),
            *(
                path.read_bytes()
                for path in (
                    aircraft_polar_files.FLOW5_SAMPLE,
                    aircraft_polar_files.FIXED_LIFT_SAMPLE,
                    aircraft_polar_files.VSPAERO_SAMPLE,
                )
            ),
        ]

        def read(
            data,
        ):  # what is read is also used: at one flight condition and in the note and export
            polar = aircraft_polar.read_polars([(data, "fuzz.polar")], 0.4, reference_chord_m=0.2)
            polar.note(3.5, 0)
            aircraft_polar.export_columns(polar)
            polar.files[0].describe()

        self.fuzz(read, Fuzz(samples, TEXT), 40)

    def test_read_uiuc_propeller(self):
        samples = [path.read_bytes() for path in sorted((EXAMPLES / "propellers").glob("*.txt"))]
        self.fuzz(
            lambda data: endurance.read_uiuc_propeller(data, "fuzz.txt"), Fuzz(samples, TEXT), 30
        )

    def test_load_project(self):
        samples = [
            path.read_bytes()
            for path in sorted(EXAMPLES.glob("*.json"))
            if b"aerostudio.survey" not in path.read_bytes()
            and not path.name.startswith("assignment")
        ]
        samples.append(project_v5())
        self.fuzz(model.load_project, Fuzz(samples, JSON), 30, prepare=self.as_file("project.json"))

    def test_read_scenario(self):
        samples = [
            (EXAMPLES / "survey-crosswind-comparison.json").read_bytes(),
            scenario_v3(),
            scenario_v5(),
        ]
        self.fuzz(read_scenario, Fuzz(samples, JSON), 25)

    def test_tunnel_runs(self):
        """The Aerodynamics workspace's tunnel runs: each run rising, or one branch of each return sweep."""
        samples = [aero_lab.DATA_FILE.read_bytes(), return_sweeps()]
        self.fuzz(
            lambda data: each_refuses(
                lambda sweep: aero_lab.parse_tunnel_runs(data, "fuzz.drg", sweep=sweep),
                ("single", "rising", "falling"),
            ),
            Fuzz(samples, TEXT),
            30,
        )

    def test_controlled_bench_run(self):
        """A recorded discharge, as python -m aerostudio.controlled_bench reads each of its three."""
        samples = [path.read_bytes() for path in sorted(controlled_bench.DATA.glob("*.csv"))]
        self.fuzz(
            controlled_bench.read_run, Fuzz(samples, TEXT), 20, prepare=self.as_file("run.csv")
        )

    def test_bench_trace(self):
        """A bench recording, as the Study and Predictions workspaces, the study CLI and the grader compare it."""
        project = model.load_project(EXAMPLES / "survey-generator-outage.json")
        study_bundle(project, self.root / "trace-study.zip")
        with zipfile.ZipFile(self.root / "trace-study.zip") as archive:
            trace = archive.read("bench.csv")
        # As Excel saves Unicode Text with decimal commas: tabs, UTF-16 and a byte order mark
        excel = trace.decode().replace(",", "\t").replace(".", ",")
        samples = [trace, ("\ufeff" + excel).encode("utf-16-le")]
        self.fuzz(
            lambda path: each_refuses(
                lambda field: studies.read_trace(path, field), studies.CHANNELS
            ),
            Fuzz(samples, TEXT),
            20,
            prepare=self.as_file("bench.csv"),
        )

    def test_measured_battery_load_csv(self):
        traces = measured_battery.reference_traces()
        samples = [lab_csv(traces["945"]), lab_csv(traces["5"], annotated=True)]
        self.fuzz(
            measured_battery.load_csv, Fuzz(samples, TEXT), 8, prepare=self.as_file("lab.csv")
        )

    def test_measured_battery_load_run(self):
        traces = measured_battery.reference_traces()
        samples = [
            measured_battery.recipe(measured_battery.compare(traces["3"], traces["945"])).encode()
        ]
        self.fuzz(
            measured_battery.load_run, Fuzz(samples, JSON), 3, prepare=self.as_file("run.json")
        )

    def bundle_fuzz(self):
        project = model.load_project(EXAMPLES / "survey-generator-outage.json")
        study_bundle(project, self.root / "sample-study.zip")
        texts = {".json": JSON, ".csv": TEXT}
        return project, Fuzz(
            [(self.root / "sample-study.zip").read_bytes()],
            ZIP,
            signature_offsets(b"PK\x01\x02", b"PK\x03\x04", b"PK\x05\x06"),
            texts,
        )

    def test_study_bundle(self):
        """The bundle's members as `python -m aerostudio.studies` reads them to repeat the study."""
        _, fuzz = self.bundle_fuzz()

        names = (
            "study.json",
            "aircraft.json",
            "installed_equipment.json",
            "bench.csv",
            "cases.csv",
        )

        def prepare(data):
            folder = self.root / "study"
            folder.mkdir(exist_ok=True)
            for path in folder.iterdir():
                path.unlink()
            size = 0
            with contextlib.suppress(Exception), zipfile.ZipFile(io.BytesIO(data)) as archive:
                for info in archive.infolist():
                    if info.filename in names:
                        content = archive.read(info)[:5_000_000]
                        (folder / info.filename).write_bytes(content)
                        size += len(content)
            return folder, size

        def read(folder):
            argv = [
                "studies",
                str(folder / "aircraft.json"),
                str(folder / "study.json"),
                str(self.root / "out.zip"),
            ]
            with (
                patch.object(sys, "argv", argv),
                contextlib.redirect_stderr(io.StringIO()),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                try:
                    studies.main()
                except SystemExit as exc:  # main() names the error and exits with status 2
                    cause = exc.__context__
                    if not isinstance(cause, (ValueError, OSError)):
                        raise cause from None
                    raise ValueError(str(cause)) from None

        self.fuzz(
            read,
            Fuzz(fuzz.samples, (members,), fuzz.offsets, fuzz.member_mutations),
            4,
            prepare=prepare,
        )

    def test_grader_assignment(self):
        aircraft = (EXAMPLES / "survey-generator-outage.json").read_bytes()
        self.file("survey-generator-outage.json", aircraft)
        samples = [path.read_bytes() for path in sorted(EXAMPLES.glob("assignment-*.json"))]
        self.fuzz(
            grader.load_assignment, Fuzz(samples, JSON), 25, prepare=self.as_file("assignment.json")
        )

    def test_grader_roster(self):
        samples = [
            b"student_id,name\ns1,Student 1\ns2,Student 2\n",
            b"name;student_id\r\nA;s-1\r\nB;s.2\r\n",
        ]
        self.fuzz(grader.read_roster, Fuzz(samples, TEXT), 15, prepare=self.as_file("roster.csv"))

    def test_grader_study_bundle(self):
        """The grader reads a submitted study bundle in place and re-runs it; a refusal is a plain message."""
        self.file(
            "survey-generator-outage.json", (EXAMPLES / "survey-generator-outage.json").read_bytes()
        )
        assignment = grader.load_assignment(
            self.file("assignment.json", (EXAMPLES / "assignment-outage.json").read_bytes())
        )
        values = grader.assigned_values(assignment, "s1")
        project = grader.student_project(assignment, "s1")
        study_bundle(project, self.root / "s1-study.zip")
        _, fuzz = self.bundle_fuzz()
        fuzz.samples = [(self.root / "s1-study.zip").read_bytes()]

        def read(entry):
            reasons = []
            report = grader._Report("s1", "s1-study.zip", assignment.tolerances)
            with patch.object(
                grader, "_reason", side_effect=lambda exc: reasons.append(exc) or str(exc)
            ):
                grader._grade_study(assignment, values, entry, report)
            unexpected = [exc for exc in reasons if not isinstance(exc, ValueError)]
            if unexpected:
                raise unexpected[0]

        def prepare(data):
            return self.file("s1-study.zip", data), expanded(data, grader.ENTRY_LIMITS)

        self.fuzz(read, fuzz, 3, prepare=prepare)

    def grade_file(self, assignment):
        """A reader that grades one submitted file as grader.grade() does: _grade_file() names its deliverable by
        its suffix, or a .zip's by its content (the folder scan's _zip_kind()), and turns any exception into the
        file's row. A row's reason must be a plain refusal. Another exception is one that the grader names by its
        type, such as "KeyError: 'outcomes'"."""
        values = grader.assigned_values(assignment, "s1")

        def read(entry):
            reasons = []
            with patch.object(
                grader, "_reason", side_effect=lambda exc: reasons.append(exc) or str(exc)
            ):
                grader._grade_file(assignment, "s1", values, entry)
            unexpected = [exc for exc in reasons if not isinstance(exc, ValueError)]
            if unexpected or reasons:  # a refusal counts the file as refused
                raise (unexpected or reasons)[0]

        return read

    def test_grader_prediction_record(self):
        """The grader reads a submitted prediction record, checks its parameters and re-runs its ensemble."""
        assignment = grader.load_assignment(EXAMPLES / "assignment-outage.json")
        sample = prediction_record(self.root, grader.student_project(assignment, "s1"))
        self.fuzz(
            self.grade_file(assignment),
            Fuzz([sample], JSON),
            4,
            prepare=self.as_file("s1-prediction.json"),
        )

    def test_grader_reconciliation_bundle(self):
        """The grader runs the headless check on a submitted reconciliation bundle, which re-runs each condition."""
        assignment = grader.load_assignment(EXAMPLES / "assignment-reconciliation.json")
        project = grader.student_project(assignment, "s1")
        bundle = self.root / "sample-reconciliation.zip"
        test_grader.reconciliation_bundle(
            [
                test_grader.condition_record(project, 15.0, 1, self.root / "15C.json", 1.5),
                test_grader.condition_record(project, 25.0, 2, self.root / "25C.json", -0.5),
            ],
            bundle,
        )
        fuzz = Fuzz(
            [bundle.read_bytes()],
            ZIP,
            signature_offsets(b"PK\x01\x02", b"PK\x03\x04", b"PK\x05\x06"),
            {".json": JSON},
        )
        fuzz.inputs = (reconciliation.INDEX_NAME, "records/C1.json", "records/C2.json")

        def prepare(data):
            return self.file("s1-reconciliation.zip", data), expanded(data, RECONCILIATION_LIMITS)

        self.fuzz(self.grade_file(assignment), fuzz, 3, prepare=prepare)

    def aero_samples(self):
        """Saved Aerodynamics experiments: AtlantikSolar fitted on one bundled flight and tested on another, the
        user's own aircraft fitted on its own log and tested on a table of steady points, and nothing frozen."""
        return [
            test_grader_aero.save(self.root / f"sample-{number}.aero", record).read_bytes()
            for number, record in enumerate(
                (
                    test_grader_aero.bundled(),
                    test_grader_aero.own(test_grader_aero.second_table()),
                    None,
                )
            )
        ]

    def test_grader_aero_experiment(self):
        """The grader reads a submitted Aerodynamics experiment, going on when only its checksum fails, and
        recomputes what Studio recomputes on opening it."""
        assignment = grader.load_assignment(EXAMPLES / "assignment-aero.json")
        self.fuzz(
            self.grade_file(assignment),
            Fuzz(self.aero_samples(), JSON),
            6,
            prepare=self.as_file("s1-experiment.aero"),
        )

    def test_aero_experiment_in_the_workspace(self):
        """Open experiment… in the Aerodynamics workspace: aero_controls.restore() checks every saved input before it
        fills a fresh panel, which then restores the flights and frozen prediction and recomputes the results. A
        mutation that leaves valid JSON is signed again, so that it reaches the checks behind the checksum."""
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication

        from aerostudio.aero_lab_panel import AeroLabPanel

        QApplication.instance() or QApplication([])
        panels = []

        def discard():  # the panels that earlier calls filled
            while panels:
                panels.pop().deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)

        self.addCleanup(discard)

        def prepare(data):
            with contextlib.suppress(Exception):
                body = json.loads(data)
                body["sha256"] = aero_experiment.fingerprint(
                    {key: value for key, value in body.items() if key != "sha256"}
                )
                data = json.dumps(body).encode()
            discard()
            panels.append(AeroLabPanel())  # as open_dialog() makes one, off screen
            return (panels[-1], self.file("workspace.aero", data)), len(data)

        def read(argument):
            panel, path = argument
            panel.experiment.restore(path)

        self.fuzz(read, Fuzz(self.aero_samples(), JSON), 6, prepare=prepare)

    def test_read_quarc_mat4(self):
        """The vendor import dialog inspects a QUARC MAT v4 file, then reads the rows it maps."""
        layout = test_quarc_import.QuarcMat4Tests
        samples = [test_quarc_import.mat4(layout.SAMPLES, order=order) for order in "<>"]

        def read(data):
            quarc_import.inspect_quarc_mat4(data, "fuzz.mat")
            quarc_import.read_quarc_mat4(data, "fuzz.mat", channels=layout.CHANNELS)

        self.fuzz(read, Fuzz(samples, BINARY, lambda data: [0, 8]), 40)

    def test_read_vdas_xlsx(self):
        """The vendor import dialog lists a VDAS workbook's data series, then reads the one chosen."""
        samples = [test_vdas_import.xlsx(), test_vdas_import.xlsx(series=(1, 2, 3))]
        xml_parts = {".xml": XML, ".rels": XML}

        def read(data):
            series = vdas_import.inspect_vdas_series(data, "fuzz.xlsx")
            choice = series[-1] if len(series) > 1 else None
            vdas_import.read_vdas_xlsx(data, "fuzz.xlsx", series=choice)

        fuzz = Fuzz(
            samples, ZIP, signature_offsets(b"PK\x01\x02", b"PK\x03\x04", b"PK\x05\x06"), xml_parts
        )
        fuzz.inputs = ("xl/worksheets/sheet1.xml", "xl/sharedStrings.xml", "xl/workbook.xml")
        limits = dict.fromkeys((*fuzz.inputs, "xl/_rels/workbook.xml.rels"), vdas_import._MAX_XML)
        self.fuzz(read, fuzz, 20, prepare=lambda data: (data, expanded(data, limits)))

    def test_read_openvsp_wings(self):
        samples = [
            test_vsp_geometry.document(test_vsp_geometry.wing()),
            test_vsp_geometry.document(
                test_vsp_geometry.wing() + test_vsp_geometry.wing("W2", mac=None), version=4
            ),
        ]
        self.fuzz(
            lambda data: vsp_geometry.read_wings(data, "fuzz.vsp3", "m"), Fuzz(samples, XML), 30
        )

    def test_read_openvsp_mass_properties(self):
        samples = [test_vsp_geometry.report(), test_vsp_geometry.report(mass=12.5)]
        self.fuzz(
            lambda data: vsp_geometry.read_mass_properties(data, "fuzz_MassProps.txt", "mm", "g"),
            Fuzz(samples, TEXT),
            30,
        )

    def test_aero_experiment(self):
        """`python -m aerostudio.lab_api` replays a saved Aerodynamics experiment. A mutation that leaves valid
        JSON is signed again, so that it reaches the checks behind the checksum as well as the envelope."""
        samples = [
            json.dumps(test_aero_api.signed(test_aero_api.experiment(run=run)), indent=1).encode()
            for run in (False, True)
        ]

        def prepare(data):
            with contextlib.suppress(Exception):
                body = json.loads(data)
                body["sha256"] = aero_experiment.fingerprint(
                    {key: value for key, value in body.items() if key != "sha256"}
                )
                data = json.dumps(body).encode()
            return self.file("fuzz.aero", data), len(data)

        def read(path):
            for operation in ("endurance", "design_sweep"):
                with contextlib.redirect_stdout(io.StringIO()) as output:
                    status = lab_api.main([operation, str(path)])
                if status:  # a refusal, printed as {"error": ...}
                    raise ValueError(json.loads(output.getvalue())["error"])

        self.fuzz(read, Fuzz(samples, JSON), 8, prepare=prepare)

    def test_prediction_record(self):
        """The Predictions workspace opens a record, compares its measurements and plans its reproduction."""
        self.fuzz(
            read_prediction,
            Fuzz([prediction_record(self.root)], JSON),
            25,
            prepare=self.as_file("record.json"),
        )

    def test_reconciliation_record(self):
        """Reconciliation adds a prediction record from its bytes."""
        self.fuzz(reconciliation.parse_record_bytes, Fuzz([prediction_record(self.root)], JSON), 25)

    def test_reconciliation_bundle(self):
        """The Reconciliation workspace opens a bundle, then restores its records and report text."""
        conditions = reconciliation.numbered(test_reconciliation.parsed(*test_reconciliation.MAIN))
        report = reconciliation.build_report(
            "Outage", conditions, test_reconciliation.TEXT, reconciliation.rerun_all(conditions)
        )
        reconciliation.write_bundle(self.root / "sample-bundle.zip", report)
        fuzz = Fuzz(
            [(self.root / "sample-bundle.zip").read_bytes()],
            ZIP,
            signature_offsets(b"PK\x01\x02", b"PK\x03\x04", b"PK\x05\x06"),
            {".json": JSON},
        )
        fuzz.inputs = ("reconciliation.json", "records/C1.json")

        def read(path):
            bundle = reconciliation.read_bundle(path)
            reconciliation.bundle_conditions(bundle)
            stored = bundle.index["report"]
            {key: dict(entry) for key, entry in stored["text"].items()}, stored["title"]

        def prepare(data):
            return self.file("bundle.zip", data), expanded(data, RECONCILIATION_LIMITS)

        self.fuzz(read, fuzz, 15, prepare=prepare)

    def test_flight_points(self):
        """A table of steady points, which the Flight power workspace reads when a log has no time column."""
        speeds = (12.0, 15.0, 18.0, 21.0)
        samples = [
            "\n".join(
                [
                    "True airspeed (m/s),Battery power (W),Altitude (m),Climb (m/s),Windows",
                    *(f"{v},{40 + 0.2 * v**2:.3f},120,0,{n}" for n, v in enumerate(speeds, 1)),
                ]
            ).encode(),
            "\r\n".join(
                [
                    "True airspeed (m/s),Battery voltage (V),Battery current (A),Motor speed (rpm)",
                    *(f"{v},{16.4 - 0.01 * v:.2f},{3 + 0.01 * v**2:.3f},{300 * v}" for v in speeds),
                ]
            ).encode(),
        ]
        self.fuzz(
            lambda data: flight_power.read_points(data, "points.csv"), Fuzz(samples, TEXT), 30
        )

    def json_cases(self):
        """(name, reader, prepare, sample, stride) for each JSON file that Studio reads: every stride-th place of the
        sample is changed in turn, every 40th of the long run file."""
        self.file(
            "survey-generator-outage.json", (EXAMPLES / "survey-generator-outage.json").read_bytes()
        )

        def direct(data):
            return data, len(data)

        thrust = (EXAMPLES / "measured" / "thrust-stand.csv").read_bytes()
        traces = measured_battery.reference_traces()
        run = measured_battery.recipe(measured_battery.compare(traces["3"], traces["945"]))
        return [
            *(
                ("load_project", model.load_project, self.as_file("project.json"), path, 1)
                for path in sorted(EXAMPLES.glob("*.json"))
                if b"aerostudio.survey" not in path.read_bytes()
                and not path.name.startswith("assignment")
            ),
            (
                "read_scenario",
                read_scenario,
                direct,
                EXAMPLES / "survey-crosswind-comparison.json",
                1,
            ),
            ("read_scenario", read_scenario, direct, scenario_v3(), 1),
            ("read_scenario", read_scenario, direct, scenario_v5(), 1),
            ("load_project", model.load_project, self.as_file("project.json"), project_v5(), 1),
            *(
                (
                    "load_assignment",
                    grader.load_assignment,
                    self.as_file("assignment.json"),
                    path,
                    1,
                )
                for path in sorted(EXAMPLES.glob("assignment-*.json"))
            ),
            (
                "read_polar",
                lambda data: polar_import.read_polar(data, "fuzz.json"),
                direct,
                EXAMPLES / "design-tools" / "e387-neuralfoil-studio.json",
                1,
            ),
            (
                "dataset_from_json",
                lambda data: measured_data.dataset_from_json(data.decode()),
                direct,
                measured_import.read_csv(thrust, "thrust-stand.csv").to_json().encode(),
                1,
            ),
            ("load_run", measured_battery.load_run, self.as_file("run.json"), run.encode(), 40),
            (
                "prediction record",
                read_prediction,
                self.as_file("record.json"),
                prediction_record(self.root),
                3,
            ),
        ]

    def each_place(self, places, values):
        """Put each value at each place of each JSON sample in turn; the reader must read or refuse it plainly."""
        failures = []
        for name, reader, prepare, sample, stride in self.json_cases():
            tree = json.loads(sample.read_bytes() if isinstance(sample, Path) else sample)
            unchanged = self.call(reader, prepare(json.dumps(tree).encode())[0], (ValueError,))
            self.assertIsNone(unchanged, f"{name} does not read its sample written again")
            for place in list(places(tree))[::stride]:
                for label, value in values:
                    old = put(tree, place, value)
                    data = json.dumps(tree).encode()
                    put(tree, place, old)
                    problem = self.call(reader, prepare(data)[0], (ValueError,))
                    if problem not in (None, False):
                        failures.append(f"{name} {'/'.join(map(str, place))} {label}: {problem}")
        self.assertFalse(failures, f"{len(failures)} failures:\n" + "\n".join(failures[:12]))

    def test_each_json_number_in_turn_as_an_int_beyond_the_float_range(self):
        """JSON reads a long run of digits exactly, as an int that float(), math.isfinite() and math.isclose() refuse
        with OverflowError. Fuzz seed 2 found one in a survey scenario's mission inputs, and a scan of a schema 5
        project one in an imported neutral point (R8-04). Each number becomes +10**400 and -10**400."""
        self.each_place(number_places, (("+", 10**400), ("-", -(10**400))))

    def test_each_json_value_in_turn_nested_deeper_than_copy_allows(self):
        """json.loads() reads a list nested 1,000 deep, for which copy.deepcopy() and other recursive Python raise
        RecursionError. Fuzzing found one in a prediction record's re-run, and a scan of a schema 5 project its two
        optional fields, which were copied before their checks (R8-03). Each value becomes such a list."""
        self.each_place(value_places, (("nested", json.loads("[" * 1000 + "]" * 1000)),))


def peak_bytes(call, *args):
    """The peak traced memory of call(*args), which must refuse with a ValueError; and its message."""
    tracemalloc.start()
    try:
        call(*args)
    except ValueError as exc:
        return tracemalloc.get_traced_memory()[1], str(exc)
    finally:
        tracemalloc.stop()
    raise AssertionError("The input was read.")


def expanded(data, limits):
    """The size of an archive and of each member that a ZIP reader reads whole, as it does when within its limit.

    A member of spaces deflates about 1,000 to 1, so a bound on the archive alone refuses a member the reader allows.
    """
    size = len(data)
    with contextlib.suppress(Exception), zipfile.ZipFile(io.BytesIO(data)) as archive:
        size += sum(
            info.file_size
            for info in archive.infolist()
            if info.file_size <= limits.get(info.filename, 0)
        )
    return size


def small_bundle(compression=zipfile.ZIP_STORED):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression) as archive:
        archive.writestr("study.json", b"{}" * 50)
        archive.writestr("aircraft.json", b"{}")
    return bytearray(output.getvalue())


class SmallestFailures(unittest.TestCase):
    """The smallest input for each failure the fuzzer found, refused plainly now."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)

    def file(self, name, data):
        (self.root / name).write_bytes(data)
        return self.root / name

    def test_import_file_and_load_run_allocate_the_file_not_the_limit(self):
        # One read(limit + 1) allocated 200 MB for any flight log and 20 MB for a CSV, and load_run 10 MB.
        for call, name, data, words in (
            (measured_import.import_file, "x.ulg", b"ULog\x01\x12\x35", "x.ulg"),
            (measured_import.import_file, "x.csv", b"time_s\n", "x.csv"),
            (measured_battery.load_run, "run.json", b"{}", "run format"),
        ):
            with self.subTest(name=name):
                peak, message = peak_bytes(call, self.file(name, data))
                self.assertIn(words, message)
                self.assertLess(peak, 1_000_000)

    def test_experiments_records_traces_and_openvsp_files_allocate_the_file_not_the_limit(self):
        # One read(limit + 1) allocated 64 MiB for any saved experiment, in Studio, the grader and the lab API,
        # 8 MiB for any OpenVSP model and 4 MB for any prediction record or bench trace (R8-02).
        from aerostudio import vsp_geometry_panel

        def replay(path):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                if lab_api.main(["endurance", str(path)]):
                    raise ValueError(json.loads(output.getvalue())["error"])

        for call, name in (
            (aero_experiment.read_for_replay, "x.aero"),
            (replay, "y.aero"),
            (predictions.load_record, "r.json"),
            (
                lambda path: reconciliation.parse_record_bytes(
                    reconciliation.read_record_file(path)
                ),
                "s.json",
            ),
            (lambda path: studies.read_trace(path, "temp_c"), "t.csv"),
        ):
            with self.subTest(name=name):
                peak, message = peak_bytes(call, self.file(name, b"{}"))
                self.assertTrue(message)
                self.assertLess(peak, 1_000_000)
        path = self.file("z.vsp3", b"<Vsp_Geometry/>")
        tracemalloc.start()
        try:
            raw = vsp_geometry_panel._read(path, vsp_geometry.MAX_XML_BYTES)
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual(raw, b"<Vsp_Geometry/>")
        self.assertLess(peak, 1_000_000)

    def test_csv_long_runs_of_digits_or_spaces_are_read_promptly(self):
        # Two patterns tried every split of a long run before they failed: csv_import.NUMBER a cell of digits
        # (20,000 took 6 s) and the bracketed-unit pattern a column name of spaces (40,000 took 7 s).
        start = time.perf_counter()
        with self.assertRaisesRegex(
            ValueError, r"^x\.csv, CSV line 2: 'voltage_v' is '9+x', which is not a finite"
        ):
            measured_import.read_csv(b"time_s,voltage_v\n0," + b"9" * 20_000 + b"x\n", "x.csv")
        measured_import.read_csv(
            b"time_s,voltage_v,N" + b" " * 40_000 + b"otes\n0,1,x\n1,2,y\n", "x.csv"
        )
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_gpx_nesting_and_element_floods_stay_small(self):
        # ElementTree.fromstring built every element first: 100,000 nested <a> (300 kB) took 19 MB, and an
        # element of 4 bytes takes about 190 bytes.
        head = b'<gpx xmlns="http://www.topografix.com/GPX/1/1">'
        for raw, words in (
            (head + b"<a>" * 100_000, "x.gpx nests XML elements more than 64 deep"),
            (head + b"<a/>" * 100_000 + b"</gpx>", "x.gpx needs at least two track points"),
        ):
            with self.subTest(words=words):
                peak, message = peak_bytes(measured_import.read_gpx, raw, "x.gpx")
                self.assertIn(words, message)
                self.assertLess(peak, 3_000_000)

    def test_gpx_with_an_encoding_the_parser_cannot_read(self):
        for encoding in ("x-unknown", "rot13", "utf-7"):
            with (
                self.subTest(encoding=encoding),
                self.assertRaisesRegex(
                    ValueError,
                    "x.gpx, line 1: the XML declaration names an encoding Studio does not read",
                ),
            ):
                measured_import.read_gpx(
                    f'<?xml version="1.0" encoding="{encoding}"?><gpx/>'.encode(), "x.gpx"
                )

    def test_dataflash_columns_studio_reads_must_have_a_fitting_type(self):
        def fmt(type_id, name, chars, columns, length):
            return b"\xa3\x95\x80" + struct.pack(
                "<BB4s16s64s", type_id, length, name, chars, columns
            )

        head = fmt(128, b"FMT", b"BBnNZ", b"Type,Length,Name,Format,Columns", 89)
        for raw, column, char, what in (
            (
                head
                + fmt(11, b"BAT", b"QBn", b"TimeUS,Inst,Volt", 16)
                + b"\xa3\x95\x0b"
                + bytes(9)
                + b"12.5",
                "Volt",
                "n",
                "a number",
            ),  # was TypeError: must be real number, not str
            (
                head
                + fmt(129, b"UNIT", b"QfZ", b"TimeUS,Id,Label", 79)
                + b"\xa3\x95\x81"
                + bytes(12)
                + b"m" * 64,
                "Id",
                "f",
                "a whole number",
            ),  # was TypeError: unsupported operand type(s) for &
            (
                head + fmt(132, b"MSG", b"QI", b"TimeUS,Message", 15) + b"\xa3\x95\x84" + bytes(12),
                "Message",
                "I",
                "text",
            ),  # was TypeError: expected string or bytes-like object
        ):
            with (
                self.subTest(column=column),
                self.assertRaisesRegex(
                    ValueError,
                    re.escape(f"x.bin, byte 89: FMT message (type 128) for type {raw[92]} (")
                    + ".*"
                    + re.escape(
                        f"gives the column {column!r} the format character {char!r}, which is not {what}."
                    ),
                ),
            ):
                flight_logs.read_dataflash(raw, "x.bin")

    def test_dataflash_log_that_would_start_before_year_one_has_no_start_time(self):
        # The first fix with a GPS week, 2**63 µs into the log, put the log's start before year 1: OverflowError.
        def fmt(type_id, name, chars, columns, length):
            return b"\xa3\x95\x80" + struct.pack(
                "<BB4s16s64s", type_id, length, name, chars, columns
            )

        def fix(time_us, week):
            return b"\xa3\x95\x0a" + struct.pack(
                "<QBIHii", time_us, 3, 0, week, 520_000_000, -12_000_000
            )

        raw = (
            fmt(128, b"FMT", b"BBnNZ", b"Type,Length,Name,Format,Columns", 89)
            + fmt(10, b"GPS", b"QBIHLL", b"TimeUS,Status,GMS,GWk,Lat,Lng", 26)
            + fix(1, 0)
            + fix(2**63, 1)
        )
        metadata = dict(flight_logs.read_dataflash(raw, "x.bin").metadata)
        self.assertEqual(metadata["origin_time_s"], "0.0")
        self.assertNotIn("start_time_utc", metadata)

    def test_polar_reynolds_number_too_large_and_long_airfoil_name(self):
        raw = (EXAMPLES / "design-tools" / "e387-xfoil-polar-sample.txt").read_bytes()
        with self.assertRaisesRegex(
            ValueError,
            re.escape("x.txt, line 9: Re = 1e+303 e 6 is too large to be a Reynolds number."),
        ):
            polar_import.read_polar(
                raw.replace(b"0.200 e 6", b"1e303 e 6"), "x.txt"
            )  # was OverflowError
        # r"\d+ elements$" tried every digit of a run as a start: 200,000 digits took about a minute.
        with deadline(5):
            start = time.perf_counter()
            polar = polar_import.read_polar(
                raw.replace(b"polar for: ", b"polar for: " + b"9" * 200_000), "x.txt"
            )
        self.assertTrue(polar.airfoil.startswith("999"))
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_uiuc_propeller_number_too_large_for_a_float_is_refused(self):
        # 1e999 is inf: CT inf with eta inf passed the eta check, as abs(inf - inf) is NaN.
        raw = next((EXAMPLES / "propellers").glob("*.txt")).read_bytes()
        with self.assertRaisesRegex(
            ValueError, re.escape("x.txt, line 5: '1e999' is too large to be a number.")
        ):
            endurance.read_uiuc_propeller(
                raw.replace(b"0.1131   0.0618   0.2745", b"1e999   0.0618   1e999"), "x.txt"
            )

    def test_stability_file_of_blank_lines_stays_small(self):
        # A (number, text) tuple for every line took about 100 bytes a line.
        raw = (stability_import.AVL_HEADER + "\n" * 100_000).encode()
        peak, message = peak_bytes(stability_import.read_stability, raw, "x.st")
        self.assertIn("no 'Stability-axis derivatives...' section", message)
        self.assertLess(peak, 20 * len(raw))

    def test_study_bundle_members_that_cannot_be_read(self):
        bundles = {
            "crc": small_bundle(),
            "deflate": small_bundle(zipfile.ZIP_DEFLATED),
            "method": small_bundle(),
            "directory": small_bundle(),
        }
        bundles["crc"][30 + len("study.json")] ^= 1  # zipfile raised BadZipFile
        bundles["deflate"][30 + len("study.json")] = 0xFF  # zlib.error
        for signature, offset in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):  # NotImplementedError
            for match in re.finditer(re.escape(signature), bytes(bundles["method"])):
                struct.pack_into("<H", bundles["method"], match.start() + offset, 99)
        end = bytes(bundles["directory"]).rindex(
            b"PK\x05\x06"
        )  # a directory offset 1,000 bytes too large puts
        directory = struct.unpack_from("<I", bundles["directory"], end + 16)[
            0
        ]  # each member before the file's start
        struct.pack_into(
            "<I", bundles["directory"], end + 16, directory + 1_000
        )  # OSError: [Errno 22]
        for kind, words in (
            ("crc", "study.json in the bundle cannot be read: Bad CRC-32"),
            ("deflate", "study.json in the bundle cannot be read: Error -3"),
            ("method", "study.json in the bundle cannot be read: That compression method"),
            ("directory", "study.json in the bundle cannot be read: [Errno 22]"),
        ):
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, re.escape(words)):
                grader._grade_study(
                    None, None, self.file(f"{kind}.zip", bytes(bundles[kind])), None
                )

    def test_study_bundle_member_far_larger_than_the_rerun_is_not_read(self):
        # samples.csv of 5 MB of spaces, 5 kB compressed, was read whole: 1,000 times the bundle's size. So was
        # installed_equipment.json, which is read before the re-run, under the 64 MB limit of other members.
        self.file(
            "survey-generator-outage.json", (EXAMPLES / "survey-generator-outage.json").read_bytes()
        )
        assignment = grader.load_assignment(
            self.file("a.json", (EXAMPLES / "assignment-outage.json").read_bytes())
        )
        study_bundle(grader.student_project(assignment, "s1"), self.root / "s1.zip")
        with zipfile.ZipFile(self.root / "s1.zip") as archive:
            exported = {info.filename: archive.read(info) for info in archive.infolist()}
        for member, pattern in (
            (
                "samples.csv",
                r"^samples\.csv in the bundle holds 5,000,000 bytes, over its limit of [\d,]+, twice the "
                r"re-run's size\.$",
            ),
            (
                "installed_equipment.json",
                r"^installed_equipment\.json in the bundle holds 5,000,000 bytes, over its "
                r"limit of 2,000,000\.$",
            ),
        ):
            with self.subTest(member=member):
                with zipfile.ZipFile(self.root / "s1.zip", "w", zipfile.ZIP_DEFLATED) as archive:
                    for name, data in {**exported, member: b" " * 5_000_000}.items():
                        archive.writestr(name, data)
                report = grader._Report("s1", "s1.zip", assignment.tolerances)
                peak, message = peak_bytes(
                    grader._grade_study,
                    assignment,
                    grader.assigned_values(assignment, "s1"),
                    self.root / "s1.zip",
                    report,
                )
                self.assertRegex(message, pattern)
                self.assertLess(peak, 4_000_000)

    def test_deeply_nested_survey_scenario_is_refused_plainly(self):
        # json.loads raises RecursionError. The fuzzer's nesting reached it only for some seeds, so CI's coverage of
        # the refusal came and went with the fuzzer's other mutations.
        with self.assertRaisesRegex(
            ValueError, "^The scenario nests its values too deeply to be read"
        ):
            read_scenario(b"[" * 100_000 + b"]" * 100_000)

    def test_deeply_nested_installed_equipment_is_no_record_of_ratings(self):
        # json.loads raised RecursionError, which python -m aerostudio.studies does not catch.
        project = model.load_project(EXAMPLES / "survey-generator-outage.json")
        study_bundle(project, self.root / "study.zip")
        with zipfile.ZipFile(self.root / "study.zip") as archive:
            inputs = json.loads(archive.read("study.json"))
        inputs["model_fingerprint"] = "0123456789"
        with self.assertRaisesRegex(
            ValueError, "^Equipment ratings, solver constants or the solver version differ"
        ):
            studies.repeat_study(
                inputs,
                project,
                installed_equipment=lambda: json.loads("[" * 100_000 + "]" * 100_000),
            )

    def test_project_fields_nested_too_deeply_to_copy_are_refused_plainly(self):
        # A project copied its imported neutral point and electric aircraft before checking them, and
        # copy.deepcopy() raised RecursionError, which File → Open does not catch (R8-03).
        data = json.loads(project_v5())
        nested = json.loads("[" * 1000 + "]" * 1000)
        for field, message in (
            ("imported_neutral_point", "Imported neutral point: it must be an object."),
            ("electric_aircraft", "The saved electric design is incomplete or has unknown fields."),
        ):
            with self.subTest(field=field):
                path = self.file("nested.json", json.dumps({**data, field: nested}).encode())
                with self.assertRaisesRegex(ValueError, f"^{re.escape(message)}$"):
                    model.load_project(path)

    def test_prediction_with_an_aircraft_value_nested_too_deeply_is_not_re_run(self):
        # The re-run's plan copied the recorded aircraft first, so the Predictions workspace showed an unexpected
        # error, and the grader and Reconciliation the RecursionError's text (R8-03).
        data = json.loads(prediction_record(self.root))
        data["prediction"]["aircraft"]["components"][0]["id"] = json.loads("[" * 1000 + "]" * 1000)
        record = predictions.load_record(self.file("record.json", json.dumps(data).encode()))
        plan = predictions.reproduction_plan(record)
        self.assertFalse(plan.runnable)
        self.assertEqual(
            plan.reasons[0],
            "This Studio cannot load the recorded aircraft: Component 1 (label 'DC generator'): "
            "Component ID must contain 1–80 characters.",
        )

    def test_experiment_nested_too_deeply_to_compare_is_refused_plainly(self):
        # json.loads() read a saved result nested 1,000 deep, and the comparison with the recomputed results recursed
        # through it: Open experiment… showed "maximum recursion depth exceeded" and the grader its error's name. The
        # lab API's endurance replay, which does not compare the wing study, accepted the file (R8-06).
        body = test_aero_api.experiment(run=False)
        body["data"]["results"]["wing"]["lift_n"] = json.loads("[" * 1000 + "]" * 1000)
        path = self.file("s1-deep.aero", json.dumps(test_aero_api.signed(body)).encode())
        refusal = "The experiment nests lists or objects more than 64 deep, which no saved experiment does."

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication

        from aerostudio.aero_lab_panel import AeroLabPanel

        QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        self.addCleanup(panel.deleteLater)
        with self.assertRaises(ValueError) as caught:
            panel.experiment.restore(path)
        self.assertEqual(str(caught.exception), refusal)

        assignment = grader.load_assignment(EXAMPLES / "assignment-aero.json")
        report = grader._grade_file(assignment, "s1", {}, path)
        self.assertEqual((report[0].check, report[0].found), ("experiment file", refusal))

        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(lab_api.main(["endurance", str(path)]), 2)
        self.assertEqual(json.loads(output.getvalue()), {"error": refusal})

        # Studio saves experiments 7 deep, and every level up to the limit is read.
        aero_experiment._check_nesting(json.loads("[" * 64 + "]" * 64))
        with self.assertRaisesRegex(ValueError, "more than 64 deep"):
            aero_experiment._check_nesting(json.loads("[" * 65 + "]" * 65))

    def test_imported_neutral_point_number_too_large_for_a_float_is_refused(self):
        # math.isfinite() raised OverflowError. R8-01's scan of every number had no project with an imported neutral
        # point (R8-04).
        data = json.loads(project_v5())
        data["imported_neutral_point"]["reference_area"] = 10**400
        with self.assertRaisesRegex(
            ValueError, "^Imported neutral point: 'reference_area' must be a finite number[.]$"
        ):
            model.load_project(self.file("big.json", json.dumps(data).encode()))


if __name__ == "__main__":
    unittest.main()
