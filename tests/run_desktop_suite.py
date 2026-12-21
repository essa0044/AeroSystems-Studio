"""Run unittest discovery with one Qt application for the desktop test session."""

import gc
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtWidgets import QApplication


class OwnSettings(unittest.TextTestResult):
    """Gives each test a settings file of its own (aerostudio/settings.py) in the folder that main() makes, and what
    runs between two tests, such as setUpClass, another. So no test reads or writes the user's settings, or those that
    another test left.

    It also keeps Python's garbage collection on the main thread. Left alone, Python collects in whichever thread makes
    the next object. A worker can then free a closed dialog's Python objects while the main thread deletes the dialog,
    and Qt crashes now and then."""

    folder = variable = None
    files = 0

    def startTestRun(self):
        super().startTestRun()
        self.collected = gc.isenabled()
        gc.disable()

    def stopTestRun(self):
        super().stopTestRun()
        if self.collected:
            gc.enable()

    def startTest(self, test):
        self.new_file()
        super().startTest(test)

    def stopTest(self, test):
        super().stopTest(test)
        self.new_file()
        # Python's own rule, which keeps counting: the oldest generation that is over its limit, and all younger ones
        counts, limits = gc.get_count(), gc.get_threshold()
        due = [generation for generation in range(3) if counts[generation] > limits[generation]]
        if due:
            gc.collect(due[-1])

    def new_file(self):
        OwnSettings.files += 1
        os.environ[self.variable] = str(self.folder / f"{OwnSettings.files}.ini")


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    from aerostudio import settings

    # The folder's first file serves what runs before the first test, such as its setUpClass
    with settings.temporary() as first:
        OwnSettings.folder, OwnSettings.variable = first.parent, settings.VARIABLE
        app = QApplication([])
        from tests.fonts import load_fonts

        load_fonts()
        try:
            suite = unittest.defaultTestLoader.discover(str(root / "tests"))
            result = unittest.TextTestRunner(verbosity=2, resultclass=OwnSettings).run(suite)
            return 0 if result.wasSuccessful() else 1
        finally:
            # Deliver worker completions and retire queued widgets while Qt still owns its event loop.
            QThreadPool.globalInstance().waitForDone()
            app.processEvents()
            gc.collect()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.shutdown()


if __name__ == "__main__":
    sys.exit(main())
