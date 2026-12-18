"""The task item model and its changes."""

from datetime import date, datetime

from pydantic import BaseModel, Field, field_serializer, field_validator

from .. import clock
from .attributes import Priority, Status
from .ids import id_key

__all__ = ["TaskliItem", "short_title"]

_TITLE_LIMIT = 45


def short_title(text: str) -> str:
    """Cut a title to the length a one-line message quotes."""

    if len(text) <= _TITLE_LIMIT:
        return text

    return f"{text[:_TITLE_LIMIT].rstrip()}..."


class TaskliItem(BaseModel):
    id: str
    text: str
    status: Status = Status.TODO
    priority: Priority = Priority.MEDIUM
    tags: list[str] = Field(default_factory=list)
    created_at: datetime
    modified_at: datetime | None = None
    completed_at: datetime | None = None
    due_date: datetime | None = None
    start_date: datetime | None = None
    recurrence: str | None = None
    description: str | None = None
    children: list["TaskliItem"] = Field(default_factory=list)

    @field_validator("id")
    @classmethod
    def _validate_id(cls, value: str) -> str:
        id_key(value)  # rejects a non-numeric or empty segment.

        return value

    @field_serializer("status")
    def _serialize_status(self, value: Status) -> str:
        return value.label

    @field_serializer("priority")
    def _serialize_priority(self, value: Priority) -> str:
        return value.label

    @property
    def done(self) -> bool:
        """Whether the item's status is ``Status.DONE``."""

        return self.status == Status.DONE

    @property
    def is_root(self) -> bool:
        """Whether the item's id has no ``"."``, i.e. it is not a subtask."""

        return "." not in self.id

    def starts_after(self, day: date) -> bool:
        """Whether the item is not done and starts later than ``day``."""

        return (
            not self.done
            and self.start_date is not None
            and self.start_date.date() > day
        )

    def mark_done(self) -> None:
        """Mark the item done and set its completion timestamp."""

        now = clock.now()
        self.status = Status.DONE
        self.completed_at = now
        self.modified_at = now

        return None

    def mark_undone(self) -> None:
        """Reset the item to todo and clear its completion timestamp."""

        self.status = Status.TODO
        self.completed_at = None
        self.modified_at = clock.now()

        return None

    def mark_in_progress(self) -> None:
        """Mark the item in progress and clear its completion timestamp."""

        self.status = Status.IN_PROGRESS
        self.completed_at = None
        self.modified_at = clock.now()

        return None

    def edit(self, attrs: dict[str, object]) -> None:
        """Set typed field values; an empty ``attrs`` changes nothing."""

        # assignment isn't validated, so callers pass already-typed values.
        for name, value in attrs.items():
            setattr(self, name, value)
        if attrs:
            self.modified_at = clock.now()

        return None

    def add_tags(self, tags: list[str]) -> None:
        """Append the tags the item doesn't already have."""

        self.tags = self.tags + [t for t in tags if t not in self.tags]
        self.modified_at = clock.now()

        return None


TaskliItem.model_rebuild()
