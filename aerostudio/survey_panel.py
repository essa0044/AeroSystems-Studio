"""Replay independent civilian sampling transects on a local east/north grid, and fly survey missions."""

import csv
import io
import json
import math
from bisect import bisect_right
from contextlib import ExitStack
from dataclasses import asdict, dataclass, fields
from pathlib import Path

import numpy as np
from PySide6.QtCore import (
    QCoreApplication,
    QElapsedTimer,
    QEvent,
    QIODevice,
    QPointF,
    QRectF,
    QSaveFile,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import __version__, charts, endurance, mission_energy, electric_aircraft as electric
from .number_box import NumberBox
from .survey import (
    COMPARISON_COLUMNS,
    HEADING_RESPONSE_S,
    LAYOUTS,
    LINE_LOOKAHEAD_M,
    MAX_TURN_RATE_DEG_S,
    SETTLE_DWELL_S,
    STRATEGIES,
    WIND_CYCLE_S,
    WINDS,
    SurveyCase,
    compare_strategies,
    comparison_rows,
    lane_metrics,
    model_parameters,
    run_survey,
    settling_dwell_s,
)
from .measured_import import import_file
from .mission_export import (
    SITL_CLEAR_FAULTS,
    plan_json,
    sitl_fault_files,
    sitl_file_name,
    sitl_wind_parameters,
)
from .survey_mission import (
    INPUT_RANGES,
    MissionCase,
    anchor_from_settings,
    compare_log,
    fly_mission,
    legs_csv,
    log_comparison_csv,
    log_positions,
    mission_case_from_settings,
    mission_settings,
    plan_mission,
)
from .theme import CHART_DARK, bearing, button, card, label, signed, sized_font


def _expected_errors(result):
    if result is None:
        return None
    return {
        "peak_cross_track_m": result.max_cross_track_m,
        "rms_cross_track_m": result.rms_cross_track_m,
    }


def _scenario_warnings(data, current, baseline):
    warnings = []
    if data.get("model") != model_parameters():
        warnings.append("Survey model settings differ from the saved model.")
    expected = data.get("expected")
    if not isinstance(expected, dict) or set(expected) != {"case", "baseline"}:
        return warnings + ["Saved cross-track errors are unavailable for verification."]
    for key, name, result in (("case", "Current run", current), ("baseline", "Baseline", baseline)):
        saved = expected[key]
        actual = _expected_errors(result)
        if actual is None and saved is None:
            continue
        if actual is None or not isinstance(saved, dict) or set(saved) != set(actual):
            warnings.append(f"{name} cross-track errors could not be verified.")
            continue
        for field, metric in (("peak_cross_track_m", "peak"), ("rms_cross_track_m", "RMS")):
            value = saved[field]
            recomputed = actual[field]
            if type(value) not in (int, float) or not 0 <= value < math.inf:
                warnings.append(f"{name} {metric} cross-track error could not be verified.")
                continue
            # Allow for differences in floating-point arithmetic across platforms.
            if not recomputed - 1e-6 <= value <= recomputed + 1e-6:
                warnings.append(
                    f"{name} {metric} cross-track error differs "
                    f"(saved {value if type(value) is int else format(value, '.9f')} m, "
                    f"recomputed {recomputed:.9f} m)."
                )
    return warnings


TRACK_COLORS = ("#77e4c8", "#86b8ff")
BASELINE = "#e7bb78"
BASELINE_LANE = "#a98f63"  # the baseline colour dimmed to the planned-lane weight
LANE_MATCH_M = 0.5  # baseline lanes this close to a current lane are not drawn again
# Okabe-Ito hues: distinguishable with the common colour-vision deficiencies and on the dark map.
STRATEGY_COLORS = {
    "Heading hold": "#e69f00",
    "Wind correction": "#56b4e9",
    "Gradual wind correction": "#f0e442",
    "Line tracking": "#cc79a7",
}
# The error chart's tolerance band. The fill alone is too faint to read (about 1.4:1 against the
# background), so dotted edges in an opaque colour mark the limits: 5.4:1 against the background
# and 3.7:1 against the fill, above the 3:1 that WCAG 2.2 asks of graphics needed to read a chart.
# The chart keeps the dark chart style because its lines are the strategy colours above.
CHART_BACKGROUND = CHART_DARK.background
BAND_FILL = (119, 228, 200, 38)
BAND_EDGE = "#55a495"


@dataclass(frozen=True)
class _Position:
    east_m: float
    north_m: float
    heading_deg: float


def _interpolated(track, times, playhead):
    """Interpolate playback between recorded positions. Statistics use model samples."""
    i = max(0, min(len(times) - 1, bisect_right(times, playhead) - 1))
    a = track.samples[i]
    b = track.samples[min(i + 1, len(times) - 1)]
    fraction = (
        min(1.0, max(0.0, (playhead - a.time_s) / (b.time_s - a.time_s)))
        if b.time_s > a.time_s
        else 0
    )
    heading_delta = (b.heading_deg - a.heading_deg + 180) % 360 - 180
    return i, _Position(
        a.east_m + fraction * (b.east_m - a.east_m),
        a.north_m + fraction * (b.north_m - a.north_m),
        (a.heading_deg + fraction * heading_delta) % 360,
    )


def _scale_distance(metres):
    power = 10 ** math.floor(math.log10(max(0.01, metres)))
    return max(step * power for step in (1, 2, 5) if step * power <= max(0.01, metres))


class _TransectMap(QWidget):
    """North is right and east is down, so a transect uses the screen's long axis."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(270, 218)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Animated survey aircraft positions and ground tracks")
        self.current = self.baseline = None
        self.comparison = {}
        self.current_times = self.baseline_times = ()
        self.playhead = 0.0
        self.inspect = 0
        self.is_following = False

    def set_runs(self, current, baseline, comparison=None):
        self.current, self.baseline = current, baseline
        self.comparison = comparison or {}
        self.current_times = tuple(s.time_s for s in current.tracks[0].samples)
        self.baseline_times = (
            tuple(s.time_s for s in baseline.tracks[0].samples) if baseline else ()
        )
        east, north = [], []
        for result in (current, baseline, *self.comparison.values()):
            if result is None:
                continue
            for track in result.tracks:
                east.append(track.lane_east_m)
                east.extend(s.east_m for s in track.samples)
                north.extend(s.north_m for s in track.samples)
        self.bounds = (min(east), max(east), min(north), max(north))
        self.update()

    def lane_lines(self):
        """Planned lanes as (east_m, north_min_m, north_max_m, is_baseline).

        The current run's lanes come first. A pinned baseline adds its own lanes, except those
        within LANE_MATCH_M of a current lane, which would be drawn twice.
        """
        lanes = []
        for baseline, run in ((False, self.current), (True, self.baseline)):
            if run is None:
                continue
            for track in run.tracks:
                if baseline and any(
                    abs(track.lane_east_m - east) <= LANE_MATCH_M
                    for east, _low, _high, other in lanes
                    if not other
                ):
                    continue
                norths = (track.start_north_m, track.samples[-1].north_m)
                lanes.append((track.lane_east_m, min(norths), max(norths), baseline))
        return lanes

    @staticmethod
    def _aircraft(painter, position, angle, color, inspected):
        painter.save()
        painter.translate(position)
        painter.rotate(angle)
        if inspected:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(color), 0.8, Qt.PenStyle.DotLine))
            painter.drawEllipse(QPointF(), 17, 17)
        # Nose right at true heading 000°, wings perpendicular to the fuselage.
        outline = [
            (13, 0),
            (9, -1.7),
            (3, -1.8),
            (0.3, -11),
            (-1.6, -11.5),
            (-1.9, -2),
            (-7, -1.4),
            (-9, -5),
            (-10.5, -5),
            (-10, 0),
            (-10.5, 5),
            (-9, 5),
            (-7, 1.4),
            (-1.9, 2),
            (-1.6, 11.5),
            (0.3, 11),
            (3, 1.8),
            (9, 1.7),
        ]
        painter.setBrush(QColor(color))
        painter.setPen(QPen(QColor("#102731"), 1.1))
        painter.drawPolygon(QPolygonF([QPointF(x, y) for x, y in outline]))
        painter.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.fillRect(self.rect(), QColor("#122430"))
            if self.current is None:
                return
            w, h = self.width(), self.height()
            p.setFont(sized_font(self.font(), 8))
            legend = self.legend_rows(p.fontMetrics())
            extra = 18 * legend[-1][1]  # room for each wrapped legend row
            area = QRectF(34, 41 + extra, w - 68, h - 90 - extra)
            e_min, e_max, n_min, n_max = self.bounds
            _, selected = _interpolated(
                self.current.tracks[self.inspect], self.current_times, self.playhead
            )
            if self.is_following:
                center_e, center_n = selected.east_m, selected.north_m
                scale = min(area.width() / 820, area.height() / 420)
            else:
                center_e, center_n = (e_min + e_max) / 2, (n_min + n_max) / 2
                scale = min(
                    area.width() / max(n_max - n_min + 120, 420),
                    area.height() / max(e_max - e_min + 145, 260),
                )

            def project(east, north):
                return QPointF(
                    area.center().x() + (north - center_n) * scale,
                    area.center().y() + (east - center_e) * scale,
                )

            p.save()
            p.setClipRect(QRectF(0, 29 + extra, w, h - 60 - extra))
            step = _scale_distance(110 / scale)
            origin = project(0, 0)
            pitch = step * scale
            p.setPen(QPen(QColor("#29414d"), 0.7))
            x = origin.x() % pitch
            while x <= w:
                p.drawLine(QPointF(x, 0), QPointF(x, h))
                x += pitch
            y = origin.y() % pitch
            while y <= h:
                p.drawLine(QPointF(0, y), QPointF(w, y))
                y += pitch

            for east, low, high, baseline in self.lane_lines():
                p.setPen(
                    QPen(
                        QColor(BASELINE_LANE if baseline else "#8098a5"), 1.3, Qt.PenStyle.DashLine
                    )
                )
                p.drawLine(project(east, low), project(east, high))

            def draw_track(track, times, color, baseline=False, style=None, width=None):
                idx, here = _interpolated(track, times, self.playhead)
                path = QPainterPath()
                path.moveTo(project(track.samples[0].east_m, track.samples[0].north_m))
                for j in range(1, idx + 1):
                    sample = track.samples[j]
                    path.lineTo(project(sample.east_m, sample.north_m))
                endpoint = project(here.east_m, here.north_m)
                path.lineTo(endpoint)
                if style is None:
                    style = Qt.PenStyle.DashDotLine if baseline else Qt.PenStyle.SolidLine
                p.setPen(QPen(QColor(color), width or (1.6 if baseline else 2.2), style))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                if baseline:
                    p.drawEllipse(endpoint, 4, 4)
                return endpoint, here

            if self.baseline:
                for track in self.baseline.tracks:
                    draw_track(track, self.baseline_times, BASELINE, True)
            for strategy, result in self.comparison.items():
                if strategy == self.current.case.strategy:
                    continue
                for i, track in enumerate(result.tracks):
                    style = Qt.PenStyle.DashLine if i else Qt.PenStyle.SolidLine
                    draw_track(
                        track, self.current_times, STRATEGY_COLORS[strategy], style=style, width=1.5
                    )
            markers = []
            for i, track in enumerate(self.current.tracks):
                if self.comparison:
                    color = STRATEGY_COLORS[self.current.case.strategy]
                    style = Qt.PenStyle.DashLine if i else Qt.PenStyle.SolidLine
                else:
                    color, style = TRACK_COLORS[i % len(TRACK_COLORS)], None
                point, position = draw_track(track, self.current_times, color, style=style)
                if i == self.inspect:
                    p.setPen(QPen(QColor(color), 1, Qt.PenStyle.DotLine))
                    p.drawLine(point, project(track.lane_east_m, position.north_m))
                name = track.name
                if self.current.case.wind == "Sheared crosswind":
                    index = bisect_right(self.current_times, self.playhead) - 1
                    sample = track.samples[max(0, index)]
                    wind = math.hypot(sample.wind_east_mps, sample.wind_north_mps)
                    name += f"  ·  wind {wind:.1f} m/s"
                markers.append((point, position, color, name))
            for i, (point, position, color, name) in enumerate(markers):
                self._aircraft(p, point, position.heading_deg, color, i == self.inspect)
                p.setFont(sized_font(self.font(), 8))
                bounds = p.fontMetrics().boundingRect(name)
                left = min(w - bounds.width() - 12, max(5, point.x() + 10))
                top = point.y() - 29 if i == 0 else point.y() + 10
                rect = QRectF(left, min(h - 50, max(31 + extra, top)), bounds.width() + 9, 17)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#192f3c"))
                p.drawRoundedRect(rect, 3, 3)
                p.setPen(QColor(color))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
            p.restore()
            self._legend(p, scale, legend)
        finally:
            p.end()

    def legend_rows(self, metrics):
        """Legend entries as (x, row, caption, colour, style), wrapped to stay clear of the north arrow.

        A text-only entry has no colour. When methods are compared, a text entry explains the line styles.
        """
        legend = [("Planned lane", "#acbdc6", Qt.PenStyle.DashLine)]
        if self.comparison:
            legend += [(s, STRATEGY_COLORS[s], Qt.PenStyle.SolidLine) for s in self.comparison]
        else:
            legend.append(("Flown", TRACK_COLORS[0], Qt.PenStyle.SolidLine))
        if self.baseline:
            legend.append(("Baseline", BASELINE, Qt.PenStyle.DashDotLine))
            if any(lane[3] for lane in self.lane_lines()):
                legend.append(("Baseline lane", BASELINE_LANE, Qt.PenStyle.DashLine))
        if self.comparison and len(self.current.tracks) > 1:
            legend += [("Solid: aircraft 1", None, None), ("Dashed: aircraft 2", None, None)]
        placed, x, row = [], 14.0, 0
        for caption, color, style in legend:
            size = (22 if color else 0) + metrics.horizontalAdvance(caption)
            if x > 14 and x + size > self.width() - 60:
                x, row = 14.0, row + 1
            placed.append((x, row, caption, color, style))
            x += size + 16
        return placed

    def _legend(self, p, scale, legend):
        width, height = self.width(), self.height()
        for x, row, caption, color, style in legend:
            y = 16 + 18 * row
            if color:
                p.setPen(QPen(QColor(color), 1.8, style))
                p.drawLine(QPointF(x, y), QPointF(x + 18, y))
                x += 22
            p.setPen(QColor("#c4d2da"))
            p.drawText(QPointF(x, y + 4), caption)
        p.setPen(QColor("#d2dfe5"))
        p.drawText(QRectF(width - 50, 5, 39, 20), Qt.AlignmentFlag.AlignCenter, "N →")
        metres = _scale_distance(68 / scale)
        length = metres * scale
        p.setPen(QPen(QColor("#8fa9b7"), 1))
        a = QPointF(16, height - 12)
        b = a + QPointF(length, 0)
        p.drawLine(a, b)
        p.drawLine(a, a + QPointF(0, -5))
        p.drawLine(b, b + QPointF(0, -5))
        p.drawText(b + QPointF(6, 1), f"{metres:g} m")
        track = self.current.tracks[self.inspect]
        index, _ = _interpolated(track, self.current_times, self.playhead)
        s = track.samples[index]
        magnitude = math.hypot(s.wind_east_mps, s.wind_north_mps)
        wind_text = f"{track.name} wind {magnitude:.1f} m/s"
        size = p.fontMetrics().horizontalAdvance(wind_text)
        start = QPointF(width - size - 42, height - 16)
        if magnitude > 0.001:
            dx, dy = s.wind_north_mps / magnitude, s.wind_east_mps / magnitude
            tip = start + QPointF(8 * dx, 8 * dy)
            p.setPen(QPen(QColor("#e7bb78"), 1.8))
            p.drawLine(start - QPointF(8 * dx, 8 * dy), tip)
            for side in (-1, 1):
                p.drawLine(tip, tip - QPointF(5 * dx - side * 3 * dy, 5 * dy + side * 3 * dx))
        p.setPen(QColor("#c4d2da"))
        p.drawText(QPointF(width - size - 15, height - 11), wind_text)


class _ErrorChart(QWidget):
    """Cross-track error against time for every steering method. Click to move the playhead."""

    seek = Signal(float)
    SWATCH = 36  # a key entry's line, gap and spacing, beside the method name

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName("Cross-track error over time for each steering method")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.series = []
        self.tolerance = 10.0
        self.duration = 1
        self.playhead = 0.0
        self.limit = 1.0
        self.off_scale = []

    def set_results(self, results, tolerance):
        self.series = [
            (strategy, index, [(s.time_s, s.cross_track_m) for s in track.samples])
            for strategy, result in results.items()
            for index, track in enumerate(result.tracks)
        ]
        self.duration = max(1, next(iter(results.values())).case.duration_s)
        self.tolerance = tolerance
        peaks = {}
        for strategy, _, line in self.series:
            peaks[strategy] = max(peaks.get(strategy, 0.0), max(abs(e) for _, e in line))
        ordered = sorted(peaks.values())
        largest, second = ordered[-1], ordered[-2] if len(ordered) > 1 else 0.0
        # A method that drifts far beyond the others would flatten them, so it may leave the scale.
        span = second if second > 0 and largest > 4 * second else largest
        self.limit = max(1.15 * span, 3 * tolerance, 1.0)
        self.off_scale = [(s, peak) for s, peak in peaks.items() if peak > self.limit]
        self.update()

    def strategies(self):
        return list(dict.fromkeys(strategy for strategy, _, _ in self.series))

    def axis_titles(self):
        return "Time (s)", "Cross-track error (m)"

    def axes(self):
        x_title, y_title = self.axis_titles()
        return charts.Axis(0, self.duration, x_title), charts.Axis(
            -self.limit, self.limit, y_title, plus=True
        )

    def plot_rect(self):
        rows = (
            2 if self.off_scale else 1
        )  # the method key, then a strip above the data for the off-scale note
        return charts.plot_rect(QRectF(self.rect()), charts.metrics(self), self.axes()[1], rows)

    def legend_layout(self, metrics):
        """Title text, line-style key and where the key goes.

        The key follows the method names when it fits. Otherwise it ends the title row, and the
        title is shortened if it would run into the key.
        """
        key = (
            "Solid: aircraft 1   Dashed: aircraft 2"
            if any(index for _, index, _ in self.series)
            else ""
        )
        end = charts.PAD + sum(
            self.SWATCH + metrics.horizontalAdvance(s) for s in self.strategies()
        )
        title = f"{self.axis_titles()[1]}, east of lane positive  ·  band ±{self.tolerance:g} m"
        bounds = QRectF(self.rect())
        if end + metrics.horizontalAdvance(key) <= self.width() - charts.PAD:
            return (
                title,
                key,
                QPointF(end, charts.text_row(bounds, metrics, 1).top() + metrics.ascent()),
            )
        right = self.width() - charts.PAD - metrics.horizontalAdvance(key)
        return (
            metrics.elidedText(title, Qt.TextElideMode.ElideRight, max(0, int(right - 26))),
            key,
            QPointF(right, charts.text_row(bounds, metrics, 0).top() + metrics.ascent()),
        )

    def mousePressEvent(self, event):
        r = self.plot_rect()
        if self.series and event.button() == Qt.MouseButton.LeftButton:
            fraction = (event.position().x() - r.left()) / r.width()
            self.seek.emit(min(1.0, max(0.0, fraction)) * self.duration)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            metrics = charts.begin(p, self, CHART_DARK)
            bounds = QRectF(self.rect())
            if not self.series:
                charts.draw_message(
                    p,
                    bounds,
                    "Cross-track error appears here once the comparison has run.",
                    CHART_DARK,
                )
                return
            frame = charts.fit(bounds, self.plot_rect(), *self.axes())
            r = frame.rect
            top, bottom = frame.py(self.tolerance), frame.py(-self.tolerance)
            p.fillRect(
                QRectF(r.left(), top, r.width(), bottom - top).intersected(r), QColor(*BAND_FILL)
            )
            title, key, key_at = self.legend_layout(metrics)
            charts.draw_axes(p, frame, metrics, CHART_DARK, title=title)
            p.setPen(QColor(CHART_DARK.ink))
            if key:
                p.drawText(key_at, key)
            row = charts.text_row(bounds, metrics, 1)
            x = float(charts.PAD)
            for strategy in self.strategies():
                p.setPen(QPen(QColor(STRATEGY_COLORS[strategy]), 2.2))
                p.drawLine(QPointF(x, row.center().y()), QPointF(x + 18, row.center().y()))
                p.setPen(QColor(CHART_DARK.ink))
                p.drawText(QPointF(x + 22, row.top() + metrics.ascent()), strategy)
                x += self.SWATCH + metrics.horizontalAdvance(strategy)
            edge = QPen(QColor(BAND_EDGE), 1.0)
            edge.setCapStyle(Qt.PenCapStyle.FlatCap)
            edge.setDashPattern([2, 3])
            p.setPen(edge)
            ratio = p.device().devicePixelRatioF()
            for limit in (self.tolerance, -self.tolerance):
                # Centre each edge on a device pixel, including at fractional display scales.
                y = (math.floor(frame.py(limit) * ratio) + 0.5) / ratio
                p.drawLine(QPointF(r.left(), y), QPointF(r.right(), y))
            p.save()
            p.setClipRect(r.adjusted(-1, -1, 1, 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for strategy, index, line in self.series:
                path = QPainterPath(frame.point(*line[0]))
                for t, e in line[1:]:
                    path.lineTo(frame.point(t, e))
                style = Qt.PenStyle.DashLine if index else Qt.PenStyle.SolidLine
                p.setPen(QPen(QColor(STRATEGY_COLORS[strategy]), 2.0, style))
                p.drawPath(path)
            p.restore()
            x = frame.px(min(self.playhead, self.duration))
            p.setPen(QPen(QColor(CHART_DARK.cursor), 1.2))
            p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
            if self.off_scale:
                note = "   ".join(
                    f"{s} leaves the scale (peak {peak:,.0f} m)" for s, peak in self.off_scale
                )
                row = charts.text_row(bounds, metrics, 2)
                p.setPen(QColor(BASELINE))
                p.drawText(
                    QRectF(r.left(), row.top(), r.width(), row.height()),
                    Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                    metrics.elidedText(note, Qt.TextElideMode.ElideRight, r.width()),
                )
        finally:
            p.end()


MISSION_COVERED = (119, 228, 200, 72)  # covered cells: the tolerance band's teal, a little stronger
MISSION_GAP = (255, 99, 71, 240)  # gap cells, nearly opaque so that even a one-cell gap stands out
MISSION_INK = "#d2dfe5"  # the area's outline and the planned lines
MISSION_TURN = "#a9bcc6"
# Mission inputs: MissionCase field, label and either a unit suffix with decimals or the choices.
# Number limits come from survey_mission.INPUT_RANGES, so the spin boxes and the model agree.
MISSION_INPUTS = (
    ("area_width_m", "Area width", " m", 0),
    ("area_length_m", "Area length", " m", 0),
    ("line_heading_deg", "Line heading, true", "°", 1),
    ("height_above_ground_m", "Height above ground", " m", 1),
    ("cross_track_fov_deg", "Field of view across", "°", 1),
    ("sidelap_percent", "Sidelap", " %", 1),
    ("airspeed_mps", "True airspeed", " m/s", 1),
    ("max_bank_deg", "Bank limit", "°", 1),
    ("wind", "Wind field", None, WINDS),
    ("strategy", "Steering on lines", None, STRATEGIES),
    ("cruise_power_w", "Cruise power, assumed", " W", 0),
    ("induced_drag_fraction", "Induced share kᵢ, assumed", "", 2),
)
LEG_HEADERS = (
    "Leg",
    "Kind",
    "Line",
    "Direction",
    "Ground speed (m/s)",
    "Ground distance (m)",
    "Time (s)",
    "Mean power (W)",
    "Energy (Wh)",
    "Peak cross-track (m)",
)
LEG_ROWS_SHOWN = 10
LOG_TRACK = "#ffffff"  # the logged track, dotted, so the flown line under it stays visible
LOG_HEADERS = (
    "Line",
    "Fixes",
    "Simulated max (m)",
    "Logged max (m)",
    "Simulated RMS (m)",
    "Logged RMS (m)",
    "Logged mean, right + (m)",
    "Simulated time (s)",
    "Logged time (s)",
)
LOG_FILTER = "Flight logs (*.gpx *.csv *.ulg *.bin);;All files (*)"
ANCHOR_DECIMALS = 7  # about 1 cm


def _coverage_text(c):
    shown = math.floor(c.coverage_percent * 10) / 10  # never round a gap up to 100 %
    gaps = (
        "no gaps"
        if not c.gap_area_m2
        else f"gaps {c.gap_area_m2:,.0f} m², largest {c.largest_gap_m2:,.0f} m²"
    )
    sidelap = (
        ""
        if c.sidelap_min_percent is None
        else f"  ·  achieved sidelap min {c.sidelap_min_percent:.1f} %, mean {c.sidelap_mean_percent:.1f} %"
    )
    return f"coverage {shown:.1f} %  ·  {gaps}{sidelap}"


def _log_provenance(c):
    basis = (
        f"The logged positions come from {c.simulator}, so they are not measured; the plan and the simulated flight "
        "are a model too."
        if c.simulator
        else "The logged positions are measured GPS fixes; the plan and the simulated flight are a model."
    )
    return (
        f"Flight log {c.source_name}, SHA-256 {c.source_sha256}\n{basis} "
        f"{c.fixes:,} fixes, {c.on_lines:,} on the planned lines, "
        f"{c.dropouts} dropout{'s' * (c.dropouts != 1)}. Anchor {c.anchor[0]:.7f}°, {c.anchor[1]:.7f}°."
    )


def _log_summary(c):
    t = c.total
    return (
        f"Logged {_coverage_text(c.coverage)}\nSimulated {_coverage_text(c.simulated)}\nCross-track on the lines: "
        f"logged max {t.logged_max_m:.1f} m, RMS {t.logged_rms_m:.1f} m, mean {signed(t.logged_mean_m, 1)} m right "
        f"of the planned direction; simulated max {t.simulated_max_m:.1f} m, RMS {t.simulated_rms_m:.1f} m"
    )


def _coverage_image(covered, block):
    """Covered cells in teal and gaps in coral, start edge at the bottom, one pixel for each block × block cells.

    A block that holds any gap cell shows as gap, so no gap vanishes when the map is small. The cells that pad
    the last blocks beyond the area stay transparent.
    """
    ny, nx = covered.shape
    by, bx = -(-ny // block), -(-nx // block)
    inside = np.zeros((by * block, bx * block), bool)
    gap = np.zeros_like(inside)
    inside[:ny, :nx] = True
    gap[:ny, :nx] = ~covered
    rgba = np.zeros((by, bx, 4), np.uint8)
    rgba[inside.reshape(by, block, bx, block).any(axis=(1, 3))] = MISSION_COVERED
    rgba[gap.reshape(by, block, bx, block).any(axis=(1, 3))] = MISSION_GAP
    rgba = np.ascontiguousarray(rgba[::-1])
    return QImage(rgba.data, bx, by, 4 * bx, QImage.Format.Format_RGBA8888).copy()


def _plan_text(plan, chain=False):
    """The plan in two lines. With the Electric endurance chain the assumed cruise and turn power are left out."""
    case, count = plan.case, len(plan.lines)
    power = (
        f"the {mission_energy.CHAIN_SOURCE} gives the power once the mission is flown"
        if chain
        else f"{plan.turn_power_w:,.0f} W against {case.cruise_power_w:,.0f} W in cruise"
    )
    return (
        f"Footprint {plan.footprint_m:.1f} m  ·  line spacing {plan.spacing_m:.1f} m  ·  turn radius "
        f"{plan.turn_radius_m:.1f} m, so 2R = {2 * plan.turn_radius_m:.1f} m  ·  {count} line{'s' * (count > 1)}: "
        f"{plan.pattern}\nEach line is {plan.line_length_m:,.0f} m: the area, a {plan.capture_margin_m:.0f} m camera "
        f"margin and a {plan.run_in_m:.0f} m run-in with the camera off at each end  ·  turns at "
        f"{case.max_bank_deg:g}° bank: n = {plan.load_factor:.3f}, {power}"
    )


def _mission_summary(result, energy=None):
    """Coverage, time, distance and energy; with the Electric endurance chain its energy, usable energy and reserve."""
    text = _coverage_text(result.coverage)
    total, lines, turns = (
        (result.total_energy_wh, result.line_energy_wh, result.turn_energy_wh)
        if energy is None
        else (energy.required_energy_wh, energy.line_energy_wh, energy.turn_energy_wh)
    )
    summary = (
        f"{text[0].upper()}{text[1:]}\n{len(result.plan.lines)} lines and "
        f"{len(result.plan.turns)} turns  ·  {result.total_time_s / 60:.1f} min  ·  "
        f"{result.total_distance_m / 1000:.2f} km over the ground  ·  {total:.1f} Wh "
        f"({lines:.1f} Wh on lines, {turns:.1f} Wh in turns)"
    )
    if energy is None:
        return summary
    if energy.flight is not None:
        summary = (
            f"{text[0].upper()}{text[1:]}\n{len(result.plan.lines)} lines and "
            f"{len(result.plan.turns)} turns  ·  {energy.total_time_s / 60:.1f} min  ·  "
            f"{sum(leg.ground_distance_m for leg in energy.legs) / 1000:.2f} km over the ground  ·  "
            f"{energy.required_energy_wh:.1f} Wh including the transit legs, climb, descent and landing reserve"
        )
    turn = (
        ""
        if energy.turn_power_w is None
        else f", turns {energy.turn_power_w:.1f} W at n = {energy.load_factor:.3f}"
    )
    # With the whole flight, the landing reserve is already in the required energy.
    reserve = "reserve" if energy.flight is None else "reserve beyond the landing reserve"
    summary += (
        f"\n{mission_energy.CHAIN_SOURCE}: level {energy.level_power_w:.1f} W{turn}, auxiliary load "
        f"{energy.auxiliary_power_w:g} W assumed  ·  usable {energy.usable_energy_wh:.1f} Wh at the mean "
        f"{energy.mean_power_w:.1f} W  ·  {reserve} {energy.reserve_wh:.1f} Wh, "
        f"{100 * energy.reserve_fraction:.1f} %, {energy.reserve_min:.1f} min of level flight"
    )
    source = energy.row("Auxiliary load").source
    if source != mission_energy.USER_LOAD:
        summary += f"\nAuxiliary load: {source}."
    warnings = ([energy.shortfall] if energy.insufficient else []) + list(energy.warnings)
    if warnings:
        summary += "\nWarning: " + "\n".join(warnings)
    return summary


def _design_text(design, flown, reason, fingerprint):
    """One line for a design taken from Aerodynamics: what it is, the speeds it flies and its fingerprint."""
    columns = endurance.case_columns(design)
    motor = (
        f"motor fitted to {columns['motor_fit_file']}"
        if columns["motor_fit_file"]
        else f"assumed motor of {columns['motor_kv_rpm_per_v']:,.0f} rpm/V"
    )
    motors = "" if design.motors == 1 else f"{design.motors} × "
    speeds = (
        f"flies {flown[0]:.1f} to {flown[1]:.1f} m/s"
        if flown
        else f"flies at no airspeed: {endurance.first_sentence(reason)}"
    )
    return (
        f"Design from Aerodynamics: {motors}{columns['propeller']}, {motor}, {design.series_cells}S"
        f"{design.parallel_cells}P, {design.wing.mass_kg:g} kg, {columns['battery_run']}  ·  {speeds}  ·  "
        f"SHA-256 {fingerprint[:12]}. It does not follow later changes there: take it again to update."
    )


def _read_mission(data):
    """The mission inputs and anchor of a schema 3 scenario, with the panel's decimals; refusals name the field."""
    if "mission" not in data:
        raise ValueError("The survey mission inputs (mission) are missing.")
    mission = mission_case_from_settings(data["mission"])
    for name, title, unit, decimals in MISSION_INPUTS:
        value = getattr(mission, name)
        if unit is not None and round(value, decimals) != value:
            places = (
                "a whole number"
                if decimals == 0
                else f"given to at most {decimals} decimal{'s' * (decimals > 1)}"
            )
            raise ValueError(
                f"Survey mission input mission.{name} ({title}) must be {places}; it is {value!r}."
            )
    anchor = anchor_from_settings(data.get("mission_anchor"))
    if anchor is not None and any(round(value, ANCHOR_DECIMALS) != value for value in anchor):
        raise ValueError(
            f"The survey mission anchor (mission_anchor) must be given to at most {ANCHOR_DECIMALS} "
            "decimals."
        )
    return mission, anchor


def read_scenario(payload):
    """A survey scenario file's bytes, checked and re-run: (data, current run, baseline run or None, warnings,
    mission inputs, mission anchor). A malformed or unsupported file is refused with a ValueError."""
    if len(payload) > electric.MAX_BYTES:
        raise ValueError("Survey files with an electric design must be 2 MB or smaller.")
    try:
        data = json.loads(payload)
    except RecursionError:
        raise ValueError("The scenario nests its values too deeply to be read.") from None
    if len(payload) > 65536 and not (
        isinstance(data, dict) and data.get("schema_version") in (4, 5)
    ):
        raise ValueError("Survey files without electric designs must be 64 KiB or smaller.")
    if isinstance(data, dict) and "type" not in data and "components" in data:
        # Aircraft projects are .json files too, and they carry no type field (SHELL-21).
        raise ValueError(
            "This file is an aircraft project, not a survey scenario. "
            "Open it with Project → Open project…"
        )
    if (
        not isinstance(data, dict)
        or data.get("type") != "aerostudio.survey"
        or type(data.get("schema_version")) is not int
        or data.get("schema_version") not in (1, 2, 3, 4, 5)
    ):
        raise ValueError("Choose a version 1, 2, 3, 4 or 5 AeroSystems Studio survey scenario.")
    if data["schema_version"] == 5:
        _read_flight(data)
    elif "mission_flight" in data:
        raise ValueError("Whole-flight inputs require survey version 5.")
    if data["schema_version"] in (4, 5):
        what = "The electric design of this survey scenario (electric_snapshot)"
        if data.get("electric_snapshot") is None:
            raise ValueError(f"{what} is missing.")
        try:
            saved = electric.read_snapshot(data["electric_snapshot"])
        except ValueError as exc:
            raise ValueError(f"{what} cannot be read. {exc}") from None
        mission_energy.flown_range(saved.design)
    elif "electric_snapshot" in data:
        raise ValueError("Electric aircraft snapshots require survey version 4.")

    def read_run(settings):
        if not isinstance(settings, dict) or set(settings) != {f.name for f in fields(SurveyCase)}:
            raise ValueError("Incomplete or unknown survey parameters.")
        case = SurveyCase(**settings)
        result = run_survey(case)
        if any(round(value, 3) != value for value in (case.airspeed_mps, case.spacing_m)):
            raise ValueError("Use up to three decimals for airspeed and spacing.")
        return result

    current = read_run(data.get("case"))
    baseline = read_run(data["baseline"]) if data.get("baseline") is not None else None
    warnings = _scenario_warnings(data, current, baseline) if data["schema_version"] >= 2 else []
    mission, anchor = _read_mission(data) if data["schema_version"] >= 3 else (MissionCase(), None)
    return data, current, baseline, warnings, mission, anchor


FLIGHT_INPUTS = mission_energy.FLIGHT_INPUTS


def _read_flight(data):
    values = data.get("mission_flight")
    if not isinstance(values, dict) or set(values) != {item[0] for item in FLIGHT_INPUTS}:
        raise ValueError(
            "The survey whole-flight inputs (mission_flight) are missing or incomplete."
        )
    for name, title, _, low, high, decimals in FLIGHT_INPUTS:
        value = values[name]
        if (
            type(value) not in (int, float)
            or not low <= value <= high
            or round(value, decimals) != value
        ):
            raise ValueError(
                f"Survey whole-flight input mission_flight.{name} ({title}) must be between {low:g} and {high:g}, with at most {decimals} decimal place."
            )
    return mission_energy.WholeFlight(**values)


class _MissionMap(QWidget):
    """Plan view of a survey mission: the area, planned lines, flown tracks and coverage, gaps highlighted.

    The mission frame runs across from the area's left edge, facing the first line's heading, and along
    from its start edge. Both axes share one scale, so shapes and gaps keep their true proportions.
    """

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(340)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName("Survey mission plan view: planned lines, flown tracks and coverage")
        self.plan = self.result = self.image = self.log = None
        self.legend_drawn = ()
        self.block = 0
        self.message = ""
        self.whole_flight = False

    def set_mission(self, plan, result=None, message=""):
        self.plan, self.result, self.message = plan, result, message
        self.image, self.block = None, 0
        if result is not None:
            self._refresh_image(self.frame(charts.metrics(self)))
        self.update()

    def set_log(self, comparison):
        """Draw a flight-log comparison's logged track, or none."""
        self.log = comparison
        self.update()

    def set_whole_flight(self, enabled):
        self.whole_flight = enabled
        self.update()

    def extent(self):
        """The ground shown, (across low, across high, along low, along high) in m: the area with its swath
        margin, or with the whole flight, every flown point (or every planned line and turn before a flight)."""
        plan, case = self.plan, self.plan.case
        margin = plan.footprint_m / 2
        x0, x1, y0, y1 = -margin, case.area_width_m + margin, -margin, case.area_length_m + margin
        if self.whole_flight:
            if self.result is not None:
                points = [point for path in self.result.paths for point in path.points]
            else:
                reach = plan.capture_margin_m + plan.run_in_m + plan.turn_radius_m
                points = [
                    (line.across_m + side * plan.turn_radius_m, end)
                    for line in plan.lines
                    for side in (-1, 1)
                    for end in (-reach, case.area_length_m + reach)
                ]
            x0, x1 = min(x0, *(p[0] for p in points)), max(x1, *(p[0] for p in points))
            y0, y1 = min(y0, *(p[1] for p in points)), max(y1, *(p[1] for p in points))
        return x0, x1, y0, y1

    def frame(self, metrics):
        """The charts.py frame with both axes at one scale, centred on extent()."""
        bounds = QRectF(self.rect())
        x0, x1, y0, y1 = self.extent()
        y = charts.Axis(y0, y1, "Along the lines (m)")
        for _ in range(
            2
        ):  # the y tick labels set the plot's left edge, which sets the scale and the y range
            rect = charts.plot_rect(bounds, metrics, y, rows=1)
            scale = min(rect.width() / (x1 - x0), rect.height() / (y1 - y0))
            half_x, half_y = rect.width() / scale / 2, rect.height() / scale / 2
            y = charts.Axis((y0 + y1) / 2 - half_y, (y0 + y1) / 2 + half_y, y.title)
        x = charts.Axis(
            (x0 + x1) / 2 - half_x,
            (x0 + x1) / 2 + half_x,
            "Across the lines from the area's left edge (m)",
        )
        return charts.fit(bounds, rect, x, y)

    def _refresh_image(self, frame):
        covered = self.result.coverage.covered
        ny, nx = covered.shape
        case = self.plan.case
        wide = max(1.0, frame.px(case.area_width_m) - frame.px(0))
        tall = max(1.0, frame.py(0) - frame.py(case.area_length_m))
        block = max(
            1, math.ceil(max(nx / wide, ny / tall))
        )  # at most one image pixel per screen pixel
        if block != self.block:
            self.block, self.image = block, _coverage_image(covered, block)

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            metrics = charts.begin(p, self, CHART_DARK)
            bounds = QRectF(self.rect())
            if self.plan is None:
                charts.draw_message(
                    p, bounds, self.message or "The mission plan appears here.", CHART_DARK
                )
                return
            plan, case = self.plan, self.plan.case
            frame = self.frame(metrics)
            charts.draw_axes(
                p,
                frame,
                metrics,
                CHART_DARK,
                title=f"Along the lines (m)  ·  line 1 is on the left, facing {case.line_heading_deg:g}° true",
            )
            p.save()
            p.setClipRect(frame.rect)
            if self.result is not None:
                self._refresh_image(frame)
                c = self.result.coverage
                ny, nx = c.covered.shape
                top = -(-ny // self.block) * self.block * c.cell_along_m
                right = -(-nx // self.block) * self.block * c.cell_across_m
                p.drawImage(QRectF(frame.point(0, top), frame.point(right, 0)), self.image)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(MISSION_INK), 1.5))
            p.drawRect(
                QRectF(frame.point(0, case.area_length_m), frame.point(case.area_width_m, 0))
            )
            p.setPen(QPen(QColor(MISSION_INK), 1.0, Qt.PenStyle.DashLine))
            reach = plan.capture_margin_m + plan.run_in_m
            for line in plan.lines:
                p.drawLine(
                    frame.point(line.across_m, -reach),
                    frame.point(line.across_m, case.area_length_m + reach),
                )
            if self.result is not None:
                for path in self.result.paths:
                    on_line = path.kind == "Line"
                    p.setPen(
                        QPen(
                            QColor(STRATEGY_COLORS[case.strategy] if on_line else MISSION_TURN),
                            1.8 if on_line else 1.2,
                        )
                    )
                    p.drawPolyline(QPolygonF([frame.point(a, u) for a, u in path.points]))
            if self.log is not None:
                p.setPen(QPen(QColor(LOG_TRACK), 2.0, Qt.PenStyle.DotLine))
                for (
                    piece
                ) in self.log.pieces:  # split at dropouts: no line where the log has no fixes
                    p.drawPolyline(QPolygonF([frame.point(a, u) for a, u in piece]))
            spacing = plan.spacing_m * (frame.px(1) - frame.px(0))
            if spacing >= metrics.horizontalAdvance("00") + 6:
                p.setPen(QColor(MISSION_INK))
                row = frame.py(-plan.capture_margin_m / 2)
                for line in plan.lines:
                    x = frame.px(line.across_m)
                    p.drawText(
                        QRectF(
                            x - spacing / 2, row - metrics.height() / 2, spacing, metrics.height()
                        ),
                        Qt.AlignmentFlag.AlignCenter,
                        str(line.number),
                    )
            p.restore()
            self.legend_drawn = self._legend(
                p, metrics, charts.text_row(bounds, metrics, 1), case.strategy, self.log is not None
            )
        finally:
            p.end()

    @staticmethod
    def _legend(p, metrics, row, strategy, logged=False):
        """Draw the legend entries that fit; the logged track comes early so a narrow map keeps it."""
        x, middle = row.left(), row.center().y()
        entries = [
            ("dash", MISSION_INK, "Planned line"),
            ("line", STRATEGY_COLORS[strategy], "Flown line"),
            ("line", MISSION_TURN, "Turn"),
            ("box", MISSION_COVERED, "Covered"),
            ("box", MISSION_GAP, "Gap"),
        ]
        if logged:
            entries.insert(2, ("dot", LOG_TRACK, "Logged track (GPS fixes)"))
        drawn = []
        for kind, color, text in entries:
            if x + 22 + metrics.horizontalAdvance(text) > row.right():
                break
            drawn.append(text)
            if kind == "box":
                p.fillRect(QRectF(x + 3, middle - 5, 12, 10), QColor(*color))
            else:
                style = {"dash": Qt.PenStyle.DashLine, "dot": Qt.PenStyle.DotLine}.get(
                    kind, Qt.PenStyle.SolidLine
                )
                p.setPen(QPen(QColor(color), 2.0 if kind == "dot" else 1.8, style))
                p.drawLine(QPointF(x, middle), QPointF(x + 18, middle))
            p.setPen(QColor(CHART_DARK.ink))
            p.drawText(QPointF(x + 22, row.top() + metrics.ascent()), text)
            x += 36 + metrics.horizontalAdvance(text)
        return tuple(drawn)


class _MissionSection(QWidget):
    """Plan and fly a lawnmower survey mission over a rectangle (roadmap item 4.4), from survey_mission."""

    def __init__(self):
        super().__init__()
        self.plan = self.result = self.dataset = self.comparison = None
        self.energy = (
            None  # mission_energy.MissionEnergy of the flight, with the Electric endurance chain
        )
        self.shared_project = None
        self.snapshot_text = ""
        self.snapshot_origin = "Aerodynamics"
        self.saved_design = self.saved_load = False  # read from a scenario and not changed since
        self.design = self.design_source = (
            None  # the design taken from Aerodynamics, and where from
        )
        self.anchor_set = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, box = card()
        outer.addWidget(frame)
        heading = QHBoxLayout()
        heading.addWidget(label("Survey mission", "section"))
        heading.addStretch(1)
        self.whole = QCheckBox("Show the whole flight")
        self.whole.setToolTip(
            "Show the run-ins and turns beyond the area as well as the area itself."
        )
        heading.addWidget(self.whole)
        box.addLayout(heading)
        note = label(
            "Plan a lawnmower over a rectangle, fly every line with a steering method in a wind field above and "
            "every turn at the bank limit, drifting with the wind, then see where the camera's swaths leave gaps. "
            "The camera records on the lines only. Cruise power and the induced share of cruise drag kᵢ are "
            "assumptions, not data of a particular aircraft.",
            "muted",
        )
        note.setWordWrap(True)
        box.addWidget(note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        limits = {name: (low, high) for name, _, low, high, _ in INPUT_RANGES}
        limits["line_heading_deg"] = (0.0, 359.9)
        defaults = MissionCase()
        self.inputs = {}
        for i, (name, title, unit, detail) in enumerate(MISSION_INPUTS):
            if unit is None:
                control = QComboBox()
                control.addItems(detail)
                control.setCurrentText(getattr(defaults, name))
                control.currentIndexChanged.connect(self._replan)
            else:
                control = NumberBox()
                control.setDecimals(detail)
                control.setRange(*limits[name])
                control.setValue(getattr(defaults, name))
                control.setSuffix(unit)
                control.setKeyboardTracking(False)
                control.valueChanged.connect(self._replan)
            caption = label(title, "muted")
            caption.setBuddy(control)
            control.setAccessibleName(f"Mission {title[0].lower()}{title[1:]}")
            grid.addWidget(caption, 2 * (i // 3), i % 3)
            grid.addWidget(control, 2 * (i // 3) + 1, i % 3)
            grid.setColumnStretch(i % 3, 1)
            self.inputs[name] = control
        box.addLayout(grid)
        self._add_energy_controls(box)
        self._add_flight_controls(box)
        self.plan_text = label("", "muted")
        self.plan_text.setWordWrap(True)
        box.addWidget(self.plan_text)
        actions = QHBoxLayout()
        self.fly_button = button("Fly mission", self.fly, "primary")
        self.export_button = button("Export legs CSV…", self.export_legs)
        self.export_plan_button = button(
            "Export QGroundControl plan and SITL wind…", self.export_plan
        )
        self.export_plan_button.setToolTip(
            "Write the planned lines as a QGroundControl plan for an ArduPilot plane, and the steady wind as "
            "ArduPilot SITL parameters in a file beside it. A planning aid, not a flight-ready mission: add a "
            "takeoff and a landing in QGroundControl and check the altitudes against terrain and airspace."
        )
        actions.addWidget(self.fly_button)
        actions.addWidget(self.export_button)
        actions.addStretch(1)
        box.addLayout(actions)
        interchange = (
            QHBoxLayout()
        )  # its own row: the plain name is long and must not widen the page
        interchange.addWidget(self.export_plan_button)
        self.export_faults_button = button("Export SITL faults…", self.export_faults)
        self.export_faults_button.setToolTip(
            "Write ArduPilot SITL parameter files that stop the engine, halve its throttle, or take away the "
            "airspeed sensor, the satellite fix or the radio link, and one that ends them all. Load one in flight in "
            "the simulator to see what the autopilot does with the mission."
        )
        interchange.addWidget(self.export_faults_button)
        interchange.addStretch(1)
        box.addLayout(interchange)
        self.summary = label()
        self.summary.setTextFormat(Qt.TextFormat.PlainText)  # it names the project's equipment
        self.summary.setWordWrap(True)
        box.addWidget(self.summary)
        self.file_status = label("", "muted")
        self.file_status.setTextFormat(Qt.TextFormat.PlainText)
        self.file_status.setWordWrap(
            True
        )  # an export's refusal is a sentence or two: wrap it, never widen the page
        self.file_status.hide()
        box.addWidget(self.file_status)
        self.map = _MissionMap()
        self.whole.toggled.connect(self.map.set_whole_flight)
        box.addWidget(self.map)
        self.legs_table = QTableWidget(0, len(LEG_HEADERS))
        self.legs_table.setHorizontalHeaderLabels(LEG_HEADERS)
        self.legs_table.setAccessibleName(
            "Survey mission legs: direction, ground speed, time and energy"
        )
        self.legs_table.verticalHeader().setVisible(False)
        self.legs_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.legs_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.legs_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        box.addWidget(self.legs_table)
        self._add_log_controls(box)
        self._apply_source()
        self._replan()

    ASSUMED_TIP = (
        "Not used: the {source} gives the battery power from the design taken from Aerodynamics. Choose {assumed} in "
        "Battery power from to use this assumption."
    )
    AUXILIARY_TIP = (
        f"A constant battery load besides propulsion, such as the camera, autopilot and radio, added to the "
        f"{mission_energy.CHAIN_SOURCE}'s power in level flight and in turns. Assumed."
    )
    ASSUMED_AUXILIARY_TIP = (
        f"Not used: the assumed cruise power is the whole battery power, so include the camera, autopilot and radio "
        f"in it. Choose {mission_energy.CHAIN_SOURCE} in Battery power from to enter their load here."
    )
    SHARED_AUXILIARY_TIP = (
        "Set by the project: the rated power of the enabled equipment selected under Project → Shared electric "
        "aircraft…, assumed on for the whole mission. Change the equipment's ratings in Configuration. To enter a "
        f"load here, choose {mission_energy.CHAIN_SOURCE} in Battery power from."
    )

    def _add_energy_controls(self, box):
        """Battery power from, the auxiliary load, Take design from Aerodynamics and the design's line (7.3)."""
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        chain, assumed = mission_energy.CHAIN_SOURCE, mission_energy.ASSUMED_SOURCE
        self.source_choice = QComboBox()
        self.source_choice.addItems(mission_energy.SOURCES)
        self.source_choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.source_choice.setMinimumContentsLength(12)  # the longer choice must not widen the page
        self.source_choice.setAccessibleName("Mission battery power from")
        self.source_choice.setToolTip(
            f"{assumed}: the cruise power and kᵢ entered above. {chain}: the battery power of the design taken from "
            f"the Aerodynamics workspace, at the mission's true airspeed, with turns at the bank limit's load factor."
        )
        self.source_choice.currentIndexChanged.connect(self._source_changed)
        self.auxiliary = NumberBox()
        self.auxiliary.setDecimals(4)
        self.auxiliary.setRange(0.0, 10_000.0)
        self.auxiliary.setSuffix(" W")
        self.auxiliary.setKeyboardTracking(False)
        self.auxiliary.setAccessibleName("Mission auxiliary load, assumed")
        self.auxiliary.setToolTip(self.AUXILIARY_TIP)
        self.manual_auxiliary_w = 0.0
        self.auxiliary.valueChanged.connect(self._auxiliary_changed)
        self.take_design_button = button("Take design from Aerodynamics", self.take_design)
        self.take_design_button.setAccessibleName("Take design from Aerodynamics")
        for column, (title, control) in enumerate(
            (
                ("Battery power from", self.source_choice),
                ("Auxiliary load, assumed", self.auxiliary),
            )
        ):
            caption = label(title, "muted")
            caption.setBuddy(control)
            grid.addWidget(caption, 0, column)
            grid.addWidget(control, 1, column)
            grid.setColumnStretch(column, 1)
        grid.setColumnStretch(2, 1)
        box.addLayout(grid)
        take = QHBoxLayout()  # its own row: the plain name is long and must not widen the page
        take.addWidget(self.take_design_button)
        take.addStretch(1)
        box.addLayout(take)
        self.design_text = label("", "muted")
        self.design_text.setTextFormat(Qt.TextFormat.PlainText)
        self.design_text.setWordWrap(True)
        self.design_text.hide()
        box.addWidget(self.design_text)

    def _auxiliary_changed(self, value):
        self.manual_auxiliary_w = value
        self.saved_load = False
        self._replan()

    def _add_flight_controls(self, box):
        self.whole_energy = QCheckBox("Include climb, transit and landing reserve")
        self.whole_energy.setAccessibleName("Include whole-flight energy")
        self.whole_energy.setToolTip(
            "Include the flight from home and back in the electric energy estimate."
        )
        box.addWidget(self.whole_energy)
        self.flight_inputs = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        defaults = mission_energy.WholeFlight()
        for i, (name, title, unit, low, high, decimals) in enumerate(FLIGHT_INPUTS):
            control = NumberBox()
            control.setDecimals(decimals)
            control.setRange(low, high)
            control.setSuffix(unit)
            control.setValue(getattr(defaults, name))
            control.setKeyboardTracking(False)
            control.setAccessibleName(f"Whole flight {title.lower()}")
            control.valueChanged.connect(self._replan)
            caption = label(title, "muted")
            caption.setBuddy(control)
            grid.addWidget(caption, 2 * (i // 3), i % 3)
            grid.addWidget(control, 2 * (i // 3) + 1, i % 3)
            grid.setColumnStretch(i % 3, 1)
            self.flight_inputs[name] = control
        box.addLayout(grid)
        self.whole_energy.toggled.connect(self._apply_flight_controls)
        self.whole_energy.toggled.connect(self._replan)
        self._apply_flight_controls()

    def _apply_flight_controls(self, *_):
        chain = self.uses_chain()
        self.whole_energy.setEnabled(chain)
        self.whole_energy.setToolTip(
            "Include the flight from home and back in the electric energy estimate."
            if chain
            else "Choose the Electric endurance chain to include the whole flight."
        )
        enabled = chain and self.whole_energy.isChecked()
        for control in self.flight_inputs.values():
            control.setEnabled(enabled)
            reason = (
                "Home is measured east and north from the area's start-left corner."
                if enabled
                else "Choose the Electric endurance chain, then enable whole-flight energy."
                if not chain
                else "Select “Include climb, transit and landing reserve” to edit these inputs."
            )
            control.setToolTip(reason)
            control.setAccessibleDescription(reason)

    def flight_settings(self):
        if not self.uses_chain() or not self.whole_energy.isChecked():
            return None
        return mission_energy.WholeFlight(
            **{name: box.value() for name, box in self.flight_inputs.items()}
        )

    def uses_shared(self):
        return self.source_choice.currentText() == electric.SOURCE

    def uses_chain(self):
        return self.uses_shared() or self.source_choice.currentText() == mission_energy.CHAIN_SOURCE

    def bind_shared(self, project):
        """Share only a project design explicitly chosen by the user. Keep taken snapshots separate."""
        switching = self.shared_project is not project
        self.shared_project = project
        if self.source_choice.findText(electric.SOURCE) < 0:
            self.source_choice.addItem(electric.SOURCE)
            self.source_choice.setToolTip(
                self.source_choice.toolTip()
                + " Shared electric aircraft follows the project equipment selected under Project → Shared electric aircraft…"
            )
        if self.uses_shared():
            if switching:
                self.source_choice.setCurrentText(mission_energy.ASSUMED_SOURCE)
                return
            flown = self.result is not None
            self._apply_source()
            self._replan()
            if flown:
                self.fly()

    def aircraft(self):
        if self.uses_shared():
            return electric.resolve(self.shared_project)
        if self.design is None:
            raise ValueError("Take design from Aerodynamics first.")
        return electric.Aircraft(
            self.design,
            self.manual_auxiliary_w,
            self.snapshot_origin,
            saved_design=self.saved_design,
            saved_load=self.saved_load,
        )

    def set_design_source(self, source):
        """A callable that returns the Aerodynamics workspace's current design as an endurance.EnduranceCase."""
        self.design_source = source
        self._apply_source()

    def _apply_source(self):
        """Enable the inputs that the chosen source uses, and say why the others are not."""
        chain = self.uses_chain()
        self._apply_flight_controls()
        tip = self.ASSUMED_TIP.format(
            source=mission_energy.CHAIN_SOURCE, assumed=mission_energy.ASSUMED_SOURCE
        )
        for name, default in (
            (
                "cruise_power_w",
                "Battery power on the lines and in the straight part of a turn, assumed.",
            ),
            (
                "induced_drag_fraction",
                "The induced share of cruise drag kᵢ, which raises the power in a turn with n², assumed.",
            ),
        ):
            self.inputs[name].setEnabled(not chain)
            self.inputs[name].setToolTip(tip if chain else default)
        self.auxiliary.setEnabled(chain and not self.uses_shared())
        unused = self.SHARED_AUXILIARY_TIP if self.uses_shared() else self.ASSUMED_AUXILIARY_TIP
        reason = "" if self.auxiliary.isEnabled() else unused
        self.auxiliary.setToolTip(reason or self.AUXILIARY_TIP)
        self.auxiliary.setAccessibleDescription(reason)
        with QSignalBlocker(self.auxiliary):
            self.auxiliary.setValue(0 if self.uses_shared() else self.manual_auxiliary_w)
        take = self.take_design_button
        if self.uses_shared():
            take.setEnabled(False)
            take.setToolTip(
                "Use Project → Shared electric aircraft… to change the design and equipment."
            )
            self.design_text.show()
            try:
                linked = self.aircraft()
            except ValueError as exc:
                self.design_text.setText(str(exc))
            else:
                with QSignalBlocker(self.auxiliary):
                    self.auxiliary.setValue(linked.auxiliary_w)
                self.design_text.setText(
                    f"Shared with {self.shared_project.name}. {linked.summary()} Project equipment overrides the assumed auxiliary load. SHA-256 {mission_energy.design_fingerprint(linked.design)[:12]}."
                )
            return
        if self.design_source is None:
            take.setEnabled(False)
            take.setToolTip(
                "No Aerodynamics workspace is connected to this Survey flight panel, so there is no design to take. "
                "Open Survey flight in Studio's window."
            )
        else:
            take.setEnabled(chain)
            take.setToolTip(
                f"Take the {mission_energy.CHAIN_SOURCE}'s current design from the Aerodynamics workspace. Later "
                "changes there are not followed: take it again to update."
                if chain
                else f"Choose {mission_energy.CHAIN_SOURCE} in Battery power from to take a design."
            )
        self.design_text.setVisible(chain)
        if chain and self.design is not None:
            self.design_text.setText(self.snapshot_text)
        if chain and self.design is None:
            self.design_text.setText(
                "No design yet: Take design from Aerodynamics to price the mission with the "
                f"{mission_energy.CHAIN_SOURCE}."
            )

    def _source_changed(self, *_):
        self._apply_source()
        if (
            self.uses_chain()
            and not self.uses_shared()
            and self.design is None
            and self.design_source is not None
        ):
            self.take_design()  # it replans
        else:
            self._replan()

    def take_design(self):
        """Take design from Aerodynamics: a snapshot of its design, which later changes there do not follow."""
        if self.design_source is None:
            return
        try:
            design = self.design_source()
            flown, reason = mission_energy.flown_range(design)
            text = _design_text(design, flown, reason, mission_energy.design_fingerprint(design))
        except (ValueError, OSError) as exc:  # as the Aerodynamics card itself refuses the design
            kept = (
                "The design taken before is kept."
                if self.design is not None
                else "There is no design yet."
            )
            self.design_text.setText(
                f"The design in Aerodynamics cannot be taken: {exc} Change it there, then take it again. {kept}"
            )
        else:
            self.design = design
            self.saved_design = False
            self.snapshot_origin = "Aerodynamics"
            self.snapshot_text = text
            self.design_text.setText(text)
        self.design_text.show()
        self._replan()

    def _add_log_controls(self, box):
        """Compare with flight log…: the anchor, the buttons, the provenance, the summary and the per-line table."""
        box.addWidget(label("Compare with a flight log", "section"))
        note = label(
            "Lay a flight log's GPS track over the plan. The anchor is the latitude and longitude of the plan's "
            "origin, the area's start-left corner: on the start edge, at the left edge facing the line heading, so "
            "the south-west corner for lines heading 000°. The first log loaded sets it to the log's origin (for a "
            "GPX file, its first fix); enter the corner if the log starts elsewhere. Each fix is placed east and "
            "north of the anchor, then turned by the line heading. A fix counts for the nearest line when it lies "
            "within half the line spacing of it and along the line's length, run-ins included.",
            "muted",
        )
        note.setWordWrap(True)
        box.addWidget(note)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(3)
        self.anchor_inputs = []
        for column, (title, limit) in enumerate(
            (("Anchor latitude, north +", 90.0), ("Anchor longitude, east +", 180.0))
        ):
            control = NumberBox()
            control.setDecimals(ANCHOR_DECIMALS)
            control.setRange(-limit, limit)
            control.setSuffix("°")
            control.setKeyboardTracking(False)
            control.valueChanged.connect(self._anchor_edited)
            caption = label(title, "muted")
            caption.setBuddy(control)
            control.setAccessibleName(f"Survey mission {title[0].lower()}{title[1:]}")
            grid.addWidget(caption, 0, column)
            grid.addWidget(control, 1, column)
            grid.setColumnStretch(column, 1)
            self.anchor_inputs.append(control)
        grid.setColumnStretch(2, 1)
        box.addLayout(grid)
        actions = QHBoxLayout()
        self.log_button = button("Compare with flight log…", self.open_log)
        self.log_button.setToolTip(
            "Load a GPS track (GPX, or a CSV with east_m and north_m) and compare it with "
            "the plan and the simulated flight."
        )
        self.export_log_button = button("Export log comparison CSV…", self.export_log)
        actions.addWidget(self.log_button)
        actions.addWidget(self.export_log_button)
        actions.addStretch(1)
        box.addLayout(actions)
        self.log_status = label("", "muted")
        self.log_status.setTextFormat(Qt.TextFormat.PlainText)
        self.log_status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.log_status.setWordWrap(True)
        self.log_status.hide()
        box.addWidget(self.log_status)
        self.log_summary = label()
        self.log_summary.setWordWrap(True)
        self.log_summary.hide()
        box.addWidget(self.log_summary)
        self.log_table = QTableWidget(0, len(LOG_HEADERS))
        self.log_table.setHorizontalHeaderLabels(LOG_HEADERS)
        self.log_table.setAccessibleName(
            "Flight log comparison per line: simulated and logged cross-track and time"
        )
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        header = self.log_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        self.log_table.hide()
        box.addWidget(self.log_table)

    def set_inputs(self, case, anchor=None, aircraft=None, flight=None):
        """Show a scenario's mission inputs and anchor (None: not set). A loaded flight log is closed."""
        self.dataset = None
        with QSignalBlocker(self.whole_energy):
            self.whole_energy.setChecked(flight is not None)
        defaults = flight or mission_energy.WholeFlight()
        for name, control in self.flight_inputs.items():
            with QSignalBlocker(control):
                control.setValue(getattr(defaults, name))
        with QSignalBlocker(self.source_choice), QSignalBlocker(self.auxiliary):
            if aircraft is None:
                self.source_choice.setCurrentText(mission_energy.ASSUMED_SOURCE)
            else:
                self.design = aircraft.design
                self.snapshot_origin = aircraft.origin
                self.snapshot_text = f"Saved survey snapshot from {aircraft.origin} · {self.design.wing.mass_kg:g} kg · {self.design.series_cells}S{self.design.parallel_cells}P · SHA-256 {mission_energy.design_fingerprint(self.design)[:12]}. Independent of later project edits."
                self.manual_auxiliary_w = aircraft.auxiliary_w
                self.saved_design, self.saved_load = aircraft.saved_design, aircraft.saved_load
                self.source_choice.setCurrentText(mission_energy.CHAIN_SOURCE)
        self._apply_source()
        for name, control in self.inputs.items():
            with QSignalBlocker(control):
                if isinstance(control, QComboBox):
                    control.setCurrentText(getattr(case, name))
                else:
                    control.setValue(getattr(case, name))
        self._show_anchor(anchor)
        self._replan()

    def _show_anchor(self, anchor):
        self.anchor_set = anchor is not None
        for control, value in zip(self.anchor_inputs, anchor or (0.0, 0.0)):
            with QSignalBlocker(control):
                control.setValue(value)

    def anchor(self):
        """The plan's origin as (latitude, longitude) in degrees, or None before a log or the user sets it."""
        return tuple(control.value() for control in self.anchor_inputs) if self.anchor_set else None

    def _anchor_edited(self, *_):
        self.anchor_set = True
        self._update_log()

    def mission_case(self):
        return MissionCase(
            **{
                name: control.currentText() if isinstance(control, QComboBox) else control.value()
                for name, control in self.inputs.items()
            }
        )

    def _replan(self, *_):
        """Plan from the inputs; a changed input clears the flight, and a plan the model refuses explains why."""
        self.result = self.energy = None
        self.export_button.setEnabled(False)
        self.file_status.hide()
        self._fill_legs(None)
        self._update_log()
        try:
            self.plan = plan_mission(self.mission_case())
        except ValueError as exc:
            self.plan = None
            self.log_button.setEnabled(False)
            self.export_plan_button.setEnabled(False)
            self.export_faults_button.setEnabled(False)
            self.plan_text.setText(f"This mission cannot be planned. {exc}")
            self.fly_button.setEnabled(False)
            self.summary.setText("")
            self.map.set_mission(None, message=str(exc))
            return
        self.plan_text.setText(_plan_text(self.plan, self.uses_chain()))
        self.fly_button.setEnabled(True)
        self.log_button.setEnabled(True)
        self.export_plan_button.setEnabled(True)
        self.export_faults_button.setEnabled(True)
        self.summary.setText("Fly mission to see the coverage, gaps, achieved sidelap and energy.")
        self.map.set_mission(self.plan)

    def fly(self):
        if self.uses_chain() and not self.uses_shared() and self.design is None:
            self.summary.setText(
                f"The mission could not be flown. Take design from Aerodynamics first: the "
                f"{mission_energy.CHAIN_SOURCE} needs a design for the battery power."
            )
            return
        energy = None
        try:
            result = fly_mission(self.mission_case())
            if self.uses_chain():
                aircraft = self.aircraft()
                energy = mission_energy.mission_energy(
                    result,
                    aircraft.design,
                    aircraft.auxiliary_w,
                    flight=self.flight_settings(),
                    **aircraft.sources(),
                )
        except ValueError as exc:
            self.summary.setText(f"The mission could not be flown. {exc}")
            return
        self.result, self.energy = result, energy
        self.summary.setText(_mission_summary(result, energy))
        self._fill_legs(result)
        self.export_button.setEnabled(True)
        self.map.set_mission(result.plan, result)
        self._update_log()

    def open_log(self):
        """Compare with flight log…: read a log with measured_import and compare it, flying the mission first."""
        name, _ = QFileDialog.getOpenFileName(self, "Compare with flight log", "", LOG_FILTER)
        if not name:
            return
        try:
            dataset = import_file(name)
            origin = log_positions(dataset)[3]
        except (OSError, ValueError) as exc:
            self.dataset = None
            self._update_log()
            self._log_message(f"Could not compare {Path(name).name} with the plan. {exc}")
            return
        self.dataset = dataset
        if not self.anchor_set:
            self._show_anchor(origin)
        if self.result is None:
            self.fly()  # compares the log once flown
            if self.result is not None:
                return
        self._update_log()

    def _log_message(self, text):
        self.log_status.setText(text)
        self.log_status.setVisible(bool(text))

    def _update_log(self):
        """Compare the loaded log with the flown mission. A refusal says why and clears the comparison."""
        self.comparison = None
        self.export_log_button.setEnabled(False)
        self.map.set_log(None)
        self.log_summary.hide()
        self._fill_log_table(None)
        if self.dataset is None:
            self._log_message("")
            return
        if self.result is None:
            self._log_message(
                f"Flight log {self.dataset.source_name} is loaded. Fly mission to compare it with "
                "this plan."
            )
            return
        try:
            comparison = compare_log(self.result, self.dataset, self.anchor())
        except ValueError as exc:
            self._log_message(f"Could not compare {self.dataset.source_name} with the plan. {exc}")
            return
        self.comparison = comparison
        self._log_message(_log_provenance(comparison))
        self.log_summary.setText(_log_summary(comparison))
        self.log_summary.show()
        self._fill_log_table(comparison)
        self.map.set_log(comparison)
        self.export_log_button.setEnabled(True)

    def _fill_log_table(self, comparison):
        table = self.log_table
        if comparison is None:
            table.setRowCount(0)
            table.hide()
            return

        def metres(value):
            return "—" if value is None else f"{value:.1f}"

        rows = [
            (
                str(item.line_number) if item.line_number else "All lines",
                f"{item.logged_fixes:,}",
                metres(item.simulated_max_m),
                metres(item.logged_max_m),
                metres(item.simulated_rms_m),
                metres(item.logged_rms_m),
                "—" if item.logged_mean_m is None else signed(item.logged_mean_m),
                f"{item.simulated_time_s:.1f}",
                f"{item.logged_time_s:.1f}",
            )
            for item in (*comparison.lines, comparison.total)
        ]
        table.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        bold = sized_font(table.font(), table.font().pointSizeF())
        bold.setBold(True)
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setTextAlignment(right)
                if r == len(rows) - 1:
                    item.setFont(bold)
                table.setItem(r, c, item)
        table.resizeRowsToContents()
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + 2 * table.frameWidth()
            + sum(table.rowHeight(i) for i in range(len(rows)))
        )
        table.show()

    def export_log(self):
        if self.comparison is None:
            return
        name, _ = QFileDialog.getSaveFileName(
            self, "Export log comparison", "survey-log-comparison.csv", "CSV (*.csv)"
        )
        if not name:
            return
        payload = log_comparison_csv(self.comparison).encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            message = f"Could not export the log comparison. {output.errorString()}"
        else:
            message = f"Exported {Path(name).name}."
        self.file_status.setText(message)
        self.file_status.show()

    def _fill_legs(self, result):
        table = self.legs_table
        if result is None:
            table.setRowCount(0)
            table.setFixedHeight(
                table.horizontalHeader().sizeHint().height() + 2 * table.frameWidth() + 4
            )
            return
        # With the Electric endurance chain its power and energy replace the assumed ones.
        priced = result.legs if self.energy is None else self.energy.legs
        total_wh = result.total_energy_wh if self.energy is None else self.energy.required_energy_wh
        if self.energy is not None and self.energy.flight is not None:
            rows = []
            for price in priced:
                leg = result.legs[price.leg_number - 3] if price.line_number is not None else None
                rows.append(
                    (
                        str(price.leg_number),
                        price.kind,
                        "" if price.line_number is None else str(price.line_number),
                        "" if leg is None else leg.direction,
                        f"{price.ground_distance_m / price.time_s if price.time_s else 0:.1f}",
                        f"{price.ground_distance_m:,.0f}",
                        f"{price.time_s:.1f}",
                        f"{price.mean_power_w:,.0f}",
                        f"{price.energy_wh:.2f}",
                        ""
                        if leg is None or leg.peak_cross_track_m is None
                        else f"{leg.peak_cross_track_m:.1f}",
                    )
                )
        else:
            rows = [
                (
                    str(leg.leg_number),
                    leg.kind,
                    str(leg.line_number),
                    leg.direction,
                    f"{leg.ground_speed_mps:.1f}",
                    f"{leg.ground_distance_m:,.0f}",
                    f"{leg.time_s:.1f}",
                    f"{price.mean_power_w:,.0f}",
                    f"{price.energy_wh:.2f}",
                    "" if leg.peak_cross_track_m is None else f"{leg.peak_cross_track_m:.1f}",
                )
                for leg, price in zip(result.legs, priced, strict=True)
            ]
        peaks = [
            leg.peak_cross_track_m for leg in result.legs if leg.peak_cross_track_m is not None
        ]
        time_s = result.total_time_s if self.energy is None else self.energy.total_time_s
        distance = (
            result.total_distance_m
            if self.energy is None
            else sum(leg.ground_distance_m for leg in priced)
        )
        rows.append(
            (
                "Total",
                "",
                "",
                f"{len(result.plan.lines)} lines, {len(result.plan.turns)} turns",
                f"{distance / time_s:.1f}",
                f"{distance:,.0f}",
                f"{time_s:.1f}",
                f"{total_wh * 3600 / time_s:,.0f}",
                f"{total_wh:.2f}",
                f"{max(peaks):.1f}",
            )
        )
        table.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        bold = sized_font(table.font(), table.font().pointSizeF())
        bold.setBold(True)
        for r, values in enumerate(rows):
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                if c >= 4 or c in (0, 2):
                    item.setTextAlignment(right)
                if r == len(rows) - 1:
                    item.setFont(bold)
                table.setItem(r, c, item)
        table.resizeRowsToContents()
        shown = min(len(rows), LEG_ROWS_SHOWN)
        table.setFixedHeight(
            table.horizontalHeader().sizeHint().height()
            + 2 * table.frameWidth()
            + sum(table.rowHeight(i) for i in range(shown))
        )

    def export_legs(self):
        if self.result is None:
            return
        energy = self.energy  # with the Electric endurance chain, its energy per leg and the design
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export survey mission legs",
            "survey-mission-energy.csv" if energy else "survey-mission-legs.csv",
            "CSV (*.csv)",
        )
        if not name:
            return
        text = legs_csv(self.result.legs) if energy is None else mission_energy.energy_csv(energy)
        payload = text.encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            message = f"Could not export the legs. {output.errorString()}"
        else:
            message = f"Exported {Path(name).name}."
        self.file_status.setText(message)
        self.file_status.show()

    def export_plan(self):
        """Export QGroundControl plan and SITL wind…: the planned lines as a .plan, the steady wind beside it."""
        if self.plan is None:
            return
        anchor = self.anchor()
        if anchor is None:
            self._ask_for_anchor()
            return
        try:
            plan_text = plan_json(self.plan, anchor)
        except ValueError as exc:
            self._file_message(f"Could not export the QGroundControl plan. {exc}")
            return
        try:
            wind_text, refusal = sitl_wind_parameters(self.plan.case), None
        except ValueError as exc:
            wind_text, refusal = None, str(exc)
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export QGroundControl plan",
            "survey-mission.plan",
            "QGroundControl plan (*.plan)",
        )
        if not name:
            return
        error = self._write_file(name, plan_text)
        if error is not None:
            message = f"Could not export the QGroundControl plan. {error}"
        elif refusal is not None:
            message = f"Exported {Path(name).name}. No SITL wind file was written. {refusal}"
        else:
            wind_name = sitl_file_name(name)
            error = self._write_file(str(wind_name), wind_text)
            message = (
                f"Exported {Path(name).name}. Could not export the SITL wind file. {error}"
                if error is not None
                else f"Exported {Path(name).name} and {wind_name.name}."
            )
        self._file_message(message)

    def export_faults(self):
        """Export SITL faults…: a parameter file for each fault and one that ends them all, in one folder."""
        if self.plan is None:
            return
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder for the SITL fault files")
        if not folder:
            return
        files = sitl_fault_files(self.plan.case)
        for name, text in files.items():
            error = self._write_file(str(Path(folder) / name), text)
            if error is not None:
                self._file_message(f"Could not export {name}, so the set is incomplete. {error}")
                return
        self._file_message(
            f"Exported {len(files)} SITL fault files to {Path(folder).name or folder}. In the simulator, load "
            f"one in flight with MAVProxy's param load, and {SITL_CLEAR_FAULTS} to end it."
        )

    def _ask_for_anchor(self):
        """No anchor yet: say how to set one under the anchor's fields, scroll them into view and focus the latitude."""
        self.file_status.hide()
        self._log_message(
            "Set the anchor to export the QGroundControl plan: enter the latitude and longitude of the area's "
            "start-left corner in Anchor latitude, north + and Anchor longitude, east + above, or open a scenario or "
            "a flight log that sets it. Then export again."
        )
        field = self.anchor_inputs[0]
        area = self.parentWidget()
        while area is not None and not isinstance(area, QScrollArea):
            area = area.parentWidget()
        if area is not None:
            QCoreApplication.sendPostedEvents(
                None, QEvent.Type.LayoutRequest
            )  # place the message before scrolling
            area.ensureWidgetVisible(self.log_status)
            area.ensureWidgetVisible(field)
        field.setFocus(Qt.FocusReason.OtherFocusReason)
        field.selectAll()

    def _file_message(self, text):
        self.file_status.setText(text)
        self.file_status.show()

    @staticmethod
    def _write_file(name, text):
        """Write a text file whole or not at all, as the other exports do: the error, or None once written."""
        payload = text.encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            return output.errorString()
        return None


def _swatch(color):
    pixmap = QPixmap(12, 12)
    pixmap.fill(QColor(color))
    return QIcon(pixmap)


class SurveyPanel(QWidget):
    """Standalone classroom experiment, independent of the installed systems project."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.baseline = None
        self.result = None
        self.compared = None
        self.playhead = 0.0
        self.first_show = True
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        outer.addWidget(scroll)
        container = QWidget()
        scroll.setWidget(container)
        body = QVBoxLayout(container)
        body.setContentsMargins(1, 1, 6, 2)
        body.setSpacing(8)
        controls, config = card()
        body.addWidget(controls)
        row = QGridLayout()
        row.setHorizontalSpacing(12)
        row.setVerticalSpacing(3)
        config.addLayout(row)
        self.strategy = self._combo(STRATEGIES)
        self.wind = self._combo(WINDS, "Steady crosswind")
        self.layout_choice = self._combo(LAYOUTS, "Line abreast")
        for i, (name, control) in enumerate(
            (
                ("Flight strategy", self.strategy),
                ("Sampling formation", self.layout_choice),
                ("Wind field", self.wind),
            )
        ):
            self._field(row, name, control, i)
        self.scenario_menu = QPushButton("Scenario")
        self.scenario_menu.setAccessibleName("Survey scenario file")
        menu = QMenu(self.scenario_menu)
        menu.addAction("Open survey scenario…", self.open_scenario)
        menu.addAction("Save survey scenario…", self.save_scenario)
        self.scenario_menu.setMenu(menu)
        row.addWidget(self.scenario_menu, 1, 3)
        self.compare = QCheckBox("Compare all steering methods")
        self.compare.setToolTip("Fly every steering method in the same wind and starting geometry.")
        row.addWidget(self.compare, 2, 0, 1, 4)  # its own row, so the grid keeps its width
        self.file_status = label("", "muted")
        self.file_status.setTextFormat(Qt.TextFormat.PlainText)
        self.file_status.setWordWrap(True)
        config.addWidget(self.file_status)
        self.file_status.hide()

        self.map = _TransectMap()
        body.addWidget(self.map, 1)
        playback = QHBoxLayout()
        self.play = button("Play", self.toggle_playback, "primary")
        self.play.setMinimumWidth(66)
        self.restart = button("Restart", self.restart_playback)
        self.speed = self._combo(("1×", "2×", "4×", "8×", "16×"), "4×")
        self.speed.setAccessibleName("Playback speed")
        self.speed.setToolTip("Playback speed")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName("Survey playback time")
        self.slider.valueChanged.connect(self._scrub)
        self.time = label()
        self.time.setMinimumWidth(87)
        for control in (self.play, self.restart, self.speed, self.slider, self.time):
            playback.addWidget(control, 1 if control is self.slider else 0)
        body.addLayout(playback)
        self.compare_card, comparing = card()
        body.addWidget(self.compare_card)
        heading = QHBoxLayout()
        heading.addWidget(label("Steering comparison", "section"))
        heading.addStretch(1)
        tolerance_label = label("Lane tolerance", "muted")
        heading.addWidget(tolerance_label)
        self.tolerance = self._spin(1, 200, 10, " m", decimal=True)
        self.tolerance.setDecimals(1)
        self.tolerance.setAccessibleName("Lane tolerance")
        tolerance_label.setBuddy(self.tolerance)
        heading.addWidget(self.tolerance)
        self.export_compare = button("Export comparison CSV…", self.export_comparison)
        heading.addWidget(self.export_compare)
        comparing.addLayout(heading)
        note = label(
            "Every method flies the same airspeed, starting positions, wind field and duration. "
            "The shaded band is the lane tolerance. Click the chart to move the playhead. "
            f"A method counts as settled once its error stays inside the band for {SETTLE_DWELL_S:g} s "
            f"to the end of the run, or a full {WIND_CYCLE_S['Variable wind']:g} s cycle in variable wind.",
            "muted",
        )
        note.setWordWrap(True)
        comparing.addWidget(note)
        self.error_chart = _ErrorChart()
        self.error_chart.seek.connect(self._chart_seek)
        comparing.addWidget(self.error_chart)
        self.metrics = QTableWidget(0, 7)
        self.metrics.setHorizontalHeaderLabels(
            [
                "Steering method",
                "Aircraft",
                "Peak error (m)",
                "RMS error (m)",
                "Final error (m)",
                "Outside tolerance (s)",
                "Settled after (s)",
            ]
        )
        self.metrics.horizontalHeaderItem(6).setToolTip(
            "When the error last entered the tolerance band, if it then stayed inside to the end of the run "
            f"for at least {SETTLE_DWELL_S:g} s ({WIND_CYCLE_S['Variable wind']:g} s in variable wind). "
            "0.0: it never left the band. Unconfirmed: inside at the end, but not for long enough to tell."
        )
        self.metrics.setAccessibleName("Lane-keeping metrics for each steering method")
        self.metrics.verticalHeader().setVisible(False)
        self.metrics.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.metrics.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.metrics.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        header = self.metrics.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        comparing.addWidget(self.metrics)
        self.compare_card.hide()
        details, info = card()
        body.addWidget(details)
        self.mission = _MissionSection()
        body.addWidget(self.mission)
        header = QHBoxLayout()
        header.addWidget(label("Flight telemetry", "section"))
        header.addStretch(1)
        self.track = QComboBox()
        self.track.setAccessibleName("Telemetry aircraft")
        self.follow = QCheckBox("Follow aircraft")
        self.follow.toggled.connect(self._follow)
        header.addWidget(self.track)
        header.addWidget(self.follow)
        info.addLayout(header)
        self.telemetry = label()
        self.telemetry.setWordWrap(True)
        info.addWidget(self.telemetry)
        tools = QHBoxLayout()
        self.pin = button("Pin baseline", self.pin_baseline)
        self.clear = button("Clear baseline", self.clear_baseline)
        self.clear.setEnabled(False)
        tools.addWidget(self.pin)
        tools.addWidget(self.clear)
        tools.addStretch(1)
        self.more = QToolButton()
        self.more.setText("Model details")
        self.more.setCheckable(True)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more.setArrowType(Qt.ArrowType.RightArrow)
        self.more.setAccessibleName("Show model details and experiment parameters")
        tools.addWidget(self.more)
        info.addLayout(tools)
        self.comparison = label("", "muted")
        self.comparison.setWordWrap(True)
        info.addWidget(self.comparison)
        self.advanced = QWidget()
        advanced = QVBoxLayout(self.advanced)
        advanced.setContentsMargins(0, 8, 0, 0)
        more_fields = QGridLayout()
        self.airspeed = self._spin(15, 75, 35, " m/s", decimal=True)
        self.spacing = self._spin(10, 500, 180, " m", decimal=True)
        self.duration = self._spin(10, 300, 90, " s")
        for i, (name, widget) in enumerate(
            (
                ("True airspeed", self.airspeed),
                ("Lane spacing", self.spacing),
                ("Run duration", self.duration),
            )
        ):
            self._field(more_fields, name, widget, i)
        advanced.addLayout(more_fields)
        self.equations = label()
        self.equations.setWordWrap(True)
        advanced.addWidget(self.equations)
        limits = label(
            "Each aircraft samples independently at constant altitude and airspeed. The model prescribes "
            "local wind. Samples are one second apart; heading hold and the two correction methods use "
            "one-second steps and line tracking 0.25 s steps. Roll dynamics, sensor errors, terrain "
            "and interaction between aircraft are outside this model.",
            "muted",
        )
        limits.setWordWrap(True)
        advanced.addWidget(limits)
        info.addWidget(self.advanced)
        self.advanced.hide()
        self.more.toggled.connect(self._show_details)
        for combo in (self.strategy, self.wind, self.layout_choice):
            combo.currentIndexChanged.connect(self._rebuild)
        for spin in (self.spacing, self.duration, self.airspeed):
            spin.valueChanged.connect(self._rebuild)
        self.track.currentIndexChanged.connect(self._show_sample)
        self.compare.toggled.connect(self._rebuild)
        self.tolerance.valueChanged.connect(self._update_comparison)
        self._rebuild()

    @staticmethod
    def _field(grid, name, widget, column):
        title = label(name, "muted")
        title.setBuddy(widget)
        widget.setAccessibleName(name)
        grid.addWidget(title, 0, column)
        grid.addWidget(widget, 1, column)
        grid.setColumnStretch(column, 1)

    @staticmethod
    def _combo(values, default=None):
        c = QComboBox()
        c.addItems(values)
        if default is not None:
            c.setCurrentText(default)
        return c

    @staticmethod
    def _spin(low, high, value, suffix, decimal=False):
        s = NumberBox() if decimal else QSpinBox()
        if decimal:
            s.setDecimals(3)
        s.setRange(low, high)
        s.setValue(value)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        return s

    def showEvent(self, event):
        super().showEvent(event)
        if self.first_show:
            self.first_show = False
            self._set_playing(True)

    def hideEvent(self, event):
        self._set_playing(False)
        super().hideEvent(event)

    def _show_details(self, checked):
        self.advanced.setVisible(checked)
        self.more.setArrowType(Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow)
        self._show_sample()

    def _follow(self, checked):
        self.map.is_following = checked
        self.map.update()

    def _rebuild(self, *_):
        was_playing = self.timer.isActive()
        self._set_playing(False)
        case = SurveyCase(
            strategy=self.strategy.currentText(),
            wind=self.wind.currentText(),
            layout=self.layout_choice.currentText(),
            airspeed_mps=self.airspeed.value(),
            duration_s=self.duration.value(),
            spacing_m=self.spacing.value(),
        )
        if self.compare.isChecked():
            self.compared = compare_strategies(case)
            self.result = self.compared[case.strategy]
        else:
            self.compared = None
            self.result = run_survey(case)
        idx = max(0, self.track.currentIndex())
        self.track.blockSignals(True)
        self.track.clear()
        self.track.addItems([t.name for t in self.result.tracks])
        self.track.setCurrentIndex(min(idx, self.track.count() - 1))
        self.track.blockSignals(False)
        self.spacing.setEnabled(self.track.count() > 1)
        self.slider.setMaximum(case.duration_s * 10)
        self.slider.setPageStep(max(10, case.duration_s * 10 // 20))  # a groove click moves 5 %
        self._refresh_map()
        self.compare_card.setVisible(self.compared is not None)
        self.pin.setEnabled(self.compared is None)
        self.pin.setToolTip(
            "Keep this run to compare later runs against."
            if self.compared is None
            else "Turn off Compare all steering methods to pin a baseline."
        )
        self._update_comparison()
        self._seek(min(self.playhead, case.duration_s))  # keep the moment being studied
        self._describe_comparison()
        if was_playing:
            self._set_playing(True)

    def _set_playing(self, enabled):
        if enabled:
            self.clock.start()
            self.timer.start()
        else:
            self.timer.stop()
        self.play.setText("Pause" if enabled else "Play")

    def toggle_playback(self):
        if self.timer.isActive():
            self._set_playing(False)
        else:
            if self.playhead >= self.result.case.duration_s:
                self._seek(0)
            self._set_playing(True)

    def restart_playback(self):
        self._seek(0)
        self._set_playing(True)

    def start_crosswind_experiment(self):
        case = SurveyCase(layout="Line abreast")
        with ExitStack() as stack:
            for control in (
                self.strategy,
                self.wind,
                self.layout_choice,
                self.airspeed,
                self.duration,
                self.spacing,
                self.compare,
                self.tolerance,
                self.track,
            ):
                stack.enter_context(QSignalBlocker(control))
            self.strategy.setCurrentText(case.strategy)
            self.wind.setCurrentText(case.wind)
            self.layout_choice.setCurrentText(case.layout)
            self.airspeed.setValue(case.airspeed_mps)
            self.duration.setValue(case.duration_s)
            self.spacing.setValue(case.spacing_m)
            self.tolerance.setValue(10)
            self.track.setCurrentIndex(0)
            self.compare.setChecked(True)
        self._rebuild()
        self.restart_playback()

    def _tick(self):
        self._seek(
            self.playhead
            + self.clock.restart() / 1000 * (1, 2, 4, 8, 16)[self.speed.currentIndex()]
        )
        if self.playhead >= self.result.case.duration_s:
            self._set_playing(False)

    def _chart_seek(self, seconds):
        self._seek(seconds)
        self.clock.restart()

    def _scrub(self, value):
        self._seek(value / 10)
        self.clock.restart()

    def _seek(self, seconds):
        self.playhead = min(float(self.result.case.duration_s), max(0.0, seconds))
        self.slider.blockSignals(True)
        self.slider.setValue(round(self.playhead * 10))
        self.slider.blockSignals(False)
        self._show_sample()

    def _show_sample(self, *_):
        idx = max(0, self.track.currentIndex())
        if self.compared:
            self.error_chart.playhead = self.playhead
            self.error_chart.update()
        self.map.playhead = self.playhead
        self.map.inspect = idx
        self.map.update()
        track = self.result.tracks[idx]
        i, _ = _interpolated(track, self.map.current_times, self.playhead)
        s = track.samples[i]
        self.time.setText(f"{self.playhead:.1f} / {self.result.case.duration_s} s")
        shown = f"{self.result.case.strategy}  ·  {track.name}\n" if self.compared else ""
        telemetry = shown + (
            f"{s.time_s:g} s sample   ·   Heading {bearing(s.heading_deg, pad=True)}° true   ·   "
            f"Ground speed {s.groundspeed_mps:.1f} m/s   ·   Lane error {signed(s.cross_track_m)} m\n"
            f"Position E {signed(s.east_m, 0)} m, N {signed(s.north_m, 0)} m   ·   "
            f"Local wind E {signed(s.wind_east_mps)}, N {signed(s.wind_north_mps)} m/s"
        )
        if len(self.result.tracks) == 2:
            left, right = self.result.tracks
            separation = right.samples[i].east_m - left.samples[i].east_m
            telemetry += (
                f"\nEast spacing   ·   Planned lanes {self.result.case.spacing_m:g} m"
                f"   ·   Measured between aircraft {separation:.1f} m"
            )
        self.telemetry.setText(telemetry)
        if not self.advanced.isVisible() and not self.more.isChecked():
            return
        psi = math.radians(s.heading_deg)
        if self.result.case.strategy == "Heading hold":
            strategy = "Heading hold points due north as the wind moves the aircraft."
        elif self.result.case.strategy == "Wind correction":
            strategy = "Wind correction is the ideal case: heading instantly cancels the local eastward wind velocity."
        elif self.result.case.strategy == "Line tracking":
            crab = math.degrees(math.asin(-s.wind_east_mps / s.airspeed_mps))
            steer = math.degrees(math.atan2(-s.cross_track_m, LINE_LOOKAHEAD_M))
            strategy = (
                f"Line tracking aims at its lane {LINE_LOOKAHEAD_M:g} m ahead. Commanded heading = crab angle "
                f"{signed(crab)}° + atan2(−e, {LINE_LOOKAHEAD_M:g} m) {signed(steer)}° = {bearing(crab + steer)}°, "
                f"followed with an {HEADING_RESPONSE_S:g} s time constant and at most {MAX_TURN_RATE_DEG_S:g}°/s."
            )
        else:
            target = math.degrees(math.asin(-s.wind_east_mps / s.airspeed_mps))
            strategy = (
                f"Gradual wind correction approaches the local wind-cancelling heading {bearing(target)}° "
                f"with an {HEADING_RESPONSE_S:g} s time constant. Drift accumulates while heading changes."
            )
        wind_law = {
            "Calm": "The wind components are zero.",
            "Steady crosswind": "The eastward wind component is constant at 6 m/s.",
            "Variable wind": "At time t in seconds, wE = 5 + 3 sin(2πt/60) and wN = 1.5 sin(2πt/45), in m/s.",
            "Sheared crosswind": "At position E in metres, wE = 5 + 3 tanh(E/120) m/s and wN = 0. "
            "Aircraft on different lanes can experience different wind speeds.",
        }[self.result.case.wind]
        east_air = s.airspeed_mps * math.sin(psi)
        north_air = s.airspeed_mps * math.cos(psi)
        self.equations.setText(
            f"Ground velocity is air velocity plus wind. With heading ψ measured clockwise from north,\n"
            f"vE = V sin(ψ) + wE = {signed(east_air, 2)} + ({signed(s.wind_east_mps, 2)}) = "
            f"{signed(east_air + s.wind_east_mps, 2)} m/s\n"
            f"vN = V cos(ψ) + wN = {signed(north_air, 2)} + ({signed(s.wind_north_mps, 2)}) = "
            f"{signed(north_air + s.wind_north_mps, 2)} m/s\n"
            f"Lane error = E − Eₗₐₙₑ = {round(s.east_m, 1) or 0.0:.1f} − ({round(track.lane_east_m, 1) or 0.0:.1f}) = "
            f"{signed(s.cross_track_m)} m. " + strategy + " " + wind_law
        )

    def pin_baseline(self):
        self.baseline = self.result
        self.clear.setEnabled(True)
        self._refresh_map()
        self._describe_comparison()

    def clear_baseline(self):
        self.baseline = None
        self.clear.setEnabled(False)
        self._refresh_map()
        self._describe_comparison()

    def _refresh_map(self):
        # The pinned baseline stays pinned but is not drawn while every method is compared.
        self.map.set_runs(self.result, None if self.compared else self.baseline, self.compared)

    def _settling_text(self, metrics, track, wind):
        """Table text and tooltip for one aircraft's settling time."""
        if metrics.settling_time_s is not None:
            return f"{metrics.settling_time_s:.1f}", ""
        if metrics.inside_since_s is None:
            return "Not settled", "Outside the tolerance at the end of the run."
        dwell = settling_dwell_s(wind)
        stay = track.samples[-1].time_s - metrics.inside_since_s
        needed = math.ceil(metrics.inside_since_s + dwell)
        advice = (
            f" A run of {needed} s or longer can confirm it."
            if needed <= self.duration.maximum()
            else ""
        )
        return "Unconfirmed", (
            f"Inside the tolerance for the last {stay:.1f} s. A method must stay inside "
            f"for {dwell:g} s to count as settled.{advice}"
        )

    def _update_comparison(self, *_):
        if not self.compared:
            return
        tolerance = self.tolerance.value()
        self.error_chart.set_results(self.compared, tolerance)
        self.error_chart.playhead = self.playhead
        rows = [
            (
                strategy,
                track,
                result.case.wind,
                lane_metrics(track, tolerance, settling_dwell_s(result.case.wind)),
            )
            for strategy, result in self.compared.items()
            for track in result.tracks
        ]
        self.metrics.setRowCount(len(rows))
        right = Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        for r, (strategy, track, wind, m) in enumerate(rows):
            settled, settled_tip = self._settling_text(m, track, wind)
            values = (
                strategy,
                track.name,
                f"{m.peak_abs_m:.1f}",
                f"{m.rms_m:.1f}",
                signed(m.final_m),
                f"{m.time_outside_s:.1f}",
                settled,
            )
            for c, value in enumerate(values):
                item = QTableWidgetItem(value)
                if c == 0:
                    item.setIcon(_swatch(STRATEGY_COLORS[strategy]))
                if c >= 2:
                    item.setTextAlignment(right)
                if c == 6:
                    item.setToolTip(settled_tip)
                self.metrics.setItem(r, c, item)
        self.metrics.resizeRowsToContents()
        height = self.metrics.horizontalHeader().sizeHint().height() + 2 * self.metrics.frameWidth()
        self.metrics.setFixedHeight(
            height + sum(self.metrics.rowHeight(i) for i in range(len(rows)))
        )

    def export_comparison(self):
        if not self.compared:
            return
        name, _ = QFileDialog.getSaveFileName(
            self, "Export steering comparison", "steering-comparison.csv", "CSV (*.csv)"
        )
        if not name:
            return
        text = io.StringIO(newline="")
        writer = csv.writer(text)
        writer.writerow(COMPARISON_COLUMNS)
        writer.writerows(comparison_rows(self.compared))
        payload = text.getvalue().encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self._file_message(f"Could not export the comparison. {output.errorString()}")
            return
        self._file_message(f"Exported {Path(name).name}.")

    def _describe_comparison(self):
        r = self.result
        shown = f"{r.case.strategy}  ·  " if self.compared else ""
        pooled = "  (pooled over all aircraft)" if len(r.tracks) > 1 else ""
        msg = (
            f"{shown}Full run  ·  Peak absolute lane error {r.max_cross_track_m:.1f} m  ·  "
            f"RMS lane error {r.rms_cross_track_m:.1f} m{pooled}"
        )
        if len(r.tracks) > 1:
            msg += "\n" + "  ·  ".join(
                f"{t.name}  ·  peak {peak:.1f} m  ·  RMS {rms:.1f} m"
                for t, peak, rms in zip(
                    r.tracks, r.track_max_cross_track_m, r.track_rms_cross_track_m
                )
            )
        if self.baseline and self.compared:
            msg += "\nThe pinned baseline is hidden while every steering method is compared."
        elif self.baseline:
            b = self.baseline
            c = b.case
            msg += (
                f"\nBaseline  ·  {c.strategy} / {c.layout} / {c.wind} / {c.airspeed_mps:g} m/s / "
                f"{c.duration_s} s / {c.spacing_m:g} m spacing"
                f"\nChange from baseline  ·  Peak {signed(r.max_cross_track_m - b.max_cross_track_m)} m  ·  "
                f"RMS {signed(r.rms_cross_track_m - b.rms_cross_track_m)} m"
            )
        self.comparison.setText(msg)

    def _file_message(self, message):
        self.file_status.setText(message)
        self.file_status.setVisible(True)

    def save_scenario(self):
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Save survey scenario",
            "survey-scenario.json",
            "Survey scenario (*.json)",
        )
        if not name:
            return
        anchor = self.mission.anchor()
        data = {
            "type": "aerostudio.survey",
            "schema_version": 3,
            "studio_version": __version__,
            "model": model_parameters(),
            "case": asdict(self.result.case),
            "baseline": asdict(self.baseline.case) if self.baseline else None,
            "expected": {
                "case": _expected_errors(self.result),
                "baseline": _expected_errors(self.baseline),
            },
            "mission": mission_settings(self.mission.mission_case()),
            "mission_anchor": None
            if anchor is None
            else {"latitude_deg": anchor[0], "longitude_deg": anchor[1]},
        }
        if self.mission.uses_chain():
            try:
                data["electric_snapshot"] = electric.snapshot(self.mission.aircraft())
            except (ValueError, ArithmeticError) as error:
                self._file_message(f"Could not save scenario. {error}")
                return
            data["schema_version"] = 4
            flight = self.mission.flight_settings()
            if flight is not None:
                data["schema_version"] = 5
                data["mission_flight"] = asdict(flight)
        payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
        if len(payload) > electric.MAX_BYTES:
            self._file_message("Could not save scenario. The electric design exceeds 2 MB.")
            return
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self._file_message(f"Could not save scenario. {output.errorString()}")
            return
        message = f"Saved {Path(name).name}."
        if self.mission.uses_chain():
            message += f" Saved the {mission_energy.CHAIN_SOURCE} design and auxiliary load as a separate snapshot."
        self._file_message(message)

    def set_design_source(self, source):
        """Give Survey flight the Aerodynamics workspace's design, for Battery power from (7.3)."""
        self.mission.set_design_source(source)

    def open_scenario(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Open survey scenario", "", "Survey scenario (*.json)"
        )
        if not name:
            return
        try:
            with open(name, "rb") as file:
                payload = file.read(electric.MAX_BYTES + 1)
            data, current, baseline, warnings, mission, anchor = read_scenario(payload)
            aircraft = (
                electric.read_snapshot(data["electric_snapshot"])
                if data["schema_version"] in (4, 5)
                else None
            )
        except (
            OSError,
            ValueError,
            TypeError,
            RecursionError,
            ArithmeticError,
            KeyError,
            IndexError,
        ) as exc:
            self._file_message(f"Could not open scenario. {exc}")
            return
        self._set_playing(False)
        case = current.case
        for widget, value in (
            (self.strategy, case.strategy),
            (self.wind, case.wind),
            (self.layout_choice, case.layout),
            (self.airspeed, case.airspeed_mps),
            (self.spacing, case.spacing_m),
            (self.duration, case.duration_s),
        ):
            widget.blockSignals(True)
            if isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            else:
                widget.setValue(value)
            widget.blockSignals(False)
        self.baseline = baseline
        self.clear.setEnabled(baseline is not None)
        self._rebuild()
        flight = _read_flight(data) if data["schema_version"] == 5 else None
        self.mission.set_inputs(mission, anchor, aircraft, flight)  # older files: the defaults
        message = f"Opened {Path(name).name}."
        if warnings:
            message += "\nWarning: " + "\n".join(warnings)
        elif data["schema_version"] == 1:
            message += "\nThis scenario has no saved cross-track errors for verification."
        self._file_message(message)
