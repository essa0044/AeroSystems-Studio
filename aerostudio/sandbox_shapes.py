"""A simple low-poly body for every aircraft in the Sandbox.

The sizes come from the numbers in the flight model's own file: the wing's span and area, the tail's areas and arms,
where the engines and the wheels are. A flight model does not say what an aircraft looks like, so one table, LOOKS,
adds the rest: how long the body is, how the wing is swept, where the tail sits. It also replaces the few numbers in
the files that are plainly wrong. The sizes in it were put in by eye, without a source: they serve the picture and
nothing else. An aircraft that is not in the table gets a plain body from its numbers alone.

Axes are those of viewport.py: metres aft, to the right and up, here from the centre of gravity. No Qt.
"""

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
from xml.etree import ElementTree

import numpy as np

# The palette of viewport.py.
SKIN = (201, 218, 227)
LIGHT_SKIN = (223, 233, 239)
GLASS = (57, 110, 140)
TRIM = (45, 122, 147)
METAL = (126, 151, 165)
DARK = (43, 58, 68)

UNITS = {
    "IN": 0.0254,
    "FT": 0.3048,
    "M": 1.0,
    "CM": 0.01,
    "FT2": 0.3048**2,
    "M2": 1.0,
    "LBS": 0.45359237,
    "KG": 1.0,
    "SLUG": 14.59390294,
}


# What the model file says -----------------------------------------------------------------------


@dataclass
class Numbers:
    """The sizes in a model file, in metres. Places are aft, right and up of the centre of gravity."""

    span: float = 0.0
    area: float = 0.0
    chord: float = 0.0
    tail_area: float = 0.0
    tail_arm: float = 0.0
    fin_area: float = 0.0
    lift_x: float = 0.0  # where the wing's lift acts
    eye: tuple = (0.0, 0.0, 0.0)
    engines: list = field(default_factory=list)  # (x, y, z, propeller diameter or 0, blades)
    contacts: list = field(default_factory=list)  # (x, y, z, whether it folds, name of a wheel)
    cells: list = field(default_factory=list)  # gas cells: (x, y, z, x radius, z radius)

    def wing(self):
        """The span and the chord, or usual ones where the file has none or a slip."""
        span = self.span if 0 < self.span < 200 else 10.0
        return span, self.chord if 0 < self.chord < 2 * span else span / 7


def _read(path):
    """The root of an XML file, or an empty element: a drawing is never worth an error."""
    try:
        return ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return ElementTree.Element("missing")


def _number(parent, tag, unit="M", default=0.0):
    found = parent.find(tag)
    try:
        value = float(found.text) * UNITS[found.get("unit", unit)]
    except (AttributeError, KeyError, TypeError, ValueError):
        return default
    return value if math.isfinite(value) else default


def _place(location):
    scale = UNITS.get(location.get("unit"), UNITS["IN"])
    return tuple(_number(location, axis) * scale for axis in "xyz")


def _where(parent, default):
    location = parent.find("location")
    return default if location is None else _place(location)


def _sections(root, tag, folder):
    for section in root.findall(tag):
        side = section.get("file")
        yield _read(folder / side) if side else section


def _propeller(name, folders):
    """The diameter and the number of blades of a propeller or a rotor, or no diameter for a jet."""
    for folder in folders:
        part = _read(folder / f"{name}.xml")
        if part.tag in ("propeller", "rotor"):
            blades = _number(part, "numblades", default=2)
            return _number(part, "diameter", "IN"), max(2, round(blades))
    return 0.0, 0


def numbers_of(craft):
    """Read the model file of an aircraft. What is missing or broken stays zero."""
    if craft.folder is None:
        import jsbsim

        base = Path(jsbsim.__file__).parent
    else:
        base = Path(craft.folder)
    folder = base / "aircraft" / craft.key
    root = _read(folder / f"{craft.key}.xml")
    numbers = Numbers()
    origin = (0.0, 0.0, 0.0)
    marks, weights = {}, []
    for metrics in _sections(root, "metrics", folder):
        numbers.span = _number(metrics, "wingspan", "FT", numbers.span)
        numbers.area = _number(metrics, "wingarea", "FT2", numbers.area)
        numbers.chord = _number(metrics, "chord", "FT", numbers.chord)
        numbers.tail_area = _number(metrics, "htailarea", "FT2", numbers.tail_area)
        numbers.tail_arm = _number(metrics, "htailarm", "FT", numbers.tail_arm)
        numbers.fin_area = _number(metrics, "vtailarea", "FT2", numbers.fin_area)
        marks |= {place.get("name"): _place(place) for place in metrics.findall("location")}
    lift = marks.get("AERORP", origin)
    for masses in _sections(root, "mass_balance", folder):
        weights.append((_number(masses, "emptywt", "LBS"), _where(masses, lift)))
        for load in masses.findall("pointmass"):
            weights.append((_number(load, "weight", "LBS"), _where(load, lift)))
    total = sum(weight for weight, _ in weights)
    middle = lift
    if total > 0:
        middle = tuple(sum(kg * place[axis] for kg, place in weights) / total for axis in range(3))

    def seen(place):
        return tuple(value - centre for value, centre in zip(place, middle))

    shops = (folder / "Engines", base / "engine")
    for propulsion in _sections(root, "propulsion", folder):
        for engine in propulsion.findall("engine"):
            thruster = engine.find("thruster")
            if thruster is not None:
                place = _where(thruster, _where(engine, middle))
                numbers.engines.append((*seen(place), *_propeller(thruster.get("file"), shops)))
    for ground in _sections(root, "ground_reactions", folder):
        for contact in ground.iter("contact"):
            wheel = contact.get("name", "").upper() if contact.get("type") == "BOGEY" else ""
            folds = _number(contact, "retractable") > 0
            numbers.contacts.append((*seen(_where(contact, middle)), folds, wheel))
    for buoyancy in _sections(root, "buoyant_forces", folder):
        for cell in buoyancy.findall("gas_cell"):
            radii = _number(cell, "x_radius", "IN"), _number(cell, "z_radius", "IN")
            numbers.cells.append((*seen(_where(cell, middle)), *radii))
    numbers.lift_x = lift[0] - middle[0]
    numbers.eye = seen(marks.get("EYEPOINT", middle))
    return numbers


SLACK = 2e-3  # of the size of the aircraft: what counts as touching or as flat


# Geometry ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Face:
    """A flat polygon. A sheet has no inside, so that both of its sides can be seen."""

    points: tuple
    colour: tuple
    normal: tuple
    sheet: bool = False
    part: str = ""  # wing: what the span is measured over; gear: gone when the wheels are up
    disc: int = -1  # which of the shape's discs this face stands for


@dataclass(frozen=True)
class Disc:
    """What a propeller or a rotor sweeps."""

    centre: tuple
    axis: tuple
    radius: float
    blades: int
    engine: int  # the engine that turns it, or -1 for a rotor that turns on without one


def _normal(points):
    """The unit normal of a polygon that need not be quite flat, by Newell's sums."""
    x = y = z = 0.0
    for (ax, ay, az), (bx, by, bz) in zip(points, (*points[1:], points[0])):
        x += (ay - by) * (az + bz)
        y += (az - bz) * (ax + bx)
        z += (ax - bx) * (ay + by)
    size = math.sqrt(x * x + y * y + z * z)
    return (x / size, y / size, z / size) if size > 1e-12 else None


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _middle(points):
    return tuple(sum(axis) / len(points) for axis in zip(*points))


def _ring(x, half, low, high, angles, square):
    """A cross-section: an ellipse for square = 2, closer to a box for more."""
    ring, power = [], 2 / square
    for angle in angles:
        across, up = math.cos(math.radians(angle)), math.sin(math.radians(angle))
        ring.append(
            (
                x,
                half * math.copysign(abs(across) ** power, across),
                (low + high) / 2 + (high - low) / 2 * math.copysign(abs(up) ** power, up),
            )
        )
    return ring


class _Mesh:
    def __init__(self, size):
        self.faces, self.discs, self.part = [], [], ""
        self.slack = SLACK * size  # a face this far from flat is still painted as one

    def face(self, points, colour, inside=None):
        """Add a polygon, turned away from a point inside the solid that it belongs to."""
        points = [p for i, p in enumerate(points) if math.dist(p, points[i - 1]) > 1e-9]
        normal = _normal(points) if len(points) > 2 else None
        if normal is None:
            return
        middle = _middle(points)
        level = _dot(normal, middle)
        if len(points) == 4 and max(abs(_dot(normal, p) - level) for p in points) > self.slack:
            self.face(points[:3], colour, inside)
            self.face((points[2], points[3], points[0]), colour, inside)
            return
        if inside is not None and level < _dot(normal, inside):
            points, normal = points[::-1], tuple(-value for value in normal)
        self.faces.append(Face(tuple(points), colour, normal, inside is None, self.part))

    def loft(self, rings, colour, front=None, back=None):
        """Join rings of points. The colour can be a function of the segment and the side."""
        for k, (a, b) in enumerate(zip(rings, rings[1:])):
            inside = _middle(a + b)
            for i in range(len(a)):
                j = (i + 1) % len(a)
                shade = colour(k, i) if callable(colour) else colour
                if shade is not None:  # a side that nobody can see
                    self.face((a[i], a[j], b[j], b[i]), shade, inside)
        if front:
            self.face(rings[0], front, _middle(rings[1]))
        if back:
            self.face(rings[-1], back, _middle(rings[-2]))

    def surface(self, sections, across, top, bottom=None, tip=None):
        """A wing or a fin through sections (x, y, z, chord, thickness), thick in one direction."""
        rings = []
        crests = (0.6, -0.4) if across[2] else (0.5, -0.5)  # a wing is rounder on top
        for x, y, z, chord, thickness in sections:
            crest = [
                tuple(p + share * thickness * a for p, a in zip((x + 0.32 * chord, y, z), across))
                for share in crests
            ]
            rings.append([(x, y, z), crest[0], (x + chord, y, z), crest[1]])
        self.loft(rings, lambda k, i: top if i < 2 else bottom or top, back=tip or top)

    def tube(self, start, end, radius, colour, sides=6, taper=1.0, caps=(None, None)):
        way = tuple(b - a for a, b in zip(start, end))
        length = math.hypot(*way) or 1.0
        way = tuple(value / length for value in way)
        helper = (0, 0, 1) if abs(way[2]) < 0.8 else (0, 1, 0)
        p = _normal(((0, 0, 0), way, helper))
        q = _normal(((0, 0, 0), way, p))
        rings = []
        for centre, size in ((start, radius), (end, radius * taper)):
            turns = [2 * math.pi * (i + 0.5) / sides for i in range(sides)]
            rings.append(
                [
                    tuple(
                        c + size * (u * math.cos(turn) + v * math.sin(turn))
                        for c, u, v in zip(centre, p, q)
                    )
                    for turn in turns
                ]
            )
        self.loft(rings, colour, *caps)

    def box(self, x, y, z, colour, front=None, back=None, end=None):
        """A box between pairs of x, y and z, whose back can have another pair of y and z."""
        rings = []
        for at, (y0, y1), (z0, z1) in ((x[0], y, z), (x[1], *(end or (y, z)))):
            rings.append([(at, y0, z0), (at, y1, z0), (at, y1, z1), (at, y0, z1)])
        self.loft(rings, colour, front or colour, back or colour)

    def disc(self, centre, axis, radius, blades, engine):
        helper = (0, 0, 1) if abs(axis[2]) < 0.8 else (0, 1, 0)
        p = _normal(((0, 0, 0), axis, helper))
        q = _normal(((0, 0, 0), axis, p))
        turns = [math.pi * i / 10 for i in range(20)]
        points = tuple(
            tuple(
                c + radius * (u * math.cos(turn) + v * math.sin(turn))
                for c, u, v in zip(centre, p, q)
            )
            for turn in turns
        )
        self.faces.append(Face(points, DARK, axis, True, "disc", len(self.discs)))
        self.discs.append(Disc(centre, axis, radius, blades, engine))


# Looks ------------------------------------------------------------------------------------------

# Cross-sections: the angles of the corners from the right side, how square they are, and the sides that windows
# are in, seen from the front and from the side. The sides lie between one corner and the next.
CABIN = (-65, -25, 8, 48, 132, 172, 205, 245), 3.6, {2, 3, 4}, {2, 4}, {0, 6}
TUBE = ((-65, -35, 5, 14, 45, 68, 112, 135, 166, 175, 215, 245), 2, {3, 4, 5, 6, 7}, {2, 8}, set())
ROUND = (22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5), 2.2, {0, 1, 2}, {0, 1, 2}, set()
HULL = (-90, -32, 10, 26, 48, 132, 154, 170, 212), 3.0, {2, 3, 4, 5, 6}, {2, 6}, {0, 8}

# What stands on a body, from front to back: where, half the width, and the height.
CANOPY = (
    (0.0, 0.30, 0.10),
    (0.12, 0.66, 0.56),
    (0.32, 0.96, 0.95),
    (0.62, 1.0, 1.0),
    (1.0, 0.34, 0.30),
)
DECK = (0.0, 0.40, 0.05), (0.09, 0.72, 0.55), (0.2, 0.95, 0.93), (0.72, 1.0, 1.0), (1.0, 0.55, 0.15)

# Bodies as stations from nose to tail: where, half the width, the bottom and the top, as shares of the greatest
# width and depth, and which windows follow. Stations 0 to 1 are the nose, 1 to 2 the cabin and 2 to 3 the tail.
BODIES = {
    "cabin": (
        CABIN,
        (0.0, 0.42, -0.30, 0.06, ""),
        (0.12, 0.70, -0.42, 0.14, ""),
        (1.0, 0.90, -0.47, 0.18, "front"),
        (1.26, 1.0, -0.50, 0.50, "side"),
        (2.0, 0.96, -0.50, 0.50, "front"),
        (2.22, 0.74, -0.42, 0.22, ""),
        (3.0, 0.09, -0.02, 0.16, ""),
    ),
    "commuter": (
        CABIN,
        (0.0, 0.16, -0.36, -0.14, ""),
        (0.35, 0.56, -0.46, 0.02, ""),
        (0.75, 0.80, -0.49, 0.14, "front"),
        (1.0, 1.0, -0.50, 0.50, "side"),
        (2.0, 1.0, -0.50, 0.50, ""),
        (3.0, 0.16, 0.10, 0.44, ""),
    ),
    "tandem": (
        ROUND,
        (0.0, 0.34, -0.22, 0.10, ""),
        (0.3, 0.76, -0.44, 0.24, ""),
        (1.0, 1.0, -0.50, 0.34, ""),
        (2.0, 0.90, -0.48, 0.36, ""),
        (3.0, 0.10, -0.04, 0.20, ""),
    ),
    "liner": (
        TUBE,
        (0.0, 0.14, -0.28, -0.08, ""),
        (0.28, 0.54, -0.43, 0.13, "front"),
        (0.55, 0.80, -0.48, 0.38, ""),
        (1.0, 1.0, -0.50, 0.50, "side"),
        (2.0, 1.0, -0.50, 0.50, ""),
        (2.5, 0.74, -0.22, 0.49, ""),
        (3.0, 0.10, 0.22, 0.40, ""),
    ),
    "needle": (
        TUBE,
        (0.0, 0.03, -0.34, -0.30, ""),
        (0.55, 0.56, -0.46, 0.04, "front"),
        (0.78, 0.82, -0.48, 0.32, ""),
        (1.0, 1.0, -0.50, 0.50, "side"),
        (2.0, 1.0, -0.50, 0.50, ""),
        (3.0, 0.06, 0.16, 0.28, ""),
    ),
    "fighter": (
        ROUND,
        (0.0, 0.04, -0.18, -0.12, ""),
        (0.55, 0.52, -0.40, 0.12, ""),
        (1.0, 0.80, -0.48, 0.30, ""),
        (1.6, 1.0, -0.50, 0.40, ""),
        (2.2, 1.0, -0.50, 0.40, ""),
        (3.0, 0.62, -0.28, 0.30, ""),
    ),
    "pod": (
        ROUND,
        (0.0, 0.20, -0.34, -0.10, ""),
        (0.4, 0.74, -0.48, 0.12, ""),
        (1.0, 1.0, -0.50, 0.24, ""),
        (2.0, 0.92, -0.46, 0.50, ""),
        (2.35, 0.46, -0.22, 0.40, ""),
        (3.0, 0.12, 0.02, 0.24, ""),
    ),
    "open": (
        ROUND,
        (0.0, 0.84, -0.44, 0.40, ""),
        (0.25, 1.0, -0.50, 0.46, ""),
        (1.0, 1.0, -0.50, 0.46, ""),
        (2.0, 0.84, -0.44, 0.42, ""),
        (3.0, 0.08, -0.02, 0.18, ""),
    ),
    "hull": (
        HULL,
        (0.0, 0.10, -0.10, 0.14, ""),
        (0.35, 0.66, -0.42, 0.30, "front"),
        (0.6, 0.88, -0.48, 0.48, ""),
        (1.0, 1.0, -0.50, 0.50, "side"),
        (2.0, 0.96, -0.44, 0.50, ""),
        (3.0, 0.12, 0.12, 0.44, ""),
    ),
    "orbiter": (
        CABIN,
        (0.0, 0.22, -0.42, -0.22, ""),
        (0.35, 0.62, -0.49, 0.06, "front"),
        (0.62, 0.84, -0.50, 0.36, ""),
        (1.0, 1.0, -0.50, 0.48, ""),
        (3.0, 1.0, -0.50, 0.48, ""),
    ),
}


@dataclass(frozen=True)
class Look:
    """What an aircraft looks like where its model does not say."""

    body: str = "cabin"
    length: float = 8.0  # of the body, in metres; the same for the width and the depth
    width: float = 1.1
    depth: float = 1.3
    nose: float = 0.3  # how much of the body is ahead of the centre of gravity
    cabin: tuple = (0.18, 0.5)  # where in the body it begins and ends
    canopy: tuple = ()  # a bubble on the body: start and end in the body, width and height in metres
    hump: tuple = ()  # the same for a second deck
    area: float = 0.0  # in place of the file's wing area, m²
    wing: float = -0.36  # how high the wing sits on the body: -0.5 at the bottom, 0.5 at the top
    root: float = 0.0  # where in the body the wing begins; 0 puts its lift at the centre of gravity
    sweep: float = 0.0  # of the leading edge, degrees
    quarter_sweep: bool = False  # sweep is measured at the quarter chord instead
    chords: tuple = ((0, 1), (1, 0.7))  # along the half span, as shares of the chord at the root
    edges: tuple = ()  # the leading edge behind the root's at those places, for a bent one
    dihedral: float = 4.0
    bend: tuple = ()  # from this share of the half span outward, another dihedral
    thick: float = 0.12
    levels: tuple = ()  # more than one wing: the height in metres and share of the span of each
    struts: bool = False
    tail: float = 0.05  # how high the tailplane sits: on the body up to 0.5, 1 to 2 up the fin
    tail_area: float = 0.0
    tail_aspect: float = 4.0
    tail_sweep: float = 12.0
    tail_dihedral: float = 0.0
    fin_area: float = 0.0
    fin_aspect: float = 1.4
    fin_sweep: float = 30.0
    fins: int = 1
    fin_out: float = 0.0  # how far to the sides twin fins stand, in metres
    cant: float = 0.0  # how far they lean outward, degrees
    engines: str = "nose"  # nose, wing, pods, rear, roots, box, inside or none
    outs: tuple = ()  # how far to the sides engines sit, where the file is wrong
    pod: tuple = (3.0, 0.9)  # the length and the radius of an engine under the wing or at the tail
    ducts: tuple = ()  # intakes along the sides: start and end in the body, width and height, how high
    gear: str = "nose"  # nose or tail wheel, belly, skids, nacelles or none
    track: float = 0.0  # between the main wheels, where the file is wrong
    leg: float = 0.3  # how far the wheels reach below the body, as a share of its depth
    tyre: float = 0.0  # the radius of a main wheel, where the usual one for the size looks wrong
    extras: tuple = ()


CESSNA = Look(
    length=8.2,
    nose=0.265,
    cabin=(0.165, 0.47),
    wing=0.48,
    chords=((0, 1), (0.46, 1), (0.94, 0.72), (1, 0.62)),
    dihedral=1.7,
    struts=True,
    tail_area=3.2,
    fin_sweep=40,
)
SCHWEIZER = Look(
    "pod",
    length=6.3,
    width=0.6,
    depth=0.95,
    nose=0.3,
    cabin=(0.10, 0.30),
    canopy=(0.06, 0.33, 0.5, 0.26),
    wing=0.3,
    chords=((0, 1), (0.5, 0.9), (1, 0.45)),
    dihedral=3,
    tail_aspect=5,
    fin_sweep=22,
    engines="none",
    gear="belly",
    leg=0.08,
)
LINER = Look(
    "liner",
    cabin=(0.12, 0.64),
    chords=((0, 1), (0.36, 0.60), (1, 0.24)),
    sweep=28,
    dihedral=6,
    thick=0.11,
    tail=0.24,
    tail_sweep=34,
    tail_dihedral=6,
    fin_sweep=42,
    fin_aspect=1.5,
    engines="pods",
    leg=0.34,
)
JET = Look(
    "fighter",
    cabin=(0.24, 0.5),
    thick=0.05,
    dihedral=0,
    tail_aspect=3,
    tail_sweep=40,
    fin_aspect=1.1,
    fin_sweep=45,
    engines="inside",
    leg=0.5,
)

LOOKS = {
    # Light aircraft
    "c172p": CESSNA,
    "c172r": CESSNA,
    "minisgs": replace(
        SCHWEIZER,
        length=1.2,
        width=0.12,
        depth=0.19,
        canopy=(0.06, 0.33, 0.10, 0.052),
        gear="none",
    ),
    "c182": replace(CESSNA, length=8.8, width=1.2, depth=1.4, nose=0.27),
    "c310": Look(
        length=8.9,
        width=1.3,
        depth=1.35,
        nose=0.42,
        cabin=(0.24, 0.62),
        chords=((0, 1), (1, 0.66)),
        dihedral=5,
        tail_area=5.0,
        fin_area=2.4,
        fin_sweep=44,
        engines="wing",
        pod=(2.6, 0.42),
        extras=("tip tanks",),
    ),
    "pa28": Look(
        length=7.2,
        width=1.15,
        depth=1.3,
        nose=0.33,
        cabin=(0.24, 0.58),
        chords=((0, 1), (0.95, 1), (1, 0.9)),
        dihedral=7,
        fin_sweep=28,
    ),
    "J3Cub": Look(
        length=6.8,
        width=0.8,
        depth=1.2,
        nose=0.27,
        cabin=(0.19, 0.44),
        wing=0.48,
        chords=((0, 1), (0.92, 1), (1, 0.72)),
        dihedral=1,
        struts=True,
        fin_sweep=24,
        gear="tail",
    ),
    "L17": Look(
        length=8.4,
        width=1.25,
        depth=1.45,
        nose=0.37,
        cabin=(0.28, 0.62),
        chords=((0, 1), (1, 0.55)),
        dihedral=7.5,
        fin_sweep=20,
        tail=0.2,
    ),
    "pc7": Look(
        "tandem",
        length=9.7,
        width=1.0,
        depth=1.4,
        nose=0.36,
        cabin=(0.24, 0.6),
        canopy=(0.25, 0.58, 0.72, 0.62),
        chords=((0, 1), (1, 0.55)),
        dihedral=7,
        fin_sweep=28,
        fin_aspect=1.6,
    ),
    "t6texan2": Look(
        "tandem",
        length=10.1,
        width=1.05,
        depth=1.5,
        nose=0.40,
        cabin=(0.24, 0.6),
        canopy=(0.25, 0.60, 0.76, 0.66),
        chords=((0, 1), (1, 0.5)),
        dihedral=5,
        tail_area=3.6,
        fin_area=2.0,
        fin_aspect=1.6,
        fin_sweep=30,
    ),
    # Gliders
    "SGS": replace(SCHWEIZER, tail=2, fin_aspect=1.6),
    "sgs126": replace(SCHWEIZER, length=6.5, chords=((0, 1), (1, 0.5)), wing=0.2),
    "sgs233": replace(
        SCHWEIZER,
        length=7.8,
        width=0.75,
        depth=1.2,
        canopy=(0.05, 0.33, 0.6, 0.3),
        wing=0.48,
        chords=((0, 1), (0.5, 1), (1, 0.55)),
        struts=True,
        tail=0.2,
    ),
    # Airliners
    "737": replace(
        LINER, length=32.2, width=3.76, depth=4.0, nose=0.49, fin_area=23, pod=(3.9, 1.0)
    ),
    "A320": replace(
        LINER,
        length=36.5,
        width=3.95,
        depth=4.1,
        nose=0.47,
        sweep=27.5,
        outs=(5.75,),
        pod=(4.4, 1.15),
        extras=("winglets",),
    ),
    "B747": replace(
        LINER,
        length=68.5,
        width=6.5,
        depth=6.5,
        nose=0.49,
        cabin=(0.10, 0.62),
        hump=(0.03, 0.40, 4.9, 2.1),
        sweep=41.5,
        chords=((0, 1), (0.4, 0.55), (1, 0.27)),
        dihedral=7,
        tail_sweep=42,
        fin_sweep=49,
        pod=(5.6, 1.35),
        leg=0.24,
        extras=("winglets",),
    ),
    "787-8": replace(
        LINER,
        length=55.9,
        width=5.8,
        depth=5.9,
        nose=0.45,
        sweep=35,
        chords=((0, 1), (0.36, 0.55), (0.92, 0.22), (1, 0.07)),
        dihedral=8,
        tail_area=77,
        tail_sweep=39,
        pod=(6.0, 1.7),
    ),
    "MD11": replace(
        LINER,
        length=57.5,
        width=6.0,
        depth=6.0,
        nose=0.55,
        sweep=37,
        tail_sweep=38,
        fin_area=56,
        pod=(6.0, 1.45),
        extras=("winglets", "tail engine"),
    ),
    "fokker100": replace(
        LINER,
        length=33.0,
        width=3.3,
        depth=3.3,
        nose=0.54,
        sweep=20,
        dihedral=3,
        tail=2,
        tail_sweep=30,
        tail_dihedral=0,
        fin_aspect=1.0,
        engines="rear",
        pod=(4.6, 0.85),
    ),
    "fokker50": replace(
        LINER,
        length=24.6,
        width=2.7,
        depth=2.8,
        nose=0.46,
        wing=0.47,
        sweep=3,
        chords=((0, 1), (0.36, 0.94), (1, 0.4)),
        dihedral=2.5,
        tail_area=16,
        tail_sweep=12,
        fin_sweep=38,
        engines="wing",
        pod=(4.4, 0.55),
        leg=0.36,
        gear="nacelles",
    ),
    "global5000": replace(
        LINER,
        length=27.0,
        width=2.7,
        depth=2.7,
        nose=0.56,
        sweep=37,
        dihedral=3,
        tail=2,
        tail_sweep=36,
        tail_dihedral=0,
        fin_aspect=1.0,
        engines="rear",
        outs=(2.0,),
        pod=(4.4, 0.72),
        leg=0.42,
        extras=("winglets",),
    ),
    "Concorde": Look(
        "needle",
        length=61.0,
        width=2.9,
        depth=3.3,
        nose=0.54,
        cabin=(0.20, 0.72),
        root=0.22,
        wing=-0.34,
        chords=((0, 1), (0.16, 0.83), (0.30, 0.62), (0.52, 0.43), (0.80, 0.20), (1, 0.06)),
        edges=(0, 0.20, 0.42, 0.61, 0.815, 0.97),
        dihedral=0,
        thick=0.03,
        tail=-1,
        fin_sweep=52,
        fin_aspect=1.0,
        engines="box",
        outs=(5.5,),
        leg=0.7,
    ),
    # Transports and flying boats
    "DHC6": Look(
        "commuter",
        length=15.3,
        width=1.65,
        depth=1.85,
        nose=0.40,
        cabin=(0.24, 0.62),
        wing=0.5,
        chords=((0, 1), (1, 1)),
        dihedral=3,
        struts=True,
        tail=1.15,
        fin_sweep=26,
        engines="wing",
        pod=(2.5, 0.36),
        leg=0.5,
    ),
    "L410": Look(
        "commuter",
        length=14.0,
        width=2.05,
        depth=2.05,
        nose=0.43,
        cabin=(0.22, 0.62),
        wing=0.49,
        chords=((0, 1), (0.35, 1), (1, 0.5)),
        dihedral=2,
        tail=1.25,
        tail_dihedral=7,
        fin_sweep=34,
        engines="wing",
        pod=(2.7, 0.40),
        leg=0.24,
        extras=("tip tanks",),
    ),
    "OV10": Look(
        "pod",
        length=7.6,
        width=1.15,
        depth=1.9,
        nose=0.58,
        cabin=(0.26, 0.8),
        canopy=(0.10, 0.58, 1.05, 0.85),
        wing=0.46,
        chords=((0, 1), (1, 1)),
        dihedral=0,
        tail=2,
        tail_aspect=4.6,
        tail_sweep=0,
        fins=2,
        fin_out=2.03,
        fin_sweep=32,
        engines="wing",
        pod=(3.6, 0.45),
        leg=0.45,
        extras=("booms",),
    ),
    "Boeing314": Look(
        "hull",
        length=32.0,
        width=3.8,
        depth=5.6,
        nose=0.37,
        cabin=(0.16, 0.60),
        wing=0.44,
        sweep=8,
        chords=((0, 1), (0.26, 0.96), (1, 0.32)),
        dihedral=6,
        thick=0.15,
        tail=0.42,
        tail_aspect=4.2,
        tail_sweep=14,
        fins=3,
        fin_out=5.0,
        fin_aspect=1.5,
        engines="wing",
        pod=(4.2, 0.75),
        gear="none",
        leg=0,
        extras=("sea wings",),
    ),
    "Short_S23": Look(
        "hull",
        length=26.6,
        width=3.05,
        depth=4.9,
        nose=0.35,
        cabin=(0.16, 0.58),
        wing=0.45,
        sweep=5,
        chords=((0, 1), (0.22, 0.97), (0.9, 0.45), (1, 0.28)),
        dihedral=3,
        thick=0.15,
        tail=0.48,
        tail_sweep=14,
        fin_area=17,
        fin_sweep=34,
        engines="wing",
        pod=(3.2, 0.68),
        gear="none",
        leg=0,
        extras=("floats",),
    ),
    # Fast jets
    "f16": replace(
        JET,
        length=14.4,
        width=1.5,
        depth=1.7,
        nose=0.51,
        cabin=(0.27, 0.62),
        canopy=(0.16, 0.42, 0.95, 0.72),
        wing=0.0,
        sweep=40,
        chords=((0, 1), (1, 0.23)),
        tail=0.0,
        fin_sweep=47,
        extras=("strakes", "chin"),
    ),
    "f15": replace(
        JET,
        length=18.9,
        width=1.7,
        depth=1.9,
        nose=0.55,
        cabin=(0.25, 0.5),
        canopy=(0.19, 0.38, 1.0, 0.8),
        wing=0.25,
        sweep=45,
        chords=((0, 1), (1, 0.25)),
        dihedral=-1,
        tail_area=11.1,
        tail_sweep=50,
        tail=0.05,
        fin_area=11.6,
        fin_aspect=1.6,
        fins=2,
        fin_out=1.77,
        fin_sweep=37,
        ducts=(0.34, 0.97, 1.0, 1.55, 0.0),
    ),
    "f22": replace(
        JET,
        length=18.5,
        width=1.9,
        depth=1.9,
        nose=0.56,
        cabin=(0.25, 0.5),
        canopy=(0.15, 0.35, 1.05, 0.7),
        wing=0.1,
        sweep=42,
        chords=((0, 1), (1, 0.17)),
        tail_area=12.6,
        tail_sweep=42,
        tail_aspect=2.4,
        tail=0.05,
        fin_area=16.5,
        fin_aspect=1.0,
        fins=2,
        fin_out=1.95,
        cant=27,
        fin_sweep=23,
        ducts=(0.30, 0.94, 1.25, 1.3, 0.0),
    ),
    "f104": replace(
        JET,
        length=16.4,
        width=1.45,
        depth=1.55,
        nose=0.49,
        cabin=(0.30, 0.6),
        canopy=(0.24, 0.42, 0.8, 0.52),
        wing=0.05,
        sweep=27,
        chords=((0, 1), (1, 0.38)),
        dihedral=-10,
        tail=2,
        tail_sweep=22,
        fin_area=4.2,
        fin_aspect=0.85,
        fin_sweep=40,
        ducts=(0.42, 0.78, 0.36, 0.95, 0.0),
    ),
    "F4N": replace(
        JET,
        length=17.7,
        width=1.7,
        depth=1.9,
        nose=0.52,
        cabin=(0.24, 0.5),
        canopy=(0.17, 0.41, 0.95, 0.6),
        wing=-0.34,
        sweep=51,
        chords=((0, 1), (1, 0.17)),
        bend=(0.7, 12),
        tail=0.12,
        tail_sweep=42,
        tail_dihedral=-23,
        fin_area=7.0,
        fin_aspect=0.7,
        fin_sweep=60,
        ducts=(0.33, 0.86, 0.75, 1.35, 0.0),
    ),
    "F80C": replace(
        JET,
        length=10.4,
        width=1.35,
        depth=1.6,
        nose=0.47,
        cabin=(0.22, 0.6),
        canopy=(0.23, 0.50, 0.74, 0.58),
        wing=-0.28,
        sweep=9,
        chords=((0, 1), (1, 0.37)),
        dihedral=4,
        thick=0.12,
        tail=0.36,
        tail_aspect=4.2,
        tail_sweep=14,
        fin_aspect=1.5,
        fin_sweep=36,
        ducts=(0.34, 0.6, 0.24, 0.62, -0.15),
        leg=0.36,
    ),
    "A4": replace(
        JET,
        length=11.6,
        width=1.45,
        depth=1.7,
        nose=0.50,
        cabin=(0.24, 0.6),
        canopy=(0.17, 0.35, 0.8, 0.62),
        wing=-0.42,
        sweep=41,
        chords=((0, 1), (1, 0.23)),
        dihedral=2.5,
        tail=1.22,
        fin_sweep=46,
        fin_aspect=1.3,
        fin_area=4.4,
        ducts=(0.33, 0.72, 0.42, 0.85, 0.15),
        leg=0.75,
    ),
    "T37": replace(
        JET,
        body="tandem",
        length=8.8,
        width=1.5,
        depth=1.35,
        nose=0.42,
        cabin=(0.24, 0.6),
        canopy=(0.17, 0.52, 1.25, 0.62),
        wing=-0.32,
        sweep=2,
        chords=((0, 1), (1, 0.68)),
        dihedral=3,
        thick=0.14,
        tail=1.35,
        tail_aspect=4.4,
        tail_sweep=12,
        fin_sweep=30,
        fin_aspect=1.3,
        engines="roots",
        pod=(3.2, 0.34),
        leg=0.3,
    ),
    "T38": replace(
        JET,
        length=13.8,
        width=1.35,
        depth=1.45,
        nose=0.60,
        cabin=(0.28, 0.6),
        canopy=(0.20, 0.45, 0.75, 0.6),
        wing=-0.34,
        sweep=32,
        chords=((0, 1), (1, 0.2)),
        tail=-0.1,
        tail_sweep=33,
        fin_sweep=36,
        fin_area=3.9,
        ducts=(0.42, 0.92, 0.42, 0.85, -0.05),
    ),
    # Propellers of the 1940s
    "p51d": Look(
        "tandem",
        length=9.7,
        width=0.95,
        depth=1.5,
        nose=0.31,
        cabin=(0.28, 0.6),
        canopy=(0.31, 0.56, 0.7, 0.62),
        sweep=4,
        chords=((0, 1), (1, 0.46)),
        dihedral=5,
        tail=0.18,
        fin_area=2.0,
        fin_aspect=1.6,
        fin_sweep=22,
        gear="tail",
        leg=0.6,
        extras=("scoop",),
    ),
    "B17": Look(
        "liner",
        length=22.2,
        width=2.3,
        depth=2.55,
        nose=0.33,
        cabin=(0.20, 0.52),
        canopy=(0.15, 0.29, 1.3, 0.75),
        sweep=8,
        chords=((0, 1), (1, 0.4)),
        dihedral=4.5,
        thick=0.15,
        tail=0.16,
        tail_area=34,
        tail_aspect=5,
        fin_area=19,
        fin_aspect=1.0,
        fin_sweep=48,
        engines="wing",
        pod=(3.0, 0.72),
        gear="tail",
        leg=0.42,
        extras=("glass nose", "no windows"),
    ),
    # Early aircraft
    "Camel": Look(
        "open",
        length=5.5,
        width=0.85,
        depth=1.0,
        nose=0.22,
        cabin=(0.20, 0.45),
        levels=((0.92, 1.0), (-0.42, 0.97)),
        chords=((0, 1), (0.93, 1), (1, 0.7)),
        dihedral=2,
        thick=0.06,
        tail=0.1,
        tail_aspect=3,
        fin_area=1.0,
        fin_sweep=20,
        gear="tail",
        extras=("cockpit",),
    ),
    "dr1": Look(
        "open",
        length=5.3,
        width=0.8,
        depth=0.95,
        nose=0.24,
        cabin=(0.20, 0.45),
        levels=((0.92, 1.0), (0.05, 0.87), (-0.80, 0.80)),
        chords=((0, 1), (0.94, 1), (1, 0.75)),
        dihedral=0,
        thick=0.09,
        tail=0.2,
        tail_area=2.4,
        tail_aspect=2.6,
        tail_sweep=36,
        fin_area=0.9,
        fin_sweep=24,
        gear="tail",
        extras=("cockpit",),
    ),
    # Research and space
    "X15": replace(
        JET,
        length=15.0,
        width=1.45,
        depth=1.45,
        nose=0.57,
        cabin=(0.24, 0.5),
        canopy=(0.15, 0.27, 0.75, 0.34),
        wing=0.0,
        sweep=37,
        chords=((0, 1), (1, 0.2)),
        tail=0.0,
        tail_area=10.7,
        tail_aspect=2.8,
        tail_sweep=50,
        tail_dihedral=-15,
        fin_area=4.4,
        fin_aspect=0.62,
        fin_sweep=30,
        ducts=(0.30, 0.98, 0.42, 0.55, -0.05),
        gear="skids",
        extras=("lower fin", "fairings"),
    ),
    "XB-70": replace(
        JET,
        length=56.0,
        width=2.7,
        depth=3.0,
        nose=0.66,
        cabin=(0.20, 0.45),
        canopy=(0.085, 0.24, 2.0, 1.0),
        root=0.36,
        wing=0.2,
        sweep=65.6,
        chords=((0, 1), (1, 0.02)),
        bend=(0.62, -25),
        thick=0.022,
        tail=-1,
        fin_area=43,
        fin_aspect=1.0,
        fins=2,
        fin_out=4.6,
        fin_sweep=52,
        engines="box",
        leg=1.2,
        extras=("canard",),
    ),
    "Shuttle": Look(
        "orbiter",
        length=32.8,
        width=5.4,
        depth=5.8,
        nose=0.65,
        cabin=(0.24, 0.9),
        root=0.30,
        wing=-0.42,
        chords=((0, 1), (0.36, 0.60), (1, 0.22)),
        edges=(0, 0.40, 0.70),
        dihedral=3.5,
        thick=0.06,
        tail=-1,
        fin_area=38.4,
        fin_aspect=1.6,
        fin_sweep=45,
        engines="none",
        leg=0.32,
        extras=("orbiter",),
    ),
}


# Building ---------------------------------------------------------------------------------------


class _Aeroplane:
    """Builds everything that flies on wings. Each method adds one kind of part to the mesh."""

    def __init__(self, numbers, look):
        self.numbers, self.look = numbers, look
        span, chord = numbers.wing()
        area = look.area or numbers.area
        if not 0.25 < area / (span * chord) < 4:  # one of the two is a slip in the file
            area = span * chord
        self.span, self.area = span, area
        self.mesh = _Mesh(max(span, look.length) / 2)
        self.nose = -look.nose * look.length
        self.tyre = look.tyre or 0.055 * look.length**0.6
        self.wheels = self.find_wheels()
        lows = [wheel[2] for wheel in self.wheels] or [c[2] for c in numbers.contacts]
        # The body stands on its wheels, so that they meet the ground when the flight says so.
        stand = min(lows) + (look.leg + 0.5) * look.depth if lows else 0.0
        self.base = stand if look.gear == "belly" else max(-0.3 * look.depth, stand)
        self.lay_out_wing()

    def at(self, share):
        """The distance behind the centre of gravity of a place in the body."""
        return self.nose + share * self.look.length

    def find_wheels(self):
        """The lowest pair of wheels among the contact points, and the one at the nose or tail."""
        look = self.look
        rolling = [c for c in self.numbers.contacts if c[4] and "PROP" not in c[4]]
        if look.gear == "none" or not rolling:
            return []
        low = min(c[2] for c in rolling)
        if look.gear == "belly":
            return [(0.0, 0.0, low, False)]
        edge = 0.015 * self.span
        wheels = [
            (x, math.copysign(look.track / 2, y) if look.track else y, z, folds)
            for x, y, z, folds, _ in rolling
            if abs(y) > edge and z <= 0.8 * low
        ]
        middle = [c[:4] for c in rolling if abs(c[1]) <= edge]
        if look.gear == "tail":
            return wheels + sorted(middle, key=lambda c: (-c[0], c[2]))[:1]
        return wheels + sorted(c for c in middle if c[2] <= 0.5 * low)[:1]

    def lay_out_wing(self):
        look = self.look
        shares, chords = zip(*look.chords)
        across = np.linspace(0, 1, 101)
        chord = np.interp(across, shares, chords)
        whole = float(np.trapezoid(chord, across))
        levels = sum(share for _, share in look.levels) or 1.0
        self.chord = self.area / (self.span * levels * whole)
        lean = self.span / 2 * math.tan(math.radians(look.sweep))
        self.edges = [edge * self.chord for edge in look.edges] or [s * lean for s in shares]
        if look.quarter_sweep:
            self.edges = [s * lean + 0.25 * self.chord * (1 - c) for s, c in zip(shares, chords)]
        edge = np.interp(across, shares, self.edges)
        mean = self.chord * float(np.trapezoid(chord**2, across)) / whole
        quarter = float(np.trapezoid(chord * edge, across)) / whole + mean / 4
        lift = self.numbers.lift_x if abs(self.numbers.lift_x) < 0.3 * mean else 0.0
        self.front = self.at(look.root) if look.root else lift - quarter

    def wing_at(self, y, level=None):
        """The leading edge, the height and the chord of the wing at a distance from the middle."""
        look, half = self.look, self.span / 2
        share = min(1.0, abs(y) / half)
        shares, chords = zip(*look.chords)
        x = self.front + float(np.interp(share, shares, self.edges))
        z = self.base + look.wing * look.depth if level is None else level
        z += abs(y) * math.tan(math.radians(look.dihedral))
        if look.bend and share > look.bend[0]:
            slope = math.tan(math.radians(look.bend[1])) - math.tan(math.radians(look.dihedral))
            z += (share - look.bend[0]) * half * slope
        return x, z, self.chord * float(np.interp(share, shares, chords))

    def body(self):
        look = self.look
        (angles, square, front, side, band), *stations = BODIES[look.body]
        rings, windows = [], []
        if "no windows" in look.extras:
            side = set()
        if look.hump:
            front = set()  # the cockpit is on the upper deck
        for zone, half, low, high, glass in stations:
            x = self.at(float(np.interp(zone, range(4), (0, *look.cabin, 1))))
            low, high = self.base + low * look.depth, self.base + high * look.depth
            rings.append(_ring(x, half * look.width / 2, low, high, angles, square))
            windows.append({"front": front, "side": side}.get(glass, set()))
        if "glass nose" in look.extras:
            windows[0] = range(len(angles))
        turns = [*angles[1:], angles[0] + 360]
        heights = [math.sin(math.radians((a + b) / 2)) for a, b in zip(angles, turns)]
        belly = DARK if look.body == "orbiter" else METAL

        def colour(k, i):
            if i in windows[k]:
                return GLASS
            if belly == DARK and heights[i] < -0.5:
                return DARK
            if i in band:
                return TRIM
            return LIGHT_SKIN if heights[i] > 0.6 else METAL if heights[i] < -0.6 else SKIN

        blunt = look.body in ("open", "orbiter")
        tail = DARK if look.engines == "inside" or look.body == "orbiter" else SKIN
        self.mesh.loft(rings, colour, DARK if blunt else SKIN, tail)
        self.nose_z = _middle(rings[0])[2]
        if look.canopy:
            self.bubble(*look.canopy, CANOPY, lambda k: GLASS)
        if look.hump:
            self.bubble(*look.hump, DECK, lambda k: GLASS if k == 1 else LIGHT_SKIN)

    def bubble(self, start, end, width, tall, outline, colour):
        """A canopy or an upper deck: half a body on top of the other."""
        look = self.look
        low = self.base + 0.12 * look.depth
        high = self.base + 0.42 * look.depth + tall - low
        rings = [
            _ring(
                self.at(start + share * (end - start)),
                half * width / 2,
                low - rise * high,
                low + rise * high,
                (0, 48, 90, 132, 180),
                2.2,
            )
            for share, half, rise in outline
        ]
        self.mesh.loft(rings, lambda k, i: colour(k) if i < 4 else None)

    def wings(self):
        look, mesh = self.look, self.mesh
        shares = [share for share, _ in look.chords]
        if look.bend:
            shares = sorted({*shares, look.bend[0]})
        levels = look.levels or ((None, 1.0),)
        top = max((level or 0.0) for level, _ in levels)
        self.decks = []
        for level, reach in levels:
            back = 0.28 * (top - level) if level is not None else 0.0  # the lower wing stands aft
            for sign in (-1, 1):
                sections = []
                for share in shares:
                    y = sign * share * self.span / 2 * reach
                    x, z, chord = self.wing_at(share * self.span / 2, level)
                    sections.append((x + back, y, z, chord, look.thick * chord))
                mesh.part = "wing"
                mesh.surface(sections, (0, 0, 1), LIGHT_SKIN, SKIN, TRIM)
                mesh.part = ""
            self.decks.append((level, reach, back))
        if look.struts:
            for sign in (-1, 1):
                x, z, chord = self.wing_at(0.26 * self.span)
                foot = x + 0.25 * chord, sign * 0.44 * look.width, self.base - 0.42 * look.depth
                head = x + 0.35 * chord, sign * 0.26 * self.span, z
                mesh.tube(foot, head, 0.05, METAL, 3)
        for (low, less, aft), (high, _, fore) in zip(self.decks[1:], self.decks):
            for sign in (-1, 1):
                for share in (0.10, 0.66):
                    y = share * self.span / 2 * less
                    x, foot, chord = self.wing_at(y, low)
                    head = self.wing_at(y, high)[1]
                    for place in (0.12, 0.66):
                        a = (x + aft + place * chord, sign * y, foot)
                        b = (x + fore + place * chord, sign * y, head)
                        mesh.tube(a, b, 0.028, METAL, 3)

    def tail(self):
        """The fins and the tailplane, which can sit on the body, up the fin or on top of it."""
        look, numbers = self.look, self.numbers

        def sensible(value, least, most, share):
            return value if least < value / self.area < most else share * self.area

        area = look.fin_area or sensible(numbers.fin_area, 0.05, 0.35, 0.11)
        high = math.sqrt(area / look.fins * look.fin_aspect)
        root = 2 * area / look.fins / high / 1.42
        lean = high * math.tan(math.radians(look.fin_sweep))
        end, z = self.at(0.985), self.base + 0.2 * look.depth
        if "booms" in look.extras:
            end = self.numbers.tail_arm + 0.6 * root
        places = {1: (0.0,), 2: (-look.fin_out, look.fin_out)}.get(
            look.fins, (-look.fin_out, 0.0, look.fin_out)
        )
        for y in places:
            out = math.copysign(math.tan(math.radians(look.cant)) * high, y) if y else 0.0
            self.fin(end - root, y, z, root, high, lean, out)
        if look.tail <= -1:
            return
        area = look.tail_area or sensible(numbers.tail_area, 0.08, 0.45, 0.2)
        span = math.sqrt(area * look.tail_aspect)
        chord = 2 * area / span / 1.55
        up = max(0.0, look.tail - 1) * high
        x = end - chord
        z = z + up if look.tail >= 1 else self.base + look.tail * look.depth
        x += up / high * lean * 0.9
        for sign in (-1, 1):
            tip = span / 2 * math.tan(math.radians(look.tail_sweep))
            rise = span / 2 * math.tan(math.radians(look.tail_dihedral))
            self.mesh.surface(
                [
                    (x, 0.0, z, chord, 0.09 * chord),
                    (x + tip, sign * span / 2, z + rise, 0.55 * chord, 0.05 * chord),
                ],
                (0, 0, 1),
                LIGHT_SKIN,
                SKIN,
            )

    def fin(self, x, y, z, chord, high, lean, out=0.0):
        self.mesh.surface(
            [
                (x, y, z, chord, 0.09 * chord),
                (x + lean, y + out, z + high, 0.42 * chord, 0.04 * chord),
            ],
            (0, 1, 0),
            TRIM,
        )

    def engines(self):
        look, numbers = self.look, self.numbers
        kind, (long, wide) = look.engines, look.pod
        outs = look.outs or sorted({round(abs(e[1]), 2) for e in numbers.engines})
        first = numbers.engines[0] if numbers.engines else (0, 0, 0, 0.0, 2)
        reach = first[3] / 2 if 0.02 * self.span < first[3] < 0.6 * self.span else 0.12 * self.span
        self.blades = reach, max(2, first[4])
        if kind == "nose":
            self.propeller(self.nose, 0.0, self.nose_z, 0.17 * look.width, 0)
        elif kind == "wing":
            for number, out in enumerate(outs):
                for sign in (-1, 1):
                    engine = len(outs) - 1 - number if sign < 0 else len(outs) + number
                    self.nacelle(sign * out, long, wide, engine)
        elif kind in ("pods", "rear"):
            for out in outs:
                for sign in (-1, 1):
                    self.pod(sign * out, long, wide, kind == "rear")
        elif kind == "roots":
            for sign in (-1, 1):
                x, z, chord = self.wing_at(look.width / 2)
                y = sign * (look.width / 2 + 0.55 * wide)
                rings = [(x - 0.12 * chord, 0.8), (x + 0.4 * chord, 1.1), (x + 1.25 * chord, 0.7)]
                self.barrel(rings, y, z + 0.3 * wide, wide, DARK, DARK)
        elif kind == "box":
            self.boxes(outs if look.outs else ())
        elif kind == "inside" and len(outs) + (outs[:1] != [0.0]) > 1:
            for sign in (-1, 1):
                r = 0.27 * look.depth
                self.mesh.tube(
                    (self.at(0.94), sign * 1.05 * r, self.base),
                    (self.at(1.02), sign * 1.05 * r, self.base),
                    r,
                    METAL,
                    8,
                    0.8,
                    (None, DARK),
                )
        if look.ducts:
            start, end, wide, tall, up = look.ducts
            for sign in (-1, 1):
                inner, outer = sign * 0.30 * look.width, sign * (0.42 * look.width + wide)
                close = 0.9 * outer if end > 0.9 else sign * 0.46 * look.width
                z = self.base + up * look.depth
                self.mesh.box(
                    (self.at(start), self.at(end)),
                    sorted((inner, outer)),
                    (z - tall / 2, z + tall / 2),
                    SKIN,
                    SKIN if "fairings" in look.extras else DARK,
                    DARK if end > 0.9 else SKIN,
                    (sorted((inner, close)), (z - 0.36 * tall, z + 0.4 * tall)),
                )

    def propeller(self, x, y, z, hub, engine):
        """A spinner with the disc behind its tip."""
        reach, blades = self.blades
        self.mesh.tube((x, y, z), (x - 1.6 * hub, y, z), hub, METAL, 6, 0.25, (None, METAL))
        self.mesh.disc((x - 0.5 * hub, y, z), (1.0, 0.0, 0.0), reach, blades, engine)

    def barrel(self, stations, y, z, radius, front, back, sides=8, colour=SKIN):
        turns = [(i + 0.5) * 360 / sides for i in range(sides)]
        rings = [
            [
                (x, y + p, z + q)
                for x, p, q in _ring(x, r * radius, -r * radius, r * radius, turns, 2)
            ]
            for x, r in stations
        ]
        self.mesh.loft(rings, colour, front, back)

    def nacelle(self, y, long, wide, engine):
        """A propeller engine on the front of the wing."""
        x, z, chord = self.wing_at(y)
        x -= 0.52 * long
        z -= 0.25 * wide if self.look.wing > 0 else -0.1 * wide
        booms = "booms" in self.look.extras
        end = self.numbers.tail_arm + 1.0 if booms else x + long + 0.1 * chord
        stations = [(x, 0.62), (x + 0.22 * long, 1.0), (x + 0.62 * long, 0.95), (end, 0.25)]
        self.barrel(stations, y, z, wide, DARK, SKIN)
        self.propeller(x, y, z, 0.32 * wide, engine)

    def pod(self, y, long, wide, rear):
        """A jet engine under the wing, or beside the tail of the body."""
        look = self.look
        if rear:
            x, z, chord = self.at(0.70), self.base + 0.2 * look.depth, 0.6 * long
            y = math.copysign(max(abs(y), look.width / 2 + 1.05 * wide), y)
            root = (x + 0.25 * long, math.copysign(0.3 * look.width, y), z)
            self.mesh.surface(
                [(*root, chord, 0.12 * chord), (x + 0.3 * long, y, z, chord, 0.12 * chord)],
                (0, 0, 1),
                SKIN,
            )
        else:
            x, z, chord = self.wing_at(y)
            under = z
            x -= 0.62 * long
            z -= 1.18 * wide
            self.mesh.surface(
                [
                    (x + 0.3 * long, y, z, 0.7 * long, 0.05 * long),
                    (x + 0.62 * long, y, under, 0.6 * chord, 0.04 * chord),
                ],
                (0, 1, 0),
                SKIN,
            )
        sides = 6 if len(self.numbers.engines) > 3 else 8
        stations = [(x, 0.92), (x + 0.3 * long, 1.0), (x + 0.72 * long, 0.86), (x + long, 0.5)]
        self.barrel(stations, y, z, wide, DARK, DARK, sides, lambda k, i: METAL if k == 2 else TRIM)

    def boxes(self, outs):
        """The square engine housings under a delta wing."""
        z = self.wing_at(0)[1]
        if outs:
            for sign in (-1, 1):
                y = sorted((sign * (outs[0] - 1.35), sign * (outs[0] + 1.35)))
                self.mesh.box(
                    (self.at(0.55), self.at(0.76)), y, (z - 1.9, z + 0.1), METAL, DARK, DARK
                )
        else:
            self.mesh.box(
                (self.at(0.50), self.at(0.985)),
                (-1.9, 1.9),
                (z - 2.2, z),
                METAL,
                DARK,
                DARK,
                ((-5.0, 5.0), (z - 2.1, z)),
            )

    def gear(self):
        look, mesh = self.look, self.mesh
        for x, y, z, folds in self.wheels:
            x = min(max(x, self.at(0.1)), self.at(0.97))
            mesh.part = "gear" if folds and look.gear != "belly" else ""
            main = abs(y) > 0.015 * self.span or look.gear == "belly"
            size = self.tyre if main else 0.72 * self.tyre
            broad = 0.36 * size
            hub = z + size
            if look.gear != "belly":
                if abs(y) > 0.8 * look.width and (look.wing < 0 or look.gear == "nacelles"):
                    top = self.wing_at(y)[1] if not look.levels else self.base - 0.4 * look.depth
                    head = (x, y if not look.levels else 0.35 * look.width * (y / abs(y)), top)
                else:
                    head = (x, 0.6 * y, self.base - 0.3 * look.depth)
                mesh.tube((x, y, hub), head, 0.028 * look.length**0.6, METAL, 3)
            if look.gear == "skids" and main:
                ski = 0.05 * look.length
                mesh.box((x - ski, x + ski), (y - broad, y + broad), (z, z + 0.4 * size), DARK)
            else:
                turns = [2 * math.pi * i / 8 for i in range(8)]
                rings = [
                    [(x + size * math.cos(t), side, hub + size * math.sin(t)) for t in turns]
                    for side in (y - broad, y + broad)
                ]
                mesh.loft(rings, DARK, DARK, DARK)
            mesh.part = ""

    def extras(self):
        look, mesh, half = self.look, self.mesh, self.span / 2
        for name in look.extras:
            if name == "tip tanks":
                x, z, chord = self.wing_at(half)
                r = 0.17 * self.chord
                stations = [(-0.75, 0.12), (-0.3, 0.85), (0.6, 1.0), (1.5, 0.1)]
                for y in (-half, half):
                    places = [(x + share * chord, size) for share, size in stations]
                    self.barrel(places, y * (1 - r / half), z, r, SKIN, SKIN, 6, TRIM)
            elif name == "winglets":
                x, z, chord = self.wing_at(half)
                high = 0.055 * self.span
                for sign in (-1, 1):
                    mesh.surface(
                        [
                            (x, sign * half, z, chord, 0.06 * chord),
                            (
                                x + 0.6 * high + 0.4 * chord,
                                sign * half,
                                z + high,
                                0.4 * chord,
                                0.02,
                            ),
                        ],
                        (0, 1, 0),
                        TRIM,
                    )
            elif name == "tail engine":
                long, wide = look.pod
                z = self.base + 0.5 * look.depth + 0.85 * wide
                x = self.at(0.80)
                stations = [(x, 0.95), (x + 0.4 * long, 1.0), (x + 1.45 * long, 0.55)]
                self.barrel(stations, 0.0, z, wide, DARK, DARK)
            elif name == "strakes":
                for sign in (-1, 1):
                    x, z, chord = self.wing_at(0)
                    side = sign * look.width / 2
                    mesh.face(
                        (
                            (x - 0.55 * chord, 0.6 * side, z),
                            (x + 0.42 * chord, 2.1 * side, z),
                            (x + 0.5 * chord, 0.6 * side, z),
                        ),
                        LIGHT_SKIN,
                    )
            elif name == "chin":
                low = self.base - 0.5 * look.depth
                mesh.box(
                    (self.at(0.30), self.at(0.80)),
                    (-0.38 * look.width, 0.38 * look.width),
                    (low - 0.42, low + 0.3),
                    METAL,
                    DARK,
                    METAL,
                    ((-0.3 * look.width, 0.3 * look.width), (low + 0.05, low + 0.3)),
                )
            elif name == "scoop":
                low = self.base - 0.46 * look.depth
                mesh.box(
                    (self.at(0.42), self.at(0.70)),
                    (-0.26 * look.width, 0.26 * look.width),
                    (low - 0.42, low + 0.2),
                    METAL,
                    DARK,
                    DARK,
                    ((-0.2 * look.width, 0.2 * look.width), (low - 0.1, low + 0.3)),
                )
            elif name == "sea wings":
                low = self.base - 0.34 * look.depth
                for sign in (-1, 1):
                    mesh.surface(
                        [
                            (self.at(0.36), 0.0, low, 5.0, 0.8),
                            (self.at(0.375), sign * 1.6 * look.width, low + 0.3, 3.8, 0.5),
                        ],
                        (0, 0, 1),
                        SKIN,
                        METAL,
                    )
            elif name == "floats":
                for sign in (-1, 1):
                    y = sign * 0.78 * half
                    x, z, chord = self.wing_at(y)
                    low = self.base - 0.16 * look.depth
                    stations = [(x - 0.9, 0.2), (x + 0.6, 1.0), (x + 2.0, 0.9), (x + 3.6, 0.15)]
                    self.barrel(stations, y, low, 0.55, SKIN, SKIN, 6)
                    for aft in (0.8, 1.8):
                        mesh.tube((x + aft, y, low), (x + aft, y, z), 0.06, METAL, 3)
            elif name == "canard":
                z = self.base + 0.40 * look.depth
                for sign in (-1, 1):
                    mesh.surface(
                        [
                            (self.at(0.235), 0.0, z, 6.3, 0.2),
                            (self.at(0.235) + 2.7, sign * 4.4, z, 2.6, 0.1),
                        ],
                        (0, 0, 1),
                        LIGHT_SKIN,
                        SKIN,
                    )
            elif name == "lower fin":
                self.fin(self.at(0.985) - 2.9, 0.0, self.base - 0.3 * look.depth, 2.9, -1.35, 0.8)
            elif name == "cockpit":
                x, z = self.at(0.40), self.base + 0.475 * look.depth
                hole = [
                    (x + 0.36 * math.cos(t), 0.26 * math.sin(t), z)
                    for t in (math.pi * i / 4 for i in range(8))
                ]
                mesh.face(hole, DARK, (x, 0.0, z - 1))
            elif name == "orbiter":
                x, z = self.at(0.86), self.base + 0.40 * look.depth
                for sign in (-1, 1):
                    self.barrel(
                        [(x - 0.6, 0.3), (x + 1.4, 0.9), (x + 4.8, 1.0)],
                        sign * 0.33 * look.width,
                        z,
                        1.25,
                        SKIN,
                        METAL,
                        6,
                    )
                for y, up in ((0.0, 0.20), (-1.25, -0.16), (1.25, -0.16)):
                    at = self.base + up * look.depth
                    mesh.tube(
                        (self.at(0.99), y, at),
                        (self.at(1.055), y, at),
                        0.7,
                        METAL,
                        8,
                        1.5,
                        (None, DARK),
                    )

    def build(self):
        self.body()
        self.wings()
        self.tail()
        self.engines()
        self.gear()
        self.extras()
        return self.mesh


def _flyer(numbers):
    """The Wright Flyer: two wings, the elevator in front, twin rudders and two pushers behind."""
    mesh, half, gap = _Mesh(6.0), numbers.span / 2, 0.94
    chord = numbers.area / 2 / numbers.span
    front, middle = -0.42 * chord, -0.35

    def deck(x, half, z, chord, droop, colour):
        for sign in (-1, 1):
            sections = [
                (x + share * chord, sign * out * half, z - out * droop, wide * chord, 0.05 * chord)
                for share, out, wide in ((0.0, 0.0, 1.0), (0.0, 0.94, 1.0), (0.2, 1.0, 0.6))
            ]
            mesh.surface(sections, (0, 0, 1), colour, SKIN)

    def rod(start, end, thick=0.025):
        for sign in (-1, 1):
            mesh.tube(*((x, sign * y, z) for x, y, z in (start, end)), thick, METAL, 3)

    mesh.part = "wing"
    for z in (middle + gap, middle - gap):
        deck(front, half, z, chord, 0.2, LIGHT_SKIN)
    mesh.part = ""
    for y in (0.6, 1.8, 3.0, 4.4, 5.8):
        droop = 0.2 * y / half
        for share in (0.06, 0.7):
            x = front + share * chord
            rod((x, y, middle - gap - droop), (x, y, middle + gap - droop))
    keel = middle - gap - 0.25
    rod((-1.9, 0.55, keel), (1.6, 0.55, keel), 0.05)
    rod((-3.0, 0.55, middle + 0.1), (-1.9, 0.55, keel), 0.04)
    rod((front, 0.55, middle + gap), (-3.0, 0.55, middle + 0.1), 0.03)
    rod((front + chord, 0.3, middle - 0.5), (2.6, 0.3, middle - 0.5))
    rod((front + chord, 0.3, middle + 0.55), (2.6, 0.3, middle + 0.55))
    shaft = front + chord + 0.35
    rod((shaft - 0.35, 1.53, middle + 0.12), (shaft + 0.05, 1.53, middle + 0.12), 0.05)
    for sign in (-1, 1):
        rudder = [(2.3, sign * 0.3, z, 0.75, 0.03) for z in (middle - 0.65, middle + 0.75)]
        mesh.surface(rudder, (0, 1, 0), TRIM)
        mesh.disc((shaft, sign * 1.53, middle + 0.12), (1.0, 0.0, 0.0), 1.3, 2, 0)
    for z in (middle - 0.05, middle + 0.55):
        deck(-3.3, 1.8, z, 0.75, 0.0, TRIM)
    floor = middle - gap + 0.05
    mesh.box((front + 0.5, front + 1.2), (0.1, 0.7), (floor, floor + 0.45), DARK)  # the engine
    mesh.box((front + 0.3, front + 1.9), (-0.75, -0.3), (floor, floor + 0.25), METAL)  # the pilot
    return mesh


def _lifting_body(numbers):
    """The X-24B: a flat belly, a pointed double delta and three fins, with hardly a wing."""
    mesh, half = _Mesh(6.0), numbers.span / 2
    rings = [
        [
            (x, side * wide * half, low + rise * (high - low))
            for side, rise in (
                (0.72, 0.0),
                (1.0, 0.16),
                (0.74, 0.72),
                (0.28, 1.0),
                (-0.28, 1.0),
                (-0.74, 0.72),
                (-1.0, 0.16),
                (-0.72, 0.0),
            )
        ]
        for x, wide, low, high in (
            (-7.3, 0.03, -0.42, -0.30),
            (-5.9, 0.17, -0.62, 0.10),
            (-4.2, 0.32, -0.74, 0.62),
            (-2.0, 0.50, -0.80, 0.86),
            (1.2, 0.78, -0.80, 0.86),
            (4.0, 1.00, -0.55, 0.46),
        )
    ]
    mesh.part = "wing"
    mesh.loft(
        rings, lambda k, i: DARK if i == 7 else LIGHT_SKIN if 1 <= i <= 5 else SKIN, DARK, DARK
    )
    mesh.part = ""
    glass = [
        _ring(x, wide, 0.35 - high, 0.35 + high, (0, 45, 90, 135, 180), 2.2)
        for x, wide, high in (
            (-4.7, 0.12, 0.06),
            (-4.1, 0.36, 0.62),
            (-3.3, 0.42, 0.74),
            (-2.2, 0.2, 0.4),
        )
    ]
    mesh.loft(glass, lambda k, i: GLASS if i < 4 else None)
    for y, out, high in ((0.0, 0.0, 2.0), (-2.2, -0.75, 1.7), (2.2, 0.75, 1.7)):
        root, tip = (1.7, y, 0.25, 2.3, 0.2), (3.2, y + out, 0.25 + high, 1.0, 0.06)
        mesh.surface((root, tip), (0, 1, 0), TRIM)
    for y in (-0.55, 0.55):
        mesh.tube((3.8, y, 0.05), (4.3, y, 0.05), 0.3, METAL, 6, 1.2, (None, DARK))
    low = min((c[2] for c in numbers.contacts), default=-1.95)
    for x, y, size in ((-5.2, 0.0, 0.2), (1.5, -1.45, 0.3), (1.5, 1.45, 0.3)):
        mesh.tube((x, y, low + size), (x, y, -0.6), 0.09, METAL, 3)
        mesh.tube(
            (x, y - 0.1, low + size), (x, y + 0.1, low + size), size, DARK, 8, 1.0, (DARK, DARK)
        )
    return mesh


def _helicopter(numbers):
    """Two seats in a row, skids, a mast and the two rotors where the model has them."""
    mesh = _Mesh(8.0)
    rotors = sorted(numbers.engines, key=lambda engine: -engine[3])
    (x, _, hub, across, blades), tail = (*rotors, None)[:2]
    low = min((c[2] for c in numbers.contacts), default=hub - 4.0)
    z = 0.5 * (low + hub) - 0.45
    end = tail[0] if tail else x + 0.6 * across
    long = end - x
    stations = (
        (-0.46, 0.10, -0.35, -0.15, False),
        (-0.40, 0.30, -0.52, 0.02, True),
        (-0.24, 0.46, -0.62, 0.72, True),
        (-0.04, 0.48, -0.62, 0.98, False),
        (0.20, 0.46, -0.55, 0.80, False),
        (0.34, 0.20, -0.05, 0.50, False),
        (1.0, 0.10, 0.28, 0.52, False),
    )
    rings = [
        _ring(x + share * long, half, z + bottom, z + top, CABIN[0], 3.2)
        for share, half, bottom, top, _ in stations
    ]

    def colour(k, i):
        if stations[k][4] and i in CABIN[2]:
            return GLASS
        return LIGHT_SKIN if i == 3 else TRIM if i in CABIN[4] else SKIN

    mesh.loft(rings, colour, SKIN, SKIN)
    mesh.box((x - 0.55, x + 1.5), (-0.28, 0.28), (z + 0.7, z + 1.3), SKIN)
    mesh.tube((x, 0.0, z + 1.2), (x, 0.0, hub), 0.09, METAL, 4)
    fin = (end - 0.85, 0.0, z + 0.35, 1.0, 0.1), (end - 0.05, 0.0, z + 1.85, 0.6, 0.06)
    mesh.surface(fin, (0, 1, 0), TRIM)
    chord, half = numbers.chord or 0.5, numbers.span / 2
    for sign in (-1, 1):
        mesh.part = "wing"
        stub = (x - 0.1, 0.0, z + 0.1, 1.15 * chord, 0.07), (x, sign * half, z + 0.1, chord, 0.05)
        mesh.surface(stub, (0, 0, 1), LIGHT_SKIN)
        mesh.part = ""
        at, y = x + 0.62 * long, sign * 1.05
        plane = (at, 0.0, z + 0.32, 0.6, 0.05), (at, y, z + 0.32, 0.5, 0.04)
        mesh.surface(plane, (0, 0, 1), LIGHT_SKIN)
        mesh.tube((x - 1.9, y, low + 0.05), (x + 1.5, y, low + 0.05), 0.05, METAL, 4)
        for leg in (-1.1, 0.8):
            foot, hip = (x + leg, y, low + 0.05), (x + leg, 0.3 * sign, z - 0.5)
            mesh.tube(foot, hip, 0.045, METAL, 3)
    mesh.disc((x, 0.0, hub), (0.0, 0.0, 1.0), across / 2, blades, -1)
    if tail:
        mesh.disc(tail[:3], (0.0, 1.0, 0.0), tail[3] / 2, tail[4], -1)
    return mesh


def _multirotor(numbers):
    """A flat body with an arm, a motor and a propeller for each of the engines."""
    size = max((math.hypot(*motor[:2]) for motor in numbers.engines), default=0.0) or 1.0
    mesh = _Mesh(1.4 * size)
    turns = [math.pi * (i + 0.5) / 4 for i in range(8)]
    for low, high, colour in ((-0.12, -0.02, DARK), (0.02, 0.09, LIGHT_SKIN)):
        rings = [
            [(0.34 * size * math.cos(t), 0.34 * size * math.sin(t), z * size) for t in turns]
            for z in (low, high)
        ]
        mesh.loft(rings, colour, colour, colour)
    pack = [(size * a, size * b) for a, b in ((-0.16, 0.2), (-0.12, 0.12), (0.09, 0.22))]
    mesh.box(*pack, DARK)
    low = min((c[2] for c in numbers.contacts), default=-0.5 * size)
    for number, (x, y, z, across, blades) in enumerate(numbers.engines):
        colour = TRIM if x < 0 else LIGHT_SKIN  # so that the front can be told from the back
        mesh.tube((0.2 * x, 0.2 * y, 0.0), (x, y, 0.0), 0.055 * size, colour, 4)
        mesh.tube((x, y, -0.05 * size), (x, y, z), 0.085 * size, METAL, 6, 1.0, (METAL, METAL))
        mesh.tube((0.62 * x, 0.62 * y, 0.0), (0.7 * x, 0.7 * y, low), 0.03 * size, DARK, 3)
        reach = across / 2 or 0.4 * size
        mesh.disc((x, y, z + 0.02 * size), (0.0, 0.0, 1.0), reach, blades, number)
    return mesh


# The outline of an airship from nose to tail: how far along, and the radius as a share of the greatest.
HULL_LINE = (
    (0.0, 0.10),
    (0.03, 0.42),
    (0.10, 0.72),
    (0.22, 0.95),
    (0.38, 1.0),
    (0.56, 0.95),
    (0.74, 0.74),
    (0.90, 0.38),
    (1.0, 0.08),
)


def _balloon(numbers):
    """The sounding balloon at release: a spherical envelope and a suspended instrument package."""
    x, y, z, maximum, _ = numbers.cells[0] if numbers.cells else (0, 0, 0, 3.3782, 3.3782)
    # The model starts at two percent of its maximum gas volume. This is a fixed
    # release-size depiction; the simulation can expand the gas as the balloon climbs.
    radius = maximum * 0.02 ** (1 / 3)
    mesh = _Mesh(radius)
    turns = tuple(range(-90, 270, 30))
    rings = []
    for share in (-0.99, -0.87, -0.5, 0.0, 0.5, 0.87, 0.99):
        wide = radius * math.sqrt(1 - share * share)
        ring = _ring(x + share * radius, wide, z - wide, z + wide, turns, 2)
        rings.append([(a, b + y, c) for a, b, c in ring])
    mesh.part = "wing"  # lets the view measure the envelope's width and cast its shadow
    mesh.loft(rings, LIGHT_SKIN, SKIN, SKIN)
    mesh.part = ""
    bottom = z - radius
    mesh.tube((x, y, bottom), (x, y, bottom - 0.55), 0.012, DARK, 4)
    mesh.box((x - 0.10, x + 0.10), (y - 0.08, y + 0.08), (bottom - 0.73, bottom - 0.55), TRIM)
    return mesh


def _airship(numbers, key):
    """A gas envelope with three fins, the car below it and the engines where the model has them."""
    x, _, z, long, radius = numbers.cells[0] if numbers.cells else (0.0, 0.0, 0.0, 25.0, 5.0)
    mesh = _Mesh(long)
    # The gas cell only has the right volume; the ends of the envelope are contact points.
    ends = [c[0] for c in numbers.contacts if abs(c[2] - z) < 0.05 * radius]
    nose, end = min(ends, default=x - long), max(ends, default=x + long)
    if key == "ZLT-NT":
        end = nose + 75.0  # the file marks the engine, which sits a little before the end
    long = end - nose
    turns = (-8, 8, 38, 68, 112, 142, 172, 188, 218, 248, 292, 322)
    rings = [
        _ring(nose + share * long, wide * radius, z - wide * radius, z + wide * radius, turns, 2)
        for share, wide in HULL_LINE
    ]

    def colour(k, i):
        return TRIM if i in (0, 6) and 1 < k < 6 else LIGHT_SKIN if 0 < i < 6 else SKIN

    mesh.part = "wing"
    mesh.loft(rings, colour, METAL, METAL)
    mesh.part = ""
    for angle in (90, 210, 330) if key == "ZLT-NT" else (0, 180, 270):
        up, across = math.sin(math.radians(angle)), math.cos(math.radians(angle))
        at, chord = nose + 0.74 * long, 0.13 * long
        fin = [
            (at + aft * chord, r * radius * across, z + r * radius * up, wide * chord, 0.05 * chord)
            for aft, r, wide in ((0.0, 0.5, 1.0), (0.35, 1.28, 0.72))
        ]
        mesh.surface(fin, (0, -up, across), TRIM)
    low = min((c[2] for c in numbers.contacts), default=z - 1.5 * radius)
    if key == "Submarine_Scout":
        _open_car(mesh, numbers, z, radius, low)
    else:
        _cabin_car(mesh, numbers, nose + 0.29 * long, z - 0.9 * radius, low, 0.14 * long)
    for number, (ex, ey, ez, across, blades) in enumerate(numbers.engines):
        reach, behind = across / 2 or 0.12 * radius, ex > nose + 0.4 * long
        sideways = behind and abs(ey) > 0.5
        axis = (0.0, 1.0, 0.0) if sideways else (1.0, 0.0, 0.0)
        mesh.disc((ex, ey, ez), axis, reach, blades, number)
        if abs(ey) > 0.5 * radius:
            mesh.tube((ex - 0.3, ey, ez), (ex + 2.6, ey, ez), 0.5, METAL, 6, 0.6, (METAL, METAL))
            mesh.tube((ex + 1.2, ey, ez), (ex + 1.2, 0.7 * ey, ez), 0.18, METAL, 4)
    return mesh


def _cabin_car(mesh, numbers, x, top, low, long):
    """A closed cabin that hangs directly from the envelope, with a wheel below."""
    deep = 0.62 * (top - low)
    rings = [
        _ring(
            x + share * long - 0.45 * long,
            0.42 * deep * wide,
            top - deep * down,
            top + 0.1 * deep,
            CABIN[0],
            3,
        )
        for share, wide, down in (
            (0.0, 0.5, 0.7),
            (0.12, 0.95, 1.0),
            (0.8, 1.0, 1.0),
            (1.0, 0.6, 0.7),
        )
    ]
    mesh.loft(rings, lambda k, i: GLASS if i in CABIN[2 + (k == 1)] else SKIN, GLASS, SKIN)
    mesh.tube((x, 0.0, low + 0.4), (x, 0.0, top - deep), 0.12, METAL, 3)
    mesh.tube((x, -0.15, low + 0.4), (x, 0.15, low + 0.4), 0.4, DARK, 8, 1.0, (DARK, DARK))


def _open_car(mesh, numbers, z, radius, low):
    """A boat with three seats in a row on cables, and the pusher propeller at its end."""
    end = numbers.engines[0][0] - 0.3
    stations = (
        (-5.2, 0.12, 0.75, 1.2),
        (-4.4, 0.42, 0.3, 1.45),
        (-1.2, 0.46, 0.2, 1.45),
        (0.0, 0.22, 0.5, 1.3),
    )
    rings = [
        _ring(end + x, half, low + bottom, low + top, CABIN[0], 3)
        for x, half, bottom, top in stations
    ]
    mesh.loft(rings, lambda k, i: TRIM if i in CABIN[4] else SKIN, METAL, METAL)
    for seat in (-3.9, -2.8, -1.7):
        mesh.box((end + seat, end + seat + 0.6), (-0.26, 0.26), (low + 1.4, low + 1.5), DARK)
    engine = numbers.engines[0]
    mesh.box(
        (engine[0] - 1.1, engine[0] - 0.1), (-0.3, 0.3), (engine[2] - 0.35, engine[2] + 0.35), METAL
    )
    for sign in (-1, 1):
        mesh.tube(
            (end - 4.3, sign * 0.3, low + 0.02), (end - 0.4, sign * 0.3, low + 0.02), 0.06, METAL, 3
        )
        for x, reach in ((-4.8, -4.0), (-3.4, -1.0), (-1.8, 1.5), (-0.4, 4.0)):
            hook = (end + x, sign * 0.4, low + 1.4)
            mesh.tube(
                hook, (end + x + reach, sign * 0.62 * radius, z - 0.7 * radius), 0.025, DARK, 3
            )


def _plain(numbers, craft):
    """The look of an aircraft that LOOKS does not know, sized by its span, chord and tail arm."""
    span, chord = numbers.wing()
    arm = numbers.tail_arm if chord < numbers.tail_arm < 2 * span else 3 * chord
    jet, glider = craft.power in ("jet", "rocket"), craft.power == "none"
    ahead = 0.8 * arm if jet else 1.3 * chord
    length = ahead + arm + 0.8 * chord
    big = length > 18
    width = 0.105 * length if big else min(1.2, 0.13 * length)
    if glider or not numbers.engines:
        engines = "none"
    elif not jet:
        engines = "nose" if len(numbers.engines) == 1 else "wing"
    elif not big:
        engines = "inside"
    else:
        engines = "pods" if max(abs(e[1]) for e in numbers.engines) > width else "rear"
    return Look(
        body="liner" if big else "pod" if glider else "fighter" if jet else "cabin",
        length=length,
        width=width,
        depth=1.1 * width,
        nose=ahead / length,
        cabin=(0.14, 0.62) if big else (0.18, 0.5),
        canopy=(0.18, 0.4, 0.6 * width, 0.35 * width) if (jet or glider) and not big else (),
        sweep=craft.sweep_deg if craft.sweep_deg is not None else 20 if jet else 0,
        quarter_sweep=craft.sweep_deg is not None,
        engines=engines,
        pod=(0.12 * length, 0.3 * width),
        gear="nose" if len(numbers.contacts) > 2 else "none",
    )


# The painter's order ----------------------------------------------------------------------------


class Shape:
    """An aircraft ready to paint, in flat pieces that a painter can put on top of one another.

    A painter who puts down the farthest piece first and the nearest last gets the right picture only if no two
    pieces cut through one another. So the pieces are cut along one another's planes beforehand, into a binary space
    partition: whatever is on the viewer's side of a plane can never be hidden by what is on its other side.
    """

    def __init__(self, key, mesh, eye):
        self.key, self.faces, self.discs = key, tuple(mesh.faces), tuple(mesh.discs)
        corners = np.array([p for face in self.faces for p in face.points])
        wing = np.array([p for face in self.faces if face.part == "wing" for p in face.points])
        self.low, self.high = corners.min(axis=0), corners.max(axis=0)
        self.span_m = float(np.ptp(wing[:, 1])) if len(wing) else float(np.ptp(corners[:, 1]))
        self.length_m = float(self.high[0] - self.low[0])
        self.centre = tuple(float(v) for v in (self.low + self.high) / 2)
        self.radius_m = float(np.linalg.norm(corners - self.centre, axis=1).max())
        self.eye = eye
        # The faces before the cutting, which are enough for a shadow.
        self.whole = corners
        self.whole_first = np.cumsum([0, *(len(face.points) for face in self.faces)]).tolist()
        self.whole_normals = np.array([face.normal for face in self.faces])
        self._cut()

    def _cut(self):
        size = self.radius_m
        self._nodes = []  # the plane, the pieces that lie in it, and the nodes behind and before it
        self._pieces = []  # (points, face)
        whole = [(np.array(face.points), i) for i, face in enumerate(self.faces)]
        # Large discs first: they stay in one piece, so that their blades are painted in one go.
        whole.sort(key=lambda piece: -self._reach(piece[1]))
        self._top = self._split(whole, SLACK * size)
        count = len(self._pieces)
        self.corners = np.concatenate([points for points, _ in self._pieces]).astype(float)
        self.first = np.cumsum([0, *(len(points) for points, _ in self._pieces)]).tolist()
        owners = [self.faces[i] for _, i in self._pieces]
        self.normals = np.array([face.normal for face in owners]).reshape(count, 3)
        self.colours = np.array([face.colour for face in owners], float).reshape(count, 3)
        self.offsets = np.einsum("ij,ij->i", self.normals, self.corners[self.first[:-1]])
        self.sheets = np.array([face.sheet for face in owners])
        self.folds = np.array([face.part == "gear" for face in owners])
        self.disc_of = [face.disc for face in owners]
        self._planes = np.array([node[0] for node in self._nodes])

    def _reach(self, i):
        disc = self.faces[i].disc
        return self.discs[disc].radius if disc >= 0 else 0.0

    def _split(self, pieces, slack):
        """Cut pieces along the plane of one of them, then both sides the same way. Returns the node."""
        if not pieces:
            return -1
        plane, owner = self._choose(pieces, slack)
        normal, offset = plane[:3], plane[3]
        node = len(self._nodes)
        self._nodes.append(None)
        within, behind, before = [], [], []
        for number, (points, face) in enumerate(pieces):
            heights = points @ normal - offset
            if number == owner or heights.max() <= slack and heights.min() >= -slack:
                within.append(len(self._pieces))
                self._pieces.append((points, face))
            elif heights.max() <= slack:
                behind.append((points, face))
            elif heights.min() >= -slack:
                before.append((points, face))
            else:
                for side, group in ((1, before), (-1, behind)):
                    part = _clip(points, side * heights)
                    if part is not None:
                        group.append((part, face))
        self._nodes[node] = (plane, within, self._split(behind, slack), self._split(before, slack))
        return node

    def _choose(self, pieces, slack):
        """The plane that cuts few pieces and leaves about as many on both sides."""
        step = max(1, len(pieces) // 14)
        some = pieces[:1] if self._reach(pieces[0][1]) else pieces[::step]
        planes = []
        for points, face in some:
            normal = np.array(self.faces[face].normal)
            planes.append([*normal, float(points.mean(axis=0) @ normal)])
        planes = np.array(planes)
        corners = np.concatenate([points for points, _ in pieces])
        starts = np.cumsum([0, *(len(points) for points, _ in pieces)])[:-1]
        heights = corners @ planes[:, :3].T - planes[:, 3]
        above = np.maximum.reduceat(heights, starts) > slack
        below = np.minimum.reduceat(heights, starts) < -slack
        cuts = (above & below).sum(axis=0)
        tilt = np.abs(above.sum(axis=0) - below.sum(axis=0))
        best = int(np.argmin(6 * cuts + tilt))
        return planes[best], best * (1 if len(some) == 1 else step)

    def order(self, eye):
        """The numbers of all pieces from the farthest to the nearest, for an eye in the same axes."""
        sides = (self._planes[:, :3] @ np.asarray(eye, float) > self._planes[:, 3]).tolist()
        nodes, found, stack = self._nodes, [], [self._top]
        while stack:
            node = stack.pop()
            if node is None or isinstance(node, list):
                found += node or ()
            elif node >= 0:
                _, within, behind, before = nodes[node]
                stack += (before, within, behind) if sides[node] else (behind, within, before)
        return found


def _clip(points, heights):
    """The part of a polygon where the heights of its corners are positive."""
    kept = []
    for i, height in enumerate(heights):
        before = heights[i - 1]
        if (before > 0) != (height > 0):
            share = before / (before - height)
            kept.append(points[i - 1] + share * (points[i] - points[i - 1]))
        if height > 0:
            kept.append(points[i])
    return np.array(kept) if len(kept) > 2 else None


def shape_of(craft):
    """The body of an aircraft: from its model file and LOOKS, or a plain one where that fails."""
    numbers = numbers_of(craft)
    builders = {
        "wrightFlyer1903": _flyer,
        "weather-balloon": _balloon,
        "x24b": _lifting_body,
        "helicopter": _helicopter,
        "multirotor": _multirotor,
    }
    build = builders.get(craft.key) or builders.get(craft.law)
    if craft.law == "airship":
        mesh = _airship(numbers, craft.key)
    elif build:
        mesh = build(numbers)
    else:
        mesh = _Aeroplane(numbers, LOOKS.get(craft.key) or _plain(numbers, craft)).build()
    return Shape(craft.key, mesh, numbers.eye)
