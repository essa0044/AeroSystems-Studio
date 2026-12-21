"""Shared chart axes: round ticks, their labels, the plot layout and the chart colours (review finding SHELL-09)."""

import math
import os
import re
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from aerostudio import (
    aero_lab,
    charts,
    experiments,
    flight_panel,
    model,
    studies,
    theme,
    uncertainty,
)
from aerostudio.aero_lab_panel import PolarPlot
from aerostudio.charts import Axis, nice_ticks, padded, tick_labels
from aerostudio.flight import FlightCase, run_flight
from aerostudio.flight_panel import _Trace
from aerostudio.measured_battery_panel import DischargePlot, MeasuredBatteryPanel, _draw_plot
from aerostudio.structures import MATERIALS, solve
from aerostudio.structures_panel import BeamPlot
from aerostudio.study_panel import _ResponsePlot
from aerostudio.survey import SurveyCase, compare_strategies
from aerostudio.survey_panel import _ErrorChart
from aerostudio.uncertainty_panel import HISTORIES, _BandPlot

NAN, INF = float("nan"), float("inf")
UNIT = re.compile(r"\(([^()]+)\)$")  # "Time (min)", "Heading (° from north)"


def _luminance(color):
    def channel(value):
        value /= 255
        return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

    color = QColor(color)
    return (
        0.2126 * channel(color.red())
        + 0.7152 * channel(color.green())
        + 0.0722 * channel(color.blue())
    )


def _contrast(a, b):
    high, low = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class NiceTickTests(unittest.TestCase):
    def test_typical_ranges_step_by_one_two_or_five(self):
        self.assertEqual(nice_ticks(0, 45, 6), [0, 10, 20, 30, 40])  # was 11.25-minute steps
        self.assertEqual(nice_ticks(0, 100, 6), [0, 20, 40, 60, 80, 100])
        self.assertEqual(nice_ticks(0, 1.79, 5), [0, 0.5, 1, 1.5])  # was 0.389 mm steps
        self.assertEqual(nice_ticks(-4, 10.3, 8), [-4, -2, 0, 2, 4, 6, 8, 10])
        self.assertEqual(nice_ticks(3723, 4028, 7), [3750, 3800, 3850, 3900, 3950, 4000])
        self.assertEqual(nice_ticks(0, 0.0359, 7), [0, 0.01, 0.02, 0.03])

    def test_the_tick_count_never_exceeds_the_limit(self):
        self.assertEqual(nice_ticks(0, 100, 5), [0, 50, 100])
        self.assertEqual(nice_ticks(0, 100, 11), [0, 10, 20, 30, 40, 50, 60, 70, 80, 90, 100])
        self.assertEqual(nice_ticks(0, 100, 1), [0, 100])  # at least two ticks are allowed
        self.assertEqual(nice_ticks(0, 100, 1), nice_ticks(0, 100, 2))

    def test_zero_span_gives_one_tick_at_the_value(self):
        self.assertEqual(nice_ticks(3.5, 3.5), [3.5])
        self.assertEqual(nice_ticks(-2.0, -2.0), [-2.0])
        self.assertEqual(nice_ticks(0, 0), [0])
        self.assertEqual(
            nice_ticks(1e6, 1e6 * (1 + 1e-15)), [1e6]
        )  # narrower than the float resolution

    def test_negative_only_ranges(self):
        self.assertEqual(nice_ticks(-7.3, -2.1, 6), [-7, -6, -5, -4, -3])
        self.assertEqual(nice_ticks(-1006, -60, 6), [-1000, -800, -600, -400, -200])

    def test_spans_crossing_zero_include_an_exact_positive_zero(self):
        ticks = nice_ticks(-3.2, 7.9, 6)
        self.assertEqual(ticks, [-2, 0, 2, 4, 6])
        zero = ticks[1]
        self.assertEqual(math.copysign(1, zero), 1)
        self.assertEqual(nice_ticks(-0.3, 0.3, 7), [-0.3, -0.2, -0.1, 0, 0.1, 0.2, 0.3])

    def test_tiny_and_huge_magnitudes_give_exact_decimal_ticks(self):
        self.assertEqual(nice_ticks(0, 3e-6, 6), [0, 1e-6, 2e-6, 3e-6])
        self.assertEqual(nice_ticks(2.5e-6, 7.5e-6, 6), [3e-6, 4e-6, 5e-6, 6e-6, 7e-6])
        self.assertEqual(nice_ticks(0, 3.2e6, 6), [0, 1e6, 2e6, 3e6])
        self.assertEqual(nice_ticks(-4.4e6, -1.1e6, 5), [-4e6, -3e6, -2e6])
        self.assertEqual(
            tick_labels(nice_ticks(0, 3e-6, 6)), ["0.000000", "0.000001", "0.000002", "0.000003"]
        )
        self.assertEqual(
            tick_labels(nice_ticks(0, 3.2e6, 6)), ["0", "1,000,000", "2,000,000", "3,000,000"]
        )

    def test_input_that_is_not_finite_gives_no_ticks(self):
        for lo, hi in (
            (NAN, 1),
            (0, NAN),
            (NAN, NAN),
            (0, INF),
            (-INF, 0),
            (-INF, INF),
            (INF, INF),
            (-1.7e308, 1.7e308),
        ):
            with self.subTest(lo=lo, hi=hi):
                self.assertEqual(nice_ticks(lo, hi), [])
                self.assertEqual(tick_labels(nice_ticks(lo, hi)), [])

    def test_reversed_ends_give_the_same_ticks(self):
        self.assertEqual(nice_ticks(10.3, -4, 8), nice_ticks(-4, 10.3, 8))

    def test_every_tick_lies_within_or_on_the_padded_range(self):
        data = [
            (0, 45),
            (0, 100),
            (18.8, 36.7),
            (-950, 100),
            (3742, 4009),
            (0.0076, 0.0335),
            (-0.14, 1.32),
            (-7.3, -2.1),
            (-3.2, 7.9),
            (0, 3e-6),
            (2.5e-6, 7.5e-6),
            (0, 3.2e6),
            (-4.4e6, -1.1e6),
            (1e6, 1e6 + 1e-3),
            (0.1 + 0.2, 0.7),
            (-1e-9, 1e-9),
            (123456.789, 123457.001),
            (0, 1440),
        ]
        for a, b in data:
            for fraction in (0, 0.07, 0.15):
                lo, hi = padded(a, b, fraction)
                for most in (2, 3, 4, 5, 6, 7, 8, 12):
                    with self.subTest(lo=lo, hi=hi, most=most):
                        ticks = nice_ticks(lo, hi, most)
                        # Ticks are exact decimals rounded once to float, so allow the float spacing at this size.
                        tolerance = 1e-9 * (hi - lo) + 2 * math.ulp(max(abs(lo), abs(hi)))
                        self.assertTrue(ticks)
                        self.assertLessEqual(len(ticks), most)
                        for tick in ticks:
                            self.assertGreaterEqual(tick, lo - tolerance)
                            self.assertLessEqual(tick, hi + tolerance)
                        if len(ticks) > 1:
                            step = (ticks[-1] - ticks[0]) / (len(ticks) - 1)
                            self.assertTrue(
                                any(
                                    math.isclose(
                                        step, m * 10.0 ** round(math.log10(step / m)), rel_tol=1e-6
                                    )
                                    for m in (1, 2, 5)
                                ),
                                step,
                            )
                            for left, right in zip(ticks, ticks[1:]):
                                self.assertAlmostEqual(right - left, step, delta=tolerance)


class TickLabelTests(unittest.TestCase):
    def test_one_axis_shares_one_decimal_count(self):
        self.assertEqual(tick_labels(nice_ticks(0, 1.79, 5)), ["0.0", "0.5", "1.0", "1.5"])
        self.assertEqual(tick_labels(nice_ticks(0, 100, 6)), ["0", "20", "40", "60", "80", "100"])
        self.assertEqual(tick_labels(nice_ticks(0, 0.0359, 7)), ["0.00", "0.01", "0.02", "0.03"])
        self.assertEqual(
            tick_labels(nice_ticks(2.65, 3.65, 6)), ["2.8", "3.0", "3.2", "3.4", "3.6"]
        )

    def test_labels_never_show_a_negative_zero_and_use_the_readout_minus(self):
        self.assertEqual(
            tick_labels(nice_ticks(-0.3, 0.3, 7)),
            ["-0.3", "-0.2", "-0.1", "0.0", "0.1", "0.2", "0.3"],
        )
        self.assertEqual(tick_labels([-0.0, 1.0]), ["0", "1"])
        self.assertEqual(theme.signed(-1.5), "-1.5")  # the same hyphen-minus as signed readouts

    def test_signed_axes_mark_positive_ticks(self):
        self.assertEqual(tick_labels([-20, 0, 20], plus=True), ["-20", "0", "+20"])

    def test_thousands_are_grouped(self):
        self.assertEqual(tick_labels([3800, 3900, 4000]), ["3,800", "3,900", "4,000"])

    def test_a_single_tick_keeps_its_own_decimals(self):
        self.assertEqual(tick_labels([3.5]), ["3.5"])
        self.assertEqual(tick_labels([2.0]), ["2"])


class PaddingTests(unittest.TestCase):
    def test_padding_widens_each_end_by_a_fraction_of_the_span(self):
        self.assertEqual(padded(0, 10, 0.1), (-1.0, 11.0))
        self.assertEqual(padded(10, 0, 0.1), (-1.0, 11.0))

    def test_a_narrow_range_widens_about_its_middle_first(self):
        self.assertEqual(padded(5, 5, 0, minimum=2), (4.0, 6.0))
        lo, hi = padded(4000, 4000, 0.1, minimum=10)
        self.assertAlmostEqual(lo, 3994)
        self.assertAlmostEqual(hi, 4006)


class LayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.widget = QWidget()
        self.widget.resize(640, 400)
        self.metrics = charts.metrics(self.widget)
        self.bounds = QRectF(self.widget.rect())

    def tearDown(self):
        self.widget.deleteLater()

    def test_the_left_margin_fits_the_widest_tick_label(self):
        narrow = charts.plot_rect(self.bounds, self.metrics, Axis(0, 1, "Charge (%)"))
        wide = charts.plot_rect(self.bounds, self.metrics, Axis(3723, 4028, "Altitude MSL (ft)"))
        frame = charts.fit(
            self.bounds, wide, Axis(0, 40, "Time (s)"), Axis(3723, 4028, "Altitude MSL (ft)")
        )
        widest = max(self.metrics.horizontalAdvance(text) for text in tick_labels(frame.y.ticks))
        self.assertGreater(wide.left(), narrow.left())
        self.assertGreaterEqual(wide.left(), charts.PAD + widest)

    def test_rows_above_the_plot_move_it_down_and_keep_room_below_for_the_x_labels(self):
        y = Axis(0, 100, "Battery charge (%)")
        plain = charts.plot_rect(self.bounds, self.metrics, y)
        noted = charts.plot_rect(self.bounds, self.metrics, y, rows=1)
        self.assertGreaterEqual(plain.top(), charts.text_row(self.bounds, self.metrics, 0).bottom())
        self.assertGreaterEqual(noted.top(), charts.text_row(self.bounds, self.metrics, 1).bottom())
        self.assertEqual(noted.bottom(), plain.bottom())
        self.assertLessEqual(plain.bottom() + 2 * self.metrics.height(), self.bounds.bottom())

    def test_tick_density_follows_the_plot_size(self):
        x = Axis(0, 45, "Time (min)")
        y = Axis(0, 100, "Battery charge (%)")
        large = charts.fit(self.bounds, QRectF(50, 30, 560, 320), x, y)
        small = charts.fit(self.bounds, QRectF(50, 30, 150, 90), x, y)
        self.assertEqual(large.x.ticks, (0, 10, 20, 30, 40))
        self.assertEqual(large.y.ticks, (0, 20, 40, 60, 80, 100))
        self.assertLess(len(small.x.ticks), len(large.x.ticks))
        self.assertLess(len(small.y.ticks), len(large.y.ticks))

    def test_values_map_onto_the_plot_and_an_inverted_axis_grows_downward(self):
        rect = QRectF(60, 30, 500, 300)
        frame = charts.fit(self.bounds, rect, Axis(0, 40, "Time (s)"), Axis(-10, 10, "Error (m)"))
        self.assertEqual(frame.point(0, -10).toTuple(), (60, 330))
        self.assertEqual(frame.point(40, 10).toTuple(), (560, 30))
        self.assertEqual(frame.py(0), rect.center().y())
        down = charts.fit(
            self.bounds,
            rect,
            Axis(0, 400, "Distance (mm)"),
            Axis(0, 2, "Downward deflection (mm)", inverted=True),
        )
        self.assertEqual(down.py(0), rect.top())
        self.assertEqual(down.py(2), rect.bottom())

    def test_a_degenerate_range_still_lays_out(self):
        frame = charts.fit(
            self.bounds,
            QRectF(60, 30, 500, 300),
            Axis(0, 0, "Time (s)"),
            Axis(NAN, NAN, "Altitude MSL (ft)"),
        )
        self.assertLess(frame.x.lo, frame.x.hi)
        self.assertLess(frame.y.lo, frame.y.hi)
        self.assertTrue(frame.x.ticks and frame.y.ticks)

    def test_chart_text_is_one_point_smaller_than_the_interface(self):
        size = self.widget.font().pointSizeF()
        self.assertEqual(charts.chart_font(self.widget).pointSizeF(), max(7.5, size - 1))

    def test_a_legend_takes_as_many_rows_as_its_width_needs(self):
        entries = [("a", "Endurance"), ("b", "Range"), ("c", "Refused airspeeds")]
        ends = [
            left + charts.MARK + 6 + self.metrics.horizontalAdvance(text)
            for _, text, left in charts.legend_rows(entries, self.metrics, 5000)[0]
        ]
        self.assertEqual(len(ends), 3)
        self.assertEqual(ends, sorted(ends))
        two = charts.legend_rows(entries, self.metrics, ends[1] + 5)
        self.assertEqual([[kind for kind, *_ in row] for row in two], [["a", "b"], ["c"]])
        self.assertEqual(two[1][0][2], 0)  # the next row starts at the left again
        self.assertEqual(len(charts.legend_rows(entries, self.metrics, 10)), 3)  # one each at least
        self.assertEqual(charts.legend_rows([], self.metrics, 300), [[]])

    def test_each_legend_entry_has_its_symbol_beside_its_text(self):
        entries = [("a", "Endurance"), ("b", "Range")]
        image = QImage(640, 400, QImage.Format.Format_RGB32)
        image.fill(QColor(theme.CHART.background))
        painter = QPainter(image)
        rows = [[(*entries[0], 0)], [(*entries[1], 0)]]
        centres = {}
        charts.draw_legend(painter, self.bounds, self.metrics, rows, centres.__setitem__, first=1)
        painter.end()
        self.assertEqual(list(centres), ["a", "b"])
        for index, (kind, text) in enumerate(entries, 1):
            row = charts.text_row(self.bounds, self.metrics, index)
            self.assertEqual(centres[kind].y(), row.center().y())
            start = row.left() + charts.MARK + 6
            self.assertLess(centres[kind].x() + charts.MARK / 2, start)
            inked = [
                x
                for x in range(int(start), int(start + self.metrics.horizontalAdvance(text)))
                if any(
                    QColor(image.pixel(x, y)) != QColor(theme.CHART.background)
                    for y in range(int(row.top()), int(row.bottom()))
                )
            ]
            self.assertTrue(inked, text)  # the words are painted there


class ChartColourTests(unittest.TestCase):
    def test_chart_text_and_series_colours_are_legible_on_the_chart_surface(self):
        for style in (theme.CHART, theme.CHART_DARK):
            with self.subTest(background=style.background):
                self.assertGreaterEqual(_contrast(style.ink, style.background), 4.5)
                self.assertGreaterEqual(_contrast(style.title, style.background), 4.5)
        for color in (theme.CHART_TEAL, theme.CHART_AMBER, theme.CHART_GREY, theme.CHART_LIMIT):
            with self.subTest(color=color):
                self.assertGreaterEqual(_contrast(color, theme.CHART.background), 3)


class StackedAxesTests(unittest.TestCase):
    """Two charts stacked on one time axis show the x labels and title once, under the lower chart."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_a_chart_without_x_labels_gives_its_plot_the_room(self):
        widget = QWidget()
        self.addCleanup(widget.deleteLater)
        metrics, bounds = charts.metrics(widget), QRectF(0, 0, 640, 200)
        y = Axis(0, 1, "Voltage (V)")
        full = charts.plot_rect(bounds, metrics, y)
        bare = charts.plot_rect(bounds, metrics, y, below=0)
        self.assertEqual(bare.top(), full.top())
        self.assertGreater(bare.bottom(), full.bottom() + metrics.height())
        self.assertLessEqual(bare.bottom(), bounds.bottom())
        self.assertEqual(
            charts.layout(bounds, metrics, Axis(0, 1, "Time (s)"), y, below=0).rect, bare
        )

    def test_x_labels_and_title_can_be_left_out(self):
        def painted(**options):
            image = QImage(400, 200, QImage.Format.Format_ARGB32)
            image.fill(QColor(theme.CHART.background))
            painter = QPainter(image)
            metrics = charts.metrics(QWidget())
            frame = charts.layout(
                QRectF(0, 0, 400, 200), metrics, Axis(0, 1, "Time (s)"), Axis(0, 1, "Voltage (V)")
            )
            charts.draw_axes(painter, frame, metrics, **options)
            painter.end()
            return image, int(frame.rect.left()) + 1, int(frame.rect.bottom()) + 3

        blank = QColor(theme.CHART.background).rgb()
        with_labels, left, below = painted()
        without, _, _ = painted(x_labels=False)
        self.assertTrue(
            any(
                with_labels.pixel(x, y) != blank
                for x in range(left, 400)
                for y in range(below, 200)
            )
        )
        self.assertTrue(
            all(without.pixel(x, y) == blank for x in range(left, 400) for y in range(below, 200))
        )


class AxisTitleTests(unittest.TestCase):
    """Every migrated chart names the unit of each axis quantity that has one, in parentheses (SHELL-09)."""

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def drawn_titles(self, chart):
        """The axis titles a chart paints, read from the frame it hands to the shared axes."""
        chart.resize(640, 400)
        draw_axes, drawn = charts.draw_axes, []

        def record(painter, frame, *args, **kwargs):
            # Keep only the titles: holding the painter past paintEvent would outlive its device.
            drawn.append((frame.x.title, frame.y.title))
            draw_axes(painter, frame, *args, **kwargs)

        with patch("aerostudio.charts.draw_axes", record):
            self.assertFalse(chart.grab().isNull())
        self.assertEqual(len(drawn), 1)
        self.assertEqual(drawn[0], chart.axis_titles())
        return drawn[0]

    def assertUnit(self, title, unit):
        match = UNIT.search(title)
        self.assertIsNotNone(match, f"{title!r} names no unit")
        self.assertTrue(match.group(1).startswith(unit), (title, unit))

    def test_systems_lab_chart(self):
        plot = experiments.Plot()
        self.addCleanup(plot.deleteLater)
        plot.runs = [experiments.Experiment.capture(model.default_project())]
        for channel, (_, unit) in experiments.CHANNELS.items():
            with self.subTest(channel=channel):
                plot.channel = channel
                x_title, y_title = self.drawn_titles(plot)
                self.assertUnit(x_title, "min")
                self.assertUnit(y_title, unit)

    def test_trade_study_chart(self):
        plot = _ResponsePlot()
        self.addCleanup(plot.deleteLater)
        plot.study = studies.run_study(model.default_project(), studies.Recipe((20,), (15,)))
        for field, (_, unit) in studies.CHANNELS.items():
            with self.subTest(field=field):
                plot.field = field
                x_title, y_title = self.drawn_titles(plot)
                self.assertUnit(x_title, "min")
                self.assertUnit(y_title, unit)

    def test_structures_chart(self):
        plot = BeamPlot()
        self.addCleanup(plot.deleteLater)
        plot.result = solve(0.4, 0.03, 0.01, 1, MATERIALS["al5052"])
        x_title, y_title = self.drawn_titles(plot)
        self.assertUnit(x_title, "mm")
        self.assertUnit(y_title, "mm")

    def test_polar_chart(self):
        plot = PolarPlot()
        self.addCleanup(plot.deleteLater)
        plot.result = aero_lab.solve(aero_lab.WingCase())
        for field in ("cl", "cd"):
            with self.subTest(field=field):
                plot.field = field
                x_title, y_title = self.drawn_titles(plot)
                self.assertUnit(x_title, "°")
                self.assertIsNone(UNIT.search(y_title))  # section coefficients have no unit

    def test_trainer_flight_chart(self):
        trace = _Trace()
        self.addCleanup(trace.deleteLater)
        trace.result = run_flight(FlightCase())
        for channel, (_, unit, _) in flight_panel.CHANNELS.items():
            with self.subTest(channel=channel):
                trace.channel = channel
                x_title, y_title = self.drawn_titles(trace)
                self.assertUnit(x_title, "s")
                self.assertUnit(y_title, unit)

    def test_survey_error_chart(self):
        chart = _ErrorChart()
        self.addCleanup(chart.deleteLater)
        chart.set_results(compare_strategies(SurveyCase()), 10.0)
        x_title, y_title = self.drawn_titles(chart)
        self.assertUnit(x_title, "s")
        self.assertUnit(y_title, "m")

    def test_uncertainty_band_chart(self):
        plot = _BandPlot()
        self.addCleanup(plot.deleteLater)
        project = model.load_project(
            os.path.join(
                os.path.dirname(__file__), "..", "examples", "survey-generator-outage.json"
            )
        )
        result = uncertainty.run_uncertainty(project, samples=20, seed=1, scale=1.0)
        for field, (title, unit) in HISTORIES.items():
            with self.subTest(field=field):
                plot.set_series(result.times_min, getattr(result, field), title, unit, "")
                x_title, y_title = self.drawn_titles(plot)
                self.assertUnit(x_title, "min")
                self.assertUnit(y_title, unit)
                self.assertTrue(y_title.startswith(title))

    def test_measured_battery_chart_stacks_voltage_over_residual_with_one_time_axis(self):
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.deleteLater)
        plot = panel.plot
        plot.resize(640, 480)
        draw_axes, frames = charts.draw_axes, []

        def record(painter, frame, *args, **kwargs):
            frames.append((frame.x.title, frame.y.title, kwargs.get("x_labels", True), frame.rect))
            draw_axes(painter, frame, *args, **kwargs)

        with patch("aerostudio.charts.draw_axes", record):
            self.assertFalse(plot.grab().isNull())
        (
            (_, volts, volts_labels, volts_rect),
            (x_title, residual, residual_labels, residual_rect),
        ) = frames
        self.assertUnit(volts, "V")
        self.assertUnit(residual, "mV")
        self.assertUnit(x_title, "min")
        self.assertEqual((volts_labels, residual_labels), (False, True))
        self.assertEqual(
            (volts_rect.left(), volts_rect.right()), (residual_rect.left(), residual_rect.right())
        )
        self.assertLess(volts_rect.bottom(), residual_rect.top())

    def test_the_report_draws_the_same_chart_at_its_own_size(self):
        panel = MeasuredBatteryPanel()
        self.addCleanup(panel.deleteLater)
        drawn, ticks = [], []
        draw_axes = charts.draw_axes

        def record(painter, frame, *args, **kwargs):
            drawn.append((frame.x.title, frame.y.title, frame.bounds.size().toTuple()))
            ticks.append(frame.y.ticks)
            draw_axes(painter, frame, *args, **kwargs)

        image = QImage(520, 285, QImage.Format.Format_ARGB32)
        painter = QPainter(image)
        try:
            with patch("aerostudio.charts.draw_axes", record):
                _draw_plot(painter, QRectF(0, 0, 520, 285), panel.result)
        finally:
            painter.end()
        self.assertEqual(
            [titles[:2] for titles in drawn],
            [
                ("Elapsed discharge (min)", "Terminal voltage (V)"),
                ("Elapsed discharge (min)", "Predicted − measured (mV)"),
            ],
        )
        self.assertTrue(all(size[0] == 520 and size[1] < 285 for *_, size in drawn))
        volts, residual = ticks
        self.assertGreaterEqual(len(volts), 2)
        self.assertLess(min(residual), 0)  # the residual scale survives at the report size
        self.assertIn(0, residual)
        self.assertGreater(max(residual), 0)
        self.assertEqual(image.pixelColor(2, 2), QColor(theme.CHART.background))

    def test_both_remaining_charts_use_the_chart_surface_and_their_empty_states(self):
        band, discharge = _BandPlot(), DischargePlot()
        self.addCleanup(band.deleteLater)
        self.addCleanup(discharge.deleteLater)
        band.set_series((), None, "Battery charge", "%", "Run an ensemble to see time histories.")
        for chart in (band, discharge):
            with self.subTest(chart=type(chart).__name__):
                chart.resize(640, 300)
                image = chart.grab().toImage()
                self.assertEqual(image.pixelColor(2, 2), QColor(theme.CHART.background))
                painted = {image.pixel(x, y) for x in range(0, 640, 4) for y in range(0, 300, 4)}
                self.assertGreater(len(painted), 1)  # the message is drawn


if __name__ == "__main__":
    unittest.main()
