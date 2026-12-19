"""Run a reproducible systems experiment and compare two configurations."""

import csv
import io
from copy import deepcopy
from dataclasses import dataclass, fields

from PySide6.QtCore import QIODevice, QRectF, QSaveFile, QSignalBlocker, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QMenu,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import charts, model
from .number_box import NumberBox
from .theme import CHART, CHART_AMBER, CHART_TEAL, button, caption, card, label, signed, warn
from .viewport import AircraftViewport
from .science import ModelInspector, fixed


CHANNELS = {
    "Battery charge (%)": ("soc_pct", "%"),
    "Bay temperature (°C)": ("temp_c", "°C"),
    "Unserved demand (W)": ("unserved_w", "W"),
    "Available generation (W)": ("supply_w", "W"),
    "Requested load (W)": ("demand_w", "W"),
}
RUN_COLOURS = {CHART_AMBER: "Amber", CHART_TEAL: "Teal"}  # baseline, current


@dataclass
class Experiment:
    project: model.Project
    result: model.Run
    fingerprint: str

    @classmethod
    def capture(cls, project):
        snapshot = deepcopy(project)
        return cls(snapshot, model.simulate(snapshot), model.project_fingerprint(snapshot))

    @property
    def has_storage(self):
        """Whether a battery is connected; without one, state of charge does not apply."""
        return model.analyze(self.project).battery_wh > 0

    @property
    def storage_note(self):
        """Why state of charge does not apply to this run, or "" when a battery with capacity is connected."""
        if self.has_storage:
            return ""
        connected = any(
            part.enabled and model.CATALOG[part.kind].role == "storage"
            for part in self.project.components
        )
        return "battery capacity is 0 Wh" if connected else "no battery connected"


class Plot(QWidget):
    inspect_fraction = Signal(float)

    def __init__(self):
        super().__init__()
        self.setMinimumHeight(155)
        self.runs = []
        self.channel = next(iter(CHANNELS))
        self.inspectable = False  # the teal run is drawn, so a click can open it at that time
        self.setAccessibleName("System response chart")

    def axis_titles(self):
        return "Time (min)", self.channel  # the channel names carry their units

    def series(self):
        """(time, value) points of each drawn run on the current channel."""
        field = CHANNELS[self.channel][0]
        return [
            [(s.time_min, getattr(s, field)) for s in run.result.samples]
            for run, _ in self.shown_runs()
        ]

    def axes(self, series):
        """Time and value axes for the drawn runs. Charge spans 0-100 % and watts start at zero."""
        field = CHANNELS[self.channel][0]
        values = [v for line in series for _, v in line] or [0.0]
        if field == "soc_pct":
            lo, hi = 0.0, 100.0
        elif field == "temp_c":
            lo, hi = charts.padded(min(values), max(values), 0.08, minimum=1.0)
        else:
            lo, hi = 0.0, 1.08 * max(max(values), 1.0)
        x_title, y_title = self.axis_titles()
        return charts.Axis(0.0, self.span_min(), x_title), charts.Axis(lo, hi, y_title)

    def chart_rect(self):
        rows = 1 if self.shown_runs() and self.hidden_note() else 0  # a row to name a run left off
        return charts.plot_rect(
            QRectF(self.rect()), charts.metrics(self), self.axes(self.series())[1], rows
        )

    def coloured_runs(self):
        colours = (CHART_AMBER, CHART_TEAL) if len(self.runs) == 2 else (CHART_TEAL,)
        return list(zip(self.runs, colours))

    def shown_runs(self):
        """Runs drawn on the current channel, with their colours. Charge applies only with battery capacity."""
        field = CHANNELS[self.channel][0]
        return [
            (run, colour)
            for run, colour in self.coloured_runs()
            if field != "soc_pct" or run.has_storage
        ]

    def hidden_note(self):
        """Names each run left off the current channel and why, or "" when every run is drawn."""
        if CHANNELS[self.channel][0] != "soc_pct":
            return ""
        return "   ·   ".join(
            f"{RUN_COLOURS[colour]} run not plotted: {run.storage_note}"
            for run, colour in self.coloured_runs()
            if not run.has_storage
        )

    def span_min(self):
        """Length of the drawn time axis in minutes: the end of the longest run on the chart."""
        return max((run.result.samples[-1].time_min for run, _ in self.shown_runs()), default=0.0)

    def mousePressEvent(self, event):
        rect = self.chart_rect()
        if self.inspectable and event.button() == Qt.LeftButton and rect.contains(event.position()):
            fraction = (event.position().x() - rect.left()) / rect.width()
            self.inspect_fraction.emit(fraction)
            event.accept()
            return
        super().mousePressEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        metrics = charts.begin(p, self)
        bounds = QRectF(self.rect())
        if not self.runs:
            charts.draw_message(p, bounds, "Run a scenario to plot its time history.")
            return
        shown, note = self.shown_runs(), self.hidden_note()
        if not shown:
            charts.draw_message(
                p,
                bounds,
                note.replace("   ·   ", "\n")
                + "\nBattery charge applies only to a connected battery with capacity.",
            )
            return
        series = self.series()
        frame = charts.fit(bounds, self.chart_rect(), *self.axes(series))
        charts.draw_axes(p, frame, metrics)
        if note:  # in a row above the plot, so it never covers a drawn run
            r, row = frame.rect, charts.text_row(bounds, metrics, 1)
            p.setPen(QColor(CHART.ink))
            p.drawText(
                QRectF(r.left(), row.top(), r.width(), row.height()),
                Qt.AlignLeft | Qt.AlignVCenter,
                metrics.elidedText(note, Qt.ElideRight, r.width()),
            )
        stepped = CHANNELS[self.channel][0] in ("unserved_w", "supply_w", "demand_w")
        for line, (_, color) in zip(series, shown):
            path = QPainterPath(frame.point(*line[0]))
            prev = line[0][1]
            for x, y in line[1:]:
                if stepped:
                    path.lineTo(frame.point(x, prev))
                path.lineTo(frame.point(x, y))
                prev = y
            p.setPen(QPen(QColor(color), 2.4))
            p.drawPath(path)


class Experiments(QWidget):
    changed = Signal()
    open_survey = Signal()

    def __init__(self):
        super().__init__()
        self.project = None
        self.last = self.baseline = None
        self.loading = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 4, 0)
        controls, top = card()
        layout.addWidget(controls)
        aircraft = QHBoxLayout()
        top.addLayout(aircraft)
        aircraft.addWidget(AircraftViewport(preview=True))
        identity = QVBoxLayout()
        identity.setSpacing(2)
        aircraft.addLayout(identity, 1)
        identity.addWidget(label("SYSTEMS MODEL", "eyebrow"))
        identity.addWidget(label("Generic survey airframe", "section"))
        self.aircraft_info = label("", "muted")
        self.aircraft_info.setTextFormat(Qt.PlainText)
        self.aircraft_info.setWordWrap(True)
        identity.addWidget(self.aircraft_info)
        aircraft.addWidget(button("Open survey flight", lambda: self.open_survey.emit()))
        form = QGridLayout()
        top.addLayout(form)
        self.duration = self.spin(0.1, 1440, " min")
        self.ambient = self.spin(-80, 80, " °C")
        self.fault = QComboBox()
        self.fault.addItems(model.FAULTS)
        self.fault_at = self.spin(0, 1440, " min")
        for i, (name, control) in enumerate(
            [
                ("Duration", self.duration),
                ("Ambient temperature", self.ambient),
                ("Fault", self.fault),
                ("Fault onset", self.fault_at),
            ]
        ):
            form.addWidget(caption(name, control), 0, i)
            form.addWidget(control, 1, i)
        for spin in (self.duration, self.ambient, self.fault_at):
            spin.valueChanged.connect(self.edit)
        self.fault.currentTextChanged.connect(self.edit)
        self.fault_warning = label()  # a fault set after the run ends (review finding SC-07)
        self.fault_warning.setTextFormat(Qt.PlainText)
        self.fault_warning.setWordWrap(True)
        self.fault_warning.hide()
        top.addWidget(self.fault_warning)
        actions = QHBoxLayout()
        top.addLayout(actions)
        actions.addWidget(button("Run scenario", self.run, "primary"))
        self.pin = button("Pin run as baseline", self.pin_run)
        actions.addWidget(self.pin)
        self.clear = button("Clear baseline", self.clear_baseline)
        actions.addWidget(self.clear)
        actions.addStretch()
        snapshots = button("Snapshots", lambda: None)
        menu = QMenu(snapshots)
        self.save_snapshot_action = menu.addAction(
            "Save last run configuration…", self.save_snapshot
        )
        menu.addAction("Load configuration as baseline…", self.load_baseline)
        snapshots.setMenu(menu)
        actions.addWidget(snapshots)
        self.export = button("Export CSV…", self.export_csv)
        actions.addWidget(self.export)
        results, details = card()
        layout.addWidget(results, 1)
        row = QHBoxLayout()
        details.addLayout(row)
        row.addWidget(label("Run results", "section"))
        row.addStretch()
        self.channel = QComboBox()
        self.channel.addItems(CHANNELS)
        self.channel.setAccessibleName("Run results channel")
        row.addWidget(self.channel)
        self.explore = button("Explore this run", self.inspect_run)
        row.addWidget(self.explore)
        self.summary = label()
        self.summary.setWordWrap(True)
        details.addWidget(self.summary)
        self.plot = Plot()
        self.plot.inspect_fraction.connect(self.inspect_chart)
        details.addWidget(self.plot, 1)
        self.legend = label("", "muted")
        self.legend.setTextFormat(Qt.PlainText)  # project names come from shared files
        self.legend.setWordWrap(True)
        details.addWidget(self.legend)
        self.note = label(
            "The battery starts full. Named battery models use manufacturer discharge ratings. "
            "Ambient temperature sets the pack temperature for models with temperature data.",
            "muted",
        )
        self.note.setWordWrap(True)
        details.addWidget(self.note)
        self.channel.currentTextChanged.connect(self.redraw)

    @staticmethod
    def spin(lo, hi, suffix):
        spin = NumberBox()
        spin.setDecimals(2)
        spin.setRange(lo, hi)
        spin.setSuffix(suffix)
        return spin

    def bind(self, project):
        self.project = project
        self.last = self.baseline = None
        self.loading = True
        s = project.scenario
        self.duration.setValue(s.duration_min)
        self.ambient.setValue(s.ambient_c)
        self.fault.setCurrentText(s.fault)
        self.fault_at.setValue(s.fault_min)
        self.fault_at.setEnabled(s.fault != "None")
        self.loading = False
        self.show_fault_warning()
        self.redraw()

    def edit(self, *args):
        if self.loading or self.project is None:
            return
        s = self.project.scenario
        s.duration_min = self.duration.value()
        s.ambient_c = self.ambient.value()
        s.fault = self.fault.currentText()
        s.fault_min = self.fault_at.value()
        self.fault_at.setEnabled(s.fault != "None")
        self.show_fault_warning()
        self.changed.emit()

    def show_fault_warning(self):
        s = self.project.scenario
        late = model.fault_after_run(s)
        self.fault_warning.setText(
            f"Warning: {s.fault} at {s.fault_min:g} min is after the run ends at "
            f"{s.duration_min:g} min, so it does not happen in this run."
            if late
            else ""
        )
        self.fault_warning.setHidden(not late)

    def run(self):
        self.last = Experiment.capture(self.project)
        self.redraw()

    def inspect_run(self, checked=False, *, sample_index=None):
        if self.last:
            ModelInspector(
                self.last.project,
                mode="systems",
                run=self.last.result,
                sample_index=sample_index,
                parent=self,
            ).exec()

    def inspect_chart(self, fraction):
        """Open the teal run at a fraction of the drawn time axis."""
        if not self.last or not self.plot.inspectable:
            return
        samples = self.last.result.samples
        t = fraction * self.plot.span_min()
        if t <= samples[-1].time_min:
            index = min(range(len(samples)), key=lambda i: abs(samples[i].time_min - t))
            self.inspect_run(sample_index=index)

    def pin_run(self):
        self.baseline = self.last
        self.redraw()

    def clear_baseline(self):
        self.baseline = None
        self.redraw()

    def save_snapshot(self):
        if self.last is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save last run configuration",
            f"run-{self.last.fingerprint}.json",
            "Aircraft project (*.json)",
        )
        if path:
            try:
                model.save_project(self.last.project, path)
            except (ValueError, OSError) as exc:
                warn(self, "Snapshot save failed", str(exc))

    def load_baseline(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Load a project to simulate as baseline", "", "Aircraft project (*.json)"
        )
        if not path:
            return
        try:
            baseline = Experiment.capture(model.load_project(path))
        except (ValueError, OSError) as exc:
            warn(self, "Baseline load failed", str(exc))
            return
        if self.last is None:
            self.last = Experiment.capture(self.project)
        self.baseline = baseline
        self.redraw()

    def redraw(self, *args):
        if self.project is not None:
            if self.ambient.value() != self.project.scenario.ambient_c:
                with QSignalBlocker(self.ambient):
                    self.ambient.setValue(self.project.scenario.ambient_c)
            budget = model.analyze(self.project)
            self.aircraft_info.setText(
                f"{self.project.name}  ·  {len(self.project.components)} installations  ·  "
                f"{budget.mass_kg:,.1f} kg\nElectrical bus and equipment-bay temperature"
            )
        self.plot.channel = self.channel.currentText()
        self.plot.runs = [r for r in (self.baseline, self.last) if r]
        # The teal run can be opened from the chart only where it is drawn: charge needs a battery.
        self.plot.inspectable = bool(self.last) and (
            CHANNELS[self.plot.channel][0] != "soc_pct" or self.last.has_storage
        )
        self.plot.update()
        self.export.setEnabled(bool(self.last))
        self.explore.setEnabled(bool(self.last))
        self.plot.setCursor(Qt.PointingHandCursor if self.plot.inspectable else Qt.ArrowCursor)
        self.plot.setToolTip(
            "Click a time to inspect the teal run." if self.plot.inspectable else ""
        )
        self.save_snapshot_action.setEnabled(bool(self.last))
        self.pin.setEnabled(self.last is not None and self.last is not self.baseline)
        self.clear.setEnabled(bool(self.baseline))
        if self.last is None:
            self.summary.setText("Ready to run")
            self.legend.clear()
            return
        run = self.last.result
        charge = (
            f"{run.final_soc_pct:.1f}%"
            if self.last.has_storage
            else f"N/A ({self.last.storage_note})"
        )
        self.summary.setText(
            f"Final charge   {charge}       Peak bay temperature   "
            f"{run.peak_temp_c:.1f} °C       Unserved energy   {fixed(run.energy_unserved_wh)} Wh"
        )

        def desc(rec):
            s = rec.project.scenario
            fault = f"{s.fault} at {s.fault_min:g} min" if s.fault != "None" else "Nominal"
            if model.fault_after_run(s):
                fault += " (after the run ends)"
            text = f"{rec.project.name} · {fault} · {s.ambient_c:g} °C · {s.duration_min:g} min · {rec.fingerprint}"
            if rec.storage_note:
                text += f" · {rec.storage_note}"
            return "\n".join((text, *rec.result.battery_warnings))

        lines = ["Teal  /  " + desc(self.last)]
        if self.baseline:
            b = self.baseline.result
            lines.append("Amber  /  " + desc(self.baseline))
            charge = (
                f"{run.final_soc_pct - b.final_soc_pct:+.1f} points"
                if self.last.has_storage and self.baseline.has_storage
                else "N/A"
            )
            lines.append(
                f"Change from baseline    Charge {charge}   ·   "
                f"Peak {run.peak_temp_c - b.peak_temp_c:+.1f} °C   ·   "
                f"Unserved {signed(run.energy_unserved_wh - b.energy_unserved_wh)} Wh"
            )
        if self.last.project != self.project:
            lines.insert(0, "Configuration changed. Run again to update results.")
        self.legend.setText("\n".join(lines))

    def export_csv(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Export run samples", "systems-run.csv", "CSV (*.csv)"
        )
        if not path:
            return
        file = io.StringIO(newline="")
        writer = csv.writer(file)
        names = [f.name for f in fields(model.Sample)]
        writer.writerow(["series", "configuration_hash", *names])
        for name, run in (("current", self.last), ("baseline", self.baseline)):
            if run:
                blank = (
                    set() if run.has_storage else {"soc_pct"}
                )  # no battery: charge does not apply
                writer.writerows(
                    [
                        name,
                        run.fingerprint,
                        *("" if key in blank else getattr(s, key) for key in names),
                    ]
                    for s in run.result.samples
                )
        contents = file.getvalue().encode("utf-8")
        dest = QSaveFile(path)
        if (
            not dest.open(QIODevice.WriteOnly)
            or dest.write(contents) != len(contents)
            or not dest.commit()
        ):
            warn(self, "Export failed", dest.errorString())
