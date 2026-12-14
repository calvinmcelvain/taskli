"""Per-command orchestration between the CLI and storage/models."""

from collections.abc import Callable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from itertools import count
from pathlib import Path
from typing import NamedTuple, cast

from . import clock
from .env import NEXT_ID_FILE_NAME, TRASH_FILE_NAME, resolve_storage_dir
from .exceptions import (
    AmbiguousItemError,
    InvalidModifierValueError,
    ItemNotFoundError,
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
from .models.query import (
    Criterion,
    Filter,
    Sort,
    agenda_criteria,
    agenda_end,
    due_to_criteria,
    planned_criteria,
)
from .models.tasks import TaskliItem, TaskliList, walk_items
from .models.trash import Trash, TrashEntry
from .models.undo import FileState
from .storage.config import config_file_path, load_config, save_config
from .storage.documents import CONFIG, LIST, TRASH
from .storage.ids import advance_counter, load_next_id, root_ids
from .storage.last_view import load_last_view, save_last_view
from .storage.lists import (
    create_list,
    delete_list,
    is_same_list,
    list_all_lists,
    list_file_path,
    load_list,
    load_or_create_list,
    rename_list,
    resort_all_lists,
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
    path: str
    text: str
    # the display name, not the storage name.
    list_name: str


class _Found(NamedTuple):
    # the id as the user gave it, which stays put when item.id changes.
    given_id: str
    item: TaskliItem
    task_list: TaskliList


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


def _locked[**P, R](func: Callable[P, R]) -> Callable[P, R]:
    """Run the whole of ``func`` while holding the storage lock.

    The lock is not re-entrant, so a locked function must not call
    another one. A command that ``undo`` should revert uses ``_undoable``
    instead.
    """

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        with storage_lock(resolve_storage_dir()):
            return func(*args, **kwargs)

    return wrapper


def _undoable[**P](
    func: Callable[P, CommandResult],
) -> Callable[P, CommandResult]:
    """Run ``func`` like ``_locked``, and record its changes for ``undo``."""

    @wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> CommandResult:
        storage_dir = resolve_storage_dir()
        with storage_lock(storage_dir):
            # create a missing config now, so it isn't recorded as a file
            # the command created.
            _undo_depth(storage_dir)
            before = read_file_states(storage_dir)

            try:
                result = func(*args, **kwargs)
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


def _mutate(
    list_name: str, mutate_fn: Callable[[TaskliList], str]
) -> CommandResult:
    """Load a list, apply ``mutate_fn``, save, and echo the list back."""

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)
    message = mutate_fn(task_list)

    save_list(storage_dir, task_list)

    return CommandResult(messages=[message], item_view=task_list)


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


def _new_ids(storage_dir: Path) -> Iterator[str]:
    """Yield unused global ids, looking them up once the first is needed."""

    yield from map(str, count(load_next_id(storage_dir)))


def _all_lists(
    storage_dir: Path,
) -> tuple[list[TaskliList], list[tuple[str, OSError | TaskliError]]]:
    """Return every loadable list, then each other one's name and error."""

    lists: list[TaskliList] = []
    load_errors: list[tuple[str, OSError | TaskliError]] = []
    for name in list_all_lists(storage_dir):
        try:
            lists.append(load_list(storage_dir, name))
        except (OSError, TaskliError) as e:
            load_errors.append((name, e))

    return lists, load_errors


def _search_lists(
    storage_dir: Path, list_name: str | None
) -> tuple[list[TaskliList], list[tuple[str, OSError | TaskliError]]]:
    """Load the list to look ids up in, or every list when none is named."""

    if list_name is None:
        return _all_lists(storage_dir)

    return [load_list(storage_dir, list_name)], []


def _find_item(
    lists: list[TaskliList], item_id: str, list_name: str | None
) -> tuple[TaskliItem, TaskliList]:
    """Find the one item with an id, raising when none or several have it."""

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
        names = ", ".join(f"'{task_list.name}'" for _, task_list in matches)
        raise AmbiguousItemError(
            f"id {item_id} is in more than one list ({names}); "
            "give LIST to pick one."
        )

    return matches[0]


def _resolve_items(
    lists: list[TaskliList],
    item_ids: list[str],
    list_name: str | None,
    *,
    drop_covered: bool = False,
) -> tuple[list[_Found], list[TaskliError]]:
    """Resolve ids to items, deduped by identity, and collect the failures.

    With ``drop_covered``, also drop any resolved item that lives inside
    another resolved item's subtree -- for the whole-subtree ops
    (remove / move / copy) the ancestor already carries it. The mark ops
    leave it off, since marking does not cascade.
    """

    resolved: list[_Found] = []
    failures: list[TaskliError] = []
    seen: set[int] = set()
    for item_id in item_ids:
        try:
            item, task_list = _find_item(lists, item_id, list_name)
        except (AmbiguousItemError, ItemNotFoundError) as e:
            failures.append(e)
            continue
        if id(item) in seen:
            continue
        seen.add(id(item))
        resolved.append(_Found(item_id, item, task_list))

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


def _settle_failures(
    failures: list[TaskliError],
    load_errors: list[tuple[str, OSError | TaskliError]],
    *,
    required: bool = False,
) -> list[str]:
    """Turn failed lookups into warnings, or into an error if ``required``.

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


def _resolve_one(
    lists: list[TaskliList],
    load_errors: list[tuple[str, OSError | TaskliError]],
    item_id: str,
    list_name: str | None,
) -> tuple[TaskliItem, TaskliList]:
    """Resolve a single id to its item and list, raising on a failure."""

    resolved, failures = _resolve_items(lists, [item_id], list_name)
    _settle_failures(failures, load_errors, required=True)
    [(_, item, task_list)] = resolved

    return item, task_list


def _touched_lists(resolved: list[_Found]) -> list[TaskliList]:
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


@_undoable
def add(
    list_name: str | None,
    texts: list[str],
    modifiers: dict[str, object],
    config: Config,
    parent_path: str | None = None,
) -> CommandResult:
    """Add one or more items to a list, creating the list if missing.

    Parameters
    ----------
    list_name : str | None
        The target list, or ``None`` for the list holding
        ``parent_path``. Only valid as ``None`` with a ``parent_path``.
    texts : list[str]
        One entry per item to add.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name, applied to every item
        added in this call. A missing ``priority`` falls back to the
        config default.
    config : Config
        The active config, for the display name and default sort.
    parent_path : str | None, optional
        The id of an existing item to nest the new items under, or
        ``None`` to add them at the top level, each with a new global
        id.

    Returns
    -------
    CommandResult
        One message and one ``"added"`` change (at the item's
        post-sort id) per added item, plus the list as the item view.
    """

    storage_dir = resolve_storage_dir()

    # resolve before load_or_create_list so a bad value doesn't leave an
    # empty list file behind.
    raw = dict(modifiers)
    raw.setdefault("priority", config.default_priority.label)
    typed = _resolve_modifiers(raw)

    if list_name is not None:
        task_list = load_or_create_list(storage_dir, list_name, config=config)
    else:
        assert parent_path is not None
        lists, load_errors = _all_lists(storage_dir)
        _, task_list = _resolve_one(lists, load_errors, parent_path, None)
    display_name = task_list.display_name(config.sublist_delimiter)

    if parent_path is None:
        new_ids = _new_ids(storage_dir)
        added = [
            task_list.add_item(text, _per_item(typed), item_id=next(new_ids))
            for text in texts
        ]
    else:
        added = [
            task_list.add_item(text, _per_item(typed), parent_path=parent_path)
            for text in texts
        ]

    # resort before reading ids back: reindex can renumber new subtasks.
    task_list.resort(Sort.from_default_sort(config.default_sort))

    result = CommandResult(item_view=task_list)
    for item in added:
        result.messages.append(f"added #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("added", item.id, item.text, display_name)
        )

    save_list(storage_dir, task_list)

    return result


@_undoable
def set_list_color(name: str, color: str, config: Config) -> CommandResult:
    """Recolor an existing list.

    Parameters
    ----------
    name : str
        The list to recolor.
    color : str
        Color name (lower-cased).
    config : Config
        The active config, for the display name.

    Returns
    -------
    CommandResult
        The status message plus the list as the item view.
    """

    def mutate_fn(task_list: TaskliList) -> str:
        task_list.set_color(Color[color.upper()])
        display_name = task_list.display_name(config.sublist_delimiter)

        return f"updated color of '{display_name}' to '{color}'."

    return _mutate(name, mutate_fn)


@_undoable
def edit(
    list_name: str | None,
    item_ids: list[str],
    modifiers: dict[str, object],
    config: Config,
    parent_path: str | None = None,
) -> CommandResult:
    """Apply the same modifiers to one or more items.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list. This goes for ``parent_path`` too.
    item_ids : list[str]
        Ids to edit. Failed lookups are tolerated when several are
        given; a single one is an error and saves nothing.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name. The reserved
        ``add_tag`` key appends to each item's existing tags instead of
        replacing them.
    config : Config
        The active config, for the display names and default sort.
    parent_path : str | None, optional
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

    storage_dir = resolve_storage_dir()
    lists, load_errors = _search_lists(storage_dir, list_name)

    mods = dict(modifiers)
    add_tag = cast(list[str] | None, mods.pop("add_tag", None))

    # resolve the values before the ids so a bad value fails first, with
    # nothing changed.
    typed = _resolve_modifiers(mods)
    resolved, failures = _resolve_items(lists, item_ids, list_name)
    warnings = _settle_failures(
        failures, load_errors, required=len(item_ids) == 1
    )

    for _, item, task_list in resolved:
        task_list.edit_item(item.id, _per_item(typed))
        if add_tag:
            task_list.add_tags(item.id, add_tag)

    touched = _touched_lists(resolved)
    if parent_path is not None:
        # the cli only allows --under with a single id.
        [(given_id, item, source)] = resolved
        target = source
        if not parent_path:
            root_id = None if item.is_root else next(_new_ids(storage_dir))
            source.reparent_item_ref(item, None, root_id)
        else:
            parent, target = _resolve_one(
                lists, load_errors, parent_path, list_name
            )
            if target is source:
                source.reparent_item_ref(item, parent)
            else:
                source.remove_item_ref(item)
                target.attach_item_ref(item, parent)

        # every branch keeps the same object, so item.id tracks the
        # renumbering; the resort places the item in default_sort order
        # within its new sibling group, matching add/move/copy. a plain
        # -e deliberately does not resort.
        target.resort(Sort.from_default_sort(config.default_sort))

        if target is not source:
            source_name = source.display_name(config.sublist_delimiter)
            target_name = target.display_name(config.sublist_delimiter)
            warnings.append(
                f"moved #{given_id} from '{source_name}' to "
                f"'{target_name}' as #{item.id}."
            )
            resolved = [_Found(given_id, item, target)]

            # the target is saved first, so an interruption leaves a
            # duplicate rather than losing the item.
            touched = [target, source]

    # built after any resort, so each shows the item's current id.
    result = CommandResult(warnings=warnings, exit_code=1 if failures else 0)
    for _, item, task_list in resolved:
        display_name = task_list.display_name(config.sublist_delimiter)
        result.messages.append(f"updated #{item.id} in '{display_name}'.")
        result.changes.append(
            Change("updated", item.id, item.text, display_name)
        )

    for task_list in touched:
        save_list(storage_dir, task_list)
    _set_view(result, touched, lists, list_name)

    return result


def mark_done(
    list_name: str | None, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items done, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    item_ids : list[str]
        Ids to mark done.
    config : Config
        The active config, for the display name.

    Returns
    -------
    CommandResult
        One message per marked id, one warning per missing id.
    """

    return batch_actions(list_name, config, done=item_ids)


def mark_undone(
    list_name: str | None, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items not done, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    item_ids : list[str]
        Ids to mark not done.
    config : Config
        The active config, for the display name.

    Returns
    -------
    CommandResult
        One message per marked id, one warning per missing id.
    """

    return batch_actions(list_name, config, undone=item_ids)


def mark_in_progress(
    list_name: str | None, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items in progress, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    item_ids : list[str]
        Ids to mark in progress.
    config : Config
        The active config, for the display name.

    Returns
    -------
    CommandResult
        One message per marked id, one warning per missing id.
    """

    return batch_actions(list_name, config, in_progress=item_ids)


def _purge_and_save_trash(
    storage_dir: Path, trash: Trash, config: Config
) -> None:
    """Drop expired entries from the trash, then save it."""

    trash.purge(config.trash_retention_days, clock.now())
    save_trash(storage_dir, trash)

    return None


def _send_to_trash(
    storage_dir: Path, entries: list[TrashEntry], config: Config
) -> None:
    """Add entries to the trash file, leaving it unread when none are given."""

    if not entries:
        return None

    trash = load_trash(storage_dir)
    trash.add(entries)
    _purge_and_save_trash(storage_dir, trash, config)

    return None


@_undoable
def batch_actions(
    list_name: str | None,
    config: Config,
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
    config : Config
        The active config, for the display names and trash retention.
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
        (TaskliList.mark_done_ref, "done", done or []),
        (TaskliList.mark_in_progress_ref, "in progress", in_progress or []),
        (TaskliList.mark_undone_ref, "not done", undone or []),
    ]

    storage_dir = resolve_storage_dir()
    lists, load_errors = _search_lists(storage_dir, list_name)

    marked = []
    failures: list[TaskliError] = []
    for mark, label, ids in marks:
        resolved, failed = _resolve_items(lists, ids, list_name)
        marked.append((mark, label, resolved))
        failures.extend(failed)
    removed, failed = _resolve_items(
        lists, remove or [], list_name, drop_covered=True
    )
    failures.extend(failed)

    result = CommandResult(
        warnings=_settle_failures(failures, load_errors),
        exit_code=1 if failures else 0,
    )
    touched = _touched_lists(
        [found for _, _, resolved in marked for found in resolved] + removed
    )

    for mark, label, resolved in marked:
        for item_id, item, task_list in resolved:
            mark(task_list, item)
            display_name = task_list.display_name(config.sublist_delimiter)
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
    _send_to_trash(storage_dir, entries, config)

    for item_id, item, task_list in removed:
        task_list.remove_item_ref(item)
        display_name = task_list.display_name(config.sublist_delimiter)
        result.messages.append(f"removed #{item_id} from '{display_name}'.")
        result.changes.append(
            Change("removed", item_id, item.text, display_name)
        )

    for task_list in touched:
        save_list(storage_dir, task_list)
    _set_view(result, touched, lists, list_name)

    return result


def remove_items(
    list_name: str | None, item_ids: list[str], config: Config
) -> CommandResult:
    """Move one or more items to the trash, tolerating missing ids.

    Parameters
    ----------
    list_name : str | None
        The only list to look ids up in, or ``None`` to find each id in
        any list.
    item_ids : list[str]
        Ids to remove.
    config : Config
        The active config, for the display name and trash retention.

    Returns
    -------
    CommandResult
        One message per removed id, one warning per missing id.
    """

    return batch_actions(list_name, config, remove=item_ids)


def trash_entries() -> list[TrashEntry]:
    """Return every entry in the trash.

    Returns
    -------
    list[TrashEntry]
        The entries, newest first; an entry's trash number is its
        1-based position.
    """

    return load_trash(resolve_storage_dir()).entries


@_undoable
def restore(numbers: list[str], config: Config) -> CommandResult:
    """Put items from the trash back in the lists they came from.

    Parameters
    ----------
    numbers : list[str]
        Trash numbers to restore, tolerating unknown ones.
    config : Config
        The active config, for display names, the default sort, the color
        of a recreated list, and trash retention.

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

    storage_dir = resolve_storage_dir()
    trash = load_trash(storage_dir)
    taken, unknown = trash.take(numbers)

    result = CommandResult(
        warnings=[f"no item numbered {n} in the trash." for n in unknown],
        exit_code=1 if unknown else 0,
    )
    if not taken:
        return result

    # entries can spell one list's name differently, e.g. in another case.
    # those must share one object, or saving both would lose changes.
    lists: dict[str, TaskliList] = {}
    affected: list[TaskliList] = []
    for name in dict.fromkeys(entry.list_name for entry in taken):
        loaded = [
            task_list
            for task_list in affected
            if is_same_list(storage_dir, name, task_list.name)
        ]
        if not loaded:
            loaded = [load_or_create_list(storage_dir, name, config=config)]
            affected.extend(loaded)
        lists[name] = loaded[0]

    used_ids = root_ids(storage_dir)
    new_ids = _new_ids(storage_dir)

    # trash order puts a parent before a child removed earlier, so the
    # child finds it when both are restored together.
    for entry in taken:
        item = entry.item
        task_list = lists[entry.list_name]
        parent = entry.find_parent(task_list)
        if parent is not None:
            task_list.attach_item_ref(item, parent)
            continue

        keeps_id = item.is_root and int(item.id) not in used_ids
        task_list.attach_item_ref(
            item, None, None if keeps_id else next(new_ids)
        )
        used_ids.add(int(item.id))

    # resort before reading ids back: reindex can renumber subtasks.
    sort = Sort.from_default_sort(config.default_sort)
    for task_list in affected:
        task_list.resort(sort)

    for entry in taken:
        item = entry.item
        display_name = lists[entry.list_name].display_name(
            config.sublist_delimiter
        )
        result.messages.append(f"restored #{item.id} to '{display_name}'.")
        result.changes.append(
            Change("restored", item.id, item.text, display_name)
        )

    # save the lists first, so an interrupted restore leaves a duplicate
    # rather than losing the item.
    for task_list in affected:
        save_list(storage_dir, task_list)
    _purge_and_save_trash(storage_dir, trash, config)

    result.tree_view = affected

    return result


def _resolve_transfer(
    storage_dir: Path,
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
    config: Config,
) -> tuple[list[_Found], TaskliList, CommandResult]:
    """Find the items and target of a move or copy, and start its result."""

    # without this, every item in every list would be moved or copied.
    assert list_name is not None or item_ids
    lists, load_errors = _search_lists(storage_dir, list_name)

    # top-level ids only; each child subtree travels with its root. an id
    # used twice fails once.
    ids = item_ids or list(
        dict.fromkeys(item.id for source in lists for item in source.items)
    )
    resolved, failures = _resolve_items(
        lists, ids, list_name, drop_covered=True
    )
    result = CommandResult(
        warnings=_settle_failures(failures, load_errors),
        exit_code=1 if failures else 0,
    )

    # last, since it can create the target. a target that was also searched
    # must stay one object, or saving both would lose changes. its name can
    # differ when one list is a symlink to the other.
    target = load_or_create_list(storage_dir, target_name, config=config)
    for task_list in lists:
        if is_same_list(storage_dir, task_list.name, target.name):
            target = task_list
    result.item_view = target

    return resolved, target, result


@_undoable
def move(
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
    config: Config,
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
    config : Config
        The active config, for display names and default sort.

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

    storage_dir = resolve_storage_dir()
    resolved, target, result = _resolve_transfer(
        storage_dir, list_name, target_name, item_ids, config
    )
    target_display_name = target.display_name(config.sublist_delimiter)

    new_ids = _new_ids(storage_dir)
    for item_id, item, source in resolved:
        # an interrupted move or a file copied by hand can leave the same
        # id in both lists.
        keeps_id = item.is_root and not any(
            other.id == item.id and other is not item for other in target.items
        )
        source.move_item_ref(item, target, None if keeps_id else next(new_ids))
        display_name = source.display_name(config.sublist_delimiter)
        result.messages.append(
            f"moved #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("moved", item.id, item.text, target_display_name)
        )

    target.resort(Sort.from_default_sort(config.default_sort))

    # save the target first, so an interrupted move leaves a duplicate
    # rather than losing the item.
    save_list(storage_dir, target)
    for source in _touched_lists(resolved):
        if source is not target:
            save_list(storage_dir, source)

    return result


@_undoable
def copy(
    list_name: str | None,
    target_name: str,
    item_ids: list[str],
    config: Config,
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
    config : Config
        The active config, for display names and default sort.

    Returns
    -------
    CommandResult
        One message per copied id, one ``"copied"`` change per copied
        item (at its new id in the target), one warning per failed id,
        plus the target list as the item view; the exit code is 1 when
        any id failed.
    """

    storage_dir = resolve_storage_dir()
    resolved, target, result = _resolve_transfer(
        storage_dir, list_name, target_name, item_ids, config
    )
    target_display_name = target.display_name(config.sublist_delimiter)

    new_ids = _new_ids(storage_dir)
    for item_id, item, source in resolved:
        new_id = next(new_ids)
        source.copy_item_ref(item, target, new_id)
        display_name = source.display_name(config.sublist_delimiter)
        result.messages.append(
            f"copied #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )
        result.changes.append(
            Change("copied", new_id, item.text, target_display_name)
        )

    target.resort(Sort.from_default_sort(config.default_sort))
    save_list(storage_dir, target)

    return result


def _prune_list(
    storage_dir: Path, task_list: TaskliList, config: Config
) -> list[TaskliItem]:
    """Prune a list without saving it, trashing the items if configured."""

    if config.prune_to_trash:
        removed_at = clock.now()
        entries = [
            TrashEntry.from_item(task_list, item, removed_at)
            for item in task_list.done_subtrees()
        ]
        _send_to_trash(storage_dir, entries, config)

    return task_list.prune()


@_undoable
def prune(
    list_name: str,
    prune_all: bool,
    target_given: bool,
    config: Config,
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
    config : Config
        The active config, for display names, ``silent_prune``, and
        whether pruned items go to the trash.

    Returns
    -------
    CommandResult
        One message per pruned list and one ``"pruned"`` change per
        removed item (at its pre-prune id), plus every pruned list as
        the tree view unless ``config.silent_prune`` is set.
    """

    storage_dir = resolve_storage_dir()

    names = [list_name]
    if prune_all:
        all_names = list_all_lists(storage_dir)
        if target_given:
            all_names = descendant_list_names(list_name, all_names)
        names.extend(all_names)

    # several names can reach one file, e.g. through a symlink. loading it
    # twice would prune it twice, and trash its items twice.
    lists: list[TaskliList] = []
    for name in names:
        if not any(
            is_same_list(storage_dir, name, loaded.name) for loaded in lists
        ):
            lists.append(load_list(storage_dir, name))

    result = CommandResult()
    if not config.silent_prune:
        result.tree_view = lists

    for task_list in lists:
        removed = _prune_list(storage_dir, task_list, config)
        save_list(storage_dir, task_list)

        display_name = task_list.display_name(config.sublist_delimiter)
        message = f"pruned {len(removed)} item(s) from '{display_name}'."
        result.messages.append(message)
        if removed:
            result.undo_messages.append(message)
        result.changes.extend(
            Change("pruned", item.id, item.text, display_name)
            for item in removed
        )

    return result


@_undoable
def new_list(name: str, color: str | None, config: Config) -> CommandResult:
    """Create and persist a new, empty list.

    Parameters
    ----------
    name : str
        The new list's name.
    color : str | None
        Color name (lower-cased), or None to inherit the nearest ancestor
        list's color, falling back to the config default.
    config : Config
        The active config, for the default color and display name.

    Returns
    -------
    CommandResult
        The status message plus the new list as the item view.
    """

    storage_dir = resolve_storage_dir()
    explicit = Color[color.upper()] if color else None

    task_list = create_list(storage_dir, name, color=explicit, config=config)
    display_name = task_list.display_name(config.sublist_delimiter)

    return CommandResult(
        messages=[f"created list '{display_name}'."], item_view=task_list
    )


@_undoable
def rename(old_name: str, new_name: str, config: Config) -> CommandResult:
    """Rename a list and its descendants, updating references to them.

    Parameters
    ----------
    old_name : str
        The list's current name.
    new_name : str
        The list's new name.
    config : Config
        The active config; its ``default_list`` is updated and saved if it
        pointed at a renamed list.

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

    storage_dir = resolve_storage_dir()
    old_display = TaskliList(name=old_name).display_name(
        config.sublist_delimiter
    )
    new_display = TaskliList(name=new_name).display_name(
        config.sublist_delimiter
    )

    if old_name == new_name:
        return CommandResult(
            messages=[f"'{old_display}' is already named '{old_display}'."]
        )

    # load the trash first, so a corrupted file fails before anything is
    # renamed.
    trash = load_trash(storage_dir)
    renamed = rename_list(storage_dir, old_name, new_name)

    if len(renamed) > 1:
        message = (
            f"renamed '{old_display}' to '{new_display}' and "
            f"{len(renamed) - 1} sublist(s)."
        )
    else:
        message = f"renamed '{old_display}' to '{new_display}'."

    canonical_default = config.default_list.replace(
        config.sublist_delimiter, "."
    )
    for old, new in renamed:
        if canonical_default == old:
            config.default_list = new.replace(".", config.sublist_delimiter)
            save_config(storage_dir, config)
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
        _purge_and_save_trash(storage_dir, trash, config)

    return CommandResult(messages=[message])


def delete_prompt(name: str, config: Config) -> str:
    """Build the confirmation prompt for deleting a list.

    Parameters
    ----------
    name : str
        The list to be deleted.
    config : Config
        The active config, for display names.

    Returns
    -------
    str
        The prompt text, naming any descendant lists that would also go.
    """

    storage_dir = resolve_storage_dir()
    descendants = descendant_list_names(name, list_all_lists(storage_dir))
    display_name = TaskliList(name=name).display_name(config.sublist_delimiter)

    if not descendants:
        return f"delete list '{display_name}' and all its items?"

    display_descendants = [
        TaskliList(name=d).display_name(config.sublist_delimiter)
        for d in descendants
    ]

    return (
        f"delete list '{display_name}' and its {len(descendants)} "
        f"sublist(s) ({', '.join(display_descendants)}) and all "
        "their items?"
    )


@_undoable
def delete_confirmed(name: str, config: Config) -> CommandResult:
    """Delete a list and its descendants after confirmation.

    Parameters
    ----------
    name : str
        The list to delete.
    config : Config
        The active config, for the display name.

    Returns
    -------
    CommandResult
        A single status message; no list view (the list is gone).
    """

    storage_dir = resolve_storage_dir()
    display_name = TaskliList(name=name).display_name(config.sublist_delimiter)

    deleted_descendants = delete_list(storage_dir, name)

    if deleted_descendants:
        message = (
            f"deleted list '{display_name}' and "
            f"{len(deleted_descendants)} sublist(s)."
        )
    else:
        message = f"deleted list '{display_name}'."

    return CommandResult(messages=[message])


@_undoable
def set_config(key: str, value: str) -> CommandResult:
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

    storage_dir = resolve_storage_dir()
    config = load_config(storage_dir)

    config.set_value(key, value)
    save_config(storage_dir, config)

    if key == "default_sort":
        resort_all_lists(
            storage_dir, Sort.from_default_sort(config.default_sort)
        )

    return CommandResult(messages=[f"set '{key}' to '{value}'."])


@_locked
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

    # only names still on disk: loading a missing default list creates it.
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


@_locked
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

    storage_dir = resolve_storage_dir()

    entries: list[tuple[str, Color | None]] = []
    for name in list_all_lists(storage_dir):
        try:
            entries.append((name, load_list(storage_dir, name).color))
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

    storage_dir = resolve_storage_dir()
    overdue_filter = Filter(due_to_criteria("overdue"))
    today_filter = Filter(
        due_to_criteria("today") + (Criterion("done", Operator.EQ, False),)
    )

    lists, _ = _all_lists(storage_dir)
    overdue = due_today = 0
    for task_list in lists:
        for item in walk_items(task_list.started_items(clock.today())):
            if overdue_filter.matches(item):
                overdue += 1
            elif today_filter.matches(item):
                due_today += 1

    return overdue, due_today


def agenda(
    window: str | None, config: Config
) -> tuple[list[tuple[str, TaskliItem]], list[tuple[str, TaskliItem]]]:
    """Return the items due and starting within a window, across every list.

    Parameters
    ----------
    window : str | None
        An explicit window token (``today``/``week``/``overdue``/``N``),
        or None to fall back to ``config.agenda_window``.
    config : Config
        The active config, for the default window.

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

    storage_dir = resolve_storage_dir()
    token = window or config.agenda_window
    due_filter = Filter(
        agenda_criteria(token, include_overdue=config.agenda_include_overdue)
    )

    lists, _ = _all_lists(storage_dir)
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

    storage_dir = resolve_storage_dir()
    lists, load_errors = _search_lists(storage_dir, list_name)
    item, task_list = _resolve_one(lists, load_errors, item_id, list_name)

    return task_list, item


def _load_pruned(storage_dir: Path, name: str, config: Config) -> TaskliList:
    """Load a list, pruning and saving it when ``auto_prune`` applies."""

    task_list = load_list(storage_dir, name)
    if not config.auto_prune or not task_list.done_subtrees():
        return task_list

    # the name `load_list` gave it, since that is the file `save_list` writes:
    # `name` can be spelled differently from the file on disk. saving also
    # advances the id counter when it is behind the list's or trash's ids.
    file_names = (
        f"{task_list.name}.json",
        NEXT_ID_FILE_NAME,
        TRASH_FILE_NAME,
    )

    with storage_lock(storage_dir):
        before = read_file_states(storage_dir, file_names)

        try:
            # reload, since another command may have changed the list before
            # this one got the lock, and saving the first copy would undo
            # that.
            task_list = load_list(storage_dir, name)
            if _prune_list(storage_dir, task_list, config):
                save_list(storage_dir, task_list)
        finally:
            # a view isn't undoable by itself, so its prune is undone
            # together with the last command. a prune that failed partway
            # counts too: left out, it would block undoing that command.
            extend_undo(storage_dir, before, file_names)

    return task_list


def _grouped_lists(
    storage_dir: Path,
    list_name: str,
    all_names: list[str],
    item_filter: Filter,
    config: Config,
    planned: bool,
) -> tuple[list[TaskliList], int]:
    """Build filtered views of a list and its descendants in ``all_names``.

    Also returns how many matching planned subtrees the views hide.
    """

    lists: list[TaskliList] = []
    hidden = 0
    for name in [list_name, *descendant_list_names(list_name, all_names)]:
        task_list = _load_pruned(storage_dir, name, config)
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

    storage_dir = resolve_storage_dir()
    config = load_config(storage_dir)
    all_names = list_all_lists(storage_dir) if include_descendants else []

    lists, hidden = _grouped_lists(
        storage_dir, list_name, all_names, item_filter, config, planned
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

    storage_dir = resolve_storage_dir()
    config = load_config(storage_dir)
    all_names = list_all_lists(storage_dir)

    roots = [name for name in all_names if "." not in name]

    groups: list[list[TaskliList]] = []
    hidden = 0
    for root in roots:
        group, group_hidden = _grouped_lists(
            storage_dir, root, all_names, item_filter, config, planned
        )
        hidden += group_hidden
        if item_filter.active or planned:
            group = _drop_unmatched_lists(group)
        if group:
            groups.append(group)

    return groups, hidden
