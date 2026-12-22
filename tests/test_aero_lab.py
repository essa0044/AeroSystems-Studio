import csv
import hashlib
import os
import re
import tempfile
import unittest
from dataclasses import replace
from math import degrees, isclose, pi, sqrt
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRectF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QDialog, QFileDialog, QLabel, QTableWidget

from aerostudio import __version__, aero_lab, charts, polar_import
from aerostudio.aero_lab import (
    OutsideData,
    WingCase,
    atmosphere,
    polar_curve,
    read_tunnel_runs,
    rectangular_wing_loading,
    section_point,
    solve,
    steep_segments,
    tunnel_runs,
)
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_page import tab_traps

# A small drag-polar file in the UIUC layout of E387C.DRG, for the loader's malformed-file checks.
# The SHA-256 of the bundled data file, which docs/aerodynamics-data.md quotes (review finding ENG-AERO-8).
ROOT = Path(__file__).resolve().parents[1]
XFOIL_SAMPLE = ROOT / "examples" / "design-tools" / "e387-xfoil-polar-sample.txt"
E387C_SHA256 = "16a30226146ed17f3e3fe4e1da0a09266e54bb891d2347be7b8823558c492bfe"
# The polar export's columns before ENG-AERO-8 added its provenance after them.
EXPORT_COLUMNS = [
    "source",
    "section",
    "row_type",
    "reynolds",
    "q_pa",
    "altitude_m",
    "speed_m_s",
    "chord_m",
    "area_m2",
    "mass_kg",
    "effective_alpha_deg",
    "span_efficiency",
    "balance_lift",
    "sample_alpha_deg",
    "section_cl",
    "section_cd",
    "wing_lift_n",
    "profile_drag_n",
    "induced_drag_n",
    "inside_steep_segment",
    "root_section_cl",
]
PROVENANCE_COLUMNS = [
    "geometric_alpha_deg",
    "air_density_kg_m3",
    "dynamic_viscosity_pa_s",
    "temperature_k",
    "mach_number",
    "aspect_ratio",
    "lower_run_reynolds",
    "upper_run_reynolds",
    "studio_version",
    "data_file",
    "data_sha256",
]

SYNTHETIC_DRG = """TEST.DRG
::::::::::::::
Airfoil: TEST
Comment: two short synthetic runs

Number of Reynolds #'s:
2

Average Reynolds #:
100000
Number of angles of attack:
3
 alpha  /   Cl   /  Cd   /  Spanwise Cd's >>>
 -2.00   0.100   0.0200  0.0201   0.0199
  0.00   0.300   0.0150  0.0149   0.0151
  2.00   0.500   0.0160  0.0161   0.0159
Tabulated from data in file test1.dat & reduced using program C06.01

Average Reynolds #:
200000
Number of angles of attack:
3
 alpha  /   Cl   /  Cd   /  Spanwise Cd's >>>
 -2.10   0.120   0.0150  0.0151   0.0149
  0.10   0.320   0.0100  0.0099   0.0101
  2.10   0.520   0.0110  0.0111   0.0109
Tabulated from data in file test2.dat & reduced using program C06.01

File test.drg created using program C06.01
::::::::::::::
"""
MIDDLE_ROW = "  0.00   0.300   0.0150  0.0149   0.0151\n"
LAST_ROW = "  2.00   0.500   0.0160  0.0161   0.0159\n"
SECOND_RUN = SYNTHETIC_DRG[
    SYNTHETIC_DRG.index("Average Reynolds #:\n200000") : SYNTHETIC_DRG.index("File test")
]

# Each malformed variant of SYNTHETIC_DRG, with the message the loader gives after the file name.
MALFORMED_DRG = [
    ("empty file", "", ": the header has no 'Number of Reynolds #'s:' line."),
    (
        "missing header line",
        SYNTHETIC_DRG.replace("Number of Reynolds #'s:\n2\n", ""),
        ": the header has no 'Number of Reynolds #'s:' line.",
    ),
    (
        "file ends after the header line",
        SYNTHETIC_DRG[: SYNTHETIC_DRG.index("#'s:\n") + 5],
        ", line 6: 'Number of Reynolds #'s:' must be followed by a whole number, but the file ends.",
    ),
    (
        "missing run count",
        SYNTHETIC_DRG.replace("#'s:\n2\n", "#'s:\n"),
        ", line 8: 'Number of Reynolds #'s:' must be followed by a whole number, not 'Average Reynolds #:'.",
    ),
    (
        "run count not a number",
        SYNTHETIC_DRG.replace("#'s:\n2\n", "#'s:\ntwo\n"),
        ", line 7: 'Number of Reynolds #'s:' must be followed by a whole number, not 'two'.",
    ),
    (
        "wrong run count",
        SYNTHETIC_DRG.replace("#'s:\n2\n", "#'s:\n5\n"),
        ", line 7: the header declares 5 Reynolds-number runs, but the file holds 2.",
    ),
    (
        "no runs declared",
        SYNTHETIC_DRG.replace("#'s:\n2\n", "#'s:\n0\n"),
        ", line 7: the header declares 0 Reynolds-number runs; a file needs at least one.",
    ),
    (
        "two airfoils in one file",
        SYNTHETIC_DRG + SYNTHETIC_DRG,
        ": the file has 2 'Number of Reynolds #'s:' lines; the lab reads one airfoil per file.",
    ),
    (
        "bad Reynolds number",
        SYNTHETIC_DRG.replace("100000", "1OOOOO"),
        ", line 10: 'Average Reynolds #:' must be followed by a whole number, not '1OOOOO'.",
    ),
    (
        "zero Reynolds number",
        SYNTHETIC_DRG.replace("100000", "0"),
        ", line 10: Reynolds number 0 is not positive.",
    ),
    (
        "runs out of Reynolds-number order",
        SYNTHETIC_DRG.replace("100000", "300000"),
        ", line 20: the run at Re 200,000 follows the run at Re 300,000; runs must be in increasing "
        "Reynolds-number order.",
    ),
    (
        "missing angle count line",
        SYNTHETIC_DRG.replace("Number of angles of attack:\n3\n", "", 1),
        ", line 9: the run at Re 100,000 has no 'Number of angles of attack:' line.",
    ),
    (
        "missing angle count",
        SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n", 1),
        ", line 12: 'Number of angles of attack:' must be followed by a whole number, not "
        "'alpha  /   Cl   /  Cd   /  Spanwise Cd's >>>'.",
    ),
    (
        "wrong angle count",
        SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n4\n", 1),
        ", line 12: the run at Re 100,000 declares 4 angles of attack but lists 3.",
    ),
    (
        "single angle",
        SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n1\n", 1).replace(MIDDLE_ROW + LAST_ROW, ""),
        ", line 12: the run at Re 100,000 declares 1 angle of attack; a polar needs at least two.",
    ),
    (
        "missing column header",
        SYNTHETIC_DRG.replace(" alpha  /   Cl   /  Cd   /  Spanwise Cd's >>>\n", "", 1),
        ", line 12: the run at Re 100,000 has no column header ending in '>>>' after its angle count.",
    ),
    (
        "bad number",
        SYNTHETIC_DRG.replace(MIDDLE_ROW, MIDDLE_ROW.replace("0.300", "0.3OO")),
        ", line 15: '0.3OO' is not a number.",
    ),
    (
        "short row",
        SYNTHETIC_DRG.replace(MIDDLE_ROW, "  0.00   0.300\n"),
        ", line 15: expected angle, lift coefficient and drag coefficient, found '0.00   0.300'.",
    ),
    (
        "value not finite",
        SYNTHETIC_DRG.replace(MIDDLE_ROW, MIDDLE_ROW.replace("0.0150", "nan", 1)),
        ", line 15: 'nan' is not a finite number.",
    ),
    (
        "drag coefficient not positive",
        SYNTHETIC_DRG.replace(MIDDLE_ROW, MIDDLE_ROW.replace("0.0150", "0.0000", 1)),
        ", line 15: drag coefficient 0.0000 is not positive.",
    ),
    (
        "return (hysteresis) sweep",
        SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n4\n", 1).replace(
            LAST_ROW, LAST_ROW + "  1.00   0.420   0.0170  0.0171   0.0169\n"
        ),
        ", line 17: angle 1.00° does not increase from 2.00° in the run at Re 100,000. For a return sweep, "
        "select 'rising' or 'falling' explicitly.",
    ),
    (
        "repeated angle",
        SYNTHETIC_DRG.replace(LAST_ROW, LAST_ROW.replace("2.00", "0.00")),
        ", line 16: angle 0.00° does not increase from 0.00° in the run at Re 100,000. For a return sweep, "
        "select 'rising' or 'falling' explicitly.",
    ),
    (
        "runs without common angles",
        SYNTHETIC_DRG.replace(
            SECOND_RUN,
            SECOND_RUN.replace(" -2.10", "  4.10")
            .replace("  0.10", "  5.10")
            .replace("  2.10", "  6.10"),
        ),
        ": the runs at Re 100,000 and 200,000 share no angle range, so no polar can be interpolated between them.",
    ),
    (
        "not ASCII",
        SYNTHETIC_DRG.replace("synthetic", "synthétique"),
        ", line 4: the file is not ASCII text.",
    ),
]


class WingStudyTests(unittest.TestCase):
    def test_coesa_against_published_pds_atmosphere_table(self):
        for height, temperature, pressure, density in [
            (0, 288.15, 101325, 1.2250),
            (1000, 281.65, 89874.5705, 1.1116),
            (3000, 268.65, 70108.5447, 0.9091),
        ]:
            with self.subTest(height=height):
                result = atmosphere(height)
                self.assertAlmostEqual(result.temperature_k, temperature, delta=0.01)
                self.assertAlmostEqual(result.pressure_pa, pressure, delta=1)
                self.assertAlmostEqual(result.density_kg_m3, density, delta=0.0001)

    def test_uiuc_table_knot_and_omitted_run_cross_check(self):
        all_runs = tunnel_runs()
        self.assertEqual(sum(len(run.points) for run in all_runs), 76)
        p = section_point(polar_curve(199604)[0], 4.15)
        self.assertEqual((p.cl, p.cd), (0.779, 0.0141))
        omitted = tuple(run for run in all_runs if run.reynolds != 199604)
        held_out = section_point(polar_curve(199604, omitted)[0], 4.15)
        # Straight-line interpolation in Re and cd gave 0.76489 (-1.81 %) and 0.01963 (+39.2 %).
        self.assertAlmostEqual(held_out.cl, 0.77377, places=5)
        self.assertAlmostEqual(held_out.cd, 0.01564, places=5)

    def test_log_reynolds_interpolation_predicts_a_held_out_run(self):
        # Review finding ENG-AERO-2: straight-line interpolation gave a mean drag error of +21.5 %
        # (RMSE 25.5 %) across the held-out run's angles.
        runs = tunnel_runs()
        held = next(run for run in runs if run.reynolds == 199604)
        curve = polar_curve(held.reynolds, tuple(run for run in runs if run is not held))[0]
        errors = [
            section_point(curve, p.alpha_deg).cd / p.cd - 1
            for p in held.points
            if curve[0].alpha_deg <= p.alpha_deg <= curve[-1].alpha_deg
        ]
        self.assertEqual(len(errors), 15)
        self.assertAlmostEqual(sum(errors) / len(errors), 0.067, delta=0.005)
        self.assertAlmostEqual(
            (sum(e * e for e in errors) / len(errors)) ** 0.5, 0.087, delta=0.005
        )

    def test_induced_drag_and_inverse_lift_condition(self):
        case = WingCase()
        direct = solve(case)
        inverse = solve(replace(case, mass_kg=direct.lift_n / 9.80665, balance_lift=True))
        self.assertAlmostEqual(inverse.weight_n, inverse.lift_n)
        self.assertAlmostEqual(inverse.operating_point.alpha_deg, case.effective_alpha_deg)
        self.assertGreater(direct.geometric_alpha_deg, case.effective_alpha_deg)
        lower_efficiency = solve(replace(case, span_efficiency=0.65))
        self.assertEqual(lower_efficiency.lift_n, direct.lift_n)
        self.assertGreater(lower_efficiency.induced_drag_n, direct.induced_drag_n)

    def test_aspect_ratio_range_includes_both_ends(self):
        # Review finding ENG-AERO-5: 0.16 / 0.2**2 is 3.999999999999999 in floating point, so chord 0.200 m with
        # area 0.160 m² was rejected as "Aspect ratio is 4.00", against the documented 4 <= AR <= 25.
        for chord, area, aspect_ratio in (
            (0.2, 0.16, 4),
            (0.1, 0.04, 4),
            (0.18, 0.81, 25),
            (0.2, 1.0, 25),
        ):
            with self.subTest(chord=chord, area=area):
                result = solve(replace(WingCase(), chord_m=chord, area_m2=area))
                self.assertAlmostEqual(result.aspect_ratio, aspect_ratio, places=12)
        # Just outside: one step of the area input either side, and the nearest misses that three-decimal
        # inputs allow, which differ from an end by about 3e-7 of it and so still show their digits.
        for chord, area, shown in (
            (0.2, 0.159, "3.97"),
            (0.2, 1.001, "25.02"),
            (0.18, 0.811, "25.03"),
            (1.999, 15.984, "3.999999"),
            (0.894, 19.981, "25.00013"),
        ):
            with self.subTest(chord=chord, area=area):
                with self.assertRaises(ValueError) as caught:
                    solve(replace(WingCase(), chord_m=chord, area_m2=area))
                self.assertEqual(
                    str(caught.exception),
                    f"Aspect ratio is {shown}. Choose area and chord for a study range of 4–25.",
                )

    def test_loader_reads_the_header_counts_of_a_synthetic_file(self):
        with tempfile.TemporaryDirectory() as directory:
            for ending in ("\n", "\r\n"):  # the bundled file has Windows line endings
                path = Path(directory) / "TEST.DRG"
                path.write_bytes(SYNTHETIC_DRG.replace("\n", ending).encode("ascii"))
                with self.subTest(ending=repr(ending)):
                    runs = read_tunnel_runs(path)
                    self.assertEqual([run.reynolds for run in runs], [100000, 200000])
                    self.assertEqual(
                        [(p.alpha_deg, p.cl, p.cd) for p in runs[0].points],
                        [(-2.0, 0.1, 0.02), (0.0, 0.3, 0.015), (2.0, 0.5, 0.016)],
                    )
                    self.assertEqual(runs[1].points[-1], aero_lab.PolarPoint(2.1, 0.52, 0.011))
        bundled = read_tunnel_runs(aero_lab.DATA_FILE)
        self.assertEqual(bundled, tunnel_runs())
        self.assertEqual([len(run.points) for run in bundled], [16, 15, 15, 15, 15])

    def test_return_sweeps_keep_each_measured_branch_and_peak(self):
        text = SYNTHETIC_DRG.replace("attack:\n3\n", "attack:\n5\n")
        text = text.replace(LAST_ROW, LAST_ROW + "2 0.41 0.03\n0 0.25 0.025\n")
        text = text.replace(
            "Tabulated from data in file test2",
            "1 0.4 0.02\n-1 0.23 0.03\nTabulated from data in file test2",
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "return.drg"
            path.write_bytes(text.encode())
            rising = read_tunnel_runs(path, sweep="rising")
            falling = read_tunnel_runs(path, sweep="falling")
        self.assertEqual(rising, aero_lab.parse_tunnel_runs(SYNTHETIC_DRG.encode(), "up.drg"))
        self.assertEqual(
            [(p.alpha_deg, p.cl, p.cd) for p in falling[0].points],
            [(0, 0.25, 0.025), (2, 0.41, 0.03)],
        )
        self.assertEqual([p.alpha_deg for p in falling[1].points], [-1, 1, 2.1])
        self.assertEqual(falling[1].points[-1], rising[1].points[-1])
        self.assertEqual(read_tunnel_runs(aero_lab.DATA_FILE, sweep="rising"), tunnel_runs())

    def test_sweep_selection_validates_even_the_unused_branch(self):
        for sweep, message in (("both", "sweep must be"), ("falling", "no return sweep")):
            with self.assertRaisesRegex(ValueError, message):
                aero_lab.parse_tunnel_runs(SYNTHETIC_DRG.encode(), "test", sweep=sweep)
        for angles, message in (
            ([-2, -3, -4], "rising sweep"),
            ([-2, 0, 0], "two distinct angles"),
            ([-2, 0, -1, 1], "strictly decrease"),
            ([-2, 0, -1, -1], "strictly decrease"),
            ([-2, 0, 0, 1], "strictly decrease"),
        ):
            rows = "".join(f"{angle} 0.1 0.02\n" for angle in angles)
            before, after = SYNTHETIC_DRG.split(">>>\n", 1)
            text = (
                before.replace("attack:\n3\n", f"attack:\n{len(angles)}\n")
                + ">>>\n"
                + rows
                + after[after.index("Tabulated") :]
            )
            with (
                self.subTest(angles=angles),
                self.assertRaisesRegex(ValueError, f"test, line .*{message}"),
            ):
                aero_lab.parse_tunnel_runs(text.encode(), "test", sweep="rising")

    def test_loader_names_the_problem_in_each_malformed_file(self):
        # Review finding ENG-AERO-7: a missing 'Number of angles of attack' line raised TypeError, a missing
        # column header IndexError, and other faults bare conversion errors or a generic message.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "TEST.DRG"
            for problem, text, message in MALFORMED_DRG:
                with self.subTest(problem=problem):
                    path.write_bytes(text.replace("\n", "\r\n").encode("utf-8"))
                    with self.assertRaises(ValueError) as caught:
                        read_tunnel_runs(path)
                    self.assertEqual(str(caught.exception), "TEST.DRG" + message)

    def test_panel_and_studio_start_when_the_data_cannot_be_read(self):
        # Review finding ENG-AERO-7: the panel solves while it is built, so a loader error other than
        # ValueError escaped its constructor and Studio could not start.
        from aerostudio.window import Studio

        app = QApplication.instance() or QApplication([])
        self.addCleanup(
            aero_lab.bundled_data.cache_clear
        )  # after the patches end, so later tests read the real file
        with tempfile.TemporaryDirectory() as directory:
            broken = Path(directory) / "E387C.DRG"
            broken.write_bytes(
                aero_lab.DATA_FILE.read_bytes().replace(
                    b"Number of angles of attack:", b"Angles:", 1
                )
            )
            for path, problem in (
                (
                    broken,
                    "E387C.DRG, line 10: the run at Re 59,885 has no 'Number of angles of "
                    "attack:' line.",
                ),
                (Path(directory) / "missing" / "E387C.DRG", "No such file or directory"),
            ):
                with self.subTest(path=path), patch.object(aero_lab, "DATA_FILE", path):
                    aero_lab.bundled_data.cache_clear()
                    panel = AeroLabPanel()
                    try:
                        panel.resize(820, 680)
                        panel.show()
                        app.processEvents()
                        self.assertIsNone(panel.result)
                        self.assertIn(
                            "The E387 wind-tunnel data could not be loaded", panel.condition.text()
                        )
                        self.assertIn(problem, panel.condition.text())
                        self.assertFalse(panel.export.isEnabled())
                        self.assertFalse(panel.tunnel_data.isEnabled())
                        self.assertEqual({metric.text() for metric in panel.metrics}, {"—"})
                        self.assertIn("could not be loaded", panel.plot.empty_message)
                        panel.plot.grab()
                        panel.inputs["speed_m_s"].setValue(12)  # still no data, still no exception
                        self.assertIn(problem, panel.condition.text())
                    finally:
                        panel.close()
            with patch.object(aero_lab, "DATA_FILE", broken):
                aero_lab.bundled_data.cache_clear()
                window = Studio()
                try:
                    self.assertIn("could not be loaded", window.aero.condition.text())
                finally:
                    with patch.object(window, "confirm_changes", return_value=True):
                        window.close()
                    window.deleteLater()
                    app.processEvents()

    def test_outside_measured_angles_and_reynolds_are_rejected(self):
        for changes in (
            {"speed_m_s": 1},
            {"effective_alpha_deg": 18},
            {"altitude_m": 12000},
            {"balance_lift": True, "mass_kg": 90},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                solve(replace(WingCase(), **changes))

    def test_tunnel_data_dialog_inspects_sa7035_with_keyboard(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        original_result = panel.result

        def inspect(dialog):
            dialog.show()
            app.processEvents()
            airfoil, run = dialog.findChildren(QComboBox)
            table = dialog.findChild(QTableWidget)
            self.assertEqual(tab_traps(dialog), [])
            validation = dialog.findChild(QLabel, "tunnelHoldout")
            self.assertEqual(airfoil.accessibleName(), "Wind-tunnel airfoil")
            self.assertEqual(airfoil.currentText(), "Clean Eppler E387 (C)")
            self.assertIn("199,604", validation.text())
            airfoil.setFocus()
            QTest.keyClick(airfoil, Qt.Key_Down)
            self.assertEqual(airfoil.currentText(), "Clean SA7035")
            self.assertEqual(run.count(), 5)
            self.assertEqual(run.currentText(), "Re 150,142")
            self.assertEqual(table.rowCount(), 17)
            self.assertIn("3.81°", validation.text())
            self.assertIn("−1.2 %", validation.text())
            self.assertIn("+4.1 %", validation.text())
            self.assertTrue(
                any("vol3/SA7035.DRG" in node.text() for node in dialog.findChildren(QLabel))
            )
            run.setFocus()
            QTest.keyClick(run, Qt.Key_Home)
            self.assertEqual(run.currentText(), "Re 59,893")
            self.assertEqual(table.rowCount(), 19)
            self.assertIs(panel.result, original_result)
            self.assertIsNone(panel.section_polar())
            dialog.close()

        try:
            with patch.object(QDialog, "exec", new=inspect):
                panel.show_measurements()
        finally:
            panel.close()
            panel.deleteLater()
            app.processEvents()

    def test_student_workflow(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(820, 680)
            panel.show()
            app.processEvents()
            self.assertIsNotNone(panel.result)
            panel.mode.setCurrentIndex(1)
            self.assertAlmostEqual(panel.result.lift_n, panel.result.weight_n)
            self.assertFalse(panel.inputs["effective_alpha_deg"].isEnabled())
            panel.pick_angle(3.2)
            self.assertEqual(panel.result.operating_point.alpha_deg, 3.2)
            panel.inspector.setChecked(True)
            self.assertIn("0.779", panel.notes.text())
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
                self.assertEqual(len(rows), len(panel.result.curve) + 1)
                self.assertEqual(rows[0]["row_type"], "operating_point")
                self.assertAlmostEqual(float(rows[0]["sample_alpha_deg"]), 3.2)
                self.assertEqual(rows[0]["section"], "E387 (C)")
            panel.inputs["speed_m_s"].setValue(1)
            self.assertIsNone(panel.plot.result)
            self.assertFalse(panel.export.isEnabled())
            panel.reset()
            self.assertIsNotNone(panel.result)
        finally:
            panel.close()

    def test_outside_the_data_carries_the_polar_to_show(self):
        # Review finding ENG-AERO-6: the solver refused these requests with nothing for a chart to keep showing.
        with self.assertRaises(OutsideData) as caught:
            solve(WingCase(effective_alpha_deg=11))
        angle = caught.exception
        self.assertEqual(
            str(angle), "Effective angle (°) 11.00 is outside the data range -3.99 to 10.26."
        )
        self.assertEqual(angle.curve, solve(WingCase()).curve)
        self.assertEqual([run.reynolds for run in angle.bracket], [199604, 299856])
        self.assertEqual((angle.alpha_deg, angle.reynolds_outside), (11, False))
        self.assertEqual(angle.steep_ranges, ())
        runs = tunnel_runs()
        for changes, nearest, alpha in (
            ({"speed_m_s": 4}, runs[0], 4),
            ({"speed_m_s": 40}, runs[-1], 4),
            ({"speed_m_s": 4, "balance_lift": True}, runs[0], None),
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(OutsideData) as caught:
                    solve(replace(WingCase(), **changes))
                slow = caught.exception
                self.assertRegex(
                    str(slow),
                    r"^Reynolds number [\d,.]+ is outside the data range 59,885 to 458,992\.$",
                )
                self.assertEqual((slow.curve, slow.bracket), (nearest.points, (nearest, nearest)))
                self.assertEqual((slow.alpha_deg, slow.reynolds_outside), (alpha, True))
                self.assertEqual(
                    slow.steep_ranges, steep_segments(nearest.points)
                )  # (7.11, 8.29) at Re 59,885
        # Other refusals are not about the measured envelope and carry nothing to draw.
        for changes in (
            {"area_m2": 0.1},
            {"speed_m_s": 110},
            {"balance_lift": True, "mass_kg": 6.8},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError) as caught:
                    solve(replace(WingCase(), **changes))
                self.assertNotIsInstance(caught.exception, OutsideData)

    def test_panel_keeps_the_polar_and_marks_a_requested_point_outside_the_data(self):
        # Review finding ENG-AERO-6: at 11° the Re 205,378 polar vanished behind "Choose a condition inside the
        # measured envelope.", and the drag axis started at -0.002.
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(900, 760)
            panel.show()
            app.processEvents()
            plot = panel.plot

            def pixels():
                image = plot.grab().toImage()
                frame = charts.fit(QRectF(plot.rect()), plot.area(), *plot.axes())
                return image, frame, frame.rect

            def dark_in_column(x):
                rows = range(int(rect.top()) + 2, int(rect.bottom()) - 2)
                return sum(image.pixelColor(x, y).red() < 80 for y in rows)

            panel.inputs["effective_alpha_deg"].setValue(11)
            app.processEvents()
            # Nothing is evaluated outside the data: no readings, no export, the same error text.
            self.assertIsNone(panel.result)
            self.assertFalse(panel.export.isEnabled())
            self.assertEqual({metric.text() for metric in panel.metrics}, {"—"})
            self.assertEqual(
                panel.condition.text(),
                "Effective angle (°) 11.00 is outside the data range -3.99 to 10.26.",
            )
            image, frame, rect = pixels()
            teal = sum(
                c.green() > c.red() + 60 and c.blue() > c.red() + 60
                for c in (
                    image.pixelColor(x, y)
                    for x in range(int(rect.left()), int(rect.right()))
                    for y in range(int(rect.top()), int(rect.bottom()))
                )
            )
            self.assertGreater(teal, 1000)  # but the polar at this Reynolds number is still drawn
            self.assertEqual(plot.axes()[0].lo, -3.99)
            self.assertGreater(plot.axes()[0].hi, 11)  # out to the requested angle
            marker = max(dark_in_column(int(frame.px(11)) + dx) for dx in (-1, 0, 1))
            self.assertGreater(marker, 0.3 * rect.height())  # as a dashed line
            self.assertLess(dark_in_column(int(frame.px(5))), 0.1 * rect.height())
            self.assertEqual(
                plot.note(),
                "Requested 11.00° is outside the measured angles at Re 205,378: -3.99° to 10.26°.",
            )
            row = charts.text_row(QRectF(plot.rect()), charts.metrics(plot), 1)
            note_ink = sum(
                image.pixelColor(x, y).red() < 120
                for x in range(int(row.left()), int(row.right()))
                for y in range(int(row.top()), int(row.bottom()))
            )
            self.assertGreater(note_ink, 100)  # the note sits in a row above the plot
            self.assertGreater(rect.top(), row.bottom())
            self.assertIn(
                "Dashed line at the requested 11.00°, outside the measured angles",
                panel.legend.text(),
            )
            self.assertIn(
                "E387 test coverage spans Reynolds numbers 59,885–458,992. Reset restores a measured-domain "
                "study.",
                panel.legend.text(),
            )

            # A click beyond the measured angles picks the nearest one, which brings the estimate back.
            QTest.mouseClick(
                plot, Qt.LeftButton, pos=QPoint(int(rect.right()) - 3, int(rect.center().y()))
            )
            app.processEvents()
            self.assertEqual(panel.result.operating_point.alpha_deg, 10.26)
            self.assertTrue(panel.export.isEnabled())
            self.assertEqual(plot.note(), "")
            metrics = charts.metrics(plot)
            rows = len(plot.legend_rows(metrics))
            self.assertEqual(plot.rows(metrics), rows)  # the note's row is gone with the note
            self.assertEqual(
                plot.area(),
                charts.plot_rect(QRectF(plot.rect()), metrics, plot.axes()[1], rows=rows),
            )

            # Below the lowest run there is no polar at the requested Reynolds number, so the nearest run is shown.
            panel.inputs["speed_m_s"].setValue(4)
            app.processEvents()
            self.assertIsNone(panel.result)
            self.assertFalse(panel.export.isEnabled())
            self.assertEqual(
                panel.condition.text(),
                "Reynolds number 54,767.57 is outside the data range 59,885 to 458,992.",
            )
            self.assertEqual(
                plot.note(),
                "Re 54,768 is outside the measured runs, Re 59,885 to 458,992. "
                "The nearest run, Re 59,885, is shown.",
            )
            self.assertIn(
                "Amber line and circles: the nearest measured run, Re 59,885", panel.legend.text()
            )
            self.assertEqual((plot.axes()[0].lo, plot.axes()[0].hi), (-4.13, 11.27))
            image, frame, rect = pixels()
            self.assertGreater(
                max(dark_in_column(int(frame.px(10.26)) + dx) for dx in (-1, 0, 1)),
                0.3 * rect.height(),
            )

            # Drag is never negative, so its axis starts at zero, in range or not.
            panel.channel.setCurrentIndex(1)
            self.assertEqual(plot.axes()[1].lo, 0.0)
            panel.reset()
            panel.channel.setCurrentIndex(1)
            app.processEvents()
            self.assertIsNotNone(panel.result)
            y_axis = plot.axes()[1]
            self.assertEqual(y_axis.lo, 0.0)
            self.assertGreater(y_axis.hi, max(point.cd for point in panel.result.curve))
            frame = charts.fit(QRectF(plot.rect()), plot.area(), *plot.axes())
            self.assertEqual(frame.y.ticks[0], 0.0)
        finally:
            panel.close()

    def test_bundled_data_file_matches_its_documented_sha256(self):
        self.assertEqual(hashlib.sha256(aero_lab.DATA_FILE.read_bytes()).hexdigest(), E387C_SHA256)
        self.assertEqual(aero_lab.data_sha256(), E387C_SHA256)
        guide = (Path(__file__).resolve().parents[1] / "docs" / "aerodynamics-data.md").read_text(
            encoding="utf-8"
        )
        self.assertIn(f"The excerpt's SHA-256 is `{E387C_SHA256}`", guide)

    def test_polar_export_records_its_provenance(self):
        # Review finding ENG-AERO-8: the CSV held only the inputs, Re, q and the per-row values, so a teammate
        # could not tell which tunnel runs were blended or which Studio and data file produced it.
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            app.processEvents()
            result = panel.result
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    reader = csv.DictReader(source)
                    rows = list(reader)
            self.assertEqual(
                reader.fieldnames,
                EXPORT_COLUMNS + PROVENANCE_COLUMNS + ["section_data", "section_polar_reynolds"],
            )
            self.assertEqual(len(rows), len(result.curve) + 1)
            atm = result.atmosphere
            for row in rows:
                self.assertEqual(
                    [float(row[name]) for name in PROVENANCE_COLUMNS[1:6]],
                    [
                        atm.density_kg_m3,
                        atm.viscosity_pa_s,
                        atm.temperature_k,
                        result.mach,
                        result.aspect_ratio,
                    ],
                )
                self.assertEqual(
                    [row[name] for name in PROVENANCE_COLUMNS[6:]],
                    ["199604", "299856", __version__, "E387C.DRG", E387C_SHA256],
                )
                self.assertEqual(
                    (row["section_data"], row["section_polar_reynolds"]),
                    ("UIUC E387 tunnel data (measured)", ""),
                )
                alpha, cl = float(row["sample_alpha_deg"]), float(row["section_cl"])
                self.assertAlmostEqual(
                    float(row["geometric_alpha_deg"]),
                    alpha + degrees(cl / (pi * 10 * 0.85)),
                    places=12,
                )
            self.assertEqual(
                float(rows[0]["geometric_alpha_deg"]), result.geometric_alpha_deg
            )  # +5.64° on the panel
            self.assertEqual(
                (rows[0]["air_density_kg_m3"], rows[0]["temperature_k"]),
                ("1.225000018124288", "288.15"),
            )
        finally:
            panel.close()

    def test_steep_segments_flag_the_laminar_bubble_jump(self):
        # Review finding ENG-AERO-3: lift jumps 0.760 -> 1.064 and drag falls 0.0844 -> 0.0356.
        runs = {run.reynolds: run for run in tunnel_runs()}
        self.assertEqual(steep_segments(runs[59885].points), ((7.11, 8.29),))
        for reynolds in (99744, 199604, 299856):
            self.assertEqual(steep_segments(runs[reynolds].points), ())
        # Re 80,000 gives the 59,885 run 43 % of the weight, so the blend inherits most of the jump, merged
        # into one range. Its last 0.07 deg, from 8.22 deg, falls just under the slope threshold.
        curve, _ = polar_curve(80000)
        self.assertEqual(steep_segments(curve), ((7.11, 8.22),))

    def test_level_lift_inside_the_jump_is_flagged_shaded_and_exported(self):
        glider = WingCase(speed_m_s=9, chord_m=0.10, area_m2=0.10, mass_kg=0.45, balance_lift=True)
        result = solve(glider)
        self.assertAlmostEqual(result.operating_point.alpha_deg, 7.57, delta=0.01)
        self.assertEqual(result.steep_range, (7.11, 8.29))
        self.assertIsNone(solve(WingCase()).steep_range)
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(820, 680)
            panel.show()
            panel.mode.setCurrentIndex(1)
            for name, value in (
                ("chord_m", 0.10),
                ("area_m2", 0.10),
                ("speed_m_s", 9),
                ("mass_kg", 0.45),
            ):
                panel.inputs[name].setValue(value)
            app.processEvents()
            self.assertEqual(panel.result.steep_range, (7.11, 8.29))
            self.assertIn(
                "Unmeasured regime change: 7.57° lies between the measured angles 7.11° and 8.29°",
                panel.condition.text(),
            )
            self.assertIn("Shaded angles", panel.legend.text())
            image = panel.plot.grab().toImage()
            bounds, curve = panel.plot.area(), panel.result.curve

            def pixel_at(angle):
                x = bounds.left() + bounds.width() * (angle - curve[0].alpha_deg) / (
                    curve[-1].alpha_deg - curve[0].alpha_deg
                )
                return image.pixelColor(int(x), int(bounds.top()) + 4)

            def warmth(
                colour,
            ):  # the coral shade warms any surface; the charts share a light one (SHELL-09)
                return colour.red() - colour.green()

            self.assertGreater(warmth(pixel_at(7.7)), warmth(pixel_at(3.0)) + 20)
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
            self.assertEqual(rows[0]["inside_steep_segment"], "True")
            for row in rows[
                1:
            ]:  # knots blended from the other run at 7.15 and 8.22 deg fall inside too
                inside = 7.11 < float(row["sample_alpha_deg"]) < 8.29
                self.assertEqual(row["inside_steep_segment"], str(inside), row["sample_alpha_deg"])
        finally:
            panel.close()

    def test_lifting_line_matches_an_independent_solve(self):
        # The review's own Glauert solve, with the section slope 6.07 per radian taken from the data, gave root
        # cl/CL of 1.168, 1.135, 1.109 and 1.061, and e = 0.918 (induced drag) and 0.813 (lift slope) at AR 10.
        for aspect_ratio, root in ((4, 1.168), (6.67, 1.135), (10, 1.109), (25, 1.061)):
            with self.subTest(aspect_ratio=aspect_ratio):
                self.assertAlmostEqual(
                    rectangular_wing_loading(aspect_ratio, 6.07).root_cl_ratio, root, delta=0.001
                )
                self.assertAlmostEqual(
                    rectangular_wing_loading(aspect_ratio).root_cl_ratio, root, delta=0.005
                )
                self.assertAlmostEqual(
                    rectangular_wing_loading(aspect_ratio, terms=80).root_cl_ratio,
                    rectangular_wing_loading(aspect_ratio).root_cl_ratio,
                    places=5,
                )
        loading = rectangular_wing_loading(10, 6.07)
        self.assertAlmostEqual(loading.drag_efficiency, 0.918, delta=0.001)
        self.assertAlmostEqual(loading.slope_efficiency, 0.813, delta=0.001)

    def test_level_lift_keeps_the_root_inside_the_data(self):
        # Review finding ENG-AERO-4: 6.8 kg on the default wing was accepted at CL 1.2097, with the data
        # ending at 1.218 and the root section about 11 % above the wing CL.
        case = WingCase(balance_lift=True)
        with self.assertRaisesRegex(
            ValueError, r"Level lift needs CL 1\.210\. .* at cl 1\.345, .*at most 6\.16 kg"
        ):
            solve(replace(case, mass_kg=6.8))
        direct = solve(WingCase())
        heaviest = direct.q_pa * case.area_m2 * direct.usable_cl / 9.80665
        at_limit = solve(replace(case, mass_kg=heaviest * (1 - 1e-9)))
        self.assertAlmostEqual(at_limit.speed_margin, 1.0, places=6)
        self.assertAlmostEqual(at_limit.root_cl, at_limit.cl_max_data, places=6)
        with self.assertRaises(ValueError):
            solve(replace(case, mass_kg=heaviest * 1.001))
        # 3.5 kg needs CL 0.623, so the root reaches the end of the data at 15 m/s / 1.327 = 11.3 m/s.
        self.assertAlmostEqual(solve(replace(case, mass_kg=3.5)).speed_margin, 1.327, delta=0.001)
        self.assertAlmostEqual(direct.speed_margin, 1.327, delta=0.001)
        self.assertTrue(solve(WingCase(effective_alpha_deg=10)).root_beyond_data)
        self.assertFalse(direct.root_beyond_data)

    def test_panel_shows_speed_margin_root_warning_and_limit_line(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.resize(900, 760)
            panel.show()
            app.processEvents()
            self.assertEqual(panel.metrics[-1].text(), "1.33")
            self.assertNotIn("Root beyond the data", panel.condition.text())
            self.assertIn("Dashed line", panel.legend.text())
            panel.inspector.setChecked(True)
            self.assertIn(
                "e = 0.921 for induced drag and 0.816 for the lift slope", panel.notes.text()
            )

            def longest_dashed_row():
                image = panel.plot.grab().toImage()
                bounds = panel.plot.area()
                counts = []
                for y in range(int(bounds.top()), int(bounds.bottom())):
                    colours = (
                        image.pixelColor(x, y)
                        for x in range(int(bounds.left()), int(bounds.right()))
                    )
                    counts.append(
                        sum(
                            c.red() > 150 and c.blue() > 100 and c.red() - c.green() > 40
                            for c in colours
                        )
                    )
                return max(counts) / bounds.width()

            self.assertGreater(longest_dashed_row(), 0.4)
            panel.channel.setCurrentIndex(1)  # drag has no lift limit to draw
            app.processEvents()
            self.assertLess(longest_dashed_row(), 0.1)
            self.assertNotIn("Dashed line", panel.legend.text())
            panel.channel.setCurrentIndex(0)

            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    point = next(csv.DictReader(source))
            self.assertAlmostEqual(
                float(point["root_section_cl"]), 1.1115 * float(point["section_cl"]), delta=0.0005
            )

            panel.inputs["effective_alpha_deg"].setValue(10)
            self.assertIn(
                "Root beyond the data: on this rectangular wing the root section runs 1.111 times the wing CL",
                panel.condition.text(),
            )
            panel.mode.setCurrentIndex(1)
            panel.inputs["mass_kg"].setValue(6.8)
            self.assertIsNone(panel.result)
            self.assertIn("at most 6.16 kg", panel.condition.text())
            self.assertFalse(panel.export.isEnabled())
            self.assertEqual({metric.text() for metric in panel.metrics}, {"—"})
        finally:
            panel.close()

    def test_reset_from_level_lift_restores_every_default(self):
        # Review finding ENG-AERO-1: Reset used to leave the solved level-lift angle in place.
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.show()
            app.processEvents()
            fresh = panel.result
            panel.mode.setCurrentIndex(1)
            panel.inputs["mass_kg"].setValue(4.2)
            panel.inputs["speed_m_s"].setValue(17)
            self.assertNotAlmostEqual(
                panel.inputs["effective_alpha_deg"].value(), WingCase().effective_alpha_deg
            )
            panel.reset()
            self.assertEqual(panel.mode.currentIndex(), 0)
            self.assertTrue(panel.inputs["effective_alpha_deg"].isEnabled())
            for name, spin in panel.inputs.items():
                self.assertAlmostEqual(spin.value(), getattr(WingCase(), name), msg=name)
            self.assertEqual(panel.case(), WingCase())
            self.assertAlmostEqual(panel.result.lift_n, fresh.lift_n)
            self.assertAlmostEqual(
                panel.result.operating_point.alpha_deg, WingCase().effective_alpha_deg
            )
        finally:
            panel.close()


class GuardAndDerivedQuantityTests(unittest.TestCase):
    """Review finding ENG-TEST-1: input guards, derived quantities and the text that quotes them."""

    def test_atmosphere_viscosity_and_sound_speed_at_both_ends(self):
        # Sutherland's law mu = 1.458e-6 T^1.5 / (T + 110.4) and a = sqrt(1.4 R T), by hand at 288.15 K and 216.65 K.
        for height_m, viscosity, sound_speed in (
            (0, 1.78938e-5, 340.294),
            (11000, 1.42161e-5, 295.069),
        ):
            with self.subTest(height_m=height_m):
                result = atmosphere(height_m)
                self.assertAlmostEqual(result.viscosity_pa_s, viscosity, delta=1e-10)
                self.assertAlmostEqual(result.sound_speed_m_s, sound_speed, delta=0.001)

    def test_atmosphere_at_the_tropopause_matches_the_published_table(self):
        # 1976 standard atmosphere at 11 km: 216.65 K, 22,632.06 Pa, 0.36392 kg/m3.
        result = atmosphere(11000)
        self.assertAlmostEqual(result.temperature_k, 216.65, delta=0.01)
        self.assertAlmostEqual(result.pressure_pa, 22632.06, delta=1)
        self.assertAlmostEqual(result.density_kg_m3, 0.36392, delta=0.00005)

    def test_altitude_just_outside_zero_to_11_km_is_rejected(self):
        for height_m in (-1, 11000.5, float("nan")):
            with (
                self.subTest(height_m=height_m),
                self.assertRaisesRegex(ValueError, "between 0 and 11,000 m"),
            ):
                atmosphere(height_m)
        with self.assertRaisesRegex(ValueError, "between 0 and 11,000 m"):
            solve(WingCase(altitude_m=-1))

    def test_non_positive_and_non_finite_inputs_are_rejected_with_one_message(self):
        message = "Speed, chord, area and mass must be positive finite values."
        for name in ("speed_m_s", "chord_m", "area_m2", "mass_kg"):
            for value in (0, -1, float("nan"), float("inf")):
                with self.subTest(name=name, value=value), self.assertRaises(ValueError) as caught:
                    solve(replace(WingCase(), **{name: value}))
                self.assertEqual(str(caught.exception), message)

    def test_span_efficiency_must_be_above_zero_and_at_most_one(self):
        message = "Span efficiency must be greater than zero and at most one."
        for value in (0, -0.1, 1.01):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught:
                solve(replace(WingCase(), span_efficiency=value))
            self.assertEqual(str(caught.exception), message)
        # One is allowed: induced drag is then CL^2 / (pi AR), 0.85 times that of the default case.
        full = solve(replace(WingCase(), span_efficiency=1))
        self.assertAlmostEqual(
            full.induced_drag_n, solve(WingCase()).induced_drag_n * 0.85, places=9
        )

    def test_mach_limit_rejects_a_fast_flow_at_altitude(self):
        # At 11 km the speed of sound is 295.07 m/s, so 90 m/s is Mach 0.305 and 80 m/s is Mach 0.271.
        with self.assertRaises(ValueError) as caught:
            solve(WingCase(altitude_m=11000, speed_m_s=90))
        self.assertEqual(
            str(caught.exception), "Mach 0.305 falls outside this low-speed model (M < 0.3)."
        )
        # 80 m/s there is Mach 0.271 and Re 409,000, inside the data, so it solves.
        self.assertAlmostEqual(
            solve(WingCase(altitude_m=11000, speed_m_s=80)).mach, 80 / 295.069, places=4
        )

    def test_default_case_matches_hand_calculated_flow_and_loads(self):
        # rho = 1.225 kg/m3 at sea level, so q = 0.5 * 1.225 * 15^2 = 137.8125 Pa and Mach = 15 / 340.294.
        result = solve(WingCase())
        self.assertAlmostEqual(result.q_pa, 137.8125, delta=1e-4)
        self.assertAlmostEqual(result.mach, 15 / 340.294, places=6)
        self.assertAlmostEqual(
            result.aspect_ratio, 10, places=9
        )  # 0.40 m2 / (0.20 m)^2 is a 2.0 m span
        self.assertAlmostEqual(result.reynolds, 1.225 * 15 * 0.2 / 1.78938e-5, delta=1)
        self.assertAlmostEqual(result.weight_n, 3.5 * 9.80665, places=9)
        cl, cd = result.operating_point.cl, result.operating_point.cd
        self.assertAlmostEqual(result.lift_n, result.q_pa * 0.4 * cl, places=9)
        self.assertAlmostEqual(result.profile_drag_n, result.q_pa * 0.4 * cd, places=9)
        # Pinned values: the log-Reynolds interpolation gives cl 0.76493 at 4 deg and Re 205,378.
        self.assertAlmostEqual(result.lift_n, 42.1667, places=3)
        self.assertAlmostEqual(result.profile_drag_n, 0.7588, places=3)
        self.assertAlmostEqual(result.induced_drag_n, 1.2079, places=3)
        self.assertAlmostEqual(result.lift_n - result.weight_n, 7.8434, places=3)

    def test_induced_drag_coefficient_and_geometric_angle_are_numeric(self):
        # CDi = CL^2 / (pi e AR) = 0.76493^2 / (pi * 0.85 * 10) and alpha_geo = alpha + CL / (pi e AR) in degrees.
        result = solve(WingCase())
        cl = result.operating_point.cl
        self.assertAlmostEqual(result.induced_cd, cl**2 / (pi * 0.85 * 10), places=12)
        self.assertAlmostEqual(result.induced_cd, 0.021912, places=6)
        self.assertAlmostEqual(
            result.geometric_alpha_deg, 4 + degrees(cl / (pi * 0.85 * 10)), places=9
        )
        self.assertAlmostEqual(result.geometric_alpha_deg, 5.64125, places=5)
        self.assertAlmostEqual(
            result.induced_drag_n, result.q_pa * 0.4 * result.induced_cd, places=12
        )

    def test_documented_default_case_numbers_match_the_solver(self):
        # The guide quoted 42.15 N lift and +7.83 N above weight from before the log-Reynolds interpolation
        # (ENG-AERO-2). Keep its default-case figures in step with solve().
        guide = (Path(__file__).resolve().parents[1] / "docs" / "aerodynamics-data.md").read_text(
            encoding="utf-8"
        )
        result = solve(WingCase())
        self.assertIn(f"{result.lift_n:.2f} N lift", guide)
        self.assertIn(f"{result.profile_drag_n + result.induced_drag_n:.2f} N wing drag", guide)
        self.assertIn(f"+{result.lift_n - result.weight_n:.2f} N lift above weight", guide)

    def test_inspector_holdout_text_agrees_with_the_data(self):
        # Review finding ENG-TEST-1: aero_lab_panel.py quotes the held-out numbers as literals. This test
        # recomputes them from the runs, so the text cannot drift from the data unnoticed.
        runs = tunnel_runs()
        measured = section_point(polar_curve(199604)[0], 4.15)
        held_out = section_point(
            polar_curve(199604, tuple(run for run in runs if run.reynolds != 199604))[0], 4.15
        )
        cl_error = 100 * (held_out.cl / measured.cl - 1)
        cd_error = 100 * (held_out.cd / measured.cd - 1)
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.show()
            app.processEvents()
            text = panel.notes.text()
        finally:
            panel.close()
        self.assertIn(
            f"c<sub>l</sub> = {measured.cl:.3f} and c<sub>d</sub> = {measured.cd:.4f}", text
        )
        self.assertIn(f"gives {held_out.cl:.3f} and {held_out.cd:.5f}", text)
        self.assertIn(
            f"errors of {cl_error:+.1f} % and {cd_error:+.1f} %".replace("-", "\u2212"), text
        )

    def test_inspector_text_quotes_the_current_result(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.show()
            app.processEvents()
            result, text = panel.result, panel.notes.text()
        finally:
            panel.close()
        self.assertIn(f"{result.lift_n:.2f} N. W = mg = {result.weight_n:.2f} N", text)
        self.assertIn(f"Re = \u03c1 V c / \u03bc = {result.reynolds:,.0f}", text)
        self.assertIn(f"= {result.induced_cd:.5f}", text)
        self.assertEqual(
            len(re.findall(r"1\.2250 kg/m", text)), 1
        )  # the sea-level reference density

    def test_bundled_licence_and_provenance_files_ship_with_the_data(self):
        # docs/aerodynamics-data.md: the licence, copyright notice and manifesto accompany the data.
        for name, phrase in (
            ("GPL.TXT", "GNU GENERAL PUBLIC LICENSE"),
            ("README03.TXT", ""),
            ("MANIFEST.TXT", "Manifesto"),
            ("E387C.DRG", "Average Reynolds #:"),
        ):
            with self.subTest(name=name):
                text = (aero_lab.DATA_DIR / name).read_text(encoding="latin-1")
                self.assertTrue(text.strip())
                self.assertIn(phrase, text)


class ImportedSectionTests(unittest.TestCase):
    """Roadmap 4.1 with 4.3: an imported XFOIL or XFLR5 polar as the wing study's section data."""

    @classmethod
    def setUpClass(cls):
        cls.polar = polar_import.load_polar(XFOIL_SAMPLE)  # XFOIL 6.99 at Re 200,000, -5 to 12 deg

    def assertClose(self, a, b):
        self.assertTrue(isclose(a, b, rel_tol=1e-12), f"{a!r} != {b!r}")

    def speed_for(self, reynolds_ratio):
        """The airspeed that puts the default wing's chord Reynolds number at this ratio of the polar's."""
        atm = atmosphere(0)
        return (
            reynolds_ratio * self.polar.reynolds * atm.viscosity_pa_s / (atm.density_kg_m3 * 0.20)
        )

    def test_tunnel_results_are_unchanged(self):
        # The solver's values before the section-data choice existed: the tunnel path must not move.
        r = solve(WingCase())
        for value, before in zip(
            (
                r.lift_n,
                r.profile_drag_n,
                r.induced_drag_n,
                r.geometric_alpha_deg,
                r.end_of_data_speed_m_s,
            ),
            (
                42.16671232490483,
                0.7587904000359885,
                1.2078752287238828,
                5.641250858047152,
                11.304941911432135,
            ),
        ):
            self.assertClose(value, before)
        level = solve(WingCase(speed_m_s=12, balance_lift=True)).operating_point
        for value, before in zip(
            (level.alpha_deg, level.cl, level.cd),
            (6.187714849127805, 0.9728819300503281, 0.016600103290793308),
        ):
            self.assertClose(value, before)
        self.assertEqual(solve(WingCase(), None), r)
        self.assertIsNone(r.polar)
        self.assertEqual([run.reynolds for run in r.bracket], [199604, 299856])

    def test_solve_takes_the_section_curve_from_the_polar(self):
        r = solve(WingCase(), self.polar)  # 15 m/s: Re 205,378, 2.7 % above the polar's 200,000
        tunnel = solve(WingCase())
        self.assertIs(r.polar, self.polar)
        self.assertEqual(r.bracket, ())
        self.assertEqual(
            [(p.alpha_deg, p.cl, p.cd) for p in r.curve],
            [(p.alpha_deg, p.cl, p.cd) for p in self.polar.points],
        )
        self.assertEqual(r.operating_point, section_point(r.curve, 4.0))
        self.assertClose(r.profile_drag_n, r.q_pa * 0.40 * r.operating_point.cd)
        self.assertEqual(
            (r.reynolds, r.q_pa, r.aspect_ratio, r.loading),
            (tunnel.reynolds, tunnel.q_pa, tunnel.aspect_ratio, tunnel.loading),
        )
        self.assertEqual(r.cl_max_data, max(p.cl for p in self.polar.points))
        self.assertEqual(r.steep_ranges, steep_segments(r.curve))
        level = solve(
            WingCase(balance_lift=True), self.polar
        )  # the same rising-branch inverse and root limit
        self.assertAlmostEqual(level.lift_n, level.weight_n, places=9)
        self.assertClose(
            level.end_of_data_speed_m_s,
            sqrt(2 * level.weight_n / (level.atmosphere.density_kg_m3 * 0.40 * level.usable_cl)),
        )

    def test_reynolds_number_outside_the_tolerance_is_refused_naming_both(self):
        self.assertEqual(aero_lab.POLAR_REYNOLDS_TOLERANCE, 0.10)
        for ratio in (0.901, 1.099):
            self.assertIs(
                solve(WingCase(speed_m_s=self.speed_for(ratio)), self.polar).polar, self.polar
            )
        for ratio in (0.899, 1.101):
            with self.subTest(ratio=ratio), self.assertRaises(OutsideData) as caught:
                solve(WingCase(speed_m_s=self.speed_for(ratio)), self.polar)
            message, refused = str(caught.exception), caught.exception
            self.assertIn(f"{refused.reynolds:,.0f}", message)
            self.assertIn("Re 200,000", message)
            self.assertIn("not extrapolated", message)
            self.assertIs(refused.polar, self.polar)
            self.assertTrue(refused.reynolds_outside)
            self.assertEqual(
                [round(value, 6) for value in refused.reynolds_range], [180000, 220000]
            )
            self.assertEqual(refused.bracket, ())

    def test_an_angle_or_lift_outside_the_polar_is_refused(self):
        with self.assertRaises(OutsideData) as caught:
            solve(WingCase(effective_alpha_deg=12.5), self.polar)
        self.assertIn("imported polar", str(caught.exception))
        self.assertFalse(caught.exception.reynolds_outside)
        self.assertEqual(caught.exception.alpha_deg, 12.5)
        r = solve(WingCase(), self.polar)
        heavy = 1.02 * r.usable_cl * r.q_pa * 0.40 / aero_lab.G
        with self.assertRaisesRegex(ValueError, "imported polar") as caught:
            solve(WingCase(mass_kg=heavy, balance_lift=True), self.polar)
        self.assertIn("root section", str(caught.exception))

    def test_the_guides_example_with_the_polar_that_flow5_computed(self):
        flow5 = polar_import.load_polar(XFOIL_SAMPLE.with_name("e387-flow5-re200k.txt"))
        guide = (ROOT / "docs" / "aerodynamics-data.md").read_text(encoding="utf-8")
        for polar, text in (
            (flow5, "carries {:.2f} N and has {:.4f} N of profile drag and {:.2f} N of wing drag"),
            (None, "against {:.2f} N, {:.4f} N and {:.2f} N with the tunnel data"),
        ):
            r = solve(WingCase(), polar)
            self.assertIn(
                text.format(r.lift_n, r.profile_drag_n, r.profile_drag_n + r.induced_drag_n), guide
            )

    def test_level_lift_on_a_computed_polar_that_dips(self):
        """flow5 7.58's polars at Re 30,000 to 100,000 fall below the negative stall and dip on the way up."""
        rows = (
            *((-8, -0.50), (-7, -0.55), (-6, -0.45), (0, 0.30), (2, 0.55), (3, 0.52), (5, 0.80)),
            *((8, 1.15), (9, 1.10), (10, 1.20), (11, 1.00)),
        )
        points = tuple(
            replace(self.polar.points[0], alpha_deg=float(a), cl=cl, cd=0.01 + 0.001 * abs(a))
            for a, cl in rows
        )
        polar = replace(self.polar, points=points, alpha_range_deg=(-8.0, 11.0))
        area = solve(WingCase(), polar).q_pa * 0.40
        for cl, alpha in (
            (0.50, 1.6),
            (0.54, 1.92),
            (0.60, 3 + 2 * 0.08 / 0.28),
            (1.0, 5 + 3 * 0.20 / 0.35),
        ):
            with self.subTest(cl):
                point = solve(
                    WingCase(mass_kg=cl * area / aero_lab.G, balance_lift=True), polar
                ).operating_point
                self.assertAlmostEqual(point.alpha_deg, alpha, places=9)
                self.assertAlmostEqual(point.cl, cl, places=9)
        short = replace(polar, points=points[4:])  # its lowest lift is 0.52, at 3 degrees
        with self.assertRaisesRegex(
            ValueError, "CL 0.500 outside the imported polar's rising branch"
        ):
            solve(WingCase(mass_kg=0.5 * area / aero_lab.G, balance_lift=True), short)
        # In floating point 0.15 + (0.45 - 0.15) is more than 0.45, the last angle of these two.
        end = [replace(points[0], alpha_deg=a, cl=cl) for a, cl in ((0.15, 0.1), (0.45, 0.2))]
        self.assertEqual(aero_lab.lift_point(end, 0.2).alpha_deg, 0.45)

    def test_section_data_choice_appears_with_an_imported_polar(self):
        app = QApplication.instance() or QApplication([])
        panel = AeroLabPanel()
        try:
            panel.show()
            app.processEvents()
            self.assertFalse(panel.section.isVisibleTo(panel))
            tunnel = panel.result
            with patch.object(QFileDialog, "getOpenFileName", return_value=(str(XFOIL_SAMPLE), "")):
                panel.import_polar.click()
            self.assertTrue(panel.section.isVisibleTo(panel))
            self.assertEqual(
                [panel.section.itemText(i) for i in range(panel.section.count())],
                ["UIUC E387 tunnel data (measured)", "Imported polar (computed)"],
            )
            self.assertEqual(panel.result, tunnel)  # importing alone changes nothing
            panel.endurance.chain_speed.setValue(
                15.0
            )  # 11.5 m/s, the tunnel's best, is outside the polar
            panel.section.setCurrentIndex(1)
            polar = panel.plot.imported
            self.assertIs(panel.result.polar, polar)
            self.assertIn("imported polar", panel.legend.text())
            self.assertIn("validity range", panel.comparison.text())
            self.assertNotIn("uses the tunnel data", panel.comparison.text())
            drag = panel.endurance.chain.step("Wing profile drag")
            self.assertEqual(drag.basis, "model")
            self.assertTrue(
                drag.source.startswith("Computed by XFOIL 6.99 at Re 200,000"), drag.source
            )
            with tempfile.TemporaryDirectory() as directory:
                file = Path(directory) / "polar.csv"
                with patch.object(QFileDialog, "getSaveFileName", return_value=(str(file), "")):
                    panel.export.click()
                with file.open(encoding="utf-8") as source:
                    rows = list(csv.DictReader(source))
            self.assertEqual({row["section_data"] for row in rows}, {"Imported polar (computed)"})
            self.assertEqual(
                {
                    (row["data_file"], row["data_sha256"], row["section_polar_reynolds"])
                    for row in rows
                },
                {(XFOIL_SAMPLE.name, polar.sha256, "200000.0")},
            )
            self.assertEqual(
                {(row["lower_run_reynolds"], row["upper_run_reynolds"]) for row in rows}, {("", "")}
            )
            self.assertTrue(rows[0]["source"].startswith("XFOIL 6.99"))
            panel.inputs["speed_m_s"].setValue(17)  # Re 232,762: outside the polar's tolerance
            self.assertIsNone(panel.result)
            self.assertIn("Re 200,000", panel.condition.text())
            self.assertIn("200,000", panel.plot.note())
            panel.plot.grab()
            panel.clear_polar.click()
            self.assertFalse(panel.section.isVisibleTo(panel))
            self.assertEqual(panel.section.currentIndex(), 0)
            self.assertIsNone(panel.result.polar)
            self.assertEqual(panel.endurance.chain.step("Wing profile drag").basis, "measured")
        finally:
            panel.close()
