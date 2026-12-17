"""Readers for PX4 ULog and ArduPilot DataFlash flight logs, labelling each signal's provenance (roadmap 3.2).

read_ulog reads PX4 .ulg logs and read_dataflash reads ArduPilot .bin logs, with the standard
library's struct module only. A curated table per format maps the topics or messages that Studio
understands (GPS, battery, attitude, airspeed, outputs and setpoints) to signals in canonical units,
each labelled measured, estimated or commanded. Every other topic is listed in the metadata, with
the firmware, the vehicle type and the start time where the log has them. GPS fixes are projected
about the first fix, as measured_import.read_gpx projects a GPX track. A log that a simulator wrote
says so in the metadata. ulog_records and dataflash_records decode any one topic or message. Both
readers make one pass over the file and keep every sample. The tables, what is skipped and the size
limit are in docs/measured-data.md.
"""

import hashlib
import re
import struct
from datetime import datetime, timedelta, timezone
from math import asin, atan2, degrees, isfinite, sqrt

from . import measured_import
from .measured_data import UNITS, Dataset, Signal, convert, find_unit

IMPORTER_VERSION = 1
MAX_BYTES = (
    200_000_000  # flight logs run larger than bench files, whose limit is measured_import.MAX_BYTES
)
GPS_LEAP_SECONDS = 18  # GPS time has been ahead of UTC by 18 s since 1 January 2017
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_GPS_EPOCH = datetime(1980, 1, 6, tzinfo=timezone.utc)
_U16, _U64, _HEADER = struct.Struct("<H"), struct.Struct("<Q"), struct.Struct("<HB")
_NOT_FINITE = "not a finite number"
_NO_FIX = "no 3D fix (fix type below 3) or no valid position"
_FIX_NOTE = "GPS fixes with a 3D fix, projected to metres {} of the first fix (see the dataset's projection)."

# PX4 ULog. topic: ((field, signal, unit, kind, scale to the unit, value meaning unknown, note), ...)
ULOG_GPS = "vehicle_gps_position"
_PX4_VALIDATED = (
    "PX4's validated {} airspeed: its airspeed selector checks the sensors against the estimator and "
    "can switch to a synthetic estimate."
)
ULOG_SCALARS = {
    "battery_status": (
        (
            "voltage_v",
            "battery_voltage_v",
            "V",
            "measured",
            1,
            None,
            "Battery voltage, as PX4's battery monitor measured it.",
        ),
        (
            "current_a",
            "battery_current_a",
            "A",
            "measured",
            1,
            -1.0,
            "Battery current, as PX4's battery monitor measured it.",
        ),
        (
            "discharged_mah",
            "battery_consumed_ah",
            "A·h",
            "estimated",
            0.001,
            -1.0,
            "Charge drawn from the battery: PX4's battery monitor integrates the current over time, so it is an estimate "
            "(not a measurement), in mAh x 0.001.",
        ),
        (
            "remaining",
            "battery_remaining_pct",
            "%",
            "estimated",
            100,
            -1.0,
            "PX4's estimate of the remaining capacity, from the voltage and the charge drawn; its fraction x 100.",
        ),
    ),
    "vehicle_attitude_setpoint": (
        (
            "thrust_body[0]",
            "thrust_setpoint_x_pct",
            "%",
            "commanded",
            100,
            None,
            "Normalised thrust setpoint along the body x axis (forward), x 100.",
        ),
        (
            "thrust_body[2]",
            "thrust_setpoint_z_pct",
            "%",
            "commanded",
            100,
            None,
            "Normalised thrust setpoint along the body z axis (down, so upward thrust is negative), x 100.",
        ),
    ),
    "airspeed": (
        (
            "indicated_airspeed_m_s",
            "airspeed_m_s",
            "m/s",
            "measured",
            1,
            None,
            "Indicated airspeed from the differential-pressure sensor.",
        ),
    ),
    "airspeed_validated": (
        (
            "indicated_airspeed_m_s",
            "airspeed_estimate_m_s",
            "m/s",
            "estimated",
            1,
            None,
            _PX4_VALIDATED.format("indicated"),
        ),
        (
            "true_airspeed_m_s",
            "true_airspeed_estimate_m_s",
            "m/s",
            "estimated",
            1,
            None,
            _PX4_VALIDATED.format("true"),
        ),
    ),
}
# topic: (quaternion field, (roll, pitch, yaw signals), kind, note)
ULOG_ATTITUDES = {
    "vehicle_attitude": (
        "q",
        ("roll_deg", "pitch_deg", "yaw_deg"),
        "estimated",
        "PX4's attitude estimate, converted from the estimator's quaternion q to roll, pitch and yaw "
        "(clockwise from north, 0 to 360 deg).",
    ),
    "vehicle_attitude_setpoint": (
        "q_d",
        ("roll_setpoint_deg", "pitch_setpoint_deg", "yaw_setpoint_deg"),
        "commanded",
        "The attitude controller's setpoint, converted from its quaternion q_d to roll, pitch "
        "and yaw (clockwise from north, 0 to 360 deg).",
    ),
}
# topic: (array field, field counting the channels in use, signal, note), each in µs and commanded
ULOG_CHANNELS = {
    "actuator_outputs": (
        "output",
        "noutputs",
        "output_{}_us",
        "Output {} as PX4 sent it: µs for PWM outputs; other output drivers log their own scale.",
    ),
    "input_rc": (
        "values",
        "channel_count",
        "rc_input_{}_us",
        "RC input channel {} from the pilot's transmitter, in µs.",
    ),
}
_GPS_FIELDS = (
    "fix_type",
    "latitude_deg",
    "longitude_deg",
    "altitude_msl_m",
    "lat",
    "lon",
    "alt",
    "vel_m_s",
    "cog_rad",
    "time_utc_usec",
)
_ULOG_TYPES = {
    "int8_t": "b",
    "uint8_t": "B",
    "int16_t": "h",
    "uint16_t": "H",
    "int32_t": "i",
    "uint32_t": "I",
    "int64_t": "q",
    "uint64_t": "Q",
    "float": "f",
    "double": "d",
    "bool": "?",
    "char": "c",
}
_ULOG_SIZES = {code: struct.calcsize("<" + code) for code in _ULOG_TYPES.values()}
_ULOG_NAMES = {
    "B": "flag bits",
    "F": "format",
    "I": "information",
    "M": "multiple information",
    "P": "parameter",
    "Q": "default parameter",
    "A": "subscription",
    "R": "unsubscription",
    "D": "data",
    "L": "logged string",
    "C": "tagged logged string",
    "S": "synchronisation",
    "O": "dropout",
}
_ULOG_SHORTEST = {
    "B": 40,
    "I": 2,
    "P": 2,
    "M": 3,
    "Q": 3,
    "A": 4,
    "R": 2,
    "D": 2,
    "L": 9,
    "C": 11,
    "O": 2,
}
_ULOG_STRUCT_LIMIT = 65535  # a ULog message holds at most 65535 bytes
_IDENT = re.compile(r"[A-Za-z_]\w*")
_ULOG_FIELD = re.compile(r"([A-Za-z_]\w*)(?:\[(\d{1,5})\])?")
_LOG_LEVELS = ("EMERG", "ALERT", "CRIT", "ERR", "WARNING", "NOTICE", "INFO", "DEBUG")
_MAV_TYPES = {
    1: "fixed wing",
    2: "quadrotor",
    3: "coaxial helicopter",
    4: "helicopter",
    10: "ground rover",
    11: "surface boat",
    12: "submarine",
    13: "hexarotor",
    14: "octorotor",
    15: "tricopter",
    19: "VTOL tailsitter (duorotor)",
    20: "VTOL tailsitter (quadrotor)",
    21: "VTOL tiltrotor",
    22: "VTOL (fixed wing with lift rotors)",
    23: "VTOL tailsitter",
}

# ArduPilot DataFlash. message: ((field, signal, unit, kind, note), ...)
DATAFLASH_SCALARS = {
    "BAT": (
        (
            "Volt",
            "battery_voltage_v",
            "V",
            "measured",
            "Battery voltage, as ArduPilot's battery monitor measured it.",
        ),
        (
            "Curr",
            "battery_current_a",
            "A",
            "measured",
            "Battery current, as ArduPilot's battery monitor measured it.",
        ),
        (
            "CurrTot",
            "battery_consumed_ah",
            "A·h",
            "estimated",
            "Charge drawn from the battery: ArduPilot's battery monitor integrates the current over time, so it is an "
            "estimate (not a measurement). Logged in mAh.",
        ),
        (
            "EnrgTot",
            "battery_energy_wh",
            "W·h",
            "estimated",
            "Energy drawn from the battery: ArduPilot's battery monitor integrates voltage x current over time, so it is "
            "an estimate (not a measurement). Logged in Wh.",
        ),
        (
            "RemPct",
            "battery_remaining_pct",
            "%",
            "estimated",
            "ArduPilot's estimate of the remaining capacity, from the charge drawn and the configured capacity.",
        ),
    ),
    "ATT": (
        ("Roll", "roll_deg", "deg", "estimated", "ArduPilot's attitude estimate (AHRS or EKF)."),
        ("Pitch", "pitch_deg", "deg", "estimated", "ArduPilot's attitude estimate (AHRS or EKF)."),
        (
            "Yaw",
            "yaw_deg",
            "deg",
            "estimated",
            "ArduPilot's attitude estimate (AHRS or EKF), clockwise from north.",
        ),
        (
            "DesRoll",
            "roll_setpoint_deg",
            "deg",
            "commanded",
            "The attitude controller's desired roll.",
        ),
        (
            "DesPitch",
            "pitch_setpoint_deg",
            "deg",
            "commanded",
            "The attitude controller's desired pitch.",
        ),
        (
            "DesYaw",
            "yaw_setpoint_deg",
            "deg",
            "commanded",
            "The attitude controller's desired yaw.",
        ),
    ),
    "ARSP": (
        (
            "Airspeed",
            "airspeed_m_s",
            "m/s",
            "measured",
            "Airspeed from the differential-pressure sensor.",
        ),
    ),
    "ESC": (
        (
            "RPM",
            "motor_speed_rpm",
            "rpm",
            "measured",
            "Motor speed, as the speed controller reported it.",
        ),
    ),
    "CTUN": (
        (
            "As",
            "airspeed_estimate_m_s",
            "m/s",
            "estimated",
            "The airspeed ArduPlane's controllers used: the sensor's when it is healthy and in use, otherwise a "
            "synthetic estimate.",
        ),
        (
            "ThO",
            "throttle_out_pct",
            "%",
            "commanded",
            "Throttle output: ArduPlane logs it from -100 to 100 %, ArduCopter from 0 to 1, which Studio scales to %.",
        ),
    ),
}
# message: (signal, note) for its columns C1, C2..., each in µs and commanded
DATAFLASH_CHANNELS = {
    "RCOU": ("output_{}_us", "Servo output {} as ArduPilot sent it, in µs."),
    "RCIN": ("rc_input_{}_us", "RC input channel {} from the pilot's transmitter, in µs."),
}
_DF_STRUCT = {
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
_DF_DIVISORS = {
    "c": 100,
    "C": 100,
    "e": 100,
    "E": 100,
    "L": 10_000_000,
}  # value x 100, latitude x 10^7
_DF_TABLES = ("FMT", "FMTU", "UNIT", "MULT", "MSG")
_DF_SECOND = {
    "GPS2": "GPS",
    "BAT2": "BAT",
    "ASP2": "ARSP",
}  # older logs give a second instance its own message
_DF_SOURCES = ("GPS", *DATAFLASH_SCALARS, *DATAFLASH_CHANNELS)
_DF_INSTANCE_FIELDS = ("I", "Inst", "Instance")
_DF_LOGGED = {
    "CurrTot": "mAh",
    "EnrgTot": "Wh",
}  # the unit ArduPilot logs, when the log has no FMTU
# Columns Studio reads as numbers, whole numbers or text, beside the curated signals; a FMT message must agree.
_DF_GPS_COLUMNS = ("Status", "GMS", "GWk", "Lat", "Lng", "Alt", "Spd", "GCrs")
_DF_WHOLE = {"FMTU": ("FmtType",), "UNIT": ("Id",), "MULT": ("Id",)}
_DF_WORDS = {"FMTU": ("UnitIds", "MultIds"), "UNIT": ("Label",), "MSG": ("Message",)}
_AP_UNIT_ALIASES = {
    "deglatitude": "deg",
    "deglongitude": "deg",
    "degheading": "deg",
    "degC": "°C",
    "Watt": "W",
    "A.h": "Ah",
    "W.h": "Wh",
}
_AP_FIRMWARE = re.compile(
    r"(ArduPlane|ArduCopter|ArduRover|APMrover2|ArduSub|AntennaTracker|Blimp)\b"
)
_THROTTLE_SCALE = {"ArduCopter": 100, "ArduPlane": 1}


def _wanted(topic):
    names = [re.escape(entry[0]) for entry in ULOG_SCALARS.get(topic, ())]
    if topic in ULOG_ATTITUDES:
        names.append(re.escape(ULOG_ATTITUDES[topic][0]) + r"\[[0-3]\]")
    if topic in ULOG_CHANNELS:
        names += [
            re.escape(ULOG_CHANNELS[topic][0]) + r"\[\d+\]",
            re.escape(ULOG_CHANNELS[topic][1]),
        ]
    if topic == ULOG_GPS:
        names += _GPS_FIELDS
    return re.compile("|".join(names))


_ULOG_WANTED = {
    topic: _wanted(topic) for topic in (ULOG_GPS, *ULOG_SCALARS, *ULOG_ATTITUDES, *ULOG_CHANNELS)
}


def _checked(raw, name):
    name = measured_import._file_name(name)
    if len(raw) > MAX_BYTES:
        raise ValueError(
            f"{name} exceeds the {MAX_BYTES // 1_000_000} MB import limit for flight logs."
        )
    return name


def _text(data):
    return data.split(b"\0", 1)[0].decode("utf-8", "replace").strip()


def _named(name, instance):
    """The signal name for an instance: instance 0 keeps the table's name, instance n adds _instance_n."""
    return f"{name}_instance_{instance}" if instance else name


def _stream(topic, instance):
    return f"{topic}[{instance}]" if instance else topic


def _after(base, **offset):
    try:
        return base + timedelta(**offset)
    except OverflowError:
        return None


def _euler(w, x, y, z):
    """Roll, pitch and yaw (clockwise from north, 0 to 360) in degrees of a body-to-NED quaternion, or None."""
    norm = sqrt(w * w + x * x + y * y + z * z)
    if not isfinite(norm) or abs(norm - 1) > 0.01:
        return None
    w, x, y, z = w / norm, x / norm, y / norm, z / norm
    return (
        degrees(atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))),
        degrees(asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))),
        degrees(atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))) % 360,
    )


def _px4_version(release):
    """'1.15.0 dev' from PX4's ver_sw_release, 0xAABBCCTT with TT the release type."""
    if not isinstance(release, int) or not release:
        return None
    kind = release & 255
    suffix = (
        ""
        if kind == 255
        else " rc"
        if kind >= 192
        else " beta"
        if kind >= 128
        else " alpha"
        if kind >= 64
        else " dev"
    )
    return f"{release >> 24}.{release >> 16 & 255}.{release >> 8 & 255}{suffix}"


def _px4_simulator(hardware, hitl):
    """What simulated a PX4 log's flight, from its hardware name (ver_hw) and its parameter SYS_HITL, or None.

    PX4's simulator on a computer names its board PX4_SITL. On an autopilot, any SYS_HITL but 0 is a simulation. With -1,
    external HITL, the value is the only sign of it: PX4 keeps it "for log analysis" (PX4 v1.15.4:
    src/modules/logger/logger.cpp:2052, src/lib/systemlib/system_params.c:65-84)."""
    if isinstance(hardware, str) and "SITL" in hardware.upper():
        return f"PX4's simulator (hardware {hardware})"
    return f"PX4 in a simulation (SYS_HITL {hitl})" if hitl else None


class _Series:
    """The samples of one signal while a log is read, with the samples left out and why."""

    def __init__(self, name, unit, kind, column, note):
        self.name, self.unit, self.kind, self.column, self.note = name, unit, kind, column, note
        self.times, self.values, self.left_out = [], [], {}
        self.channel = self.source = None
        self.throttle = False
        self.logged = None

    def add(self, time, value, reason=None):
        if reason is None and (value is None or not isfinite(value)):
            reason = _NOT_FINITE
        if reason:
            self.left_out[reason] = self.left_out.get(reason, 0) + 1
        else:
            self.times.append(time)
            self.values.append(value)


class _Gps:
    """GPS fixes by receiver instance, projected about the first 3D fix of the lowest instance that has one."""

    def __init__(self):
        self.fields = (None,) * 5  # latitude, longitude, altitude, ground speed and course fields
        self.fixes, self.no_fix, self.sources = {}, {}, {}

    def add(self, instance, source, time_s, fix_type, lat, lon, alt, speed, course, utc):
        self.sources.setdefault(instance, source)
        if (
            fix_type is None
            or fix_type < 3
            or lat is None
            or lon is None
            or not isfinite(lat)
            or not isfinite(lon)
            or abs(lat) > 90
            or abs(lon) > 180
        ):
            self.no_fix[instance] = self.no_fix.get(instance, 0) + 1
        else:
            self.fixes.setdefault(instance, []).append((time_s, lat, lon, alt, speed, course, utc))

    def finish(self, metadata):
        """The east, north, altitude, speed and track series; the origin and start time go in the metadata."""
        series = []
        origin = self.fixes[min(self.fixes)][0] if self.fixes else None
        lat_field, lon_field, alt_field, speed_field, course_field = self.fields
        for instance in sorted(set(self.fixes) | set(self.no_fix)):
            source = self.sources[instance]
            made = [
                _Series(_named(signal, instance), unit, "measured", f"{source}.{field}", note)
                if field
                else None
                for signal, unit, field, note in (
                    ("east_m", "m", f"{lat_field}, {lon_field}", _FIX_NOTE.format("east")),
                    ("north_m", "m", lat_field, _FIX_NOTE.format("north")),
                    (
                        "altitude_m",
                        "m",
                        alt_field,
                        "GPS altitude above mean sea level, as the receiver reported it.",
                    ),
                    (
                        "ground_speed_m_s",
                        "m/s",
                        speed_field,
                        "Ground speed, as the GPS receiver reported it.",
                    ),
                    (
                        "track_deg",
                        "deg",
                        course_field,
                        "Course over ground, as the GPS receiver reported it, clockwise from true north.",
                    ),
                )
            ]
            for time_s, lat, lon, alt, speed, course, _ in self.fixes.get(instance, ()):
                east, north = measured_import.east_north(origin[1], origin[2], lat, lon)
                for item, value in zip(made, (east, north, alt, speed, course)):
                    if item:
                        item.add(time_s, value)
            for item in filter(None, made):
                if self.no_fix.get(instance):
                    item.left_out = {_NO_FIX: self.no_fix[instance], **item.left_out}
                series.append(item)
        if origin:
            metadata += [
                ("origin_latitude_deg", repr(origin[1])),
                ("origin_longitude_deg", repr(origin[2])),
                ("origin_time_s", repr(origin[0])),
                ("projection", measured_import.PROJECTION),
            ]
            start = next(
                (_after(fix[6], seconds=-fix[0]) for fix in self.fixes[min(self.fixes)] if fix[6]),
                None,
            )
            if start:
                metadata.append(("start_time_utc", start.isoformat()))
        return series


class _Log:
    """What both readers share: series by signal name, and the dataset they become."""

    def _series(self, name, unit, kind, column, note):
        item = self.series.get(name)
        if item is None:
            item = self.series[name] = _Series(name, unit, kind, column, note)
        return item

    def _dataset(self, importer, what, reads, series, metadata, skipped):
        signals = []
        for item in series:
            left = "; ".join(f"{reason} ({count})" for reason, count in item.left_out.items())
            if len(item.times) < 2:
                skipped.append(
                    f"{item.name} ({item.column}): fewer than two usable samples"
                    + (f"; left out: {left}" if left else "")
                )
                continue
            note = item.note + (f" Samples left out: {left}." if left else "")
            signals.append(
                Signal(
                    item.name,
                    item.unit,
                    item.kind,
                    tuple(item.times),
                    tuple(item.values),
                    item.column,
                    note,
                )
            )
        if skipped:
            metadata.append(("skipped_signals", tuple(skipped)))
        if not signals:
            raise ValueError(
                f"{self.name}: this {what} gives no signal Studio reads. Studio reads {reads}, and needs "
                "at least two usable samples of one of them."
                + (f" Skipped: {'; '.join(skipped)}." if skipped else "")
            )
        return Dataset(
            self.name,
            hashlib.sha256(self.raw).hexdigest(),
            importer,
            IMPORTER_VERSION,
            tuple(signals),
            tuple(metadata),
        )


def _ulog_fields(body):
    """[(type, array size or None, field name)] of a ULog format's field list, or None if it is malformed."""
    fields = []
    for item in body.split(";"):
        parts = item.split()
        if not parts:
            continue
        match = _ULOG_FIELD.fullmatch(parts[0]) if len(parts) == 2 else None
        if not match or not _IDENT.fullmatch(parts[1]):
            return None
        fields.append((match[1], None if match[2] is None else int(match[2]), parts[1]))
    return fields


def _ulog_value(type_text, data):
    match = _ULOG_FIELD.fullmatch(type_text)
    code = _ULOG_TYPES.get(match[1]) if match else None
    if code == "c":
        return _text(data)
    if code and match[2] is None and len(data) == _ULOG_SIZES[code]:
        return struct.unpack("<" + code, data)[0]
    return None


class _Subscription:
    __slots__ = ("topic", "instance", "size", "logged", "reader", "names", "curated")

    def __init__(self, topic, instance, size, logged):
        self.topic, self.instance, self.size, self.logged = topic, instance, size, logged
        self.reader, self.names, self.curated = None, (), False


class _Ulog(_Log):
    """One pass over a PX4 ULog file: definitions, subscriptions and data, decoding the curated topics."""

    def __init__(self, raw, name, wanted=None):
        self.name, self.raw, self.wanted = _checked(raw, name), raw, wanted
        if len(raw) < 16 or not raw.startswith(measured_import.ULOG_MAGIC):
            found = (
                f"has only {len(raw)} bytes"
                if raw.startswith(measured_import.ULOG_MAGIC[: len(raw)])
                else f"starts with {raw[:8].hex(' ')}"
            )
            raise ValueError(
                f"{self.name}, byte 0: a PX4 ULog log starts with a 16-byte header beginning 'ULog' 0x01 "
                f"0x12 0x35; this file {found}."
            )
        self.version, self.start = raw[7], _U64.unpack_from(raw, 8)[0]
        self.formats, self.layouts, self.subscriptions, self.counts, self.last = {}, {}, {}, {}, {}
        self.info, self.parameters, self.series, self.channel_counts = {}, {}, {}, {}
        self.records, self.texts, self.unknown, self.zero_times = [], [], {}, {}
        self.defaults = self.multiple = self.dropouts = self.dropout_ms = self.discarded = (
            self.truncated
        ) = 0
        self.appended = ()
        self.gps = _Gps()

    def _refuse(self, pos, letter, text):
        return ValueError(
            f"{self.name}, byte {pos}: {letter} ({_ULOG_NAMES[letter]}) message {text}"
        )

    def read(self):
        raw, end, pos, boundaries = self.raw, len(self.raw), 16, []
        while end - pos >= 3:
            size, kind = _HEADER.unpack_from(raw, pos)
            stop = pos + 3 + size
            if boundaries and stop > boundaries[0]:
                # A message cut short where appended data begins: discard it and read on at the offset.
                self.discarded += boundaries[0] - pos
                pos = boundaries.pop(0)
                continue
            if stop > end:
                break
            letter = chr(kind)
            if letter == "D":
                self._data(pos, size)
            elif letter in _ULOG_NAMES:
                payload = raw[pos + 3 : stop]
                if len(payload) < _ULOG_SHORTEST.get(letter, 0):
                    raise self._refuse(
                        pos,
                        letter,
                        f"has {len(payload)} bytes; it needs at least {_ULOG_SHORTEST[letter]}.",
                    )
                if letter == "B":
                    boundaries = self._flags(pos, payload, stop, end)
                else:
                    self._message(pos, letter, payload)
            else:
                self.unknown[letter] = (
                    self.unknown.get(letter, 0) + 1
                )  # the spec says to skip unknown messages
            pos = stop
            if boundaries and pos == boundaries[0]:
                boundaries.pop(0)
        self.truncated = end - pos

    def _flags(self, pos, payload, stop, end):
        if pos != 16:
            raise self._refuse(pos, "B", "must come first, straight after the header.")
        incompatible = payload[8:16]
        if incompatible[0] & 0xFE or any(incompatible[1:]):
            raise self._refuse(
                pos,
                "B",
                f"sets incompatible flag bits that Studio does not know ({incompatible.hex()}), "
                "so the log cannot be read safely.",
            )
        if not incompatible[0] & 1:
            return []
        offsets = sorted({offset for offset in struct.unpack_from("<3Q", payload, 16) if offset})
        if offsets and offsets[0] < stop:
            raise self._refuse(
                pos,
                "B",
                f"gives the appended-data offset {offsets[0]}, which is before the data section.",
            )
        self.appended = tuple(offsets)
        return [offset for offset in offsets if offset <= end]

    def _key(self, pos, letter, payload, at):
        length = payload[at]
        key = payload[at + 1 : at + 1 + length].decode("ascii", "replace")
        type_text, _, field = key.partition(" ")
        if len(key) < length or not field or not _ULOG_FIELD.fullmatch(type_text):
            raise self._refuse(
                pos, letter, f"has the key {key!r}, which is not 'type name' within the message."
            )
        return type_text, field, payload[at + 1 + length :]

    def _message(self, pos, letter, payload):
        if letter == "F":
            text = payload.decode("ascii", "replace")
            topic, colon, body = text.partition(":")
            fields = _ulog_fields(body) if colon and _IDENT.fullmatch(topic) else None
            if fields is None:
                raise self._refuse(pos, "F", f"is not 'name:type field;...': {text[:80]!r}.")
            self.formats[topic] = (fields, pos)
            self.layouts.clear()
        elif letter in ("I", "P"):
            type_text, key, value = self._key(pos, letter, payload, 0)
            if letter == "I":
                self.info[key] = _ulog_value(type_text, value)
            else:  # the value at the log's start: those read here, such as SYS_HITL, change at the next start only
                self.parameters.setdefault(key, _ulog_value(type_text, value))
        elif letter in ("M", "Q"):
            self._key(pos, letter, payload, 1)
            if letter == "M":
                self.multiple += 1
            else:
                self.defaults += 1
        elif letter == "A":
            instance, msg_id, topic = (
                payload[0],
                _U16.unpack_from(payload, 1)[0],
                _text(payload[3:]),
            )
            if topic not in self.formats:
                raise self._refuse(
                    pos, "A", f"subscribes to {topic!r}, which no format (F) message defines."
                )
            old = self.subscriptions.get(msg_id)
            if old and (old.topic, old.instance) != (topic, instance):
                raise self._refuse(
                    pos,
                    "A",
                    f"reuses msg_id {msg_id}, which {_stream(old.topic, old.instance)!r} "
                    "still holds.",
                )
            self.subscriptions[msg_id] = self._subscription(topic, instance)
            self.counts.setdefault((topic, instance), 0)
        elif letter == "R":
            self.subscriptions.pop(_U16.unpack_from(payload)[0], None)
        elif letter in ("L", "C"):
            tagged = letter == "C"
            time_us = _U64.unpack_from(payload, 3 if tagged else 1)[0]
            self.texts.append((time_us, payload[0], _text(payload[11 if tagged else 9 :])))
        elif letter == "O":
            self.dropouts += 1
            self.dropout_ms += _U16.unpack_from(payload)[0]

    def _layout(self, topic, stack):
        """(size in bytes, size of the trailing padding, [(flattened field, struct code, offset)]) of a format."""
        if topic in self.layouts:
            return self.layouts[topic]
        fields, where = self.formats[topic]
        size, trailing, flat = 0, 0, []
        for type_name, count, field in fields:
            inner = None
            if type_name in _ULOG_TYPES:
                code = _ULOG_TYPES[type_name]
                step = _ULOG_SIZES[code]
            elif type_name in stack or type_name == topic:
                raise self._refuse(where, "F", f"for {topic!r} nests itself through {type_name!r}.")
            elif type_name in self.formats:
                step, _, inner = self._layout(type_name, stack + (topic,))
            else:
                raise self._refuse(
                    where,
                    "F",
                    f"for {topic!r} uses the type {type_name!r}, which no format message defines.",
                )
            for index in range(1 if count is None else count):
                name = field if count is None else f"{field}[{index}]"
                if inner is not None:
                    flat.extend(
                        (f"{name}.{sub}", sub_code, size + offset)
                        for sub, sub_code, offset in inner
                    )
                elif not field.startswith("_padding"):
                    flat.append((name, code, size))
                size += step
                if size > _ULOG_STRUCT_LIMIT:
                    raise self._refuse(
                        where,
                        "F",
                        f"for {topic!r} needs more than {_ULOG_STRUCT_LIMIT} bytes, more "
                        "than a ULog message holds.",
                    )
            padding = inner is None and field.startswith("_padding")
            trailing = trailing + step * (1 if count is None else count) if padding else 0
        self.layouts[topic] = (size, trailing, flat)
        return self.layouts[topic]

    def _subscription(self, topic, instance):
        size, trailing, flat = self._layout(topic, ())
        # PX4 does not log a top-level format's trailing padding, so a message may be that much shorter.
        sub = _Subscription(topic, instance, size, size - trailing)
        pattern = _ULOG_WANTED.get(topic)
        if pattern or topic == self.wanted:
            fields = sorted(
                (
                    item
                    for item in flat
                    if topic == self.wanted or item[0] == "timestamp" or pattern.fullmatch(item[0])
                ),
                key=lambda item: item[2],
            )
            sub.curated = bool(pattern) and any(item[:2] == ("timestamp", "Q") for item in fields)
            parts, cursor = ["<"], 0
            for _, code, offset in fields:
                parts.append(f"{offset - cursor}x{code}" if offset > cursor else code)
                cursor = offset + _ULOG_SIZES[code]
            sub.reader, sub.names = struct.Struct("".join(parts)), tuple(item[0] for item in fields)
        if topic == ULOG_GPS:
            present = {item[0] for item in flat}
            position = (
                ("latitude_deg", "longitude_deg", "altitude_msl_m")
                if "latitude_deg" in present
                else ("lat", "lon", "alt")
            )
            self.gps.fields = tuple(
                field if field in present else None for field in (*position, "vel_m_s", "cog_rad")
            )
        return sub

    def _data(self, pos, size):
        if size < 2:
            raise self._refuse(pos, "D", f"has {size} bytes; it needs at least 2.")
        msg_id = _U16.unpack_from(self.raw, pos + 3)[0]
        sub = self.subscriptions.get(msg_id)
        if sub is None:
            raise self._refuse(
                pos, "D", f"has msg_id {msg_id}, which no subscription (A) message names."
            )
        if size - 2 not in (sub.logged, sub.size):
            raise self._refuse(
                pos,
                "D",
                f"for {_stream(sub.topic, sub.instance)!r} has {size - 2} bytes of data; its "
                f"format needs {sub.logged}.",
            )
        key = (sub.topic, sub.instance)
        self.counts[key] += 1
        if sub.reader is None:
            return
        record = dict(zip(sub.names, sub.reader.unpack_from(self.raw, pos + 5)))
        if sub.topic == self.wanted:
            self.records.append((sub.instance, record))
        if not sub.curated:
            return
        timestamp = record["timestamp"]
        if timestamp == 0:  # never set by the publisher
            self.zero_times[key] = self.zero_times.get(key, 0) + 1
            return
        last = self.last.get(key, 0)
        if timestamp < last:
            raise self._refuse(
                pos,
                "D",
                f"for {_stream(*key)!r} has the timestamp {timestamp} µs, before the "
                f"previous message's {last} µs.",
            )
        self.last[key] = timestamp
        self._consume(sub.topic, sub.instance, (timestamp - self.start) / 1e6, record)

    def _consume(self, topic, instance, time_s, record):
        stream = _stream(topic, instance)
        for field, signal, unit, kind, scale, unknown, note in ULOG_SCALARS.get(topic, ()):
            if field in record:
                value = record[field]
                reason = (
                    f"{unknown:g}, which PX4 logs for an unknown value"
                    if value == unknown
                    else None
                )
                self._series(_named(signal, instance), unit, kind, f"{stream}.{field}", note).add(
                    time_s, value * scale, reason
                )
        if topic in ULOG_ATTITUDES:
            prefix, signals, kind, note = ULOG_ATTITUDES[topic]
            quaternion = tuple(record.get(f"{prefix}[{index}]") for index in range(4))
            if None not in quaternion:
                angles = _euler(*quaternion)
                for index, signal in enumerate(signals):
                    self._series(
                        _named(signal, instance), "deg", kind, f"{stream}.{prefix}", note
                    ).add(
                        time_s,
                        angles[index] if angles else None,
                        None if angles else "not a unit quaternion",
                    )
        if topic in ULOG_CHANNELS:
            array, count, signal, note = ULOG_CHANNELS[topic]
            self.channel_counts[(topic, instance)] = max(
                self.channel_counts.get((topic, instance), 0), record.get(count, 0)
            )
            index = 0
            while f"{array}[{index}]" in record:
                item = self._series(
                    _named(signal.format(index + 1), instance),
                    "µs",
                    "commanded",
                    f"{stream}.{array}[{index}]",
                    note.format(index + 1),
                )
                item.channel = ((topic, instance), index)
                item.add(time_s, record[f"{array}[{index}]"])
                index += 1
        if topic == ULOG_GPS and ("latitude_deg" in record or "lat" in record):
            if "latitude_deg" in record:
                lat, lon, alt = (
                    record["latitude_deg"],
                    record.get("longitude_deg"),
                    record.get("altitude_msl_m"),
                )
            else:
                lat, lon = (
                    record["lat"] / 10_000_000,
                    record["lon"] / 10_000_000 if "lon" in record else None,
                )
                alt = record["alt"] / 1000 if "alt" in record else None
            course, utc = record.get("cog_rad"), record.get("time_utc_usec")
            self.gps.add(
                instance,
                stream,
                time_s,
                record.get("fix_type"),
                lat,
                lon,
                alt,
                record.get("vel_m_s"),
                degrees(course) % 360 if course is not None and isfinite(course) else course,
                _after(_UNIX_EPOCH, microseconds=utc) if utc else None,
            )

    def dataset(self):
        self.read()
        metadata = [("ulog_version", str(self.version)), ("log_start_us", str(self.start))]
        firmware = " ".join(
            filter(None, (self.info.get("sys_name"), _px4_version(self.info.get("ver_sw_release"))))
        )
        for key, value in (
            ("firmware", firmware),
            ("firmware_git", self.info.get("ver_sw")),
            ("hardware", self.info.get("ver_hw")),
        ):
            if isinstance(value, str) and value:
                metadata.append((key, value))
        simulator = _px4_simulator(self.info.get("ver_hw"), self.parameters.get("SYS_HITL"))
        if simulator:
            metadata.append(("simulator", simulator))
        mav_type = self.parameters.get("MAV_TYPE")
        if isinstance(mav_type, int):
            metadata.append(
                ("vehicle_type", f"{_MAV_TYPES.get(mav_type, 'other')} (MAV_TYPE {mav_type})")
            )
        series = self.gps.finish(metadata)
        series += [
            item
            for item in self.series.values()
            if item.channel is None or item.channel[1] < self.channel_counts[item.channel[0]]
        ]
        metadata.append(
            (
                "other_topics",
                tuple(
                    f"{_stream(*key)} ({count} message{'' if count == 1 else 's'})"
                    for key, count in sorted(self.counts.items())
                    if key[0] not in _ULOG_WANTED
                ),
            )
        )
        metadata.append(
            (
                "logged_messages",
                tuple(
                    f"{(time_us - self.start) / 1e6:.3f} s "
                    f"{_LOG_LEVELS[level - 48] if 48 <= level <= 55 else _LOG_LEVELS[level] if level < 8 else level}: {text}"
                    for time_us, level, text in self.texts
                ),
            )
        )
        metadata += [
            ("parameters", str(len(self.parameters))),
            ("default_parameters", str(self.defaults)),
            ("dropouts", str(self.dropouts)),
            ("dropout_ms", str(self.dropout_ms)),
        ]
        extras = (
            (
                "unknown_message_types",
                tuple(f"{letter!r} ({count})" for letter, count in self.unknown.items()),
            ),
            ("appended_data_offsets", tuple(map(str, self.appended))),
            ("bytes_discarded_before_appended_data", str(self.discarded) if self.discarded else ""),
            ("truncated_bytes", str(self.truncated) if self.truncated else ""),
            (
                "messages_with_timestamp_0",
                tuple(f"{_stream(*key)} ({count})" for key, count in self.zero_times.items()),
            ),
        )
        metadata += [(key, value) for key, value in extras if value]
        reads = ", ".join((ULOG_GPS, *ULOG_SCALARS, *ULOG_ATTITUDES, *ULOG_CHANNELS))
        return self._dataset("ulog", "PX4 ULog log", reads, series, metadata, [])


class _DfFormat:
    """One DataFlash message type, as its FMT message defines it."""

    def __init__(self, type_id, length, name, chars, columns, wanted):
        self.type, self.length, self.name, self.chars, self.columns = (
            type_id,
            length,
            name,
            chars,
            columns,
        )
        self.struct = struct.Struct("<" + "".join(_DF_STRUCT[char] for char in chars))
        self.slots, slot = [], 0
        for char in chars:
            self.slots.append(slot)
            slot += 32 if char == "a" else 1
        self.index = {column: index for index, column in enumerate(columns)}
        time = next(
            (
                column
                for column in ("TimeUS", "TimeMS")
                if column in self.index and chars[self.index[column]] in "QqIi"
            ),
            None,
        )
        self.time = (self.index[time], 1 if time == "TimeUS" else 1000) if time else None
        source = _DF_SECOND.get(name, name)
        self.source = source if source in _DF_SOURCES and self.time else None
        self.fixed_instance = 1 if name in _DF_SECOND else 0
        self.instance = next(
            (
                self.index[column]
                for column in _DF_INSTANCE_FIELDS
                if column in self.index and chars[self.index[column]] in "bBhHiI"
            ),
            None,
        )
        self.entries = [
            (self.index[entry[0]], entry)
            for entry in DATAFLASH_SCALARS.get(source, ())
            if entry[0] in self.index
        ]
        self.channels = [
            (index, int(column[1:]))
            for index, column in enumerate(columns)
            if source in DATAFLASH_CHANNELS and re.fullmatch(r"C\d+", column)
        ]
        self.read = bool(self.source) or name in _DF_TABLES or name == wanted

    def mistyped(self):
        """(column, character, what it must be) for the first column Studio reads whose type does not fit, or None."""
        numbers = [index for index, _ in self.entries] + [index for index, _ in self.channels]
        if self.source == "GPS":
            numbers += [self.index[column] for column in _DF_GPS_COLUMNS if column in self.index]
        checks = (
            [(index, "nNZa", "a number") for index in numbers]
            + [
                (self.index[column], "nNZafdcCeEL", "a whole number")
                for column in _DF_WHOLE.get(self.name, ())
                if column in self.index
            ]
            + [
                (self.index[column], "bBhHiIfdcCeELMqQa", "text")
                for column in _DF_WORDS.get(self.name, ())
                if column in self.index
            ]
        )
        return next(
            (
                (self.columns[index], self.chars[index], what)
                for index, refused, what in checks
                if self.chars[index] in refused
            ),
            None,
        )

    def value(self, values, index):
        """A column's value, scaled as its format character says; text for strings, a tuple for 'a' arrays."""
        char, slot = self.chars[index], self.slots[index]
        if char == "a":
            return values[slot : slot + 32]
        value = values[slot]
        if char in "nNZ":
            return _text(value)
        return value / _DF_DIVISORS[char] if char in _DF_DIVISORS else value

    def field(self, values, column):
        index = self.index.get(column)
        return None if index is None else self.value(values, index)


class _DataFlash(_Log):
    """One pass over an ArduPilot DataFlash log, resynchronising on the message header after corrupt bytes."""

    def __init__(self, raw, name, wanted=None):
        self.name, self.raw, self.wanted = _checked(raw, name), raw, wanted
        if not raw.startswith(measured_import.DATAFLASH_MAGIC):
            raise ValueError(
                f"{self.name}, byte 0: an ArduPilot DataFlash log starts with a message header, 0xA3 0x95; "
                f"this file starts with {raw[:2].hex(' ') or 'nothing'}."
            )
        self.formats = {
            128: _DfFormat(
                128, 89, "FMT", "BBnNZ", ["Type", "Length", "Name", "Format", "Columns"], wanted
            )
        }
        self.fmtu, self.units, self.mults, self.counts, self.last, self.series = (
            {},
            {},
            {},
            {},
            {},
            {},
        )
        self.records, self.texts = [], []
        self.start = self.vehicle = None
        self.corrupt = self.regions = self.truncated = 0
        self.gps = _Gps()

    def read(self):
        raw, end, pos, magic = self.raw, len(self.raw), 0, measured_import.DATAFLASH_MAGIC
        while end - pos >= 3:
            fmt = (
                self.formats.get(raw[pos + 2])
                if raw[pos] == 0xA3 and raw[pos + 1] == 0x95
                else None
            )
            if fmt is None:  # corrupt bytes or an undefined type: skip to the next header
                found = raw.find(magic, pos + 1)
                stop = end if found < 0 else found
                self.corrupt += stop - pos
                self.regions += 1
                pos = stop
                continue
            stop = pos + fmt.length
            if stop > end:
                break
            self.counts[fmt.name] = self.counts.get(fmt.name, 0) + 1
            if fmt.read or (self.start is None and fmt.time):
                self._message(pos, fmt, fmt.struct.unpack_from(raw, pos + 3))
            pos = stop
        self.truncated = end - pos

    def _define(self, pos, fmt, values):
        type_id, length, name, chars, columns = (fmt.value(values, index) for index in range(5))
        columns = columns.split(",") if columns else []
        problem = next(
            (
                f"uses the format character {char!r}, which DataFlash does not define"
                for char in chars
                if char not in _DF_STRUCT
            ),
            None,
        )
        if problem is None:
            size = 3 + struct.calcsize("<" + "".join(_DF_STRUCT[char] for char in chars))
            if not name:
                problem = "has no name"
            elif len(columns) != len(chars):
                problem = f"names {len(columns)} columns for {len(chars)} format characters"
            elif size != length:
                problem = f"gives the length {length}, but its format characters need {size} bytes"
            elif type_id == 128 and (name, chars) != ("FMT", "BBnNZ"):
                problem = "redefines the FMT message itself"
        defined = None if problem else _DfFormat(type_id, length, name, chars, columns, self.wanted)
        if defined and (mistyped := defined.mistyped()):
            problem = "gives the column {!r} the format character {!r}, which is not {}".format(
                *mistyped
            )
        if problem:
            raise ValueError(
                f"{self.name}, byte {pos}: FMT message (type 128) for type {type_id} ({name!r}) {problem}."
            )
        self.formats[type_id] = defined

    def _message(self, pos, fmt, values):
        time_us = None
        if fmt.time:
            index, scale = fmt.time
            time_us = values[fmt.slots[index]] * scale
            if self.start is None:
                self.start = time_us
        name = fmt.name
        if fmt.type == 128:
            self._define(pos, fmt, values)
        elif name == "FMTU" and fmt.field(values, "FmtType") is not None:
            self.fmtu[fmt.field(values, "FmtType")] = (
                fmt.field(values, "UnitIds") or "",
                fmt.field(values, "MultIds") or "",
            )
        elif name in ("UNIT", "MULT") and fmt.field(values, "Id") is not None:
            ident, value = (
                chr(fmt.field(values, "Id") & 255),
                fmt.field(values, "Label" if name == "UNIT" else "Mult"),
            )
            if name == "UNIT" and isinstance(value, str):
                self.units[ident] = value
            elif name == "MULT" and isinstance(value, float) and isfinite(value):
                self.mults[ident] = value
        elif name == "MSG" and fmt.field(values, "Message") is not None:
            self.texts.append((time_us, fmt.field(values, "Message")))
        if name == self.wanted:
            self.records.append(
                {column: fmt.value(values, index) for index, column in enumerate(fmt.columns)}
            )
        if fmt.source and time_us is not None:
            self._curated(pos, fmt, values, time_us)

    def _curated(self, pos, fmt, values, time_us):
        has_instance = fmt.instance is not None
        instance = values[fmt.slots[fmt.instance]] if has_instance else fmt.fixed_instance
        key = (fmt.source, instance)
        last = self.last.get(key)
        if last is not None and time_us < last:
            raise ValueError(
                f"{self.name}, byte {pos}: {fmt.name} message (type {fmt.type}) has the time {time_us} µs, "
                f"before the previous {_stream(*key)} message's {last} µs."
            )
        self.last[key] = time_us
        time_s = (time_us - self.start) / 1e6
        stream = _stream(fmt.name, instance if has_instance else 0)
        if fmt.source == "GPS":
            self.gps.fields = tuple(
                column if column in fmt.index else None
                for column in ("Lat", "Lng", "Alt", "Spd", "GCrs")
            )
            week = fmt.field(values, "GWk")
            utc = (
                _after(
                    _GPS_EPOCH,
                    weeks=week,
                    milliseconds=fmt.field(values, "GMS") or 0,
                    seconds=-GPS_LEAP_SECONDS,
                )
                if week
                else None
            )
            self.gps.add(
                instance,
                stream,
                time_s,
                fmt.field(values, "Status"),
                fmt.field(values, "Lat"),
                fmt.field(values, "Lng"),
                fmt.field(values, "Alt"),
                fmt.field(values, "Spd"),
                fmt.field(values, "GCrs"),
                utc,
            )
        for index, (field, signal, unit, kind, note) in fmt.entries:
            item = self._series(_named(signal, instance), unit, kind, f"{stream}.{field}", note)
            item.source, item.throttle = (fmt.type, index, fmt.chars[index]), field == "ThO"
            item.logged = _DF_LOGGED.get(field)
            item.add(time_s, fmt.value(values, index))
        for index, number in fmt.channels:
            signal, note = DATAFLASH_CHANNELS[fmt.source]
            item = self._series(
                _named(signal.format(number), instance),
                "µs",
                "commanded",
                f"{stream}.{fmt.columns[index]}",
                note.format(number),
            )
            item.source = (fmt.type, index, fmt.chars[index])
            item.add(time_s, fmt.value(values, index))

    def _conversion(self, item):
        """(multiplier, unit-table key) that bring a series to its canonical unit, or why they cannot."""
        type_id, index, char = item.source
        unit_ids, mult_ids = self.fmtu.get(type_id, ("", ""))
        unit_id = unit_ids[index] if index < len(unit_ids) else "-"
        label = self.units.get(unit_id, "") if unit_id not in "-?" else ""
        multiplier = 1
        # c, C, e, E and L already carry their scaling, which their FMTU multiplier repeats.
        if char not in _DF_DIVISORS and index < len(mult_ids) and mult_ids[index] not in "-?":
            multiplier = self.mults.get(mult_ids[index], 1)
        unit = item.logged or item.unit
        if label and label not in ("UNKNOWN", "instance"):
            unit = find_unit(_AP_UNIT_ALIASES.get(label, label))
            if unit is None or UNITS[unit][0] != item.unit:
                return f"the log gives its unit as {label!r}, not {item.unit}"
        if item.throttle and label != "%":
            if self.vehicle not in _THROTTLE_SCALE:
                return (
                    "the log does not say whether it is from ArduPlane or ArduCopter, which log throttle on "
                    "different scales"
                )
            multiplier *= _THROTTLE_SCALE[self.vehicle]
        return multiplier, unit

    def dataset(self):
        self.read()
        metadata = [("log_start_us", str(self.start))] if self.start is not None else []
        firmware = next((text for _, text in self.texts if _AP_FIRMWARE.match(text)), None)
        if firmware:
            self.vehicle = _AP_FIRMWARE.match(firmware)[1]
            metadata += [("firmware", firmware), ("vehicle_type", self.vehicle)]
        if self.counts.get("SIM"):
            # The state of the simulated aircraft, which only a simulator's build writes (ArduPilot Plane-4.7.3:
            # libraries/AP_AHRS/AP_AHRS.cpp:3521, libraries/SITL/SITL.cpp:1647). Every log defines the message.
            metadata.append(("simulator", "ArduPilot's simulator (SIM messages in the log)"))
        series, skipped = self.gps.finish(metadata), []
        for item in self.series.values():
            conversion = self._conversion(item)
            if isinstance(conversion, str):
                skipped.append(f"{item.name} ({item.column}): {conversion}")
                continue
            multiplier, unit = conversion
            item.values = [convert(value * multiplier, unit) for value in item.values]
            series.append(item)
        sources = {fmt.name for fmt in self.formats.values() if fmt.source}
        metadata.append(
            (
                "other_messages",
                tuple(
                    f"{name} ({count} message{'' if count == 1 else 's'})"
                    for name, count in sorted(self.counts.items())
                    if name not in sources and name not in _DF_TABLES
                ),
            )
        )
        metadata.append(
            (
                "log_messages",
                tuple(
                    f"{(time_us - self.start) / 1e6:.3f} s: {text}" if time_us is not None else text
                    for time_us, text in self.texts
                ),
            )
        )
        metadata += [
            ("parameters", str(self.counts.get("PARM", 0))),
            (
                "units",
                "FMTU, UNIT and MULT messages in the log"
                if self.fmtu
                else "Studio's table: the log has no FMTU messages",
            ),
        ]
        extras = (
            ("corrupt_bytes", self.corrupt),
            ("corrupt_regions", self.regions),
            ("truncated_bytes", self.truncated),
        )
        metadata += [(key, str(value)) for key, value in extras if value]
        reads = ", ".join(_DF_SOURCES)
        return self._dataset(
            "dataflash", "ArduPilot DataFlash log", reads, series, metadata, skipped
        )


def read_ulog(raw: bytes, name: str) -> Dataset:
    """Read a PX4 ULog log (.ulg) as signals in canonical units, each labelled measured, estimated or commanded."""
    return _Ulog(raw, name).dataset()


def read_dataflash(raw: bytes, name: str) -> Dataset:
    """Read an ArduPilot DataFlash log (.bin) as signals in canonical units, each labelled measured, estimated or
    commanded."""
    return _DataFlash(raw, name).dataset()


def ulog_records(raw: bytes, name: str, topic: str) -> list:
    """Every message of one ULog topic in file order, as (multi_id, {flattened field: value}), for topics outside the
    table. Nested fields are named 'outer.inner' and array elements 'field[i]'; padding is left out."""
    reader = _Ulog(raw, name, topic)
    reader.read()
    return reader.records


def dataflash_records(raw: bytes, name: str, message: str) -> list:
    """Every DataFlash message with this FMT name in file order, as {column: value} scaled by its format character."""
    reader = _DataFlash(raw, name, message)
    reader.read()
    return reader.records
