"""The Agenda tab: tasks due or starting soon, across every list."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message

from .. import clock
from ..commands import agenda as agenda_commands
from ..commands.session import display_settings
from ..models.items import TaskliItem
from .details import Details
from .keys import TaskKeys
from .outline import TreePane
from .task_tree import AgendaTree, Section, TaskTree

_SECTIONS = ("Overdue", "Today", "Upcoming", "Starting")


def _section_of(item: TaskliItem) -> str:
    due = item.due_date
    if due is None:
        return "Upcoming"
    today = clock.today()
    if due.date() < today:
        return "Overdue"

    return "Today" if due.date() == today else "Upcoming"


# Vertical first, since a widget takes its CSS from its first base only.
class AgendaTab(Vertical, TaskKeys):
    """The agenda rows, grouped by when they are due or start."""

    BINDINGS = [Binding("g", "go_to_task", "Go to task")]

    class ItemRequested(Message):
        def __init__(self, list_name: str, item_id: str) -> None:
            super().__init__()
            self.list_name = list_name
            self.item_id = item_id

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.window: str | None = None
        self._delimiter = "."

    @property
    def agenda_tree(self) -> AgendaTree:
        return self.query_one(AgendaTree)

    @property
    def tree_pane(self) -> TreePane:
        return self.query_one(TreePane)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    @property
    def _task_tree(self) -> TaskTree:
        return self.agenda_tree

    def compose(self) -> ComposeResult:
        yield TreePane(AgendaTree(id="agenda-tree"))
        yield Details(id="agenda-details")

    def reload(self) -> None:
        """Read the agenda again, keeping the cursor on the same task."""

        self._delimiter = display_settings().delimiter
        due, planned = agenda_commands.agenda(self.window)
        rows: dict[str, list[tuple[str, TaskliItem]]] = {
            name: [] for name in _SECTIONS
        }
        for list_name, item in due:
            rows[_section_of(item)].append((list_name, item))
        rows["Starting"] = planned
        sections: list[Section] = [
            (name, found) for name, found in rows.items() if found
        ]
        self.tree_pane.border_title = "Agenda"
        self.tree_pane.border_subtitle = self.window or ""
        self.agenda_tree.load_sections(
            sections, delimiter=self._delimiter, keep_cursor=True
        )

    def on_task_tree_row_changed(self, event: TaskTree.RowChanged) -> None:
        event.stop()
        row = event.row
        if row is None or row.item is None:
            self.details.show("", None)
        else:
            self.details.show(row.list_name, row.item, self._delimiter)

    def action_go_to_task(self) -> None:
        target = self._cursor_item()
        if target is not None:
            list_name, item = target
            self.post_message(self.ItemRequested(list_name, item.id))

    def on_details_subtask_jump(self, event: Details.SubtaskJump) -> None:
        event.stop()
        self.post_message(self.ItemRequested(event.list_name, event.item_id))

    def on_details_add_subtask(self, event: Details.AddSubtask) -> None:
        event.stop()

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        in_tree = isinstance(self.app.focused, AgendaTree)

        return in_tree or super().check_action(action, parameters)
