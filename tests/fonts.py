"""Studio's own font for the tests on Windows.

Qt's offscreen platform finds no fonts there by itself. Every letter is then the same wide box, and a test would
measure a layout that no user sees.
"""

import os
import sys
from pathlib import Path

from PySide6.QtGui import QFontDatabase

# What Studio's regular and bold texts use
SEGOE_UI = ("segoeui.ttf", "seguisb.ttf", "segoeuib.ttf")
_loaded = []


def load_fonts():
    """Load the font once, for the whole run: if it were removed again, Qt would go on with letters it has lost."""
    if sys.platform != "win32" or _loaded:
        return
    folder = Path(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    _loaded.extend(QFontDatabase.addApplicationFont(str(folder / name)) for name in SEGOE_UI)
