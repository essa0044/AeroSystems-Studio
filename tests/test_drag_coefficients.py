"""Drag entered as CD = CD0 + K CL² (roadmap 6.5): the chain by hand, the limits of the data, the exports, the card."""

import csv
import os
import unittest
from dataclasses import replace
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from aerostudio import aircraft_polar, design_sweep, endurance, endurance_panel
from aerostudio import flight_power as fp
from aerostudio.aero_lab import G, WingCase, atmosphere
from aerostudio.aero_lab_panel import AeroLabPanel
from aerostudio.drag_coefficients import ORIGINS, DragCoefficients
from aerostudio.endurance import EnduranceCase, Refused, chain, sweep
from tests.aircraft_polar_files import simple_rows, xflr5

BASE = DragCoefficients(
    0.03, 0.05, 0.4, (0.1, 1.0), (10.0, 25.0), 0.0, "Measured in a wind tunnel", "Report 7, table 2"
)


def case(mass_kg=3.5, altitude_m=0.0, parasite=0.001, **changes):
    return EnduranceCase(
        wing=WingCase(mass_kg=mass_kg, altitude_m=altitude_m),
        parasite_drag_area_m2=parasite,
        aircraft_polar=replace(BASE, **changes),
    )


class ChainTests(unittest.TestCase):
    def test_the_drag_is_cd0_plus_k_cl_squared_by_hand(self):
        for altitude, mass, speed in ((0.0, 3.5, 15.0), (1200.0, 3.0, 13.5)):
            result = chain(case(mass, altitude), speed)
            q = atmosphere(altitude).density_kg_m3 * speed**2 / 2
            cl = mass * G / (q * 0.4)
            for step, expected in (
                ("Wing lift coefficient", cl),
                ("Wing profile drag", q * 0.4 * 0.03),
                ("Induced drag", q * 0.4 * 0.05 * cl**2),
                ("Parasite drag", q * 0.001),
                ("Thrust", q * (0.4 * (0.03 + 0.05 * cl**2) + 0.001)),
            ):
                self.assertAlmostEqual(result.value(step), expected, places=12, msg=step)

    def test_a_computed_polar_with_the_same_drag_gives_the_same_chain(self):
        rows = simple_rows(speed=15.0)  # 0.02 + 0.04 CL² at these lift coefficients
        polar = aircraft_polar.read_polars([(xflr5(rows, speed=15.0), "same.txt")], 0.4)
        for cl in (0.3, 0.5, 0.7):
            mass = cl * atmosphere(0).density_kg_m3 * 15.0**2 / 2 * 0.4 / G
            entered = chain(case(mass, zero_lift_cd=0.02, lift_factor=0.04), 15.0)
            read = chain(replace(case(mass), aircraft_polar=polar), 15.0)
            for step in ("Thrust", "Induced drag", "Pack power", "Endurance"):
                self.assertAlmostEqual(entered.value(step), read.value(step), places=6, msg=step)

    def test_the_table_names_the_basis_and_the_source(self):
        for origin, basis in ORIGINS.items():
            steps = {step.name: step for step in chain(case(origin=origin), 15.0).steps}
            for name, words in (
                ("Wing profile drag", f"q Sref CD0, CD0 0.03; {origin.lower()}: Report 7, table 2"),
                ("Induced drag", "q Sref K CL², K 0.05 from the same source"),
            ):
                self.assertEqual(steps[name].basis, basis)
                self.assertIn(words, steps[name].source)

    def test_the_flight_power_check_predicts_the_chains_pack_power(self):
        for speed in (12.0, 15.0, 19.0):
            self.assertEqual(
                fp.battery_power_w(case(), speed, 0.0, 0.0, 15.0, 0.001),
                chain(case(), speed).value("Pack power"),
            )


class LimitTests(unittest.TestCase):
    def refusal(self, speed, **changes):
        with self.assertRaises(Refused) as caught:
            endurance.drag(case(**changes).wing, speed, 0.0, None, case(**changes).aircraft_polar)
        self.assertTrue(caught.exception.outside)
        return caught.exception.wing, str(caught.exception)

    def test_the_airspeed_stays_within_a_tenth_of_the_datas_reynolds_numbers(self):
        light = {"mass_kg": 1.0, "lift_range": (0.0, 1.0)}
        for speed in (9.0, 27.5):
            endurance.drag(case(**light).wing, speed, 0.0, None, case(**light).aircraft_polar)
        for speed, end in ((8.99, "polar low speed"), (27.51, "polar high speed")):
            wing, text = self.refusal(speed, **light)
            self.assertEqual(wing, end)
            self.assertIn(
                "outside the 9.0 to 27.5 m/s that the drag coefficients cover, within 10% of the",
                text,
            )
            self.assertIn("at 10.0 to 25.0 m/s and 0 m.", text)

    def test_nothing_is_extrapolated_in_lift(self):
        weight = 2 * 3.5 * G / (atmosphere(0).density_kg_m3 * 0.4)
        wing, text = self.refusal(weight**0.5 * 0.99)
        self.assertEqual(wing, "polar high lift")
        self.assertRegex(
            text,
            r"needs a lift coefficient of 1\.020, above the 1\.000 .* Fly faster, or enter a smaller",
        )
        wing, text = self.refusal((weight / 0.5) ** 0.5 * 1.01, lift_range=(0.5, 1.0))
        self.assertEqual(wing, "polar low lift")
        self.assertRegex(
            text, r"of 0\.490, below the 0\.500 .* Fly slower, or enter a larger mass\.$"
        )

    def test_the_covered_airspeeds_are_those_that_are_not_refused(self):
        for mass, altitude, data in (
            (3.5, 0.0, 0.0),
            (1.0, 0.0, 0.0),
            (3.5, 2500.0, 0.0),
            (2.0, 0.0, 3000.0),
            (60.0, 0.0, 0.0),
        ):
            coefficients, air, flown = replace(BASE, altitude_m=data), atmosphere(altitude), []
            for tenth in range(10, 601):
                try:
                    coefficients.coefficients(mass, tenth / 10, air)
                    flown.append(tenth / 10)
                except aircraft_polar.Outside:
                    pass
            self.assertEqual(
                coefficients.covered_speeds(mass, altitude),
                f"{flown[0]:.1f} to {flown[-1]:.1f} m/s" if flown else "no airspeed",
            )

    def test_every_input_is_checked(self):
        for words, changes in (
            ("CD0 must be above 0", {"zero_lift_cd": 0.0}),
            ("CD0 must be", {"zero_lift_cd": float("nan")}),
            ("K must be above 0 and at most 1", {"lift_factor": -0.01}),
            ("K must be", {"lift_factor": 1.1}),
            ("reference area must be", {"area_m2": 0.0}),
            ("reference area must be", {"area_m2": float("inf")}),
            ("highest lift coefficient must be above", {"lift_range": (0.5, 0.5)}),
            ("highest lift coefficient must be above 0", {"lift_range": (-1.0, 0.0)}),
            ("airspeeds of the data must be positive", {"speeds_m_s": (0.0, 20.0)}),
            ("the highest not below the lowest", {"speeds_m_s": (20.0, 10.0)}),
            ("between 0 and 11,000 m", {"altitude_m": 12_000.0}),
            ("basis must be one of", {"origin": "Guessed"}),
            ("source of the coefficients in one line", {"reference": "  "}),
            ("up to 200 characters", {"reference": "x" * 201}),
            ("in one line", {"reference": "a\nb"}),
        ):
            with self.subTest(changes), self.assertRaisesRegex(ValueError, words):
                replace(BASE, **changes)
        replace(BASE, speeds_m_s=(15.0, 15.0))  # one airspeed is enough

    def test_the_best_glide_shows_a_wrong_entry(self):
        self.assertIn("ratio is 12.9, at a lift coefficient of 0.77.", BASE.coverage(3.5, 0.0))
        self.assertIn(
            "ratio is 10.5, at a lift coefficient of 0.40.",
            replace(BASE, lift_range=(0.1, 0.4)).coverage(3.5, 0),
        )


class ExportTests(unittest.TestCase):
    def test_the_exports_name_the_coefficients_and_leave_replaced_inputs_empty(self):
        columns = endurance.case_columns(case())
        self.assertEqual(
            {
                name.removeprefix("aircraft_polar_"): value
                for name, value in columns.items()
                if name.startswith("aircraft_polar_") and value != ""
            },
            {
                "kind": "drag coefficients",
                "names": "Report 7, table 2",
                "reference_area_m2": 0.4,
                "altitude_m": 0.0,
                "speeds_m_s": "10 to 25",
                "basis": "measured",
                "cd0": 0.03,
                "k": 0.05,
                "lift_coefficients": "0.1 to 1",
            },
        )
        self.assertEqual(
            {columns[name] for name in endurance.REPLACED_COLUMNS if name in columns}, {""}
        )
        row = next(csv.DictReader(endurance.sweep_csv(case(), sweep(case(), [15.0])).splitlines()))
        self.assertEqual((row["status"], row["aircraft_polar_k"]), ("flown", "0.05"))

    def test_a_design_sweep_keeps_the_aircraft(self):
        with self.assertRaisesRegex(
            ValueError, "cannot vary while a whole-aircraft polar is loaded"
        ):
            design_sweep.sweep(case(), "area_m2", (0.3, 0.4), "parallel_cells", (3, 6))
        result = design_sweep.sweep(case(), "mass_kg", (3.0, 3.5), "parallel_cells", (3, 6))
        self.assertTrue(all(design.chain is not None for design in result.designs))


class CardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.panel.resize(900, 720)
        self.panel.show()
        self.app.processEvents()
        self.card = self.panel.endurance

    def tearDown(self):
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def enter(self, fill, answer=QDialog.Accepted):
        def execute(dialog):
            fill(dialog)
            return answer

        with patch.object(endurance_panel.DragCoefficientsDialog, "exec", execute):
            self.card.enter_coefficients.click()

    def test_coefficients_replace_the_wing_and_clearing_returns_to_it(self):
        card, before = self.card, self.card.summary.text()

        def fill(dialog):
            ok = dialog.buttons.button(QDialogButtonBox.Ok)
            self.assertFalse(ok.isEnabled())
            self.assertIn("Enter the source of the coefficients", dialog.state.text())
            dialog.reference.setText(" Glide test, 3 May ")
            dialog.origin.setCurrentText("Measured in flight")
            self.assertTrue(ok.isEnabled())
            self.assertIn("At 3.50 kg and 0 m they cover 11.9 to 27.5 m/s.", dialog.state.text())
            dialog.spins[4].setValue(0.05)  # the highest lift coefficient, below the lowest
            self.assertFalse(ok.isEnabled())
            self.assertIn("above the lowest, not 0.05", dialog.state.text())
            dialog.spins[4].setValue(1.0)

        self.enter(fill)
        self.assertEqual(
            card.aircraft_polar,
            DragCoefficients(
                0.03,
                0.05,
                0.4,
                (0.1, 1.0),
                (10.0, 25.0),
                0.0,
                "Measured in flight",
                "Glide test, 3 May",
            ),
        )
        self.assertEqual(card.inputs["parasite_drag_area_m2"].value(), 0.0)
        self.assertIn(
            "Drag coefficients CD0 0.03 and K 0.05, measured in flight: Glide test, 3 May",
            card.aircraft_note.text(),
        )
        self.assertTrue(card.clear_aircraft_polar.isEnabled())
        self.assertNotEqual(card.summary.text(), before)

        def reopen(dialog):
            self.assertEqual(dialog.polar, card.aircraft_polar)
            dialog.spins[0].setValue(0.04)

        self.enter(reopen, QDialog.Rejected)
        self.assertEqual(card.aircraft_polar.zero_lift_cd, 0.03)
        self.enter(reopen)
        self.assertEqual(card.aircraft_polar.zero_lift_cd, 0.04)
        card.clear_aircraft_polar.click()
        self.assertEqual((card.aircraft_polar, card.summary.text()), (None, before))


if __name__ == "__main__":
    unittest.main()
