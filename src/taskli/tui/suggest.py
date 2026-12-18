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
        self._field = Input(
            value, id=input_id, placeholder=placeholder, compact=True
        )
        self._menu = OptionList(compact=True)
        # focus stays in the input, also when the list is clicked.
        self._menu.can_focus = False
        self._menu.display = False

    def compose(self) -> ComposeResult:
        yield self._field
        yield self._menu

    def _open(self) -> None:
        """List the presets matching the typed text."""

        value = self._field.value
        query = "" if value == self._settled else value.strip().casefold()
        matches = [
            (label, inserted)
            for label, inserted in self._presets
            if query in label or query in inserted
        ]
        self._choices = [inserted for _, inserted in matches]
        self._menu.set_options(
            [Option(Content(label)) for label, _ in matches]
        )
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
