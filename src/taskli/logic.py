"""Per-command orchestration between the CLI and storage/models."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import wraps
from pathlib import Path
from typing import NamedTuple, cast

from .env import TRASH_FILE_NAME, resolve_storage_dir
from .exceptions import (
    InvalidModifierValueError,
    ItemNotFoundError,
    NothingToUndoError,
    TaskliError,
    UndoConflictError,
    UndoInterruptedError,
)
from .hierarchy import ancestor_chain, descendant_list_names
from .models import registry
from .models.attributes import Color, Operator
from .models.config import Config
from .models.dates import today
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
from .storage import (
    apply_undo,
    clear_undo,
    create_list,
    delete_list,
    extend_undo,
    list_all_lists,
    load_config,
    load_last_view,
    load_list,
    load_or_create_list,
    load_trash,
    load_undo,
    migrate_all,
    read_file_states,
    record_undo,
    rename_list,
    resort_all_lists,
    save_config,
    save_last_view,
    save_list,
    save_trash,
    storage_lock,
)


class Change(NamedTuple):
    action: str
    path: str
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


@_undoable
def add(
    list_name: str,
    texts: list[str],
    modifiers: dict[str, object],
    config: Config,
    parent_path: str | None = None,
) -> CommandResult:
    """Add one or more items to a list, creating the list if missing.

    Parameters
    ----------
    list_name : str
        The target list.
    texts : list[str]
        One entry per item to add.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name, applied to every item
        added in this call. A missing ``priority`` falls back to the
        config default.
    config : Config
        The active config, for the display name and default sort.
    parent_path : str | None, optional
        The dotted path of an existing item to nest the new items under,
        or ``None`` to add them at the top level.

    Returns
    -------
    CommandResult
        One message and one ``"added"`` change (at the item's
        post-sort path) per added item, plus the list as the item view.
    """

    storage_dir = resolve_storage_dir()

    # resolve before load_or_create_list so a bad value doesn't leave an
    # empty list file behind.
    raw = dict(modifiers)
    raw.setdefault("priority", config.default_priority.label)
    typed = _resolve_modifiers(raw)

    task_list = load_or_create_list(storage_dir, list_name, config=config)
    display_name = task_list.display_name(config.sublist_delimiter)

    added = [
        task_list.add_item(text, _per_item(typed), parent_path=parent_path)
        for text in texts
    ]

    # resort before reading ids back: reindex can renumber the new items.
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
    list_name: str,
    item_ids: list[str],
    modifiers: dict[str, object],
    config: Config,
    parent_path: str | None = None,
) -> CommandResult:
    """Apply the same modifiers to one or more items.

    Parameters
    ----------
    list_name : str
        The list holding the items.
    item_ids : list[str]
        Ids to edit. Missing ids are tolerated when several are given; a
        single missing id is an error and saves nothing.
    modifiers : dict[str, object]
        Raw modifier values keyed by field name. The reserved
        ``add_tag`` key appends to each item's existing tags instead of
        replacing them.
    config : Config
        The active config, for the display name and default sort.
    parent_path : str | None, optional
        The dotted path of an existing item to re-nest the item under,
        or ``None`` to leave its position alone. An empty string
        un-nests the item back to the top level. Valid with a single id
        only.

    Returns
    -------
    CommandResult
        One message and one ``"updated"`` change per edited item (at its
        post-edit path), one warning per missing id, plus the list as
        the item view; the exit code is 1 when any id was missing.
    """

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)

    mods = dict(modifiers)
    add_tag = cast(list[str] | None, mods.pop("add_tag", None))

    # resolve the values before the ids so a bad value fails first, with
    # nothing changed.
    typed = _resolve_modifiers(mods)
    resolved, warnings = _resolve_items(task_list, item_ids)
    if warnings and len(item_ids) == 1:
        raise ItemNotFoundError(warnings[0])

    for _, item in resolved:
        task_list.edit_item(item.id, _per_item(typed))
        if add_tag:
            task_list.add_tags(item.id, add_tag)

    if parent_path is not None:
        # the cli only allows --under with a single id.
        [(_, item)] = resolved
        task_list.reparent_item(item.id, parent_path or None)

        # reparenting is an identity splice, so item.id tracks the
        # renumbering; the resort places the item in default_sort order
        # within its new sibling group, matching add/move/copy. a plain
        # -e deliberately does not resort.
        task_list.resort(Sort.from_default_sort(config.default_sort))

    display_name = task_list.display_name(config.sublist_delimiter)

    # built after any resort, so each shows the item's current path.
    result = CommandResult(warnings=warnings, item_view=task_list)
    for _, item in resolved:
        result.messages.append(f"updated #{item.id} in '{display_name}'.")
        result.changes.append(
            Change("updated", item.id, item.text, display_name)
        )

    save_list(storage_dir, task_list)
    result.exit_code = 1 if result.warnings else 0

    return result


def mark_done(
    list_name: str, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items done, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The list holding the items.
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
    list_name: str, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items not done, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The list holding the items.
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
    list_name: str, item_ids: list[str], config: Config
) -> CommandResult:
    """Mark one or more items in progress, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The list holding the items.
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


def _resolve_items(
    task_list: TaskliList,
    item_ids: list[str],
    *,
    drop_covered: bool = False,
) -> tuple[list[tuple[str, TaskliItem]], list[str]]:
    """Resolve ids to items, deduped by identity, with per-id warnings.

    With ``drop_covered``, also drop any resolved item that lives inside
    another resolved item's subtree -- for the whole-subtree ops
    (remove / move / copy) the ancestor already carries it. The mark ops
    leave it off, since marking does not cascade.
    """

    resolved: list[tuple[str, TaskliItem]] = []
    seen: set[int] = set()
    warnings: list[str] = []
    for item_id in item_ids:
        try:
            item = task_list.get_item(item_id)
        except ItemNotFoundError as e:
            warnings.append(str(e))
            continue
        if id(item) in seen:
            continue
        seen.add(id(item))
        resolved.append((item_id, item))

    if drop_covered:
        # the ancestor carries the descendant, same as duplicate ids
        # collapsing to one action.
        covered = {item.id for _, item in resolved}
        resolved = [
            (item_id, item)
            for item_id, item in resolved
            if not any(
                item.id.startswith(f"{ancestor}.") for ancestor in covered
            )
        ]

    return resolved, warnings


def _purge_and_save_trash(
    storage_dir: Path, trash: Trash, config: Config
) -> None:
    """Drop expired entries from the trash, then save it."""

    trash.purge(config.trash_retention_days, datetime.now())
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
    list_name: str,
    config: Config,
    *,
    done: list[str] | None = None,
    undone: list[str] | None = None,
    in_progress: list[str] | None = None,
    remove: list[str] | None = None,
) -> CommandResult:
    """Apply status marks and removals to one list in a single pass.

    Parameters
    ----------
    list_name : str
        The list holding the items.
    config : Config
        The active config, for the display name and trash retention.
    done, undone, in_progress : list[str] | None
        Ids to mark done / not done / in progress, respectively.
    remove : list[str] | None
        Ids to move to the trash, each with its whole subtree.

    Returns
    -------
    CommandResult
        One message and one change per acted-on id (at the id as given,
        before any removal), one warning per missing id; the exit code
        is 1 when any id was missing.

    Notes
    -----
    Marks are applied before removals so a removed subtree's cascade and
    reindex cannot strand a just-marked reference. An id under both a
    mark flag and ``remove`` (only possible via distinct raw strings, as
    ``-d 1.1 -rm 1``) is honoured for both -- the CLI rejects the same
    raw string under two flags before this is called.

    The trash is written before the list, so an interrupted removal
    leaves a duplicate rather than losing the item.
    """

    marks = [
        (TaskliList.mark_done_ref, "done", done or []),
        (TaskliList.mark_in_progress_ref, "in progress", in_progress or []),
        (TaskliList.mark_undone_ref, "not done", undone or []),
    ]

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)
    display_name = task_list.display_name(config.sublist_delimiter)

    result = CommandResult()
    for mark, label, ids in marks:
        resolved, warnings = _resolve_items(task_list, ids)
        result.warnings.extend(warnings)
        for item_id, item in resolved:
            mark(task_list, item)
            result.messages.append(
                f"marked #{item_id} {label} in '{display_name}'."
            )
            result.changes.append(
                Change(label, item_id, item.text, display_name)
            )

    resolved, warnings = _resolve_items(
        task_list, remove or [], drop_covered=True
    )
    result.warnings.extend(warnings)

    # build every entry before the first removal, since each removal
    # renumbers the items left behind.
    removed_at = datetime.now()
    entries = [
        TrashEntry.from_item(task_list, item, removed_at)
        for _, item in resolved
    ]
    _send_to_trash(storage_dir, entries, config)

    for item_id, item in resolved:
        task_list.remove_item_ref(item)
        result.messages.append(f"removed #{item_id} from '{display_name}'.")
        result.changes.append(
            Change("removed", item_id, item.text, display_name)
        )

    save_list(storage_dir, task_list)
    result.item_view = task_list
    result.exit_code = 1 if result.warnings else 0

    return result


def remove_items(
    list_name: str, item_ids: list[str], config: Config
) -> CommandResult:
    """Move one or more items to the trash, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The list holding the items.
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
        its new path), one warning per unknown number, plus every
        affected list as the tree view; the exit code is 1 when any
        number was unknown.

    Notes
    -----
    An item returns under its original parent, or to the top level when
    that parent is gone. A deleted origin list is recreated. Nothing is
    written when no number matches.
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

    lists = {
        name: load_or_create_list(storage_dir, name, config=config)
        for name in dict.fromkeys(entry.list_name for entry in taken)
    }

    # trash order puts a parent before a child removed earlier, so the
    # child finds it when both are restored together.
    for entry in taken:
        task_list = lists[entry.list_name]
        task_list.attach_item_ref(entry.item, entry.find_parent(task_list))

    # resort before reading ids back: reindex can renumber the items.
    sort = Sort.from_default_sort(config.default_sort)
    for task_list in lists.values():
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
    for task_list in lists.values():
        save_list(storage_dir, task_list)
    _purge_and_save_trash(storage_dir, trash, config)

    result.tree_view = list(lists.values())

    return result


@_undoable
def move(
    list_name: str,
    target_name: str,
    item_ids: list[str],
    config: Config,
) -> CommandResult:
    """Move items from one list to another, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The source list.
    target_name : str
        The destination list, created if missing.
    item_ids : list[str]
        Ids to move; empty moves every item in the source.
    config : Config
        The active config, for display names and default sort.

    Returns
    -------
    CommandResult
        One message per moved id, one ``"moved"`` change per moved item
        (at its new path in the target), one warning per missing id,
        plus the target list as the item view.
    """

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)
    target_list = load_or_create_list(storage_dir, target_name, config=config)
    display_name = task_list.display_name(config.sublist_delimiter)
    target_display_name = target_list.display_name(config.sublist_delimiter)

    # top-level ids only; each child subtree travels with its root.
    ids = item_ids or [item.id for item in task_list.items]

    result = CommandResult()
    resolved, result.warnings = _resolve_items(
        task_list, ids, drop_covered=True
    )
    moved: list[TaskliItem] = []
    for item_id, item in resolved:
        moved.append(task_list.move_item_ref(item, target_list))
        result.messages.append(
            f"moved #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )

    # resort before reading ids back: reindex can renumber the new items.
    target_list.resort(Sort.from_default_sort(config.default_sort))
    result.changes = [
        Change("moved", new_item.id, new_item.text, target_display_name)
        for new_item in moved
    ]

    save_list(storage_dir, task_list)
    save_list(storage_dir, target_list)
    result.item_view = target_list
    result.exit_code = 1 if result.warnings else 0

    return result


@_undoable
def copy(
    list_name: str,
    target_name: str,
    item_ids: list[str],
    config: Config,
) -> CommandResult:
    """Copy items from one list to another, tolerating missing ids.

    Parameters
    ----------
    list_name : str
        The source list.
    target_name : str
        The destination list, created if missing.
    item_ids : list[str]
        Ids to copy; empty copies every item in the source.
    config : Config
        The active config, for display names and default sort.

    Returns
    -------
    CommandResult
        One message per copied id, one ``"copied"`` change per copied
        item (at its new path in the target), one warning per missing
        id, plus the target list as the item view.
    """

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)
    target_list = load_or_create_list(storage_dir, target_name, config=config)
    display_name = task_list.display_name(config.sublist_delimiter)
    target_display_name = target_list.display_name(config.sublist_delimiter)

    # top-level ids only; each child subtree travels with its root.
    ids = item_ids or [item.id for item in task_list.items]

    result = CommandResult()
    resolved, result.warnings = _resolve_items(
        task_list, ids, drop_covered=True
    )
    copied: list[TaskliItem] = []
    for item_id, item in resolved:
        copied.append(task_list.copy_item_ref(item, target_list))
        result.messages.append(
            f"copied #{item_id} from '{display_name}' to "
            f"'{target_display_name}'."
        )

    # resort before reading ids back: reindex can renumber the new items.
    target_list.resort(Sort.from_default_sort(config.default_sort))
    result.changes = [
        Change("copied", new_item.id, new_item.text, target_display_name)
        for new_item in copied
    ]

    save_list(storage_dir, target_list)
    result.item_view = target_list
    result.exit_code = 1 if result.warnings else 0

    return result


def _prune_list(
    storage_dir: Path, task_list: TaskliList, config: Config
) -> list[TaskliItem]:
    """Prune a list without saving it, trashing the items if configured."""

    if config.prune_to_trash:
        removed_at = datetime.now()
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
        removed item (at its pre-prune path), plus every pruned list as
        the tree view unless ``config.silent_prune`` is set.
    """

    storage_dir = resolve_storage_dir()

    lists: list[TaskliList] = [load_list(storage_dir, list_name)]
    if prune_all:
        all_lists = list_all_lists(storage_dir)
        if target_given:
            names = descendant_list_names(list_name, all_lists)
        else:
            names = [name for name in all_lists if name != list_name]
        lists.extend(load_list(storage_dir, name) for name in names)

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
    further. Nothing is changed when a file has changed since the command
    was recorded. An undo that fails partway can be run again.
    """

    storage_dir = resolve_storage_dir()
    entry = load_undo(storage_dir)
    if entry is None:
        raise NothingToUndoError("nothing to undo.")

    # the entry's own names rather than a folder scan's, which can differ
    # in case from the file they reach.
    conflicts = entry.conflicts(read_file_states(storage_dir, entry.files))
    if conflicts:
        names = ", ".join(f"'{name}'" for name in conflicts)
        raise UndoConflictError(
            f"changed since the last recorded command: {names}; "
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


@_locked
def migrate() -> CommandResult:
    """Bring every on-disk list and config file up to the current schema.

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
    outcomes = migrate_all(storage_dir)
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


def _all_lists(storage_dir: Path) -> list[tuple[str, TaskliList]]:
    """Return every loadable list on disk, paired with its file's name."""

    lists: list[tuple[str, TaskliList]] = []
    for name in list_all_lists(storage_dir):
        try:
            lists.append((name, load_list(storage_dir, name)))
        except TaskliError:
            continue

    return lists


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

    overdue = due_today = 0
    for _, task_list in _all_lists(storage_dir):
        for item in walk_items(task_list.started_items(today())):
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

    lists = _all_lists(storage_dir)
    due = [
        (name, item)
        for name, task_list in lists
        for item in walk_items(task_list.started_items(today()))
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
        (name, item)
        for name, task_list in lists
        for item in walk_items(task_list.started_items(last_day))
        if planned_filter.matches(item) and (name, item.id) not in due_keys
    ]
    planned.sort(key=lambda pair: pair[1].start_date or datetime.max)

    return due, planned


def item_details(
    list_name: str, item_id: str
) -> tuple[TaskliList, TaskliItem]:
    """Return a list and one of its items for the read-only detail view.

    Parameters
    ----------
    list_name : str
        The list holding the item.
    item_id : str
        The dotted path of the item to show.

    Returns
    -------
    tuple[TaskliList, TaskliItem]
        The loaded list and the resolved item.
    """

    storage_dir = resolve_storage_dir()
    task_list = load_list(storage_dir, list_name)
    item = task_list.get_item(item_id)

    return task_list, item


def _load_pruned(storage_dir: Path, name: str, config: Config) -> TaskliList:
    """Load a list, pruning and saving it when ``auto_prune`` applies."""

    task_list = load_list(storage_dir, name)
    if not config.auto_prune or not task_list.done_subtrees():
        return task_list

    # the list's own name, since that is the file `save_list` writes: on a
    # case-insensitive filesystem `name` can reach it in another case.
    file_names = (f"{task_list.name}.json", TRASH_FILE_NAME)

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
