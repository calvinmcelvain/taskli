"""Panes resized by dragging an edge, with sizes held in memory only."""

from typing import ClassVar, Literal

from textual import events
from textual.geometry import Offset, Size
from textual.widget import Widget


class DragResize(Widget):
    """Sizes one side of a pane as the mouse drags, except while zoomed."""

    SIDE: ClassVar[Literal["width", "height"]]

    # class defaults, since a mixin's `__init__` would sit inside the chain.
    _dragged_cells: int | None = None
    # the pointer and the pane's size when the drag began.
    _drag_start: tuple[Offset, Size] | None = None

    @property
    def sized(self) -> Widget:
        """The pane that the drag sizes."""

        raise NotImplementedError

    # Textual calls this as well as any `on_mount` of a subclass.
    def on_mount(self) -> None:
        self.watch(self.screen, "maximized", self._apply_size, init=False)

    def start_drag(self, event: events.MouseDown) -> None:
        """Take the mouse until the button is released."""

        # the press has already begun a text selection.
        self.screen.clear_selection()
        self._drag_start = (event.screen_offset, self.sized.outer_size)
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: events.MouseMove) -> None:
        if self._drag_start is None:
            return
        start, size = self._drag_start
        if self.SIDE == "width":
            cells = size.width + event.screen_x - start.x
        else:
            # the dragged edge is the top one, so up is taller.
            cells = size.height + start.y - event.screen_y
        self._dragged_cells = max(cells, 0)
        self._apply_size()

    def on_mouse_up(self) -> None:
        self._drag_start = None
        self.release_mouse()

    # a popup can take the mouse away in the middle of a drag.
    def on_mouse_release(self) -> None:
        self._drag_start = None

    def _apply_size(self) -> None:
        if self._dragged_cells is None:
            return
        # an inline size beats the zoom rules, so it is lifted while zoomed.
        cells = None if self.sized.is_maximized else self._dragged_cells
        if self.SIDE == "width":
            self.sized.styles.width = cells
        else:
            self.sized.styles.height = cells


class Divider(DragResize):
    """A blank column that sets the width of the pane to its left."""

    SIDE = "width"

    def __init__(self, target: Widget, *, id: str | None = None) -> None:
        """Make a divider for a pane.

        Parameters
        ----------
        target : Widget
            The pane that dragging the divider sizes.
        """

        super().__init__(id=id)
        self._target = target

    @property
    def sized(self) -> Widget:
        """The pane to the left."""

        return self._target

    def render(self) -> str:
        """Draw nothing."""

        return ""

    def on_mouse_down(self, event: events.MouseDown) -> None:
        if event.button == 1:
            self.start_drag(event)


class HeightDrag(DragResize):
    """Mixin that sets a pane's height from a drag on its title bar."""

    SIDE = "height"

    @property
    def sized(self) -> Widget:
        """The pane itself."""

        return self

    def on_mouse_down(self, event: events.MouseDown) -> None:
        # screen rows, since presses on children bubble up with their own.
        on_title = event.screen_y == self.region.y
        if event.button == 1 and on_title and not self.is_maximized:
            self.start_drag(event)
