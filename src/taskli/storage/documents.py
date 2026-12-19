"""Reading, writing, and upgrading the versioned JSON files."""

import copy
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ValidationError

from .. import migrations
from ..exceptions import (
    CorruptedConfigFileError,
    CorruptedDailyCountsFileError,
    CorruptedListFileError,
    CorruptedSavedViewsFileError,
    CorruptedTrashFileError,
    OutdatedConfigFileError,
    OutdatedDailyCountsFileError,
    OutdatedListFileError,
    OutdatedSavedViewsFileError,
    OutdatedTrashFileError,
    TaskliError,
)
from ..models.config import Config
from ..models.daily_counts import DailyCounts
from ..models.lists import TaskliList
from ..models.saved_views import SavedViews
from ..models.trash import Trash
from .files import atomic_write

type Step = Callable[[dict[str, Any], int], dict[str, Any]]


@dataclass(frozen=True)
class Document[M: BaseModel]:
    """One kind of versioned file, and how to load, save, and upgrade it."""

    kind: str
    model: type[M]
    version: int
    # the last step upgrades to ``version``, and each one before it to the
    # version before.
    steps: tuple[Step, ...]
    corrupted_error: type[TaskliError]
    outdated_error: type[TaskliError]

    @property
    def _oldest_version(self) -> int:
        """Return the version the first step upgrades from."""

        return self.version - len(self.steps)

    def _recorded_version(self, raw: dict[str, Any]) -> int:
        """Return the version in ``raw``, or the oldest without a valid one."""

        version = raw.get("version")
        if isinstance(version, int) and not isinstance(version, bool):
            return max(version, self._oldest_version)

        return self._oldest_version

    def _validate(self, raw: dict[str, Any]) -> M:
        """Build the model from a saved file's contents."""

        # only `Config` looks at the context.
        return self.model.model_validate(raw, context={"saved": True})

    def is_outdated(self, raw: dict[str, Any]) -> bool:
        """Return whether a parsed file is on an older schema."""

        return self._recorded_version(raw) < self.version

    def upgrade(self, raw: dict[str, Any], next_id: int = 1) -> dict[str, Any]:
        """Return an upgraded copy, numbering new ids from ``next_id``."""

        working = copy.deepcopy(raw)
        version = self._recorded_version(raw)
        for step in self.steps[version - self._oldest_version :]:
            working = step(working, next_id)

        # a file from a newer taskli keeps its own version.
        if version < self.version:
            working["version"] = self.version

        return working

    def read(self, path: Path) -> M:
        """Load a file, raising when it is corrupted or outdated."""

        message = (
            f"{self.kind} file '{path}' is corrupted and could not be read."
        )
        try:
            raw = json.loads(path.read_text())
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise self.corrupted_error(message) from e

        if not isinstance(raw, dict):
            raise self.corrupted_error(message)

        if self.is_outdated(raw):
            raise self.outdated_error(
                f"{self.kind} file '{path}' is on an older schema; "
                "run 'tk --migrate'."
            )

        try:
            return self._validate(raw)
        except ValidationError as e:
            raise self.corrupted_error(message) from e

    def write(self, path: Path, model: M) -> None:
        """Save a model, stamped with the current version."""

        raw = model.model_dump(mode="json")
        raw["version"] = self.version
        atomic_write(path, json.dumps(raw, indent=2).encode())

        return None

    def migrate(self, path: Path, next_id: Callable[[], int]) -> str:
        """Upgrade a file in place, unless it is current or unreadable.

        Returns
        -------
        str
            ``"migrated"``, ``"current"``, or ``"unreadable"``. An
            unreadable file is left untouched.
        """

        try:
            raw = json.loads(path.read_text())
            if not isinstance(raw, dict):
                return "unreadable"
            if not self.is_outdated(raw):
                return "current"

            upgraded = self.upgrade(raw, next_id())
            self._validate(upgraded)
            atomic_write(path, json.dumps(upgraded, indent=2).encode())
        except Exception:
            # one bad file must not keep the others from being migrated.
            return "unreadable"

        return "migrated"


# all here, since `ids` needs two of them and the modules that own the files
# import `ids`.
CONFIG = Document(
    kind="config",
    model=Config,
    version=migrations.CURRENT_CONFIG_VERSION,
    steps=migrations.CONFIG_STEPS,
    corrupted_error=CorruptedConfigFileError,
    outdated_error=OutdatedConfigFileError,
)
DAILY_COUNTS = Document(
    kind="daily counts",
    model=DailyCounts,
    version=migrations.CURRENT_DAILY_COUNTS_VERSION,
    steps=migrations.DAILY_COUNTS_STEPS,
    corrupted_error=CorruptedDailyCountsFileError,
    outdated_error=OutdatedDailyCountsFileError,
)
LIST = Document(
    kind="list",
    model=TaskliList,
    version=migrations.CURRENT_LIST_VERSION,
    steps=migrations.LIST_STEPS,
    corrupted_error=CorruptedListFileError,
    outdated_error=OutdatedListFileError,
)
SAVED_VIEWS = Document(
    kind="saved views",
    model=SavedViews,
    version=migrations.CURRENT_SAVED_VIEWS_VERSION,
    steps=migrations.SAVED_VIEWS_STEPS,
    corrupted_error=CorruptedSavedViewsFileError,
    outdated_error=OutdatedSavedViewsFileError,
)
TRASH = Document(
    kind="trash",
    model=Trash,
    version=migrations.CURRENT_TRASH_VERSION,
    steps=migrations.TRASH_STEPS,
    corrupted_error=CorruptedTrashFileError,
    outdated_error=OutdatedTrashFileError,
)
