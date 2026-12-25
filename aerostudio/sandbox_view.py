"""What the person at the controls of the Sandbox sees: the aircraft above the land, from behind, from the side or from
its own cockpit, with a strip of six instruments.

It paints with QPainter alone, like viewport.py, because the Windows package has no fallback for OpenGL. The land is
worked out point by point with NumPy at a lower resolution than the screen, and everything with an edge is drawn over
it at the full one. The world's axes are north, east and up in metres; those of the aircraft are aft, right and up, as
in sandbox_shapes.py.
"""

import math
from functools import lru_cache

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
)
from PySide6.QtWidgets import QSizePolicy, QWidget

from .sandbox_units import UNITS
from .theme import sized_font

EARTH = 6_371_000.0  # its radius in metres
CAMERAS = ("chase", "side", "cockpit")


# The land ---------------------------------------------------------------------------------------


def _noise(rng, size, cells):
    """Seamless noise between -1 and 1: random values at a few places, blended in between."""
    grid = rng.uniform(-1, 1, (cells, cells))
    at = np.arange(size) * cells / size
    low = at.astype(int)
    part = at - low
    part = part * part * (3 - 2 * part)
    after = (low + 1) % cells
    rows = grid[low] * (1 - part)[:, None] + grid[after] * part[:, None]
    return rows[:, low] * (1 - part) + rows[:, after] * part


def _fields(rng, size=1024, block=128):
    """Farmland in blocks of a kilometre, each with a road round it and a few fields in it."""
    land = np.zeros((size, size))
    for top in range(0, size, block):
        for left in range(0, size, block):
            plots = [(top, left, block, block)]
            for _ in range(rng.integers(1, 7)):
                y, x, tall, wide = plots.pop(0)
                share = rng.choice((0.25, 0.5, 0.5, 0.75))
                if tall > wide or (tall == wide and rng.random() < 0.5):
                    cut = int(tall * share)
                    plots += [(y, x, cut, wide), (y + cut, x, tall - cut, wide)]
                else:
                    cut = int(wide * share)
                    plots += [(y, x, tall, cut), (y, x + cut, tall, wide - cut)]
            for y, x, tall, wide in plots:
                field = land[y : y + tall, x : x + wide]
                field += rng.normal(0, 30) - (45 if rng.random() < 0.12 else 0)
                # Rows of a crop, along the field.
                rows = rng.normal(0, 5, (tall, 1) if wide > tall else (1, wide))
                field += rows
                field[0] -= 14
                field[:, 0] -= 14
    land[::block] = land[:, ::block] = 46
    return land


def _coarser(tile):
    """A square tile, and the same tile at half the detail, again and again, on top of one another."""
    size = len(tile)
    layers = np.zeros((size.bit_length(), size, size), np.int8)
    for layer in layers:
        layer[: len(tile), : len(tile)] = np.clip(np.round(tile), -127, 127)
        if len(tile) > 1:
            half = len(tile) // 2
            tile = tile.reshape(half, 2, half, 2).mean(axis=(1, 3))
    return layers


@lru_cache(maxsize=1)
def _tiles():
    """The land in three layers: a speckle for close by, the fields, and broad regions for far away."""
    rng = np.random.default_rng(1903)
    speckle = sum(_noise(rng, 256, cells) / k for k, cells in ((2, 16), (1.4, 48), (1.6, 128)))
    regions = sum(_noise(rng, 512, cells) / k for k, cells in ((1, 6), (1.6, 17), (2.6, 43)))
    return _coarser(20 * speckle), _coarser(_fields(rng)), _coarser(34 * regions)


RAMP = (
    (0, "#41615f"),
    (60, "#5a7d6c"),
    (105, "#7c9b7e"),
    (140, "#9db18a"),
    (175, "#bfbb95"),
    (215, "#d3cbab"),
    (255, "#e6e1cf"),
)


@lru_cache(maxsize=1)
def _colours():
    """The colour of the land for a tone from 0 to 255."""
    places = [place for place, _ in RAMP]
    parts = [
        np.interp(np.arange(256), places, [getattr(QColor(c), part)() for _, c in RAMP])
        for part in ("red", "green", "blue")
    ]
    red, green, blue = (part.astype(np.uint32) for part in parts)
    return 0xFF000000 | red << 16 | green << 8 | blue


class _Land:
    """The picture of the ground for one size of the view."""

    POINTS = 150_000

    def __init__(self, camera, width, height):
        self.step = max(1.0, math.sqrt(width * height / self.POINTS))
        self.wide, self.tall = math.ceil(width / self.step), math.ceil(height / self.step)
        self.focal = camera.focal / self.step
        x = np.arange(self.wide) + 0.5 - camera.x / self.step
        y = camera.y / self.step - np.arange(self.tall) - 0.5
        self.x, self.y = x.astype(np.float32), y.astype(np.float32)[:, None]
        self.size = np.sqrt(self.x**2 + self.y**2 + np.float32(self.focal**2))
        self.pixels = np.zeros((self.tall, self.wide), np.uint32)
        self.image = QImage(
            self.pixels.data, self.wide, self.tall, 4 * self.wide, QImage.Format.Format_RGB32
        )

    def rows(self, camera):
        """The first and the last row with ground in it."""
        some = slice(None, None, max(1, self.wide // 12))
        x = np.append(self.x[some], self.x[-1])
        rise = camera.ahead[2] * self.focal + camera.up[2] * self.y + camera.right[2] * x
        found = np.flatnonzero((rise < 0).any(axis=1))
        return (max(0, int(found[0]) - 2), int(found[-1]) + 1) if len(found) else (0, 0)

    def draw(self, painter, camera, water=False):
        first, last = self.rows(camera)
        if last <= first:
            return
        x, y, size = self.x, self.y[first:last], self.size[first:last]

        def along(axis):
            line = np.float32(camera.ahead[axis] * self.focal) + np.float32(camera.up[axis]) * y
            return line + np.float32(camera.right[axis]) * x

        # How far away the ground is at every point, on a round Earth. Above the horizon any
        # distance will do, because the sky is painted over it.
        height = max(camera.place[2], 0.05)
        reach, gone = EARTH + height, height * (2 * EARTH + height)
        down = along(2) / -size
        np.maximum(down, np.float32(0.7 * math.sqrt(gone) / reach), out=down)
        steep = down * np.float32(reach)
        away = np.float32(gone) / (
            steep + np.sqrt(np.maximum(steep * steep - np.float32(gone), np.float32(0)))
        )
        # How much land one point covers, between its width and its much greater length, as a power
        # of two. That is the exponent of a number with a floating point.
        root = np.sqrt(down)
        cover = away / (np.float32(self.focal) * root * np.sqrt(root))
        cover = (cover.view(np.int32) >> 23) - 127

        # Where that is on the land, counted in steps that are a power of two of a metre. Whole
        # numbers wrap round, so the land stays put however far the flight has gone.
        octave = math.log(max(height, 0.4) / 60, 4)
        low = math.floor(octave)
        finest = min(2 * low - 1, 3) - 4
        away /= size
        # Keep the actual, unwrapped world position for the one runway; the repeating
        # terrain tiles below deliberately use wrapped integer coordinates.
        world = (
            [along(axis).astype(np.float64) * away + camera.place[axis] for axis in (0, 1)]
            if not water
            else None
        )
        away *= np.float32(2.0**-finest)
        place = []
        for axis in (0, 1):
            steps = (along(axis) * away).astype(np.int32)
            steps += math.floor(camera.place[axis] * 2.0**-finest) % 2**30
            place.append(steps)

        def layer(tile, grain):
            """One layer of the land, at every point from the copy with the right detail."""
            size = tile.shape[1]
            level = np.clip(cover - grain, 0, len(tile) - 1)
            index = level * size
            for steps in place:
                line = steps >> (grain - finest)
                line &= size - 1
                line >>= level
                if steps is place[1]:
                    index *= size
                index += line
            return tile.ravel().take(index)

        speckle, fields, regions = _tiles()
        tone = np.float32(128) + layer(regions, 8)
        if not water:
            tone += layer(fields, 3)
        if height < 4000:  # above that it is too fine to see
            weight = min(1.0, (4000 - height) / 3000)
            for k, share in ((low, low + 1 - octave), (low + 1, octave - low)):
                tone += np.float32(share * weight) * layer(speckle, 2 * k - 1)
        pixels = self.pixels[first:last]
        if water:
            # Water uses the same fixed world texture, with quieter blue-green variation.
            shade = np.clip(tone, 0, 255).astype(np.uint32)
            pixels[:] = (
                0xFF000000 | (35 + shade // 7) << 16 | (72 + shade // 5) << 8 | (93 + shade // 4)
            )
        else:
            _colours().take(tone.astype(np.int32), out=pixels, mode="clip")
            # A visual runway, fixed to the flight's north/east origin and heading north.
            north, east = world
            runway = (north >= 400) & (north <= 3400) & (np.abs(east) <= 35)
            pixels[runway] = 0xFF505456
            # Only calculate the repeating dashes on runway pixels.
            n, e = north[runway], np.abs(east[runway])
            markings = (
                ((e < 1.5) & (n % 120 < 55))
                | ((e > 31) & (e < 33))
                | (((n >= 415) & (n <= 425) | (n >= 3375) & (n <= 3385)) & (e < 27))
            )
            runway_pixels = pixels[runway]
            runway_pixels[markings] = 0xFFE2E3D8
            pixels[runway] = runway_pixels
        painter.drawImage(
            QRectF(0, first * self.step, self.wide * self.step, (last - first) * self.step),
            self.image,
            QRectF(0, first, self.wide, last - first),
        )


# The camera -------------------------------------------------------------------------------------


def _axes(heading, pitch, bank=0.0):
    """Unit vectors ahead, to the right and up for an attitude in degrees, as north, east and up."""
    heading, pitch, bank = (math.radians(angle) for angle in (heading, pitch, bank))
    sh, ch, sp, cp = math.sin(heading), math.cos(heading), math.sin(pitch), math.cos(pitch)
    sb, cb = math.sin(bank), math.cos(bank)
    ahead = np.array([ch * cp, sh * cp, sp])
    right = np.array([sb * sp * ch - cb * sh, sb * sp * sh + cb * ch, -sb * cp])
    up = np.array([-cb * sp * ch - sb * sh, -cb * sp * sh + sb * ch, cb * cp])
    return ahead, right, up


class _Camera:
    def __init__(self, place, axes, focal, x, y):
        self.place, (self.ahead, self.right, self.up) = place, axes
        self.focal, self.x, self.y = focal, x, y  # in pixels; x and y are the middle of the view
        height = max(place[2], 0.0)
        self.dip = math.acos(EARTH / (EARTH + height))  # the horizon is this much below level
        self.pitch = math.asin(max(-1.0, min(1.0, self.ahead[2])))
        # Where up is on the screen.
        across, along = self.right[2], self.up[2]
        size = math.hypot(across, along) or 1.0
        self.skyward = (across / size, -along / size) if size > 1e-6 else (0.0, -1.0)

    def cast(self, points):
        """Where points of the world are on the screen, and how far ahead they are."""
        away = points - self.place
        depth = away @ self.ahead
        with np.errstate(divide="ignore", invalid="ignore"):
            scale = self.focal / depth
            return self.x + scale * (away @ self.right), self.y - scale * (away @ self.up), depth

    def level(self, angle):
        """How far up from the middle a height in the sky is, in pixels, for an angle in radians."""
        return self.focal * math.tan(max(-1.45, min(1.45, angle - self.pitch)))

    def point(self, rise):
        """The point that far up from the middle of the screen."""
        return QPointF(self.x + rise * self.skyward[0], self.y + rise * self.skyward[1])

    def gradient(self, stops):
        """A gradient from colours at angles above level, in radians and in rising order."""
        places = [self.level(angle) for angle, _ in stops]
        low, high = places[0], places[-1]
        gradient = QLinearGradient(self.point(low), self.point(high))
        for place, (_, colour) in zip(places, stops):
            gradient.setColorAt((place - low) / ((high - low) or 1.0), colour)
        return gradient

    def horizon(self):
        """The edge of the land as points on the screen, or None where it is out of sight."""
        if abs(self.pitch + self.dip) > 1.0:
            return None
        middle = math.atan2(self.ahead[1], self.ahead[0])
        turns = middle + np.radians(np.linspace(-75, 75, 31))
        level = math.cos(self.dip)
        ways = np.stack(
            [level * np.cos(turns), level * np.sin(turns), np.full(31, -math.sin(self.dip))], axis=1
        )
        depth = ways @ self.ahead
        x = self.x + self.focal * (ways @ self.right) / depth
        y = self.y - self.focal * (ways @ self.up) / depth
        return [QPointF(*at) for at in zip(x.tolist(), y.tolist())]


def _mix(a, b, share):
    """A colour between two."""
    a, b = QColor(a).getRgbF()[:3], QColor(b).getRgbF()[:3]
    return QColor.fromRgbF(*(x + share * (y - x) for x, y in zip(a, b)))


def _clear(colour, share):
    """The same colour, letting through what is behind it."""
    colour = QColor(colour)
    colour.setAlphaF(max(0.0, min(1.0, share)))
    return colour


# Degrees above the edge of the sky, with the colours there at the ground and above most of the air.
SKY = (
    (0, "#dfe8ea", "#b4cfde"),
    (4, "#cbdce3", "#7da7c3"),
    (12, "#a8c7d7", "#3f6f95"),
    (30, "#7aaac6", "#1e4466"),
    (60, "#5a93b4", "#122f4b"),
    (90, "#4b86a9", "#0d2439"),
)
HAZE_BELOW = (0.0, 0.15, 0.4, 0.9, 1.8, 3.5, 7.0, 14.0, 30.0, 80.0)  # degrees below the horizon
LIGHT = np.array([-0.42, -0.36, 0.83])  # towards the sun
TRAIL = "#e8894a"
INK, MUTED, PANEL = "#f4fafb", "#a9c2cd", "#0d1b26"
COMPASS = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
CIRCLE = np.linspace(0, 2 * math.pi, 28, endpoint=False)
BLUR = np.radians([-24, -16, -8, 0])  # how far a blade smears behind itself


@lru_cache(maxsize=2048)
def _paint_of(colour):
    """The brush and the pen for a piece. The pen closes the hairline to the piece next to it."""
    colour = QColor.fromRgb(colour)
    return QBrush(colour), QPen(colour, 0.55)


class SandboxView(QWidget):
    """Shows one flight. Drag to look round the aircraft, double-click to look from behind again."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setAccessibleName("Flight view")
        self._state = self._land = self._press = None
        self._pose = (0.0, 0.0, 400.0, 0.0, 2.0, 0.0)  # north, east, height, heading, pitch, bank
        self._trail = np.empty((0, 3))
        self._time = 0.0
        self.set_shape(None)
        self._units, self._message = "metric", ""
        self.set_camera("chase")

    def sizeHint(self):
        return self.minimumSize() * 2

    # What the page tells it ......................................................................

    def set_shape(self, shape):
        self._shape, self._behind, self._fast = shape, None, False
        if shape is not None and shape.key == "weather-balloon":
            self.setAccessibleDescription(
                "The balloon in flight, with its height, climb, ground speed and north and east "
                "displacements from the start. In the view from behind, drag to look around "
                "and double-click to go back. After a click in the view, the mouse wheel zooms."
            )
        else:
            self.setAccessibleDescription(
                "The aircraft in flight above the land, with its speed, height, climb, heading, angle "
                "of attack and load factor, and its Mach number once it has been faster than half the "
                "speed of sound. In the view from behind, drag to look round the aircraft "
                "and double-click to go back. After a click in the view, the mouse wheel zooms."
            )
        self.update()

    def show_state(self, state, trail=()):
        """Show one moment of a flight and the way that led to it, as (north, east, altitude)."""
        # A flight that goes wrong can end in values that are not numbers. The last good ones stay.
        now = (
            state.north_m,
            state.east_m,
            state.height_m,
            state.heading_deg,
            state.pitch_deg,
            state.bank_deg,
        )
        self._pose = tuple(
            float(new) if math.isfinite(new) else old for new, old in zip(now, self._pose)
        )
        time = state.time_s if math.isfinite(state.time_s) else self._time
        self._follow(time - self._time)
        # Once there, the Mach number stays until another flight, so that the strip does not jump.
        self._fast = (self._fast and time >= self._time) or 0.5 < state.mach < math.inf
        self._state, self._time = state, time
        ground = state.altitude_m - state.height_m
        self._trail = _thin(trail) - (0, 0, ground if math.isfinite(ground) else 0.0)
        self.update()

    def _follow(self, seconds):
        """Let the camera swing round behind the aircraft, slowly enough to be pleasant."""
        heading, pitch = self._pose[3], self._pose[4]
        if self._behind is None or not 0 <= seconds < 2:
            self._behind = heading  # another flight
            return
        off = (heading - self._behind + 180) % 360 - 180
        # With the nose straight up, the least change of attitude turns the heading right round.
        steady = math.cos(math.radians(pitch)) ** 2
        self._behind += off * steady * (1 - math.exp(-seconds / 0.55))

    def set_camera(self, name):
        if name not in CAMERAS:
            raise ValueError(f"There is no camera called {name}")
        self._name = name
        self.setCursor(
            Qt.CursorShape.OpenHandCursor if name == "chase" else Qt.CursorShape.ArrowCursor
        )
        self._look_back()

    def _look_back(self):
        self._turn, self._rise, self._zoom = 0.0, 0.0, 1.0
        self.update()

    def set_units(self, units):
        if units not in UNITS:
            raise ValueError(f"There are no units called {units}")
        self._units = units
        self.update()

    def set_message(self, text):
        self._message = text
        self.update()

    # The mouse ...................................................................................

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self._name == "chase":
            self._press = event.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, event):
        if self._press is not None:
            moved, self._press = event.position() - self._press, event.position()
            self._turn = (self._turn + 0.4 * moved.x()) % 360
            self._rise = max(-60.0, min(75.0, self._rise + 0.3 * moved.y()))
            self.update()

    def mouseReleaseEvent(self, event):
        if self._press is not None:
            self._press = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)

    def mouseDoubleClickEvent(self, event):
        self._look_back()

    def wheelEvent(self, event):
        if not self.hasFocus() or self._name == "cockpit":
            event.ignore()  # the page scrolls
            return
        steps = max(-5, min(5, event.angleDelta().y() / 120))
        self._zoom = max(0.3, min(3.0, self._zoom * 1.12**steps))
        event.accept()
        self.update()

    # Painting ....................................................................................

    def _look(self):
        """The camera, where the aircraft is, and its axes: aft, right and up as north, east and up."""
        width, height, shape = self.width(), self.height(), self._shape
        focal = 1.3 * min(height, 0.65 * width)
        *body, heading, pitch, bank = self._pose
        body = np.array(body)
        ahead, right, up = axes = _axes(heading, pitch, bank)
        frame = np.array([-ahead, right, up])
        if self._name == "cockpit":
            place = body + np.array(shape.eye if shape else (0, 0, 0)) @ frame
            place[2] = max(place[2], 0.3)
            return _Camera(place, axes, focal, width / 2, 0.46 * height), body, frame
        radius, centre = (shape.radius_m, shape.centre) if shape else (6.0, (0, 0, 0))
        target = body + np.array(centre) @ frame
        behind = heading if self._behind is None else self._behind
        if self._name == "side":
            way, fall, far = behind - 90, 5.0, 4.2
        else:
            way, fall, far = behind + self._turn, 13.0 + self._rise, 3.8
        far *= radius / self._zoom
        place = target - far * _axes(way, -fall)[0]
        low = 0.25 * radius
        if place[2] < low:  # it stays above the ground and looks up from there
            place[2] = low
            flat = math.hypot(target[0] - place[0], target[1] - place[1])
            fall = math.degrees(math.atan2(low - target[2], flat))
        return _Camera(place, _axes(way, -fall), focal, width / 2, 0.45 * height), body, frame

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        camera, body, frame = self._look()
        size = self.width(), self.height(), self._name == "cockpit"
        if self._land is None or self._land[0] != size:
            self._land = size, _Land(camera, *size[:2])
        water = self._shape is not None and self._shape.key in {"Boeing314", "Short_S23"}
        self._land[1].draw(painter, camera, water)
        self._paint_haze(painter, camera)
        if self._name == "cockpit":
            self._paint_sky(painter, camera)
            self._paint_ladder(painter, camera)
        else:
            self._paint_shadow(painter, camera, body, frame)
            self._paint_sky(painter, camera)
            self._paint_trail(painter, camera, body, beyond=True)
            self._paint_aircraft(painter, camera, body, frame)
            self._paint_trail(painter, camera, body, beyond=False)
        self._paint_instruments(painter)
        self._paint_message(painter)
        if self.hasFocus():  # the wheel zooms now
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor("#98e8e1"), 2))
            painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
        painter.end()

    def _air(self, camera):
        """How much of the air is still above the camera, from 1 at the ground to 0."""
        return math.exp(-max(camera.place[2], 0.0) / 9000)

    def _paint_haze(self, painter, camera):
        """Let the land fade into the sky with the distance."""
        colour = _mix(SKY[0][2], SKY[0][1], self._air(camera))
        thick = 2500 * (1 - math.exp(-max(camera.place[2], 0.0) / 2500))  # most haze is low down
        stops = []
        for below in HAZE_BELOW:
            way = thick / math.sin(math.radians(below) + 0.003)
            through = math.exp(-way / 32_000) * (1 - 0.8 * math.exp(-below / 0.5))
            stops.append((-camera.dip - math.radians(below), _clear(colour, 1 - through)))
        painter.fillRect(self.rect(), camera.gradient(stops[::-1]))

    def _paint_sky(self, painter, camera):
        edge, air = camera.horizon(), self._air(camera)
        if edge is None and camera.pitch < 0:
            return
        gradient = camera.gradient(
            [
                (math.radians(up) - camera.dip * (1 - up / 90), _mix(high, low, air))
                for up, low, high in SKY
            ]
        )
        if edge is None:
            painter.fillRect(self.rect(), gradient)
            return
        far = 4 * (self.width() + self.height())
        up = QPointF(far * camera.skyward[0], far * camera.skyward[1])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(gradient)
        painter.drawPolygon(QPolygonF([*edge, edge[-1] + up, edge[0] + up]))

    def _paint_shadow(self, painter, camera, body, frame):
        """What the aircraft covers of the ground straight below it, so that its height can be seen."""
        shape, height = self._shape, body[2]
        if shape is None or not 0 < height < 60 * shape.radius_m:
            return
        strength = (1 - height / (60 * shape.radius_m)) ** 2
        corners = shape.whole @ frame + body
        corners[:, 2] = 0
        x, y, depth = camera.cast(corners)
        if depth.min() <= 0.1:
            return
        # Only what faces up: these all run the same way round, so that their sum has no holes.
        above = (shape.whole_normals @ frame[:, 2]).tolist()
        gear = self._gear_down()
        dots = [QPointF(*at) for at in zip(x.tolist(), y.tolist())]
        path = QPainterPath()
        path.setFillRule(Qt.FillRule.WindingFill)
        for i, face in enumerate(shape.faces):
            if above[i] > 0.01 and face.disc < 0 and (face.part != "gear" or gear):
                path.addPolygon(QPolygonF(dots[shape.whole_first[i] : shape.whole_first[i + 1]]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_clear("#1c3038", 0.55 * strength))
        painter.drawPath(path)
        foot = body * (1, 1, 0)
        x, y, _ = camera.cast(np.array([body, foot]))
        painter.setPen(QPen(_clear("#1c3038", 0.6 * strength**3), 1, Qt.PenStyle.DotLine))
        painter.drawLine(QPointF(x[0], y[0]), QPointF(x[1], y[1]))

    def _paint_trail(self, painter, camera, body, beyond):
        """The way so far, in two parts: what is beyond the aircraft and what is on this side of it."""
        shape = self._shape
        if len(self._trail) < 2 or shape is None:
            return
        far = float((body - camera.place) @ camera.ahead)
        x, y, depth = camera.cast(self._trail)
        clear = np.linalg.norm(self._trail - body, axis=1) > 0.55 * shape.length_m
        shown = ((depth > far) == beyond) & clear & (depth > 0.25 * far)
        dots = [
            QPointF(*at)
            for at in zip(np.where(shown, x, 0).tolist(), np.where(shown, y, 0).tolist())
        ]
        painter.setBrush(Qt.BrushStyle.NoBrush)
        count, part = len(dots), 12
        for start in range(0, count - 1, part):
            colour = _clear(TRAIL, 0.15 + 0.75 * (start / count) ** 2)
            painter.setPen(QPen(colour, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.FlatCap))
            line = []
            for i in range(start, min(start + part + 1, count)):
                if shown[i]:
                    line.append(dots[i])
                elif line:
                    painter.drawPolyline(QPolygonF(line))
                    line = []
            if line:
                painter.drawPolyline(QPolygonF(line))

    def _gear_down(self):
        return self._state is not None and self._state.gear >= 0.5

    def _paint_aircraft(self, painter, camera, body, frame):
        """Paint the pieces of the aircraft that face the camera, the farthest first."""
        shape = self._shape
        if shape is None:
            return
        eye = frame @ (camera.place - body)
        x, y, _ = camera.cast(shape.corners @ frame + body)
        facing = shape.normals @ eye > shape.offsets
        shown = facing | shape.sheets
        if not self._gear_down():
            shown &= ~shape.folds
        toward = np.where(facing[:, None], shape.normals, -shape.normals) @ frame
        shade = 0.66 + 0.12 * toward[:, 2] + 0.30 * np.maximum(0, toward @ LIGHT)
        shade = np.round(64 * shade) / 64  # few enough colours to keep them all
        colours = np.minimum(shape.colours * shade[:, None], 255).astype(int) @ (65536, 256, 1)
        colours = colours.tolist()
        shown, first = shown.tolist(), shape.first
        dots = [QPointF(*at) for at in zip(x.tolist(), y.tolist())]
        order = shape.order(eye)
        last = {shape.disc_of[i]: i for i in order}  # a disc in several pieces is painted once
        for i in order:
            disc = shape.disc_of[i]
            if disc >= 0:
                if last[disc] == i:
                    self._paint_disc(painter, camera, shape.discs[disc], body, frame)
            elif shown[i]:
                brush, pen = _paint_of(colours[i])
                painter.setBrush(brush)
                painter.setPen(pen)
                painter.drawConvexPolygon(QPolygonF(dots[first[i] : first[i + 1]]))

    def _paint_disc(self, painter, camera, disc, body, frame):
        """A propeller or rotor: a pale disc with blurred blades, or the bare blades of a stopped one."""
        engines = self._state.engines if self._state else ()
        turning = not 0 <= disc.engine < len(engines) or engines[disc.engine]
        blades = 2 * math.pi * np.arange(disc.blades) / disc.blades
        if turning:
            # Far slower than in reality, where the eye would see no blades at all.
            blades = np.add.outer(blades + 2 * math.pi * 1.1 * self._time, BLUR).ravel()
        turns = np.concatenate([blades, CIRCLE])[:, None]
        axis = np.array(disc.axis)
        side = np.cross(axis, (0.0, 0.6, 0.8))
        side /= np.linalg.norm(side)
        rim = disc.radius * (np.cos(turns) * side + np.sin(turns) * np.cross(axis, side))
        x, y, _ = camera.cast((np.vstack([(0, 0, 0), rim]) + disc.centre) @ frame + body)
        middle, *dots = [QPointF(*at) for at in zip(x.tolist(), y.tolist())]
        if not turning:
            painter.setPen(
                QPen(QColor(43, 58, 68), 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap)
            )
            for tip in dots[: disc.blades]:
                painter.drawLine(middle, tip)
            return
        painter.setPen(QPen(QColor(236, 244, 247, 120), 0.8))
        painter.setBrush(QColor(214, 228, 234, 38))
        painter.drawConvexPolygon(QPolygonF(dots[len(blades) :]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(226, 237, 242, 62))
        for start in range(0, len(blades), len(BLUR)):
            painter.drawConvexPolygon(QPolygonF([middle, *dots[start : start + len(BLUR)]]))

    def _paint_ladder(self, painter, camera):
        """Lines at every ten degrees above and below level, and the bank on an arc at the top."""
        width, height = self.width(), self.height()
        size = min(width, height)
        across = QPointF(-camera.skyward[1], camera.skyward[0])
        painter.setFont(sized_font(self.font(), 8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        tilt = math.degrees(math.atan2(across.y(), across.x()))
        for angle in range(-90, 91, 5):
            rise = camera.level(math.radians(angle))
            if abs(rise) > 0.30 * size:
                continue
            middle, half = camera.point(rise), size * (0.17 if angle % 10 == 0 else 0.07)
            pen = QPen(_clear(INK, 0.9), 1.4)
            if angle < 0:
                pen.setDashPattern((5, 4))
            painter.setPen(pen)
            gap = 0.045 * size
            for sign in (-1, 1):
                painter.drawLine(middle + sign * gap * across, middle + sign * half * across)
            if angle % 10 == 0:
                painter.save()
                painter.translate(middle)
                painter.rotate(tilt)
                for sign in (-1, 1):
                    painter.drawText(
                        QRectF(sign * (half + 16) - 14, -9, 28, 18),
                        Qt.AlignmentFlag.AlignCenter,
                        f"{abs(angle)}",
                    )
                painter.restore()
        # The nose of the aircraft is always in the middle.
        painter.setPen(QPen(QColor(TRAIL), 2.2))
        for sign in (-1, 1):
            painter.drawLine(
                QPointF(camera.x + sign * 0.012 * size, camera.y),
                QPointF(camera.x + sign * 0.04 * size, camera.y),
            )
        self._paint_bank(painter, camera, 0.40 * size)

    def _paint_bank(self, painter, camera, radius):
        """An arc with marks that belong to the aircraft, and a pointer that always points up."""
        around = QRectF(camera.x - radius, camera.y - radius, 2 * radius, 2 * radius)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(_clear(INK, 0.9), 1.4))
        painter.drawArc(around, 30 * 16, 120 * 16)

        def at(angle, distance):
            turn = math.radians(angle)
            return QPointF(
                camera.x + distance * math.sin(turn), camera.y - distance * math.cos(turn)
            )

        for mark in (-60, -45, -30, -20, -10, 0, 10, 20, 30, 45, 60):
            painter.drawLine(at(mark, radius), at(mark, radius + (9 if mark % 30 == 0 else 5)))
        up = math.degrees(math.atan2(camera.skyward[0], -camera.skyward[1]))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(TRAIL))
        wide = math.degrees(6 / radius)
        painter.drawPolygon(
            QPolygonF([at(up, radius - 1), at(up - wide, radius - 12), at(up + wide, radius - 12)])
        )

    def _readings(self):
        """The captions and the values of the instruments."""
        state, units = self._state, UNITS[self._units]

        def say(name, factor=1.0, form="{:,.0f}"):
            value = getattr(state, name, math.nan)
            if not math.isfinite(value):
                return "–"
            text = form.format(value * factor)
            return text if float(text.replace(",", "")) else text.replace("-", "").replace("+", "")

        if self._shape is not None and self._shape.key == "weather-balloon":
            return (
                (f"Height, {units.height}", say("height_m", units.per_m), "00,000"),
                (
                    f"Climb, {units.climb}",
                    say("climb_m_s", units.climb_per_m_s, f"{{:+,.{units.climb_digits}f}}"),
                    "+00,000",
                ),
                (f"Ground speed, {units.speed}", say("ground_speed_m_s", units.per_m_s), "0,000"),
                (f"North, {units.height}", say("north_m", units.per_m), "-00,000"),
                (f"East, {units.height}", say("east_m", units.per_m), "-00,000"),
            )

        heading = say("heading_deg")
        if state is not None and heading != "–":
            whole = round(state.heading_deg) % 360
            heading = f"{whole}° {COMPASS[round(whole / 45) % 8]}"
        # In a hover the little air there is comes from anywhere, so the angle would mean nothing.
        moving = state is not None and state.airspeed_m_s >= 3
        alpha = say("alpha_deg", form="{:.1f}") if moving else "–"
        load = say("load_factor_g", form="{:.1f}")
        mach = [("Mach", say("mach", form="{:.2f}"), "0.00")] if self._fast else []
        return (
            (f"Speed, {units.speed}", say("airspeed_m_s", units.per_m_s), "0,000"),
            *mach,
            (f"Height, {units.height}", say("height_m", units.per_m), "00,000"),
            (
                f"Climb, {units.climb}",
                say("climb_m_s", units.climb_per_m_s, f"{{:+,.{units.climb_digits}f}}"),
                "+00,000",
            ),
            ("Heading", heading, "000° NW"),
            ("Angle of attack", alpha if alpha == "–" else f"{alpha}°", "-00.0°"),
            ("Load factor", load if load == "–" else f"{load} g", "-0.0 g"),
        )

    def _paint_instruments(self, painter):
        small, large = sized_font(self.font(), 8), sized_font(self.font(), 13)
        large.setWeight(QFont.Weight.DemiBold)
        narrow, wide = QFontMetricsF(small), QFontMetricsF(large)
        cells = [
            (caption, value, max(narrow.horizontalAdvance(caption), wide.horizontalAdvance(most)))
            for caption, value, most in self._readings()
        ]
        for columns in range(len(cells), 0, -1):  # as many as fit side by side, and usually all do
            rows = [cells[first : first + columns] for first in range(0, len(cells), columns)]
            widths = [sum(cell[2] for cell in row) for row in rows]
            gap = 18 if len(rows) == 1 else 12
            length = max(width + gap * (len(row) - 1) for width, row in zip(widths, rows))
            if length + 48 <= self.width():
                break
        line = narrow.height() + wide.height() + 1
        panel = QRectF(0, 0, length + 24, line * len(rows) + 12)
        panel.moveBottomLeft(QPointF(12, self.height() - 12))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_clear(PANEL, 0.78))
        painter.drawRoundedRect(panel, 8, 8)
        for number, (row, taken) in enumerate(zip(rows, widths)):
            x, y = panel.left() + 12, panel.top() + 6 + number * line
            # Full rows end at the same place. What is left for the last one stays together.
            space = (length - taken) / (len(row) - 1) if len(row) == columns > 1 else gap
            for caption, value, width in row:
                painter.setFont(small)
                painter.setPen(QColor(MUTED))
                painter.drawText(QPointF(x, y + narrow.ascent()), caption)
                painter.setFont(large)
                painter.setPen(QColor(INK))
                painter.drawText(QPointF(x, y + narrow.height() + wide.ascent()), value)
                x += width + space

    def _paint_message(self, painter):
        if not self._message:
            return
        painter.setFont(sized_font(self.font(), 13))
        around = QRectF(self.rect()).adjusted(24, 0, -24, 0)
        around.setBottom(1.45 * self.height())  # clear of the aircraft, below the middle
        flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
        text = painter.boundingRect(around, flags, self._message)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(_clear(PANEL, 0.86))
        painter.drawRoundedRect(text.adjusted(-18, -10, 18, 10), 10, 10)
        painter.setPen(QColor(INK))
        painter.drawText(text, flags, self._message)


def _thin(trail):
    """The last points of a flight in full, and ever fewer of what was before.

    They have to be the same points from one moment to the next, or else the line would tremble. So the older part
    keeps the points whose numbers divide by two, then by four, and so on.
    """
    picked, end, step = [], len(trail), 1
    while end > 0:
        start = max(0, end - 192 * step) // (2 * step) * (2 * step)
        picked[:0] = range(start, end, step)
        end, step = start, 2 * step
    points = np.array([trail[i] for i in picked], float).reshape(-1, 3)
    return points[np.isfinite(points).all(axis=1)]
