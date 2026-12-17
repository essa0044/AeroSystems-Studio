"""Exercise the source launcher with real CMD and CPython, without using the network."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(sys.platform == "win32", "Windows CMD launcher")
class WindowsLauncherTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="studio cmd & ! ")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.launcher = self.root / "Launch Studio.cmd"
        shutil.copyfile(ROOT / self.launcher.name, self.launcher)
        self.requirements = self.root / "requirements.txt"
        self.requirements.touch()
        self.venv = self.root / ".venv"

    def launch(self, arguments="", *, path=None):
        env = os.environ.copy()
        env.update(PIP_NO_INDEX="1", PIP_CONFIG_FILE=os.devnull, PIP_DISABLE_PIP_VERSION_CHECK="1")
        if path is not None:
            env["PATH"] = path
        command = f'"{env["COMSPEC"]}" /d /s /c ""{self.launcher}" {arguments}"'
        return subprocess.run(
            command,
            cwd=self.root.parent,
            env=env,
            input="\n",
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def test_existing_environment_launches_and_forwards_quoted_arguments(self):
        subprocess.run(
            [sys.executable, "-m", "venv", "--without-pip", self.venv],
            check=True,
            timeout=30,
        )
        site_packages = self.venv / "Lib" / "site-packages"
        qt = site_packages / "PySide6"
        qt.mkdir()
        for path in (
            qt / "__init__.py",
            qt / "QtWidgets.py",
            site_packages / "jsbsim.py",
            site_packages / "numpy.py",
        ):
            path.touch()
        app = self.root / "aerostudio"
        app.mkdir()
        (app / "__main__.py").write_text(
            "import json, sys\n"
            "from pathlib import Path\n"
            'if "--help" not in sys.argv:\n'
            '    result = Path("arguments.tmp")\n'
            '    result.write_text(json.dumps(sys.argv[1:]), encoding="utf-8")\n'
            '    result.replace("arguments.json")\n',
            encoding="utf-8",
        )

        process = self.launch('"project with & and !.json" --workspace home')
        self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
        report = self.root / "arguments.json"
        deadline = time.monotonic() + 8
        while not report.is_file() and time.monotonic() < deadline:
            time.sleep(0.05)
        self.assertEqual(
            json.loads(report.read_text(encoding="utf-8")),
            ["project with & and !.json", "--workspace", "home"],
        )
        self.assertFalse(list(self.root.glob(".venv.backup-*")))

    def test_missing_python_does_not_move_existing_environment(self):
        self.venv.mkdir()
        marker = self.venv / "keep.txt"
        marker.write_text("original", encoding="utf-8")
        empty_path = self.root / "empty-path"
        empty_path.mkdir()
        process = self.launch(path=str(empty_path))
        self.assertEqual(process.returncode, 1)
        self.assertIn("could not start 64-bit Python 3.12", process.stdout)
        self.assertEqual(marker.read_text(encoding="utf-8"), "original")

    @unittest.skipUnless(shutil.which("py"), "Python launcher is required to exercise recovery")
    def test_invalid_environment_is_preserved_when_dependency_install_fails(self):
        self.venv.mkdir()
        (self.venv / "keep.txt").write_text("original", encoding="utf-8")
        self.requirements.write_text("studio-launcher-test-no-such-package==0\n", encoding="ascii")
        process = self.launch()
        self.assertEqual(process.returncode, 1)
        self.assertIn("Dependency installation failed", process.stdout)
        self.assertNotIn("could not start 64-bit Python", process.stdout)
        backups = list(self.root.glob(".venv.backup-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual((backups[0] / "keep.txt").read_text(encoding="utf-8"), "original")
        self.assertTrue((self.venv / "Scripts" / "python.exe").is_file())
