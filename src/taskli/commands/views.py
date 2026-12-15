"""Views of one list or every list."""

from ..env import NEXT_ID_FILE_NAME, TRASH_FILE_NAME, resolve_storage_dir
from ..hierarchy import ancestor_chain, descendant_list_names
from ..models.lists import TaskliList
from ..models.query import Filter
from ..storage.config import load_config
from ..storage.lists import list_all_lists
from ..storage.lock import storage_lock
from ..storage.undo import extend_undo, read_file_states
from ..workspace import Workspace
from ._shared import prune_list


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
            if prune_list(fresh, task_list):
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
