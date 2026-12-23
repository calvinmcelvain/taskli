"""The keys that the tabs share: moving between panes, and task keys."""

from collections.abc import Callable
from functools import partial
from typing import ClassVar, cast

from textual.binding import Binding, BindingType
from textual.widget import Widget

from ..commands.find import open_items
from ..commands.result import CommandResult
from ..exceptions import TaskliError
from ..models.dates import format_date
from ..models.items import TaskliItem
from . import actions
from .details import Details
from .forms import ItemForm, ListPicker, item_modifiers
from .state import Shown
from .task_tree import TaskTree


class PaneKeys(Widget):
    """Arrows that move between a tab's panes."""

    # priority, so no pane's own scroll keys take the arrows.
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding(
            "left", "move_pane(-1)", "Left pane", show=False, priority=True
        ),
        Binding(
            "right", "move_pane(1)", "Right pane", show=False, priority=True
        ),
    ]

    @property
    def main_pane(self) -> Widget:
        """The tree that the tab bar and the details lead back to."""

        raise NotImplementedError

    @property
    def entry_pane(self) -> Widget:
        """What gets the focus when the tab is opened."""

        return self.main_pane

    @property
    def panes(self) -> list[Widget]:
        """The panes, in the order the left and right arrows visit them."""

        return [self.main_pane, self.query_one(Details)]

    @property
    def jump_panes(self) -> list[Widget]:
        """The panes that jump mode labels."""

        return self.panes

    @property
    def clearable(self) -> bool:
        """Whether escape has something to clear before it quits."""

        raise NotImplementedError

    def clear_view(self) -> None:
        """Clear the marks, and the filter if the tab has one."""

        raise NotImplementedError

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Allow the pane arrows, whichever pane has the focus."""

        return action == "move_pane"

    def action_move_pane(self, step: int) -> None:
        if self.screen.maximized is not None:
            return
        panes = [pane for pane in self.panes if pane.display]
        focused = self.app.focused
        if focused is None or focused not in panes:
            return
        index = panes.index(focused) + step
        if 0 <= index < len(panes):
            panes[index].focus()

    def on_details_back_requested(self, event: Details.BackRequested) -> None:
        event.stop()
        self.main_pane.focus()


class TaskKeys(PaneKeys):
    """Status, edit, and move keys over the rows of ``_task_tree``."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("d", "mark_status('done')", "Done"),
        Binding("i", "mark_status('in_progress')", "In progress"),
        Binding("u", "mark_status('undone')", "Undone"),
        Binding("r", "mark_status('remove')", "Remove"),
        Binding("e", "edit_task", "Edit"),
        Binding("m", "move_tasks", "Move"),
    ]

    @property
    def _task_tree(self) -> TaskTree:
        raise NotImplementedError

    @property
    def _host(self) -> actions.Host:
        return cast(actions.Host, self.app)

    @property
    def main_pane(self) -> Widget:
        """The task tree."""

        return self._task_tree

    @property
    def clearable(self) -> bool:
        """Whether any task is marked."""

        return bool(self._task_tree.marks)

    def clear_view(self) -> None:
        """Clear the marks."""

        if self._task_tree.marks:
            self._task_tree.clear_marks()

    def on_task_tree_edit_requested(
        self, event: TaskTree.EditRequested
    ) -> None:
        event.stop()
        self.action_edit_task()

    def action_mark_status(self, kind: str) -> None:
        targets = self._status_targets()
        if targets:
            self._host.run_command(partial(actions.mark_status, kind, targets))

    def action_edit_task(self) -> None:
        target = self._cursor_item()
        if target is None:
            return
        list_name, item = target
        shown = (list_name, item.id, item.text)
        under = actions.parent_of(item.id)
        initial = {
            "text": item.text,
            "priority": item.priority.label,
            "due": format_date(item.due_date) if item.due_date else "",
            "start": format_date(item.start_date) if item.start_date else "",
            "tag": ", ".join(item.tags),
            "every": item.recurrence or "",
            "description": item.description or "",
            "under": under,
        }

        def submit(values: dict[str, str]) -> CommandResult:
            # only a changed parent moves the item, and it may leave the list.
            moved = values["under"] != under

            return actions.edit_item(
                shown,
                item_modifiers(values, editing=True),
                values["under"] if moved else None,
                any_list=moved,
            )

        try:
            parents = open_items()
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return
        self.app.push_screen(
            ItemForm(
                "Edit task",
                submit,
                initial,
                parents=parents,
                list_name=list_name,
                own_id=item.id,
            ),
            self._after_form(list_name),
        )

    def action_move_tasks(self) -> None:
        targets = self._task_tree.marked_or_cursor()
        if not targets:
            return
        self.app.push_screen(
            ListPicker(self._host.list_names(), "Move to"),
            partial(self._move_to, targets),
        )

    def _status_targets(self) -> list[Shown]:
        return self._task_tree.marked_or_cursor()

    def _cursor_item(self) -> tuple[str, TaskliItem] | None:
        row = self._task_tree.cursor_row()
        if row is None or row.item is None:
            return None

        return row.list_name, row.item

    def _select_changed(
        self, list_name: str, result: CommandResult | None
    ) -> None:
        if result is not None and result.changes:
            self._task_tree.select_item(list_name, result.changes[-1].item_id)

    def _after_form(
        self, list_name: str
    ) -> Callable[[CommandResult | None], None]:
        def done(result: CommandResult | None) -> None:
            if result is not None:
                self._host.finish(result)
                self._select_changed(list_name, result)

        return done

    def _move_to(self, targets: list[Shown], target: str | None) -> None:
        if target is None:
            return
        by_list: dict[str, list[Shown]] = {}
        for shown in targets:
            by_list.setdefault(shown[0], []).append(shown)
        if len(by_list) > 1:
            self.notify(
                f"moving from {len(by_list)} lists, one undo step each",
                markup=False,
            )
        self._host.run_commands(
            [
                partial(actions.move_items, source, target, shown_items)
                for source, shown_items in by_list.items()
            ]
        )
