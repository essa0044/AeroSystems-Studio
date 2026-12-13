"""Licence checks (SHELL-02, ENG-LIC-1): the LICENSE, the pinned UIUC data and the Windows spec."""
import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UIUC = ROOT / "aerostudio" / "data" / "uiuc_e387"
UIUC_SHA256 = {
    "E387C.DRG": "16a30226146ed17f3e3fe4e1da0a09266e54bb891d2347be7b8823558c492bfe",
    "GPL.TXT": "ac88d8b5251b5b4e8340aad3abfc9eb01e91ce4d8564c4b883047d9b23e601b2",
    "MANIFEST.TXT": "51147d48fea1bb6a4840bfb14540576fca48d2b45a1f7fe91c4be0909c93c60f",
    "README03.TXT": "ba3665c95507cde1d80ad605ffeb88fac8afb702e94f5449421da02d92697b42",
}


class LicenceTests(unittest.TestCase):
    def test_license_reserves_rights_and_names_third_party_terms(self):
        text = (ROOT / "LICENSE").read_text(encoding="utf-8")
        self.assertIn("All rights reserved", text)
        self.assertIn("docs/third-party-notices.md", text)
        self.assertIn("aerostudio/data/uiuc_e387/", text)

    def test_uiuc_files_match_their_pinned_hashes(self):
        found = {path.name for path in UIUC.iterdir() if path.is_file()}
        self.assertEqual(found, set(UIUC_SHA256))
        for name, digest in UIUC_SHA256.items():
            with self.subTest(name=name):
                self.assertEqual(hashlib.sha256((UIUC / name).read_bytes()).hexdigest(), digest)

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
