"""The window Set up the tutor: it looks for Ollama on this computer and remembers whether to use it (docs/tutor.md).

The Home page asks once whether to set up the tutor and opens this window, and Help → Set up the tutor… opens it
later. The check is one GET request to Ollama's own address on this computer, off the interface's thread. The answer
goes to Studio's settings file (aerostudio/settings.py), which Help → Ask the guides… reads when it opens.
"""

import html
import logging
import sys
import threading

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, Signal
from PySide6.QtWidgets import QComboBox, QDialog, QHBoxLayout, QLabel, QVBoxLayout, QWidget

from . import settings, tutor
from .crashes import unexpected_error_message
from .theme import button, caption, label, warn

TITLE = "Set up the tutor"
# "Language model": in Studio, a model is also an aircraft's, a battery's or a wing's
INTRO = (
    "The tutor lets a language model on this computer explain the excerpts that Help → Ask the guides… quotes. "
    "It needs Ollama, a free program that runs such models on your computer. Studio installs neither Ollama nor a "
    "model, and the excerpts answer without them."
)
PULL = f"ollama pull {tutor.RECOMMENDED_MODEL}"
# Where to type the command: Ollama's guide for Windows names Command Prompt and PowerShell. The command has a line
# of its own, so that it is read and copied whole.
TERMINAL = "Command Prompt or PowerShell" if sys.platform == "win32" else "a terminal"
PULL_STEP = f"In {TERMINAL}, pull the model that Studio recommends:<br><b>{PULL}</b>"
# What closing the window waits for a check: it gives up within 0.05 s of being told to
STOP_SECONDS = 1


class _Signals(QObject):
    done = Signal(int, object)


class _Check(QRunnable):
    """One look for Ollama, off the interface's thread. Sends the models found, or the TutorError that says why none."""

    def __init__(self, serial):
        super().__init__()
        self.serial = serial
        self.cancelled, self.ended = threading.Event(), threading.Event()
        self.signals = _Signals()

    def run(self):
        try:
            if self.cancelled.is_set():
                return
            try:
                found = tutor.ollama_models(cancelled=self.cancelled)
            except tutor.TutorError as error:
                found = error
            except Exception:
                logging.getLogger(__name__).exception("The check for Ollama failed")
                found = tutor.TutorError(unexpected_error_message("An unexpected error occurred."))
            # Once cancelled, nobody waits, and Qt may be gone because the program ends
            if not self.cancelled.is_set():
                self.signals.done.emit(self.serial, found)
        finally:
            self.ended.set()


class TutorSetup(QDialog):
    """Looks for Ollama when it opens, and on Check again. Use the tutor and Don't use the tutor remember the answer;
    closing the window leaves it as it was."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE)
        self.setMinimumWidth(min(600, int(self.screen().availableGeometry().width() * 0.92)))
        self.job, self._serial = None, 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 12)
        layout.setSpacing(10)
        layout.addWidget(label(TITLE, "title"))
        intro = label(INTRO, "muted")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        state, model = settings.tutor()
        self.answer_note = label(
            {
                settings.OLLAMA: f"Now: the tutor uses {model} in Ollama.",
                settings.DECLINED: "Now: the tutor is off.",
            }.get(state, "")
        )
        self.answer_note.setTextFormat(Qt.TextFormat.PlainText)  # a model's name is only text
        self.answer_note.setHidden(state == settings.UNANSWERED)
        layout.addWidget(self.answer_note)
        self.chosen = model

        self.outcome = QLabel()
        self.outcome.setTextFormat(Qt.TextFormat.RichText)
        self.outcome.setWordWrap(True)
        self.outcome.setOpenExternalLinks(True)  # ollama.com, in the browser
        self.outcome.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        layout.addWidget(self.outcome)
        self.choice = QWidget()
        row = QHBoxLayout(self.choice)
        row.setContentsMargins(0, 0, 0, 0)
        self.models = QComboBox()
        self.models.setAccessibleName("Model")
        row.addWidget(caption("Model", self.models))
        row.addWidget(self.models, 1)
        self.choice.hide()
        layout.addWidget(self.choice)
        layout.addStretch()

        buttons = QHBoxLayout()
        self.check_button = button("Check again", self.check)
        self.decline_button = button("Don't use the tutor", self.decline)
        self.use_button = button("Use the tutor", self.use, "primary")
        close = button("Close", self.reject)
        buttons.addWidget(self.check_button)
        buttons.addStretch()
        for control in (self.decline_button, self.use_button, close):
            buttons.addWidget(control)
        for control in (self.check_button, self.decline_button, close):
            control.setAutoDefault(False)
        self.use_button.setDefault(True)
        layout.addLayout(buttons)
        self.check()

    def check(self):
        """Look for Ollama, off the interface's thread."""
        self.stop()
        self._show(f"<b>Looking for Ollama</b> at {tutor.OLLAMA}…")
        self.check_button.setEnabled(False)
        self.job = _Check(self._serial)
        self.job.signals.done.connect(self._finish)
        QThreadPool.globalInstance().start(self.job)

    def stop(self):
        """Give up a check that is under way and wait until its worker has ended, so that none outlives the window.

        A check that still waits for a thread of the pool is taken off the pool's queue instead, so it never runs."""
        self._serial += 1
        job, self.job = self.job, None
        if job is None:
            return
        job.cancelled.set()
        try:
            taken = QThreadPool.globalInstance().tryTake(job)
        except RuntimeError:  # it has ended, and the pool has deleted its Qt part
            taken = True
        if not taken:
            job.ended.wait(STOP_SECONDS)

    def done(self, result):
        self.stop()
        super().done(result)

    def _finish(self, serial, found):
        if serial != self._serial:
            return
        self.job = None
        self.check_button.setEnabled(True)
        self._report(found)
        self._fit()

    def _report(self, found):
        """Say what the check found: no Ollama, another program at its address, Ollama without a model, or the models
        to choose from.

        The command is in bold on a line of its own, not in a generic monospace font, which Qt may match to a symbol
        font (SHELL-13)."""
        if isinstance(found, tutor.TutorError):
            self._show(
                f"<b>Studio cannot reach Ollama on this computer.</b> {self._unreachable(found)}"
            )
            return
        # Only a model whose name the settings can keep is offered (settings.can_keep())
        models = [name for name in found.models if settings.can_keep(name)]
        notes = self._left_out(found, len(found.models) - len(models))
        if not models:
            self._show(
                "<b>Ollama is running, but it has no model that can explain the excerpts.</b>"
                f"{notes}<br>{PULL_STEP}<br>Then select <b>Check again</b>."
            )
            return
        count = len(models)
        self._show(
            f"<b>Ollama is running with {count} model{'s' if count > 1 else ''} that can explain the "
            f"excerpts.</b> Choose one and select <b>Use the tutor</b>. Studio recommends "
            f"{tutor.RECOMMENDED_MODEL}." + notes
        )
        for name in models:
            shown = f"{name} (recommended)" if name == tutor.RECOMMENDED_MODEL else name
            self.models.addItem(shown, name)
        for preferred in (self.chosen, tutor.RECOMMENDED_MODEL):
            if (index := self.models.findData(preferred)) >= 0:
                self.models.setCurrentIndex(index)
                break
        self.choice.show()
        self.use_button.setEnabled(True)

    @staticmethod
    def _unreachable(error):
        """Why Studio cannot reach Ollama, and what to do: get Ollama, or free its address for it."""
        reason = html.escape(str(error))
        if isinstance(error, tutor.NotOllama):
            # Installing and starting Ollama cannot help while another program holds its address
            return (
                f"{reason} Another program may be using the address that Ollama needs. Close that program, "
                "start Ollama and then select <b>Check again</b>."
            )
        steps = (
            'Install Ollama from <a href="https://ollama.com">ollama.com</a>.',
            "Start Ollama.",
            PULL_STEP,
        )
        return (
            f"{reason}<ol>{''.join(f'<li>{step}</li>' for step in steps)}</ol>"
            "Then select <b>Check again</b>."
        )

    @staticmethod
    def _left_out(found, long_names):
        """Says how many models Studio does not offer, and why."""
        notes = ""
        if count := len(found.left_out):
            which = "models that write" if count > 1 else "model that writes"
            notes += f"<br>Studio leaves out {count} {which} no text or that Ollama runs on another computer."
        if long_names:
            which = "models whose names have" if long_names > 1 else "model whose name has"
            notes += f"<br>Studio leaves out {long_names} {which} more than {settings.MODEL_LIMIT} characters."
        return notes

    def _show(self, text):
        """Say what the check found, and offer a model only when it found one."""
        self.outcome.setText(text)
        self.models.clear()
        self.choice.hide()
        self.use_button.setEnabled(False)

    def _fit(self):
        """Grow the window until all of its wrapped text shows: Qt keeps a window at the size of what it first said."""
        if not self.isVisible():
            return  # showing it sizes it
        self.layout().activate()
        height = self.heightForWidth(self.width())
        if height > self.height():
            self.resize(self.width(), height)

    def use(self):
        model = self.models.currentData()
        if model and self._remember(settings.OLLAMA, model):
            self.accept()

    def decline(self):
        if self._remember(settings.DECLINED):
            self.accept()

    def _remember(self, *answer):
        try:
            settings.set_tutor(*answer)
        except OSError as error:
            warn(self, TITLE, str(error))
            return False
        return True


def run_setup(parent=None) -> int:
    """Open Set up the tutor and wait until it closes. Returns its result: Accepted once there is an answer."""
    dialog = TutorSetup(parent)
    try:
        return dialog.exec()
    finally:
        dialog.stop()  # exec() also returns, without closing the window, when the application quits
        dialog.deleteLater()
