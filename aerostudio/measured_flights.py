"""Measured flights of documented aircraft for the flight power check (roadmap item 6.5).

Each flight brings its aircraft as the builders published it, so the endurance chain predicts the battery power without
any fit to the flight. Every input says where it comes from, and an input that nobody published is marked as
assumed. tools/measured_flights.py rebuilds the tables from the published files; docs/flight-power.md gives the results
and their limits.
"""

import csv
import hashlib
from dataclasses import dataclass, replace
from functools import lru_cache
from pathlib import Path

import numpy as np

from . import aero_lab as aero, endurance, flight_battery, flight_power, measured_import
from .drag_coefficients import DragCoefficients

DATA = Path(__file__).with_name("data") / "measured_flights"
PAPER = "Oettershagen et al., J. Field Robotics 2017"
ASL_LOG = "P. Oettershagen et al., AtlantikSolar 81-hour solar-powered flight data set, ETH Zurich, doi:10.3929/ethz-c-000787517."
X8_DATA = "NTNU's data set, doi:10.18710/NNHVBP"
X8_PAPER = "Løw-Hansen et al., CEAS Aeronautical Journal 2025"
# Inputs of a bundled aircraft that Studio has corrected since a release: their values before, and what to say of them.
# A saved experiment holds the figures of its comparison but not these inputs: aero_experiment.with_corrections().
CORRECTED = {
    "skywalker-x8": (
        {"motor_no_load_current_a": 1.6},  # assumed in 0.4.0 and 0.4.1
        "Since this file was saved, Studio has corrected the no-load current of the Skywalker X8's motor from 1.6 A to "
        "its documented 2 A, so that comparison shows new figures.",
    )
}


@dataclass(frozen=True)
class Input:
    """One input of the prediction: basis is measured, published or assumed, and source says by whom or why."""

    name: str
    value: str
    basis: str
    source: str


@dataclass(frozen=True)
class Night:
    """One night of a flight on its battery alone: a row of the flight's table, and the battery's trace."""

    number: int
    window: flight_power.Window
    trace: flight_battery.PackTrace
    battery_from: int  # the number of the night whose battery is tested on this one


@dataclass(frozen=True)
class MeasuredFlight:
    key: str
    title: str
    about: str  # what was flown and measured
    limits: tuple[str, ...]  # what the comparison cannot show
    credit: str
    case: endurance.EnduranceCase
    settings: flight_power.Settings
    log: flight_power.FlightLog | flight_power.PointTable
    inputs: tuple[Input, ...]
    nights: tuple[Night, ...] = ()  # in the order of the log's rows


def _propeller(name, label):
    """A bundled propeller table under the name that the card and the exports show."""
    table = endurance.read_uiuc_propeller((DATA / name).read_bytes(), name)
    return endurance.PropellerTable(
        label, table.advance_ratio, table.thrust_coefficient, table.power_coefficient, table.sha256
    )


def _atlantiksolar():
    """AtlantikSolar AS-2 as its paper describes it. Its own propeller has no published data."""
    span_m, chord_m, altitude_m = 5.69, 0.305, 578.0
    case = endurance.EnduranceCase(
        wing=aero.WingCase(
            altitude_m=altitude_m,
            area_m2=span_m * chord_m,
            chord_m=chord_m,
            mass_kg=6.93,
            span_efficiency=0.92,
        ),
        parasite_drag_area_m2=0.0116,
        propeller=_propeller(
            "ancf_11x10_0843od_5019.txt", "UIUC Aero-Naut CAM folding 11×10, 5,019 rpm"
        ),
        propeller_diameter_m=0.66,
        motor_kv_rpm_per_v=94.0,
        motor_no_load_current_a=0.30,
        motor_resistance_ohm=0.38,
        controller_efficiency=0.95,
        series_cells=6,
        parallel_cells=10,
    )
    inputs = (
        Input("Mass", "6.93 kg", "published", f"{PAPER}, Table 2"),
        Input("Wing", "5.69 m × 0.305 m, 1.74 m²", "published", f"{PAPER}, Table 2"),
        Input("Span efficiency", "0.92", "published", f"{PAPER}, e0 of equation 9"),
        Input(
            "Wing section",
            "E387, UIUC tunnel data",
            "assumed",
            "The aircraft's own MH139-F has no published polar",
        ),
        Input(
            "Parasite drag area",
            "0.0116 m²",
            "published",
            f"{PAPER}, equation 8: 0.074 Re^−0.2 = 0.0067 of the wing area at 8.3 m/s",
        ),
        Input(
            "Propeller",
            "0.66 m, Aero-Naut CAM 11×10 data",
            "assumed",
            "The aircraft's own 0.66 m × 0.60 m propeller has no published data. This one folds too, has the same "
            "ratio of pitch to diameter, 0.91, and was tested near the same Reynolds number",
        ),
        Input(
            "Motor and gearbox",
            "470 rpm/V through 5:1, so 94 rpm/V at the propeller",
            "published",
            f"{PAPER}, section 3.1.3",
        ),
        Input(
            "Motor losses",
            "I0 0.30 A and Rm 0.38 Ω at the propeller",
            "assumed",
            "Chosen to give the 80.6 % motor efficiency that the paper reports in level flight",
        ),
        Input("Controller efficiency", "0.95", "assumed", "The chain's default"),
        Input(
            "Avionics power",
            "6.45 W",
            "measured",
            "The 81-hour log's mean over 201 glides with the motor stopped",
        ),
    )
    return case, flight_power.Settings(avionics_power_w=6.45), inputs


def _curve():
    case, settings, inputs = _atlantiksolar()
    name = "atlantiksolar-power-curve.csv"
    return MeasuredFlight(
        "atlantiksolar-curve",
        "AtlantikSolar, speeds of 7.4 to 13.5 m/s",
        "ETH Zurich's solar-powered AtlantikSolar (5.69 m span, 6.93 kg) held its altitude while its airspeed was "
        "stepped, shortly after sunrise. Each of the 20 points is the paper's average over 200 s.",
        (
            "The points were read from Figure 13 of the paper: one pixel is 0.003 m/s and 0.04 W.",
            "The paper does not give the altitude of this flight. The 578 m of the later 81-hour flight is assumed.",
            "The propeller data and the wing section stand in for the aircraft's own, which are not published.",
        ),
        "P. Oettershagen et al., Design of small hand-launched solar-powered UAVs, Journal of Field Robotics 34(7), "
        "2017, doi:10.1002/rob.21717, Figure 13.",
        case,
        settings,
        flight_power.read_points((DATA / name).read_bytes(), name),
        (
            *inputs,
            Input("Altitude", "578 m", "assumed", "Not published; the 81-hour flight's altitude"),
        ),
    )


def _dawn():
    case, settings, inputs = _atlantiksolar()
    name = "atlantiksolar-dawn.csv"
    return MeasuredFlight(
        "atlantiksolar-dawn",
        "AtlantikSolar, dawn of the 81-hour flight",
        "In the calm dawn of 15 July 2015, the crew of the 81-hour flight stepped the airspeed from 7.9 to 9.7 m/s at "
        "a constant altitude. Each point averages 6 to 28 steady minutes.",
        (
            "Studio holds averages of the log, with ETH Zurich's permission, and not the log itself.",
            "Single minutes scatter by 3.3 to 6.5 W, so an average is known to about 1 to 3 W.",
            "The propeller data and the wing section stand in for the aircraft's own, which are not published.",
        ),
        ASL_LOG,
        case,
        settings,
        flight_power.read_points((DATA / name).read_bytes(), name),
        (
            *inputs,
            Input("Altitude and battery voltage", "in the table", "measured", "The same log"),
        ),
    )


NIGHT_SIGNALS = (
    ("airspeed", "True airspeed", "measured"),
    ("altitude", "Altitude", "measured"),
    ("battery voltage", "Battery voltage", "measured"),
    ("battery current", "Battery current", "measured"),
)
BATTERY_FROM = {1: 2, 2: 1, 3: 2}  # the night before, and for the first night the one after


def _nights():
    case, settings, inputs = _atlantiksolar()
    name = "atlantiksolar-nights.csv"
    raw = (DATA / name).read_bytes()
    sha256 = hashlib.sha256(raw).hexdigest()
    rows = np.array(
        [list(map(float, row)) for row in list(csv.reader(raw.decode("ascii").splitlines()))[1:]]
    )
    nights, scatter = [], []
    for number, battery_from in BATTERY_FROM.items():
        time, volts, amps, speed, altitude = rows[rows[:, 0] == number, 1:].T
        power = volts * amps
        climb = (altitude[-1] - altitude[0]) / (time[-1] - time[0])
        nights.append(
            Night(
                number,
                flight_power.Window(
                    int(time[0]),
                    float(speed.mean()),
                    float(altitude.mean()),
                    float(climb),
                    float(volts.mean()),
                    float(power.mean()),
                ),
                flight_battery.PackTrace(f"night {number}", sha256, time, volts, amps),
                battery_from,
            )
        )
        scatter.append(float(power.std(ddof=1)))
    order = sorted(range(len(nights)), key=lambda i: nights[i].window.airspeed_m_s)
    table = flight_power.PointTable(
        name,
        sha256,
        flight_power.AirspeedChoice("True airspeed", "measured", True),
        NIGHT_SIGNALS,
        tuple(nights[i].window for i in order),
        tuple(scatter[i] for i in order),
    )
    return MeasuredFlight(
        "atlantiksolar-nights",
        "AtlantikSolar, three nights on its battery",
        "In July 2015 the crew of the 81-hour flight kept AtlantikSolar in the air through three nights on its battery "
        "alone. Each point averages one night from 21:15 to 05:45 local time, and each night also tests how long the "
        "battery lasts.",
        (
            "The chain flies in still air. Night 1 had rising air, and the battery gave less than 8 W for 49 minutes of "
            "it, with the motor stopped. Night 3 had 9 such minutes and night 2 none.",
            "The three nights used one battery at about the same temperature, 25 to 30 °C on average, so they do not test "
            "another battery or a cold one.",
            "Studio holds one-minute averages of the log, with ETH Zurich's permission, and not the log itself.",
            "The propeller data and the wing section stand in for the aircraft's own, which are not published.",
        ),
        ASL_LOG,
        case,
        settings,
        table,
        (
            *inputs,
            Input("Altitude and battery voltage", "in the table", "measured", "The same log"),
        ),
        tuple(nights[i] for i in order),
    )


def _skywalker():
    name = "skywalker-x8.csv"
    case = endurance.EnduranceCase(
        wing=aero.WingCase(altitude_m=120.0, area_m2=0.75, chord_m=0.357, mass_kg=3.73),
        parasite_drag_area_m2=0.0,
        aircraft_polar=DragCoefficients(
            zero_lift_cd=0.0225,
            lift_factor=0.0921,
            area_m2=0.75,
            lift_range=(0.1, 0.6),
            speeds_m_s=(18.0, 21.0),
            altitude_m=0.0,
            origin="Measured in a wind tunnel",
            reference="Reinhardt, Gryte and Johansen, ICUAS 2022, Table I, without elevon deflection",
        ),
        propeller=_propeller("ntnu-cam-14x8.txt", "NTNU's fit of the Aero-Naut CAM folding 14×8"),
        propeller_diameter_m=0.3556,
        motor_kv_rpm_per_v=608.0,
        motor_no_load_current_a=2.0,  # at 8.4 V, about 5,100 rpm; the flight's motor turned at 4,878 rpm
        motor_resistance_ohm=0.017,
        controller_efficiency=0.95,
        series_cells=4,
        parallel_cells=10,
    )
    return MeasuredFlight(
        "skywalker-x8",
        "Skywalker X8 with its motor speed, 18 m/s",
        "NTNU flew a Skywalker X8 flying wing (2.1 m span, 3.73 kg) near 18 m/s on 19 November 2024. These are the 53 "
        "manoeuvres without ice, about 19 minutes, as one-second averages.",
        (
            "The clock is not the flight's: the manoeuvres follow each other, 10 s apart.",
            "Only one airspeed was held, so no airspeed can be withheld.",
            "The data set does not say what the avionics draw, so the prediction leaves it out.",
        ),
        "B. Løw-Hansen, R. Hann and M. J. Lindner, NTNU, DataverseNO 2026, doi:10.18710/NNHVBP, CC BY 4.0, averaged "
        "over one second.",
        case,
        flight_power.Settings(window_s=10),
        flight_power.read_log(measured_import.read_csv((DATA / name).read_bytes(), name)),
        (
            Input("Mass", "3.73 kg", "published", X8_DATA),
            Input("Wing", "0.75 m², chord 0.357 m", "published", X8_DATA),
            Input(
                "Drag",
                "C_D0 0.0225, K 0.0921",
                "measured",
                "Wind tunnel at 18 and 21 m/s: Reinhardt, Gryte and Johansen, ICUAS 2022, Table I. The two "
                "coefficients follow the paper's own fit within 2.3 % from C_L 0.1 to 0.6",
            ),
            Input(
                "Propeller",
                "0.3556 m, C_T and C_Q polynomials",
                "measured",
                f"Wind tunnel at 18 m/s: {X8_DATA}. Used from J 0.41 to 0.83, the range of the test",
            ),
            Input(
                "Motor",
                "608 rpm/V and Rm 0.017 Ω",
                "published",
                f"{X8_PAPER}, Table 7, from the datasheet of the Hacker A40-12S V2",
            ),
            Input(
                "Motor no-load current",
                "2 A",
                "published",
                "Hacker's 2016 catalogue, p. 10, at 8.4 V: the A40-12S V4, with the same 610 rpm/V and 0.017 Ω. "
                "0.5 A more adds 4.2 W",
            ),
            Input(
                "Controller efficiency",
                "0.95",
                "assumed",
                "The chain's default, for the Jeti SPIN Pro 66 that the paper names",
            ),
            Input("Avionics power", "0 W", "assumed", "Not published"),
        ),
    )


BUILDERS = {
    "atlantiksolar-curve": _curve,
    "atlantiksolar-dawn": _dawn,
    "atlantiksolar-nights": _nights,
    "skywalker-x8": _skywalker,
}


@lru_cache(maxsize=None)
def flight(key) -> MeasuredFlight:
    return BUILDERS[key]()


def flights() -> tuple[MeasuredFlight, ...]:
    return tuple(flight(key) for key in BUILDERS)


def before_correction(key) -> endurance.EnduranceCase:
    """The aircraft of a flight that CORRECTED lists, as Studio had it before."""
    return replace(flight(key).case, **CORRECTED[key][0])


@lru_cache(maxsize=None)
def result(key) -> flight_power.PowerCheck:
    """The flight's comparison with its published aircraft and its own settings."""
    measured = flight(key)
    return flight_power.check(measured.log, measured.case, measured.settings)


@lru_cache(maxsize=None)
def transfer(key, fitted_on) -> flight_power.PowerCheck:
    """The flight's comparison with the parasite drag area that another flight of the same aircraft fitted."""
    measured, area_m2 = flight(key), result(fitted_on).fitted_drag_area_m2
    return flight_power.check(
        measured.log, replace(measured.case, parasite_drag_area_m2=area_m2), measured.settings
    )


def errors(key, drag_from="published") -> dict[str, float | None]:
    """The statistics that the dataset registry pins, with the published drag area or the one that another flight of
    the same aircraft fitted. A percentage is of the mean measured power of the same points."""
    checked = result(key) if drag_from == "published" else transfer(key, drag_from)

    def percent(bias_w, attribute):
        powers = [
            point.measured_power_w
            for point in checked.points
            if getattr(point, attribute) is not None
        ]
        return None if bias_w is None else 100 * bias_w / (sum(powers) / len(powers))

    return {
        "flight_power_bias_percent": percent(checked.bias_w, "predicted_power_w"),
        "flight_power_withheld_rmse_w": checked.withheld_rmse_w,
        "motor_speed_power_bias_percent": percent(checked.speed_bias_w, "speed_power_w"),
    }


def batteries(measured) -> dict[int, flight_battery.FlightBattery]:
    """The battery that each night of a flight measured, by the night's number."""
    cells = measured.case.series_cells, measured.case.parallel_cells
    return {night.number: flight_battery.measure(night.trace, *cells) for night in measured.nights}


def durations(measured, checked) -> tuple[flight_battery.DurationCheck, ...]:
    """How long each night took between two states of charge, against the battery of another night at the night's own
    power and at the power that a comparison of the flight predicts. One for each night, in the order of the points."""
    cells = measured.case.series_cells, measured.case.parallel_cells
    measured_by = batteries(measured)
    return tuple(
        flight_battery.check_duration(
            night.trace, measured_by[night.battery_from], *cells, flight_power.chain_ratio((point,))
        )
        for night, point in zip(measured.nights, checked.points, strict=True)
    )


def duration_errors(night, drag_from="published") -> dict[str, float]:
    """The duration errors of one AtlantikSolar night that the dataset registry pins: of the battery alone, at the
    night's own power, and of the chain, with the drag area that errors() describes."""
    key = "atlantiksolar-nights"
    measured = flight(key)
    checked = result(key) if drag_from == "published" else transfer(key, drag_from)
    check = next(
        check
        for found, check in zip(measured.nights, durations(measured, checked))
        if found.number == night
    )
    return {
        "battery_duration_error_percent": check.error_pct,
        "chain_duration_error_percent": check.chain_error_pct,
    }
