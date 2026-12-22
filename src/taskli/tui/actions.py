"""The commands the TUI runs to change files, and the ids they take."""

from collections.abc import Callable, Sequence
from typing import Protocol

from ..commands import config, details, lists, trash
from ..commands.add import add
from ..commands.edit import edit
from ..commands.history import undo as undo_last
from ..commands.result import CommandResult
from ..commands.status import batch_actions
from ..commands.transfer import move
from ..exceptions import ListNotFoundError, StaleItemError
from .state import Key, Shown, ShownEntry


class Host(Protocol):
    """What the app offers its tabs for running and showing commands."""

    def run_command(
        self, run: Callable[[], CommandResult]
    ) -> CommandResult | None: ...

    def run_commands(
        self, runs: Sequence[Callable[[], CommandResult]]
    ) -> None: ...

    def finish(self, result: CommandResult) -> None: ...

    def reload_visible(self) -> None: ...

    def list_names(self) -> list[str]: ...


def parent_of(item_id: str) -> str:
    """Return the id of an item's parent, or "" for a top-level item."""

    return item_id.rpartition(".")[0]


def indent_parent(item_id: str, sibling_ids: Sequence[str]) -> str | None:
    """Return the sibling above, which an indented item goes under."""

    ids = list(sibling_ids)
    if item_id not in ids or ids.index(item_id) == 0:
        return None

    return ids[ids.index(item_id) - 1]


def outdent_parent(item_id: str) -> str | None:
    """Return the parent an outdented item goes under, "" for the top."""

    parent = parent_of(item_id)

    return parent_of(parent) if parent else None


def neighbour_id(
    item_id: str, sibling_ids: Sequence[str], step: int
) -> str | None:
    """Return the sibling `step` places away, or None past either end."""

    ids = list(sibling_ids)
    if item_id not in ids:
        return None
    index = ids.index(item_id) + step

    return ids[index] if 0 <= index < len(ids) else None


def shared_list(keys: Sequence[Key]) -> str | None:
    """Return the one list every key is in, or None when they differ."""

    names = {name for name, _ in keys}

    return names.pop() if len(names) == 1 else None


# unlocked, so a write between the check and the command can still slip
# through.
def check_current(targets: Sequence[Shown]) -> None:
    """Raise StaleItemError unless each item is stored as it was shown."""

    by_list: dict[str, list[Shown]] = {}
    for shown in targets:
        by_list.setdefault(shown[0], []).append(shown)
    for list_name, shown_items in by_list.items():
        try:
            current = details.current_items(
                list_name, [item_id for _, item_id, _ in shown_items]
            )
        except ListNotFoundError as error:
            raise StaleItemError() from error
        for _, item_id, text in shown_items:
            item = current.get(item_id)
            if item is None or item.text != text:
                raise StaleItemError()


def check_trash(entries: Sequence[ShownEntry]) -> None:
    """Raise StaleItemError unless each entry is numbered as it was shown."""

    stored = trash.trash_entries()
    for number, text in entries:
        if not 0 < number <= len(stored):
            raise StaleItemError()
        if stored[number - 1].item.text != text:
            raise StaleItemError()


def mark_status(kind: str, targets: Sequence[Shown]) -> CommandResult:
    """Mark items done, undone, in_progress, or remove them, in one call."""

    check_current(targets)
    ids = [item_id for _, item_id, _ in targets]
    keys = [(list_name, item_id) for list_name, item_id, _ in targets]

    return batch_actions(
        shared_list(keys),
        done=ids if kind == "done" else None,
        undone=ids if kind == "undone" else None,
        in_progress=ids if kind == "in_progress" else None,
        remove=ids if kind == "remove" else None,
    )


def add_item(
    list_name: str,
    text: str,
    modifiers: dict[str, object],
    parent_id: str | None,
    anchor_id: str | None,
    shown: Sequence[Shown] = (),
) -> CommandResult:
    """Add one item under a parent, or right after an anchor."""

    check_current(shown)
    beside = anchor_id is not None

    # a parent can be in any list, so it is looked for in all of them.
    return add(
        list_name if beside or not parent_id else None,
        [text],
        modifiers,
        parent_id=None if beside else parent_id,
        anchor=anchor_id,
        after=beside,
    )


def edit_item(
    target: Shown,
    modifiers: dict[str, object],
    parent_id: str | None = None,
    *,
    any_list: bool = False,
) -> CommandResult:
    """Edit one item; a parent id of "" moves it to the top level."""

    check_current([target])
    list_name, item_id, _ = target

    return edit(
        None if any_list else list_name,
        [item_id],
        modifiers,
        parent_id=parent_id,
    )


def reparent(target: Shown, parent_id: str) -> CommandResult:
    """Make an item a subtask of another, or top level for ""."""

    return edit_item(target, {}, parent_id)


def reorder(target: Shown, neighbour: str, after: bool) -> CommandResult:
    """Put an item right before or after a sibling."""

    check_current([target])
    list_name, item_id, _ = target

    return edit(list_name, [item_id], {}, anchor=neighbour, after=after)


def move_items(
    source_list: str, target: str, targets: Sequence[Shown]
) -> CommandResult:
    """Move items from one list to the top level of another."""

    check_current(targets)

    return move(source_list, target, [item_id for _, item_id, _ in targets])


def new_list(name: str) -> CommandResult:
    """Create an empty list, and any missing parents."""

    return lists.new_list(name, None)


def rename_list(old_name: str, new_name: str) -> CommandResult:
    """Rename a list and its sublists."""

    return lists.rename(old_name, new_name)


def delete_list(name: str) -> CommandResult:
    """Delete a list and its sublists, which the user has confirmed."""

    return lists.delete_confirmed(name)


def color_list(name: str, color: str) -> CommandResult:
    """Give a list a color, by its lowercase name."""

    return lists.set_list_color(name, color)


def set_theme(name: str) -> CommandResult:
    """Save the theme the TUI opens with."""

    return config.set_config("tui_theme", name)


def restore(entries: Sequence[ShownEntry]) -> CommandResult:
    """Put trashed items back, by the trash numbers they were shown with."""

    check_trash(entries)

    return trash.restore([str(number) for number, _ in entries])


def undo() -> CommandResult:
    """Revert the last recorded change."""

    return undo_last()
