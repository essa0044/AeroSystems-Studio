"""The window Ask the guides: a question, the excerpts that answer it and, when asked for, a model's explanation.

A model can be asked only once the tutor is set up with Ollama (Help → Set up the tutor…, aerostudio/tutor_setup.py).
The window then starts with Ollama, its own address and the chosen model. The other interfaces stay, as not tried.
"""

import logging
import re
import threading
from dataclasses import replace
from pathlib import PurePosixPath

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLineEdit,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import settings, tutor
from .crashes import unexpected_error_message
from .guides import Guides, show_markdown
from .page import usable
from .theme import button, caption, label

# The owner's decision of 18 December 2026: Set up the tutor and the guides offer Ollama, and the other interfaces
# stay, labelled as not tried. Only Ollama has been tried (docs/tutor.md).
INTERFACES = {
    "Ollama": "openai",
    "Another OpenAI-compatible server (not tried)": "openai",
    "Anthropic Messages API (not tried)": "anthropic",
}
NOT_SET_UP = (
    "To let a language model explain the excerpts, set up the tutor in Help → Set up the tutor… "
    "It needs Ollama."
)

SOURCE = "Open in the guide:"  # before each excerpt's link


def literal(text: str) -> str:
    """Markdown that shows a text as it is, so that no heading, link, image or HTML in it takes effect."""
    return re.sub(r"([!-/:-@\[-`{-~])", r"\\\1", text)


def markdown(response: tutor.Response) -> str:
    """A response as Markdown. Only the guides' own text keeps its formatting."""
    parts = [f"**Question:** {literal(response.question)}"]
    if (answer := response.explanation) and answer.text:
        parts += [f"### {tutor.EXPLANATION_LABEL}", f"**Model:** {literal(answer.model)}"]
        parts += [literal(line.strip()) for line in answer.text.splitlines() if line.strip()]
    elif answer:
        parts.append(f"**No explanation by a model:** {literal(answer.reason)}")
    if not response.excerpts:
        parts += [
            "### Not covered",
            "Studio's guides do not cover this question, as far as the tutor can tell. Try the name of a quantity, "
            "a setting or a file.",
        ]
    for item in response.excerpts:
        guide, section = PurePosixPath(item.path).name, item.id.partition("#")[2]
        parts += [
            f"### {literal(f'{item.title}: {item.heading}')}",
            f"{SOURCE} [{literal(item.id)}]({guide}#{section})",
            item.text.replace("](#", f"]({guide}#"),  # a link inside the guide that it comes from
        ]
    return "\n\n".join([*parts, "---", *(literal(text) for text in response.limitations)])


class _Signals(QObject):
    done = Signal(int, object)


class _Explain(QRunnable):
    """One request to a model, off the interface's thread."""

    def __init__(self, serial, response, provider):
        super().__init__()
        self.serial, self.response, self.provider = serial, response, provider
        self.cancelled = threading.Event()
        self.signals = _Signals()

    def run(self):
        try:
            response = tutor.explain(self.response, self.provider, self.cancelled)
        except Exception:
            logging.getLogger(__name__).exception("A request to a model failed")
            reason = unexpected_error_message("An unexpected error occurred.")
            answer = tutor.Explanation(self.provider.model, reason=reason)
            response = replace(self.response, explanation=answer)
        if (
            not self.cancelled.is_set()
        ):  # nobody waits then, and Qt may be gone because the program ends
            self.signals.done.emit(self.serial, response)


class AskGuides(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ask the guides")
        screen = self.screen().availableGeometry()
        self.resize(min(760, int(screen.width() * 0.92)), min(680, int(screen.height() * 0.86)))
        self.job, self._serial = None, 0
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 13, 16, 12)
        layout.addWidget(label("Ask the guides", "title"))
        scope = label(
            "Studio looks for your words in its own guides, on this computer, and quotes what it finds. The guides "
            "are in English.",
            "muted",
        )
        scope.setWordWrap(True)
        layout.addWidget(scope)

        row = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("For example: What does RMSE mean?")
        self.ask_button = button("Ask", self.ask, "primary")
        self.ask_button.setDefault(True)  # Enter in any of the fields asks
        row.addWidget(caption("Question", self.question))
        row.addWidget(self.question, 1)
        row.addWidget(self.ask_button)
        layout.addLayout(row)

        self.use_model = QCheckBox("Ask a model to explain the excerpts")
        layout.addWidget(self.use_model)
        self.setup_note = label(NOT_SET_UP, "muted")
        self.setup_note.setWordWrap(True)
        layout.addWidget(self.setup_note)
        self.model_part = self._model_part()
        self.model_part.hide()
        self.use_model.toggled.connect(self.model_part.setVisible)
        layout.addWidget(self.model_part)
        state, model = settings.tutor()
        # Ollama is the first interface, and its own address the default
        if state == settings.OLLAMA:
            self.model.setText(model)
            self.use_model.setChecked(True)
            self.setup_note.hide()
        else:
            usable(self.use_model, False)

        self.status = label()
        self.status.setWordWrap(True)
        self.status.hide()
        layout.addWidget(self.status)
        self.answer = QTextBrowser()
        self.answer.setAccessibleName("Answer")
        self.answer.setOpenLinks(False)
        self.answer.anchorClicked.connect(self.open_link)
        self.answer.document().setDocumentMargin(15)
        layout.addWidget(self.answer, 1)
        close = QDialogButtonBox(QDialogButtonBox.Close)
        close.rejected.connect(self.reject)
        layout.addWidget(close)

    def _model_part(self):
        part = QWidget()
        grid = QGridLayout(part)
        grid.setContentsMargins(22, 0, 0, 0)
        self.interface = QComboBox()
        for text, kind in INTERFACES.items():
            self.interface.addItem(text, kind)
        self.address, self.model, self.key_variable = QLineEdit(), QLineEdit(), QLineEdit()
        self.model.setPlaceholderText("The name of a model that the server has")
        self.key_variable.setPlaceholderText("Only for a server that needs a key")
        self.interface.currentIndexChanged.connect(self._show_default_address)
        self._show_default_address()
        for number, (text, field) in enumerate(
            (
                ("Interface", self.interface),
                ("Server address", self.address),
                ("Model", self.model),
                ("Environment variable with the key", self.key_variable),
            )
        ):
            grid.addWidget(caption(text, field), number, 0)
            grid.addWidget(field, number, 1)
        self.allow_remote = QCheckBox(
            "Send the next question and its excerpts to a server outside this computer"
        )
        grid.addWidget(self.allow_remote, 4, 0, 1, 2)
        return part

    def _show_default_address(self):
        self.address.setPlaceholderText(tutor.PROVIDERS[self.interface.currentData()][0])

    def ask(self):
        self.stop()
        allow_remote = self.allow_remote.isChecked()
        self.allow_remote.setChecked(False)  # the permission holds for one question
        try:
            response = tutor.ask(self.question.text())
        except tutor.TutorError as error:
            self.answer.clear()
            self._say(str(error))
            self.question.setFocus()
            return
        show_markdown(self.answer, markdown(response))
        self._say("")
        if not (self.use_model.isEnabled() and self.use_model.isChecked()):
            return  # the box is unavailable until the tutor is set up
        provider = tutor.Provider(
            self.model.text(),
            self.interface.currentData(),
            self.address.text(),
            self.key_variable.text(),
            allow_remote,
        )
        self._say("Waiting for the model. You can read the excerpts or ask another question.")
        self.job = _Explain(self._serial, response, provider)
        self.job.signals.done.connect(self._finish)
        QThreadPool.globalInstance().start(self.job)

    def stop(self):
        """Give up a request that is under way, and ignore its answer."""
        self._serial += 1
        if self.job is not None:
            self.job.cancelled.set()

    def done(self, result):
        self.stop()
        super().done(result)

    def _finish(self, serial, response):
        if serial != self._serial:
            return
        self._say("")
        bar = self.answer.verticalScrollBar()
        place, top = bar.value(), self._excerpts_top()
        show_markdown(self.answer, markdown(response))
        # The explanation comes above the excerpts: a reader further down keeps the place
        bar.setValue(place + round(self._excerpts_top() - top) if place else 0)

    def _excerpts_top(self):
        """Where the first excerpt starts in the answer."""
        document = self.answer.document()
        block = document.find(SOURCE).block()
        return document.documentLayout().blockBoundingRect(block).top()

    def _say(self, text):
        self.status.setText(text)
        self.status.setHidden(not text)

    def open_link(self, target):
        """Open an excerpt's section, or a link inside an excerpt, as the guide viewer does."""
        if target.scheme() == "https":
            QDesktopServices.openUrl(target)
        elif target.isRelative():
            guides = Guides("Ask the guides", self)
            name = f"docs/{target.path()}"  # every guide that the tutor quotes is in docs
            guides.display(name, remember=False, fragment=target.fragment())
            guides.exec()
