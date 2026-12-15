"""The list trees and the list-name tree."""

from rich.console import Group, RenderableType
from rich.text import Text
from rich.tree import Tree

from ...hierarchy import ancestor_chain
from ...models.attributes import Color
from ...models.lists import TaskliList
from .cells import label
from .console import print_out
from .items import build_items


def _split_trees(lists: list[TaskliList]) -> list[list[TaskliList]]:
    """Group lists under their topmost ancestor present, ancestors first."""

    by_name = {task_list.name: task_list for task_list in lists}
    roots = [name.split(".")[0] for name in by_name]

    trees: dict[str, list[TaskliList]] = {}
    for name in sorted(
        by_name, key=lambda name: (roots.index(name.split(".")[0]), name)
    ):
        # a list with no ancestor present heads its own tree.
        chain = [*ancestor_chain(name), name]
        head = next(n for n in chain if n in by_name)
        trees.setdefault(head, []).append(by_name[name])

    return list(trees.values())


def build_list_tree(
    lists: list[TaskliList],
    delimiter: str = ".",
) -> Group:
    """Build item tables nested in parent-indented trees, one per head."""

    head_nodes: list[Tree] = []
    for head, *sublists in _split_trees(lists):
        head_node = Tree(
            build_items(head.display_name(delimiter), head.items, head.color)
        )
        nodes: dict[str, Tree] = {head.name: head_node}

        for sublist in sublists:
            parent_name = sublist.name.rsplit(".", 1)[0]
            parent = nodes.get(parent_name, head_node)
            sub_name = sublist.name.rsplit(".", 1)[-1]
            node = parent.add(
                build_items(sub_name, sublist.items, sublist.color)
            )
            nodes[sublist.name] = node

        head_nodes.append(head_node)

    return Group(*head_nodes)


def render_list_tree(
    lists: list[TaskliList],
    delimiter: str = ".",
) -> None:
    """Print item tables nested in parent-indented trees."""

    print_out(build_list_tree(lists, delimiter))

    return None


def build_list_names(
    entries: list[tuple[str, Color | None]],
    default_name: str | None = None,
) -> RenderableType:
    """Build list names as a parent-indented tree."""

    if not entries:
        return Text("no lists yet.", style="dim")

    colors = dict(entries)

    # create a tree for each root of a list.
    roots: dict[str, Tree] = {}
    nodes: dict[str, Tree] = {}

    for name in sorted(colors):
        parent = None
        chain = [*ancestor_chain(name), name]
        for i in chain:
            if i in nodes:
                parent = nodes[i]
                continue

            node_bold = i == default_name

            if parent is None:
                node = Tree(label(i, colors.get(i), bold=node_bold))
                roots[i] = node
            else:
                leaf = i.rsplit(".", 1)[-1]
                node = parent.add(label(leaf, colors.get(i), bold=node_bold))

            nodes[i] = node
            parent = node

    return Group(*roots.values())


def render_list_names(
    entries: list[tuple[str, Color | None]],
    default_name: str | None = None,
) -> None:
    """Print list names as a parent-indented tree."""

    print_out(build_list_names(entries, default_name))

    return None
