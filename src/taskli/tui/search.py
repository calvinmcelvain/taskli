"""The search page: every list's tasks, over the selected one's details."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.message import Message
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input

from ..commands.find import find, open_items
from ..commands.session import display_settings
from ..exceptions import TaskliError
from .details import Details
from .fields import QueryField
from .keys import TaskKeys
from .outline import TopReached, TreePane
from .task_tree import SearchTree, TaskTree

__all__ = ["SearchTab"]


# Vertical first, since a widget takes its CSS from its first base only.
class SearchTab(Vertical, TaskKeys):
    """Search every list, with the results over the details."""

    # the wait after typing, since a search reads every list.
    SEARCH_DELAY = 0.1

    BINDINGS = [
        Binding("g", "go_to_task", "Go to task"),
        Binding("escape", "close_search", "Back"),
    ]

    class ItemRequested(Message):
        def __init__(self, list_name: str, item_id: str) -> None:
            super().__init__()
            self.list_name = list_name
            self.item_id = item_id

    class CloseRequested(Message):
        pass

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._delimiter = "."
        # set while typed text is still to be searched for.
        self._search_timer: Timer | None = None

    @property
    def results(self) -> SearchTree:
        return self.query_one(SearchTree)

    @property
    def query_field(self) -> QueryField:
        return self.query_one(QueryField)

    @property
    def tree_pane(self) -> TreePane:
        return self.query_one(TreePane)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    @property
    def _task_tree(self) -> TaskTree:
        return self.results

    @property
    def entry_pane(self) -> Widget:
        """The search field."""

        return self.query_field

    @property
    def clearable(self) -> bool:
        """Always, since escape leaves the page instead of quitting."""

        return True

    def clear_view(self) -> None:
        """Clear the marks, or ask to leave when there are none."""

        if self.results.marks:
            super().clear_view()
        else:
            self.post_message(self.CloseRequested())

    def compose(self) -> ComposeResult:
        field = QueryField(placeholder="search every list", id="search-field")
        yield TreePane(SearchTree(id="search-tree"), field)
        yield Details(id="search-details")

    def search(self, text: str) -> None:
        """Put text in the field and search for it now."""

        field = self.query_field
        with field.prevent(Input.Changed):
            field.value = text
        self._show_results()

    def reload(self) -> None:
        """Search again, keeping the cursor on the same task."""

        self._load(keep_cursor=True)

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._cancel_search()
        self._search_timer = self.set_timer(
            self.SEARCH_DELAY, self._show_results
        )

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._finish_typing()
        if not self.query_field.value.strip():
            self.results.focus()

            return
        top = self.results.get_node_at_line(0)
        if top is not None and top.data is not None and top.data.item:
            self.post_message(
                self.ItemRequested(top.data.list_name, top.data.item.id)
            )

    def on_query_field_leave(self, event: QueryField.Leave) -> None:
        event.stop()
        if event.step > 0:
            self._finish_typing()
            self.results.focus()
        else:
            self.post_message(TopReached())

    def on_top_reached(self, event: TopReached) -> None:
        # from the field, it goes on up to the tab bar.
        if self.results.has_focus:
            event.stop()
            self.query_field.focus()

    def on_task_tree_row_changed(self, event: TaskTree.RowChanged) -> None:
        event.stop()
        row = event.row
        if row is None or row.item is None:
            self.details.show("", None)
        else:
            self.details.show(row.list_name, row.item, self._delimiter)

    def on_search_tree_jump_requested(
        self, event: SearchTree.JumpRequested
    ) -> None:
        event.stop()
        self.action_go_to_task()

    def on_details_subtask_jump(self, event: Details.SubtaskJump) -> None:
        event.stop()
        self.post_message(self.ItemRequested(event.list_name, event.item_id))

    def on_details_add_subtask(self, event: Details.AddSubtask) -> None:
        event.stop()

    def action_go_to_task(self) -> None:
        target = self._cursor_item()
        if target is not None:
            list_name, item = target
            self.post_message(self.ItemRequested(list_name, item.id))

    def action_close_search(self) -> None:
        self.clear_view()

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "close_search":
            return True
        focused = self.app.focused
        # the field keeps the arrows, which the pane keys would take first.
        if isinstance(focused, QueryField):
            return False

        return isinstance(focused, SearchTree) or super().check_action(
            action, parameters
        )

    def _load(self, *, keep_cursor: bool) -> None:
        self._delimiter = display_settings().delimiter
        text = self.query_field.value.strip()
        rows = find(text) if text else open_items()
        self.tree_pane.border_title = "Search"
        self.results.load_results(
            rows, text, delimiter=self._delimiter, keep_cursor=keep_cursor
        )

    def _show_results(self) -> None:
        """Search for new text, starting at the top."""

        self._cancel_search()
        try:
            self._load(keep_cursor=False)
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

    def _finish_typing(self) -> None:
        """Run a search still waiting, so the results match the field."""

        if self._search_timer is not None:
            self._show_results()

    def _cancel_search(self) -> None:
        if self._search_timer is not None:
            self._search_timer.stop()
            self._search_timer = None
