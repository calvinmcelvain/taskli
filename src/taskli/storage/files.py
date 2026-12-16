"""Writing files without leaving a half-written one."""

import os
import stat
from pathlib import Path
from uuid import uuid4

from ..env import LAST_VIEW_FILE_NAME, LOCK_FILE_NAME

_TEMP_SUFFIX = ".tmp"
# files that change without the lists changing, so a poll must not see them.
_QUIET_FILES = frozenset({LOCK_FILE_NAME, LAST_VIEW_FILE_NAME})


def atomic_write(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write ``data`` to ``path``, keeping its mode unless one is given."""

    # replacing a symlink would drop the link, so replace what it points to.
    target = Path(os.path.realpath(path))
    tmp = target.with_name(f".taskli-{uuid4().hex}{_TEMP_SUFFIX}")
    try:
        with tmp.open("xb") as file:
            if mode is None and target.exists():
                mode = stat.S_IMODE(target.stat().st_mode)

            # before writing, so a private list's contents never sit in a
            # file others can read. skipped when the modes already match,
            # since some network drives refuse every chmod.
            if mode is not None and mode != stat.S_IMODE(tmp.stat().st_mode):
                os.chmod(tmp, mode)
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)

    return None


def change_signature(directory: Path) -> dict[str, tuple[int, int]]:
    """Return each file's modified time and size, by name, skipping noise."""

    state: dict[str, tuple[int, int]] = {}
    for path in directory.iterdir():
        if path.name in _QUIET_FILES or path.name.endswith(_TEMP_SUFFIX):
            continue
        try:
            info = path.stat()
        except OSError:
            # gone since the listing, which is a change the next poll sees.
            continue
        if stat.S_ISREG(info.st_mode):
            state[path.name] = (info.st_mtime_ns, info.st_size)

    return state
