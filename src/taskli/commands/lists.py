"""Create, rename, delete, and color lists."""

from ..env import resolve_storage_dir
from ..exceptions import TaskliError
from ..hierarchy import ancestor_chain, descendant_list_names
from ..models.attributes import Color
from ..storage.lists import list_all_lists
from ..workspace import Workspace
from ._run import undoable
from .result import CommandResult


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
