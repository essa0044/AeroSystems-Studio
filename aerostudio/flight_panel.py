"""Qt workspace for independent JSBSim trainer experiments."""

import csv
import io
import logging

from PySide6.QtCore import (
    QIODevice,
    QObject,
    QPointF,
    QRectF,
    QRunnable,
    QSaveFile,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .flight import DT_HZ, MODEL_NAME, TRAINERS, FlightCase, FlightResult, run_flight
from . import charts
from .flight_replay import FlightReplay
from .jsbsim_export import save_aircraft
from .page import (
    Columns,
    Disclosure,
    Fields,
    Notice,
    Prose,
    in_a_row,
    rows,
    scrolling,
    sources,
    title_row,
)
from .theme import CHART, CHART_AMBER, CHART_TEAL, bearing, button, card, label, signed


class _Signals(QObject):
    finished = Signal(object)
    compared = Signal(object, object)
    failed = Signal(str)


class _FlightJob(QRunnable):
    def __init__(self, case, comparison=None):
        super().__init__()
        self.case = case
        self.comparison = comparison
        self.signals = _Signals()

    @Slot()
    def run(self):
        try:
            result = run_flight(self.case)
            if self.comparison is not None:
                other = run_flight(self.comparison)
        except (ValueError, ArithmeticError) as exc:
            self.signals.failed.emit(str(exc))
        except Exception as exc:
            logging.getLogger(__name__).exception("Trainer flight worker failed")
            self.signals.failed.emit(str(exc))
        else:
            if self.comparison is None:
                self.signals.finished.emit(result)
            else:
                self.signals.compared.emit(result, other)


# Name: (sample attribute, unit, resolution). A flat trace still spans two resolution steps.
CHANNELS = {
    "Altitude MSL (ft)": ("altitude_ft", "ft", 10),
    "Calibrated airspeed (kt)": ("airspeed_kcas", "kt", 1),
    "Pitch attitude (°)": ("pitch_deg", "°", 1),
    "Bank angle (°)": ("bank_deg", "°", 1),
    "Throttle command (%)": ("throttle", "%", 1),
    "Vertical speed (ft/min)": ("vertical_speed_fpm", "ft/min", 50),
    "Dynamic pressure (Pa)": ("dynamic_pressure_pa", "Pa", 10),
    "Angle of attack (°)": ("alpha_deg", "°", 0.25),
    "Eastward wind (kt)": ("east_wind_kt", "kt", 1),
    "Heading (° from north)": ("heading_deg", "°", 5),
    "Ground track (° from north)": ("ground_track_deg", "°", 5),
    "Sideslip (°)": ("sideslip_deg", "°", 0.25),
    "Aileron command (%)": ("aileron_cmd_norm", "%", 0.5),
}
PERCENT = {"throttle", "aileron_cmd_norm"}
DIRECTIONS = {"heading_deg", "ground_track_deg"}


def channel_values(result, attribute):
    """Plotted values of one channel: commands in percent, and directions as one continuous angle.

    A direction starts within 180 deg of north and then changes by the shorter way round, so a turn
    through north plots as a smooth line instead of jumping between 0 and 360 deg.
    """
    values = [
        getattr(row, attribute) * (100 if attribute in PERCENT else 1) for row in result.samples
    ]
    if attribute in DIRECTIONS and values:
        continuous = [(values[0] + 180) % 360 - 180]
        for value in values[1:]:
            continuous.append(continuous[-1] + (value - continuous[-1] + 180) % 360 - 180)
        values = continuous
    return values


class _Trace(QWidget):
    def __init__(self):
        super().__init__()
        self.result = None
        self.previous = None
        self.channel = next(iter(CHANNELS))
        self.sample_time = 0.0
        self.setMinimumSize(250, 190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Reference flight time series")

    def axis_titles(self):
        return "Time (s)", self.channel  # the channel names carry their units

    def paintEvent(self, event):
        painter = QPainter(self)
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        if self.result is None:
            charts.draw_message(painter, bounds, "Run a flight to plot telemetry.")
            return
        attribute, _, resolution = CHANNELS[self.channel]
        series = [(self.result, QColor(CHART_TEAL))]
        if self.previous is not None:
            series.insert(0, (self.previous, QColor(CHART_AMBER)))
        plotted = {id(result): channel_values(result, attribute) for result, _ in series}
        values = [value for result, _ in series for value in plotted[id(result)]]
        low, high = charts.padded(min(values), max(values), 0.07, minimum=2 * resolution)
        xmax = max(result.case.duration_s for result, _ in series)
        x_title, y_title = self.axis_titles()
        frame = charts.layout(
            bounds, metrics, charts.Axis(0, xmax, x_title), charts.Axis(low, high, y_title)
        )
        charts.draw_axes(painter, frame, metrics)
        for result, color in series:
            path = QPainterPath()
            for i, (row, value) in enumerate(zip(result.samples, plotted[id(result)])):
                point = frame.point(row.time_s, value)
                if i == 0:
                    path.moveTo(point)
                else:
                    path.lineTo(point)
            painter.setPen(QPen(color, 2.2))
            painter.drawPath(path)
        rect, cursor = frame.rect, frame.px(self.sample_time)
        painter.setPen(QPen(QColor(CHART.cursor), 1, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(cursor, rect.top()), QPointF(cursor, rect.bottom()))


class FlightPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.mass_kg = 0.0
        self.station_m = 0.0
        self.result: FlightResult | None = None
        self.previous = None
        self.is_comparison = False
        self.job = None
        self.comparison_queued = False
        self.first_visit = True
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scrolling(outer).addWidget(Columns(self._setup_card(), self._flight_card()), 1)
        self.channel.currentTextChanged.connect(self._plot)
        self.overlay.toggled.connect(self._plot)
        for spin in (self.altitude, self.speed, self.duration, self.wind):
            spin.valueChanged.connect(self._inputs_changed)
        for combo in (self.maneuver, self.loading):
            combo.currentIndexChanged.connect(self._inputs_changed)
        self.wings.toggled.connect(self._inputs_changed)
        self.aircraft.currentIndexChanged.connect(self._trainer_changed)
        self._inputs_changed()

    def _setup_card(self):
        """The aircraft, the experiment and what it does. The case's numbers are in a closed row."""
        frame, col = card()
        col.addWidget(label("Set up the flight", "section"))
        choices, numbers = Fields(least=215), Fields(least=130)
        self.loading_field = Fields(least=215)  # only the Cessna can carry the equipment
        self.aircraft = QComboBox()
        for profile in TRAINERS.values():
            self.aircraft.addItem(profile.name, profile.model)
        self.aircraft.setToolTip(TRAINERS[MODEL_NAME].description)
        self.maneuver = QComboBox()
        self.maneuver.addItems(["Throttle reduction", "Hold trim controls"])
        self.altitude = self._spin(2000, 6000, 4000, 250, " ft MSL")
        self.speed = self._spin(80, 105, 95, 1, " KCAS")
        self.duration = self._spin(15, 90, 40, 5, " s")
        self.wind = self._spin(0, 15, 0, 1, " kt from 270°")
        self.wind.setToolTip(
            "A steady wind from 270°, so air moving toward true east, ramps in from 5 to 10 seconds."
        )
        self.loading = QComboBox()
        self.loading.addItems(["Installed equipment", "Empty baggage station"])
        for place, name, control in (
            (choices, "Aircraft", self.aircraft),
            (choices, "Experiment", self.maneuver),
            (numbers, "Altitude", self.altitude),
            (numbers, "Airspeed", self.speed),
            (numbers, "Duration", self.duration),
            (numbers, "Wind target", self.wind),
            (self.loading_field, "Loading", self.loading),
        ):
            control.setAccessibleName(name)
            place.add(name, control)
        col.addWidget(choices)
        self.case_note = Prose()
        col.addWidget(self.case_note)
        self.problem = Notice(warning=True)  # why this case cannot run
        col.addWidget(self.problem)
        self.run_button = button("Run flight", self._start, "primary")
        self.compare = button("Compare both aircraft", self.start_comparison)
        self.compare.setToolTip(
            "Run both aircraft at 3,000 ft for 40 s in calm air. Each starts at its default "
            "cruise speed with model-standard loading and trimmed controls. "
            "At 5 s both throttle commands drop by 15 percentage points."
        )
        col.addLayout(in_a_row(self.run_button, self.compare))
        self.wings = QCheckBox("Hold wings level")
        self.wings.setToolTip(
            "A proportional-integral loop moves the ailerons to keep the bank angle at zero."
        )
        self.payload_label = Prose()
        self.model_export = button("Export JSBSim aircraft…", self._export_aircraft)
        self.model_export.setToolTip(
            "Save the selected civilian trainer and current loading, with upstream sources for "
            "its aerodynamic expressions. This does not export the flight scenario or telemetry."
        )
        col.addLayout(
            rows(
                Disclosure(
                    "Altitude, speed, wind and loading",
                    numbers,
                    self.loading_field,
                    self.payload_label,
                    self.wings,
                ),
                Disclosure(
                    "Use this aircraft in JSBSim",
                    "Save the aircraft and its loading as files for the JSBSim flight simulator.",
                    in_a_row(self.model_export),
                ),
            )
        )
        col.addStretch(1)
        return frame

    def _flight_card(self):
        """The replay and one channel of the recorded flight. The figures and the physics are in closed rows."""
        frame, col = card()
        self.replay_aircraft = QComboBox()
        self.replay_aircraft.setAccessibleName("Aircraft shown in the comparison replay")
        self.replay_aircraft.hide()
        self.replay_aircraft.currentIndexChanged.connect(self._show_comparison_replay)
        self.export = button("Export CSV…", self._export)
        self.export.hide()
        col.addLayout(title_row("Replay", self.replay_aircraft, self.export))
        self.status = Notice()
        col.addWidget(self.status)
        self.replay = FlightReplay()
        self.replay.sampled.connect(self._display_sample)
        col.addWidget(self.replay, 1)
        self.channel = QComboBox()
        self.channel.addItems(CHANNELS)
        self.channel.setAccessibleName("Flight chart channel")
        self.overlay = QCheckBox("Overlay previous run")
        self.overlay.hide()
        col.addLayout(in_a_row(self.channel, self.overlay))
        self.chart = _Trace()
        col.addWidget(self.chart, 1)
        self.stats = Prose()
        self.stats_row = Disclosure("The flight in numbers", self.stats)
        self.explanation = Prose()
        self.physics_row = Disclosure("Flight physics at this moment", self.explanation)
        self.source = label()
        self.source.setOpenExternalLinks(True)
        col.addLayout(
            rows(
                self.stats_row,
                self.physics_row,
                sources(
                    f"JSBSim trims the aircraft for level flight in the standard atmosphere. It integrates six degrees "
                    f"of freedom at {DT_HZ} Hz and records one sample per second.",
                    "The exterior and the fields are illustrative. The replay interpolates pitch, bank and true "
                    "heading between the samples, and the camera follows the recorded position with a fixed bearing. "
                    "The fields are level at sea level. The inset shows the full track in local east/north metres at "
                    "equal scale, with a heading marker.",
                    self.source,
                ),
            )
        )
        for row in (self.stats_row, self.physics_row):  # until there is a flight
            row.hide()
        return frame

    def start_experiment(self):
        self._start()

    def _trainer_changed(self):
        profile = TRAINERS[self.aircraft.currentData()]
        self.aircraft.setToolTip(profile.description)
        for spin, (low, high, default) in (
            (self.altitude, profile.altitude_ft),
            (self.speed, profile.airspeed_kcas),
        ):
            spin.setRange(low, high)
            spin.setValue(default)
        can_load = profile.baggage_pointmass is not None
        self.loading_field.setVisible(can_load)
        self.wings.setVisible(can_load)
        self.wings.setChecked(False)
        if self.is_comparison:
            self.replay_aircraft.setVisible(True)
            index = 0 if self.result.case.aircraft == profile.model else 1
            self.replay_aircraft.setCurrentIndex(index)
        elif self.result is not None and self.result.case.aircraft == profile.model:
            self._set_replay(self.result)
        else:
            self._set_replay()
        self._inputs_changed()

    def _set_replay(self, result=None):
        self.physics_row.setHidden(result is None)
        if result is None:
            self.replay.preview(self.aircraft.currentData())
        else:
            self.replay.set_result(result)

    def showEvent(self, event):
        super().showEvent(event)
        if self.first_visit:
            self.first_visit = False
            if self.mass_kg > 54:
                self.loading.setCurrentIndex(1)
            QTimer.singleShot(0, self.start_experiment)

    @staticmethod
    def _spin(low, high, value, step, suffix):
        spin = QSpinBox()
        spin.setRange(low, high)
        spin.setValue(value)
        spin.setSingleStep(step)
        spin.setSuffix(suffix)
        return spin

    def set_payload(self, mass_kg, station_m):
        self.mass_kg = float(mass_kg)
        self.station_m = float(station_m or 0)
        self._inputs_changed()

    def _case(self):
        aircraft = self.aircraft.currentData()
        return FlightCase(
            self.mass_kg if aircraft == MODEL_NAME and self.loading.currentIndex() == 0 else 0,
            self.altitude.value(),
            self.speed.value(),
            self.duration.value(),
            self.maneuver.currentIndex() == 0,
            self.wind.value(),
            wings_level=aircraft == MODEL_NAME and self.wings.isChecked(),
            aircraft=aircraft,
        )

    def _inputs_changed(self, *_):
        case = self._case()
        mapping = (
            "The Cessna carries it at its baggage station, 95 in aft of the model's datum."
            if self.loading.currentIndex() == 0
            else "The Cessna's baggage station is empty for this run."
        )
        if TRAINERS[case.aircraft].baggage_pointmass is None:
            mapping = "The JSBSim Cub has a fixed pilot and fuel load, and no place for equipment."
        self.payload_label.setText(
            f"The equipment in Configuration weighs {self.mass_kg:.1f} kg, centred at station "
            f"{self.station_m:.2f} m. {mapping}"
        )
        source_profile = TRAINERS[self.replay.view.aircraft]
        self.source.setText(
            f'<a style="color:#11675e" href="{source_profile.source}">View the {source_profile.name} model in JSBSim</a>'
        )
        self.case_note.setText(self._case_note(case))
        ready = 0 <= case.payload_kg <= 54
        self.problem.setText(
            ""
            if ready
            else "The Cessna can carry 0–54 kg here. Choose an empty baggage station under Altitude, speed, "
            "wind and loading, or remove equipment in Configuration."
        )
        idle = self.job is None
        self.run_button.setEnabled(ready and idle)
        self.model_export.setEnabled(ready and idle)
        self.compare.setEnabled(idle)
        self.aircraft.setEnabled(idle)
        if idle:
            changed = self.result is not None and self.result.case != case
            self.status.setText(
                "Inputs changed. The replay and the chart still show the last run."
                if changed
                else ""
            )

    @staticmethod
    def _case_note(case):
        """What happens during the run, including why the default case turns (review finding FS-1)."""
        note = f"Starts in trimmed level flight at {case.altitude_ft:,} ft and {case.airspeed_kcas} kt."
        if case.power_step:
            note += " At 5 s the throttle drops by 15 percentage points."
        if case.wings_level:
            note += " A wings-level hold moves the ailerons. The elevator and rudder stay at trim."
        elif case.power_step and case.aircraft == MODEL_NAME:
            note += (
                " The other controls stay at trim, which holds right aileron and some rudder against the propeller's"
                " torque. With less power the aircraft rolls and yaws into a gentle descending right turn."
            )
        else:
            note += " The other controls stay at trim."
        if case.crosswind_kt:
            return (
                note
                + f" A wind from 270° (toward the east) rises from calm to {case.crosswind_kt} kt between 5 and 10 s."
            )
        return note + " The wind is calm."

    def _start(self):
        if not self.run_button.isEnabled():
            return
        self._launch(self._case())

    def start_comparison(self):
        if self.job is not None:
            if self.job.comparison is None:
                self.comparison_queued = True
            return
        altitude = TRAINERS["J3Cub"].altitude_ft[2]
        self.altitude.setValue(altitude)
        self.speed.setValue(TRAINERS[self.aircraft.currentData()].airspeed_kcas[2])
        self.duration.setValue(40)
        self.wind.setValue(0)
        self.maneuver.setCurrentIndex(0)
        self.loading.setCurrentIndex(1)
        self.wings.setChecked(False)
        case = self._case()
        other = next(profile for model, profile in TRAINERS.items() if model != case.aircraft)
        comparison = FlightCase(
            aircraft=other.model, altitude_ft=altitude, airspeed_kcas=other.airspeed_kcas[2]
        )
        self._launch(case, comparison)

    def _run_queued_comparison(self):
        if self.comparison_queued:
            self.comparison_queued = False
            self.start_comparison()

    def _launch(self, case, comparison=None):
        if self.job is not None:
            return
        self.job = _FlightJob(case, comparison)
        self.job.signals.finished.connect(self._finished)
        self.job.signals.compared.connect(self._compared)
        self.job.signals.failed.connect(self._failed)
        self._inputs_changed()
        self.status.setText("Flying both aircraft…" if comparison else "Flying…")
        QThreadPool.globalInstance().start(self.job)

    @Slot(object)
    def _finished(self, result):
        self._show_result(result, self.result)

    @Slot(object, object)
    def _compared(self, result, other):
        self._show_result(result, other, comparison=True)

    def _show_result(self, result, previous, comparison=False):
        self.previous, self.result = previous, result
        self.is_comparison = comparison
        self.job = None
        self.export.show()
        self.stats_row.show()
        self.overlay.setVisible(self.previous is not None)
        self.overlay.setText("Overlay the other aircraft" if comparison else "Overlay previous run")
        self.replay_aircraft.setVisible(comparison)
        self.replay_aircraft.blockSignals(True)
        self.replay_aircraft.clear()
        if comparison:
            for run in (result, previous):
                self.replay_aircraft.addItem(TRAINERS[run.case.aircraft].name, run)
            self.overlay.setChecked(True)
        self.replay_aircraft.blockSignals(False)
        self._set_replay(result)
        self._inputs_changed()
        self._plot()
        self._run_queued_comparison()

    def _show_comparison_replay(self):
        result = self.replay_aircraft.currentData()
        if result is not None:
            self._set_replay(result)
            self._inputs_changed()

    def _display_sample(self, index):
        result = self.replay.view.result
        if result is None:
            return
        s = result.samples[index]
        self.chart.sample_time = s.time_s
        self.chart.update()
        self.physics_row.set_hint(f"at {s.time_s:.0f} s")
        self.explanation.setText(
            f"At {s.time_s:.0f} s, true airspeed is {s.true_airspeed_m_s:.2f} m/s and air density is "
            f"{s.density_kg_m3:.4f} kg/m³. Dynamic pressure q = ½ρV² = {s.dynamic_pressure_pa:,.0f} Pa. "
            f"The aerodynamic model combines q, geometry and force coefficients. Angle of attack is "
            f"{signed(s.alpha_deg, 2)}° relative to the airflow. Pitch is {signed(s.pitch_deg, 2)}° relative to the horizon.\n\n"
            f"Throttle command is {100 * s.throttle:.1f}%, engine speed is {s.engine_rpm:,.0f} rpm and elevator "
            f"deflection is {signed(s.elevator_deg, 2)}°. Air flows east at {max(0, s.east_wind_kt):.1f} kt. "
            f"{TRAINERS[result.case.aircraft].loading_note} The atmosphere is standard.\n\n"
            f"Heading is {bearing(s.heading_deg)}° true and the ground track is {bearing(s.ground_track_deg)}°. "
            f"Sideslip is {signed(s.sideslip_deg, 2)}°, positive when the airflow arrives from the right. The aileron command is "
            f"{signed(100 * s.aileron_cmd_norm)}%, positive rolling right. {self._lateral_note(result)}"
        )

    @staticmethod
    def _lateral_note(result):
        case, first = result.case, result.samples[0]
        if case.aircraft != MODEL_NAME:
            return (
                f"The Cub's lateral CG is {signed(result.cg_y_in, 2)} in from the centreline. "
                f"Trim sets {signed(100 * first.aileron_cmd_norm)}% aileron for the initial cruise, "
                "and the surface commands stay fixed while JSBSim integrates the response."
            )
        if case.wings_level:
            return (
                "The wings-level hold moves the ailerons to keep the bank near zero, so a throttle change "
                "leaves the heading almost unchanged."
            )
        return (
            f"Trim holds {signed(100 * first.aileron_cmd_norm)}% aileron against the propeller's torque reaction, which "
            f"rolls the aircraft left, and the pilot in the left seat, which puts the CG "
            f"{abs(result.cg_y_in):.2f} in left of the centreline. The ailerons and rudder stay there, so a "
            "lower power setting rolls and yaws the aircraft to the right."
        )

    @Slot(str)
    def _failed(self, message):
        self.job = None
        self._inputs_changed()
        suffix = " The replay and the chart still show the last run." if self.result else ""
        self.status.setText(message + suffix)
        self._run_queued_comparison()

    def _plot(self, *_):
        self.chart.channel = self.channel.currentText()
        self.chart.result = self.result
        self.chart.previous = self.previous if self.overlay.isChecked() else None
        self.chart.update()
        if self.result is None:
            return
        summary = self._run_summary(self.result, "Teal trace")
        if self.chart.previous:
            summary += "\n" + self._run_summary(self.previous, "Amber trace")
        if self.is_comparison:
            summary += (
                "\nBoth runs start at 3,000 ft in calm air. At 5 s both throttle commands drop by "
                "15 percentage points from their own trim settings."
            )
        self.stats.setText(summary)
        altitude, airspeed, heading = self._changes(self.result)
        self.stats_row.set_hint(
            f"altitude {altitude} ft, airspeed {airspeed} kt, heading {heading}°"
        )

    @staticmethod
    def _changes(run):
        """What a flight ends with less what it began with, as signed text."""
        first, last = run.samples[0], run.samples[-1]
        heading = channel_values(run, "heading_deg")
        return (
            signed(last.altitude_ft - first.altitude_ft, 0),
            signed(last.airspeed_kcas - first.airspeed_kcas),
            signed(heading[-1] - heading[0]),
        )

    def _run_summary(self, run, trace):
        first, last = run.samples[0], run.samples[-1]
        case = run.case
        altitude, airspeed, heading = self._changes(run)
        control = "throttle reduction" if case.power_step else "hold trim"
        if case.wings_level:
            control += ", wings level"
        loading = (
            f"{case.payload_kg:.1f} kg baggage"
            if case.aircraft == MODEL_NAME
            else "standard model loading"
        )
        return (
            f"{trace} · {TRAINERS[case.aircraft].name} · {loading} · "
            f"{case.altitude_ft:,} ft, {case.airspeed_kcas} KCAS, {control}, {case.crosswind_kt} kt wind from 270° · "
            f"{run.mass_kg:.1f} kg initial gross mass · CG x {signed(run.cg_in)} in from model datum · "
            f"{case.duration_s} s · Throttle {100 * first.throttle:.1f}% → {100 * last.throttle:.1f}% · "
            f"Δ altitude {altitude} ft · Δ airspeed {airspeed} kt · Δ heading {heading}° · "
            f"Final bank {signed(last.bank_deg)}° · JSBSim {run.engine_version}"
        )

    def _export_aircraft(self):
        case = self._case()
        name, _ = QFileDialog.getSaveFileName(
            self,
            "Export JSBSim aircraft",
            f"{case.aircraft.lower()}-jsbsim.zip",
            "ZIP archives (*.zip)",
        )
        if not name:
            return
        try:
            save_aircraft(name, case.aircraft, case.payload_kg)
        except (OSError, ValueError, RuntimeError) as error:
            self.status.setText(f"Could not export the JSBSim aircraft. {error}")
        else:
            self.status.setText(f"Saved {TRAINERS[case.aircraft].name} JSBSim aircraft to {name}.")

    def _export(self):
        result = self.replay.view.result or self.result
        if result is None:
            return
        model = result.case.aircraft
        name, _ = QFileDialog.getSaveFileName(
            self, "Export flight telemetry", f"{model.lower()}-flight.csv", "CSV files (*.csv)"
        )
        if not name:
            return
        buffer = io.StringIO(newline="")
        writer = csv.writer(buffer)
        settings = vars(result.case)
        case_headers = [f"case_{name}" for name in settings]
        writer.writerow(
            [
                "model",
                "jsbsim_version",
                "integration_hz",
                "gross_mass_kg",
                "cg_x_in",
                "cg_y_in",
                *case_headers,
                *vars(result.samples[0]),
            ]
        )
        for row in result.samples:
            writer.writerow(
                [
                    model,
                    result.engine_version,
                    DT_HZ,
                    result.mass_kg,
                    result.cg_in,
                    result.cg_y_in,
                    *settings.values(),
                    *vars(row).values(),
                ]
            )
        data = buffer.getvalue().encode("utf-8")
        output = QSaveFile(name)
        if (
            not output.open(QIODevice.OpenModeFlag.WriteOnly)
            or output.write(data) != len(data)
            or not output.commit()
        ):
            self.status.setText(f"Could not export the flight. {output.errorString()}")
        else:
            self.status.setText(f"Saved flight telemetry to {name}")
