"""Axes shared by Studio's hand-painted charts (review finding SHELL-09).

A chart keeps its own data, marks and interactions and takes everything around them from here: round
tick values and their labels, a plot rectangle with room for those labels, the grid, plot frame and zero
line, axis titles with units, the empty-state message, and the colours from theme.py.

Tick rule: an axis is ticked at the multiples of the smallest step of 1, 2 or 5 × 10^n that puts at most
a given number of ticks inside its range, and that number follows the axis length in pixels. The axis
range itself is the chart's padded data range, so a time axis still ends where the run ends.
"""

import math
from dataclasses import dataclass, replace

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from .theme import CHART, sized_font

PAD = 10  # between the widget edge and any text
TOP = 6  # above the first row of text
ROW_GAP = 6  # between rows of text above the plot
PLOT_GAP = 3  # between the last row of text and the top tick label, half a line above the plot
LABEL_GAP = 5  # between the tick labels and the plot frame
RIGHT = 16  # right of the plot, so the last x label can centre on its tick
MARK = 24  # width of a legend entry's symbol
X_SPACING = 80  # least room for each labelled tick across the plot, in pixels
Y_SPACING = 40  # and up the plot
_STEPS = (1, 2, 5)


def _decimals_of(value):
    return len(f"{abs(value):.6f}".rstrip("0").split(".")[1])


def _ticks(lo, hi, most):
    """Ticks and the decimals their step needs; see nice_ticks."""
    if not (math.isfinite(lo) and math.isfinite(hi) and math.isfinite(hi - lo)):
        return (), 0
    lo, hi = min(lo, hi), max(lo, hi)
    if hi - lo <= 1e-12 * max(abs(lo), abs(hi)):  # no wider than the float resolution
        return (float(lo),), _decimals_of(lo)
    most = max(2, int(most))
    exponent = math.floor(math.log10((hi - lo) / most))
    while True:
        for multiple in _STEPS:
            step = multiple * 10.0**exponent
            first, last = math.ceil(lo / step - 1e-9), math.floor(hi / step + 1e-9)
            if last - first + 1 <= most:
                # Integer arithmetic, then one rounding, so 3 x 10^-6 is exactly the float 3e-06.
                values = (
                    k * multiple * 10**exponent if exponent >= 0 else k * multiple / 10**-exponent
                    for k in range(first, last + 1)
                )
                return tuple(float(value) for value in values), max(0, -exponent)
        exponent += 1


def nice_ticks(lo, hi, most=6):
    """Round tick values in [lo, hi], for an axis that shows at most `most` of them (two at least).

    They are the multiples of the smallest step of 1, 2 or 5 × 10^n that gives no more than `most`.
    Equal ends give one tick at that value, and ends that are not finite give none.
    """
    return list(_ticks(lo, hi, most)[0])


def tick_label(value, decimals, plus=False):
    """One tick label with thousands separators. Like theme.signed it never shows a negative zero and writes
    a hyphen-minus; with plus, positive values carry "+" as signed readouts do."""
    value = round(value, decimals) or 0.0
    sign = "-" if value < 0 else "+" if plus and value > 0 else ""
    return f"{sign}{abs(value):,.{decimals}f}"


def tick_labels(ticks, plus=False):
    """Labels for one axis, all with the decimals its step needs."""
    if not ticks:
        return []
    if len(ticks) == 1:
        decimals = _decimals_of(ticks[0])
    else:
        decimals = max(0, -math.floor(math.log10(ticks[1] - ticks[0]) + 1e-9))
    return [tick_label(value, decimals, plus) for value in ticks]


def padded(lo, hi, fraction=0.07, minimum=0.0):
    """lo to hi widened about its middle to span at least `minimum`, then by `fraction` of the span at each end."""
    lo, hi = min(lo, hi), max(lo, hi)
    if hi - lo < minimum:
        middle = (lo + hi) / 2
        lo, hi = middle - minimum / 2, middle + minimum / 2
    pad = (hi - lo) * fraction
    return lo - pad, hi + pad


@dataclass(frozen=True)
class Axis:
    """An axis range in data units with its title, which names the unit: "Time (min)".

    Its ticks and label decimals are set when a chart is laid out, because they follow the plot size.
    """

    lo: float
    hi: float
    title: str
    plus: bool = False  # positive tick labels carry "+", as for a signed error
    inverted: bool = False  # values grow down the chart, as a beam's downward deflection
    ticks: tuple = ()
    decimals: int = 0

    def label(self, value):
        return tick_label(value, self.decimals, self.plus)

    def fraction(self, value):
        return (value - self.lo) / (self.hi - self.lo)


def _fitted(axis, length, spacing):
    """The axis ticked for a plot `length` pixels long, with an empty or broken range widened to one unit."""
    lo, hi = axis.lo, axis.hi
    if not (math.isfinite(lo) and math.isfinite(hi) and hi > lo):
        middle = lo if math.isfinite(lo) else 0.0
        lo, hi = middle - 0.5, middle + 0.5
    ticks, decimals = _ticks(lo, hi, int(length // spacing) + 1)
    return replace(axis, lo=lo, hi=hi, ticks=ticks, decimals=decimals)


@dataclass(frozen=True)
class Frame:
    """A laid-out chart: the widget area, the plot rectangle inside it and its two ticked axes."""

    bounds: QRectF
    rect: QRectF
    x: Axis
    y: Axis

    def px(self, value):
        return self.rect.left() + self.x.fraction(value) * self.rect.width()

    def py(self, value):
        offset = self.y.fraction(value) * self.rect.height()
        return self.rect.top() + offset if self.y.inverted else self.rect.bottom() - offset

    def point(self, x, y):
        return QPointF(self.px(x), self.py(y))


def chart_font(widget):
    """The widget's interface font one point smaller, at least 7.5 pt, for all of a chart's text."""
    font = widget.font()
    return (
        sized_font(font, max(7.5, font.pointSizeF() - 1)) if font.pointSizeF() > 0 else QFont(font)
    )


def metrics(widget):
    return QFontMetricsF(chart_font(widget), widget)


def text_row(bounds, metrics, index):
    """A row of text above the plot. Row 0 holds the y-axis title; a chart may use the rows after it."""
    line = metrics.height()
    return QRectF(
        bounds.left() + PAD,
        bounds.top() + TOP + index * (line + ROW_GAP),
        bounds.width() - 2 * PAD,
        line,
    )


def plot_rect(bounds, metrics, y, rows=0, below=2):
    """The plot rectangle in bounds, below the title row and `rows` more rows of text, with room on the left
    for the y tick labels and below for the x tick labels and the x-axis title (`below` rows of text: 0 for a
    chart stacked above another on the same x axis, which draws them once). Its edges fall on whole pixels,
    so a line along an edge, such as a full battery at 100 %, stays crisp."""
    line = metrics.height()
    top = math.ceil(text_row(bounds, metrics, rows).bottom() + PLOT_GAP + line / 2)
    room = below * line + 2 * LABEL_GAP if below else LABEL_GAP
    height = max(10.0, math.floor(bounds.bottom() - room) - top)
    y = _fitted(y, height, Y_SPACING)
    widest = max(
        (metrics.horizontalAdvance(text) for text in tick_labels(y.ticks, y.plus)), default=0.0
    )
    left = math.ceil(bounds.left() + PAD + widest + LABEL_GAP)
    return QRectF(left, top, max(10.0, math.floor(bounds.right() - RIGHT) - left), height)


def fit(bounds, rect, x, y):
    """The frame for a plot rectangle: each axis ticked for its length in pixels."""
    return Frame(
        QRectF(bounds),
        QRectF(rect),
        _fitted(x, rect.width(), X_SPACING),
        _fitted(y, rect.height(), Y_SPACING),
    )


def layout(bounds, metrics, x, y, rows=0, below=2):
    return fit(bounds, plot_rect(bounds, metrics, y, rows, below), x, y)


def begin(painter, widget, style=CHART):
    """Prepare a chart painter: antialiasing, the chart font and the chart surface. Returns the font metrics."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setFont(chart_font(widget))
    painter.fillRect(widget.rect(), QColor(style.background))
    return metrics(widget)


def begin_area(painter, area, font, style=CHART):
    """begin() for a chart painted into a rectangle of any paint device, such as a report page: `area` is
    filled with the chart surface and `font` is the chart font. Returns the font metrics."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setFont(font)
    painter.fillRect(QRectF(area), QColor(style.background))
    return QFontMetricsF(font, painter.device())


def _crisp(painter, value):
    """A coordinate on the middle of a device pixel, so one-pixel lines stay sharp at any display scale."""
    ratio = painter.device().devicePixelRatioF()
    return (math.floor(value * ratio) + 0.5) / ratio


def draw_axes(painter, frame, metrics, style=CHART, title=None, x_labels=True):
    """Grid, plot frame, zero line, tick labels and both axis titles.

    The y-axis title fills the title row above the plot, or `title` does when a chart adds to it. With
    x_labels False the x tick labels and title are left out (lay the chart out with below=0).
    """
    r, line = frame.rect, metrics.height()
    left, top, right, bottom = (
        _crisp(painter, v) for v in (r.left(), r.top(), r.right(), r.bottom())
    )
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(QColor(style.grid), 1))
    for tick in frame.x.ticks:
        x = _crisp(painter, frame.px(tick))
        painter.drawLine(QPointF(x, top), QPointF(x, bottom))
    for tick in frame.y.ticks:
        y = _crisp(painter, frame.py(tick))
        painter.drawLine(QPointF(left, y), QPointF(right, y))
    painter.setPen(QPen(QColor(style.frame), 1))
    if frame.y.lo < 0 < frame.y.hi:
        y = _crisp(painter, frame.py(0))
        painter.drawLine(QPointF(left, y), QPointF(right, y))
    painter.drawRect(QRectF(left, top, right - left, bottom - top))
    painter.setPen(QColor(style.ink))
    for tick, text in zip(frame.y.ticks, tick_labels(frame.y.ticks, frame.y.plus)):
        painter.drawText(
            QRectF(
                frame.bounds.left(),
                frame.py(tick) - line / 2,
                r.left() - LABEL_GAP - frame.bounds.left(),
                line,
            ),
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
    if x_labels:
        for tick, text in zip(frame.x.ticks, tick_labels(frame.x.ticks, frame.x.plus)):
            width = metrics.horizontalAdvance(text) + 4
            x = min(
                max(frame.px(tick) - width / 2, frame.bounds.left()), frame.bounds.right() - width
            )  # stay inside
            painter.drawText(
                QRectF(x, r.bottom() + LABEL_GAP, width, line), Qt.AlignmentFlag.AlignCenter, text
            )
        painter.setPen(QColor(style.title))
        painter.drawText(
            QRectF(r.left(), r.bottom() + LABEL_GAP + line, r.width(), line),
            Qt.AlignmentFlag.AlignCenter,
            frame.x.title,
        )
    painter.setPen(QColor(style.title))
    row = text_row(frame.bounds, metrics, 0)
    painter.drawText(
        row,
        Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
        metrics.elidedText(
            frame.y.title if title is None else title, Qt.TextElideMode.ElideRight, row.width()
        ),
    )


def legend_rows(entries, metrics, width):
    """A chart's (kind, text) legend entries in rows no wider than `width`: [[(kind, text, left), …], …]."""
    rows, left = [[]], 0
    for kind, text in entries:
        needed = MARK + 6 + metrics.horizontalAdvance(text) + 4
        if rows[-1] and left + needed > width:
            rows.append([])
            left = 0
        rows[-1].append((kind, text, left))
        left += needed + 14
    return rows


def draw_legend(painter, bounds, metrics, rows, symbol, first=1, style=CHART):
    """Paint legend_rows() above a plot, from text row `first`. symbol(kind, centre) paints one entry's symbol,
    MARK pixels wide about that point."""
    for index, entries in enumerate(rows, first):
        row = text_row(bounds, metrics, index)
        for kind, text, offset in entries:
            left = row.left() + offset
            symbol(kind, QPointF(left + MARK / 2, row.center().y()))
            painter.setPen(QColor(style.ink))
            painter.drawText(
                QRectF(
                    left + MARK + 6, row.top(), metrics.horizontalAdvance(text) + 4, row.height()
                ),
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                text,
            )


def draw_message(painter, bounds, text, style=CHART):
    """The empty-state message, centred in the chart."""
    painter.setPen(QColor(style.ink))
    painter.drawText(
        QRectF(bounds).adjusted(PAD, PAD, -PAD, -PAD),
        Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap,
        text,
    )
