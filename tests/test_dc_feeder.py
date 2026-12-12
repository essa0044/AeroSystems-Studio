import unittest

from aerostudio.dc_feeder import Feeder, calculate_feeder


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
        self.assertAlmostEqual(at_limit.source_w, at_limit.wire_loss_w + at_limit.converter_loss_w + 9.52)
