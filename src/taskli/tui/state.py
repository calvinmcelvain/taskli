"""Value types and pure helpers the TUI tabs share."""

from collections.abc import Mapping, Sequence
from typing import Literal, NamedTuple

from ..models.fuzzy import fuzzy_score
from ..models.items import TaskliItem
from ..models.query import Filter
from ..models.tree import walk_items

# an item as the screen showed it: list name, id, and text.
Shown = tuple[str, str, str]
# an item's identity on screen: list name and id.
Key = tuple[str, str]
# a trash entry as the screen showed it: number and text.
ShownEntry = tuple[int, str]


class ViewSpec(NamedTuple):
    """What a tab shows: a list, every list, an agenda, or a find."""

    kind: Literal["list", "all", "agenda", "find"]
    list_name: str | None = None
    item_filter: Filter | None = None
    planned: bool = False
    include_descendants: bool = False
    window: str | None = None
    text: str | None = None


class Cursor(NamedTuple):
    """Where the cursor was: its top-level id, and its row."""

    root_id: str | None
    row: int


def describe_filter(item_filter: Filter | None) -> str:
    """Return the attributes a filter looks at, for a border subtitle."""

    if item_filter is None or not item_filter.active:
        return ""
    criteria = [
        *item_filter.criteria,
        *(c for group in item_filter.any_of for c in group),
    ]
    names = dict.fromkeys(c.attr_key for c in criteria)

    return "filter: " + ", ".join(names)


def matching_ids(
    items: list[TaskliItem], query: str, *, hide_done: bool
) -> dict[str, bool]:
    """Return the ids to show, and whether each matches or is only a parent.

    A blank query matches nothing, so callers must not narrow by it.
    """

    shown: dict[str, bool] = {}
    for item in items:
        if hide_done and all(i.done for i in walk_items([item])):
            continue
        below = matching_ids(item.children, query, hide_done=hide_done)
        matched = fuzzy_score(query, item.text, item.description) is not None
        if matched or below:
            shown[item.id] = matched
            shown.update(below)

    return shown


def toggle_mark[Mark](
    marks: set[Mark], mark_texts: dict[Mark, str], mark: Mark, text: str
) -> None:
    """Add a mark with the text it was made on, or remove it."""

    if mark in marks:
        marks.discard(mark)
        mark_texts.pop(mark, None)
    else:
        marks.add(mark)
        mark_texts[mark] = text


def keep_marks[Mark](
    marks: set[Mark],
    mark_texts: dict[Mark, str],
    texts: Mapping[Mark, str],
) -> None:
    """Drop the marks whose row is gone or has other text now."""

    changed = [
        mark for mark in marks if texts.get(mark) != mark_texts.get(mark)
    ]
    for mark in changed:
        marks.discard(mark)
        mark_texts.pop(mark, None)


def root_id_of(item_id: str) -> str:
    """Return the top-level id an item id sits under."""

    return item_id.split(".")[0]


def remember_cursor(
    index: int, root_ids: Sequence[str | None]
) -> Cursor | None:
    """Record the cursor row and its top-level id, if it is on a row."""

    if not 0 <= index < len(root_ids):
        return None

    return Cursor(root_ids[index], index)


def restore_cursor(
    cursor: Cursor | None, root_ids: Sequence[str | None]
) -> int | None:
    """Return the row to put the cursor on after the rows changed."""

    if not root_ids:
        return None
    if cursor is None:
        return 0

    # subtask ids are positions, so only the top-level id says it is the
    # same task. the same row wins while it still holds that task.
    if cursor.root_id is not None:
        if (
            cursor.row < len(root_ids)
            and root_ids[cursor.row] == cursor.root_id
        ):
            return cursor.row
        if cursor.root_id in root_ids:
            return root_ids.index(cursor.root_id)

    return min(cursor.row, len(root_ids) - 1)
