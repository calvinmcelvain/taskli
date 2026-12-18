from rich.text import Text

from taskli.tui.app import TaskliApp
from utils import resolve, run_pilot, save_items, settle

SHOW_BAR = "\x1b[?25h\x1b[5 q"
HIDE_CURSOR = "\x1b[?25l"
DEFAULT_SHAPE = "\x1b[0 q"


class RecordingDriver:
    """A driver for a real terminal that only keeps what is written."""

    is_headless = False
    is_inline = False

    def __init__(self) -> None:
        self.writes: list[str] = []

    def write(self, data: str) -> None:
        self.writes.append(data)

    def flush(self) -> None:
        pass


def draw_frame(app: TaskliApp, monkeypatch) -> list[str]:
    """Draw one frame as on a real terminal and return what was written."""

    driver = RecordingDriver()
    # no await inside, so nothing else reaches the fake driver.
    with monkeypatch.context() as patch:
        patch.setattr(app, "_driver", driver)
        app._display(app.screen, Text("frame"))

    return driver.writes


def unmount(app: TaskliApp, monkeypatch) -> list[str]:
    driver = RecordingDriver()
    with monkeypatch.context() as patch:
        patch.setattr(app, "_driver", driver)
        app.on_unmount()

    return driver.writes


class TestTerminalCursor:
    def test_is_a_bar_only_while_a_text_field_has_focus(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            on_tree = draw_frame(app, monkeypatch)

            await pilot.press("a")
            await settle(pilot)
            on_field = draw_frame(app, monkeypatch)

            assert on_tree[-1] == HIDE_CURSOR
            assert SHOW_BAR not in on_tree
            assert on_field[-1] == SHOW_BAR

        run_pilot(app, scenario)

    def test_has_the_default_shape_after_unmount(
        self, taskli_env, monkeypatch
    ):
        save_items(taskli_env, "work", "1")
        app = TaskliApp("work", resolve)

        async def scenario(pilot):
            await settle(pilot)
            await pilot.press("a")
            await settle(pilot)

            on_unmount = unmount(app, monkeypatch)
            later = draw_frame(app, monkeypatch)

            assert on_unmount == [DEFAULT_SHAPE]
            # the frame is still drawn, with no bar after it.
            assert any("frame" in data for data in later)
            assert SHOW_BAR not in later

        run_pilot(app, scenario)
