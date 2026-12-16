"""The saved views: named sets of view flags."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..exceptions import InvalidViewNameError, UnknownViewError

__all__ = ["SavedViews"]

_VIEW_NAME = re.compile(r"[A-Za-z0-9_-]+")


def _is_valid(name: str) -> bool:
    """Return whether a view name has only characters it can hold."""

    return bool(_VIEW_NAME.fullmatch(name))


def _check_name(name: str) -> str:
    """Return a view name, raising if it has characters it can't hold."""

    if not _is_valid(name):
        raise InvalidViewNameError(f"'{name}' is not a valid view name.")

    return name


class SavedViews(BaseModel):
    model_config = ConfigDict(validate_assignment=True)

    views: dict[str, str] = Field(default_factory=dict)

    @field_validator("views")
    @classmethod
    def _valid_names(cls, views: dict[str, str]) -> dict[str, str]:
        """Reject a view name with characters it can't hold."""

        # a ValueError, so a bad name in a file reads as a corrupted file.
        for name in views:
            if not _is_valid(name):
                raise ValueError(f"'{name}' is not a valid view name.")

        return views

    def save(self, name: str, flags: str) -> None:
        """Store flags under a name, replacing any view of that name."""

        _check_name(name)
        self.views = {**self.views, name: flags}

        return None

    def drop(self, name: str) -> None:
        """Remove a view, raising if there is none of that name."""

        self.flags(name)
        self.views = {k: v for k, v in self.views.items() if k != name}

        return None

    def flags(self, name: str) -> str:
        """Return a view's flags, raising if there is none of that name."""

        try:
            return self.views[name]
        except KeyError:
            raise UnknownViewError(f"no saved view '{name}'.") from None
