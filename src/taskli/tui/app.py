"""The Textual app: tabs, polling for outside changes, and toasts."""

from collections.abc import Callable, Sequence

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.notifications import SeverityLevel
from textual.widgets import Footer, TabbedContent, TabPane, Tabs

from ..commands.result import CommandResult
from ..commands.session import storage_signature
from ..exceptions import StaleItemError, TaskliError
from . import actions
from .agenda import AgendaTab
from .state import ViewSpec
from .tasks import TasksTab
from .trash import TrashTab


class TaskliApp(App[int]):
    """The terminal UI: Tasks, Agenda, and Trash tabs."""

    TITLE = "taskli"
    ENABLE_COMMAND_PALETTE = False
    POLL_SECONDS = 1.0

    CSS_PATH = "_css/app.tcss"

    tasks_tab: TasksTab
    agenda_tab: AgendaTab
    trash_tab: TrashTab

    BINDINGS = [
        Binding("1", "show_tab('tasks')", "Tasks"),
        Binding("2", "show_tab('agenda')", "Agenda"),
        Binding("3", "show_tab('trash')", "Trash"),
        Binding("ctrl+z", "undo", "Undo"),
        Binding("z", "toggle_zoom", "Zoom"),
        Binding("b", "toggle_sidebar", "Sidebar"),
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

    def compose(self) -> ComposeResult:
        # before the tabs mount and read, so a write after this is polled.
        self._snapshot = storage_signature()
        self.tasks_tab = TasksTab(
            self.initial_list, self.resolve_view, id="tasks-tab"
        )
        self.agenda_tab = AgendaTab(id="agenda-tab")
        self.trash_tab = TrashTab(id="trash-tab")
        with TabbedContent(initial="tasks"):
            with TabPane("Tasks", id="tasks"):
                yield self.tasks_tab
            with TabPane("Agenda", id="agenda"):
                yield self.agenda_tab
            with TabPane("Trash", id="trash"):
                yield self.trash_tab
        yield Footer()

    def on_mount(self) -> None:
        # the tab bar stays out of the pane focus order.
        for tabs in self.query(Tabs):
            tabs.can_focus = False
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

        if len(self.screen_stack) > 1:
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
        tab = self.tasks_tab
        self.action_show_tab("tasks")
        # opening the list reads it, so the tab's activation reload would
        # only read it twice and move the cursor off the item.
        if "tasks" in self._stale:
            try:
                tab.reload_lists()
                self._stale.discard("tasks")
            except TaskliError as error:
                self.show_error(error)
        tab.open_list(event.list_name)
        if tab.task_tree.select_item(event.list_name, event.item_id):
            tab.task_tree.focus()
        else:
            self.notify(
                "that task isn't shown in its list",
                severity="warning",
                markup=False,
            )

    def on_tabbed_content_tab_activated(
        self, event: TabbedContent.TabActivated
    ) -> None:
        event.stop()
        pane_id = event.pane.id or ""
        tab = self._tabs().get(pane_id)
        if tab is None:
            return
        if not isinstance(tab, TasksTab) or pane_id in self._stale:
            try:
                tab.reload()
                self._stale.discard(pane_id)
            except TaskliError as error:
                self.show_error(error)
        self.call_after_refresh(self._focus_tab, tab)

    def _tabs(self) -> dict[str, TasksTab | AgendaTab | TrashTab]:
        return {
            "tasks": self.tasks_tab,
            "agenda": self.agenda_tab,
            "trash": self.trash_tab,
        }

    def _focus_tab(self, tab: TasksTab | AgendaTab | TrashTab) -> None:
        """Focus a tab's main pane, unless focus is already inside it."""

        focused = self.focused
        if focused is not None and tab in focused.ancestors_with_self:
            return
        if isinstance(tab, TasksTab):
            tab.task_tree.focus()
        elif isinstance(tab, AgendaTab):
            tab.agenda_tree.focus()
        else:
            tab.trash_tree.focus()

    def action_show_tab(self, tab_id: str) -> None:
        screen = self.screen_stack[0]
        tabbed = screen.query_one(TabbedContent)
        if tabbed.active != tab_id:
            # a focused widget in the pane being hidden would make the
            # tabs switch straight back to it.
            screen.set_focus(None)
        tabbed.active = tab_id

    def action_undo(self) -> None:
        self.run_command(actions.undo)

    def action_toggle_zoom(self) -> None:
        if self.screen.maximized is not None:
            self.screen.minimize()
        elif self.focused is not None:
            self.screen.maximize(self.focused, container=False)

    def action_toggle_sidebar(self) -> None:
        sidebar = self.tasks_tab.sidebar
        sidebar.display = not sidebar.display
        if not sidebar.display and sidebar.has_focus:
            self.tasks_tab.task_tree.focus()


def run(
    initial_list: str | None, resolve_view: Callable[[str], ViewSpec]
) -> int:
    """Run the terminal UI and return its exit code."""

    return TaskliApp(initial_list, resolve_view).run() or 0
