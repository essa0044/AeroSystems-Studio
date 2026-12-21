"""Asynchronous uncertainty bands for the Electric endurance card."""

from threading import Event

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtWidgets import (
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from . import endurance_uncertainty as eu
from .number_box import NumberBox
from .page import Prose
from .theme import caption, label

OUTDATED = "Inputs changed. Displayed bands are outdated. Run again."


class _Signals(QObject):
    done = Signal(object, str)


class _Job(QRunnable):
    def __init__(self, case, speed, limits, settings):
        super().__init__()
        self.case, self.speed, self.limits, self.settings = case, speed, limits, settings
        self.stop = Event()
        self.signals = _Signals()

    def run(self):
        try:
            result = eu.run(
                self.case,
                self.speed,
                limits=self.limits,
                cancelled=self.stop.is_set,
                **self.settings,
            )
            error = ""
        except eu.Cancelled:
            result, error = None, "Run cancelled."
        except Exception as exc:
            # Always deliver completion so an unexpected failure cannot leave the card busy.
            result, error = None, str(exc)
        try:
            self.signals.done.emit(result, error)
        except RuntimeError:
            pass  # The receiving window has been destroyed.


class EnduranceBandCard(QWidget):
    """Own the settings and current band for an endurance card."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.result = None
        self.job = None
        self._restoring = False
        self._restored_spread = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(
            Prose(
                "How far the result can move with its inputs. Each input is drawn evenly from a range that is an "
                "assumption or a withheld error. The bands use accepted draws only."
            )
        )
        row = QGridLayout()
        layout.addLayout(row)
        self.draws = QSpinBox()
        self.draws.setRange(1, eu.MAX_DRAWS)
        self.draws.setValue(eu.DEFAULT_DRAWS)
        self.seed = QLineEdit("57")
        self.seed.setMaxLength(20)
        self.spread = NumberBox()
        self.spread.setDecimals(3)
        self.spread.setRange(0, eu.MAX_SPREAD)
        self.spread.setSingleStep(0.25)
        self.spread.setValue(1)
        self.spread.setSuffix(" ×")
        for col, (name, control) in enumerate(
            (("Draws", self.draws), ("Seed", self.seed), ("Spread", self.spread))
        ):
            row.addWidget(caption(name, control), 0, col)
            row.addWidget(control, 1, col)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.run_button = QPushButton("Run endurance bands")
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.setAccessibleName("Cancel endurance bands")
        self.cancel_button.setEnabled(False)
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch()
        self.status = label("Run bands at the chain table airspeed.", "muted")
        self.status.setWordWrap(True)
        layout.addWidget(self.status)
        self.table = QTableWidget(0, 5)
        self.table.setAccessibleName("Endurance uncertainty bands and influential inputs")
        self.table.setHorizontalHeaderLabels(
            ("Outcome", "5th", "Median", "95th", "Most influential input")
        )
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.hide()
        layout.addWidget(self.table)
        self.run_button.clicked.connect(self.start)
        self.cancel_button.clicked.connect(self.cancel)
        self.draws.valueChanged.connect(self.invalidate)
        self.seed.textChanged.connect(self.invalidate)
        self.spread.valueChanged.connect(self._spread_changed)

    def _spread_changed(self, *_):
        if not self._restoring:
            self._restored_spread = None
        self.invalidate()

    def settings(self):
        try:
            seed = int(self.seed.text())
        except ValueError:
            raise ValueError("Enter an unsigned 64-bit seed.") from None
        spread = self.spread.value() if self._restored_spread is None else self._restored_spread
        settings = dict(draws=self.draws.value(), seed=seed, spread=spread)
        eu._settings(self.owner.speed_m_s(), **settings)
        return settings

    def _identity(self, version=eu.VERSION):
        return eu.fingerprint(
            self.owner.case(), self.owner.speed_m_s(), self.owner.drive_limits(), version=version
        )

    def band_result(self):
        if self.result is None:
            return None
        try:
            settings = self.settings()
            if self.result.fingerprint != self._identity(self.result.version) or any(
                getattr(self.result, key) != value for key, value in settings.items()
            ):
                return None
        except ValueError:
            return None
        return self.result

    def invalidate(self, *_):
        if self._restoring:
            return
        if self.job is not None:
            self.cancel()
        if self.result is not None:
            self.status.setText(OUTDATED)
        else:
            self.status.setText("Run bands at the chain table airspeed.")

    def cancel(self):
        if self.job is not None:
            self.job.stop.set()
            self.cancel_button.setEnabled(False)
            self.status.setText("Cancelling the endurance band run.")

    def start(self):
        if self.job is not None:
            return
        try:
            settings = self.settings()
            case, speed, limits = (
                self.owner.case(),
                self.owner.speed_m_s(),
                self.owner.drive_limits(),
            )
            identity = self._identity()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        self.job = _Job(case, speed, limits, settings)
        self._job_identity = identity
        self._job_settings = settings
        self.destroyed.connect(self.job.stop.set)
        self.job.signals.done.connect(self._finish)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self.status.setText("Running endurance bands in the background.")
        QThreadPool.globalInstance().start(self.job)

    def _finish(self, result, error):
        job = self.job
        self.job = None
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        if job.stop.is_set() and self.band_result() is not None:
            self._display()
            return
        if error or job.stop.is_set():
            # A change of input stops the run; the table still shows the earlier band, which is now outdated.
            stale = job.stop.is_set() and self.result is not None and self.band_result() is None
            self.status.setText(OUTDATED if stale else error or "Run cancelled.")
            return
        try:
            current = (
                self._identity() == self._job_identity and self.settings() == self._job_settings
            )
        except ValueError:
            current = False
        if not current:
            self.status.setText("Inputs changed during the run. Run again.")
            return
        self.result = result
        self._display()

    def restore_band(self, result):
        """Install an already verified result for the current case and drive settings."""
        result = eu.BandResult.from_dict(result.to_dict())
        if self._identity(result.version) != result.fingerprint:
            raise ValueError("The endurance band belongs to different inputs.")
        self.cancel()
        self._restoring = True
        try:
            self.draws.setValue(result.draws)
            self.seed.setText(str(result.seed))
            self.spread.setValue(result.spread)
            self._restored_spread = result.spread
            self.result = result
            self._display()
        finally:
            self._restoring = False

    def _display(self):
        result = self.result
        self.status.setText(
            f"{result.accepted} of {result.draws} accepted · {result.refused} refused · seed {result.seed} · spread {result.spread:g}× · method {result.version}. "
            + "; ".join(
                f"{n} × {reason}" if reasons == 1 else f"{n} × such as: {reason}"
                for reason, n, reasons in eu.refusal_groups(result.refusals)
            )
        )
        self.table.setRowCount(len(eu.OUTCOMES))
        for row, (key, (name, unit)) in enumerate(eu.OUTCOMES.items()):
            band = result.bands[key]
            values = [name] + [
                f"{v:.4g} {unit}" if v is not None else "Unavailable"
                for v in (band.p05, band.p50, band.p95)
            ]
            values.append(
                f"{band.driver} (ρ {band.correlation:+.2f})" if band.driver else "Unavailable"
            )
            for col, value in enumerate(values):
                self.table.setItem(row, col, QTableWidgetItem(value))
        self.table.resizeColumnsToContents()
        self.table.show()
