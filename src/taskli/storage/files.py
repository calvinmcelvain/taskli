"""Writing files without leaving a half-written one."""

import os
import stat
from pathlib import Path
from uuid import uuid4


def atomic_write(path: Path, data: bytes, mode: int | None = None) -> None:
    """Write ``data`` to ``path``, keeping its mode unless one is given."""

    # replacing a symlink would drop the link, so replace what it points to.
    target = Path(os.path.realpath(path))
    tmp = target.with_name(f".taskli-{uuid4().hex}.tmp")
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
