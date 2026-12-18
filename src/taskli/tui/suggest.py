"""A text input with a list of suggested values under it."""

from collections.abc import Sequence
from typing import ClassVar

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.content import Content
from textual.widgets import Input, OptionList
from textual.widgets.option_list import Option

from ..hierarchy import descendant_list_names
from ..models.fuzzy import fuzzy_score
from ..models.items import TaskliItem
from .fields import LineInput

# (shown, inserted) pairs.
DATE_SUGGESTIONS = tuple(
    (value, value)
    for value in ("today", "tomorrow", "eow", "next-week", "eom")
)
REPEAT_SUGGESTIONS = (
    ("every day", "day"),
    ("every week", "week"),
    ("every 2 weeks", "2 weeks"),
    *(
        (f"every {day}", day)
        for day in (
            "monday",
            "tuesday",
            "wednesday",
            "thursday",
            "friday",
            "saturday",
            "sunday",
        )
    ),
)


def _rank_parents(items: Sequence[TaskliItem], query: str) -> list[TaskliItem]:
    """Return id prefix matches, then title matches, best first."""

    by_id: list[TaskliItem] = []
    by_title: list[tuple[int, TaskliItem]] = []
    for item in items:
        if item.id.startswith(query):
            by_id.append(item)
        elif (score := fuzzy_score(query, item.text, None)) is not None:
            by_title.append((score, item))
    by_title.sort(key=lambda pair: -pair[0])

    return [*by_id, *(item for _, item in by_title)]


def match_parents(
    items: Sequence[tuple[str, TaskliItem]],
    list_name: str,
    query: str,
    own_id: str = "",
) -> list[TaskliItem]:
    """Return the parents to offer, ``list_name`` and its sublists first."""

    if own_id:
        # an item can't go under itself or its own subtasks.
        items = [
            (name, item)
            for name, item in items
            if item.id != own_id and not item.id.startswith(f"{own_id}.")
        ]
    names = list(dict.fromkeys(name for name, _ in items))
    local = {list_name, *descendant_list_names(list_name, names)}
    near = [item for name, item in items if name in local]
    if not query:
        return near
    far = [item for name, item in items if name not in local]

    return [*_rank_parents(near, query), *_rank_parents(far, query)]


class SuggestInput(Vertical):
    """An input that offers preset values but takes any text."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("down", "move(1)", show=False),
        Binding("up", "move(-1)", show=False),
    ]

    def __init__(
        self,
        suggestions: Sequence[tuple[str, str]],
        value: str = "",
        *,
        input_id: str,
        placeholder: str = "",
    ) -> None:
        super().__init__()
        self._presets = tuple(suggestions)
        # a value the user didn't type doesn't narrow the list.
        self._settled = value
        self._choices: list[str] = []
        self._field = LineInput(
            value, id=input_id, placeholder=placeholder, compact=True
        )
        self._menu = OptionList(compact=True)
        # focus stays in the input, also when the list is clicked.
        self._menu.can_focus = False
        self._menu.display = False

    def compose(self) -> ComposeResult:
        yield self._field
        yield self._menu

    def _find_rows(self, query: str) -> list[tuple[Content, str]]:
        """Return the (label, inserted) rows for the typed text."""

        return [
            (Content(label), inserted)
            for label, inserted in self._presets
            if query in label or query in inserted
        ]

    def _open(self) -> None:
        """List the suggestions matching the typed text."""

        value = self._field.value
        query = "" if value == self._settled else value.strip().casefold()
        matches = self._find_rows(query)
        self._choices = [inserted for _, inserted in matches]
        self._menu.set_options([Option(label) for label, _ in matches])
        self._menu.display = bool(matches)
        if matches:
            self.call_after_refresh(self.scroll_visible)

    def _accept(self, index: int) -> None:
        """Put a suggestion in the box and close the list."""

        value = self._choices[index]
        self._settled = value
        with self._field.prevent(Input.Changed):
            self._field.value = value
        self._field.cursor_position = len(value)
        self._menu.display = False

    def on_descendant_focus(self, event: events.DescendantFocus) -> None:
        self._open()

    def on_descendant_blur(self, event: events.DescendantBlur) -> None:
        self._menu.display = False

    def on_input_changed(self, event: Input.Changed) -> None:
        if self._field.has_focus:
            self._open()

    def on_input_submitted(self, event: Input.Submitted) -> None:
        index = self._menu.highlighted
        if self._menu.display and index is not None:
            event.stop()
            self._accept(index)

    def on_option_list_option_selected(
        self, event: OptionList.OptionSelected
    ) -> None:
        event.stop()
        self._accept(event.option_index)

    def action_move(self, step: int) -> None:
        """Move the highlight; above the first suggestion is none."""

        if not self._menu.display:
            if step < 0:
                return None
            self._open()

        current = self._menu.highlighted
        position = -1 if current is None else current
        position = min(position + step, len(self._choices) - 1)
        self._menu.highlighted = position if position >= 0 else None

        return None


class UnderInput(SuggestInput):
    """An input that offers parent tasks but takes any id."""

    def __init__(
        self,
        items: Sequence[tuple[str, TaskliItem]],
        list_name: str,
        value: str = "",
        *,
        own_id: str = "",
        input_id: str,
        placeholder: str = "",
    ) -> None:
        super().__init__((), value, input_id=input_id, placeholder=placeholder)
        self._candidates = tuple(items)
        self._list_name = list_name
        self._own_id = own_id

    def _find_rows(self, query: str) -> list[tuple[Content, str]]:
        parents = match_parents(
            self._candidates, self._list_name, query, self._own_id
        )

        # assembled, so brackets in a title are never read as markup.
        return [
            (Content.assemble(f"{item.id}  ", (item.text, "dim")), item.id)
            for item in parents
        ]
