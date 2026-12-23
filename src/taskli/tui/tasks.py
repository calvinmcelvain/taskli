"""The Tasks tab: lists, their tasks, and the selected task's details."""

from collections.abc import Callable
from functools import partial

from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.content import Content
from textual.message import Message
from textual.timer import Timer
from textual.widget import Widget
from textual.widgets import Input, Static

from ..commands import lists, saved_views, views
from ..commands.find import open_items
from ..commands.result import CommandResult
from ..commands.session import DisplaySettings, display_settings
from ..exceptions import TaskliError
from ..models.query import Filter, combine_filters
from ..models.registry import MANUAL_SORT
from . import actions
from .details import Details
from .fields import QueryField
from .forms import (
    ColorPicker,
    ConfirmDialog,
    FilterForm,
    ItemForm,
    ListMenu,
    NameForm,
    item_modifiers,
)
from .keys import TaskKeys
from .outline import TopReached, TreePane
from .resize import Divider
from .sidebar import Sidebar, Target
from .state import Shown, ViewSpec, describe_filter
from .task_tree import TaskTree


# Horizontal first, since a widget takes its CSS from its first base only.
class TasksTab(Horizontal, TaskKeys):
    """Sidebar, task tree, and details, wired to one another."""

    HIGHLIGHT_DELAY = 0.15

    # here rather than on the panes, so the details pane shares the keys.
    BINDINGS = [
        Binding("a", "add_task", "Add"),
        Binding("f", "filter_tasks", "Filter"),
        Binding("/", "quick_filter", "Quick filter", show=False),
        Binding("escape", "close_filter", "Close filter", show=False),
        Binding(">", "indent_task", "Indent", show=False),
        Binding("<", "outdent_task", "Outdent", show=False),
        Binding(
            "shift+up", "reorder_task(-1)", "Up", show=False, priority=True
        ),
        Binding(
            "shift+down", "reorder_task(1)", "Down", show=False, priority=True
        ),
        Binding("n", "new_list", "New list", show=False),
    ]

    class AgendaRequested(Message):
        def __init__(self, window: str | None) -> None:
            super().__init__()
            self.window = window

    class SearchRequested(Message):
        def __init__(self, text: str) -> None:
            super().__init__()
            self.text = text

    def __init__(
        self,
        initial_list: str | None,
        resolve_view: Callable[[str], ViewSpec],
        *,
        id: str | None = None,
    ) -> None:
        super().__init__(id=id)
        self._initial_list = initial_list
        self._resolve_view = resolve_view
        self.spec = ViewSpec("list", include_descendants=True)
        self.planned = False
        self.user_filter: Filter | None = None
        self._delimiter = "."
        # read on every reload, so a key press never touches the disk.
        self._display: DisplaySettings | None = None
        # a list opens once the sidebar cursor has rested on it.
        self._pending_open: Timer | None = None

    @property
    def delimiter(self) -> str:
        """The list name delimiter last read from the config."""

        return self._delimiter

    @property
    def sidebar(self) -> Sidebar:
        return self.query_one(Sidebar)

    @property
    def task_tree(self) -> TaskTree:
        return self.query_one(TaskTree)

    @property
    def tree_pane(self) -> TreePane:
        return self.query_one(TreePane)

    @property
    def details(self) -> Details:
        return self.query_one(Details)

    @property
    def query_field(self) -> QueryField:
        """The quick filter's field, hidden while the filter is off."""

        return self.query_one(QueryField)

    @property
    def _task_tree(self) -> TaskTree:
        return self.task_tree

    @property
    def panes(self) -> list[Widget]:
        """The sidebar, the task tree, and the details."""

        return [self.sidebar, self.task_tree, self.details]

    @property
    def clearable(self) -> bool:
        """Whether a filter is on or a task is marked."""

        return (
            self.user_filter is not None
            or self.query_field.display
            or super().clearable
        )

    def clear_view(self) -> None:
        """Clear the marks and both filters."""

        super().clear_view()
        if self.user_filter is not None:
            self._apply_filter(Filter())
        self.action_close_filter()

    def compose(self) -> ComposeResult:
        sidebar = Sidebar(id="sidebar")
        yield sidebar
        yield Divider(sidebar)
        with Vertical(id="task-pane"):
            field = QueryField(placeholder="filter tasks", id="quick-filter")
            field.display = False
            yield TreePane(TaskTree(id="task-tree"), field)
            yield Static("", id="task-footer", markup=False)
            yield Details(id="details")

    def on_mount(self) -> None:
        try:
            settings = self._load_settings()
            name = self._initial_list or settings.default_list
            name = name.replace(settings.delimiter, ".")
            # first, since reading the default list can create it.
            self.open_list(name)
            self._load_sidebar(settings.default_list)
            self._select_in_sidebar(name)
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)
        # after the tab bar and the first layout have taken their focus.
        self.call_after_refresh(self.task_tree.focus)

    def reload(self) -> None:
        """Read every list again, keeping the cursor on the same task."""

        settings = self._load_settings()
        self._load_sidebar(settings.default_list)
        self._fill(keep_cursor=True)

    def toggle_sidebar(self) -> None:
        """Hide or show the sidebar and its divider."""

        sidebar = self.sidebar
        sidebar.display = not sidebar.display
        self.query_one(Divider).display = sidebar.display
        if not sidebar.display and sidebar.has_focus:
            self.task_tree.focus()

    def reload_lists(self) -> None:
        """Read the sidebar's lists and views, and the display settings."""

        self._load_sidebar(self._load_settings().default_list)

    def open_list(self, name: str) -> None:
        """Show a list and its sublists, and select it in the sidebar."""

        self.show(self._plain_spec(name))
        self._select_in_sidebar(name)

    def show(self, spec: ViewSpec) -> None:
        """Show what a view spec describes, in this tab or another."""

        # a list highlighted a moment ago must not replace this view.
        self._cancel_pending_open()
        self.action_close_filter()
        if spec.kind == "agenda":
            self.post_message(self.AgendaRequested(spec.window))

            return
        if spec.kind == "find":
            self.post_message(self.SearchRequested(spec.text or ""))

            return
        self.spec = spec
        self.planned = spec.planned
        self._fill(keep_cursor=False)

    def on_sidebar_list_selected(self, event: Sidebar.ListSelected) -> None:
        event.stop()
        self._cancel_pending_open()
        if event.activate:
            self.task_tree.focus()
            self._open_highlighted(event.name)
        else:
            self._pending_open = self.set_timer(
                self.HIGHLIGHT_DELAY,
                partial(self._open_highlighted, event.name),
            )

    def _open_highlighted(self, name: str) -> None:
        self._pending_open = None
        if self.spec != self._plain_spec(name):
            self.open_list(name)

    def _cancel_pending_open(self) -> None:
        if self._pending_open is not None:
            self._pending_open.stop()
            self._pending_open = None

    def on_sidebar_view_selected(self, event: Sidebar.ViewSelected) -> None:
        event.stop()
        try:
            spec = self._resolve_view(event.name)
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return
        self.show(spec)
        if spec.kind in ("list", "all"):
            self.task_tree.focus()

    def on_task_tree_row_changed(self, event: TaskTree.RowChanged) -> None:
        event.stop()
        row = event.row
        if row is None or row.item is None:
            self.details.show("", None)
        else:
            self.details.show(row.list_name, row.item, self._delimiter)

    def on_task_tree_planned_toggled(
        self, event: TaskTree.PlannedToggled
    ) -> None:
        event.stop()
        self.planned = not self.planned
        self.spec = self.spec._replace(planned=self.planned)
        self._fill(keep_cursor=True)

    def on_details_subtask_jump(self, event: Details.SubtaskJump) -> None:
        event.stop()
        if self.task_tree.select_item(event.list_name, event.item_id):
            self.task_tree.focus()

    def on_details_add_subtask(self, event: Details.AddSubtask) -> None:
        event.stop()
        self._open_add(
            event.list_name,
            event.parent_id,
            None,
            [(event.list_name, event.parent_id, event.parent_text)],
        )

    def on_task_tree_add_requested(self, event: TaskTree.AddRequested) -> None:
        event.stop()
        self._add_under(event.list_name, event.under)

    def check_action(
        self, action: str, parameters: tuple[object, ...]
    ) -> bool | None:
        focused = self.app.focused
        # the field keeps the arrows, which the pane keys would take first.
        if isinstance(focused, QueryField):
            return action == "close_filter"
        # of the tab's own keys, only the new-list one is for the sidebar.
        if isinstance(focused, Sidebar):
            allowed = action == "new_list"
        elif action == "new_list":
            allowed = False
        elif isinstance(focused, Details):
            allowed = action == "mark_status" and parameters != ("remove",)
        else:
            # from the tree, escape is the app's, which clears marks too.
            allowed = (
                isinstance(focused, TaskTree) and action != "close_filter"
            )

        return allowed or super().check_action(action, parameters)

    def action_add_task(self) -> None:
        row = self.task_tree.cursor_row()
        if row is None:
            self._open_add(self._empty_pane_list(), "", None)
        elif row.item is None:
            self._add_under(row.list_name, row.add_under or "")
        else:
            parent = actions.parent_of(row.item.id)
            self._open_add(
                row.list_name,
                parent,
                row.item.id,
                [(row.list_name, row.item.id, row.item.text)],
            )

    def action_filter_tasks(self) -> None:
        self.app.push_screen(FilterForm(), self._apply_filter)

    def action_quick_filter(self) -> None:
        """Show the filter field, with any old text selected."""

        field = self.query_field
        field.display = True
        field.focus()
        self.refresh_bindings()

    def action_close_filter(self) -> None:
        """Clear the quick filter and hide its field."""

        field = self.query_field
        if field.has_focus:
            self.task_tree.focus()
        with field.prevent(Input.Changed):
            field.value = ""
        field.display = False
        self.task_tree.set_query("")
        self.refresh_bindings()

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        # the value now, as the field may have been cleared since.
        self.task_tree.set_query(event.input.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self._enter_filtered()

    def on_query_field_leave(self, event: QueryField.Leave) -> None:
        event.stop()
        if event.step > 0:
            self._enter_filtered()
        else:
            self.post_message(TopReached())

    def _enter_filtered(self) -> None:
        """Move into the tasks, closing a field with nothing in it."""

        if self.query_field.value.strip():
            self.task_tree.focus()
        else:
            self.action_close_filter()

    def action_indent_task(self) -> None:
        target = self._cursor_item()
        if target is None:
            return
        list_name, item = target
        parent = actions.indent_parent(
            item.id, self.task_tree.cursor_siblings()
        )
        if parent is None:
            self.notify(
                "nothing above to indent under",
                severity="warning",
                markup=False,
            )

            return
        self._change(
            list_name,
            partial(actions.reparent, (list_name, item.id, item.text), parent),
        )

    def action_outdent_task(self) -> None:
        target = self._cursor_item()
        if target is None:
            return
        list_name, item = target
        parent = actions.outdent_parent(item.id)
        if parent is None:
            self.notify(
                "already at the top level", severity="warning", markup=False
            )

            return
        self._change(
            list_name,
            partial(actions.reparent, (list_name, item.id, item.text), parent),
        )

    def action_reorder_task(self, step: int) -> None:
        target = self._cursor_item()
        if target is None:
            return
        list_name, item = target
        neighbour = actions.neighbour_id(
            item.id, self.task_tree.cursor_siblings(), step
        )
        if neighbour is None:
            return
        self._change(
            list_name,
            partial(
                actions.reorder,
                (list_name, item.id, item.text),
                neighbour,
                step > 0,
            ),
        )

    def action_new_list(self) -> None:
        self.app.push_screen(
            NameForm("New list", self._create_list), self._after_new_list
        )

    def on_sidebar_new_list_requested(
        self, event: Sidebar.NewListRequested
    ) -> None:
        event.stop()
        self.action_new_list()

    def on_sidebar_edit_requested(self, event: Sidebar.EditRequested) -> None:
        event.stop()
        title = event.name.replace(".", self._delimiter)
        self.app.push_screen(
            ListMenu(title), partial(self._list_menu_chosen, event.name)
        )

    def _list_menu_chosen(self, name: str, choice: str | None) -> None:
        if choice == "rename":
            self._rename_list(name)
        elif choice == "color":
            self._color_list(name)
        elif choice == "delete":
            self._delete_list(name)

    def _rename_list(self, old: str) -> None:
        new = old

        def submit(typed: str) -> CommandResult:
            nonlocal new
            new = typed.replace(self._delimiter, ".")

            return actions.rename_list(old, new)

        def done(result: CommandResult | None) -> None:
            if result is not None:
                self._after_rename(old, new, result)

        self.app.push_screen(
            NameForm("Rename list", submit, old.replace(".", self._delimiter)),
            done,
        )

    def _delete_list(self, name: str) -> None:
        try:
            prompt = lists.delete_prompt(name)
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return
        self.app.push_screen(
            ConfirmDialog(prompt), partial(self._delete_confirmed, name)
        )

    def _color_list(self, name: str) -> None:
        color = dict(lists.list_entries()).get(name)
        self.app.push_screen(
            ColorPicker(color.name.lower() if color else None),
            partial(self._color_chosen, name),
        )

    def _status_targets(self) -> list[Shown]:
        if not self.details.has_focus:
            return self.task_tree.marked_or_cursor()
        target = self.details.shown_target()

        return [target] if target is not None else []

    def _empty_pane_list(self) -> str:
        if self.spec.list_name:
            return self.spec.list_name
        settings = self._settings()

        return settings.default_list if settings else ""

    def _change(
        self, list_name: str, run: Callable[[], CommandResult]
    ) -> None:
        """Run a command on one item, then follow the item."""

        self._select_changed(list_name, self._host.run_command(run))

    def _add_under(self, list_name: str, under: str) -> None:
        parent = self.task_tree.shown_item(list_name, under)
        self._open_add(list_name, under, None, [parent] if parent else None)

    def _open_add(
        self,
        list_name: str,
        under: str,
        anchor_id: str | None,
        shown: list[Shown] | None = None,
    ) -> None:
        settings = self._settings()
        if settings is None:
            return
        manual = settings.default_sort == MANUAL_SORT

        def submit(values: dict[str, str]) -> CommandResult:
            # right after the cursor row only with manual sort, and only
            # while the parent is still the one the form started with.
            same_parent = values["under"] == under
            beside = manual and same_parent
            # a parent typed into the form has no row on screen to check.
            used = same_parent and bool(under or beside)
            checked = shown if shown and used else []

            return actions.add_item(
                list_name,
                values["text"],
                item_modifiers(values, editing=False),
                values["under"] or None,
                anchor_id if beside else None,
                checked,
            )

        try:
            parents = open_items()
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return
        self.app.push_screen(
            ItemForm(
                "Add task",
                submit,
                {"under": under},
                parents=parents,
                list_name=list_name,
            ),
            self._after_form(list_name),
        )

    def _load_settings(self) -> DisplaySettings:
        settings = display_settings()
        self._display = settings
        self._delimiter = settings.delimiter

        return settings

    def _settings(self) -> DisplaySettings | None:
        if self._display is not None:
            return self._display
        try:
            return self._load_settings()
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return None

    def _create_list(self, name: str) -> CommandResult:
        return actions.new_list(name.replace(self._delimiter, "."))

    def _after_new_list(self, result: CommandResult | None) -> None:
        if result is None:
            return
        self._host.finish(result)
        if result.item_view is not None:
            self.open_list(result.item_view.name)

    def _after_rename(self, old: str, new: str, result: CommandResult) -> None:
        # the open list moves with its name, so the reload finds it.
        open_name = self.spec.list_name or ""
        if open_name == old or open_name.startswith(f"{old}."):
            self.spec = self.spec._replace(
                list_name=new + open_name[len(old) :]
            )
        self._host.finish(result)
        self._select_in_sidebar(new)

    def _delete_confirmed(self, name: str, confirmed: bool) -> None:
        settings = self._settings()
        if not confirmed or settings is None:
            return
        default = settings.default_list.replace(settings.delimiter, ".")
        # leave the list first, so the reload doesn't look for it.
        self.open_list(default)
        result = self._host.run_command(partial(actions.delete_list, name))
        if result is None or result.exit_code:
            self.open_list(name)
        else:
            self._select_in_sidebar(default)

    def _color_chosen(self, name: str, color: str | None) -> None:
        if color is not None:
            self._host.run_command(partial(actions.color_list, name, color))

    def _apply_filter(self, item_filter: Filter | None) -> None:
        if item_filter is None:
            return
        self.user_filter = item_filter if item_filter.active else None
        self.task_tree.set_filter_note(describe_filter(self.user_filter))
        self.refresh_bindings()
        self._fill(keep_cursor=True)

    def _plain_spec(self, name: str) -> ViewSpec:
        return ViewSpec(
            "list",
            list_name=name,
            planned=self.planned,
            include_descendants=True,
        )

    def _load_sidebar(self, default_list: str) -> None:
        self.sidebar.load(
            lists.list_entries(), saved_views.list_views(), default_list
        )

    def _select_in_sidebar(self, name: str) -> None:
        self.sidebar.select_target(Target("list", name), quiet=True)

    def _fill(self, *, keep_cursor: bool) -> None:
        spec = self.spec
        item_filter = combine_filters(spec.item_filter, self.user_filter)
        try:
            if spec.kind == "all":
                groups, hidden = views.all_views(item_filter, self.planned)
                headers = True
                title = "all lists"
            else:
                name = spec.list_name or ""
                group, hidden = views.list_view(
                    name,
                    item_filter,
                    spec.include_descendants,
                    self.planned,
                )
                groups, headers = [group], False
                title = name.replace(".", self._delimiter)
        except TaskliError as error:
            self.notify(str(error), severity="error", markup=False)

            return
        self.tree_pane.border_title = title
        self.task_tree.load(
            groups,
            headers=headers,
            delimiter=self._delimiter,
            keep_cursor=keep_cursor,
        )
        self._show_footer(hidden)

    def _show_footer(self, hidden: int) -> None:
        footer = self.query_one("#task-footer", Static)
        if self.planned:
            text = "planned tasks only (P shows all)"
        elif hidden:
            text = f"{hidden} hidden (P shows planned)"
        else:
            text = ""
        footer.update(Content.styled(text, "dim"))
        footer.display = bool(text)
