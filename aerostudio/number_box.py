"""A decimal input that reads a point or a comma as the decimal mark.

QDoubleSpinBox drops the system's thousands separator from what is typed, so 16,5 became 165 on a
computer set to English and 16.5 became 165 on one set to German, without a word. Every decimal input
of Studio is a NumberBox: it reads the other mark as the decimal mark unless it could separate
thousands, the rule that csv_import uses for recordings. For 1,500 on an English system it keeps the
earlier value and asks whether 1500 or 1.5 was meant. A dialog with such inputs is a NumberDialog, which
does not close before the question is seen.
"""

import re

from PySide6.QtCore import QTimer
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QLabel,
    QToolTip,
    QVBoxLayout,
)
from shiboken6 import isValid

TYPED = re.compile(r"[-+]?[\d.,]*")  # a number being typed; anything else is left to Qt
THOUSANDS = re.compile(r"[-+]?[1-9]\d{0,2}[.,]\d{3}")  # one mark that may separate thousands
# Thousands that are grouped throughout, such as 1,234,567 or 1.234,5
GROUPED = re.compile(r"[-+]?[1-9]\d{0,2}([.,])\d{3}(?:\1\d{3})*(?:(?!\1)[.,]\d*)?")
HINT_MS = 250  # Qt hides a tooltip on the click or Tab that leaves the box, so show it afterwards


def reading(text: str, decimal: str, group: str) -> str | None:
    """The typed number with decimal as its only mark, or None where its marks have no single
    meaning. decimal and group are the decimal mark and thousands separator of the box's locale."""
    marks = [character for character in text if character in ".,"]
    if not marks or marks == [decimal] or marks.count(decimal) > 1:
        return text  # Qt refuses a second decimal mark as it is typed
    if len(marks) == 1:
        if marks[0] == group and THOUSANDS.fullmatch(text):
            return None
        return text.replace(marks[0], decimal)
    grouped = GROUPED.fullmatch(text)
    return grouped and re.sub("[.,]", decimal, text.replace(grouped[1], ""))


class NumberBox(QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._earlier = None  # the value before the entry being typed, None between entries
        self._question = ""  # about the last refused entry, until the user enters another number
        self.lineEdit().textEdited.connect(self._edited)
        self.editingFinished.connect(self._settled)

    def _edited(self):
        self._question = ""
        if self._earlier is None:
            self._earlier = self.value()

    def _settled(self):
        self._earlier = None

    def setValue(self, value):
        super().setValue(value)
        self._question = ""
        self._settled()

    def interpretText(self):
        super().interpretText()
        self._settled()

    def stepBy(self, steps):
        text = self.lineEdit().text()
        if self._plain(text) != text:
            self.interpretText()  # Qt would step from the value before the entry
        else:
            self._question = ""
        super().stepBy(steps)
        self._settled()

    def _parts(self, text):
        """The prefix, the number and the suffix of the box's text."""
        before = self.prefix() if text.startswith(self.prefix()) else ""
        after = self.suffix() if text.endswith(self.suffix()) else ""
        return before, text[len(before) : len(text) - len(after)], after

    def _plain(self, text):
        """The text with the locale's decimal mark and no thousands separator, or None where
        reading() finds no single meaning. Text that is returned unchanged is left to Qt."""
        before, number, after = self._parts(text)
        typed = number.strip()
        if not TYPED.fullmatch(typed):
            return text
        plain = reading(typed, self.locale().decimalPoint(), self.locale().groupSeparator())
        if plain is None:
            return None
        return text if plain == typed else before + plain + after

    def validate(self, text, pos):
        plain = self._plain(text)
        if plain == text:
            return super().validate(text, pos)
        if plain is not None and super().validate(plain, 0)[0] == QValidator.State.Invalid:
            return QValidator.State.Invalid, text, pos
        # Keep what is typed on screen. fixup() reads it when the entry ends.
        return QValidator.State.Intermediate, text, pos

    def fixup(self, text):
        plain = self._plain(text)
        if plain == text:
            return super().fixup(text)
        if plain is not None:
            return plain
        number = self._parts(text)[1].strip()
        if THOUSANDS.fullmatch(number):
            whole, part = re.split("[.,]", number)
            decimal = f"{whole}{self.locale().decimalPoint()}{part}".rstrip("0").rstrip(".,")
            hint = (
                f"{number} can mean {whole}{part} or {decimal}. "
                "Write it without a thousands separator."
            )
        else:
            hint = f"{number} is not a number. Use one decimal mark and no thousands separator."
        self._question = hint
        self._ask(hint)
        earlier = self.value() if self._earlier is None else self._earlier
        return self.prefix() + self.textFromValue(earlier) + self.suffix()

    def _ask(self, hint):
        """Show the hint at the box. Where the box is gone by then, as when the click that ended the entry opened
        another page, show it at the same place with the box's name."""
        window, name = self.window(), self.accessibleName()
        place = self.mapToGlobal(self.rect().bottomLeft())

        def show():
            if isValid(self) and self.isVisible():
                QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), hint, self)
            elif window.isVisible():
                QToolTip.showText(place, f"{name}: {hint}" if name else hint, window)

        QTimer.singleShot(HINT_MS, window, show)

    def ask_again(self):
        """Return to the box and repeat the question about its last refused entry. False where there is none."""
        hint, self._question = self._question, ""
        if hint:
            self.setFocus()
            self.selectAll()
            self._ask(hint)
        return bool(hint)


class NumberDialog(QDialog):
    """A dialog with NumberBox inputs. Enter or OK can end an entry and close the dialog in one step. After a refused
    entry it stays open once, so that the user sees the value that it goes on with."""

    def accept(self):
        if not any(box.ask_again() for box in self.findChildren(NumberBox)):
            super().accept()


def ask_number(parent, title, name, value, lowest, highest, decimals, suffix=""):
    """One number from the user, or None after Cancel. QInputDialog.getDouble() would use Qt's own input."""
    dialog = NumberDialog(parent)
    dialog.setWindowTitle(title)
    box = NumberBox()
    box.setDecimals(decimals)
    box.setRange(lowest, highest)
    box.setSuffix(suffix)
    box.setValue(value)
    box.setAccessibleName(name)
    box.selectAll()
    question = QLabel(name)
    question.setBuddy(box)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout = QVBoxLayout(dialog)
    for widget in (question, box, buttons):
        layout.addWidget(widget)
    confirmed = dialog.exec() == QDialog.DialogCode.Accepted
    dialog.deleteLater()
    return box.value() if confirmed else None
