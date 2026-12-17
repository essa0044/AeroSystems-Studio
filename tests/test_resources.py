"""aerostudio.resources finds Studio's own files in a source checkout, the Windows build and an installed wheel,
and nowhere else (review finding SHELL-08)."""

import sys
import tempfile
import unittest
from importlib import metadata
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from aerostudio import resources

ROOT = Path(__file__).resolve().parent.parent
WHEEL_INFO = "aerosystems_studio-1.0.dist-info"
# Paths that leave the repository, each written in a form that a guide's link or a caller could use
OUTSIDE = (
    "",
    ".",
    "..",
    "../LICENSE",
    "docs/../../LICENSE",
    "..\\LICENSE",
    "docs\\..\\..\\LICENSE",  # above the top
    "/etc/hosts",
    "\\Windows\\win.ini",  # absolute
    "C:/Windows/win.ini",
    "c:\\Windows\\win.ini",
    "C:Windows/win.ini",  # drive letters
    "docs/D:/secret.md",
    "docs/dc-feeder.md:hidden",  # a colon in a later step, which Windows reads as a drive
    "//server/share/LICENSE",
    "\\\\server\\share\\LICENSE",
    "\\\\?\\C:\\Windows\\win.ini",  # UNC
)


class ResourceTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def write(self, relative, text="text"):
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def link(self, relative, target):
        """A symbolic link at relative to target; skips the test where links cannot be made (Windows without the
        privilege)."""
        path = self.folder / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(target)
        except OSError as err:
            self.skipTest(f"symbolic links cannot be made here: {err}")
        return path

    def test_a_source_checkout_reads_the_repository(self):
        self.assertTrue(resources.checkout())
        self.assertEqual(list(resources.places()), [(PurePosixPath(), ROOT)])
        for name, normalised in (
            ("docs/dc-feeder.md", "docs/dc-feeder.md"),
            ("examples/battery-temperature-bench.json", "examples/battery-temperature-bench.json"),
            ("aerostudio/data/equipment.json", "aerostudio/data/equipment.json"),
            ("tests/data/pyulog/LICENSE", "tests/data/pyulog/LICENSE"),
            ("LICENSE", "LICENSE"),
            ("docs\\dc-feeder.md", "docs/dc-feeder.md"),  # a backslash inside is a step
            (PurePosixPath("docs/../LICENSE"), "LICENSE"),
        ):
            with self.subTest(name=name):
                path = resources.path(name)
                self.assertEqual(path, ROOT.joinpath(*normalised.split("/")))
                self.assertEqual(resources.relative(path), PurePosixPath(normalised))
        with self.assertRaises(FileNotFoundError) as caught:
            resources.path("docs/no-such-guide.md")
        # A checkout holds every repository file, so this one is missing rather than left out
        self.assertNotIsInstance(caught.exception, resources.NotInstalled)

    def test_a_checkout_is_recognised_by_its_pyproject(self):
        recognise = (
            resources.checkout.__wrapped__
        )  # the uncached test, which reads ROOT/pyproject.toml
        for text, expected in (
            (None, False),
            ("[project]\nname = 'another-project'\n", False),
            ("not = [valid toml", False),
            ("[project]\nname = 'aerosystems-studio'\n", True),
        ):
            with self.subTest(text=text), patch.object(resources, "ROOT", self.folder):
                pyproject = self.folder / "pyproject.toml"
                pyproject.unlink(missing_ok=True)
                if text is not None:
                    pyproject.write_text(text, encoding="utf-8")
                self.assertIs(recognise(), expected)

    def test_paths_that_leave_the_repository_are_refused(self):
        for name in OUTSIDE:
            with self.subTest(name=name):
                with self.assertRaisesRegex(ValueError, "is not a path inside the repository"):
                    resources.repository_path(name)
                with self.assertRaises(ValueError):
                    resources.path(name)

    def test_only_absolute_paths_inside_a_place_have_a_repository_path(self):
        outside = self.write("LICENSE")
        with patch.object(Path, "resolve", autospec=True, side_effect=Path.resolve) as resolve:
            for file in (
                outside,
                "LICENSE",
                "docs/dc-feeder.md",
                "//server/share/docs/dc-feeder.md",
                ROOT / "docs" / ".." / ".." / "LICENSE",
            ):
                with self.subTest(file=file):
                    self.assertIsNone(resources.relative(file))
            # A path outside every place, such as a network share, is never looked up on disk
            resolve.assert_not_called()
        self.assertEqual(
            resources.relative(ROOT / "docs" / ".." / "LICENSE"), PurePosixPath("LICENSE")
        )

    def test_a_link_that_leads_out_of_a_place_is_not_followed(self):
        outside = self.write("outside/notes.md", "outside the repository")
        repository = self.folder / "repository"
        inside = self.write("repository/docs/guide.md", "a guide")
        escape = self.link("repository/docs/escape.md", outside)
        alias = self.link("repository/docs/alias.md", inside)
        with (
            patch.object(resources, "ROOT", repository),
            patch.object(resources, "checkout", return_value=True),
        ):
            with self.assertRaises(FileNotFoundError):
                resources.path("docs/escape.md")
            self.assertIsNone(resources.relative(escape))
            self.assertEqual(
                resources.path("docs/alias.md"), alias
            )  # a link that stays inside is followed
            self.assertEqual(resources.relative(alias), PurePosixPath("docs/alias.md"))

    def test_the_windows_build_keeps_the_repository_layout(self):
        files = {
            name: self.write(f"bundle/{name}")
            for name in (
                "docs/dc-feeder.md",
                "examples/battery-temperature-bench.json",
                "aerostudio/data/equipment.json",
                "LICENSE",
            )
        }
        bundle = self.folder / "bundle"
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "_MEIPASS", str(bundle), create=True),
        ):
            # The build is the only place searched, even when Studio was frozen from a checkout
            self.assertEqual(list(resources.places()), [(PurePosixPath(), bundle)])
            for name, path in files.items():
                with self.subTest(name=name):
                    self.assertEqual(resources.path(name), path)
                    self.assertEqual(resources.relative(path), PurePosixPath(name))
            self.assertIsNone(resources.relative(ROOT / "docs" / "dc-feeder.md"))
            with self.assertRaisesRegex(
                resources.NotInstalled,
                "^tests/data/pyulog/LICENSE is not installed with this copy of "
                "AeroSystems Studio.$",
            ):
                resources.path("tests/data/pyulog/LICENSE")

    def wheel(self, site, info=WHEEL_INFO, licence="licence"):
        """A wheel's .dist-info folder in site, as pip leaves it, with LICENSE under licenses/."""
        self.write(f"{site}/{info}/METADATA", "Metadata-Version: 2.4\nName: aerosystems-studio\n")
        self.write(
            f"{site}/{info}/RECORD",
            f"{info}/METADATA,,\n{info}/licenses/LICENSE,,\n{info}/RECORD,,\n",
        )
        return self.write(f"{site}/{info}/licenses/LICENSE", licence), metadata.PathDistribution(
            self.folder / site / info
        )

    def test_an_installed_wheel_keeps_docs_and_examples_in_the_package(self):
        site = self.folder / "site-packages"
        licence, installed = self.wheel("site-packages")
        files = {
            "docs/dc-feeder.md": self.write("site-packages/aerostudio/_docs/dc-feeder.md"),
            "examples/measured/bench-discharge.csv": self.write(
                "site-packages/aerostudio/_examples/measured/bench-discharge.csv"
            ),
            "aerostudio/data/equipment.json": self.write(
                "site-packages/aerostudio/data/equipment.json"
            ),
            "aerostudio/model.py": self.write("site-packages/aerostudio/model.py"),
            "LICENSE": licence,
        }
        stray = self.write("site-packages/LICENSE", "another distribution's licence")
        # Another copy of Studio earlier on sys.path, whose licence is not this copy's
        _, elsewhere = self.wheel(
            "elsewhere", "aerosystems_studio-0.9.dist-info", "another copy's licence"
        )
        with (
            patch.object(resources, "ROOT", site),
            patch.object(resources, "PACKAGE", site / "aerostudio"),
            patch.object(resources, "checkout", return_value=False),
            patch.object(metadata, "distributions", return_value=[elsewhere, installed]) as find,
        ):
            for name, path in files.items():
                with self.subTest(name=name):
                    self.assertEqual(resources.path(name), path)
                    self.assertEqual(resources.relative(path), PurePosixPath(name))
            find.assert_called_with(name=resources.DISTRIBUTION)
            self.assertEqual(resources.path("LICENSE").read_text(encoding="utf-8"), "licence")
            self.assertIsNone(resources.relative(stray))
            for name in ("tests/data/pyulog/LICENSE", "docs/no-such-guide.md", "README.md"):
                with (
                    self.subTest(name=name),
                    self.assertRaisesRegex(resources.NotInstalled, f"^{name} is not installed"),
                ):
                    resources.path(name)
            # A package folder copied without its .dist-info has no licence to show
            find.return_value = []
            with self.assertRaises(resources.NotInstalled):
                resources.path("LICENSE")


if __name__ == "__main__":
    unittest.main()
