"""Preview a saved OpenVSP wing before applying an equivalent rectangular wing."""

from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import endurance, vsp_geometry as vsp
from .measured_import import read_limited
from .theme import label


def _note(text=""):
    widget = label(text, "muted")
    widget.setTextFormat(Qt.PlainText)
    widget.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    widget.setWordWrap(True)
    widget.setMinimumWidth(1)
    return widget


def _read(path, limit):
    with path.open("rb") as source:  # read(limit + 1) would allocate 8 MiB for any model
        return read_limited(source, limit)


def _mapping(panel, reference):
    """Check all values before setting any spin box. Display exactly the rounding that will apply."""
    values = {"area_m2": reference.area_m2, "chord_m": reference.chord_m}
    if reference.apply_mass:
        values["mass_kg"] = reference.mass.mass_kg
    for name, value in values.items():
        spin = panel.inputs[name]
        if not spin.minimum() <= value <= spin.maximum():
            raise ValueError(
                f"{spin.accessibleName()} {value:.6g}{spin.suffix()} is outside "
                f"{spin.minimum():g} to {spin.maximum():g}{spin.suffix()}. Check the units."
            )
    rounded = {name: f"{v:.{panel.inputs[name].decimals()}f}" for name, v in values.items()}
    applied = {name: float(text) for name, text in rounded.items()}
    case = panel.case()
    try:
        endurance.check_wing(replace(case, **applied))
    except ValueError as exc:
        endurance.check_wing(replace(case, **values))  # refused before the rounding, too
        raise ValueError(
            f"{exc} Studio rounds the area to {rounded['area_m2']} m² and the chord to "
            f"{rounded['chord_m']} m."
        ) from exc
    return applied


def show_reference(panel):
    """Display provenance independently of the current wing inputs, including after a file restore."""
    if not hasattr(panel, "vsp_note"):
        panel.vsp_row = QWidget()
        row = QHBoxLayout(panel.vsp_row)
        row.setContentsMargins(0, 0, 0, 0)
        panel.vsp_note = _note()
        row.addWidget(panel.vsp_note, 1)
        panel.vsp_clear = QPushButton("Clear reference")
        panel.vsp_clear.setToolTip(
            "Remove the OpenVSP source note and keep the current wing inputs."
        )
        row.addWidget(panel.vsp_clear)
        panel.credit.parentWidget().layout().addWidget(panel.vsp_row)

        def clear():
            panel.vsp_geometry = None
            show_reference(panel)

        panel.vsp_clear.clicked.connect(clear)
    reference = getattr(panel, "vsp_geometry", None)
    panel.vsp_note.setText(
        reference.summary() + "\nThese are the imported values. Later edits change only the inputs."
        if reference
        else ""
    )
    panel.vsp_row.setVisible(reference is not None)


def apply_reference(panel, reference):
    values = _mapping(panel, reference)
    for name, value in values.items():
        with QSignalBlocker(panel.inputs[name]):
            panel.inputs[name].setValue(value)
    panel.vsp_geometry = reference
    panel.update_case()
    show_reference(panel)
    panel.experiment.scroll_area.ensureWidgetVisible(panel.vsp_row)


class ImportDialog(QDialog):
    def __init__(self, panel, raw, name):
        super().__init__(panel)
        self.panel = panel
        self.raw, self.name = raw, name
        self.report = None
        self.reference = None
        self.setWindowTitle("Import OpenVSP geometry")
        self.resize(585, 475)
        layout = QVBoxLayout(self)
        layout.addWidget(label("Wing reference", "section"))
        layout.addWidget(
            _note(
                f"{name}\nChoose the length unit used to build the model. Studio uses TotalArea and "
                "TotalSpan, including any symmetry already counted in the saved values."
            )
        )
        form = QFormLayout()
        layout.addLayout(form)
        self.length = QComboBox()
        self.length.addItems(["Choose length unit", *vsp.LENGTH_M])
        form.addRow("&Model unit", self.length)
        self.wings = QComboBox()
        self.wings.setEnabled(False)
        self.wings.setMinimumContentsLength(20)
        self.wings.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        form.addRow("&Wing", self.wings)
        layout.addWidget(label("Mass properties · optional", "section"))
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        choose = QPushButton("Load MassProps report…")
        choose.clicked.connect(self._choose_mass)
        buttons.addWidget(choose)
        self.mass_unit = QComboBox()
        self.mass_unit.setAccessibleName("Mass unit in OpenVSP report")
        self.mass_unit.addItems(["Choose mass unit", *vsp.MASS_KG])
        buttons.addWidget(self.mass_unit)
        self.remove = QPushButton("Remove report")
        buttons.addWidget(self.remove)
        self.remove.clicked.connect(lambda: self.set_mass(None, None))
        self.use_mass = QCheckBox("Replace supported mass with the report’s total mass")
        layout.addWidget(self.use_mass)
        layout.addWidget(
            _note(
                "Use a report for this aircraft in the same length unit. Studio cannot verify the pairing. "
                "The original CG coordinates and mean aerodynamic chord (MAC) are kept for reference."
            )
        )
        self.preview = _note("Select a model unit to preview the wing.")
        layout.addWidget(self.preview, 1)
        actions = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        self.apply = actions.button(QDialogButtonBox.Ok)
        self.apply.setText("Apply wing")
        self.apply.setEnabled(False)
        actions.accepted.connect(self.accept)
        actions.rejected.connect(self.reject)
        layout.addWidget(actions)
        self.length.currentIndexChanged.connect(self._select_unit)
        self.wings.currentIndexChanged.connect(self._update)
        self.mass_unit.currentIndexChanged.connect(self._update)
        self.use_mass.toggled.connect(self._update)
        self.set_mass(None, None)

    def _select_unit(self):
        with QSignalBlocker(self.wings):
            self.wings.clear()
            self.wings.setEnabled(False)
            if self.length.currentIndex():
                try:
                    wings = vsp.read_wings(self.raw, self.name, self.length.currentText())
                except ValueError as exc:
                    self._problem(str(exc))
                    return
                self.wings.addItem("Select a wing")
                for ref in wings:
                    self.wings.addItem(f"{ref.wing_name} ({ref.wing_id})", ref)
                self.wings.setEnabled(True)
                if len(wings) == 1:
                    self.wings.setCurrentIndex(1)
        self._update()

    def _choose_mass(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Load OpenVSP Mass Properties report", "", "Mass Properties (*.txt)"
        )
        if not filename:
            return
        path = Path(filename)
        try:
            self.set_mass(_read(path, vsp.MAX_REPORT_BYTES), path.name)
        except OSError as exc:
            QMessageBox.warning(self, "Cannot read mass report", str(exc))

    def set_mass(self, raw, name):
        self.report = (raw, name) if raw is not None else None
        self.use_mass.setChecked(False)
        for widget in (self.mass_unit, self.remove, self.use_mass):
            widget.setEnabled(self.report is not None)
            widget.setToolTip("" if self.report else "Load a MassProps report first.")
        self.mass_unit.setCurrentIndex(0)
        self._update()

    def _problem(self, text):
        self.reference = None
        self.apply.setEnabled(False)
        self.preview.setText(text)

    def _update(self):
        ref = self.wings.currentData()
        if ref is None:
            self._problem("Choose the model units and a wing to see the mapping.")
            return
        try:
            if self.report:
                if not self.mass_unit.currentIndex():
                    self._problem(f"Choose the mass unit used in {self.report[1]}.")
                    return
                mass = vsp.read_mass_properties(
                    *self.report, ref.length_unit, self.mass_unit.currentText()
                )
                ref = replace(ref, mass=mass, apply_mass=self.use_mass.isChecked())
            values = _mapping(self.panel, ref)
        except ValueError as exc:
            self._problem(f"{ref.summary()}\n{exc}")
            return
        area, chord = values["area_m2"], values["chord_m"]
        mass_text = (
            f"Supported mass becomes {values['mass_kg']:.2f} kg."
            if ref.apply_mass
            else "Supported mass stays unchanged."
        )
        preview = (
            f"{ref.summary()}\n\nEquivalent rectangle after rounding · area {area:.3f} m² · "
            f"chord {chord:.3f} m · span {area / chord:.4g} m\n{mass_text} "
            "The section polar, twist and sweep are not imported."
        )
        if self.panel.endurance.aircraft_polar is not None:
            preview += " The active aircraft polar still supplies the endurance chain's drag."
        self.preview.setText(preview)
        self.reference = ref
        self.apply.setEnabled(True)


def import_geometry(panel):
    """Choose one local file. Cancellation or an unsupported mapping leaves the panel untouched."""
    filename, _ = QFileDialog.getOpenFileName(
        panel, "Import OpenVSP geometry", "", "OpenVSP designs (*.vsp3)"
    )
    if not filename:
        return
    path = Path(filename)
    try:
        dialog = ImportDialog(panel, _read(path, vsp.MAX_XML_BYTES), path.name)
        try:
            if dialog.exec() == QDialog.Accepted and dialog.reference is not None:
                apply_reference(panel, dialog.reference)
        finally:
            dialog.deleteLater()
    except (OSError, ValueError) as exc:
        QMessageBox.warning(panel, "Cannot import OpenVSP geometry", str(exc))
