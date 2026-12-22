"""Synthetic fragments of the OpenVSP XML and mass properties text layouts."""

import hashlib
import json
import unittest
from dataclasses import replace
from math import sqrt
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication, QDialog, QFileDialog

from aerostudio import aero_lab, vsp_geometry as vsp, vsp_geometry_panel as ui
from aerostudio.aero_lab_panel import AeroLabPanel


def section(span, root, tip):
    return f"""<XSec><ParmContainer><XSec>
        <Span Value="{span:.12g}"/><Root_Chord Value="{root:.12g}"/><Tip_Chord Value="{tip:.12g}"/>
        <InLEMode Value="0"/><InTEMode Value="0"/><OutLEMode Value="0"/><OutTEMode Value="0"/>
        </XSec></ParmContainer></XSec>"""


def wing(identifier="W1", area=0.4, span=2, mac=0.22, sections=None):
    """A mirrored wing. Unless sections are given, one tapered section adds up to the totals."""
    chord = f'<MAC Value="{mac}"/>' if mac is not None else ""
    if sections is None:
        half, mean = span / 2, area / span
        sections = section(half, 0, 1.5 * mean) + section(half, 1.5 * mean, 0.5 * mean)
    return f"""<Geom><ParmContainer><ID>{identifier}</ID><Name>Study</Name>
        <WingGeom><TotalArea Value="{area}"/><TotalSpan Value="{span}"/>
        <TotalProjectedSpan Value="1.99"/><TotalChord Value="99"/>{chord}</WingGeom>
        </ParmContainer><GeomBase><TypeName>Wing</TypeName><TypeID>5</TypeID></GeomBase>
        <WingGeom><XSecSurf>{sections}</XSecSurf></WingGeom></Geom>"""


def document(body, version=5):
    return f"<Vsp_Geometry><Version>{version}</Version><Vehicle>{body}</Vehicle></Vsp_Geometry>".encode()


def report(mass=3500):
    return f"""...Mass Properties...
1 Num Comps
1 Total Num Meshes
100 Total Num Tris

{mass} Total Mass
-200 1.0e+1 0 Center of Gravity
1 1 1 Ixx, Iyy, Izz
0 0 0 Ixy, Ixz, Iyz
3 Volume

Name Mass cgX cgY cgZ Ixx Iyy Izz Ixy Ixz Iyz Volume
Totals {mass} -200 10 0 1 1 1 0 0 0 3
""".encode()


class ImportTests(unittest.TestCase):
    def test_select_whole_planform_not_projected_span_or_total_chord(self):
        raw = document(wing("A", 40, 20, 2.2) + wing("B", 2, 4, 0.55), 4)
        first, second = vsp.read_wings(raw, "test.vsp3", "ft")
        self.assertEqual((first.wing_id, second.wing_id), ("A", "B"))
        self.assertEqual(first.source_sha256, hashlib.sha256(raw).hexdigest())
        self.assertAlmostEqual(first.span_m, 20 * 0.3048)
        self.assertAlmostEqual(first.area_m2, 40 * 0.3048**2)
        self.assertAlmostEqual(first.mac_m, 2.2 * 0.3048)
        self.assertAlmostEqual(first.chord_m, 2 * 0.3048)
        self.assertIn("ft", first.summary())

    def test_missing_mac_uses_only_consistent_unblended_trapezoids(self):
        data = wing(mac=None)
        (result,) = vsp.read_wings(document(data), "a.vsp3", "m")
        self.assertAlmostEqual(result.mac_m, (0.3**2 + 0.3 * 0.1 + 0.1**2) / (3 * 0.2))
        self.assertIn("trapezoid", result.summary())
        for bad in (
            data.replace('Span Value="1"', 'Span Value=".9"'),
            data.replace('InLEMode Value="0"', 'InLEMode Value="5"'),
            data.replace('Root_Chord Value="0.3"', 'Root_Chord Value="-1"'),
            data.replace(section(1, 0, 0.3), ""),
            data.replace('OutLEMode Value="0"', 'OutLEMode Value="5"', 1),
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                vsp.read_wings(document(bad), "bad.vsp3", "m")

    def test_totals_must_match_the_sections_beside_a_saved_mac_too(self):
        # A program other than OpenVSP changed the sections and left the saved totals behind.
        small = section(1, 0, 0.3) + section(1, 0.3, 0.1)
        for stale in (wing(area=4, sections=small), wing(span=20, sections=small)):
            with self.subTest(stale), self.assertRaisesRegex(ValueError, "TotalArea or TotalSpan"):
                vsp.read_wings(document(stale), "stale.vsp3", "m")
        # Blended edges change OpenVSP's MAC. Its totals still add up the trapezoids.
        blended = wing().replace('InLEMode Value="0"', 'InLEMode Value="5"')
        (result,) = vsp.read_wings(document(blended), "blended.vsp3", "m")
        self.assertEqual((result.mac_m, result.mac_basis), (0.22, vsp.MAC_SAVED))

    def test_a_pointed_tip_is_a_valid_section(self):
        delta = wing(mac=None, sections=section(1, 0, 0.4) + section(1, 0.4, 0))
        (result,) = vsp.read_wings(document(delta), "delta.vsp3", "m")
        self.assertAlmostEqual(result.mac_m, 2 * 0.4 / 3)
        self.assertAlmostEqual(result.chord_m, 0.2)
        for root, tip in ((0.4, -0.1), (0, 0)):
            bad = wing(mac=None, sections=section(1, 0, 0.4) + section(1, root, tip))
            with self.subTest((root, tip)), self.assertRaisesRegex(ValueError, "Tip_Chord"):
                vsp.read_wings(document(bad), "bad.vsp3", "m")

    def test_invalid_missing_duplicate_or_unsupported_geometry_is_refused(self):
        invalid = [
            b"<",
            document(""),
            document(wing(), 6),
            document(wing() + wing()),
            document(wing(area=float("nan"))),
            document(wing(span=-1)),
            document(wing(mac=0)),
            document(wing().replace("<TotalArea ", '<TotalArea Value="2"/><TotalArea ')),
            document(wing().replace("<Name>Study</Name>", "")),
            document(wing().replace("Wing</TypeName>", "Pod</TypeName>")),
        ]
        for raw in invalid:
            with self.subTest(raw), self.assertRaises(ValueError):
                vsp.read_wings(raw, "bad.vsp3", "m")
        for unit in ("", "auto", "lbs", None):
            with self.assertRaises(ValueError):
                vsp.read_wings(document(wing()), "a.vsp3", unit)

    def test_no_dtd_entities_external_resources_or_unbounded_trees(self):
        dtd = b'<!DOCTYPE Vsp_Geometry [<!ENTITY size "2">]>'
        external = b'<!DOCTYPE Vsp_Geometry SYSTEM "file:///unused">'
        for raw in (
            dtd + document(wing()),
            external + document(wing()),
            (dtd + document(wing())).decode().encode("utf-16"),
            document("<nested>" * 128 + "</nested>" * 128 + wing()),
        ):
            with self.assertRaises(ValueError):
                vsp.read_wings(raw, "bad.vsp3", "m")
        with patch.object(vsp, "MAX_XML_BYTES", 10), self.assertRaises(ValueError):
            vsp.read_wings(document(wing()), "large.vsp3", "m")
        with patch.object(vsp, "MAX_ELEMENTS", 8), self.assertRaises(ValueError):
            vsp.read_wings(document(wing()), "many.vsp3", "m")

    def test_mass_has_its_own_hash_and_retains_the_original_coordinate_frame(self):
        mass = vsp.read_mass_properties(report(), "sample_MassProps.txt", "mm", "g")
        self.assertEqual(mass.mass_kg, 3.5)
        self.assertEqual((mass.cg_x_m, mass.cg_y_m, mass.cg_z_m), (-0.2, 0.01, 0))
        self.assertEqual(mass.source_sha256, hashlib.sha256(report()).hexdigest())
        for bad in (
            report(0),
            report(-1),
            report("inf"),
            report() + report(),
            b"WARNING: open mesh\n" + report(),
            report().replace(b"Totals 3500", b"Totals 35"),
            report().replace(b"1.0e+1", b"NaN"),
            report().split(b"Totals")[0],
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                vsp.read_mass_properties(bad, "m.txt", "mm", "g")
        with self.assertRaises(ValueError):
            vsp.read_mass_properties(report(), "m.txt", "mm", "")

    def test_round_trip_checks_the_saved_reference_without_source_files(self):
        data = document(wing(area=400000, span=2000, mac=220))
        (ref,) = vsp.read_wings(data, "test.vsp3", "mm")
        mass = vsp.read_mass_properties(report(), "m.txt", "mm", "g")
        ref = replace(ref, mass=mass, apply_mass=True)
        payload = json.loads(json.dumps(vsp.encode(ref), allow_nan=False))
        self.assertEqual(vsp.decode(payload), ref)
        self.assertIsNone(vsp.decode(vsp.encode(None)))
        for bad in (
            dict(payload, span_m=False),
            dict(payload, area_m2="4"),
            dict(payload, span_m="2"),
            dict(payload, source_sha256="bad"),
            dict(payload, mass=None),
            dict(payload, apply_mass=1),
            dict(payload, foo=0),
            dict(payload, length_unit="ft"),
            dict(payload, mass=dict(payload["mass"], mass_kg=-1)),
        ):
            with self.subTest(bad), self.assertRaises(ValueError):
                vsp.decode(bad)


class PanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.panel = AeroLabPanel()
        self.addCleanup(self.panel.deleteLater)
        self.addCleanup(self.panel.close)
        self.panel.show()
        self.app.processEvents()

    def test_preview_requires_units_selection_and_confirmation_before_mapping(self):
        start = self.panel.case()
        raw = document(wing("A") + wing("B", 0.66, 3, 0.27))
        dialog = ui.ImportDialog(self.panel, raw, "input.vsp3")
        self.assertFalse(dialog.apply.isEnabled())
        self.assertEqual((dialog.wings.isHidden(), dialog.preview.isHidden()), (True, True))
        dialog.length.setCurrentText("m")
        self.assertFalse(dialog.apply.isEnabled())
        self.assertEqual((dialog.wings.isHidden(), dialog.preview.isHidden()), (False, False))
        self.assertIn("Select a wing", dialog.preview.text())
        dialog.wings.setCurrentIndex(2)
        self.assertTrue(dialog.apply.isEnabled())
        self.assertFalse(dialog.preview.isHidden())
        self.assertIn("0.220", dialog.preview.text())
        self.assertEqual(start, self.panel.case())
        dialog.reject()
        self.assertEqual(start, self.panel.case())

    def preview(self, area, span):
        raw = document(wing(area=area, span=span, mac=None))
        dialog = ui.ImportDialog(self.panel, raw, "wing.vsp3")
        self.addCleanup(dialog.deleteLater)
        dialog.length.setCurrentText("m")
        return dialog

    def test_a_wing_that_only_the_rounding_puts_out_of_range_says_so(self):
        for aspect_ratio, rounded in ((4, "0.354"), (25, "0.141")):
            with self.subTest(aspect_ratio):
                dialog = self.preview(0.5, sqrt(0.5 * aspect_ratio))
                self.assertFalse(dialog.apply.isEnabled())
                self.assertIn(
                    f"Studio rounds the area to 0.500 m² and the chord to {rounded} m.",
                    dialog.preview.text(),
                )
        self.assertNotIn("rounds", self.preview(0.48, 1.2).preview.text())  # aspect ratio 3

    def test_the_guide_states_the_aspect_ratios_that_can_be_applied(self):
        low, high = aero_lab.ASPECT_RATIO_RANGE
        self.assertIn(
            f"outside the wing study's {low}–{high}", self.preview(0.48, 1.2).preview.text()
        )
        guide = Path(__file__).parents[1] / "docs" / "openvsp-geometry.md"
        self.assertIn(f"aspect ratios of {low} to {high}", guide.read_text(encoding="utf-8"))

    def test_the_controls_for_a_mass_report_are_there_only_with_a_report(self):
        dialog = self.preview(0.4, 2)
        controls = dialog.mass_unit, dialog.remove, dialog.use_mass
        for loaded in (False, True, False):
            dialog.set_mass(*((report(), "report.txt") if loaded else (None, None)))
            self.assertEqual("report.txt" in dialog.mass_row.hint.text(), loaded)
            for control in controls:
                with self.subTest(control=type(control).__name__, loaded=loaded):
                    self.assertEqual(
                        (control.isEnabled(), control.isHidden()), (loaded, not loaded)
                    )

    def test_the_evidence_names_the_file_and_the_wing_also_when_it_cannot_be_applied(self):
        for area, applies in ((0.4, True), (40, False)):
            with self.subTest(area):
                dialog = self.preview(area, 2)
                self.assertEqual(dialog.apply.isEnabled(), applies)
                self.assertIn("wing.vsp3 (m) · SHA-256", dialog.evidence.text())
                self.assertNotIn("SHA-256", dialog.preview.text())
                self.assertFalse(dialog.evidence.isHidden())
        dialog.length.setCurrentIndex(0)
        self.assertEqual((dialog.evidence.text(), dialog.evidence.isHidden()), ("", True))

    def test_mass_can_be_applied_or_retained_only_as_a_reference(self):
        start = self.panel.case()
        raw = document(wing(area=600000, span=3000, mac=250))
        dialog = ui.ImportDialog(self.panel, raw, "input.vsp3")
        dialog.length.setCurrentText("mm")
        dialog.set_mass(report(5000), "report.txt")
        self.assertFalse(dialog.apply.isEnabled())
        dialog.mass_unit.setCurrentText("g")
        self.assertFalse(dialog.reference.apply_mass)
        dialog.use_mass.setChecked(True)
        self.assertIn("5.00", dialog.preview.text())
        self.assertEqual(start, self.panel.case())
        ui.apply_reference(self.panel, dialog.reference)
        case = self.panel.case()
        self.assertEqual((case.chord_m, case.area_m2, case.mass_kg), (0.2, 0.6, 5))
        self.assertEqual(case.speed_m_s, start.speed_m_s)
        self.assertIn("CG", self.panel.vsp_note.text())
        self.panel.vsp_clear.click()
        self.assertIsNone(self.panel.vsp_geometry)
        self.assertEqual(self.panel.case(), case)

    def test_menu_path_discards_cancel_and_refuses_clipping(self):
        start = self.panel.case()
        with patch.object(QFileDialog, "getOpenFileName", return_value=("", "")):
            ui.import_geometry(self.panel)
        dialog = ui.ImportDialog(self.panel, document(wing(area=200, span=40, mac=5)), "large.vsp3")
        dialog.length.setCurrentText("m")
        self.assertFalse(dialog.apply.isEnabled())
        self.assertEqual(self.panel.case(), start)
        with (
            patch.object(QFileDialog, "getOpenFileName", return_value=("test.vsp3", "")),
            patch.object(ui, "_read", return_value=document(wing(area=0.6, span=2, mac=0.35))),
            patch.object(
                ui.ImportDialog,
                "exec",
                lambda d: (d.length.setCurrentText("m"), QDialog.Accepted)[1],
            ),
        ):
            ui.import_geometry(self.panel)
        self.assertEqual(self.panel.case().area_m2, 0.6)
        self.assertEqual(self.panel.case().mass_kg, start.mass_kg)
