import csv
import importlib.util
import io
import tempfile
import unittest
from dataclasses import replace
from math import degrees, pi
from pathlib import Path

import numpy as np

from aerostudio import aero_lab as aero, endurance, flight_power, measured_flights as mf

ROOT = Path(__file__).resolve().parents[1]
# At the published inputs: bias W, RMSE W, count, fitted area m2, fitted RMSE W, withheld RMSE W, withheld count.
PINNED = {
    "atlantiksolar-curve": (10.096, 10.575, 16, 0.003419, 2.478, 2.608, 16),
    "atlantiksolar-dawn": (6.045, 6.969, 7, 0.000911, 2.470, 2.831, 7),
    "atlantiksolar-nights": (7.096, 7.337, 3, None, None, None, 0),
    "skywalker-x8": (-42.805, 42.805, 1, 0.008900, 0.0, None, 0),
}


def builder():
    spec = importlib.util.spec_from_file_location(
        "measured_flights_tool", ROOT / "tools" / "measured_flights.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MeasuredFlightTests(unittest.TestCase):
    def test_the_results_are_pinned(self):
        self.assertEqual(list(PINNED), list(mf.BUILDERS))
        for key, pinned in PINNED.items():
            with self.subTest(key):
                found = mf.result(key)
                values = (
                    found.bias_w,
                    found.rmse_w,
                    found.count,
                    found.fitted_drag_area_m2,
                    found.fitted_rmse_w,
                    found.withheld_rmse_w,
                    found.withheld_count,
                )
                for value, expected, digits in zip(
                    values, pinned, (3, 3, 0, 6, 3, 3, 0), strict=True
                ):
                    if expected is None:
                        self.assertIsNone(value)
                    else:
                        self.assertAlmostEqual(value, expected, places=digits)
        x8 = mf.result("skywalker-x8")
        (point,) = x8.points
        self.assertEqual((point.count, x8.speed_count), (65, 1))
        for value, expected in (
            (point.airspeed_m_s, 17.915),
            (point.measured_power_w, 179.235),
            (point.speed_rpm, 4878.3),
            (x8.speed_bias_w, 15.549),
            (point.speed_thrust_n, 6.520),
            (point.needed_thrust_n, 4.181),
        ):
            self.assertAlmostEqual(value / expected, 1.0, places=3)

    def test_the_four_slowest_points_of_the_curve_are_refused_for_their_lift(self):
        refused = [point for point in mf.result("atlantiksolar-curve").points if point.refusal]
        self.assertEqual([round(point.airspeed_m_s, 1) for point in refused], [7.4, 7.4, 7.5, 7.6])
        for point in refused:
            self.assertIn("beyond the highest lift coefficient in the data", point.refusal)

    def test_one_flights_drag_predicts_the_other(self):
        there, back = (
            mf.errors(*keys)
            for keys in (
                ("atlantiksolar-dawn", "atlantiksolar-curve"),
                ("atlantiksolar-curve", "atlantiksolar-dawn"),
            )
        )
        self.assertAlmostEqual(there["flight_power_bias_percent"], 2.55, places=1)
        self.assertAlmostEqual(back["flight_power_bias_percent"], -3.55, places=1)
        area = mf.result("atlantiksolar-curve").fitted_drag_area_m2
        self.assertEqual(
            mf.transfer("atlantiksolar-dawn", "atlantiksolar-curve").case.parasite_drag_area_m2,
            area,
        )

    def test_the_registrys_statistics_are_those_of_the_comparison(self):
        curve, x8 = mf.errors("atlantiksolar-curve"), mf.errors("skywalker-x8")
        mean = np.mean(
            [
                p.measured_power_w
                for p in mf.result("atlantiksolar-curve").points
                if p.predicted_power_w
            ]
        )
        self.assertAlmostEqual(
            curve["flight_power_bias_percent"], 100 * mf.result("atlantiksolar-curve").bias_w / mean
        )
        self.assertEqual(
            curve["flight_power_withheld_rmse_w"], mf.result("atlantiksolar-curve").withheld_rmse_w
        )
        self.assertIsNone(curve["motor_speed_power_bias_percent"])
        self.assertIsNone(x8["flight_power_withheld_rmse_w"])
        self.assertAlmostEqual(
            x8["motor_speed_power_bias_percent"], 100 * 15.5490 / 179.2293, places=3
        )

    def test_every_input_shown_is_the_one_used(self):
        def shown(flight):
            return {item.name: item for item in flight.inputs}

        for key in ("atlantiksolar-curve", "atlantiksolar-dawn"):
            flight, inputs = mf.flight(key), shown(mf.flight(key))
            case, wing = flight.case, flight.case.wing
            for name, text in {
                "Mass": f"{wing.mass_kg:g} kg",
                "Wing": f"5.69 m × {wing.chord_m:g} m, {wing.area_m2:.2f} m²",
                "Span efficiency": f"{wing.span_efficiency:g}",
                "Parasite drag area": f"{case.parasite_drag_area_m2:g} m²",
                "Propeller": f"{case.propeller_diameter_m:g} m, ",
                "Controller efficiency": f"{case.controller_efficiency:g}",
                "Motor and gearbox": f"so {case.motor_kv_rpm_per_v:g} rpm/V at the propeller",
                "Motor losses": f"I0 {case.motor_no_load_current_a:.2f} A and Rm {case.motor_resistance_ohm:g} Ω",
                "Avionics power": f"{flight.settings.avionics_power_w:g} W",
            }.items():
                self.assertIn(text, inputs[name].value)
        self.assertEqual(
            shown(mf.flight("atlantiksolar-curve"))["Altitude"].value, f"{wing.altitude_m:g} m"
        )
        flight, inputs = mf.flight("skywalker-x8"), shown(mf.flight("skywalker-x8"))
        case, wing, drag = flight.case, flight.case.wing, flight.case.aircraft_polar
        for name, text in {
            "Mass": f"{wing.mass_kg:g} kg",
            "Wing": f"{wing.area_m2:g} m², chord {wing.chord_m:g} m",
            "Drag": f"C_D0 {drag.zero_lift_cd:g}, K {drag.lift_factor:g}",
            "Propeller": f"{case.propeller_diameter_m:g} m, ",
            "Motor": f"{case.motor_kv_rpm_per_v:g} rpm/V and Rm {case.motor_resistance_ohm:g} Ω",
            "Motor no-load current": f"{case.motor_no_load_current_a:g} A",
            "Controller efficiency": f"{case.controller_efficiency:g}",
            "Avionics power": f"{flight.settings.avionics_power_w:g} W",
        }.items():
            self.assertIn(text, inputs[name].value)
        self.assertEqual((drag.area_m2, case.parasite_drag_area_m2), (wing.area_m2, 0.0))
        for flight in mf.flights():
            self.assertEqual(
                {item.basis for item in flight.inputs}, {"measured", "published", "assumed"}
            )
            self.assertTrue(flight.credit and flight.limits and flight.about)
            self.assertRegex(flight.credit, r"doi:10\.\d+/")

    def test_the_figures_that_the_inputs_quote(self):
        case = mf.flight("atlantiksolar-curve").case
        air = aero.atmosphere(case.wing.altitude_m)
        reynolds = air.density_kg_m3 * 8.3 * case.wing.chord_m / air.viscosity_pa_s
        self.assertAlmostEqual(0.074 * reynolds**-0.2, 0.0067, places=4)  # the paper's equation 8
        self.assertAlmostEqual(
            0.074 * reynolds**-0.2 * case.wing.area_m2, case.parasite_drag_area_m2, places=4
        )
        at = flight_power._condition(case, 8.3, case.wing.altitude_m, 0.0, 22.0)
        point = endurance.propeller_share(
            case, flight_power._thrust(case, at, case.parasite_drag_area_m2), 8.3, at.density_kg_m3
        )
        motor = endurance.motor_point(
            point.torque_n_m, point.speed_rpm, *endurance.motor_constants(case)
        )
        self.assertAlmostEqual(motor.efficiency, 0.806, places=2)
        drag = mf.flight("skywalker-x8").case.aircraft_polar
        angle = np.linspace(
            -0.1, 0.2, 3001
        )  # Table I of the ICUAS paper, without elevon deflection
        lift, published = (
            0.058192 + 3.996278 * angle,
            0.023617 + 0.012051 * angle + 1.725632 * angle**2,
        )
        inside = (lift >= drag.lift_range[0]) & (lift <= drag.lift_range[1])
        ratio = (drag.zero_lift_cd + drag.lift_factor * lift**2) / published
        self.assertLess(np.abs(ratio - 1)[inside].max(), 0.0231)


class GuideTests(unittest.TestCase):
    """docs/flight-power.md quotes the results and what the assumptions behind them are worth."""

    @classmethod
    def setUpClass(cls):
        cls.guide = (ROOT / "docs" / "flight-power.md").read_text(encoding="utf-8")

    def quoted(self, *texts):
        for text in texts:
            with self.subTest(text):
                self.assertIn(text, self.guide)

    @staticmethod
    def signed(value, digits=2):
        return f"{value:+.{digits}f}".replace("-", "−")

    @staticmethod
    def percent(found, value):
        return (
            100
            * value
            / np.mean([p.measured_power_w for p in found.points if p.predicted_power_w is not None])
        )

    def errors(self, found):
        return (
            f"{self.signed(found.bias_w)} W ({self.signed(self.percent(found, found.bias_w), 1)} %)",
            f"{found.rmse_w:.2f} W ({self.percent(found, found.rmse_w):.1f} %)",
        )

    def test_the_results(self):
        for flight in mf.flights():
            found = mf.result(flight.key)
            flown = (
                f"{found.count} of {len(found.points)}"
                if found.count < len(found.points)
                else f"{found.count}"
            )
            bias, rmse = self.errors(found)
            withheld = (
                "None, as only one airspeed was flown"
                if found.count == 1
                else "None"
                if found.withheld_rmse_w is None
                else f"{found.withheld_rmse_w:.2f} W ({self.percent(found, found.withheld_rmse_w):.1f} %)"
            )
            fitted = (
                "None fits, because rising air helped the flight"
                if found.fitted_drag_area_m2 is None
                else f"{found.fitted_drag_area_m2:.4f} m²"
            )
            (row,) = (
                line for line in self.guide.splitlines() if line.startswith(f"| {flight.title} |")
            )
            with self.subTest(flight.key):
                self.assertTrue(
                    row.startswith(f"| {flight.title} | {flown} | {bias} | {rmse} | {fitted}"), row
                )
                self.assertTrue(row.endswith(f" | {withheld} |"), row)
        for keys in (
            ("atlantiksolar-dawn", "atlantiksolar-curve"),
            ("atlantiksolar-curve", "atlantiksolar-dawn"),
        ):
            self.quoted(*self.errors(mf.transfer(*keys)))
        self.quoted(
            f"leaves a bias of {self.errors(mf.transfer('atlantiksolar-nights', 'atlantiksolar-curve'))[0]}."
        )
        (x8,) = mf.result("skywalker-x8").points
        self.quoted(
            f"{x8.count} steady windows of 10 s",
            f"a mean of {x8.measured_power_w:.2f} W at {x8.speed_rpm:,.0f} rpm",
            f"asks for {x8.speed_power_w:.2f} W, {x8.speed_error_w:.2f} W ("
            f"{self.signed(100 * x8.speed_error_w / x8.measured_power_w, 1)} %)",
            f"The chain predicts {x8.predicted_speed_rpm:,.0f} rpm",
            f"a shift of {x8.power_change_at_recorded_rpm_w:+.2f} W from the original prediction of {x8.predicted_power_w:.2f} W",
            f"{x8.speed_thrust_n:.2f} N of thrust",
            f"ask for {x8.needed_thrust_n:.2f} N",
        )

    def test_the_tables_spread(self):
        table = mf.flight("atlantiksolar-dawn").log
        self.quoted(
            f"scatter by {min(table.scatter_w):.1f} to {max(table.scatter_w):.1f} W",
            f"the {min(w.count for w in table.windows)} to {max(w.count for w in table.windows)} such minutes",
        )

    def test_what_the_assumptions_of_atlantiksolar_are_worth(self):
        flight, found = mf.flight("atlantiksolar-curve"), mf.result("atlantiksolar-curve")
        case, avionics = flight.case, flight.settings.avionics_power_w
        points = [point for point in found.points if point.predicted_power_w is not None]
        level = [point.needed_thrust_n * point.airspeed_m_s for point in points]
        chain = [
            power / (point.predicted_power_w - avionics) for power, point in zip(level, points)
        ]
        ideal = np.mean(
            [
                power / 0.62 + avionics - point.measured_power_w
                for power, point in zip(level, points)
            ]
        )
        self.quoted(
            f"{chain[0]:.2f} at the slowest airspeed compared and {chain[-1]:.2f} at the fastest",
            f"would be {self.signed(ideal)} W ({self.signed(self.percent(found, ideal), 1)} %)",
        )

        def efficiency(case):
            at = flight_power._condition(case, 8.3, case.wing.altitude_m, 0.0, 22.0)
            share = endurance.propeller_share(
                case,
                flight_power._thrust(case, at, case.parasite_drag_area_m2),
                8.3,
                at.density_kg_m3,
            )
            return endurance.motor_point(
                share.torque_n_m, share.speed_rpm, *endurance.motor_constants(case)
            ).efficiency

        split = []
        for current, resistance in ((0.45, 0.238), (0.15, 0.547)):
            other = replace(case, motor_no_load_current_a=current, motor_resistance_ohm=resistance)
            self.assertAlmostEqual(efficiency(other), efficiency(case), places=3)
            split.append(flight_power.check(flight.log, other, flight.settings))
        self.quoted(
            f"{self.signed(split[0].bias_w)} to {self.signed(split[1].bias_w)} W",
            f"withheld RMSE {split[1].withheld_rmse_w:.2f} to {split[0].withheld_rmse_w:.2f} W",
        )
        higher = flight_power.check(
            flight.log, replace(case, wing=replace(case.wing, altitude_m=800)), flight.settings
        )
        self.quoted(f"At 800 m the bias is {self.signed(higher.bias_w)} W")

    def test_what_the_assumptions_of_the_x8_are_worth(self):
        flight = mf.flight("skywalker-x8")
        current = flight.case.motor_no_load_current_a

        def point(amps):
            case = replace(flight.case, motor_no_load_current_a=amps)
            return flight_power.check(flight.log, case, flight.settings).points[0]

        less, used, more = (point(current + step) for step in (-0.5, 0.0, 0.5))
        for name, watts in (("predicted_power_w", "4.2"), ("speed_power_w", "4.6")):
            low, middle, high = (getattr(at, name) for at in (less, used, more))
            self.assertEqual((f"{middle - low:.1f}", f"{high - middle:.1f}"), (watts, watts))
        (row,) = (item for item in flight.inputs if item.name == "Motor no-load current")
        self.assertIn("0.5 A more adds 4.2 W", row.source)
        before = mf.before_correction(flight.key)
        earlier = self.errors(flight_power.check(flight.log, before, flight.settings))[0]
        self.quoted(
            f"The no-load current of {current:.1f} A at 8.4 V",
            "0.5 A more or less changes the predicted power by 4.2 W, and the power from the motor speed by 4.6 W",
            f"the motor alone needs {used.speed_power_w * flight.case.controller_efficiency:.0f} W there, before "
            f"the controller, and the battery gave {used.measured_power_w:.0f} W",
            f"assumed {before.motor_no_load_current_a:g} A, which gave {earlier}",
            # Table 14 of doi:10.1017/aer.2026.10234: 113.0 W of drag power at 18 m/s in the flight without ice.
            f"gives {113.0 / 18:.1f} N at 18 m/s, from the 113 W",
        )
        # Table 8 of doi:10.1007/s13272-025-00816-3 in level flight, with the lift and the thrust coefficient flown.
        (point,) = mf.result("skywalker-x8").points
        wing, air = flight.case.wing, aero.atmosphere(point.altitude_m)
        force = air.density_kg_m3 * point.airspeed_m_s**2 / 2 * wing.area_m2
        lift = wing.mass_kg * aero.G / force
        ratio = point.airspeed_m_s / (point.speed_rpm / 60 * flight.case.propeller_diameter_m)
        thrust = flight.case.propeller.coefficients(ratio)[0]
        drag = force * (0.058 - 0.217 * thrust - 0.034 * lift + 0.225 * lift**2)
        self.quoted(f"gives about {drag:.1f} N here")


class BuilderTests(unittest.TestCase):
    """tools/measured_flights.py makes the tables that Studio ships."""

    @classmethod
    def setUpClass(cls):
        cls.tool = builder()

    def test_the_tables_that_need_no_download_are_the_ones_shipped(self):
        for text, name in (
            (self.tool.curve_table(), "atlantiksolar-power-curve.csv"),
            (self.tool.propeller_table(), "ntnu-cam-14x8.txt"),
        ):
            self.assertEqual((mf.DATA / name).read_bytes(), text.encode("utf-8"), name)

    def test_the_figures_pixels_give_the_papers_own_numbers(self):
        points = [
            (float(row["True airspeed (m/s)"]), float(row["Battery power (W)"]))
            for row in csv.DictReader(io.StringIO(self.tool.curve_table()))
        ]
        self.assertEqual(
            (len(points), round(points[0][0], 1), round(points[-1][0], 1)), (20, 7.4, 13.5)
        )
        speed, power = min(
            points, key=lambda point: point[1]
        )  # "an absolute minimum of 39.7 W at 8.3 m/s"
        self.assertEqual((round(speed, 1), round(power, 1)), (8.3, 39.7))

    def test_the_x8_table_averages_each_second_in_si_units(self):
        with tempfile.TemporaryDirectory() as folder:
            with self.assertRaisesRegex(SystemExit, "holds 0 manoeuvres; the clean flight has 53"):
                self.tool.x8_table(folder)
            for index in range(self.tool.X8_FILES):
                rows = ["TIME,Va_meas,height,phi,voltage,current,RPS"]
                rows += [
                    f"{i / 20:.2f},{18 + i // 20},120,0.1,15,12,{100 * pi}" for i in range(45)
                ]  # 2 s and 5 samples
                (Path(folder) / f"l{index:02d}_ID_1.csv").write_text(
                    "\n".join(rows), encoding="utf-8"
                )
            rows = list(csv.DictReader(io.StringIO(self.tool.x8_table(folder))))
        self.assertEqual(len(rows), 2 * 53)  # the third second has too few samples
        first = rows[0]
        self.assertEqual(
            [float(first[name]) for name in list(first)[:-1]],
            [0.5, 18.0, 120.0, round(degrees(0.1), 2), 15.0, 12.0, 3000.0],
        )
        self.assertEqual(
            [row["Time (s)"] for row in rows[:4]], ["0.5", "1.5", "13.5", "14.5"]
        )  # 3 s, then 10 s apart
        self.assertEqual(rows[2]["Manoeuvre"], "l01_ID_1")

    def test_no_window_joins_two_manoeuvres(self):
        self.assertGreater(self.tool.X8_PAUSE_S, flight_power.MAX_GAP_S)
        with (mf.DATA / "skywalker-x8.csv").open(encoding="utf-8", newline="") as stream:
            rows = list(csv.DictReader(stream))
        self.assertEqual((len(rows), len({row["Manoeuvre"] for row in rows})), (1134, 53))
        flown = {int(float(row["Time (s)"])): row["Manoeuvre"] for row in rows}
        flight = mf.flight("skywalker-x8")
        for window in flight_power.steady_windows(flight.log, flight.settings):
            seconds = range(window.start_s, window.start_s + flight.settings.window_s)
            self.assertEqual(
                len({flown[second] for second in seconds if second in flown}), 1, window.start_s
            )


if __name__ == "__main__":
    unittest.main()
