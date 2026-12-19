from typing import Any

import pytest
from textual.app import App
from textual.widgets import Input, OptionList, Select, Static, TextArea

from taskli.commands._shared import resolve_modifiers
from taskli.commands.result import CommandResult
from taskli.exceptions import InvalidModifierValueError, TaskliError
from taskli.models import registry
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from taskli.models.query import Filter
from taskli.tui.app import TaskliApp
from taskli.tui.forms import (
    ColorPicker,
    ConfirmDialog,
    FilterForm,
    ItemForm,
    ListPicker,
    NameForm,
    filter_from_values,
    item_modifiers,
)
from taskli.tui.suggest import SuggestInput
from utils import add_item, resolve, run_pilot, save_items, settle

# one value per modifier name the item form can emit.
REPRESENTATIVE_MODIFIERS: dict[str, object] = {
    "text": "write docs",
    "priority": "high",
    "due_date": "tomorrow",
    "start_date": "tomorrow",
    "recurrence": "week",
    "description": "notes",
    "tags": ["a"],
}

FORM_VALUES = {
    "text": "write docs",
    "priority": "high",
    "due": "tomorrow",
    "start": "",
    "tag": "a, b",
    "every": "week",
    "description": "first line",
    "under": "",
}


class Host(App[None]):
    def __init__(self, screen: Any) -> None:
        super().__init__()
        self.modal = screen
        self.results: list[Any] = []

    def on_mount(self) -> None:
        self.push_screen(self.modal, self.results.append)


def run_form(form: Any, scenario: Any) -> Host:
    app = Host(form)
    run_pilot(app, lambda pilot: scenario(app, pilot))

    return app


def error_text(app: Host) -> str:
    return str(app.screen.query_one("#error", Static).content)


def under_labels(app: App[Any]) -> list[str]:
    field = app.screen.query_one("#under", Input)
    assert field.parent is not None
    menu = field.parent.query_one(OptionList)

    return [str(option.prompt) for option in menu.options]


def fill_item_form(app: Host) -> None:
    screen = app.screen
    screen.query_one("#text", Input).value = FORM_VALUES["text"]
    screen.query_one("#priority", Select).value = FORM_VALUES["priority"]
    screen.query_one("#due", Input).value = FORM_VALUES["due"]
    screen.query_one("#tag", Input).value = FORM_VALUES["tag"]
    screen.query_one("#every", Input).value = FORM_VALUES["every"]
    screen.query_one("#description", TextArea).text = FORM_VALUES[
        "description"
    ]


class TestItemForm:
    def test_submit_passes_values_and_dismisses_with_result(self):
        seen: list[dict[str, str]] = []
        result: CommandResult = CommandResult(messages=["ok"])

        def submit(values: dict[str, str]) -> CommandResult:
            seen.append(values)
            return result

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            fill_item_form(app)
            await pilot.press("ctrl+s")
            await settle(pilot)

        app = run_form(ItemForm("Add", submit), scenario)

        assert seen == [FORM_VALUES]
        assert app.results == [result]

    def test_empty_under_is_empty_string(self):
        seen: list[dict[str, str]] = []

        def submit(values: dict[str, str]) -> CommandResult:
            seen.append(values)
            return CommandResult()

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#text", Input).value = "x"
            await pilot.press("ctrl+s")
            await settle(pilot)

        run_form(ItemForm("Add", submit), scenario)

        assert seen[0]["under"] == ""
        assert seen[0]["priority"] == ""

    def test_under_and_initial_values(self):
        seen: list[dict[str, str]] = []

        def submit(values: dict[str, str]) -> CommandResult:
            seen.append(values)
            return CommandResult()

        initial = {"text": "old", "priority": "low", "under": "142"}

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)

        run_form(ItemForm("Edit", submit, initial), scenario)

        assert seen[0]["text"] == "old"
        assert seen[0]["priority"] == "low"
        assert seen[0]["under"] == "142"

    def test_error_stays_open(self):
        def submit(values: dict[str, str]) -> CommandResult:
            raise TaskliError("item 9 not found.")

        form = ItemForm("Add", submit)

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#text", Input).value = "x"
            await pilot.press("ctrl+s")
            await settle(pilot)
            assert app.screen is form
            assert error_text(app) == "item 9 not found."

        app = run_form(form, scenario)

        assert app.results == []

    def test_text_is_required(self):
        calls: list[dict[str, str]] = []

        def submit(values: dict[str, str]) -> CommandResult:
            calls.append(values)
            return CommandResult()

        form = ItemForm("Add", submit)

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("ctrl+s")
            await settle(pilot)
            assert app.screen is form
            assert error_text(app) == "text is required."

        run_form(form, scenario)

        assert calls == []

    def test_escape_dismisses_none(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("escape")
            await settle(pilot)

        form = ItemForm("Add", lambda values: CommandResult())
        app = run_form(form, scenario)

        assert app.results == [None]


class TestItemFormSuggestions:
    def run(self, scenario: Any) -> tuple[Host, list[dict[str, str]]]:
        seen: list[dict[str, str]] = []

        def submit(values: dict[str, str]) -> CommandResult:
            seen.append(values)
            return CommandResult()

        async def focused(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#text", Input).value = "x"
            app.screen.query_one("#every", Input).focus()
            await settle(pilot)
            await scenario(app, pilot)
            await settle(pilot)

        return run_form(ItemForm("Add", submit), focused), seen

    def test_enter_picks_then_saves(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await pilot.press("down", "down", "down", "enter")
            await settle(pilot)
            assert app.screen.query_one("#every", Input).value == "2 weeks"
            await pilot.press("enter")

        _, seen = self.run(scenario)

        assert [values["every"] for values in seen] == ["2 weeks"]

    def test_enter_with_nothing_picked_saves(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await pilot.press("enter")

        _, seen = self.run(scenario)

        assert [values["every"] for values in seen] == [""]

    def test_click_picks_and_keeps_focus(self):
        async def scenario(app: Host, pilot: Any) -> None:
            field = app.screen.query_one("#every", Input)
            assert field.parent is not None
            menu = field.parent.query_one(OptionList)
            await pilot.click(menu, offset=(2, 1))
            await settle(pilot)
            assert field.value == "week"
            assert field.has_focus

        _, seen = self.run(scenario)

        assert seen == []

    def test_escape_closes_the_popup(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await pilot.press("down", "escape")

        app, seen = self.run(scenario)

        assert app.results == [None]
        assert seen == []

    def test_filter_form_has_none(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            assert not app.screen.query(SuggestInput)

        run_form(FilterForm(), scenario)


class TestItemFormUnder:
    def run(
        self, scenario: Any, *texts: str, own_id: str = ""
    ) -> list[dict[str, str]]:
        task_list = TaskliList(name="work")
        parents = [("work", add_item(task_list, text)) for text in texts]
        seen: list[dict[str, str]] = []

        def submit(values: dict[str, str]) -> CommandResult:
            seen.append(values)
            return CommandResult()

        form = ItemForm(
            "Add", submit, parents=parents, list_name="work", own_id=own_id
        )

        async def focused(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#text", Input).value = "x"
            app.screen.query_one("#under", Input).focus()
            await settle(pilot)
            await scenario(app, pilot)
            await settle(pilot)

        run_form(form, focused)

        return seen

    def test_picking_a_row_fills_in_its_id(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await pilot.press("down", "down", "enter")
            await settle(pilot)
            assert app.screen.query_one("#under", Input).value == "2"
            await pilot.press("enter")

        seen = self.run(scenario, "first", "second")

        assert [values["under"] for values in seen] == ["2"]

    def test_a_typed_id_saves_as_typed(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await pilot.press("9", "enter")

        seen = self.run(scenario, "first")

        assert [values["under"] for values in seen] == ["9"]

    def test_leaves_out_the_edited_item(self):
        async def scenario(app: Host, pilot: Any) -> None:
            assert under_labels(app) == ["2  second"]

        self.run(scenario, "first", "second", own_id="1")

    def test_brackets_in_a_title_are_shown_as_typed(self):
        async def scenario(app: Host, pilot: Any) -> None:
            assert under_labels(app) == ["1  [bold]x[/] [/oops"]

        self.run(scenario, "[bold]x[/] [/oops")


class TestItemFormParents:
    @pytest.mark.parametrize(
        ("key", "expected"),
        [("a", ["1  task 1", "2  task 2"]), ("e", ["2  task 2"])],
    )
    def test_the_opener_passes_the_open_tasks(self, taskli_env, key, expected):
        save_items(taskli_env, "work", "1", "2")
        app = TaskliApp("work", resolve)

        async def scenario(pilot: Any) -> None:
            await settle(pilot)
            await pilot.press(key)
            await settle(pilot)
            app.screen.query_one("#under", Input).focus()
            await settle(pilot)

            assert under_labels(app) == expected

        run_pilot(app, scenario)


class TestItemModifiers:
    def test_add_leaves_out_empty_fields(self):
        values = {**FORM_VALUES, "start": "", "description": ""}

        assert item_modifiers(values, editing=False) == {
            "priority": "high",
            "due_date": "tomorrow",
            "recurrence": "week",
            "tags": ["a", "b"],
        }

    def test_edit_keeps_empty_fields_to_clear_them(self):
        values = {**FORM_VALUES, "priority": "", "due": "", "tag": ""}

        modifiers = item_modifiers(values, editing=True)

        assert modifiers["text"] == "write docs"
        assert modifiers["due_date"] == ""
        assert modifiers["tags"] == []
        assert "priority" not in modifiers


class TestItemModifierParity:
    def test_every_emitted_name_is_a_registry_attribute(self):
        emitted = set(item_modifiers(FORM_VALUES, editing=True))

        assert emitted == set(REPRESENTATIVE_MODIFIERS)
        assert emitted <= set(registry.ATTRIBUTES)

    def test_adding_only_emits_names_an_add_can_take(self):
        emitted = set(item_modifiers(FORM_VALUES, editing=False))

        for name in emitted:
            assert "add" in registry.ATTRIBUTES[name].modifier_ops

    def test_editing_only_emits_names_an_edit_can_take(self):
        for name in item_modifiers(FORM_VALUES, editing=True):
            assert "edit" in registry.ATTRIBUTES[name].modifier_ops

    def test_the_commands_accept_every_emitted_name(self):
        typed = resolve_modifiers(dict(REPRESENTATIVE_MODIFIERS))

        assert set(typed) == set(REPRESENTATIVE_MODIFIERS)


class TestFilterForm:
    def test_builds_filter_that_matches(self):
        task_list = TaskliList(name="t")
        high = add_item(task_list, "a", priority=Priority.HIGH)
        low = add_item(task_list, "b", priority=Priority.LOW)

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#filter-priority", Select).value = "high"
            await pilot.press("ctrl+s")
            await settle(pilot)

        app = run_form(FilterForm(), scenario)

        [item_filter] = app.results
        assert isinstance(item_filter, Filter)
        assert item_filter.matches(high)
        assert not item_filter.matches(low)

    def test_tag_and_due_fields(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            screen = app.screen
            screen.query_one("#filter-tags", Input).value = "x"
            # one tag only: the placeholder says so.
            assert screen.query_one("#filter-tags", Input).placeholder == "tag"
            screen.query_one("#filter-due_date", Input).value = "today, none"
            await pilot.press("enter")
            await settle(pilot)

        app = run_form(FilterForm(), scenario)

        [item_filter] = app.results
        assert len(item_filter.criteria) == 1
        assert len(item_filter.any_of) == 2

    def test_bad_value_shows_error_and_stays_open(self):
        form = FilterForm()

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#filter-due_date", Input).value = "notadate"
            await pilot.press("ctrl+s")
            await settle(pilot)
            assert app.screen is form
            assert error_text(app)

        app = run_form(form, scenario)

        assert app.results == []

    def test_empty_form_gives_inactive_filter(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("ctrl+s")
            await settle(pilot)

        app = run_form(FilterForm(), scenario)

        [item_filter] = app.results
        assert not item_filter.active

    def test_escape_dismisses_none(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("escape")
            await settle(pilot)

        app = run_form(FilterForm(), scenario)

        assert app.results == [None]

    def test_unparseable_priority_raises_modifier_error(self):
        try:
            filter_from_values({"priority": "urgent"})
        except InvalidModifierValueError as error:
            assert "priority" in str(error)
        else:
            raise AssertionError("expected InvalidModifierValueError")

    def test_a_tag_field_takes_its_first_token_only(self):
        item_filter = filter_from_values({"tags": "a, b"})

        assert [c.operand for c in item_filter.criteria] == ["a"]


class TestListPicker:
    names = ["work", "work.meetings", "home"]

    def pick(self, keys: list[str]) -> list[Any]:
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press(*keys)
            await settle(pilot)

        return run_form(ListPicker(self.names), scenario).results

    def test_typing_filters_and_enter_picks(self):
        assert self.pick(["h", "o", "m", "enter"]) == ["home"]

    def test_filters_options(self):
        counts: list[int] = []

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("w", "o", "r", "k")
            await settle(pilot)
            counts.append(app.screen.query_one(OptionList).option_count)

        run_form(ListPicker(self.names), scenario)

        assert counts == [2]

    def test_enter_with_no_query_picks_first(self):
        assert self.pick(["enter"]) == ["work"]

    def test_down_moves_highlight(self):
        assert self.pick(["down", "enter"]) == ["work.meetings"]

    def test_up_moves_highlight(self):
        assert self.pick(["down", "up", "enter"]) == ["work"]

    def test_unknown_name_is_returned_as_typed(self):
        assert self.pick(["z", "z", "z", "enter"]) == ["zzz"]

    def test_selecting_an_option(self):
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            matches = app.screen.query_one(OptionList)
            matches.highlighted = 2
            matches.action_select()
            await settle(pilot)

        assert run_form(ListPicker(self.names), scenario).results == ["home"]

    def test_escape_dismisses_none(self):
        assert self.pick(["escape"]) == [None]


class TestConfirmDialog:
    def answer(self, key: str) -> list[Any]:
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press(key)
            await settle(pilot)

        return run_form(ConfirmDialog("delete work?"), scenario).results

    def test_y_confirms(self):
        assert self.answer("y") == [True]

    def test_n_declines(self):
        assert self.answer("n") == [False]

    def test_escape_declines(self):
        assert self.answer("escape") == [False]


class TestColorPicker:
    def pick(self, keys: list[str], current: str | None = None) -> list[Any]:
        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press(*keys)
            await settle(pilot)

        return run_form(ColorPicker(current), scenario).results

    def test_enter_picks_highlighted(self):
        assert self.pick(["down", "enter"]) == ["red"]

    def test_starts_on_current_color(self):
        assert self.pick(["enter"], current="Blue") == ["blue"]

    def test_unknown_current_color_starts_first(self):
        assert self.pick(["enter"], current="nope") == ["white"]

    def test_escape_dismisses_none(self):
        assert self.pick(["escape"]) == [None]


class TestNameForm:
    def test_submit_passes_name(self):
        seen: list[str] = []
        result: CommandResult = CommandResult(messages=["created"])

        def submit(name: str) -> CommandResult:
            seen.append(name)
            return result

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#name", Input).value = " inbox "
            await pilot.press("enter")
            await settle(pilot)

        app = run_form(NameForm("New list", submit), scenario)

        assert seen == ["inbox"]
        assert app.results == [result]

    def test_error_stays_open(self):
        def submit(name: str) -> CommandResult:
            raise TaskliError("list 'inbox' already exists.")

        form = NameForm("New list", submit)

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            app.screen.query_one("#name", Input).value = "inbox"
            await pilot.press("ctrl+s")
            await settle(pilot)
            assert app.screen is form
            assert error_text(app) == "list 'inbox' already exists."

        app = run_form(form, scenario)

        assert app.results == []

    def test_blank_name_is_refused(self):
        form = NameForm("New list", lambda name: CommandResult())

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("enter")
            await settle(pilot)
            assert app.screen is form
            assert error_text(app) == "a name is required."

        assert run_form(form, scenario).results == []

    def test_escape_dismisses_none(self):
        form = NameForm("Rename", lambda name: CommandResult(), "old")

        async def scenario(app: Host, pilot: Any) -> None:
            await settle(pilot)
            await pilot.press("escape")
            await settle(pilot)

        assert run_form(form, scenario).results == [None]
