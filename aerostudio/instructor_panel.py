"""Instructor workspace (roadmap 8.3): set up an assignment, give each student on a roster their own values, and grade
a folder of submissions, without editing JSON or using a command line.

grader.py, the Qt-free core that `python -m aerostudio.grader` runs, checks and writes everything. The form is saved
through grader.save_assignment(), which refuses what load_assignment() would refuse, with the same message, and the
form shows that message while it is filled in. Assign to folder… writes with grader.assign(); grading runs
grader.grade() in a worker; Export report… writes the report and summary with grader.write_report() and
write_summary(). Assigning and grading read the saved assignment and the roster from disk, as the command line does,
so for the same files the workspace and the command line write the same bytes. The instructor's guide is
docs/grader.md.
"""

import csv
import logging
import re
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSignalBlocker, Qt, QThreadPool, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import crashes, grader, model
from .number_box import TYPED, number_question, reading
from .page import (
    Airy,
    Disclosure,
    Fields,
    Notice,
    Prose,
    Steps,
    TitleRow,
    fill_page,
    in_a_row,
    primary,
    rows,
    tab_order,
)
from .theme import button, card, label, plain_tooltip, warn
from .uncertainty_panel import _table

ASSIGNMENT_FILTER = "Assignment (*.json)"
PROJECT_FILTER = "Aircraft project (*.json)"
ROSTER_FILTER = "Roster (*.csv)"
REPORT_FILTER = "Grading report (*.csv)"
STOP_SECONDS = (
    1  # what closing Studio waits for the file being graded before the pool join takes over
)
NO_AIRCRAFT = "Choose the base aircraft."
GRADING = "Grading is under way."  # why a control waits
NUMBER_WIDTH = 92
UNIT_WIDTH = 44
_WHOLE = re.compile(r"[+-]?[0-9]+")


def _number(text, locale):
    """(value, question) for a typed number, whose marks are read as a NumberBox reads them. The value is as the
    assignment file holds it: a whole number as an integer, any other number as a float. Anything else stays text,
    which the grader refuses, naming the field. The question is "" unless the marks have no single meaning."""
    typed, decimal = text.strip(), locale.decimalPoint()
    plain = reading(typed, decimal, locale.groupSeparator()) if TYPED.fullmatch(typed) else typed
    if plain is None:
        return typed, number_question(typed, decimal)
    plain = plain.replace(decimal, ".")
    try:
        return int(plain) if _WHOLE.fullmatch(plain) else float(plain), ""
    except ValueError:  # also a whole number with more digits than Python converts
        return typed, ""


def _shown(value, locale) -> str:
    """A value of an assignment file as the form shows it, so that _number() gives the same value back."""
    if value is None:
        return ""
    if isinstance(value, float):
        return repr(value).replace(".", locale.decimalPoint())
    return value if isinstance(value, str) else repr(value)


def _choice_text(name, unit):
    return f"{name} ({unit})" if unit else name


def _fill_combo(combo, choices, current):
    """Offer `choices` (name → unit) and keep `current` chosen, adding it when the choices lack it."""
    with QSignalBlocker(combo):
        combo.clear()
        for name, unit in choices.items():
            combo.addItem(_choice_text(name, unit), name)
        if current and combo.findData(current) < 0:
            combo.addItem(_choice_text(current, grader.parameter_unit(current)), current)
        combo.setCurrentIndex(combo.findData(current) if current else -1)


def _refill(view, headers, rows):
    """Show new columns and rows in a read-only table."""
    table = view.model()
    table.beginResetModel()
    table.headers, table.rows = list(headers), [list(row) for row in rows]
    table.endResetModel()


class _TenDigits(Airy):
    """Shows ten digits of a number, enough to tell two results apart. Its tooltip and the report have them all."""

    def displayText(self, value, locale):
        if "." in value and len(value) > 11:
            try:
                return f"{float(value):.10g}"
            except ValueError:  # the name of a file
                pass
        return value


def _listed(words):
    words = list(words)
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _plural(count, word, words=""):
    return f"{count} {word if count == 1 else words or word + 's'}"


def _with_article(words):
    return f"{'an' if words[:1].lower() in tuple('aeiou') else 'a'} {words}"


class _Row(QWidget):
    """A line of the form: a choice, one or more typed numbers and a unit, with a button that removes the line."""

    def __init__(self, panel, fields, remove):
        super().__init__()
        line = QHBoxLayout(self)
        line.setContentsMargins(0, 0, 0, 0)
        self.choice = QComboBox()
        self.choice.setMinimumContentsLength(12)
        self.choice.setSizeAdjustPolicy(
            QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        line.addWidget(self.choice, 1)
        self.numbers = []
        for _ in fields:
            field = QLineEdit()
            field.setFixedWidth(NUMBER_WIDTH)
            field.textChanged.connect(panel._changed)
            line.addWidget(field)
            self.numbers.append(field)
        self.unit = label("", "muted")
        self.unit.setFixedWidth(UNIT_WIDTH)
        line.addWidget(self.unit)
        self.remove_button = button("Remove", lambda: remove(self))
        line.addWidget(self.remove_button)
        self.fields = fields
        self.choice.currentIndexChanged.connect(panel._changed)

    def name(self, kind, number):
        self.choice.setAccessibleName(
            f"{kind} {number} {'path' if kind == 'Parameter' else 'quantity'}"
        )
        for field, text in zip(self.numbers, self.fields):
            field.setAccessibleName(f"{kind} {number} {text}")
        self.remove_button.setAccessibleName(f"Remove {kind.lower()} {number}")

    @property
    def chosen(self) -> str:
        return self.choice.currentData() or ""


class _ParameterRow(_Row):
    """A parameter: its path, the low and high ends and step of its grid, and its unit."""

    def __init__(self, panel):
        super().__init__(panel, ("low", "high", "step"), panel.remove_parameter)
        self.path = self.choice
        self.low, self.high, self.step = self.numbers


class _ToleranceRow(_Row):
    """A tolerance: the quantity, its absolute tolerance and its unit."""

    def __init__(self, panel):
        super().__init__(panel, ("absolute",), panel.remove_tolerance)
        self.quantity = self.choice
        (self.absolute,) = self.numbers


# The grading worker


class _Stopped(Exception):
    """Raised between two files to stop grading."""


class _Signals(QObject):
    progress = Signal(int, int, int, str)
    done = Signal(int, object, str)


class _Job(QRunnable):
    """Grade a folder off the interface's thread with grader.grade(), and summarise it. `stop` ends grading before the
    next file; `cancelled`, as Studio closes, also stops it from sending anything; `ended` tells that it has finished."""

    def __init__(self, serial, assignment, students, folder):
        super().__init__()
        self.serial, self.assignment, self.students, self.folder = (
            serial,
            assignment,
            students,
            folder,
        )
        self.stop, self.cancelled, self.ended = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        self.signals = _Signals()

    def _progress(self, graded, total, name):
        if self.stop.is_set():
            raise _Stopped
        if not self.cancelled.is_set():
            self.signals.progress.emit(self.serial, graded, total, name)

    def run(self):
        result, error = None, ""
        try:
            rows = grader.grade(self.assignment, self.students, self.folder, self._progress)
            result = rows, grader.summarise(rows, self.students)
        except _Stopped:
            pass  # no result and no error: stopped
        except (OSError, ValueError, ArithmeticError) as err:
            error = str(err) or type(err).__name__
        except Exception:
            logging.getLogger(__name__).exception("Grading worker failed")
            error = crashes.unexpected_error_message()
        try:
            if not self.cancelled.is_set():  # once Studio closes, nobody waits for it
                self.signals.done.emit(self.serial, result, error)
        finally:
            self.ended.set()


class InstructorPanel(QWidget):
    def __init__(self):
        super().__init__()
        self.aircraft_path = None  # the base aircraft's file
        self._paths = {}  # parameter path → unit, for the base aircraft
        self._spec_path = None  # the assignment's file, once saved or opened
        self._reference = (
            None  # how the opened file names its aircraft, kept while it names the same file
        )
        self._opened_seed = (
            None  # an opened file's whole-number seed, kept while the seed is unchanged
        )
        self._order = []  # the opened file's deliverables, in its order
        self._assignment = None  # the form's content as the grader reads it, or None
        self._problem = NO_AIRCRAFT
        self._roster_path = None
        self.students = ()
        self._assigned = (
            None  # (folder, header, rows) of the last Assign to folder…, until something changes
        )
        self.parameter_rows, self.tolerance_rows = [], []
        self.job, self._serial, self._graded = None, 0, None
        self._source = (
            None  # (assignment file, roster, assignment, folder) of the grading under way
        )
        self._filling = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.steps = Steps()
        outer.addWidget(self.steps)
        page = self.steps.add_step("Assignment", "What students work on and what they hand in.")
        page.addWidget(self._assignment_card())
        page.addStretch(1)
        self.students_card, self.grading_card = self._students_card(), self._grading_card()
        for title, tip, frame in (
            (
                "Students",
                "Who takes part, and the aircraft each of them gets.",
                self.students_card,
            ),
            ("Grading", "Check what the students handed in.", self.grading_card),
        ):
            page = self.steps.add_step(title, tip)
            page.addWidget(frame, 1)
            page.addStretch()
        self.summary_table.selectionModel().currentChanged.connect(self._show_checks)
        self.title_field.textChanged.connect(self._changed)
        self.seed_field.textChanged.connect(self._changed)
        self._saved_data = self.form_data()
        self._changed()
        self._show_results()

    def _assignment_card(self):
        """The form. What every assignment needs comes first; parameters and tolerances are in closed rows."""
        frame, col = card()
        self.new_button = button("New assignment", self.new_assignment)
        self.open_button = button("Open assignment…", self.open_dialog)
        self.save_as_button = button("Save as…", lambda: self.save_assignment(choose=True))
        col.addWidget(
            TitleRow("Assignment", self.new_button, self.open_button, self.save_as_button)
        )
        self.file_note = Prose()
        col.addWidget(self.file_note)
        names = Fields(least=260, most=2)
        self.title_field = QLineEdit()
        self.title_field.setAccessibleName("Assignment title")
        self.title_field.setMaxLength(160)
        self.title_field.setPlaceholderText("1–160 characters")
        self.seed_field = QLineEdit()
        self.seed_field.setAccessibleName("Seed")
        self.seed_field.setMaxLength(200)
        self.seed_field.setPlaceholderText("Any text, kept private")
        self.seed_field.setToolTip(
            "Studio draws each student's values from this text and their student_id. Keep it private if students "
            "should not work out each other's values."
        )
        names.add("Title", self.title_field)
        names.add("Seed", self.seed_field)
        col.addWidget(names)
        col.addWidget(label("Base aircraft", "muted"))
        self.aircraft_note = Prose()
        self.aircraft_button = button("Choose aircraft…", self.choose_aircraft)
        self.aircraft_button.setAccessibleName("Choose base aircraft")
        line = QHBoxLayout()
        line.addWidget(self.aircraft_button)
        line.addWidget(self.aircraft_note, 1)
        line.addStretch()
        col.addLayout(line)

        col.addWidget(label("Deliverables: what each student hands in", "muted"))
        boxes = QGridLayout()
        boxes.setHorizontalSpacing(24)
        boxes.setColumnStretch(2, 1)
        self.deliverable_boxes = {}
        for index, (kind, (name, suffix)) in enumerate(grader.DELIVERABLES.items()):
            box = QCheckBox(f"{name.capitalize()} ({suffix})")
            box.setAccessibleName(f"Deliverable: {name}")
            box.toggled.connect(self._changed)
            boxes.addWidget(box, *divmod(index, 2))
            self.deliverable_boxes[kind] = box
        col.addLayout(boxes)
        self.experiment_note = Prose(
            "Ask for student_id.aero with a frozen prediction, a calibration flight and a different test flight. "
            "Studio recomputes support and scores. The experiment uses its own inputs and replay tolerance. "
            "Assigned parameters and tolerances apply only to other deliverables."
        )
        col.addWidget(self.experiment_note)

        self.parameter_box, self.tolerance_box = QVBoxLayout(), QVBoxLayout()
        self.add_parameter_button = button("Add parameter", lambda: self.add_parameter())
        self.add_tolerance_button = button("Add tolerance", lambda: self.add_tolerance())
        self.parameters_row = Disclosure(
            "Parameters",
            "Each student's value is drawn from low, low + step, … up to high, from the seed and their student_id. "
            "Low and high must be values the aircraft accepts. An assignment that asks only for Aerodynamics "
            "experiments needs no parameters.",
            self._headings("Path", ("Low", "High", "Step")),
            self.parameter_box,
            in_a_row(self.add_parameter_button),
        )
        self.tolerances_row = Disclosure(
            "Tolerances",
            "A quantity without a tolerance must match to floating-point rounding: a relative 10⁻⁹, or an absolute "
            "10⁻¹² near zero. Measured, predicted and residual columns use the tolerance of their channel, such as "
            "temp_c.",
            self._headings("Quantity", ("Absolute",)),
            self.tolerance_box,
            in_a_row(self.add_tolerance_button),
        )
        col.addLayout(rows(self.parameters_row, self.tolerances_row))
        self.assignment_note = Notice()
        col.addWidget(self.assignment_note)
        self.save_button = button("Save assignment", lambda: self.save_assignment(), "primary")
        col.addLayout(in_a_row(self.save_button))
        return frame

    def _students_card(self):
        frame, col = card()
        self.roster_button = button("Import roster…", self.import_roster_dialog, "primary")
        self.assign_button = button("Assign to folder…", self.assign_dialog)
        col.addWidget(TitleRow("Students", self.roster_button, self.assign_button))
        self.roster_note = Prose()
        col.addWidget(self.roster_note)
        self.assign_problem = Notice()  # what is missing before Assign to folder…
        col.addWidget(self.assign_problem)
        self.students_table = _table("Students", ["student_id"], ())
        col.addWidget(self.students_table, 1)
        col.addStretch()
        return frame

    def _grading_card(self):
        """One row for each student, and under it the checks of the chosen one. Both wait for a grading."""
        frame, col = card()
        self.grade_button = button("Grade submissions…", self.grade_dialog, "primary")
        self.stop_button = button("Stop grading", self.stop_grading)
        self.export_button = button("Export report…", self.export_dialog)
        col.addWidget(TitleRow("Grading", self.grade_button, self.stop_button, self.export_button))
        self.summary_note = label()
        self.summary_note.setWordWrap(True)
        col.addWidget(self.summary_note)
        self.progress_note = Prose(
            "Grade a folder of submissions. A file belongs to the student whose student_id starts its name."
        )
        col.addWidget(self.progress_note)
        self.grade_problem = Notice()  # what is missing before Grade submissions…
        col.addWidget(self.grade_problem)
        self.summary_table = _table("Grading summary", list(grader.SUMMARY_COLUMNS), ())
        col.addWidget(self.summary_table, 1)
        self.checks_caption = label("Checks", "eyebrow")
        self.checks_caption.setTextFormat(Qt.TextFormat.PlainText)
        col.addWidget(self.checks_caption)
        self.checks_table = _table("Checks", list(grader.COLUMNS[1:]), (1, 3), wrap=True)
        for column in ("expected", "found"):
            self.checks_table.setItemDelegateForColumn(
                grader.COLUMNS[1:].index(column), _TenDigits(self.checks_table)
            )
        self.checks_table.setMinimumHeight(240)
        col.addWidget(self.checks_table, 2)
        self.legend_row = Disclosure(
            "What the checks compare",
            "Expected comes from the assignment or the re-run, found from the submission.",
            "pass: within the tolerance. mismatch: outside it, or a check that finds a difference.",
            "missing: no file for a deliverable, or a stage that an experiment lacks. error: a file that could not "
            "be checked, or a check that could not be made, with the reason.",
        )
        col.addWidget(self.legend_row)
        col.addStretch()
        self.results = (
            self.summary_note,
            self.summary_table,
            self.checks_caption,
            self.checks_table,
            self.legend_row,
        )
        return frame

    @staticmethod
    def _headings(first, numbers):
        line = QHBoxLayout()
        line.addWidget(label(first, "muted"), 1)
        for text in numbers:
            heading = label(text, "muted")
            heading.setFixedWidth(NUMBER_WIDTH)
            line.addWidget(heading)
        unit = label("Unit", "muted")
        unit.setFixedWidth(UNIT_WIDTH)
        line.addWidget(unit)
        line.addSpacing(QPushButton("Remove").sizeHint().width())
        return line

    # The form

    @property
    def unsaved(self) -> bool:
        """Whether the form holds anything that its file does not: a new form counts once something is typed."""
        return self.form_data() != self._saved_data

    def _seed(self):
        text = self.seed_field.text()
        opened = self._opened_seed
        return opened if type(opened) is int and text == str(opened) else text

    def _deliverables(self):
        ticked = [kind for kind, box in self.deliverable_boxes.items() if box.isChecked()]
        return [kind for kind in self._order if kind in ticked] + [
            kind for kind in ticked if kind not in self._order
        ]

    def _aircraft_reference(self, spec):
        if self.aircraft_path is None:
            return ""
        if self._reference is not None and spec == self._spec_path:
            return self._reference
        try:
            return grader.aircraft_reference(self.aircraft_path, spec)
        except ValueError:
            return str(
                self.aircraft_path
            )  # refused by the grader as not relative; _parsed() says why

    def form_data(self, spec=None) -> dict:
        """The assignment that the form holds, as save_assignment() would write it at `spec`: by default its own
        file, or a file beside the aircraft."""
        if spec is None:
            spec = self._spec_path or self._default_spec()
        parameters = [
            {
                "path": row.chosen,
                "low": _number(row.low.text(), self.locale())[0],
                "high": _number(row.high.text(), self.locale())[0],
                "step": _number(row.step.text(), self.locale())[0],
                "unit": grader.parameter_unit(row.chosen),
            }
            for row in self.parameter_rows
        ]
        units = {entry["path"]: entry["unit"] for entry in parameters}
        tolerances = {
            row.chosen: {
                "absolute": _number(row.absolute.text(), self.locale())[0],
                "unit": units.get(row.chosen) or grader.QUANTITY_UNITS.get(row.chosen, ""),
            }
            for row in self.tolerance_rows
        }
        return {
            "format": grader.FORMAT,
            "title": self.title_field.text(),
            "aircraft": self._aircraft_reference(Path(spec)),
            "seed": self._seed(),
            "parameters": parameters,
            "deliverables": self._deliverables(),
            "tolerances": tolerances,
        }

    def _default_spec(self) -> Path:
        folder = self.aircraft_path.parent if self.aircraft_path else Path.cwd()
        return folder / "assignment.json"

    def _parsed(self, spec=None):
        """The form's assignment as the grader reads it from `spec`, or ValueError with the grader's reason."""
        if self.aircraft_path is None:
            raise ValueError(NO_AIRCRAFT)
        spec = Path(spec or self._spec_path or self._default_spec())
        if self._reference is None or spec != self._spec_path:
            grader.aircraft_reference(self.aircraft_path, spec)  # another drive: says so
        for row in (*self.parameter_rows, *self.tolerance_rows):
            for field in row.numbers:
                if question := _number(field.text(), self.locale())[1]:
                    raise ValueError(f"{field.accessibleName()}: {question}")
        named = [row.chosen for row in self.tolerance_rows]
        if repeated := next((name for name in named if named.count(name) > 1), None):
            raise ValueError(f"Two tolerances name {repeated}. Remove one of them.")
        return grader.parse_assignment(self.form_data(spec), spec)

    def _changed(self, *_):
        if self._filling:
            return
        for row in self.parameter_rows:
            row.unit.setText(grader.parameter_unit(row.chosen))
        self.experiment_note.setVisible(self.deliverable_boxes["aero"].isChecked())
        self._offer_quantities()
        for row in self.tolerance_rows:
            units = {other.chosen: other.unit.text() for other in self.parameter_rows}
            row.unit.setText(units.get(row.chosen) or grader.QUANTITY_UNITS.get(row.chosen, ""))
        try:
            assignment, problem = self._parsed(), None
        except (OSError, ValueError) as err:
            assignment, problem = None, str(err)
        if (assignment and assignment.parameters, assignment and assignment.seed) != (
            self._assignment and self._assignment.parameters,
            self._assignment and self._assignment.seed,
        ):
            self._assigned = (
                None  # the values shown after Assign to folder… are no longer the form's
            )
        self._assignment, self._problem = assignment, problem
        count = len(self.parameter_rows)
        self.parameters_row.set_hint(
            f"{_plural(count, 'value')} drawn for each student"
            if count
            else "none: every student gets the same aircraft"
        )
        count = len(self.tolerance_rows)
        self.tolerances_row.set_hint(
            f"for {_plural(count, 'quantity', 'quantities')}"
            if count
            else "none: results must match to rounding"
        )
        if problem:
            self.assignment_note.setText(f"Studio cannot save this assignment yet. {problem}")
        else:
            count = len(assignment.parameters)
            values = f"{_plural(count, 'parameter')} for each student" if count else "no parameters"
            handed = _listed(
                _with_article(grader.DELIVERABLES[kind][0]) for kind in assignment.deliverables
            )
            done = self._spec_path is not None and not self.unsaved
            self.assignment_note.setText(
                f"Ready: {values}, and {handed} to hand in. "
                f"{'It is saved.' if done else 'Save it, then'} "
                f"{'Go' if done else 'go'} on to Students."
            )
        self._refresh()

    def _quantities(self) -> dict:
        """What a tolerance can name, with its unit: the form's parameter paths, then the reported quantities."""
        choices = {
            row.chosen: grader.parameter_unit(row.chosen)
            for row in self.parameter_rows
            if row.chosen
        }
        choices.update(sorted(grader.QUANTITY_UNITS.items()))
        return choices

    def _offer_quantities(self):
        """Offer each tolerance row the reported quantities and the form's parameter paths."""
        choices = self._quantities()
        for row in self.tolerance_rows:
            if [row.quantity.itemData(i) for i in range(row.quantity.count())] != list(choices):
                _fill_combo(row.quantity, choices, row.chosen)

    def _renumber(self):
        if self._filling:  # once, when every line is there
            return
        for number, row in enumerate(self.parameter_rows, 1):
            row.name("Parameter", number)
        for number, row in enumerate(self.tolerance_rows, 1):
            row.name("Tolerance", number)
        tab_order(
            self.parameters_row.toggle,
            *self.parameter_rows,
            self.add_parameter_button,
            self.tolerances_row.toggle,
            *self.tolerance_rows,
            self.add_tolerance_button,
            self.save_button,
        )

    def add_parameter(self, path=None, low="", high="", step="") -> _ParameterRow:
        """Add a parameter line, by default the first path that no other line gives."""
        row = _ParameterRow(self)
        taken = {other.chosen for other in self.parameter_rows}
        if path is None:
            path = next((name for name in self._paths if name not in taken), "")
        _fill_combo(row.path, self._paths, path)
        for field, text in zip(row.numbers, (low, high, step)):
            field.setText(text)
        self.parameter_rows.append(row)
        self.parameter_box.addWidget(row)
        self._renumber()
        self._changed()
        return row

    def remove_parameter(self, row):
        self.parameter_rows.remove(row)
        row.deleteLater()
        row.setParent(None)
        self._renumber()
        self._changed()

    def add_tolerance(self, quantity=None, absolute="") -> _ToleranceRow:
        """Add a tolerance line, by default for the first quantity that no other line names."""
        row = _ToleranceRow(self)
        choices = self._quantities()
        taken = {other.chosen for other in self.tolerance_rows}
        if quantity is None:
            quantity = next((name for name in choices if name not in taken), "")
        _fill_combo(row.quantity, choices, quantity)
        row.absolute.setText(absolute)
        self.tolerance_rows.append(row)
        self.tolerance_box.addWidget(row)
        self._renumber()
        self._changed()
        return row

    def remove_tolerance(self, row):
        self.tolerance_rows.remove(row)
        row.deleteLater()
        row.setParent(None)
        self._renumber()
        self._changed()

    def choose_aircraft(self):
        start = str(self.aircraft_path.parent) if self.aircraft_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose base aircraft", start, PROJECT_FILTER)
        if path:
            self.set_aircraft(path)

    def set_aircraft(self, path) -> bool:
        """Use an aircraft project as the base aircraft, and offer its parameter paths."""
        path = Path(path)
        try:
            project = model.load_project(path)
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Aircraft not used", f"{path.name} could not be loaded. {reason}")
            return False
        self._use_aircraft(path, project)
        self._reference = None
        self._changed()
        return True

    def _use_aircraft(self, path, project):
        self.aircraft_path = path
        self._paths = (
            grader.parameter_paths(project)
            if project
            else {f"scenario.{field}": unit for field, unit in grader.SCENARIO_UNITS.items()}
        )
        name = project.name if project else "cannot be loaded"
        self.aircraft_note.setText(f"{path.name} ({name})")
        self.aircraft_note.setToolTip(plain_tooltip(str(path)))
        for row in self.parameter_rows:
            _fill_combo(row.path, self._paths, row.chosen)

    def _clear_form(self):
        self._filling = True
        try:
            for row in (*self.parameter_rows, *self.tolerance_rows):
                row.deleteLater()
                row.setParent(None)
            self.parameter_rows, self.tolerance_rows = [], []
            self.title_field.clear()
            self.seed_field.clear()
            for box in self.deliverable_boxes.values():
                box.setChecked(False)
            self.aircraft_path, self._paths, self._reference, self._opened_seed = (
                None,
                {},
                None,
                None,
            )
            self._order = []
            self.aircraft_note.clear()
            self.aircraft_note.setToolTip("")
        finally:
            self._filling = False

    def new_assignment(self) -> bool:
        if not self.confirm_assignment():
            return False
        self._clear_form()
        self._spec_path = None
        self._saved_data = self.form_data()
        self._changed()
        self._forget_results("the assignment changed")
        return True

    def open_dialog(self):
        start = str(self._spec_path.parent) if self._spec_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Open assignment", start, ASSIGNMENT_FILTER)
        if path:
            self.open_assignment(path)

    def open_assignment(self, path) -> bool:
        """Ask about unsaved changes, then show an assignment file in the form. A file that the grader refuses is
        still shown, as far as it can be, with the reason, so that it can be put right here."""
        if not self.confirm_assignment():
            return False
        path = Path(path)
        try:
            data = grader.read_assignment_data(path)
            if not isinstance(data, dict) or data.get("format") != grader.FORMAT:
                grader.parse_assignment(
                    data, path
                )  # the grader's refusal of a file in no known format
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Open failed", f"{path.name} could not be opened. {reason}")
            return False
        try:
            grader.parse_assignment(data, path)
            problem = None
        except ValueError as err:
            problem = str(err)
        self._fill(data, path)
        self._spec_path, self._saved_data = path, data
        self._changed()
        self._forget_results("the assignment changed")
        if problem:
            for row in (
                self.parameters_row,
                self.tolerances_row,
            ):  # what the reason names is in sight
                row.set_open(True)
            warn(
                self,
                "Assignment needs changes",
                f"The grader would refuse {path.name} as it is: {problem}\n\nStudio shows what it could read. "
                "Put it right in the form, then save it.",
            )
        return True

    def _fill(self, data, path):
        """Show assignment content in the form, keeping whatever of it the form can hold."""
        self._clear_form()
        self._filling = True
        try:
            title, aircraft, seed = data.get("title"), data.get("aircraft"), data.get("seed")
            self.title_field.setText(title if isinstance(title, str) else "")
            if isinstance(aircraft, str) and aircraft.strip():
                where = path.parent / aircraft
                try:
                    project = model.load_project(where)
                except (OSError, ValueError):
                    project = None
                self._use_aircraft(where, project)
                self._reference = aircraft
            self._opened_seed = seed if type(seed) is int else None
            self.seed_field.setText(str(seed) if type(seed) in (int, str) else "")
            entries = data.get("parameters")
            for entry in entries if isinstance(entries, list) else ():
                if isinstance(entry, dict):
                    named = entry.get("path")
                    self.add_parameter(
                        named if isinstance(named, str) else "",
                        *(_shown(entry.get(key), self.locale()) for key in ("low", "high", "step")),
                    )
            deliverables = data.get("deliverables")
            self._order = [
                kind
                for kind in (deliverables if isinstance(deliverables, list) else ())
                if isinstance(kind, str) and kind in grader.DELIVERABLES
            ]
            for kind in self._order:
                self.deliverable_boxes[kind].setChecked(True)
            entries = data.get("tolerances")
            for name, entry in (entries if isinstance(entries, dict) else {}).items():
                absolute = entry.get("absolute") if isinstance(entry, dict) else None
                self.add_tolerance(name, _shown(absolute, self.locale()))
        finally:
            self._filling = False
        self._renumber()

    def save_assignment(self, *, choose=False) -> bool:
        """Save the form, at its own file unless `choose` or it has none. What the grader would refuse is not saved:
        a warning gives the grader's reason."""
        target = self._spec_path
        if choose or target is None:
            suggested = str(target or self._default_spec())
            filename, _ = QFileDialog.getSaveFileName(
                self, "Save assignment", suggested, ASSIGNMENT_FILTER
            )
            if not filename:
                return False
            target = Path(filename)
        try:
            self._parsed(target)
            data = self.form_data(target)
            grader.save_assignment(data, target)
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Save failed", f"{target.name} was not saved. {reason}")
            return False
        self._spec_path, self._saved_data, self._reference = target, data, data["aircraft"]
        self._changed()
        return True

    def confirm_assignment(self) -> bool:
        """Before Studio closes or another assignment replaces the form: ask to save unsaved changes, as Studio asks
        about an unsaved project. False means stay as it is."""
        if not self.unsaved:
            return True
        box = QMessageBox
        decision = box.question(
            self,
            "Unsaved assignment",
            "Save changes to the assignment?",
            box.Save | box.Discard | box.Cancel,
            box.Save,
        )
        return decision == box.Discard or (decision == box.Save and self.save_assignment())

    # Roster and assigning

    def import_roster_dialog(self):
        start = str(self._roster_path.parent) if self._roster_path else ""
        path, _ = QFileDialog.getOpenFileName(self, "Import roster", start, ROSTER_FILTER)
        if path:
            self.import_roster(path)

    def import_roster(self, path) -> bool:
        """Read a roster as the command line reads it. A roster the grader refuses is named in a warning."""
        path = Path(path)
        try:
            students = grader.read_roster(path)
        except (OSError, ValueError, csv.Error) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Roster not imported", f"{path.name} could not be imported. {reason}")
            return False
        self._roster_path, self.students, self._assigned = path, students, None
        self._refresh()
        self._forget_results("the roster changed")
        return True

    def _forget_results(self, reason):
        """The results belong to the assignment and roster that were graded. When either is replaced in the form,
        they go, so that the summary and Export report… never show or write them for other inputs."""
        if self._graded is None:
            return
        self._graded = None
        self.progress_note.setText(
            f"The results of the last grading were cleared because {reason}. Grade a folder again to see "
            "results."
        )
        self._show_results()

    def _may_replace(self, paths, replacement) -> bool:
        """Ask before replacing files, naming them. True when none of them exists or the instructor agrees."""
        existing = [path for path in paths if path.exists()]
        if not existing:
            return True
        names = [path.name for path in existing]
        shown = (
            _listed(names)
            if len(names) <= 4
            else f"{', '.join(names[:3])} and {len(names) - 3} more files"
        )
        box = QMessageBox
        decision = box.question(
            self,
            "Replace files?",
            f"{existing[0].parent} already holds {shown}. Studio replaces "
            f"{'it' if len(names) == 1 else 'them'} with {replacement}.",
            box.Yes | box.Cancel,
            box.Cancel,
        )
        return decision == box.Yes

    def _ready(self, action):
        """The saved assignment and the roster, read from their files as the command line reads them, or None after
        saying why. The form is saved first, if the instructor agrees."""
        box = QMessageBox
        if self.unsaved or self._spec_path is None:
            decision = box.question(
                self,
                "Unsaved assignment",
                f"Save the assignment first? Studio {action} from the saved file, as the command line does.",
                box.Save | box.Cancel,
                box.Save,
            )
            if decision != box.Save or not self.save_assignment():
                return None
        title = "Assign failed" if action == "assigns" else "Grading not started"
        if self._roster_path is None:
            warn(self, title, "Import a roster first.")
            return None
        try:
            data = grader.read_assignment_data(self._spec_path)
            if data != self._saved_data:
                raise ValueError(
                    f"{self._spec_path.name} has changed since Studio opened or saved it. Open it again to see and "
                    "use what it holds now."
                )
            assignment = grader.parse_assignment(data, self._spec_path)
            students = grader.read_roster(self._roster_path)
        except (OSError, ValueError, csv.Error) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, title, reason)
            return None
        if students != self.students:
            self.students, self._assigned = students, None
            self._refresh()
        return assignment, students

    def assign_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Assign to folder")
        if folder:
            self.assign_to(folder)

    def assign_to(self, folder) -> bool:
        """Write each student's aircraft and assignment.csv with grader.assign(), as the command line's assign."""
        ready = self._ready("assigns")
        if ready is None:
            return False
        assignment, students = ready
        folder = Path(folder)
        targets = [folder / f"{student}.json" for student in students] + [folder / "assignment.csv"]
        if not self._may_replace(targets, "the student aircraft and assignment.csv"):
            return False
        try:
            written = grader.assign(assignment, students, folder, protected=(self._roster_path,))
            header, *rows = csv.reader(written.read_text(encoding="utf-8").splitlines())
        except (OSError, ValueError, csv.Error) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Assign failed", reason)
            return False
        self._assigned = folder, header, rows
        self._refresh()
        return True

    # Grading

    def grade_dialog(self):
        folder = QFileDialog.getExistingDirectory(self, "Grade submissions in folder")
        if folder:
            self.grade_folder(folder)

    def grade_folder(self, folder) -> bool:
        """Grade every file in `folder` with grader.grade() in a worker. The results replace the last ones."""
        if self.job is not None:
            return False
        ready = self._ready("grades")
        if ready is None:
            return False
        assignment, students = ready
        folder = Path(folder)
        if not folder.is_dir():
            warn(self, "Grading not started", f"The submissions folder {folder} does not exist.")
            return False
        self._serial += 1
        self._graded = None
        self._source = (self._spec_path, self._roster_path, assignment, folder)
        self.job = _Job(self._serial, assignment, students, folder)
        self.job.signals.progress.connect(self._progress)
        self.job.signals.done.connect(self._finished)
        self.progress_note.setText(f"Grading the files in {folder}…")
        self._show_results()
        QThreadPool.globalInstance().start(self.job)
        return True

    def _progress(self, serial, graded, total, name):
        if serial == self._serial and self.job is not None and not self.job.stop.is_set():
            self.progress_note.setText(f"Grading file {graded + 1} of {total}: {name}…")

    def stop_grading(self):
        """Stop grading before the next file. Nothing it graded is kept."""
        if self.job is not None:
            self.job.stop.set()
            self.progress_note.setText("Stopping after the file being graded…")
            self._refresh()

    def stop_work(self):
        """As Studio closes: stop grading before the next file and wait a moment for the file being graded, so that
        the worker does not outlive the window. A job still waiting for a thread never starts."""
        self._serial += 1
        job, self.job = self.job, None
        if job is None:
            return
        job.stop.set()
        job.cancelled.set()
        try:
            taken = QThreadPool.globalInstance().tryTake(job)
        except RuntimeError:  # it has ended, and the pool has deleted its Qt part
            taken = True
        if not taken:
            job.ended.wait(STOP_SECONDS)

    def _finished(self, serial, result, error):
        if serial != self._serial:
            return
        self.job = None
        if error:
            self.progress_note.setText(f"Studio could not grade the folder. {error}")
        elif result is None:
            self.progress_note.setText(
                "Grading stopped. Nothing it graded is kept: grade the folder again to see results."
            )
        else:
            rows, lines = result
            self._graded = (*self._source, rows, lines)
            spec, roster, _, folder = self._source
            self.progress_note.setText(f"Graded {folder} with {spec.name} and {roster.name}.")
        self._show_results()

    def _show_results(self):
        for widget in self.results:
            widget.setHidden(self._graded is None)
        fill_page(self.grading_card, self._graded is not None)
        if self._graded is None:
            _refill(self.summary_table, grader.SUMMARY_COLUMNS, [])
            self.summary_note.setText("")
        else:
            *_, rows, lines = self._graded
            _refill(
                self.summary_table,
                grader.SUMMARY_COLUMNS,
                [[str(line[name]) for name in grader.SUMMARY_COLUMNS] for line in lines],
            )
            results = [line["result"] for line in lines if line["student_id"] != grader.UNKNOWN]
            counts = ", ".join(
                f"{results.count(status)} {status}"
                for status in grader.STATUSES
                if status in results
            )
            graded = len(
                {(row.student_id, row.file) for row in rows if row.student_id and row.file}
            )
            unknown = sum(1 for row in rows if not row.student_id)
            text = (
                f"Graded {_plural(graded, 'file')} of {_plural(len(results), 'student')}: {counts}."
            )
            if unknown:
                text += (
                    f" {_plural(unknown, 'file')} in the folder {'names' if unknown == 1 else 'name'} no "
                    f"student on the roster: see {grader.UNKNOWN}."
                )
            self.summary_note.setText(text)
            self.summary_table.setCurrentIndex(self.summary_table.model().index(0, 0))
        self._show_checks()
        self._refresh()

    def _show_checks(self, *_):
        row = self.summary_table.currentIndex().row()
        if self._graded is None or row < 0:
            _refill(self.checks_table, grader.COLUMNS[1:], [])
            self.checks_caption.setText("Checks")
            return
        *_, rows, lines = self._graded
        name = lines[row]["student_id"]
        key = "" if name == grader.UNKNOWN else name
        _refill(
            self.checks_table,
            grader.COLUMNS[1:],
            [
                [
                    item.file,
                    item.check,
                    item.expected,
                    item.found,
                    item.unit,
                    item.tolerance,
                    item.status,
                ]
                for item in rows
                if item.student_id == key
            ],
        )
        self.checks_caption.setText(f"Checks of {name}")

    def export_dialog(self):
        if self._graded is None:
            return
        folder = self._graded[3]
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Export grading report",
            str(folder.parent / "report.csv"),
            REPORT_FILTER,
            options=QFileDialog.Option.DontConfirmOverwrite,  # asked below, with the summary beside it
        )
        if path and self._may_replace(
            [Path(path), grader.summary_path(path)], "the report and summary of this grading"
        ):
            self.export_report(path)

    def export_report(self, path) -> bool:
        """Write the report, one row per check, and OUT-summary.csv beside it, one row per student, as the command
        line writes them. A path that would replace an input is refused."""
        if self._graded is None:
            return False
        spec, roster, assignment, folder, rows, lines = self._graded
        try:
            report, summary = grader.report_paths(path, spec, roster, assignment, folder)
            grader.write_report(rows, report)
            grader.write_summary(lines, summary)
        except (OSError, ValueError) as err:
            reason = err.strerror if isinstance(err, OSError) and err.strerror else str(err)
            warn(self, "Export failed", reason)
            return False
        self.progress_note.setText(
            f"Exported {report.name}, one row per check, and {summary.name}, one row per student, to "
            f"{report.parent}."
        )
        return True

    # Buttons and notes

    def _refresh(self):
        ready = self._assignment is not None
        self.save_button.setEnabled(ready)
        self.save_as_button.setEnabled(ready)
        reason = self._problem or ""
        self.save_button.setToolTip(
            "Save the assignment as a file that python -m aerostudio.grader reads too."
            if ready
            else f"The grader would refuse it: {reason}"
        )
        self.save_as_button.setToolTip(self.save_button.toolTip())
        saved = self._spec_path is not None
        changed = self.unsaved
        self.file_note.setVisible(saved)
        if saved:
            self.file_note.setText(
                f"{self._spec_path.name}{' (changed since it was saved or opened)' if changed else ''}"
            )
            self.file_note.setToolTip(plain_tooltip(str(self._spec_path)))
        self.new_button.setVisible(saved or changed)
        self.save_as_button.setVisible(saved)
        grading = self.job is not None
        stopping = grading and self.job.stop.is_set()
        missing = (
            GRADING
            if grading
            else reason
            if not ready
            else "Import a roster first."
            if self._roster_path is None
            else ""
        )
        listed = self._roster_path is not None
        primary(self.roster_button, not listed)
        primary(self.assign_button, listed)
        self.assign_button.setVisible(listed)
        self.students_table.setVisible(listed)
        fill_page(self.students_card, listed)
        waits = "" if grading else f"Finish the assignment first. {reason}" if not ready else ""
        self.assign_problem.setText(waits if listed else "")
        self.grade_problem.setText(
            waits or ("" if grading or listed else "Import a roster under Students first.")
        )
        self.assign_button.setEnabled(not missing)
        self.assign_button.setToolTip(
            missing
            or (
                "Optional. Each student would get the same base aircraft."
                if not self._assignment.parameters
                else "Write each student's aircraft and assignment.csv into a folder."
            )
        )
        self.grade_button.setVisible(not grading)
        self.stop_button.setVisible(grading)
        self.export_button.setVisible(self._graded is not None)
        self.grade_button.setEnabled(not missing)
        self.grade_button.setToolTip(
            missing or "Re-run and check every file in a folder of submissions."
        )
        self.stop_button.setEnabled(grading and not stopping)
        self.stop_button.setToolTip(
            "Nothing is being graded."
            if not grading
            else "Grading stops when this file has been graded."
            if stopping
            else "Stop grading before the next file."
        )
        self.export_button.setEnabled(self._graded is not None and not grading)
        self.export_button.setToolTip(
            GRADING
            if grading
            else "Write the report and summary CSV files that the command line writes."
            if self._graded is not None
            else "Grade a folder of submissions first."
        )
        for widget, tip in (
            (self.new_button, ""),
            (self.open_button, ""),
            (
                self.roster_button,
                "Import a CSV file with a student_id column. Other columns, such as names, are ignored.",
            ),
        ):
            widget.setEnabled(not grading)
            widget.setToolTip(GRADING if grading else tip)
        self._show_students()

    def _show_students(self):
        if self._assigned is not None:
            folder, header, rows = self._assigned
            _refill(self.students_table, header, rows)
            self.roster_note.setText(
                f"Wrote {len(rows)} student aircraft and assignment.csv to {folder}. "
                + (
                    "Send each student their own file."
                    if len(header) > 1
                    else "All aircraft are identical."
                )
            )
            return
        assignment = self._assignment
        parameters = assignment.parameters if assignment else ()
        header = ["student_id", *(f"{p.path} ({p.unit})" for p in parameters)]
        rows = []
        for student in self.students:
            values = grader.assigned_values(assignment, student) if assignment else {}
            rows.append([student, *(repr(values[p.path]) for p in parameters)])
        _refill(self.students_table, header, rows)
        if self._roster_path is None:
            self.roster_note.setText("Import a roster: a CSV file with a student_id column.")
        else:
            self.roster_note.setText(
                f"{_plural(len(self.students), 'student')} from {self._roster_path.name}."
                + (
                    " The values are each student's, from the seed and their student_id."
                    if parameters
                    else " Skip assignment of aircraft and grade the .aero files directly."
                    if assignment
                    else ""
                )
            )
