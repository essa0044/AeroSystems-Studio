"""Parts shared by the workspaces, so that every page reads the same way.

A page shows its inputs and its answer first. Everything that can wait sits in a Disclosure: a row that opens. It
holds the sources and method behind a result, the assumptions that few people change, and files of one's own. What
a closed row holds stays live, so nothing depends on it being open. A workspace with more than one task has Steps.
"""

from PySide6.QtCore import QEvent, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QBoxLayout,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QStyleOptionComboBox,
    QTabBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .theme import ASSETS, caption, label

SOURCES = "Sources and method"  # the same words on every page, after the result
OWN_DATA = "Use your own data"  # likewise, for files of measurements and computed curves
READING_WIDTH = 860  # pixels; longer lines of small text are hard to follow
SIDE_WIDTH = 350  # the inputs beside a result
BESIDE = 920  # the least width of a page for that, so that the result has room too
NO_LIMIT = 16_777_215  # QWIDGETSIZE_MAX, which PySide6 does not export


class Prose(QLabel):
    """A wrapped paragraph of supporting text, no wider than is easy to read."""

    def __init__(self, text=""):
        super().__init__(text)
        self.setProperty("role", "muted")
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setWordWrap(True)
        self.setMinimumWidth(1)  # a long file name must not widen the page
        self.setMaximumWidth(READING_WIDTH)

    def heightForWidth(self, width):
        # A layout asks for the height at its own width, which can exceed this label's.
        return super().heightForWidth(min(width, self.maximumWidth()))


class Notice(QLabel):
    """A line that is there only while it has something to say: a warning, a refusal or what has just happened.

    Add it to its layout before setting its text. A label without a parent would open as a window of its own.
    """

    def __init__(self, warning=False):
        super().__init__()
        self.setProperty("role", "warning" if warning else "notice")
        self.setTextFormat(Qt.TextFormat.PlainText)  # it can quote a file
        self.setWordWrap(True)
        self.setMinimumWidth(1)
        self.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
            | Qt.TextInteractionFlag.TextSelectableByKeyboard
        )
        self.hide()

    def setText(self, text):
        super().setText(text)
        self.setHidden(not text)

    def clear(self):
        self.setText("")


class Disclosure(QWidget):
    """A titled row with an arrow. It is closed at first, and a hint beside the title can say what it holds."""

    opened = Signal(bool)

    def __init__(self, title, *contents, hint=""):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(10)
        outer.addLayout(row)
        self.toggle = QToolButton()
        self.toggle.setProperty("role", "disclosure")
        self.set_title(title)
        self.toggle.setAccessibleDescription("Shows or hides this section.")
        self.toggle.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.toggle.setIconSize(QSize(12, 12))
        self.toggle.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._show)
        row.addWidget(self.toggle)
        self.hint = label("", "muted")
        self.hint.setTextFormat(Qt.TextFormat.PlainText)
        self.hint.setWordWrap(True)
        self.hint.setMinimumWidth(1)
        row.addWidget(self.hint, 1)
        self.body = QWidget()
        self.box = QVBoxLayout(self.body)
        self.box.setContentsMargins(2, 2, 0, 6)
        self.box.setSpacing(9)
        outer.addWidget(self.body)
        self.set_hint(hint)
        for item in contents:
            self.add(item)
        self._show(False)

    def add(self, item):
        """Put a widget, a layout or a paragraph of text inside, and return it."""
        if isinstance(item, str):
            item = Prose(item)
        if isinstance(item, QWidget):
            self.box.addWidget(item)
        else:
            self.box.addLayout(item)
        return item

    def set_title(self, title):
        self.toggle.setText(title)
        self.toggle.setAccessibleName(title)

    def is_open(self):
        return self.toggle.isChecked()

    def set_open(self, opened=True):
        self.toggle.setChecked(opened)

    def set_hint(self, text):
        self.hint.setText(text)

    def _show(self, opened):
        self.body.setVisible(opened)
        name = "chevron-down.svg" if opened else "chevron-right.svg"
        self.toggle.setIcon(QIcon(str(ASSETS / name)))
        self.opened.emit(opened)


def primary(control, chosen=True):
    """Make a button the page's one green button, or an ordinary one again."""
    control.setProperty("role", "primary" if chosen else "")
    control.style().unpolish(control)
    control.style().polish(control)


def fill_page(widget, fills=True):
    """Let a card with a long table or a chart take the rest of its page. Otherwise it is as tall as its contents."""
    policy = widget.sizePolicy()
    policy.setVerticalPolicy(QSizePolicy.Policy.Expanding if fills else QSizePolicy.Policy.Maximum)
    widget.setSizePolicy(policy)


def in_a_row(*controls):
    """Controls side by side at their own widths, from the left."""
    row = QHBoxLayout()
    for control in controls:
        row.addWidget(control)
    row.addStretch(1)
    return row


def whole_rows(table, most=None):
    """Keep a table as tall as its rows, so that it does not scroll inside the page. With most, that many of them."""
    header, bar = table.verticalHeader(), table.horizontalScrollBar()
    # A header tells of a row's new size before it has it, so the height is set a moment later.
    soon = QTimer(table, singleShot=True, interval=0)

    def fit():
        many = most is not None and header.count() > most
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + (header.sectionPosition(most) if many else header.length())
            + (bar.sizeHint().height() if bar.maximum() else 0)
            + 2 * table.frameWidth()
        )

    soon.timeout.connect(fit)
    for changed in (header.sectionCountChanged, header.sectionResized, bar.rangeChanged):
        changed.connect(lambda *_: soon.start())
    fit()
    return table


def sources(*contents):
    """The closed row in which every page keeps its evidence."""
    return Disclosure(SOURCES, *contents)


def rows(*disclosures):
    """Closed rows under one another, close enough to read as a list."""
    stack = QVBoxLayout()
    stack.setSpacing(1)
    for row in disclosures:
        stack.addWidget(row)
    return stack


class Placed(QWidget):
    """A widget that arranges its parts again when its width changes, or the room that they need."""

    def event(self, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.LayoutRequest):
            self._place()
        return super().event(event)


def least_width(control):
    """The width that a control needs. A list needs room for its longest choice."""
    least = control.minimumSizeHint()
    if not isinstance(control, QComboBox):
        return least.width()
    metrics, option = control.fontMetrics(), QStyleOptionComboBox()
    choices = (control.itemText(index) for index in range(control.count()))
    least.setWidth(max((metrics.horizontalAdvance(choice) for choice in choices), default=0))
    control.initStyleOption(option)
    kind = QStyle.ContentsType.CT_ComboBox
    return control.style().sizeFromContents(kind, option, least, control).width()


class Fields(Placed):
    """Captions over their controls or readings, in as many equal columns as the width allows."""

    def __init__(self, least=170, most=4):
        super().__init__()
        self.least, self.most = least, most  # a column's width, and the number of columns
        self.pairs = []
        self.across = 0
        self.setMinimumWidth(1)  # the columns follow the width, never the other way round
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(12)
        self.grid.setVerticalSpacing(3)

    def add(self, title, control):
        """Add one control or reading under its caption, and return it. A title can be a label of its own."""
        heading = caption(title, control) if isinstance(title, str) else title
        heading.setWordWrap(True)
        if not isinstance(control, QLabel):  # a reading keeps the room that its digits need
            policy = control.sizePolicy()
            policy.setHorizontalPolicy(QSizePolicy.Policy.Ignored)  # so that columns are equal
            control.setSizePolicy(policy)
        self.pairs.append((heading, control))
        self.across = 0
        self._place()
        return control

    def _place(self):
        needs = (least_width(c) for _, c in self.pairs if not isinstance(c, QLabel))
        gap = self.grid.horizontalSpacing()
        columns = (self.width() + gap) // (max([self.least, *needs]) + gap)
        columns = max(1, min(self.most, len(self.pairs), columns))
        if columns == self.across:
            return
        for index in range(max(self.across, columns)):
            self.grid.setColumnStretch(index, int(index < columns))
        self.across = columns
        for index, (heading, control) in enumerate(self.pairs):
            row, column = divmod(index, columns)
            self.grid.removeWidget(heading)
            self.grid.removeWidget(control)
            self.grid.addWidget(heading, 2 * row, column, Qt.AlignmentFlag.AlignBottom)
            self.grid.addWidget(control, 2 * row + 1, column)
            self.grid.setRowMinimumHeight(2 * row + 1, 0)


class Columns(Placed):
    """Inputs beside their result, or above it in a narrow window."""

    def __init__(self, side, main):
        super().__init__()
        self.side = side
        self.setMinimumWidth(1)  # so that the page can become narrower than both columns
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(9)
        self.row.addWidget(side)
        self.row.addWidget(main, 1)
        self._place()

    def _place(self):
        beside = self.width() >= BESIDE
        self.side.setMinimumWidth(SIDE_WIDTH if beside else 0)
        self.side.setMaximumWidth(SIDE_WIDTH if beside else NO_LIMIT)
        self.row.setDirection(
            QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom
        )


class TitleRow(Placed):
    """A card's title with its buttons at the right, or under it where both do not fit.

    A long title takes two lines before that. The tabs of Steps take the place of a title.
    """

    def __init__(self, title, *buttons):
        super().__init__()
        self.setMinimumWidth(1)  # so that the page can become narrower than both
        self.row = QBoxLayout(QBoxLayout.Direction.LeftToRight, self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(9)
        self.heading = label(title, "section") if isinstance(title, str) else title
        if isinstance(self.heading, QLabel):
            self.heading.setWordWrap(True)
        self.row.addWidget(self.heading, 1)
        self.buttons = QHBoxLayout()
        self.buttons.addStretch(1)
        self.row.addLayout(self.buttons)
        for button in buttons:
            self.buttons.addWidget(button)

    def _place(self):
        title, buttons = self.heading.minimumSizeHint().width(), self.buttons.sizeHint().width()
        beside = title + self.row.spacing() + buttons <= self.width()
        self.row.setDirection(
            QBoxLayout.Direction.LeftToRight if beside else QBoxLayout.Direction.TopToBottom
        )


def scrolling(place):
    """Add a page that scrolls to a layout or a stack, and return the page's own layout."""
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    body = QWidget()
    area.setWidget(body)
    page = QVBoxLayout(body)
    page.setContentsMargins(0, 0, 5, 0)
    page.setSpacing(9)
    place.addWidget(area)
    return page


class Steps(QWidget):
    """Tabs for a workspace with more than one task. Each step scrolls on its own."""

    def __init__(self):
        super().__init__()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(8)
        self.bar = QTabBar()
        self.bar.setDrawBase(False)
        self.bar.setExpanding(False)
        self.bar.setUsesScrollButtons(False)
        self.top = TitleRow(self.bar)
        self.buttons = self.top.buttons  # those that belong to every step
        outer.addWidget(self.top)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack, 1)
        self.bar.currentChanged.connect(self.stack.setCurrentIndex)

    def add_step(self, title, tip=""):
        """Add a tab and return the layout of its page."""
        page = scrolling(self.stack)
        self.bar.setTabToolTip(self.bar.addTab(title), tip)
        return page

    def current(self):
        """The title of the step that is showing."""
        return self.bar.tabText(self.bar.currentIndex())

    def show_step(self, title):
        titles = [self.bar.tabText(index) for index in range(self.bar.count())]
        self.bar.setCurrentIndex(titles.index(title))

    def show_step_of(self, widget):
        for index in range(self.stack.count()):
            if self.stack.widget(index).isAncestorOf(widget):
                self.bar.setCurrentIndex(index)


def reveal(widget):
    """Open every row and step around a widget, so that it can be scrolled to and take the focus."""
    parent = widget.parentWidget()
    while parent is not None:
        if isinstance(parent, Disclosure) and parent.body.isAncestorOf(widget):  # not its own arrow
            parent.set_open(True)
        elif isinstance(parent, Steps):
            parent.show_step_of(widget)
        parent = parent.parentWidget()


def scrolling_page(widget):
    """The scroll area that holds a widget, or None."""
    parent = widget.parentWidget()
    while parent is not None and not isinstance(parent, QScrollArea):
        parent = parent.parentWidget()
    return parent


def go_to(widget, *, focus=False, top=False):
    """Show a widget wherever it is on its page. With top, the page scrolls so that the widget comes first."""
    reveal(widget)
    if focus:
        widget.setFocus(Qt.FocusReason.OtherFocusReason)

    def scroll():
        area = scrolling_page(widget)
        if area is None or not widget.isVisible():  # the user has already left the page
            return
        if top:
            area.verticalScrollBar().setValue(widget.mapTo(area.widget(), QPoint()).y() - 8)
        else:
            area.ensureWidgetVisible(widget, 8, 50)

    QTimer.singleShot(0, widget, scroll)  # after Qt lays out what has just been opened
