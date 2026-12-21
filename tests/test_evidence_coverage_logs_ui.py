"""Import refusals and experiment UI error paths."""

import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from aerostudio import experiments, flight_logs, model
from tests.test_flight_logs import (
    BATTERY,
    CELL,
    FMT_FMT,
    add,
    battery,
    df_fmt,
    keyed,
    message,
    ulog,
)


class FlightLogEvidenceTests(unittest.TestCase):
    def test_bad_optional_info_and_unknown_message_are_ignored(self):
        raw = ulog(
            keyed("I", "uint32_t ver_sw_release", b"x"),
            message("?", b"unknown extension"),
            CELL,
            BATTERY,
            add(0, 0, "battery_status"),
            battery(0, 5_000_000, 12, 1, 0.9),
            battery(0, 6_000_000, 11, 1, 0.8),
            message("R", struct.pack("<H", 0)),
        )
        result = flight_logs.read_ulog(raw, "flight.ulg")
        self.assertTrue(any(sig.values == (12, 11) for sig in result.signals))
        self.assertTrue(any("?" in str(value) for _, value in result.metadata))

    def test_invalid_data_message_and_nameless_format_are_refused(self):
        with self.assertRaisesRegex(ValueError, "needs at least 2"):
            flight_logs.read_ulog(ulog(message("D", b"x")), "bad.ulg")
        with self.assertRaisesRegex(ValueError, "has no name"):
            flight_logs.read_dataflash(FMT_FMT + df_fmt(133, "", "Q", "TimeUS"), "bad.bin")

    def test_append_boundary_at_complete_message(self):
        from tests.test_flight_logs import flags

        def build(offset):
            return ulog(
                flags(1, (offset, 0, 0)),
                CELL,
                BATTERY,
                add(0, 0, "battery_status"),
                battery(0, 5_000_000, 12, 1, 0.9),
            )

        raw = build(len(build(0))) + battery(0, 6_000_000, 11, 1, 0.8)
        ds = flight_logs.read_ulog(raw, "append.ulg")
        self.assertEqual(ds.signal("battery_voltage_v").values, (12, 11))


class ExperimentEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_no_current_run_and_cancelled_dialogs(self):
        panel = experiments.Experiments()
        self.addCleanup(panel.deleteLater)
        panel.bind(model.default_project())
        with patch.object(panel, "inspect_run") as inspect:
            panel.inspect_chart(0.5)
            inspect.assert_not_called()
        with patch.object(experiments.QFileDialog, "getSaveFileName") as dialog:
            panel.save_snapshot()
            dialog.assert_not_called()
            dialog.return_value = ("", "")
            panel.export_csv()
        with patch.object(experiments.QFileDialog, "getOpenFileName", return_value=("", "")):
            panel.load_baseline()
        self.assertIsNone(panel.baseline)
        self.assertIsNone(panel.last)

    def test_baseline_load_captures_current_run_and_save_errors_warn(self):
        panel = experiments.Experiments()
        self.addCleanup(panel.deleteLater)
        project = model.default_project()
        panel.bind(project)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "baseline.json"
            model.save_project(project, path)
            with patch.object(
                experiments.QFileDialog, "getOpenFileName", return_value=(str(path), "")
            ):
                panel.load_baseline()
            self.assertEqual(panel.last.fingerprint, panel.baseline.fingerprint)
            missing = str(Path(folder) / "missing" / "file.csv")
            with (
                patch.object(
                    experiments.QFileDialog, "getOpenFileName", return_value=(missing, "")
                ),
                patch.object(experiments, "warn") as warn,
            ):
                saved = panel.baseline
                panel.load_baseline()
                self.assertIs(panel.baseline, saved)
                self.assertEqual(warn.call_args.args[1], "Baseline load failed")
            with (
                patch.object(
                    experiments.QFileDialog, "getSaveFileName", return_value=(missing, "")
                ),
                patch.object(experiments, "warn") as warn,
            ):
                panel.save_snapshot()
                self.assertEqual(warn.call_args.args[1], "Snapshot save failed")
                panel.export_csv()
                self.assertEqual(warn.call_args.args[1], "Export failed")
