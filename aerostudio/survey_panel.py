"""Replay independent civilian sampling transects on a local east/north grid."""

import json
import math
from bisect import bisect_right
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from PySide6.QtCore import (
    QElapsedTimer,
    QIODevice,
    QPointF,
    QRectF,
    QSaveFile,
    Qt,
    QTimer,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .survey import (
    HEADING_RESPONSE_S,
    LAYOUTS,
    LINE_LOOKAHEAD_M,
    MAX_TURN_RATE_DEG_S,
    STRATEGIES,
    WINDS,
    SurveyCase,
    run_survey,
)
from .theme import button, card, label

TRACK_COLORS = ("#77e4c8", "#86b8ff")
BASELINE = "#e7bb78"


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
        self.current_times = self.baseline_times = ()
        self.playhead = 0.0
        self.inspect = 0
        self.is_following = False

    def set_runs(self, current, baseline):
        self.current, self.baseline = current, baseline
        self.current_times = tuple(s.time_s for s in current.tracks[0].samples)
        self.baseline_times = (
            tuple(s.time_s for s in baseline.tracks[0].samples) if baseline else ()
        )
        east, north = [], []
        for result in (current, baseline):
            if result is None:
                continue
            for track in result.tracks:
                east.append(track.lane_east_m)
                east.extend(s.east_m for s in track.samples)
                north.extend(s.north_m for s in track.samples)
        self.bounds = (min(east), max(east), min(north), max(north))
        self.update()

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
            area = QRectF(34, 41, w - 68, h - 90)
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
            p.setClipRect(QRectF(0, 29, w, h - 60))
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

            p.setPen(QPen(QColor("#8098a5"), 1.3, Qt.PenStyle.DashLine))
            for track in self.current.tracks:
                norths = [track.start_north_m, track.samples[-1].north_m]
                p.drawLine(
                    project(track.lane_east_m, min(norths)),
                    project(track.lane_east_m, max(norths)),
                )

            def draw_track(track, times, color, baseline=False):
                idx, here = _interpolated(track, times, self.playhead)
                path = QPainterPath()
                path.moveTo(project(track.samples[0].east_m, track.samples[0].north_m))
                for j in range(1, idx + 1):
                    sample = track.samples[j]
                    path.lineTo(project(sample.east_m, sample.north_m))
                endpoint = project(here.east_m, here.north_m)
                path.lineTo(endpoint)
                p.setPen(
                    QPen(
                        QColor(color),
                        1.6 if baseline else 2.2,
                        Qt.PenStyle.DashDotLine if baseline else Qt.PenStyle.SolidLine,
                    )
                )
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                if baseline:
                    p.drawEllipse(endpoint, 4, 4)
                return endpoint, here

            if self.baseline:
                for track in self.baseline.tracks:
                    draw_track(track, self.baseline_times, BASELINE, True)
            markers = []
            for i, track in enumerate(self.current.tracks):
                color = TRACK_COLORS[i % len(TRACK_COLORS)]
                point, position = draw_track(track, self.current_times, color)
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
                p.setFont(QFont("Segoe UI", 8))
                bounds = p.fontMetrics().boundingRect(name)
                left = min(w - bounds.width() - 12, max(5, point.x() + 10))
                top = point.y() - 29 if i == 0 else point.y() + 10
                rect = QRectF(left, min(h - 50, max(31, top)), bounds.width() + 9, 17)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor("#192f3c"))
                p.drawRoundedRect(rect, 3, 3)
                p.setPen(QColor(color))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)
            p.restore()
            self._legend(p, scale)
        finally:
            p.end()

    def _legend(self, p, scale):
        width, height = self.width(), self.height()
        p.setFont(QFont("Segoe UI", 8))
        x = 14
        legend = [
            ("Planned lane", "#acbdc6", Qt.PenStyle.DashLine),
            ("Flown", TRACK_COLORS[0], Qt.PenStyle.SolidLine),
        ]
        if self.baseline:
            legend.append(("Baseline", BASELINE, Qt.PenStyle.DashDotLine))
        for caption, color, style in legend:
            p.setPen(QPen(QColor(color), 1.8, style))
            p.drawLine(QPointF(x, 16), QPointF(x + 18, 16))
            p.setPen(QColor("#c4d2da"))
            p.drawText(QPointF(x + 22, 20), caption)
            x += 38 + p.fontMetrics().horizontalAdvance(caption)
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
                p.drawLine(
                    tip, tip - QPointF(5 * dx - side * 3 * dy, 5 * dy + side * 3 * dx)
                )
        p.setPen(QColor("#c4d2da"))
        p.drawText(QPointF(width - size - 15, height - 11), wind_text)


class SurveyPanel(QWidget):
    """Standalone classroom experiment, independent of the installed systems project."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.baseline = None
        self.result = None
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
        details, info = card()
        body.addWidget(details)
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
            "local wind and uses a one-second integration step. Roll dynamics, sensor errors, terrain "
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
        s = QDoubleSpinBox() if decimal else QSpinBox()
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
        self.more.setArrowType(
            Qt.ArrowType.DownArrow if checked else Qt.ArrowType.RightArrow
        )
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
        self.map.set_runs(self.result, self.baseline)
        self._seek(0)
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

    def _tick(self):
        self._seek(
            self.playhead
            + self.clock.restart() / 1000 * (1, 2, 4, 8, 16)[self.speed.currentIndex()]
        )
        if self.playhead >= self.result.case.duration_s:
            self._set_playing(False)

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
        self.map.playhead = self.playhead
        self.map.inspect = idx
        self.map.update()
        track = self.result.tracks[idx]
        i, _ = _interpolated(track, self.map.current_times, self.playhead)
        s = track.samples[i]
        self.time.setText(f"{self.playhead:.1f} / {self.result.case.duration_s} s")
        telemetry = (
            f"{s.time_s:g} s sample   ·   Heading {s.heading_deg % 360:05.1f}° true   ·   "
            f"Ground speed {s.groundspeed_mps:.1f} m/s   ·   Lane error {s.cross_track_m:+.1f} m\n"
            f"Position E {s.east_m:+.0f} m, N {s.north_m:+.0f} m   ·   "
            f"Local wind E {s.wind_east_mps:+.1f}, N {s.wind_north_mps:+.1f} m/s"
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
            strategy = "Ideal wind correction instantly sets heading to cancel local eastward wind velocity."
        elif self.result.case.strategy == "Line tracking":
            crab = math.degrees(math.asin(-s.wind_east_mps / s.airspeed_mps))
            steer = math.degrees(math.atan2(-s.cross_track_m, LINE_LOOKAHEAD_M))
            strategy = (
                f"Line tracking aims at its lane {LINE_LOOKAHEAD_M:g} m ahead. Commanded heading = crab angle "
                f"{crab:+.1f}° + atan2(−e, {LINE_LOOKAHEAD_M:g} m) {steer:+.1f}° = {(crab + steer) % 360:.1f}°, "
                f"followed with an {HEADING_RESPONSE_S:g} s time constant and at most {MAX_TURN_RATE_DEG_S:g}°/s."
            )
        else:
            target = math.degrees(math.asin(-s.wind_east_mps / s.airspeed_mps)) % 360
            strategy = (
                f"Gradual correction approaches the local wind-cancelling heading {target:.1f}° "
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
            f"vE = V sin(ψ) + wE = {east_air:+.2f} + ({s.wind_east_mps:+.2f}) = {east_air + s.wind_east_mps:+.2f} m/s\n"
            f"vN = V cos(ψ) + wN = {north_air:+.2f} + ({s.wind_north_mps:+.2f}) = {north_air + s.wind_north_mps:+.2f} m/s\n"
            f"Lane error = E − Eₗₐₙₑ = {s.east_m:.1f} − ({track.lane_east_m:.1f}) = {s.cross_track_m:+.1f} m. "
            + strategy
            + " "
            + wind_law
        )

    def pin_baseline(self):
        self.baseline = self.result
        self.clear.setEnabled(True)
        self.map.set_runs(self.result, self.baseline)
        self._describe_comparison()

    def clear_baseline(self):
        self.baseline = None
        self.clear.setEnabled(False)
        self.map.set_runs(self.result, None)
        self._describe_comparison()

    def _describe_comparison(self):
        r = self.result
        msg = (
            f"Full run  ·  Peak absolute lane error {r.max_cross_track_m:.1f} m  ·  "
            f"RMS lane error {r.rms_cross_track_m:.1f} m"
        )
        if self.baseline:
            b = self.baseline
            c = b.case
            msg += (
                f"\nBaseline  ·  {c.strategy} / {c.layout} / {c.wind} / {c.airspeed_mps:g} m/s / "
                f"{c.duration_s} s / {c.spacing_m:g} m spacing"
                f"\nChange from baseline  ·  Peak {r.max_cross_track_m - b.max_cross_track_m:+.1f} m  ·  "
                f"RMS {r.rms_cross_track_m - b.rms_cross_track_m:+.1f} m"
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
        data = {
            "type": "aerostudio.survey",
            "schema_version": 1,
            "case": asdict(self.result.case),
            "baseline": asdict(self.baseline.case) if self.baseline else None,
        }
        payload = (json.dumps(data, indent=2) + "\n").encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(payload) != len(payload)
            or not output.commit()
        ):
            self._file_message(f"Could not save scenario. {output.errorString()}")
            return
        self._file_message(f"Saved {Path(name).name}.")

    def open_scenario(self):
        name, _ = QFileDialog.getOpenFileName(
            self, "Open survey scenario", "", "Survey scenario (*.json)"
        )
        if not name:
            return
        try:
            with open(name, "rb") as file:
                payload = file.read(65537)
            if len(payload) > 65536:
                raise ValueError("Survey files must be 64 KiB or smaller.")
            data = json.loads(payload)
            if (
                not isinstance(data, dict)
                or data.get("type") != "aerostudio.survey"
                or type(data.get("schema_version")) is not int
                or data.get("schema_version") != 1
            ):
                raise ValueError(
                    "Choose a version 1 AeroSystems Studio survey scenario."
                )

            def read_run(settings):
                if not isinstance(settings, dict) or set(settings) != {
                    f.name for f in fields(SurveyCase)
                }:
                    raise ValueError("Incomplete or unknown survey parameters.")
                case = SurveyCase(**settings)
                result = run_survey(case)
                if any(
                    round(value, 3) != value
                    for value in (case.airspeed_mps, case.spacing_m)
                ):
                    raise ValueError(
                        "Use up to three decimals for airspeed and spacing."
                    )
                return result

            current = read_run(data.get("case"))
            baseline = (
                read_run(data["baseline"]) if data.get("baseline") is not None else None
            )
        except (OSError, ValueError, TypeError, RecursionError) as exc:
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
        self._file_message(f"Opened {Path(name).name}.")
