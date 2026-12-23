"""Text fields that leave the caret to the terminal's own cursor."""

from typing import Any

from textual.binding import Binding
from textual.errors import NoWidget
from textual.geometry import Offset
from textual.message import Message
from textual.reactive import reactive
from textual.screen import Screen
from textual.widgets import Input, TextArea


class LineInput(Input):
    """An Input with no painted cursor."""

    cursor_blink = reactive(False, init=False)
    _cursor_visible = reactive(False)

    # Input turns the flag on again at each focus and keypress.
    def validate__cursor_visible(self, visible: bool) -> bool:
        """Keep the painted cursor off."""

        return False

    @property
    def caret(self) -> Offset:
        """The screen offset of the caret."""

        # `cursor_screen_offset` is a cell too far at the end of the value.
        x, y, _, _ = self.content_region
        cell = self._position_to_cell(self.cursor_position)

        return Offset(x + cell - int(self.scroll_offset.x), y)


class QueryField(LineInput):
    """A search field that up and down ask to leave."""

    BINDINGS = [
        Binding("up", "leave(-1)", "Up", show=False),
        Binding("down", "leave(1)", "Down", show=False),
    ]

    class Leave(Message):
        def __init__(self, step: int) -> None:
            super().__init__()
            # -1 for up, 1 for down.
            self.step = step

    def action_leave(self, step: int) -> None:
        """Ask whoever holds the field to move the focus."""

        self.post_message(self.Leave(step))


class LineTextArea(TextArea):
    """A TextArea with no painted cursor."""

    cursor_blink = reactive(False, init=False)

    @property
    def _draw_cursor(self) -> bool:
        return False

    @property
    def caret(self) -> Offset:
        """The screen offset of the caret."""

        return self.cursor_screen_offset


def caret_offset(screen: Screen[Any]) -> Offset | None:
    """Return the focused text field's caret, or None if it isn't visible."""

    field = screen.focused
    if not isinstance(field, LineInput | LineTextArea):
        return None
    caret = field.caret
    if not field.content_region.contains_point(caret):
        return None
    try:
        # the topmost widget there; a toast or a scrolled form hides it.
        top, _ = screen.get_widget_at(*caret)
    except NoWidget:
        return None

    return caret if top is field else None
