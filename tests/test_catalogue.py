import tempfile
import unittest
from pathlib import Path

from aerostudio import model
from aerostudio import catalogue
from aerostudio.catalogue import EVIDENCE_STATUSES, UNITS, provenance


class CatalogueTests(unittest.TestCase):
    def test_evidence_for_every_numerical_field(self):
        source_count = 0
        for key, spec in model.CATALOG.items():
            with self.subTest(key=key):
                entry = provenance(key)
                self.assertEqual(set(entry.fields), set(UNITS))
                for field, info in entry.fields.items():
                    self.assertEqual(info.value, getattr(spec, field))
                    self.assertEqual(info.unit, UNITS[field])
                    self.assertTrue(info.note)
                    self.assertIn(info.status, (*EVIDENCE_STATUSES, "not applicable"))
                    if info.status in ("manufacturer", "derived"):
                        self.assertTrue(info.url.startswith("https://"))
                if entry.url:
                    source_count += 1
                    self.assertIn(entry.fields["mass_kg"].status, ("manufacturer", "derived"))
                    self.assertEqual(entry.fields["station_m"].status, "assumed")
        self.assertGreaterEqual(source_count, 15)

    def test_values_carry_no_floating_point_residue(self):
        # Review finding SC-06: the TY91's derived 14 V × 0.2 A was stored as 2.8000000000000003 W. Each value is
        # a decimal of at most 12 significant digits, as a datasheet or a typed rating gives it.
        for key in model.CATALOG:
            for field, info in provenance(key).fields.items():
                with self.subTest(key=key, field=field):
                    self.assertEqual(float(f"{info.value:.12g}"), info.value)
        self.assertEqual(model.CATALOG["trig_ty91"].power_w, 2.8)

    def test_misspelt_evidence_status_is_rejected(self):
        # Review finding SC-04: "manufactuer" used to load, and its value then skipped the source check.
        record = {
            "id": "typo",
            "name": "Typo",
            "category": "Test",
            "role": "load",
            "source": "family",
            "description": "A record with a misspelt status.",
            "fields": {"mass_kg": [1.0, "manufactuer", "Datasheet mass."]},
        }
        with self.assertRaisesRegex(
            ValueError, "typo: unknown evidence status 'manufactuer' for mass_kg"
        ):
            catalogue._assemble(record, {"family": ("Datasheet", "https://example.com/datasheet")})

    def test_generation_storage_and_zero_ratings_round_trip(self):
        source = model.make_component("victron_bluesolar_40w")
        storage = model.make_component("victron_agm_15ah")
        payload = model.make_component("sensirion_scd30")
        self.assertEqual(model.CATALOG[source.kind].role, "source")
        self.assertEqual(model.CATALOG[storage.kind].role, "storage")
        self.assertEqual(model.CATALOG[payload.kind].role, "load")
        self.assertAlmostEqual(model.effective_spec(payload).mass_kg, 0.0034)
        p = model.Project("Survey bench", [source, storage, payload])
        self.assertEqual(model.analyze(p).battery_wh, 180)
        self.assertAlmostEqual(model.analyze(p).load_w, 0.095)
        source.generation_w, storage.capacity_wh = 15, 60
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bench.json"
            model.save_project(p, path)
            self.assertEqual(model.load_project(path), p)
        source.generation_w, storage.capacity_wh = 0, 0
        self.assertAlmostEqual(model.simulate(p).samples[0].unserved_w, 0.095)

    def test_legacy_and_conditions(self):
        self.assertEqual(provenance("generator").fields["supply_w"].status, "synthetic")
        self.assertIn("maximum", provenance("noctua_nf_a6x25_flx").fields["power_w"].note)
        self.assertIn("receive", provenance("trig_ty91").fields["power_w"].note)
        camera = provenance("rpi_hq_camera").fields["power_w"]
        self.assertEqual(camera.status, "assumed")
        self.assertIn("raspberrypi.com", camera.url)
        panel = provenance("victron_bluesolar_40w").fields["supply_w"]
        self.assertIn("irradiance", panel.note)

    def test_self_powered_logger_and_cruise_alternator(self):
        logger = model.make_component("lxnav_nano4")
        alternator = model.make_component("bandc_sf401")
        self.assertFalse(logger.enabled)
        p = model.Project("Recorder bench", [alternator, logger])
        initial = model.analyze(p)
        self.assertAlmostEqual(initial.mass_kg, model.AIRFRAME_MASS_KG + 2.77 + 0.150)
        self.assertEqual((initial.supply_w, initial.load_w, initial.battery_wh), (560, 0, 0))
        p.scenario.fault, p.scenario.fault_min = "Generator outage", 0
        self.assertEqual(model.simulate(p).samples[0].supply_w, 0)
        self.assertTrue(model.make_component("recorder").enabled)
