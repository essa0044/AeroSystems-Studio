"""pyproject.toml agrees with requirements.txt and with the package (roadmap 1.7)."""

import importlib
import posixpath
import re
import tomllib
import unittest
from pathlib import Path

from aerostudio import resources, tutor
from aerostudio.guides import GUIDES, READABLE

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
PIN = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[\d.]+)")
BOUND = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)>=(?P<version>[\d.]+)")
LINK = re.compile(r"\]\(([^)#\s]+)")  # the target of a Markdown link, without its #fragment


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def pins():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    return {
        normal(m["name"]): m["version"]
        for m in map(PIN.fullmatch, (x.strip() for x in lines if x.strip()))
        if m
    }


def bounds():
    return {
        normal(m["name"]): m["version"]
        for m in (BOUND.fullmatch(d) for d in PROJECT["project"]["dependencies"])
    }


def shipped():
    """The repository files that the wheel carries, by pyproject.toml's packages, package-dir, package-data and
    license-files, as setuptools reads them."""
    setuptools = PROJECT["tool"]["setuptools"]
    files = {ROOT / name for name in PROJECT["project"]["license-files"]}
    for package in setuptools["packages"]:
        folder = ROOT / setuptools.get("package-dir", {}).get(package, package.replace(".", "/"))
        files.update(folder.glob("*.py"))
        for pattern in setuptools["package-data"].get(package, ()):
            files.update(path for path in folder.glob(pattern) if path.is_file())
    return {path.relative_to(ROOT).as_posix() for path in files}


def guide_links():
    """The repository path of every local link in the guides and in the documents they link to."""
    pages, seen, targets = [f"docs/{file}" for file in GUIDES.values()], set(), set()
    while pages:
        page = pages.pop()
        if page in seen:
            continue
        seen.add(page)
        for link in LINK.findall((ROOT / page).read_text(encoding="utf-8")):
            if "://" not in link and not link.startswith("mailto:"):
                target = posixpath.normpath(posixpath.join(posixpath.dirname(page), link))
                targets.add(target)
                if target.endswith(".md") and (ROOT / target).is_file():
                    pages.append(target)
    return targets


class PackagingTests(unittest.TestCase):
    def test_dependencies_name_the_same_packages_as_requirements(self):
        self.assertTrue(pins())
        self.assertEqual(set(bounds()), set(pins()))
        self.assertEqual(
            len(bounds()), len(PROJECT["project"]["dependencies"])
        )  # each is a plain lower bound

    def test_each_pin_satisfies_its_lower_bound(self):
        for name, pin in pins().items():
            with self.subTest(name):
                self.assertGreaterEqual(numbers(pin), numbers(bounds()[name]))

    def test_name_python_version_and_licence(self):
        project = PROJECT["project"]
        self.assertEqual(
            (project["name"], project["requires-python"]), ("aerosystems-studio", ">=3.12")
        )
        self.assertEqual(project["dynamic"], ["version"])
        self.assertEqual(
            PROJECT["tool"]["setuptools"]["dynamic"]["version"], {"attr": "aerostudio.__version__"}
        )
        self.assertRegex(importlib.import_module("aerostudio").__version__, r"^\d+\.\d+\.\d+$")
        self.assertEqual(project["license-files"], ["LICENSE"])
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertNotIn(
            "classifiers", project
        )  # no OSI licence classifier for an all-rights-reserved licence
        self.assertNotIn("ruff", PROJECT.get("tool", {}))  # ruff.toml stays in charge

    def test_the_gui_entry_point_resolves(self):
        target = PROJECT["project"]["gui-scripts"]["aerosystems-studio"]
        module, function = target.split(":")
        self.assertEqual(target, "aerostudio.__main__:main")
        self.assertTrue(callable(getattr(importlib.import_module(module), function)))

    def test_package_data_globs_match_files(self):
        package = ROOT / "aerostudio"
        for pattern in PROJECT["tool"]["setuptools"]["package-data"]["aerostudio"]:
            with self.subTest(pattern):
                self.assertTrue([p for p in package.glob(pattern) if p.is_file()])
        self.assertTrue((package / "data" / "equipment.json").is_file())
        self.assertTrue((package / "assets" / "check.svg").is_file())

    def test_the_wheel_ships_the_guides_and_examples_where_resources_looks(self):
        # pip installs packages only, so docs/ and examples/ travel as aerostudio._docs and aerostudio._examples
        # and LICENSE in the wheel's .dist-info/licenses (review finding SHELL-08)
        setuptools = PROJECT["tool"]["setuptools"]
        folders = setuptools["package-dir"]
        self.assertEqual(
            folders,
            {f"aerostudio.{package}": folder for folder, package in resources.PACKAGED.items()},
        )
        self.assertLessEqual(set(folders), set(setuptools["packages"]))
        wheel = shipped()
        self.assertLessEqual({f"docs/{file}" for file in GUIDES.values()}, wheel)
        self.assertLessEqual(
            {
                "examples/battery-temperature-bench.json",
                "examples/measured/bench-discharge.csv",
                "aerostudio/model.py",
                "aerostudio/data/equipment.json",
                "LICENSE",
            },
            wheel,
        )
        self.assertLessEqual({*tutor.GUIDES, tutor.MANIFEST}, wheel)
        self.assertEqual([name for name in wheel if name.startswith("tests/")], [])
        self.assertEqual(PROJECT["project"]["license-files"], ["LICENSE"])

    def test_every_file_a_guide_links_to_is_in_the_wheel_unless_it_is_a_test_file(self):
        # A guide's link to a file that the wheel leaves out shows "not installed"; only the tests may be left out
        links, wheel = guide_links(), shipped()
        self.assertIn("LICENSE", links)
        self.assertEqual(sorted(name for name in links if not (ROOT / name).exists()), [])
        # The files that the guide viewer shows, by the rule in Guides.display()
        shown = {
            name
            for name in links
            if (ROOT / name).is_file()
            and (Path(name).name == "LICENSE" or Path(name).suffix.lower() in READABLE)
        }
        self.assertEqual(
            sorted(name for name in shown - wheel if not name.startswith("tests/")), []
        )


if __name__ == "__main__":
    unittest.main()
