"""Report uncaught desktop exceptions in a local log and, when available, Qt."""

import logging
import sys
import threading
import traceback
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QLockFile, QStandardPaths, QSysInfo, Qt, QThread
from PySide6.QtWidgets import QApplication, QMessageBox

from . import __version__

_LOG_LIMIT = 256 * 1024


def _log_directory():
    location = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.GenericDataLocation)
    if not location:
        raise OSError("No per-user data directory is available")
    return Path(location) / "AeroSystems Studio"


def _write_crash_log(details):
    try:
        directory = _log_directory()
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "crash.log"
        timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        header = (
            f"\n{timestamp} | AeroSystems Studio {__version__} | Python {sys.version.split()[0]}"
            f" | OS {QSysInfo.prettyProductName()} ({QSysInfo.currentCpuArchitecture()})\n"
        ).encode("utf-8", errors="backslashreplace")
        record = header + details.encode("utf-8", errors="backslashreplace")
        if len(record) > _LOG_LIMIT:
            header += b"[Start of traceback omitted to fit the log]\n"
            tail = record[-(_LOG_LIMIT - len(header)) :].decode("utf-8", errors="ignore")
            record = header + tail.encode("utf-8")

        lock = QLockFile(str(path.with_suffix(".log.lock")))
        if not lock.tryLock(250):
            raise OSError(f"Could not lock {path} ({lock.error().name})")
        try:
            if path.exists() and path.stat().st_size + len(record) > _LOG_LIMIT:
                path.replace(path.with_suffix(".log.1"))
            with path.open("ab") as log:
                log.write(record)
        finally:
            lock.unlock()
    except OSError as exc:
        return f"Could not write the crash log. {exc}"
    return f"Crash log saved locally to\n{path}"


def _show_crash_dialog(app, status, details):
    dialog = QMessageBox(app.activeWindow())
    dialog.setIcon(QMessageBox.Icon.Critical)
    dialog.setWindowTitle("AeroSystems Studio Error")
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setText("AeroSystems Studio encountered an unexpected error.")
    dialog.setInformativeText(
        f"{status}\n\nSave any unsaved work if possible, then restart Studio."
    )
    dialog.setDetailedText(details)
    dialog.setStandardButtons(QMessageBox.StandardButton.Close)
    dialog.exec()


def install_crash_handler():
    """Install the desktop exception hook before constructing QApplication."""
    previous_hook = sys.excepthook
    showing_dialog = False

    def report(exc_type, exc_value, exc_traceback):
        nonlocal showing_dialog
        if not issubclass(exc_type, Exception):
            previous_hook(exc_type, exc_value, exc_traceback)
            return

        details = "".join(traceback.format_exception(exc_type, exc_value, exc_traceback))
        status = _write_crash_log(details)
        if sys.stderr is not None:
            try:
                print(status, file=sys.stderr)
            except (OSError, ValueError):
                pass
        previous_hook(exc_type, exc_value, exc_traceback)

        app = QApplication.instance()
        if (
            showing_dialog
            or not isinstance(app, QApplication)
            or QThread.currentThread() != app.thread()
            or app.platformName() in {"offscreen", "minimal"}
            or app.closingDown()
        ):
            return
        showing_dialog = True
        try:
            _show_crash_dialog(app, status, details)
        except RuntimeError:
            # The traceback and the log status have already gone to the previous hook and stderr.
            pass
        finally:
            showing_dialog = False

    sys.excepthook = report


# Where the log handler saved the record last logged on each thread, for that thread's next panel message.
_logged = threading.local()


class _LogHandler(logging.Handler):
    """Save each error that Studio's loggers record with a traceback in the crash log (SHELL-15).

    Background workers log their unexpected failures, and the windowed Windows build has no console to keep
    them. Every record also goes to stderr when there is one, as logging's last-resort handler did. Workers
    log on pool threads, so the handler touches no widget; logging's handler lock writes one record at a
    time, and the log's lock file keeps it apart from the exception hook and other Studio processes.
    """

    def __init__(self):
        super().__init__(logging.WARNING)
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))

    def emit(self, record):
        _logged.status = None
        try:
            details = self.format(record) + "\n"
            if (
                record.levelno >= logging.ERROR
                and record.exc_info
                and record.exc_info[0] is not None
            ):
                _logged.status = _write_crash_log(details)
                details += _logged.status + "\n"
            if sys.stderr is not None:
                sys.stderr.write(details)
        except Exception:
            self.handleError(record)


def install_log_handler():
    """Install the log handler on Studio's loggers once, at start-up; a repeat call returns the same handler."""
    logger = logging.getLogger("aerostudio")
    for handler in logger.handlers:
        if isinstance(handler, _LogHandler):
            return handler
    handler = _LogHandler()
    logger.addHandler(handler)
    return handler


def unexpected_error_message(text="An unexpected solver error occurred."):
    """Return `text` and where the traceback just logged on this thread was saved, for a panel to show."""
    status = getattr(_logged, "status", None)
    _logged.status = None
    if status is None:
        return text
    location = status.replace("\n", " ")
    return f"{text} {location}."
