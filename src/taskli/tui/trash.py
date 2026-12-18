"""The Trash tab: removed tasks, which can be put back."""

from functools import partial
from typing import cast

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widget import Widget

from ..commands import trash as trash_commands
from ..commands.session import display_settings
from . import actions
from .details import Details
from .keys import PaneKeys
from .outline import TreePane
from .task_tree import TrashTree


# Vertical first, since a widget takes its CSS from its first base only.
class TrashTab(Vertical, PaneKeys):
    """The trashed items, newest first, and the details of one."""

    BINDINGS = [Binding("r", "restore", "Restore")]

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._delimiter = "."

    @property
    def trash_tree(self) -> TrashTree:
        return self.query_one(TrashTree)

    @property
    def tree_pane(self) -> TreePane:
        return self.query_one(TreePane)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    @property
    def main_pane(self) -> Widget:
        """The trash tree."""

        return self.trash_tree

    @property
    def clearable(self) -> bool:
        """Whether any entry is marked."""

        return bool(self.trash_tree.marks)

    def clear_view(self) -> None:
        """Clear the marks."""

        if self.trash_tree.marks:
            self.trash_tree.clear_marks()

    def compose(self) -> ComposeResult:
        yield TreePane(TrashTree(id="trash-tree"))
        yield Details(id="trash-details")

    def reload(self) -> None:
        """Read the trash again, keeping the cursor on the same row."""

        self._delimiter = display_settings().delimiter
        self.tree_pane.border_title = "Trash"
        self.trash_tree.load(
            trash_commands.trash_entries(),
            delimiter=self._delimiter,
            keep_cursor=True,
        )

    def on_trash_tree_row_changed(self, event: TrashTree.RowChanged) -> None:
        event.stop()
        row = event.row
        if row is None:
            self.details.show("", None)
        else:
            self.details.show(
                row.entry.list_name, row.entry.item, self._delimiter
            )

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        in_tree = isinstance(self.app.focused, TrashTree)

        return in_tree or super().check_action(action, parameters)

    def action_restore(self) -> None:
        entries = self.trash_tree.marked_or_cursor()
        if not entries:
            return
        cast(actions.Host, self.app).run_command(
            partial(actions.restore, entries)
        )
