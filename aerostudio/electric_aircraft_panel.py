"""Choose an electric design and equipment for the aircraft project."""

import json
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from . import electric_aircraft as electric, endurance, model, mission_energy
from .page import fit_window, usable
from .theme import button, caption, label


def _text(value=""):
    widget = label(value)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    return widget


class SharedAircraftDialog(QDialog):
    def __init__(self, studio):
        super().__init__(studio)
        self.setWindowTitle("Shared electric aircraft")
        self.resize(650, 570)
        fit_window(self)
        self.studio = studio
        self.project = studio.project
        active = self.project.electric_aircraft
        self.options = []
        self.design_choice = QComboBox()
        self.design_choice.setAccessibleName("Source of the electric design")
        if active:
            self.options.append((active["origin"], electric.unpack(active)))
            self.design_choice.addItem("Keep saved design")
        self.options.append(("Aerodynamics", studio.aero.endurance.case()))
        self.design_choice.addItem("Current Aerodynamics inputs")
        result = studio.aero.design_sweep.result
        if result and result.best:
            self.options.append(("Design sweep, " + result.objective, result.best.case))
            self.design_choice.addItem("Best feasible design from sweep")
        layout = QVBoxLayout(self)
        layout.addWidget(label("Shared electric aircraft", "title"))
        layout.addWidget(
            _text(
                "Capture the wing, propulsion and battery in this project. Changes in Aerodynamics stay separate until you capture another design."
            )
        )
        layout.addWidget(caption("Design source", self.design_choice))
        layout.addWidget(self.design_choice)
        layout.addWidget(label("Additional equipment", "section"))
        layout.addWidget(
            _text(
                "Select only items outside the design mass. Installed mass always counts. Enabled loads draw their rated power throughout the mission. Sources and storage stay separate."
            )
        )
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFocusPolicy(Qt.FocusPolicy.ClickFocus)  # Tab goes to what is in it
        body = QWidget()
        form = QVBoxLayout(body)
        self.devices = {}
        selected = active["equipment_ids"] if active else ()
        for part in self.project.components:
            if not electric.compatible(part):
                continue
            spec = model.effective_spec(part)
            load = f"{spec.power_w:g} W" if part.enabled else "disconnected"
            box = QCheckBox(f"{part.label.replace('&', '&&')}  ·  {spec.mass_kg:g} kg  ·  {load}")
            box.setAccessibleName(f"Include {part.label} in electric aircraft")
            box.setChecked(part.id in selected)
            self.devices[part.id] = box
            form.addWidget(box)
            box.toggled.connect(self.refresh)
        if set(selected) - self.devices.keys():
            form.addWidget(
                _text(
                    "Previously selected equipment was removed. Applying will drop missing items."
                )
            )
        if not self.devices:
            form.addWidget(_text("No compatible equipment in Configuration."))
        form.addStretch(1)
        scroll.setWidget(body)
        layout.addWidget(scroll, 1)
        self.preview = _text()
        layout.addWidget(self.preview)
        layout.addWidget(
            _text(
                "To fly it, open Battery energy in the Mission step of Survey flight and set Battery power from "
                "to Shared electric aircraft. Save the aircraft project to keep this link."
            )
        )
        actions = QHBoxLayout()
        self.remove_button = button("Remove link", self.remove)
        actions.addWidget(self.remove_button)
        usable(self.remove_button, active is not None)
        actions.addStretch(1)
        actions.addWidget(button("Cancel", self.reject))
        self.apply_button = button("Use design", self.apply, "primary")
        actions.addWidget(self.apply_button)
        layout.addLayout(actions)
        self.design_choice.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self, *_):
        origin, design = self.options[self.design_choice.currentIndex()]
        try:
            self.record = electric.record(
                design, [key for key, box in self.devices.items() if box.isChecked()], origin
            )
            project = replace(self.project, electric_aircraft=self.record)
            linked = electric.resolve(project)
            data = (
                json.dumps(
                    model.project_data(project), indent=2, ensure_ascii=False, allow_nan=False
                )
                + "\n"
            )
            if len(data.encode("utf-8")) > electric.MAX_BYTES:
                raise ValueError("The project with this design exceeds 2 MB.")
        except (ValueError, ArithmeticError) as error:
            self.preview.setText(str(error))
            self.apply_button.setEnabled(False)
            self.apply_button.setToolTip(
                "The text above says why this design cannot be used. Choose another design or change the equipment."
            )
            return
        text = linked.summary()
        speed = self.studio.aero.endurance.chain_speed.value()
        try:
            point = endurance.chain(linked.design, speed)
            watts = point.value("Pack power") + linked.auxiliary_w
            remaining = mission_energy.discharge(linked.design, watts).endurance_s / 60
            text += f"\nAt the {speed:g} m/s set in Endurance, {watts:.2f} W including equipment and {remaining:.1f} min at constant power."
        except (ValueError, OSError) as exc:
            text += f"\nAt {speed:g} m/s the model refuses this flight. {exc}"
        self.preview.setText(text)
        self.apply_button.setEnabled(True)
        self.apply_button.setToolTip("")

    def apply(self):
        if self.project.electric_aircraft != self.record:
            self.project.electric_aircraft = self.record
            self.studio.changed()
        self.accept()

    def remove(self):
        self.project.electric_aircraft = None
        self.studio.changed()
        self.accept()
