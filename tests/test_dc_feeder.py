import unittest

from aerostudio.dc_feeder import COPPER_RESISTIVITY, Feeder, calculate_feeder, export_rows

UNIT_SUFFIXES = ("_v", "_w", "_a", "_m", "_mm2", "_ohm", "_fraction", "_c")


class FeederTests(unittest.TestCase):
    def test_constant_power_feeder_matches_independent_voltage_and_power_budget(self):
        # A 12 V source feeding 1 A through a 0.1 ohm loop leaves 11.9 W at the converter.
        # At 80% efficiency the instrument receives 9.52 W on its 5 V rail.
        run = calculate_feeder(Feeder(12, 5, 9.52, 0.8, 2.9, 1, 0.03))
        self.assertAlmostEqual(run.loop_ohm, 0.1)
        self.assertAlmostEqual(run.source_a, 1)
        self.assertAlmostEqual(run.load_a, 1.904)
        self.assertAlmostEqual(run.converter_input_v, 11.9)
        self.assertAlmostEqual(run.wire_loss_w, 0.1)
        self.assertAlmostEqual(run.converter_loss_w, 2.38)
        self.assertAlmostEqual(run.source_w, run.wire_loss_w + run.converter_loss_w + 9.52)
        self.assertAlmostEqual(run.minimum_area_mm2, 0.1 * 11.9 / (0.36 * 11.64))

    def test_no_wire_no_load_and_unachievable_load(self):
        short = calculate_feeder(Feeder(12, 5, 10, 1, 0, 1, 0.03))
        self.assertEqual(short.source_w, 10)
        self.assertEqual(short.wire_loss_w, 0)
        idle = calculate_feeder(Feeder(12, 5, 0, 0.8, 2, 1, 0.03))
        self.assertEqual((idle.source_w, idle.minimum_area_mm2), (0, 0))
        with self.assertRaisesRegex(ValueError, "cannot supply"):
            calculate_feeder(Feeder(12, 5, 500, 0.8, 50, 0.1, 0.03))

    def test_wire_at_calculated_minimum_reaches_chosen_drop_limit(self):
        bench = Feeder(12, 5, 9.52, 0.8, 2.9, 1, 0.03)
        limit = calculate_feeder(bench).minimum_area_mm2
        at_limit = calculate_feeder(Feeder(12, 5, 9.52, 0.8, 2.9, limit, 0.03))
        self.assertAlmostEqual(at_limit.converter_input_v, 11.64)
        self.assertAlmostEqual(
            at_limit.source_w, at_limit.wire_loss_w + at_limit.converter_loss_w + 9.52
        )

    def test_collapse_message_gives_the_operating_point_limit(self):
        # An operating point exists only while R <= V²/(4P), that is A >= 8ρLP/V² for one-way length L.
        # docs/dc-feeder.md: "Below 0.0331 mm² per conductor no operating point exists" and the
        # converter input at that limit is 6 V, half the source voltage.
        collapse = 8 * COPPER_RESISTIVITY * 2.9 * (9.52 / 0.8) / 12**2
        self.assertAlmostEqual(collapse, 0.0331, delta=0.00005)
        for area in (collapse * 1.0001, 0.0331):
            with self.subTest(area=area):
                above = calculate_feeder(Feeder(12, 5, 9.52, 0.8, 2.9, area, 0.03))
                self.assertGreater(above.converter_input_v, 6)
                self.assertLess(above.converter_input_v, 6.25)
        for area in (collapse * 0.9999, 0.0330):
            with self.subTest(area=area), self.assertRaisesRegex(ValueError, "cannot supply"):
                calculate_feeder(Feeder(12, 5, 9.52, 0.8, 2.9, area, 0.03))
        with self.assertRaises(ValueError) as caught:
            calculate_feeder(Feeder(12, 5, 9.52, 0.8, 2.9, collapse * 0.9999, 0.03))
        message = str(caught.exception)
        # The collapse limit, then the 3% drop-budget area (docs/dc-feeder.md: 0.284 mm²), labelled separately.
        for text in (
            "at least 0.03306 mm² per conductor",
            "V²/(4P) = 3.025 Ω",
            "falls to V/2 = 6 V",
            "The 3% drop budget needs at least 0.284 mm² per conductor",
        ):
            self.assertIn(text, message)

    def test_export_rows_give_units_and_assumptions_for_the_worked_case(self):
        # docs/dc-feeder.md: the export writes the circuit identifiers, assumptions and results. Like the
        # other CSV exports, each quantity name ends in its unit.
        case = Feeder(12, 5, 9.52, 0.8, 2.9, 1, 0.03)
        rows = export_rows(case, calculate_feeder(case), "12 V reference bench")
        expected = [
            ("quantity", "value"),
            ("circuit", "12 V reference bench"),
            ("source_v", 12),
            ("rail_v", 5),
            ("load_w", 9.52),
            ("efficiency_fraction", 0.8),
            ("one_way_m", 2.9),
            ("area_mm2", 1),
            ("allowed_drop_fraction", 0.03),
            ("loop_length_rule", "2 x one_way_m: supply and return conductors"),
            ("loop_length_m", 5.8),
            ("copper_resistivity_ohm_mm2_per_m", 1 / 58),
            ("resistivity_temperature_c", 20),
            ("temperature_correction", "none"),
            ("loop_ohm", 0.1),
            ("source_a", 1),
            ("load_a", 1.904),
            ("converter_input_v", 11.9),
            ("source_w", 12),
            ("wire_loss_w", 0.1),
            ("converter_loss_w", 2.38),
            ("minimum_area_mm2", 0.1 * 11.9 / (0.36 * 11.64)),
        ]
        self.assertEqual([name for name, _ in rows], [name for name, _ in expected])
        for (name, value), (_, wanted) in zip(rows, expected):
            with self.subTest(quantity=name):
                if isinstance(wanted, str):
                    self.assertEqual(value, wanted)
                else:
                    self.assertNotIsInstance(value, (str, bool))
                    self.assertTrue(name.endswith(UNIT_SUFFIXES), f"{name} has no unit suffix")
                    self.assertAlmostEqual(value, wanted, places=12)
        installed = export_rows(
            case, calculate_feeder(case), "Installed equipment", "gen-1", "sensor-1"
        )
        self.assertEqual(
            installed[1:4],
            [("circuit", "Installed equipment"), ("source_id", "gen-1"), ("load_id", "sensor-1")],
        )
        self.assertEqual(installed[4:], rows[2:])
