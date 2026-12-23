"""Every window that opens on top of Studio's own, such as an import: the rules of a page hold there too."""

import ast
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QDialog, QMessageBox, QPushButton

import aerostudio
from aerostudio import (
    aircraft_polar,
    editor,
    endurance_panel,
    model,
    predictions,
    sandbox_builder,
    settings,
    stability_import,
    tutor,
    uncertainty,
)
from aerostudio.aero_lab import WingCase
from aerostudio.prediction_panel import AttachMeasurementDialog
from aerostudio.tutor_panel import AskGuides
from aerostudio.tutor_setup import TutorSetup
from aerostudio.uncertainty_panel import RecordPredictionDialog
from aerostudio.vendor_import_dialog import MeasuredDataReview, QuarcChannelDialog
from aerostudio.vsp_geometry_panel import ImportDialog
from aerostudio.window import Studio
from tests.test_layout import WORDS, greyed, hashes, shown, widened, words
from tests.test_number_box import SAMPLES
from tests.test_page import (
    cut_cells,
    cut_hints,
    cut_tables,
    cut_texts,
    empty_rows,
    open_rows,
    squeezed,
    tab_jumps,
    tab_traps,
    themed,
)
from tests.test_prediction_panel import OUTAGE, make_record
from tests.test_quarc_import import mat4
from tests.test_vsp_geometry import document, wing

WAITING = {  # all that may be greyed out
    "OK",  # until the window has what it asks for
    "Apply wing",  # likewise
    "Back",  # until a second page has been opened
}


def dialog_classes():
    """The names of Studio's classes of windows."""
    names = set()
    for path in Path(aerostudio.__file__).parent.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.ClassDef):
                bases = {base.id for base in node.bases if isinstance(base, ast.Name)}
                if bases & {"QDialog", "NumberDialog"}:
                    names.add(node.name)
    return names - {"NumberDialog"}  # the base of some of them


class DialogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(settings.temporary())
        self.enterContext(themed(self.app))
        self.app.setFont(widened(self.app.font()))
        self.studio = Studio()
        self.studio.flight.first_visit = False  # no flight of its own accord
        self.addCleanup(self.close)

    def close(self):
        with patch.object(QMessageBox, "question", return_value=QMessageBox.Discard):
            self.studio.close()
        self.studio.deleteLater()

    def settle(self):
        for _ in range(12):  # a new width reaches the texts through one layout after another
            self.app.processEvents()

    def opened(self, action):
        """The window that an action opens, without waiting for its answer."""
        windows = []
        with patch.object(QDialog, "exec", new=lambda window: windows.append(window) or 0):
            action()
        return windows[0]

    def windows(self):
        """Each window, as it opens for one of the samples."""
        studio, case = self.studio, WingCase()
        project = model.load_project(OUTAGE)
        ensemble = uncertainty.run_uncertainty(project, samples=8, seed=57, scale=1.0)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        record = make_record(Path(folder.name) / "prediction.json", samples=8)
        polar = SAMPLES / "xflr5-synthetic-fixed-lift-plane-polar.txt"
        channels = QuarcChannelDialog(
            Path("run.mat"), mat4(((0, 1, 2, 3), (0.25, 4, 5, 6))), studio
        )
        with patch.object(TutorSetup, "check"):
            tutor_setup = TutorSetup(studio)
        tutor_setup._report(tutor.NotOllama("The program at this address is not Ollama."))
        yield from (
            endurance_panel.ThrustStandDialog(0.32, studio),
            endurance_panel.AircraftPolarDialog(
                aircraft_polar.read_files([(polar.read_bytes(), polar.name)]), case, studio
            ),
            endurance_panel.DragCoefficientsDialog(case, None, studio),
            editor.NeutralPointDialog(
                stability_import.read_file(SAMPLES / "avl-synthetic-airframe.st"), studio
            ),
            ImportDialog(studio.aero, document(wing()), "wing.vsp3"),
            AttachMeasurementDialog(predictions.load_record(record), studio),
            RecordPredictionDialog(project, ensemble, studio),
            channels,
            tutor_setup,
            AskGuides(studio),
        )
        for index in range(2):
            channels.channel_table.item(index, 0).setText(f"Channel {index + 1}")
            channels.channel_table.cellWidget(index, 1).setCurrentText("V")
            channels.channel_table.cellWidget(index, 2).setCurrentText("measured")
        channels.accept()
        yield MeasuredDataReview(channels.dataset, studio)
        studio.show_workspace("configuration")
        buttons = {button.text(): button for button in studio.findChildren(QPushButton)}
        for action in (
            studio.inspect_model,
            studio.open_guides,
            studio.shared_aircraft,
            studio.aero.show_measurements,
            buttons["+ Add"].click,
            buttons["CSV format"].click,
        ):
            yield self.opened(action)
        studio.show_workspace("sandbox")
        with patch.object(sandbox_builder, "saved", return_value=()):
            studio.sandbox._open()  # as when the page is first shown
            studio.sandbox.timer.stop()
        yield self.opened(studio.sandbox.build_own)

    def test_every_window_is_calm_and_shows_all_of_its_text(self):
        """Few words, no fingerprints, nothing that cannot be used and one green button at the most. Nothing is cut, also
        with every row open, and the window is as high as before once they are closed again."""
        seen = set()
        for window in self.windows():
            name = window.windowTitle()
            seen.add(type(window).__name__)
            with self.subTest(window=name or type(window).__name__):
                self.assertTrue(name)
                window.show()
                self.settle()
                self.assertLessEqual(words(window), WORDS)
                self.assertEqual(hashes(window), [])
                self.assertLessEqual(set(greyed(window)), WAITING)
                buttons = shown(window, QPushButton)
                green = [b.text() for b in buttons if b.property("role") == "primary"]
                self.assertLessEqual(len(green), 1, green)
                self.assertEqual(tab_traps(window), [])
                height = window.height()
                for opened in (False, True):
                    open_rows(window, opened)
                    self.settle()
                    for faults in (
                        squeezed,
                        cut_texts,
                        cut_hints,
                        cut_tables,
                        cut_cells,
                        empty_rows,
                        tab_jumps,
                    ):
                        self.assertEqual(faults(window), [], f"{faults.__name__}, open: {opened}")
                open_rows(window, False)
                self.settle()
                self.assertEqual(window.height(), height)
            window.hide()
        self.assertEqual(dialog_classes(), seen - {"QDialog"})


if __name__ == "__main__":
    unittest.main()
