"""Licence checks (SHELL-02, ENG-LIC-1): the LICENSE, the registered UIUC data and the Windows spec."""

import hashlib
import unittest
from pathlib import Path

from aerostudio import datasets

ROOT = Path(__file__).resolve().parents[1]
UIUC = ROOT / "aerostudio" / "data" / "uiuc_e387"
UIUC_TERMS = {"GPL.TXT", "MANIFEST.TXT", "README03.TXT"}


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


if __name__ == "__main__":
    unittest.main()
