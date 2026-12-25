"""The aircraft that the Sandbox paints: their sizes, their parts, and the order in which their pieces are painted."""

import math
import tempfile
import unittest
from collections import Counter
from pathlib import Path

import numpy as np

from aerostudio.sandbox_builder import Design, build
from aerostudio.sandbox_fleet import fleet
from aerostudio.sandbox_shapes import CESSNA, LOOKS, METAL, Shape, _Mesh, numbers_of, shape_of
from aerostudio.sandbox_types import Craft

# JSBSim has these as well, and they may join the fleet.
LATER = {
    "p51d": "propeller",
    "B17": "propeller",
    "L410": "propeller",
    "fokker50": "propeller",
    "wrightFlyer1903": "propeller",
    "XB-70": "jet",
    "f22": "jet",
}
# A propeller to one side, an engine next to the pilot, a tail rotor and a battery that points forward.
LOPSIDED = {"ZLT-NT", "wrightFlyer1903", "ah1s", "F450"}


def a_craft(key, power="propeller", folder=None):
    return Craft(key, key, "Your own", "", "wing", power, 1, (0, 1, 1), (0, 1, 1), folder=folder)


def unpaired(points, others, near):
    """The points that have none of the others closer by than that."""
    gaps = np.linalg.norm(points[:, None] - others, axis=2).min(axis=1)
    return points[gaps > near]


class SandboxShapesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.crafts = {craft.key: craft for craft in fleet()}
        cls.crafts |= {key: a_craft(key, power) for key, power in LATER.items()}
        cls.shapes = {key: shape_of(craft) for key, craft in cls.crafts.items()}

    def wing(self, key):
        faces = self.shapes[key].faces
        return np.array([point for face in faces if face.part == "wing" for point in face.points])

    def test_every_aircraft_has_a_look_of_its_own_and_few_enough_faces(self):
        special = {"wrightFlyer1903", "x24b"}
        for key, craft in self.crafts.items():
            with self.subTest(key):
                self.assertTrue(craft.law != "wing" or key in LOOKS or key in special)
                self.assertLess(len(self.shapes[key].faces), 300)
        self.assertLessEqual(LOOKS.keys(), self.crafts.keys())

    def test_balloon_has_a_release_sized_envelope_and_suspended_package(self):
        shape = self.shapes["weather-balloon"]
        envelope = self.wing("weather-balloon")
        release_radius = 133 * 0.0254 * 0.02 ** (1 / 3)
        self.assertAlmostEqual(np.ptp(envelope[:, 1]), 2 * release_radius, delta=0.03)
        self.assertAlmostEqual(np.ptp(envelope[:, 2]), 2 * release_radius, delta=0.03)
        self.assertLess(shape.low[2], envelope[:, 2].min() - 0.3)
        self.assertEqual(len(shape.discs), 0)
        self.assertTrue(np.isfinite(shape.corners).all())

    def test_minisgs_uses_model_scale(self):
        self.assertIn("minisgs", LOOKS)
        model = self.crafts["minisgs"]
        shape = self.shapes["minisgs"]
        self.assertAlmostEqual(shape.span_m, numbers_of(model).span, delta=0.02)
        self.assertLess(shape.length_m, 2.0)
        self.assertEqual(len(shape.discs), 0)

    def test_c172r_uses_the_c172_shape(self):
        self.assertIs(LOOKS["c172r"], CESSNA)
        shape = self.shapes["c172r"]
        self.assertEqual(len(shape.discs), 1)

    def test_the_wing_is_as_wide_as_the_model_says(self):
        for key, craft in self.crafts.items():
            if craft.law not in ("multirotor", "balloon"):  # neither has an aerodynamic wing
                with self.subTest(key):
                    span = numbers_of(craft).span
                    self.assertAlmostEqual(self.shapes[key].span_m / span, 1, delta=0.05)

    def test_the_left_side_mirrors_the_right(self):
        for key, shape in self.shapes.items():
            if key not in LOPSIDED:
                with self.subTest(key):
                    points = np.unique(shape.whole.round(4), axis=0)
                    # Not quite: a leg or a strut with three sides has no mirror image.
                    lone = unpaired(points, points * (1, -1, 1), 0.03 * shape.radius_m)
                    self.assertEqual(len(lone), 0, lone[:3])

    def test_what_makes_an_aircraft_recognisable(self):
        def decks(key):
            """How many wings there are on top of one another at the middle of the aircraft."""
            wing = self.wing(key)
            heights = sorted(set(wing[np.abs(wing[:, 1]) < 1e-6][:, 2].round(2)))
            return 1 + sum(b - a > 0.4 for a, b in zip(heights, heights[1:]))

        self.assertEqual([decks(key) for key in ("c172p", "Camel", "dr1")], [1, 2, 3])

        def tail_height(key):
            """How far up the fin the tailplane sits, from 0 at its foot to 1 at its tip."""
            shape = self.shapes[key]
            tail = [
                point
                for face in shape.faces
                for point in face.points
                if face.part == "" and point[0] > shape.high[0] - 0.2 * shape.length_m
                if abs(point[1]) > 0.05 * shape.span_m
            ]
            return max(point[2] for point in tail) / shape.high[2]

        for key in ("SGS", "f104", "fokker100", "global5000"):
            self.assertGreater(tail_height(key), 0.85, key)
        for key in ("c172p", "A320", "B747", "p51d"):
            self.assertLess(tail_height(key), 0.6, key)

        def sweep(key):
            """How far the tip of the wing is behind its root, over half the span."""
            wing, half = self.wing(key), self.shapes[key].span_m / 2
            root, tip = (wing[np.abs(np.abs(wing[:, 1]) - y) < 1e-3][:, 0].min() for y in (0, half))
            return (tip - root) / half

        for key in ("A320", "B747", "f16", "Concorde", "Shuttle"):
            self.assertGreater(sweep(key), 0.4, key)
        for key in ("c172p", "J3Cub", "B17", "SGS"):
            self.assertLess(sweep(key), 0.2, key)

    def test_every_propeller_and_rotor_is_there(self):
        expected = {"c172p": 1, "c310": 2, "B17": 4, "Short_S23": 4, "F450": 4, "ah1s": 2}
        expected |= {"wrightFlyer1903": 2, "ZLT-NT": 4, "A320": 0, "SGS": 0, "Shuttle": 0}
        for key, count in expected.items():
            with self.subTest(key):
                discs = self.shapes[key].discs
                self.assertEqual(len(discs), count)
                self.assertTrue(all(disc.radius > 0 and disc.blades > 1 for disc in discs))
        # A helicopter's rotors turn on when its engine stops.
        self.assertEqual({disc.engine for disc in self.shapes["ah1s"].discs}, {-1})
        numbered = [disc.engine for disc in self.shapes["B17"].discs]
        self.assertEqual(sorted(numbered), [0, 1, 2, 3])
        # From left to right, as in the model.
        across = {disc.engine: disc.centre[1] for disc in self.shapes["B17"].discs}
        self.assertEqual(sorted(across, key=across.get), [0, 1, 2, 3])

    def test_only_wheels_that_the_model_retracts_can_go(self):
        for key, folds in {"c172p": False, "dr1": False, "c310": True, "B747": True}.items():
            parts = Counter(face.part for face in self.shapes[key].faces)
            self.assertEqual(parts["gear"] > 0, folds, key)

    def test_the_wheels_stand_where_the_model_has_them(self):
        for key in ("c172p", "J3Cub", "A320", "f16"):
            lowest = min(c[2] for c in numbers_of(self.crafts[key]).contacts if c[4])
            solid = [face for face in self.shapes[key].faces if face.disc < 0]
            foot = min(point[2] for face in solid for point in face.points)
            self.assertAlmostEqual(foot, lowest, delta=0.05, msg=key)

    def test_a_face_is_never_painted_over_a_nearer_one(self):
        """Look along many lines at an aircraft. Of the pieces on a line the nearest has to be painted last."""
        rng = np.random.default_rng(5)
        for key in ("c172p", "dr1", "B747", "ah1s", "Submarine_Scout"):
            shape = self.shapes[key]
            ends = [*shape.first[1:]]
            for _ in range(4):
                way = rng.normal(size=3)
                eye = np.array(shape.centre) + 3 * shape.radius_m * way / np.linalg.norm(way)
                order = shape.order(eye)
                self.assertEqual(sorted(order), list(range(len(ends))))
                targets = shape.whole[rng.integers(len(shape.whole), size=150)]
                lines = targets + rng.normal(0, 0.03 * shape.radius_m, (150, 3)) - eye
                nearest, last = np.full(150, np.inf), np.full(150, np.nan)
                for piece in order:
                    normal, corners = shape.normals[piece], shape.corners
                    corners = corners[shape.first[piece] : ends[piece]]
                    slope = lines @ normal
                    slope[np.abs(slope) < 1e-9] = 1e-9
                    share = (shape.offsets[piece] - eye @ normal) / slope
                    hits = eye + share[:, None] * lines
                    edges = np.roll(corners, -1, axis=0) - corners
                    sides = np.cross(edges, hits[:, None] - corners) @ normal
                    inside = (sides > 0).all(axis=1) | (sides < 0).all(axis=1)
                    last[inside] = share[inside]
                    nearest[inside] = np.minimum(nearest[inside], share[inside])
                seen = np.isfinite(nearest)
                self.assertGreater(seen.sum(), 40)
                # Pieces that touch count as equally near.
                worst = np.max((last[seen] - nearest[seen]) * np.linalg.norm(lines[seen], axis=1))
                self.assertLess(worst, 0.02 * shape.radius_m, key)

    def test_the_corners_of_every_face_run_anticlockwise_seen_from_outside(self):
        for key in ("A320", "Camel", "F450"):
            for face in self.shapes[key].faces:
                a, b, *rest = (np.array(point) for point in face.points)
                turn = sum(np.cross(p - a, q - a) for p, q in zip((b, *rest), rest))
                self.assertGreater(turn @ np.array(face.normal), 0)

    def test_a_polygon_without_an_area_is_left_out(self):
        mesh = _Mesh(1.0)
        mesh.face(((0, 0, 0), (0, 0, 0), (1, 0, 0)), METAL)
        mesh.face(((0, 0, 0), (1, 0, 0), (2, 0, 0)), METAL)
        self.assertEqual(mesh.faces, [])


class OwnAircraftTest(unittest.TestCase):
    """Aircraft that LOOKS does not know get a plain body, whatever their files say."""

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.folder = Path(holder.name)

    def shape(self, text, power="propeller", **others):
        """The shape for a model file and its side files."""
        place = self.folder / "aircraft" / "own"
        place.mkdir(parents=True, exist_ok=True)
        (self.folder / "engine").mkdir(exist_ok=True)
        (place / "own.xml").write_text(f"<fdm_config>{text}</fdm_config>", encoding="utf-8")
        for name, content in others.items():
            home = place if name == "sizes" else self.folder / "engine"
            (home / f"{name}.xml").write_text(content, encoding="utf-8")
        return shape_of(a_craft("own", power, self.folder))

    @staticmethod
    def sizes(span, chord, arm):
        return (
            f'<metrics><wingarea unit="M2">{span * chord}</wingarea><wingspan unit="M">{span}'
            f'</wingspan><chord unit="M">{chord}</chord><htailarm unit="M">{arm}</htailarm></metrics>'
        )

    @staticmethod
    def engines(*outs, thruster="direct"):
        thrusters = "".join(
            f'<engine file="e"><thruster file="{thruster}"><location unit="M"><x>0</x><y>{y}</y>'
            "<z>0</z></location></thruster></engine>"
            for y in outs
        )
        return f"<propulsion>{thrusters}</propulsion>"

    def test_the_wing_follows_the_file(self):
        for power, span, chord, arm in (
            ("none", 16.0, 0.9, 4.0),
            ("propeller", 9.0, 1.4, 4.5),
            ("jet", 12.0, 2.0, 6.0),
            ("jet", 34.0, 3.7, 16.0),
        ):
            shape = self.shape(self.sizes(span, chord, arm) + self.engines(0.0), power)
            self.assertAlmostEqual(shape.span_m, span, places=3)
            self.assertLess(len(shape.faces), 250)
            self.assertGreater(shape.length_m, arm)

    def test_own_jet_quarter_chord_follows_design_sweep(self):
        for sweep in (0.0, 35.0):
            with self.subTest(sweep=sweep):
                design = Design("Test jet", "Jet", 12.0, 24.0, 8000.0, sweep)
                shape = shape_of(build(design, self.folder))
                wing = np.array([p for f in shape.faces if f.part == "wing" for p in f.points])
                quarters = []
                for y in (0, shape.span_m / 2):
                    section = wing[np.abs(np.abs(wing[:, 1]) - y) < 1e-6, 0]
                    quarters.append(0.75 * section.min() + 0.25 * section.max())
                self.assertAlmostEqual(
                    (quarters[1] - quarters[0]) / (shape.span_m / 2),
                    math.tan(math.radians(sweep)),
                    places=5,
                )

    def test_engines_go_where_the_kind_of_aircraft_has_them(self):
        small, large = self.sizes(9.0, 1.4, 4.5), self.sizes(34.0, 3.7, 16.0)
        blade = '<propeller><diameter unit="M">1.9</diameter><numblades>3</numblades></propeller>'
        one = self.shape(small + self.engines(0.0, thruster="prop"), prop=blade)
        self.assertEqual([(disc.radius, disc.blades) for disc in one.discs], [(0.95, 3)])
        self.assertEqual(one.discs[0].centre[1], 0)
        two = self.shape(small + self.engines(-1.5, 1.5))
        self.assertEqual([disc.centre[1] for disc in two.discs], [-1.5, 1.5])
        self.assertEqual([disc.engine for disc in two.discs], [0, 1])
        under = self.shape(large + self.engines(-5.0, 5.0), "jet")
        beside = self.shape(large + self.engines(-1.0, 1.0), "jet")
        self.assertEqual((under.discs, beside.discs), ((), ()))
        reach = [
            max(
                abs(p[1]) for f in shape.faces if f.colour == METAL and not f.part for p in f.points
            )
            for shape in (under, beside)
        ]
        self.assertGreater(reach[0], 5.0)
        self.assertLess(reach[1], 5.0)

    def test_a_side_file_counts_as_well(self):
        shape = self.shape('<metrics file="sizes.xml"/>', sizes=self.sizes(8.0, 1.2, 4.0))
        self.assertAlmostEqual(shape.span_m, 8.0, places=3)

    def test_missing_and_broken_files_still_give_an_aircraft(self):
        nothing = shape_of(a_craft("nowhere", folder=self.folder))
        self.assertIsInstance(nothing, Shape)
        self.assertAlmostEqual(nothing.span_m, 10.0, places=3)
        odd = (
            '<metrics><wingspan unit="LIGHTYEAR">2</wingspan><chord>wide</chord><wingarea>nan'
            "</wingarea></metrics><mass_balance><emptywt/></mass_balance>"
        )
        for text in ("</fdm_config><", odd, self.sizes(5.0, 100.0, 1.0), self.sizes(1e9, 0, 0)):
            shape = self.shape(text)
            self.assertTrue(np.isfinite(shape.corners).all())
            self.assertLess(shape.length_m, 60)

    def test_the_centre_of_gravity_is_the_origin(self):
        weights = (
            '<mass_balance><emptywt unit="KG">300</emptywt><location unit="M"><x>2</x><y>0</y>'
            '<z>0</z></location><pointmass><weight unit="KG">100</weight><location unit="M">'
            "<x>4</x><y>0</y><z>1</z></location></pointmass></mass_balance>"
        )
        eye = (
            '<metrics><location name="EYEPOINT" unit="M"><x>1</x><y>0</y><z>1</z></location>'
            "</metrics>"
        )
        self.shape(eye + weights)
        found = numbers_of(a_craft("own", folder=self.folder)).eye
        for value, expected in zip(found, (1 - 2.5, 0, 1 - 0.25)):
            self.assertAlmostEqual(value, expected)


if __name__ == "__main__":
    unittest.main()
