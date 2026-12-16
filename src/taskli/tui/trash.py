"""The Trash tab: removed tasks, which can be put back."""

from functools import partial
from typing import cast

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal

from ..commands import trash as trash_commands
from ..commands.session import display_settings
from . import actions
from .details import Details
from .task_tree import TrashTree


class TrashTab(Horizontal):
    """The trashed items, newest first, and the details of one."""

    BINDINGS = [Binding("r", "restore", "Restore")]

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._delimiter = "."

    @property
    def trash_tree(self) -> TrashTree:
        return self.query_one(TrashTree)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    def compose(self) -> ComposeResult:
        yield TrashTree(id="trash-tree")
        yield Details(id="trash-details")

    def reload(self) -> None:
        """Read the trash again, keeping the cursor on the same row."""

        self._delimiter = display_settings().delimiter
        self.trash_tree.border_title = "Trash"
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
        return isinstance(self.app.focused, TrashTree)

    def action_restore(self) -> None:
        entries = self.trash_tree.marked_or_cursor()
        if not entries:
            return
        cast(actions.Host, self.app).run_command(
            partial(actions.restore, entries)
        )
