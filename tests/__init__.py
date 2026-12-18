"""Studio's tests. tests/run_desktop_suite.py runs them all and gives each test a settings file of its own.

A test module that runs alone, as `python -m unittest tests.test_model` runs it, imports this package first. Unless
AEROSTUDIO_SETTINGS already names a file, this points Studio's settings at a new one in a temporary folder, which
goes when the run ends (aerostudio/settings.py). So no test reads or writes the user's own settings. The tests of
that module share the file. This package imports no Qt.
"""

import atexit
import os
import shutil
import tempfile

VARIABLE = "AEROSTUDIO_SETTINGS"  # aerostudio.settings.VARIABLE, which would import Qt

if not os.environ.get(VARIABLE, "").strip():
    _folder = tempfile.mkdtemp(prefix="aerostudio-settings-")
    atexit.register(shutil.rmtree, _folder, ignore_errors=True)
    os.environ[VARIABLE] = os.path.join(_folder, "settings.ini")
