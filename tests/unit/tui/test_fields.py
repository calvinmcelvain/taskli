from collections.abc import Awaitable, Callable
from typing import Any

from textual.app import App, ComposeResult
from textual.containers import VerticalScroll
from textual.geometry import Offset, Region
from textual.strip import Strip
from textual.widget import Widget
from textual.widgets import Input, Select, TextArea

from taskli.commands.result import CommandResult
from taskli.tui.fields import QueryField, caret_offset
from taskli.tui.forms import ItemForm
from utils import run_pilot, settle


class Host(App[None]):
    def on_mount(self) -> None:
        self.push_screen(ItemForm("Add", lambda values: CommandResult()))


def run_scenario(
    scenario: Callable[[Any], Awaitable[None]],
    size: tuple[int, int] = (140, 40),
) -> None:
    async def settled(pilot: Any) -> None:
        await settle(pilot)
        await scenario(pilot)

    run_pilot(Host(), settled, size=size)


class TestCaretInInput:
    def test_follows_the_cursor(self):
        async def scenario(pilot: Any) -> None:
            field = pilot.app.screen.query_one("#text", Input)
            field.value = "write docs"
            field.cursor_position = 3
            await settle(pilot)

            region = field.content_region
            expected = Offset(region.x + 3, region.y)
            assert caret_offset(pilot.app.screen) == expected

        run_scenario(scenario)

    def test_at_end_of_value(self):
        async def scenario(pilot: Any) -> None:
            field = pilot.app.screen.query_one("#text", Input)
            field.value = "docs"
            field.cursor_position = 4
            await settle(pilot)

            region = field.content_region
            expected = Offset(region.x + 4, region.y)
            assert caret_offset(pilot.app.screen) == expected

        run_scenario(scenario)


class TestCaretInDescription:
    def test_follows_the_cursor(self):
        async def scenario(pilot: Any) -> None:
            field = pilot.app.screen.query_one("#description", TextArea)
            field.focus()
            field.text = "first\nsecond"
            field.move_cursor((1, 2))
            await settle(pilot)

            region = field.content_region
            expected = Offset(region.x + 2, region.y + 1)
            assert caret_offset(pilot.app.screen) == expected

        run_scenario(scenario)


def painted_lines(field: Widget) -> list[Strip]:
    return field.render_lines(Region(0, 0, *field.outer_size))


class TestNoPaintedCursor:
    def test_input_looks_the_same_wherever_the_caret_is(self):
        async def scenario(pilot: Any) -> None:
            field = pilot.app.screen.query_one("#text", Input)
            # so a painted cursor can't be missed between two blinks.
            field.cursor_blink = False
            field.value = "write docs"
            field.cursor_position = 1
            await settle(pilot)
            before = painted_lines(field)

            field.cursor_position = 6
            await settle(pilot)

            assert field.has_focus
            assert "write docs" in "".join(line.text for line in before)
            assert painted_lines(field) == before

        run_scenario(scenario)

    def test_text_area_looks_the_same_wherever_the_caret_is(self):
        async def scenario(pilot: Any) -> None:
            field = pilot.app.screen.query_one("#description", TextArea)
            field.focus()
            field.cursor_blink = False
            field.text = "write docs"
            # one line, since the caret's line is highlighted.
            field.move_cursor((0, 1))
            await settle(pilot)
            before = painted_lines(field)

            field.move_cursor((0, 6))
            await settle(pilot)

            assert field.has_focus
            assert "write docs" in "".join(line.text for line in before)
            assert painted_lines(field) == before

        run_scenario(scenario)


class QueryHost(App[None]):
    def __init__(self) -> None:
        super().__init__()
        self.steps: list[int] = []

    def compose(self) -> ComposeResult:
        yield QueryField()

    def on_query_field_leave(self, event: QueryField.Leave) -> None:
        self.steps.append(event.step)


class TestQueryField:
    def test_up_and_down_ask_to_leave(self):
        app = QueryHost()

        async def scenario(pilot: Any) -> None:
            await pilot.press("up", "down")
            await settle(pilot)

            assert app.steps == [-1, 1]

        run_pilot(app, scenario)


class TestNoCaret:
    def test_when_a_non_field_has_focus(self):
        async def scenario(pilot: Any) -> None:
            pilot.app.screen.query_one("#priority", Select).focus()
            await settle(pilot)

            assert caret_offset(pilot.app.screen) is None

        run_scenario(scenario)

    def test_when_the_field_is_scrolled_out_of_view(self):
        async def scenario(pilot: Any) -> None:
            screen = pilot.app.screen
            fields = screen.query_one("#fields", VerticalScroll)
            fields.scroll_end(animate=False)
            await settle(pilot)

            assert fields.scroll_offset.y > 0
            assert screen.focused is screen.query_one("#text", Input)
            assert caret_offset(screen) is None

        run_scenario(scenario, size=(80, 14))
