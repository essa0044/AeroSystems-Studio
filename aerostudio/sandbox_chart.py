"""One quantity of one or two Sandbox flights over time, and the flights as a table for other programs."""

import csv
import io
import re
import sys
from dataclasses import astuple, fields
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QSizePolicy, QWidget

from . import __version__, charts
from .atomic_file import atomic_write
from .sandbox_types import State
from .theme import CHART_AMBER, CHART_TEAL

LINES = ((CHART_TEAL, Qt.PenStyle.SolidLine), (CHART_AMBER, Qt.PenStyle.DashLine))
EMPTY = "Choose what to do and what to compare it with, then press Compare."


class FlightChart(QWidget):
    def __init__(self):
        super().__init__()
        self.title, self.curves = "", []
        self.setMinimumSize(250, 190)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Chart of the compared flights")

    def show_flights(self, flights, title, unit, value):
        """Draw value(state, first state) of every flight."""
        self.title = f"{title} ({unit})"
        self.curves = [
            (
                flight.label,
                [state.time_s - flight.history[0].time_s for state in flight.history],
                [value(state, flight.history[0]) for state in flight.history],
            )
            for flight in flights
        ]
        self.setAccessibleDescription(
            "  ".join(
                f"{name}: from {min(ys):.1f} to {max(ys):.1f} {unit}."
                for name, _, ys in self.curves
            )
        )
        self.update()

    def clear(self):
        self.title, self.curves = "", []
        self.setAccessibleDescription(EMPTY)
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        metrics = charts.begin(painter, self)
        bounds = QRectF(self.rect())
        if not self.curves:
            charts.draw_message(painter, bounds, EMPTY)
            return
        entries = [(index, name) for index, (name, _, _) in enumerate(self.curves)]
        legend = charts.legend_rows(entries, metrics, bounds.width() - 2 * charts.PAD)
        values = [y for _, _, ys in self.curves for y in ys]
        low, high = charts.padded(min(values), max(values), 0.07, minimum=0.1)
        last = max(xs[-1] for _, xs, _ in self.curves)
        frame = charts.layout(
            bounds,
            metrics,
            charts.Axis(0, last, "Time (s)"),
            charts.Axis(low, high, self.title),
            len(legend),
        )
        charts.draw_axes(painter, frame, metrics)

        def pen(index):
            colour, style = LINES[index]
            return QPen(QColor(colour), 2.2, style)

        for index, (_, xs, ys) in enumerate(self.curves):
            painter.setPen(pen(index))
            painter.drawPolyline(QPolygonF([frame.point(x, y) for x, y in zip(xs, ys)]))

        def symbol(index, centre):
            half = QPointF(charts.MARK / 2, 0)
            painter.setPen(pen(index))
            painter.drawLine(centre - half, centre + half)

        charts.draw_legend(painter, bounds, metrics, legend, symbol)


COMPARISON_COLUMNS = (
    "experiment",
    "experiment_name",
    "aircraft_key",
    "start_altitude_m",
    "start_calibrated_airspeed_m_s",
    "added_load_kg",
    "cg_shift_chords",
    "wing_area_factor",
    "thrust_factor",
    "drag_factor",
    "wind_target_m_s",
    "wind_from_deg",
    "initial_turbulence_fraction",
    "wind_ramp_start_s",
    "wind_ramp_end_s",
    "design_json",
    "studio_version",
    "jsbsim_version",
    "studio_build",
    "studio_commit",
)


def _package_build():
    """Use only the build number and commit in the packaged Windows app's version file."""
    if getattr(sys, "frozen", False):
        try:
            path = Path(sys.executable).with_name("Build information.txt")
            with path.open(encoding="utf-8-sig") as file:
                info = file.read(512)
        except (OSError, UnicodeError):
            return "", ""
        match = re.fullmatch(
            rf"AeroSystems Studio {re.escape(__version__)}\nBuild ([0-9]+)\nCommit ([0-9a-f]{{40}})\nWindows x64\n?",
            info,
        )
        if match:
            return match.groups()
    return "", ""


def _comparison_columns(flight, build):
    source = flight.comparison
    if source is None:
        return ("",) * len(COMPARISON_COLUMNS)
    import jsbsim

    setup = source.setup
    return (
        source.experiment.key,
        source.experiment.name,
        flight.craft.key,
        setup.altitude_m,
        setup.speed_m_s,
        setup.load_kg,
        setup.balance,
        setup.wing,
        setup.power,
        setup.drag,
        setup.wind_m_s,
        setup.wind_from_deg if setup.wind_m_s else "",
        setup.turbulence,
        *(source.wind_ramp_s or ("", "")),
        flight.craft.design_json,
        __version__,
        jsbsim.__version__,
        *build,
    )


def as_csv(flights):
    """Every recorded moment of the flights. The names of the columns end in their units."""
    text = io.StringIO()
    writer = csv.writer(text)
    flights = tuple(flights)
    extra = COMPARISON_COLUMNS if any(f.comparison for f in flights) else ()
    build = _package_build() if extra else ()
    writer.writerow(["flight", *(field.name for field in fields(State)), *extra])
    for flight in flights:
        context = _comparison_columns(flight, build) if extra else ()
        for state in flight.history:
            *numbers, engines = astuple(state)
            running = " ".join("1" if engine else "0" for engine in engines)
            writer.writerow(
                [flight.label, *(f"{number:.6g}" for number in numbers), running, *context]
            )
    return text.getvalue()


def save_csv(path, flights):
    with atomic_write(path) as output:
        output.write(as_csv(flights).encode("utf-8-sig"))  # the mark lets Excel read accents
