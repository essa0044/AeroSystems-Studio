"""Verify the shipped library sources and write the offline notices and Qt licence texts.

Usage: python tools/windows/library_sources.py CACHE OUTPUT_ZIP NOTICE_FILE [--download]
CACHE holds upstream archives. The three Qt texts go in Qt/ beside NOTICE_FILE.
"""

import argparse
import hashlib
from importlib.metadata import version
import json
from pathlib import Path, PurePosixPath
import posixpath
import shutil
import tarfile
import time
from urllib.request import urlopen
from zipfile import ZipFile, ZipInfo

QT = "6.12.1"
QTBASE = f"qtbase-everywhere-src-{QT}"
QT_LICENCES = ("LGPL-3.0-only.txt", "GPL-3.0-only.txt", "GPL-2.0-only.txt")
JSB = "1.3.3"
QT_PREFIX = f"https://download.qt.io/archive/qt/6.12/{QT}/submodules/"
PYSIDE_PREFIX = f"https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-{QT}-src/"
# Digests from the upstream .sha256 files and the PyPI release metadata.
ARCHIVES = {
    f"{QTBASE}.tar.xz": (
        QT_PREFIX,
        "cd837bb9fd631e20439a04eaa0c2f252f19ad92fdf5adf10229d0fbc2fab2d53",
    ),
    f"qtimageformats-everywhere-src-{QT}.tar.xz": (
        QT_PREFIX,
        "20a40732228cf0734c5b2335d4a816c1cab97dcdcc6d13073c0b1065e1c6c608",
    ),
    f"qtsvg-everywhere-src-{QT}.tar.xz": (
        QT_PREFIX,
        "6a7157a9a0556a129ae6582c7fbe57a0d6c0b83083cfcbd38d5d4a93b30c46e1",
    ),
    f"pyside-setup-everywhere-src-{QT}.tar.xz": (
        PYSIDE_PREFIX,
        "0aa1cc6fccad1a3d326c01a793597d2c7cc9c81a9da2c2dd37e5d0bab04f2300",
    ),
    f"jsbsim-{JSB}.tar.gz": (
        "https://files.pythonhosted.org/packages/65/27/c6f559211725522466543c8ee493eb374776eb654c2ac25523223078f9f3/",
        "7b2b1f5dc3728f9c5fd98dc95da23c0b12fc31306142373f6d612ebf1a49f899",
    ),
}

HEADER = """AeroSystems Studio library notices

This distribution uses Qt, PySide6 and Shiboken (LGPL version 3) and JSBSim
(LGPL version 2.1). See docs/third-party-notices.md and LICENSE in _internal
for their licence paths, library replacement instructions and source access.
Qt and Qt for Python copyright The Qt Company Ltd and other contributors.
JSBSim copyright Jon S. Berndt and contributors. The Python bindings include
work by James Goppert and Bertrand Coconnier.

OpenSSL 3 uses the Apache License 2.0 reproduced below.
Copyright The OpenSSL Project Authors. See https://www.openssl.org/.
The CPython licence file includes the libffi notice.

Parts of this software are based on the work of the Independent JPEG Group.
Portions of this software are copyright The FreeType Project (www.freetype.org).
All rights reserved.

The following notices are collected from the corresponding Qt source distributions.
Some components are optional or platform-specific. Their inclusion in this
inventory does not mean that each one is used on Windows.
"""


def verify(path, expected):
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"{path.name} does not match the pinned upstream SHA-256.")


def fetch(path, prefix, digest):
    tmp = path.with_suffix(path.suffix + ".part")
    for attempt in range(3):
        try:
            with urlopen(prefix + path.name, timeout=120) as source, tmp.open("wb") as target:
                shutil.copyfileobj(source, target)
            verify(tmp, digest)
            tmp.replace(path)
            return
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(2**attempt)


def qt_notices(path):
    # Read only notice files, never extract or run code from the archives.
    texts, entries, licences = {}, [], {}
    with tarfile.open(path, "r|*") as archive:
        for member in archive:
            if not member.isfile() or "/" not in member.name:
                continue
            name = member.name.split("/", 1)[1]
            if not name.startswith(("src/", "sources/", "LICENSES/")):
                continue
            if name.startswith(
                ("src/testlib/", "src/testinternal/", "src/dbus/", "src/3rdparty/wayland/")
            ):
                continue
            leaf = PurePosixPath(name).name
            if leaf == "qt_attribution.json":
                obj = json.loads(archive.extractfile(member).read(), strict=False)
                entries.extend((name, e) for e in (obj if isinstance(obj, list) else [obj]))
            elif name.startswith("LICENSES/") or any(
                s in leaf.lower()
                for s in (
                    "copyright",
                    "license",
                    "licence",
                    "copying",
                    "bufferprocs_py37",
                    "psf-3.7",
                )
            ):
                raw = archive.extractfile(member).read()
                texts[name] = raw.decode("utf-8", errors="replace")
                if leaf in QT_LICENCES and member.name == f"{QTBASE}/LICENSES/{leaf}":
                    if leaf in licences or not raw.strip():
                        raise ValueError(f"{path.name} has an empty or duplicate {leaf}.")
                    licences[leaf] = raw
    blocks = []
    for name, item in entries:
        base = posixpath.dirname(name)
        parts = [item["Name"], item.get("Homepage", ""), item["License"], name]
        credit = item.get("Copyright", "")
        parts.extend(credit if isinstance(credit, list) else [credit])
        files = list(item.get("LicenseFiles", []))
        if "LicenseFile" in item:
            files.append(item["LicenseFile"])
        if not files:
            parts.append(texts["LICENSES/" + item["LicenseId"] + ".txt"])
        if "CopyrightFile" in item:
            files.append(item["CopyrightFile"])
        for rel in files:
            parts.append(texts[posixpath.normpath(posixpath.join(base, rel))])
        blocks.append("\n".join(str(p).strip() for p in parts if p))
    return blocks, licences


def build(cache, output, notice, download):
    from PySide6.QtCore import qVersion

    for lib, expected in (("PySide6-Essentials", QT), ("shiboken6", QT), ("jsbsim", JSB)):
        if version(lib) != expected:
            raise ValueError(f"Refresh library sources for {lib} {version(lib)}.")
    if qVersion() != QT:
        raise ValueError(f"Refresh the Qt sources for {qVersion()}.")
    cache.mkdir(exist_ok=True, parents=True)
    records, notices, qt_licences = [], [HEADER], {}
    with ZipFile(output, "w") as archive:
        for name, (prefix, digest) in ARCHIVES.items():
            path = cache / name
            if download and not path.exists():
                fetch(path, prefix, digest)
            verify(path, digest)
            records.append(f"{digest}  {name}\n{prefix}{name}\n")
            if name.endswith(".xz"):
                blocks, licences = qt_notices(path)
                notices.extend(blocks)
                if name == f"{QTBASE}.tar.xz":
                    qt_licences = licences
            archive.writestr(ZipInfo(name), path.read_bytes())
        missing = [name for name in QT_LICENCES if name not in qt_licences]
        if missing:
            raise ValueError(f"{QTBASE} is missing required licence texts: {', '.join(missing)}")
        text = "\n\n".join(notices) + "\n"
        archive.writestr(ZipInfo("Library-notices.txt"), text)
        archive.writestr(
            ZipInfo("Sources.txt"),
            "Unmodified source archives and SHA-256 digests\n\n" + "\n".join(records),
        )
    qt_dir = notice.parent / "Qt"
    qt_dir.mkdir(exist_ok=True, parents=True)
    for name in QT_LICENCES:
        (qt_dir / name).write_bytes(qt_licences[name])
    notice.write_text(text, encoding="utf-8", newline="\n")
    print(
        f"Verified {len(records)} upstream archives and collected {len(notices) - 1} component notices."
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("notice", type=Path)
    parser.add_argument("--download", action="store_true")
    args = parser.parse_args()
    build(args.cache, args.output, args.notice, args.download)
