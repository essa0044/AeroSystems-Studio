"""Find Studio's own files by their repository path in a source checkout, the Windows build or an installed wheel.

Guides, examples, data and the licence are named by their path in the repository, such as ``docs/dc-feeder.md``,
``examples/battery-temperature-bench.json``, ``aerostudio/data/equipment.json`` or ``LICENSE`` (review finding
SHELL-08). ``path()`` finds them where this copy of Studio keeps them:

- in the Windows build, the folder ``sys._MEIPASS``, which keeps the repository's layout
  (``tools/windows/studio.spec``);
- in a source checkout, the repository itself;
- in an installed wheel, the data packages ``aerostudio._docs`` and ``aerostudio._examples`` for ``docs`` and
  ``examples``, the package itself for ``aerostudio``, and the wheel's ``.dist-info/licenses`` folder for
  ``LICENSE`` (``pyproject.toml``).

A path that leaves the repository raises ValueError, and a file that this copy leaves out, such as ``tests/data``
in a wheel, raises ``NotInstalled``. No file outside these places is opened. This module does not import Qt.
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
# The repository in a source checkout, the build's folder in the Windows build, site-packages for a wheel
ROOT = PACKAGE.parent
DISTRIBUTION = "aerosystems-studio"
# The repository folders that a wheel installs as data packages inside aerostudio (pyproject.toml's package-dir)
PACKAGED = {"docs": "_docs", "examples": "_examples"}
TOP = PurePosixPath()  # the repository's top folder, where LICENSE is


class NotInstalled(FileNotFoundError):
    """A repository file that this copy of Studio leaves out, such as the test data in a wheel."""

    def __init__(self, name):
        super().__init__(f"{name} is not installed with this copy of AeroSystems Studio.")


@cache
def checkout() -> bool:
    """True when Studio runs from its repository, which keeps pyproject.toml beside the package."""
    try:
        project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8")).get(
            "project"
        )
    except (OSError, ValueError):
        return False
    return isinstance(project, dict) and project.get("name") == DISTRIBUTION


def bundle() -> Path | None:
    """The Windows build's folder, which keeps the repository's layout; None outside the Windows build."""
    folder = getattr(sys, "_MEIPASS", None)
    return Path(folder).resolve() if getattr(sys, "frozen", False) and folder else None


def licences() -> Path | None:
    """The .dist-info/licenses folder, which holds LICENSE, of the wheel that installed this package; else None."""
    for distribution in metadata.distributions(name=DISTRIBUTION):
        if Path(distribution.locate_file(PACKAGE.name)).resolve() != PACKAGE:
            continue  # another copy of Studio, elsewhere on sys.path
        files = distribution.files or ()
        record = next(
            (
                file
                for file in files
                if file.name == "METADATA" and file.parent.name.endswith(".dist-info")
            ),
            None,
        )
        if record is not None:
            return Path(record.locate()).resolve().parent / "licenses"
    return None


def places():
    """Each (repository folder, the folder that keeps it in this copy) pair, in the order that path() searches."""
    if (folder := bundle()) is not None:
        yield TOP, folder
    elif checkout():
        yield TOP, ROOT
    else:  # an installed wheel
        for name, package in PACKAGED.items():
            yield PurePosixPath(name), PACKAGE / package
        yield PurePosixPath(PACKAGE.name), PACKAGE
        if (folder := licences()) is not None:
            yield TOP, folder


def repository_path(name) -> PurePosixPath:
    """A path inside the repository, such as docs/dc-feeder.md, normalised to "/" steps without "." or "..".

    Raises ValueError for a path that leaves the repository: ".." above its top, absolute, drive-letter and UNC
    paths, written with "/" or "\\". A colon is refused in every step, so that no step can name a drive.
    """
    text = posixpath.normpath(str(name).replace("\\", "/"))
    steps = text.split("/")
    if (
        text == "."
        or text.startswith("/")
        or steps[0] == ".."
        or any(":" in step for step in steps)
    ):
        raise ValueError(f"{name} is not a path inside the repository")
    return PurePosixPath(text)


def _inside(file: Path, place: Path) -> bool:
    """True when file, with every link followed, is still inside place."""
    return file.resolve().is_relative_to(place.resolve())


def path(name) -> Path:
    """Where this copy of Studio keeps a repository file or folder, such as ``path("docs/dc-feeder.md")``.

    Raises ValueError for a path that leaves the repository, NotInstalled for a file that this copy leaves out,
    and FileNotFoundError for a file missing from a source checkout.
    """
    name = repository_path(name)
    for folder, place in places():
        if name.is_relative_to(folder):
            found = place.joinpath(*name.relative_to(folder).parts)
            if found.exists() and _inside(found, place):
                return found
    if bundle() is None and checkout():
        raise FileNotFoundError(
            errno.ENOENT, os.strerror(errno.ENOENT), str(ROOT.joinpath(*name.parts))
        )
    raise NotInstalled(name)


def relative(file) -> PurePosixPath | None:
    """The repository path of an absolute file path in one of this copy's places; None for any other path.

    Only a path that is inside a place as written is looked up on disk, so a path elsewhere, such as a network
    share, is never opened.
    """
    file = Path(file)
    if not file.is_absolute():
        return None
    file = Path(os.path.normpath(file))
    for folder, place in places():
        if file.is_relative_to(place):
            return folder.joinpath(*file.relative_to(place).parts) if _inside(file, place) else None
    return None
