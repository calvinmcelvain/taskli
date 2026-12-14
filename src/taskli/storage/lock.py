"""The lock that lets one command change files at a time."""

import os
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from ..env import LOCK_FILE_NAME
from ..exceptions import StorageLockedError

# seconds to wait for another command to release the storage lock.
LOCK_TIMEOUT = 10.0

if sys.platform == "win32":  # pragma: no cover
    import msvcrt

    def _try_lock(fd: int) -> None:
        """Take an exclusive lock on ``fd``, raising if it is held."""

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

        return None

    def _unlock(fd: int) -> None:
        """Release the lock ``_try_lock`` took on ``fd``."""

        os.lseek(fd, 0, os.SEEK_SET)
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)

        return None

else:
    import fcntl

    # flock rather than lockf: lockf locks belong to the whole process, so
    # a second lock taken in the same process would wrongly succeed.
    def _try_lock(fd: int) -> None:
        """Take an exclusive lock on ``fd``, raising if it is held."""

        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

        return None

    def _unlock(fd: int) -> None:
        """Release the lock ``_try_lock`` took on ``fd``."""

        fcntl.flock(fd, fcntl.LOCK_UN)

        return None


@contextmanager
def storage_lock(storage_dir: Path) -> Iterator[None]:
    """Hold the storage lock, which isn't re-entrant, for a ``with`` block."""

    # the lock file is never deleted: a command still waiting on a deleted
    # file and one that recreated it would each hold a different lock.
    with (storage_dir / LOCK_FILE_NAME).open("a") as file:
        locked = _wait_for_lock(file.fileno(), storage_dir)
        try:
            yield
        finally:
            if locked:
                _unlock(file.fileno())


def _wait_for_lock(fd: int, storage_dir: Path) -> bool:
    """Lock ``fd``, or return False when locks are unsupported."""

    # code that takes a lock it already holds waits on itself until this.
    deadline = time.monotonic() + LOCK_TIMEOUT
    while True:
        try:
            _try_lock(fd)
        except (BlockingIOError, PermissionError) as e:
            if time.monotonic() >= deadline:
                raise StorageLockedError(
                    "another taskli command is still changing files in "
                    f"'{storage_dir}'; try again."
                ) from e
        except OSError:
            # the filesystem has no lock support, so the block runs unlocked.
            return False
        else:
            return True

        time.sleep(0.05)
