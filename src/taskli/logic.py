"""Per-command orchestration between the CLI and storage/models."""

from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from itertools import count
from pathlib import Path
from typing import Concatenate, NamedTuple, cast

from . import clock
from .env import NEXT_ID_FILE_NAME, TRASH_FILE_NAME, resolve_storage_dir
from .exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    ItemNotFoundError,
    ListAlreadyExistsError,
    ListNotFoundError,
    NothingToUndoError,
    OutdatedListFileError,
    TaskliError,
    UndoConflictError,
    UndoInterruptedError,
)
from .hierarchy import ancestor_chain, descendant_list_names
from .models import registry
from .models.attributes import Color, Operator
from .models.config import Config
from .models.items import TaskliItem
from .models.lists import TaskliList
from .models.query import (
    Criterion,
    Filter,
    Sort,
    agenda_criteria,
    agenda_end,
    due_to_criteria,
    planned_criteria,
)
from .models.trash import Trash, TrashEntry
from .models.tree import walk_items
from .models.undo import FileState
from .storage.config import config_file_path, load_config, save_config
from .storage.documents import CONFIG, LIST, TRASH
from .storage.ids import advance_counter, load_next_id, root_ids
from .storage.last_view import load_last_view, save_last_view
from .storage.lists import (
    apply_rename,
    delete_list,
    list_all_lists,
    list_exists,
    list_file_path,
    list_identity,
    load_list,
    plan_rename,
    save_list,
)
from .storage.lock import storage_lock
from .storage.trash import load_trash, save_trash, trash_file_path
from .storage.undo import (
    apply_undo,
    clear_undo,
    extend_undo,
    load_undo,
    read_file_states,
    record_undo,
)


class Change(NamedTuple):
    action: str
    item_id: str
    text: str
    # the display name, not the storage name.
    list_name: str


@dataclass
class CommandResult:
    messages: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    changes: list[Change] = field(default_factory=list)
    # what undoing the command reports, when that isn't ``messages``.
    undo_messages: list[str] = field(default_factory=list)
    exit_code: int = 0
    item_view: TaskliList | None = None
    tree_view: list[TaskliList] | None = None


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

    @classmethod
    def for_reading(cls, storage_dir: Path) -> "Workspace":
        """Return a workspace that refuses to write, for views."""

        return cls(storage_dir, load_config(storage_dir), read_only=True)

    def _check_writable(self) -> None:
        """Raise if the workspace was opened for reading only."""

        if self._read_only:
            raise RuntimeError("workspace is read-only")

        return None

    def list(self, name: str) -> TaskliList:
        """Return a list, loading it once however many names reach it."""

        cached = self._loaded.get(list_identity(self.storage_dir, name))
        if cached is not None:
            return cached

        if list_exists(self.storage_dir, name):
            task_list = load_list(self.storage_dir, name)
        elif name == self.config.default_list.replace(
            self.config.sublist_delimiter, "."
        ):
            # written without the lock: a locked command could create it
            # first, as with `load_list` before.
            task_list = TaskliList(name=name)
            save_list(self.storage_dir, task_list)
        else:
            raise ListNotFoundError(
                f"list '{name}' does not exist. Run 'tk --lists' to see "
                "available lists."
            )
        self._remember(task_list)

        return task_list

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
        """Resolve ids to items, deduped by identity, and collect the failures.

        With ``drop_covered``, also drop any resolved item that lives inside
        another resolved item's subtree -- for the whole-subtree ops
        (remove / move / copy) the ancestor already carries it. The mark ops
        leave it off, since marking does not cascade.
        """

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
        """Turn failed lookups into warnings, or into an error if required.

        The lists that failed to load matter only when an id wasn't found,
        since one of them may have it. An outdated one is always an error.
        """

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


def locked[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Run the whole of ``func`` while holding the storage lock."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with storage_lock(resolve_storage_dir()):
            return func(*args, **kwargs)

    return wrapper


def undoable[**P](
    func: Callable[Concatenate[Workspace, P], CommandResult],
) -> Callable[P, CommandResult]:
    """Run ``func`` on a workspace under the lock, recording it for undo."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> CommandResult:
        storage_dir = resolve_storage_dir()
        with storage_lock(storage_dir):
            # create a missing config now, so it isn't recorded as a file
            # the command created.
            config = load_config(storage_dir)
            before = read_file_states(storage_dir)

            try:
                result = func(Workspace(storage_dir, config), *args, **kwargs)
            except BaseException:
                # a failed or interrupted command can leave changes behind.
                _record_changes(storage_dir, before, [])
                raise

            messages = result.undo_messages or result.messages
            if not _record_changes(storage_dir, before, messages):
                result.warnings.append(
                    "could not save the full undo history; 'tk --undo' may "
                    "revert only part of this command, or an earlier one."
                )

            return result

    return wrapper


def _undo_depth(storage_dir: Path) -> int | None:
    """Return the configured undo depth, or None if the config won't load."""

    try:
        return load_config(storage_dir).undo_depth
    except (OSError, TaskliError):
        return None


def _record_changes(
    storage_dir: Path,
    before: dict[str, FileState | None],
    messages: list[str],
) -> bool:
    """Record the changes since ``before``, returning whether it worked."""

    # read after the command, so a new depth applies at once.
    depth = _undo_depth(storage_dir)
    if depth is None:
        return False

    return record_undo(storage_dir, before, messages, depth)


def storage_path() -> Path:
    """Return the storage directory currently in use.

    Returns
    -------
    Path
        The resolved storage directory.
    """

    return resolve_storage_dir()


def record_view(view: dict[str, object]) -> None:
    """Save the parameters of the view just shown.

    Parameters
    ----------
    view : dict[str, object]
        The JSON-serialisable view parameters to save.
    """

    save_last_view(resolve_storage_dir(), view)

    return None


def last_view() -> dict[str, object] | None:
    """Return the parameters of the most recently recorded view.

    Returns
    -------
    dict[str, object] | None
        The saved view parameters, or ``None`` when none were recorded
        or the record is unreadable.
    """

    return load_last_view(resolve_storage_dir())


def _resolve_modifiers(raw: dict[str, object]) -> dict[str, object]:
    """Turn raw string modifier values into typed field values."""

    typed: dict[str, object] = {}
    for name, value in raw.items():
        attr = registry.ATTRIBUTES.get(name)
        if attr is None:
            raise InvalidModifierValueError(f"unknown modifier '{name}'.")
        parse = attr.parse
        if parse is None:
            typed[name] = value
            continue
        try:
            # the cli only ever supplies str modifier values.
            typed[name] = parse(cast(str, value))
        except InvalidModifierValueError:
            raise
        except (KeyError, ValueError, TaskliError) as error:
            raise InvalidModifierValueError(
                f"invalid value for '{name}': {value!r}."
            ) from error

    return typed


def _per_item(typed: dict[str, object]) -> dict[str, object]:
    """Copy a typed modifier mapping, duplicating its list values."""

    return {
        key: list(value) if isinstance(value, list) else value
        for key, value in typed.items()
    }


def _touched_lists(resolved: list[Found]) -> list[TaskliList]:
    """Return the lists holding the resolved items, each once."""

    return list(
        {id(found.task_list): found.task_list for found in resolved}.values()
    )


def _set_view(
    result: CommandResult,
    touched: list[TaskliList],
    searched: list[TaskliList],
    list_name: str | None,
) -> None:
    """Show the touched lists, or a named list no id was found in."""

    shown = touched
    if not shown and list_name is not None:
        shown = searched
    if len(shown) == 1:
        result.item_view = shown[0]
    elif shown:
        result.tree_view = shown

    return None


@undoable
def add(
    ws: Workspace,
    list_name: str | None,
    texts: list[str],
    modifiers: dict[str, object],
    parent_id: str | None = None,
) -> CommandResult:
    """Add one or more items to a list, creating the list if missing.

    Parameters
    ----------
    list_name : str | None
        The target list, or ``None`` for the list holding
        ``parent_id``. Only valid as ``None`` with a ``parent_id``.
    texts : list[str]
        One entry per item to add.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name, applied to every item
        added in this call. A missing ``priority`` falls back to the
        config default.
    parent_id : str | None, optional
        The id of an existing item to nest the new items under, or
        ``None`` to add them at the top level, each with a new global
        id.

    Returns
    -------
    CommandResult
        One message and one ``"added"`` change (at the item's
        post-sort id) per added item, plus the list as the item view.
    """

    # resolve before load_or_create so a bad value doesn't leave an empty
    # list file behind.
    raw = dict(modifiers)
    raw.setdefault("priority", ws.config.default_priority.label)
    typed = _resolve_modifiers(raw)

    if list_name is not None:
        task_list = ws.load_or_create(list_name)
        parent = None if parent_id is None else task_list.get_item(parent_id)
    else:
        assert parent_id is not None
        lists, load_errors = ws.all_lists()
        parent, task_list = ws.find_one(lists, load_errors, parent_id, None)
    display_name = ws.name(task_list)

    if parent is None:
        new_ids = ws.new_ids()
        added = [
            task_list.add_item(text, _per_item(typed), item_id=next(new_ids))
            for text in texts
        ]
    else:
        added = [
            task_list.add_item(text, _per_item(typed), parent=parent)
            for text in texts
        ]

    # resort before reading ids back: reindex can renumber new subtasks.
    ws.resort(task_list)

    result = CommandResult(item_view=task_list)
    for item in added:
        result.messages.append(f"added #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("added", item.id, item.text, display_name)
        )

    ws.save(task_list)

    return result


@undoable
def set_list_color(ws: Workspace, name: str, color: str) -> CommandResult:
    """Recolor an existing list.

    Parameters
    ----------
    name : str
        The list to recolor.
    color : str
        Color name (lower-cased).

    Returns
    -------
    CommandResult
        The status message plus the list as the item view.
    """

    task_list = ws.list(name)
    task_list.set_color(Color[color.upper()])
    message = f"updated color of '{ws.name(task_list)}' to '{color}'."

    ws.save(task_list)

    return CommandResult(messages=[message], item_view=task_list)


@undoable
def edit(
    ws: Workspace,
    list_name: str | None,
    item_ids: list[str],
    modifiers: dict[str, object],
    parent_id: str | None = None,
) -> CommandResult:
    """Apply the same modifiers to one or more items.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list. This goes for ``parent_id`` too.
    item_ids : list[str]
        Ids to edit. Failed lookups are tolerated when several are
        given; a single one is an error and saves nothing.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name. The reserved
        ``add_tag`` key appends to each item's existing tags instead of
        replacing them.
    parent_id : str | None, optional
        The id of an existing item to re-nest the item under, or
        ``None`` to leave its position alone. An empty string un-nests
        the item back to the top level, giving a subtask a new global
        id. Valid with a single id only.

    Returns
    -------
    CommandResult
        One message and one ``"updated"`` change per edited item (at its
        post-edit id), one warning per failed id, plus the changed lists
        as the item view, or as the tree view when there are several;
        the exit code is 1 when any id failed.

    Notes
    -----
    Nesting an item under one in another list moves it to that list, and
    adds a warning that doesn't affect the exit code.
    """

    lists, load_errors = ws.search(list_name)

    mods = dict(modifiers)
    add_tag = cast(list[str] | None, mods.pop("add_tag", None))

    # resolve the values before the ids so a bad value fails first, with
    # nothing changed.
    typed = _resolve_modifiers(mods)
    resolved, failures = ws.find(lists, item_ids, list_name)
    warnings = ws.settle(failures, load_errors, required=len(item_ids) == 1)

    for _, item, _ in resolved:
        item.edit(_per_item(typed))
        if add_tag:
            item.add_tags(add_tag)

    touched = _touched_lists(resolved)
    if parent_id is not None:
        # the cli only allows --under with a single id.
        [(given_id, item, source)] = resolved
        target = source
        if not parent_id:
            root_id = None if item.is_root else next(ws.new_ids())
            source.reparent_item(item, None, root_id)
        else:
            parent, target = ws.find_one(
                lists, load_errors, parent_id, list_name
            )
            if target is source:
                source.reparent_item(item, parent)
            else:
                source.remove_item(item)
                target.attach_item(item, parent)

        # every branch keeps the same object, so item.id tracks the
        # renumbering; the resort places the item in default_sort order
        # within its new sibling group, matching add/move/copy. a plain
        # -e deliberately does not resort.
        ws.resort(target)

        if target is not source:
            source_name = ws.name(source)
            target_name = ws.name(target)
            warnings.append(
                f"moved #{given_id} from '{source_name}' to "
                f"'{target_name}' as #{item.id}."
            )
            resolved = [Found(given_id, item, target)]

            # the target is saved first, so an interruption leaves a
            # duplicate rather than losing the item.
            touched = [target, source]

    # built after any resort, so each shows the item's current id.
    result = CommandResult(warnings=warnings, exit_code=1 if failures else 0)
    for _, item, task_list in resolved:
        display_name = ws.name(task_list)
        result.messages.append(f"updated #{item.id} in '{display_name}'.")
        result.changes.append(
            Change("updated", item.id, item.text, display_name)
        )

    ws.save(*touched)
    _set_view(result, touched, lists, list_name)

    return result


@undoable
def batch_actions(
    ws: Workspace,
    list_name: str | None,
    *,
    done: list[str] | None = None,
    undone: list[str] | None = None,
    in_progress: list[str] | None = None,
    remove: list[str] | None = None,
) -> CommandResult:
    """Apply status marks and removals in a single pass.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    done, undone, in_progress : list[str] | None
        Ids to mark done / not done / in progress, respectively.
    remove : list[str] | None
        Ids to move to the trash, each with its whole subtree.

    Returns
    -------
    CommandResult
        One message and one change per acted-on id (at the id as given,
        before any removal), one warning per failed id, plus the changed
        lists as the item view, or as the tree view when there are
        several; the exit code is 1 when any id failed.

    Notes
    -----
    Every id is looked up before anything is changed. Marks are applied
    before removals, so an item that is marked and then removed goes to
    the trash with its new status. An id under both a mark flag and
    ``remove`` (only possible via distinct raw strings, as
    ``-d 1.1 -rm 1``) is honoured for both -- the CLI rejects the same
    raw string under two flags before this is called.

    The trash is written before the lists, so an interrupted removal
    leaves a duplicate rather than losing the item.
    """

    marks = [
        (TaskliItem.mark_done, "done", done or []),
        (TaskliItem.mark_in_progress, "in progress", in_progress or []),
        (TaskliItem.mark_undone, "not done", undone or []),
    ]

    lists, load_errors = ws.search(list_name)

    marked = []
    failures: list[TaskliError] = []
    for mark, label, ids in marks:
        resolved, failed = ws.find(lists, ids, list_name)
        marked.append((mark, label, resolved))
        failures.extend(failed)
    removed, failed = ws.find(
        lists, remove or [], list_name, drop_covered=True
    )
    failures.extend(failed)

    result = CommandResult(
        warnings=ws.settle(failures, load_errors),
        exit_code=1 if failures else 0,
    )
    touched = _touched_lists(
        [found for _, _, resolved in marked for found in resolved] + removed
    )

    for mark, label, resolved in marked:
        for item_id, item, task_list in resolved:
            mark(item)
            display_name = ws.name(task_list)
            result.messages.append(
                f"marked #{item_id} {label} in '{display_name}'."
            )
            result.changes.append(
                Change(label, item_id, item.text, display_name)
            )

    # build every entry before the first removal, since each removal
    # renumbers the subtasks left behind.
    removed_at = clock.now()
    entries = [
        TrashEntry.from_item(task_list, item, removed_at)
        for _, item, task_list in removed
    ]
    ws.send_to_trash(entries)

    for item_id, item, task_list in removed:
        task_list.remove_item(item)
        display_name = ws.name(task_list)
        result.messages.append(f"removed #{item_id} from '{display_name}'.")
        result.changes.append(
            Change("removed", item_id, item.text, display_name)
        )

    ws.save(*touched)
    _set_view(result, touched, lists, list_name)

    return result


def trash_entries() -> list[TrashEntry]:
    """Return every entry in the trash.

    Returns
    -------
    list[TrashEntry]
        The entries, newest first; an entry's trash number is its
        1-based position.
    """

    return load_trash(resolve_storage_dir()).entries


@undoable
def restore(ws: Workspace, numbers: list[str]) -> CommandResult:
    """Put items from the trash back in the lists they came from.

    Parameters
    ----------
    numbers : list[str]
        Trash numbers to restore, tolerating unknown ones.

    Returns
    -------
    CommandResult
        One message and one ``"restored"`` change per restored item (at
        its id in the list), one warning per unknown number, plus every
        affected list as the tree view; the exit code is 1 when any
        number was unknown.

    Notes
    -----
    An item returns under its original parent, or to the top level when
    that parent is gone. At the top level it gets its old id back, or a
    new one if that id is in use or belonged to a subtask. A deleted
    origin list is recreated. Nothing is written when no number matches.
    """

    taken, unknown = ws.trash.take(numbers)

    result = CommandResult(
        warnings=[f"no item numbered {n} in the trash." for n in unknown],
        exit_code=1 if unknown else 0,
    )
    if not taken:
        return result

    # entries can spell one list's name differently, e.g. in another case.
    # the workspace gives those one object, or saving both would lose
    # changes.
    lists: dict[str, TaskliList] = {}
    for name in dict.fromkeys(entry.list_name for entry in taken):
        lists[name] = ws.load_or_create(name)
    affected = list(
        {id(task_list): task_list for task_list in lists.values()}.values()
    )

    used_ids = root_ids(ws.storage_dir)
    new_ids = ws.new_ids()

    # trash order puts a parent before a child removed earlier, so the
    # child finds it when both are restored together.
    for entry in taken:
        item = entry.item
        task_list = lists[entry.list_name]
        parent = entry.find_parent(task_list)
        if parent is not None:
            task_list.attach_item(item, parent)
            continue

        keeps_id = item.is_root and int(item.id) not in used_ids
        task_list.attach_item(item, None, None if keeps_id else next(new_ids))
        used_ids.add(int(item.id))

    # resort before reading ids back: reindex can renumber subtasks.
    ws.resort(*affected)

    for entry in taken:
        item = entry.item
        display_name = ws.name(lists[entry.list_name])
        result.messages.append(f"restored #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("restored", item.id, item.text, display_name)
        )

    # save the lists first, so an interrupted restore leaves a duplicate
    # rather than losing the item.
    ws.save(*affected)
    ws.save_trash()

    result.tree_view = affected

    return result


def _resolve_transfer(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> tuple[list[Found], TaskliList, CommandResult]:
    """Find the items and target of a move or copy, and start its result."""

    # without this, every item in every list would be moved or copied.
    assert list_name is not None or item_ids
    lists, load_errors = ws.search(list_name)

    # top-level ids only; each child subtree travels with its root. an id
    # used twice fails once.
    ids = item_ids or list(
        dict.fromkeys(item.id for source in lists for item in source.items)
    )
    resolved, failures = ws.find(lists, ids, list_name, drop_covered=True)
    result = CommandResult(
        warnings=ws.settle(failures, load_errors),
        exit_code=1 if failures else 0,
    )

    # last, since it can create the target. the workspace returns the
    # searched object when the target is one of the lists searched.
    target = ws.load_or_create(target_name)
    result.item_view = target

    return resolved, target, result


@undoable
def move(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> CommandResult:
    """Move items to the top level of a list, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The source list, or ``None`` to find each id in any list. Only
        valid as ``None`` with ``item_ids``.
    target_name : str
        The destination list, created if missing. It may also be a
        source.
    item_ids : list[str]
        Ids to move; empty moves every item in the source.

    Returns
    -------
    CommandResult
        One message per moved id, one ``"moved"`` change per moved item
        (at its id in the target), one warning per failed id, plus the
        target list as the item view; the exit code is 1 when any id
        failed.

    Notes
    -----
    A top-level item keeps its id, unless the target already has another
    item with that id. A subtask gets a new one.
    """

    resolved, target, result = _resolve_transfer(
        ws, list_name, target_name, item_ids
    )
    target_display_name = ws.name(target)

    new_ids = ws.new_ids()
    for item_id, item, source in resolved:
        # an interrupted move or a file copied by hand can leave the same
        # id in both lists.
        keeps_id = item.is_root and not any(
            other.id == item.id and other is not item for other in target.items
        )
        source.move_item(item, target, None if keeps_id else next(new_ids))
        display_name = ws.name(source)
        result.messages.append(
            f"moved #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("moved", item.id, item.text, target_display_name)
        )

    ws.resort(target)

    # save the target first, so an interrupted move leaves a duplicate
    # rather than losing the item.
    sources = [s for s in _touched_lists(resolved) if s is not target]
    ws.save(target, *sources)

    return result


@undoable
def copy(
    ws: Workspace,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
) -> CommandResult:
    """Copy items to the top level of a list, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The source list, or ``None`` to find each id in any list. Only
        valid as ``None`` with ``item_ids``.
    target_name : str
        The destination list, created if missing. It may also be a
        source.
    item_ids : list[str]
        Ids to copy; empty copies every item in the source.

    Returns
    -------
    CommandResult
        One message per copied id, one ``"copied"`` change per copied
        item (at its new id in the target), one warning per failed id,
        plus the target list as the item view; the exit code is 1 when
        any id failed.
    """

    resolved, target, result = _resolve_transfer(
        ws, list_name, target_name, item_ids
    )
    target_display_name = ws.name(target)

    new_ids = ws.new_ids()
    for item_id, item, source in resolved:
        new_id = next(new_ids)
        target.copy_item(item, new_id)
        display_name = ws.name(source)
        result.messages.append(
            f"copied #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("copied", new_id, item.text, target_display_name)
        )

    ws.resort(target)
    ws.save(target)

    return result


def _prune_list(ws: Workspace, task_list: TaskliList) -> list[TaskliItem]:
    """Prune a list without saving it, trashing the items if configured."""

    if ws.config.prune_to_trash:
        removed_at = clock.now()
        entries = [
            TrashEntry.from_item(task_list, item, removed_at)
            for item in task_list.done_subtrees()
        ]
        ws.send_to_trash(entries)

    return task_list.prune()


@undoable
def prune(
    ws: Workspace,
    list_name: str,
    prune_all: bool,
    target_given: bool,
) -> CommandResult:
    """Remove done items from one or more lists.

    Parameters
    ----------
    list_name : str
        The primary list to prune.
    prune_all : bool
        When true, also prune descendants (with a target) or every list
        on disk (without one).
    target_given : bool
        Whether an explicit list name was passed on the command line.

    Returns
    -------
    CommandResult
        One message per pruned list and one ``"pruned"`` change per
        removed item (at its pre-prune id), plus every pruned list as
        the tree view unless ``config.silent_prune`` is set.
    """

    names = [list_name]
    if prune_all:
        all_names = list_all_lists(ws.storage_dir)
        if target_given:
            all_names = descendant_list_names(list_name, all_names)
        names.extend(all_names)

    # several names can reach one file, e.g. through a symlink. the
    # workspace gives one object for them, so it is pruned and trashed once.
    loaded = [ws.list(name) for name in names]
    lists = list({id(task_list): task_list for task_list in loaded}.values())

    result = CommandResult()
    if not ws.config.silent_prune:
        result.tree_view = lists

    for task_list in lists:
        removed = _prune_list(ws, task_list)
        ws.save(task_list)

        display_name = ws.name(task_list)
        message = f"pruned {len(removed)} item(s) from '{display_name}'."
        result.messages.append(message)
        if removed:
            result.undo_messages.append(message)
        result.changes.extend(
            Change("pruned", item.id, item.text, display_name)
            for item in removed
        )

    return result


@undoable
def new_list(ws: Workspace, name: str, color: str | None) -> CommandResult:
    """Create and persist a new, empty list.

    Parameters
    ----------
    name : str
        The new list's name.
    color : str | None
        Color name (lower-cased), or None to inherit the nearest ancestor
        list's color, falling back to the config default.

    Returns
    -------
    CommandResult
        The status message plus the new list as the item view.
    """

    explicit = Color[color.upper()] if color else None

    task_list = ws.create(name, explicit)
    display_name = ws.name(task_list)

    return CommandResult(
        messages=[f"created list '{display_name}'."], item_view=task_list
    )


@undoable
def rename(ws: Workspace, old_name: str, new_name: str) -> CommandResult:
    """Rename a list and its descendants, updating references to them.

    Parameters
    ----------
    old_name : str
        The list's current name.
    new_name : str
        The list's new name.

    Returns
    -------
    CommandResult
        A single status message.

    Notes
    -----
    Trash entries from a renamed list are updated too, so restoring them
    goes to the new name. This includes entries from its already deleted
    sublists, unless the new name would be nested too deep to restore to.
    """

    old_display = ws.name(old_name)
    new_display = ws.name(new_name)

    if old_name == new_name:
        return CommandResult(
            messages=[f"'{old_display}' is already named '{old_display}'."]
        )

    # read the trash first, so a corrupted file fails before anything is
    # renamed.
    trash = ws.trash
    renamed = ws.rename(old_name, new_name)

    if len(renamed) > 1:
        message = (
            f"renamed '{old_display}' to '{new_display}' and "
            f"{len(renamed) - 1} sublist(s)."
        )
    else:
        message = f"renamed '{old_display}' to '{new_display}'."

    config = ws.config
    canonical_default = config.default_list.replace(
        config.sublist_delimiter, "."
    )
    for old, new in renamed:
        if canonical_default == old:
            config.default_list = new.replace(".", config.sublist_delimiter)
            ws.save_config()
            break

    # every sublist on disk was just renamed, so any other trashed name
    # under the old one belongs to a deleted sublist.
    trash_renames = dict(renamed)
    trashed_names = [entry.list_name for entry in trash.entries]
    for old in descendant_list_names(old_name, trashed_names):
        new = new_name + old[len(old_name) :]
        # a name more than two sublists deep could never be restored to.
        if len(ancestor_chain(new)) <= 2:
            trash_renames[old] = new

    # save the trash last, so a failed write can't leave the config naming
    # the old list.
    if trash.rename_lists(trash_renames):
        ws.save_trash()

    return CommandResult(messages=[message])


def delete_prompt(name: str) -> str:
    """Build the confirmation prompt for deleting a list.

    Parameters
    ----------
    name : str
        The list to be deleted.

    Returns
    -------
    str
        The prompt text, naming any descendant lists that would also go.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    descendants = descendant_list_names(name, list_all_lists(ws.storage_dir))
    display_name = ws.name(name)

    if not descendants:
        return f"delete list '{display_name}' and all its items?"

    display_descendants = [ws.name(d) for d in descendants]

    return (
        f"delete list '{display_name}' and its {len(descendants)} "
        f"sublist(s) ({', '.join(display_descendants)}) and all "
        "their items?"
    )


@undoable
def delete_confirmed(ws: Workspace, name: str) -> CommandResult:
    """Delete a list and its descendants after confirmation.

    Parameters
    ----------
    name : str
        The list to delete.

    Returns
    -------
    CommandResult
        A single status message; no list view (the list is gone).
    """

    display_name = ws.name(name)

    deleted_descendants = ws.delete(name)

    if deleted_descendants:
        message = (
            f"deleted list '{display_name}' and "
            f"{len(deleted_descendants)} sublist(s)."
        )
    else:
        message = f"deleted list '{display_name}'."

    return CommandResult(messages=[message])


@undoable
def set_config(ws: Workspace, key: str, value: str) -> CommandResult:
    """Set a config value, resorting every list if the sort changed.

    Parameters
    ----------
    key : str
        The config key to set.
    value : str
        The new value.

    Returns
    -------
    CommandResult
        A single status message.
    """

    ws.config.set_value(key, value)
    ws.save_config()

    if key == "default_sort":
        ws.resort_all()

    return CommandResult(messages=[f"set '{key}' to '{value}'."])


@locked
def undo() -> CommandResult:
    """Revert the file changes of the last recorded command.

    Returns
    -------
    CommandResult
        One message per message recorded for the reverted command, or a
        single generic one when there were none, plus every changed list that
        still exists as the tree view.

    Notes
    -----
    Undoing is not recorded itself, so calling this again steps back
    further. The id counter is reverted too, so the ids of undone items
    are handed out again. Nothing is changed when a file other than the
    counter has changed since the command was recorded. An undo that
    fails partway can be run again.
    """

    storage_dir = resolve_storage_dir()
    entry = load_undo(storage_dir)
    if entry is None:
        raise NothingToUndoError("nothing to undo.")

    # the entry's own names rather than a folder scan's, which can differ
    # in case from the file they reach. the id counter is left out: nobody
    # edits it, and `load_next_id` skips every id in use whatever it says.
    file_names = [name for name in entry.files if name != NEXT_ID_FILE_NAME]
    conflicts = entry.conflicts(read_file_states(storage_dir, file_names))
    if conflicts:
        conflict_names = ", ".join(f"'{name}'" for name in conflicts)
        raise UndoConflictError(
            f"changed since the last recorded command: {conflict_names}; "
            "nothing was undone."
        )

    try:
        apply_undo(storage_dir, entry)
    except OSError as e:
        raise UndoInterruptedError(
            f"could not finish undoing ({e}); some files may already be "
            "restored. Run 'tk --undo' again."
        ) from e

    result = CommandResult(
        messages=[f"undid: {message}" for message in entry.messages]
        or ["undid the last change."]
    )

    # only lists still on disk, since undoing can delete one.
    lists: list[TaskliList] = []
    for name in list_all_lists(storage_dir):
        if f"{name}.json" not in entry.files:
            continue
        try:
            lists.append(load_list(storage_dir, name))
        except TaskliError:
            continue
    result.tree_view = lists or None

    return result


def _migrate_files(storage_dir: Path) -> list[tuple[str, str]]:
    """Migrate every file in place, returning each one's name and outcome."""

    def next_id() -> int:
        # looked up for each file, so a run that stopped partway can be
        # repeated without giving two items the same id.
        return load_next_id(storage_dir)

    outcomes: list[tuple[str, str]] = []
    config_path = config_file_path(storage_dir)
    if config_path.exists():
        outcomes.append(("config", CONFIG.migrate(config_path, next_id)))

    for name in list_all_lists(storage_dir):
        try:
            path = list_file_path(storage_dir, name)
        except TaskliError:
            # e.g. an old file nested too deep to be a valid list name.
            outcomes.append((name, "unreadable"))
            continue

        outcomes.append((name, LIST.migrate(path, next_id)))

    trash_path = trash_file_path(storage_dir)
    if trash_path.exists():
        outcomes.append(("trash", TRASH.migrate(trash_path, next_id)))

    # a run with nothing to migrate changes no file, the counter included.
    if any(outcome == "migrated" for _, outcome in outcomes):
        advance_counter(storage_dir, load_next_id(storage_dir))

    return outcomes


@locked
def migrate() -> CommandResult:
    """Bring the config, list, and trash files up to the current schema.

    Returns
    -------
    CommandResult
        One message per migrated or already-current file, one warning per
        file whose JSON could not be read; ``exit_code`` is 1 when any
        file was unreadable.

    Notes
    -----
    Migrating can't be undone. The undo history is cleared when any file
    was migrated, since it holds copies on the old schema.
    """

    storage_dir = resolve_storage_dir()
    outcomes = _migrate_files(storage_dir)
    if any(outcome == "migrated" for _, outcome in outcomes):
        clear_undo(storage_dir)

    result = CommandResult()
    for name, outcome in outcomes:
        if outcome == "migrated":
            result.messages.append(f"migrated '{name}'.")
        elif outcome == "current":
            result.messages.append(f"'{name}' already current.")
        else:
            result.warnings.append(f"could not read '{name}'; skipped.")

    result.exit_code = 1 if result.warnings else 0

    return result


def list_entries() -> list[tuple[str, Color | None]]:
    """Return every list name paired with its color.

    Returns
    -------
    list[tuple[str, Color | None]]
        (name, color) for every list on disk, color None if the file
        fails to load.
    """

    ws = Workspace.for_reading(resolve_storage_dir())

    entries: list[tuple[str, Color | None]] = []
    for name in list_all_lists(ws.storage_dir):
        try:
            entries.append((name, ws.list(name).color))
        except TaskliError:
            entries.append((name, None))

    return entries


def has_any_lists() -> bool:
    """Return whether any list exists on disk.

    Returns
    -------
    bool
        True if at least one list file is present.
    """

    return bool(list_all_lists(resolve_storage_dir()))


def check_reminders() -> tuple[int, int]:
    """Count overdue and due-today items across every list on disk.

    An item that starts after today isn't counted, nor is its subtree.

    Returns
    -------
    tuple[int, int]
        (overdue, due_today) item counts, including nested subtasks.
        A list that fails to load is skipped rather than raising.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    overdue_filter = Filter(due_to_criteria("overdue"))
    today_filter = Filter(
        due_to_criteria("today") + (Criterion("done", Operator.EQ, False),)
    )

    lists, _ = ws.all_lists()
    overdue = due_today = 0
    for task_list in lists:
        for item in walk_items(task_list.started_items(clock.today())):
            if overdue_filter.matches(item):
                overdue += 1
            elif today_filter.matches(item):
                due_today += 1

    return overdue, due_today


def agenda(
    window: str | None,
) -> tuple[list[tuple[str, TaskliItem]], list[tuple[str, TaskliItem]]]:
    """Return the items due and starting within a window, across every list.

    Parameters
    ----------
    window : str | None
        An explicit window token (``today``/``week``/``overdue``/``N``),
        or None to fall back to ``config.agenda_window``.

    Returns
    -------
    tuple[list[tuple[str, TaskliItem]], list[tuple[str, TaskliItem]]]
        (due, planned), each a list of (list name, item) rows including
        nested subtasks. ``due`` holds the started items due within the
        window, sorted by due date. ``planned`` holds the other items
        starting from today through the window's last day, sorted by
        start date, and is empty for ``overdue``. A list that fails to
        load is skipped rather than raising.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    token = window or ws.config.agenda_window
    due_filter = Filter(
        agenda_criteria(
            token, include_overdue=ws.config.agenda_include_overdue
        )
    )

    lists, _ = ws.all_lists()
    due = [
        (task_list.name, item)
        for task_list in lists
        for item in walk_items(task_list.started_items(clock.today()))
        if due_filter.matches(item)
    ]
    sort_key = registry.ATTRIBUTES["due_date"].sort_key
    assert sort_key is not None
    due.sort(key=lambda pair: sort_key(pair[1]))

    last_day = agenda_end(token)
    if last_day is None:
        return due, []

    planned_filter = Filter(planned_criteria())
    # keyed by id, since each `started_items` call returns fresh copies.
    due_keys = {(name, item.id) for name, item in due}
    planned = [
        (task_list.name, item)
        for task_list in lists
        for item in walk_items(task_list.started_items(last_day))
        if planned_filter.matches(item)
        and (task_list.name, item.id) not in due_keys
    ]
    planned.sort(key=lambda pair: pair[1].start_date or datetime.max)

    return due, planned


def item_details(
    list_name: str | None, item_id: str
) -> tuple[TaskliList, TaskliItem]:
    """Return an item and the list holding it for the detail view.

    Parameters
    ----------
    list_name : str | None
        The only list to look the id up in, or ``None`` to find it in
        any list.
    item_id : str
        The id of the item to show.

    Returns
    -------
    tuple[TaskliList, TaskliItem]
        The loaded list and the resolved item.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    lists, load_errors = ws.search(list_name)
    item, task_list = ws.find_one(lists, load_errors, item_id, list_name)

    return task_list, item


def _load_pruned(ws: Workspace, name: str) -> TaskliList:
    """Load a list, pruning and saving it when ``auto_prune`` applies."""

    task_list = ws.list(name)
    if not ws.config.auto_prune or not task_list.done_subtrees():
        return task_list

    # the name `Workspace.list` gave it, since that is the file `save_list`
    # writes: `name` can be spelled differently from the file on disk. saving
    # also advances the id counter when it is behind the list's or trash's ids.
    file_names = (
        f"{task_list.name}.json",
        NEXT_ID_FILE_NAME,
        TRASH_FILE_NAME,
    )

    with storage_lock(ws.storage_dir):
        before = read_file_states(ws.storage_dir, file_names)

        try:
            # reload, since another command may have changed the list before
            # this one got the lock, and saving the first copy would undo
            # that.
            fresh = Workspace(ws.storage_dir, load_config(ws.storage_dir))
            task_list = fresh.list(name)
            if _prune_list(fresh, task_list):
                fresh.save(task_list)
        finally:
            # a view isn't undoable by itself, so its prune is undone
            # together with the last command. a prune that failed partway
            # counts too: left out, it would block undoing that command.
            extend_undo(ws.storage_dir, before, file_names)

    return task_list


def _grouped_lists(
    ws: Workspace,
    list_name: str,
    all_names: list[str],
    item_filter: Filter,
    planned: bool,
) -> tuple[list[TaskliList], int]:
    """Build filtered views of a list and its descendants in ``all_names``.

    Also returns how many matching planned subtrees the views hide.
    """

    lists: list[TaskliList] = []
    hidden = 0
    for name in [list_name, *descendant_list_names(list_name, all_names)]:
        task_list = _load_pruned(ws, name)
        lists.append(
            TaskliList(
                name=name,
                color=task_list.color,
                items=task_list.filtered_items(item_filter, planned=planned),
                view_only=True,
            )
        )
        if not planned:
            hidden += task_list.planned_count(item_filter)

    return lists, hidden


def _drop_unmatched_lists(lists: list[TaskliList]) -> list[TaskliList]:
    """Drop empty lists, keeping in-group ancestors of any non-empty one.

    Ancestor retention only sees names present in ``lists``, so callers
    must pass a full group (as ``_grouped_lists`` builds it).
    """

    present = {tl.name for tl in lists}
    keep: set[str] = set()
    for tl in lists:
        if tl.items:
            keep.add(tl.name)
            # keep the empty ancestors too, so render_list_tree can still
            # parent this list under its chain.
            keep.update(a for a in ancestor_chain(tl.name) if a in present)

    return [tl for tl in lists if tl.name in keep]


def list_view(
    list_name: str,
    item_filter: Filter,
    include_descendants: bool,
    planned: bool = False,
) -> tuple[list[TaskliList], int]:
    """Return the filtered tree view for a single list.

    Parameters
    ----------
    list_name : str
        The list to view.
    item_filter : Filter
        The criteria to filter items by; empty matches everything.
    include_descendants : bool
        Whether to include descendant lists in the view.
    planned : bool, optional
        Whether to show only the items starting after today, with their
        subtrees and ancestors, instead of hiding them. By default
        False.

    Returns
    -------
    tuple[list[TaskliList], int]
        The list, then any descendants, each filtered. When descendants
        are included and a filter is active or ``planned`` is set, lists
        left empty are dropped (ancestors of a kept list are retained
        for tree connectivity); an all-empty result is ``[]``. The
        number is how many planned subtrees with a match were hidden, 0
        when ``planned`` is set.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    all_names = list_all_lists(ws.storage_dir) if include_descendants else []

    lists, hidden = _grouped_lists(
        ws, list_name, all_names, item_filter, planned
    )
    if include_descendants and (item_filter.active or planned):
        lists = _drop_unmatched_lists(lists)

    return lists, hidden


def all_views(
    item_filter: Filter, planned: bool = False
) -> tuple[list[list[TaskliList]], int]:
    """Return one filtered tree view per root list on disk.

    Parameters
    ----------
    item_filter : Filter
        The criteria to filter items by; empty matches everything.
    planned : bool, optional
        Whether to show only the items starting after today, with their
        subtrees and ancestors, instead of hiding them. By default
        False.

    Returns
    -------
    tuple[list[list[TaskliList]], int]
        One group per root list. With a filter active or ``planned``
        set, groups left with no surviving lists are omitted, so the
        result may be shorter than the number of roots (or empty); empty
        too when no lists exist. The number is how many planned subtrees
        with a match were hidden across every list, 0 when ``planned``
        is set.
    """

    ws = Workspace.for_reading(resolve_storage_dir())
    all_names = list_all_lists(ws.storage_dir)

    roots = [name for name in all_names if "." not in name]

    groups: list[list[TaskliList]] = []
    hidden = 0
    for root in roots:
        group, group_hidden = _grouped_lists(
            ws, root, all_names, item_filter, planned
        )
        hidden += group_hidden
        if item_filter.active or planned:
            group = _drop_unmatched_lists(group)
        if group:
            groups.append(group)

    return groups, hidden
