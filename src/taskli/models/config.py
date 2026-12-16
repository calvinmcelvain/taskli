"""The user settings model."""

import re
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
    InvalidViewNameError,
    UnknownConfigKeyError,
    UnknownViewError,
)
from .attributes import Color, Priority, is_clear_token
from .dates import MAX_AGENDA_DAYS, parse_agenda_window
from .registry import sortable

__all__ = ["AfterChange", "Config", "SortBy", "Delimters"]


# kept as a name for the models package export and call sites; the set
# of valid values now lives in the attribute registry.
type SortBy = str
type Delimters = Literal[".", "/", "-", "|"]
type AfterChange = Literal["quiet", "line", "list", "last-view"]


class Config(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    auto_prune: bool = False
    silent_prune: bool = False
    prune_to_trash: bool = False
    # 0 keeps entries forever; the cap keeps date math from overflowing.
    trash_retention_days: int = Field(default=30, ge=0, le=36500)
    # 0 turns undo off.
    undo_depth: int = Field(default=10, ge=0, le=100)
    after_change: AfterChange = "line"
    show_reminders: bool = True
    inherit_sublist_color: bool = True
    sublist_delimiter: Delimters = "."
    default_list: str = Field(default="inbox", min_length=1)
    default_sort: SortBy = "created_at"
    default_priority: Priority = Priority.MEDIUM
    default_color: Color | None = Color.WHITE
    agenda_window: str = "week"
    agenda_include_overdue: bool = True
    views: dict[str, str] = Field(default_factory=dict)

    @field_serializer("default_priority")
    def _serialize_priority(self, value: Priority) -> str:
        return value.label

    @field_validator("default_sort")
    @classmethod
    def _validate_default_sort(cls, value: str) -> str:
        if value not in sortable():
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

    @field_validator("trash_retention_days", mode="before")
    @classmethod
    def _clear_trash_retention_days(cls, value: object) -> object:
        if isinstance(value, str) and is_clear_token(value):
            return 0

        return value

    @field_validator("views")
    @classmethod
    def _validate_views(cls, value: dict[str, str]) -> dict[str, str]:
        for name in value:
            if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
                raise ValueError(f"'{name}' is not a valid view name.")

        return value

    def setting_keys(self) -> list[str]:
        """Return the config keys, which leave out the saved views."""

        return [k for k in type(self).model_fields if k != "views"]

    def _has_key(self, key: str) -> None:
        if key in self.setting_keys():
            return

        raise UnknownConfigKeyError(f"'{key}' is not a config key.")

    def save_view(self, name: str, flags: str) -> None:
        """Save a view's flags under a name, replacing any earlier one."""

        try:
            self.views = {**self.views, name: flags}
        except ValidationError as e:
            raise InvalidViewNameError(
                f"'{name}' is not a valid view name."
            ) from e

        return None

    def view_flags(self, name: str) -> str:
        """Return the flags saved under a view's name."""

        if name not in self.views:
            raise UnknownViewError(f"no saved view '{name}'.")

        return self.views[name]

    def drop_view(self, name: str) -> None:
        """Remove a saved view."""

        self.view_flags(name)
        self.views = {k: v for k, v in self.views.items() if k != name}

        return None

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
