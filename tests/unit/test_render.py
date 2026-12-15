from datetime import date, datetime, timedelta

import pytest
from rich.console import Console

import taskli.render as render_module
from taskli.models.attributes import Priority
from taskli.models.lists import TaskliList
from taskli.models.trash import TrashEntry
from taskli.render import (
    render_agenda,
    render_change,
    render_error,
    render_hidden,
    render_item_details,
    render_items,
    render_list_names,
    render_list_tree,
    render_reminder,
    render_trash,
    render_value,
)
from utils import add_item, add_subtask, freeze_today


@pytest.fixture
def recording_console(monkeypatch):
    console = Console(record=True)
    monkeypatch.setattr(render_module, "_console", console)
    return console


@pytest.fixture
def recording_err_console(monkeypatch):
    console = Console(record=True)
    monkeypatch.setattr(render_module, "_err_console", console)
    return console


class TestRenderItems:
    def test_child_renders_as_own_row(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        child_line = next(line for line in lines if "beta" in line)
        assert "1.1" in child_line

    def test_child_row_indented_past_parent(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        parent_line = next(line for line in lines if "alpha" in line)
        child_line = next(line for line in lines if "beta" in line)
        assert child_line.index("beta") > parent_line.index("alpha")

    def test_grandchild_indented_past_child(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "alpha")
        add_subtask(todo, "1", "beta")
        add_subtask(todo, "1.1", "gamma")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        lines = out.splitlines()
        child_line = next(line for line in lines if "beta" in line)
        grandchild_line = next(line for line in lines if "gamma" in line)
        assert "1.1.1" in grandchild_line
        assert grandchild_line.index("gamma") > child_line.index("beta")

    def test_done_item_text_dim_and_strike(self, recording_console):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up")
        todo.get_item("1").mark_done()

        render_items("chores", todo.items)

        lines = recording_console.export_text(styles=True).splitlines()
        text_line = next(line for line in lines if "wash up" in line)
        assert "\x1b[2;9mwash up" in text_line

    def test_marker_colored_by_status(self, recording_console):
        todo = TaskliList(name="chores")
        add_item(todo, "aa")
        add_item(todo, "bb")
        todo.get_item("2").mark_in_progress()

        render_items("chores", todo.items)

        text = recording_console.export_text(styles=True)
        assert "☐" in text
        in_progress_line = next(
            line for line in text.splitlines() if "bb" in line
        )
        assert "\x1b[38;2;0;217;255m■" in in_progress_line

    def test_child_branch_glyphs(self, recording_console):
        todo = TaskliList(name="chores")
        add_item(todo, "root")
        add_subtask(todo, "1", "first")
        add_subtask(todo, "1", "last")

        render_items("chores", todo.items)

        lines = recording_console.export_text(styles=True).splitlines()
        assert "├──" in next(line for line in lines if "first" in line)
        assert "└──" in next(line for line in lines if "last" in line)

    def test_styled_cell_padding_not_colored(self, recording_console):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", priority=Priority.HIGH)

        render_items("chores", todo.items)

        lines = recording_console.export_text(styles=True).splitlines()
        row = next(line for line in lines if "high" in line)
        assert "\x1b[31mhigh\x1b[0m" in row

    def test_description_shows_pilcrow(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", description="scrub the tub")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "¶" in row

    def test_no_description_omits_pilcrow(self, capsys):
        todo = TaskliList(name="chores")
        add_item(todo, "wash up")

        render_items("chores", todo.items)

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "wash up" in line)
        assert "¶" not in row

    def test_planned_item_shows_start_after_pilcrow(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(
            todo,
            "wash up",
            description="scrub the tub",
            start_date=datetime(2026, 12, 20),
        )

        render_items("chores", todo.items)

        assert "wash up ¶ (starts 2026-12-20)" in capsys.readouterr().out

    def test_start_suffix_dim(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", start_date=datetime(2026, 12, 20))

        render_items("chores", todo.items)

        out = recording_console.export_text(styles=True)
        assert "\x1b[2m (starts 2026-12-20)" in out

    def test_started_item_omits_start(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", start_date=datetime(2026, 12, 13))

        render_items("chores", todo.items)

        assert "starts" not in capsys.readouterr().out

    def test_done_item_omits_start(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        todo = TaskliList(name="chores")
        add_item(todo, "wash up", start_date=datetime(2026, 12, 20))
        todo.get_item("1").mark_done()

        render_items("chores", todo.items)

        assert "starts" not in capsys.readouterr().out


class TestRenderListTree:
    def test_unrelated_lists_get_own_trees(self, capsys):
        lists = [TaskliList(name="work"), TaskliList(name="groceries")]

        render_list_tree(lists)

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        assert lines.index("work") < lines.index("groceries")

    def test_siblings_without_parent_get_own_trees(self, capsys):
        lists = [
            TaskliList(name="work.b"),
            TaskliList(name="home"),
            TaskliList(name="work.a"),
        ]

        render_list_tree(lists, delimiter="/")

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        assert lines.index("work/a") < lines.index("work/b")
        assert lines.index("work/b") < lines.index("home")

    def test_subtree_nests_under_head(self, capsys):
        lists = [
            TaskliList(name="work"),
            TaskliList(name="work.a"),
            TaskliList(name="work.a.deep"),
            TaskliList(name="work.b"),
        ]

        render_list_tree(lists)

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        labels = ["work", "├── a", "│   └── deep", "└── b"]
        assert [line for line in lines if line in labels] == labels

    def test_empty_prints_nothing(self, capsys):
        render_list_tree([])

        assert capsys.readouterr().out == ""


class TestRenderReminder:
    def test_shows_both_counts(self, capsys):
        render_reminder(2, 1)

        err = capsys.readouterr().err
        assert "2 overdue" in err
        assert "1 due today" in err

    def test_omits_zero_count(self, capsys):
        render_reminder(0, 1)

        err = capsys.readouterr().err
        assert "overdue" not in err
        assert "1 due today" in err

    def test_writes_to_stderr_not_stdout(self, capsys):
        render_reminder(1, 0)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert "1 overdue" in captured.err

    def test_bold_yellow_prefix(self, recording_err_console):
        render_reminder(1, 0)

        out = recording_err_console.export_text(styles=True)
        assert "\x1b[1;33m" in out


class TestRenderHidden:
    def test_singular(self, capsys):
        render_hidden(1)

        out = capsys.readouterr().out
        assert out == "1 planned task hidden (--planned shows it).\n"

    def test_plural(self, capsys):
        render_hidden(2)

        out = capsys.readouterr().out
        assert out == "2 planned tasks hidden (--planned shows them).\n"

    def test_dim(self, recording_console):
        render_hidden(1)

        out = recording_console.export_text(styles=True)
        assert "\x1b[2m1 planned task hidden" in out


class TestRenderError:
    def test_bold_red_prefix(self, recording_err_console):
        render_error("boom")

        out = recording_err_console.export_text(styles=True)
        assert "error:" in out
        assert "\x1b[1;31m" in out


class TestRenderChange:
    def test_plain_line(self, capsys):
        render_change("done", "2.1", "Write report", "work")

        assert capsys.readouterr().out == "✓ done #2.1 Write report (work)\n"

    def test_hash_styled_with_id(self, recording_console):
        render_change("done", "142", "Write report", "work")

        out = recording_console.export_text(styles=True)
        assert "\x1b[36m#142\x1b[0m" in out

    def test_bracket_text_printed_verbatim(self, capsys):
        render_change("added", "1", "fix [bug]", "work")

        assert "fix [bug]" in capsys.readouterr().out


class TestRenderValue:
    def test_bracket_value_printed_verbatim(self, capsys):
        render_value("[bold]/x/y[/bold]")

        assert "[bold]/x/y[/bold]" in capsys.readouterr().out


class TestRenderAgenda:
    def test_empty_rows_prints_dim_message(self, capsys):
        render_agenda([], [])

        out = capsys.readouterr().out
        assert "nothing on the agenda." in out

    def test_row_content(self, capsys):
        work = TaskliList(name="work")
        add_item(work, "chores")
        item = add_subtask(work, "1", "ship", due_date=datetime(2026, 9, 10))

        render_agenda([("work", item)], [])

        out = capsys.readouterr().out
        assert "work" in out
        assert "1.1" in out
        assert "ship" in out
        assert "2026-09-10" in out

    def test_display_name_uses_delimiter(self, capsys):
        work = TaskliList(name="work.meetings")
        item = add_item(work, "sync", due_date=datetime(2026, 9, 10))

        render_agenda([("work.meetings", item)], [], delimiter="/")

        out = capsys.readouterr().out
        assert "work/meetings" in out

    def test_description_shows_pilcrow(self, capsys):
        work = TaskliList(name="work")
        item = add_item(
            work,
            "sync",
            due_date=datetime(2026, 9, 10),
            description="agenda notes",
        )

        render_agenda([("work", item)], [])

        out = capsys.readouterr().out
        row = next(line for line in out.splitlines() if "sync" in line)
        assert "¶" in row

    def test_overdue_and_due_today_styled_differently(
        self, recording_console, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        overdue = add_item(work, "late", due_date=datetime(2026, 9, 6))
        due_today = add_item(work, "today", due_date=datetime(2026, 9, 7))

        render_agenda([("work", overdue), ("work", due_today)], [])

        lines = recording_console.export_text(styles=True).splitlines()
        overdue_line = next(line for line in lines if "2026-09-06" in line)
        due_today_line = next(line for line in lines if "2026-09-07" in line)
        assert "\x1b[31m" in overdue_line
        assert "\x1b[33m" in due_today_line

    def test_priority_column_between_task_and_due(self, capsys):
        work = TaskliList(name="work")
        item = add_item(work, "sync", due_date=datetime(2026, 9, 10))

        render_agenda([("work", item)], [])

        header = next(
            line
            for line in capsys.readouterr().out.splitlines()
            if "Priority" in line
        )
        assert header.index("Task") < header.index("Priority")
        assert header.index("Priority") < header.index("Due")

    def test_rows_show_priority_labels(self, capsys):
        work = TaskliList(name="work")
        urgent = add_item(
            work,
            "urgent",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )
        chill = add_item(
            work,
            "chill",
            priority=Priority.LOW,
            due_date=datetime(2026, 9, 11),
        )

        render_agenda([("work", urgent), ("work", chill)], [])

        lines = capsys.readouterr().out.splitlines()
        assert "high" in next(line for line in lines if "urgent" in line)
        assert "low" in next(line for line in lines if "chill" in line)

    def test_priority_styled_by_registry_color(self, recording_console):
        work = TaskliList(name="work")
        urgent = add_item(
            work,
            "urgent",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )
        chill = add_item(
            work,
            "chill",
            priority=Priority.LOW,
            due_date=datetime(2026, 9, 11),
        )

        render_agenda([("work", urgent), ("work", chill)], [])

        lines = recording_console.export_text(styles=True).splitlines()
        urgent_line = next(line for line in lines if "urgent" in line)
        chill_line = next(line for line in lines if "chill" in line)
        assert "\x1b[31mhigh\x1b[0m" in urgent_line
        assert "\x1b[32mlow\x1b[0m" in chill_line

    def test_due_only_prints_bare_table(self, capsys):
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            priority=Priority.HIGH,
            due_date=datetime(2026, 9, 10),
        )

        render_agenda([("work", item)], [])

        assert capsys.readouterr().out.splitlines() == [
            "┏━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━┓",
            "┃ List ┃ Task      ┃ Priority ┃ Due        ┃",
            "┡━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━┩",
            "│ work │ ☐ 1. ship │ high     │ 2026-09-10 │",
            "└──────┴───────────┴──────────┴────────────┘",
        ]

    def test_planned_only_prints_one_section(self, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            priority=Priority.HIGH,
            start_date=datetime(2026, 9, 10),
        )

        render_agenda([], [("work", item)])

        assert capsys.readouterr().out.splitlines() == [
            "planned",
            "┏━━━━━━┳━━━━━━━━━━━┳━━━━━━━━━━┳━━━━━━━━━━━━┳━━━━━┓",
            "┃ List ┃ Task      ┃ Priority ┃ Start      ┃ Due ┃",
            "┡━━━━━━╇━━━━━━━━━━━╇━━━━━━━━━━╇━━━━━━━━━━━━╇━━━━━┩",
            "│ work │ ☐ 1. ship │ high     │ 2026-09-10 │     │",
            "└──────┴───────────┴──────────┴────────────┴─────┘",
        ]

    def test_both_sections_labeled_bold(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        due = add_item(work, "ship", due_date=datetime(2026, 9, 8))
        planned = add_item(work, "later", start_date=datetime(2026, 9, 9))

        render_agenda([("work", due)], [("work", planned)])

        lines = recording_console.export_text(styles=True).splitlines()
        ship = next(i for i, line in enumerate(lines) if "ship" in line)
        later = next(i for i, line in enumerate(lines) if "later" in line)
        assert lines.index("\x1b[1mdue\x1b[0m") < ship
        assert ship < lines.index("\x1b[1mplanned\x1b[0m") < later

    def test_planned_due_date_keeps_style(
        self, recording_console, monkeypatch
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        item = add_item(
            work,
            "ship",
            start_date=datetime(2026, 9, 8),
            due_date=datetime(2026, 9, 7),
        )

        render_agenda([], [("work", item)])

        out = recording_console.export_text(styles=True)
        assert "\x1b[33m2026-09-07\x1b[0m" in out


class TestRenderTrash:
    def test_empty_prints_dim_message(self, recording_console):
        render_trash([])

        out = recording_console.export_text(styles=True)
        assert "\x1b[2mthe trash is empty.\x1b[0m" in out

    def test_rows_numbered_in_given_order(self, capsys):
        work = TaskliList(name="work")
        ship = add_item(work, "ship")
        home = TaskliList(name="home")
        add_item(home, "shop")
        milk = add_subtask(home, "1", "milk")
        entries = [
            TrashEntry.from_item(work, ship, datetime(2026, 12, 12, 14, 3)),
            TrashEntry.from_item(home, milk, datetime(2026, 12, 11, 9, 40)),
        ]

        render_trash(entries)

        lines = capsys.readouterr().out.splitlines()
        header = next(line for line in lines if "Removed" in line)
        rows = [
            [cell.strip() for cell in line.split("│")[1:-1]]
            for line in lines
            if line.startswith("│")
        ]
        assert header.index("#") < header.index("Task")
        assert header.index("Task") < header.index("From")
        assert header.index("From") < header.index("Removed")
        assert rows == [
            ["1", "☐ ship", "work / 1", "2026-12-12 14:03"],
            ["2", "☐ milk", "home / 1.1", "2026-12-11 09:40"],
        ]

    def test_subtask_rows_only_fill_task(self, capsys):
        work = TaskliList(name="work")
        ship = add_item(work, "ship")
        add_subtask(work, "1", "cut branch")
        add_subtask(work, "1", "tag build")
        entry = TrashEntry.from_item(work, ship, datetime(2026, 12, 12, 14, 3))

        render_trash([entry])

        rows = [
            [cell.strip() for cell in line.split("│")[1:-1]]
            for line in capsys.readouterr().out.splitlines()
            if line.startswith("│")
        ]
        assert rows[1:] == [
            ["", "├── ☐ cut branch", "", ""],
            ["", "└── ☐ tag build", "", ""],
        ]

    def test_from_uses_delimiter(self, capsys):
        work = TaskliList(name="work.meetings")
        sync = add_item(work, "sync")
        entry = TrashEntry.from_item(work, sync, datetime(2026, 12, 12))

        render_trash([entry], delimiter="/")

        assert "work/meetings / 1" in capsys.readouterr().out

    def test_brackets_printed_verbatim(self, capsys):
        work = TaskliList(name="work[red]")
        bug = add_item(work, "fix [bold]bug")
        entry = TrashEntry.from_item(work, bug, datetime(2026, 12, 12))

        render_trash([entry])

        out = capsys.readouterr().out
        assert "fix [bold]bug" in out
        assert "work[red] / 1" in out


class TestRenderItemDetails:
    def test_panel_shows_text_title_and_tags(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship the release", tags=["urgent", "api"])

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "ship the release" in out
        assert "work / 1" in out
        assert "urgent, api" in out

    def test_title_uses_delimiter(self, recording_console):
        work = TaskliList(name="work.releases")
        add_item(work, "ship")

        render_item_details(work, work.items[0], delimiter="/")

        assert "work/releases / 1" in recording_console.export_text()

    def test_description_block_rendered(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship", description="line one\nline two")

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "description" in out
        assert "line one" in out
        assert "line two" in out

    def test_description_absent_without_description(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship")

        render_item_details(work, work.items[0])

        assert "description" not in recording_console.export_text()

    def test_subtask_block_lists_children(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "parent")
        add_subtask(work, "1", "first child")
        add_subtask(work, "1", "second child")

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "subtasks" in out
        assert "first child" in out
        assert "1.1." in out
        assert "☐" in out

    def test_subtask_block_absent_without_children(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "lonely")

        render_item_details(work, work.items[0])

        assert "subtasks" not in recording_console.export_text()

    def test_priority_value_carries_color_span(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship", priority=Priority.HIGH)

        render_item_details(work, work.items[0])

        lines = recording_console.export_text(styles=True).splitlines()
        row = next(line for line in lines if "high" in line)
        assert "\x1b[31mhigh\x1b[0m" in row

    @pytest.mark.parametrize(
        ("offset", "hint"),
        [
            (0, "today"),
            (1, "tomorrow"),
            (-1, "yesterday"),
            (3, "in 3 days"),
            (-3, "3 days ago"),
        ],
        ids=["today", "tomorrow", "yesterday", "future", "past"],
    )
    def test_due_row_relative_hint(
        self, recording_console, monkeypatch, offset, hint
    ):
        freeze_today(monkeypatch, date(2026, 9, 7))
        work = TaskliList(name="work")
        due = datetime(2026, 9, 7) + timedelta(days=offset)
        add_item(work, "ship", due_date=due)

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert due.date().isoformat() in out
        assert hint in out

    def test_start_row_before_due(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        work = TaskliList(name="work")
        add_item(
            work,
            "ship",
            start_date=datetime(2026, 12, 20),
            due_date=datetime(2026, 12, 23),
        )

        render_item_details(work, work.items[0])

        out = recording_console.export_text()
        assert "2026-12-20 (in 7 days)" in out
        assert out.index("start ") < out.index("due ")

    def test_start_row_shown_when_done(self, recording_console, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 13))
        work = TaskliList(name="work")
        add_item(work, "ship", start_date=datetime(2026, 12, 12))
        work.get_item("1").mark_done()

        render_item_details(work, work.items[0])

        assert "2026-12-12 (yesterday)" in recording_console.export_text()

    def test_start_row_absent_without_start_date(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "ship")

        render_item_details(work, work.items[0])

        assert "start" not in recording_console.export_text()

    def test_done_item_header_struck(self, recording_console):
        work = TaskliList(name="work")
        add_item(work, "done deal")
        work.get_item("1").mark_done()

        render_item_details(work, work.items[0])

        lines = recording_console.export_text(styles=True).splitlines()
        header_line = next(line for line in lines if "done deal" in line)
        assert "\x1b[1;9m" in header_line


class TestRenderListNames:
    def test_default_list_bold_siblings_plain(self, recording_console):
        render_list_names([("alpha", None), ("beta", None)], "alpha")

        lines = recording_console.export_text(styles=True).splitlines()
        assert "\x1b[1malpha\x1b[0m" in next(
            line for line in lines if "alpha" in line
        )
        assert "\x1b[1mbeta" not in next(
            line for line in lines if "beta" in line
        )
