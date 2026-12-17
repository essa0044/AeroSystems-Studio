import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Runs in its own Python process, because the failure happens only as Studio exits. The child opens
# the trainer workspace through Studio's entry point, flies one 15 s flight from the Run flight button
# and quits. After main() returns, it asks the operating system whether the pool thread that ran the
# flight still exists.
CHILD = r'''
import os
import sys
import threading
import time

from PySide6.QtCore import QTimer

from aerostudio import flight_panel
from aerostudio.__main__ import main

STILL_RUNNING = 3  # the worker thread outlived main()
NO_FLIGHT = 4  # no flight finished on a pool thread, so there is no thread to check

workers = []
flights = []
run_flight = flight_panel.run_flight


def recording_run_flight(case):
    workers.append(threading.get_native_id())
    return run_flight(case)


def on_ready(app, window):
    panel = window.flight
    panel.duration.setValue(15)
    panel.run_button.click()  # starts a _FlightJob on QThreadPool.globalInstance()

    def quit_after_flight():
        if panel.job is None:  # the panel clears its job when the flight finishes or fails
            poll.stop()
            flights.append((panel.result, panel.status.text()))
            app.quit()

    poll = QTimer(window)
    poll.timeout.connect(quit_after_flight)
    poll.start(20)
    QTimer.singleShot(60_000, lambda: app.exit(NO_FLIGHT))


def running(tid):
    """Whether the operating system still lists the thread as running."""
    if sys.platform != "win32":
        return os.path.exists(f"/proc/self/task/{tid}")
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenThread.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    kernel32.OpenThread.restype = wintypes.HANDLE
    kernel32.GetExitCodeThread.argtypes = (wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD))
    kernel32.GetExitCodeThread.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    SYNCHRONIZE, THREAD_QUERY_LIMITED_INFORMATION, STILL_ACTIVE = 0x00100000, 0x0800, 259
    handle = kernel32.OpenThread(SYNCHRONIZE | THREAD_QUERY_LIMITED_INFORMATION, False, tid)
    if not handle:
        return False  # no thread has this ID any more
    try:
        code = wintypes.DWORD()
        if not kernel32.GetExitCodeThread(handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value == STILL_ACTIVE
    finally:
        kernel32.CloseHandle(handle)


flight_panel.run_flight = recording_run_flight
sys.argv = ["aerostudio", "--workspace", "cessna"]
status = main(on_ready=on_ready)

result, message = flights[0] if flights else (None, "")
if status != 0 or result is None or not workers or threading.get_native_id() in workers:
    print(f"RESULT: no flight finished on a pool thread (main() returned {status}, "
          f"worker threads {workers}, panel status {message!r})", flush=True)
    os._exit(NO_FLIGHT)

# A joined thread can take a moment to leave the system's thread list. An idle pool thread stays
# for the pool's 30 s expiry time, so this short wait cannot hide one.
deadline = time.monotonic() + 1
while any(running(tid) for tid in workers) and time.monotonic() < deadline:
    time.sleep(0.01)
alive = [tid for tid in workers if running(tid)]
if alive:
    print(f"RESULT: worker thread still running after main() returned (threads {alive})", flush=True)
    # Skip the interpreter shutdown, which the leftover thread can crash, so that this exit code is kept.
    os._exit(STILL_RUNNING)
print(f"RESULT: worker thread exited (threads {workers})", flush=True)
'''


def _output(stdout, stderr):
    def text(stream):
        return (
            stream.decode("utf-8", errors="replace") if isinstance(stream, bytes) else stream or ""
        )

    return f"--- child stdout ---\n{text(stdout)}\n--- child stderr ---\n{text(stderr)}"


@unittest.skipUnless(
    sys.platform == "win32" or sys.platform.startswith("linux"),
    "the check reads thread state from /proc or the Windows API",
)
class AppExitTests(unittest.TestCase):
    """Quitting Studio after a flight leaves no JSBSim worker thread running (review finding SHELL-23)."""

    def test_flight_worker_thread_has_exited_when_main_returns(self):
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen")
        command = [sys.executable, "-X", "faulthandler", "-c", CHILD]
        try:
            child = subprocess.run(
                command,
                cwd=ROOT,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=120,
            )
        except subprocess.TimeoutExpired as exc:
            self.fail(
                f"Studio did not exit within {exc.timeout:g} s.\n{_output(exc.stdout, exc.stderr)}"
            )
        details = f"child exit code {child.returncode}\n{_output(child.stdout, child.stderr)}"
        self.assertEqual(child.returncode, 0, details)
        self.assertIn("RESULT: worker thread exited", child.stdout, details)


if __name__ == "__main__":
    unittest.main()
