"""The parts that every workspace is built from: rows that open, notices, fields, columns and steps."""

import gc
import os
import unittest
from contextlib import contextmanager
from itertools import pairwise

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QRect, Qt
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import (
    QAbstractButton,
    QAbstractSpinBox,
    QApplication,
    QComboBox,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QStyle,
    QStyleOptionFrame,
    QStyleOptionViewItem,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from aerostudio import page
from aerostudio.theme import apply_theme, card, label
from tests.fonts import load_fonts


@contextmanager
def themed(app):
    """Studio's own font and styles while a test measures a layout, as the user sees it."""
    load_fonts()  # for a test module that runs alone
    gc.collect()  # the widgets that other tests have left would all be styled as well, which is slow
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    font, palette, style, sheet = app.font(), app.palette(), app.style().name(), app.styleSheet()
    apply_theme(app)
    app.setStyleSheet(app.styleSheet())  # only now do the widgets that exist already take the font
    try:
        yield
    finally:  # leave the shared application as other tests expect it
        app.setStyleSheet(sheet)
        app.setStyle(style)
        app.setPalette(palette)
        app.setFont(font)


def offered(widget):
    """Whether a widget is on its page for the user to find, if only in a closed row or in another step."""
    while not widget.isWindow():
        parent = widget.parentWidget()
        closed = isinstance(parent, page.Disclosure) and widget is parent.body
        if widget.isHidden() and not closed and not isinstance(parent, QStackedWidget):
            return False
        widget = parent
    return True


def open_rows(widget, opened=True):
    """Open every closed row of a page, or close them all."""
    for row in widget.findChildren(page.Disclosure):
        row.set_open(opened)


def squeezed(widget):
    """The visible controls and unwrapped texts that are narrower than what they show."""
    cramped = []
    for kind in (QAbstractButton, QAbstractSpinBox, QComboBox, QLabel):
        for child in widget.findChildren(kind):
            wraps = isinstance(child, QLabel) and (child.wordWrap() or not child.text())
            needed = min(child.minimumSizeHint().width(), child.maximumWidth())
            if child.isVisible() and not wraps and child.width() < needed:
                name = child.text() if hasattr(child, "text") else child.accessibleName()
                cramped.append((name or child.accessibleName(), child.width(), needed))
    return cramped


def cut_texts(widget):
    """The visible wrapped texts that are lower than their lines."""
    return [
        (child.text(), child.height(), child.heightForWidth(child.width()))
        for child in widget.findChildren(QLabel)
        if child.isVisible() and child.wordWrap() and child.text()
        if child.height() < child.heightForWidth(child.width())
    ]


def cut_hints(widget):
    """The visible fields that are narrower than the text they show while they are empty."""
    return [
        (field.placeholderText(), field.width())
        for field in widget.findChildren(QLineEdit)
        if field.isVisible() and not field.text()
        # the frame, the padding of the style sheet and Qt's own margin of 2 pixels on each side
        if field.fontMetrics().horizontalAdvance(field.placeholderText()) + 4
        > field.style()
        .subElementRect(QStyle.SubElement.SE_LineEditContents, option(field), field)
        .width()
    ]


def option(field):
    """How a field asks its style to draw it."""
    panel = QStyleOptionFrame()
    field.initStyleOption(panel)
    return panel


def empty_rows(widget):
    """The titles of the open rows with nothing in them: no text, nothing to use and no table with a line."""

    def says(part):
        if isinstance(part, QLabel):
            return bool(part.text())
        if isinstance(part, QTableView):
            return part.model().rowCount() > 0
        return part.focusPolicy() != Qt.FocusPolicy.NoFocus

    return [
        row.toggle.text()
        for row in widget.findChildren(page.Disclosure)
        if row.body.isVisible()
        and not any(says(part) for part in row.body.findChildren(QWidget) if part.isVisible())
    ]


def cut_tables(widget):
    """The visible tables of a set height that cut the last row they show."""
    cut = []
    for table in widget.findChildren(QTableView):
        if table.isVisible() and table.minimumHeight() == table.maximumHeight():
            room = table.viewport().height()
            last = table.rowAt(room - 1)
            if last >= 0 and table.rowViewportPosition(last) + table.rowHeight(last) > room:
                cut.append((table.accessibleName(), last + 1))
    return cut


def cut_cells(widget):
    """The cells and headers of the visible tables with less room than their text needs: whose, what, room and need."""
    cut = []
    for table in widget.findChildren(QTableView):
        if not table.isVisible():
            continue
        name, model, header = table.accessibleName(), table.model(), table.horizontalHeader()
        option, line = QStyleOptionViewItem(), int(table.showGrid())
        table.initViewItemOption(option)
        for column in range(model.columnCount()):
            if table.isColumnHidden(column):
                continue
            room, need = header.sectionSize(column), header.sectionSizeFromContents(column).width()
            title = model.headerData(column, Qt.Orientation.Horizontal, Qt.ItemDataRole.DisplayRole)
            if header.isVisible() and need > room:
                cut.append((name, title, room, need))
            for row in range(model.rowCount()):
                index = model.index(row, column)
                across = range(column, column + table.columnSpan(row, column))
                width = sum(table.columnWidth(each) for each in across) - line
                height = table.rowHeight(row) - line
                option.rect = QRect(0, 0, width, height)
                need = table.itemDelegateForIndex(index).sizeHint(option, index)
                if index.data() and (need.width() > width or need.height() > height):
                    cut.append((name, index.data(), (width, height), need.toTuple()))
    return cut


def tab_stops(widget):
    """What Tab visits in a widget, in its order."""
    stops, stop = [], widget.nextInFocusChain()
    while stop is not widget:
        if stop.isVisible() and widget.isAncestorOf(stop) and stop.isEnabled():
            if stop.focusPolicy() & Qt.FocusPolicy.TabFocus and stop.focusProxy() is None:
                stops.append(stop)
        stop = stop.nextInFocusChain()
    return stops


def tab_jumps(widget):
    """Where Tab goes back up a page, and not on to what stands below or beside, or comes back to a part of the page
    that it had left: from what, and to what."""
    for area in widget.findChildren(QScrollArea):
        area.verticalScrollBar().setValue(
            0
        )  # else the way into a page that is scrolled down goes up
    jumps, left = [], set()
    for last, stop in pairwise(tab_stops(widget)):
        above, below = (QRect(part.mapTo(widget, QPoint()), part.size()) for part in (last, stop))
        back_up = below.center().y() < above.top() and below.left() < above.right()
        around = holders(stop)
        left |= holders(last) - around
        if back_up or left & around:
            jumps.append(tuple(part.accessibleName() or part.text() for part in (last, stop)))
            left -= around
    return jumps


def holders(widget):
    """Every widget around this one, up to its window."""
    around = set()
    while (widget := widget.parentWidget()) is not None:
        around.add(widget)
    return around


def tab_traps(widget):
    """The tables and text boxes that Tab cannot leave, and the frames of pages that it stops at without a sign."""
    tables = (part for part in widget.findChildren(QTableView) if part.tabKeyNavigation())
    boxes = (part for part in widget.findChildren(QPlainTextEdit) if not part.tabChangesFocus())
    areas = widget.findChildren(QScrollArea)
    frames = (part for part in areas if part.focusPolicy() & Qt.FocusPolicy.TabFocus)
    return [part.accessibleName() or type(part).__name__ for part in (*tables, *boxes, *frames)]


class PageTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def window(self, *widgets, size=(700, 500)):
        window = QWidget()
        layout = QVBoxLayout(window)
        for widget in widgets:
            layout.addWidget(widget)
        self.addCleanup(window.deleteLater)
        window.resize(*size)
        window.show()
        self.settle()
        return window

    def settle(self):
        for _ in range(3):  # a new width reaches the page through one layout after another
            self.app.processEvents()


class WindowHeightTests(PageTestCase):
    def test_a_window_is_as_high_as_what_it_shows_or_as_the_user_made_it(self):
        text, row = page.Prose("Short."), page.sources("A long text to read once. " * 20)
        window = self.window(text, row, size=(300, 120))
        page.fit_window(window)
        window.hide()  # as a window is while its parts are made
        window.show()
        self.settle()
        own = window.height()
        heights = [own]
        for change in (row.set_open, lambda: text.setText("A longer text. " * 20)):
            change()
            self.settle()
            heights.append(window.height())
            self.assertEqual(cut_texts(window), [])
        self.assertEqual(heights, sorted(set(heights)))
        text.setText("Short.")
        row.set_open(False)
        self.settle()
        self.assertEqual(window.height(), own)
        window.windowHandle().resize(300, own + 150)  # as from the user, by the system
        for _ in range(200):  # a display server takes a moment to answer
            if window.height() == own + 150:
                break
            QTest.qWait(10)
        self.assertEqual(window.height(), own + 150)
        for opened in (True, False):
            row.set_open(opened)
            self.settle()
            self.assertGreaterEqual(window.height(), own + 150)
        self.assertEqual(window.height(), own + 150)


class DisclosureTests(PageTestCase):
    def test_a_row_is_closed_until_it_is_clicked_or_opened_from_the_keyboard(self):
        inside = QPushButton("Inside")
        row = page.Disclosure("Assumed masses", inside, hint="1.05 kg")
        self.window(row)
        changes = QSignalSpy(row.opened)
        self.assertEqual((row.toggle.text(), row.hint.text()), ("Assumed masses", "1.05 kg"))
        self.assertEqual(row.toggle.accessibleName(), "Assumed masses")
        self.assertFalse(row.is_open() or inside.isVisible())
        self.assertTrue(offered(inside))
        closed = row.toggle.icon().cacheKey()
        QTest.mouseClick(row.toggle, Qt.LeftButton)
        self.assertTrue(row.is_open() and inside.isVisible())
        self.assertNotEqual(row.toggle.icon().cacheKey(), closed)
        row.toggle.setFocus()
        QTest.keyClick(row.toggle, Qt.Key_Space)
        self.assertFalse(row.is_open() or inside.isVisible())
        self.assertEqual([changes.at(i)[0] for i in range(changes.count())], [True, False])

    def test_a_row_takes_text_widgets_and_layouts(self):
        first, second = QPushButton("First"), QPushButton("Second")
        row = page.sources("A method in one sentence.", first)
        self.assertEqual(row.toggle.text(), "Sources and method")
        pair = row.add(page.in_a_row(second))
        self.assertIs(pair.itemAt(0).widget(), second)
        text = row.box.itemAt(0).widget()
        self.assertIsInstance(text, page.Prose)
        self.assertEqual(text.text(), "A method in one sentence.")
        self.window(row)
        row.set_open()
        self.assertTrue(all(item.isVisible() for item in (text, first, second)))
        row.set_title("Another title")
        self.assertEqual(row.toggle.accessibleName(), "Another title")

    def test_a_title_without_a_hint_has_the_whole_row(self):
        row = page.Disclosure("Compare with a saved configuration")
        window = self.window(row)
        margins = window.layout().contentsMargins()
        window.resize(row.toggle.sizeHint().width() + margins.left() + margins.right(), 100)
        self.settle()
        self.assertTrue(row.hint.isHidden())
        self.assertEqual(squeezed(window), [])
        self.assertEqual(row.toggle.x(), 0)
        window.resize(500, 100)
        self.settle()
        self.assertEqual(row.toggle.x(), 0)  # it stays at the left
        row.set_hint("two notes")
        self.settle()
        self.assertTrue(row.hint.isVisible())
        self.assertGreaterEqual(row.hint.x(), row.toggle.geometry().right())

    def test_a_hidden_row_is_not_on_offer(self):
        inside = QPushButton("Inside")
        row = page.Disclosure("Fit", inside)
        holder = QWidget()
        holder.setLayout(page.rows(row, page.Disclosure("Battery")))
        self.window(holder)
        self.assertTrue(offered(inside))
        row.hide()
        self.assertFalse(offered(inside))


class TextTests(PageTestCase):
    def test_a_notice_is_there_only_while_it_says_something(self):
        for warning, role in ((False, "notice"), (True, "warning")):
            with self.subTest(role=role):
                notice = page.Notice(warning)
                self.window(notice)
                self.assertTrue(notice.isHidden())
                notice.setText("The pack is <b>empty</b>.")
                self.assertTrue(notice.isVisible())
                self.assertEqual(notice.textFormat(), Qt.PlainText)  # it can quote a file
                self.assertEqual(notice.property("role"), role)
                notice.clear()
                self.assertTrue(notice.isHidden())

    def test_a_paragraph_stays_easy_to_read_in_a_wide_window(self):
        text = page.Prose("word " * 120)
        self.window(text, size=(1600, 400))
        self.assertEqual(text.width(), page.READING_WIDTH)
        # The layout asks at its own width. An answer for that width would cut off the last lines.
        self.assertEqual(text.heightForWidth(1600), text.heightForWidth(page.READING_WIDTH))
        self.assertGreater(text.heightForWidth(400), text.heightForWidth(page.READING_WIDTH))


class CardTests(PageTestCase):
    def test_one_button_at_a_time_is_green(self):
        self.enterContext(themed(self.app))
        chosen = QPushButton("Next")
        chosen.setFocusPolicy(Qt.NoFocus)  # a focus ring would change the picture as well
        self.window(chosen)
        before = chosen.grab().toImage()
        page.primary(chosen)
        self.assertEqual(chosen.property("role"), "primary")
        self.assertNotEqual(chosen.grab().toImage(), before)  # the new style shows at once
        page.primary(chosen, False)
        self.assertEqual(chosen.grab().toImage(), before)

    def test_a_long_title_takes_two_lines_rather_than_push_its_buttons_out(self):
        actions = [QPushButton("Export bundle…"), QPushButton("Export PDF…")]
        row = page.TitleRow("Differences and improvements", *actions)
        self.assertEqual(row.heading.property("role"), "section")
        window = self.window(row, size=(900, 200))
        one_line = row.heading.heightForWidth(row.heading.width())
        buttons = sum(a.sizeHint().width() for a in actions)
        for width, lines, beside in ((160, 2, True), (40, 1, False), (900, 1, True)):
            with self.subTest(width=width):
                window.resize(buttons + width, 200)
                self.settle()
                high = row.heading.heightForWidth(row.heading.width())
                self.assertAlmostEqual(high / one_line, lines, delta=0.2)
                self.assertEqual(actions[0].y() < row.heading.geometry().bottom(), beside)
                self.assertEqual(actions[1].geometry().right(), row.rect().right())
                self.assertEqual(squeezed(row), [])
        own = label("A label of the page", "section")
        self.assertIs(page.TitleRow(own).heading, own)

    def test_a_card_is_as_tall_as_its_contents_until_it_has_a_chart_to_show(self):
        frame, column = card()
        column.addWidget(QLabel("Run the scenario to see a chart."))
        holder = QWidget()
        layout = page.scrolling(QVBoxLayout(holder))
        layout.addWidget(frame, 1)
        layout.addStretch()
        page.fill_page(frame, False)
        self.window(holder, size=(700, 600))
        self.assertIsInstance(page.scrolling_page(frame), QScrollArea)
        self.assertLess(frame.height(), 120)
        page.fill_page(frame)
        self.settle()
        self.assertGreater(frame.height(), 500)


class TableTests(PageTestCase):
    def table(self, rows, most=None):
        table = page.whole_rows(QTableWidget(0, 3), most)
        table.setAccessibleName("Lines")
        window = self.window(table)
        window.layout().addStretch(1)
        self.fill(table, rows)
        return window, table

    def fill(self, table, rows):
        table.setRowCount(rows)
        for row in range(rows):
            table.setItem(
                row, 1, QTableWidgetItem("the aircraft turns into the wind on every line")
            )
        self.settle()

    def test_a_table_is_as_tall_as_its_rows(self):
        window, table = self.table(4)
        four = table.height()
        self.assertEqual(table.verticalScrollBar().maximum(), 0)
        window.resize(
            250, 500
        )  # too narrow for three columns, so a scroll bar takes some of the height
        self.settle()
        self.assertGreater(table.horizontalScrollBar().maximum(), 0)
        self.assertGreater(table.height(), four)
        self.assertEqual(table.verticalScrollBar().maximum(), 0)
        self.assertEqual(cut_tables(window), [])
        self.fill(table, 1)
        self.assertLess(table.height(), four)

    def test_a_table_follows_its_rows_as_their_text_wraps(self):
        window, table = self.table(3)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        heights = []
        for width in (1000, 300):
            window.resize(width, 500)
            self.settle()
            table.resizeRowsToContents()
            self.settle()
            heights.append(table.height())
            self.assertEqual(table.verticalScrollBar().maximum(), 0)
        self.assertGreater(heights[1], heights[0])

    def test_a_long_table_shows_its_first_rows_and_scrolls(self):
        window, table = self.table(20, most=5)
        room = table.viewport().height()
        self.assertEqual(table.rowViewportPosition(5), room)
        self.assertGreater(table.verticalScrollBar().maximum(), 0)
        self.assertEqual(cut_tables(window), [])
        table.setFixedHeight(table.height() - 5)
        self.settle()
        self.assertEqual(cut_tables(window), [("Lines", 5)])

    def test_wrapped_rows_show_every_line_of_their_text_with_room_around_it(self):
        table = QTableWidget(2, 1)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        for row, text in enumerate(("Short", "Measured between two runs in the tunnel. " * 5)):
            table.setItem(row, 0, QTableWidgetItem(text))
        page.whole_rows(page.wrapped_rows(table))
        window = self.window(table, size=(300, 600))
        line = table.fontMetrics().lineSpacing()
        for width in (300, 500):
            with self.subTest(width=width):
                window.resize(width, 600)
                self.settle()
                text = table.item(1, 0).text()
                lines = table.fontMetrics().horizontalAdvance(text) / table.columnWidth(0)
                self.assertGreater(table.rowHeight(1), lines * line + 8)
                self.assertGreater(table.rowHeight(0), line + 8)
                self.assertEqual(table.verticalScrollBar().maximum(), 0)
                self.assertEqual(cut_tables(window), [])

    def test_no_scroll_bar_comes_and_goes_beside_wrapped_rows(self):
        """The bar takes room from the columns, so their text wraps anew and the bar may go again, without end."""
        for most, scrolls in ((None, False), (14, False), (10, True)):
            with self.subTest(most=most):
                table = QTableWidget(14, 2)
                table.setAccessibleName("Ranking")
                table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
                for row in range(14):
                    for column, text in enumerate(("Bay fan and its cooling ", "Bus voltage ")):
                        table.setItem(row, column, QTableWidgetItem(text * (1 + row % 4)))
                page.whole_rows(page.wrapped_rows(table), most)
                window = self.window(table, size=(700, 900))
                self.settle()
                wide, seen = table.height(), set()
                for width in range(700, 300, -20):
                    window.resize(width, 900)
                    for _ in range(4):
                        self.app.processEvents()
                        seen.add(table.verticalScrollBar().isVisible())
                self.assertEqual(seen, {scrolls})
                self.assertGreater(table.height(), wide)

    def test_a_column_is_as_wide_as_its_longest_word_and_the_others_share_the_rest(self):
        table = QTableWidget(1, 4)
        table.setAccessibleName("Checks")
        table.setHorizontalHeaderLabels(["File", "Check", "Found", "Hidden"])
        table.setColumnHidden(3, True)
        page.wrapped_rows(page.text_columns(table, (1, 2, 3)))
        window = self.window(table, size=(900, 200))

        def fill(*texts):
            for column, text in enumerate(texts):
                table.setItem(0, column, QTableWidgetItem(text))
            self.settle()

        def sizes(room):
            """The widths of the two columns when they have this much room together."""
            window.resize(others + room, 200)
            self.settle()
            self.assertEqual(cut_cells(window), [])
            return [table.columnWidth(1), table.columnWidth(2)]

        name = "a_name_without_any_space_that_is_long"
        fill("s1.zip", name, "38.8 and 39.1", "nowhere")
        others = window.width() - table.columnWidth(1) - table.columnWidth(2)
        word = table.fontMetrics().horizontalAdvance(
            name
        )  # which each platform's font makes different
        self.assertAlmostEqual(*sizes(3 * word), delta=1)  # there is room, so they are equal
        shared, narrow = sizes(word + 160), sizes(word)
        self.assertGreater(shared[0], shared[1])
        self.assertGreater(shared[1], 110)
        self.assertEqual(narrow, [shared[0], 110])
        self.assertGreater(table.horizontalScrollBar().maximum(), 0)
        fill("s1.zip", "short", "38.8")
        sizes(word + 160)
        self.assertEqual(table.horizontalScrollBar().maximum(), 0)
        self.assertEqual(cut_cells(window), [])


class KeyboardTests(PageTestCase):
    def test_tab_leaves_a_table_and_the_arrow_keys_move_in_it(self):
        table, after = page.read_only(QTableWidget(3, 2)), QPushButton("After")
        table.setAccessibleName("Legs")
        table.setCurrentCell(0, 0)
        window = self.window(table, after)
        self.assertEqual(tab_traps(window), [])
        table.setFocus()
        for key, cell in ((Qt.Key.Key_Down, (1, 0)), (Qt.Key.Key_Right, (1, 1))):
            QTest.keyClick(table, key)
            self.assertEqual((table.currentRow(), table.currentColumn()), cell)
        QTest.keyClick(table, Qt.Key.Key_F2)  # which opens a cell that can be filled in
        self.assertEqual(table.state(), QTableWidget.State.NoState)
        QTest.keyClick(table, Qt.Key.Key_Tab)
        self.assertIs(window.focusWidget(), after)
        QTest.keyClick(after, Qt.Key.Key_Backtab)
        self.assertIs(window.focusWidget(), table)
        table.setTabKeyNavigation(True)  # as Qt makes it
        window.layout().addWidget(QScrollArea())  # likewise
        self.assertEqual(tab_traps(window), ["Legs", "QScrollArea"])
        QTest.keyClick(table, Qt.Key.Key_Tab)
        self.assertIs(window.focusWidget(), table)

    def test_tab_visits_the_parts_of_a_page_in_the_order_asked_for(self):
        names = ("Guide", "Results", "First", "Compare", "Below")
        guide, results, first, compare, below = (QPushButton(name) for name in names)
        count = QSpinBox()
        count.setAccessibleName("Samples")
        numbers, layout = card()
        layout.addWidget(count)
        layout.addWidget(compare)
        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setDirection(QVBoxLayout.Direction.BottomToTop)  # so the last to be made is the top
        for part in (results, numbers, first):
            layout.addWidget(part)
        window = self.window(guide, body, below)
        self.assertEqual(tab_stops(window), [guide, results, count, compare, first, below])
        self.assertEqual(tab_jumps(window), [("Results", "Samples"), ("Compare", "First")])
        page.tab_order(first, numbers, results)
        self.assertEqual(tab_stops(window), [guide, first, count, compare, results, below])
        self.assertEqual(tab_jumps(window), [])
        page.tab_order(first, compare, numbers)  # one part of a card can come before the rest of it
        self.assertEqual(tab_stops(window), [guide, first, compare, count, results, below])


class FieldsTests(PageTestCase):
    def test_the_columns_follow_the_width_and_stay_equal(self):
        fields = page.Fields(least=150, most=3)
        controls = [fields.add(f"Field {i}", QSpinBox()) for i in range(5)]
        controls[0].setSuffix(" a much longer unit")
        window = self.window(fields, size=(900, 300))
        for width, columns in ((900, 3), (380, 2), (200, 1), (1500, 3)):
            with self.subTest(width=width):
                window.resize(width, 400)
                self.settle()
                tops = [control.y() for control in controls]
                self.assertEqual(tops.count(tops[0]), columns)
                self.assertEqual(squeezed(fields), [])
                self.assertLessEqual(max(c.width() for c in controls[:columns]), width)
                spread = [control.width() for control in controls[:columns]]
                self.assertLessEqual(max(spread) - min(spread), 1)

    def test_a_list_gets_the_room_of_its_longest_choice(self):
        fields = page.Fields(least=100)
        choice = QComboBox()
        choice.addItems(["Range", "The longest endurance at its own airspeed"])
        choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        choice.setMinimumContentsLength(4)  # by itself, such a list hides the end of a long choice
        fields.add("Optimise for", choice)
        beside = fields.add("Values", QSpinBox())
        longest = choice.fontMetrics().horizontalAdvance(choice.itemText(1))
        window = self.window(fields, size=(400, 200))
        for width, same_row in ((400, False), (1200, True)):
            with self.subTest(width=width):
                window.resize(width, 200)
                self.settle()
                self.assertEqual(choice.y() == beside.y(), same_row)
                self.assertGreater(choice.width(), longest)

    def test_a_reading_can_bring_its_own_caption(self):
        fields = page.Fields(least=100, most=4)
        heading, reading = label("Endurance", "muted"), label("22.4 min", "metric")
        self.assertIs(fields.add(heading, reading), reading)
        self.window(fields)
        self.assertLess(heading.y(), reading.y())
        self.assertGreaterEqual(reading.width(), reading.sizeHint().width())

    def test_a_control_that_cannot_be_used_goes_with_its_caption_and_leaves_no_gap(self):
        fields = page.Fields(least=100)
        mode, band, gust, seed = (
            fields.add(title, QSpinBox()) for title in ("Mode", "Band", "Gust", "Seed")
        )
        page.usable(gust, False)  # before the page is shown
        self.window(fields, size=(700, 200))
        captions = {heading.text(): heading for heading, _ in fields.pairs}

        def places():
            self.settle()
            for heading, control in fields.pairs:
                self.assertEqual(offered(heading), offered(control), heading.text())
            return [control.x() for control in (mode, band, gust, seed) if offered(control)]

        three = places()
        self.assertEqual(three, sorted(three))
        self.assertFalse(offered(gust) or gust.isEnabled())
        self.assertEqual(captions["Seed"].x(), seed.x())
        page.usable(band, False)
        two = places()
        self.assertEqual(two[-1], seed.x())
        self.assertLess(seed.x() - mode.geometry().right(), 20)  # beside the first now
        for control in (band, gust):
            page.usable(control, True)
        four = places()
        self.assertEqual(len(four), 4)
        self.assertTrue(gust.isEnabled())
        self.assertEqual(four, sorted(four))  # each in its own place again


class ColumnsTests(PageTestCase):
    def test_the_inputs_move_above_the_result_in_a_narrow_window(self):
        side, main = QPushButton("Inputs"), QPushButton("Result")
        columns = page.Columns(side, main)
        window = self.window(columns, size=(1100, 400))
        self.assertEqual(side.width(), page.SIDE_WIDTH)
        self.assertGreater(main.x(), side.x())
        self.assertEqual(main.y(), side.y())
        window.resize(600, 400)
        self.settle()
        self.assertGreater(main.y(), side.y())
        self.assertEqual(main.x(), side.x())
        self.assertGreater(side.width(), page.SIDE_WIDTH)


class StepsTests(PageTestCase):
    def setUp(self):
        self.steps = page.Steps()
        self.first, self.second = QPushButton("First"), QPushButton("Second")
        self.row = page.Disclosure("Limits", self.second)
        one = self.steps.add_step("Wing", "The wing alone")
        one.addWidget(self.first)
        two = self.steps.add_step("Endurance")
        spacer = QWidget()
        spacer.setFixedHeight(1200)
        two.addWidget(spacer)
        two.addWidget(self.row)
        two.addStretch(1)
        self.page = self.window(self.steps)

    def test_a_tab_shows_its_step(self):
        self.assertEqual(self.steps.current(), "Wing")
        self.assertEqual(self.steps.bar.tabToolTip(0), "The wing alone")
        self.assertTrue(self.first.isVisible())
        QTest.mouseClick(self.steps.bar, Qt.LeftButton, pos=self.steps.bar.tabRect(1).center())
        self.assertEqual(self.steps.current(), "Endurance")
        self.assertFalse(self.first.isVisible())
        self.assertTrue(offered(self.first))
        self.steps.show_step("Wing")
        self.assertTrue(self.first.isVisible())

    def test_the_actions_go_under_the_tabs_where_both_do_not_fit(self):
        action = QPushButton("Save the experiment…")
        self.steps.buttons.addWidget(action)
        for width, beside in ((700, True), (200, False), (700, True)):
            with self.subTest(width=width):
                self.page.resize(width, 500)
                self.settle()
                self.assertEqual(action.y() < self.steps.bar.geometry().bottom(), beside)
                self.assertEqual(action.geometry().right(), self.steps.top.rect().right())
                self.assertEqual(squeezed(self.steps), [])

    def test_go_to_opens_the_step_and_the_row_and_scrolls_there(self):
        page.go_to(self.second, focus=True)
        self.assertEqual(self.steps.current(), "Endurance")
        self.assertTrue(self.row.is_open())
        self.settle()
        self.assertIs(self.page.focusWidget(), self.second)
        area = page.scrolling_page(self.second)
        self.assertIsInstance(area, QScrollArea)
        self.assertGreater(area.verticalScrollBar().value(), 0)
        self.assertFalse(self.second.visibleRegion().isEmpty())
        self.steps.show_step_of(self.first)
        self.assertEqual(self.steps.current(), "Wing")

    def test_go_to_a_row_does_not_open_it(self):
        page.go_to(self.row.toggle, focus=True)
        self.settle()
        self.assertEqual(self.steps.current(), "Endurance")
        self.assertIs(self.page.focusWidget(), self.row.toggle)
        self.assertFalse(self.row.is_open())

    def test_go_to_can_put_the_widget_at_the_top(self):
        tail = QWidget()
        tail.setFixedHeight(1200)
        self.row.add(tail)
        page.go_to(self.second, top=True)
        self.settle()
        area = page.scrolling_page(self.second)
        top = self.second.mapTo(area.viewport(), self.second.rect().topLeft()).y()
        self.assertEqual(top, 8)

    def test_go_to_leaves_a_page_alone_that_the_user_has_left(self):
        page.go_to(self.second)
        self.steps.show_step("Wing")  # before Qt has laid out what was opened
        self.settle()
        self.steps.show_step("Endurance")
        self.settle()
        self.assertEqual(page.scrolling_page(self.second).verticalScrollBar().value(), 0)

    def test_a_widget_outside_a_scrolling_page_only_takes_the_focus(self):
        plain = QPushButton("Plain")
        window = self.window(plain)
        self.assertIsNone(page.scrolling_page(plain))
        page.go_to(plain, focus=True)
        self.settle()
        self.assertIs(window.focusWidget(), plain)


if __name__ == "__main__":
    unittest.main()
