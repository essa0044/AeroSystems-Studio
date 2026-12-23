# The Windows portable build keeps Qt libraries and application resources on disk.
from importlib.metadata import distribution
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_delvewheel_libs_directory, get_package_paths


spec_dir = Path(SPECPATH)
root = spec_dir.parents[1]
sys.path.insert(0, str(root))
from aerostudio import jsbsim_files  # noqa: E402

jsbsim_dir = Path(get_package_paths("jsbsim")[1])
# The bundle keeps the repository's layout, so aerostudio/resources.py finds docs/, examples/, aerostudio/
# and LICENSE in it (sys._MEIPASS) by their repository paths (review finding SHELL-08).
# "docs" carries third-party-notices.md and "aerostudio/data" carries uiuc_e387/ with its GPL and
# UIUC terms, so the notices and the airfoil data travel together.
datas = [
    (str(root / name), name)
    for name in ("docs", "examples", "aerostudio/assets", "aerostudio/data")
]
# Studio's own licence sits in the build root (the notices page links to it) and with the others.
datas.append((str(root / "LICENSE"), "."))
datas.append((str(root / "LICENSE"), "licenses/AeroSystems Studio"))
# The guides link to implementation files so readers can inspect the models offline.
datas += [(str(path), "aerostudio") for path in sorted((root / "aerostudio").glob("*.py"))]
datas.append((str(root / "aerostudio/fmi_feeder.c"), "aerostudio"))
datas += [(str(root / name), ".") for name in ("README.md", "CHANGELOG.md", "AGENTS.md", "CONTRIBUTING.md")]
for name in ("LICENSE.txt", "GeographicLib-LICENSE.txt", "libexpat-LICENSE.txt"):
    datas.append((str(jsbsim_dir / name), "jsbsim"))
# Of the models, only the files that JSBSim opens for the aircraft Studio offers, unchanged.
models = {name for key in jsbsim_files.packaged() for name in jsbsim_files.needed(key)}
datas += [
    (str(jsbsim_dir / name), str(Path("jsbsim", name).parent)) for name in sorted(models)
]

# Preserve upstream notices and the JSBSim version used by Help → About.
for package in ("PySide6-Essentials", "shiboken6", "numpy", "jsbsim", "pyinstaller", "setuptools"):
    dist = distribution(package)
    metadata = next(path for path in dist.files if len(path.parts) == 2 and path.name == "METADATA")
    for path in dist.files:
        if path.parts[:2] == (metadata.parts[0], "licenses") or (
            len(path.parts) == 2 and path.parts[0] == metadata.parts[0]
            and path.name.lower().startswith(("license", "copying"))
        ):
            target = Path("licenses") / package / Path(*path.parts[1:-1])
            datas.append((str(dist.locate_file(path)), str(target)))
        # The freezer may include modules from setuptools' vendored distributions.
        # Keep their individual notices, even when only part of a library is used.
        if (
            package == "setuptools"
            and path.parts[:2] == ("setuptools", "_vendor")
            and path.name.lower().startswith(("license", "copying", "notice", "authors"))
        ):
            target = Path("licenses") / package / Path(*path.parts[1:-1])
            datas.append((str(dist.locate_file(path)), str(target)))
    if package == "jsbsim":
        datas.append((str(dist.locate_file(metadata)), metadata.parts[0]))

datas.append((str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/CPython"))
binaries = [(str(path), ".") for path in sorted(jsbsim_dir.glob("*.dll"))]
datas, binaries = collect_delvewheel_libs_directory("jsbsim", datas=datas, binaries=binaries)

a = Analysis(
    [str(spec_dir / "studio_boot.py")],
    pathex=[str(root), str(spec_dir)],
    binaries=binaries,
    datas=datas,
    # Keep the LGPL modules replaceable alongside their native libraries.
    module_collection_mode={"PySide6": "py", "shiboken6": "py", "jsbsim": "py"},
)

# Windows 10 and 11 supply the UCRT. The QWidget renderer needs no Mesa software
# OpenGL fallback. Collect neither the system stubs nor that optional renderer.
def application_file(entry):
    name = Path(entry[0]).name.lower()
    return name not in ("ucrtbase.dll", "opengl32sw.dll") and not name.startswith("api-ms-win-")


a.binaries = [entry for entry in a.binaries if application_file(entry)]
a.datas = [entry for entry in a.datas if application_file(entry)]
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="AeroSystems Studio",
    console=False,
    upx=False,
)
collection = COLLECT(
    exe,
    a.binaries,
    a.datas,
    upx=False,
    name="AeroSystems Studio",
)
