"""What a command works on: the storage folder, config, lists."""

from collections.abc import Iterator
from contextlib import suppress
from itertools import count
from pathlib import Path
from typing import NamedTuple

from . import clock
from .env import RESERVED
from .exceptions import (
    AmbiguousItemError,
    InvalidListNameError,
    ItemNotFoundError,
    ListAlreadyExistsError,
    ListNotFoundError,
    OutdatedListFileError,
    TaskliError,
)
from .hierarchy import ancestor_chain, descendant_list_names
from .models.attributes import Color
from .models.config import Config
from .models.items import TaskliItem
from .models.lists import TaskliList
from .models.query import Sort
from .models.saved_views import SavedViews
from .models.trash import Trash, TrashEntry
from .storage.config import load_config, save_config
from .storage.ids import load_next_id
from .storage.lists import (
    apply_rename,
    delete_list,
    list_all_lists,
    list_exists,
    list_identity,
    load_list,
    plan_rename,
    save_list,
)
from .storage.saved_views import load_saved_views, save_saved_views
from .storage.trash import load_trash, save_trash

LoadErrors = list[tuple[str, OSError | TaskliError]]

# ``Workspace.list`` shadows the builtin inside the class, so its other
# signatures spell ``list[...]`` this way.
_List = list

_ListKey = tuple[int, int] | str


class Found(NamedTuple):
    # the id as the user gave it, which stays put when item.id changes.
    given_id: str
    item: TaskliItem
    task_list: TaskliList


class Workspace:
    """What a command works on: the storage folder, config, lists, trash."""

    def __init__(
        self,
        storage_dir: Path,
        config: Config,
        *,
        read_only: bool = False,
    ) -> None:
        self.storage_dir = storage_dir
        self.config = config
        self._read_only = read_only
        self._loaded: dict[_ListKey, TaskliList] = {}
        self._trash: Trash | None = None
        self._views: SavedViews | None = None

    @classmethod
    def for_reading(cls, storage_dir: Path) -> "Workspace":
        """Return a workspace that refuses to write, for views."""

        return cls(storage_dir, load_config(storage_dir), read_only=True)

    def _check_writable(self) -> None:
        """Raise if the workspace was opened for reading only."""

        if self._read_only:
            raise RuntimeError("workspace is read-only")

        return None

    @property
    def default_list(self) -> str:
        """The default list's name, with the delimiter read as a dot."""

        return self.config.default_list.replace(
            self.config.sublist_delimiter, "."
        )

    def list(self, name: str) -> TaskliList:
        """Return a list, loading it once however many names reach it."""

        cached = self._loaded.get(list_identity(self.storage_dir, name))
        if cached is not None:
            return cached

        if list_exists(self.storage_dir, name):
            task_list = load_list(self.storage_dir, name)
        elif name == self.default_list:
            # written without the lock: a locked command could create it
            # first, as with `load_list` before.
            self.check_list_name(name)
            task_list = TaskliList(name=name)
            save_list(self.storage_dir, task_list)
        else:
            raise ListNotFoundError(
                f"list '{name}' does not exist. Run 'tk --lists' to see "
                "available lists."
            )
        self._remember(task_list)

        return task_list

    def check_list_name(self, name: str) -> None:
        """Raise if a new list can't have this name."""

        for prefix in RESERVED.prefixes:
            if name.startswith(prefix):
                raise InvalidListNameError(
                    f"'{name}' is not a valid list name: names can't start "
                    f"with '{prefix}'."
                )

        return None

    def _remember(self, task_list: TaskliList) -> None:
        """Cache a list under its file's identity as it is now on disk."""

        # a save replaces the file, so a key from before it no longer matches.
        stale = [
            key for key, cached in self._loaded.items() if cached is task_list
        ]
        for key in stale:
            del self._loaded[key]
        self._loaded[list_identity(self.storage_dir, task_list.name)] = (
            task_list
        )

        return None

    def _forget(self, names: _List[str]) -> None:
        """Drop the cached lists reached by these names, before they change."""

        # by file as well as name: a list loaded through an alias is cached
        # under another name.
        keys = {list_identity(self.storage_dir, name) for name in names}
        self._loaded = {
            key: cached
            for key, cached in self._loaded.items()
            if key not in keys and cached.name not in names
        }

        return None

    def load_or_create(self, name: str) -> TaskliList:
        """Return a list, creating it empty if it doesn't exist yet."""

        self._check_writable()
        if list_exists(self.storage_dir, name):
            return self.list(name)

        self.check_list_name(name)
        self.ensure_ancestors(name)
        task_list = TaskliList(name=name, color=self._new_color(name, None))
        save_list(self.storage_dir, task_list)
        self._remember(task_list)

        return task_list

    def create(self, name: str, color: Color | None = None) -> TaskliList:
        """Create an empty list, and any missing ancestors."""

        self._check_writable()
        if list_exists(self.storage_dir, name):
            raise ListAlreadyExistsError(f"list '{name}' already exists.")

        self.check_list_name(name)
        self.ensure_ancestors(name)
        task_list = TaskliList(name=name, color=self._new_color(name, color))
        save_list(self.storage_dir, task_list)
        self._remember(task_list)

        return task_list

    def delete(self, name: str) -> _List[str]:
        """Delete a list and its descendants, returning the descendants."""

        self._check_writable()
        self._forget(
            [
                name,
                *descendant_list_names(name, list_all_lists(self.storage_dir)),
            ]
        )

        return delete_list(self.storage_dir, name)

    def rename(self, old_name: str, new_name: str) -> _List[tuple[str, str]]:
        """Rename a list and its descendants, returning each (old, new)."""

        self._check_writable()
        # validated first, so a failure leaves nothing behind.
        self.check_list_name(new_name)
        renames = plan_rename(self.storage_dir, old_name, new_name)
        if not renames:
            return []

        self.ensure_ancestors(new_name)
        self._forget([old for old, _ in renames])
        apply_rename(self.storage_dir, renames)

        return renames

    def ensure_ancestors(self, name: str) -> None:
        """Create any missing ancestor lists."""

        self._check_writable()
        for ancestor in ancestor_chain(name):
            if not list_exists(self.storage_dir, ancestor):
                save_list(
                    self.storage_dir,
                    TaskliList(
                        name=ancestor,
                        color=self._new_color(ancestor, None),
                    ),
                )

        return None

    def _inherited_color(self, name: str) -> Color | None:
        """Return the color of the nearest ancestor that loads, or None."""

        for ancestor in reversed(ancestor_chain(name)):
            if not list_exists(self.storage_dir, ancestor):
                continue
            try:
                return load_list(self.storage_dir, ancestor).color
            except TaskliError:
                continue

        return None

    def _new_color(self, name: str, explicit: Color | None) -> Color | None:
        """Resolve a new list's color: explicit > inherited > default."""

        if explicit is not None:
            return explicit
        if self.config.inherit_sublist_color:
            inherited = self._inherited_color(name)
            if inherited is not None:
                return inherited

        return self.config.default_color

    def all_lists(self) -> tuple[_List[TaskliList], LoadErrors]:
        """Return every loadable list, then the name and error of the rest."""

        lists: list[TaskliList] = []
        load_errors: LoadErrors = []
        for name in list_all_lists(self.storage_dir):
            try:
                lists.append(self.list(name))
            except (OSError, TaskliError) as e:
                load_errors.append((name, e))

        return lists, load_errors

    def search(
        self, list_name: str | None
    ) -> tuple[_List[TaskliList], LoadErrors]:
        """Load the list to search, or every list when none is named."""

        if list_name is None:
            return self.all_lists()

        return [self.list(list_name)], []

    @staticmethod
    def _find_item(
        lists: _List[TaskliList], item_id: str, list_name: str | None
    ) -> tuple[TaskliItem, TaskliList]:
        """Find the one item with an id, raising if none or several have it."""

        if list_name is not None:
            [task_list] = lists

            return task_list.get_item(item_id), task_list

        matches: list[tuple[TaskliItem, TaskliList]] = []
        for task_list in lists:
            with suppress(ItemNotFoundError):
                matches.append((task_list.get_item(item_id), task_list))
        if not matches:
            raise ItemNotFoundError(f"no item with id {item_id}.")
        if len(matches) > 1:
            names = ", ".join(
                f"'{task_list.name}'" for _, task_list in matches
            )
            raise AmbiguousItemError(
                f"id {item_id} is in more than one list ({names}); "
                "give LIST to pick one."
            )

        return matches[0]

    def find(
        self,
        lists: _List[TaskliList],
        item_ids: _List[str],
        list_name: str | None,
        *,
        drop_covered: bool = False,
    ) -> tuple[_List[Found], _List[TaskliError]]:
        """Resolve ids to items, deduped by identity, and note failures."""

        # an ancestor already carries a covered item in the
        # whole-subtree ops (remove, move, copy); marking doesn't cascade.
        resolved: list[Found] = []
        failures: list[TaskliError] = []
        seen: set[int] = set()
        for item_id in item_ids:
            try:
                item, task_list = self._find_item(lists, item_id, list_name)
            except (AmbiguousItemError, ItemNotFoundError) as e:
                failures.append(e)
                continue
            if id(item) in seen:
                continue
            seen.add(id(item))
            resolved.append(Found(item_id, item, task_list))

        if drop_covered:
            # the ancestor carries the descendant, same as duplicate ids
            # collapsing to one action.
            covered = {found.item.id for found in resolved}
            resolved = [
                found
                for found in resolved
                if not any(
                    found.item.id.startswith(f"{ancestor}.")
                    for ancestor in covered
                )
            ]

        return resolved, failures

    def find_one(
        self,
        lists: _List[TaskliList],
        load_errors: LoadErrors,
        item_id: str,
        list_name: str | None,
    ) -> tuple[TaskliItem, TaskliList]:
        """Resolve a single id to its item and list, raising on a failure."""

        resolved, failures = self.find(lists, [item_id], list_name)
        self.settle(failures, load_errors, required=True)
        [(_, item, task_list)] = resolved

        return item, task_list

    def settle(
        self,
        failures: _List[TaskliError],
        load_errors: LoadErrors,
        *,
        required: bool = False,
    ) -> _List[str]:
        """Turn failed lookups into warnings, or into an error if required."""

        # an id that wasn't found may be in a list that failed to
        # load, so those errors only matter then; an outdated one always does.
        warnings = [str(failure) for failure in failures]
        if any(isinstance(failure, ItemNotFoundError) for failure in failures):
            for _, error in load_errors:
                if isinstance(error, OutdatedListFileError):
                    raise error
            warnings.extend(
                f"list '{name}' could not be loaded, so it was not searched."
                for name, _ in load_errors
            )
        if failures and required:
            raise type(failures[0])(" ".join(warnings))

        return warnings

    def new_ids(self) -> Iterator[str]:
        """Yield unused global ids, reading the counter on the first."""

        yield from map(str, count(load_next_id(self.storage_dir)))

    @property
    def trash(self) -> Trash:
        """The trash, read from disk the first time it is needed."""

        if self._trash is None:
            self._trash = load_trash(self.storage_dir)

        return self._trash

    @property
    def views(self) -> SavedViews:
        """The saved views, read from disk the first time they are needed."""

        if self._views is None:
            self._views = load_saved_views(self.storage_dir)

        return self._views

    def save_views(self) -> None:
        """Save the saved views."""

        self._check_writable()
        save_saved_views(self.storage_dir, self.views)

        return None

    def send_to_trash(self, entries: _List[TrashEntry]) -> None:
        """Add entries to the trash file, leaving it unread when none given."""

        self._check_writable()
        if not entries:
            return None

        self.trash.add(entries)
        self.save_trash()

        return None

    def save_trash(self) -> None:
        """Drop expired entries from the trash, then save it."""

        self._check_writable()
        self.trash.purge(self.config.trash_retention_days, clock.now())
        save_trash(self.storage_dir, self.trash)

        return None

    def save_config(self) -> None:
        """Save the config."""

        self._check_writable()
        save_config(self.storage_dir, self.config)

        return None

    def resort(self, *task_lists: TaskliList) -> None:
        """Sort and reindex lists by the configured default sort."""

        sort = Sort.from_default_sort(self.config.default_sort)
        for task_list in task_lists:
            task_list.resort(sort)

        return None

    def resort_all(self) -> None:
        """Resort and reindex every list on disk."""

        self._check_writable()
        sort = Sort.from_default_sort(self.config.default_sort)
        for name in list_all_lists(self.storage_dir):
            try:
                task_list = self.list(name)
            except TaskliError:
                continue

            task_list.resort(sort)
            self.save(task_list)

        return None

    def name(self, task_list_or_name: TaskliList | str) -> str:
        """Return a list's display name, using the configured delimiter."""

        if isinstance(task_list_or_name, str):
            task_list_or_name = TaskliList(name=task_list_or_name)

        return task_list_or_name.display_name(self.config.sublist_delimiter)

    def save(self, *task_lists: TaskliList) -> None:
        """Save lists in the order given."""

        self._check_writable()
        for task_list in task_lists:
            save_list(self.storage_dir, task_list)
            self._remember(task_list)

        return None
