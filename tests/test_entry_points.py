"""Requests across desktop, command line, tutor and JSON-RPC boundaries."""

import io
import json
import logging
import runpy
import sys
import tempfile
import unittest
import warnings
from pathlib import Path
from unittest.mock import MagicMock, patch

from aerostudio import crashes, lab_api, lab_mcp, tutor
from tests.test_interchange_commands import command


class EntryPointTests(unittest.TestCase):
    def test_application_loads_the_requested_file_and_returns_event_loop_status(self):
        with (
            patch("PySide6.QtWidgets.QApplication") as qt,
            patch("aerostudio.window.Studio") as studio,
            patch("aerostudio.theme.apply_theme"),
            patch("aerostudio.wheel_guard.install_wheel_guard"),
            patch.object(crashes, "install_crash_handler"),
            patch.object(crashes, "install_log_handler"),
        ):
            app = qt.return_value
            app.primaryScreen.return_value.availableGeometry.return_value.width.return_value = 1024
            app.primaryScreen.return_value.availableGeometry.return_value.height.return_value = 768
            app.exec.return_value = 13
            self.assertEqual(command("__main__", "sample.json")[0], 13)
            studio.return_value.open_project.assert_called_once_with(Path("sample.json"))
            studio.return_value.resize.assert_called_once_with(1000, 723)
            studio.return_value.show.assert_called_once()

    def test_lab_rejects_bad_requests_and_reads_utf8_stdin(self):
        with self.assertRaisesRegex(ValueError, "finite"):
            lab_api.parse_json(b'{"limit":1e999}')
        for operation, arguments, message in (
            ("bad", {}, "Unknown"),
            ("compare", {"candidate": {}}, "requires"),
        ):
            with self.assertRaisesRegex(ValueError, message):
                lab_api.invoke(operation, arguments)
        for failure, reason in ((RecursionError, "nesting"), (OverflowError, "range")):
            with patch.object(lab_api.model, "project_from_data", side_effect=failure):
                with self.assertRaisesRegex(ValueError, reason):
                    lab_api.invoke("run", {"project": {}})
        with patch.object(sys, "stdin", io.TextIOWrapper(io.BytesIO(b"{}"))):
            code, out, _ = command("lab_api", "run")
            self.assertEqual(code, 2)
            self.assertIn("requires", json.loads(out)["error"])

    def test_mcp_enforces_handshake_and_notifies_only_for_requests(self):
        session = lab_mcp.Session()

        def request(method="tools/list", params=None, identifier=1):
            return session.handle(
                {
                    "jsonrpc": "2.0",
                    "method": method,
                    "id": identifier,
                    "params": {} if params is None else params,
                }
            )

        self.assertEqual(session.handle([])["error"]["code"], -32600)
        self.assertEqual(request(identifier=True)["error"]["code"], -32600)
        self.assertEqual(request(params=[])["error"]["code"], -32602)
        self.assertEqual(request("invalid")["error"]["code"], -32601)
        self.assertEqual(request()["error"]["code"], -32002)
        self.assertEqual(request("initialize")["error"]["code"], -32602)
        info = {
            "protocolVersion": "2025-06-18",
            "capabilities": {},
            "clientInfo": {"name": "client", "version": "1"},
        }
        self.assertIn("result", request("initialize", info))
        self.assertEqual(request("initialize", info)["error"]["code"], -32600)
        self.assertIsNone(session.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}))
        self.assertEqual(request(params={"cursor": "extra"})["error"]["code"], -32602)
        self.assertEqual(request()["result"]["tools"], lab_mcp.TOOLS)
        for params in ({"name": "unavailable"}, {"name": "run", "task": {}}):
            self.assertEqual(request("tools/call", params)["error"]["code"], -32602)

    def test_mcp_entrypoint_reads_and_flushes_a_ping(self):
        data = io.BytesIO(b'{"jsonrpc":"2.0","id":9,"method":"ping"}\n')
        output = io.BytesIO()
        with (
            patch.object(sys, "stdin", io.TextIOWrapper(data)),
            patch.object(sys, "stdout") as stdout,
            warnings.catch_warnings(),
        ):
            warnings.filterwarnings(
                "ignore", message=r".*found in sys.modules after import.*", category=RuntimeWarning
            )
            stdout.buffer = output
            runpy.run_module("aerostudio.lab_mcp", run_name="__main__")
            self.assertEqual(
                json.loads(output.getvalue()), {"jsonrpc": "2.0", "id": 9, "result": {}}
            )

    def test_unavailable_or_locked_log_directory(self):
        with patch.object(crashes, "QStandardPaths") as paths:
            paths.writableLocation.return_value = ""
            self.assertIn("No per-user", crashes._write_crash_log("error"))
        with (
            tempfile.TemporaryDirectory() as raw,
            patch.object(crashes, "_log_directory", return_value=Path(raw)),
            patch.object(crashes, "QLockFile") as locks,
        ):
            locks.return_value.tryLock.return_value = False
            self.assertIn("Could not lock", crashes._write_crash_log("error"))
            self.assertFalse((Path(raw) / "crash.log").exists())

    def test_failed_dialog_and_closed_output_do_not_mask_original_exception(self):
        app = MagicMock()
        from PySide6.QtCore import QThread

        app.thread.return_value = QThread.currentThread()
        app.platformName.return_value = "desktop"
        app.closingDown.return_value = False

        class Desktop:
            @staticmethod
            def instance():
                return app

        app.__class__ = Desktop
        closed = io.StringIO()
        closed.close()
        with (
            patch.object(crashes, "QApplication", Desktop),
            patch.object(crashes, "_show_crash_dialog", side_effect=RuntimeError("gone")) as dialog,
            patch.object(crashes, "_write_crash_log", return_value="log"),
            patch.object(sys, "stderr", closed),
            patch.object(sys, "excepthook") as old_hook,
        ):
            crashes.install_crash_handler()
            exc = ValueError("test")
            for _ in range(2):
                sys.excepthook(ValueError, exc, None)
            self.assertEqual(dialog.call_count, 2)
            self.assertEqual(old_hook.call_count, 2)
            handler = crashes._LogHandler()
            record = logging.LogRecord("test", logging.WARNING, __file__, 1, "message", (), None)
            with patch.object(handler, "handleError") as report:
                handler.emit(record)
                report.assert_called_once_with(record)

    def test_tutor_validates_provider_and_fails_cleanly_on_timeout(self):
        self.assertEqual(tutor._units(["|single|"]), [tutor._Unit(0, 1)])
        with self.assertRaisesRegex(tutor.TutorError, "provider"):
            tutor._target(tutor.Provider("test", "unavailable"))
        with self.assertRaisesRegex(TypeError, "not text"):
            tutor._read_reply({"choices": [{"message": {"content": [1]}}]}, "openai")
        with patch("urllib.request.build_opener") as factory:
            factory.return_value.open.side_effect = TimeoutError
            with self.assertRaisesRegex(tutor.TutorError, "within"):
                tutor._post("http://localhost", {}, b"{}", True)

    def test_tutor_cli_rejects_building_from_installed_wheel(self):
        with (
            patch.object(tutor.resources, "checkout", return_value=False),
            patch.object(sys, "argv", ["tutor", "--build-manifest"]),
            io.BytesIO() as raw,
        ):
            with (
                io.TextIOWrapper(raw, encoding="utf-8") as err,
                patch.object(sys, "stderr", err),
                patch.object(sys, "stdout", io.StringIO()),
                warnings.catch_warnings(),
            ):
                warnings.filterwarnings(
                    "ignore",
                    message=r".*found in sys.modules after import.*",
                    category=RuntimeWarning,
                )
                with self.assertRaises(SystemExit) as result:
                    runpy.run_module("aerostudio.tutor", run_name="__main__")
                self.assertEqual(result.exception.code, 2)
                err.flush()
                self.assertIn(b"source checkout", raw.getvalue())
