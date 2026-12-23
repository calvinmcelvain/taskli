"""The command palette's commands: the bound actions and the lists."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from functools import partial
from typing import Any

from textual.app import App
from textual.binding import ActiveBinding
from textual.command import (
    DiscoveryHit,
    Hit,
    Hits,
    SimpleCommand,
    SimpleProvider,
)
from textual.content import Content
from textual.screen import Screen

from ..models.fuzzy import fuzzy_score

TITLES: dict[str, str] = {
    "add_task": "Add",
    "filter_tasks": "Filter",
    "quick_filter": "Quick filter",
    "close_filter": "Close quick filter",
    "search": "Search every list",
    "close_search": "Leave search",
    "mark_status('done')": "Done",
    "mark_status('in_progress')": "In progress",
    "mark_status('undone')": "Undone",
    "mark_status('remove')": "Remove",
    "edit_task": "Edit",
    "move_tasks": "Move",
    "indent_task": "Indent",
    "outdent_task": "Outdent",
    "reorder_task(-1)": "Move up",
    "reorder_task(1)": "Move down",
    "mark": "Mark",
    "toggle_done": "Toggle done",
    "toggle_planned": "Toggle planned",
    "new_list": "New list",
    "edit_list": "Edit list",
    "restore": "Restore",
    "go_to_task": "Go to task",
    "clear_view": "Clear",
    "jump": "Jump mode",
    "undo": "Undo",
    "toggle_zoom": "Zoom",
    "toggle_sidebar": "Sidebar",
    "change_theme": "Theme",
    "help": "Help",
    "quit": "Quit",
}

# moving around, which only makes sense as a key.
KEY_ONLY: frozenset[str] = frozenset(
    {
        "move_pane(-1)",
        "move_pane(1)",
        "next_pane",
        "cycle_tab",
        "switch_tab(-1)",
        "switch_tab(1)",
        "enter_tab",
        "cursor_up",
        "cursor_down",
        "cursor_sibling(-1)",
        "cursor_sibling(1)",
        "collapse",
        "expand",
        "toggle_siblings",
        "select",
        "open_palette",
    }
)


def action_commands(
    app: App[Any], bindings: Mapping[str, ActiveBinding]
) -> list[SimpleCommand]:
    """Build a command for each enabled binding that has a title."""

    found: dict[str, tuple[str, ActiveBinding]] = {}
    for active in bindings.values():
        action = active.binding.action
        if not active.enabled or action not in TITLES:
            continue
        key = app.get_key_display(active.binding)
        # several keys can run one action: show the shortest.
        if action not in found or len(key) < len(found[action][0]):
            found[action] = (key, active)

    return [
        SimpleCommand(
            TITLES[action],
            partial(app.run_action, action, active.node),
            key,
        )
        for action, (key, active) in found.items()
    ]


def list_commands(
    names: Iterable[str], delimiter: str, open_list: Callable[[str], None]
) -> list[SimpleCommand]:
    """Build a command that opens each list."""

    return [
        SimpleCommand(
            name.replace(".", delimiter), partial(open_list, name), "List"
        )
        for name in names
    ]


class Commands(SimpleProvider):
    """Search the given commands, showing their names as plain text."""

    def __init__(
        self, screen: Screen[Any], commands: Sequence[SimpleCommand]
    ) -> None:
        super().__init__(screen, list(commands))
        # the base class keeps its copy private.
        self._offered = tuple(commands)

    async def search(self, query: str) -> Hits:
        for name, callback, help_text in self._offered:
            score = fuzzy_score(query, name, None)
            if score is not None:
                yield Hit(
                    score,
                    Content(name),
                    callback,
                    text=name,
                    help=help_text,
                )

    async def discover(self) -> Hits:
        # the default reads a str prompt as markup.
        for name, callback, help_text in self._offered:
            yield DiscoveryHit(
                Content(name), callback, text=name, help=help_text
            )
