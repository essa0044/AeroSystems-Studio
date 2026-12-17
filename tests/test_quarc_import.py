import hashlib
import math
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from aerostudio import measured_data as md
from aerostudio import measured_import as mi
from aerostudio import quarc_import as qi


def mat4(samples, *, order="<", complex_flag=0):
    """Synthetic single-variable Level 4 file, with one column per sample."""
    name = b"trial\x00"
    header = struct.pack(
        f"{order}5i",
        0 if order == "<" else 1000,
        len(samples[0]),
        len(samples),
        complex_flag,
        len(name),
    )
    return header + name + b"".join(struct.pack(f"{order}{len(row)}d", *row) for row in samples)


class QuarcMat4Tests(unittest.TestCase):
    CHANNELS = (
        qi.Channel(2, "Encoder", "rad", "measured"),
        qi.Channel(4, "Motor", "V", "commanded"),
    )
    SAMPLES = ((0, math.pi / 2, 20, -1), (0.002, math.pi, 21, 0), (0.004, 0, 22, 1))

    def test_explicit_mapping_and_round_trip(self):
        for endian in ("<", ">"):
            with self.subTest(endian=endian), tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "hardware.mat"
                raw = mat4(self.SAMPLES, order=endian)
                path.write_bytes(raw)
                dataset = mi.import_file(path, quarc_channels=self.CHANNELS)
                self.assertEqual(dataset.importer, "quarc-mat4")
                self.assertEqual(dataset.source_name, path.name)
                self.assertEqual(dataset.source_sha256, hashlib.sha256(raw).hexdigest())
                self.assertEqual(dict(dataset.metadata)["unmapped_rows"], ("3",))
                angle, motor = dataset.signals
                self.assertEqual(
                    (angle.unit, angle.kind, angle.source_column),
                    ("deg", "measured", "trial row 2 (rad)"),
                )
                self.assertEqual(angle.times_s, (0.0, 0.002, 0.004))
                self.assertEqual(angle.values, (90.0, 180.0, 0.0))
                self.assertEqual(
                    (motor.unit, motor.kind, motor.values), ("V", "commanded", (-1.0, 0.0, 1.0))
                )
                self.assertEqual(md.dataset_from_json(dataset.to_json()), dataset)
                with self.assertRaisesRegex(ValueError, "explicit channel map"):
                    mi.import_file(path)

    def test_refuses_ambiguous_mappings(self):
        cases = (
            ((), "at least one"),
            ((qi.Channel(1, "time", "s", "measured"),), "rows 2 through 4"),
            ((self.CHANNELS[0],) * 2, "mapped more than once"),
            ((qi.Channel(2, "Encoder", "unknown", "measured"),), "supported unit"),
            ((qi.Channel(2, "Encoder", "rad", "unknown"),), "explicit measured"),
            ((qi.Channel(2, "Encoder", "rad", "estimated"),), "must say how it was derived"),
        )
        for channels, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                qi.read_quarc_mat4(mat4(self.SAMPLES), "test.mat", channels=channels)

    def test_refuses_out_of_scope_or_invalid_files(self):
        raw = mat4(self.SAMPLES)
        cases = (
            (b"", "truncated"),
            (b"MATLAB 5.0 MAT-file".ljust(128, b" "), "MAT v5"),
            (raw[:-1], "complete matrix"),
            (raw + raw, "complete matrix"),
            (mat4(self.SAMPLES, complex_flag=1), "real time-and-signal matrix"),
            (raw.replace(b"trial\x00", b" t\x00al\x00"), "variable name"),
            (mat4(self.SAMPLES[::-1]), "backwards"),
            (mat4(((0, math.inf, 0, 0), self.SAMPLES[1])), "sample 1, row 2"),
            (mat4(((math.nan, 0, 0, 0), self.SAMPLES[1])), "sample 1, time row 1"),
        )
        for record, message in cases:
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                qi.read_quarc_mat4(record, "test.mat", channels=self.CHANNELS)
        with (
            patch.object(mi, "MAX_BYTES", len(raw) - 1),
            self.assertRaisesRegex(ValueError, "import limit"),
        ):
            qi.read_quarc_mat4(raw, "test.mat", channels=self.CHANNELS)
        with self.assertRaisesRegex(ValueError, r"requires a \.mat"):
            mi.import_file("test.csv", quarc_channels=self.CHANNELS)
