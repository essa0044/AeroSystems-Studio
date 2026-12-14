"""Find Studio's own files by their repository path in a source checkout, the Windows build or an installed wheel.

Guides, examples, data and the licence are named by their path in the repository, such as
``docs/dc-feeder.md``, ``examples/two-bus-survey.json``, ``aerostudio/data/equipment.json`` or ``LICENSE``
(review finding SHELL-08). ``path()`` looks for them in turn:

- in the Windows build, whose folder ``sys._MEIPASS`` keeps the repository's layout (``tools/windows/studio.spec``);
- in a source checkout, which is the repository itself;
- in an installed wheel, which carries ``docs`` and ``examples`` as the data packages ``aerostudio._docs`` and
  ``aerostudio._examples``, and the licence in its ``.dist-info/licenses`` folder (``pyproject.toml``).

A file that an installation leaves out, such as ``tests/data`` in a wheel, raises ``NotInstalled``. This module
does not import Qt.
"""
import errno
import os
import posixpath
import sys
import tomllib
from functools import cache
from importlib import metadata
from pathlib import Path, PurePosixPath

PACKAGE = Path(__file__).resolve().parent
ROOT = PACKAGE.parent  # the repository in a source checkout, the bundle folder in the Windows build
DISTRIBUTION = "aerosystems-studio"
# The repository folders that a wheel installs as packages inside aerostudio (pyproject.toml's package-dir)
PACKAGED = {"docs": "_docs", "examples": "_examples"}


class NotInstalled(FileNotFoundError):
    """A repository file that this copy of Studio leaves out, such as the test data in a wheel."""

    def __init__(self, name):
        super().__init__(f"{name} is not installed with this copy of AeroSystems Studio.")


@cache
def checkout() -> bool:
    """True when Studio runs from its repository, which keeps pyproject.toml beside the package."""
    try:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")).get("project")
    except (OSError, ValueError):
        return False
    return isinstance(project, dict) and project.get("name") == DISTRIBUTION


def licences() -> Path | None:
    """The installed wheel's .dist-info/licenses folder, which holds Studio's LICENSE; None without a wheel."""
    try:
        files = metadata.distribution(DISTRIBUTION).files or ()
    except metadata.PackageNotFoundError:
        return None
    record = next((file for file in files if file.name == "METADATA" and file.parent.name.endswith(".dist-info")),
                  None)
    return Path(record.locate()).resolve().parent / "licenses" if record else None


def places():
    """Each (repository folder, the folder that keeps it here) pair, in the order that path() searches them."""
    top = PurePosixPath()
    bundle = getattr(sys, "_MEIPASS", None)
    if getattr(sys, "frozen", False) and bundle:
        yield top, Path(bundle).resolve()
    if checkout():
        yield top, ROOT
        return
    for folder, package in PACKAGED.items():
        yield PurePosixPath(folder), PACKAGE / package
    yield PurePosixPath(PACKAGE.name), PACKAGE
    if (folder := licences()) is not None:
        yield top, folder


def repository_path(name) -> PurePosixPath:
    """A path inside the repository without "." or ".." steps; ValueError for one that leaves the repository."""
    text = posixpath.normpath(str(name).replace("\\", "/"))
    if text in (".", "..") or text.startswith(("/", "../")) or ":" in text.split("/", 1)[0]:
        raise ValueError(f"{name} is not a path inside the repository")
    return PurePosixPath(text)


def path(name) -> Path:
    """Where this copy of Studio keeps a repository file or folder, such as ``path("docs/dc-feeder.md")``.

    Raises ValueError for a path that leaves the repository, NotInstalled for a file that this installation
    leaves out, and FileNotFoundError for a file missing from a source checkout.
    """
    name = repository_path(name)
    for folder, place in places():
        if name.is_relative_to(folder):
            found = place.joinpath(*name.relative_to(folder).parts)
            if found.exists():
                return found
    if checkout():
        raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(ROOT.joinpath(*name.parts)))
    raise NotInstalled(name)


def relative(file) -> PurePosixPath | None:
    """The repository path of a file in one of this copy's places, or None for a file elsewhere."""
    file = Path(file).resolve()
    for folder, place in places():
        if file.is_relative_to(place):
            return folder.joinpath(*file.relative_to(place).parts)
    return None
