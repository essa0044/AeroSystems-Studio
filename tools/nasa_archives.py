"""Verify or explicitly fetch the three original NASA random-walk archives."""

import argparse
import hashlib
import os
import re
import sys
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath


NASA = "https://data.nasa.gov/docs/legacy/ames/"
KIT_PART_2 = "NASA_RW2_random_discharge_room_temperature.zip"
CHUNK_SIZE = 1024 * 1024


@dataclass(frozen=True)
class Archive:
    filename: str
    size: int
    sha256: str
    cells: tuple[str, ...]
    entries: int = 14


ARCHIVES = {
    1: Archive(
        "1.Battery_Uniform_Distribution_Charge_Discharge_DataSet_2Post.zip",
        446_404_182,
        "b4bdaf590b45c2e784174d1ad6e1556cac7b806fe5c0472092112fba46e96675",
        ("RW9", "RW10", "RW11", "RW12"),
    ),
    2: Archive(
        "2.Battery_Uniform_Distribution_Discharge_Room_Temp_DataSet_2Post.zip",
        120_125_009,
        "18bf47337577e07872919327a6ee994adc59e33fd2901d69c5911c26102837b8",
        ("RW3", "RW4", "RW5", "RW6"),
    ),
    3: Archive(
        "3.Battery_Uniform_Distribution_Variable_Charge_Room_Temp_DataSet_2Post.zip",
        140_923_718,
        "4e757b8b4e574202c32702000e1002f7a235d1c83a5729cef584ce528f3a4859",
        ("RW1", "RW2", "RW7", "RW8"),
    ),
}


def default_cache() -> Path:
    if local := os.environ.get("LOCALAPPDATA"):
        root = Path(local)
    elif cache := os.environ.get("XDG_CACHE_HOME"):
        root = Path(cache)
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Caches"
    else:
        root = Path.home() / ".cache"
    return root / "AeroSystems-Studio" / "nasa-random-walk"


def verify(path: Path, archive: Archive) -> None:
    size = path.stat().st_size
    if size != archive.size:
        raise ValueError(f"{path.name}: expected {archive.size} bytes, found {size}")
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != archive.sha256:
        raise ValueError(f"{path.name}: SHA-256 mismatch ({actual})")
    with zipfile.ZipFile(path) as bundle:
        entries = bundle.infolist()
        if len(entries) != archive.entries:
            raise ValueError(f"{path.name}: unexpected ZIP entry count ({len(entries)})")
        for folder, suffix in (("Matlab", ".mat"), ("R", ".Rda")):
            files = [PurePosixPath(e.filename) for e in entries if not e.is_dir()]
            cells = sorted(f.stem for f in files if f.parent.name == folder and f.suffix == suffix)
            if cells != sorted(archive.cells):
                raise ValueError(
                    f"{path.name}: unexpected {folder} cell files ({', '.join(cells)})"
                )
        if bad := bundle.testzip():
            raise ValueError(f"{path.name}: ZIP CRC check failed for {bad}")


def download(target: Path, archive: Archive) -> None:
    """Keep interrupted downloads as .part and only publish a fully verified ZIP."""
    if target.exists():
        verify(target, archive)
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > archive.size:
        raise ValueError(
            f"{partial.name}: longer than the original archive; move it before retrying"
        )
    if offset < archive.size:
        headers = {
            "Accept-Encoding": "identity",
            "User-Agent": "AeroSystems-Studio archive verifier",
        }
        if offset:
            headers["Range"] = f"bytes={offset}-"
        request = urllib.request.Request(NASA + archive.filename, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as reply:
            if reply.status == 206:
                match = re.fullmatch(
                    r"bytes (\d+)-(\d+)/(\d+)", reply.headers.get("Content-Range", "")
                )
                if match is None or tuple(map(int, match.groups())) != (
                    offset,
                    archive.size - 1,
                    archive.size,
                ):
                    raise ValueError(
                        "Server returned an unexpected Content-Range; kept existing partial"
                    )
                mode = "ab"
            elif reply.status == 200:
                mode = "wb"
                offset = 0
            else:
                raise ValueError(f"Unexpected download response {reply.status}")
            length = reply.headers.get("Content-Length")
            if length is not None and int(length) != archive.size - offset:
                raise ValueError("Unexpected download size; kept existing partial")
            if reply.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("Unexpected content encoding; kept existing partial")
            with partial.open(mode) as stream:
                remaining = archive.size - offset
                while remaining:
                    chunk = reply.read(min(CHUNK_SIZE, remaining))
                    if not chunk:
                        raise OSError("Download stopped early; retry to resume")
                    stream.write(chunk)
                    remaining -= len(chunk)
    verify(partial, archive)
    partial.replace(target)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("verify", "fetch"))
    parser.add_argument("--part", type=int, choices=ARCHIVES, action="append")
    parser.add_argument("--cache", type=Path, default=default_cache())
    parser.add_argument(
        "--source-dir",
        type=Path,
        action="append",
        default=[],
        help="Also search this local folder, including the kit's renamed part 2; repeat for more folders",
    )
    args = parser.parse_args(argv)
    failures = 0
    for part in dict.fromkeys(args.part or ARCHIVES):
        archive = ARCHIVES[part]
        names = (archive.filename, KIT_PART_2) if part == 2 else (archive.filename,)
        target = args.cache / archive.filename
        existing = next(
            (
                directory / name
                for directory in (args.cache, *args.source_dir)
                for name in names
                if (directory / name).is_file()
            ),
            None,
        )
        try:
            if existing is not None:
                verify(existing, archive)
            elif args.action == "fetch":
                download(target, archive)
            else:
                raise FileNotFoundError(f"{archive.filename} not found in the selected folders")
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            failures += 1
            print(f"Part {part}: {error}", file=sys.stderr)
        else:
            print(
                f"Part {part}: {archive.size:,} bytes, SHA-256 {archive.sha256}, "
                f"{archive.entries} ZIP entries checked, cells {', '.join(archive.cells)}"
            )
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
