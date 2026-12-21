"""PX4 ULog and ArduPilot DataFlash flight-log readers (roadmap 3.2, part 2).

The PX4 sample's values are pinned from pyulog 1.4.0, which read the same file; pyulog is not a
dependency. ArduPilot's own logs are GPL, so the DataFlash tests write their logs here.
"""

import hashlib
import math
import re
import struct
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from aerostudio import flight_logs as fl
from aerostudio import measured_import as mi
from aerostudio.measured_data import dataset_from_json

SAMPLE = Path(__file__).resolve().parent / "data" / "pyulog" / "sample_px4_events.ulg"
SAMPLE_SHA256 = "4b43a23a7b7f649004facba5c7835d800bbc8cc13e71cbc96678d971451e3d7e"


def f32(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


# A small ULog writer, after the PX4 ULog file-format specification.
def message(letter, payload):
    return struct.pack("<HB", len(payload), ord(letter)) + payload


def ulog(*messages, start_us=5_000_000):
    return b"ULog\x01\x12\x35\x01" + struct.pack("<Q", start_us) + b"".join(messages)


def fmt(text):
    return message("F", text.encode())


def add(instance, msg_id, topic):
    return message("A", struct.pack("<BH", instance, msg_id) + topic.encode())


def data(msg_id, layout, *values):
    return message("D", struct.pack("<H" + layout, msg_id, *values))


def keyed(letter, key, value):
    return message(letter, bytes([len(key)]) + key.encode() + value)


def flags(incompatible=0, offsets=(0, 0, 0)):
    return message("B", bytes(8) + bytes([incompatible]) + bytes(7) + struct.pack("<3Q", *offsets))


def logged(level, time_us, text):
    return message("L", struct.pack("<BQ", ord(level), time_us) + text.encode())


CELL = fmt("cell:float v;uint8_t[4] _padding0;")
BATTERY = fmt(
    "battery_status:uint64_t timestamp;cell[2] cells;float voltage_v;float current_a;float remaining;"
    "uint8_t connected;uint8_t[3] _padding0;"
)


def battery(msg_id, time_us, volts, amps, fraction, padded=False):
    """37 bytes of data, or 40 with the trailing padding that PX4 leaves out."""
    return data(
        msg_id,
        "Qf4xf4xfffB" + ("3x" if padded else ""),
        time_us,
        3.5,
        3.25,
        volts,
        amps,
        fraction,
        1,
    )


def quaternion(roll, pitch, yaw):
    r, p, y = (math.radians(angle) / 2 for angle in (roll, pitch, yaw))
    return (
        math.cos(r) * math.cos(p) * math.cos(y) + math.sin(r) * math.sin(p) * math.sin(y),
        math.sin(r) * math.cos(p) * math.cos(y) - math.cos(r) * math.sin(p) * math.sin(y),
        math.cos(r) * math.sin(p) * math.cos(y) + math.sin(r) * math.cos(p) * math.sin(y),
        math.cos(r) * math.cos(p) * math.sin(y) - math.sin(r) * math.sin(p) * math.cos(y),
    )


# A small DataFlash writer, after ArduPilot's LogStructure.h.
DF_CODES = {
    "b": "b",
    "B": "B",
    "h": "h",
    "H": "H",
    "i": "i",
    "I": "I",
    "f": "f",
    "d": "d",
    "n": "4s",
    "N": "16s",
    "Z": "64s",
    "c": "h",
    "C": "H",
    "e": "i",
    "E": "I",
    "L": "i",
    "M": "B",
    "q": "q",
    "Q": "Q",
    "a": "32h",
}
FORMATS = {
    129: ("UNIT", "QbZ", "TimeUS,Id,Label"),
    130: ("MULT", "Qbd", "TimeUS,Id,Mult"),
    131: ("FMTU", "QBNN", "TimeUS,FmtType,UnitIds,MultIds"),
    132: ("MSG", "QZ", "TimeUS,Message"),
    133: ("PARM", "QNf", "TimeUS,Name,Value"),
    10: (
        "GPS",
        "QBBIHBcLLeffffB",
        "TimeUS,I,Status,GMS,GWk,NSats,HDop,Lat,Lng,Alt,Spd,GCrs,VZ,Yaw,U",
    ),
    11: ("BAT", "QBfffffcfB", "TimeUS,Inst,Volt,VoltR,Curr,CurrTot,EnrgTot,Temp,Res,RemPct"),
    12: ("ATT", "QccccCC", "TimeUS,DesRoll,Roll,DesPitch,Pitch,DesYaw,Yaw"),
    13: ("ARSP", "QBff", "TimeUS,I,Airspeed,DiffPress"),
    14: ("CTUN", "Qffff", "TimeUS,ThI,ABst,ThO,ThH"),
    15: ("RCOU", "QHHH", "TimeUS,C1,C2,C3"),
    16: ("IMU", "Qfff", "TimeUS,GyrX,GyrY,GyrZ"),
    17: ("ESC", "QBffffcfcf", "TimeUS,Instance,RPM,RawRPM,Volt,Curr,Temp,CTot,MotTemp,Err"),
    18: ("SIM", "QccCfLLffff", "TimeUS,Roll,Pitch,Yaw,Alt,Lat,Lng,Q1,Q2,Q3,Q4"),
}


def df(type_id, chars, *values):
    flat = [item for value in values for item in (value if isinstance(value, tuple) else (value,))]
    return (
        b"\xa3\x95"
        + bytes([type_id])
        + struct.pack("<" + "".join(DF_CODES[char] for char in chars), *flat)
    )


def df_fmt(type_id, name, chars, columns):
    length = 3 + struct.calcsize("<" + "".join(DF_CODES[char] for char in chars))
    return df(128, "BBnNZ", type_id, length, name.encode(), chars.encode(), columns.encode())


FMT_FMT = df_fmt(128, "FMT", "BBnNZ", "Type,Length,Name,Format,Columns")


def dataflash(*types):
    return FMT_FMT + b"".join(df_fmt(type_id, *FORMATS[type_id]) for type_id in types)


def bat(time_us, volts, current, remaining, instance=0):
    return df(
        11,
        "QBfffffcfB",
        time_us,
        instance,
        volts,
        volts + 0.1,
        current,
        100.0,
        1.2,
        2500,
        0.01,
        remaining,
    )


def gps(time_us, instance, status, lat, lon, week=2370):
    return df(
        10,
        "QBBIHBcLLeffffB",
        time_us,
        instance,
        status,
        345_600_000,
        week,
        12,
        80,
        round(lat * 1e7),
        round(lon * 1e7),
        10_250,
        15.0,
        90.0,
        0.0,
        0.0,
        1,
    )


class UlogTests(unittest.TestCase):
    def test_nested_formats_padding_and_multi_instance_topics(self):
        raw = ulog(
            flags(),
            keyed("I", "char[3] sys_name", b"PX4"),
            keyed("I", "uint32_t ver_sw_release", struct.pack("<I", 0x010E03FF)),
            keyed("P", "int32_t MAV_TYPE", struct.pack("<i", 1)),
            CELL,
            BATTERY,
            fmt("esc:uint64_t timestamp;uint16_t[2] rpm;"),
            add(0, 0, "battery_status"),
            add(1, 1, "battery_status"),
            add(0, 2, "esc"),
            battery(0, 5_100_000, 12.5, 2.25, 0.75),
            battery(1, 5_100_000, 11.5, -1.0, 0.5, padded=True),
            data(2, "QHH", 5_150_000, 1000, 1200),
            battery(0, 5_200_000, 12.25, 2.5, 0.5),
            battery(1, 5_300_000, 11.25, -1.0, -1.0),
            message("X", b"a message type from a later version of the format"),
            battery(1, 5_400_000, 11.0, 1.5, 0.25),
        )
        log = fl.read_ulog(raw, r"C:\logs\nested.ulg")
        self.assertEqual(
            (log.source_name, log.importer, log.importer_version), ("nested.ulg", "ulog", 1)
        )
        first, second = log.signal("battery_voltage_v"), log.signal("battery_voltage_v_instance_1")
        self.assertEqual(
            (first.times_s, first.values, first.source_column, first.kind),
            ((0.1, 0.2), (12.5, 12.25), "battery_status.voltage_v", "measured"),
        )
        self.assertEqual(
            (second.times_s, second.values, second.source_column),
            ((0.1, 0.3, 0.4), (11.5, 11.25, 11.0), "battery_status[1].voltage_v"),
        )
        self.assertEqual(log.signal("battery_current_a").values, (2.25, 2.5))
        remaining = log.signal("battery_remaining_pct_instance_1")
        self.assertEqual(
            (remaining.values, remaining.kind, remaining.unit), ((50.0, 25.0), "estimated", "%")
        )
        self.assertIn(
            "Samples left out: -1, which PX4 logs for an unknown value (1).", remaining.note
        )
        meta = dict(log.metadata)
        self.assertEqual(
            meta["skipped_signals"],
            (
                "battery_current_a_instance_1 (battery_status[1].current_a): fewer than two usable samples; left out: -1, "
                "which PX4 logs for an unknown value (2)",
            ),
        )
        self.assertEqual(
            (
                meta["firmware"],
                meta["vehicle_type"],
                meta["other_topics"],
                meta["unknown_message_types"],
            ),
            ("PX4 1.14.3", "fixed wing (MAV_TYPE 1)", ("esc (1 message)",), ("'X' (1)",)),
        )
        self.assertEqual(
            fl.ulog_records(raw, "nested.ulg", "battery_status")[1],
            (
                1,
                {
                    "timestamp": 5_100_000,
                    "cells[0].v": 3.5,
                    "cells[1].v": 3.25,
                    "voltage_v": 11.5,
                    "current_a": -1.0,
                    "remaining": 0.5,
                    "connected": 1,
                },
            ),
        )
        self.assertEqual(
            fl.ulog_records(raw, "nested.ulg", "esc"),
            [(0, {"timestamp": 5_150_000, "rpm[0]": 1000, "rpm[1]": 1200})],
        )
        self.assertEqual(dataset_from_json(log.to_json()), log)

    def test_a_log_that_a_simulator_wrote_says_so(self):
        def simulator(*messages, later=()):
            samples = (battery(0, time_us, 12.5, 1.0, 0.8) for time_us in (5_100_000, 5_200_000))
            data = (add(0, 0, "battery_status"), *samples, *later)
            return fl.read_ulog(
                ulog(flags(), *messages, CELL, BATTERY, *data), "flight.ulg"
            ).simulator

        def hitl(value):
            return keyed("P", "int32_t SYS_HITL", struct.pack("<i", value))

        self.assertIsNone(simulator())
        self.assertIsNone(simulator(keyed("I", "char[10] ver_hw", b"PX4_FMU_V6"), hitl(0)))
        self.assertEqual(
            simulator(keyed("I", "char[8] ver_hw", b"PX4_SITL")),
            "PX4's simulator (hardware PX4_SITL)",
        )
        # PX4's "external HITL", "HITL enabled" and "SIH enabled". Only this value tells the first from a real flight.
        for value in (-1, 1, 2):
            self.assertEqual(simulator(hitl(value)), f"PX4 in a simulation (SYS_HITL {value})")
        # PX4 reads the parameter when it starts, so a change during the log says nothing about the log.
        self.assertEqual(simulator(hitl(1), later=[hitl(0)]), "PX4 in a simulation (SYS_HITL 1)")
        self.assertIsNone(simulator(hitl(0), later=[hitl(1)]))

    def test_appended_data_dropouts_logged_strings_and_timestamps(self):
        def build(offset):
            return ulog(
                flags(1, (offset, 0, 0)),
                CELL,
                BATTERY,
                add(0, 0, "battery_status"),
                logged("6", 5_050_000, "Takeoff detected"),
                message("C", struct.pack("<BHQ", ord("4"), 7, 5_060_000) + b"Low battery"),
                battery(0, 4_900_000, 12.6, 1.0, 0.9),  # published before logging started
                battery(0, 0, 12.6, 1.0, 0.9),  # a timestamp the publisher never set
                message("O", struct.pack("<H", 120)),
                battery(0, 5_100_000, 12.5, 1.0, 0.8),
                battery(0, 5_150_000, 12.4, 1.0, 0.8)[:-5],
            )  # cut short where the logger stopped

        offset = len(build(0))
        raw = (
            build(offset)
            + battery(0, 5_200_000, 12.25, 1.0, 0.7)
            + battery(0, 5_300_000, 12.0, 1.0, 0.6)[:10]
        )
        log = fl.read_ulog(raw, "appended.ulg")
        voltage = log.signal("battery_voltage_v")
        self.assertEqual(
            (voltage.times_s, voltage.values), ((-0.1, 0.1, 0.2), (f32(12.6), 12.5, 12.25))
        )
        meta = dict(log.metadata)
        self.assertEqual(
            {
                key: meta[key]
                for key in (
                    "appended_data_offsets",
                    "bytes_discarded_before_appended_data",
                    "dropouts",
                    "dropout_ms",
                    "logged_messages",
                    "messages_with_timestamp_0",
                    "truncated_bytes",
                )
            },
            {
                "appended_data_offsets": (str(offset),),
                "bytes_discarded_before_appended_data": "37",
                "dropouts": "1",
                "dropout_ms": "120",
                "logged_messages": (
                    "0.050 s INFO: Takeoff detected",
                    "0.060 s WARNING: Low battery",
                ),
                "messages_with_timestamp_0": ("battery_status (1)",),
                "truncated_bytes": "10",
            },
        )

    def test_gps_attitude_airspeed_and_outputs(self):
        utc0 = datetime(2026, 6, 1, 9, tzinfo=timezone.utc)
        epoch_us = int(utc0.timestamp()) * 1_000_000

        def fix(time_us, fix_type, lat, lon):
            return data(
                0,
                "QQiiiffB",
                time_us,
                epoch_us + time_us - 5_000_000,
                round(lat * 1e7),
                round(lon * 1e7),
                102_500,
                15.0,
                math.pi / 2,
                fix_type,
            )

        raw = ulog(
            fmt(
                "vehicle_gps_position:uint64_t timestamp;uint64_t time_utc_usec;int32_t lat;int32_t lon;int32_t alt;"
                "float vel_m_s;float cog_rad;uint8_t fix_type;uint8_t[3] _padding0;"
            ),
            fmt("vehicle_attitude:uint64_t timestamp;float[4] q;"),
            fmt("actuator_outputs:uint64_t timestamp;uint32_t noutputs;float[4] output;"),
            fmt(
                "input_rc:uint64_t timestamp;uint8_t channel_count;uint8_t[1] _padding0;uint16_t[4] values;"
            ),
            fmt(
                "airspeed:uint64_t timestamp;float indicated_airspeed_m_s;float true_airspeed_m_s;"
            ),
            fmt(
                "airspeed_validated:uint64_t timestamp;float indicated_airspeed_m_s;float true_airspeed_m_s;"
            ),
            add(0, 0, "vehicle_gps_position"),
            add(0, 1, "vehicle_attitude"),
            add(0, 2, "actuator_outputs"),
            add(0, 3, "input_rc"),
            add(0, 4, "airspeed"),
            add(0, 5, "airspeed_validated"),
            fix(5_500_000, 2, 45.0, -30.0),
            fix(6_000_000, 3, 45.0, -30.0),
            fix(7_000_000, 3, 45.001, -30.0),
            fix(8_000_000, 6, 45.001, -29.999),
            data(1, "Q4f", 6_000_000, *quaternion(30, 0, -90)),
            data(1, "Q4f", 6_100_000, 0, 0, 0, 0),
            data(1, "Q4f", 6_200_000, *quaternion(10, -20, 45)),
            data(2, "QI4f", 6_000_000, 2, 1500, 1600, 0, 0),
            data(2, "QI4f", 6_100_000, 2, 1510, math.nan, 0, 0),
            data(2, "QI4f", 6_200_000, 2, 1520, 1620, 0, 0),
            data(3, "QBx4H", 6_000_000, 1, 1100, 0, 0, 0),
            data(3, "QBx4H", 6_100_000, 1, 1900, 0, 0, 0),
            data(4, "Qff", 6_000_000, 14.5, 15.0),
            data(4, "Qff", 6_100_000, 15.5, 16.0),
            data(5, "Qff", 6_000_000, 14.0, 14.5),
            data(5, "Qff", 6_100_000, 15.0, 15.5),
        )
        log = fl.read_ulog(raw, "gps.ulg")
        east, north = log.signal("east_m"), log.signal("north_m")
        self.assertEqual(
            (east.times_s, east.source_column), ((1.0, 2.0, 3.0), "vehicle_gps_position.lat, lon")
        )
        self.assertEqual(east.values, (0.0, 0.0, mi.east_north(45.0, -30.0, 45.001, -29.999)[0]))
        self.assertEqual(north.values, (0.0, *[mi.east_north(45.0, -30.0, 45.001, -30.0)[1]] * 2))
        self.assertIn(
            "Samples left out: no 3D fix (fix type below 3) or no valid position (1).", north.note
        )
        self.assertEqual(log.signal("altitude_m").values, (102.5,) * 3)
        self.assertEqual(log.signal("ground_speed_m_s").values, (15.0,) * 3)
        self.assertAlmostEqual(log.signal("track_deg").values[0], 90, places=4)
        meta = dict(log.metadata)
        self.assertEqual(
            [
                meta[key]
                for key in (
                    "origin_latitude_deg",
                    "origin_longitude_deg",
                    "origin_time_s",
                    "start_time_utc",
                )
            ],
            ["45.0", "-30.0", "1.0", "2026-06-01T09:00:00+00:00"],
        )
        for signal, expected in (
            ("roll_deg", (30, 10)),
            ("pitch_deg", (0, -20)),
            ("yaw_deg", (270, 45)),
        ):
            for value, angle in zip(log.signal(signal).values, expected, strict=True):
                self.assertAlmostEqual(value, angle, places=4)
        self.assertIn("not a unit quaternion (1)", log.signal("yaw_deg").note)
        self.assertEqual(log.signal("output_1_us").values, (1500, 1510, 1520))
        self.assertEqual(log.signal("output_2_us").values, (1600, 1620))
        self.assertIn("not a finite number (1)", log.signal("output_2_us").note)
        self.assertRaises(KeyError, log.signal, "output_3_us")  # beyond noutputs
        self.assertEqual(log.signal("rc_input_1_us").values, (1100, 1900))
        self.assertEqual(
            {
                signal.name: (signal.unit, signal.kind)
                for signal in log.signals
                if "_us" in signal.name or "airspeed" in signal.name or signal.name.endswith("_deg")
            },
            {
                "track_deg": ("deg", "measured"),
                "roll_deg": ("deg", "estimated"),
                "pitch_deg": ("deg", "estimated"),
                "yaw_deg": ("deg", "estimated"),
                "output_1_us": ("µs", "commanded"),
                "output_2_us": ("µs", "commanded"),
                "rc_input_1_us": ("µs", "commanded"),
                "airspeed_m_s": ("m/s", "measured"),
                "airspeed_estimate_m_s": ("m/s", "estimated"),
                "true_airspeed_estimate_m_s": ("m/s", "estimated"),
            },
        )

    def test_refusals_name_the_byte_offset_and_the_message_type(self):
        early = fmt("t:uint64_t timestamp;")
        subscribed = CELL + BATTERY + add(0, 0, "battery_status")
        cases = (
            (
                b"PK\x03\x04" + bytes(20),
                "x.ulg, byte 0: a PX4 ULog log starts with a 16-byte header beginning 'ULog' "
                "0x01 0x12 0x35; this file starts with 50 4b 03 04",
            ),
            (
                ulog(early, flags()),
                f"x.ulg, byte {16 + len(early)}: B (flag bits) message must come first",
            ),
            (
                ulog(flags(2)),
                "x.ulg, byte 16: B (flag bits) message sets incompatible flag bits that Studio does not "
                "know (0200000000000000)",
            ),
            (
                ulog(flags(1, (20, 0, 0))),
                "byte 16: B (flag bits) message gives the appended-data offset 20, which is "
                "before the data section.",
            ),
            (
                ulog(fmt("no colon")),
                "byte 16: F (format) message is not 'name:type field;...': 'no colon'.",
            ),
            (
                ulog(fmt("t:uint64_t timestamp;float 1x;")),
                "byte 16: F (format) message is not 'name:type field;...': 't:uint64_t timestamp;float 1x;'.",
            ),
            (
                ulog(fmt("t:uint64_t timestamp;float[x] y;")),
                "byte 16: F (format) message is not 'name:type field;...': 't:uint64_t timestamp;float[x] y;'.",
            ),
            (
                ulog(fmt("loop:uint64_t timestamp;loop inner;"), add(0, 0, "loop")),
                "byte 16: F (format) message for 'loop' nests itself through 'loop'.",
            ),
            (
                ulog(fmt("a:uint64_t timestamp;gone g;"), add(0, 0, "a")),
                "byte 16: F (format) message for 'a' uses the type 'gone', which no format message defines.",
            ),
            (
                ulog(fmt("big:uint64_t timestamp;double[9000] x;"), add(0, 0, "big")),
                "byte 16: F (format) message for 'big' needs more than 65535 bytes",
            ),
            (
                ulog(add(0, 0, "nothing")),
                "byte 16: A (subscription) message subscribes to 'nothing', which no format (F) message defines.",
            ),
            (
                ulog(message("A", b"\x00")),
                "byte 16: A (subscription) message has 1 bytes; it needs at least 4.",
            ),
            (
                ulog(subscribed, fmt("esc:uint64_t timestamp;"), add(0, 0, "esc")),
                "A (subscription) message reuses msg_id 0, which 'battery_status' still holds.",
            ),
            (
                ulog(keyed("I", "nospace", b"x")),
                "byte 16: I (information) message has the key 'nospace'",
            ),
            (
                ulog(subscribed, data(9, "Q", 1)),
                f"byte {16 + len(subscribed)}: D (data) message has msg_id 9, which no subscription (A) message names.",
            ),
            (
                ulog(subscribed, data(0, "Q", 1)),
                "D (data) message for 'battery_status' has 8 bytes of data; its format needs 37.",
            ),
            (
                ulog(subscribed, battery(0, 6_000_000, 12, 1, 1), battery(0, 5_500_000, 12, 1, 1)),
                f"byte {16 + len(subscribed) + 42}: D (data) message for 'battery_status' has the timestamp 5500000 µs, "
                "before the previous message's 6000000 µs.",
            ),
            (
                ulog(
                    fmt("esc:uint64_t timestamp;uint16_t rpm;"),
                    add(0, 0, "esc"),
                    data(0, "QH", 5_100_000, 1),
                ),
                "x.ulg: this PX4 ULog log gives no signal Studio reads. Studio reads vehicle_gps_position, ",
            ),
        )
        for raw, expected in cases:
            with self.subTest(expected), self.assertRaisesRegex(ValueError, re.escape(expected)):
                fl.read_ulog(raw, "x.ulg")
        with (
            patch.object(fl, "MAX_BYTES", 10),
            self.assertRaisesRegex(
                ValueError, "big.ulg exceeds the .* MB import limit for flight logs"
            ),
        ):
            fl.read_ulog(ulog(), "big.ulg")
        self.assertEqual(fl.MAX_BYTES, 200_000_000)


class DataFlashTests(unittest.TestCase):
    def log(self):
        units = (
            ("s", "s"),
            ("#", "instance"),
            ("v", "V"),
            ("A", "A"),
            ("d", "deg"),
            ("n", "m/s"),
            ("%", "%"),
            ("Y", "us"),
        )
        return b"".join(
            (
                dataflash(*FORMATS),
                *(df(129, "QbZ", 1_000_000, ord(ident), label.encode()) for ident, label in units),
                *(
                    df(130, "Qbd", 1_000_000, ord(ident), mult)
                    for ident, mult in (
                        ("-", 0.0),
                        ("0", 1.0),
                        ("B", 0.01),
                        ("C", 0.001),
                        ("F", 1e-6),
                    )
                ),
                df(
                    131, "QBNN", 1_000_000, 11, b"s#vvAA---%", b"F-00C0----"
                ),  # BAT current logged in mA
                df(
                    131, "QBNN", 1_000_000, 12, b"sdddddd", b"FBBBBBB"
                ),  # c and C already carry their x 100
                df(131, "QBNN", 1_000_000, 13, b"s#n-", b"F-0-"),
                df(131, "QBNN", 1_000_000, 15, b"sYYY", b"F---"),
                df(132, "QZ", 1_000_000, b"ArduCopter V4.5.7 (2a3dc4b7)"),
                df(133, "QNf", 1_000_000, b"BATT_CAPACITY", 5000.0),
                df(133, "QNf", 1_000_000, b"BATT_MONITOR", 4.0),
                gps(1_500_000, 0, 1, 0, 0),
                gps(2_000_000, 0, 3, 45.0, -30.0),
                gps(2_000_000, 1, 3, 45.0, -30.0),
                b"\x00\x13\x37garbage!",  # corrupt bytes: Studio skips to the next header
                gps(3_000_000, 0, 3, 45.001, -30.0),
                gps(3_000_000, 1, 4, 45.0, -29.999),
                bat(2_000_000, 12.5, 1500.0, 80),
                bat(3_000_000, 12.25, 1750.0, 79),
                df(12, "QccccCC", 2_000_000, 1500, 1234, -500, -480, 9000, 8950),
                df(12, "QccccCC", 3_000_000, 1600, 1300, -400, -390, 9100, 9050),
                b"\xa3\x95\x63" + bytes(6),  # a header with a type no FMT defines
                *(
                    df(13, "QBff", time_us, 0, speed, 120.0)
                    for time_us, speed in (
                        (2_000_000, 14.5),
                        (3_000_000, math.nan),
                        (4_000_000, 15.5),
                    )
                ),
                df(14, "Qffff", 2_000_000, 0.4, 1.0, 0.55, 0.5),
                df(14, "Qffff", 3_000_000, 0.4, 1.0, 0.6, 0.5),
                df(15, "QHHH", 2_000_000, 1100, 1500, 1900),
                df(15, "QHHH", 3_000_000, 1200, 1500, 1800),
                *(df(16, "Qfff", 2_000_000 + step, 0.0, 0.0, 0.0) for step in range(3)),
                bat(4_000_000, 12.0, 1800.0, 78)[:8],  # cut short at the end of the file
            )
        )

    def test_messages_units_instances_and_corrupt_bytes(self):
        log = fl.read_dataflash(self.log(), "00000042.BIN")
        self.assertEqual((log.importer, log.importer_version), ("dataflash", 1))
        east, north = log.signal("east_m"), log.signal("north_m")
        self.assertEqual(
            (east.times_s, east.values, east.source_column),
            ((1.0, 2.0), (0.0, 0.0), "GPS.Lat, Lng"),
        )
        self.assertEqual(north.values, (0.0, mi.east_north(45.0, -30.0, 45.001, -30.0)[1]))
        second = log.signal("east_m_instance_1")
        self.assertEqual(
            (second.source_column, second.values),
            ("GPS[1].Lat, Lng", (0.0, mi.east_north(45.0, -30.0, 45.0, -29.999)[0])),
        )
        self.assertEqual(log.signal("altitude_m").values, (102.5, 102.5))
        expected = {
            "battery_voltage_v": ((12.5, 12.25), "V", "measured"),
            "battery_current_a": ((1.5, 1.75), "A", "measured"),
            "battery_remaining_pct": ((80, 79), "%", "estimated"),
            "roll_deg": ((12.34, 13.0), "deg", "estimated"),
            "pitch_deg": ((-4.8, -3.9), "deg", "estimated"),
            "yaw_deg": ((89.5, 90.5), "deg", "estimated"),
            "roll_setpoint_deg": ((15.0, 16.0), "deg", "commanded"),
            "yaw_setpoint_deg": ((90.0, 91.0), "deg", "commanded"),
            "airspeed_m_s": ((14.5, 15.5), "m/s", "measured"),
            "throttle_out_pct": ((55, 60), "%", "commanded"),
            "output_1_us": ((1100, 1200), "µs", "commanded"),
            "output_3_us": ((1900, 1800), "µs", "commanded"),
        }
        for name, (values, unit, kind) in expected.items():
            with self.subTest(name):
                signal = log.signal(name)
                self.assertEqual((signal.unit, signal.kind), (unit, kind))
                for value, wanted in zip(signal.values, values, strict=True):
                    self.assertAlmostEqual(value, wanted, places=5)
        self.assertEqual(log.signal("airspeed_m_s").times_s, (1.0, 3.0))
        self.assertIn("not a finite number (1)", log.signal("airspeed_m_s").note)
        self.assertEqual(log.signal("output_1_us").source_column, "RCOU.C1")
        meta = dict(log.metadata)
        start = datetime(1980, 1, 6, tzinfo=timezone.utc) + timedelta(
            weeks=2370, days=4, seconds=-18 - 1
        )
        self.assertEqual(
            {
                key: meta[key]
                for key in (
                    "log_start_us",
                    "firmware",
                    "vehicle_type",
                    "start_time_utc",
                    "other_messages",
                    "log_messages",
                    "parameters",
                    "units",
                    "corrupt_bytes",
                    "corrupt_regions",
                    "truncated_bytes",
                )
            },
            {
                "log_start_us": "1000000",
                "firmware": "ArduCopter V4.5.7 (2a3dc4b7)",
                "vehicle_type": "ArduCopter",
                "start_time_utc": start.isoformat(),
                "other_messages": ("IMU (3 messages)", "PARM (2 messages)"),
                "log_messages": ("0.000 s: ArduCopter V4.5.7 (2a3dc4b7)",),
                "parameters": "2",
                "units": "FMTU, UNIT and MULT messages in the log",
                "corrupt_bytes": "20",
                "corrupt_regions": "2",
                "truncated_bytes": "8",
            },
        )
        self.assertEqual(dataset_from_json(log.to_json()), log)

    def test_a_log_that_a_simulator_wrote_says_so(self):
        flight = (
            dataflash(*FORMATS) + bat(2_000_000, 12.5, 1.5, 80) + bat(3_000_000, 12.25, 1.75, 79)
        )
        # An aircraft's log defines the message too, but holds none.
        self.assertIsNone(fl.read_dataflash(flight, "00000001.BIN").simulator)
        state = df(18, "QccCfLLffff", 3_000_000, 0, 0, 0, 584.0, 450000000, -300000000, 1, 0, 0, 0)
        log = fl.read_dataflash(flight + state, "00000001.BIN")
        self.assertEqual(log.simulator, "ArduPilot's simulator (SIM messages in the log)")
        self.assertEqual(dataset_from_json(log.to_json()), log)

    def test_units_the_log_contradicts_and_logs_without_units(self):
        raw = b"".join(
            (
                dataflash(129, 131, 11, 13, 14),
                df(129, "QbZ", 1, ord("v"), b"V"),
                df(131, "QBNN", 1, 13, b"s#v-", b"F---"),
                *(
                    df(13, "QBff", t, 0, 15.0, 0.0)
                    + df(14, "Qffff", t, 0, 0, 0.5, 0)
                    + bat(t, 12.0, 2.0, 50)
                    for t in (10, 20)
                ),
            )
        )
        log = fl.read_dataflash(raw, "units.bin")
        self.assertEqual(
            dict(log.metadata)["skipped_signals"],
            (
                "airspeed_m_s (ARSP.Airspeed): the log gives its unit as 'V', not m/s",
                "throttle_out_pct (CTUN.ThO): the log does not say whether it is from ArduPlane or ArduCopter, which log "
                "throttle on different scales",
            ),
        )
        self.assertEqual(
            log.signal("battery_current_a").values, (2.0, 2.0)
        )  # no FMTU for BAT: Studio's table
        plain = fl.read_dataflash(
            dataflash(11) + bat(10, 12.0, 2.0, 50) + bat(20, 11.5, 2.0, 49), "plain.bin"
        )
        self.assertEqual(
            dict(plain.metadata)["units"], "Studio's table: the log has no FMTU messages"
        )
        self.assertEqual(plain.signal("battery_voltage_v").times_s, (0.0, 1e-05))

    def test_consumed_charge_and_energy_are_estimates_in_canonical_units(self):
        plain = fl.read_dataflash(
            dataflash(11) + bat(10, 12.0, 2.0, 50) + bat(20, 11.5, 2.0, 49), "plain.bin"
        )
        charge, energy = plain.signal("battery_consumed_ah"), plain.signal("battery_energy_wh")
        self.assertEqual(
            (charge.unit, charge.kind, charge.source_column), ("A·h", "estimated", "BAT.CurrTot")
        )
        self.assertAlmostEqual(charge.values[0], 0.1)  # CurrTot 100 mAh
        self.assertEqual(
            (energy.unit, energy.kind, energy.values), ("W·h", "estimated", (f32(1.2),) * 2)
        )
        self.assertIn("estimate", charge.note)
        self.assertIn("estimate", energy.note)
        # With FMTU the log's own unit labels apply: Ah (mult 1) and Wh here.
        raw = b"".join(
            (
                dataflash(129, 131, 11),
                df(129, "QbZ", 1, ord("A"), b"Ah"),
                df(129, "QbZ", 1, ord("W"), b"Wh"),
                df(131, "QBNN", 1, 11, b"s#---AW---", b"----------"),
                bat(10, 12.0, 2.0, 50),
                bat(20, 11.5, 2.0, 49),
            )
        )
        labelled = fl.read_dataflash(raw, "units.bin")
        self.assertAlmostEqual(
            labelled.signal("battery_consumed_ah").values[0], 100.0
        )  # taken as Ah, as the log says
        self.assertEqual(labelled.signal("battery_energy_wh").values[0], f32(1.2))

    def test_every_format_character_and_its_scaling(self):
        # An FMT message holds at most 16 format characters, so the 20 that ArduPilot uses take two types.
        first, second = "bBhHiIfdnNZcCeEL", "MqQa"
        raw = (
            FMT_FMT
            + df_fmt(40, "ALL1", first, "B1,B2,H1,H2,I1,I2,F,D,N1,N2,Z,C1,C2,E1,E2,L")
            + df_fmt(41, "ALL2", second, "M,Q1,Q2,A")
            + df(
                40,
                first,
                -5,
                250,
                -300,
                60000,
                -70000,
                4_000_000_000,
                1.5,
                2.25,
                b"ABCD",
                b"sixteen chars ok",
                b"a longer string",
                -1234,
                1234,
                -123456,
                123456,
                -473977418,
            )
            + df(41, second, 3, -(2**40), 2**60, tuple(range(-16, 16)))
        )
        self.assertEqual(
            fl.dataflash_records(raw, "all.bin", "ALL1"),
            [
                {
                    "B1": -5,
                    "B2": 250,
                    "H1": -300,
                    "H2": 60000,
                    "I1": -70000,
                    "I2": 4_000_000_000,
                    "F": 1.5,
                    "D": 2.25,
                    "N1": "ABCD",
                    "N2": "sixteen chars ok",
                    "Z": "a longer string",
                    "C1": -12.34,
                    "C2": 12.34,
                    "E1": -1234.56,
                    "E2": 1234.56,
                    "L": -47.3977418,
                }
            ],
        )
        self.assertEqual(
            fl.dataflash_records(raw, "all.bin", "ALL2"),
            [{"M": 3, "Q1": -(2**40), "Q2": 2**60, "A": tuple(range(-16, 16))}],
        )

    def test_refusals_name_the_byte_offset_and_the_message_type(self):
        def bad_fmt(type_id, length, name, chars, columns):
            return FMT_FMT + df(128, "BBnNZ", type_id, length, name, chars, columns)

        where = f"x.bin, byte {len(FMT_FMT)}: FMT message (type 128) for type"
        early = dataflash(11) + bat(2_000_000, 12, 1, 50)
        cases = (
            (
                b"not a log",
                "x.bin, byte 0: an ArduPilot DataFlash log starts with a message header, 0xA3 0x95; this "
                "file starts with 6e 6f.",
            ),
            (
                bad_fmt(20, 12, b"BAD", b"Qx", b"TimeUS,X"),
                f"{where} 20 ('BAD') uses the format character 'x', which DataFlash does not define.",
            ),
            (
                bad_fmt(20, 99, b"BAD", b"Q", b"TimeUS"),
                f"{where} 20 ('BAD') gives the length 99, but its format characters need 11 bytes.",
            ),
            (
                bad_fmt(20, 11, b"BAD", b"Q", b"TimeUS,Extra"),
                f"{where} 20 ('BAD') names 2 columns for 1 format characters.",
            ),
            (
                bad_fmt(128, 89, b"FMX", b"BBnNZ", b"Type,Length,Name,Format,Columns"),
                f"{where} 128 ('FMX') redefines the FMT message itself.",
            ),
            (
                early + bat(1_000_000, 12, 1, 50),
                f"x.bin, byte {len(early)}: BAT message (type 11) has the time 1000000 µs, before the previous BAT "
                "message's 2000000 µs.",
            ),
            (
                dataflash(16) + df(16, "Qfff", 1, 0, 0, 0),
                "x.bin: this ArduPilot DataFlash log gives no signal Studio "
                "reads. Studio reads GPS, BAT, ATT, ARSP, ESC, CTUN, RCOU, RCIN",
            ),
        )
        for raw, expected in cases:
            with self.subTest(expected), self.assertRaisesRegex(ValueError, re.escape(expected)):
                fl.read_dataflash(raw, "x.bin")
        with (
            patch.object(fl, "MAX_BYTES", 10),
            self.assertRaisesRegex(
                ValueError, "big.bin exceeds the .* MB import limit for flight logs"
            ),
        ):
            fl.read_dataflash(dataflash(11), "big.bin")


class Px4SampleTests(unittest.TestCase):
    """PX4's sample_px4_events.ulg from pyulog's test data (BSD-3-Clause, tests/data/pyulog/LICENSE): a 31 s
    SITL quadrotor flight. Counts and values were checked against pyulog 1.4.0."""

    @classmethod
    def setUpClass(cls):
        cls.raw = SAMPLE.read_bytes()
        cls.log = mi.import_file(SAMPLE)

    def test_the_sample_is_the_published_file_with_its_licence(self):
        self.assertEqual(
            (len(self.raw), hashlib.sha256(self.raw).hexdigest()), (1_563_146, SAMPLE_SHA256)
        )
        self.assertTrue(
            (SAMPLE.parent / "LICENSE")
            .read_text()
            .startswith("Copyright (c) 2016, PX4 Pro Drone Autopilot")
        )
        self.assertEqual(
            (self.log.importer, self.log.source_name, self.log.source_sha256),
            ("ulog", "sample_px4_events.ulg", SAMPLE_SHA256),
        )

    def test_metadata_matches_pyulog(self):
        meta = dict(self.log.metadata)
        self.assertEqual(
            {
                key: meta[key]
                for key in (
                    "ulog_version",
                    "log_start_us",
                    "firmware",
                    "firmware_git",
                    "hardware",
                    "vehicle_type",
                    "start_time_utc",
                    "origin_latitude_deg",
                    "origin_longitude_deg",
                    "origin_time_s",
                    "parameters",
                    "dropouts",
                )
            },
            {
                "ulog_version": "1",
                "log_start_us": "1710773350346000",
                "firmware": "PX4 1.15.0 dev",
                "firmware_git": "cb09dde606861b90e38b1682eebd3fd91be17ab7",
                "hardware": "PX4_SITL",
                "vehicle_type": "quadrotor (MAV_TYPE 2)",
                "start_time_utc": "2024-03-18T14:49:10.346000+00:00",
                "origin_latitude_deg": "47.3977418",
                "origin_longitude_deg": "8.5455939",
                "origin_time_s": "9.18",
                "parameters": "875",
                "dropouts": "0",
            },
        )
        self.assertEqual(self.log.simulator, "PX4's simulator (hardware PX4_SITL)")
        self.assertEqual(len(meta["logged_messages"]), 18)
        self.assertEqual(
            meta["logged_messages"][0], "0.000 s INFO: [px4] Startup script returned successfully"
        )
        topics = meta["other_topics"]
        self.assertEqual(
            sum(not topic.endswith("(0 messages)") for topic in topics), 64
        )  # 69 with data, 5 read
        self.assertIn("sensor_combined (7783 messages)", topics)
        self.assertIn("telemetry_status[3] (31 messages)", topics)
        self.assertEqual(
            meta["skipped_signals"],
            (
                "battery_current_a (battery_status.current_a): fewer than two usable samples; left out: -1, which PX4 "
                "logs for an unknown value (157)",
            ),
        )
        for key in ("truncated_bytes", "unknown_message_types", "appended_data_offsets"):
            self.assertNotIn(key, meta)

    def test_signals_match_pyulog(self):
        counts = {signal.name: len(signal.values) for signal in self.log.signals}
        self.assertEqual(
            {
                name: counts[name]
                for name in (
                    "east_m",
                    "altitude_m",
                    "battery_voltage_v",
                    "roll_deg",
                    "roll_setpoint_deg",
                    "output_1_us",
                    "output_16_us",
                )
            },
            {
                "east_m": 423,
                "altitude_m": 423,
                "battery_voltage_v": 157,
                "roll_deg": 622,
                "roll_setpoint_deg": 624,
                "output_1_us": 313,
                "output_16_us": 313,
            },
        )
        north = self.log.signal("north_m")
        self.assertEqual(
            (north.times_s[0], north.times_s[-1], north.values[0]), (9.18, 31.124, 0.0)
        )
        self.assertIn("no 3D fix (fix type below 3) or no valid position (160)", north.note)
        self.assertEqual(self.log.signal("altitude_m").values[0], 488.005)
        self.assertLess(
            max(map(abs, north.values + self.log.signal("east_m").values)), 1
        )  # it hovered in place
        voltage = self.log.signal("battery_voltage_v")
        self.assertEqual(
            (voltage.times_s[0], voltage.values[0], min(voltage.values)),
            (0.008, f32(16.2), f32(15.747993)),
        )
        remaining = self.log.signal("battery_remaining_pct")
        self.assertEqual(
            (remaining.kind, remaining.values[0], remaining.values[-1]),
            ("estimated", 100.0, f32(0.9006624) * 100),
        )
        self.assertEqual(max(self.log.signal("output_1_us").values), 1549.0)
        self.assertAlmostEqual(
            min(self.log.signal("thrust_setpoint_z_pct").values), f32(-0.55207354) * 100
        )
        attitude = self.log.signal("pitch_deg")
        self.assertEqual(
            (attitude.kind, attitude.times_s[0], attitude.times_s[-1]), ("estimated", 0.088, 31.088)
        )
        self.assertAlmostEqual(attitude.values[0], 0.50204, places=4)  # from pyulog's first q
        self.assertEqual(dataset_from_json(self.log.to_json()), self.log)

    def test_consumed_charge_is_pinned(self):
        charge = self.log.signal("battery_consumed_ah")
        # pyulog 1.4.0: battery_status.discharged_mah is 0.0 in all 157 samples (SITL draws no current).
        self.assertEqual(
            (charge.unit, charge.kind, len(charge.values), set(charge.values)),
            ("A·h", "estimated", 157, {0.0}),
        )
        self.assertIn("estimate", charge.note)

    def test_charge_field_is_scaled_from_mah_and_minus_one_is_unknown(self):
        layout = fmt("battery_status:uint64_t timestamp;float discharged_mah;")
        raw = ulog(
            layout,
            add(0, 0, "battery_status"),
            data(0, "Qf", 5_100_000, 250.0),
            data(0, "Qf", 5_200_000, 1500.0),
            data(0, "Qf", 5_300_000, -1.0),
        )
        charge = fl.read_ulog(raw, "q.ulg").signal("battery_consumed_ah")
        self.assertEqual((charge.times_s, charge.values), ((0.1, 0.2), (0.25, 1.5)))

    def test_any_topic_decodes_with_nested_types(self):
        escs = fl.ulog_records(self.raw, SAMPLE.name, "esc_status")
        self.assertEqual(
            (len(escs), len(escs[0][1])), (126, 102)
        )  # every field pyulog gives, without padding
        self.assertIn("esc[7].esc_rpm", escs[0][1])


class ImportFileTests(unittest.TestCase):
    def test_flight_logs_by_their_first_bytes_with_their_own_size_limit(self):
        dataflash_log = DataFlashTests().log()
        with tempfile.TemporaryDirectory() as work:
            for name, raw, importer in (
                ("flight.dat", SAMPLE.read_bytes(), "ulog"),
                ("00000042.BIN", dataflash_log, "dataflash"),
                ("renamed.txt", dataflash_log, "dataflash"),
            ):
                with self.subTest(name):
                    path = Path(work) / name
                    path.write_bytes(raw)
                    with patch.object(mi, "MAX_BYTES", 100):  # the CSV limit does not apply
                        dataset = mi.import_file(path)
                    self.assertEqual(
                        (dataset.importer, dataset.source_name, dataset.source_sha256),
                        (importer, name, hashlib.sha256(raw).hexdigest()),
                    )
            with (
                patch.object(fl, "MAX_BYTES", 100),
                self.assertRaisesRegex(ValueError, "renamed.txt exceeds the"),
            ):
                mi.import_file(path)


if __name__ == "__main__":
    unittest.main()
