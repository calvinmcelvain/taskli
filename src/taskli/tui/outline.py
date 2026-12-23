"""A tree drawn on an ``OptionList``, so that long rows can wrap."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.content import Content
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from .style import Cell, header_row, outline_row, overlay


class TopReached(Message):
    """Up was pressed with no row above."""


class OutlineNode[Data]:
    """One row of an ``Outline``, and the rows under it."""

    def __init__(
        self,
        tree: Outline[Data],
        parent: OutlineNode[Data] | None,
        label: Content,
        data: Data | None,
        *,
        expand: bool,
        allow_expand: bool,
        hang: int,
        before: Sequence[Cell] = (),
        after: Sequence[Cell] = (),
    ) -> None:
        """Create a node; use ``add`` or ``add_leaf`` instead.

        Parameters
        ----------
        hang : int
            How many characters of the label wrapped lines are indented by.
        before : Sequence[Cell]
            The row's cells left of the label.
        after : Sequence[Cell]
            The row's cells right of the label.
        """

        self.parent = parent
        self.data = data
        self.before = before
        self.after = after
        self.children: list[OutlineNode[Data]] = []
        # the indent guides, set each time the rows are built.
        self.guides = ""
        self.hang = hang
        self._tree = tree
        self._label = label.split("\n")[0]
        self._expanded = expand
        self._allow_expand = allow_expand

    @property
    def label(self) -> Content:
        """The row's content."""

        return self._label

    @property
    def is_root(self) -> bool:
        """Whether this is the hidden root."""

        return self.parent is None

    @property
    def is_expanded(self) -> bool:
        """Whether the children are shown."""

        return self._expanded

    @property
    def is_collapsed(self) -> bool:
        """Whether the children are hidden."""

        return not self._expanded

    @property
    def allow_expand(self) -> bool:
        """Whether the row has an expand arrow."""

        return self._allow_expand

    @allow_expand.setter
    def allow_expand(self, allow: bool) -> None:
        """Show or drop the expand arrow."""

        self._allow_expand = allow
        self._tree._mark_stale()

    def add(
        self,
        label: Content,
        data: Data | None = None,
        *,
        expand: bool = False,
        hang: int = 0,
        before: Sequence[Cell] = (),
        after: Sequence[Cell] = (),
    ) -> OutlineNode[Data]:
        """Add a child that can be expanded."""

        return self._append(label, data, expand, True, hang, before, after)

    def add_leaf(
        self,
        label: Content,
        data: Data | None = None,
        *,
        hang: int = 0,
        before: Sequence[Cell] = (),
        after: Sequence[Cell] = (),
    ) -> OutlineNode[Data]:
        """Add a child with nothing under it."""

        return self._append(label, data, False, False, hang, before, after)

    def set_label(self, label: Content, *, hang: int | None = None) -> None:
        """Change the row's content."""

        self._label = label.split("\n")[0]
        if hang is not None:
            self.hang = hang
        self._tree._redraw_row(self)

    def expand(self) -> None:
        """Show the children."""

        self._set_expanded(True)
        self._tree._sync_rows()

    def collapse(self) -> None:
        """Hide the children."""

        self._set_expanded(False)
        self._tree._sync_rows()

    def _set_expanded(self, expanded: bool) -> None:
        """Set whether the children are shown, leaving the redraw."""

        self._expanded = expanded
        self._tree._mark_stale()
        message = Outline.NodeExpanded if expanded else Outline.NodeCollapsed
        self._tree.post_message(message(self._tree, self))

    def _append(
        self,
        label: Content,
        data: Data | None,
        expand: bool,
        allow_expand: bool,
        hang: int,
        before: Sequence[Cell],
        after: Sequence[Cell],
    ) -> OutlineNode[Data]:
        """Create a child and put it last."""

        node = OutlineNode(
            self._tree,
            self,
            label,
            data,
            expand=expand,
            allow_expand=allow_expand,
            hang=hang,
            before=before,
            after=after,
        )
        self.children.append(node)
        self._tree._mark_stale()

        return node


class Outline[Data](OptionList):
    """A tree with indent guides, one option per visible row."""

    BINDINGS = [
        Binding("shift+left", "collapse", "Collapse", show=False),
        Binding("shift+right", "expand", "Expand", show=False),
        Binding("shift+up", "cursor_sibling(-1)", "Previous", show=False),
        Binding("shift+down", "cursor_sibling(1)", "Next", show=False),
        Binding("shift+space", "toggle_siblings", "Toggle all", show=False),
    ]

    class NodeMessage(Message):
        def __init__(self, tree: Outline[Any], node: OutlineNode[Any]) -> None:
            super().__init__()
            self.tree = tree
            self.node = node

        @property
        def control(self) -> Outline[Any]:
            """The outline that sent the message."""

            return self.tree

    class NodeHighlighted(NodeMessage):
        pass

    class NodeExpanded(NodeMessage):
        pass

    class NodeCollapsed(NodeMessage):
        pass

    class ColumnsChanged(Message):
        def __init__(
            self, before: Sequence[Cell], after: Sequence[Cell]
        ) -> None:
            super().__init__()
            self.before = before
            self.after = after

    class SubtitleChanged(Message):
        def __init__(self, subtitle: str) -> None:
            super().__init__()
            self.subtitle = subtitle

    def __init__(self, *, id: str | None = None) -> None:
        """Create an empty outline."""

        super().__init__(id=id)
        self.root = self._new_root()
        # the node behind each option, in order.
        self._visible: list[OutlineNode[Data]] = []
        self._stale_rows = False

    @property
    def cursor_line(self) -> int:
        """The index of the cursor's visible row, or -1."""

        self._sync_rows()

        return -1 if self.highlighted is None else self.highlighted

    @cursor_line.setter
    def cursor_line(self, line: int) -> None:
        """Put the cursor on a visible row, clamped to the rows there are."""

        self._sync_rows()
        self.highlighted = line

    @property
    def last_line(self) -> int:
        """The index of the last visible row, or -1 when empty."""

        self._sync_rows()

        return len(self._visible) - 1

    def get_node_at_line(self, line: int) -> OutlineNode[Data] | None:
        """Return the node on a visible row, or None."""

        self._sync_rows()
        if not 0 <= line < len(self._visible):
            return None

        return self._visible[line]

    def move_cursor(self, node: OutlineNode[Data] | None) -> None:
        """Put the cursor on a visible node, or hide it."""

        self._sync_rows()
        if node is None:
            self.highlighted = None
        elif node in self._visible:
            self.highlighted = self._visible.index(node)
            self.scroll_to_highlight()

    def set_columns(
        self, before: Sequence[Cell], after: Sequence[Cell]
    ) -> None:
        """Name the columns beside the label, for the header above."""

        self.post_message(self.ColumnsChanged(before, after))

    def set_subtitle(self, subtitle: str) -> None:
        """Put a note under the pane around the tree."""

        self.post_message(self.SubtitleChanged(subtitle))

    def unselect(self) -> None:
        """Hide the cursor."""

        self.highlighted = None

    def clear(self) -> None:
        """Remove every node."""

        self.highlighted = None
        self.root = self._new_root()
        self._visible = []
        self._mark_stale()

    def watch_highlighted(self, highlighted: int | None) -> None:
        """Scroll to the cursor and say which node it is on."""

        if highlighted is None or highlighted >= len(self._visible):
            return
        self.scroll_to_highlight()
        self.post_message(
            self.NodeHighlighted(self, self._visible[highlighted])
        )

    def render_line(self, y: int) -> Strip:
        """Draw a line, with the cursor's colors over the row's own."""

        strip = super().render_line(y)
        line = self.scroll_offset.y + y
        # `_lines` is private to `OptionList`: the option behind each line.
        if (
            not self.has_focus
            or line >= len(self._lines)
            or self._lines[line][0] != self.highlighted
        ):
            return strip
        style = self.get_visual_style(
            "option-list--option", "option-list--option-highlighted"
        )

        return overlay(strip, style.rich_style)

    def on_resize(self) -> None:
        """Keep the cursor in view once the rows have rewrapped."""

        self.scroll_to_highlight()

    def action_cursor_up(self) -> None:
        """Move up a row, or say the top was reached."""

        line = self.cursor_line
        if line == 0 or self.last_line < 0:
            self.post_message(TopReached())
        else:
            self.cursor_line = self.last_line if line < 0 else line - 1

    def action_cursor_down(self) -> None:
        """Move down a row, stopping at the last."""

        self.cursor_line = self.cursor_line + 1

    def action_select(self) -> None:
        """Open or close the cursor's node."""

        node = self._cursor_node()
        if node is not None:
            self._toggle(node)

    def action_collapse(self) -> None:
        """Close the cursor's node, or move to its parent."""

        node = self._cursor_node()
        if node is None:
            return
        if node.allow_expand and node.is_expanded:
            node.collapse()
        elif node.parent is not None and not node.parent.is_root:
            self.move_cursor(node.parent)

    def action_expand(self) -> None:
        """Open the cursor's node."""

        node = self._cursor_node()
        if node is not None and node.allow_expand and node.is_collapsed:
            node.expand()

    def action_cursor_sibling(self, step: int) -> None:
        """Move to the sibling above or below, or out past the last one."""

        node = self._cursor_node()
        if node is None or node.parent is None:
            return
        target = self._sibling(node, step)
        if target is None:
            target = node.parent if step < 0 else self._sibling(node.parent, 1)
        if target is not None:
            self.move_cursor(target)

    def action_toggle_siblings(self) -> None:
        """Expand the cursor's siblings if all are closed, else close them."""

        node = self._cursor_node()
        if node is None or node.parent is None:
            return
        siblings = node.parent.children
        expand = all(child.is_collapsed for child in siblings)
        for child in siblings:
            if child.allow_expand and child.is_expanded != expand:
                child._set_expanded(expand)
        self._sync_rows()

    # replaces `OptionList`'s private click handler.
    async def _on_click(self, event: events.Click) -> None:
        """Move to the clicked row, or toggle it from its arrow."""

        index = event.style.meta.get("option")
        if index is None:
            return
        # otherwise `OptionList` also selects the row.
        event.prevent_default()
        if not event.style.meta.get("toggle"):
            self.cursor_line = index
        node = self.get_node_at_line(index)
        if node is None:
            return
        if event.style.meta.get("toggle"):
            self._toggle(node)
        else:
            self._row_clicked(node)

    def _row_clicked(self, node: OutlineNode[Data]) -> None:
        """Act on a click away from the arrow; a subclass may override."""

    def _new_root(self) -> OutlineNode[Data]:
        """Return an empty, hidden root."""

        return OutlineNode(
            self,
            None,
            Content(""),
            None,
            expand=True,
            allow_expand=True,
            hang=0,
        )

    def _cursor_node(self) -> OutlineNode[Data] | None:
        """Return the node under the cursor."""

        return self.get_node_at_line(self.cursor_line)

    @staticmethod
    def _sibling(
        node: OutlineNode[Data], step: int
    ) -> OutlineNode[Data] | None:
        """Return the node beside another under the same parent."""

        if node.parent is None:
            return None
        siblings = node.parent.children
        index = siblings.index(node) + step

        return siblings[index] if 0 <= index < len(siblings) else None

    @staticmethod
    def _toggle(node: OutlineNode[Data]) -> None:
        """Flip a node that can be expanded."""

        if not node.allow_expand:
            return
        if node.is_expanded:
            node.collapse()
        else:
            node.expand()

    def _mark_stale(self) -> None:
        """Note that the options no longer match the nodes."""

        if not self._stale_rows:
            self._stale_rows = True
            # many nodes are added at once, so the rows are built after.
            self.call_later(self._sync_rows)

    def _sync_rows(self) -> None:
        """Rebuild the options from the nodes, keeping the cursor's node."""

        if not self._stale_rows:
            return
        self._stale_rows = False
        previous = None
        if self.highlighted is not None and self._visible:
            previous = self._visible[self.highlighted]
        scroll = self.scroll_y
        self._visible = []
        options: list[Option] = []
        self._walk(self.root, "", options)

        # a node now hidden hands the cursor to the nearest one still shown.
        node = previous
        while node is not None and node not in self._visible:
            node = node.parent
        with self.prevent(Outline.NodeHighlighted):
            self.clear_options()
            self.add_options(options)
            if node is not None:
                self.highlighted = self._visible.index(node)
        self.scroll_to(y=scroll, animate=False, force=True, immediate=True)
        self.scroll_to_highlight()
        if node is not None and node is not previous:
            self.post_message(self.NodeHighlighted(self, node))

    def _walk(
        self,
        parent: OutlineNode[Data],
        guides: str,
        options: list[Option],
    ) -> None:
        """Add the rows under a node, with their indent guides."""

        for index, node in enumerate(parent.children):
            last = index == len(parent.children) - 1
            own = below = ""
            if not parent.is_root:
                own = guides + ("└─" if last else "├─")
                below = guides + ("  " if last else "│ ")
            node.guides = own
            self._visible.append(node)
            options.append(self._option(node))
            if node.is_expanded:
                self._walk(node, below, options)

    @staticmethod
    def _option(node: OutlineNode[Data]) -> Option:
        """Return a node's row: guides, arrow, and label."""

        arrow = "  "
        if node.allow_expand:
            arrow = "▾ " if node.is_expanded else "▸ "

        row = outline_row(
            node.guides,
            arrow,
            node.label,
            hang=node.hang,
            toggle=node.allow_expand,
            before=node.before,
            after=node.after,
        )

        return Option(row)

    def _redraw_row(self, node: OutlineNode[Data]) -> None:
        """Draw one node's row again, if it is shown."""

        # a rebuild still to come draws every row, this one included.
        if self._stale_rows:
            self._sync_rows()
        elif node in self._visible:
            self.replace_option_prompt_at_index(
                self._visible.index(node), self._option(node).prompt
            )


class TreePane(Vertical):
    """A tree in a bordered pane, under a header that doesn't scroll."""

    # not focusable itself, so it has to say that zoom may take it.
    ALLOW_MAXIMIZE = True

    def __init__(
        self, tree: Outline[Any], *above: Widget, id: str | None = None
    ) -> None:
        """Wrap a tree, with any ``above`` widgets over its header."""

        super().__init__(id=id)
        self._tree = tree
        self._above = above
        self._header = Static(classes="tree-header")

    def compose(self) -> ComposeResult:
        yield from self._above
        yield self._header
        yield self._tree

    def on_outline_subtitle_changed(
        self, event: Outline.SubtitleChanged
    ) -> None:
        event.stop()
        self.border_subtitle = event.subtitle

    def on_outline_columns_changed(
        self, event: Outline.ColumnsChanged
    ) -> None:
        event.stop()
        self._header.update(header_row("Task", event.before, event.after))


def framed(widget: Widget) -> Widget:
    """Return the pane holding a tree's header and border, or the widget."""

    if isinstance(widget.parent, TreePane):
        return widget.parent

    return widget
