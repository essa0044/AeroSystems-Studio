"""SHELL-12: tools/screenshots.py renders the README screenshots.

The script runs in its own process, as a contributor or the Windows check runs it. It applies the Studio theme
to its application, so running it inside the shared suite application would restyle every later test's widgets.
"""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "tools" / "screenshots.py"


def load_script():
    """The script as a module, for its shot table. Importing it does not start Qt."""
    spec = importlib.util.spec_from_file_location("screenshots_tool", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shots = load_script().SHOTS
        cls.folder = tempfile.TemporaryDirectory()
        cls.out = Path(cls.folder.name)
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        cls.process = subprocess.run(
            [sys.executable, str(SCRIPT), "--out", str(cls.out)],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def test_the_script_writes_every_shot_and_names_the_font(self):
        self.assertEqual(self.process.returncode, 0, self.process.stderr)
        lines = self.process.stdout.splitlines()
        self.assertEqual(
            [line for line in lines if line.startswith("wrote ")],
            [f"wrote {self.out / name}" for name in self.shots],
        )
        self.assertRegex(lines[-1], r"^UI font: \S")
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), sorted(self.shots))

    def check(self, name):
        self.assertEqual(self.process.returncode, 0, self.process.stderr)
        image = QImage(str(self.out / name))
        self.assertFalse(image.isNull())
        self.assertEqual((image.width(), image.height()), self.shots[name][1])
        colours = {
            image.pixel(x, y)
            for x in range(0, image.width(), 7)
            for y in range(0, image.height(), 7)
        }
        self.assertGreater(len(colours), 50)

    def test_sandbox_shot_has_its_size_and_content(self):
        self.check("sandbox.png")

    def test_airfoil_lab_shot_has_its_size_and_content(self):
        self.check("airfoil-lab.png")

    def test_cessna_replay_shot_has_its_size_and_content(self):
        self.check("cessna-replay.png")


if __name__ == "__main__":
    unittest.main()
