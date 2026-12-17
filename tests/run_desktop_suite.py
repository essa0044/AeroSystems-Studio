"""Run unittest discovery with one Qt application for the desktop test session."""

import gc
import os
import sys
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QThreadPool
from PySide6.QtWidgets import QApplication


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    app = QApplication([])
    try:
        suite = unittest.defaultTestLoader.discover(str(root / "tests"))
        result = unittest.TextTestRunner(verbosity=2).run(suite)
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
