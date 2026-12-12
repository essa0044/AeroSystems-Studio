"""The interface font is an installed family, never Qt's arbitrary fallback (review finding SHELL-13)."""
import os
import re
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontDatabase, QFontInfo
from PySide6.QtWidgets import QApplication

from aerostudio.theme import UI_FONTS, apply_theme, bearing, signed, ui_font


class ThemeFontTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_first_installed_family_is_used(self):
        installed = set(QFontDatabase.families())
        expected = next((family for family in UI_FONTS if family in installed), None)
        font = ui_font()
        self.assertEqual(font.pointSize(), 10)
        if expected:
            self.assertEqual(font.family(), expected)
            self.assertEqual(QFontInfo(font).family(), expected)

    def test_painted_text_does_not_name_a_font_family(self):
        # A named family that is not installed falls back to Tahoma or a symbol font. Painters copy the
        # widget font instead, which follows the theme.
        package = Path(__file__).resolve().parents[1] / "aerostudio"
        named = [f"{path.name}:{number}" for path in sorted(package.glob("*.py")) if path.name != "theme.py"
                 for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
                 if re.search(r"QFont\(\s*[\"']", line)]
        self.assertEqual(named, [])

    def test_application_font_follows_the_theme(self):
        font, palette, style = self.app.font(), self.app.palette(), self.app.style().name()
        try:
            apply_theme(self.app)
            self.assertEqual(self.app.font().family(), ui_font().family())
        finally:  # leave the shared application as other tests expect it
            self.app.setStyleSheet("")
            self.app.setStyle(style)
            self.app.setPalette(palette)
            self.app.setFont(font)



class ReadoutTests(unittest.TestCase):
    def test_signed_and_bearing_readouts_never_show_negative_zero_or_360(self):
        self.assertEqual(signed(-0.04), "+0.0")
        self.assertEqual(signed(-0.3, 0), "+0")
        self.assertEqual(signed(-1.26), "-1.3")
        self.assertEqual(signed(31.72), "+31.7")
        self.assertEqual(bearing(359.96, pad=True), "000.0")
        self.assertEqual(bearing(-7.5), "352.5")
        self.assertEqual(bearing(13.3, pad=True), "013.3")


if __name__ == "__main__":
    unittest.main()
