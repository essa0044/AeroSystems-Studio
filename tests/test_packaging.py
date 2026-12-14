"""pyproject.toml agrees with requirements.txt and with the package (roadmap 1.7)."""
import importlib
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
PIN = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)==(?P<version>[\d.]+)")
BOUND = re.compile(r"(?P<name>[A-Za-z0-9_.-]+)>=(?P<version>[\d.]+)")


def normal(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def numbers(version):
    return tuple(int(part) for part in version.split("."))


def pins():
    lines = (ROOT / "requirements.txt").read_text(encoding="utf-8").splitlines()
    return {normal(m["name"]): m["version"] for m in map(PIN.fullmatch, (x.strip() for x in lines if x.strip())) if m}


def bounds():
    return {normal(m["name"]): m["version"] for m in (BOUND.fullmatch(d) for d in PROJECT["project"]["dependencies"])}


class PackagingTests(unittest.TestCase):
    def test_dependencies_name_the_same_packages_as_requirements(self):
        self.assertTrue(pins())
        self.assertEqual(set(bounds()), set(pins()))
        self.assertEqual(len(bounds()), len(PROJECT["project"]["dependencies"]))  # each is a plain lower bound

    def test_each_pin_satisfies_its_lower_bound(self):
        for name, pin in pins().items():
            with self.subTest(name):
                self.assertGreaterEqual(numbers(pin), numbers(bounds()[name]))

    def test_name_python_version_and_licence(self):
        project = PROJECT["project"]
        self.assertEqual((project["name"], project["requires-python"]), ("aerosystems-studio", ">=3.12"))
        self.assertEqual(project["dynamic"], ["version"])
        self.assertEqual(PROJECT["tool"]["setuptools"]["dynamic"]["version"], {"attr": "aerostudio.__version__"})
        self.assertRegex(importlib.import_module("aerostudio").__version__, r"^\d+\.\d+\.\d+$")
        self.assertEqual(project["license-files"], ["LICENSE"])
        self.assertTrue((ROOT / "LICENSE").is_file())
        self.assertNotIn("classifiers", project)  # no OSI licence classifier for an all-rights-reserved licence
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


if __name__ == "__main__":
    unittest.main()
