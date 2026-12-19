"""A decimal input that reads a point or a comma as the decimal mark.

QDoubleSpinBox drops the system's thousands separator from what is typed, so 16,5 became 165 on a
computer set to English and 16.5 became 165 on one set to German, without a word. Every decimal input
of Studio is a NumberBox: it reads the other mark as the decimal mark unless it could separate
thousands, the rule that csv_import uses for recordings. For 1,500 on an English system it keeps the
earlier value and asks whether 1500 or 1.5 was meant.
"""

import re

from PySide6.QtCore import QTimer
from PySide6.QtGui import QValidator
from PySide6.QtWidgets import QDoubleSpinBox, QToolTip

TYPED = re.compile(r"[-+]?[\d.,]*")  # a number being typed; anything else is left to Qt
THOUSANDS = re.compile(r"[-+]?[1-9]\d{0,2}[.,]\d{3}")  # one mark that may separate thousands
HINT_MS = 250  # Qt hides a tooltip on the click or Tab that leaves the box, so show it afterwards


def reading(text: str, decimal: str, group: str) -> str | None:
    """The typed number with decimal as its only mark, or None where its marks have no single
    meaning. decimal and group are the decimal mark and thousands separator of the box's locale."""
    marks = [character for character in text if character in ".,"]
    if not marks or marks == [decimal]:
        return text
    if len(marks) == 1:
        if marks[0] == group and THOUSANDS.fullmatch(text):
            return None
        return text.replace(marks[0], decimal)
    last = marks[-1]
    thousands, fraction = text, ""
    if marks.count(last) == 1:  # two kinds of mark: the last one is the decimal mark
        thousands, fraction = text.rsplit(last, 1)
        fraction = decimal + fraction
    mark = re.escape(marks[0])
    if not re.fullmatch(rf"[-+]?\d{{1,3}}(?:{mark}\d{{3}})+", thousands):
        return None
    return thousands.replace(marks[0], "") + fraction


class NumberBox(QDoubleSpinBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._earlier = None  # the value before the entry being typed, None between entries
        self.lineEdit().textEdited.connect(self._edited)
        self.editingFinished.connect(self._settled)

    def _edited(self):
        if self._earlier is None:
            self._earlier = self.value()

    def _settled(self):
        self._earlier = None

    def setValue(self, value):
        super().setValue(value)
        self._settled()

    def interpretText(self):
        super().interpretText()
        self._settled()

    def stepBy(self, steps):
        text = self.lineEdit().text()
        if self._plain(text) != text:
            self.interpretText()  # Qt would step from the value before the entry
        super().stepBy(steps)
        self._settled()

    def _parts(self, text):
        """The prefix, the number and the suffix of the box's text."""
        before = self.prefix() if text.startswith(self.prefix()) else ""
        after = self.suffix() if text.endswith(self.suffix()) else ""
        return before, text[len(before) : len(text) - len(after)], after

    def _plain(self, text):
        """The text with the locale's decimal mark and no thousands separator, or None where
        reading() finds no single meaning."""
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
        QTimer.singleShot(HINT_MS, self, lambda: self._show(hint))
        earlier = self.value() if self._earlier is None else self._earlier
        return self.prefix() + self.textFromValue(earlier) + self.suffix()

    def _show(self, hint):
        if self.isVisible():
            QToolTip.showText(self.mapToGlobal(self.rect().bottomLeft()), hint, self)
