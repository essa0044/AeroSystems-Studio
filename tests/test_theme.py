"""The interface font is an installed family, never Qt's arbitrary fallback (review finding SHELL-13)."""

import os
import re
import unittest
from itertools import pairwise
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from unittest.mock import patch

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFontDatabase, QFontInfo, QPalette, QStyleHints
from PySide6.QtTest import QTest
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLineEdit,
    QListWidget,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)

from aerostudio import theme
from aerostudio.page import read_only
from aerostudio.theme import UI_FONTS, apply_theme, bearing, button, signed, ui_font
from aerostudio.viewport import AircraftViewport


def luminance(color):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * channel(color.red())
        + 0.7152 * channel(color.green())
        + 0.0722 * channel(color.blue())
    )


def contrast(a, b):
    """WCAG 2 contrast ratio between two colours."""
    high, low = sorted((luminance(a), luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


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

    def test_a_computer_with_none_of_the_families_uses_its_own_interface_font(self):
        system = QFontDatabase.systemFont(QFontDatabase.SystemFont.GeneralFont)
        with patch.object(theme.QFontDatabase, "families", return_value=["Symbol"]):
            font = ui_font(13)
        self.assertEqual((font.family(), font.pointSize()), (system.family(), 13))

    def test_painted_text_does_not_name_a_font_family(self):
        # A named family that is not installed falls back to Tahoma or a symbol font. Painters copy the
        # widget font instead, which follows the theme.
        package = Path(__file__).resolve().parents[1] / "aerostudio"
        named = [
            f"{path.name}:{number}"
            for path in sorted(package.glob("*.py"))
            if path.name != "theme.py"
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
            if re.search(r"QFont\(\s*[\"']", line)
        ]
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


class ThemeStateTests(unittest.TestCase):
    """Palette, disabled, spin-box and checkbox states (review findings SHELL-03, SHELL-04 and SHELL-06)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.saved = cls.app.font(), cls.app.palette(), cls.app.style().name(), cls.app.styleSheet()
        apply_theme(cls.app)

    @classmethod
    def tearDownClass(cls):  # leave the shared application as other tests expect it
        font, palette, style, sheet = cls.saved
        cls.app.setStyleSheet(sheet)
        cls.app.setStyle(style)
        cls.app.setPalette(palette)
        cls.app.setFont(font)

    def grab(self, widget, width=150, height=30):
        widget.resize(width, height)
        widget.ensurePolished()
        return widget.grab().toImage()

    def test_every_palette_role_is_set_in_every_colour_group(self):
        # Roles left unset came from the operating system, so Windows dark mode drew pale cyan links on white.
        palette = self.app.palette()
        for group in (QPalette.Active, QPalette.Inactive, QPalette.Disabled):
            for role, color in theme.PALETTE.items():
                with self.subTest(group=group, role=role):
                    self.assertTrue(palette.isBrushSet(group, role))
                    expected = (
                        theme.DISABLED.get(role, color) if group == QPalette.Disabled else color
                    )
                    self.assertEqual(palette.color(group, role).name(), expected)
        for role in (QPalette.Link, QPalette.LinkVisited, QPalette.PlaceholderText):
            self.assertGreaterEqual(
                contrast(palette.color(role), palette.color(QPalette.Base)), 4.5
            )
        with patch.object(QStyleHints, "setColorScheme") as pin:
            apply_theme(self.app)
        pin.assert_called_once_with(Qt.ColorScheme.Light)

    def test_disabled_inputs_look_disabled(self):
        # The review found enabled and disabled inputs pixel-identical.
        def widgets():
            combo = QComboBox()
            combo.addItem("Battery")
            spin = QDoubleSpinBox()
            spin.setValue(12.5)
            return QLineEdit("12.5"), combo, spin, QCheckBox("Include beam self-weight")

        for enabled, disabled in zip(widgets(), widgets()):
            disabled.setEnabled(False)
            with self.subTest(widget=type(enabled).__name__):
                a, b = self.grab(enabled), self.grab(disabled)
                changed = sum(
                    a.pixel(x, y) != b.pixel(x, y)
                    for x in range(a.width())
                    for y in range(a.height())
                )
                self.assertGreater(changed, 150)

    def test_spin_box_arrows_and_input_outlines_are_visible(self):
        def arrows(value):
            spin = QDoubleSpinBox()
            spin.setValue(value)
            image = self.grab(spin, 140, 30)
            w, h = image.width(), image.height()

            def dark_pixels(y0, y1):
                return sum(
                    contrast(image.pixelColor(x, y), QColor("white")) > 4.5
                    for x in range(w - 16, w - 5)
                    for y in range(y0, y1)
                )

            return dark_pixels(3, h // 2 - 1), dark_pixels(h // 2 + 1, h - 3)

        up, down = arrows(12.5)
        self.assertGreater(up, 5)
        self.assertGreater(down, 5)
        self.assertEqual(arrows(0)[1], 0)  # at the minimum the down arrow is drawn muted
        # WCAG 1.4.11 asks 3:1 for the outline that identifies a control; the old border reached 1.65:1.
        border = self.grab(QLineEdit()).pixelColor(0, 15)
        self.assertGreaterEqual(contrast(border, QColor("white")), 3)
        box = self.grab(QCheckBox("Option"), 120, 24)
        outline = max(
            contrast(box.pixelColor(x, y), QColor("white")) for x in range(18) for y in range(24)
        )
        self.assertGreaterEqual(outline, 3)

    def test_controls_show_keyboard_focus(self):
        # Review finding SHELL-05: focus on primary buttons such as Run scenario changed #11675e to #116960,
        # and secondary buttons got a 1.2:1 tint.
        window = QWidget()
        layout = QVBoxLayout(window)
        field = QLineEdit()
        controls = (
            button("Run scenario", lambda: None, "primary"),
            button("Export CSV…", lambda: None),
            QCheckBox("Hold wings level"),
            QListWidget(),
            read_only(QTableWidget(2, 2)),
            AircraftViewport(),
        )
        for widget in (field, *controls):
            layout.addWidget(widget)
        window.show()
        window.activateWindow()
        self.app.processEvents()
        try:
            for previous, control in pairwise((field, *controls)):
                with self.subTest(control=type(control).__name__):
                    field.setFocus(Qt.TabFocusReason)
                    self.app.processEvents()
                    before = control.grab().toImage()
                    previous.setFocus()
                    QTest.keyClick(
                        previous, Qt.Key_Tab
                    )  # Qt marks some controls only for a real key
                    self.app.processEvents()
                    self.assertTrue(control.hasFocus())
                    after = control.grab().toImage()
                    self.assertEqual(
                        after.size(), before.size()
                    )  # the focus ring does not move the layout
                    visible = sum(
                        contrast(before.pixelColor(x, y), after.pixelColor(x, y)) > 1.5
                        for x in range(before.width())
                        for y in range(before.height())
                    )
                    self.assertGreater(visible, 100)
        finally:
            window.close()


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
