"""Orthographic aircraft view. Coordinates are metres aft of the nose, across, and up."""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QSizePolicy, QToolButton, QWidget

from .theme import plain_tooltip, sized_font


Vec3 = tuple[float, float, float]
SKIN = (201, 218, 227)
LIGHT_SKIN = (223, 233, 239)
GLASS = (57, 110, 140)
TRIM = (45, 122, 147)
METAL = (126, 151, 165)
DARK = (43, 58, 68)


@dataclass(frozen=True)
class Face:
    points: tuple[Vec3, ...]
    color: QColor
    center: Vec3
    normal: Vec3 | None


def _dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(v):
    length = math.sqrt(_dot(v, v)) or 1.0
    return tuple(value / length for value in v)


def _center(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points))


class _Mesh:
    def __init__(self):
        self.faces = []

    def face(self, points, base, inside=None):
        points = tuple(points)
        edge1 = tuple(b - a for a, b in zip(points[0], points[1]))
        edge2 = tuple(b - a for a, b in zip(points[0], points[2]))
        normal = _unit(_cross(edge1, edge2))
        center = _center(points)
        if inside is not None:
            outward = tuple(a - b for a, b in zip(center, inside))
            if _dot(normal, outward) < 0:
                normal = tuple(-value for value in normal)
        brightness = 0.82 + 0.20 * _dot(normal, (-0.36, -0.50, 0.79))
        color = QColor(*(min(255, round(value * brightness)) for value in base))
        self.faces.append(Face(points, color, center, normal if inside is not None else None))

    def bridge(self, a, b, color):
        inside = _center(a + b)
        for i in range(len(a)):
            j = (i + 1) % len(a)
            self.face((a[i], a[j], b[j], b[i]), color, inside)

    def tube(self, start, end, radius, color, facets=8):
        direction = tuple(b - a for a, b in zip(start, end))
        axis = _unit(direction)
        aux = (0, 0, 1) if abs(axis[2]) < 0.85 else (0, 1, 0)
        p = _unit(_cross(axis, aux))
        q = _cross(axis, p)
        length = math.sqrt(_dot(direction, direction))
        count = max(1, math.ceil(length / 0.50))
        rings = []
        for i in range(count + 1):
            center = tuple(a + delta * i / count for a, delta in zip(start, direction))
            rings.append(
                [
                    tuple(
                        c + radius * (u * math.cos(ang) + v * math.sin(ang))
                        for c, u, v in zip(center, p, q)
                    )
                    for ang in [2 * math.pi * i / facets for i in range(facets)]
                ]
            )
        for a, b in zip(rings, rings[1:]):
            self.bridge(a, b, color)
        self.face(rings[0], color, end)
        self.face(rings[-1], color, start)


@lru_cache(maxsize=1)
def _aircraft():
    """Original illustrative survey aircraft geometry. Rendering is independent of the model."""
    mesh = _Mesh()
    # x, half-width, lower skin, upper skin. Narrow superellipse rings form the cabin.
    stations = [
        (0.18, 0.18, -0.07, 0.28),
        (0.42, 0.47, -0.29, 0.45),
        (0.85, 0.58, -0.41, 0.47),
        (1.72, 0.64, -0.45, 0.49),
        (1.87, 0.65, -0.46, 0.51),
        (2.59, 0.70, -0.49, 1.01),
        (2.73, 0.71, -0.49, 1.04),
        (3.48, 0.71, -0.47, 1.05),
        (3.60, 0.70, -0.47, 1.03),
        (4.32, 0.64, -0.40, 0.90),
        (4.47, 0.61, -0.37, 0.82),
        (5.08, 0.50, -0.27, 0.61),
        (6.20, 0.34, -0.12, 0.47),
        (7.48, 0.21, 0.03, 0.38),
        (8.59, 0.12, 0.11, 0.33),
        (8.92, 0.025, 0.18, 0.28),
    ]
    rings = []
    facets = 24
    for x, w, low, high in stations:
        ring = []
        for i in range(facets):
            ang = 2 * math.pi * i / facets
            c, s = math.cos(ang), math.sin(ang)
            ring.append(
                (
                    x,
                    w * math.copysign(abs(c) ** 0.82, c),
                    (high + low) / 2 + (high - low) / 2 * math.copysign(abs(s) ** 0.82, s),
                )
            )
        rings.append(ring)
    for k, (a, b) in enumerate(zip(rings, rings[1:])):
        inside = _center(a + b)
        for i in range(facets):
            j = (i + 1) % facets
            h = math.sin((i + 0.5) * 2 * math.pi / facets)
            color = SKIN
            if (k == 4 and h > 0.18) or (k in (6, 8, 10) and 0.0 < h < 0.83):
                color = GLASS
            elif -0.48 < h < -0.18:
                color = TRIM
            elif h < -0.48:
                color = METAL
            elif h > 0.83:
                color = LIGHT_SKIN
            mesh.face((a[i], a[j], b[j], b[i]), color, inside)
    mesh.face(rings[0], METAL, _center(rings[1]))
    mesh.face(rings[-1], SKIN, _center(rings[-2]))

    def foil(sign, sections):
        # Each span station stores span, leading edge, chord, elevation and thickness.
        profile = [
            (0, 0),
            (0.07, 0.42),
            (0.27, 0.65),
            (0.58, 0.48),
            (0.78, 0.23),
            (1, 0),
            (0.75, -0.13),
            (0.26, -0.28),
            (0.05, -0.17),
        ]
        previous = None
        for i, (span, lead, chord, z, thickness) in enumerate(sections):
            ring = [(lead + t * chord, sign * span, z + h * thickness) for t, h in profile]
            if previous is not None:
                inside = _center(previous + ring)
                for j in range(len(profile)):
                    n = (j + 1) % len(profile)
                    color = TRIM if i == len(sections) - 1 else (SKIN if j >= 4 else LIGHT_SKIN)
                    mesh.face((previous[j], previous[n], ring[n], ring[j]), color, inside)
            previous = ring
        mesh.face(previous, TRIM)

    for sign in (-1, 1):
        foil(
            sign,
            [
                (0, 2.63, 1.89, 1.01, 0.31),
                (0.72, 2.63, 1.89, 1.02, 0.31),
                (2, 2.68, 1.79, 1.07, 0.29),
                (3.35, 2.83, 1.57, 1.13, 0.25),
                (4.45, 2.98, 1.36, 1.18, 0.20),
                (5.30, 3.12, 1.16, 1.22, 0.17),
                (5.53, 3.26, 0.91, 1.25, 0.12),
                (5.60, 3.39, 0.66, 1.26, 0.07),
            ],
        )
        foil(
            sign,
            [
                (0, 7.24, 1.46, 0.30, 0.14),
                (0.75, 7.42, 1.30, 0.34, 0.13),
                (1.57, 7.66, 1.04, 0.39, 0.11),
                (1.80, 7.78, 0.87, 0.40, 0.09),
            ],
        )
        mesh.tube((3.45, sign * 0.49, -0.30), (3.22, sign * 3.43, 1.11), 0.043, METAL)
        mesh.tube((3.52, sign * 0.44, -0.31), (3.81, sign * 1.17, -1.19), 0.067, METAL)
        wheel_y = sign * 1.17
        mesh.tube((3.81, wheel_y - 0.10, -1.20), (3.81, wheel_y + 0.10, -1.20), 0.29, DARK, 16)
        mesh.tube((3.81, wheel_y - 0.115, -1.20), (3.81, wheel_y + 0.115, -1.20), 0.12, METAL, 12)
    # Vertical tail and rudder, with a swept leading edge and painted tip.
    fins = [
        (6.85, 8.86, 0.24, 0.12),
        (7.56, 8.88, 0.70, 0.095),
        (8.11, 8.91, 1.72, 0.055),
        (8.21, 8.92, 1.89, 0.04),
    ]
    previous = None
    for i, (front, back, z, width) in enumerate(fins):
        ring = [
            (front, 0, z),
            (front + (back - front) * 0.3, width, z),
            (back, 0.012, z),
            (back, -0.012, z),
            (front + (back - front) * 0.3, -width, z),
        ]
        if previous is not None:
            mesh.bridge(previous, ring, TRIM if i == len(fins) - 1 else SKIN)
        previous = ring
    mesh.face(previous, TRIM)
    mesh.tube((1.45, 0, -0.32), (1.32, 0, -1.23), 0.064, METAL)
    mesh.tube((1.32, -0.085, -1.25), (1.32, 0.085, -1.25), 0.24, DARK, 16)
    mesh.tube((1.32, -0.093, -1.25), (1.32, 0.093, -1.25), 0.095, METAL, 12)
    # Two propeller blades and a small spinner.
    for sign in (-1, 1):

        def blade(rad, width):
            angle = 0.64
            return (
                0.15,
                sign * (rad * math.sin(angle) + width * math.cos(angle)),
                0.105 + sign * (rad * math.cos(angle) - width * math.sin(angle)),
            )

        mesh.face(
            [
                blade(0.08, -0.04),
                blade(0.80, -0.087),
                blade(1.02, -0.04),
                blade(1.04, 0.065),
                blade(0.49, 0.10),
                blade(0.08, 0.04),
            ],
            DARK,
        )
    mesh.tube((0.04, 0, 0.105), (0.24, 0, 0.105), 0.145, METAL, 12)
    return mesh.faces


def aircraft_faces():
    """Illustrative high-wing mesh in metres (+x aft, +y starboard, +z up)."""
    return _aircraft()


class AircraftViewport(QWidget):
    """Select a marker by clicking it. Drag to orbit, wheel to zoom, middle-drag to pan."""

    selected = Signal(str)
    _PRESETS = {"iso": (-36, 27), "top": (0, 90), "side": (0, 0), "front": (-90, 0)}

    def __init__(self, parent=None, *, preview=False):
        super().__init__(parent)
        self._preview = preview
        if preview:
            self.setFixedSize(126, 78)
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        else:
            self.setMinimumSize(250, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus if preview else Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setAccessibleName(
            "Generic survey airframe" if preview else "Aircraft installation viewport"
        )
        self._faces = _aircraft()
        self._markers = []
        self._selected = None
        self._hits = []
        self._press = None
        self._last = None
        self._dragged = False
        self._buttons = {}
        self._controls = QWidget(self)
        self._controls.setHidden(preview)
        layout = QHBoxLayout(self._controls)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        self._controls.setStyleSheet("""
            QToolButton {background: #172534; color: #b4c6d2; border: 1px solid #33495b;
                         border-radius: 4px; padding: 3px 8px; font-size: 11px;}
            QToolButton:hover {background: #284354; color: white;}
            QToolButton:checked {background: #24495a; color: #baf1ee; border-color: #427477;}
            QToolButton:focus {border-color: #98e8e1;}
        """)
        for preset, title in (("iso", "3D"), ("top", "Top"), ("side", "Side")):
            button = QToolButton(self._controls)
            button.setText(title)
            button.setToolTip(f"Fit {preset if preset != 'iso' else 'isometric'} view")
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, name=preset: self.set_view(name))
            layout.addWidget(button)
            self._buttons[preset] = button
        self._controls.adjustSize()
        self.set_view("iso")

    def set_components(self, components):
        markers = []
        for component in components:
            pos = tuple(float(component[key]) for key in ("x_m", "y_m", "z_m"))
            if all(math.isfinite(value) for value in pos):
                markers.append((str(component["id"]), str(component["name"]), pos))
        self._markers = markers
        if self._selected not in {marker[0] for marker in markers}:
            self._selected = None
        self.update()

    def set_selected(self, component_id):
        self._selected = str(component_id) if component_id is not None else None
        self.update()

    def reset_view(self):
        self.set_view("iso")

    def set_view(self, name):
        self._az, self._el = self._PRESETS[name]
        self._zoom = 1.0
        self._pan = QPointF()
        self._fit_width, self._fit_height = {
            "iso": (10.4, 6.4),
            "top": (10.3, 12.5),
            "side": (10.5, 4.7),
            "front": (12.6, 4.7),
        }[name]
        for key, button in self._buttons.items():
            button.setChecked(name == key)
        self.update()

    def resizeEvent(self, event):
        self._controls.move(max(0, self.width() - self._controls.width() - 12), 12)
        super().resizeEvent(event)

    def _camera(self):
        az, el = math.radians(self._az), math.radians(self._el)
        sa, ca, se, ce = math.sin(az), math.cos(az), math.sin(el), math.cos(el)
        self._right = (ca, sa, 0)
        self._up = (-sa * se, ca * se, ce)
        self._eye = (sa * ce, -ca * ce, se)
        margin_x, margin_y = (8, 8) if self._preview else (24, 76)
        self._scale = (
            min(
                (self.width() - margin_x) / self._fit_width,
                (self.height() - margin_y) / self._fit_height,
            )
            * self._zoom
        )
        self._cx = self.width() / 2 + self._pan.x()
        self._cy = self.height() / 2 + 5 + self._pan.y()

    def _project(self, point):
        x, y, z = point
        x -= 4.15
        z -= 0.15
        right, up, scale = self._right, self._up, self._scale
        return QPointF(
            self._cx + scale * (x * right[0] + y * right[1]),
            self._cy - scale * (x * up[0] + y * up[1] + z * up[2]),
        )

    def _grid(self, p):
        z = -1.50
        # Ground plane fades naturally as the view approaches an elevation drawing.
        fade = abs(self._eye[2])
        if fade < 0.07:
            p.setPen(QPen(QColor("#263848"), 1))
            a = self._project((4, 0, z))
            p.drawLine(QPointF(0, a.y()), QPointF(self.width(), a.y()))
            return
        for i in range(-18, 19):
            alpha = int((52 if i % 5 == 0 else 28) * min(1.0, fade * 2))
            p.setPen(QPen(QColor(119, 158, 178, alpha), 0.7))
            p.drawLine(self._project((4 + i, -18, z)), self._project((4 + i, 18, z)))
            p.drawLine(self._project((-14, i, z)), self._project((22, i, z)))

    def _draw_markers(self, p):
        self._hits = []
        selected_marker = None
        # Spread coincident projected positions into separately selectable dots.
        for component_id, name, pos in self._markers:
            anchor = self._project(pos)
            location = anchor
            for attempt in range(1, 100):
                if all((location - old).manhattanLength() > 19 for old, _ in self._hits):
                    break
                ring = 1 + (attempt - 1) // 8
                angle = math.radians((attempt - 1) * 45 - 90)
                location = anchor + QPointF(
                    16 * ring * math.cos(angle), 16 * ring * math.sin(angle)
                )
            is_selected = component_id == self._selected
            self._hits.append((location, component_id))
            if location != anchor:
                p.setPen(QPen(QColor("#83b8be"), 1))
                p.drawLine(anchor, location)
            p.setPen(QPen(QColor("#183342"), 2))
            p.setBrush(QColor("#99f3de") if is_selected else QColor("#71c9c3"))
            p.drawEllipse(location, 5.3, 5.3)
            if is_selected:
                selected_marker = location, name
        if selected_marker:
            location, name = selected_marker
            p.setPen(QPen(QColor("#91e9d8"), 1.5))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(location, 9.0, 9.0)
            p.setFont(sized_font(self.font(), 9))
            fm = p.fontMetrics()
            name = fm.elidedText(name, Qt.TextElideMode.ElideRight, min(210, self.width() - 58))
            width = fm.horizontalAdvance(name) + 18
            left = max(6, min(self.width() - width - 6, location.x() + 22))
            top = max(43, min(self.height() - 53, location.y() - 34))
            rect = QRectF(left, top, width, 23)
            p.drawLine(location + QPointF(4, -4), rect.center())
            p.setBrush(QColor("#15313c"))
            p.setPen(QPen(QColor("#4e8d8d"), 1))
            p.drawRoundedRect(rect, 4, 4)
            p.setPen(QColor("#ddfff4"))
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, name)

    def _hud(self, p):
        p.setFont(sized_font(self.font(), 8))
        anchor = QPointF(39, self.height() - 35)
        for vector, label, color in [
            ((1, 0, 0), "X", "#d0a397"),
            ((0, 1, 0), "Y", "#9eb799"),
            ((0, 0, 1), "Z", "#8fb9d8"),
        ]:
            dx, dy = _dot(vector, self._right), -_dot(vector, self._up)
            if math.hypot(dx, dy) < 0.20:
                continue
            p.setPen(QPen(QColor(color), 1.6))
            p.drawLine(anchor, anchor + QPointF(19 * dx, 19 * dy))
            p.drawText(anchor + QPointF(26 * dx - 4, 26 * dy + 4), label)
        target_m = 58 / max(1, self._scale)
        decade = 10 ** math.floor(math.log10(target_m))
        scale_m = max(step * decade for step in (1, 2, 5) if step * decade <= target_m)
        length = scale_m * self._scale
        end, y = self.width() - 16, self.height() - 17
        start = end - length
        p.setPen(QPen(QColor("#91aab9"), 1))
        p.drawLine(QPointF(start, y), QPointF(end, y))
        for x in (start, end):
            p.drawLine(QPointF(x, y - 4), QPointF(x, y + 1))
        p.drawText(
            QRectF(start - 20, y - 22, length + 40, 16),
            Qt.AlignmentFlag.AlignCenter,
            f"{scale_m:g} m",
        )

    def paintEvent(self, event):
        self._camera()
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            gradient = QLinearGradient(0, 0, 0, self.height())
            gradient.setColorAt(0, QColor("#172433"))
            gradient.setColorAt(1, QColor("#0e1925"))
            p.fillRect(self.rect(), gradient)
            self._grid(p)
            projected = {}
            for f in sorted(self._faces, key=lambda face: _dot(face.center, self._eye)):
                if f.normal is not None and _dot(f.normal, self._eye) < 0:
                    continue
                for point in f.points:
                    if point not in projected:
                        projected[point] = self._project(point)
                p.setBrush(f.color)
                # Matching outlines seal subpixel gaps between adjacent polygons.
                p.setPen(QPen(f.color, 0.55))
                p.drawPolygon(QPolygonF([projected[pt] for pt in f.points]))
            if not self._preview:
                self._draw_markers(p)
                self._hud(p)
        finally:
            p.end()

    def _hit(self, point):
        if self._hits:
            location, component_id = min(
                self._hits, key=lambda hit: (hit[0] - point).manhattanLength()
            )
            if math.hypot(location.x() - point.x(), location.y() - point.y()) <= 11:
                return component_id
        return None

    def mousePressEvent(self, event):
        if event.button() in (Qt.MouseButton.LeftButton, Qt.MouseButton.MiddleButton):
            self._press = self._last = event.position()
            self._dragged = False
            self.setFocus()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._press is None:
            marker = self._hit(pos)
            self.setCursor(
                Qt.CursorShape.PointingHandCursor if marker else Qt.CursorShape.OpenHandCursor
            )
            self.setToolTip(
                next(
                    (plain_tooltip(name) for cid, name, _ in self._markers if cid == marker),
                    "Drag to orbit · Middle-drag to pan · Scroll to zoom · Double-click to fit",
                )
            )
            return
        if not self._dragged and (pos - self._press).manhattanLength() < 4:
            return
        delta = pos - self._last
        self._last, self._dragged = pos, True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        if event.buttons() & Qt.MouseButton.MiddleButton:
            self._pan += delta
        else:
            self._az = (self._az - delta.x() * 0.47) % 360
            self._el = max(-89, min(89, self._el + delta.y() * 0.42))
            for button in self._buttons.values():
                button.setChecked(False)
        self.update()

    def mouseReleaseEvent(self, event):
        if (
            self._press is not None
            and not self._dragged
            and event.button() == Qt.MouseButton.LeftButton
        ):
            marker = self._hit(event.position())
            if marker is not None:
                self.set_selected(marker)
                self.selected.emit(marker)
        self._press = self._last = None
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.reset_view()
            event.accept()

    def wheelEvent(self, event):
        steps = event.angleDelta().y() / 120 or event.pixelDelta().y() / 90
        self._zoom = max(0.35, min(5.0, self._zoom * 1.15 ** max(-12, min(12, steps))))
        self.update()
        event.accept()

    def keyPressEvent(self, event):
        presets = {
            Qt.Key.Key_1: "iso",
            Qt.Key.Key_2: "top",
            Qt.Key.Key_3: "side",
            Qt.Key.Key_4: "front",
            Qt.Key.Key_Home: "iso",
        }
        if event.key() in presets:
            self.set_view(presets[event.key()])
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal, Qt.Key.Key_Minus):
            self._zoom = max(
                0.35, min(5.0, self._zoom * (1 / 1.15 if event.key() == Qt.Key.Key_Minus else 1.15))
            )
            self.update()
        else:
            super().keyPressEvent(event)
