import csv
import hashlib
import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QLocale, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QLineEdit,
    QScrollArea,
)

from aerostudio import (
    aero_lab_panel,
    cell_profile,
    design_sweep,
    endurance,
    endurance_panel,
    measured_import,
)
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.design_sweep import (
    INPUTS,
    design_csv,
    detail,
    parse_values,
    suggested_values,
    summary,
    sweep,
)
from aerostudio.endurance import EnduranceCase
from tests.aircraft_polar_files import without_polar_columns
from tests.test_cell_profile import sample_profile

ROOT = Path(__file__).resolve().parents[1]
STAND_SWEEP = ROOT / "examples" / "measured" / "thrust-stand-sweep.csv"
# Wing area (m²), cells in parallel: endurance (min), airspeed (m/s), mass (kg), each at its best endurance with the
# generic propeller at 0.30 m, 0.046 kg per cell and 1.0 kg/m². From a separate script that only used endurance.sweep().
REFERENCE = {
    (0.4, 2): (75.9, 11.5, 3.32),
    (0.4, 3): (110.5, 11.5, 3.50),
    (0.4, 4): (136.4, 12.0, 3.68),
    (0.4, 6): (181.0, 12.5, 4.05),
    (0.4, 8): (214.6, 13.0, 4.42),
    (0.4, 12): (259.2, 14.0, 5.16),
    (0.6, 3): (165.7, 9.5, 3.70),
    (0.6, 12): (402.1, 11.5, 5.36),
}
# The endurance export as it was before case_columns() was taken out of it: the number of columns and the SHA-256 of the
# header joined by commas, for each kind of case, and that of the default case's own values without the Studio version.
EXPORT_HEADERS = {
    "default": (94, "b73c8665386a2129287a3caa834e96b369d3cfb7d0ac0185f3f225847bff9a8c"),
    "measured propeller": (103, "766e24b4acc4fce46c8ef0289b0716afe056957f2095c395c5368e8e5038025d"),
    "fitted cell": (105, "7c91a6feecc28746e14d15d60ded9f1a8b617223caed670571b2f6aac150d881"),
    "thrust stand": (94, "b73c8665386a2129287a3caa834e96b369d3cfb7d0ac0185f3f225847bff9a8c"),
}
DEFAULT_CONDITIONS = "ec7e78e140623b97775c8ba6b364a6b84e2af3833163042f2d82f749989f5f20"


def stand_fit():
    return endurance.fit_thrust_stand(
        measured_import.read_csv(STAND_SWEEP.read_bytes(), STAND_SWEEP.name), 0.30
    )


class DesignSweepTests(unittest.TestCase):
    def test_the_reference_designs(self):
        result = sweep(
            EnduranceCase(), "area_m2", (0.4, 0.6), "parallel_cells", (2, 3, 4, 6, 8, 12)
        )
        designs = {design.values: design for design in result.designs}
        self.assertEqual(len(designs), 12)
        for values, (minutes, speed, mass) in REFERENCE.items():
            with self.subTest(values=values):
                self.assertAlmostEqual(designs[values].chain.endurance_min, minutes, delta=0.0501)
                self.assertEqual(designs[values].airspeed_m_s, speed)
                self.assertAlmostEqual(designs[values].mass_kg, mass, delta=0.0051)

    def test_the_guides_worked_example(self):
        guide = (ROOT / "docs" / "design-sweeps.md").read_text(encoding="utf-8")
        result = sweep(
            EnduranceCase(), "area_m2", (0.4, 0.6, 0.8, 1.2), "parallel_cells", (3, 6, 12)
        )
        for row, area in enumerate(result.values[0]):
            cells = [
                f"{design.chain.endurance_min:.1f}" if design.chain else "refused"
                for design in (result.design(row, column) for column in range(3))
            ]
            if area == 0.8:
                cells[2] += " longest"
            self.assertIn(f"| {area:g} m² | {' | '.join(cells)} |", guide)
        self.assertIn(
            "| Endurance (min) | 3 cells | 6 cells | 12 cells |", guide
        )  # as the card heads its columns
        self.assertEqual(
            [result.inputs[1].heading(count) for count in (1, 3, 12)],
            ["1 cell", "3 cells", "12 cells"],
        )
        self.assertIn("flies 519.1 min and 311.4 km at 10.0 m/s with a mass of 5.56 kg", guide)
        self.assertIn("519.1 min and 311.4 km at 10.0 m/s, with a mass of 5.56 kg", summary(result))

    def test_every_design_equals_the_chain_run_on_its_own_case(self):
        base = EnduranceCase()
        pairs = (
            ("area_m2", (0.4, 0.5), "parallel_cells", (3, 5)),
            ("chord_m", (0.18, 0.22), "mass_kg", (3.0, 4.0)),
            ("parasite_drag_area_m2", (0, 0.01), "propeller_diameter_m", (0.28, 0.33)),
            ("motor_kv_rpm_per_v", (600, 800), "series_cells", (4, 5)),
        )
        self.assertEqual({name for pair in pairs for name in pair[::2]}, set(INPUTS))
        for first, first_values, second, second_values in pairs:
            for airspeed in design_sweep.AIRSPEEDS:
                result = sweep(
                    base,
                    first,
                    first_values,
                    second,
                    second_values,
                    airspeed=airspeed,
                    speed_m_s=14.0,
                )
                expected = [(a, b) for a in first_values for b in second_values]
                self.assertEqual([design.values for design in result.designs], expected)
                for design in result.designs:
                    with self.subTest(
                        first=first, second=second, airspeed=airspeed, values=design.values
                    ):
                        wing = {"area_m2": 0.4, "chord_m": base.wing.chord_m, "mass_kg": 3.5}
                        rest = {}
                        for name, value in zip((first, second), design.values):
                            (wing if name in wing else rest)[name] = value
                        cells = rest.get("series_cells", 4) * rest.get("parallel_cells", 3)
                        wing["mass_kg"] = (
                            wing["mass_kg"] + (cells - 12) * 0.046 + (wing["area_m2"] - 0.4) * 1.0
                        )
                        own = replace(base, wing=replace(base.wing, **wing), **rest)
                        self.assertEqual(design.case, own)
                        alone = endurance.sweep(own)
                        speed = {
                            "endurance": alone.best_endurance_speed_m_s,
                            "range": alone.best_range_speed_m_s,
                            "chain": 14.0,
                        }[airspeed]
                        self.assertEqual(design.airspeed_m_s, speed)
                        self.assertEqual(design.chain, endurance.chain(own, speed))

    def test_a_measured_propeller_and_a_fitted_cell_are_kept(self):
        base = EnduranceCase(
            propeller=endurance.apc_reference_propeller(),
            propeller_diameter_m=0.3048,
            cell_profile=cell_profile.dmegc_profile(),
        )
        for design in sweep(base, "area_m2", (0.4,), "parallel_cells", (1, 2, 3)).designs:
            self.assertIs(design.case.cell_profile, base.cell_profile)
            self.assertIs(design.case.propeller, base.propeller)
            self.assertEqual(
                design.airspeed_m_s, endurance.sweep(design.case).best_endurance_speed_m_s
            )

    def test_mass_follows_the_cells_and_the_wing_area(self):
        base = EnduranceCase()

        def masses(*args, **rules):
            return [round(design.mass_kg, 9) for design in sweep(base, *args, **rules).designs]

        grid = ("area_m2", (0.3, 0.4, 0.5), "parallel_cells", (2, 3, 5))
        self.assertEqual(
            masses(*grid, cell_mass_kg=0.05, wing_mass_kg_per_m2=2),
            [3.1, 3.3, 3.7, 3.3, 3.5, 3.9, 3.5, 3.7, 4.1],
        )
        self.assertEqual(masses(*grid, cell_mass_kg=0, wing_mass_kg_per_m2=0), [3.5] * 9)
        self.assertEqual(
            masses("series_cells", (3, 6), "parallel_cells", (2, 4), cell_mass_kg=0.1),
            [2.9, 3.5, 3.5, 4.7],
        )
        # A varied mass is the entered mass: the rule still adds the other input's cells to it.
        self.assertEqual(
            masses("mass_kg", (2, 4), "parallel_cells", (3, 4), cell_mass_kg=0.1), [2, 2.4, 4, 4.4]
        )
        self.assertEqual(
            sweep(base, "area_m2", (0.4,), "parallel_cells", (3,)).designs[0].case, base
        )

    def test_ignoring_the_cells_mass_promises_far_more(self):
        free = sweep(
            EnduranceCase(), "area_m2", (0.4,), "parallel_cells", (12,), cell_mass_kg=0
        ).designs[0]
        self.assertAlmostEqual(free.chain.endurance_min, 454.9, delta=0.0501)
        self.assertEqual(free.airspeed_m_s, 11.5)

    def test_a_mass_that_is_not_positive_refuses_only_that_design(self):
        result = sweep(
            EnduranceCase(), "area_m2", (0.4,), "parallel_cells", (1, 3), cell_mass_kg=0.5
        )
        light, kept = result.designs
        self.assertIsNone(light.chain)
        for text in (
            "−0.5 kg",
            "0.01 to 100 kg",
            "3.50 kg entered",
            "minus 4.00 kg for 8 fewer cells",
            "smaller cell mass",
        ):
            self.assertIn(text, light.refusal)
        self.assertIsNotNone(kept.chain)
        self.assertNotIn("The mass is", detail(result, light))

    def test_a_mass_that_the_chains_card_cannot_hold_refuses_only_that_design(self):
        base = EnduranceCase()
        light, *kept = sweep(
            base, "mass_kg", (0.01, 3.5), "parallel_cells", (1, 3), cell_mass_kg=0.0012
        ).designs
        self.assertIsNone(light.chain)
        for text in (
            "0.0004 kg",
            "0.01 to 100 kg",
            "minus 0.01 kg for 8 fewer cells",
            "larger supported mass",
        ):
            self.assertIn(text, light.refusal)
        self.assertTrue(all(design.chain for design in kept))  # 0.01 kg itself is allowed
        edge, heavy = sweep(
            base, "mass_kg", (100,), "parallel_cells", (3, 4), cell_mass_kg=0.1
        ).designs
        self.assertIn("outside the wing data", edge.refusal)
        for text in (
            "The mass would be 100.4 kg",
            "0.01 to 100 kg",
            "Enter a smaller supported mass",
        ):
            self.assertIn(text, heavy.refusal)
        # The rule leaves rounding error: 0.056 kg less one cell of 0.046 kg is 0.01 kg.
        one_more = replace(base, series_cells=2, parallel_cells=1)
        self.assertIsNotNone(
            sweep(one_more, "mass_kg", (0.056,), "series_cells", (1,)).designs[0].airspeed_m_s
        )

    def test_refusals_name_the_limit(self):
        base = EnduranceCase()
        cases = (
            (("area_m2", (0.1,), "parallel_cells", (3,)), ("aspect ratio", "2.50", "4–25")),
            (
                ("series_cells", (1,), "parallel_cells", (12,)),
                ("No airspeed", "The motor needs", "3.20 V", "duty"),
            ),
            (
                ("parasite_drag_area_m2", (0.1,), "parallel_cells", (3,)),
                ("No airspeed", "The cells would carry", "4.0 A"),
            ),
            # Outside the propeller data wherever the wing data reach, so the wing data are not the limit.
            (
                ("propeller_diameter_m", (2,), "parallel_cells", (3,)),
                ("No airspeed", "advance ratio above", "J 0.80"),
            ),
            (
                ("mass_kg", (40,), "parallel_cells", (3,)),
                (
                    "No airspeed",
                    "33.5 m/s is outside the wing data. Level lift needs CL 1.427.",
                    "cl 1.586",
                    "highest lift coefficient in the data at Re 458,678, 1.273",
                    "at most 32.12 kg",
                    "A smaller mass or a larger wing",
                ),
            ),
            (
                ("area_m2", (20,), "chord_m", (2,)),
                (
                    "6.0 m/s is outside",
                    "Reynolds number 821,513.48",
                    "59,885 to 458,992",
                    "A smaller wing chord",
                ),
            ),
            (
                ("area_m2", (0.01,), "chord_m", (0.02,)),
                (
                    "36.0 m/s is outside",
                    "Reynolds number 49,290.81",
                    "59,885 to 458,992",
                    "A larger wing chord",
                ),
            ),
            # Too low a Reynolds number when slow, too much lift when fast: a longer chord alone would not help.
            (
                ("area_m2", (0.02,), "chord_m", (0.05,)),
                ("36.0 m/s is outside", "CL 1.927", "A smaller mass"),
            ),
        )
        for request, texts in cases:
            with self.subTest(request=request):
                result = sweep(base, *request)
                (design,) = result.designs
                self.assertIsNone(design.chain)
                self.assertIsNone(design.airspeed_m_s)
                for text in texts:
                    self.assertIn(text, design.refusal)
                self.assertIsNone(result.best_endurance)
                self.assertIsNone(result.best_range)
                self.assertIn("The only design was refused.", summary(result))
        # The card above gives the same reason for the same design, and names the airspeed once.
        refusal = (
            sweep(base, "propeller_diameter_m", (2,), "parallel_cells", (3,)).designs[0].refusal
        )
        self.assertEqual(
            refusal, endurance_panel.summary(endurance.sweep(replace(base, propeller_diameter_m=2)))
        )
        self.assertEqual(refusal.count("At 11.5 m/s"), 1)

    def test_the_chains_airspeed_is_refused_for_one_design_and_not_the_next(self):
        result = sweep(
            EnduranceCase(),
            "area_m2",
            (0.4, 0.6),
            "parallel_cells",
            (3,),
            airspeed="chain",
            speed_m_s=10,
        )
        small, large = result.designs
        self.assertIsNone(small.chain)
        self.assertEqual(small.airspeed_m_s, 10)
        self.assertIn("10.0 m/s is outside the wing data", small.refusal)
        self.assertEqual(large.chain.speed_m_s, 10)

    def test_inputs_fixed_by_a_measurement_are_refused_with_the_choice_to_change(self):
        apc = EnduranceCase(
            propeller=endurance.apc_reference_propeller(), propeller_diameter_m=0.3048
        )
        fit = stand_fit()
        fitted = EnduranceCase(motor_fit=fit, propeller=fit.propeller())
        for case, request, texts in (
            (
                apc,
                ("propeller_diameter_m", (0.3,), "mass_kg", (3,)),
                ("0.3048 m", "Under Propeller"),
            ),
            (
                fitted,
                ("mass_kg", (3,), "motor_kv_rpm_per_v", (700,)),
                ("thrust-stand fit", "Clear fit"),
            ),
            (apc, ("mass_kg", (3,), "mass_kg", (4,)), ("two different inputs",)),
        ):
            with self.subTest(request=request), self.assertRaises(ValueError) as caught:
                sweep(case, *request)
            for text in texts:
                self.assertIn(text, str(caught.exception))
        self.assertIsNotNone(
            sweep(apc, "motor_kv_rpm_per_v", (700,), "mass_kg", (3.5,)).designs[0].chain
        )
        self.assertIsNotNone(
            sweep(fitted, "propeller_diameter_m", (0.3,), "mass_kg", (3.5,)).designs[0].chain
        )

    def test_a_request_that_cannot_be_swept_is_refused_before_any_run(self):
        area, cells = ("area_m2", (0.4,)), ("parallel_cells", (3,))
        with patch.object(endurance, "chain", side_effect=AssertionError("the chain ran")):
            for request, options, text in (
                (("area_m2", (), *cells), {}, "0 values"),
                (("area_m2", [0.1 * n for n in range(1, 10)], *cells), {}, "9 values"),
                (("area_m2", (0.4, 0.4), *cells), {}, "twice"),
                (("area_m2", (0.4, 21), *cells), {}, "0.01 to 20 m²"),
                (("area_m2", (float("nan"),), *cells), {}, "outside"),
                ((*area, "parallel_cells", (2.5,)), {}, "whole number"),
                ((*area, "parallel_cells", (25,)), {}, "1 to 24"),
                ((*area, *cells), {"cell_mass_kg": -1}, "cell mass"),
                ((*area, *cells), {"wing_mass_kg_per_m2": float("inf")}, "wing mass"),
                ((*area, *cells), {"airspeed": "chain"}, "airspeed set in Endurance"),
                ((*area, *cells), {"airspeed": "fast"}, "airspeed choice"),
            ):
                with self.subTest(text=text), self.assertRaisesRegex(ValueError, text):
                    sweep(EnduranceCase(), *request, **options)

    def test_values_are_read_from_text(self):
        self.assertEqual(parse_values("area_m2", " 0.6,0.4 , 5e-1"), (0.4, 0.5, 0.6))
        cells = parse_values("parallel_cells", "4, 2, 3.0")
        self.assertEqual(cells, (2, 3, 4))
        self.assertTrue(all(type(count) is int for count in cells))
        for name, text, message in (
            ("area_m2", "0.4; 0.5", "not a number"),
            ("area_m2", "0.4,", "value is missing"),
            ("area_m2", "0,4", "decimals with a point"),
            ("parallel_cells", "2.5", "whole numbers separated by commas, such as 2, 3, 4"),
            ("area_m2", "1_0", "'1_0' is not a number"),
            ("area_m2", "\u0660.\u0664", "not a number"),
            ("parallel_cells", "nan", "whole number"),
            ("area_m2", "inf", "outside"),
        ):
            with self.subTest(text=text), self.assertRaisesRegex(ValueError, message):
                parse_values(name, text)
        self.assertEqual(
            str(parse_values("parasite_drag_area_m2", "-0.0")[0]), "0.0"
        )  # not "-0 m²" on the card

    def test_suggested_values_are_allowed_and_hold_the_chains_own(self):
        edges = EnduranceCase(
            parallel_cells=1, series_cells=24, parasite_drag_area_m2=0, propeller_diameter_m=0.3048
        )
        for case in (EnduranceCase(), edges):
            for name in INPUTS:
                with self.subTest(name=name):
                    values = suggested_values(case, name)
                    self.assertIn(design_sweep.value_of(case, name), values)
                    self.assertGreaterEqual(len(values), 2)
                    self.assertEqual(
                        parse_values(name, ", ".join(f"{value:.10g}" for value in values)), values
                    )

    def test_the_inputs_have_the_names_units_and_ranges_of_the_card(self):
        fields = {
            name: (text, suffix.strip(), lowest, highest, decimals is None)
            for name, text, lowest, highest, decimals, _step, suffix, _tip in endurance_panel.FIELDS
        }
        fields.update(
            {
                name: (text, suffix.strip(), lowest, highest, False)
                for name, text, lowest, highest, _decimals, _step, suffix in aero_lab_panel.FIELDS
            }
        )
        self.assertEqual(len(INPUTS), 8)
        for name, item in INPUTS.items():
            with self.subTest(name=name):
                self.assertEqual(
                    (item.text, item.unit, item.lowest, item.highest, item.whole), fields[name]
                )

    def test_the_best_designs_and_the_edges(self):
        result = sweep(EnduranceCase(), "series_cells", (3, 4, 6), "parallel_cells", (3, 18, 24))
        self.assertEqual(result.best_endurance.values, (6, 18))
        self.assertEqual(result.best_range.values, (6, 24))
        text = summary(result)
        self.assertIn(
            "Best endurance: 6 cells in series with 18 cells in parallel. 314.2 min", text
        )
        self.assertIn(
            "The cells in series are at the edge of the values entered, so the optimum may lie beyond.",
            text,
        )
        self.assertIn(
            "Best range at each design's best-endurance airspeed: 6 cells in series with 24 cells in "
            "parallel. 312.9 min and 356.8 km at 19.0 m/s",
            text,
        )
        self.assertIn("The cells in series and cells in parallel are at the edge", text)
        self.assertIn("None of the 9 designs was refused.", text)
        inside = sweep(
            EnduranceCase(),
            "motor_kv_rpm_per_v",
            (300, 500, 600),
            "propeller_diameter_m",
            (0.25, 0.3, 0.35),
        )
        self.assertEqual(inside.best_endurance.values, (500, 0.3))
        self.assertIs(inside.best_endurance, inside.best_range)
        self.assertNotIn("edge", summary(inside))
        self.assertRegex(summary(inside), r"[1-8] of 9 designs w(as|ere) refused\.")

    def test_the_summary_says_at_which_airspeeds_the_two_best_designs_are_compared(self):
        request = EnduranceCase(), "area_m2", (0.4, 0.8), "parallel_cells", (3, 12)
        for airspeed, heading, flight in (
            (
                "endurance",
                "Best endurance, and best range at each design's best-endurance airspeed: ",
                "519.1 min and 311.4 km at 10.0 m/s",
            ),
            (
                "range",
                "Best range, and best endurance at each design's best-range airspeed: ",
                "498.3 min and 313.9 km at 10.5 m/s",
            ),
            (
                "chain",
                "Best endurance, and best range at the airspeed set in Endurance: ",
                "at 14.0 m/s",
            ),
        ):
            with self.subTest(airspeed=airspeed):
                text = summary(sweep(*request, airspeed=airspeed, speed_m_s=14.0))
                self.assertTrue(text.startswith(heading), text)
                self.assertIn(flight, text)

    def test_one_value_is_no_edge_and_one_design_is_not_counted(self):
        base = EnduranceCase()
        for cells, ending in (
            (3, "The design was not refused. Select it to read about it."),
            (12, "The design was not refused. It carries a warning. Select it to read about it."),
        ):
            text = summary(sweep(base, "area_m2", (0.4,), "parallel_cells", (cells,)))
            self.assertTrue(text.endswith(ending), text)
            self.assertNotIn("edge", text)
        text = summary(sweep(base, "area_m2", (0.4,), "parallel_cells", (3, 12)))
        self.assertIn("The cells in parallel are at the edge", text)

    def test_the_reason_for_a_refused_neighbour_names_its_airspeed(self):
        fitted = EnduranceCase(cell_profile=sample_profile())
        design = sweep(fitted, "area_m2", (0.4,), "parallel_cells", (3,)).designs[0]
        self.assertEqual(design.airspeed_m_s, 12.0)
        self.assertIn(
            "may be slower. At 11.5 m/s: The cells would draw 0.98–1.34 A", design.speed_note
        )

    def test_detail_gives_the_mass_the_aspect_ratio_and_every_warning(self):
        result = sweep(EnduranceCase(), "area_m2", (0.4, 0.6), "parallel_cells", (3, 12))
        design = result.design(1, 1)
        text = detail(result, design)
        for part in (
            "Wing planform area 0.6 m² with 12 cells in parallel: 402.1 min",
            "11.5 m/s",
            "5.36 kg",
            "aspect ratio of 15.0",
            "plus 1.66 kg for 36 more cells",
            "plus 0.20 kg for 0.2 m² more wing",
            "11.5 m/s is the slowest airspeed",
            "11.0 m/s is outside the wing data",
            *design.chain.warnings,
        ):
            self.assertIn(part, text)
        self.assertTrue(design.chain.warnings)
        light = sweep(EnduranceCase(), "mass_kg", (0.1,), "parallel_cells", (3,)).designs[0]
        self.assertIn("The chain's sweep starts there.", light.speed_note)
        ranged = sweep(
            EnduranceCase(), "area_m2", (0.4,), "parallel_cells", (3,), airspeed="range"
        ).designs[0]
        self.assertEqual((ranged.airspeed_m_s, ranged.speed_note), (12.0, ""))


class DesignCsvTests(unittest.TestCase):
    def test_one_row_per_design_with_its_results_and_its_complete_case(self):
        result = sweep(
            EnduranceCase(), "area_m2", (0.1, 0.6), "parallel_cells", (3, 12), airspeed="range"
        )
        text = design_csv(result)
        rows = list(csv.DictReader(text.splitlines()))
        header = next(csv.reader(text.splitlines()))
        self.assertEqual(len(header), len(set(header)))
        self.assertEqual(len(rows), 4)
        for row, design in zip(rows, result.designs):
            self.assertEqual(
                (float(row["varied_area_m2"]), int(row["varied_parallel_cells"])), design.values
            )
            self.assertEqual(float(row["design_mass_kg"]), design.mass_kg)
            case = {name: str(value) for name, value in endurance.case_columns(design.case).items()}
            self.assertEqual({name: row[name] for name in case}, case)
            self.assertEqual(
                (
                    row["assumed_mass_per_cell_kg"],
                    row["assumed_wing_mass_per_area_kg_m2"],
                    row["airspeed_choice"],
                ),
                ("0.046", "1.0", "Its best range"),
            )
        refused, flown = rows[0], rows[3]
        self.assertEqual(
            (refused["status"], refused["endurance_min"], refused["airspeed_m_s"]),
            ("refused", "", ""),
        )
        self.assertIn("aspect ratio", refused["refusal"])
        chain = result.designs[3].chain
        self.assertEqual((flown["status"], flown["refusal"]), ("evaluated", ""))
        self.assertEqual(flown["warnings"], " ".join(chain.warnings))
        for column, step in (
            ("endurance_min", "Endurance"),
            ("range_km", "Range"),
            ("pack_power_w", "Pack power"),
            ("cell_current_at_cutoff_a", "Cell current at cutoff"),
            ("peak_bay_temperature_c", "Peak bay temperature"),
        ):
            self.assertEqual(float(flown[column]), chain.value(step))
        self.assertEqual(float(flown["airspeed_m_s"]), chain.speed_m_s)

    def test_the_endurance_export_is_unchanged(self):
        base, fit = EnduranceCase(), stand_fit()
        cases = {
            "default": base,
            "measured propeller": replace(
                base, propeller=endurance.apc_reference_propeller(), propeller_diameter_m=0.3048
            ),
            "fitted cell": replace(base, cell_profile=cell_profile.dmegc_profile()),
            "thrust stand": replace(base, motor_fit=fit, propeller=fit.propeller()),
        }
        for name, case in cases.items():
            with self.subTest(case=name):
                text = without_polar_columns(
                    endurance.sweep_csv(case, endurance.sweep(case, [8.0, 15.0]))
                )
                header, outside, flown = csv.reader(text.splitlines())
                self.assertEqual(
                    (len(header), hashlib.sha256(",".join(header).encode()).hexdigest()),
                    EXPORT_HEADERS[name],
                )
                conditions = {
                    name: value
                    for name, value in endurance.case_columns(case).items()
                    if not name.startswith(("aircraft_polar_", "motors_"))
                }
                self.assertEqual(header[-len(conditions) :], list(conditions))
                for row in (outside, flown):
                    self.assertEqual(
                        row[-len(conditions) :], [str(value) for value in conditions.values()]
                    )
                if case is base:
                    values = ",".join(flown[-len(conditions) : -1])
                    self.assertEqual(
                        hashlib.sha256(values.encode()).hexdigest(), DEFAULT_CONDITIONS
                    )


class DesignSweepCardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.show()
        self.app.processEvents()
        self.chain, self.card = self.panel.endurance, self.panel.design_sweep
        self.chain.propeller_choice.setCurrentIndex(0)
        self.chain.inputs["propeller_diameter_m"].setValue(0.30)

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def run_values(self, first, second):
        for field, text in zip(self.card.value_fields, (first, second)):
            field.setText(text)
        self.card.run.click()

    def choose(self, index, name):
        box = self.card.choices[index]
        box.setCurrentIndex(box.findData(name))

    def grid(self):
        table = self.card.table
        return [
            [table.item(row, column).text() for column in range(table.columnCount())]
            for row in range(table.rowCount())
        ]

    def test_a_comma_that_may_be_a_decimal_mark_is_asked_about(self):
        card = self.card
        card.setLocale(QLocale(QLocale.Language.German))
        self.run_values("0.4, 0.6", "3,4")  # cells are whole, so these are two values
        self.assertEqual(card.result.values, ((0.4, 0.6), (3, 4)))
        for text in ("0,4, 0.6", "1,2"):
            with self.subTest(text):
                self.run_values(text, "3")
                self.assertIsNone(card.result)
                self.assertTrue(card.export.isHidden())
                self.assertRegex(
                    card.status.text(),
                    r"^Wing planform area: \d,\d can mean \d\.\d or the two values",
                )

    def test_run_show_and_select(self):
        card, before = self.card, self.chain.case()
        self.assertTrue(card.export.isHidden())
        self.assertTrue(card.grid_view.isHidden())
        self.run_values("0.6, 0.4, 0.1", "3, 12")
        self.assertFalse(card.grid_view.isHidden())
        table = card.table
        self.assertEqual(
            [table.verticalHeaderItem(row).text() for row in range(3)],
            ["0.1 m²", "0.4 m²", "0.6 m²"],
        )
        self.assertEqual(
            [table.horizontalHeaderItem(column).text() for column in range(2)],
            ["3 cells", "12 cells"],
        )
        self.assertEqual(
            self.grid(), [["refused", "refused"], ["110.5", "259.2"], ["165.7", "402.1 longest"]]
        )
        self.assertIn("2 of 6 designs were refused", card.status.text())
        self.assertIn("wing planform area 0.6 m² with 12 cells in parallel", card.status.text())
        figures = [metric.text() for metric in card.metrics]
        self.assertEqual(figures, ["402.1 min", "277.5 km", "11.5 m/s", "5.36 kg"])
        self.assertEqual(
            card.design_name.text(), "Wing planform area 0.6 m² with 12 cells in parallel"
        )
        # Its notes stay in a row that says how many there are.
        self.assertFalse(card.detail_row.is_open())
        self.assertEqual(card.detail_row.toggle.text(), "3 notes on this design")
        self.assertIn("slowest airspeed", card.detail.text())
        self.assertIn(
            "Wing planform area 0.6 m² with 12 cells in parallel: 402.1 min", card.detail.text()
        )
        card.show_box.setCurrentIndex(1)
        self.assertEqual(self.grid()[2], ["94.4", "277.5 farthest"])
        card.show_box.setCurrentIndex(2)
        self.assertEqual(self.grid()[1:], [["11.5", "14.0"], ["9.5", "11.5 longest"]])
        card.show_box.setCurrentIndex(3)
        self.assertEqual(self.grid()[1:], [["3.50", "5.16"], ["3.70", "5.36 longest"]])
        self.assertEqual(
            card.axes_note.text(), "Rows show wing planform area. Columns show cells in parallel."
        )
        self.assertIsNotNone(card.result)  # the Show box is a view, not a change
        table.setCurrentCell(1, 0)
        self.assertEqual(card.metrics[0].text(), "110.5 min")
        self.assertTrue(card.problem.isHidden())
        table.setCurrentCell(0, 1)
        self.assertTrue(card.readings.isHidden())  # a refused design has none
        self.assertIn("Refused. ", card.problem.text())
        self.assertEqual(card.detail_row.toggle.text(), "This design in detail")
        self.assertIn(
            "Wing planform area 0.1 m² with 12 cells in parallel: refused.", card.detail.text()
        )
        self.assertIn("aspect ratio", card.detail.text())
        self.assertEqual(self.chain.case(), before)

    def test_a_design_equals_the_endurance_card_with_the_same_inputs(self):
        self.card.cell_mass.setValue(
            0.05
        )  # a mass that the card's box, with two decimals, can hold
        self.run_values("0.5", "5")
        (design,) = self.card.result.designs
        self.panel.inputs["area_m2"].setValue(0.5)
        self.panel.inputs["mass_kg"].setValue(4.0)
        self.chain.inputs["parallel_cells"].setValue(5)
        self.chain.show_best()
        self.assertAlmostEqual(design.mass_kg, 4.0, places=12)
        self.assertEqual(design.airspeed_m_s, self.chain.chain.speed_m_s)
        self.assertAlmostEqual(design.chain.endurance_min, self.chain.chain.endurance_min, places=8)

    def test_any_change_clears_the_result(self):
        card = self.card
        changes = {
            "wing": lambda: self.panel.inputs["mass_kg"].setValue(4.0),
            "chain": lambda: self.chain.inputs["series_cells"].setValue(5),
            "values": lambda: card.value_fields[0].setText("0.5"),
            "input": lambda: self.choose(0, "chord_m"),
            "cell mass": lambda: card.cell_mass.setValue(0.05),
            "wing mass": lambda: card.wing_mass.setValue(0),
            "airspeed choice": lambda: card.airspeed.setCurrentIndex(2),
            "chain airspeed": lambda: self.chain.chain_speed.setValue(
                13
            ),  # after "The airspeed set in Endurance"
        }
        for name, change in changes.items():
            with self.subTest(change=name):
                card.run.click()
                self.assertIsNotNone(card.result)
                change()
                self.assertIsNone(card.result)
                self.assertIn("Run the design sweep again", card.status.text())
                self.assertTrue(card.grid_view.isHidden())
                self.assertTrue(card.export.isHidden())
                self.assertEqual(card.detail.text(), "")
        card.airspeed.setCurrentIndex(0)
        card.run.click()
        self.chain.chain_speed.setValue(14)  # only the chain's table, which this sweep does not use
        self.assertIsNotNone(card.result)

    def test_the_airspeed_and_mass_fields_reach_the_sweep(self):
        card = self.card
        self.chain.chain_speed.setValue(13)
        card.airspeed.setCurrentIndex(card.airspeed.findData("chain"))
        card.cell_mass.setValue(0.1)
        card.wing_mass.setValue(2)
        self.run_values("0.5", "4")
        (design,) = card.result.designs
        self.assertAlmostEqual(design.mass_kg, 3.5 + 0.4 + 0.2, places=12)
        self.assertEqual(design.airspeed_m_s, 13)
        card.airspeed.setCurrentIndex(card.airspeed.findData("range"))
        self.run_values("0.4, 0.5", "3, 4")
        self.assertEqual(card.result.airspeed, "range")
        card.show_box.setCurrentIndex(2)
        self.assertIn("farthest", self.grid()[1][1])

    def test_the_best_design_of_the_sweeps_own_goal_is_selected(self):
        self.choose(0, "series_cells")
        for airspeed, start in (
            ("endurance", "6 cells in series with 18 cells in parallel: 314.2 min"),
            ("range", "8 cells in series with 24 cells in parallel: "),
        ):
            with self.subTest(airspeed=airspeed):
                self.card.airspeed.setCurrentIndex(self.card.airspeed.findData(airspeed))
                self.run_values("6, 8", "18, 24")
                result = self.card.result
                self.assertIsNot(result.best_endurance, result.best_range)
                self.assertTrue(self.card.detail.text().startswith(start), self.card.detail.text())
                self.assertTrue(
                    self.card.status.text().startswith(f"Best {airspeed}: "),
                    self.card.status.text(),
                )

    def test_choosing_inputs_fills_their_values_and_never_repeats_one(self):
        card = self.card
        self.assertEqual(
            [field.text() for field in card.value_fields],
            ["0.32, 0.36, 0.4, 0.44, 0.48", "2, 3, 4, 5"],
        )
        self.choose(0, "mass_kg")
        self.assertEqual(card.value_fields[0].text(), "2.8, 3.15, 3.5, 3.85, 4.2")
        self.assertEqual(card.value_captions[0].text(), "Values (kg)")
        self.assertIn("Supported mass (kg)", card.value_fields[0].accessibleName())
        card.value_fields[0].setText("3, 4")
        self.choose(1, "mass_kg")  # the other box's input: the two swap, with their values
        self.assertEqual([box.currentData() for box in card.choices], ["parallel_cells", "mass_kg"])
        self.assertEqual([field.text() for field in card.value_fields], ["2, 3, 4, 5", "3, 4"])
        card.run.click()
        self.assertEqual(card.result.values, ((2, 3, 4, 5), (3.0, 4.0)))

    def test_inputs_fixed_by_a_measurement_say_so_at_once(self):
        self.choose(0, "propeller_diameter_m")
        self.assertIn("Run the design sweep", self.card.status.text())
        self.chain.propeller_choice.setCurrentText(endurance.ApcPropeller.name)
        self.assertIn("Under Propeller", self.card.status.text())
        self.card.run.click()
        self.assertIsNone(self.card.result)
        self.assertIn("Under Propeller", self.card.status.text())
        self.choose(0, "motor_kv_rpm_per_v")
        self.chain.apply_fit(stand_fit())
        self.assertIn("Clear fit", self.card.status.text())

    def test_bad_values_are_named_and_leave_no_result(self):
        for first, text in (
            ("0,4", "decimals with a point"),
            ("abc", "'abc' is not a number"),
            ("", "missing"),
            ("0.4, 0.4", "twice"),
            ("1,2,3,4,5,6,7,8,9", "9 values"),
        ):
            with self.subTest(first=first):
                self.run_values(first, "3")
                self.assertIsNone(self.card.result)
                self.assertIn(text, self.card.status.text())
                self.assertTrue(self.card.export.isHidden())
                self.assertIsNone(QGuiApplication.overrideCursor())
        with patch.object(
            endurance, "sweep", side_effect=OSError("the cell data could not be read")
        ):
            self.run_values("0.4", "3")
        self.assertIn("could not be read", self.card.status.text())
        self.assertIsNone(QGuiApplication.overrideCursor())

    def test_the_wait_cursor_shows_while_it_runs(self):
        seen, real = [], design_sweep.sweep

        def watched(*args, **options):
            seen.append(QGuiApplication.overrideCursor().shape())
            return real(*args, **options)

        with patch.object(design_sweep, "sweep", watched):
            self.run_values("0.4", "3")
        self.assertEqual(seen, [Qt.WaitCursor])
        self.assertIsNone(QGuiApplication.overrideCursor())

    def test_every_design_refused(self):
        self.run_values("0.1, 0.12", "3")
        self.assertIn("All 2 designs were refused.", self.card.status.text())
        self.assertEqual(self.grid(), [["refused"], ["refused"]])
        self.assertIn("aspect ratio", self.card.detail.text())
        self.assertFalse(self.card.export.isHidden())

    def test_export(self):
        self.run_values("0.1, 0.4", "3")
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "designs.csv"
            with patch.object(QFileDialog, "getSaveFileName", return_value=("", "")):
                self.card.export.click()
            with patch.object(QFileDialog, "getSaveFileName", return_value=(str(target), "")):
                self.card.export.click()
            self.assertEqual(target.read_bytes().decode("utf-8"), design_csv(self.card.result))
            with patch.object(
                QFileDialog, "getSaveFileName", return_value=(str(target / "no" / "folder.csv"), "")
            ):
                self.card.export.click()
            self.assertIn("Export failed.", self.card.status.text())
            self.assertIsNotNone(self.card.result)

    def test_the_card_names_its_controls_and_does_not_widen_the_page(self):
        content = self.panel.findChild(QScrollArea).widget()
        self.run_values("0.4, 0.6", "1, 2, 3, 4, 6, 8, 12, 24")
        for kind in (QComboBox, QDoubleSpinBox, QLineEdit):
            for control in self.card.findChildren(kind):
                if control.objectName() != "qt_spinbox_lineedit":
                    self.assertTrue(control.accessibleName(), control)
        self.assertTrue(all(control.text() for control in (self.card.run, self.card.export)))
        self.assertTrue(self.card.table.accessibleName())
        self.assertEqual(self.card.status.textFormat(), Qt.PlainText)
        self.assertEqual(self.card.detail.textFormat(), Qt.PlainText)

        def narrowest():
            self.app.processEvents()
            return content.minimumSizeHint().width()

        with_card = narrowest()
        self.card.hide()
        without_card = narrowest()
        self.card.show()
        self.assertLessEqual(with_card, without_card)


if __name__ == "__main__":
    unittest.main()
