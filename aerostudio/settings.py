"""Studio's own settings: what a user chose, kept between sessions in an INI file of their own (docs/tutor.md).

The file is ``AeroSystems Studio/settings.ini`` in the user's configuration folder: ``%APPDATA%`` on Windows and
``~/.config`` on Linux and macOS, for the Windows build, the source launcher and a pip install alike. The environment
variable ``AEROSTUDIO_SETTINGS`` names another INI file instead. ``temporary()`` points it at a new file, so that the
tests, ``tests/startup_smoke.py``, ``tools/screenshots.py`` and the Windows package check never read or write the
user's own settings.

Only the tutor's answer is kept in it: whether to use it, and the Ollama model that it uses. The aircraft that a user
builds in the Sandbox are kept beside it, in the folder ``aircraft`` (sandbox_builder.py).
"""

import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QDir, QSettings

VARIABLE = "AEROSTUDIO_SETTINGS"
ORGANIZATION, APPLICATION = "AeroSystems Studio", "settings"  # the folder and the file's name

# The tutor's answer: set up with Ollama and a model, declined, or not yet given. The Home page asks until there is one.
UNANSWERED, OLLAMA, DECLINED = "", "ollama", "declined"
TUTOR_STATE, TUTOR_MODEL = "tutor/state", "tutor/model"
MODEL_LIMIT = 200  # characters of a model's name


def store() -> QSettings:
    """The settings file: the one that AEROSTUDIO_SETTINGS names, or the user's own."""
    named = os.environ.get(VARIABLE, "").strip()
    if named:
        return QSettings(os.path.abspath(named), QSettings.Format.IniFormat)
    values = QSettings(
        QSettings.Format.IniFormat, QSettings.Scope.UserScope, ORGANIZATION, APPLICATION
    )
    # Only this file, not one for all programs of the organization
    values.setFallbacksEnabled(False)
    return values


def tutor() -> tuple[str, str]:
    """(OLLAMA, the model), (DECLINED, "") or (UNANSWERED, "").

    An answer that this copy of Studio cannot use, such as one that a later version wrote or that was edited by hand,
    counts as declined: the Home page does not ask again, and nothing is overwritten unasked.
    """
    values = store()
    state, model = values.value(TUTOR_STATE), values.value(TUTOR_MODEL)
    if state is None or state == UNANSWERED:
        return UNANSWERED, ""
    if state == OLLAMA and can_keep(model):
        return OLLAMA, model.strip()
    return DECLINED, ""


def set_tutor(state: str, model: str = "") -> None:
    """Remember the tutor's answer: OLLAMA with a model, or DECLINED. Raises OSError if the file cannot be written."""
    if state not in (OLLAMA, DECLINED) or (state == OLLAMA) != can_keep(model):
        raise ValueError("The tutor is set up with Ollama and a model, or declined.")
    values = store()
    values.setValue(TUTOR_STATE, state)
    if state == OLLAMA:
        values.setValue(TUTOR_MODEL, model.strip())
    else:
        values.remove(TUTOR_MODEL)
    values.sync()
    if values.status() != QSettings.Status.NoError:
        where = QDir.toNativeSeparators(values.fileName())
        raise OSError(f"Studio could not save its settings in {where}.")


def can_keep(model) -> bool:
    """Whether the settings can keep a model's name, to show and send as it is: printable, not blank and at most
    MODEL_LIMIT characters long. Set up the tutor offers only such models."""
    return (
        isinstance(model, str)
        and bool(model.strip())
        and len(model) <= MODEL_LIMIT
        and model.isprintable()
    )


@contextmanager
def temporary():
    """Point the settings at a new, empty file until the block ends, then delete it. Yields the file's path."""
    before = os.environ.get(VARIABLE)
    with tempfile.TemporaryDirectory(
        prefix="aerostudio-settings-", ignore_cleanup_errors=True
    ) as folder:
        path = Path(folder).resolve() / "settings.ini"
        os.environ[VARIABLE] = str(path)
        try:
            yield path
        finally:
            if before is None:
                os.environ.pop(VARIABLE, None)
            else:
                os.environ[VARIABLE] = before
