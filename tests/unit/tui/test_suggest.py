from typing import Any

from textual.app import App, ComposeResult
from textual.widgets import Input, OptionList

from taskli.models.dates import parse_due_date, parse_recurrence
from taskli.tui.suggest import (
    DATE_SUGGESTIONS,
    REPEAT_SUGGESTIONS,
    SuggestInput,
)
from utils import run_pilot, settle


class SuggestHost(App[None]):
    def __init__(self, value: str = "") -> None:
        super().__init__()
        self.value = value
        self.submitted: list[str] = []

    def compose(self) -> ComposeResult:
        yield SuggestInput(DATE_SUGGESTIONS, self.value, input_id="due")
        yield Input(id="other")

    def on_mount(self) -> None:
        # the nested input mounts after auto focus has picked a widget.
        self.call_after_refresh(self.query_one("#due", Input).focus)

    def on_input_submitted(self, event: Input.Submitted) -> None:
        self.submitted.append(event.value)


def run_keys(keys: list[str], value: str = "") -> dict[str, Any]:
    app = SuggestHost(value)
    seen: dict[str, Any] = {}

    async def scenario(pilot: Any) -> None:
        await settle(pilot)
        if keys:
            await pilot.press(*keys)
            await settle(pilot)
        menu = app.query_one(OptionList)
        seen["shown"] = menu.display
        seen["labels"] = [str(option.prompt) for option in menu.options]
        seen["highlighted"] = menu.highlighted
        seen["value"] = app.query_one("#due", Input).value
        seen["submitted"] = app.submitted

    run_pilot(app, scenario)

    return seen


class TestSuggestInput:
    def test_shows_all_on_focus_with_nothing_highlighted(self):
        seen = run_keys([])

        assert seen["shown"]
        assert seen["labels"] == [label for label, _ in DATE_SUGGESTIONS]
        assert seen["highlighted"] is None

    def test_down_then_enter_picks_without_submitting(self):
        seen = run_keys(["down", "down", "enter"])

        assert seen["value"] == "tomorrow"
        assert not seen["shown"]
        assert seen["submitted"] == []

    def test_down_reopens_the_list_after_a_pick(self):
        seen = run_keys(["down", "enter", "down"])

        assert seen["shown"]
        assert seen["labels"] == [label for label, _ in DATE_SUGGESTIONS]
        assert seen["highlighted"] == 0

    def test_up_from_first_clears_highlight(self):
        seen = run_keys(["down", "up", "enter"])

        assert seen["highlighted"] is None
        assert seen["submitted"] == [""]

    def test_down_stops_at_the_last(self):
        seen = run_keys(["down"] * 8)

        assert seen["highlighted"] == len(DATE_SUGGESTIONS) - 1

    def test_typing_narrows(self):
        seen = run_keys(["t", "o", "m"])

        assert seen["labels"] == ["tomorrow"]

    def test_hides_when_nothing_matches(self):
        seen = run_keys(["1", "2", "-", "2", "0"])

        assert not seen["shown"]
        assert seen["value"] == "12-20"

    def test_unchanged_prefill_shows_all(self):
        seen = run_keys([], value="01-02-2030")

        assert len(seen["labels"]) == len(DATE_SUGGESTIONS)

    def test_tab_hides_the_list(self):
        seen = run_keys(["tab"])

        assert not seen["shown"]


class TestSuggestions:
    def test_dates_parse(self):
        for _, value in DATE_SUGGESTIONS:
            assert parse_due_date(value) is not None

    def test_rules_parse(self):
        for _, value in REPEAT_SUGGESTIONS:
            assert parse_recurrence(value) is not None
