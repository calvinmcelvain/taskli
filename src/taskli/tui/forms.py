"""Modal screens: the item form, filter form, pickers, dialogs, and help."""

from collections.abc import Callable, Sequence
from typing import ClassVar, cast

from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.content import Content
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Input, Label, OptionList, Select, Static, TextArea
from textual.widgets.option_list import Option

from ..commands.result import CommandResult
from ..exceptions import StaleItemError, TaskliError
from ..models import registry
from ..models.attributes import Color, Priority
from ..models.fuzzy import fuzzy_score
from ..models.items import TaskliItem
from ..models.query import Filter, build_filter
from .actions import Host
from .fields import LineInput, LineTextArea
from .suggest import (
    DATE_SUGGESTIONS,
    REPEAT_SUGGESTIONS,
    SuggestInput,
    UnderInput,
)

_DATE_PLACEHOLDER = "MM-DD or MM-DD-YYYY"
_ITEM_INPUTS = ("text", "due", "start", "tag", "every", "under")
_MODIFIER_NAMES = (
    ("due", "due_date"),
    ("start", "start_date"),
    ("every", "recurrence"),
    ("description", "description"),
)
_CANCEL_KEYS: list[BindingType] = [
    Binding("escape", "cancel", "Cancel", show=False)
]

# each section's rows: the keys, by Textual's names, and what they do.
HELP_KEYS: tuple[tuple[str, tuple[tuple[tuple[str, ...], str], ...]], ...] = (
    (
        "Global",
        (
            (("left", "right"), "Move to the pane on that side"),
            (("tab",), "Go to the next pane"),
            (("shift+tab",), "Go to the next tab"),
            (("ctrl+f",), "Search every list"),
            (("up", "down", "k", "j"), "Move up and down"),
            (("escape",), "Clear marks and filter, or quit"),
            (("ctrl+z",), "Undo the last change"),
            (("z",), "Zoom the focused pane, or restore it"),
            (("b",), "Show or hide the sidebar"),
            (("t",), "Pick a theme"),
            (("ctrl+p",), "Open the command palette"),
            (("ctrl+o",), "Jump mode: go to a tab or pane"),
            (("h",), "Show this help"),
            (("q",), "Quit"),
        ),
    ),
    (
        "Tab bar",
        (
            (("up",), "From a pane's top row, go to the tabs"),
            (("left", "right"), "Switch tab"),
            (("enter", "space", "down"), "Go into the tab"),
        ),
    ),
    (
        "Lists",
        (
            (("enter",), "Go to the tasks, open a view, add a list"),
            (("space",), "Open or close the list's sublists"),
            (("shift+left", "shift+right"), "Collapse or expand"),
            (("shift+space",), "Collapse or expand the whole level"),
            (("shift+up", "shift+down"), "Previous or next at this level"),
            (("n",), "New list"),
            (("e",), "Rename, color, or delete the list"),
        ),
    ),
    (
        "Tasks",
        (
            (("space",), "Mark or unmark"),
            (("d",), "Done"),
            (("i",), "In progress"),
            (("u",), "Undone"),
            (("r",), "Remove to the trash"),
            (("enter", "e"), "Edit, or add on a + row"),
            (("m",), "Move to another list"),
            (("a",), "Add a task"),
            ((">",), "Indent under the task above"),
            (("<",), "Outdent one level"),
            (("shift+up", "shift+down"), "Reorder (manual sort only)"),
            (("shift+left", "shift+right"), "Collapse or expand"),
            (("shift+space",), "Collapse or expand the whole level"),
            (("f",), "Filter"),
            (("/",), "Quick filter (Tasks tab)"),
            (("H",), "Hide or show done tasks"),
            (("P",), "Show only planned tasks, or all"),
        ),
    ),
    (
        "Details",
        (
            (("up", "down", "k", "j"), "Move through subtasks and scroll"),
            (("enter",), "Open the subtask, or add one"),
            (("left",), "Go back to the tasks"),
            (("d", "i", "u"), "Set a subtask's status (Tasks tab)"),
        ),
    ),
    (
        "Agenda",
        (
            (("space",), "Mark or unmark"),
            (("d", "i", "u", "r"), "Done, in progress, undone, remove"),
            (("enter", "e"), "Edit"),
            (("m",), "Move to another list"),
            (("g",), "Go to the task in its list"),
            (("shift+up", "shift+down"), "Previous or next task"),
            (("shift+left", "shift+right"), "Collapse or expand"),
            (("shift+space",), "Collapse or expand every section"),
        ),
    ),
    (
        "Search",
        (
            (("enter", "g"), "Jump to the task, or the top result"),
            (("down",), "From the field, move into the results"),
            (("up",), "Back to the field, then to the tabs"),
            (("space", "d", "i", "u", "r", "e", "m"), "As on the Agenda tab"),
            (("H",), "Hide or show done tasks"),
            (("escape",), "Clear marks, or leave the page"),
            (("shift+tab",), "Back to the tab you came from"),
        ),
    ),
    (
        "Done",
        (
            (("g",), "Go to the task, unless it is in the trash"),
            (("shift+up", "shift+down"), "Previous or next task"),
            (("shift+left", "shift+right"), "Collapse or expand"),
            (("shift+space",), "Collapse or expand every day"),
        ),
    ),
    (
        "Trash",
        (
            (("space",), "Mark or unmark"),
            (("r",), "Restore"),
            (("shift+up", "shift+down"), "Previous or next row"),
        ),
    ),
    (
        "Popups",
        (
            (("tab", "shift+tab"), "Move between fields"),
            (("enter",), "Save, apply, or pick"),
            (("ctrl+s",), "Save or apply"),
            (("up", "down"), "Move through suggestions and choices"),
            (("y", "n"), "Answer yes or no"),
            (("escape",), "Cancel or close"),
            (("h",), "Close this help"),
        ),
    ),
)


def _tokens(raw: str) -> list[str]:
    return [token.strip() for token in raw.split(",") if token.strip()]


def item_modifiers(values: dict[str, str], editing: bool) -> dict[str, object]:
    """Map ItemForm values to modifiers; editing keeps empties to clear."""

    modifiers: dict[str, object] = {}
    if editing:
        modifiers["text"] = values["text"]
    if values["priority"]:
        modifiers["priority"] = values["priority"]
    for key, name in _MODIFIER_NAMES:
        if values[key] or editing:
            modifiers[name] = values[key]
    tags = _tokens(values["tag"])
    if tags or editing:
        modifiers["tags"] = tags

    return modifiers


def filter_from_values(values: dict[str, str]) -> Filter:
    """Build a Filter from raw comma text per filterable attribute."""

    return build_filter({name: _tokens(raw) for name, raw in values.items()})


def _select_text(select: Select[str]) -> str:
    value = select.value

    return value if isinstance(value, str) else ""


def _field(label: str, widget: Widget) -> Horizontal:
    """Put a label to the left of a form widget."""

    return Horizontal(Label(label, classes="label"), widget, classes="field")


class _SubmitForm(ModalScreen[CommandResult | None]):
    """A form whose submit callback runs commands and may raise."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        *_CANCEL_KEYS,
        Binding("ctrl+s", "save", "Save", show=False),
    ]

    def action_cancel(self) -> None:
        self.dismiss(None)

    def show_error(self, message: str) -> None:
        self.query_one("#error", Static).update(Content(message))

    def finish(self, run: Callable[[], CommandResult]) -> None:
        """Dismiss with the command's result, or show its error and stay."""

        try:
            result = run()
        except TaskliError as error:
            self.show_error(str(error))
            if isinstance(error, StaleItemError):
                cast(Host, self.app).reload_visible()
            return None

        self.dismiss(result)

        return None


class ItemForm(_SubmitForm):
    """The add and edit form; ``submit`` receives each field's raw text."""

    AUTO_FOCUS = "Input"

    def __init__(
        self,
        title: str,
        submit: Callable[[dict[str, str]], CommandResult],
        initial: dict[str, str] | None = None,
        *,
        parents: Sequence[tuple[str, TaskliItem]] = (),
        list_name: str = "",
        own_id: str = "",
    ) -> None:
        super().__init__()
        self._title = title
        self._submit = submit
        self._initial = initial or {}
        self._candidates = parents
        self._list_name = list_name
        self._own_id = own_id

    def compose(self) -> ComposeResult:
        initial = self._initial
        labels = [p.label for p in Priority]
        priority = Select(
            [(label, label) for label in labels],
            prompt="default",
            value=(
                initial["priority"]
                if initial.get("priority") in labels
                else Select.NULL
            ),
            id="priority",
            compact=True,
        )
        with Vertical(id="dialog", classes="card"):
            yield Label(self._title, id="title")
            with Vertical(id="body"):
                # unfocusable, so clicking a suggestion keeps the input focus.
                with VerticalScroll(id="fields", can_focus=False):
                    yield _field(
                        "Text",
                        LineInput(
                            initial.get("text", ""), id="text", compact=True
                        ),
                    )
                    yield _field("Priority", priority)
                    for key, label in (("due", "Due"), ("start", "Start")):
                        yield _field(
                            label,
                            SuggestInput(
                                DATE_SUGGESTIONS,
                                initial.get(key, ""),
                                input_id=key,
                                placeholder=_DATE_PLACEHOLDER,
                            ),
                        )
                    yield _field(
                        "Tags",
                        LineInput(
                            initial.get("tag", ""),
                            id="tag",
                            placeholder="comma separated",
                            compact=True,
                        ),
                    )
                    yield _field(
                        "Repeat",
                        SuggestInput(
                            REPEAT_SUGGESTIONS,
                            initial.get("every", ""),
                            input_id="every",
                        ),
                    )
                    yield _field(
                        "Description",
                        LineTextArea(
                            initial.get("description", ""),
                            id="description",
                            compact=True,
                        ),
                    )
                    yield _field(
                        "Under",
                        UnderInput(
                            self._candidates,
                            self._list_name,
                            initial.get("under", ""),
                            own_id=self._own_id,
                            input_id="under",
                            placeholder="parent id, empty for top level",
                        ),
                    )
                yield Static("", id="error")
                yield Label("ctrl+s / enter save · esc cancel", id="hint")

    def values(self) -> dict[str, str]:
        """Return the raw text of every field."""

        values = {
            key: self.query_one(f"#{key}", Input).value.strip()
            for key in _ITEM_INPUTS
        }
        values["priority"] = _select_text(self.query_one("#priority", Select))
        description = self.query_one("#description", TextArea).text
        values["description"] = description.strip()

        return values

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_save()

    def action_save(self) -> None:
        values = self.values()
        if not values["text"]:
            self.show_error("text is required.")
            return None

        self.finish(lambda: self._submit(values))

        return None


class NameForm(_SubmitForm):
    """A one-line form; ``submit`` receives the typed name."""

    def __init__(
        self,
        title: str,
        submit: Callable[[str], CommandResult],
        initial: str = "",
    ) -> None:
        super().__init__()
        self._title = title
        self._submit = submit
        self._initial = initial

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card"):
            yield Label(self._title, id="title")
            with Vertical(id="body"):
                yield _field(
                    "Name",
                    LineInput(self._initial, id="name", compact=True),
                )
                yield Static("", id="error")
                yield Label("enter save · esc cancel", id="hint")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_save()

    def action_save(self) -> None:
        name = self.query_one("#name", Input).value.strip()
        if not name:
            self.show_error("a name is required.")
            return None

        self.finish(lambda: self._submit(name))

        return None


class FilterForm(ModalScreen[Filter | None]):
    """One field per filterable attribute; dismisses with a Filter."""

    CSS_PATH = "_css/forms.tcss"

    AUTO_FOCUS = "Input"

    BINDINGS: ClassVar[list[BindingType]] = [
        *_CANCEL_KEYS,
        Binding("ctrl+s", "apply", "Apply", show=False),
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card"):
            yield Label("Filter", id="title")
            with Vertical(id="body"):
                with VerticalScroll(id="fields", can_focus=False):
                    for name in registry.filterable():
                        yield self._filter_field(name)
                yield Static("", id="error")
                yield Label(
                    "due takes comma-separated values · ctrl+s / enter apply "
                    "· esc cancel",
                    id="hint",
                )

    def _filter_field(self, name: str) -> Horizontal:
        """Build the labeled widget for one filterable attribute."""

        # a filter takes one tag, so the field is not plural.
        label = "tag" if name == "tags" else name.replace("_", " ")
        widget: Widget
        if name == "priority":
            widget = Select(
                [(p.label, p.label) for p in Priority],
                prompt="any",
                id=f"filter-{name}",
                compact=True,
            )
        else:
            widget = LineInput(
                id=f"filter-{name}",
                placeholder="tag" if name == "tags" else "",
                compact=True,
            )

        return _field(label.capitalize(), widget)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_apply()

    def action_cancel(self) -> None:
        self.dismiss(None)

    def action_apply(self) -> None:
        values: dict[str, str] = {}
        for name in registry.filterable():
            widget = self.query_one(f"#filter-{name}")
            if isinstance(widget, Select):
                values[name] = _select_text(widget)
            elif isinstance(widget, Input):
                values[name] = widget.value
        try:
            item_filter = filter_from_values(values)
        except TaskliError as error:
            self.query_one("#error", Static).update(Content(str(error)))
            return None

        self.dismiss(item_filter)

        return None


def _rank(names: Sequence[str], query: str) -> list[str]:
    if not query:
        return list(names)

    scored = [
        (score, name)
        for name in names
        if (score := fuzzy_score(query, name, None)) is not None
    ]
    scored.sort(key=lambda pair: (pair[1] != query, -pair[0], pair[1]))

    return [name for _, name in scored]


class ListPicker(ModalScreen[str | None]):
    """Fuzzy-pick a list name, or type a new one."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        *_CANCEL_KEYS,
        Binding("down", "move(1)", show=False),
        Binding("up", "move(-1)", show=False),
    ]

    def __init__(
        self, names: Sequence[str], title: str = "Pick a list"
    ) -> None:
        super().__init__()
        self._names = list(names)
        self._title = title
        self._choices: list[str] = []

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card"):
            yield Label(self._title, id="title")
            with Vertical(id="body"):
                yield _field(
                    "List",
                    LineInput(
                        id="query",
                        placeholder="type to filter",
                        compact=True,
                    ),
                )
                yield OptionList(id="matches", compact=True)
                yield Label("↑↓ move · enter pick · esc cancel", id="hint")

    def on_mount(self) -> None:
        self._show("")

    def _show(self, query: str) -> None:
        query = query.strip()
        self._choices = _rank(self._names, query)
        options = [Option(Content(name)) for name in self._choices]
        # typing a name that doesn't exist yet creates it.
        if query and query not in self._names:
            self._choices.append(query)
            options.append(Option(Content(f"+ new: {query}")))
        matches = self.query_one("#matches", OptionList)
        matches.set_options(options)
        matches.highlighted = 0 if options else None

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        self._show(event.value)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        event.stop()
        index = self.query_one("#matches", OptionList).highlighted
        if index is not None:
            self.dismiss(self._choices[index])

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        event.stop()
        self.dismiss(self._choices[event.option_index])

    def action_move(self, step: int) -> None:
        matches = self.query_one("#matches", OptionList)
        if step > 0:
            matches.action_cursor_down()
        else:
            matches.action_cursor_up()

    def action_cancel(self) -> None:
        self.dismiss(None)


class ConfirmDialog(ModalScreen[bool]):
    """Ask a yes/no question."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("y", "answer(True)", "Yes", show=False),
        Binding("n,escape", "answer(False)", "No", show=False),
    ]

    def __init__(self, message: str) -> None:
        super().__init__()
        self._message = message

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card -warning"):
            yield Label("Confirm", id="title")
            with Vertical(id="body"):
                with Horizontal(id="warning"):
                    yield Label("!", id="icon")
                    yield Static(Content(self._message), id="message")
                yield Label("y yes · n no", id="hint")

    def action_answer(self, answer: bool) -> None:
        self.dismiss(answer)


def _help_text() -> Content:
    """Lay out the help sections, keys beside what they do."""

    lines: list[Content] = []
    for title, rows in HELP_KEYS:
        if lines:
            lines.append(Content(""))
        lines.append(Content.styled(title, "bold"))
        for keys, description in rows:
            lines.append(Content(f"  {' '.join(keys):<24}{description}"))

    return Content("\n").join(lines)


class HelpScreen(ModalScreen[None]):
    """Every key, grouped by where it applies."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,h", "close", "Close", show=False)
    ]

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card"):
            yield Label("Help", id="title")
            with Vertical(id="body"):
                with VerticalScroll(id="keys"):
                    yield Static(_help_text())
                yield Label("↑↓ scroll · h / esc close", id="hint")

    def action_close(self) -> None:
        self.dismiss(None)


class ListMenu(ModalScreen[str | None]):
    """Pick what to do with a list: ``rename``, ``color``, or ``delete``."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [*_CANCEL_KEYS]

    def __init__(self, list_name: str) -> None:
        super().__init__()
        self._list_name = list_name

    def compose(self) -> ComposeResult:
        with Vertical(id="dialog", classes="card"):
            yield Label(Content(self._list_name), id="title")
            with Vertical(id="body"):
                yield OptionList(
                    Option("Rename", id="rename"),
                    Option("Color", id="color"),
                    Option("Delete", id="delete"),
                    id="actions",
                    compact=True,
                )
                yield Label("enter pick · esc cancel", id="hint")

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        event.stop()
        self.dismiss(event.option_id)

    def action_cancel(self) -> None:
        self.dismiss(None)


class ColorPicker(ModalScreen[str | None]):
    """Pick a list color; dismisses with its lowercase name."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [*_CANCEL_KEYS]

    def __init__(self, current: str | None = None) -> None:
        super().__init__()
        self._current = (current or "").lower()

    def compose(self) -> ComposeResult:
        names = [color.name.lower() for color in Color]
        with Vertical(id="dialog", classes="card"):
            yield Label("List color", id="title")
            with Vertical(id="body"):
                yield OptionList(
                    *(
                        Option(
                            Content.styled(f"■ {name}", color.value), id=name
                        )
                        for name, color in zip(names, Color, strict=True)
                    ),
                    id="colors",
                    compact=True,
                )
                yield Label("enter pick · esc cancel", id="hint")

    def on_mount(self) -> None:
        names = [color.name.lower() for color in Color]
        if self._current in names:
            colors = self.query_one("#colors", OptionList)
            colors.highlighted = names.index(self._current)

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        event.stop()
        self.dismiss(event.option_id)

    def action_cancel(self) -> None:
        self.dismiss(None)
