"""The list tree: lists nested by name, saved views, and a new-list row."""

from collections.abc import Iterable
from typing import Literal, NamedTuple

from textual.binding import Binding
from textual.content import Content
from textual.message import Message
from textual.widgets import Tree
from textual.widgets.tree import TreeNode

from ..hierarchy import ancestor_chain
from ..models.attributes import Color
from .outline import TopReached
from .style import list_label, rich_text


class Target(NamedTuple):
    kind: Literal["list", "view", "new"]
    name: str


_NEW_LIST = Target("new", "")


class Sidebar(Tree[Target]):
    """Lists nested by dotted name, the saved views, and a new-list row."""

    BINDINGS = [
        Binding("j", "cursor_down", "Down", show=False),
        Binding("k", "cursor_up", "Up", show=False),
        Binding("shift+left", "collapse", "Collapse", show=False),
        Binding("shift+right", "expand", "Expand", show=False),
        Binding("e", "edit_list", "Edit"),
    ]

    class ListSelected(Message):
        def __init__(self, name: str, activate: bool = False) -> None:
            super().__init__()
            self.name = name
            self.activate = activate

    class ViewSelected(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    class EditRequested(Message):
        def __init__(self, name: str) -> None:
            super().__init__()
            self.name = name

    class NewListRequested(Message):
        pass

    def __init__(self, *, id: str | None = None) -> None:
        super().__init__("lists", id=id)
        self.set_reactive(Tree.show_root, False)
        self.set_reactive(Tree.guide_depth, 3)
        self.border_title = "Lists"
        self._targets: dict[Target, TreeNode[Target]] = {}

    def load(
        self,
        entries: Iterable[tuple[str, Color | None]],
        view_names: Iterable[str],
        default_name: str | None = None,
    ) -> None:
        """Rebuild the tree, keeping the cursor on what it was on."""

        selected = self.selected_target()
        self.unselect()
        self.clear()
        self._targets = {}

        colors = dict(entries)
        for name in sorted(colors):
            parent = self.root
            for part in [*ancestor_chain(name), name]:
                target = Target("list", part)
                if target not in self._targets:
                    leaf = part.rsplit(".", 1)[-1]
                    label = list_label(
                        leaf, colors.get(part), bold=part == default_name
                    )
                    self._targets[target] = parent.add(
                        rich_text(label), target, expand=True
                    )
                parent = self._targets[target]

        views = sorted(view_names)
        if views:
            self.root.add_leaf(rich_text(Content.styled("─ views ─", "dim")))
        for view in views:
            target = Target("view", view)
            self._targets[target] = self.root.add_leaf(
                rich_text(Content.styled(f"@{view}", "italic")), target
            )
        self._targets[_NEW_LIST] = self.root.add_leaf(
            rich_text(Content.styled("+ New list", "italic")), _NEW_LIST
        )

        for node in self._targets.values():
            if not node.children:
                node.allow_expand = False

        if selected is not None:
            self.select_target(selected, quiet=True)

    def list_names(self) -> list[str]:
        """Return the names of the lists last loaded, sorted."""

        return sorted(
            target.name for target in self._targets if target.kind == "list"
        )

    def selected_target(self) -> Target | None:
        """Return what the cursor is on, or None."""

        if self.cursor_line < 0:
            return None
        node = self.get_node_at_line(self.cursor_line)

        return node.data if node is not None else None

    def select_target(self, target: Target, *, quiet: bool = False) -> bool:
        """Move the cursor to a row; quiet skips the highlight."""

        node = self._targets.get(target)
        if node is None:
            return False
        parent = node.parent
        while parent is not None and not parent.is_root:
            parent.expand()
            parent = parent.parent
        # builds the lines, which gives each node its row.
        self.get_node_at_line(0)
        # a programmatic move must not start the open-list timer; the cursor
        # watcher posts the highlight synchronously, so it is dropped here.
        muted: tuple[type[Message], ...] = (
            (Tree.NodeHighlighted,) if quiet else ()
        )
        with self.prevent(*muted):
            self.move_cursor(node)

        return True

    def on_tree_node_highlighted(
        self, event: Tree.NodeHighlighted[Target]
    ) -> None:
        event.stop()
        target = event.node.data
        if target is not None and target.kind == "list":
            self.post_message(self.ListSelected(target.name))

    def on_tree_node_selected(self, event: Tree.NodeSelected[Target]) -> None:
        event.stop()
        target = event.node.data
        if target is None:
            return
        if target.kind == "list":
            self.post_message(self.ListSelected(target.name, activate=True))
        elif target.kind == "view":
            self.post_message(self.ViewSelected(target.name))
        else:
            self.post_message(self.NewListRequested())

    def action_edit_list(self) -> None:
        target = self.selected_target()
        if target is not None and target.kind == "list":
            self.post_message(self.EditRequested(target.name))

    def action_cursor_up(self) -> None:
        """Move up a row, or say the top was reached."""

        if self.cursor_line == 0 or self.last_line < 0:
            self.post_message(TopReached())
        else:
            super().action_cursor_up()

    def action_collapse(self) -> None:
        node = self._cursor()
        if node is None:
            return
        if node.allow_expand and node.is_expanded:
            node.collapse()
        elif node.parent is not None and not node.parent.is_root:
            self.move_cursor(node.parent)

    def action_expand(self) -> None:
        node = self._cursor()
        if node is not None and node.allow_expand and node.is_collapsed:
            node.expand()

    def _cursor(self) -> TreeNode[Target] | None:
        if self.cursor_line < 0:
            return None

        return self.get_node_at_line(self.cursor_line)
