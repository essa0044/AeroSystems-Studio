"""The controls of the Sandbox page: sliders that say what they are set to, and a grid that flows."""

from PySide6.QtCore import QSignalBlocker, Qt, Signal
from PySide6.QtWidgets import QGridLayout, QHBoxLayout, QSizePolicy, QSlider, QVBoxLayout, QWidget

from .page import Placed
from .theme import label


class Dial(QWidget):
    """A slider under its name and, in words and units, what it is set to."""

    moved = Signal(float)  # by the person; put() says nothing

    def __init__(self, title, least, most, step, say, tip=""):
        super().__init__()
        self.say, self.value = say, least
        whole = QVBoxLayout(self)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(1)
        top = QHBoxLayout()
        top.setSpacing(6)
        whole.addLayout(top)
        self.title, self.reading = label(title, "muted"), label()
        top.addWidget(self.title)
        top.addWidget(self.reading)
        top.addStretch(1)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName(title)
        self.title.setBuddy(self.slider)
        whole.addWidget(self.slider)
        self.setToolTip(tip)
        self.set_range(least, most, step)
        self.slider.valueChanged.connect(self._slide)

    def set_range(self, least, most, step):
        self.least, self.step = least, step
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, round((most - least) / step))
            self.slider.setPageStep(max(1, self.slider.maximum() // 10))
        self.put(self.value)

    def put(self, value):
        """Show a value that the program has chosen, unless the person has the slider in hand."""
        if self.slider.isSliderDown():
            return
        with QSignalBlocker(self.slider):
            self.slider.setValue(round((value - self.least) / self.step))
        self._tell(value)

    def refresh(self):
        """Say the value again, as in other units."""
        self._tell(self.value)

    def _slide(self, index):
        self._tell(self.least + index * self.step)
        self.moved.emit(self.value)

    def _tell(self, value):
        self.value = value
        text = self.say(value)
        if text != self.reading.text():
            self.reading.setText(text)
            self.slider.setAccessibleDescription(text)


class Flow(Placed):
    """Widgets of one width, in as many columns as there is room for."""

    def __init__(self, least, most=4):
        super().__init__()
        self.least, self.most = least, most
        self.parts, self.arranged = [], None
        self.setMinimumWidth(1)  # the columns follow the width, never the other way round
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(8)

    def add(self, part):
        policy = part.sizePolicy()
        policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)  # so that columns are equal
        part.setSizePolicy(policy)
        self.parts.append(part)
        self.arranged = None
        self._place()
        return part

    def show_only(self, wanted):
        """Leave out the parts that have no use at the moment."""
        for part in self.parts:
            part.setVisible(part in wanted)
        self._place()

    def _place(self):
        shown = [part for part in self.parts if not part.isHidden() or part.parent() is not self]
        gap = self.grid.horizontalSpacing()
        needs = max([self.least, *(part.minimumSizeHint().width() for part in shown)])
        columns = max(1, min(self.most, (self.width() + gap) // (needs + gap)))
        if (columns, shown) == self.arranged:
            return
        self.arranged = columns, shown
        for part in self.parts:
            self.grid.removeWidget(part)
        for index in range(self.most):
            self.grid.setColumnStretch(index, int(index < columns))
        for index, part in enumerate(shown):
            self.grid.addWidget(part, *divmod(index, columns))
