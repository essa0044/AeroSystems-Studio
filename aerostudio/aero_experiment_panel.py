"""Save a complete Aerodynamics workspace and preserve a separate, frozen flight test."""

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QGridLayout,
    QTableWidget,
    QTableWidgetItem,
    QFileDialog,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from . import (
    aero_codec,
    aero_controls,
    aero_experiment as ex,
    flight_power,
    flight_validation as fv,
)
from . import measured_flights, measured_import
from .flight_power_panel import LOG_FILES, _breakable, _count
from .page import (
    Disclosure,
    Notice,
    Prose,
    go_to,
    primary,
    read_only,
    rows,
    tab_order,
    text_columns,
    whole_rows,
)
from .theme import card, label


FILE_FILTER = "Aerodynamics experiment (*.aero)"
# These two documented flights have the same airframe and different recording sessions.
PAIRS = {"atlantiksolar-curve": "atlantiksolar-dawn", "atlantiksolar-dawn": "atlantiksolar-curve"}


def _step(button, blocked):
    """Enable one button of the flight test, or say in its tooltip what enables it."""
    button.setEnabled(not blocked)
    button.setToolTip(blocked)


def _progress(record):
    """What the flight test has just done, and what comes next."""
    if record is None:
        return "Fix the prediction, fit it to flight A, then test it on another flight of the same aircraft."
    if record.first is None:
        return "The prediction is fixed. Next, fit its drag to flight A."
    if record.predicted is None:
        fitted, frozen = record.first.fitted_drag_area_m2, record.case.parasite_drag_area_m2
        return (
            f"Flight A fits best with a drag area of {round(fitted, 4):g} m². The prediction had "
            f"{round(frozen, 4):g} m². Next, test the fit on flight B."
        )
    return "The test is done. The answer is under Test on flight B."


def _verdict(record):
    """What the test on flight B says, in a sentence. The fit has seen flight A only."""
    if copied := fv.copy_note(record):
        return copied
    before, after = record.baseline, record.predicted
    if any(bool(p.refusal) != bool(q.refusal) for p, q in zip(before.points, after.points)):
        return "The two scores cover different airspeeds, so they do not compare directly."
    if before.rmse_w is None or after.rmse_w is None:
        return "The model has no prediction at these airspeeds."
    change = f"from {before.rmse_w:.2f} W to {after.rmse_w:.2f} W"
    if after.rmse_w < before.rmse_w:
        return f"Fitting the drag to flight A cut the typical error on flight B {change}."
    return (
        f"Fitting the drag to flight A did not help on flight B: its typical error went {change}."
    )


def _text():
    widget = label()
    widget.setWordWrap(True)
    widget.setTextFormat(Qt.PlainText)
    widget.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return widget


def _own(check):
    if check.measured:
        return check.own[1], check.own[2]
    return check.log, check.check_settings()


def _flight_data(check):
    log, settings = _own(check)
    return {
        "own": ex.flight_source(log),
        "own_settings": aero_codec.encode(settings),
        "selected": ex.flight_source(check.log, check.measured.key) if check.measured else None,
        "settings": aero_codec.encode(check.check_settings()),
    }


def _restore_flight(check, data):
    ex.fields(data, "own own_settings selected settings")
    own_log, key = None, ""
    if data["own"] is not None:
        own_log, own_key = ex.read_source(data["own"])
        if own_key:
            raise ValueError("A bundled flight cannot replace the user's own flight.")
    if data["selected"] is not None:
        _, key = ex.read_source(data["selected"])
        if not key:
            raise ValueError("No bundled flight was selected.")
    own_settings = aero_codec.decode(data["own_settings"], flight_power.Settings)
    settings = aero_codec.decode(data["settings"], flight_power.Settings)
    check.restore_comparison(own_log, own_settings, key, settings)


def _results(panel, *, version=ex.FORMAT):
    results = ex.outcomes(
        panel.result,
        panel.endurance.chain,
        panel.endurance.result,
        panel.design_sweep.result,
        panel.flight_power.result,
    )
    if version != ex.V1:
        card = panel.endurance
        results["optimisation"] = ex.optimisation(
            card.case(), card.drive_limits(), card.chain, card.result, panel.design_sweep.result
        )
        band = card.band_card.band_result()
        if band is not None:
            results["endurance_band"] = band.to_dict()
        if panel.design_search.result is not None:
            results["design_search"] = panel.design_search.result.to_dict()
    return results


def _restore_band(panel, controls, saved, parent):
    """Run the bounded replay away from Qt and install only a verified band."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QProgressDialog

    card = panel.endurance
    args = (
        card.case(),
        card.chain_speed.value(),
        card.drive_limits(),
        controls["endurance_band"],
        saved,
    )
    if parent is None:
        fresh = ex.replay_band(*args)
    else:
        stop = Event()
        progress = QProgressDialog("Checking saved endurance bands…", "Cancel", 0, 0, parent)
        progress.setWindowTitle("Open experiment")
        progress.setAutoClose(False)
        timer = QTimer(progress)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(ex.replay_band, *args, cancelled=stop.is_set)
            timer.timeout.connect(lambda: progress.accept() if future.done() else None)
            timer.start(30)
            try:
                if not progress.exec():
                    stop.set()
                    raise ValueError("Opening was cancelled.")
                fresh = future.result()
            finally:
                timer.stop()
                progress.deleteLater()
    card.band_card.restore_band(fresh)
    if card.band_card.band_result() is None:
        raise ValueError("The saved band settings cannot be shown in this version.")


class ExperimentBar(QWidget):
    """The frozen flight test, beside its flight. The buttons that open and save the whole workspace sit by the tabs."""

    opened = Signal(object)

    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.check = panel.flight_power
        self.record = None
        self.path = None
        self.open_button = QPushButton("Open experiment…")
        self.open_button.clicked.connect(self.open_dialog)
        self.save_button = QPushButton("Save experiment…")
        self.save_button.setToolTip(
            "Save all four steps in one .aero file. The aircraft of Configuration is saved with its project."
        )
        self.save_button.clicked.connect(self.save)
        for button in (self.open_button, self.save_button):
            panel.steps.buttons.addWidget(button)
        self.message = Notice()
        panel.steps.layout().insertWidget(1, self.message)
        panel.design_sweep.drive_button.clicked.connect(self.show_drive_limits)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = self._test_card()
        outer.addWidget(self.frame)
        side, main = self.check.side.layout(), self.check.main.layout()
        side.insertWidget(1, self)
        self.scores = self._score_card()
        main.insertWidget(0, self.scores)
        tab_order(panel.steps.top, panel.steps.stack)
        tab_order(self.check.side, self.scores, self.check.main)
        self._display(None)
        self._mark_saved()

    def _test_card(self):
        """Three numbered buttons. Only the next one can be pressed, and it is green. A tick marks what is done."""
        frame, layout = card()
        layout.addWidget(label("Two-flight test", "section"))
        self.progress = Prose()
        layout.addWidget(self.progress)
        self.freeze_button = QPushButton("Freeze prediction")
        self.freeze_button.clicked.connect(self.freeze)
        self.fit_button = QPushButton("Fit current flight as A")
        self.fit_button.clicked.connect(self.fit)
        self.test_button = QPushButton("Test on flight B…")
        self.test_button.clicked.connect(self.test_second)
        self.clear_button = QPushButton("Clear test")
        self.clear_button.clicked.connect(self.clear_test)
        steps = QGridLayout()
        steps.setColumnStretch(1, 1)
        layout.addLayout(steps)
        self.marks = []
        for row, button in enumerate((self.freeze_button, self.fit_button, self.test_button)):
            mark = label("", "step")
            mark.setAlignment(Qt.AlignCenter)
            mark.setMinimumWidth(36)  # a tick is wider than a number
            self.marks.append(mark)
            steps.addWidget(mark, row, 0)
            steps.addWidget(button, row, 1)
        layout.addWidget(self.clear_button)
        self.problem = Notice(warning=True)
        layout.addWidget(self.problem)
        self.score = _text()  # what was frozen, fitted and tested, with the files and their hashes
        self.evidence = Disclosure("What this test used", self.score)
        layout.addWidget(self.evidence)
        return frame

    def _score_card(self):
        """The answer of the test: flight B's error before and after the fit to flight A."""
        frame, layout = card()
        layout.addWidget(label("Test on flight B", "section"))
        fields = QGridLayout()
        layout.addLayout(fields)
        self.original = label("", "metric")
        self.calibrated = label("", "metric")
        self.before = Prose()
        self.after = Prose()
        for i, (name, value, note) in enumerate(
            (
                ("Flight B · Original prediction", self.original, self.before),
                ("Flight B · Calibrated on A", self.calibrated, self.after),
            )
        ):
            fields.setColumnStretch(i, 1)
            fields.addWidget(label(name, "muted"), 0, i)
            fields.addWidget(value, 1, i)
            fields.addWidget(note, 2, i)
        self.verdict = label()
        self.verdict.setWordWrap(True)
        layout.addWidget(self.verdict)
        self.notes = _text()  # what the two recordings leave open, and why speeds were refused
        self.notes_row = Disclosure("", self.notes)
        self.points = QTableWidget(0, 6)
        self.points.setAccessibleName("Flight B measured power and prediction errors")
        read_only(self.points)
        self.points.setHorizontalHeaderLabels(
            (
                "Airspeed\n(m/s)",
                "Measured\n(W)",
                "Original\n(W)",
                "Original\nerror (W)",
                "Fit from A\n(W)",
                "Fit\nerror (W)",
            )
        )
        text_columns(self.points, range(6), 0)
        self.points.verticalHeader().hide()
        self.details = Disclosure("Flight B at each airspeed", whole_rows(self.points, 12))
        layout.addLayout(rows(self.notes_row, self.details))
        return frame

    def show_drive_limits(self):
        go_to(self.panel.endurance.drive_inputs["max_motor_c"], focus=True)

    def show_test(self):
        """Go to the flight test, with the next thing to press in focus."""
        record = self.record
        if record is None:
            action = self.check.flight if self.check.log is None else self.freeze_button
        elif record.first is None:
            action = self.fit_button
        elif record.predicted is None:
            action = self.test_button
        else:
            action = self.details.toggle
        go_to(action, focus=True)

    def _show_scores(self, record):
        tested = record is not None and record.predicted is not None
        self.scores.setVisible(tested)
        self.details.set_open(False)
        self.points.setRowCount(0)
        if not tested:
            return
        self.verdict.setText(_verdict(record))
        self._show_notes(record)
        scores = fv.results(record)
        for key, metric, note in (
            ("baseline", self.original, self.before),
            ("predicted", self.calibrated, self.after),
        ):
            score = scores[key]
            metric.setText(f"{score['rmse_w']:.2f} W RMSE")
            note.setText(
                f"Bias {score['bias_w']:+.2f} W ({score['bias_pct']:+.1f}%) · {score['count']} of {len(score['points'])} speeds"
            )
        self.points.setRowCount(len(record.baseline.points))
        for row, (before, after) in enumerate(
            zip(record.baseline.points, record.predicted.points, strict=True)
        ):
            values = (
                before.airspeed_m_s,
                before.measured_power_w,
                before.predicted_power_w,
                before.error_w,
                after.predicted_power_w,
                after.error_w,
            )
            for column, number in enumerate(values):
                text = (
                    "Refused"
                    if number is None
                    else f"{number:+.2f}"
                    if column in (3, 5)
                    else f"{number:.2f}"
                )
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignRight | Qt.AlignVCenter)
                self.points.setItem(row, column, item)

    def _show_notes(self, record):
        """Say in the row's title whether the evidence is complete, and inside it what is missing."""
        status, *notes = fv.measurement_notes(record)
        for title, check in (("original", record.baseline), ("fit from A", record.predicted)):
            notes.extend(
                f"B ({title}) · {p.airspeed_m_s:g} m/s · {p.refusal}"
                for p in check.points
                if p.refusal
            )
        warnings = dict.fromkeys((*record.baseline.warnings, *record.predicted.warnings))
        notes.extend(f"Flight B · {warning}" for warning in warnings)
        self.notes_row.set_title(status.rstrip("."))
        self.notes_row.set_hint(_count(len(notes), "note"))
        self.notes.setText(_breakable("\n".join(notes)))

    def _display(self, record):
        frozen = ex.prediction(record) if record is not None else None
        self._show_scores(record)
        self.record = record
        self.problem.clear()
        self.progress.setText(_progress(record))
        done = (record, record and record.first, record and record.predicted)
        for number, (mark, stage) in enumerate(zip(self.marks, done), 1):
            mark.setText(str(number) if stage is None else "✓")
        again = "choose Clear test, then Freeze prediction."
        freeze = fit = test = clear = ""
        if record is None:
            fit = "Choose Freeze prediction first."
            test = "Choose Freeze prediction first, then Fit current flight as A."
            clear = "There is no test to clear. Freeze prediction starts one."
        else:
            freeze = "A prediction is already frozen. To freeze another, choose Clear test."
            if record.first is None:
                test = "Choose Fit current flight as A first."
            else:
                fit = f"Flight A is already fitted. To fit another flight, {again}"
            if record.predicted is not None:
                test = f"Flight B is already tested. To test another flight, {again}"
        _step(self.freeze_button, freeze)
        _step(self.fit_button, fit)
        _step(self.test_button, test)
        _step(self.clear_button, clear)
        for button in (self.freeze_button, self.fit_button, self.test_button):
            primary(button, button.isEnabled())
        self.clear_button.setVisible(record is not None)
        self.evidence.setVisible(record is not None)
        self.test_button.setText("Test on flight B…")
        if record is None:
            self.score.clear()
            return
        names = []
        if record.aircraft in PAIRS:
            key = PAIRS[record.aircraft]
            self.test_button.setText(
                "Test on dawn flight" if key.endswith("dawn") else "Test on speed sweep"
            )
        for stage, check in (("A", record.first), ("B", record.predicted)):
            if check:
                names.append(
                    f"{stage} · {check.log.source_name} · SHA-256 {check.log.source_sha256[:12]}"
                )
        proof = f"Prediction {ex.prediction_id(frozen)[:16]} · {len(frozen['level_power'])} reference speeds"
        facts = fv.summary(
            record,
            include_test_scores=False,
            include_notes=record.predicted is None,  # afterwards they are beside flight B's scores
        )
        self.score.setText(_breakable("\n".join((facts, proof, *names))))

    def _notice(self, text):
        self.problem.setText(_breakable(text))

    def _commit_inputs(self):
        for spin in self.panel.findChildren(QAbstractSpinBox):
            if spin.hasFocus():
                spin.interpretText()

    def _advance(self, step):
        self._commit_inputs()
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            self._display(step())
        except (OSError, ValueError, ArithmeticError) as error:
            self._notice(str(error))
        finally:
            QGuiApplication.restoreOverrideCursor()

    def freeze(self):
        key = self.check.flight.currentData()
        if key and key not in PAIRS:
            self._notice(
                "The independent test needs two flights of the same aircraft. Choose the AtlantikSolar speed sweep or dawn flight, or use your own aircraft."
            )
            return
        self._advance(lambda: fv.freeze(self.check.case(), self.check.check_settings(), key))

    def fit(self):
        if self.check.log is None:
            self._notice("Use Compare with flight log… to open flight A first.")
            return
        self._advance(
            lambda: fv.calibrate(self.record, self.check.log, self.check.flight.currentData())
        )

    def test_second(self):
        if self.record.aircraft:
            key = PAIRS[self.record.aircraft]
            self._test(lambda: fv.test_flight(self.record, measured_flights.flight(key).log, key))
            return
        filename, _ = QFileDialog.getOpenFileName(self, "Test on flight B", "", LOG_FILES)
        if not filename:
            return

        def test():
            try:
                dataset = measured_import.import_file(filename)
            except measured_import.NoTimeColumn:
                path = Path(filename)
                log = flight_power.read_points(path.read_bytes(), path.name)
            else:
                log, _ = self.check._read(dataset)
            return fv.test_flight(self.record, log)

        self._test(test)

    def _test(self, step):
        self._advance(step)
        if self.record.predicted is not None:  # in a narrow window the answer is further down
            go_to(self.scores, top=True)

    def clear_test(self):
        if (
            QMessageBox.question(
                self,
                "Clear flight test?",
                "Remove the frozen prediction and its scores from this workspace? Saved files stay unchanged.",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        ):
            self._display(None)
            self.message.setText("Flight test cleared. The live comparison is unchanged.")

    def _inputs(self):
        # Avoid re-encoding a long recording on every close. Imported signals are immutable.
        log, settings = _own(self.check)
        controls = aero_controls.capture(self.panel)
        # A row opened to read it, or another curve on a chart, is no change to the experiment.
        del controls["inspector"], controls["channel"], controls["design_sweep"]["view"]
        return ex.fingerprint(
            {
                "controls": controls,
                "aircraft": self.check.flight.currentData(),
                "settings": aero_codec.encode(self.check.check_settings()),
                "own_settings": aero_codec.encode(settings),
                "source": None if log is None else [log.source_sha256, log.airspeed_choice.name],
            }
        )

    def _mark_saved(self):
        self.saved_inputs = self._inputs()
        self.saved_record = self.record

    def dirty(self):
        self._commit_inputs()
        try:
            return self.record is not self.saved_record or self._inputs() != self.saved_inputs
        except ValueError:
            # Unsupported inputs must not prevent the user from discarding edits and closing.
            return True

    def confirm_changes(self, opening=None):
        if not self.dirty():
            return True
        answer = QMessageBox.question(
            self,
            "Save Aerodynamics experiment?",
            "The Aerodynamics experiment has unsaved changes. Save it before continuing?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Save and self.save():
            # A staged copy of the file just overwritten is stale. Keep the newly saved workspace.
            return opening is None or self.path.resolve() != opening.resolve()
        return answer == QMessageBox.Discard

    def data(self):
        self._commit_inputs()
        if self.check.dataset is not None and self.check.log is None:
            raise ValueError("Select a usable airspeed signal before saving.")
        if self.check.result and len(self.check.result.points) > flight_power.MOST_POINTS:
            raise ValueError("Choose a wider airspeed band to save at most 40 speed groups.")
        return {
            "controls": aero_controls.capture(self.panel),
            "flight": _flight_data(self.check),
            "validation": ex.validation_data(self.record),
            "results": _results(self.panel),
        }

    def save(self):
        self._commit_inputs()
        filename, _ = QFileDialog.getSaveFileName(
            self, "Save Aerodynamics experiment", str(self.path or "experiment.aero"), FILE_FILTER
        )
        if not filename:
            return False
        path = Path(filename)
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            ex.save(path, self.data())
        except (OSError, ValueError, ArithmeticError) as error:
            self.message.setText(_breakable(f"Could not save the experiment. {error}"))
            return False
        finally:
            QGuiApplication.restoreOverrideCursor()
        self.path = path
        self._mark_saved()
        self.message.setText(
            _breakable(
                f"Saved {path.name}. The experiment includes selected flight signals and source names."
            )
        )
        return True

    def restore(self, path, *, parent=None):
        data, version = ex.read_for_replay(path)
        controls = data["controls"]
        legacy = version == ex.V1
        aero_controls.restore(
            self.panel, controls if legacy else ex.core_fields(controls), legacy=legacy
        )
        _restore_flight(self.check, data["flight"])
        record = ex.restore_validation(data["validation"])
        if record and record.aircraft and record.aircraft not in PAIRS:
            raise ValueError("The frozen aircraft has no matching pair of flights.")
        if "endurance_band" in controls:
            _restore_band(self.panel, controls, data["results"]["endurance_band"], parent)
        if "design_search" in controls:
            self.panel.design_search.restore(
                ex.search_spec(controls), data["results"]["design_search"]
            )
        flight = self.check.measured
        saved, corrected = ex.with_corrections(
            data["results"], flight.key if flight else "", self.check.result
        )
        ex.verify(saved, _results(self.panel, version=version))
        self._display(record)
        self.path = path
        self._mark_saved()
        self.message.setText(
            _breakable(
                f"Opened {path.name}. Recomputed results match the saved experiment."
                + (
                    " Selected designs checked. The full search was not repeated."
                    " Use command-line replay to verify all restart counts and their order."
                    if "design_search" in controls
                    else ""
                )
                + (
                    " This earlier file has all design and drive limits off."
                    if version == ex.V1
                    else ""
                )
                + (f" {corrected}" if corrected else "")
            )
        )

    def open_dialog(self):
        filename, _ = QFileDialog.getOpenFileName(
            self, "Open Aerodynamics experiment", "", FILE_FILTER
        )
        if not filename:
            return
        # Construct off screen. A parse, model or verification failure never edits the live widgets.
        fresh = type(self.panel)()
        QGuiApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            fresh.experiment.restore(Path(filename), parent=self.panel)
        except (
            OSError,
            ValueError,
            ArithmeticError,
            TypeError,
            KeyError,
            IndexError,
            RecursionError,
        ) as error:
            fresh.deleteLater()
            self.message.setText(
                _breakable(
                    f"Could not open the experiment. {error} The current experiment is unchanged."
                )
            )
            return
        finally:
            QGuiApplication.restoreOverrideCursor()
        if not self.confirm_changes(Path(filename)):
            fresh.deleteLater()
            return
        fresh.steps.show_step(self.panel.steps.current())
        self.opened.emit(fresh)
