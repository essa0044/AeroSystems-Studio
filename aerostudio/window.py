from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QHBoxLayout, QInputDialog,
                               QMainWindow, QMenu, QMessageBox, QStackedWidget,
                               QVBoxLayout, QWidget)

from . import __version__, model
from .architecture import ArchitecturePanel
from .aero_lab_panel import AeroLabPanel
from .editor import Editor
from .experiments import Experiments
from .flight_panel import FlightPanel
from .survey_panel import SurveyPanel
from .science import ModelInspector
from .guides import Guides
from .library_panel import LibraryPanel
from .study_panel import StudyPanel
from .structures_panel import StructurePanel
from .theme import button, label


PROJECT_FILTER = "Aircraft project (*.json)"
PAGES = [
    ("Configuration", "Aircraft configuration", "Equipment placement and mass properties"),
    ("Architecture", "System architecture", "Electrical connections and resource accounting"),
    ("Systems lab", "Systems experiment", "Electrical and thermal response to a fault or a change in equipment"),
    ("Cessna flight", "Cessna 172P flight", "Replay a flight computed with the JSBSim reference aircraft"),
    ("Survey flight", "Survey flight", "Compare flight paths across steering methods, formations and wind"),
    ("Equipment library", "Equipment library", "Find installation data, operating conditions and source references"),
    ("Trade studies", "Systems trade studies", "Compare time histories, threshold intervals and bench measurements"),
    ("Aerodynamics", "Airfoil laboratory", "Explore atmospheric conditions and measured E387 wind-tunnel polars"),
    ("Structures", "Structures laboratory", "Explore bending and deflection of a loaded bench cantilever"),
]


class Studio(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setMinimumSize(900, 600)
        self.resize(1330, 823)
        self.project = model.default_project()
        self.path = None
        self.dirty = False
        shell = QWidget()
        self.setCentralWidget(shell)
        whole = QHBoxLayout(shell)
        whole.setContentsMargins(0, 0, 0, 0)
        whole.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(175)
        whole.addWidget(rail)
        links = QVBoxLayout(rail)
        links.setContentsMargins(12, 16, 12, 12)
        links.setSpacing(2)
        wordmark = label("AeroSystems\nStudio", "brand")
        links.addWidget(wordmark)
        self.nav = [None] * len(PAGES)
        choose = QButtonGroup(self)
        for group, indexes in (("AIRCRAFT", (0, 5, 1)), ("SIMULATION", (2, 3, 4)),
                               ("ENGINEERING", (6, 7, 8))):
            links.addSpacing(9)
            links.addWidget(label(group, "railGroup"))
            for i in indexes:
                b = button(PAGES[i][0], lambda checked=False, idx=i: self.show_page(idx), "nav")
                b.setCheckable(True)
                choose.addButton(b)
                links.addWidget(b)
                self.nav[i] = b
        links.addStretch()
        links.addWidget(button("Guides && data", self.open_guides, "nav"))
        links.addWidget(label(f"Desktop    /    v{__version__}", "railText"))
        right = QWidget()
        whole.addWidget(right, 1)
        layout = QVBoxLayout(right)
        layout.setContentsMargins(18, 16, 18, 12)
        layout.setSpacing(12)
        top = QHBoxLayout()
        layout.addLayout(top)
        section = QVBoxLayout()
        section.setSpacing(2)
        top.addLayout(section, 1)
        self.project_label = label("", "eyebrow")
        self.heading = label("", "title")
        self.caption = label("", "muted")
        for w in (self.project_label, self.heading, self.caption):
            section.addWidget(w)
        self.details_button = button("Explore model", self.inspect_model)
        top.addWidget(self.details_button)
        menu_button = button("Project", lambda: None)
        menu = QMenu(menu_button)
        menu_button.setMenu(menu)
        for title, slot, shortcut in [
            ("New project…", self.new_project, QKeySequence.New),
            ("Open project…", self.open_dialog, QKeySequence.Open),
            ("Rename project…", self.rename_project, None),
            ("Save project", self.save, QKeySequence.Save),
            ("Save project as…", lambda: self.save(choose=True), QKeySequence.SaveAs),
        ]:
            act = QAction(title, self)
            act.triggered.connect(lambda checked=False, fn=slot: fn())
            if shortcut:
                act.setShortcut(shortcut)
            menu.addAction(act)
            self.addAction(act)
        top.addWidget(menu_button)
        self.save_button = button("Save", self.save, "primary")
        self.save_button.setToolTip("Save the aircraft configuration and systems scenario")
        top.addWidget(self.save_button)
        self.pages = QStackedWidget()
        layout.addWidget(self.pages, 1)
        self.editor = Editor()
        self.architecture = ArchitecturePanel()
        self.experiments = Experiments()
        self.flight = FlightPanel()
        self.survey = SurveyPanel()
        self.library = LibraryPanel()
        self.studies = StudyPanel()
        self.aero = AeroLabPanel()
        self.structures = StructurePanel()
        for w in (self.editor, self.architecture, self.experiments, self.flight, self.survey,
                  self.library, self.studies, self.aero, self.structures):
            self.pages.addWidget(w)
        self.editor.changed.connect(self.changed)
        self.experiments.changed.connect(self.changed)
        self.architecture.selected.connect(self.inspect_part)
        self.experiments.open_survey.connect(lambda: self.show_page(4))
        self.library.install_requested.connect(self.install_from_library)
        self.bind(self.project)

    def bind(self, project, path=None):
        self.project, self.path, self.dirty = project, path, False
        self.editor.bind(project)
        self.architecture.bind(project)
        self.experiments.bind(project)
        self.studies.bind(project)
        self.structures.bind(project)
        self.update_payload()
        self.show_page(0)
        self.refresh_title()

    def update_payload(self):
        parts = [(model.effective_spec(p).mass_kg, p.station_m) for p in self.project.components]
        mass = sum(m for m, _ in parts)
        moment = sum(m*s for m, s in parts)
        self.flight.set_payload(mass, moment/mass if mass else 0)

    def show_page(self, index):
        self.pages.setCurrentIndex(index)
        self.nav[index].setChecked(True)
        self.heading.setText(PAGES[index][1])
        self.caption.setText(PAGES[index][2])
        self.details_button.setVisible(index in (0, 1))
        self.save_button.setVisible(index < 3)
        self.refresh_title()
        if index == 1:
            self.architecture.bind(self.project)

    def inspect_part(self, identifier):
        self.show_page(0)
        self.editor.select(identifier)

    def install_from_library(self, kind):
        if self.editor.install_component(kind):
            self.show_page(0)

    def open_guides(self):
        topics = {5: "Equipment data", 6: "Start a study", 7: "Airfoil measurements", 8: "Structural materials"}
        Guides(topics.get(self.pages.currentIndex(), "Model evidence"), self).exec()

    def inspect_model(self):
        mode = "balance" if self.pages.currentIndex() == 0 else "bus"
        ModelInspector(self.project, mode=mode, parent=self).exec()

    def changed(self):
        self.dirty = True
        self.update_payload()
        self.experiments.redraw()
        self.studies.refresh_status()
        self.structures.bind(self.project)
        self.refresh_title()

    def refresh_title(self):
        self.setWindowTitle(f"{'*' if self.dirty else ''}{self.project.name} — AeroSystems Studio {__version__}")
        self.project_label.setTextFormat(Qt.PlainText)
        index = self.pages.currentIndex()
        if index == 7:
            identity = "Wind-tunnel data   /   UIUC E387"
        elif index == 8:
            identity = "Mechanics   /   Laboratory fixture"
        elif index == 4:
            identity = "Flight model   /   Generic fixed-wing survey aircraft"
        elif index == 3:
            identity = "Flight model   /   JSBSim c172p"
        else:
            identity = f"Aircraft project   /   {self.project.name}"
        self.project_label.setText(identity)
        status = "Modified" if self.dirty else "Saved" if self.path else "New project"
        self.statusBar().showMessage(f"  {status}    ·    {self.path or 'Local workspace'}")

    def confirm_changes(self):
        self.editor.commit_pending()
        if not self.dirty:
            return True
        box = QMessageBox
        decision = box.question(self, "Unsaved project", "Save changes to this project?",
                                box.Save | box.Discard | box.Cancel, box.Save)
        return decision == box.Discard or (decision == box.Save and self.save())

    def ask_name(self, title, initial):
        value, ok = QInputDialog.getText(self, title, "Project name", text=initial)
        if not ok:
            return None
        value = value.strip()
        if not value or len(value) > 160 or not value.isprintable():
            QMessageBox.warning(self, title, "Enter a project name of 1–160 printable characters.")
            return None
        return value

    def new_project(self):
        name = self.ask_name("New project", "Survey aircraft")
        if name and self.confirm_changes():
            project = model.default_project()
            project.name = name
            self.bind(project)
            self.changed()

    def rename_project(self):
        name = self.ask_name("Rename project", self.project.name)
        if name and name != self.project.name:
            self.project.name = name
            self.changed()

    def open_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open aircraft project", "", PROJECT_FILTER)
        if path:
            self.open_project(Path(path))

    def open_project(self, path):
        try:
            project = model.load_project(path)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Open failed", str(exc))
            return
        if self.confirm_changes():
            self.bind(project, Path(path))

    def save(self, checked=False, *, choose=False):
        self.editor.commit_pending()
        target = self.path
        if choose or target is None:
            filename, _ = QFileDialog.getSaveFileName(self, "Save aircraft project",
                                                      str(target or "aircraft.json"), PROJECT_FILTER)
            if not filename:
                return False
            target = Path(filename)
        try:
            model.save_project(self.project, target)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Save failed", str(exc))
            return False
        self.path, self.dirty = target, False
        self.refresh_title()
        return True

    def closeEvent(self, event):
        if self.confirm_changes():
            event.accept()
        else:
            event.ignore()
