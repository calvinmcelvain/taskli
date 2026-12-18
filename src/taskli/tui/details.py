"""The detail pane: one task's fields and its subtasks."""

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.message import Message
from textual.widgets import Static

from ..models.items import TaskliItem
from .resize import HeightDrag
from .state import Shown
from .style import attribute_text, item_label, marker

_LABEL_WIDTH = 10


# VerticalScroll first, since a widget takes its CSS from its first base only.
class Details(VerticalScroll, HeightDrag, can_focus=True):
    """Read-only fields, then subtasks that the cursor can move through."""

    # scroll containers refuse zoom unless told otherwise.
    ALLOW_MAXIMIZE = True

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

    class BackRequested(Message):
        pass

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
        self._description = Static("", markup=False)
        self._list_name = ""
        self._delimiter = "."
        self._item: TaskliItem | None = None
        self._index = 0

    def compose(self) -> ComposeResult:
        with Horizontal(classes="columns"):
            yield self._fields
            with Vertical():
                yield self._description
                yield self._subtasks

    def on_mount(self) -> None:
        self._refresh_body()

    # focus and blur handlers run before `has_focus` changes, so redraw here.
    def watch_has_focus(self, has_focus: bool) -> None:
        super().watch_has_focus(has_focus)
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
            self.scroll_home(animate=False, immediate=True)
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
        if self._index > 0:
            self._index -= 1
            self._refresh_body()
            self._show_cursor_row()
        elif self.scroll_y > 0:
            self.scroll_up(animate=False, immediate=True)
        else:
            self.post_message(self.BackRequested())

    def action_cursor_down(self) -> None:
        if self._item is None:
            return
        top, height = self._cursor_span(self._item)
        below = (
            top + height
            > self.scroll_y + self.scrollable_content_region.height
        )
        # read down to the cursor's row first, and on past the last one.
        if below or self._index >= self._last_index():
            self.scroll_down(animate=False, immediate=True)

            return
        self._index += 1
        self._refresh_body()
        self._show_cursor_row()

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
        # an empty Static still takes a line, so hide it instead.
        self._description.display = bool(item and item.description)
        if item is None:
            self._fields.update(Content.styled("no task selected", "dim"))
            self._subtasks.update(Content(""))
            self._description.update(Content(""))

            return
        self._fields.update(self._field_lines(item))
        self._subtasks.update(Content("\n").join(self._subtask_rows(item)))
        self._description.update(self._description_lines(item))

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

        return Content("\n").join(lines)

    def _description_lines(self, item: TaskliItem) -> Content:
        if not item.description:
            return Content("")

        return Content("\n").join(
            [
                Content.styled("── description ──", "dim"),
                Content(item.description),
            ]
        )

    def _cursor_span(self, item: TaskliItem) -> tuple[int, int]:
        """Return the cursor row's first line in the pane, and its height."""

        width = max(self._subtasks.content_region.width, 1)
        heights = [len(row.wrap(width)) for row in self._subtask_rows(item)]
        # the heading is the first row.
        row = self._index + 1

        # the description sits above the subtasks and wraps to the same width.
        above = 0
        if item.description:
            above = len(self._description_lines(item).wrap(width))

        return above + sum(heights[:row]), heights[row]

    def _show_cursor_row(self) -> None:
        if self._item is None:
            return
        top, height = self._cursor_span(self._item)
        view = self.scrollable_content_region.height
        if top < self.scroll_y:
            self.scroll_to(y=top, animate=False, immediate=True)
        elif top + height > self.scroll_y + view:
            self.scroll_to(
                y=top + height - view, animate=False, immediate=True
            )

    def _subtask_rows(self, item: TaskliItem) -> list[Content]:
        lines = [Content.styled("── subtasks ──", "dim")]
        for index, child in enumerate(item.children):
            lines.append(self._row(index, item_label(child, detail=False)))
        lines.append(
            self._row(
                len(item.children), Content.styled("+ add subtask", "italic")
            )
        )

        return lines

    def _row(self, index: int, label: Content) -> Content:
        current = index == self._index and self.has_focus
        row = Content.assemble("▸ " if current else "  ", label)

        return row.stylize("reverse") if current else row
