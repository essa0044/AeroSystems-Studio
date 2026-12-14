"""aerostudio.resources finds Studio's own files in a source checkout, the Windows build and an installed wheel
(review finding SHELL-08)."""
import sys
import tempfile
import unittest
from importlib import metadata
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from aerostudio import resources

ROOT = Path(__file__).resolve().parent.parent
WHEEL_INFO = "aerosystems_studio-1.0.dist-info"


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def write(self, relative, text="text"):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_a_source_checkout_reads_the_repository(self):
        self.assertTrue(resources.checkout())
        for name, normalised in (("docs/dc-feeder.md", "docs/dc-feeder.md"),
                                 ("examples/battery-temperature-bench.json", "examples/battery-temperature-bench.json"),
                                 ("aerostudio/data/equipment.json", "aerostudio/data/equipment.json"),
                                 ("tests/data/pyulog/LICENSE", "tests/data/pyulog/LICENSE"),
                                 (PurePosixPath("docs/../LICENSE"), "LICENSE")):
            with self.subTest(name=name):
                path = resources.path(name)
                self.assertEqual(path, ROOT / normalised)
                self.assertEqual(resources.relative(path), PurePosixPath(normalised))
        with self.assertRaises(FileNotFoundError) as caught:
            resources.path("docs/no-such-guide.md")
        # A checkout holds every repository file, so this one is missing rather than left out
        self.assertNotIsInstance(caught.exception, resources.NotInstalled)

    def test_paths_that_leave_the_repository_are_refused(self):
        for name in ("", ".", "..", "../LICENSE", "docs/../../LICENSE", "/etc/hosts", "C:/Windows/win.ini"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                resources.path(name)
        self.assertIsNone(resources.relative(self.write("LICENSE")))

    def test_the_windows_build_is_searched_first(self):
        guide = self.write("bundle/docs/dc-feeder.md")
        with (patch.object(sys, "frozen", True, create=True),
              patch.object(sys, "_MEIPASS", str(self.folder / "bundle"), create=True)):
            self.assertEqual(resources.path("docs/dc-feeder.md"), guide)
            self.assertEqual(resources.relative(guide), PurePosixPath("docs/dc-feeder.md"))
            with (patch.object(resources, "checkout", return_value=False),
                  self.assertRaisesRegex(resources.NotInstalled, "^tests/data/pyulog/LICENSE is not installed")):
                resources.path("tests/data/pyulog/LICENSE")

    def test_an_installed_wheel_keeps_docs_and_examples_in_the_package(self):
        site = self.folder / "site-packages"
        files = {
            "docs/dc-feeder.md": self.write("site-packages/aerostudio/_docs/dc-feeder.md"),
            "examples/measured/bench-discharge.csv": self.write(
                "site-packages/aerostudio/_examples/measured/bench-discharge.csv"),
            "aerostudio/data/equipment.json": self.write("site-packages/aerostudio/data/equipment.json"),
            "LICENSE": self.write(f"site-packages/{WHEEL_INFO}/licenses/LICENSE"),
        }
        self.write(f"site-packages/{WHEEL_INFO}/METADATA", "Metadata-Version: 2.4\nName: aerosystems-studio\n")
        self.write(f"site-packages/{WHEEL_INFO}/RECORD", f"{WHEEL_INFO}/METADATA,,\n{WHEEL_INFO}/licenses/LICENSE,,\n")
        stray = self.write("site-packages/LICENSE", "another distribution's licence")
        with (patch.object(resources, "ROOT", site), patch.object(resources, "PACKAGE", site / "aerostudio"),
              patch.object(resources, "checkout", return_value=False),
              patch.object(metadata, "distribution", return_value=metadata.PathDistribution(site / WHEEL_INFO))
              as find):
            for name, path in files.items():
                with self.subTest(name=name):
                    self.assertEqual(resources.path(name), path)
                    self.assertEqual(resources.relative(path), PurePosixPath(name))
            find.assert_called_with(resources.DISTRIBUTION)
            self.assertIsNone(resources.relative(stray))
            with self.assertRaisesRegex(resources.NotInstalled, "^tests/data/pyulog/LICENSE is not installed"):
                resources.path("tests/data/pyulog/LICENSE")
            # A package folder copied without its .dist-info has no licence to show
            find.side_effect = metadata.PackageNotFoundError(resources.DISTRIBUTION)
            with self.assertRaises(resources.NotInstalled):
                resources.path("LICENSE")


if __name__ == "__main__":
    unittest.main()
