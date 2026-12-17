"""A planned survey mission as a QGroundControl plan, and its wind and faults as ArduPilot SITL parameters (5.3).

A planning aid, not a flight-ready mission. plan_json() writes the planned lines of a
survey_mission.MissionPlan as a QGroundControl .plan file for an ArduPilot fixed-wing aircraft, and
sitl_wind_parameters() writes the case's steady wind as ArduPilot SITL parameters. Open the plan in
QGroundControl, add a takeoff and a landing, and check every altitude against the terrain and the airspace
before any flight. The guide is docs/survey-missions.md; it has the steps for QGroundControl 5.1.5, in which
exported plans were opened, completed, uploaded and flown in SITL on 2026-12-17.

What is exported. A MAV_CMD_NAV_WAYPOINT at each line's run-in start and another at its run-out end, line
by line in the plan's flight order, so the aircraft flies each line from its run-in start to its run-out
end. Nothing else: no takeoff, landing, return to launch, camera trigger or speed change, and none of
Studio's turns. The autopilot flies its own turns between the lines, so its turns, track and coverage will
differ from Studio's simulated flight.

Positions. A waypoint's across and along in the mission frame (survey_mission's module docstring) are
turned by the line heading into metres east and north of the anchor, the plan's origin at the area's
start-left corner, and placed by measured_import.lat_lon(), the exact inverse of east_north() on the
anchor's local plane. compare_log() places a log's fixes with east_north() and undoes the same turn, so it
puts each waypoint back on its line.

Altitude. Every waypoint is at the plan's height above ground, as an altitude relative to home
(MAV_FRAME_GLOBAL_RELATIVE_ALT), with the planned home at the anchor. That equals the height above ground
only over flat ground at the height of home: Studio's model has no terrain. ArduPlane does not take its home
from the plan: it keeps its own home as mission item 0 and normally sets it where the aircraft arms, and it
measures the relative altitudes from there. A SITL run must therefore start at the anchor
(sim_vehicle.py --custom-location=LAT,LON,ALT,HEADING, in degrees, m above sea level and degrees true);
otherwise it starts at its default location, which may be far from the anchor and the waypoints.

Speed. cruiseSpeed is the case's true airspeed, in m/s. QGroundControl uses it only to estimate mission
times; it does not command a speed. Opening the plan also stores it as the user's offline editing cruise
speed and, with no vehicle connected, sets the offline editing firmware and vehicle class to ArduPilot fixed
wing. No MAV_CMD_DO_CHANGE_SPEED is written: ArduPlane uses an airspeed from it in place of
AIRSPEED_CRUISE, an indicated airspeed, and only between AIRSPEED_MIN and AIRSPEED_MAX, while Studio's
airspeed is a true airspeed. So the aircraft flies at its own AIRSPEED_CRUISE.

SITL wind. survey.py's winds point toward east and north, in m/s. SITL's SIM_WIND_DIR is the direction the
wind blows from, in degrees true, and its wind moves the air at -SIM_WIND_SPD (cos dir, sin dir) north and
east. So SIM_WIND_SPD = hypot(east, north) and SIM_WIND_DIR = atan2(-east, -north) in degrees, from 0 up to
360. SIM_WIND_T = 1 keeps the wind the same at every height, as in Studio, instead of the default
square-root profile that weakens it below SIM_WIND_T_ALT (60 m by default). SIM_WIND_TURB = 0,
SIM_WIND_DIR_Z = 0 and SIM_THML_SCENARI = 0 leave no turbulence, no vertical wind and no thermals. SITL
holds the wind at zero for its first 5 s and then eases it in with the time constant SIM_WIND_TC (5 s by
default). A wind that changes with time (Variable wind) or with position (Sheared crosswind) is refused:
SITL's parameters give one speed and direction, varied only with height and by random turbulence. The file
is read as parameter defaults: its path must hold no comma, and a value SITL has stored wins unless the
stored parameters are wiped (sim_vehicle.py -w).

SITL faults. sitl_fault_files() writes one small parameter file per fault, to load in flight, and one that
ends them all. Studio's own survey model has no faults: the files let a person try the exported mission with
one in the simulator. SIM_ENGINE_FAIL is a mask of servo outputs whose pulse above 1000 us is multiplied by
SIM_ENGINE_MUL; 4 is output 3, ArduPlane's default throttle and the one SITL's plane turns into thrust. The
multiplier is written before the mask, so the fault starts at its own size. A positive SIM_ARSPD_FAIL
replaces the equivalent airspeed that the sensor sees, in m/s: its description says 0 or 1, but the code uses
the value as the airspeed, and so do ArduPilot's tests. SIM_GPS1_ENABLE 0 leaves the first receiver
without a fix, and SIM_RC_FAIL 1 stops the radio control pulses. ArduPilot's own flight tests start and end
the last three in the same way. MAVProxy's "param load" reads a name and a value per line, drops what
follows a #, and skips a parameter that the vehicle does not have, so the files do nothing on a real
autopilot, which has no SIM_ parameters. A value set in flight is stored: the fault is still there after a
restart until the clearing file is loaded or the parameters are wiped.

Sources, each at the release named, with line numbers at that release:
- QGroundControl v5.1.5 (commit 3a67d31f), github.com/mavlink/qgroundcontrol, the latest stable release on
  2026-12-15. docs/en/qgc-dev-guide/file_formats/plan.md, the Plan File Format guide: lines 30-38 (the
  plan's keys) and 83-93 (the mission's). In src/: MissionManager/PlanMasterController.h lines 119-123 and
  .cc lines 380-412 (fileType "Plan", version 1; the loader requires mission, geoFence and rallyPoints,
  although the guide marks the last two optional); Utilities/Parsing/Json/JsonParsing.cc lines 134-141
  (null reads as NaN), 198-199 and 328-342 (groundStation: any string); MissionManager/MissionController.h
  lines 458-467 and .cc lines 589-652 (mission version 2; plannedHomePosition, items and firmwareType
  required; cruiseSpeed and hoverSpeed optional and stored as the user's offline editing speeds, and
  firmwareType and vehicleType stored as the offline editing firmware and vehicle class when no vehicle is
  connected, lines 609-636; so hoverSpeed, a multirotor speed, is left out although the guide lists it as
  required; items numbered from
  1, home being 0); MissionManager/MissionItem.cc lines 134-143 and 238-299 and SimpleMissionItem.cc lines
  245-319 (a SimpleItem's keys); QmlControls/QGroundControlQmlGlobal.h lines 53-61 (AltitudeFrameRelative =
  1); MissionManager/GeoFenceController.h lines 118-123 and .cc lines 107-132, RallyPointController.h lines
  69-71 and .cc lines 69-94 (version 2); Utilities/Geo/Formats/GeoJsonHelper.cc lines 249-281 ([latitude,
  longitude, altitude]); MissionManager/MissionSettings.FactMetaData.json lines 7-12 and
  MissionSettingsItem.cc lines 28-29 and 227-233 (the planned home's altitude, in m, defaults to 0 and is
  replaced from terrain data); Settings/App.SettingsGroup.json lines 46-57 (the cruise speed estimates
  mission times and does not change the flight speed); Settings/AppSettings.h line 101 (the extension
  "plan"); MissionManager/MavCmdInfoCommon.json lines 28-69 (a waypoint's hold, acceptance radius, pass
  radius and yaw default to 0, 0, 0 and NaN). QGroundControl's editor shows none of the four for an ArduPilot
  plane: MissionCommandTree.cc lines 99-115 and MissionCommandUIInfo.cc lines 177-182 join the lists of hidden
  parameters in MavCmdInfoFixedWing.json and in FirmwarePlugin/APM/APM-MavCmdInfoCommon.json and
  APM-MavCmdInfoFixedWing.json (line 10 of each).
- MAVLink, github.com/mavlink/mavlink at c409cf690454db6d3e004bd14173bc6c7ff1e0ff, the commit QGroundControl
  v5.1.5 builds with (cmake/CustomOptions.cmake lines 123-126). message_definitions/v1.0/minimal.xml line 16
  (MAV_AUTOPILOT_ARDUPILOTMEGA = 3) and line 76 (MAV_TYPE_FIXED_WING = 1); common.xml line 238
  (MAV_FRAME_GLOBAL_RELATIVE_ALT = 3, altitude relative to home) and lines 1134-1143 (MAV_CMD_NAV_WAYPOINT =
  16 and its parameters). ArduPilot Plane-4.7.3's own MAVLink, github.com/ArduPilot/mavlink at 288b907c,
  has the same values (minimal.xml lines 16 and 76, common.xml lines 238 and 1009).
- ArduPilot Plane-4.7.3 (commit d9c5097c), github.com/ArduPilot/ardupilot, the ArduPlane-stable release on
  2026-12-15. libraries/SITL/SITL.cpp lines 83-108, 292-314 and 535-538 (SIM_WIND_SPD in m/s, SIM_WIND_DIR
  in degrees true the wind comes from, SIM_WIND_TURB, SIM_WIND_TC, SIM_WIND_DIR_Z, SIM_WIND_T 0 square law,
  1 none or 2 linear, SIM_WIND_T_ALT, SIM_THML_SCENARI) and SITL.h lines 407-411; ArduPlane/Parameters.cpp
  line 897 (the SIM_ prefix) and lines 281-286 (AIRSPEED_CRUISE is an indicated airspeed);
  libraries/AP_HAL/SIMState.cpp lines 286-344 (the 5 s delay, SIM_WIND_TC and the profile by height above
  ground); libraries/SITL/SIM_Aircraft.cpp lines 888-917 (the wind vector) and 1241-1256 (no thermals in
  scenario 0); libraries/AP_Param/AP_Param.cpp lines 2270-2312 (a parameter line: # starts a comment, a
  name and a value split by a space, comma, = or tab, names of up to AP_MAX_NAME_SIZE = 16 characters,
  AP_Param.h line 37), lines 2358-2359 with libraries/AP_Filesystem/AP_Filesystem.cpp lines 345-380 (a
  line is read 99 bytes at a time, so a longer line splits and its rest is read as a parameter line),
  line 2392 (a value in the file does not replace a stored one) and lines 2406-2460 (the defaults path is
  split at commas); Tools/autotest/sim_vehicle.py lines 815-826 and 1324-1328 (--add-param-file joins the
  files with commas, so a path with a comma cannot be loaded), 844-845 (.parm files) and 1262-1264 (-w
  wipes the stored parameters); ArduPlane/commands_logic.cpp lines 634-690 (with acceptance radius 0, WP_RADIUS
  and the turn decide when a waypoint is reached) and 971-984 (an airspeed from DO_CHANGE_SPEED is used only
  between AIRSPEED_MIN and AIRSPEED_MAX); libraries/AP_Mission/AP_Mission.cpp lines 1085-1100 (ArduPlane
  reads a waypoint's acceptance and pass radius from param2 and param3, not param1), lines 522-537 and
  716-748 (an uploaded mission item 0 does not replace home) and 998-1011 (item 0 is the AHRS home);
  ArduPlane/AP_Arming_Plane.cpp lines 284-300 with ArduPlane/commands.cpp lines 120-157 (arming sets home to
  the aircraft's position unless home is locked); Tools/autotest/sim_vehicle.py lines 1250-1253 and
  1567-1569 with libraries/AP_HAL/SITL/SITL_cmdline.cpp lines 696-747 and libraries/AP_Common/Location.cpp
  lines 128-145 (--custom-location LAT,LON,ALT,HEADING: degrees, metres above sea level, degrees).
  Faults: libraries/SITL/SITL.cpp lines 78-82 (SIM_ENGINE_MUL), 141-146 (SIM_RC_FAIL), 251-255
  (SIM_ENGINE_FAIL), 618 and 725 (the prefixes ARSPD_ and GPS1_); libraries/AP_HAL_SITL/SITL_State.cpp lines
  304-317 (the mask and the multiplier); libraries/SITL/SIM_Plane.cpp line 450 and ArduPlane/Parameters.cpp
  line 1349 (the throttle is output 3); libraries/SITL/SITL_Airspeed.cpp lines 20-25 with
  libraries/AP_HAL_SITL/sitl_airspeed.cpp lines 33-45 (the reading that replaces the airspeed);
  libraries/SITL/SIM_GPS.cpp lines 42, 177-179 and 508 (no fix without ENABLE, which is 1 by default);
  libraries/AP_RCProtocol/AP_RCProtocol_UDP.cpp lines 89-91 (no pulses); libraries/GCS_MAVLink/GCS_Param.cpp
  line 318 (a value set by MAVLink is stored); Tools/autotest/arduplane.py lines 190-206, 1232-1250 and
  3676-3688 (ArduPilot's own tests of lost GPS, radio control and airspeed).
- MAVProxy v1.8.75, github.com/ArduPilot/MAVProxy, MAVProxy/modules/mavproxy_param.py lines 770-778, and
  pymavlink v2.4.50, github.com/ArduPilot/pymavlink, mavparm.py lines 93-141 (param load).
"""

import json
from math import atan2, cos, degrees, hypot, radians, sin
from pathlib import Path

from .measured_import import lat_lon
from .survey import WINDS, wind_mps
from .survey_mission import MissionPlan, check_anchor

# QGroundControl v5.1.5 plan file (sources in the module docstring).
PLAN_FILE_TYPE = "Plan"  # PlanMasterController.h line 120
PLAN_FILE_VERSION = 1  # PlanMasterController.h line 119
MISSION_VERSION = 2  # MissionController.h line 467
GEOFENCE_VERSION = 2  # GeoFenceController.h line 118
RALLY_POINTS_VERSION = 2  # RallyPointController.h line 69
GROUND_STATION = (
    "AeroSystems Studio"  # the program that wrote the file; QGroundControl accepts any name
)
ALTITUDE_FRAME_RELATIVE = (
    1  # QGroundControlQmlGlobal::AltitudeFrameRelative, QGroundControlQmlGlobal.h line 55
)
# MAVLink at c409cf69 (sources in the module docstring).
MAV_AUTOPILOT_ARDUPILOTMEGA = 3  # minimal.xml line 16
MAV_TYPE_FIXED_WING = 1  # minimal.xml line 76
MAV_FRAME_GLOBAL_RELATIVE_ALT = 3  # common.xml line 238
MAV_CMD_NAV_WAYPOINT = 16  # common.xml line 1134
# ArduPilot Plane-4.7.3 SITL (sources in the module docstring).
SITL_SUFFIX = (
    "-sitl-wind.parm"  # written beside the plan; .parm as sim_vehicle.py's own parameter files
)
SITL_WIND_PROFILE_NONE = 1  # SIM_WIND_T: 0 square law, 1 none, 2 linear (SITL.cpp line 301)
SITL_FAULT_PREFIX = "sitl-fault-"
SITL_CLEAR_FAULTS = SITL_FAULT_PREFIX + "clear.parm"
SITL_THROTTLE_MASK = (
    1 << 2
)  # SIM_ENGINE_FAIL counts servo outputs from bit 0: output 3 is the throttle
STEADY_WINDS = (
    "Calm",
    "Steady crosswind",
)  # survey.py's winds that are the same at every time and place
_CHANGES = {
    "Variable wind": "changes with time",
    "Sheared crosswind": "changes with east position across the area",
}


def _line_ends(plan, anchor):
    """Latitude and longitude (degrees) of each line's run-in start and run-out end, in flight order."""
    psi = radians(plan.case.line_heading_deg)
    c, s = cos(psi), sin(psi)
    reach = plan.capture_margin_m + plan.run_in_m
    near, far = -reach, plan.case.area_length_m + reach
    for line in plan.lines:
        across = line.across_m
        for along in (near, far) if line.outbound else (far, near):
            # The inverse of plan_frame()'s turn: east and north of the anchor, in m.
            yield lat_lon(anchor[0], anchor[1], across * c + along * s, along * c - across * s)


def qgc_plan(plan: MissionPlan, anchor) -> dict:
    """The planned lines as a QGroundControl plan: a waypoint at each line's run-in start and run-out end.

    anchor: the plan's origin, the area's start-left corner, as (latitude, longitude) in degrees."""
    anchor = check_anchor(anchor)
    height = float(plan.case.height_above_ground_m)  # m above home
    items = [
        {
            "AMSLAltAboveTerrain": None,  # not known: QGroundControl reads null as not set
            "Altitude": height,
            "AltitudeMode": ALTITUDE_FRAME_RELATIVE,
            "autoContinue": True,
            "command": MAV_CMD_NAV_WAYPOINT,
            "doJumpId": number,
            "frame": MAV_FRAME_GLOBAL_RELATIVE_ALT,
            # Hold (s, ignored by a fixed wing), acceptance radius (m) and pass radius (m) 0: ArduPlane's own
            # WP_RADIUS and turns. Yaw null (NaN): unchanged. Then latitude, longitude (degrees) and altitude (m).
            "params": [0, 0, 0, None, lat, lon, height],
            "type": "SimpleItem",
        }
        for number, (lat, lon) in enumerate(_line_ends(plan, anchor), start=1)
    ]
    return {
        "fileType": PLAN_FILE_TYPE,
        "geoFence": {"circles": [], "polygons": [], "version": GEOFENCE_VERSION},
        "groundStation": GROUND_STATION,
        "mission": {
            "cruiseSpeed": float(
                plan.case.airspeed_mps
            ),  # m/s, true airspeed: QGroundControl's time estimate
            "firmwareType": MAV_AUTOPILOT_ARDUPILOTMEGA,
            "globalPlanAltitudeMode": ALTITUDE_FRAME_RELATIVE,
            "items": items,
            "plannedHomePosition": [
                anchor[0],
                anchor[1],
                0.0,
            ],  # degrees, degrees, m above sea level: unknown
            "vehicleType": MAV_TYPE_FIXED_WING,
            "version": MISSION_VERSION,
        },
        "rallyPoints": {"points": [], "version": RALLY_POINTS_VERSION},
        "version": PLAN_FILE_VERSION,
    }


def plan_json(plan: MissionPlan, anchor) -> str:
    """The QGroundControl plan file's text: strict JSON with its keys sorted, as QGroundControl saves them."""
    return json.dumps(qgc_plan(plan, anchor), indent=4, sort_keys=True, allow_nan=False) + "\n"


def wind_from(east_mps, north_mps):
    """SITL's wind speed (m/s) and the direction it blows from (degrees true, 0 up to 360) for a wind toward
    east and north (m/s). No wind has no direction: 0."""
    speed = hypot(east_mps, north_mps)
    if speed == 0:
        return 0.0, 0.0
    direction = degrees(atan2(-east_mps, -north_mps)) % 360
    return speed, 0.0 if direction >= 360 else direction


def sitl_wind(wind):
    """ArduPilot SITL parameters, as (name, value) pairs, that make SITL's wind Studio's at every height.

    A wind that changes with time or place is refused with the reason."""
    if wind not in WINDS:
        raise ValueError(f"Unknown wind field: {wind!r}.")
    if wind not in STEADY_WINDS:
        raise ValueError(
            f"The {wind} {_CHANGES.get(wind, 'is not steady')}, which ArduPilot SITL cannot represent: SIM_WIND_SPD "
            "and SIM_WIND_DIR set one wind speed and direction, the same at every place and time, varied only "
            "with height above ground (SIM_WIND_T) and by random turbulence (SIM_WIND_TURB). Choose Calm or "
            "Steady crosswind to export SITL wind parameters."
        )
    speed, direction = wind_from(*wind_mps(wind, 0.0, 0.0))
    return (
        ("SIM_WIND_SPD", speed),
        ("SIM_WIND_DIR", direction),
        ("SIM_WIND_DIR_Z", 0.0),
        ("SIM_WIND_T", SITL_WIND_PROFILE_NONE),
        ("SIM_WIND_TURB", 0.0),
        ("SIM_THML_SCENARI", 0),
    )


def _number(value):
    """A parameter value with up to six decimals and no trailing zeros, as SITL's strtof reads it."""
    text = f"{value:.6f}".rstrip("0").rstrip(".")
    return "0" if text in ("", "-0") else text


def sitl_wind_parameters(case) -> str:
    """The case's steady wind as an ArduPilot SITL parameter file, with the units in its comment lines."""
    parameters = sitl_wind(case.wind)
    east, north = wind_mps(case.wind, 0.0, 0.0)
    lines = (
        "# ArduPilot SITL wind for a survey mission, written by AeroSystems Studio.",
        f"# Studio's {case.wind}: {_number(east)} m/s toward east, {_number(north)} m/s toward north.",
        "# SIM_WIND_SPD: wind speed in m/s.",
        "# SIM_WIND_DIR: the direction the wind blows from, in degrees true, clockwise from north.",
        "# SIM_WIND_DIR_Z 0: no vertical wind (degrees above horizontal).",
        "# SIM_WIND_T 1: the same wind at every height. SIM_WIND_TURB 0: no turbulence (m/s).",
        "# SIM_THML_SCENARI 0: no thermals.",
        "# SITL holds the wind at zero for 5 s, then eases it in with time constant SIM_WIND_TC (s).",
        "# Load it with sim_vehicle.py -v ArduPlane --add-param-file=FILE -w, from a path with no comma.",
        "# Without -w (wipe EEPROM), a value SITL has already stored wins over the value in this file.",
        "# Start SITL at the plan's anchor with --custom-location=LAT,LON,ALT,HEADING: latitude and",
        "# longitude in degrees, ground height in m above sea level, heading in degrees true. Its home,",
        "# where it arms, is what the plan's altitudes are relative to.",
        *(f"{name} {_number(value)}" for name, value in parameters),
    )
    return "\n".join(lines) + "\n"


def sitl_file_name(plan_path):
    """The SITL wind file beside a plan file: the plan's name with SITL_SUFFIX for its extension."""
    path = Path(plan_path)
    return path.with_name(path.stem + SITL_SUFFIX)


def sitl_faults(case):
    """ArduPilot SITL faults to load in flight: (name, what happens, parameters in the order to set them) each.

    The last entry, "clear", ends them all."""
    engine = "SIM_ENGINE_MUL", "SIM_ENGINE_FAIL"
    return (
        (
            "engine-stopped",
            "The engine gives no thrust.",
            tuple(zip(engine, (0, SITL_THROTTLE_MASK))),
        ),
        (
            "half-throttle",
            "The engine gets half of the throttle that the autopilot commands.",
            tuple(zip(engine, (0.5, SITL_THROTTLE_MASK))),
        ),
        (
            "airspeed-stuck",
            f"The airspeed sensor reads {_number(case.airspeed_mps)} m/s, the plan's airspeed, at any speed.",
            (("SIM_ARSPD_FAIL", case.airspeed_mps),),
        ),
        ("gps-lost", "The satellite receiver has no position fix.", (("SIM_GPS1_ENABLE", 0),)),
        ("rc-lost", "The radio control receiver gets no signal.", (("SIM_RC_FAIL", 1),)),
        (
            "clear",
            "Every fault of these files ends.",
            (
                ("SIM_ENGINE_FAIL", 0),
                ("SIM_ENGINE_MUL", 0),
                ("SIM_ARSPD_FAIL", 0),
                ("SIM_GPS1_ENABLE", 1),
                ("SIM_RC_FAIL", 0),
            ),
        ),
    )


def sitl_fault_files(case) -> dict[str, str]:
    """The text of each fault's ArduPilot SITL parameter file, by file name."""
    files = {}
    for name, what, parameters in sitl_faults(case):
        lines = [
            "# ArduPilot SITL fault for a survey mission, written by AeroSystems Studio.",
            f"# {what}",
            "# For the simulator only. Load it in flight at MAVProxy's prompt: param load FILE",
        ]
        if SITL_FAULT_PREFIX + name + ".parm" != SITL_CLEAR_FAULTS:
            lines += [
                "# Do not load it at the start, because SITL would then take off with the fault.",
                f"# SITL stores the fault, also for its next start: {SITL_CLEAR_FAULTS} ends it.",
            ]
        if any(parameter == "SIM_ENGINE_FAIL" and value for parameter, value in parameters):
            lines.append(
                "# SIM_ENGINE_FAIL 4 is servo output 3, the throttle of SITL's plane with one engine."
            )
        files[f"{SITL_FAULT_PREFIX}{name}.parm"] = (
            "\n".join(lines + [f"{parameter} {_number(value)}" for parameter, value in parameters])
            + "\n"
        )
    return files
