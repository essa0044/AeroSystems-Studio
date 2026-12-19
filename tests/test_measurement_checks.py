"""Protocol and leakage checks for the external measurements."""

import unittest
from dataclasses import replace
from math import sqrt
from unittest.mock import patch
import io
from contextlib import redirect_stdout
from aerostudio import measurement_checks as m


class Measurements(unittest.TestCase):
    def test_southampton_compares_only_separate_recordings(self):
        for flight, n in ((421, 972), (121, 1435)):
            self.assertEqual(len(m.southampton_pairs(flight)), n)
            self.assertGreater(m.southampton_drive(flight)["channel_bias_w"], 30)
        with self.assertRaises(ValueError):
            m.southampton_drive(21)

    def test_only_reference_data_can_fill_a_bin(self):
        def row(flight, watts, speed="14.1", rpm="6100"):
            return dict(flight=str(flight), channel2_w=str(watts), ias_m_s=speed, rpm=rpm)

        rows = (
            [row(21, 10)] * 4
            + [row(421, 100)] * 3
            + [row(121, 500), row(21, 99, "16"), row(21, 99, rpm="6500")]
        )
        with patch.object(m, "_rows", return_value=rows):
            with self.assertRaises(ValueError):
                m.southampton_drive(421)
            rows.append(row(21, 20))
            self.assertEqual(m.southampton_pairs(421), [(12, 100)] * 3)

    def test_print_all_checks(self):
        output = io.StringIO()
        with redirect_stdout(output):
            m.main()
        for name in ("MIT", "ETH", "NTNU", "UIUC", "Southampton"):
            self.assertIn(name, output.getvalue())

    def test_battery_repeat_within_specimen(self):
        for battery, t, wh in [(13, 69.5, 1.30065), (21, 81.5, 2.2552), (22, -65, -1.46255)]:
            check = m.battery_repeat(battery)
            self.assertAlmostEqual(check["repeat_time_error_s"], t)
            self.assertAlmostEqual(check["repeat_energy_error_wh"], wh, places=4)
        with self.assertRaises(ValueError):
            m.battery_repeat(999)

    def test_battery_holdout_is_the_fourth_block(self):
        values = [m.Discharge(21, 4, 50, 5), m.Discharge(21, 2, 20, 3), m.Discharge(21, 3, 40, 4)]
        self.assertEqual(m.repeat(values)["repeat_time_error_s"], -20)
        for group in (
            values[:2],
            values + [values[1]],
            values[:2] + [replace(values[2], battery=22)],
        ):
            with self.assertRaises(ValueError):
                m.repeat(group)

    def test_ntnu_training_is_centered_on_each_clip(self):
        a = m.Clip("a", "training", (1, 2, 3), (15.9, 15.8, 15.7))
        b = m.Clip("b", "training", (0, 1, 2), (11, 10.9, 10.8))
        withheld = m.Clip("c", "validation", (0, 1, 3), (10, 4, 1))
        self.assertAlmostEqual(m.resistance([a, b, withheld]), 0.1)
        with self.assertRaises(ValueError):
            m.resistance([withheld])

    def test_voltage_reference_stops_at_one_second(self):
        clip = m.Clip("test", "validation", (2,) * 40 + (3, 4), (12,) * 40 + (11.9, 11.7))
        score = m.voltage_errors(clip, 0.1)
        self.assertAlmostEqual(score["x8_voltage_rmse_mv"], 100 / sqrt(2))
        self.assertAlmostEqual(score["x8_constant_rmse_mv"], 1000 * sqrt(0.05))
        with self.assertRaises(ValueError):
            m.voltage_errors(replace(clip, split="training"), 0.1)

    def test_held_out_ntnu_clips(self):
        clips = m.x8_clips()
        self.assertEqual(len(clips), 17)
        self.assertEqual(sum(c.split == "validation" for c in clips), 4)
        self.assertAlmostEqual(m.resistance(clips), 0.03145, places=4)
        for clip in clips:
            if clip.split == "validation":
                result = m.x8_voltage(clip.name)
                self.assertLess(result["x8_voltage_rmse_mv"], result["x8_constant_rmse_mv"])
        with self.assertRaises(ValueError):
            m.x8_voltage("missing")

    def test_two_cam_sweep_checks(self):
        for rpm in (4987, 5019):
            self.assertEqual(len(m.cam_errors(rpm)), {4987: 10, 5019: 12}[rpm])
            check = m.cam_sweep(rpm)
            self.assertGreater(check["propeller_ct_rmse"], 0)
            self.assertGreater(check["propeller_cp_rmse"], 0)
        with self.assertRaises(ValueError):
            m.cam_sweep(4000)

    def test_solar_monitor_independent_of_bus(self):
        for night in (1, 2, 3):
            check = m.solar_night(night)
            self.assertLess(abs(check["solar_bias_w"]), 1)
            self.assertGreaterEqual(check["solar_rmse_w"], abs(check["solar_bias_w"]))
        with self.assertRaises(ValueError):
            m.solar_night(4)
