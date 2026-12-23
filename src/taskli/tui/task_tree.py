"""The trees of tasks: by list, by agenda section, done, and the trash."""

from typing import ClassVar, NamedTuple

from textual.binding import Binding
from textual.content import Content
from textual.markup import escape
from textual.message import Message

from ..models.fuzzy import fuzzy_score
from ..models.items import TaskliItem
from ..models.lists import TaskliList
from ..models.trash import TrashEntry
from ..models.tree import walk_items
from .outline import Outline, OutlineNode
from .state import (
    Key,
    Shown,
    ShownEntry,
    keep_marks,
    matching_ids,
    remember_cursor,
    restore_cursor,
    root_id_of,
    toggle_mark,
)
from .style import (
    Cell,
    detail_headers,
    due_cell,
    item_label,
    item_lead,
    list_label,
    priority_cell,
)

Section = tuple[str, list[tuple[str, TaskliItem]]]


def _list_width(names: list[str]) -> int:
    """Return the List column's width: the longest name, up to 20."""

    lengths = [Content(name).cell_length for name in ["List", *names]]

    return min(max(lengths), 20)


class Row(NamedTuple):
    """What a tree node holds: an item, a header, or an add row."""

    list_name: str
    item: TaskliItem | None
    # set on an add row: the parent's id, or "" for the top level.
    add_under: str | None = None
    # a done log row whose item is in the trash, not in its list.
    trashed: bool = False


class TaskTree(Outline[Row]):
    """Items as a tree, with marks, and done items that can be hidden."""

    BINDINGS = [
        Binding("space", "mark", "Mark", show=False),
        Binding("H", "toggle_done", "Hide done", show=False),
        Binding("P", "toggle_planned", "Planned", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    class RowChanged(Message):
        def __init__(self, row: Row | None) -> None:
            super().__init__()
            self.row = row

    class PlannedToggled(Message):
        pass

    class EditRequested(Message):
        pass

    class AddRequested(Message):
        def __init__(self, list_name: str, under: str) -> None:
            super().__init__()
            self.list_name = list_name
            self.under = under

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.hide_done = False
        self.marks: set[Key] = set()
        # the text each mark was made on, which a later change must match.
        self._mark_texts: dict[Key, str] = {}
        self._groups: list[list[TaskliList]] = []
        self._headers = False
        self._delimiter = "."
        self._collapsed: set[Key] = set()
        self._filter_note = ""
        self._query = ""
        # the rows shown under a query: True for a match, False for a parent.
        self._matches: dict[Key, bool] = {}
        # kept apart, so narrowing never forgets what was closed before.
        self._query_collapsed: set[Key] = set()

    def load(
        self,
        groups: list[list[TaskliList]],
        *,
        headers: bool,
        delimiter: str,
        keep_cursor: bool,
    ) -> None:
        """Show list groups, keeping the marks whose task is unchanged."""

        self._groups = groups
        self._headers = headers
        self._delimiter = delimiter
        self._rebuild(keep_cursor=keep_cursor)

    def cursor_row(self) -> Row | None:
        """Return the row under the cursor, or None."""

        node = self._cursor()

        return node.data if node is not None else None

    def labels(self, *, nested: bool = True) -> list[str]:
        """Return each row's text in order, or just the top level's."""

        found: list[str] = []

        def walk(node: OutlineNode[Row]) -> None:
            for child in node.children:
                found.append(str(child.label))
                if nested:
                    walk(child)

        walk(self.root)

        return found

    def marked_or_cursor(self) -> list[Shown]:
        """Return the marked items, or the cursor's item when none are."""

        if self.marks:
            return [
                (
                    row.list_name,
                    row.item.id,
                    self._mark_texts.get(
                        (row.list_name, row.item.id), row.item.text
                    ),
                )
                for row in self._all_rows()
                if row.item is not None
                and (row.list_name, row.item.id) in self.marks
            ]
        row = self.cursor_row()
        if row is None or row.item is None:
            return []

        return [(row.list_name, row.item.id, row.item.text)]

    def shown_item(self, list_name: str, item_id: str) -> Shown | None:
        """Return an item as its row shows it, or None without a row."""

        node = self._find(self.root, (list_name, item_id))
        if node is None or node.data is None or node.data.item is None:
            return None

        return (list_name, item_id, node.data.item.text)

    def cursor_siblings(self) -> list[str]:
        """Return the ids on screen beside the cursor's, in order."""

        node = self._cursor()
        if node is None or node.parent is None:
            return []

        return [
            child.data.item.id
            for child in node.parent.children
            if child.data is not None and child.data.item is not None
        ]

    def set_filter_note(self, note: str) -> None:
        """Show a note about the filter in the border."""

        self._filter_note = note
        self._show_subtitle()

    def set_query(self, query: str) -> None:
        """Narrow the rows to a query's matches; a blank one restores them."""

        query = query.strip()
        if query == self._query:
            return
        row = self.cursor_row()
        self._query = query
        self._query_collapsed.clear()
        self._show_subtitle()
        self._rebuild(keep_cursor=not query)
        if query:
            first = next(
                (key for key, matched in self._matches.items() if matched),
                None,
            )
            if first is not None:
                self.select_item(*first)
        elif row is not None and row.item is not None:
            self.select_item(row.list_name, row.item.id)

    def select_item(self, list_name: str, item_id: str) -> bool:
        """Move the cursor to an item, opening the nodes above it."""

        node = self._find(self.root, (list_name, item_id))
        if node is None:
            return False
        parent = node.parent
        while parent is not None and not parent.is_root:
            if parent.is_collapsed:
                parent.expand()
            parent = parent.parent
        self.move_cursor(node)

        return True

    def clear_marks(self) -> None:
        """Drop every mark and its gutter."""

        self.marks.clear()
        self._mark_texts.clear()
        self._rebuild(keep_cursor=True)

    def action_select(self) -> None:
        """Ask to edit a task or to add on an add row; a header toggles."""

        row = self.cursor_row()
        if row is not None and row.add_under is not None:
            self.post_message(self.AddRequested(row.list_name, row.add_under))
        elif row is None or row.item is None:
            super().action_select()
        else:
            self.post_message(self.EditRequested())

    def action_mark(self) -> None:
        node = self._cursor()
        row = node.data if node is not None else None
        if node is None or row is None or row.item is None:
            return
        had_marks = bool(self.marks)
        toggle_mark(
            self.marks,
            self._mark_texts,
            (row.list_name, row.item.id),
            row.item.text,
        )
        if bool(self.marks) == had_marks:
            self.refresh_bindings()
            node.set_label(self._label_for(row.list_name, row.item))
        else:
            # the first and last mark add or drop the gutter on every row.
            self._rebuild(keep_cursor=True)

    def action_toggle_done(self) -> None:
        self.hide_done = not self.hide_done
        self._show_subtitle()
        self._rebuild(keep_cursor=True)

    def action_toggle_planned(self) -> None:
        self.post_message(self.PlannedToggled())

    def on_outline_node_highlighted(
        self, event: Outline.NodeHighlighted
    ) -> None:
        event.stop()
        self.post_message(self.RowChanged(event.node.data))

    def on_outline_node_collapsed(self, event: Outline.NodeCollapsed) -> None:
        event.stop()
        key = self._key(event.node)
        if key is not None:
            self._collapsed_keys().add(key)

    def on_outline_node_expanded(self, event: Outline.NodeExpanded) -> None:
        event.stop()
        key = self._key(event.node)
        if key is not None:
            self._collapsed_keys().discard(key)

    def _row_clicked(self, node: OutlineNode[Row]) -> None:
        row = node.data
        if row is not None and row.add_under is not None:
            self.post_message(self.AddRequested(row.list_name, row.add_under))

    def _gutter(self, key: Key) -> str:
        if not self.marks:
            return ""

        return "✓ " if key in self.marks else "  "

    def _collapsed_keys(self) -> set[Key]:
        return self._query_collapsed if self._query else self._collapsed

    def _label_for(self, list_name: str, item: TaskliItem) -> Content:
        matched = self._matches.get((list_name, item.id))

        return item_label(
            item,
            gutter=self._gutter((list_name, item.id)),
            context=matched is False,
            found_in_description=bool(matched)
            and fuzzy_score(self._query, item.text, None) is None,
        )

    def _lead_for(self, list_name: str, item: TaskliItem) -> Content:
        return item_lead(item, gutter=self._gutter((list_name, item.id)))

    def _show_subtitle(self) -> None:
        notes = [
            "done hidden" if self.hide_done else "",
            self._filter_note,
            # the border reads its text as markup.
            escape(f"/{self._query}") if self._query else "",
        ]
        self.set_subtitle(" · ".join(note for note in notes if note))

    def _cursor(self) -> OutlineNode[Row] | None:
        if self.cursor_line < 0:
            return None

        return self.get_node_at_line(self.cursor_line)

    def _rows(self) -> list[Row]:
        """Return the rows on screen, top to bottom."""

        rows: list[Row] = []
        for line in range(self.last_line + 1):
            node = self.get_node_at_line(line)
            if node is not None and node.data is not None:
                rows.append(node.data)

        return rows

    def _all_rows(self) -> list[Row]:
        """Return every row in display order, under collapsed nodes too."""

        rows: list[Row] = []

        def walk(node: OutlineNode[Row]) -> None:
            for child in node.children:
                if child.data is not None:
                    rows.append(child.data)
                walk(child)

        walk(self.root)

        return rows

    def _root_ids(self) -> list[str | None]:
        return [
            root_id_of(row.item.id) if row.item is not None else None
            for row in self._rows()
        ]

    @staticmethod
    def _key(node: OutlineNode[Row]) -> Key | None:
        row = node.data
        if row is None or row.item is None:
            return None

        return (row.list_name, row.item.id)

    def _find(
        self, node: OutlineNode[Row], key: Key
    ) -> OutlineNode[Row] | None:
        for child in node.children:
            if self._key(child) == key:
                return child
            found = self._find(child, key)
            if found is not None:
                return found

        return None

    def _find_row(
        self, node: OutlineNode[Row], row: Row
    ) -> OutlineNode[Row] | None:
        for child in node.children:
            if child.data == row:
                return child
            found = self._find_row(child, row)
            if found is not None:
                return found

        return None

    def _rebuild(self, *, keep_cursor: bool) -> None:
        # one message once the cursor has settled, not one per highlight.
        with self.prevent(Outline.NodeHighlighted):
            self._refill(keep_cursor=keep_cursor)
        self.post_message(self.RowChanged(self.cursor_row()))
        # the footer offers to clear marks only while there are some.
        self.refresh_bindings()

    def _refill(self, *, keep_cursor: bool) -> None:
        # the line count of the old tree is only known before `clear`.
        cursor = (
            remember_cursor(self.cursor_line, self._root_ids())
            if keep_cursor
            else None
        )
        previous = self.cursor_row() if keep_cursor else None
        self.unselect()
        self.clear()
        self._populate()
        # a mark on a task with no row (done and hidden) would still act.
        before = len(self.marks)
        keep_marks(
            self.marks,
            self._mark_texts,
            {
                (row.list_name, row.item.id): row.item.text
                for row in self._all_rows()
                if row.item is not None
            },
        )
        if len(self.marks) != before:
            # the gutter shows only while marks exist.
            self.clear()
            self._populate()

        line = restore_cursor(cursor, self._root_ids())
        if line is not None:
            if previous is not None and previous.item is not None:
                line = self._task_line(line)
            self.cursor_line = line
        # an add row has no id, so the rows above it can't move the cursor.
        if previous is not None and previous.add_under is not None:
            node = self._find_row(self.root, previous)
            if node is not None:
                self.move_cursor(node)

    def _task_line(self, line: int) -> int:
        """Return the task above an add row, or the line itself."""

        rows = self._rows()
        above = line
        while above >= 0 and rows[above].add_under is not None:
            above -= 1
        if above < 0 or rows[above].item is None:
            return line

        return above

    def _populate(self) -> None:
        self.set_columns((), detail_headers())
        self._matches = {}
        for group in self._groups:
            for index, task_list in enumerate(group):
                if self._query:
                    found = matching_ids(
                        task_list.items, self._query, hide_done=self.hide_done
                    )
                    if not found:
                        continue
                    self._matches.update(
                        ((task_list.name, item_id), matched)
                        for item_id, matched in found.items()
                    )
                parent = self.root
                if self._headers or index > 0:
                    parent = self._add_header(task_list)
                self._add_items(parent, task_list.name, task_list.items)
                if not self._query:
                    self._add_add_row(parent, task_list.name, "")

    def _add_header(self, task_list: TaskliList) -> OutlineNode[Row]:
        name = task_list.display_name(self._delimiter)
        label = list_label(name, task_list.color, bold=True)

        return self.root.add(label, Row(task_list.name, None), expand=True)

    def _add_items(
        self,
        parent: OutlineNode[Row],
        list_name: str,
        items: list[TaskliItem],
    ) -> None:
        for item in items:
            if self._query:
                if (list_name, item.id) not in self._matches:
                    continue
            elif self.hide_done and all(i.done for i in walk_items([item])):
                continue
            node = parent.add(
                self._label_for(list_name, item),
                Row(list_name, item),
                expand=(list_name, item.id) not in self._collapsed_keys(),
                hang=len(self._lead_for(list_name, item).plain),
                after=(priority_cell(item), due_cell(item)),
            )
            self._add_items(node, list_name, item.children)
            # only under a shown subtask, so a leaf never looks like a parent.
            if node.children and not self._query:
                self._add_add_row(node, list_name, item.id)
            node.allow_expand = bool(node.children)

    def _add_add_row(
        self, parent: OutlineNode[Row], list_name: str, under: str
    ) -> None:
        text = "+ Add subtask" if under else "+ Add task"
        gutter = "  " if self.marks else ""
        parent.add_leaf(
            Content.assemble(gutter, (text, "italic")),
            Row(list_name, None, under),
        )


class AgendaTree(TaskTree):
    """Tasks from every list, flat under a header for each section."""

    # the first row a fresh tree starts on, past the first section header.
    FIRST_LINE: ClassVar[int] = 1

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._sections: list[Section] = []

    def load_sections(
        self,
        sections: list[Section],
        *,
        delimiter: str,
        keep_cursor: bool,
    ) -> None:
        """Show agenda sections, keeping the marks whose task is unchanged."""

        self._sections = sections
        self._delimiter = delimiter
        self._rebuild(keep_cursor=keep_cursor)

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        # done and planned tasks aren't in the agenda to hide or show.
        if action in ("toggle_done", "toggle_planned"):
            return False

        return super().check_action(action, parameters)

    def _refill(self, *, keep_cursor: bool) -> None:
        node = self._cursor() if keep_cursor else None
        key = self._key(node) if node is not None else None
        super()._refill(keep_cursor=keep_cursor)
        # a top-level id alone can't tell a task from its own subtasks, which
        # are rows here, so the cursor goes back by the full key.
        if key is not None:
            self.select_item(*key)
        elif node is None and self.last_line >= self.FIRST_LINE:
            # a fresh tree starts on its first task, not on a header.
            self.cursor_line = self.FIRST_LINE

    def _populate(self) -> None:
        width = _list_width(
            [
                list_name.replace(".", self._delimiter)
                for _, rows in self._sections
                for list_name, _ in rows
            ]
        )
        self.set_columns((Cell(Content("List"), width),), detail_headers())
        for title, rows in self._sections:
            header = self.root.add(
                Content.styled(title, "bold"), Row("", None), expand=True
            )
            for list_name, item in rows:
                self._add_task_row(header, list_name, item, width)

    def _add_task_row(
        self,
        parent: OutlineNode[Row],
        list_name: str,
        item: TaskliItem,
        width: int,
    ) -> None:
        name = list_name.replace(".", self._delimiter)
        parent.add_leaf(
            self._label_for(list_name, item),
            self._row_for(list_name, item),
            hang=len(self._lead_for(list_name, item).plain),
            before=(Cell(Content.styled(name, "dim"), width),),
            after=(priority_cell(item), due_cell(item)),
        )

    def _row_for(self, list_name: str, item: TaskliItem) -> Row:
        return Row(list_name, item)


class SearchTree(AgendaTree):
    """Search results, flat and best match first, with done tasks."""

    FIRST_LINE = 0

    class JumpRequested(Message):
        pass

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self._results: list[tuple[str, TaskliItem]] = []
        self._search_text = ""

    def load_results(
        self,
        rows: list[tuple[str, TaskliItem]],
        query: str,
        *,
        delimiter: str,
        keep_cursor: bool,
    ) -> None:
        """Show results, keeping the marks whose task is unchanged.

        Parameters
        ----------
        query : str
            The text searched for, or "" when the rows aren't a search.
        keep_cursor : bool
            Whether to stay on the cursor's task rather than go to the top.
        """

        self._results = rows
        self._search_text = query
        self._delimiter = delimiter
        self._rebuild(keep_cursor=keep_cursor)

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "toggle_done":
            return True

        return super().check_action(action, parameters)

    def action_select(self) -> None:
        """Ask to jump to the cursor's task."""

        if self.cursor_row() is not None:
            self.post_message(self.JumpRequested())

    def _label_for(self, list_name: str, item: TaskliItem) -> Content:
        text = self._search_text

        return item_label(
            item,
            gutter=self._gutter((list_name, item.id)),
            found_in_description=bool(text)
            and fuzzy_score(text, item.text, None) is None,
        )

    def _populate(self) -> None:
        rows = [
            (list_name, item)
            for list_name, item in self._results
            if not (self.hide_done and item.done)
        ]
        width = _list_width(
            [name.replace(".", self._delimiter) for name, _ in rows]
        )
        self.set_columns((Cell(Content("List"), width),), detail_headers())
        for list_name, item in rows:
            self._add_task_row(self.root, list_name, item, width)


class DoneTree(AgendaTree):
    """Done tasks under a header for each day, which nothing here changes."""

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        # `id()` of the trashed items: a live item can share their item id.
        self._trashed: set[int] = set()

    def load_log(
        self,
        sections: list[Section],
        *,
        trashed: set[int],
        delimiter: str,
    ) -> None:
        """Show the done log, marking the items that are in the trash."""

        self._trashed = trashed
        self.load_sections(sections, delimiter=delimiter, keep_cursor=True)

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        if action == "mark":
            return False

        return super().check_action(action, parameters)

    def action_select(self) -> None:
        """Open or close a header; a task can't be edited from here."""

        row = self.cursor_row()
        if row is None or row.item is None:
            super().action_select()

    def _row_for(self, list_name: str, item: TaskliItem) -> Row:
        return Row(list_name, item, trashed=id(item) in self._trashed)

    def _label_for(self, list_name: str, item: TaskliItem) -> Content:
        label = super()._label_for(list_name, item)
        if id(item) not in self._trashed:
            return label

        return Content.assemble(label, (" (trashed)", "dim"))

    def _refill(self, *, keep_cursor: bool) -> None:
        previous = self.cursor_row() if keep_cursor else None
        super()._refill(keep_cursor=keep_cursor)
        # a trashed item can share a key with another row, so match it whole.
        if previous is not None and previous.item is not None:
            node = self._find_row(self.root, previous)
            if node is not None:
                self.move_cursor(node)


class TrashRow(NamedTuple):
    """A trashed item and its trash number."""

    number: int
    entry: TrashEntry


class TrashTree(Outline[TrashRow]):
    """The trash, newest first, with marks."""

    BINDINGS = [
        Binding("space", "mark", "Mark", show=False),
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
    ]

    class RowChanged(Message):
        def __init__(self, row: TrashRow | None) -> None:
            super().__init__()
            self.row = row

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__(id=id)
        self.marks: set[int] = set()
        # the text each mark was made on, which a later restore must match.
        self._mark_texts: dict[int, str] = {}
        self._entries: list[TrashEntry] = []
        self._delimiter = "."

    def load(
        self,
        entries: list[TrashEntry],
        *,
        delimiter: str,
        keep_cursor: bool,
    ) -> None:
        """Show trash entries, keeping the marks whose entry is unchanged."""

        self._entries = entries
        self._delimiter = delimiter
        keep_marks(
            self.marks,
            self._mark_texts,
            {
                number: entry.item.text
                for number, entry in enumerate(entries, start=1)
            },
        )
        self._rebuild(keep_cursor=keep_cursor)

    def cursor_row(self) -> TrashRow | None:
        """Return the row under the cursor, or None."""

        node = self._cursor()

        return node.data if node is not None else None

    def labels(self) -> list[str]:
        """Return each row's text in order."""

        return [str(node.label) for node in self.root.children]

    def marked_or_cursor(self) -> list[ShownEntry]:
        """Return the marked entries, or the cursor's when none are."""

        if self.marks:
            return [
                (
                    node.data.number,
                    self._mark_texts.get(
                        node.data.number, node.data.entry.item.text
                    ),
                )
                for node in self.root.children
                if node.data is not None and node.data.number in self.marks
            ]
        row = self.cursor_row()
        if row is None:
            return []

        return [(row.number, row.entry.item.text)]

    def clear_marks(self) -> None:
        """Drop every mark and its gutter."""

        self.marks.clear()
        self._mark_texts.clear()
        self._rebuild(keep_cursor=True)

    def action_mark(self) -> None:
        node = self._cursor()
        row = node.data if node is not None else None
        if node is None or row is None:
            return
        had_marks = bool(self.marks)
        toggle_mark(
            self.marks, self._mark_texts, row.number, row.entry.item.text
        )
        if bool(self.marks) == had_marks:
            node.set_label(self._label_for(row))
        else:
            # the first and last mark add or drop the gutter on every row.
            self._rebuild(keep_cursor=True)

    def on_outline_node_highlighted(
        self, event: Outline.NodeHighlighted
    ) -> None:
        event.stop()
        self.post_message(self.RowChanged(event.node.data))

    def _cursor(self) -> OutlineNode[TrashRow] | None:
        if self.cursor_line < 0:
            return None

        return self.get_node_at_line(self.cursor_line)

    def _label_for(self, row: TrashRow) -> Content:
        return item_label(
            row.entry.item, gutter=self._gutter(row.number), detail=False
        )

    def _gutter(self, number: int) -> str:
        if not self.marks:
            return ""

        return "✓ " if number in self.marks else "  "

    def _rebuild(self, *, keep_cursor: bool) -> None:
        # the cursor row is its position, which only `clear` resets.
        line = max(self.cursor_line, 0) if keep_cursor else 0
        # one message once the cursor has settled, not one per highlight.
        with self.prevent(Outline.NodeHighlighted):
            self.unselect()
            self.clear()

            names = [
                entry.list_name.replace(".", self._delimiter)
                for entry in self._entries
            ]
            number_width = len(f"#{len(self._entries)}")
            list_width = _list_width(names)
            removed_width = len("YYYY-MM-DD HH:MM")
            self.set_columns(
                (
                    Cell(Content("#"), number_width),
                    Cell(Content("List"), list_width),
                ),
                (*detail_headers(), Cell(Content("Removed"), removed_width)),
            )

            for number, (entry, name) in enumerate(
                zip(self._entries, names, strict=True), start=1
            ):
                row = TrashRow(number, entry)
                removed = entry.removed_at.strftime("%Y-%m-%d %H:%M")
                lead = item_lead(entry.item, gutter=self._gutter(number))
                self.root.add_leaf(
                    self._label_for(row),
                    row,
                    hang=len(lead.plain),
                    before=(
                        Cell(
                            Content.styled(f"#{number}", "bold"), number_width
                        ),
                        Cell(Content.styled(name, "dim"), list_width),
                    ),
                    after=(
                        priority_cell(entry.item),
                        due_cell(entry.item),
                        Cell(Content.styled(removed, "dim"), removed_width),
                    ),
                )

            if self._entries:
                self.cursor_line = min(line, len(self._entries) - 1)
        self.post_message(self.RowChanged(self.cursor_row()))
        self.refresh_bindings()
