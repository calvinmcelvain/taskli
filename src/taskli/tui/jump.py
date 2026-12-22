"""Jump mode: a letter on each tab and pane, pressed to go there."""

from collections.abc import Sequence
from typing import ClassVar

from textual import events
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.screen import ModalScreen
from textual.widget import Widget
from textual.widgets import Label

from .outline import framed

TAB_KEYS = "asdfg"
PANE_KEYS = "jkl;"


class JumpScreen(ModalScreen[Widget | None]):
    """Label the targets and return the one whose letter is pressed."""

    CSS_PATH = "_css/forms.tcss"

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,ctrl+o", "cancel", "Cancel", show=False)
    ]

    def __init__(
        self, tabs: Sequence[Widget], panes: Sequence[Widget]
    ) -> None:
        """Assign letters to the targets by position."""

        super().__init__()
        self._targets = dict(zip(TAB_KEYS, tabs, strict=False))
        self._targets.update(zip(PANE_KEYS, panes, strict=False))

    def compose(self) -> ComposeResult:
        # the labels are placed for this size only.
        self._opened_size = self.app.size
        for key, target in self._targets.items():
            area = framed(target)
            label = Label(key)
            label.styles.offset = (area.region.x, area.region.y)
            yield label

    def on_key(self, event: events.Key) -> None:
        target = self._targets.get(event.character or "")
        if target is not None:
            event.stop()
            self.dismiss(target)

    def on_resize(self, event: events.Resize) -> None:
        # one resize can arrive twice, the second after the dismiss.
        if self.is_current and event.size != self._opened_size:
            self.dismiss(None)

    def action_cancel(self) -> None:
        self.dismiss(None)
