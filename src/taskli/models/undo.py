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
        """Return the SHA-256 hex digest of the file's raw bytes."""

        return hashlib.sha256(self.text.encode("latin-1")).hexdigest()


class FileChange(BaseModel):
    # None when the command created the file.
    before: FileState | None
    # digest of the new contents, or None when the command deleted the file.
    after: str | None

    @property
    def before_digest(self) -> str | None:
        """Return the digest of the contents before the change."""

        return None if self.before is None else self.before.digest


class UndoEntry(BaseModel):
    messages: list[str]
    # keyed by file name.
    files: dict[str, FileChange]

    def absorb(self, changes: dict[str, FileChange]) -> None:
        """Fold later changes in, keeping each file's original contents."""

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
        """Find the files whose unknown contents undoing would overwrite."""

        names = []
        for name, change in self.files.items():
            if name not in current:
                continue
            # None marks a file that could not be read.
            state = current[name]
            if state is not None:
                # a file already back to its old contents is fine too, so an
                # interrupted undo can be run again.
                if state.digest in (change.after, change.before_digest):
                    continue
                # an empty list where one was deleted or created loses nothing,
                # and viewing a deleted default list recreates it empty.
                if (
                    change.after is None or change.before is None
                ) and _is_empty_list(state.text):
                    continue
            names.append(name)

        return names


def diff_states(
    before: dict[str, FileState | None], after: dict[str, FileState | None]
) -> dict[str, FileChange]:
    """Compare two snapshots of the storage files by contents."""

    # a missing key means the file doesn't exist, while None means it could
    # not be read.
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
