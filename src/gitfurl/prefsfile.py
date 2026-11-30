"""Reading and writing the small JSON settings files (view.json, install-defaults.json).

Reads never follow a symbolic link, accept only a regular file and stop at a size cap. Writes go
through a private (0600) temporary file in the same folder, are flushed to disk and renamed over
the target, and leave no temporary file behind when anything fails. What a file may contain is
checked by its own module (`viewprefs.clean`, `installprefs.clean`), not here.
"""
from __future__ import annotations

import json
import os
import stat
import tempfile
from pathlib import Path


class SymlinkRefused(OSError):
    """The settings file is a symbolic link; it was not written."""


def read_json(path: Path, max_bytes: int):
    """The parsed JSON in `path`, or None when it is missing, a symbolic link, not a regular file,
    larger than `max_bytes`, not UTF-8 or not valid JSON."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC)
    except OSError:
        return None
    try:
        with os.fdopen(fd, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size > max_bytes:
                return None
            data = fh.read(max_bytes + 1)
        if len(data) > max_bytes:
            return None
        return json.loads(data.decode("utf-8"))
    except (OSError, ValueError, RecursionError):
        return None


def write_json(path: Path, data, *, prefix: str) -> None:
    """Replace `path` with `data` as JSON. Raises SymlinkRefused when `path` is a symbolic link and
    OSError for anything else that fails; the old file is then left as it was."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise SymlinkRefused(f"{path} is a symbolic link")
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=prefix)  # mkstemp creates it 0600
    tmp = Path(name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
