"""QGroundControl plan and ArduPilot SITL wind and fault export of a planned survey mission (roadmap 5.3).

The expected keys, versions and enumeration values are written out here with their source, not taken
from the exporter's own constants, so a wrong constant fails the test:
- QGroundControl v5.1.5 (commit 3a67d31f): src/MissionManager/PlanMasterController.h lines 119-123,
  MissionController.h lines 458-467 and .cc lines 589-603, MissionItem.cc lines 238-299,
  SimpleMissionItem.cc lines 245-319, GeoFenceController.h lines 118-123, RallyPointController.h
  lines 69-71, QmlControls/QGroundControlQmlGlobal.h lines 53-61 and
  Utilities/Geo/Formats/GeoJsonHelper.cc lines 249-281.
- MAVLink message_definitions/v1.0 at c409cf69 (the commit QGroundControl v5.1.5 builds with):
  minimal.xml lines 16 and 76, common.xml lines 238 and 1134.
- ArduPilot Plane-4.7.3: libraries/SITL/SIM_Aircraft.cpp lines 888-917 (the wind vector),
  libraries/SITL/SITL.cpp lines 83-108 and 292-314 (the SIM_WIND_* parameters) and
  libraries/AP_Param/AP_Param.cpp lines 2270-2312 and 2358-2359 and libraries/AP_Filesystem/AP_Filesystem.cpp
  lines 345-380 (the parameter-file lines). Faults: libraries/AP_HAL_SITL/SITL_State.cpp lines 304-317,
  sitl_airspeed.cpp lines 33-45, libraries/SITL/SIM_GPS.cpp line 508 and
  libraries/AP_RCProtocol/AP_RCProtocol_UDP.cpp lines 89-91.
- pymavlink v2.4.50: mavparm.py lines 102-141 (the lines that MAVProxy's param load reads).
"""

import json
import re
import unittest
from dataclasses import replace
from math import cos, radians, sin

from aerostudio.measured_import import east_north, lat_lon
from aerostudio.mission_export import (
    _number,
    plan_json,
    qgc_plan,
    sitl_fault_files,
    sitl_file_name,
    sitl_wind,
    sitl_wind_parameters,
    wind_from,
)
from aerostudio.survey import WINDS, wind_mps
from aerostudio.survey_mission import MissionCase, plan_frame, plan_mission

# Five lines 121 m apart under a 171 m turn diameter: a skip-2 pattern, as in test_survey_mission.
CASE = MissionCase(
    area_width_m=600.0,
    area_length_m=400.0,
    line_heading_deg=0.0,
    height_above_ground_m=150.0,
    cross_track_fov_deg=60.0,
    sidelap_percent=30.0,
    airspeed_mps=22.0,
    max_bank_deg=30.0,
    wind="Calm",
    strategy="Line tracking",
    cruise_power_w=500.0,
    induced_drag_fraction=0.4,
)
ANCHOR = (45.0, -30.0)


def _wrap(lon_deg):
    return (lon_deg + 180) % 360 - 180


class LatLonTests(unittest.TestCase):
    """measured_import.lat_lon() is the exact inverse of east_north() on the same local plane."""

    def test_offsets_come_back_to_the_metre_and_points_to_the_degree(self):
        for lat0 in range(-80, 81, 10):
            for lon0 in (-180.0, -179.999, -30.0, 0.0, 179.999):
                for east, north in (
                    (0.0, 0.0),
                    (1234.5, -678.9),
                    (-5000.0, 3000.0),
                    (150.0, 20_000.0),
                ):
                    with self.subTest(lat0=lat0, lon0=lon0, east=east, north=north):
                        lat, lon = lat_lon(lat0, lon0, east, north)
                        self.assertTrue(-180 <= lon < 180, lon)
                        e, n = east_north(lat0, lon0, lat, lon)
                        self.assertLess(abs(e - east), 1e-6)
                        self.assertLess(abs(n - north), 1e-6)
                for dlat, dlon in ((0.01, 0.02), (-0.03, -0.004), (0.2, 0.3)):
                    with self.subTest(lat0=lat0, lon0=lon0, dlat=dlat, dlon=dlon):
                        lat, lon = lat0 + dlat, _wrap(lon0 + dlon)
                        back = lat_lon(lat0, lon0, *east_north(lat0, lon0, lat, lon))
                        self.assertLess(abs(back[0] - lat), 1e-9)
                        self.assertLess(abs(_wrap(back[1] - lon)), 1e-9)

    def test_across_the_antimeridian(self):
        east, _ = east_north(
            0.0, 179.995, 0.0, -179.995
        )  # 0.01 degrees east, as in test_measured_data
        lat, lon = lat_lon(0.0, 179.995, east, 0.0)
        self.assertEqual(lat, 0.0)
        self.assertAlmostEqual(lon, -179.995, places=9)
        lat, lon = lat_lon(-60.0, -179.999, -2000.0, 0.0)
        self.assertGreater(lon, 179.9)
        self.assertLess(abs(east_north(-60.0, -179.999, lat, lon)[0] + 2000.0), 1e-6)

    def test_poles_are_refused(self):
        for origin, offset in (
            ((90.0, 0.0), (10.0, 0.0)),
            ((-90.0, 10.0), (0.0, 10.0)),
            ((89.99, 0.0), (0.0, 5000.0)),
            ((-89.99, 0.0), (0.0, -5000.0)),
        ):
            with (
                self.subTest(origin=origin, offset=offset),
                self.assertRaisesRegex(ValueError, "pole"),
            ):
                lat_lon(*origin, *offset)


class PlanWaypointTests(unittest.TestCase):
    """Each line's run-in start and run-out end, in flight order, placed as compare_log() places a fix."""

    def test_waypoints_map_back_onto_the_planned_lines_in_flight_order(self):
        cases = (
            ("lawnmower in order", replace(CASE, sidelap_percent=0.0, max_bank_deg=60.0)),
            ("skip pattern, every 2 lines", CASE),
            ("too few lines to skip, bulb turns", replace(CASE, area_width_m=300.0)),
        )
        for pattern, case in cases:
            for heading in (0.0, 90.0, 37.0):
                for anchor in (ANCHOR, (-62.5, 179.995)):
                    with self.subTest(pattern=pattern, heading=heading, anchor=anchor):
                        plan = plan_mission(replace(case, line_heading_deg=heading))
                        self.assertEqual(plan.pattern, pattern)
                        items = json.loads(plan_json(plan, anchor))["mission"]["items"]
                        self.assertEqual(len(items), 2 * len(plan.lines))
                        reach = plan.capture_margin_m + plan.run_in_m
                        length = plan.case.area_length_m
                        for index, line in enumerate(plan.lines):
                            ends = (
                                (-reach, length + reach)
                                if line.outbound
                                else (length + reach, -reach)
                            )
                            for item, along in zip(items[2 * index : 2 * index + 2], ends):
                                lat, lon, height = item["params"][4:]
                                # compare_log() places a fix at (lat, lon) by plan_frame(): the same path back.
                                across_got, along_got = plan_frame(
                                    plan.case, anchor, (lat, lon), [0.0], [0.0]
                                )
                                self.assertLess(abs(across_got[0] - line.across_m), 1e-6)
                                self.assertLess(abs(along_got[0] - along), 1e-6)
                                self.assertEqual(height, plan.case.height_above_ground_m)
                                self.assertEqual(item["Altitude"], plan.case.height_above_ground_m)

    def test_a_line_runs_along_its_heading(self):
        plan = plan_mission(replace(CASE, line_heading_deg=37.0))
        items = qgc_plan(plan, ANCHOR)["mission"]["items"]
        for index, line in enumerate(plan.lines):
            # Both ends on the anchor's local plane: from run-in start to run-out end along the true heading flown.
            (e1, n1), (e2, n2) = (
                east_north(*ANCHOR, *items[2 * index + k]["params"][4:6]) for k in (0, 1)
            )
            self.assertAlmostEqual(
                e2 - e1, plan.line_length_m * sin(radians(line.heading_deg)), places=6
            )
            self.assertAlmostEqual(
                n2 - n1, plan.line_length_m * cos(radians(line.heading_deg)), places=6
            )

    def test_anchor_refusals(self):
        plan = plan_mission(CASE)
        for anchor, text in (
            (None, "latitude and a longitude"),
            ((91.0, 0.0), "latitude"),
            ((89.999, 0.0), "pole"),
        ):
            with self.subTest(anchor=anchor), self.assertRaisesRegex(ValueError, text):
                plan_json(plan, anchor)


class PlanStructureTests(unittest.TestCase):
    """The keys, versions and values QGroundControl v5.1.5 reads, with MAVLink's numbers."""

    def test_plan_file_keys_versions_and_enumerations(self):
        plan = plan_mission(MissionCase())
        text = plan_json(plan, ANCHOR)
        # Strict JSON: QGroundControl reads null for a NaN parameter (JsonParsing.cc lines 134-141), never NaN.
        data = json.loads(text, parse_constant=lambda name: self.fail(f"{name} in the plan file"))
        self.assertEqual(data, qgc_plan(plan, ANCHOR))
        # PlanMasterController.h lines 119-123, .cc lines 380-412; JsonParsing.cc lines 198-199 and 328-342.
        self.assertEqual(
            set(data),
            {"fileType", "version", "groundStation", "mission", "geoFence", "rallyPoints"},
        )
        self.assertEqual(data["fileType"], "Plan")
        self.assertEqual(data["version"], 1)
        self.assertIsInstance(data["groundStation"], str)
        # GeoFenceController.h lines 118-123 and .cc lines 107-132: version 2; RallyPointController.h lines 69-71.
        self.assertEqual(data["geoFence"], {"circles": [], "polygons": [], "version": 2})
        self.assertEqual(data["rallyPoints"], {"points": [], "version": 2})
        mission = data["mission"]
        # MissionController.h lines 458-467 and .cc lines 589-603; the mission object's version is 2.
        self.assertEqual(
            set(mission),
            {
                "version",
                "firmwareType",
                "vehicleType",
                "cruiseSpeed",
                "globalPlanAltitudeMode",
                "plannedHomePosition",
                "items",
            },
        )
        self.assertEqual(mission["version"], 2)
        self.assertEqual(
            mission["firmwareType"], 3
        )  # MAV_AUTOPILOT_ARDUPILOTMEGA, minimal.xml line 16
        self.assertEqual(mission["vehicleType"], 1)  # MAV_TYPE_FIXED_WING, minimal.xml line 76
        self.assertEqual(
            mission["globalPlanAltitudeMode"], 1
        )  # AltitudeFrameRelative, QGroundControlQmlGlobal.h
        self.assertEqual(
            mission["cruiseSpeed"], 25.0
        )  # the case's true airspeed, m/s: a planning estimate
        # [latitude, longitude, AMSL altitude], GeoJsonHelper.cc lines 249-281: home at the anchor.
        self.assertEqual(mission["plannedHomePosition"], [45.0, -30.0, 0.0])
        self.assertEqual(len(mission["items"]), 2 * len(plan.lines))
        for number, item in enumerate(mission["items"], start=1):
            with self.subTest(item=number):
                self.assertEqual(
                    set(item),
                    {
                        "type",
                        "command",
                        "frame",
                        "autoContinue",
                        "doJumpId",
                        "params",
                        "AltitudeMode",
                        "Altitude",
                        "AMSLAltAboveTerrain",
                    },
                )
                self.assertEqual(item["type"], "SimpleItem")
                self.assertEqual(item["command"], 16)  # MAV_CMD_NAV_WAYPOINT, common.xml line 1134
                self.assertEqual(
                    item["frame"], 3
                )  # MAV_FRAME_GLOBAL_RELATIVE_ALT, common.xml line 238
                self.assertIs(item["autoContinue"], True)
                self.assertEqual(item["doJumpId"], number)  # sequence numbers start at 1: home is 0
                self.assertEqual(len(item["params"]), 7)
                self.assertEqual(
                    item["params"][:4], [0, 0, 0, None]
                )  # hold, acceptance, pass radius, yaw (NaN)
                self.assertEqual(item["params"][6], 200.0)
                self.assertEqual(item["AltitudeMode"], 1)
                self.assertEqual(item["Altitude"], 200.0)
                self.assertIsNone(item["AMSLAltAboveTerrain"])

    def test_only_the_planned_lines_are_exported(self):
        # No takeoff (22), landing (21), return to launch (20), speed change (178) or camera item: waypoints only.
        for case in (CASE, replace(CASE, area_width_m=300.0), MissionCase()):
            commands = {
                item["command"] for item in qgc_plan(plan_mission(case), ANCHOR)["mission"]["items"]
            }
            self.assertEqual(commands, {16})


class SitlFaultTests(unittest.TestCase):
    """One parameter file per fault, as MAVProxy's param load reads it, and one that ends them all."""

    def setUp(self):
        self.files = sitl_fault_files(CASE)
        self.values = {name: self.read(text) for name, text in self.files.items()}

    def read(self, text):
        """A file's parameters in their order, read as pymavlink's MAVParmDict.load() does (mavparm.py lines 102-121)."""
        pairs = []
        for line in text.splitlines():
            line = line.split("#")[0].strip()
            if line:
                name, value = line.replace(",", " ").split()
                pairs.append((name, float(value)))
        return pairs

    def test_each_file_sets_its_own_fault(self):
        # Written out here: SIM_ENGINE_FAIL bit 2 is servo output 3 (SITL.cpp line 254), the throttle
        # (ArduPlane/Parameters.cpp line 1349), and SIM_RC_FAIL 1 is no pulses (SITL.h line 161).
        self.assertEqual(
            self.values,
            {
                "sitl-fault-engine-stopped.parm": [("SIM_ENGINE_MUL", 0), ("SIM_ENGINE_FAIL", 4)],
                "sitl-fault-half-throttle.parm": [("SIM_ENGINE_MUL", 0.5), ("SIM_ENGINE_FAIL", 4)],
                "sitl-fault-airspeed-stuck.parm": [
                    ("SIM_ARSPD_FAIL", 22)
                ],  # CASE's airspeed in m/s
                "sitl-fault-gps-lost.parm": [("SIM_GPS1_ENABLE", 0)],
                "sitl-fault-rc-lost.parm": [("SIM_RC_FAIL", 1)],
                "sitl-fault-clear.parm": [
                    ("SIM_ENGINE_FAIL", 0),
                    ("SIM_ENGINE_MUL", 0),
                    ("SIM_ARSPD_FAIL", 0),
                    ("SIM_GPS1_ENABLE", 1),
                    ("SIM_RC_FAIL", 0),
                ],
            },
        )

    def test_the_engine_faults_act_on_the_throttle_pulse_alone(self):
        def pulses(
            parameters, commanded
        ):  # SITL_State.cpp lines 304-317, for a vehicle that is not a rover
            mask, factor = (
                int(parameters.get("SIM_ENGINE_FAIL", 0)),
                parameters.get("SIM_ENGINE_MUL", 0),
            )
            return [
                (pulse - 1000) * factor + 1000 if mask & 1 << i else pulse
                for i, pulse in enumerate(commanded)
            ]

        commanded = [1500, 1480, 1700, 1520]
        for name, throttle in (
            ("engine-stopped", 1000),
            ("half-throttle", 1350),
            ("gps-lost", 1700),
            ("clear", 1700),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    pulses(dict(self.values[f"sitl-fault-{name}.parm"]), commanded),
                    [1500, 1480, throttle, 1520],
                )

    def test_the_clearing_file_ends_every_fault(self):
        healthy = {
            "SIM_ENGINE_FAIL": 0,
            "SIM_ARSPD_FAIL": 0,
            "SIM_GPS1_ENABLE": 1,
            "SIM_RC_FAIL": 0,
        }
        clear = dict(self.values["sitl-fault-clear.parm"])
        for name, pairs in self.values.items():
            with self.subTest(name=name):
                after = {**healthy, **dict(pairs)}
                self.assertEqual(
                    any(after[key] != value for key, value in healthy.items()),
                    name != "sitl-fault-clear.parm",
                )
                after.update(clear)
                self.assertEqual({key: after[key] for key in healthy}, healthy)

    def test_the_files_say_what_they_do_and_how_to_load_them(self):
        for name, text in self.files.items():
            with self.subTest(name=name):
                self.assertTrue(text.isascii())
                self.assertTrue(text.endswith("\n"))
                for (
                    line
                ) in text.splitlines():  # SITL itself can read the file too: see SitlWindTests
                    self.assertLessEqual(len(line), 98, line)
                    self.assertTrue(line.startswith("#") or "#" not in line)
                self.assertTrue(all(len(key) <= 16 for key, _ in self.values[name]))
                self.assertIn("For the simulator only.", text)
                self.assertIn("param load FILE", text)
                self.assertEqual(
                    "sitl-fault-clear.parm ends it." in text, name != "sitl-fault-clear.parm"
                )
        self.assertIn(
            "reads 22 m/s, the plan's airspeed", self.files["sitl-fault-airspeed-stuck.parm"]
        )
        slower = sitl_fault_files(replace(CASE, airspeed_mps=17.25))[
            "sitl-fault-airspeed-stuck.parm"
        ]
        self.assertEqual(self.read(slower), [("SIM_ARSPD_FAIL", 17.25)])


class SitlWindTests(unittest.TestCase):
    """Studio's wind toward east and north as ArduPilot SITL's wind speed and the direction it blows from."""

    def test_toward_east_and_north_become_speed_and_direction_from(self):
        # SIM_Aircraft.cpp lines 888-917: the air moves at -speed (cos dir, sin dir) north and east.
        for east, north, speed, direction in (
            (6.0, 0.0, 6.0, 270.0),
            (0.0, 6.0, 6.0, 180.0),
            (-1.0, 0.0, 1.0, 90.0),
            (0.0, -2.0, 2.0, 0.0),
            (-3.0, -4.0, 5.0, 36.86989764584402),
        ):
            with self.subTest(east=east, north=north):
                got_speed, got_direction = wind_from(east, north)
                self.assertAlmostEqual(got_speed, speed, places=12)
                self.assertAlmostEqual(got_direction, direction, places=9)
                self.assertTrue(0 <= got_direction < 360)
                self.assertAlmostEqual(-got_speed * cos(radians(got_direction)), north, places=12)
                self.assertAlmostEqual(-got_speed * sin(radians(got_direction)), east, places=12)
        self.assertEqual(wind_from(0.0, 0.0), (0.0, 0.0))  # no wind has no direction
        # Toward south with the slightest eastward part: a direction of -3e-299 degrees, which % 360 rounds to 360.0.
        self.assertEqual(wind_from(1e-300, -2.0), (2.0, 0.0))

    def test_steady_winds_give_sitl_parameters(self):
        self.assertEqual(
            wind_mps("Steady crosswind", 0.0, 0.0), (6.0, 0.0)
        )  # toward east, survey.py
        self.assertEqual(
            dict(sitl_wind("Steady crosswind")),
            {
                "SIM_WIND_SPD": 6.0,
                "SIM_WIND_DIR": 270.0,
                "SIM_WIND_DIR_Z": 0.0,
                "SIM_WIND_T": 1,
                "SIM_WIND_TURB": 0.0,
                "SIM_THML_SCENARI": 0,
            },
        )
        calm = dict(sitl_wind("Calm"))
        self.assertEqual(
            (calm["SIM_WIND_SPD"], calm["SIM_WIND_T"], calm["SIM_WIND_TURB"]), (0.0, 1, 0.0)
        )

    def test_parameter_file_reads_as_sitl_reads_it(self):
        text = sitl_wind_parameters(MissionCase())
        values = {}
        for line in text.splitlines():
            # AP_Param.cpp lines 2358-2359 read a line with AP_Filesystem::fgets into 99 bytes (AP_Filesystem.cpp
            # lines 345-380): a line of up to 98 characters and its end come in whole.
            self.assertLessEqual(len(line), 98, line)
            if not line or line.startswith("#"):  # lines 2272-2274: a comment starts the line
                continue
            name, value = re.split(
                r"[, =\t]+", line.strip()
            )  # line 2280: split at space, comma, = or tab
            self.assertLessEqual(len(name), 16)  # AP_MAX_NAME_SIZE, AP_Param.h line 37
            values[name] = float(value)
        self.assertEqual(
            values,
            {
                "SIM_WIND_SPD": 6.0,
                "SIM_WIND_DIR": 270.0,
                "SIM_WIND_DIR_Z": 0.0,
                "SIM_WIND_T": 1.0,
                "SIM_WIND_TURB": 0.0,
                "SIM_THML_SCENARI": 0.0,
            },
        )
        for unit in ("m/s", "degrees true", "blows from"):
            self.assertIn(unit, text)
        # The plan's waypoints are at the anchor and its altitudes relative to SITL's home, where it arms: the file
        # says how to start SITL there (sim_vehicle.py lines 1250-1253, SITL_cmdline.cpp lines 696-747).
        self.assertIn("--custom-location=LAT,LON,ALT,HEADING", text)
        self.assertIn("m above sea level", text)
        self.assertTrue(text.endswith("\n"))
        self.assertTrue(text.isascii())

    def test_parameter_values_keep_six_decimals(self):
        # SITL reads each value with strtof (AP_Param.cpp line 2301): a float, here with up to six decimals.
        for value, text in (
            (6.0, "6"),
            (270.0, "270"),
            (0.0, "0"),
            (-0.0, "0"),
            (1, "1"),
            (36.86989764584402, "36.869898"),
            (-1e-9, "0"),
            (0.5, "0.5"),
        ):
            with self.subTest(value=value):
                self.assertEqual(_number(value), text)

    def test_winds_sitl_cannot_represent_are_refused(self):
        for wind, what in (
            ("Variable wind", "changes with time"),
            ("Sheared crosswind", "changes with east position"),
        ):
            with self.subTest(wind=wind):
                with self.assertRaises(ValueError) as caught:
                    sitl_wind(wind)
                message = str(caught.exception)
                for text in (
                    wind,
                    what,
                    "SIM_WIND_SPD",
                    "SIM_WIND_DIR",
                    "Calm or Steady crosswind",
                ):
                    self.assertIn(text, message)
                with self.assertRaises(ValueError):
                    sitl_wind_parameters(replace(MissionCase(), wind=wind))
        with self.assertRaisesRegex(ValueError, "Unknown wind field: 'Gusty'"):
            sitl_wind("Gusty")
        exported = [wind for wind in WINDS if wind not in ("Variable wind", "Sheared crosswind")]
        self.assertEqual(exported, ["Calm", "Steady crosswind"])
        for wind in exported:  # steady: the same wind at every time and place
            winds = {
                wind_mps(wind, t, east) for t in (0.0, 17.0, 600.0) for east in (-900.0, 0.0, 450.0)
            }
            self.assertEqual(len(winds), 1)
            speed, direction = wind_from(*winds.pop())
            self.assertEqual(dict(sitl_wind(wind))["SIM_WIND_SPD"], speed)

    def test_the_wind_file_sits_beside_the_plan(self):
        self.assertEqual(sitl_file_name("C:/flights/survey.plan").name, "survey-sitl-wind.parm")
        self.assertEqual(
            str(sitl_file_name("/tmp/a.b/mission.plan").parent),
            str(sitl_file_name("/tmp/a.b/x").parent),
        )
        self.assertEqual(sitl_file_name("/tmp/a.b/mission").name, "mission-sitl-wind.parm")


if __name__ == "__main__":
    unittest.main()
