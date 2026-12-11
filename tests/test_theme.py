"""The interface font is an installed family, never Qt's arbitrary fallback (review finding SHELL-13)."""
import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QFontDatabase, QFontInfo
from PySide6.QtWidgets import QApplication

from aerostudio.theme import UI_FONTS, apply_theme, ui_font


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


if __name__ == "__main__":
    unittest.main()
