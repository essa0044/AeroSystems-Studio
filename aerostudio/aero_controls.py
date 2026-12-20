"""Inputs of the wing study, endurance chain and design sweep in an Aerodynamics experiment.

The chain case is self-contained. The study also keeps its own speed, angle and mode, and
an imported section can be displayed on the plot without being used by the chain.
"""

from dataclasses import asdict

from PySide6.QtCore import QSignalBlocker
from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox

from . import aero_lab, design_sweep, drive_limits, endurance, polar_import
from .aero_codec import decode, encode
from .aero_experiment import fields, verify, upgrade_controls
from .design_sweep_panel import speed_choices
from .endurance_panel import FIT_FIELDS, _flight_independent
from .number_box import NumberBox


def capture(panel):
    """Return JSON-ready inputs, including the values that Clear fit and Clear polar restore."""
    card, sweep = panel.endurance, panel.design_sweep
    case = card.case()
    overlay = panel.plot.imported if case.section_polar is None else None
    data = {
        "case": encode(case),
        "wing": encode(panel.case()),
        "overlay": encode(overlay) if overlay is not None else None,
        "channel": panel.plot.field,
        "inspector": panel.inspector.isChecked(),
        "chain_speed_m_s": card.chain_speed.value(),
        "wing_parasite_m2": card.wing_parasite_m2 if case.aircraft_polar else None,
        "unlocked_diameter_m": card.unlocked_diameter,
        "assumed_motor": dict(card.assumed_motor) if card.assumed_motor else None,
        "drive_limits": asdict(card.drive_limits()),
        "design_sweep": {
            "objective": sweep.objective.currentData(),
            "limits": asdict(sweep.limits()),
            "inputs": list(sweep.chosen),
            "values": [field.text() for field in sweep.value_fields],
            "airspeed": sweep.airspeed.currentData(),
            "cell_mass_kg": sweep.cell_mass.value(),
            "wing_mass_kg_per_m2": sweep.wing_mass.value(),
            "view": sweep.show_box.currentIndex(),
            "recalculate": sweep.result is not None,
        },
    }
    band = card.band_card.band_result()
    if band is not None:
        data["endurance_band"] = {
            name: getattr(band, name) for name in ("version", "seed", "draws", "spread")
        }
    if panel.design_search.result is not None:
        data["design_search"] = panel.design_search.spec().to_dict()
    if getattr(panel, "vsp_geometry", None) is not None:
        from . import vsp_geometry

        data["vsp_geometry"] = vsp_geometry.encode(panel.vsp_geometry)
    return data


def _check_number(spin, value):
    """Reject values that Qt would silently round or clamp."""
    if (
        type(value) not in (int, float)
        or not spin.minimum() <= value <= spin.maximum()
        or (isinstance(spin, QSpinBox) and type(value) is not int)
        or (isinstance(spin, QDoubleSpinBox) and round(value, spin.decimals()) != value)
    ):
        raise ValueError(f"The saved value of {spin.accessibleName()} cannot be displayed.")


def _check_chain(card, data, case):
    for name, spin in card.inputs.items():
        _check_number(spin, getattr(case, name))
    _check_number(card.chain_speed, data["chain_speed_m_s"])
    parasite = data["wing_parasite_m2"]
    if case.aircraft_polar is not None:
        _check_number(card.inputs["parasite_drag_area_m2"], parasite)
    elif parasite is not None:
        raise ValueError("An earlier parasite drag area needs a whole-aircraft polar.")

    diameter = data["unlocked_diameter_m"]
    propeller = case.propeller
    if isinstance(propeller, endurance.ApcPropeller):
        _check_number(card.inputs["propeller_diameter_m"], diameter)
        if case.propeller_diameter_m != propeller.diameter_m:
            raise ValueError("The saved diameter disagrees with the APC propeller.")
    elif diameter is not None:
        raise ValueError("Only the APC propeller locks the diameter.")
    if isinstance(propeller, endurance.GenericPropeller) and (
        case.motor_fit is None or propeller != case.motor_fit.propeller()
    ):
        raise ValueError("The scaled propeller disagrees with the thrust-stand fit.")

    # The card reuses an existing table or profile by source identifier. Check the underlying
    # numbers too, so selecting a bundled entry cannot quietly change the saved experiment.
    if isinstance(propeller, (endurance.ApcPropeller, endurance.PropellerTable)):
        for known in card.propellers:
            if known and known.sha256 == propeller.sha256 and known != propeller:
                raise ValueError("The saved propeller disagrees with the bundled measurements.")
    if case.cell_profile is not None:
        index = card.cell_index(case.cell_profile)
        if index is not None:
            verify(encode(case.cell_profile), encode(card.battery_profiles[index]))

    assumed = data["assumed_motor"]
    if case.motor_fit is not None:
        fields(assumed, " ".join(FIT_FIELDS))
        # A fit keeps its full precision in the case. The four disabled boxes show rounded values.
        display = NumberBox()
        for name, value in zip(FIT_FIELDS, (*endurance.motor_constants(case), 1.0)):
            spin = card.inputs[name]
            _check_number(spin, assumed[name])
            display.setDecimals(spin.decimals())
            display.setRange(spin.minimum(), spin.maximum())
            display.setValue(value)
            if display.value() != getattr(case, name):
                raise ValueError("The saved motor controls disagree with the thrust-stand fit.")
    elif assumed is not None:
        raise ValueError("An earlier motor needs a thrust-stand fit.")


def _check_sweep(sweep, data, case):
    fields(
        data,
        "inputs values airspeed cell_mass_kg wing_mass_kg_per_m2 view recalculate objective limits",
    )
    names, values = data["inputs"], data["values"]
    if (
        not isinstance(names, list)
        or len(names) != 2
        or not all(isinstance(name, str) and name in design_sweep.INPUTS for name in names)
        or names[0] == names[1]
        or not isinstance(values, list)
        or len(values) != 2
        or not isinstance(data["airspeed"], str)
        or not isinstance(data["objective"], str)
        or data["objective"] not in design_sweep.OBJECTIVES
        or data["airspeed"] not in speed_choices(data["objective"])
        or type(data["view"]) is not int
        or not 0 <= data["view"] < sweep.show_box.count()
        or type(data["recalculate"]) is not bool
    ):
        raise ValueError("The saved design sweep has an invalid input or choice.")
    limits = fields(data["limits"], " ".join(sweep.limit_fields))
    design_sweep.Limits(**limits)
    for name, spin in sweep.limit_fields.items():
        value = limits[name]
        if value is not None:
            _check_number(spin, value)
            if value == spin.minimum():
                raise ValueError(f"Invalid value for {spin.accessibleName()}.")
    _check_number(sweep.cell_mass, data["cell_mass_kg"])
    _check_number(sweep.wing_mass, data["wing_mass_kg_per_m2"])
    # A student can save a draft with an unfinished list. Only a completed sweep must run.
    for name, text, field in zip(names, values, sweep.value_fields):
        if not isinstance(text, str) or len(text.encode("utf-16-le")) > 2 * field.maxLength():
            raise ValueError("The saved sweep values cannot be displayed.")
        if data["recalculate"]:
            design_sweep.parse_values(name, text)
    if data["recalculate"]:
        design_sweep.check_inputs(case, *names)


def _set_inputs(inputs, case):
    for name, spin in inputs.items():
        with QSignalBlocker(spin):
            spin.setValue(getattr(case, name))


def _restore_chain(card, data, case):
    if case.aircraft_polar is not None:
        parasite = card.inputs["parasite_drag_area_m2"]
        with QSignalBlocker(parasite):
            parasite.setValue(data["wing_parasite_m2"])
        card.apply_aircraft_polar(case.aircraft_polar)

    # Applying the fit keeps a selected table but switches the generic propeller to its scaled
    # shape. The user may since have switched back, or changed the diameter independently.
    propeller = case.propeller
    table = isinstance(propeller, (endurance.ApcPropeller, endurance.PropellerTable))
    index = card.add_propeller(propeller) if table else 0
    with QSignalBlocker(card.propeller_choice):
        card.propeller_choice.setCurrentIndex(index)
        if case.motor_fit is not None:
            card.assumed_motor = dict(data["assumed_motor"])
            card.apply_fit(case.motor_fit)
            if propeller is None:
                card.propeller_choice.setCurrentIndex(0)
    card.unlocked_diameter = data["unlocked_diameter_m"]
    card.inputs["propeller_diameter_m"].setEnabled(card.unlocked_diameter is None)
    if case.cell_profile is not None:
        with QSignalBlocker(card.battery_choice):
            card.use_battery(case.cell_profile)
    _set_inputs(card.inputs, case)
    with QSignalBlocker(card.chain_speed):
        card.chain_speed.setValue(data["chain_speed_m_s"])
    card.update_sweep()


def _restore_sweep(sweep, data):
    for choice, name in zip(sweep.choices, data["inputs"]):
        choice.setCurrentIndex(choice.findData(name))
    for field, text in zip(sweep.value_fields, data["values"]):
        field.setText(text)
    sweep.objective.setCurrentIndex(sweep.objective.findData(data["objective"]))
    sweep.airspeed.setCurrentIndex(sweep.airspeed.findData(data["airspeed"]))
    for name, spin in sweep.limit_fields.items():
        value = data["limits"][name]
        spin.setValue(spin.minimum() if value is None else value)
    sweep.cell_mass.setValue(data["cell_mass_kg"])
    sweep.wing_mass.setValue(data["wing_mass_kg_per_m2"])
    sweep.show_box.setCurrentIndex(data["view"])
    if data["recalculate"]:
        sweep.run_sweep()
        if sweep.result is None:
            raise ValueError(sweep.status.text())


def restore(panel, data, *, legacy=False):
    """Check all saved inputs, then populate a freshly constructed AeroLabPanel."""
    if legacy:
        data = upgrade_controls(data)
    reference = None
    if isinstance(data, dict) and "vsp_geometry" in data:
        from . import vsp_geometry

        data = data.copy()
        reference = vsp_geometry.decode(data.pop("vsp_geometry"))
    fields(
        data,
        "case wing overlay channel inspector chain_speed_m_s wing_parasite_m2 "
        "unlocked_diameter_m assumed_motor design_sweep drive_limits",
    )
    case = decode(data["case"], endurance.EnduranceCase)
    wing = decode(data["wing"], aero_lab.WingCase)
    if case.wing != _flight_independent(wing):
        raise ValueError("The wing study and the endurance chain disagree on the wing.")
    polar = case.section_polar
    if data["overlay"] is not None:
        if polar is not None:
            raise ValueError("A section polar cannot be both an overlay and in use.")
        polar = decode(data["overlay"], polar_import.ImportedPolar)
    if data["channel"] not in ("cl", "cd") or type(data["inspector"]) is not bool:
        raise ValueError("The saved wing study has an invalid display choice.")
    for name, spin in panel.inputs.items():
        _check_number(spin, getattr(wing, name))
    _check_chain(panel.endurance, data, case)
    _check_sweep(panel.design_sweep, data["design_sweep"], case)
    drive = fields(data["drive_limits"], " ".join(asdict(drive_limits.DriveLimits())))
    panel.endurance.set_drive_limits(drive_limits.DriveLimits(**drive))

    if polar is not None:
        panel.apply_computed_polar(polar)
    _set_inputs(panel.inputs, wing)
    for choice, second in (
        (panel.mode, wing.balance_lift),
        (panel.section, case.section_polar is not None),
        (panel.channel, data["channel"] == "cd"),
    ):
        with QSignalBlocker(choice):
            choice.setCurrentIndex(int(second))
    panel.inspector.setChecked(data["inspector"])
    panel.update_case()
    _restore_chain(panel.endurance, data, case)
    _restore_sweep(panel.design_sweep, data["design_sweep"])
    if reference is not None:
        from .vsp_geometry_panel import show_reference

        panel.vsp_geometry = reference
        show_reference(panel)
