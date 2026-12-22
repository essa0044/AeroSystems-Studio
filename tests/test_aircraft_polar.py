"""Whole-aircraft polars (roadmap 6.3): the layouts, the Reynolds number rule, the chain, the flight check and the card."""

import csv
import importlib.util
import io
import os
import tempfile
import unittest
import xml.etree.ElementTree as ET
from dataclasses import replace
from math import log, sqrt
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QFileDialog, QScrollArea

from aerostudio import aero_lab as aero, aircraft_polar, design_sweep, endurance, flight_power
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.aircraft_polar import (
    FIXED_LIFT,
    FIXED_REYNOLDS,
    FIXED_SPEED,
    Outside,
    read_files,
    read_polars,
)
from aerostudio.endurance import EnduranceCase
from aerostudio.endurance_panel import AircraftPolarDialog
from tests import aircraft_polar_files as files
from tests.aircraft_polar_files import flow5, simple_rows, vspaero, xflr5
from tests.test_flight_power import flown_at

SEA_LEVEL = aero.atmosphere(0)
AREA, MASS = 0.4, 3.5
LIFT_CONSTANT = (
    2 * MASS * aero.G / (SEA_LEVEL.density_kg_m3 * AREA)
)  # CL V² of a 3.5 kg fixed-lift polar


def read(raw, name="polar.txt"):
    return read_files([(raw, name)])[0]


def polar(*raws, area=AREA, **reference):
    return read_polars(
        [(raw, f"polar-{i}.txt") for i, raw in enumerate(raws, 1)], area, **reference
    )


def fixed_speeds(*speeds, parasite=lambda v: 0.02, **options):
    return polar(*(xflr5(simple_rows(v, parasite=parasite(v)), speed=v) for v in speeds), **options)


def fixed_lift(constant=LIFT_CONSTANT, **options):
    return polar(xflr5(simple_rows(lift_constant=constant), kind="lift"), **options)


def grid(*reynolds, mach=0.0, parasite=0.02, alphas=range(-2, 11), default=False):
    """VSPAERO rows: CL = 0.2 + 0.1 alpha and CD = parasite + 0.04 CL²."""
    return [
        (value, mach, alpha, 0.2 + 0.1 * alpha, parasite, 0.04 * (0.2 + 0.1 * alpha) ** 2)
        for value in reynolds
        for alpha in alphas
    ]


class LayoutTests(unittest.TestCase):
    """Every layout as its source writes it."""

    def check_rows(self, found, rows):
        self.assertEqual(len(found.curves[0].rows), len(rows))
        for row, (alpha, cl, induced, viscous, speed) in zip(found.curves[0].rows, rows):
            for value, expected in (
                (row.alpha_deg, alpha),
                (row.cl, cl),
                (row.cd, induced + viscous),
                (row.induced_cd, induced),
                (row.motion, speed),
            ):
                self.assertAlmostEqual(value, expected, delta=1e-4 * max(1, abs(expected)))

    def test_xflr5_text_and_csv_of_both_versions(self):
        rows = simple_rows()
        for csv_file in (False, True):
            for version, beta in (("6.62", True), ("6.10.04", False), ("6.14", True)):
                with self.subTest(csv=csv_file, version=version):
                    found = read(
                        xflr5(rows, csv=csv_file, version=version, beta=beta, plane="My plane, v2")
                    )
                    self.assertEqual(
                        (found.tool, found.version, found.kind), ("XFLR5", version, FIXED_SPEED)
                    )
                    self.assertEqual(
                        (found.plane, found.polar), ("My plane, v2", "T1-15.0 m/s-VLM2")
                    )
                    self.check_rows(found, rows)

    def test_xflr5_fixed_lift_has_an_empty_line_for_the_speed(self):
        rows = simple_rows(lift_constant=LIFT_CONSTANT)
        found = read(xflr5(rows, kind="lift"))
        self.assertEqual(found.kind, FIXED_LIFT)
        self.assertAlmostEqual(found.lift_constant, LIFT_CONSTANT, delta=1e-3)
        self.check_rows(found, rows)

    def test_a_file_that_is_not_utf_8_is_read_as_latin_1(self):
        # A name typed in a Windows code page, such as É and é in Latin-1, is not valid UTF-8.
        raw = xflr5(simple_rows(), plane="Planeur Élan", polar="T1-15.0 m/s-é").decode()
        raw = raw.encode("latin-1")
        self.assertRaises(UnicodeDecodeError, raw.decode, "utf-8")
        found = read(raw)
        self.assertEqual((found.plane, found.polar), ("Planeur Élan", "T1-15.0 m/s-é"))
        self.check_rows(found, simple_rows())

    def test_flow5_text_and_csv(self):
        rows = simple_rows()
        for separator in ("  ", ", ", "; ", "\t "):
            with self.subTest(separator=separator):
                found = read(flow5(rows, separator=separator))
                self.assertEqual(
                    (found.tool, found.version, found.plane, found.polar, found.kind),
                    ("flow5", "", "Test plane", "T1-15.0 m/s", FIXED_SPEED),
                )
                self.check_rows(found, rows)
                self.assertAlmostEqual(found.density_area_kg_m, 1.225 * 0.4, delta=1e-4)
        lift = read(flow5(simple_rows(lift_constant=LIFT_CONSTANT), kind="lift"))
        self.assertEqual((lift.kind, lift.plane), (FIXED_LIFT, "Test plane"))

    def test_a_row_that_missed_the_fixed_lift_is_left_out(self):
        # flow5 7.58's lifting-line method gave 63.2 m/s at -2 degrees, where its fixed lift needs 61.1 m/s.
        rows = simple_rows(lift_constant=LIFT_CONSTANT, cls=[0.0376, 0.1, 0.3, 0.5, 0.7, 0.9])
        alpha, cl, induced, viscous, speed = rows[0]
        off = [(alpha, cl, induced, viscous, speed * 63.191 / 61.073), *rows[1:]]
        for raw in xflr5(off, kind="lift"), flow5(off, kind="lift"):
            found = read(raw)
            with self.subTest(found.tool):
                self.assertEqual(found.kind, FIXED_LIFT)
                self.check_rows(found, rows[1:])
                self.assertIn(
                    "Left out: 1 row whose lift is not that of the others.", found.describe()
                )

    def test_how_far_and_how_many_rows_may_miss_the_fixed_lift(self):
        rows = simple_rows(lift_constant=LIFT_CONSTANT, cls=[i / 12 for i in range(1, 13)])

        def missed(*ratios):  # CL V² of the first rows, as a ratio to the fixed lift
            return xflr5(
                [
                    (alpha, cl, induced, viscous, speed * sqrt(ratio))
                    for (alpha, cl, induced, viscous, speed), ratio in zip(
                        rows, (*ratios, *[1] * (len(rows) - len(ratios)))
                    )
                ],
                kind="lift",
            )

        for ratios, kept in (
            ((1.009,), 12),
            ((0.991,), 12),
            ((1.011,), 11),
            ((0.989,), 11),
            ((0.9, 0.8, 0.7), 9),
            ((0.9, 1.1, 1.2), 9),
        ):
            with self.subTest(ratios):
                found = read(missed(*ratios))
                self.assertEqual((found.kind, len(found.curves[0].rows)), (FIXED_LIFT, kept))
        with self.assertRaisesRegex(ValueError, "neither a fixed-speed nor a fixed-lift"):
            read(missed(0.9, 1.1, 1.2, 1.3))

    def test_flow5_releases_and_script_files(self):
        fixed_speed, fixed_lift = simple_rows(), simple_rows(lift_constant=LIFT_CONSTANT)
        for options in (
            {"properties": files.FLOW5_PROPERTIES},  # flow5 -s writes the analysis above the names
            {"version": "7.53"},
            {"version": "7.57"},
            {"version": "7.57", "properties": files.FLOW5_PROPERTIES},
        ):
            for separator in ("  ", ", "):
                for kind, rows in ("speed", fixed_speed), ("lift", fixed_lift):
                    with self.subTest(options=list(options), separator=separator, kind=kind):
                        found = read(flow5(rows, kind=kind, separator=separator, **options))
                        self.assertEqual((found.plane, found.polar), ("Test plane", "T1-15.0 m/s"))
                        self.check_rows(found, rows)
                        self.assertAlmostEqual(found.density_area_kg_m, 1.225 * 0.4, delta=1e-4)

    def test_flow5_names_are_found_by_their_place(self):
        rows = {"speed": simple_rows(), "lift": simple_rows(lift_constant=LIFT_CONSTANT)}
        for plane, name in (
            ("Test plane", ""),
            ("", "T2"),
            ("Test plane", "Alpha = 3"),
            ("Alpha = 3", "Freestream speed = 5 m/s"),
        ):
            for properties in (
                "",
                files.FLOW5_PROPERTIES,
                files.FLOW5_PROPERTIES.replace("Nbr.", "Nb."),  # flow5 7.53
            ):
                for kind in rows:
                    with self.subTest(plane=plane, polar=name, kind=kind, script=properties[-28:]):
                        found = read(
                            flow5(
                                rows[kind],
                                kind=kind,
                                plane=plane,
                                polar=name,
                                properties=properties,
                            )
                        )
                        self.assertEqual((found.plane, found.polar), (plane, name))

    def test_vspaero_layouts(self):
        for layout in ("7.2.2", "3.41", "old", "exponents"):
            with self.subTest(layout=layout):
                found = read(vspaero(grid(200_000, 300_000), layout=layout), "plane.polar")
                self.assertEqual(
                    (found.tool, found.kind, found.plane), ("VSPAERO", FIXED_REYNOLDS, "")
                )
                self.assertEqual(
                    [curve.rows[0].motion for curve in found.curves], [200_000, 300_000]
                )
                row = found.curves[0].rows[7]  # 5°
                for value, expected in (
                    (row.alpha_deg, 5),
                    (row.cl, 0.7),
                    (row.cd, 0.0396),
                    (row.induced_cd, 0.0196),
                ):
                    self.assertAlmostEqual(value, expected, places=5)

    def test_the_headers_are_the_sources_own(self):
        self.assertEqual(files.VSPAERO_3_HEADER.split(), files.VSPAERO_3_NAMES)
        self.assertEqual(
            (len(files.VSPAERO_3_NAMES), len(files.VSPAERO_7_NAMES), len(files.flow5_names())),
            (23, 48, 57),
        )
        self.assertNotIn("CStot", files.VSPAERO_3_NAMES)
        self.assertIn("CSwtot", files.VSPAERO_7_NAMES)


class PublishedFileTests(unittest.TestCase):
    """What published files show and the sources do not, rebuilt small, and a file that flow5 itself wrote."""

    def test_the_file_that_flow5_7_58_wrote(self):
        """The numbers of docs/aircraft-polars.md. tools/flow5_polars.py makes the file."""
        path = files.FLOW5_SAMPLE
        found = read_polars([(path.read_bytes(), path.name)], AREA)
        (file,) = found.files
        self.assertEqual((file.plane, file.polar, file.kind), ("Sample aircraft", "T2", FIXED_LIFT))
        self.assertEqual((len(file.curves[0].rows), file.left_out), (24, ()))
        self.assertAlmostEqual(file.density_area_kg_m, 1.225 * 0.4, delta=1e-4)
        self.assertIn("carries 3.50 kg at 0 m", found.mass_text())
        for parasite, speed, minutes in ((0, 12.5, 135.0), (0.006, 12, 107.3)):
            case = EnduranceCase(aircraft_polar=found, parasite_drag_area_m2=parasite)
            self.assertEqual(endurance.sweep(case).best_endurance_speed_m_s, speed)
            self.assertEqual(round(endurance.chain(case, speed).endurance_min, 1), minutes)

    def test_a_fixed_lift_csv_that_names_a_freestream_speed(self):
        rows = simple_rows(lift_constant=98.23)
        found = read(
            xflr5(rows, csv=True, version="6.14", speed=10.0, polar="T2-VLM2", ends="\r\n")
        )
        self.assertEqual(found.kind, FIXED_LIFT)
        self.assertIn("fixed lift, 9.4 to 31.3 m/s", found.describe())

    def test_a_header_in_feet_per_second_with_airspeeds_in_metres_per_second(self):
        found = read(xflr5(simple_rows(16.764), csv=True, speed=55.0, unit="ft/s"))
        self.assertEqual((found.kind, found.speed_m_s), (FIXED_SPEED, 16.764))

    def test_files_with_one_row_or_none(self):
        with self.assertRaisesRegex(ValueError, "no computed rows.*angles of attack"):
            read(xflr5([], kind="lift"))
        with self.assertRaisesRegex(ValueError, "only 1 row can be used.*at least 3"):
            read(xflr5(simple_rows()[:1]))
        with self.assertRaisesRegex(ValueError, "only 2 rows can be used"):
            read(vspaero(grid(2e5)[:2]))

    def test_a_whole_set_of_sideslip_angles(self):
        rows = [(*row, beta) for beta in (-15, 0, 15) for row in grid(2e5)]
        found = read(vspaero(rows, layout="exponents"))
        self.assertEqual(len(found.curves[0].rows), 13)
        self.assertEqual(found.left_out, ("26 rows with sideslip",))

    def test_vspaeros_default_reynolds_number_is_named_with_the_range_to_enter(self):
        found = polar(vspaero(grid(1e7), layout="old"), reference_chord_m=0.2)
        with self.assertRaises(Outside) as caught:
            found.coefficients(MASS, 15, SEA_LEVEL)
        message = str(caught.exception)
        for text in (
            "205,378",
            "10,000,000, which is its default",
            "ReCref from 82,200 to 493,000",
            "6 evenly spaced values",
            "the chain's Reynolds numbers from 6 to 36 m/s",
            "chord of 0.2 m",
        ):
            self.assertIn(text, message)
        self.assertEqual(caught.exception.end, "polar low ReCref")
        # The advice holds: such a file covers the whole sweep.
        advised = [82_200 + i * (493_000 - 82_200) / 5 for i in range(6)]
        better = polar(vspaero(grid(*advised, alphas=range(-2, 60))), reference_chord_m=0.2)
        for speed in endurance.SWEEP_SPEEDS_M_S:
            better.coefficients(MASS, speed, SEA_LEVEL)

    def test_an_efficiency_that_is_not_a_number_is_not_read(self):
        rows = [(2e5, 0, alpha, 0.1 * alpha, 0.01, 0.0004 * alpha**2) for alpha in range(6)]
        self.assertIn(b"nan", vspaero(rows))
        self.assertEqual(len(read(vspaero(rows)).curves[0].rows), 6)


class Flow5ToolTests(unittest.TestCase):
    """tools/flow5_polars.py, which asks the user's own flow5 for polars."""

    def test_the_inputs_hold_the_aircraft_that_the_guide_describes(self):
        path = files.ROOT / "tools" / "flow5_polars.py"
        spec = importlib.util.spec_from_file_location("flow5_polars", path)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        points = tool.airfoil(0.02, 0.4, 0.12)
        upper, lower = points[:61][::-1], points[60:]
        thickness = max(a[1] - b[1] for a, b in zip(upper, lower))
        self.assertAlmostEqual(thickness, 0.12, delta=0.001)
        self.assertAlmostEqual(max((a[1] + b[1]) / 2 for a, b in zip(upper, lower)), 0.02, places=3)
        with tempfile.TemporaryDirectory() as folder:
            script = tool.write_inputs(Path(folder), "csv")
            read = {path.stem: ET.parse(path).getroot() for path in Path(folder).rglob("*.xml")}
        self.assertEqual(script.name, "script.xml")
        self.assertEqual(set(read), {"script", *tool.PLANES, *tool.ANALYSES})
        self.assertEqual(read["script"].findtext(".//polar_text_output_format"), "csv")
        for name in tool.PLANES:
            wing = read[name].find(".//wing/Sections")
            half_span = float(wing.findall("Section")[1].findtext("y_position"))
            chord = float(wing.find("Section").findtext("Chord"))
            self.assertAlmostEqual(2 * half_span * chord, AREA)
            self.assertEqual(float(read[name].findtext(".//Point_Mass/Mass")), MASS)
        self.assertEqual(read["T2"].findtext(".//Type"), "FIXEDLIFTPOLAR")
        self.assertEqual(float(read["T1-16"].findtext(".//Fixed_Velocity")), 16)


class CurveTests(unittest.TestCase):
    def test_the_rising_part_in_any_order_of_rows(self):
        rows = simple_rows() + [(12, 1.0, 0.05, 0.05, 15), (13, 0.9, 0.05, 0.08, 15)]
        for order in (rows, rows[::-1]):
            found = read(xflr5(order))
            self.assertEqual(
                [row.cl for row in found.curves[0].rows], [0.1, 0.3, 0.5, 0.7, 0.9, 1.1]
            )
            self.assertEqual(found.left_out, ("2 rows outside the rising part of the lift curve",))
        negative_stall = [(-9, -0.2, 0.01, 0.05, 15), (-8, -0.4, 0.01, 0.04, 15), *simple_rows()]
        self.assertEqual(read(xflr5(negative_stall)).curves[0].rows[0].cl, -0.4)

    def test_drag_is_linear_in_lift_and_never_beyond_the_curve(self):
        found = fixed_speeds(15.0)
        cl = 2 * MASS * aero.G / (SEA_LEVEL.density_kg_m3 * 15**2 * AREA)
        at = found.coefficients(MASS, 15, SEA_LEVEL)
        self.assertAlmostEqual(at.cl, cl)
        self.assertAlmostEqual(at.induced_cd, 0.04 * (0.25 + (cl - 0.5) * 1.2), places=6)
        self.assertAlmostEqual(at.cd, at.induced_cd + 0.02, places=6)
        for mass, end, words in (
            (8, "polar high lift", "1.423, above the 1.100.*6.18 kg or less"),
            (0.3, "polar low lift", "0.053, below the 0.100.*0.57 kg or more"),
        ):
            with self.assertRaisesRegex(Outside, words) as caught:
                found.coefficients(mass, 15, SEA_LEVEL)
            self.assertEqual(caught.exception.end, end)
            self.assertNotIn(
                "Fly at", str(caught.exception)
            )  # no other airspeed is inside this polar's band

    def test_a_lift_refusal_names_a_speed_and_a_mass_that_the_polar_covers(self):
        found = fixed_lift()
        with self.assertRaisesRegex(Outside, r"Fly at 11\.3 m/s or faster, or compute"):
            found.coefficients(
                MASS, 9, SEA_LEVEL
            )  # the mass that 9 m/s could carry is outside the polar's range
        found.coefficients(MASS, 11.3, SEA_LEVEL)
        with self.assertRaisesRegex(
            Outside, r"Fly at 37\.4 m/s or slower, or enter a mass of 4\.00 kg or more"
        ):
            found.coefficients(MASS, 40, SEA_LEVEL)
        found.coefficients(MASS, 37.4, SEA_LEVEL)
        found.coefficients(4.0, 40, SEA_LEVEL)


class ReynoldsRuleTests(unittest.TestCase):
    def test_one_fixed_speed_covers_ten_percent(self):
        found = fixed_speeds(15.0)
        for speed in (13.5, 15, 16.5):
            found.coefficients(MASS, speed, SEA_LEVEL)
        for speed, end in ((13.4, "polar low speed"), (16.6, "polar high speed")):
            with self.assertRaisesRegex(
                Outside, f"At {speed} m/s .*13.5 to 16.5 m/s.*fixed-lift polar"
            ) as caught:
                found.coefficients(MASS, speed, SEA_LEVEL)
            self.assertEqual(caught.exception.end, end)
        self.assertEqual(found.covered_speeds(MASS, 0), "13.5 to 16.5 m/s")

    def test_the_altitude_of_the_analysis_sets_its_reynolds_number(self):
        high = aero.atmosphere(3000)
        found = fixed_speeds(15.0, altitude_m=3000)
        found.coefficients(MASS, 15, high)
        ratio = (
            high.density_kg_m3
            / high.viscosity_pa_s
            / (SEA_LEVEL.density_kg_m3 / SEA_LEVEL.viscosity_pa_s)
        )
        found.coefficients(MASS, 15 * ratio, SEA_LEVEL)
        with self.assertRaises(Outside):
            found.coefficients(MASS, 15, SEA_LEVEL)

    def test_a_family_of_speeds_is_interpolated_in_ln_reynolds_number(self):
        found = fixed_speeds(20.0, 10.0, parasite=lambda v: 0.03 if v == 10 else 0.02)
        at = found.coefficients(MASS, 14, SEA_LEVEL)
        self.assertAlmostEqual(at.cd - at.induced_cd, 0.03 - 0.01 * log(1.4) / log(2), places=6)
        self.assertEqual(
            found.covered_speeds(MASS, 0), "11.3 to 22.0 m/s"
        )  # below, the lift is too high

    def test_a_gap_wider_than_a_factor_of_two_is_not_bridged(self):
        found = fixed_speeds(12.0, 28.0)
        self.assertEqual(found.covered_speeds(MASS, 0), "11.3 to 13.2 m/s and 25.2 to 30.8 m/s")
        with self.assertRaisesRegex(
            Outside, r"10\.8 to 13\.2 m/s and 25\.2 to 30\.8 m/s.*factor of 2.*at 18\.3 m/s"
        ):
            found.coefficients(MASS, 20, SEA_LEVEL)
        bridged = fixed_speeds(12.0, 18.3, 28.0)
        self.assertEqual(bridged.covered_speeds(MASS, 0), "11.3 to 30.8 m/s")

    def test_a_fixed_lift_accepts_a_band_of_masses_at_every_speed(self):
        found = fixed_lift()
        self.assertAlmostEqual(found.curves[0].mass_kg, MASS, places=4)
        self.assertIn(
            "carries 3.50 kg at 0 m, so it stands for masses of 2.84 to 4.23 kg", found.mass_text()
        )
        for speed in (15, 20):
            for mass in (2.84, 4.23):
                found.coefficients(mass, speed, SEA_LEVEL)
            for mass in (2.83, 4.24):
                with self.assertRaisesRegex(
                    Outside, "stands for 3.50 kg and covers 2.84 to 4.23 kg"
                ) as caught:
                    found.coefficients(mass, speed, SEA_LEVEL)
                self.assertEqual(caught.exception.end, "polar mass")
        self.assertEqual(found.covered_speeds(MASS, 0), "11.3 to 37.4 m/s")
        # A refused deviation is never shown as the 10 % that the rule accepts: 10.02 % and −10.08 % round up.
        for mass, expected in ((4.2365, "10.1% above"), (2.83, "10.1% below")):
            with self.assertRaisesRegex(Outside, f"the Reynolds number is {expected}"):
                found.coefficients(mass, 15, SEA_LEVEL)

    def test_one_covered_airspeed_is_given_once(self):
        found = fixed_speeds(10.3, 25.0)
        self.assertEqual(found.covered_speeds(MASS, 0), "11.3 m/s and 22.5 to 27.5 m/s")

    def test_two_fixed_lifts_cover_the_masses_between_them(self):
        found = polar(
            *(
                xflr5(simple_rows(lift_constant=LIFT_CONSTANT * scale), kind="lift")
                for scale in (1, 2)
            )
        )
        found.coefficients(5, 18, SEA_LEVEL)
        self.assertEqual([round(curve.mass_kg, 2) for curve in found.curves], [3.5, 7.0])

    def test_vspaero_grid_uses_the_nearest_mach_number(self):
        rows = grid(2e5, 3e5, mach=0, parasite=0.02) + grid(2e5, 3e5, mach=0.2, parasite=0.04)
        found = polar(vspaero(rows), reference_chord_m=0.2)
        self.assertAlmostEqual(found.coefficients(MASS, 18, SEA_LEVEL).cd - 0.02, 0.0075, places=3)
        mixed = polar(
            vspaero(grid(2e5, mach=0.05, parasite=0.03)),
            vspaero(grid(3e5, mach=0.09)),
            reference_chord_m=0.2,
        )
        at = mixed.coefficients(MASS, 18, SEA_LEVEL)  # each Reynolds number has its own Mach number
        self.assertTrue(0.02 < at.cd - at.induced_cd < 0.03)

    def test_fast_rows_and_lone_conditions_are_left_out_and_counted(self):
        rows = grid(2e5) + grid(2e5, mach=0.5) + grid(3e5)[:2]
        self.assertEqual(
            read(vspaero(rows)).left_out,
            (
                "13 rows above Mach 0.3",
                "2 rows at a Reynolds or Mach number with under 3 usable angles",
            ),
        )

    def test_constants_agree_with_the_chain(self):
        self.assertEqual(
            aircraft_polar.CHAIN_SPEEDS_M_S,
            (endurance.SWEEP_SPEEDS_M_S[0], endurance.SWEEP_SPEEDS_M_S[-1]),
        )


class RefusalTests(unittest.TestCase):
    def test_each_refusal_says_what_is_wrong_and_what_to_do(self):
        rows = simple_rows()
        inviscid = [(a, cl, cdi, 0, v) for a, cl, cdi, _, v in rows]
        steps = [(a, cl, cdi, cdv, 10 + i) for i, (a, cl, cdi, cdv, _) in enumerate(rows)]
        cases = {
            "no viscous drag, XFLR5": (
                xflr5(inviscid),
                "CDv is zero.*switch the viscous analysis on",
            ),
            "no viscous drag, flow5": (
                flow5(inviscid),
                "CD_viscous is zero.*switch the viscous analysis on",
            ),
            "no viscous drag, VSPAERO": (vspaero(grid(2e5, parasite=0)), "CDo is zero.*ReCref"),
            "only sideslip": (xflr5([(*row, 5) for row in rows]), "sideslip.*at zero sideslip"),
            "fixed angle": (
                xflr5(
                    [
                        (4, cl, i, d, v)
                        for (_, cl, i, d, _), v in zip(rows, (9, 12, 15, 18, 21, 24))
                    ],
                    kind="angle",
                ),
                "same angle of attack, 4°.*fixed-lift",
            ),
            "another type": (xflr5(steps), "neither a fixed-speed nor a fixed-lift.*type 2"),
            "ft/s in flow5": (
                flow5(rows, speed_unit="ft/s"),
                r"V \(ft/s\) is not in m/s.*preferences",
            ),
            "lbf in flow5": (flow5(rows, force_unit="lbf"), r"Lift \(lbf\) is not in N"),
            "control polar of flow5": (
                flow5(rows, controls=[i / 10 for i in range(6)]),
                "Ctrl runs from 0 to 0.5.*control.*stability.*fixed-lift .type 2.",
            ),
            "mass range of flow5": (
                flow5(rows, masses=[3, 3, 3.2, 3.4, 3.6, 4]),
                "Mass .kg. runs from 3 to 4.*type 1",
            ),
            "stability polar of flow5 7.53, one row long": (
                flow5(
                    rows[:1],
                    version="7.53",
                    properties=files.FLOW5_PROPERTIES.replace("Nbr.", "Nb.").replace(
                        "Type 2: Fixed lift", "Type 7: Stability analysis"
                    ),
                ),
                "says Type 7: Stability analysis.*control.*stability.*fixed-lift .type 2.",
            ),
            "lb in flow5": (flow5(rows, mass_unit="lb"), r"Mass \(lb\) is not in kg"),
            "not a number": (
                xflr5(rows).replace(b" 0.500000", b"      nan"),
                "line 11: CL is 'nan', not a finite",
            ),
            # float() alone would read the next two as 500000 and 0.5.
            "underscore in a number": (
                xflr5(rows).replace(b" 0.500000", b" 0_500000"),
                "line 11: CL is '0_500000', not a finite",
            ),
            "digits of another script": (
                xflr5(rows).replace(b" 0.500000", " ٠.٥".encode()),
                "line 11: CL is '٠.٥', not a finite",
            ),
            "not-a-number of the Windows C runtime": (
                xflr5(rows).replace(b" 0.500000", b"  -1.#IND"),
                "line 11: CL is '-1.#IND', not a finite",
            ),
            "cut row": (
                xflr5(rows)[:-40],
                "line 14 has 10 values under 13 column headings.*export it again",
            ),
            "cut first row of flow5 7.57": (
                flow5(rows, version="7.57").replace(b"        0.1  ", b"", 1),  # its CL
                "line 6 has 56 values under 57 column headings.*export it again",
            ),
            "fast VSPAERO": (
                vspaero(grid(2e5, mach=0.78)),
                "Mach 0.78, above the 0.3.*Mach number of the flight",
            ),
            "no Reynolds number": (
                vspaero(grid(0)),
                "Reynolds number 0 million is not possible.*ReCref",
            ),
            "too large": (b" " * 1_000_001, "larger than the 1 MB limit"),
            "an airfoil": (
                b"XFOIL\n   alpha    CL        CD       CDp       CM\n",
                "airfoil section.*Import polar… in the Wing step",
            ),
            "anything else": (b"hello", "column headings.*not found.*XFLR5"),
        }
        for what, (raw, expected) in cases.items():
            with (
                self.subTest(what),
                self.assertRaisesRegex(ValueError, f"(?s)^file.txt: .*{expected}"),
            ):
                read(raw, "file.txt")

    def test_a_constant_control_position_is_read(self):
        found = read(flow5(simple_rows(), controls=[0.5] * 6))
        self.assertEqual((found.kind, len(found.curves[0].rows)), (FIXED_SPEED, 6))

    def test_total_drag_below_its_induced_part(self):
        raw = xflr5(simple_rows()).replace(b" 0.030000", b" 0.009000")
        with self.assertRaisesRegex(
            ValueError, "line 11: the drag coefficient 0.009 is below its induced part, 0.01. Check"
        ):
            read(raw)

    def test_files_that_do_not_belong_together(self):
        rows = simple_rows()
        for other, expected in (
            (flow5(rows), "differ in the tool, XFLR5 and flow5"),
            (xflr5(simple_rows(20), plane="Other"), "differ in the plane, Test plane and Other"),
            (xflr5(simple_rows(lift_constant=200)), "differ in the kind of polar, fixed-speed and"),
            (xflr5(rows, plane="Test plane"), "polar-1.txt and polar-2.txt.*the same airspeed"),
        ):
            with self.subTest(expected), self.assertRaisesRegex(ValueError, expected):
                polar(xflr5(rows), other)
        with self.assertRaisesRegex(ValueError, "differ in the plane, Test plane and Other"):
            polar(
                flow5(rows, properties=files.FLOW5_PROPERTIES),
                flow5(simple_rows(20), plane="Other", properties=files.FLOW5_PROPERTIES),
            )
        for count in (0, 9):
            with self.assertRaisesRegex(ValueError, f"{count} files were chosen. Load one to 8"):
                read_files([(xflr5(rows), "a.txt")] * count)
        with self.assertRaisesRegex(ValueError, "the same mass"):
            polar(*[xflr5(simple_rows(lift_constant=LIFT_CONSTANT), kind="lift")] * 2)
        with self.assertRaisesRegex(ValueError, "the same Reynolds number and Mach number"):
            polar(vspaero(grid(2e5)), vspaero(grid(2e5, 3e5)), reference_chord_m=0.2)

    def test_reference_values(self):
        raw = xflr5(simple_rows())
        for options, expected in (
            ({"area": 0}, "reference area must be"),
            ({"altitude_m": 12_000}, "0 and 11,000 m"),
        ):
            with self.assertRaisesRegex(ValueError, expected):
                polar(raw, **options)
        with self.assertRaisesRegex(ValueError, "reference chord"):
            polar(vspaero(grid(2e5)))
        polar(flow5(simple_rows(), area=0.4), area=0.407)
        with self.assertRaisesRegex(ValueError, r"reference area of 0\.4 m² at 0 m, not 0\.41 m²"):
            polar(flow5(simple_rows(), area=0.4), area=0.41)
        with self.assertRaisesRegex(ValueError, r"0\.6\d* m² at 5,000 m"):
            polar(flow5(simple_rows(), area=0.4), area=0.4, altitude_m=5000)


class ChainTests(unittest.TestCase):
    def sample(self, path=files.FIXED_LIFT_SAMPLE, **reference):
        return read_polars([(path.read_bytes(), path.name)], AREA, **reference)

    def test_the_samples_are_what_the_tests_generate(self):
        for path, make in (
            (files.FIXED_LIFT_SAMPLE, files.fixed_lift_sample),
            (files.VSPAERO_SAMPLE, files.vspaero_sample),
        ):
            self.assertEqual(path.read_bytes().replace(b"\r\n", b"\n"), make())
            self.assertIn("synthetic", path.name)
        self.assertIn("not XFLR5 output", self.sample().plane)

    def test_the_fixed_lift_sample_reproduces_the_chain(self):
        """The roadmap's acceptance check: the endurance at each speed of the sample within 0.1 %."""
        for base in (
            EnduranceCase(),
            EnduranceCase(
                propeller=endurance.apc_reference_propeller(), propeller_diameter_m=0.3048
            ),
        ):
            case = replace(base, aircraft_polar=self.sample(), parasite_drag_area_m2=0)
            compared = 0
            for wing, plane in zip(
                endurance.sweep(base).points, endurance.sweep(case).points, strict=True
            ):
                self.assertEqual(wing.chain is None, plane.chain is None, wing.speed_m_s)
                if wing.chain:
                    compared += 1
                    self.assertLess(
                        abs(plane.chain.endurance_min / wing.chain.endurance_min - 1), 1e-3
                    )
            self.assertGreater(compared, 15)

    def test_the_vspaero_sample_is_near_the_chain(self):
        case = replace(
            EnduranceCase(),
            aircraft_polar=self.sample(files.VSPAERO_SAMPLE, reference_chord_m=0.2),
            parasite_drag_area_m2=0,
        )
        for speed in (12, 15, 20):
            ratio = (
                endurance.chain(case, speed).endurance_min
                / endurance.chain(EnduranceCase(), speed).endurance_min
            )
            self.assertLess(abs(ratio - 1), 0.02)

    def test_the_parasite_drag_area_is_added_to_the_polar(self):
        found = fixed_lift()
        wing = EnduranceCase().wing
        clean, dirty = (endurance.drag(wing, 15, area, aircraft_polar=found) for area in (0, 0.006))
        q = SEA_LEVEL.density_kg_m3 * 15**2 / 2
        at = found.coefficients(wing.mass_kg, 15, SEA_LEVEL)
        self.assertAlmostEqual(clean.total_drag_n, q * AREA * at.cd, places=9)
        self.assertAlmostEqual(dirty.total_drag_n - clean.total_drag_n, q * 0.006, places=9)
        self.assertAlmostEqual(clean.induced_drag_n, q * AREA * at.induced_cd, places=9)
        case = EnduranceCase(aircraft_polar=found, parasite_drag_area_m2=0.006)
        step = endurance.chain(case, 15).step("Parasite drag")
        self.assertAlmostEqual(step.value, q * 0.006, places=9)
        self.assertEqual(step.basis, "assumed")
        profile = endurance.chain(case, 15).step("Wing profile drag")
        self.assertEqual(profile.basis, "model")
        for text in (
            "Whole aircraft, not the wing alone",
            "XFLR5 6.62 fixed-lift polar",
            found.files[0].sha256[:12],
        ):
            self.assertIn(text, profile.source)

    def test_the_wings_own_inputs_are_not_used_or_checked(self):
        found = fixed_lift()
        odd = replace(EnduranceCase().wing, chord_m=2.0, area_m2=0.1, span_efficiency=0.5)
        self.assertEqual(
            endurance.chain(EnduranceCase(wing=odd, aircraft_polar=found), 15).endurance_min,
            endurance.chain(EnduranceCase(aircraft_polar=found), 15).endurance_min,
        )
        for change, expected in (
            ({"mass_kg": 0}, "supported mass"),
            ({"altitude_m": -1}, "altitude"),
        ):
            wing = replace(EnduranceCase().wing, **change)
            with self.assertRaisesRegex(ValueError, expected) as caught:
                endurance.sweep(EnduranceCase(wing=wing, aircraft_polar=found))
            self.assertNotIsInstance(caught.exception, endurance.Refused)

    def test_a_sweep_without_a_flight_names_the_nearest_reason(self):
        base, wing = EnduranceCase(), EnduranceCase().wing
        cases = (
            (
                fixed_speeds(15.0),
                9,
                "At 16.5 m/s level flight needs",
                "larger wing",
            ),  # not the Reynolds number
            (fixed_lift(), 6, "stands for 3.50 kg", "not 6.00 kg"),
            (
                polar(vspaero(grid(1e7)), reference_chord_m=0.2),
                3.5,
                "At 36.0 m/s and a reference chord",
                "its default",
            ),
            (
                fixed_speeds(60.0),
                3.5,
                "At 36.0 m/s the flight is outside the 54.0 to 66.0 m/s",
                "fixed-lift",
            ),
            (
                fixed_speeds(3.0),
                3.5,
                "At 6.0 m/s the flight is outside the 2.7 to 3.3 m/s",
                "fixed-lift",
            ),
        )
        for found, mass, *texts in cases:
            result = endurance.sweep(
                replace(base, wing=replace(wing, mass_kg=mass), aircraft_polar=found)
            )
            self.assertIsNone(result.best_endurance_speed_m_s)
            reason = endurance.no_flight_reason(result)
            for text in texts:
                self.assertIn(text, reason)
        ends = {end for end, _ in endurance.POLAR_ENDS}
        self.assertLessEqual(ends, set(endurance.WING_ENDS))

    def test_a_flight_above_mach_0_3_is_refused(self):
        with self.assertRaisesRegex(endurance.Refused, "Mach number is 0.32"):
            endurance.drag(EnduranceCase().wing, 110, 0, aircraft_polar=fixed_speeds(110.0))

    def test_the_export_names_the_polar_and_leaves_out_the_wing(self):
        found = fixed_lift()
        case = EnduranceCase(aircraft_polar=found)
        row = next(csv.DictReader(io.StringIO(endurance.sweep_csv(case, endurance.sweep(case)))))
        for name in endurance.REPLACED_COLUMNS:
            self.assertEqual(row[name], "", name)
        self.assertEqual(float(row["mass_kg"]), 3.5)
        self.assertAlmostEqual(float(row["aircraft_polar_masses_kg"]), 3.5, places=4)
        expected = {
            "tool": "XFLR5",
            "version": "6.62",
            "plane": "Test plane",
            "kind": "fixed-lift",
            "files": "polar-1.txt",
            "sha256": found.files[0].sha256,
            "reference_area_m2": "0.4",
            "altitude_m": "0.0",
            "reference_chord_m": "",
            "speeds_m_s": "",
        }
        for name, value in expected.items():
            self.assertEqual(row[f"aircraft_polar_{name}"], value, name)
        grid_case = EnduranceCase(
            aircraft_polar=polar(vspaero(grid(2e5, 3e5)), reference_chord_m=0.2)
        )
        columns = endurance.case_columns(grid_case)
        self.assertEqual(
            (
                columns["aircraft_polar_reynolds"],
                columns["aircraft_polar_reference_chord_m"],
                columns["aircraft_polar_mach"],
            ),
            ("200000 | 300000", 0.2, "0"),
        )
        columns = endurance.case_columns(EnduranceCase(aircraft_polar=fixed_speeds(12.0, 28.0)))
        self.assertEqual(
            {
                name: columns[f"aircraft_polar_{name}"]
                for name in ("kind", "speeds_m_s", "masses_kg")
            },
            {"kind": "fixed-speed", "speeds_m_s": "12 | 28", "masses_kg": ""},
        )

    def test_without_a_polar_only_empty_columns_are_added_at_the_end(self):
        names = [f"aircraft_polar_{name}" for name in aircraft_polar.EXPORT_COLUMNS]
        for case in (
            EnduranceCase(),
            EnduranceCase(
                propeller=endurance.apc_reference_propeller(), propeller_diameter_m=0.3048
            ),
        ):
            columns = endurance.case_columns(case)
            self.assertEqual(list(columns)[-len(names) - 1 :], [*names, "motors_count"])
            self.assertEqual({columns[name] for name in names}, {""})
            self.assertEqual(columns["area_m2"], 0.4)


class DesignSweepTests(unittest.TestCase):
    CASE = EnduranceCase(aircraft_polar=fixed_lift(), parasite_drag_area_m2=0.004)

    def test_the_wing_cannot_vary(self):
        for name, text in (("area_m2", "wing planform area"), ("chord_m", "wing chord")):
            with self.assertRaisesRegex(
                ValueError,
                f"The {text} cannot vary while a whole-aircraft polar is loaded.*"
                f"Press Clear whole-aircraft polar",
            ):
                design_sweep.check_inputs(self.CASE, "parallel_cells", name)
        design_sweep.check_inputs(self.CASE, "parallel_cells", "parasite_drag_area_m2")

    def test_each_designs_mass_goes_through_the_rule(self):
        result = design_sweep.sweep(self.CASE, "mass_kg", (3.0, 4.2), "parallel_cells", (3, 5))
        light, _, heavy, beyond = result.designs
        self.assertEqual(
            [design.chain is None for design in result.designs], [False, False, False, True]
        )
        self.assertEqual(
            light.chain.endurance_min,
            endurance.sweep(light.case)
            .points[round((light.airspeed_m_s - 6) * 2)]
            .chain.endurance_min,
        )
        self.assertIn("covers 2.84 to 4.23 kg, not 4.57 kg", beyond.refusal)
        text = design_sweep.detail(result, heavy)
        self.assertNotIn("aspect ratio", text)
        self.assertIn("with a mass of 4.20 kg. The mass is", text)
        row = next(csv.DictReader(io.StringIO(design_sweep.design_csv(result))))
        self.assertEqual((row["area_m2"], row["aircraft_polar_tool"]), ("", "XFLR5"))


class FlightPowerTests(unittest.TestCase):
    CASE = EnduranceCase(aircraft_polar=fixed_lift(), parasite_drag_area_m2=0.004)

    def test_the_prediction_equals_the_chains_pack_power_in_level_flight(self):
        for speed in (12, 15, 20):
            predicted = flight_power.battery_power_w(self.CASE, speed, 0, 0, 16, 0.004)
            self.assertAlmostEqual(
                predicted, endurance.chain(self.CASE, speed).value("Pack power"), places=9
            )
        wing = flight_power.battery_power_w(
            replace(self.CASE, aircraft_polar=None), 15, 0, 0, 16, 0.004
        )
        self.assertNotAlmostEqual(predicted, wing, places=1)

    def test_the_check_and_its_fit_use_the_polar(self):
        case = replace(self.CASE, aircraft_polar=fixed_lift(altitude_m=0))
        result = flight_power.check(flown_at((13, 16, 19)), case)
        for point in result.points:
            expected = flight_power.battery_power_w(
                case, point.airspeed_m_s, point.altitude_m, point.climb_m_s, point.voltage_v, 0.004
            )
            self.assertAlmostEqual(point.predicted_power_w, expected, places=9)
        self.assertIsNotNone(result.fitted_drag_area_m2)
        row = next(csv.DictReader(io.StringIO(flight_power.check_csv(result))))
        self.assertEqual((row["area_m2"], row["chord_m"], row["section_data"]), ("", "", ""))
        self.assertEqual(
            (row["aircraft_polar_tool"], row["aircraft_polar_kind"]), ("XFLR5", "fixed-lift")
        )
        plain = flight_power.check(flown_at((13, 16, 19)), replace(case, aircraft_polar=None))
        row = next(csv.DictReader(io.StringIO(flight_power.check_csv(plain))))
        self.assertEqual((row["area_m2"], row["aircraft_polar_tool"]), ("0.4", ""))


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.endurance

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def load(self, *raws, answer=QDialog.Accepted, name="polar-", **values):
        """Press the button, choose the files, set the dialog's fields and answer it. Returns the dialogs shown."""
        paths, shown = [], []
        for i, raw in enumerate(raws, 1):
            paths.append(self.folder / f"{name}{i}.txt")
            paths[-1].write_bytes(raw)

        def execute(dialog):
            shown.append(dialog)
            for field, value in values.items():
                getattr(dialog, field).setValue(value)
            return answer

        with (
            patch.object(
                QFileDialog, "getOpenFileNames", return_value=([str(path) for path in paths], "")
            ),
            patch.object(AircraftPolarDialog, "exec", execute),
        ):
            self.card.load_aircraft_polar.click()
        return shown

    def test_load_and_clear(self):
        card, parasite = self.card, self.card.inputs["parasite_drag_area_m2"]
        parasite.setValue(0.005)
        before = card.case()
        self.assertTrue(card.clear_aircraft_polar.isHidden())  # nothing to clear yet
        self.assertFalse(card.own_files.is_open())
        (dialog,) = self.load(files.fixed_lift_sample())
        self.assertFalse(card.clear_aircraft_polar.isHidden())
        self.assertTrue(card.own_files.is_open())
        self.assertEqual((dialog.area.value(), dialog.other.value()), (0.4, 0))
        self.assertIn("carries 3.50 kg at 0 m", dialog.state.text())
        case = card.case()
        self.assertEqual(case.aircraft_polar.kind, FIXED_LIFT)
        self.assertEqual((parasite.value(), case.parasite_drag_area_m2), (0, 0))
        self.assertIn("leaves out", parasite.toolTip())
        self.assertFalse(card.aircraft_note.isHidden())
        for text in (
            "XFLR5 6.62 fixed-lift polar",
            "polar-1.txt",
            "0.4 m²",
            "it covers 11.5 to 33.5 m/s",
            "section data, chord, area and span efficiency are not used",
            "Loading set Parasite drag area from 0.0050 m² to 0",
        ):
            self.assertIn(text, card.aircraft_note.text())
        self.assertEqual(card.aircraft_note.textFormat(), Qt.PlainText)
        self.assertEqual(card.result.best_endurance_speed_m_s, 11.5)
        parasite.setValue(0.002)  # what the polar leaves out
        self.assertEqual(card.case().parasite_drag_area_m2, 0.002)
        self.load(xflr5(simple_rows()))  # a second polar in place of the first
        self.assertEqual(parasite.value(), 0)
        self.assertIn(
            "set Parasite drag area from 0.0020 m² to 0", card.aircraft_note.text()
        )  # the entry it replaced
        self.load(xflr5(simple_rows()))
        self.assertNotIn("Loading set", card.aircraft_note.text())
        self.assertIn(
            "Enter as Parasite drag area only the drag that the polar leaves out",
            card.aircraft_note.text(),
        )
        card.clear_aircraft_polar.click()
        self.assertEqual(card.case(), before)
        self.assertEqual(parasite.value(), 0.005)
        self.assertTrue(card.aircraft_note.isHidden())
        self.assertTrue(card.clear_aircraft_polar.isHidden())
        self.assertIn("fuselage, tail and gear", parasite.toolTip())

    def test_a_failed_or_cancelled_load_changes_nothing(self):
        card, before = self.card, self.card.case()
        summary = card.summary.text()
        self.load(xflr5(simple_rows()), answer=QDialog.Rejected)
        self.assertEqual((card.case(), card.summary.text()), (before, summary))
        with patch.object(QFileDialog, "getOpenFileNames", return_value=([], "")):
            card.load_aircraft_polar.click()
        self.assertEqual(card.case(), before)
        self.assertEqual(self.load(b"hello"), [])  # no dialog for a file that cannot be read
        self.assertIn(
            "column headings of a whole-aircraft polar were not found", card.status.text()
        )
        self.assertIn("The drag of the chain is unchanged.", card.status.text())
        with patch.object(
            QFileDialog, "getOpenFileNames", return_value=([str(self.folder / "missing.txt")], "")
        ):
            card.load_aircraft_polar.click()
        self.assertIn("missing.txt could not be read", card.status.text())
        self.assertEqual(card.case(), before)
        self.assertEqual(card.inputs["parasite_drag_area_m2"].value(), before.parasite_drag_area_m2)

    def test_the_dialog_asks_for_vspaeros_chord_and_checks_flow5s_area(self):
        (dialog,) = self.load(vspaero(grid(1e5, 2e5, 3e5)), other=0.25)
        self.assertTrue(dialog.other.accessibleName().startswith("Reference chord"))
        self.assertEqual(self.card.case().aircraft_polar.chord_m, 0.25)
        dialog = AircraftPolarDialog(
            read_files([(flow5(simple_rows(), area=0.4), "a.csv")]), aero.WingCase(area_m2=0.5)
        )
        ok = dialog.buttons.button(QDialogButtonBox.Ok)
        self.assertFalse(ok.isEnabled())
        self.assertIn("reference area of 0.4 m²", dialog.state.text())
        dialog.area.setValue(0.4)
        self.assertTrue(ok.isEnabled())
        self.assertEqual(dialog.polar.tool, "flow5")
        dialog.deleteLater()

    def test_one_fixed_speed_says_why_the_rest_is_refused(self):
        self.load(xflr5(simple_rows()))
        for expected in (
            "Evaluated from 13.5 to 16.5 m/s",
            "Slower: At 13.0 m/s the flight is outside the 13.5 to 16.5",
        ):
            self.assertIn(expected, self.card.limits_note.text())
        for expected in (  # beside the best speeds, because it changes what they mean
            "One fixed-speed polar covers only",
            "A fixed-lift polar, or polars at more airspeeds",
        ):
            self.assertIn(expected, self.card.summary.text())
        self.assertIsNotNone(self.card.chain)
        self.card.clear_aircraft_polar.click()
        self.assertNotIn("fixed-speed", self.card.summary.text())

    def test_the_cards_below_follow(self):
        sweep = self.panel.design_sweep
        self.load(files.fixed_lift_sample())
        self.assertIn("The wing planform area cannot vary while", sweep.status.text())
        self.assertIn("No effect while a whole-aircraft polar is loaded", sweep.wing_mass.toolTip())
        self.card.clear_aircraft_polar.click()
        self.assertNotIn("cannot vary", sweep.status.text())
        self.assertIn("each square metre", sweep.wing_mass.toolTip())

    def test_a_loaded_polar_does_not_widen_the_page(self):
        content = self.panel.findChild(QScrollArea).widget()
        self.app.processEvents()
        before = content.minimumSizeHint().width()
        for raw in (xflr5(simple_rows(), plane="ALongName" * 30), b"not a polar"):
            self.load(raw, name="long-file-name-" * 8)
            self.app.processEvents()
            self.assertLessEqual(content.minimumSizeHint().width(), before)
        self.assertIn("long-file-name-long", self.card.status.text())
        self.assertIn("long-file-name-long", self.card.aircraft_note.text())


if __name__ == "__main__":
    unittest.main()
