"""The user settings model."""

from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidationInfo,
    field_serializer,
    field_validator,
)

from ..exceptions import (
    InvalidConfigValueError,
    InvalidModifierValueError,
    UnknownConfigKeyError,
)
from .attributes import Color, Priority, is_clear_token
from .dates import MAX_AGENDA_DAYS, parse_agenda_window, parse_log_window
from .registry import MANUAL_SORT, sortable

__all__ = ["AfterChange", "Config", "SortBy", "Delimters"]


# kept as a name for the models package export and call sites; the set
# of valid values now lives in the attribute registry.
type SortBy = str
type Delimters = Literal[".", "/", "-", "|"]
type AfterChange = Literal["quiet", "line", "list", "last-view"]


class Config(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    auto_prune: bool = Field(
        default=False,
        description="Remove done items whenever a list is viewed.",
    )
    silent_prune: bool = Field(
        default=False,
        description=(
            "With --prune and after_change list, print only the pruned "
            "items, not the lists."
        ),
    )
    prune_to_trash: bool = Field(
        default=False,
        description=(
            "Send pruned items to the trash instead of deleting them."
        ),
    )
    # 0 keeps entries forever; the cap keeps date math from overflowing.
    trash_retention_days: int = Field(
        default=30,
        ge=0,
        le=36500,
        description=(
            "Days to keep items in the trash, up to 36500. 0 or none keeps "
            "them forever."
        ),
    )
    # 0 turns undo off.
    undo_depth: int = Field(
        default=10,
        ge=0,
        le=100,
        description=(
            "How many commands --undo can step back through, up to 100. "
            "0 turns undo off."
        ),
    )
    after_change: AfterChange = Field(
        default="line",
        description=(
            "What prints after a command changes items: quiet, line, list, "
            "or last-view."
        ),
    )
    show_reminders: bool = Field(
        default=True,
        description=(
            "Print a line counting overdue and due-today items above "
            "commands."
        ),
    )
    show_planned: bool = Field(
        default=False,
        description=(
            "Show items that start after today in views instead of hiding "
            "them."
        ),
    )
    inherit_sublist_color: bool = Field(
        default=True,
        description="New sublists take the nearest ancestor's color.",
    )
    sublist_delimiter: Delimters = Field(
        default=".",
        description=(
            "Character used to type and show nested list names: . / - or |"
        ),
    )
    default_list: str = Field(
        default="inbox",
        min_length=1,
        description="List used when no list or item id is given.",
    )
    default_sort: SortBy = Field(
        default="created_at",
        description=(
            "Sort key for items: created_at, priority, tags, due_date, or "
            "manual. Changing it re-sorts every list."
        ),
    )
    default_priority: Priority = Field(
        default=Priority.MEDIUM,
        description="Priority for new items: low, medium, or high.",
    )
    default_color: Color | None = Field(
        default=Color.WHITE,
        description="Color for lists created without --color.",
    )
    agenda_window: str = Field(
        default="week",
        description=(
            "Default --agenda window: today, week, overdue, or a number of "
            "days."
        ),
    )
    agenda_include_overdue: bool = Field(
        default=True,
        description="Also show overdue items in --agenda windows.",
    )
    log_window: str = Field(
        default="week",
        description=(
            "Default --log and --stats window: today, week, month, or a "
            "number of days."
        ),
    )
    tui_theme: str | None = Field(
        default=None,
        description=(
            "Theme for tk --ui, such as nord. none uses Textual's default."
        ),
    )

    @field_serializer("default_priority")
    def _serialize_priority(self, value: Priority) -> str:
        return value.label

    @field_validator("default_sort")
    @classmethod
    def _validate_default_sort(cls, value: str) -> str:
        if value != MANUAL_SORT and value not in sortable():
            raise ValueError(
                f"'{value}' is not a valid value for 'default_sort'."
            )

        return value

    @field_validator("agenda_window")
    @classmethod
    def _validate_agenda_window(cls, value: str, info: ValidationInfo) -> str:
        saved = info.context and info.context.get("saved")

        # 1.2.0 could save a larger number, and rejecting it here would make
        # the whole config file count as corrupted.
        if saved and value.isdecimal() and int(value) > MAX_AGENDA_DAYS:
            return str(MAX_AGENDA_DAYS)

        try:
            return parse_agenda_window(value)
        except InvalidModifierValueError as e:
            raise ValueError(str(e)) from e

    @field_validator("log_window")
    @classmethod
    def _validate_log_window(cls, value: str) -> str:
        try:
            return parse_log_window(value)
        except InvalidModifierValueError as e:
            raise ValueError(str(e)) from e

    @field_validator("trash_retention_days", mode="before")
    @classmethod
    def _clear_trash_retention_days(cls, value: object) -> object:
        if isinstance(value, str) and is_clear_token(value):
            return 0

        return value

    @field_validator("tui_theme", mode="before")
    @classmethod
    def _clear_tui_theme(cls, value: object) -> object:
        if isinstance(value, str) and is_clear_token(value):
            return None

        return value

    def _has_key(self, key: str) -> None:
        if key in type(self).model_fields:
            return

        raise UnknownConfigKeyError(f"'{key}' is not a config key.")

    def get_value(self, key: str) -> object:
        """Return the current value of a config key."""

        self._has_key(key)
        return getattr(self, key)

    def set_value(self, key: str, raw_value: str) -> None:
        """Parse a CLI string and set a config key."""

        self._has_key(key)
        try:
            setattr(self, key, raw_value)
        except ValidationError as e:
            raise InvalidConfigValueError(
                f"'{raw_value}' is not a valid value for '{key}'."
            ) from e

        return None
