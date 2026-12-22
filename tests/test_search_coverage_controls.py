"""Exercise the background search and uncertainty controls with successful and failed runs."""

from dataclasses import replace
from threading import Event
import unittest
from unittest.mock import patch

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QApplication

from aerostudio import aero_report, design_search as search, design_sweep as grid
from aerostudio import endurance_uncertainty as eu
from aerostudio.aero_lab_panel import AeroLabPanel
from tests.test_aero_report import Document
from tests.test_page import offered
from tests.test_reconciliation_panel import wait_until


class SearchAndBandControlsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.addCleanup(self.close_panel)
        self.search = self.panel.design_search
        self.band = self.panel.endurance.band_card
        self.band.draws.setValue(4)

    def close_panel(self):
        self.search.cancel()
        self.band.cancel()
        self.assertTrue(wait_until(lambda: not self.search._jobs and self.band.job is None, 10000))
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def test_invalid_controls_and_search_error_return_the_card_to_idle(self):
        self.search.choices[1].setCurrentIndex(self.search.choices[1].findData("area_m2"))
        self.search.run_button.click()
        self.assertFalse(self.search.running)
        self.assertIn("one to four different", self.search.status.text())
        self.search.choices[1].setCurrentIndex(self.search.choices[1].findData("parallel_cells"))
        with patch.object(search, "run_search", side_effect=OSError("failed reading model")):
            self.search.run_button.click()
            self.assertTrue(wait_until(lambda: not self.search.running, 10000))
        self.assertTrue(self.search.run_button.isEnabled())
        self.assertFalse(offered(self.search.cancel_button))
        self.assertIsNone(self.search.result)
        self.assertIn("Search failed: failed reading model", self.search.status.text())

    def test_only_an_input_in_use_has_a_range_to_set(self):
        search_card = self.search

        def ranges():
            return [
                offered(low) and offered(high)
                for low, high in zip(search_card.lows, search_card.highs)
            ]

        self.assertEqual(ranges(), [True, True, False, False])
        self.assertFalse(offered(search_card.cancel_button))  # nothing runs
        choice = search_card.choices[2]
        choice.setCurrentIndex(choice.findData("mass_kg"))
        self.assertEqual(ranges(), [True, True, True, False])
        self.assertLess(search_card.lows[2].value(), search_card.highs[2].value())
        choice.setCurrentIndex(0)  # Unused again
        self.assertEqual(ranges(), [True, True, False, False])

    def test_stopped_search_cannot_install_its_late_result(self):
        entered, released = Event(), Event()
        original = search.run_search

        def late(case, spec, progress, cancelled):
            entered.set()
            if not released.wait(8):
                raise RuntimeError("test release timed out")
            return original(case, replace(spec, designs=1))

        with patch.object(search, "run_search", side_effect=late):
            self.search.run_button.click()
            try:
                self.assertTrue(wait_until(entered.is_set, 4000))
                self.assertTrue(offered(self.search.cancel_button))
                self.search.cancel_button.click()
                self.assertIn("Search cancelled", self.search.status.text())
            finally:
                released.set()
            self.assertTrue(wait_until(lambda: not self.search._jobs, 10000))
        self.assertIsNone(self.search.result)
        self.assertTrue(self.search.run_button.isEnabled())

    def test_band_invalid_seed_and_worker_error_are_reported(self):
        self.band.seed.setText("no seed")
        self.band.run_button.click()
        self.assertIn("unsigned 64-bit seed", self.band.status.text())
        self.assertIsNone(self.band.job)
        self.band.seed.setText("7")
        with patch.object(eu, "run", side_effect=RuntimeError("measurement unavailable")):
            self.band.run_button.click()
            self.assertTrue(wait_until(lambda: self.band.job is None, 10000))
        self.assertEqual(self.band.status.text(), "measurement unavailable")
        self.assertTrue(self.band.run_button.isEnabled())
        self.assertFalse(offered(self.band.cancel_button))
        self.assertIsNone(self.band.band_result())

    def test_band_cancel_keeps_only_a_previous_result_with_matching_settings(self):
        self.band.run_button.click()
        self.assertTrue(wait_until(lambda: self.band.job is None, 10000))
        previous = self.band.band_result()
        self.assertIsNotNone(previous)
        entered, released = Event(), Event()
        stop_states = []

        def cancelled(*args, **kwargs):
            entered.set()
            if not released.wait(8):
                raise RuntimeError("test release timed out")
            stop_states.append(kwargs["cancelled"]())
            raise eu.Cancelled()

        with patch.object(eu, "run", side_effect=cancelled):
            self.band.run_button.click()
            try:
                self.assertTrue(wait_until(entered.is_set, 4000))
                # Double clicks on the Run button or calls during the run cannot start a second worker.
                job = self.band.job
                self.band.start()
                self.assertIs(self.band.job, job)
                self.assertTrue(offered(self.band.cancel_button))
                self.band.cancel_button.click()
                self.assertFalse(offered(self.band.cancel_button))  # once is enough
                self.assertIn("Cancelling", self.band.status.text())
            finally:
                released.set()
            self.assertTrue(wait_until(lambda: self.band.job is None, 10000))
        self.assertEqual(stop_states, [True])
        self.assertIs(self.band.band_result(), previous)
        self.assertIn("accepted", self.band.status.text())
        self.band.seed.setText("bad seed")
        self.assertIsNone(self.band.band_result())
        self.assertIn("outdated", self.band.status.text())

    def test_band_restore_rejects_a_different_speed_and_reports_all_refusals(self):
        chain = self.panel.endurance
        result = eu.run(chain.case(), 1, draws=4, limits=chain.drive_limits())
        with self.assertRaisesRegex(ValueError, "different inputs"):
            self.band.restore_band(result)
        chain.chain_speed.setValue(1)
        self.band.restore_band(result)
        self.assertEqual(self.band.band_result(), result)
        self.assertIn("4 refused", self.band.status.text())
        self.assertEqual(self.band.table.item(0, 1).text(), "Unavailable")
        report = aero_report._Report(self.panel)
        report.uncertainty_band(result)
        self.assertIn("0 of 4 draws accepted", Document("".join(report.html)).text)

    def test_search_diagnostics_for_limits_and_refusals(self):
        case = self.panel.endurance.case()
        axis = search.SearchAxis("parallel_cells", 2, 6)

        def show(spec):
            result = search.run_search(case, spec)
            self.search.restore(spec, result.to_dict())
            report = aero_report._Report(self.panel)
            report.search(self.search)
            return result, self.search.status.text(), Document("".join(report.html)).text

        # Method 2 starts from refused designs too, so its finishes can all be refused.
        spec = search.SearchSpec(
            (axis,), airspeed="chain", speed_m_s=15, limits=grid.Limits(max_mass_kg=3.5), version=2
        )
        result, text, html = show(spec)
        self.assertEqual(result.blockers, ("Mass",))
        self.assertIn("Better designs exceeded: Mass", text)
        self.assertIn("Limits blocking a better tested design", html)
        self.assertIn("Limit exceeded", html)
        self.assertNotIn("No restarts", text)
        result, text, html = show(replace(spec, limits=grid.Limits(max_mass_kg=0.1)))
        self.assertIsNone(result.best)
        self.assertIsNotNone(result.closest)
        self.assertIn("No feasible design. Closest", text)
        self.assertIn("No feasible design found", html)
        self.assertIn(result.closest.violations[0], html)
        result, text, html = show(
            replace(spec, axes=(search.SearchAxis("area_m2", 0.1, 0.12),), designs=13)
        )
        self.assertFalse(result.best)
        self.assertTrue(result.refusals)
        self.assertIn("Feasible restart finishes: 0 of", text)
        self.assertIn("Feasible restart finishes: 0 of", html)
        self.assertIn("Example refusal", text)
        self.assertIn("Refusal group", html)

    def test_finished_band_rechecks_settings_even_if_change_signals_are_blocked(self):
        entered, released = Event(), Event()
        real = eu.run

        def delayed(*args, **kwargs):
            entered.set()
            if not released.wait(8):
                raise RuntimeError("test release timed out")
            return real(*args, **kwargs)

        for seed in ("another seed", "7"):
            self.band.seed.setText("3")
            entered.clear()
            released.clear()
            with patch.object(eu, "run", side_effect=delayed):
                self.band.run_button.click()
                try:
                    self.assertTrue(wait_until(entered.is_set, 4000))
                    with QSignalBlocker(self.band.seed):
                        self.band.seed.setText(seed)
                finally:
                    released.set()
                self.assertTrue(wait_until(lambda: self.band.job is None, 10000))
            self.assertEqual(self.band.status.text(), "Inputs changed during the run. Run again.")
            self.assertIsNone(self.band.result)

    def test_completed_worker_tolerates_destroyed_receiver(self):
        from shiboken6 import delete
        from aerostudio.endurance_band_panel import _Job

        chain = self.panel.endurance
        job = _Job(
            chain.case(), chain.speed_m_s(), chain.drive_limits(), dict(draws=1, seed=3, spread=0)
        )
        delete(job.signals)
        # A real successful model run still completes if the signal's Qt object was destroyed.
        with patch.object(eu, "run", wraps=eu.run) as called:
            self.assertIsNone(job.run())
        called.assert_called_once()
