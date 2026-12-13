"""Models for undoing the file changes a command made."""

import hashlib
import json

from pydantic import BaseModel, Field, field_validator

__all__ = ["FileChange", "FileState", "UndoEntry", "diff_states"]


class FileState(BaseModel):
    # the file's raw bytes decoded as latin-1, one character per byte.
    text: str
    # permission bits only, without the file type.
    mode: int = Field(ge=0, le=0o7777)

    @field_validator("text")
    @classmethod
    def _validate_text(cls, value: str) -> str:
        # fails with a ValueError when the text can't be turned back into
        # bytes, which only a hand-edited entry can cause.
        value.encode("latin-1")

        return value

    @property
    def digest(self) -> str:
        """Return the digest identifying the file's contents.

        Returns
        -------
        str
            The SHA-256 hex digest of the file's raw bytes.
        """

        return hashlib.sha256(self.text.encode("latin-1")).hexdigest()


class FileChange(BaseModel):
    # None when the command created the file.
    before: FileState | None
    # digest of the new contents, or None when the command deleted the file.
    after: str | None

    @property
    def before_digest(self) -> str | None:
        """Return the digest of the contents before the change.

        Returns
        -------
        str | None
            The digest, or ``None`` when the file didn't exist.
        """

        return None if self.before is None else self.before.digest


class UndoEntry(BaseModel):
    messages: list[str]
    # keyed by file name.
    files: dict[str, FileChange]

    def absorb(self, changes: dict[str, FileChange]) -> None:
        """Fold later changes into the entry.

        A file already in the entry keeps its original contents, so
        undoing goes back to before the first change.

        Parameters
        ----------
        changes : dict[str, FileChange]
            The later changes, keyed by file name.
        """

        for name, change in changes.items():
            recorded = self.files.get(name)
            if recorded is None:
                self.files[name] = change
            elif change.before_digest in (
                recorded.after,
                recorded.before_digest,
            ):
                # the file was exactly as the command left it, or as undoing
                # restores it (an undo that stopped partway), so nothing
                # else edited it. on a mismatch something did, and updating
                # the digest would hide that from `conflicts`.
                recorded.after = change.after

        return None

    def conflicts(self, current: dict[str, FileState | None]) -> list[str]:
        """Find the files whose unknown contents undoing would overwrite.

        Parameters
        ----------
        current : dict[str, FileState | None]
            The files that exist now, keyed by file name; ``None`` marks
            one that could not be read.

        Returns
        -------
        list[str]
            The names of the conflicting files, in entry order.

        Notes
        -----
        A file already back to its old contents is not a conflict, so an
        interrupted undo can be run again. Neither is an empty list in
        place of one the command deleted or created: overwriting or
        deleting it loses nothing, and viewing a deleted default list
        recreates it empty.
        """

        names = []
        for name, change in self.files.items():
            if name not in current:
                continue
            state = current[name]
            if state is not None:
                if state.digest in (change.after, change.before_digest):
                    continue
                if (
                    change.after is None or change.before is None
                ) and _is_empty_list(state.text):
                    continue
            names.append(name)

        return names


def diff_states(
    before: dict[str, FileState | None], after: dict[str, FileState | None]
) -> dict[str, FileChange]:
    """Compare two snapshots of the storage files by contents.

    Parameters
    ----------
    before : dict[str, FileState | None]
        The earlier snapshot, keyed by file name.
    after : dict[str, FileState | None]
        The later snapshot, keyed by file name.

    Returns
    -------
    dict[str, FileChange]
        The files that differ, appeared, or disappeared, keyed by file
        name.

    Notes
    -----
    A missing key means the file doesn't exist, while a ``None`` value
    means it could not be read. A file unreadable in either snapshot is
    skipped.
    """

    unreadable = {
        name
        for states in (before, after)
        for name, state in states.items()
        if state is None
    }
    changes = {}
    for name in sorted((before.keys() | after.keys()) - unreadable):
        old = before.get(name)
        new = after.get(name)
        if old is not None and new is not None and old.text == new.text:
            continue
        changes[name] = FileChange(
            before=old, after=None if new is None else new.digest
        )

    return changes


def _is_empty_list(text: str) -> bool:
    """Return whether ``text`` is the JSON of a list without items."""

    try:
        raw = json.loads(text)
    except ValueError:
        return False

    items = raw.get("items") if isinstance(raw, dict) else None

    return isinstance(items, list) and not items
