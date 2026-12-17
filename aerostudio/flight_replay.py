"""Trainer replay. Displayed flight states come from the completed JSBSim run."""

from bisect import bisect_right
from functools import lru_cache
from math import cos, floor, hypot, log10, radians, sin, sqrt

from PySide6.QtCore import QElapsedTimer, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from .flight import MODEL_NAME, TRAINERS
from .theme import bearing, signed, sized_font
from .viewport import DARK, GLASS, _Mesh, aircraft_faces


@lru_cache(maxsize=1)
def cub_faces():
    """Illustrative J-3 mesh with a tandem cabin, strut-braced wing and tailwheel."""
    mesh = _Mesh()
    yellow, trim = (255, 207, 63), (92, 63, 23)

    def ring(x, width, bottom, top):
        return [(x, -width, bottom), (x, width, bottom), (x, width, top), (x, -width, top)]

    stations = [
        ring(0.22, 0.21, -0.13, 0.26),
        ring(1.05, 0.34, -0.38, 0.36),
        ring(1.58, 0.36, -0.44, 0.36),
        ring(3.10, 0.33, -0.38, 0.40),
        ring(5.15, 0.12, -0.18, 0.19),
        ring(6.52, 0.035, -0.08, 0.11),
    ]
    for front, back in zip(stations, stations[1:]):
        mesh.bridge(front, back, yellow)
    mesh.face(stations[0], trim)
    cabin = [
        ring(1.25, 0.34, 0.35, 0.39),
        ring(1.82, 0.35, 0.35, 0.93),
        ring(2.84, 0.32, 0.40, 0.93),
        ring(3.22, 0.32, 0.40, 0.43),
    ]
    for front, back in zip(cabin, cabin[1:]):
        mesh.bridge(front, back, GLASS)
    for sign in (-1, 1):

        def wing_section(span, x, chord, z, thickness):
            return [
                (x, sign * span, z),
                (x + 0.24 * chord, sign * span, z + thickness),
                (x + chord, sign * span, z),
                (x + 0.38 * chord, sign * span, z - 0.035),
            ]

        wing = [
            wing_section(0, 1.64, 1.63, 0.94, 0.13),
            wing_section(4.97, 1.66, 1.59, 1.05, 0.12),
            wing_section(5.37, 1.96, 0.97, 1.06, 0.045),
        ]
        for root, tip in zip(wing, wing[1:]):
            mesh.bridge(root, tip, yellow)
        mesh.face(wing[-1], yellow)
        mesh.face(
            [
                (5.19, 0, 0.13),
                (5.45, sign * 1.41, 0.15),
                (6.14, sign * 1.46, 0.15),
                (6.45, 0, 0.13),
            ],
            yellow,
        )
        for x in (1.96, 2.85):
            mesh.tube((1.91, sign * 0.29, -0.36), (x, sign * 3.12, 0.98), 0.032, yellow)
        wheel = sign * 0.83
        mesh.tube((1.67, sign * 0.30, -0.33), (1.57, wheel, -0.90), 0.05, yellow)
        mesh.tube((2.26, sign * 0.29, -0.37), (1.57, wheel, -0.90), 0.039, trim)
        mesh.tube((1.57, wheel - 0.10, -0.91), (1.57, wheel + 0.10, -0.91), 0.28, DARK, 16)
        mesh.tube((0.65, sign * 0.28, 0.15), (0.73, sign * 0.48, 0.15), 0.10, DARK)
    mesh.face(
        [(5.14, 0, 0.11), (5.82, 0, 1.18), (6.24, 0, 1.17), (6.54, 0, 0.91), (6.54, 0, -0.10)],
        yellow,
    )
    mesh.tube((6.22, 0, -0.08), (6.56, 0, -0.32), 0.035, trim)
    mesh.tube((6.56, -0.05, -0.34), (6.56, 0.05, -0.34), 0.10, DARK)
    mesh.tube((0.14, -0.62, -0.46), (0.14, 0.62, 0.80), 0.045, trim)
    mesh.tube((0.07, 0, 0.17), (0.24, 0, 0.17), 0.12, trim)
    return mesh.faces


def local_track(samples):
    """Local east/north metres at start, using WGS84 radii of curvature."""
    origin = samples[0]
    lat = radians(origin.latitude_deg)
    eccentricity2 = 6.69437999014e-3
    curvature = 1 - eccentricity2 * sin(lat) ** 2
    east_radius = 6378137.0 / sqrt(curvature) * cos(lat)
    north_radius = 6378137.0 * (1 - eccentricity2) / curvature**1.5
    return [
        (
            radians((row.longitude_deg - origin.longitude_deg + 180) % 360 - 180) * east_radius,
            radians(row.latitude_deg - origin.latitude_deg) * north_radius,
        )
        for row in samples
    ]


def model_axes(heading, pitch, bank):
    """Mesh aft, starboard, up axes in east/north/up, with aerospace Euler angles."""
    h, p, b = map(radians, (heading, pitch, bank))
    sh, ch, sp, cp, sb, cb = sin(h), cos(h), sin(p), cos(p), sin(b), cos(b)
    return (
        (-cp * sh, -cp * ch, -sp),
        (cb * ch + sb * sp * sh, -cb * sh + sb * sp * ch, -sb * cp),
        (sb * ch - cb * sp * sh, -sb * sh - cb * sp * ch, cb * cp),
    )


def shortest_angle(start, end, fraction):
    return start + fraction * ((end - start + 180) % 360 - 180)


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


class _FlightView(QWidget):
    """Tracking camera with fixed true bearing and level horizon."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(330, 210)
        self.result = None
        self.track = []
        self.index = 0
        self.fraction = 0.0
        self.set_aircraft(MODEL_NAME)
        # A fixed camera looks northwest and slightly down, tracking the aircraft.
        sideways, ahead, depression = -0.67, sqrt(1 - 0.67**2), radians(7)
        self.forward = (sideways * cos(depression), ahead * cos(depression), -sin(depression))
        self.right = (ahead, -sideways, 0)
        self.up = (sideways * sin(depression), ahead * sin(depression), cos(depression))

    def set_result(self, result):
        self.result = result
        self.set_aircraft(result.case.aircraft)
        self.track = local_track(result.samples)
        self.index, self.fraction = 0, 0
        self.update()

    def set_aircraft(self, aircraft):
        self.aircraft = aircraft
        self.faces = aircraft_faces() if aircraft == MODEL_NAME else cub_faces()
        self.points = {point for face in self.faces for point in face.points}
        self.mesh_origin = (3.4, 0.3) if aircraft == MODEL_NAME else (2.5, 0.15)
        self.setAccessibleName(
            f"{TRAINERS[aircraft].name} external replay with north-up ground track"
        )

    def _project(self, east, north, up):
        relative = (east, north, up)
        depth = 19 + _dot(relative, self.forward)
        if depth <= 1:
            return None
        factor = self.focal / depth
        return QPointF(
            self.cx + factor * _dot(relative, self.right),
            self.cy - factor * _dot(relative, self.up),
        )

    def _ground(self, p, east, north, altitude):
        # Procedural level fields at 0 ft MSL. Distances are in actual metres.
        horizon = self.cy - self.focal * -self.forward[2] / self.up[2]
        sky = QLinearGradient(0, 0, 0, max(1, horizon))
        sky.setColorAt(0, QColor("#719eb9"))
        sky.setColorAt(1, QColor("#dce8e7"))
        p.fillRect(self.rect(), sky)
        ground = QLinearGradient(0, horizon, 0, self.height())
        ground.setColorAt(0, QColor("#ccd6bd"))
        ground.setColorAt(0.55, QColor("#8da588"))
        ground.setColorAt(1, QColor("#627c67"))
        p.fillRect(QRectF(0, horizon, self.width(), self.height() - horizon), ground)
        p.save()
        p.setClipRect(QRectF(0, max(0, horizon), self.width(), self.height()))
        tile = 650
        palette = ["#92a67f", "#93a781", "#a9b392", "#819b81", "#91a78c", "#b1b792"]
        grid = {}

        def corner(i, j):
            if (i, j) not in grid:
                grid[i, j] = self._project(i * tile - east, j * tile - north, -altitude)
            return grid[i, j]

        ix, iy = floor(east / tile), floor(north / tile)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        for i in range(ix - 12, ix + 6):
            for j in range(iy - 5, iy + 13):
                points = [corner(i, j), corner(i + 1, j), corner(i + 1, j + 1), corner(i, j + 1)]
                if any(point is None for point in points):
                    continue
                polygon = QPolygonF(points)
                if not polygon.boundingRect().intersects(QRectF(self.rect())):
                    continue
                blend = QColor(palette[(i * 3 + j * 5 + i * j) % len(palette)])
                blend.setAlphaF(max(0.05, 0.72 - hypot(i - ix, j - iy) * 0.053))
                p.setPen(QPen(QColor(160, 172, 148, 80), 0.6))
                p.setBrush(blend)
                p.drawPolygon(polygon)
        p.restore()

    def _aircraft(self, p, heading, pitch, bank):
        axes = model_axes(heading, pitch, bank)
        # Transform the camera axes into mesh coordinates once per rendered frame.
        right, up, forward = [
            tuple(_dot(axis, view) for axis in axes) for view in (self.right, self.up, self.forward)
        ]
        points = {}
        for vertex in self.points:
            point = (vertex[0] - self.mesh_origin[0], vertex[1], vertex[2] - self.mesh_origin[1])
            factor = self.focal / (19 + _dot(point, forward))
            points[vertex] = QPointF(
                self.cx + factor * _dot(point, right), self.cy - factor * _dot(point, up)
            )
        for face in sorted(self.faces, key=lambda f: _dot(f.center, forward), reverse=True):
            if face.normal is not None and _dot(face.normal, forward) > 0.27:
                continue
            p.setBrush(face.color)
            p.setPen(QPen(face.color, 0.55))
            p.drawPolygon(QPolygonF([points[pt] for pt in face.points]))

    def _map(self, p, east, north, heading):
        side = min(112, self.height() * 0.39)
        frame = QRectF(self.width() - side - 12, 12, side, side)
        p.setPen(QPen(QColor("#66808b"), 1))
        p.setBrush(QColor(14, 33, 42, 225))
        p.drawRoundedRect(frame, 5, 5)
        p.setFont(sized_font(self.font(), 8))
        p.setPen(QColor("#e2f2eb"))
        p.drawText(frame.adjusted(6, 3, -4, -1), Qt.AlignLeft | Qt.AlignTop, "N ↑  Track")
        ex, ny = zip(*self.track)
        west, east_max = min(ex), max(ex)
        south, north_max = min(ny), max(ny)
        extent = max(east_max - west, north_max - south, 100)
        middle_east, middle_north = (east_max + west) / 2, (north_max + south) / 2
        scale = (side - 38) / extent

        def map_point(x, y):
            return QPointF(
                frame.center().x() + (x - middle_east) * scale,
                frame.center().y() - (y - middle_north) * scale,
            )

        path = QPainterPath(map_point(*self.track[0]))
        for point in self.track[1:]:
            path.lineTo(map_point(*point))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor("#b7cfc9"), 1.4))
        p.drawPath(path)
        loc = map_point(east, north)
        p.save()
        p.translate(loc)
        p.rotate(heading)
        p.setBrush(QColor("#7affdf"))
        p.setPen(Qt.NoPen)
        p.drawPolygon(QPolygonF([QPointF(0, -6), QPointF(4, 4), QPointF(0, 2), QPointF(-4, 4)]))
        p.restore()
        decade = 10 ** floor(log10((side * 0.38) / scale))
        length = max(value * decade for value in (1, 2, 5) if value * decade * scale <= side * 0.38)
        start = QPointF(frame.left() + 7, frame.bottom() - 6)
        p.setPen(QPen(QColor("#dce9e7"), 2))
        p.drawLine(start, start + QPointF(length * scale, 0))
        p.drawText(
            QRectF(frame.left() + 5, frame.bottom() - 19, side - 10, 13),
            Qt.AlignRight,
            f"{length:g} m",
        )

    def paintEvent(self, event):
        p = QPainter(self)
        try:
            self.cx, self.cy = self.width() * 0.48, self.height() * 0.53
            self.focal = min(self.width() * 1.04, self.height() * 2.2)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if self.result is None:
                self._ground(p, 0, 0, 1250)
                self._aircraft(p, 0, 0, 0)
                p.setPen(QColor("#102c36"))
                name = TRAINERS[self.aircraft].name
                p.drawText(
                    QRectF(10, 8, self.width() - 20, 22),
                    Qt.AlignLeft,
                    f"{name} preview · Awaiting flight telemetry",
                )
                return
            i, f = self.index, self.fraction
            j = min(i + 1, len(self.result.samples) - 1)
            a, b = self.result.samples[i], self.result.samples[j]
            e1, n1 = self.track[i]
            e2, n2 = self.track[j]
            east, north = e1 + (e2 - e1) * f, n1 + (n2 - n1) * f
            heading = shortest_angle(a.heading_deg, b.heading_deg, f)
            self._ground(
                p, east, north, (a.altitude_ft + f * (b.altitude_ft - a.altitude_ft)) * 0.3048
            )
            self._aircraft(
                p,
                heading,
                shortest_angle(a.pitch_deg, b.pitch_deg, f),
                shortest_angle(a.bank_deg, b.bank_deg, f),
            )
            self._map(p, east, north, heading)
        finally:
            p.end()


class FlightReplay(QWidget):
    sampled = Signal(int)

    def __init__(self):
        super().__init__()
        self.times = []
        self.shown_sample = None
        self.origin_ms = 0
        self._ticking = False
        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setInterval(65)
        self.timer.timeout.connect(self._tick)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.view = _FlightView()
        layout.addWidget(self.view, 1)
        self.caption = QLabel()
        self.caption.setProperty("role", "muted")
        self.caption.setWordWrap(True)
        layout.addWidget(self.caption)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.play = QPushButton("Play")
        self.play.clicked.connect(self.toggle)
        controls.addWidget(self.play)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setAccessibleName("Flight replay time")
        self.slider.setSingleStep(1000)
        self.slider.sliderPressed.connect(self.pause)
        self.slider.valueChanged.connect(self._seek)
        controls.addWidget(self.slider, 1)
        self.time = QLabel("0 / 0 s")
        controls.addWidget(self.time)
        self.speed = QComboBox()
        for speed in (1, 2, 4):
            self.speed.addItem(f"{speed}×", speed)
        self.speed.setAccessibleName("Replay speed")
        self.speed.currentIndexChanged.connect(self._restart_clock)
        controls.addWidget(self.speed)
        self.play.setEnabled(False)
        self.slider.setEnabled(False)
        self.live = QLabel()
        self.live.setWordWrap(True)
        layout.addWidget(self.live)
        self.preview(MODEL_NAME)

    def _caption(self, aircraft):
        name = TRAINERS[aircraft].name
        self.caption.setText(
            f"{name}  ·  Illustrative exterior and terrain  ·  North-up track in metres"
        )

    def preview(self, aircraft):
        self.pause()
        self.times = []
        self.view.result = None
        self.view.set_aircraft(aircraft)
        self.view.update()
        self.slider.setRange(0, 0)
        self.slider.setEnabled(False)
        self.play.setEnabled(False)
        self.time.setText("0 / 0 s")
        self.live.clear()
        self._caption(aircraft)

    def set_result(self, result):
        self.pause()
        self.times = [s.time_s for s in result.samples]
        self.shown_sample = None
        self.view.set_result(result)
        self._caption(result.case.aircraft)
        self.slider.setRange(0, round(self.times[-1] * 1000))
        self.slider.setPageStep(
            max(1000, round(self.times[-1] * 1000 / 20))
        )  # a groove click moves 5 %
        self.slider.setValue(0)
        self.play.setEnabled(True)
        self.slider.setEnabled(True)
        self._seek(0)
        if self.isVisible():
            self.toggle()

    def _seek(self, value):
        if not self.times:
            return
        if self.timer.isActive() and not self._ticking:
            # A click or key press moved the timeline during playback: continue from there.
            self.origin_ms = value
            self.clock.start()
        t = value / 1000
        i = max(0, bisect_right(self.times, t + 1e-8) - 1)
        denom = self.times[i + 1] - self.times[i] if i + 1 < len(self.times) else 0
        f = max(0.0, min(1.0, (t - self.times[i]) / denom)) if denom else 0.0
        self.view.index, self.view.fraction = i, f
        self.view.update()
        s = self.view.result.samples[i]
        self.time.setText(f"{t:.1f} / {self.times[-1]:.0f} s")
        if self.shown_sample == i:
            return
        self.shown_sample = i
        self.live.setText(
            f"Sample {s.time_s:.0f} s   ·   {s.altitude_ft:,.0f} ft MSL   ·   "
            f"{s.airspeed_kcas:.1f} KCAS   ·   {signed(s.vertical_speed_fpm, 0)} ft/min   ·   "
            f"Heading {bearing(s.heading_deg, pad=True)}°T   ·   Pitch {signed(s.pitch_deg)}°   ·   "
            f"Bank {signed(s.bank_deg)}°"
        )
        self.sampled.emit(i)

    def pause(self):
        self.timer.stop()
        self.play.setText("Play")

    def _restart_clock(self, *_):
        self.origin_ms = self.slider.value()
        self.clock.start()

    def toggle(self):
        if self.timer.isActive():
            self.pause()
        elif self.times:
            if self.slider.value() >= self.slider.maximum():
                self.slider.setValue(0)
            self._restart_clock()
            self.timer.start()
            self.play.setText("Pause")

    def _tick(self):
        target = self.origin_ms + self.clock.elapsed() * self.speed.currentData()
        self._ticking = True
        try:
            self.slider.setValue(min(target, self.slider.maximum()))
        finally:
            self._ticking = False
        if target >= self.slider.maximum():
            self.pause()

    def hideEvent(self, event):
        self.pause()
        super().hideEvent(event)
