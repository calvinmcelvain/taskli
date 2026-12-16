"""The detail pane: one task's fields and its subtasks."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.widgets import Static

from ..models.items import TaskliItem
from .state import Shown
from .style import attribute_text, item_label, marker

_LABEL_WIDTH = 10


class Details(VerticalScroll, can_focus=True):
    """Read-only fields, then subtasks that the cursor can move through."""

    BINDINGS = [
        Binding("up,k", "cursor_up", "Up", show=False),
        Binding("down,j", "cursor_down", "Down", show=False),
        Binding("enter", "select", "Jump to"),
    ]

    class SubtaskJump(Message):
        def __init__(self, list_name: str, item_id: str) -> None:
            super().__init__()
            self.list_name = list_name
            self.item_id = item_id

    class AddSubtask(Message):
        def __init__(
            self, list_name: str, parent_id: str, parent_text: str
        ) -> None:
            super().__init__()
            self.list_name = list_name
            self.parent_id = parent_id
            self.parent_text = parent_text

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.border_title = "Details"
        self._fields = Static("", markup=False)
        self._subtasks = Static("", markup=False)
        self._list_name = ""
        self._delimiter = "."
        self._item: TaskliItem | None = None
        self._index = 0

    def compose(self) -> ComposeResult:
        yield self._fields
        yield self._subtasks

    def on_mount(self) -> None:
        self._refresh_body()

    def on_focus(self) -> None:
        self._refresh_body()

    def on_blur(self) -> None:
        self._refresh_body()

    def show(
        self, list_name: str, item: TaskliItem | None, delimiter: str = "."
    ) -> None:
        """Show an item, or the empty pane for None."""

        same = (
            item is not None
            and self._item is not None
            and (list_name, item.id) == (self._list_name, self._item.id)
        )
        self._list_name = list_name
        self._delimiter = delimiter
        self._item = item
        if not same:
            self._index = 0
        self._index = min(self._index, self._last_index())
        self._refresh_body()

    def highlighted_subtask(self) -> str | None:
        """Return the id of the subtask under the cursor, if on one."""

        if self._item is None or self._index >= len(self._item.children):
            return None

        return self._item.children[self._index].id

    def shown_target(self) -> Shown | None:
        """Return the highlighted subtask as shown, None on the add row."""

        item = self._item
        if item is None or self._index >= len(item.children):
            return None
        child = item.children[self._index]

        return (self._list_name, child.id, child.text)

    def action_cursor_up(self) -> None:
        self._index = max(self._index - 1, 0)
        self._refresh_body()

    def action_cursor_down(self) -> None:
        self._index = min(self._index + 1, self._last_index())
        self._refresh_body()

    def action_select(self) -> None:
        if self._item is None:
            return
        subtask = self.highlighted_subtask()
        if subtask is not None:
            self.post_message(self.SubtaskJump(self._list_name, subtask))
        else:
            self.post_message(
                self.AddSubtask(
                    self._list_name, self._item.id, self._item.text
                )
            )

    def _last_index(self) -> int:
        # the "+ add subtask" row follows the subtasks.
        return len(self._item.children) if self._item is not None else 0

    def _refresh_body(self) -> None:
        if not self.is_mounted:
            return
        item = self._item
        if item is None:
            self._fields.update(Content.styled("no task selected", "dim"))
            self._subtasks.update(Content(""))

            return
        self._fields.update(self._field_lines(item))
        self._subtasks.update(self._subtask_lines(item))
        if self.has_focus:
            self._subtasks.scroll_visible(animate=False)

    def _field_lines(self, item: TaskliItem) -> Content:
        def field(name: str, value: Content | str) -> Content:
            return Content.assemble(
                (f"{name:<{_LABEL_WIDTH}}", "dim"), value or "-"
            )

        created = item.created_at.strftime("%Y-%m-%d %H:%M")
        modified = (
            item.modified_at.strftime("%Y-%m-%d %H:%M")
            if item.modified_at
            else ""
        )
        completed = (
            item.completed_at.strftime("%Y-%m-%d %H:%M")
            if item.completed_at
            else ""
        )
        lines = [
            Content.assemble((f"#{item.id} ", "bold"), (item.text, "bold")),
            field("list", self._list_name.replace(".", self._delimiter)),
            field(
                "status",
                Content.assemble(marker(item.status), f" {item.status.label}"),
            ),
            field(
                "priority",
                Content.styled(item.priority.label, item.priority.color),
            ),
            field("due", attribute_text("due_date", item)),
            field("start", attribute_text("start_date", item)),
            field("recurs", attribute_text("recurrence", item)),
            field("tags", ", ".join(item.tags)),
            field("created", created),
            field("modified", modified),
            field("completed", completed),
        ]
        if item.description:
            lines.extend(
                [
                    Content.styled("── description ──", "dim"),
                    Content(item.description),
                ]
            )

        return Content("\n").join(lines)

    def _subtask_lines(self, item: TaskliItem) -> Content:
        lines = [Content.styled("── subtasks ──", "dim")]
        for index, child in enumerate(item.children):
            lines.append(self._row(index, item_label(child, detail=False)))
        lines.append(
            self._row(
                len(item.children), Content.styled("+ add subtask", "italic")
            )
        )

        return Content("\n").join(lines)

    def _row(self, index: int, label: Content) -> Content:
        current = index == self._index
        row = Content.assemble("▸ " if current else "  ", label)

        return row.stylize("reverse") if current and self.has_focus else row
