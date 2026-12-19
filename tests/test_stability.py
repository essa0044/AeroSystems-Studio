"""Vortex-lattice static margin of the synthetic airframe (roadmap item 4.2)."""

import math
import unittest
from dataclasses import replace
from pathlib import Path

from aerostudio import model, stability
from aerostudio.stability import Surface


ROOT = Path(__file__).resolve().parents[1]
RECTANGLE = Surface(
    span_m=8.0, root_chord_m=1.0, tip_chord_m=1.0, le_sweep_deg=0.0, le_station_m=0.0
)


class LatticeValidationTests(unittest.TestCase):
    def test_rectangular_wing_against_helmbold_and_the_quarter_chord(self):
        self.assertAlmostEqual(RECTANGLE.aspect_ratio, 8.0)
        helmbold = stability.helmbold_lift_slope(8.0)
        self.assertAlmostEqual(helmbold, 2 * math.pi * 8 / (2 + math.sqrt(68)))
        result = stability.solve([RECTANGLE])
        # Helmbold's equation fits elliptic loading. A rectangle loses more lift at its tips, so the converged lattice
        # puts it 6.5 % below the equation; the near-elliptic tapered wing comes closer (guide, validation).
        tapered = stability.solve([stability.TAPERED]).lift_slope_per_rad
        self.assertAlmostEqual(stability.TAPERED.aspect_ratio, 8.0)
        self.assertLess(result.lift_slope_per_rad, tapered)
        self.assertLess(tapered, helmbold)
        self.assertLess(abs(result.lift_slope_per_rad / helmbold - 1), 0.07)
        self.assertLess(
            abs(result.neutral_point_m - 0.25 * RECTANGLE.mac_m), 0.01 * RECTANGLE.mac_m
        )

    def test_reproduces_the_published_swept_wing_lattice(self):
        """Bertin and Cummings' worked example: AR 5, 45° sweep, four uniform strips a side, one panel deep."""
        result = stability.solve(
            [stability.BERTIN_WING], spanwise=8, chordwise=1, spacing="uniform"
        )
        self.assertLess(abs(result.lift_slope_per_rad / stability.BERTIN_SLOPE_PER_RAD - 1), 0.001)

    def test_results_converge_as_the_lattice_doubles(self):
        lattices = ((8, 2), (16, 4), (32, 8), (64, 16))
        wings = [stability.solve([RECTANGLE], spanwise=s, chordwise=c) for s, c in lattices]
        for values, last_change in (
            ([w.lift_slope_per_rad for w in wings], 1e-3 * wings[-1].lift_slope_per_rad),
            ([w.neutral_point_m for w in wings], 1e-3 * RECTANGLE.mac_m),
        ):
            changes = [abs(b - a) for a, b in zip(values, values[1:])]
            self.assertEqual(changes, sorted(changes, reverse=True), values)
            self.assertLess(changes[-1], last_change, values)
        surfaces = (stability.airframe_wing(), stability.airframe_tail())
        points = [
            stability.solve(surfaces, spanwise=s, chordwise=c).neutral_point_m
            for s, c in lattices[:3]
        ]
        self.assertLess(abs(points[2] - points[1]), abs(points[1] - points[0]), points)
        self.assertLess(abs(points[2] - points[1]), 0.005 * stability.airframe_wing().mac_m, points)
        self.assertEqual(stability.airframe().neutral_point_m, points[2])

    def test_sweep_moves_the_aerodynamic_centre_aft(self):
        centres = [
            stability.solve([replace(RECTANGLE, le_sweep_deg=sweep)]).neutral_point_m
            for sweep in (0, 15, 30)
        ]
        self.assertEqual(centres, sorted(centres))
        self.assertGreater(centres[1] - centres[0], 0.3)

    def test_wing_and_tail_neutral_point_matches_the_tail_volume_estimate(self):
        wing, tail = stability.airframe_wing(), stability.airframe_tail()
        alone_wing, alone_tail = stability.solve([wing]), stability.solve([tail])
        downwash = stability.downwash_gradient(wing, tail)
        # DATCOM's empirical low-speed gradient, 4.44 (K_A K_λ K_H √cos Λ_c/4)^1.19, as an independent check.
        arm = alone_tail.neutral_point_m - alone_wing.neutral_point_m
        quarter_sweep = math.atan(
            math.tan(math.radians(wing.le_sweep_deg))
            - (wing.root_chord_m - wing.tip_chord_m) / (2 * wing.span_m)
        )
        factors = (
            (1 / wing.aspect_ratio - 1 / (1 + wing.aspect_ratio**1.7))
            * (10 - 3 * wing.tip_chord_m / wing.root_chord_m)
            / 7
            * (1 - tail.height_m / wing.span_m)
            / (2 * arm / wing.span_m) ** (1 / 3)
        )
        self.assertLess(
            abs(downwash - 4.44 * (factors * math.sqrt(math.cos(quarter_sweep))) ** 1.19), 0.1
        )
        volume = (
            tail.area_m2
            * (alone_tail.neutral_point_m - alone_wing.neutral_point_m)
            / (wing.area_m2 * wing.mac_m)
        )
        estimate = (
            alone_wing.neutral_point_m
            + 1.0
            * volume
            * (alone_tail.lift_slope_per_rad / alone_wing.lift_slope_per_rad)
            * (1 - downwash)
            * wing.mac_m
        )
        self.assertAlmostEqual(
            stability.tail_volume_estimate(wing, tail).neutral_point_m, estimate, places=12
        )
        lattice = stability.airframe()
        self.assertGreater(lattice.neutral_point_m, alone_wing.neutral_point_m)
        self.assertLess(abs(lattice.neutral_point_m - estimate), 0.10 * wing.mac_m)

    def test_incidence_sets_trim_but_not_the_neutral_point(self):
        wing, tail = stability.airframe_wing(), stability.airframe_tail()
        steeper = stability.solve([wing, replace(tail, incidence_deg=tail.incidence_deg - 1)])
        self.assertAlmostEqual(
            steeper.neutral_point_m, stability.airframe().neutral_point_m, places=12
        )
        self.assertGreater(steeper.neutral_point_moment, stability.airframe().neutral_point_moment)

    def test_lattice_rejects_an_odd_strip_count(self):
        with self.assertRaises(ValueError):
            stability.solve([RECTANGLE], spanwise=7)


class SurfacesInOnePlaneTests(unittest.TestCase):
    """A tail in the plane of the wing's wake, as in the JSBSim aircraft. A trailing leg's upwash has no limit at the
    leg, so a tail control point near one must not take it: at aspect ratio 10.594 the downwash gradient was 12.7."""

    def surfaces(self, aspect_ratio, height_m=0.0):
        """The wing and tail of jsbsim_airframe for a wing chord of 1 m."""
        area = 0.5 * aspect_ratio / 3.2
        span = math.sqrt(4 * area)
        root = 2 * area / (1.5 * span)
        wing = Surface(aspect_ratio, 1.0, 1.0, 0.0, 0.0)
        return wing, Surface(span, root, root / 2, 0.0, 3.45 - 7 / 36 * root, height_m=height_m)

    def test_downwash_falls_smoothly_as_the_aspect_ratio_grows(self):
        ratios = [4 + 0.1 * step for step in range(161)]
        found = [
            stability.downwash_gradient(*self.surfaces(ratio), chordwise=1) for ratio in ratios
        ]
        self.assertTrue(0.5 < found[0] < 0.56, found[0])
        self.assertTrue(0.19 < found[-1] < 0.22, found[-1])
        steps = [after - before for before, after in zip(found, found[1:])]
        self.assertLess(max(steps), 0, "it must fall at every step")
        self.assertGreater(min(steps), -0.02)

    def test_the_neutral_point_does_not_depend_on_where_the_trailing_legs_fall(self):
        for ratio in (4.08, 9.0, 10.5937):
            with self.subTest(ratio):
                wing, tail = self.surfaces(ratio)
                found = stability.solve((wing, tail), chordwise=2)
                for strips in (24, 48):
                    other = stability.solve((wing, tail), spanwise=strips, chordwise=2)
                    self.assertAlmostEqual(found.neutral_point_m, other.neutral_point_m, delta=2e-3)
                    self.assertAlmostEqual(
                        found.lift_slope_per_rad, other.lift_slope_per_rad, delta=5e-3
                    )
                # One strip above the wake the legs are far enough away for the plain sum over them.
                _, above = self.surfaces(ratio, height_m=ratio * math.pi / 64)
                raised = stability.solve((wing, above), chordwise=2)
                self.assertAlmostEqual(found.neutral_point_m, raised.neutral_point_m, delta=0.02)
                estimate = stability.tail_volume_estimate(wing, tail, chordwise=2)
                self.assertAlmostEqual(found.neutral_point_m, estimate.neutral_point_m, delta=0.05)


class AirframeMarginTests(unittest.TestCase):
    def test_cg_limits_keep_the_designed_margins(self):
        aft = stability.static_margin(model.CG_AFT_LIMIT_M)
        forward = stability.static_margin(model.CG_FORWARD_LIMIT_M)
        self.assertGreaterEqual(aft, 0.05)
        self.assertLessEqual(aft, 0.10)
        self.assertGreaterEqual(forward, 0.20)
        self.assertLessEqual(forward, 0.30)
        self.assertEqual(stability.margin_status(aft), "stable")
        self.assertEqual(stability.margin_status(0.049), "low")
        self.assertEqual(stability.margin_status(0.0), "low")
        self.assertEqual(stability.margin_status(-1e-6), "unstable")

    def test_moving_equipment_aft_lowers_the_margin_by_the_cg_shift_over_the_mac(self):
        part = model.make_component("sensor")
        part.station_m = 2.0
        project = model.Project("Static margin", [part])
        before = model.mass_properties(project)
        part.station_m = 6.5
        after = model.mass_properties(project)
        shift = after.cg_m - before.cg_m
        self.assertAlmostEqual(
            shift, model.effective_spec(part).mass_kg * 4.5 / after.mass_kg, places=12
        )
        self.assertGreater(shift, 0)
        fall = stability.static_margin(before.cg_m) - stability.static_margin(after.cg_m)
        self.assertAlmostEqual(fall, shift / stability.airframe_wing().mac_m, places=12)

    def test_the_guide_quotes_the_codes_geometry_and_validation_figures(self):
        guide = (ROOT / "docs" / "static-margin.md").read_text(encoding="utf-8")
        self.assertIn(stability.geometry_table(), guide)
        self.assertIn(stability.validation_report(), guide)
        self.assertIn(
            "static-margin.md", (ROOT / "docs" / "mass-properties.md").read_text(encoding="utf-8")
        )


if __name__ == "__main__":
    unittest.main()
