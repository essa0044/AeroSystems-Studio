"""Licence checks (SHELL-02, ENG-LIC-1): the LICENSE, the registered UIUC data, the Windows spec and the licence
texts that the Windows package check finds in a build."""

import hashlib
import io
import re
import shutil
import tarfile
import tempfile
import unittest
from importlib.metadata import distribution
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError

import jsbsim

from aerostudio import datasets
from tests.test_packaging import package_smoke

ROOT = Path(__file__).resolve().parents[1]
UIUC = ROOT / "aerostudio" / "data" / "uiuc_e387"
UIUC_TERMS = {"GPL.TXT", "MANIFEST.TXT", "README03.TXT"}
NOTICES = ROOT / "docs" / "third-party-notices.md"
# Where the Windows package keeps the licence texts of each dependency that the notices page says it includes
SHIPPED = {
    "Qt, PySide6 Essentials and shiboken6": "licenses/Qt/",
    "JSBSim": "jsbsim/",
    "NumPy": "licenses/numpy/",
    "CPython": "licenses/CPython/",
    "PyInstaller": "licenses/pyinstaller/",
    "setuptools": "licenses/setuptools/",
}


def words(path):
    """A text's words, one space apart, as the package check reads it."""
    return " ".join(Path(path).read_text(encoding="utf-8", errors="replace").split())


class LicenceTests(unittest.TestCase):
    def test_license_reserves_rights_and_names_third_party_terms(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("All rights reserved", text)
        self.assertIn("docs/third-party-notices.md", text)
        self.assertIn("aerostudio/data/uiuc_e387/", text)
        # Essa's decision of 20 December 2026: people may run the published packages, within limits
        words = " ".join(text.split())
        self.assertIn("to evaluate Studio, or to teach or learn with it", words)
        self.assertIn("AeroSystems-Studio/releases", words)
        for limit in ("commercial work", "managed computers of an institution", "to others"):
            self.assertIn(limit, words)
        self.assertLess(words.index("Permission to run"), words.index("Third-party components"))

    def test_windows_distribution_keeps_sources_and_replacement_rights(self):
        licence = words(ROOT / "LICENSE")
        for phrase in (
            "modify the combined work for your own use",
            "reverse engineer it to debug",
            "relink and run",
            "SA7035",
            "Microsoft runtime terms",
        ):
            self.assertIn(phrase, licence)
        workflow = (ROOT / ".github/workflows/windows-package.yml").read_text(encoding="utf-8")
        for phrase in (
            "library_sources.py",
            "prepare_runtime.ps1",
            "upload-libraries",
            "libSha256",
            "Licence.txt",
        ):
            self.assertIn(phrase, workflow)
        self.assertIn(
            "LicenseFile=", (ROOT / "tools/windows/studio.iss").read_text(encoding="utf-8")
        )
        self.assertIn(
            "module_collection_mode",
            (ROOT / "tools/windows/studio.spec").read_text(encoding="utf-8"),
        )

    def test_library_sources_refuse_a_different_archive(self):
        from tools.windows import library_sources

        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "sample"
            archive.write_bytes(b"other version")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                library_sources.verify(archive, "0" * 64)
            library_sources.verify(archive, hashlib.sha256(archive.read_bytes()).hexdigest())
        self.assertEqual(len(library_sources.ARCHIVES), 5)
        for prefix, digest in library_sources.ARCHIVES.values():
            self.assertTrue(prefix.startswith("https://"))
            self.assertRegex(digest, r"^[a-f0-9]{64}$")

    def test_library_download_retries_and_only_keeps_verified_bytes(self):
        from tools.windows import library_sources as sources

        payload = b"pinned archive"
        digest = hashlib.sha256(payload).hexdigest()
        base = "https://example.invalid/"
        unavailable = HTTPError(base, 503, "Busy", {}, None)
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.object(sources.time, "sleep") as pause,
            patch.object(sources, "urlopen") as request,
        ):
            target = Path(folder) / "qtbase.tar.xz"
            request.side_effect = [unavailable, io.BytesIO(b"truncated"), io.BytesIO(payload)]
            sources.fetch(target, base, digest)
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(request.call_count, 3)
            self.assertEqual([call.args[0] for call in pause.call_args_list], [1, 2])
            request.reset_mock()
            request.side_effect = unavailable
            with self.assertRaises(HTTPError):
                sources.fetch(target, base, digest)
            self.assertEqual(request.call_count, 3)
            self.assertEqual(target.read_bytes(), payload)

    def test_uiuc_entry_covers_every_file_byte_for_byte(self):
        # The pinned hashes live in the dataset registry (roadmap 3.4): aerostudio/data/registry.json.
        for dataset, directory in (
            ("uiuc-e387", UIUC),
            ("uiuc-sa7035", UIUC.with_name("uiuc_sa7035")),
        ):
            files = {Path(item["path"]).name: item for item in datasets.entry(dataset)["files"]}
            self.assertEqual(
                {path.name for path in directory.iterdir() if path.is_file()}, set(files)
            )
            self.assertEqual(
                {name for name, item in files.items() if item["role"] == "terms"}, UIUC_TERMS
            )
            for name, item in files.items():
                with self.subTest(dataset=dataset, name=name):
                    path = directory / name
                    self.assertEqual(item["path"], path.relative_to(ROOT).as_posix())
                    self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), item["sha256"])

    def test_uiuc_terms_files_are_present_and_registered_as_terms(self):
        entry = datasets.entry("uiuc-e387")
        roles = {Path(item["path"]).name: item["role"] for item in entry["files"]}
        self.assertEqual({name for name, role in roles.items() if role == "terms"}, UIUC_TERMS)
        self.assertEqual({name for name, role in roles.items() if role == "data"}, {"E387C.DRG"})
        for name in UIUC_TERMS:
            self.assertTrue((UIUC / name).is_file(), name)
        self.assertEqual(
            entry["terms"]["notice"], "docs/third-party-notices.md#wind-tunnel-measurements"
        )

    def test_windows_spec_ships_licence_data_and_notices(self):
        spec = (ROOT / "tools" / "windows" / "studio.spec").read_text(encoding="utf-8")
        self.assertIn('root / "LICENSE"', spec)
        self.assertIn("uiuc_e387", spec)
        self.assertIn('"aerostudio/data"', spec)
        self.assertIn('"docs"', spec)
        self.assertTrue((ROOT / "docs" / "third-party-notices.md").is_file())

    def test_notices_page_points_to_license(self):
        notices = (ROOT / "docs" / "third-party-notices.md").read_text(encoding="utf-8")
        self.assertIn("LICENSE", notices)
        self.assertIn("../LICENSE", notices)


class PackageLicenceTests(unittest.TestCase):
    """The Windows package check (tools/windows/package_smoke.py) looks in the frozen build for every licence text
    that LICENSE and the notices page promise. Here it reads a package made of stand-ins that hold only the words
    it looks for, and of the registered terms of the bundled data."""

    @classmethod
    def setUpClass(cls):
        cls.smoke = package_smoke()

    def setUp(self):
        self.bundle = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, phrases in self.smoke.LICENCE_TEXTS.items():
            # One word to a line and indented, as licence headings are laid out
            self.write(
                name, "\n".join("    " + phrase.replace(" ", "\n    ") for phrase in phrases)
            )
        self.write("licenses/numpy/licenses/numpy/fft/pocketfft/LICENSE.md", "pocketfft's licence")
        for item in datasets.registry():
            for file in item["files"]:
                if file["role"] == "terms" and file.get("path", "").startswith("aerostudio/data/"):
                    target = self.bundle / file["path"]
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / file["path"], target)

    def write(self, name, text):
        path = self.bundle / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def test_a_package_with_every_text_passes(self):
        self.assertEqual(self.smoke.licence_problems(self.bundle), [])

    def test_each_missing_text_is_named(self):
        for name in self.smoke.LICENCE_TEXTS:
            with self.subTest(name=name):
                path = self.bundle / name
                kept = path.read_bytes()
                path.unlink()
                try:
                    self.assertEqual(
                        self.smoke.licence_problems(self.bundle), [f"{name} is missing."]
                    )
                finally:
                    path.write_bytes(kept)

    def test_an_error_page_or_another_licence_is_not_the_text(self):
        gpl3 = "licenses/Qt/GPL-3.0-only.txt"
        problem = f"{gpl3} does not say 'GNU GENERAL PUBLIC LICENSE Version 3, 29 June 2007'."
        for other in (
            "<html><body>404: Not Found</body></html>",
            "LGPL-3.0-only.txt",
            "GPL-2.0-only.txt",
        ):
            with self.subTest(other=other):
                if other.endswith(".txt"):  # the Lesser GPL is not the GPL, and version 2 is not 3
                    other = (self.bundle / "licenses" / "Qt" / other).read_text(encoding="utf-8")
                self.write(gpl3, other)
                self.assertEqual(self.smoke.licence_problems(self.bundle), [problem])

    def test_a_copy_of_studios_licence_that_differs_is_named(self):
        self.write(
            "licenses/AeroSystems Studio/LICENSE", words(self.bundle / "LICENSE") + " altered."
        )
        self.assertEqual(
            self.smoke.licence_problems(self.bundle),
            ["licenses/AeroSystems Studio/LICENSE differs from LICENSE."],
        )

    def test_numpy_without_the_licences_of_what_it_bundles_is_named(self):
        shutil.rmtree(self.bundle / "licenses" / "numpy" / "licenses" / "numpy")
        self.assertEqual(
            self.smoke.licence_problems(self.bundle),
            ["licenses/numpy holds no licence of a component that NumPy bundles."],
        )

    def test_changed_or_missing_terms_of_the_bundled_data_are_named(self):
        changed = self.bundle / "aerostudio" / "data" / "uiuc_e387" / "GPL.TXT"
        changed.write_bytes(changed.read_bytes() + b"\n")
        (self.bundle / "aerostudio" / "data" / "dmegc" / "LICENSE").unlink()
        problems = self.smoke.licence_problems(self.bundle)
        self.assertEqual(len(problems), 2, problems)
        self.assertTrue(
            problems[0].startswith(
                "aerostudio/data/uiuc_e387/GPL.TXT (uiuc-e387) is not the registered file:"
            ),
            problems[0],
        )
        self.assertEqual(problems[1], "aerostudio/data/dmegc/LICENSE (dmegc-discharge) is missing.")

    def test_the_words_are_in_the_real_texts_installed_here(self):
        # Qt's, CPython's and PyInstaller's texts are not installed here; each Windows build checks them
        numpy = distribution("numpy")
        sources = {
            "LICENSE": ROOT / "LICENSE",
            "licenses/AeroSystems Studio/LICENSE": ROOT / "LICENSE",
            "docs/third-party-notices.md": NOTICES,
            "licenses/numpy/licenses/LICENSE.txt": numpy.locate_file(
                next(
                    path
                    for path in numpy.files
                    if path.as_posix().endswith(".dist-info/licenses/LICENSE.txt")
                )
            ),
        }
        for name in ("LICENSE.txt", "GeographicLib-LICENSE.txt", "libexpat-LICENSE.txt"):
            sources[f"jsbsim/{name}"] = Path(jsbsim.__file__).parent / name
        for name, source in sources.items():
            for phrase in self.smoke.LICENCE_TEXTS[name]:
                with self.subTest(name=name, phrase=phrase):
                    self.assertIn(phrase, words(source))

    def test_every_dependency_that_the_notices_ship_has_its_texts_checked(self):
        section = NOTICES.read_text(encoding="utf-8").split("## Installed dependencies")[1]
        named = {
            name
            for line in section.split("\n## ")[0].splitlines()
            if line.startswith("- ") and "not in the Windows build" not in line
            for name in re.findall(r"\*\*(.+?)\*\*", line)
        }
        self.assertEqual(named, set(SHIPPED))
        for name, folder in SHIPPED.items():
            with self.subTest(name=name):
                self.assertTrue(any(path.startswith(folder) for path in self.smoke.LICENCE_TEXTS))

    def test_the_build_puts_the_texts_where_the_check_looks(self):
        from tools.windows import library_sources

        workflow = (ROOT / ".github" / "workflows" / "windows-package.yml").read_text(
            encoding="utf-8"
        )
        self.assertNotIn("raw.githubusercontent.com/qt/qtbase", workflow)
        self.assertIn('"$dist/_internal/licenses/Library-notices.txt"', workflow)
        self.assertEqual(
            set(library_sources.QT_LICENCES),
            {
                Path(name).name
                for name in self.smoke.LICENCE_TEXTS
                if name.startswith("licenses/Qt/")
            },
        )
        spec = (ROOT / "tools" / "windows" / "studio.spec").read_text(encoding="utf-8")
        for target in (
            '"licenses/AeroSystems Studio"',
            '"licenses/CPython"',
            '"LICENSE.txt"',
            '"GeographicLib-LICENSE.txt"',
            '"libexpat-LICENSE.txt"',
            '"numpy"',
            '"pyinstaller"',
            '"setuptools"',
            '"_vendor"',
        ):
            self.assertIn(target, spec)

    def test_qt_licences_come_from_the_verified_archive_without_a_second_download(self):
        from tools.windows import library_sources as sources

        base = f"qtbase-everywhere-src-{sources.QT}"
        path = self.bundle / f"{base}.tar.xz"
        notice = self.bundle / "licenses" / "Library-notices.txt"
        qt = notice.parent / "Qt"
        originals = {p.name: p.read_bytes() + b"\r\n" for p in qt.iterdir()}
        shutil.rmtree(qt)

        def assemble(files):
            with tarfile.open(path, "w:xz") as archive:
                for name, data in files:
                    member = tarfile.TarInfo(f"{base}/LICENSES/{name}")
                    member.size = len(data)
                    archive.addfile(member, io.BytesIO(data))
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            with (
                patch.dict(sources.ARCHIVES, {path.name: ("unused", digest)}, clear=True),
                patch.object(sources, "urlopen", side_effect=AssertionError("unexpected network")),
            ):
                sources.build(self.bundle, self.bundle / "library.zip", notice, download=True)

        missing = "GPL-2.0-only.txt"
        incomplete = {name: data for name, data in originals.items() if name != missing}
        for invalid in (
            [(f"extra/{missing}", originals[missing])],
            [(missing, b" ")],
            [(missing, originals[missing]), (missing, b"duplicate")],
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "GPL-2.0-only"):
                assemble([*incomplete.items(), *invalid])
            self.assertFalse(qt.exists())
        assemble([*originals.items(), ("other.txt", b"unrelated")])
        self.assertEqual({p.name: p.read_bytes() for p in qt.iterdir()}, originals)


if __name__ == "__main__":
    unittest.main()
