"""One atomic writer for saved projects, prediction records and study ZIPs (review finding SC-09).

The data goes to a temporary file beside the target, reaches the disk and then replaces the target, so a failed
save leaves the previous file as it was. On Linux and macOS the saved file keeps the replaced file's permissions,
or gets 0o666 less the umask when it is new, as Qt's QSaveFile does for the panel exports. tempfile makes its
files owner-only (0o600) and os.replace keeps that mode, so a project shared as 0o644 used to become unreadable
to teammates.
"""

from __future__ import annotations

import os
import stat
import tempfile
from contextlib import contextmanager, suppress
from pathlib import Path


def _mode(target: Path) -> int:
    """The replaced file's permission bits, or those a new file gets: 0o666 less the umask."""
    try:
        return stat.S_IMODE(os.stat(target).st_mode)
    except FileNotFoundError:
        umask = os.umask(
            0o077
        )  # the umask is read by setting it; 0o077 keeps files made meanwhile private
        os.umask(umask)
        return 0o666 & ~umask


@contextmanager
def atomic_write(path: str | Path):
    """Yield a binary file that replaces `path` when the block ends. If the block raises, `path` is untouched."""
    target = Path(path)
    descriptor, name = tempfile.mkstemp(prefix=".aerostudio-", suffix=".tmp", dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(descriptor, "wb") as handle:
            if os.name == "posix":
                with suppress(
                    OSError
                ):  # some network and FUSE mounts refuse chmod; QSaveFile ignores that too
                    os.fchmod(descriptor, _mode(target))
            yield handle
            handle.flush()
            os.fsync(descriptor)
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)
