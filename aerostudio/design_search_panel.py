"""Background design search controls for Aerodynamics."""

import threading

from PySide6.QtCore import QObject, QRunnable, QSignalBlocker, QThreadPool, Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QHBoxLayout, QVBoxLayout, QWidget

from . import design_search as search, design_sweep as grid
from .number_box import NumberBox
from .page import Disclosure, Prose
from .theme import button, caption, card, label


_SHORT_NAMES = {
    "area_m2": "Wing area",
    "propeller_diameter_m": "Prop. diameter",
    "parasite_drag_area_m2": "Drag area",
    "mass_kg": "Mass",
}


class _Signals(QObject):
    progress = Signal(int, int, int)
    done = Signal(int, object, str)


class _Job(QRunnable):
    def __init__(self, serial, case, spec):
        super().__init__()
        self.serial, self.case, self.spec = serial, case, spec
        self.stop = threading.Event()
        self.signals = _Signals()

    def run(self):
        def progress(n, total):
            if n == 1 or n == total or n % max(1, total // 100) == 0:
                self.signals.progress.emit(self.serial, n, total)

        try:
            result = search.run_search(self.case, self.spec, progress, self.stop.is_set)
            error = ""
        except Exception as exc:
            result, error = None, str(exc)
        self.signals.done.emit(self.serial, result, error)


class DesignSearchCard(QWidget):
    """Shares the grid's objective, limits, mass assumptions and airspeed."""

    changed = Signal()

    def __init__(self, chain_card, sweep_card, parent=None):
        super().__init__(parent)
        self.chain, self.sweep = chain_card, sweep_card
        self.result = None
        self._spec = None
        self._job = None
        self._jobs = {}
        self._serial = 0
        self.restored = False
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame, layout = card()
        outer.addWidget(frame)
        inside = QWidget()
        self.row = Disclosure(
            "Bounded design search", inside, hint="Search up to four inputs at once"
        )
        layout.addWidget(self.row)
        layout = QVBoxLayout(inside)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(9)
        layout.addWidget(
            Prose(
                "Set a range for up to four inputs. It uses the goal, airspeed, limits and masses above."
            )
        )
        grid_layout = QGridLayout()
        layout.addLayout(grid_layout)
        self.choices, self.lows, self.highs = [], [], []
        for i in range(4):
            choice = QComboBox()
            if i:
                choice.addItem("Unused", None)
            for item in grid.INPUTS.values():
                choice.addItem(_SHORT_NAMES.get(item.name, item.text), item.name)
            choice.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
            choice.setMinimumContentsLength(8)
            choice.setCurrentIndex(
                max(0, choice.findData(("area_m2", "parallel_cells", None, None)[i]))
            )
            low, high = NumberBox(), NumberBox()
            self.choices.append(choice)
            self.lows.append(low)
            self.highs.append(high)
            grid_layout.addWidget(caption(f"Input {i + 1}", choice), 0, i)
            grid_layout.addWidget(choice, 1, i)
            grid_layout.addWidget(caption("Lowest", low), 2, i)
            grid_layout.addWidget(low, 3, i)
            grid_layout.addWidget(caption("Highest", high), 4, i)
            grid_layout.addWidget(high, 5, i)
            choice.setAccessibleName(f"Search input {i + 1}")
            self._fill(i)
            choice.currentIndexChanged.connect(lambda _, j=i: self._choose(j))
            low.valueChanged.connect(self.invalidate)
            high.valueChanged.connect(self.invalidate)
            grid_layout.setColumnStretch(i, 1)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        self.budget = NumberBox()
        self.budget.setDecimals(0)
        self.budget.setRange(1, search.MAX_DESIGNS)
        self.budget.setValue(search.DEFAULT_DESIGNS)
        self.seed = NumberBox()
        self.seed.setDecimals(0)
        self.seed.setRange(0, 2147483647)
        self.method = QComboBox()
        self.method.addItem("Method 3 · Ranked restarts", 3)
        self.method.addItem("Method 2 · Restarts", 2)
        self.method.addItem("Method 1 · Single search", 1)
        self.method.setSizeAdjustPolicy(QComboBox.AdjustToContents)
        method_row = QHBoxLayout()
        layout.addLayout(method_row)
        method_row.addWidget(caption("Search method", self.method))
        method_row.addWidget(self.method)
        method_row.addStretch()
        self.method.currentIndexChanged.connect(self.invalidate)
        for title, field in (("Design budget", self.budget), ("Seed", self.seed)):
            actions.addWidget(caption(title, field))
            actions.addWidget(field)
            field.valueChanged.connect(self.invalidate)
        self.run_button = button("Run design search", self.start)
        self.cancel_button = button("Cancel", self.cancel)
        self.cancel_button.setAccessibleName("Cancel design search")
        self.cancel_button.setEnabled(False)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch()
        self.status = label("Choose ranges and run the search.", "muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.chain.changed.connect(self.invalidate)
        self.sweep.objective.currentIndexChanged.connect(self.invalidate)
        self.sweep.airspeed.currentIndexChanged.connect(self.invalidate)
        self.sweep.cell_mass.valueChanged.connect(self.invalidate)
        self.sweep.wing_mass.valueChanged.connect(self.invalidate)
        for field in self.sweep.limit_fields.values():
            field.valueChanged.connect(self.invalidate)
        self.chain.chain_speed.valueChanged.connect(self.invalidate)

    @property
    def running(self):
        return self._job is not None

    def _fill(self, i):
        name = self.choices[i].currentData()
        low, high = self.lows[i], self.highs[i]
        low.setEnabled(bool(name))
        high.setEnabled(bool(name))
        title = grid.INPUTS[name].title if name else "Unused"
        self.choices[i].setToolTip(title)
        low.setAccessibleName(f"Lowest {title} for input {i + 1}")
        high.setAccessibleName(f"Highest {title} for input {i + 1}")
        if not name:
            for field in (low, high):
                field.setSuffix("")
                field.clear()
            return
        item = grid.INPUTS[name]
        with QSignalBlocker(low), QSignalBlocker(high):
            for field in (low, high):
                field.setDecimals(search.DECIMALS[name])
                field.setRange(item.lowest, item.highest)
                field.setSuffix(f" {item.unit}" if item.unit else "")
            base = grid.value_of(self.chain.case(), name)
            low.setValue(max(item.lowest, base * 0.8))
            high.setValue(min(item.highest, max(base, base * 1.2)))

    def _choose(self, i):
        self._fill(i)
        self.invalidate()

    def spec(self):
        if self.result is not None and self._spec is not None:
            return self._spec
        axes = tuple(
            search.SearchAxis(c.currentData(), lo.value(), hi.value())
            for c, lo, hi in zip(self.choices, self.lows, self.highs)
            if c.currentData()
        )
        objective = self.sweep.objective.currentData()
        airspeed = self.sweep.airspeed.currentData()
        if objective == "auto":
            objective = "range" if airspeed == "range" else "endurance"
        return search.SearchSpec(
            axes,
            objective,
            airspeed,
            self.chain.chain_speed.value(),
            self.sweep.cell_mass.value(),
            self.sweep.wing_mass.value(),
            self.sweep.limits(),
            self.chain.drive_limits(),
            int(self.budget.value()),
            int(self.seed.value()),
            version=self.method.currentData(),
        )

    def _stop(self):
        self._serial += 1
        if self._job:
            self._job.stop.set()
            self._job = None
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)

    def invalidate(self, *_):
        self._stop()
        self.result, self._spec, self.restored = None, None, False
        self.status.setText("Choose ranges and run the search.")
        self.changed.emit()

    def cancel(self):
        self.invalidate()
        self.status.setText("Search cancelled. No result was kept.")

    def start(self):
        self.invalidate()
        try:
            spec, case = self.spec(), self.chain.case()
            search.check_case(case, spec)
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self._job = _Job(self._serial, case, spec)
        self._jobs[self._serial] = self._job
        self._job.signals.progress.connect(self._progress)
        self._job.signals.done.connect(self._done)
        self._spec = spec
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText("Searching…")
        QThreadPool.globalInstance().start(self._job)

    def _progress(self, serial, n, total):
        if serial == self._serial:
            self.status.setText(f"Searching {n} of {total} designs…")

    def _done(self, serial, result, error):
        self._jobs.pop(serial, None)
        if serial != self._serial:
            return
        self._job = None
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.result = result
        if error:
            self._spec = None
            self.status.setText(f"Search failed: {error}")
        elif result:
            self._show_result()
        self.changed.emit()

    def _show_result(self):
        r = self.result
        lines = [
            f"Tried {r.tried} designs. "
            + ("Exhaustive search. " if r.exhaustive else "Bounded search. ")
            + ", ".join(
                f"{r.counts.get(key, 0)} {key}" for key in ("feasible", "infeasible", "refused")
            )
            + "."
        ]
        best = r.best or r.closest
        if best:
            desc = ", ".join(
                grid.INPUTS[a.name].describe(v) for a, v in zip(self._spec.axes, best.values)
            )
            lines.append(
                ("Best feasible: " if r.best else "No feasible design. Closest: ") + desc + "."
            )
            if r.best:
                objective = self._spec.objective
                unit = {"endurance": "min", "range": "km", "mass": "kg", "power": "W"}[objective]
                lines.append(
                    f"{grid.OBJECTIVES[objective]} {abs(best.score):g} {unit} at {best.speed_m_s:g} m/s."
                )
            else:
                lines.append(" ".join(best.violations))
        else:
            lines.append("No feasible design.")
        if r.edges:
            lines.append(
                "At range bounds: " + ", ".join(grid.INPUTS[n].text for n in r.edges) + "."
            )
        if r.blockers:
            lines.append("Better designs exceeded: " + ", ".join(r.blockers) + ".")
        if r.failures:
            lines.append(
                "Limit failures: " + ", ".join(f"{k} ({v})" for k, v in r.failures.items()) + "."
            )
        if r.refusals:
            lines.append(
                "Refusals: " + ", ".join(f"{k} ({v})" for k, v in r.refusals.items()) + "."
            )
        if reason := search.no_starts_reason(r):
            lines.append(reason)
        if isinstance(r, search.RestartResult) and r.starts:
            unit = {"endurance": "min", "range": "km", "mass": "kg", "power": "W"}[
                self._spec.objective
            ]
            finishes = [abs(s.finish.score) for s in r.starts if s.finish.status == "feasible"]
            lines.append(f"Feasible restart finishes: {len(finishes)} of {len(r.starts)} starts.")
            if finishes:
                lines.append(
                    f"Range of feasible finishes: {min(finishes):g}–{max(finishes):g} {unit}."
                )
            lines.append(search.FIRST_DESIGNS[r.version])
            if any(start.evaluated < 2 for start in r.starts):
                lines.append(
                    "Small budgets and previously evaluated designs can leave a start with few new designs."
                )
            for i, start in enumerate(r.starts, 1):

                def describe(row):
                    values = ", ".join(
                        grid.INPUTS[a.name].describe(v) for a, v in zip(self._spec.axes, row.values)
                    )
                    score = f"{abs(row.score):g} {unit}" if row.status == "feasible" else row.status
                    return f"{values} ({score})"

                noun = "design" if start.evaluated == 1 else "designs"
                lines.append(
                    f"Start {i} ({start.evaluated} new {noun}) {describe(start.start)}"
                    f" → {describe(start.finish)}."
                )
        for witness in r.witnesses:
            if witness.refusal:
                lines.append("Example refusal: " + witness.refusal)
                break
        if self.restored:
            lines.append("Saved evidence checked. The search was not repeated.")
        self.status.setText("\n".join(lines))

    def restore(self, spec, result_dict):
        """Restore controls and verify saved evidence without repeating the search."""
        if isinstance(spec, dict):
            spec = search.SearchSpec.from_dict(spec)
        verified = search.verify_result(self.chain.case(), spec, result_dict)
        self._stop()
        for i, choice in enumerate(self.choices):
            with QSignalBlocker(choice):
                choice.setCurrentIndex(
                    choice.findData(spec.axes[i].name if i < len(spec.axes) else None)
                )
            self._fill(i)
            if i < len(spec.axes):
                with QSignalBlocker(self.lows[i]), QSignalBlocker(self.highs[i]):
                    self.lows[i].setValue(spec.axes[i].low)
                    self.highs[i].setValue(spec.axes[i].high)
        with QSignalBlocker(self.budget), QSignalBlocker(self.seed):
            self.budget.setValue(spec.designs)
            self.seed.setValue(spec.seed)
        with QSignalBlocker(self.method):
            self.method.setCurrentIndex(self.method.findData(spec.version))
        self._spec, self.result, self.restored = spec, verified, True
        self._show_result()
