"""Change item status and apply combined actions."""

from .. import clock
from ..exceptions import InvalidModifierValueError, TaskliError
from ..models.items import TaskliItem, short_title
from ..models.lists import TaskliList
from ..models.trash import TrashEntry
from ..models.tree import walk_items
from ..workspace import Found, Workspace
from ._run import undoable
from ._shared import set_view, touched_lists
from .result import Change, CommandResult


def _repeat_done(
    ws: Workspace,
    done: list[Found],
    removed: list[Found],
    result: CommandResult,
) -> dict[int, str]:
    """Repeat the done items that recur, returning a note for each by id."""

    gone = {id(node) for _, item, _ in removed for node in walk_items([item])}
    # parents first, since repeating one clears the rules below it.
    candidates = sorted(
        (
            found
            for found in done
            if found.item.recurrence and id(found.item) not in gone
        ),
        key=lambda found: found.item.id.count("."),
    )

    if not candidates:
        return {}

    # one generator for the whole command, as nothing is saved yet.
    new_ids = ws.new_ids()
    fresh: list[tuple[TaskliItem, TaskliItem]] = []
    gained: dict[int, TaskliList] = {}
    for given_id, item, task_list in candidates:
        if not item.recurrence:
            continue
        is_root = any(root is item for root in task_list.items)
        try:
            copy = task_list.repeat_item(
                item, next(new_ids) if is_root else None
            )
        except InvalidModifierValueError as error:
            title = short_title(item.text)
            result.warnings.append(
                f"could not repeat #{given_id} {title}: {error}"
            )
            continue
        fresh.append((item, copy))
        gained[id(task_list)] = task_list

    # resort first, so each note names the id the copy ends up with.
    ws.resort(*gained.values())

    return {
        id(item): f"next due {copy.due_date:%Y-%m-%d} as #{copy.id}"
        for item, copy in fresh
    }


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
    """Apply status marks and removals in a single pass."""

    # marks apply before removals, so a marked item goes to the
    # trash with its new status.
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
    touched = touched_lists(
        [found for _, _, resolved in marked for found in resolved] + removed
    )

    for mark, _, resolved in marked:
        for _, item, _ in resolved:
            mark(item)

    # build every entry before the first removal, since each removal
    # renumbers the subtasks left behind.
    removed_at = clock.now()
    entries = [
        TrashEntry.from_item(task_list, item, removed_at)
        for _, item, task_list in removed
    ]
    ws.send_to_trash(entries)

    for _, item, task_list in removed:
        task_list.remove_item(item)

    done_items = next(
        resolved for _, label, resolved in marked if label == "done"
    )
    notes = _repeat_done(ws, done_items, removed, result)

    for _, label, resolved in marked:
        for item_id, item, task_list in resolved:
            note = notes.get(id(item)) if label == "done" else None
            result.changes.append(
                Change(
                    label,
                    item_id,
                    item.text,
                    ws.name(task_list),
                    (note,) if note else (),
                )
            )
    for item_id, item, task_list in removed:
        result.changes.append(
            Change("removed", item_id, item.text, ws.name(task_list))
        )

    ws.save(*touched)
    set_view(result, touched, lists, list_name)

    return result
