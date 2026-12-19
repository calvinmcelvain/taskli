from typing import Any

from textual.app import App, ComposeResult
from textual.widgets import Input, OptionList

from taskli.models.dates import parse_due_date, parse_recurrence
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from taskli.tui.suggest import (
    DATE_SUGGESTIONS,
    REPEAT_SUGGESTIONS,
    SuggestInput,
    match_parents,
)
from utils import add_item, add_subtask, run_pilot, settle


def parent_rows(*rows: tuple[str, str, str]) -> list[tuple[str, TaskliItem]]:
    """Build (list, item) pairs from (list, id, text) rows."""

    return [
        (name, add_item(TaskliList(name=name), text, item_id=item_id))
        for name, item_id, text in rows
    ]


def matched(
    items: list[tuple[str, TaskliItem]], query: str, own_id: str = ""
) -> list[str]:
    return [i.id for i in match_parents(items, "work", query, own_id)]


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


class TestMatchParents:
    def test_empty_query_keeps_the_list_and_its_sublists_in_order(self):
        items = parent_rows(
            ("home", "1", "a"),
            ("work", "3", "b"),
            ("work.meetings", "2", "c"),
            ("workshop", "4", "d"),
        )

        assert matched(items, "") == ["3", "2"]

    def test_the_list_and_its_sublists_come_first(self):
        items = parent_rows(
            ("home", "1", "docs"),
            ("work", "2", "a docs page"),
            ("work.meetings", "3", "docs"),
        )

        assert matched(items, "docs") == ["2", "3", "1"]

    def test_id_prefix_comes_before_title(self):
        items = parent_rows(
            ("work", "1", "buy 2 eggs"),
            ("work", "2", "x"),
            ("work", "21", "y"),
            ("work", "12", "z"),
        )

        assert matched(items, "2") == ["2", "21", "1"]

    def test_better_title_matches_come_first(self):
        items = parent_rows(
            ("work", "1", "do a check"), ("work", "2", "write docs")
        )

        assert matched(items, "doc") == ["2", "1"]

    def test_the_description_is_not_searched(self):
        task_list = TaskliList(name="work")
        item = add_item(task_list, "a", description="docs")

        assert matched([("work", item)], "docs") == []

    def test_leaves_out_the_item_and_its_subtasks(self):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        add_subtask(task_list, "1", "child")
        add_item(task_list, "other", item_id="12")
        items = [
            ("work", task_list.get_item(item_id))
            for item_id in ("1", "1.1", "12")
        ]

        assert matched(items, "", own_id="1") == ["12"]


class TestSuggestions:
    def test_dates_parse(self):
        for _, value in DATE_SUGGESTIONS:
            assert parse_due_date(value) is not None

    def test_rules_parse(self):
        for _, value in REPEAT_SUGGESTIONS:
            assert parse_recurrence(value) is not None
