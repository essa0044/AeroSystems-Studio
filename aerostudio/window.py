from pathlib import Path

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMenu,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from . import __version__, model, resources, tutor_setup
from .architecture import ArchitecturePanel
from .atomic_file import atomic_write
from .aero_lab_panel import AeroLabPanel
from .editor import Editor
from .experiments import Experiments
from .flight_panel import FlightPanel
from .feeder_panel import FeederPanel
from .home_panel import LABS, HomePanel
from .instructor_panel import InstructorPanel
from .measured_battery_panel import MeasuredBatteryPanel
from .prediction_panel import PredictionPanel
from .reconciliation_panel import ReconciliationPanel
from .survey_panel import SurveyPanel
from .science import ModelInspector
from .guides import Guides
from .help_menu import install_help_menu
from .library_panel import LibraryPanel
from .load_panel import LoadPanel
from .study_panel import StudyPanel
from .structures_panel import StructurePanel
from .uncertainty_panel import UncertaintyPanel
from .vendor_import_dialog import MENU_LABEL, open_vendor_import
from .theme import button, label, warn
from .workspaces import DEFAULT_WORKSPACE, WORKSPACES, WORKSPACES_BY_KEY


PROJECT_FILTER = "Aircraft project (*.json)"
PAGES = [(workspace.label, workspace.title, workspace.caption) for workspace in WORKSPACES]


class Studio(QMainWindow):
    project_changed = Signal(object)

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
        rail_scroll = QScrollArea()
        rail_scroll.setFixedWidth(175)
        rail_scroll.setWidgetResizable(True)
        rail_scroll.setFrameShape(QFrame.NoFrame)
        rail_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rail_scroll.setWidget(rail)
        whole.addWidget(rail_scroll)
        links = QVBoxLayout(rail)
        links.setContentsMargins(12, 16, 12, 12)
        links.setSpacing(2)
        wordmark = label("AeroSystems\nStudio", "brand")
        links.addWidget(wordmark)
        self.nav_by_key = {}
        choose = QButtonGroup(self)
        groups = {"START": []}
        for workspace in WORKSPACES:
            groups.setdefault(workspace.group, []).append(workspace)
        for group, workspaces in groups.items():
            links.addSpacing(9)
            links.addWidget(label(group, "railGroup"))
            for workspace in sorted(workspaces, key=lambda workspace: workspace.sidebar_order):
                b = button(
                    workspace.label,
                    lambda checked=False, key=workspace.key: self.show_workspace(key),
                    "nav",
                )
                b.setCheckable(True)
                choose.addButton(b)
                links.addWidget(b)
                self.nav_by_key[workspace.key] = b
        self.nav = [self.nav_by_key[workspace.key] for workspace in WORKSPACES]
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
            (MENU_LABEL, lambda: open_vendor_import(self), None),
            ("Rename project…", self.rename_project, None),
            ("Shared electric aircraft…", self.shared_aircraft, None),
            ("Save project", self.save, QKeySequence.Save),
            ("Save project as…", lambda: self.save(choose=True), QKeySequence.SaveAs),
        ]:
            act = QAction(title, self)
            act.triggered.connect(lambda checked=False, fn=slot: fn())
            if shortcut:
                act.setShortcut(shortcut)
            if shortcut == QKeySequence.Save:
                self.save_project_action = act
            menu.addAction(act)
            self.addAction(act)
        self.experiment_action = QAction("Save experiment…", self)
        self.experiment_action.setShortcut(QKeySequence.Save)
        self.experiment_action.triggered.connect(lambda: self.aero.experiment.save())
        self.addAction(self.experiment_action)
        menu.addAction(self.experiment_action)
        self.report_action = menu.addAction("Export engineering report…", self.export_report)
        self.geometry_action = menu.addAction("Import OpenVSP geometry…", self.import_geometry)
        top.addWidget(menu_button)
        self.save_button = button("Save", self.save, "primary")
        self.save_button.setToolTip(
            "Save the aircraft configuration, systems scenario and electrical load schedule"
        )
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
        self.aero.experiment.opened.connect(self.replace_experiment)
        self.structures = StructurePanel()
        self.uncertainty = UncertaintyPanel()
        self.loads = LoadPanel()
        self.home = HomePanel()
        self.feeder = FeederPanel()
        self.measured_battery = MeasuredBatteryPanel(self)
        self.predictions = PredictionPanel()
        self.reconciliation = ReconciliationPanel()
        self.instructor = InstructorPanel()
        self._workspace_by_panel = {}
        for workspace in WORKSPACES:
            panel = getattr(self, workspace.panel)
            self.pages.addWidget(panel)
            self._workspace_by_panel[panel] = workspace
        self.editor.changed.connect(self.changed)
        self.experiments.changed.connect(self.changed)
        self.loads.changed.connect(self.changed)
        self.home.launch.connect(self.start_experiment)
        self.home.tutor_requested.connect(self.set_up_tutor)
        self.flight.aircraft_changed.connect(self.refresh_title)
        self.project_changed.connect(self.update_payload)
        self.project_changed.connect(self.survey.mission.bind_shared)
        self.project_changed.connect(self.experiments.redraw)
        self.project_changed.connect(self.studies.refresh_status)
        self.project_changed.connect(self.uncertainty.refresh_status)
        self.project_changed.connect(self.loads.refresh_status)
        self.project_changed.connect(self.structures.bind)
        self.project_changed.connect(self.feeder.bind)
        self.architecture.selected.connect(self.inspect_part)
        self.experiments.open_survey.connect(lambda: self.show_workspace("survey"))
        # Resolve the current panel at capture time. Opening an experiment replaces the old panel.
        self.survey.set_design_source(lambda: self.aero.endurance.case())
        self.uncertainty.prediction_saved.connect(self.open_prediction)
        self.library.install_requested.connect(self.install_from_library)
        self.bind(self.project)
        install_help_menu(self)

    def bind(self, project, path=None):
        self.project, self.path, self.dirty = project, path, False
        self.survey.mission.bind_shared(project)
        self.editor.bind(project)
        self.architecture.bind(project)
        self.experiments.bind(project)
        self.studies.bind(project)
        self.structures.bind(project)
        self.uncertainty.bind(project)
        self.loads.bind(project)
        self.feeder.bind(project)
        self.update_payload()
        self.show_workspace(DEFAULT_WORKSPACE)

    def update_payload(self):
        parts = [(model.effective_spec(p).mass_kg, p.station_m) for p in self.project.components]
        mass = sum(m for m, _ in parts)
        moment = sum(m * s for m, s in parts)
        self.flight.set_payload(mass, moment / mass if mass else 0)

    @property
    def current_workspace(self):
        return self._workspace_by_panel[self.pages.currentWidget()]

    def show_page(self, index):
        """Select a workspace by its original stack index."""
        self.show_workspace(WORKSPACES[index].key)

    def show_workspace(self, key):
        if key == "trainer":
            key = "cessna"
        workspace = WORKSPACES_BY_KEY[key]
        panel = getattr(self, workspace.panel)
        if key == "home":
            self.home.set_flight_status(not self._can_start_sample())
        self.pages.setCurrentWidget(panel)
        self.nav_by_key[key].setChecked(True)
        self.heading.setText(workspace.title)
        self.caption.setText(workspace.caption)
        self.details_button.setVisible(workspace.inspector_mode is not None)
        self.save_button.setVisible(workspace.saveable)
        # Keep Save project explicit in the menu. In Aerodynamics the keyboard shortcut saves the experiment.
        self.save_project_action.setShortcut(
            QKeySequence() if panel is self.aero else QKeySequence.Save
        )
        self.experiment_action.setVisible(panel is self.aero)
        self.report_action.setVisible(panel is self.aero)
        self.geometry_action.setVisible(panel is self.aero)
        self.refresh_title()
        if workspace.rebind_on_show:
            panel.bind(self.project)

    def shared_aircraft(self):
        from .electric_aircraft_panel import SharedAircraftDialog

        self.editor.commit_pending()
        self.loads.commit_pending()
        self.aero.experiment._commit_inputs()
        SharedAircraftDialog(self).exec()

    def import_geometry(self):
        from .vsp_geometry_panel import import_geometry

        import_geometry(self.aero)

    def export_report(self):
        from .aero_report import render

        target, _ = QFileDialog.getSaveFileName(
            self, "Export engineering report", "engineering-report.html", "HTML report (*.html)"
        )
        if not target:
            return
        answer = QMessageBox.question(
            self,
            "Include experiment data?",
            "The report shows results and source names. Attach the complete .aero file for replay? It can contain private flight signals, including a previous personal log. Choose No to export the report alone.",
            QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel,
            QMessageBox.No,
        )
        if answer not in (QMessageBox.Yes, QMessageBox.No):
            return
        try:
            self.aero.experiment._commit_inputs()
            content = render(self.aero, include_experiment=answer == QMessageBox.Yes)
            with atomic_write(target) as output:
                output.write(content.encode("utf-8"))
        except (ValueError, OSError, ArithmeticError) as error:
            self.aero.experiment.message.setText(f"Could not export engineering report. {error}")
            return
        self.aero.experiment.message.setText(
            f"Exported {Path(target).name}. Save the experiment separately to keep edits."
        )

    def replace_experiment(self, panel):
        """Install a verified experiment at the same stack index, leaving the aircraft project alone."""
        old = self.aero
        old.stop_work()
        index = self.pages.indexOf(old)
        self._workspace_by_panel[panel] = self._workspace_by_panel.pop(old)
        self.pages.removeWidget(old)
        old.deleteLater()
        self.aero = panel
        panel.experiment.opened.connect(self.replace_experiment)
        self.pages.insertWidget(index, panel)
        self.show_workspace("aerodynamics")

    def _can_start_sample(self):
        experiment = self.aero.experiment
        return (
            experiment.path is None
            and experiment.record is None
            and experiment.check.log is None
            and not experiment.check.flight.currentData()
            and not experiment.dirty()
        )

    def _show_flight_test(self, *, sample=False):
        self.show_workspace("aerodynamics")
        experiment = self.aero.experiment
        flight = experiment.check.flight
        if sample and self._can_start_sample():
            index = flight.findData("atlantiksolar-curve")
            if index >= 0:
                flight.setCurrentIndex(index)
        record = experiment.record
        if record is None:
            action = flight if experiment.check.log is None else experiment.freeze_button
        elif record.first is None:
            action = experiment.fit_button
        elif record.predicted is None:
            action = experiment.test_button
        else:
            action = experiment.details
        action.setFocus(Qt.OtherFocusReason)

        def scroll_to_action():
            # The results above the test expand once Qt lays out the new flight.
            if not action.isVisible():
                return
            experiment.show_test()
            scroll = experiment.scroll_area
            scroll.horizontalScrollBar().setValue(0)
            point = action.mapTo(scroll.widget(), QPoint())
            scroll.ensureVisible(
                point.x() + min(action.width(), scroll.viewport().width() - 12), point.y(), 8, 50
            )
            if action is experiment.details:
                scroll.horizontalScrollBar().setValue(0)

        QTimer.singleShot(0, action, scroll_to_action)

    def _worksheet(self, topic, filename=None):
        # A worksheet stays available while the student works in the main window.
        previous = self.findChild(Guides, "worksheet")
        if previous is not None:
            previous.setObjectName("")
            previous.close()
        guide = Guides(topic, self)
        guide.setObjectName("worksheet")
        guide.setAttribute(Qt.WA_DeleteOnClose)
        guide.setWindowFlag(Qt.WindowMinimizeButtonHint)
        if filename:
            guide.display(f"docs/{filename}")
        guide.show()

    def start_experiment(self, key):
        if key == "flight-test":
            self._show_flight_test(sample=True)
        elif key == "design":
            self.show_workspace("aerodynamics")
            self.aero.experiment.scroll_area.verticalScrollBar().setValue(0)
            self.aero.mode.setFocus(Qt.OtherFocusReason)
        elif key == "plan":
            self._worksheet("Plan a flight test")
        elif key == "report":
            self.show_workspace("aerodynamics")
            self.export_report()
        elif key in LABS:
            _, route = LABS[key]
            if route == "flight":
                self._show_flight_test()
            elif route == "endurance":
                self.show_workspace("aerodynamics")
                choice = self.aero.endurance.propeller_choice
                self.aero.experiment.scroll_area.ensureWidgetVisible(choice)
                choice.setFocus(Qt.OtherFocusReason)
            else:
                self.start_experiment(route)
            self._worksheet("University labs", f"lab-{key}.md")
        elif key == "trainer":
            self.show_workspace("trainer")
            self.flight.start_comparison()
        elif key == "crosswind":
            self.show_workspace("survey")
            self.survey.start_crosswind_experiment()
        elif key == "cold":
            if self.confirm_changes():
                try:  # the example is found in a checkout, the Windows build and an installed wheel (SHELL-08)
                    project = model.load_project(
                        resources.path("examples/battery-temperature-bench.json")
                    )
                except (
                    ValueError,
                    OSError,
                ) as exc:  # NotInstalled for a copy of Studio without its examples
                    warn(self, "Open failed", str(exc))
                    return
                project.scenario.ambient_c = 0
                self.bind(project)
                self.show_workspace("loads")
        elif key == "open":
            self.open_dialog()
        elif key == "measured-battery":
            self.show_workspace(key)
            # Lab 1 and the lab guide both start by choosing a NASA run.
            runs = self.measured_battery.runs
            self.measured_battery.findChild(QScrollArea).ensureWidgetVisible(runs)
            runs.setFocus(Qt.OtherFocusReason)

    def open_prediction(self, path):
        self.show_workspace("predictions")
        self.predictions.open_record(path)

    def inspect_part(self, identifier):
        self.show_workspace(DEFAULT_WORKSPACE)
        self.editor.select(identifier)

    def install_from_library(self, kind):
        if self.editor.install_component(kind):
            self.show_workspace(DEFAULT_WORKSPACE)

    def open_guides(self):
        workspace = self.current_workspace
        dialog = Guides(workspace.guide_topic, self)
        if workspace.guide_section:
            dialog.focus_section(workspace.guide_section)
        dialog.exec()

    def set_up_tutor(self):
        """Help → Set up the tutor… and the Home page's question. The answer is kept in Studio's settings."""
        tutor_setup.run_setup(self)
        self.home.show_tutor_question()

    def inspect_model(self):
        mode = self.current_workspace.inspector_mode or "bus"
        ModelInspector(self.project, mode=mode, parent=self).exec()

    def changed(self):
        self.dirty = True
        self.project_changed.emit(self.project)
        self.refresh_title()

    def refresh_title(self):
        self.setWindowTitle(
            f"{'*' if self.dirty else ''}{self.project.name} — AeroSystems Studio {__version__}"
        )
        self.project_label.setTextFormat(Qt.PlainText)
        identity = self.current_workspace.identity or f"Aircraft project   /   {self.project.name}"
        if self.current_workspace.panel == "flight":
            identity = f"Flight model   /   JSBSim · {self.flight.aircraft_name}"
        self.project_label.setText(identity)
        status = "Modified" if self.dirty else "Saved" if self.path else "New project"
        self.statusBar().showMessage(f"  {status}    ·    {self.path or 'Local workspace'}")

    def confirm_changes(self):
        self.editor.commit_pending()
        self.loads.commit_pending()
        if not self.dirty:
            return True
        box = QMessageBox
        decision = box.question(
            self,
            "Unsaved project",
            "Save changes to this project?",
            box.Save | box.Discard | box.Cancel,
            box.Save,
        )
        return decision == box.Discard or (decision == box.Save and self.save())

    def ask_name(self, title, initial):
        value, ok = QInputDialog.getText(self, title, "Project name", text=initial)
        if not ok:
            return None
        value = value.strip()
        try:  # the project file's rule and message, so a non-breaking space is allowed (review finding SC-07)
            model.check_name(value, "Project name")
        except ValueError as err:
            QMessageBox.warning(self, title, str(err))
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
        """Ask about unsaved changes before reading the chosen file.

        A project saved over that file at the prompt then opens as saved, and Cancel reads nothing. If the file
        then cannot be opened, the current project stays open, unsaved changes included.
        """
        if not self.confirm_changes():
            return
        try:
            project = model.load_project(path)
        except (ValueError, OSError) as exc:
            warn(self, "Open failed", str(exc))
            return
        self.bind(project, Path(path))

    def save(self, checked=False, *, choose=False):
        self.editor.commit_pending()
        self.loads.commit_pending()
        target = self.path
        if choose or target is None:
            filename, _ = QFileDialog.getSaveFileName(
                self, "Save aircraft project", str(target or "aircraft.json"), PROJECT_FILTER
            )
            if not filename:
                return False
            target = Path(filename)
        try:
            model.save_project(self.project, target)
        except (ValueError, OSError) as exc:
            warn(self, "Save failed", str(exc))
            return False
        self.path, self.dirty = target, False
        self.refresh_title()
        return True

    def closeEvent(self, event):
        # Report text lives only in reconciliation bundles, so the Reconciliation workspace asks about it as well
        if (
            self.confirm_changes()
            and self.reconciliation.confirm_report()
            and self.aero.experiment.confirm_changes()
            and self.instructor.confirm_assignment()
        ):
            self.reconciliation.stop_work()  # its re-runs and bundle checks must not outlive the window
            self.instructor.stop_work()  # nor may grading
            self.aero.stop_work()
            event.accept()
        else:
            event.ignore()
