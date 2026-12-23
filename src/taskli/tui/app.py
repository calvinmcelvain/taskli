"""The Textual app: tabs, polling for outside changes, and toasts."""

from collections.abc import Callable, Sequence
from contextlib import suppress
from functools import partial
from typing import Any

from textual import events
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.command import CommandPalette
from textual.notifications import SeverityLevel
from textual.screen import Screen
from textual.theme import ThemeProvider
from textual.widget import Widget
from textual.widgets import Footer, Tab, TabbedContent, TabPane, Tabs

from ..commands.result import CommandResult
from ..commands.session import display_settings, storage_signature
from ..exceptions import StaleItemError, TaskliError
from . import actions, palette
from .agenda import AgendaTab
from .done import DoneTab
from .fields import caret_offset
from .forms import HelpScreen
from .jump import JumpScreen
from .outline import TopReached, framed
from .search import SearchTab
from .state import ViewSpec
from .tasks import TasksTab
from .trash import TrashTab

type AnyTab = TasksTab | AgendaTab | DoneTab | TrashTab | SearchTab

_TOAST_TITLES: dict[SeverityLevel, str] = {
    "information": "✓ Done",
    "warning": "! Warning",
    "error": "✗ Error",
}
# terminal sequences: show as a blinking bar, hide, and the default shape.
_SHOW_BAR = "\x1b[?25h\x1b[5 q"
_HIDE_CURSOR = "\x1b[?25l"
_DEFAULT_SHAPE = "\x1b[0 q"


class ThemeCommands(ThemeProvider):
    """Textual's theme list, saving the theme picked."""

    @property
    def commands(self) -> list[tuple[str, Callable[[], None]]]:
        app = self.app
        assert isinstance(app, TaskliApp)

        return [
            (name, partial(app.pick_theme, name))
            for name, _ in super().commands
        ]


class TaskliApp(App[int]):
    """The terminal UI: Tasks, Agenda, Done, Trash, and search tabs."""

    TITLE = "taskli"
    ENABLE_COMMAND_PALETTE = False
    POLL_SECONDS = 1.0

    CSS_PATH = "_css/app.tcss"

    tasks_tab: TasksTab
    agenda_tab: AgendaTab
    done_tab: DoneTab
    trash_tab: TrashTab
    search_tab: SearchTab

    BINDINGS = [
        # priority, to win over the screen's focus keys and the tab bar's
        # hidden arrows; `check_action` turns them off elsewhere.
        Binding("tab", "next_pane", "Next pane", show=False, priority=True),
        Binding(
            "shift+tab", "cycle_tab", "Next tab", show=False, priority=True
        ),
        Binding("left", "switch_tab(-1)", "Previous tab", priority=True),
        Binding("right", "switch_tab(1)", "Next tab", priority=True),
        # priority, to win over the text fields' own ctrl+f.
        Binding("ctrl+f", "search", "Search", show=False, priority=True),
        Binding("enter", "enter_tab", "Open"),
        Binding("down,space", "enter_tab", "Open", show=False),
        # the first one that is allowed runs.
        Binding("escape", "clear_view", "Clear"),
        Binding("escape", "quit", "Quit", show=False),
        Binding("ctrl+z", "undo", "Undo", show=False),
        Binding("z", "toggle_zoom", "Zoom", show=False),
        Binding("b", "toggle_sidebar", "Sidebar", show=False),
        Binding("t", "change_theme", "Theme", show=False),
        Binding("ctrl+p", "open_palette", "Command palette", show=False),
        Binding("ctrl+o", "jump", "Jump mode", show=False),
        Binding("h", "help", "Help"),
        Binding("q", "quit", "Quit"),
    ]

    def __init__(
        self,
        initial_list: str | None,
        resolve_view: Callable[[str], ViewSpec],
    ) -> None:
        super().__init__()
        self.initial_list = initial_list
        self.resolve_view = resolve_view
        self._snapshot: dict[str, tuple[int, int]] = {}
        # where the last reload failed, so a repeat isn't toasted again.
        self._failed_at: dict[str, tuple[int, int]] | None = None
        # tabs that are hidden and haven't read the last change yet.
        self._stale: set[str] = set()
        # the tab that leaving the search page goes back to.
        self._before_search = "tasks"
        # set on unmount, so no later frame shows the bar again.
        self._cursor_released = False
        # resolved, since TEXTUAL_THEME may hold a list or an unknown name.
        self._default_theme = self.current_theme.name
        # the saved name already warned about, so it isn't toasted again.
        self._unknown_theme: str | None = None

    def _display(self, screen: Screen[Any], renderable: Any) -> None:
        """Draw a frame, then put the terminal cursor on the caret."""

        driver = self._driver
        # the cases where `App._display` writes nothing.
        if (
            renderable is None
            or self._batch_count
            or not self._running
            or self._closed
            or self.is_headless
            or driver is None
            or self._cursor_released
            or not self._screen_stack
        ):
            super()._display(screen, renderable)
            return None

        caret = caret_offset(self.screen)
        if caret is not None:
            # the frame ends by moving the terminal cursor here.
            self.cursor_position = caret
        super()._display(screen, renderable)
        driver.write(_HIDE_CURSOR if caret is None else _SHOW_BAR)
        driver.flush()

        return None

    def on_unmount(self) -> None:
        self._cursor_released = True
        if self._driver is not None and not self.is_headless:
            self._driver.write(_DEFAULT_SHAPE)
            self._driver.flush()

    def compose(self) -> ComposeResult:
        # before the tabs mount and read, so a write after this is polled.
        self._snapshot = storage_signature()
        self.tasks_tab = TasksTab(
            self.initial_list, self.resolve_view, id="tasks-tab"
        )
        self.agenda_tab = AgendaTab(id="agenda-tab")
        self.done_tab = DoneTab(id="done-tab")
        self.trash_tab = TrashTab(id="trash-tab")
        self.search_tab = SearchTab(id="search-tab")
        with TabbedContent(initial="tasks"):
            with TabPane("Tasks", id="tasks"):
                yield self.tasks_tab
            with TabPane("Agenda", id="agenda"):
                yield self.agenda_tab
            with TabPane("Done", id="done"):
                yield self.done_tab
            with TabPane("Trash", id="trash"):
                yield self.trash_tab
            # last, and docked right by the stylesheet.
            with TabPane("🔍", id="search"):
                yield self.search_tab
        yield Footer(compact=True)

    def on_mount(self) -> None:
        # the Tasks tab reads the config too, and reports the error.
        with suppress(TaskliError):
            self._apply_theme()
        self.call_after_refresh(self._accept_first_read)
        self.set_interval(self.POLL_SECONDS, self.poll)

    def _accept_first_read(self) -> None:
        current = storage_signature()
        # the first read can create the default list; other changes stay
        # different from the snapshot, so the next poll reloads.
        before = self._snapshot
        if all(current.get(name) == sig for name, sig in before.items()):
            self._snapshot = current

    def poll(self) -> None:
        """Reload when a storage file changed, unless a form is open."""

        # shutdown removes the widgets before it stops the timers.
        if not self.is_running or len(self.screen_stack) > 1:
            return
        current = storage_signature()
        if current == self._snapshot:
            return
        self.reload_visible()

    def reload_visible(self) -> None:
        """Read the visible tab again; hidden tabs read when shown."""

        # taken before the reads, so a write made during them (an outside
        # one, or a prune) differs from it and the next poll reloads again.
        before = storage_signature()
        tabs = self._tabs()
        active = self.screen_stack[0].query_one(TabbedContent).active
        self._stale.update(tabs)
        try:
            self._apply_theme()
            if active in tabs:
                tabs[active].reload()
                self._stale.discard(active)
        except TaskliError as error:
            # the snapshot stays, so the next poll tries again.
            if before != self._failed_at:
                self.show_error(error)
                self._failed_at = before

            return
        self._failed_at = None
        self._snapshot = before

    def _apply_theme(self) -> None:
        """Set the saved theme, or the default for none or an unknown one."""

        name = display_settings().theme
        unknown = None
        if name is not None and name not in self.available_themes:
            unknown, name = name, None
        if unknown is not None and unknown != self._unknown_theme:
            self.notify(
                f"unknown theme '{unknown}', using the default",
                severity="warning",
                markup=False,
            )
        self._unknown_theme = unknown
        self.theme = name or self._default_theme

    def pick_theme(self, name: str) -> None:
        """Save a picked theme; reading it back applies it."""

        self.run_command(partial(actions.set_theme, name))

    def search_themes(self) -> None:
        """Show the theme picker, which saves what is picked."""

        self.push_screen(
            CommandPalette(
                providers=[ThemeCommands],
                placeholder="Search for themes…",
            )
        )

    def notify(
        self,
        message: str,
        *,
        title: str = "",
        severity: SeverityLevel = "information",
        timeout: float | None = None,
        markup: bool = True,
    ) -> None:
        """Show a toast, titled by its severity unless a title is given."""

        super().notify(
            message,
            title=title or _TOAST_TITLES[severity],
            severity=severity,
            timeout=timeout,
            markup=markup,
        )

    def show_result(self, result: CommandResult) -> None:
        """Show a command's changes, warnings, and messages as toasts."""

        severity: SeverityLevel = (
            "error" if result.exit_code else "information"
        )
        for change in result.changes:
            lines = [change.summary, *(f"  {note}" for note in change.notes)]
            self.notify("\n".join(lines), severity=severity, markup=False)
        for warning in result.warnings:
            self.notify(warning, severity="warning", markup=False)
        for message in result.messages:
            self.notify(message, severity=severity, markup=False)

    def show_error(self, error: TaskliError) -> None:
        """Show a failed command as an error toast."""

        self.notify(str(error), severity="error", markup=False)

    def run_command(
        self, run: Callable[[], CommandResult]
    ) -> CommandResult | None:
        """Run a command, show what it did, and read the visible tab."""

        try:
            result = run()
        except StaleItemError as error:
            self.show_error(error)
            self.reload_visible()

            return None
        except TaskliError as error:
            self.show_error(error)

            return None
        self.finish(result)

        return result

    def run_commands(
        self, runs: Sequence[Callable[[], CommandResult]]
    ) -> None:
        """Run commands in order, show each result, and read the tab once."""

        try:
            for run in runs:
                self.show_result(run())
        except TaskliError as error:
            self.show_error(error)
        self.reload_visible()

    def list_names(self) -> list[str]:
        """Return the list names the sidebar last loaded."""

        return self.tasks_tab.sidebar.list_names()

    def finish(self, result: CommandResult) -> None:
        """Show a command's result, then read the visible tab."""

        self.show_result(result)
        self.reload_visible()

    def on_tasks_tab_agenda_requested(
        self, event: TasksTab.AgendaRequested
    ) -> None:
        event.stop()
        self.agenda_tab.window = event.window
        self.action_show_tab("agenda")

    def on_agenda_tab_item_requested(
        self, event: AgendaTab.ItemRequested
    ) -> None:
        event.stop()
        self._open_item(event.list_name, event.item_id)

    def on_done_tab_item_requested(self, event: DoneTab.ItemRequested) -> None:
        event.stop()
        self._open_item(event.list_name, event.item_id)

    def on_search_tab_item_requested(
        self, event: SearchTab.ItemRequested
    ) -> None:
        event.stop()
        # a zoomed result would hide the task.
        self.screen.minimize()
        self._open_item(event.list_name, event.item_id)

    def on_search_tab_close_requested(
        self, event: SearchTab.CloseRequested
    ) -> None:
        event.stop()
        # the command palette can leave from a zoomed pane.
        self.screen.minimize()
        self.action_show_tab(self._before_search)

    def on_tasks_tab_search_requested(
        self, event: TasksTab.SearchRequested
    ) -> None:
        event.stop()
        # before opening, so that it is the new text that gets selected.
        self.search_tab.search(event.text)
        self.action_search()

    def on_click(self, event: events.Click) -> None:
        tabbed = self.screen.query(TabbedContent)
        if tabbed and event.widget is tabbed.first().get_tab("search"):
            # after the tab bar has taken the focus for the click.
            self.call_after_refresh(self.action_search)

    def _open_item(self, list_name: str, item_id: str) -> None:
        """Show a task in its list on the Tasks tab."""

        tab = self._show_tasks_tab()
        tab.open_list(list_name)
        if tab.task_tree.select_item(list_name, item_id):
            tab.task_tree.focus()
        else:
            self.notify(
                "that task isn't shown in its list",
                severity="warning",
                markup=False,
            )

    def _open_list(self, name: str) -> None:
        """Show a list on the Tasks tab, with its tasks focused."""

        # a zoomed pane would hide the list.
        self.screen.minimize()
        tab = self._show_tasks_tab()
        tab.open_list(name)
        tab.task_tree.focus()

    def _show_tasks_tab(self) -> TasksTab:
        """Switch to the Tasks tab, ready to open a list."""

        tab = self.tasks_tab
        self.action_show_tab("tasks")
        # opening the list reads it, so the tab's activation reload would
        # only read it twice and move the cursor off an item.
        if "tasks" in self._stale:
            try:
                tab.reload_lists()
                self._stale.discard("tasks")
            except TaskliError as error:
                self.show_error(error)

        return tab

    def on_tabbed_content_tab_activated(
        self, event: TabbedContent.TabActivated
    ) -> None:
        event.stop()
        pane_id = event.pane.id or ""
        tab = self._tabs().get(pane_id)
        # switching from the tab bar moves no focus, which the footer needs.
        self.refresh_bindings()
        if tab is None:
            return
        if tab is not self.search_tab:
            self._before_search = pane_id
        if not isinstance(tab, TasksTab) or pane_id in self._stale:
            try:
                tab.reload()
                self._stale.discard(pane_id)
            except TaskliError as error:
                self.show_error(error)
        self.call_after_refresh(self._focus_tab, tab)

    def _tabs(self) -> dict[str, AnyTab]:
        return {
            "tasks": self.tasks_tab,
            "agenda": self.agenda_tab,
            "done": self.done_tab,
            "trash": self.trash_tab,
            "search": self.search_tab,
        }

    def _focus_tab(self, tab: AnyTab) -> None:
        """Focus a tab's entry pane, unless focus is in it or on the bar."""

        focused = self.focused
        if isinstance(focused, Tabs):
            return
        if focused is not None and tab in focused.ancestors_with_self:
            return
        tab.entry_pane.focus()

    def _active_tab(self) -> AnyTab | None:
        tabbed = self.screen_stack[0].query(TabbedContent)

        return self._tabs().get(tabbed.first().active) if tabbed else None

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        """Turn off the keys that don't apply to what has focus."""

        if action in (
            "next_pane",
            "cycle_tab",
            "help",
            "change_theme",
            "open_palette",
            "search",
        ):
            # in a popup, tab and shift+tab move between its fields.
            return len(self.screen_stack) == 1
        if action == "jump":
            # a zoomed pane hides the other targets.
            unzoomed = self.screen.maximized is None

            return len(self.screen_stack) == 1 and unzoomed
        if action in ("switch_tab", "enter_tab"):
            return isinstance(self.focused, Tabs)
        if action == "toggle_zoom":
            return not isinstance(self.focused, Tabs)
        if action == "clear_view":
            tab = self._active_tab()
            return tab is not None and tab.clearable
        if action == "undo":
            # the Done tab is read-only.
            return not isinstance(self._active_tab(), DoneTab)

        return True

    def on_top_reached(self, event: TopReached) -> None:
        event.stop()
        # a zoomed pane hides the tab bar.
        if self.screen.maximized is None:
            self.screen.query_one(Tabs).focus()

    def action_next_pane(self) -> None:
        self.screen.focus_next("TabPane *")
        # the quick filter isn't a pane, so tab goes on past it.
        if self.focused is self.tasks_tab.query_field:
            self.screen.focus_next("TabPane *")

    def action_cycle_tab(self) -> None:
        active = self.screen.query_one(TabbedContent).active
        if active == "search":
            self.action_show_tab(self._before_search)

            return
        # the search page isn't part of the cycle.
        ids = [tab_id for tab_id in self._tabs() if tab_id != "search"]
        self.action_show_tab(ids[(ids.index(active) + 1) % len(ids)])

    def action_search(self) -> None:
        # a zoomed pane would hide the page.
        self.screen.minimize()
        self.action_show_tab("search")
        field = self.search_tab.query_field
        field.focus()
        # focusing selects too, but not a field that already has the focus.
        field.action_select_all()

    def action_switch_tab(self, step: int) -> None:
        tabs = self.screen.query_one(Tabs)
        if step > 0:
            tabs.action_next_tab()
        else:
            tabs.action_previous_tab()

    def action_enter_tab(self) -> None:
        tab = self._active_tab()
        if tab is not None:
            tab.entry_pane.focus()

    def action_clear_view(self) -> None:
        tab = self._active_tab()
        if tab is not None:
            tab.clear_view()

    def action_show_tab(self, tab_id: str) -> None:
        screen = self.screen_stack[0]
        tabbed = screen.query_one(TabbedContent)
        if tabbed.active != tab_id and not isinstance(screen.focused, Tabs):
            # a focused widget in the pane being hidden would make the
            # tabs switch straight back to it.
            screen.set_focus(None)
        tabbed.active = tab_id

    def action_help(self) -> None:
        self.push_screen(HelpScreen())

    def action_open_palette(self) -> None:
        # a hidden Tasks tab holds old list names; it stays stale, since its
        # tasks aren't read here.
        if "tasks" in self._stale:
            try:
                self.tasks_tab.reload_lists()
            except TaskliError as error:
                self.show_error(error)
        # read before the push, which leaves this screen's focus behind.
        commands = [
            *palette.action_commands(self, self.screen.active_bindings),
            *palette.list_commands(
                self.list_names(), self.tasks_tab.delimiter, self._open_list
            ),
        ]
        provider = palette.Commands(self.screen, commands)
        # typed for classes, though Textual takes an instance.
        self.push_screen(
            CommandPalette(providers=[provider])  # type: ignore[list-item]
        )

    def action_jump(self) -> None:
        tabbed = self.screen.query_one(TabbedContent)
        tab_ids = {tabbed.get_tab(tab_id): tab_id for tab_id in self._tabs()}
        active = self._tabs()[tabbed.active]
        panes = [pane for pane in active.jump_panes if pane.display]
        self.push_screen(
            JumpScreen(list(tab_ids), panes), partial(self._jump_to, tab_ids)
        )

    def _jump_to(self, tab_ids: dict[Tab, str], target: Widget | None) -> None:
        """Focus the picked pane, or show the picked tab and focus it."""

        if target is None:
            return
        if isinstance(target, Tab):
            tab_id = tab_ids[target]
            self.action_show_tab(tab_id)
            target = self._tabs()[tab_id].entry_pane
        target.focus()

    def action_undo(self) -> None:
        self.run_command(actions.undo)

    def action_toggle_zoom(self) -> None:
        if self.screen.maximized is not None:
            self.screen.minimize()
        elif self.focused is not None:
            self.screen.maximize(framed(self.focused), container=False)

    def action_toggle_sidebar(self) -> None:
        self.tasks_tab.toggle_sidebar()


def run(
    initial_list: str | None, resolve_view: Callable[[str], ViewSpec]
) -> int:
    """Run the terminal UI and return its exit code."""

    return TaskliApp(initial_list, resolve_view).run() or 0
