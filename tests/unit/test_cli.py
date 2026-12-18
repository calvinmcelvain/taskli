import argparse
import json
import subprocess
import sys
from datetime import date, datetime, timedelta

import pytest
from rich.console import Console

import taskli.cli
from taskli.__version__ import __version__
from taskli.cli import main
from taskli.cli._render import console as console_module
from taskli.cli.modifiers import (
    MODIFIER_FLAGS,
    SCOPE_FLAGS,
    complete_due_keywords,
    complete_every_keywords,
    complete_list_names,
    complete_start_keywords,
    complete_view_names,
)
from taskli.cli.parser import COMMANDS, add_modifiers
from taskli.env import SAVED_VIEWS_FILE_NAME
from taskli.migrations import CURRENT_CONFIG_VERSION
from taskli.models import registry
from taskli.models.attributes import Color, Priority, Status
from taskli.models.config import Config
from taskli.models.saved_views import SavedViews
from taskli.storage.config import config_file_path, load_config, save_config
from taskli.storage.last_view import save_last_view
from taskli.storage.lists import list_file_path, load_list, save_list
from taskli.storage.lock import storage_lock
from taskli.storage.saved_views import load_saved_views, save_saved_views
from taskli.storage.trash import load_trash
from utils import (
    add_item,
    complete_line,
    create_list,
    file_contents,
    freeze_today,
    resource_text,
    seed_due_items,
    seed_priority_lists,
)


class TestColdImport:
    def test_import_skips_pydantic_rich_and_textual(self):
        result = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-c",
                "import taskli.cli, sys;"
                " sys.exit(1 if ('pydantic' in sys.modules"
                " or 'rich' in sys.modules"
                " or 'textual' in sys.modules) else 0)",
            ],
            capture_output=True,
        )

        assert result.returncode == 0, result.stderr.decode()


@pytest.mark.usefixtures("after_change_list")
class TestLongTitle:
    def test_cut_in_change_line_full_in_list(self, capsys, monkeypatch):
        # wide enough that the table doesn't fold the title.
        monkeypatch.setattr(console_module, "_console", Console(width=200))

        main(["work", "-a", "a" * 46])

        out = capsys.readouterr().out
        assert f"✓ added #1 {'a' * 45}... (work)" in out
        assert "a" * 46 in out


@pytest.mark.usefixtures("after_change_list")
class TestAdd:
    def test_creates_list_if_missing(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "task", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 task (work)" in captured.out

    def test_defaults_to_inbox(self, taskli_env, capsys):
        exit_code = main(["-a", "task"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 task (inbox)" in captured.out

    def test_repeated_add_flags(self, taskli_env, capsys):
        exit_code = main(["-a", "buy", "milk", "-a", "buy", "eggs"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 buy milk (inbox)" in captured.out
        assert "✓ added #2 buy eggs (inbox)" in captured.out

    def test_repeated_flag_shares(self, taskli_env, capsys):
        main(
            [
                "-p",
                "high",
                "--tag",
                "urgent",
                "-a",
                "buy",
                "milk",
                "-a",
                "buy",
                "eggs",
            ]
        )
        capsys.readouterr()

        task_list = load_list(taskli_env, "inbox")

        assert len(task_list.items) == 2
        assert all(item.priority == Priority.HIGH for item in task_list.items)
        assert all(item.tags == ["urgent"] for item in task_list.items)

    def test_unquoted_bare_text_errors(self, taskli_env, capsys):
        exit_code = main(["buy", "milk"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "unrecognized arguments" in captured.err

    def test_quoted_bare_text_errors(self, taskli_env, capsys):
        exit_code = main(["buy milk"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err

    def test_combining_two_action_flags_errors(self, taskli_env, capsys):
        exit_code = main(["-a", "task", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "cannot be combined with" in captured.err

    def test_uses_configured_default_priority(self, taskli_env, capsys):
        main(["--config", "default_priority", "high"])
        capsys.readouterr()

        main(["-a", "task"])
        capsys.readouterr()

        task_list = load_list(taskli_env, "inbox")
        assert task_list.items[0].priority == Priority.HIGH

    def test_add_sorts_by_default_sort(self, taskli_env, capsys):
        main(["--config", "default_sort", "priority"])
        main(["work", "--new"])
        main(["work", "-a", "low", "task", "-p", "low"])
        capsys.readouterr()

        exit_code = main(["work", "-a", "high", "task", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #2 high task (work)" in captured.out

        items = load_list(taskli_env, "work").items
        assert [(item.id, item.text) for item in items] == [
            ("2", "high task"),
            ("1", "low task"),
        ]


class TestAddBinding:
    def test_modifier_after_a_binds_to_that_item(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "x", "-a", "y", "-p", "high"])

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert [(i.text, i.priority) for i in items] == [
            ("x", Priority.MEDIUM),
            ("y", Priority.HIGH),
        ]

    def test_modifier_before_first_a_is_shared(self, taskli_env, capsys):
        exit_code = main(["work", "-p", "low", "-a", "x", "-a", "y"])

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert [i.priority for i in items] == [Priority.LOW, Priority.LOW]

    def test_own_modifier_replaces_shared(self, taskli_env, capsys):
        exit_code = main(
            ["work", "-p", "low", "-a", "x", "-p", "high", "-a", "y"]
        )

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert [i.priority for i in items] == [Priority.HIGH, Priority.LOW]

    def test_tags_merge_with_shared(self, taskli_env, capsys):
        exit_code = main(
            ["work", "--tag", "a", "-a", "x", "--tag", "b", "-a", "y"]
        )

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert [i.tags for i in items] == [["a", "b"], ["a"]]

    def test_list_after_the_flags(self, taskli_env, capsys):
        exit_code = main(["-a", "x", "-a", "y", "-p", "high", "work"])

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [i.priority for i in items] == [Priority.MEDIUM, Priority.HIGH]

    def test_due_before_and_after_one_a(self, taskli_env, capsys):
        exit_code = main(
            ["work", "--due", "04-15-2026", "-a", "x", "--due", "05-01-2026"]
        )

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert items[0].due_date == datetime(2026, 5, 1)

    def test_one_due_on_each_a(self, taskli_env, capsys):
        exit_code = main(
            [
                "work",
                "-a",
                "x",
                "--due",
                "04-15-2026",
                "-a",
                "y",
                "--due",
                "05-01-2026",
            ]
        )

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert [i.due_date for i in items] == [
            datetime(2026, 4, 15),
            datetime(2026, 5, 1),
        ]

    def test_clear_value_drops_shared_due(self, taskli_env, capsys):
        exit_code = main(
            ["work", "--due", "04-15-2026", "-a", "x", "--due", "none"]
        )

        items = load_list(taskli_env, "work").items
        assert exit_code == 0
        assert items[0].due_date is None

    @pytest.mark.parametrize(
        "argv",
        [
            ["work", "-a", "x", "--due", "mon", "--due", "tue"],
            ["work", "--due", "mon", "--due", "tue", "-a", "x"],
        ],
        ids=["after", "before"],
    )
    def test_two_due_in_one_spot_errors(self, taskli_env, capsys, argv):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "-a/--add takes one --due value." in captured.err

    def test_under_first_nests_every_item(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        capsys.readouterr()

        exit_code = main(["work", "--under", "1", "-a", "x", "-a", "y"])

        assert exit_code == 0
        children = load_list(taskli_env, "work").items[0].children
        assert [c.id for c in children] == ["1.1", "1.2"]

    def test_under_last_nests_only_the_last(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        capsys.readouterr()

        exit_code = main(["work", "-a", "x", "-a", "y", "--under", "1"])

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [i.text for i in items] == ["parent", "x"]
        assert [c.text for c in items[0].children] == ["y"]

    def test_invalid_modifier_rejected_from_any_position(
        self, taskli_env, capsys
    ):
        exit_code = main(["work", "-a", "x", "--text", "y", "-a", "z"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--text is not valid with -a/--add." in captured.err

    def test_new_still_reads_color_beside_a(self, taskli_env, capsys):
        exit_code = main(["work", "--new", "--color", "teal", "-a", "x"])

        capsys.readouterr()
        assert exit_code == 0
        assert load_list(taskli_env, "work").color is Color.TEAL


@pytest.mark.usefixtures("after_change_list")
class TestSubtasks:
    def test_under_nests_new_item(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        capsys.readouterr()

        exit_code = main(["work", "-a", "child", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1.1 child (work)" in captured.out
        child = load_list(taskli_env, "work").items[0].children[0]
        assert child.text == "child"
        assert child.id == "1.1"

    def test_view_shows_nested_path(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "1.1" in captured.out
        assert "child" in captured.out

    def test_done_marks_nested_item(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1.1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ done #1.1 child (work)" in captured.out
        assert load_list(taskli_env, "work").items[0].children[0].done is True

    def test_remove_parent_cascades_to_children(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ removed #1 parent (work)" in captured.out
        assert load_list(taskli_env, "work").items == []

    @pytest.mark.parametrize(
        "argv",
        [
            ["work", "-d", "1", "--under", "1"],
            ["work", "--under", "1"],
            ["work", "--config", "--under", "1"],
        ],
        ids=["done", "view", "config"],
    )
    def test_under_rejected_outside_add_and_edit(
        self, taskli_env, capsys, argv
    ):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error:" in captured.err

    def test_edit_under_renests_existing_item(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "orphan"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1.1 orphan (work)" in captured.out
        child = load_list(taskli_env, "work").items[0].children[0]
        assert child.text == "orphan"
        assert child.id == "1.1"

    def test_edit_under_empty_unnests_to_top_level(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1.1", "--under", ""])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #2 child (work)" in captured.out
        items = load_list(taskli_env, "work").items
        assert len(items) == 2
        assert items[0].children == []

    def test_edit_under_preserves_done_state(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "task"])
        main(["work", "-d", "2"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1.1 task (work)" in captured.out
        assert load_list(taskli_env, "work").items[0].children[0].done is True

    def test_edit_under_self_is_rejected(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "error:" in captured.err

    def test_edit_under_missing_parent_is_rejected(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--under", "9"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "error:" in captured.err

    def test_edit_under_applies_modifiers_in_same_call(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "parent"])
        main(["work", "-a", "mover"])
        before = load_list(taskli_env, "work").items[1].modified_at
        capsys.readouterr()

        exit_code = main(["work", "-e", "2", "-p", "high", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1.1 mover (work)" in captured.out
        child = load_list(taskli_env, "work").items[0].children[0]
        assert child.text == "mover"
        assert child.priority is Priority.HIGH
        assert child.modified_at != before

    def test_edit_under_orders_new_sibling_by_default_sort(
        self, taskli_env, capsys
    ):
        main(["work", "--config", "default_sort", "priority"])
        main(["work", "-a", "parent", "-p", "high"])
        main(["work", "-a", "low child", "-p", "low", "--under", "1"])
        main(["work", "-a", "mover", "-p", "medium"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1.1 mover (work)" in captured.out
        children = load_list(taskli_env, "work").items[0].children
        assert [c.text for c in children] == ["mover", "low child"]


class TestView:
    def test_shows_added_items(self, taskli_env, capsys):
        main(["work", "-a", "task", "--tag", "urgent"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "task" in captured.out

    def test_filters_by_tag(self, taskli_env, capsys):
        main(["work", "-a", "a", "--tag", "urgent"])
        main(["work", "-a", "b", "--tag", "later"])
        capsys.readouterr()

        main(["work", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "a" in captured.out
        assert "b" not in captured.out

    def test_filters_by_priority(self, taskli_env, capsys):
        main(["work", "-a", "a", "-p", "high"])
        main(["work", "-a", "b", "-p", "low"])
        capsys.readouterr()

        main(["work", "-p", "high"])

        captured = capsys.readouterr()
        assert "a" in captured.out
        assert "b" not in captured.out

    def test_filters_by_tag_and_priority(self, taskli_env, capsys):
        main(["work", "-a", "both", "--tag", "urgent", "-p", "high"])
        main(["work", "-a", "tag only", "--tag", "urgent", "-p", "low"])
        main(["work", "-a", "prio only", "--tag", "later", "-p", "high"])
        capsys.readouterr()

        main(["work", "--tag", "urgent", "-p", "high"])

        captured = capsys.readouterr()
        assert "both" in captured.out
        assert "tag only" not in captured.out
        assert "prio only" not in captured.out

    def test_sorts_by_configured_default_sort(self, taskli_env, capsys):
        main(["-a", "z-task", "-p", "high"])
        main(["-a", "a-task", "-p", "low"])
        capsys.readouterr()

        main(["--config", "default_sort", "priority"])
        capsys.readouterr()

        main([])

        captured = capsys.readouterr()
        assert captured.out.index("a-task") > captured.out.index("z-task")

    def test_default_view_does_not_resort(self, taskli_env, capsys):
        main(["--config", "default_sort", "priority"])
        main(["work", "--new"])
        main(["work", "-a", "first", "-p", "high"])
        main(["work", "-a", "second", "-p", "low"])
        # swap priorities so stored order and sort order now disagree.
        main(["work", "-e", "1", "-p", "low"])
        main(["work", "-e", "2", "-p", "high"])
        capsys.readouterr()

        main(["work"])
        captured = capsys.readouterr()
        assert captured.out.index("first") < captured.out.index("second")

    def test_auto_prunes_done_items_on_view(self, taskli_env, capsys):
        main(["-a", "task"])
        main(["-d", "1"])
        capsys.readouterr()

        main(["--config", "auto_prune", "true"])
        capsys.readouterr()

        main([])
        capsys.readouterr()

        task_list = load_list(taskli_env, "inbox")
        assert task_list.items == []

    def test_missing_list_raises(self, taskli_env, capsys):
        exit_code = main(["ghost"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err

    def test_missing_list_points_at_lists(self, taskli_env, capsys):
        exit_code = main(["nope"])

        # rich may wrap the message at any space.
        err = " ".join(capsys.readouterr().err.split())
        assert exit_code == 1
        assert "'tk --lists'" in err
        assert "task --lists" not in err


@pytest.mark.usefixtures("after_change_list")
class TestDoneUndoneRemove:
    def test_marks_done_and_undone(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        done_exit_code = main(["work", "-d", "1"])
        done_captured = capsys.readouterr()

        undone_exit_code = main(["work", "-u", "1"])
        undone_captured = capsys.readouterr()

        assert done_exit_code == 0
        assert "✓ done #1 task (work)" in done_captured.out
        assert undone_exit_code == 0
        assert "✓ not done #1 task (work)" in undone_captured.out

    def test_marks_multiple_ids_in_one_call(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ done #1 a (work)" in captured.out
        assert "✓ done #2 b (work)" in captured.out

    def test_bad_id_warns_and_continues(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "✓ done #1 task (work)" in captured.out
        assert "warning:" in captured.out
        assert "no item with id 99" in captured.out

    def test_marks_in_progress(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-i", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ in progress #1 task (work)" in captured.out

    def test_marks_multiple_ids_in_progress_in_one_call(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        capsys.readouterr()

        exit_code = main(["work", "-i", "1", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ in progress #1 a (work)" in captured.out
        assert "✓ in progress #2 b (work)" in captured.out

    def test_in_progress_bad_id_warns_and_continues(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-i", "1", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "✓ in progress #1 task (work)" in captured.out
        assert "warning:" in captured.out
        assert "no item with id 99" in captured.out

    def test_undone_resets_in_progress_item(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work", "-i", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-u", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ not done #1 task (work)" in captured.out

    def test_rm_removes_item(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        rm_exit_code = main(["work", "-rm", "1"])
        capsys.readouterr()

        main(["work"])
        list_captured = capsys.readouterr()

        assert rm_exit_code == 0
        assert "task" not in list_captured.out

    def test_rm_multiple_ids_removes_correct_items(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        main(["work", "-a", "c"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "1", "2"])

        capsys.readouterr()
        assert exit_code == 0
        task_list = load_list(taskli_env, "work")
        assert [item.text for item in task_list.items] == ["c"]

    def test_rm_mixed_good_bad_id(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        main(["work", "-a", "c"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "2", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "warning:" in captured.out
        assert "no item with id 99" in captured.out
        task_list = load_list(taskli_env, "work")
        assert [item.text for item in task_list.items] == ["a", "c"]

    def test_rm_duplicate_id_deduped(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        main(["work", "-a", "c"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "1", "1"])

        capsys.readouterr()
        assert exit_code == 0
        task_list = load_list(taskli_env, "work")
        assert [item.text for item in task_list.items] == ["b", "c"]

    def test_rm_non_adjacent_ids(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        main(["work", "-a", "c"])
        main(["work", "-a", "d"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "1", "3"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.index("✓ removed #1 a") < captured.out.index(
            "✓ removed #3 c"
        )
        task_list = load_list(taskli_env, "work")
        assert [item.text for item in task_list.items] == ["b", "d"]


@pytest.mark.usefixtures("after_change_list")
class TestCombinedActions:
    def test_all_four_flags_in_one_call(self, taskli_env, capsys):
        for text in ("a", "b", "c", "d", "e"):
            main(["work", "-a", text])
        capsys.readouterr()

        exit_code = main(
            ["work", "-d", "1", "4", "-i", "2", "-u", "3", "-rm", "5"]
        )

        captured = capsys.readouterr()
        assert exit_code == 0
        for fragment in (
            "✓ done #1 a (work)",
            "✓ done #4 d (work)",
            "✓ in progress #2 b (work)",
            "✓ not done #3 c (work)",
            "✓ removed #5 e (work)",
        ):
            assert fragment in captured.out
        task_list = load_list(taskli_env, "work")
        statuses = [item.status for item in task_list.items]
        assert statuses == [
            Status.DONE,
            Status.IN_PROGRESS,
            Status.TODO,
            Status.DONE,
        ]

    def test_mark_then_remove_same_call(self, taskli_env, capsys):
        for text in ("a", "b", "c"):
            main(["work", "-a", text])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "-rm", "3"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ done #1 a (work)" in captured.out
        assert "✓ removed #3 c (work)" in captured.out

    def test_cross_flag_duplicate_id_errors(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "2", "-i", "2"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "id 2 given to more than one action flag." in captured.err

    def test_cross_flag_duplicate_id_errors_reversed(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-rm", "2", "-d", "2"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "id 2 given to more than one action flag." in captured.err

    def test_within_flag_duplicate_stays_silent(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.count("✓ done #1 task (work)") == 1

    @pytest.mark.parametrize(
        "other",
        [
            ["-a", "x"],
            ["-e", "1"],
            ["-D", "1"],
            ["-mv", "other"],
            ["--copy", "other"],
        ],
        ids=["add", "edit", "details", "move", "copy"],
    )
    def test_conflict_with_other_item_action_errors(
        self, taskli_env, capsys, other
    ):
        exit_code = main(["work", "-d", "1", *other])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "cannot be combined with" in captured.err

    def test_modifier_rejected(self, taskli_env, capsys):
        exit_code = main(["work", "-d", "1", "-i", "2", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--tag is not valid with -d/-i/-u/-rm." in captured.err

    def test_missing_id_across_flags_taints_exit(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "-i", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "99" in captured.out
        task_list = load_list(taskli_env, "work")
        assert task_list.items[0].status is Status.DONE


class TestEdit:
    def test_edit_updates_text(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        edit_exit_code = main(["work", "-e", "1", "--text", "new"])
        capsys.readouterr()

        main(["work"])
        list_captured = capsys.readouterr()

        assert edit_exit_code == 0
        assert "new" in list_captured.out

    def test_tag_replaces_existing_tags(self, taskli_env, capsys):
        main(["work", "-a", "task", "--tag", "a"])
        capsys.readouterr()

        main(["work", "-e", "1", "--tag", "b"])
        capsys.readouterr()

        task_list = load_list(taskli_env, "work")
        assert task_list.items[0].tags == ["b"]

    def test_add_tag_merges_with_existing_tags(self, taskli_env, capsys):
        main(["work", "-a", "task", "--tag", "a"])
        capsys.readouterr()

        main(["work", "-e", "1", "--add-tag", "b"])
        capsys.readouterr()

        task_list = load_list(taskli_env, "work")
        assert task_list.items[0].tags == ["a", "b"]

    def test_tag_and_add_tag_together_errors(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--tag", "a", "--add-tag", "b"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error:" in captured.err

    @pytest.mark.parametrize(
        ("modifier", "field", "expected"),
        [
            (["-p", "high"], "priority", Priority.HIGH),
            (["--tag", "b"], "tags", ["b"]),
            (["--add-tag", "b"], "tags", ["a", "b"]),
            (["--due", "04-15-2026"], "due_date", datetime(2026, 4, 15)),
            (["--desc", "note"], "description", "note"),
        ],
        ids=["priority", "tag", "add-tag", "due", "desc"],
    )
    def test_modifier_reaches_every_id(
        self, taskli_env, modifier, field, expected
    ):
        main(["work", "--tag", "a", "-a", "alpha", "-a", "bravo"])
        before = [i.modified_at for i in load_list(taskli_env, "work").items]

        exit_code = main(["work", "-e", "1", "2", *modifier])

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [getattr(i, field) for i in items] == [expected, expected]
        assert all(
            item.modified_at > old
            for item, old in zip(items, before, strict=True)
        )

    def test_prints_one_line_per_item(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "2", "1", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ updated #2 bravo (work)",
            "✓ updated #1 alpha (work)",
        ]

    def test_bad_id_warns_and_continues(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "9", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "✓ updated #1 alpha (work)" in captured.out
        assert "warning:" in captured.out
        assert "no item with id 9" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.priority is Priority.HIGH

    def test_single_bad_id_errors(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "9", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "error:" in captured.err
        assert "no item with id 9" in captured.err
        assert captured.out == ""

    @pytest.mark.parametrize(
        ("ids", "modifier", "flag"),
        [
            (["1", "2"], ["-t", "new"], "-t/--text"),
            (["1", "1"], ["-t", "new"], "-t/--text"),
            (["1", "2"], ["--under", "3"], "--under"),
            (["1", "2"], ["--under", ""], "--under"),
        ],
        ids=["text", "text-repeated-id", "under", "under-empty"],
    )
    def test_single_id_modifier_rejects_several(
        self, taskli_env, capsys, ids, modifier, flag
    ):
        main(["work", "-a", "alpha", "-a", "bravo", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["work", "-e", *ids, *modifier])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert f"{flag} takes a single id." in captured.err

    def test_trailing_list_is_an_unknown_id(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["-e", "1", "work", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out.splitlines() == [
            "✓ updated #1 alpha (work)",
            "warning: no item with id work.",
        ]

    def test_trailing_word_is_id_when_list_given(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "nope", "-p", "low"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "no item with id nope" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.priority is Priority.LOW


class TestGlobalIds:
    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (["-d", "2"], "✓ done #2 bravo (work)"),
            (["-i", "2"], "✓ in progress #2 bravo (work)"),
            (["-u", "2"], "✓ not done #2 bravo (work)"),
            (["-rm", "2"], "✓ removed #2 bravo (work)"),
            (["-e", "2", "-p", "high"], "✓ updated #2 bravo (work)"),
        ],
        ids=["done", "in-progress", "undone", "remove", "edit"],
    )
    def test_acts_outside_default_list(
        self, taskli_env, capsys, argv, expected
    ):
        main(["-a", "alpha"])
        main(["work", "-a", "bravo"])
        inbox = load_list(taskli_env, "inbox")
        work = load_list(taskli_env, "work")
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [expected]
        assert load_list(taskli_env, "inbox") == inbox
        assert load_list(taskli_env, "work") != work

    def test_details_outside_default_list(self, taskli_env, capsys):
        main(["-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-D", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "work / 2" in captured.out

    def test_batch_spans_lists(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-d", "1", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ done #1 alpha (home)",
            "✓ done #2 bravo (work)",
        ]
        assert load_list(taskli_env, "home").items[0].done is True
        assert load_list(taskli_env, "work").items[0].done is True

    @pytest.mark.usefixtures("after_change_list")
    def test_batch_draws_every_changed_list(self, taskli_env, capsys):
        names = ["home", "work", "errands"]
        for name in names:
            main([name, "-a", "task"])
        capsys.readouterr()

        exit_code = main(["-d", "1", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert tree_heads(captured.out, names) == ["home", "work"]

    def test_batch_missing_id_applies_rest(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-d", "1", "9", "-rm", "2"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out.splitlines() == [
            "✓ done #1 alpha (home)",
            "✓ removed #2 bravo (work)",
            "warning: no item with id 9.",
        ]
        assert load_list(taskli_env, "home").items[0].done is True
        assert load_list(taskli_env, "work").items == []

    def test_edit_spans_lists(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-e", "1", "2", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ updated #1 alpha (home)",
            "✓ updated #2 bravo (work)",
        ]
        for name in ("home", "work"):
            item = load_list(taskli_env, name).items[0]
            assert item.priority is Priority.HIGH

    def test_move_keeps_ids_and_state(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        main(["-d", "1"])
        capsys.readouterr()

        exit_code = main(["-mv", "someday", "1", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ moved #1 alpha (someday)",
            "✓ moved #2 bravo (someday)",
        ]
        items = load_list(taskli_env, "someday").items
        assert [(item.id, item.status) for item in items] == [
            ("1", Status.DONE),
            ("2", Status.TODO),
        ]
        assert load_list(taskli_env, "home").items == []
        assert load_list(taskli_env, "work").items == []

    def test_copy_outside_default_list(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        before = load_list(taskli_env, "work")
        capsys.readouterr()

        exit_code = main(["--copy", "someday", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ copied #2 alpha (someday)"]
        assert load_list(taskli_env, "work") == before

    @pytest.mark.parametrize("flag", ["-mv", "--copy"], ids=["move", "copy"])
    def test_transfer_without_ids_uses_default_list(self, taskli_env, flag):
        main(["-a", "alpha"])
        main(["work", "-a", "bravo"])

        exit_code = main([flag, "someday"])

        assert exit_code == 0
        items = load_list(taskli_env, "someday").items
        assert [item.text for item in items] == ["alpha"]
        assert len(load_list(taskli_env, "work").items) == 1

    @pytest.mark.parametrize(
        "list_args", [[], ["work"]], ids=["without-list", "with-list"]
    )
    def test_add_under_goes_to_parents_list(
        self, taskli_env, capsys, list_args
    ):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main([*list_args, "-a", "bravo", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ added #1.1 bravo (work)"]
        assert not list_file_path(taskli_env, "inbox").exists()

    def test_add_under_empty_id_errors(self, taskli_env, capsys):
        exit_code = main(["-a", "alpha", "--under", ""])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "no item with id" in captured.err
        assert not list_file_path(taskli_env, "inbox").exists()

    @pytest.mark.parametrize(
        "argv",
        [
            ["-d", "2"],
            ["-rm", "2"],
            ["-e", "2", "-p", "high"],
            ["-D", "2"],
            ["-mv", "someday", "2"],
            ["--copy", "someday", "2"],
            ["-a", "charlie", "--under", "2"],
            ["-e", "1", "--under", "2"],
        ],
        ids=[
            "done",
            "remove",
            "edit",
            "details",
            "move",
            "copy",
            "add-under",
            "edit-under",
        ],
    )
    def test_list_limits_lookup(self, taskli_env, capsys, argv):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        home = load_list(taskli_env, "home")
        work = load_list(taskli_env, "work")
        capsys.readouterr()

        exit_code = main(["home", *argv])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert (
            "no item with id 2 in list 'home'" in captured.out + captured.err
        )
        assert load_list(taskli_env, "home") == home
        assert load_list(taskli_env, "work") == work

    def test_nest_across_lists_moves_item(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ updated #1.1 bravo (home)",
            "└── moved from 'work', where it was #2",
        ]
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["bravo"]
        assert load_list(taskli_env, "work").items == []

    @pytest.mark.parametrize("mode", ["line", "list", "last-view"])
    def test_nest_across_lists_branches_in_every_mode(
        self, taskli_env, capsys, mode
    ):
        main(["--config", "after_change", mode])
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert (
            "└── moved from 'work', where it was #2"
            in captured.out.splitlines()
        )

    def test_nest_across_lists_prints_nothing_when_quiet(
        self, taskli_env, capsys
    ):
        main(["--config", "after_change", "quiet"])
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        capsys.readouterr()

        exit_code = main(["-e", "2", "--under", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == ""
        [parent] = load_list(taskli_env, "home").items
        assert [child.text for child in parent.children] == ["bravo"]

    def test_unnest_outside_default_list(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["-e", "1.1", "--under", ""])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ updated #2 bravo (work)"]

    def test_agenda_id_works_without_list(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "bravo", "--due", "today"])
        capsys.readouterr()

        main(["--agenda", "today"])
        agenda_captured = capsys.readouterr()
        exit_code = main(["-d", "2"])

        captured = capsys.readouterr()
        assert "☐ 2. bravo" in agenda_captured.out
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ done #2 bravo (work)"]

    def test_outdated_list_points_at_migrate(self, taskli_env, capsys):
        path = list_file_path(taskli_env, "work")
        path.write_text(resource_text("list_v1.json"))

        stale_exit_code = main(["-d", "1"])

        assert stale_exit_code == 1
        assert "--migrate" in capsys.readouterr().err
        assert path.read_text() == resource_text("list_v1.json")

        main(["--migrate"])
        capsys.readouterr()
        exit_code = main(["-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ done #1 ship the release (work)"
        ]


@pytest.mark.usefixtures("after_change_list")
class TestDue:
    def test_add_sets_due_from_keyword(self, taskli_env, capsys):
        expected = date.today() + timedelta(days=1)

        exit_code = main(["work", "-a", "ship", "--due", "tomorrow"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 ship (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date.date() == expected

    def test_add_sets_due_from_relative_span(self, taskli_env):
        expected = date.today() + timedelta(days=7)

        exit_code = main(["work", "-a", "ship", "--due", "next-week"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date.date() == expected

    def test_add_sets_due_from_explicit_date(self, taskli_env):
        exit_code = main(["work", "-a", "taxes", "--due", "04-15-2026"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date == datetime(2026, 4, 15)

    def test_add_sets_due_from_month_day(self, taskli_env, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        exit_code = main(["work", "-a", "gifts", "--due", "12-20"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date == datetime(2026, 12, 20)

    def test_edit_sets_due(self, taskli_env, capsys):
        main(["work", "-a", "taxes"])
        capsys.readouterr()
        expected = date.today() + timedelta(days=3)

        exit_code = main(["work", "-e", "1", "--due", "3 days"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1 taxes (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date.date() == expected

    def test_edit_sets_due_from_next_weekday(
        self, taskli_env, monkeypatch, capsys
    ):
        freeze_today(monkeypatch, date(2026, 3, 10))
        main(["work", "-a", "taxes"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--due", "next fri"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1 taxes (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date == datetime(2026, 3, 20)

    def test_rejects_unparseable_value(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "x", "--due", "someday"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "MM-DD-YYYY" in captured.out + captured.err

    def test_rejects_overdue_on_set_path(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "x", "--due", "overdue"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "MM-DD-YYYY" in captured.out + captured.err

    def test_bad_value_does_not_create_list(self, taskli_env, capsys):
        exit_code = main(["fresh", "-a", "x", "--due", "someday"])

        capsys.readouterr()
        assert exit_code == 1
        assert not (taskli_env / "fresh.json").exists()

    def test_filter_overdue_matches_only_past_due(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["work", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "overdue"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out
        assert "charlie" not in captured.out

    def test_filter_today_matches_only_today(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["work", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "today"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "alpha" not in captured.out
        assert "charlie" not in captured.out

    def test_filter_eom_matches_only_month_end(
        self, taskli_env, monkeypatch, capsys
    ):
        freeze_today(monkeypatch, date(2026, 3, 10))
        main(["work", "-a", "alpha", "--due", "03-31-2026"])
        main(["work", "-a", "bravo", "--due", "03-30-2026"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "eom"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_today_flag_matches_only_today(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["work", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["work", "--today"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "alpha" not in captured.out
        assert "charlie" not in captured.out

    def test_today_all_spans_lists(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["groceries", "-a", "bravo", "--due", "today"])
        main(["work", "-a", "charlie", "--due", "tomorrow"])
        capsys.readouterr()

        exit_code = main(["--today", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_today_ors_with_due(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "tomorrow"])
        main(["work", "-a", "charlie", "--due", "next-week"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "tomorrow", "--today"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_today_or_due_ignores_flag_order(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "tomorrow"])
        capsys.readouterr()

        main(["work", "--due", "tomorrow", "--today"])
        forward = capsys.readouterr().out
        main(["work", "--today", "--due", "tomorrow"])
        reverse = capsys.readouterr().out

        assert forward == reverse
        assert "alpha" in reverse
        assert "bravo" in reverse

    def test_repeated_due_ors(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "tomorrow"])
        main(["work", "-a", "charlie", "--due", "next-week"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "today", "--due", "tomorrow"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_filter_none_matches_only_undated_not_done(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo"])
        main(["work", "-a", "charlie"])
        main(["work", "-d", "3"])
        capsys.readouterr()

        exit_code = main(["work", "--due", "none"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "alpha" not in captured.out
        assert "charlie" not in captured.out

    def test_undated_flag_matches_only_undated_not_done(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo"])
        main(["work", "-a", "charlie"])
        main(["work", "-d", "3"])
        capsys.readouterr()

        exit_code = main(["work", "--undated"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "alpha" not in captured.out
        assert "charlie" not in captured.out

    def test_undated_all_spans_sublists(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work.meetings", "-a", "bravo"])
        main(["work.meetings", "-a", "charlie", "--due", "today"])
        capsys.readouterr()

        exit_code = main(["work", "--undated", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_undated_all_spans_root_lists(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["groceries", "-a", "bravo"])
        main(["groceries", "-a", "charlie", "--due", "today"])
        capsys.readouterr()

        exit_code = main(["--undated", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_undated_ors_with_due(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo"])
        main(["work", "-a", "charlie", "--due", "tomorrow"])
        capsys.readouterr()

        exit_code = main(["work", "--undated", "--due", "today"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    @pytest.mark.parametrize(
        "due_args",
        [["--due", "none"], ["--due", ""], ["--due"]],
        ids=["none", "empty", "bare"],
    )
    def test_add_clear_token_adds_undated_item(self, taskli_env, due_args):
        exit_code = main(["work", "-a", "x", *due_args])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.text == "x"
        assert item.due_date is None

    @pytest.mark.parametrize(
        "due_args",
        [["--due", "none"], ["--due", ""], ["--due"]],
        ids=["none", "empty", "bare"],
    )
    def test_edit_clear_token_clears_due(self, taskli_env, capsys, due_args):
        main(["work", "-a", "taxes", "--due", "tomorrow"])
        before = load_list(taskli_env, "work").items[0].modified_at
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", *due_args])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1 taxes (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.due_date is None
        assert item.modified_at != before

    @pytest.mark.parametrize(
        "due_args",
        [["--due"], ["--due", ""], ["--due", "  "]],
        ids=["bare", "empty", "whitespace"],
    )
    def test_view_blank_due_errors(self, taskli_env, capsys, due_args):
        exit_code = main(["work", *due_args])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--due needs a value on the default view." in captured.err

    def test_config_default_sort_by_due_orders_none_last(
        self, taskli_env, capsys
    ):
        later = (date.today() + timedelta(days=5)).strftime("%m-%d-%Y")
        main(["work", "-a", "whenever"])
        main(["work", "-a", "later", "--due", later])
        main(["work", "-a", "soon", "--due", "tomorrow"])
        capsys.readouterr()

        exit_code = main(["--config", "default_sort", "due_date"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "set 'default_sort' to 'due_date'" in captured.out
        texts = [item.text for item in load_list(taskli_env, "work").items]
        assert texts == ["soon", "later", "whenever"]


class TestStart:
    def test_add_sets_start(self, taskli_env):
        expected = date.today() + timedelta(days=3)

        exit_code = main(["work", "-a", "alpha", "--start", "3 days"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.start_date.date() == expected
        assert item.due_date is None

    def test_edit_sets_start(self, taskli_env):
        main(["work", "-a", "alpha", "--due", "tomorrow"])
        expected = date.today() + timedelta(days=1)

        exit_code = main(["work", "-e", "1", "--start", "tomorrow"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.start_date.date() == expected
        assert item.due_date.date() == expected

    @pytest.mark.parametrize(
        "start_args",
        [["--start", "none"], ["--start", ""], ["--start"]],
        ids=["none", "empty", "bare"],
    )
    def test_add_clear_token_leaves_start_unset(self, taskli_env, start_args):
        exit_code = main(["work", "-a", "alpha", *start_args])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.text == "alpha"
        assert item.start_date is None

    @pytest.mark.parametrize(
        "start_args",
        [["--start", "none"], ["--start", ""], ["--start"]],
        ids=["none", "empty", "bare"],
    )
    def test_edit_clear_token_clears_start(self, taskli_env, start_args):
        main(["work", "-a", "alpha", "--start", "3 days"])

        exit_code = main(["work", "-e", "1", *start_args])

        assert exit_code == 0
        assert load_list(taskli_env, "work").items[0].start_date is None

    def test_rejects_unparseable_value(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "alpha", "--start", "someday"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "MM-DD-YYYY" in captured.err
        assert not list_file_path(taskli_env, "work").exists()

    def test_view_hides_planned(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--start", "3 days"])
        main(["work", "-a", "charlie", "--start", "tomorrow"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out
        assert "charlie" not in captured.out
        assert captured.out.endswith(
            "2 planned tasks hidden (--planned shows them).\n"
        )

    def test_view_shows_item_starting_today(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--start", "today"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "hidden" not in captured.out

    def test_view_hides_planned_subtask_alone(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--under", "1", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out
        assert "1 planned task hidden (--planned shows it)." in captured.out

    def test_hint_counts_only_filter_matches(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--tag", "x"])
        main(["work", "-a", "bravo", "--tag", "x", "--start", "3 days"])
        main(["work", "-a", "charlie", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work", "--tag", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "1 planned task hidden (--planned shows it)." in captured.out

    def test_hint_spans_all_lists(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--start", "3 days"])
        main(["home", "-a", "bravo", "--start", "3 days"])
        main(["home", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "charlie" in captured.out
        assert captured.out.endswith(
            "2 planned tasks hidden (--planned shows them).\n"
        )

    def test_hint_follows_no_match_message(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--tag", "x", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work", "--all", "--tag", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "no items match the given filter.",
            "1 planned task hidden (--planned shows it).",
        ]

    def test_hint_follows_no_match_message_across_lists(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "alpha", "--tag", "x", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["--all", "--tag", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "no items match the given filter.",
            "1 planned task hidden (--planned shows it).",
        ]

    def test_planned_shows_only_planned(self, taskli_env, capsys):
        start = date.today() + timedelta(days=3)
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work", "--planned"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert f"bravo (starts {start.isoformat()})" in captured.out
        assert "alpha" not in captured.out
        assert "hidden" not in captured.out

    def test_planned_keeps_ancestors(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--under", "1", "--start", "3 days"])
        main(["work", "-a", "charlie", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "--planned"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "charlie" not in captured.out

    def test_planned_combines_with_tag(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--tag", "x"])
        main(["work", "-a", "bravo", "--tag", "x", "--start", "3 days"])
        main(["work", "-a", "charlie", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work", "--planned", "--tag", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "bravo" in captured.out
        assert "alpha" not in captured.out
        assert "charlie" not in captured.out

    def test_planned_all_spans_lists(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--start", "3 days"])
        main(["home", "-a", "bravo", "--start", "3 days"])
        main(["errands", "-a", "charlie"])
        capsys.readouterr()

        exit_code = main(["--planned", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "errands" not in captured.out

    def test_planned_all_without_match(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["--planned", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "no items match the given filter."
        ]

    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (
                ["work", "-a", "x", "--planned"],
                "--planned is not valid with -a/--add.",
            ),
            (
                ["work", "-e", "1", "--planned"],
                "--planned is not valid with -e/--edit.",
            ),
            (
                ["--agenda", "--planned"],
                "--planned is not valid with --agenda.",
            ),
            (
                ["work", "--start", "today"],
                "--start is not valid with the default view.",
            ),
            (
                ["work", "--start"],
                "--start is not valid with the default view.",
            ),
            (
                ["work", "-d", "1", "--start", "today"],
                "--start is not valid with -d/-i/-u/-rm.",
            ),
        ],
        ids=[
            "add-planned",
            "edit-planned",
            "agenda-planned",
            "view-start",
            "view-bare-start",
            "done-start",
        ],
    )
    def test_rejected_where_not_valid(
        self, taskli_env, capsys, argv, expected
    ):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert expected in captured.err

    def test_details_show_start(self, taskli_env, capsys):
        start = date.today() + timedelta(days=3)
        main(["work", "-a", "alpha", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work", "-D", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert f"{start.isoformat()} (in 3 days)" in captured.out

    def test_agenda_lists_planned_after_due(self, taskli_env, capsys):
        start = date.today() + timedelta(days=3)
        main(["work", "-a", "alpha", "--start", "3 days"])
        main(["home", "-a", "bravo", "--due", "today"])
        main(["home", "-a", "charlie", "--start", "30 days"])
        capsys.readouterr()

        exit_code = main(["--agenda", "week"])

        captured = capsys.readouterr()
        assert exit_code == 0
        lines = [line.rstrip() for line in captured.out.splitlines()]
        assert lines.index("due") < lines.index("planned")
        assert captured.out.index("bravo") < captured.out.index("alpha")
        assert start.isoformat() in captured.out
        assert "charlie" not in captured.out

    def test_reminder_skips_planned(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today", "--start", "3 days"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.err == ""

    def test_list_mode_shows_added_planned(self, after_change_list, capsys):
        exit_code = main(["work", "-a", "alpha", "--start", "3 days"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 alpha (work)" in captured.out
        assert "alpha (starts" in captured.out
        assert "hidden" not in captured.out


class TestEvery:
    def test_add_sets_rule(self, taskli_env):
        exit_code = main(["work", "-a", "water", "--every", "mon"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.recurrence == "monday"

    def test_edit_sets_rule(self, taskli_env):
        main(["work", "-a", "water"])

        exit_code = main(["work", "-e", "1", "--every", "2 weeks"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.recurrence == "2 weeks"

    @pytest.mark.parametrize(
        "every_args",
        [["--every", "none"], ["--every", ""], ["--every"]],
        ids=["none", "empty", "bare"],
    )
    def test_add_clear_token_leaves_rule_unset(self, taskli_env, every_args):
        exit_code = main(["work", "-a", "water", *every_args])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.text == "water"
        assert item.recurrence is None

    @pytest.mark.parametrize(
        "every_args",
        [["--every", "none"], ["--every", ""], ["--every"]],
        ids=["none", "empty", "bare"],
    )
    def test_edit_clear_token_clears_rule(self, taskli_env, every_args):
        main(["work", "-a", "water", "--every", "week"])

        exit_code = main(["work", "-e", "1", *every_args])

        assert exit_code == 0
        assert load_list(taskli_env, "work").items[0].recurrence is None

    def test_rejects_unparseable_value(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "water", "--every", "month"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "recurrence must be one of" in captured.err
        assert not list_file_path(taskli_env, "work").exists()

    def test_rule_before_first_a_is_shared(self, taskli_env):
        exit_code = main(["work", "--every", "week", "-a", "x", "-a", "y"])

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [i.recurrence for i in items] == ["week", "week"]

    def test_rule_after_a_binds_to_that_item(self, taskli_env):
        exit_code = main(["work", "-a", "x", "-a", "y", "--every", "day"])

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [i.recurrence for i in items] == [None, "day"]

    def test_none_after_a_drops_shared_rule(self, taskli_env):
        exit_code = main(
            [
                "work",
                "--every",
                "week",
                "-a",
                "x",
                "--every",
                "none",
                "-a",
                "y",
            ]
        )

        assert exit_code == 0
        items = load_list(taskli_env, "work").items
        assert [i.recurrence for i in items] == [None, "week"]

    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (
                ["work", "--every", "week"],
                "--every is not valid with the default view.",
            ),
            (
                ["work", "--every"],
                "--every is not valid with the default view.",
            ),
            (
                ["work", "-d", "1", "--every", "week"],
                "--every is not valid with -d/-i/-u/-rm.",
            ),
        ],
        ids=["view-every", "view-bare-every", "done-every"],
    )
    def test_rejected_where_not_valid(
        self, taskli_env, capsys, argv, expected
    ):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert expected in captured.err

    def test_done_adds_next_item(self, taskli_env, capsys, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 14))
        main(["home", "-a", "water", "--every", "week", "--due", "today"])
        capsys.readouterr()

        exit_code = main(["home", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ done #1 water (home)",
            "└── next due 2026-12-21 as #2",
        ]
        items = {i.id: i for i in load_list(taskli_env, "home").items}
        assert items["1"].recurrence is None
        assert items["2"].status == Status.TODO
        assert items["2"].recurrence == "week"
        assert items["2"].due_date.date() == date(2026, 12, 21)

    def test_copy_carries_rule(self, taskli_env, capsys):
        main(["work", "-a", "water", "--every", "week"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "home", "1"])

        assert exit_code == 0
        item = load_list(taskli_env, "home").items[0]
        assert item.recurrence == "week"

    def test_view_shows_marker(self, taskli_env, capsys):
        main(["work", "-a", "water", "--every", "week"])
        main(["work", "-a", "sweep"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        lines = captured.out.splitlines()
        assert exit_code == 0
        assert "↻" in next(line for line in lines if "water" in line)
        assert "↻" not in next(line for line in lines if "sweep" in line)

    def test_details_show_repeats_row(self, taskli_env, capsys):
        main(["work", "-a", "water", "--every", "week"])
        capsys.readouterr()

        exit_code = main(["work", "-D", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "repeats" in captured.out
        assert "every week" in captured.out


class TestReminders:
    def test_banner_on_view_with_overdue_item(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "1 overdue" in captured.err

    def test_no_banner_when_disabled(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        main(["--config", "show_reminders", "false"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.err == ""

    def test_banner_counts_nested_subtask(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1", "--due", past])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "1 overdue" in captured.err


class TestAgenda:
    def test_default_window_uses_configured_default(self, taskli_env, capsys):
        soon = (date.today() + timedelta(days=3)).strftime("%m-%d-%Y")
        far = (date.today() + timedelta(days=10)).strftime("%m-%d-%Y")
        main(["work", "-a", "soon", "--due", soon])
        main(["work", "-a", "far", "--due", far])
        capsys.readouterr()

        exit_code = main(["--agenda"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "soon" in captured.out
        assert "far" not in captured.out

    def test_window_today(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "tomorrow"])
        capsys.readouterr()

        exit_code = main(["--agenda", "today"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_window_week(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "tomorrow"])
        far = (date.today() + timedelta(days=10)).strftime("%m-%d-%Y")
        main(["work", "-a", "bravo", "--due", far])
        capsys.readouterr()

        exit_code = main(["--agenda", "week"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_window_overdue(self, taskli_env, capsys):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", past])
        main(["work", "-a", "bravo", "--due", "today"])
        capsys.readouterr()

        exit_code = main(["--agenda", "overdue"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_window_n_days(self, taskli_env, capsys):
        in_range = (date.today() + timedelta(days=3)).strftime("%m-%d-%Y")
        out_of_range = (date.today() + timedelta(days=5)).strftime("%m-%d-%Y")
        main(["work", "-a", "alpha", "--due", in_range])
        main(["work", "-a", "bravo", "--due", out_of_range])
        capsys.readouterr()

        exit_code = main(["--agenda", "3"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_config_default_window_picked_up(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        far = (date.today() + timedelta(days=5)).strftime("%m-%d-%Y")
        main(["work", "-a", "bravo", "--due", far])
        main(["--config", "agenda_window", "today"])
        capsys.readouterr()

        exit_code = main(["--agenda"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "bravo" not in captured.out

    def test_bad_window_token_exits_one(self, taskli_env, capsys):
        exit_code = main(["--agenda", "someday"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "today, week, overdue" in captured.out + captured.err

    def test_too_large_window_exits_one(self, taskli_env, capsys):
        exit_code = main(["--agenda", "9999999"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "today, week, overdue" in captured.out + captured.err

    def test_config_rejects_too_large_window(self, taskli_env):
        main(["--config", "agenda_window", "today"])

        exit_code = main(["--config", "agenda_window", "9999999"])

        assert exit_code == 1
        assert load_config(taskli_env).agenda_window == "today"

    def test_saved_too_large_window_still_works(self, taskli_env):
        config_file_path(taskli_env).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "agenda_window": "9999999",
                }
            )
        )

        assert main(["--agenda"]) == 0
        assert main(["--config", "agenda_window", "week"]) == 0
        assert load_config(taskli_env).agenda_window == "week"

    def test_rejects_modifiers(self, taskli_env, capsys):
        exit_code = main(["--agenda", "--priority", "high"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--priority is not valid with --agenda." in captured.err

    def test_conflicts_with_sibling_list_flag(self, taskli_env, capsys):
        exit_code = main(["--agenda", "--lists"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "not allowed with" in captured.err

    def test_wins_over_item_action(self, taskli_env, capsys):
        exit_code = main(["--agenda", "-a", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "warning:" in captured.out
        assert "multiple option groups" in captured.out

    def test_items_across_lists_sorted_chronologically(
        self, taskli_env, capsys
    ):
        later = (date.today() + timedelta(days=2)).strftime("%m-%d-%Y")
        sooner = (date.today() + timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "later-task", "--due", later])
        main(["groceries", "-a", "sooner-task", "--due", sooner])
        capsys.readouterr()

        exit_code = main(["--agenda", "week"])

        captured = capsys.readouterr()
        assert exit_code == 0
        sooner_pos = captured.out.index("sooner-task")
        later_pos = captured.out.index("later-task")
        assert sooner_pos < later_pos

    def test_subtask_with_due_date_shows_up(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        soon = (date.today() + timedelta(days=1)).strftime("%m-%d-%Y")
        main(["work", "-a", "child", "--under", "1", "--due", soon])
        capsys.readouterr()

        exit_code = main(["--agenda", "week"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "child" in captured.out


class TestFind:
    def test_matches_across_lists(self, taskli_env, capsys):
        main(["work", "-a", "quarterly review"])
        main(["home", "-a", "qrev notes"])
        main(["home", "-a", "unrelated"])
        capsys.readouterr()

        exit_code = main(["--find", "qrev"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "quarterly" in captured.out
        assert "notes" in captured.out
        assert "unrelated" not in captured.out
        assert "work" in captured.out
        assert "home" in captured.out

    def test_found_id_works_without_list(self, taskli_env, capsys):
        main(["work", "-a", "quarterly review"])
        main(["--find", "qrev"])
        capsys.readouterr()

        exit_code = main(["-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "done #1" in captured.out

    def test_no_match(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["--find", "zzzz"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert 'no items match "zzzz".' in captured.out

    @pytest.mark.parametrize("text", ["", "  "], ids=["empty", "blank"])
    def test_empty_text_is_an_error(self, taskli_env, capsys, text):
        exit_code = main(["--find", text])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--find needs text." in captured.err

    def test_rejects_modifiers(self, taskli_env, capsys):
        exit_code = main(["--find", "x", "--priority", "high"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--priority is not valid with --find." in captured.err

    def test_ignores_list(self, taskli_env, capsys):
        main(["home", "-a", "alpha"])
        main(["work", "-a", "alpha too"])
        capsys.readouterr()

        exit_code = main(["work", "--find", "alpha"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "home" in captured.out
        assert "alpha too" in captured.out

    def test_last_view_replays_find_after_done(self, taskli_env, capsys):
        main(["work", "-a", "alpha one"])
        main(["work", "-a", "alpha two"])
        main(["--find", "alpha"])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha one (work)\n")
        assert "alpha two" in captured.out
        assert captured.out.count("alpha one") == 2


@pytest.mark.usefixtures("after_change_list")
class TestDesc:
    def test_add_sets_description(self, taskli_env, capsys):
        exit_code = main(
            ["work", "-a", "migrate", "--desc", "blue/green first"]
        )

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 migrate (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.description == "blue/green first"

    def test_edit_replaces_description(self, taskli_env, capsys):
        main(["work", "-a", "migrate", "--desc", "old note"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--desc", "updated note"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ updated #1 migrate (work)" in captured.out
        item = load_list(taskli_env, "work").items[0]
        assert item.description == "updated note"

    def test_edit_empty_string_clears_description(self, taskli_env):
        main(["work", "-a", "migrate", "--desc", "old note"])

        exit_code = main(["work", "-e", "1", "--desc", ""])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.description is None

    @pytest.mark.parametrize(
        "desc_args",
        [["--desc", "none"], ["--desc", "NONE"], ["--desc"]],
        ids=["none", "none-caps", "bare"],
    )
    def test_edit_clear_token_clears_description(self, taskli_env, desc_args):
        main(["work", "-a", "migrate", "--desc", "old note"])

        exit_code = main(["work", "-e", "1", *desc_args])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.description is None

    @pytest.mark.parametrize(
        "desc_args",
        [["--desc", "none"], ["--desc"]],
        ids=["none", "bare"],
    )
    def test_add_clear_token_leaves_description_unset(
        self, taskli_env, desc_args
    ):
        exit_code = main(["work", "-a", "migrate", *desc_args])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.text == "migrate"
        assert item.description is None

    def test_add_stores_none_prefixed_text_verbatim(self, taskli_env):
        exit_code = main(["work", "-a", "migrate", "--desc", "nonesuch"])

        assert exit_code == 0
        item = load_list(taskli_env, "work").items[0]
        assert item.description == "nonesuch"


class TestDetails:
    def test_shows_task_detail(self, taskli_env, capsys):
        main(["work", "-a", "ship it"])
        capsys.readouterr()

        exit_code = main(["work", "-D", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "ship it" in captured.out
        assert "work / 1" in captured.out

    def test_alias(self, taskli_env, capsys):
        main(["work", "-a", "ship it"])
        capsys.readouterr()

        exit_code = main(["work", "--details", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "ship it" in captured.out

    def test_subtask_target(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-D", "1.1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "child" in captured.out

    def test_unknown_id_exits_1(self, taskli_env, capsys):
        main(["work", "-a", "ship it"])
        capsys.readouterr()

        exit_code = main(["work", "-D", "9"])

        assert exit_code == 1

    def test_rejects_modifier(self, taskli_env):
        exit_code = main(["work", "-D", "1", "-p", "high"])

        assert exit_code == 2


@pytest.mark.usefixtures("after_change_list")
class TestMoveCopy:
    def test_move_and_copy_are_mutually_exclusive_with_add(
        self, taskli_env, capsys
    ):
        exit_code = main(["work", "-a", "task", "-mv", "groceries"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "not allowed with argument" in captured.err

    def test_move_rejects_malformed_id(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-mv", "groceries", "1.x"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "ID must be an item id like 142 or 142.1." in captured.err

    def test_copy_rejects_malformed_id(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "groceries", "1.x"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "ID must be an item id like 142 or 142.1." in captured.err

    def test_move_accepts_dotted_id(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "-mv", "groceries", "1.1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ moved #2 child (groceries)" in captured.out
        assert load_list(taskli_env, "work").items[0].children == []
        assert [i.text for i in load_list(taskli_env, "groceries").items] == [
            "child"
        ]

    def test_copy_accepts_dotted_id(self, taskli_env, capsys):
        main(["work", "-a", "parent"])
        main(["work", "-a", "child", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "groceries", "1.1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ copied #2 child (groceries)" in captured.out
        assert [i.text for i in load_list(taskli_env, "groceries").items] == [
            "child"
        ]

    @pytest.mark.parametrize(
        "argv",
        [
            ["work", "-mv", "groceries", "1", "--tag", "urgent"],
            ["work", "-mv", "groceries", "1", "-p", "high"],
            ["work", "-mv", "groceries", "1", "--all"],
            ["work", "--copy", "groceries", "1", "--text", "new"],
            ["work", "--copy", "groceries", "1", "--add-tag", "urgent"],
        ],
        ids=[
            "move-tag",
            "move-priority",
            "move-all",
            "copy-text",
            "copy-add-tag",
        ],
    )
    def test_modifier_rejected_for_move_or_copy(
        self, taskli_env, capsys, argv
    ):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error:" in captured.err

    def test_move_creates_target_list_if_missing(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-mv", "groceries", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ moved #1 task (groceries)" in captured.out
        assert load_list(taskli_env, "work").items == []
        assert [i.text for i in load_list(taskli_env, "groceries").items] == [
            "task"
        ]

    def test_move_keeps_done_state_in_target(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work", "-d", "1"])
        before = load_list(taskli_env, "work").items[0]
        capsys.readouterr()

        main(["work", "-mv", "groceries", "1"])
        capsys.readouterr()

        moved = load_list(taskli_env, "groceries").items[0]
        assert moved.done is True
        assert before.completed_at is not None
        assert moved.completed_at == before.completed_at

    def test_move_no_ids_moves_every_item(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        capsys.readouterr()

        exit_code = main(["work", "-mv", "groceries"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "moved #1" in captured.out
        assert "moved #2" in captured.out
        assert load_list(taskli_env, "work").items == []
        assert len(load_list(taskli_env, "groceries").items) == 2

    def test_move_bad_id_warns_and_continues(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-mv", "groceries", "1", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "moved #1" in captured.out
        assert "warning:" in captured.out
        assert "no item with id 99" in captured.out
        assert load_list(taskli_env, "work").items == []

    def test_move_resorts_target(self, taskli_env, capsys):
        main(["--config", "default_sort", "priority"])
        main(["groceries", "--new"])
        main(["groceries", "-a", "low task", "-p", "low"])
        main(["work", "-a", "high task", "-p", "high"])
        capsys.readouterr()

        main(["work", "-mv", "groceries", "2"])
        capsys.readouterr()

        task_list = load_list(taskli_env, "groceries")
        assert [item.text for item in task_list.items] == [
            "high task",
            "low task",
        ]

    def test_copy_leaves_source_unchanged(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "groceries", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ copied #2 task (groceries)" in captured.out
        assert [i.text for i in load_list(taskli_env, "work").items] == [
            "task"
        ]
        assert [i.text for i in load_list(taskli_env, "groceries").items] == [
            "task"
        ]

    def test_copy_no_ids_copies_every_item(self, taskli_env, capsys):
        main(["work", "-a", "a"])
        main(["work", "-a", "b"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "groceries"])

        capsys.readouterr()
        assert exit_code == 0
        assert len(load_list(taskli_env, "work").items) == 2
        assert len(load_list(taskli_env, "groceries").items) == 2

    def test_copy_bad_id_warns_and_continues(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "--copy", "groceries", "1", "99"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "✓ copied #2 task (groceries)" in captured.out
        assert "warning:" in captured.out
        assert "no item with id 99" in captured.out

    def test_move_missing_source_list_raises(self, taskli_env, capsys):
        exit_code = main(["ghost", "-mv", "groceries", "1"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err


@pytest.mark.usefixtures("after_change_list")
class TestPrune:
    def test_removes_done_items(self, taskli_env, capsys):
        main(["work", "-a", "done task"])
        main(["work", "-a", "open task"])
        main(["work", "-d", "1"])
        capsys.readouterr()

        main(["work", "--prune"])
        capsys.readouterr()

        main(["work"])
        list_captured = capsys.readouterr()

        assert "done task" not in list_captured.out
        assert "open task" in list_captured.out

    def test_reports_each_pruned_item(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work", "-d", "1"])
        capsys.readouterr()

        main(["work", "--prune"])

        captured = capsys.readouterr()
        assert "✓ pruned #1 task (work)" in captured.out

    def test_no_done_items(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        prune_exit_code = main(["work", "--prune"])
        prune_captured = capsys.readouterr()

        main(["work"])
        list_captured = capsys.readouterr()

        assert prune_exit_code == 0
        assert "nothing to prune." in prune_captured.out
        assert "✓" not in prune_captured.out
        assert "task" in list_captured.out

    def test_missing_list_raises(self, taskli_env, capsys):
        exit_code = main(["ghost", "--prune"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err

    def test_implicit_inbox(self, taskli_env, capsys):
        main(["-a", "task"])
        main(["-d", "1"])
        capsys.readouterr()

        main(["--prune"])
        capsys.readouterr()

        main([])
        list_captured = capsys.readouterr()

        assert "task" not in list_captured.out

    def test_all_prunes_every_list_without_target(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work", "-d", "1"])
        main(["groceries", "-a", "buy milk"])
        main(["groceries", "-d", "2"])
        capsys.readouterr()

        exit_code = main(["--prune", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ pruned #1 task (work)" in captured.out
        assert "✓ pruned #2 buy milk (groceries)" in captured.out
        assert load_list(taskli_env, "work").items == []
        assert load_list(taskli_env, "groceries").items == []

    def test_all_nothing_to_prune_reports_once(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["groceries", "-a", "buy milk"])
        main(["home", "-a", "dust"])
        capsys.readouterr()

        exit_code = main(["--prune", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.count("nothing to prune.") == 1
        assert "✓" not in captured.out

    def test_all_with_target_scopes_to_its_subtree(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work", "-d", "1"])
        main(["work.meetings", "-a", "sub-task"])
        main(["work.meetings", "-d", "2"])
        main(["groceries", "-a", "buy milk"])
        main(["groceries", "-d", "3"])
        capsys.readouterr()

        exit_code = main(["work", "--prune", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ pruned #1 task (work)" in captured.out
        assert "✓ pruned #2 sub-task (work.meetings)" in captured.out
        assert "buy milk" not in captured.out
        assert load_list(taskli_env, "work").items == []
        assert load_list(taskli_env, "work.meetings").items == []
        assert len(load_list(taskli_env, "groceries").items) == 1

    def test_silent_prints_only_pruned_items(self, taskli_env, capsys):
        main(["work", "-a", "done task"])
        main(["work", "-a", "open task"])
        main(["work", "-d", "1"])
        main(["--config", "silent_prune", "true"])
        capsys.readouterr()

        exit_code = main(["work", "--prune"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ pruned #1 done task (work)" in captured.out
        assert "open task" not in captured.out
        assert "Priority" not in captured.out

    def test_silent_all_prints_only_pruned_items(self, taskli_env, capsys):
        main(["work", "-a", "done task"])
        main(["work", "-a", "open task"])
        main(["work", "-d", "1"])
        main(["groceries", "-a", "buy milk"])
        main(["groceries", "-a", "spare milk"])
        main(["groceries", "-d", "3"])
        main(["--config", "silent_prune", "true"])
        capsys.readouterr()

        exit_code = main(["--prune", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ pruned #1 done task (work)" in captured.out
        assert "✓ pruned #3 buy milk (groceries)" in captured.out
        assert "open task" not in captured.out
        assert "spare milk" not in captured.out

    def test_all_with_missing_target_raises(self, taskli_env, capsys):
        exit_code = main(["ghost", "--prune", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err


class TestAfterChange:
    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (["work", "-a", "bravo"], "✓ added #2 bravo (work)"),
            (["work", "-e", "1", "-t", "bravo"], "✓ updated #1 bravo (work)"),
            (["work", "-d", "1"], "✓ done #1 alpha (work)"),
            (["work", "-rm", "1"], "✓ removed #1 alpha (work)"),
            (["work", "-mv", "home", "1"], "✓ moved #1 alpha (home)"),
            (["work", "--copy", "home", "1"], "✓ copied #2 alpha (home)"),
        ],
        ids=["add", "edit", "done", "remove", "move", "copy"],
    )
    def test_line_is_default(self, taskli_env, capsys, argv, expected):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [expected]

    def test_line_prune_shows_pre_prune_paths(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo"])
        main(["work", "-a", "charlie"])
        main(["work", "-d", "1", "3"])
        capsys.readouterr()

        exit_code = main(["work", "--prune"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "✓ pruned #1 alpha (work)",
            "✓ pruned #3 charlie (work)",
        ]

    def test_line_prune_ignores_silent_prune(self, taskli_env, capsys):
        main(["--config", "silent_prune", "true"])
        main(["work", "-a", "alpha"])
        main(["work", "-d", "1"])
        capsys.readouterr()

        exit_code = main(["work", "--prune"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ pruned #1 alpha (work)"]

    def test_line_prune_nothing_prints_summary(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "--prune"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["nothing to prune."]

    def test_quiet_prints_nothing(self, taskli_env, capsys):
        main(["--config", "after_change", "quiet"])
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == ""

    def test_list_prints_change_and_list(self, taskli_env, capsys):
        main(["--config", "after_change", "list"])
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha (work)\n")
        assert "Priority" in captured.out

    def test_list_matches_line(self, taskli_env, capsys):
        argv = ["work", "-mv", "home", "1"]
        main(["work", "-a", "alpha"])
        capsys.readouterr()
        main(argv)
        line_captured = capsys.readouterr()
        main(["--undo"])
        main(["--config", "after_change", "list"])
        capsys.readouterr()

        main(argv)

        list_captured = capsys.readouterr()
        line = line_captured.out.splitlines()[0]
        assert list_captured.out.splitlines()[0] == line
        assert line.startswith("✓ ")

    @pytest.mark.parametrize(
        "mode",
        ["quiet", "line", "list", "last-view"],
        ids=["quiet", "line", "list", "last-view"],
    )
    def test_missing_id_warns_in_every_mode(self, taskli_env, capsys, mode):
        main(["--config", "after_change", mode])
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1", "9"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "warning:" in captured.out
        assert "no item with id 9" in captured.out

    def test_last_view_replays_agenda_after_done(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["--agenda", "week"])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha (work)\n")
        assert "bravo" in captured.out
        assert captured.out.count("alpha") == 1

    def test_last_view_replays_agenda_after_undone(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-d", "1"])
        main(["--agenda", "week"])
        capsys.readouterr()

        exit_code = main(["work", "-u", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ not done #1 alpha (work)\n")
        assert captured.out.count("alpha") == 2

    def test_last_view_replays_filtered_view(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha", "--tag", "x"])
        main(["work", "-a", "bravo"])
        main(["work", "--tag", "x"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha (work)\n")
        assert "Priority" in captured.out
        assert "bravo" not in captured.out

    def test_last_view_replays_planned_view(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--start", "3 days"])
        main(["work", "--planned"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha (work)\n")
        assert "bravo (starts" in captured.out
        assert captured.out.count("alpha") == 1

    def test_last_view_record_without_planned_key(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha"])
        main(["work", "-a", "bravo", "--start", "3 days"])
        save_last_view(taskli_env, {"op": "view", "list": "work"})
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.count("alpha") == 2
        assert "bravo" not in captured.out
        assert "1 planned task hidden" in captured.out

    def test_last_view_without_record_prints_line(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ done #1 alpha (work)"]

    def test_last_view_of_deleted_list_prints_line(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["home", "-a", "bravo"])
        main(["home"])
        main(["work", "-a", "alpha"])
        list_file_path(taskli_env, "home").unlink()
        capsys.readouterr()

        exit_code = main(["work", "-d", "2"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ done #2 alpha (work)"]
        assert captured.err == ""

    def test_last_view_of_unknown_op_prints_line(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha"])
        save_last_view(taskli_env, {"op": "lists"})
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ done #1 alpha (work)"]

    @pytest.mark.parametrize(
        "field",
        [{"due": 5}, {"priority": "bogus"}, {"priority": 5}],
        ids=["type", "lookup", "attribute"],
    )
    def test_last_view_of_malformed_record_prints_line(
        self, taskli_env, capsys, field
    ):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha"])
        save_last_view(taskli_env, {"op": "view", "list": "work", **field})
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ done #1 alpha (work)"]

    def test_last_view_replay_survives_delimiter_change(
        self, taskli_env, capsys
    ):
        main(["work.sub", "-a", "alpha"])
        main(["--config", "sublist_delimiter", "/"])
        main(["work/sub"])
        main(["--config", "sublist_delimiter", "."])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["work.sub", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ done #1 alpha (work.sub)\n")
        assert "Priority" in captured.out
        assert captured.out.count("alpha") == 2

    def test_last_view_skips_banner(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        main(["--agenda"])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "due today" not in captured.err

    def test_line_keeps_banner(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "--due", "today"])
        capsys.readouterr()

        exit_code = main(["work", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "1 due today" in captured.err

    def test_invalid_mode_errors(self, taskli_env, capsys):
        exit_code = main(["--config", "after_change", "nope"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert (
            "'nope' is not a valid value for 'after_change'." in captured.err
        )

    def test_lists_skips_last_view_file(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work"])
        capsys.readouterr()

        exit_code = main(["-l"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "work" in captured.out
        assert "last-view" not in captured.out


def tree_heads(output, names):
    # a tree's head label starts its line; a nested list's has a branch
    # prefix before it.
    lines = [line.rstrip() for line in output.splitlines()]

    return [line for line in lines if line in names]


class TestTrash:
    def test_shows_removed_item(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-a", "report", "--under", "1"])
        main(["work", "-a", "draft", "--under", "1.1"])
        main(["work", "-rm", "1.1"])
        capsys.readouterr()

        exit_code = main(["--trash"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "report" in captured.out
        assert "work / 1.1" in captured.out
        assert "└── ☐ draft" in captured.out
        assert "alpha" not in captured.out

    def test_empty_prints_message(self, taskli_env, capsys):
        exit_code = main(["--trash"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["the trash is empty."]

    def test_restore_round_trip(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(
            [
                "work",
                "-a",
                "report",
                "--under",
                "1",
                "--due",
                "tomorrow",
                "--desc",
                "quarterly",
            ]
        )
        main(["work", "-a", "draft", "--under", "1.1"])
        main(["work", "-a", "charlie", "--under", "1"])
        main(["work", "-d", "1.1.1"])
        before = load_list(taskli_env, "work")
        main(["work", "-rm", "1.1"])
        removed = load_list(taskli_env, "work")
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        assert exit_code == 0
        assert [i.text for i in removed.items[0].children] == ["charlie"]
        assert load_list(taskli_env, "work") == before

        capsys.readouterr()
        main(["--trash"])
        assert "the trash is empty." in capsys.readouterr().out

    def test_restore_unknown_number_warns(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--restore", "1", "9"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert captured.out.splitlines() == [
            "✓ restored #1 alpha (work)",
            "warning: no item numbered 9 in the trash.",
        ]

    def test_flags_ignore_list(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        trash_exit_code = main(["ghost", "--trash"])
        trash_captured = capsys.readouterr()

        restore_exit_code = main(["ghost", "--restore", "1"])
        restore_captured = capsys.readouterr()

        assert trash_exit_code == 0
        assert "alpha" in trash_captured.out
        assert restore_exit_code == 0
        assert "✓ restored #1 alpha (work)" in restore_captured.out

    @pytest.mark.parametrize(
        "modifier",
        [
            ["-p", "high"],
            ["--tag", "x"],
            ["--add-tag", "x"],
            ["--due", "today"],
            ["--today"],
            ["--undated"],
            ["--start", "today"],
            ["--every", "week"],
            ["--planned"],
            ["--text", "x"],
            ["--desc", "x"],
            ["--color", "teal"],
            ["--all"],
            ["--under", "1"],
        ],
        ids=[
            "priority",
            "tag",
            "add-tag",
            "due",
            "today",
            "undated",
            "start",
            "every",
            "planned",
            "text",
            "desc",
            "color",
            "all",
            "under",
        ],
    )
    @pytest.mark.parametrize(
        "command",
        [["--trash"], ["--restore", "1"]],
        ids=["trash", "restore"],
    )
    def test_rejects_modifiers(self, taskli_env, capsys, command, modifier):
        exit_code = main([*command, *modifier])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert f"is not valid with {command[0]}." in captured.err

    def test_file_is_not_a_list(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        main(["--lists"])
        names = complete_list_names("", argparse.Namespace())

        captured = capsys.readouterr()
        assert (taskli_env / ".trash.json").exists()
        assert "trash" not in captured.out
        assert names == ["work"]

    def test_restore_line_mode(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ restored #1 alpha (work)"]

    def test_restore_quiet_mode(self, taskli_env, capsys):
        main(["--config", "after_change", "quiet"])
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == ""

    @pytest.mark.usefixtures("after_change_list")
    def test_restore_list_mode(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ restored #1 alpha (work)" in captured.out
        assert "Priority" in captured.out

    def test_restore_last_view_mode(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["work"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("✓ restored #1 alpha (work)\n")
        assert "Priority" in captured.out
        assert "bravo" in captured.out
        assert "due today" not in captured.err

    @pytest.mark.parametrize(
        "prune_to_trash", ["false", "true"], ids=["delete", "to-trash"]
    )
    def test_restore_keeps_done_item_under_auto_prune(
        self, taskli_env, capsys, prune_to_trash
    ):
        main(["work", "-a", "alpha"])
        main(["work"])
        main(["work", "-a", "bravo"])
        main(["work", "-d", "2"])
        before = load_list(taskli_env, "work")
        main(["work", "-rm", "2"])
        main(["--config", "auto_prune", "true"])
        main(["--config", "prune_to_trash", prune_to_trash])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ restored #2 bravo (work)"]
        assert load_list(taskli_env, "work") == before

    @pytest.mark.parametrize(
        "prune_to_trash", ["false", "true"], ids=["delete", "to-trash"]
    )
    def test_restore_keeps_done_subtask_under_auto_prune(
        self, taskli_env, capsys, prune_to_trash
    ):
        main(["work", "-a", "alpha"])
        main(["work"])
        main(["work", "-a", "report"])
        main(["work", "-a", "draft", "--under", "2"])
        main(["work", "-d", "2.1"])
        before = load_list(taskli_env, "work")
        main(["work", "-rm", "2"])
        main(["--config", "auto_prune", "true"])
        main(["--config", "prune_to_trash", prune_to_trash])
        main(["--config", "after_change", "last-view"])
        capsys.readouterr()

        exit_code = main(["--restore", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["✓ restored #2 report (work)"]
        assert load_list(taskli_env, "work") == before

    @pytest.mark.usefixtures("after_change_list")
    @pytest.mark.parametrize(
        ("names", "expected"),
        [
            (["work", "groceries"], ["groceries", "work"]),
            (["work.a", "work.b"], ["work.a", "work.b"]),
            (["work", "work.a"], ["work"]),
            (["work.a", "home", "work.b"], ["work.a", "work.b", "home"]),
        ],
        ids=["unrelated", "siblings", "parent-and-child", "split-siblings"],
    )
    def test_restore_draws_separate_trees(
        self, taskli_env, capsys, names, expected
    ):
        # the trash numbers, and the item ids too: each list adds one item.
        numbers = [str(n) for n in range(1, len(names) + 1)]
        for name, item_id in zip(names, numbers, strict=True):
            main([name, "-a", "task"])
            main([name, "-rm", item_id])
        capsys.readouterr()

        exit_code = main(["--restore", *numbers])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.count("Priority") == len(names)
        assert tree_heads(captured.out, names) == expected

    @pytest.mark.usefixtures("after_change_list")
    def test_prune_all_draws_separate_trees(self, taskli_env, capsys):
        main(["groceries", "-a", "milk"])
        main(["work.meetings", "-a", "agenda"])
        capsys.readouterr()

        exit_code = main(["--prune", "--all"])

        captured = capsys.readouterr()
        names = ["inbox", "groceries", "work", "work.meetings", "meetings"]
        assert exit_code == 0
        assert tree_heads(captured.out, names) == [
            "inbox",
            "groceries",
            "work",
        ]
        assert "── meetings" in captured.out

    def test_prune_to_trash_setting(self, taskli_env, capsys):
        main(["--config", "prune_to_trash", "true"])
        main(["work", "-a", "alpha"])
        main(["work", "-d", "1"])
        main(["work", "--prune"])
        capsys.readouterr()

        exit_code = main(["--trash"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out

    @pytest.mark.parametrize(
        ("raw", "expected_exit_code", "expected_days"),
        [("45", 0, 45), ("none", 0, 0), ("-1", 1, 30)],
        ids=["days", "none", "negative"],
    )
    def test_retention_setting(
        self, taskli_env, capsys, raw, expected_exit_code, expected_days
    ):
        exit_code = main(["--config", "trash_retention_days", raw])

        assert exit_code == expected_exit_code
        assert load_config(taskli_env).trash_retention_days == expected_days


def undo_files(storage_dir):
    return {
        path.name: path.read_text()
        for path in (storage_dir / ".undo").iterdir()
    }


class TestUndo:
    def test_steps_back_through_commands(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "-a", "bravo", "-a", "charlie"])
        main(["work", "-a", "report"])
        added = load_list(taskli_env, "work")
        main(["work", "-a", "draft", "--under", "4"])
        nested = load_list(taskli_env, "work")
        main(["work", "-rm", "3", "4.1"])
        assert len(load_trash(taskli_env).entries) == 2

        first_exit_code = main(["--undo"])

        assert first_exit_code == 0
        assert load_list(taskli_env, "work") == nested
        assert load_trash(taskli_env).entries == []

        second_exit_code = main(["--undo"])

        assert second_exit_code == 0
        assert load_list(taskli_env, "work") == added

    def test_nothing_to_undo_errors(self, taskli_env, capsys):
        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "nothing to undo." in captured.err

    def test_line_mode(self, taskli_env, capsys):
        main(["work", "-a", "alpha", "-a", "bravo"])
        main(["work", "-rm", "1", "2"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "undid: removed #1 alpha (work)",
            "undid: removed #2 bravo (work)",
        ]

    def test_text_matches_undone_change_line(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()
        main(["work", "-rm", "1"])
        change_captured = capsys.readouterr()

        exit_code = main(["--undo"])

        undo_captured = capsys.readouterr()
        change_line = change_captured.out.splitlines()[0]
        assert exit_code == 0
        assert change_line.startswith("✓ removed #1")
        assert undo_captured.out.splitlines() == [
            f"undid: {change_line.removeprefix('✓ ')}"
        ]

    def test_quiet_mode(self, taskli_env, capsys):
        main(["--config", "after_change", "quiet"])
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == ""
        assert len(load_list(taskli_env, "work").items) == 1

    @pytest.mark.usefixtures("after_change_list")
    def test_list_mode(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "undid: removed #1 alpha (work)" in captured.out
        assert "Priority" in captured.out
        assert "alpha" in captured.out

    def test_last_view_mode(self, taskli_env, capsys):
        main(["--config", "after_change", "last-view"])
        main(["work", "-a", "alpha", "--due", "today"])
        main(["work", "-a", "bravo", "--due", "today"])
        main(["work"])
        main(["work", "-rm", "1"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.startswith("undid: removed #1 alpha (work)\n")
        assert "Priority" in captured.out
        assert "alpha" in captured.out
        assert "bravo" in captured.out
        assert "due today" not in captured.err

    def test_keeps_done_item_under_auto_prune(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        main(["work"])
        main(["work", "-a", "bravo"])
        main(["work", "-d", "2"])
        before = load_list(taskli_env, "work")
        main(["--config", "auto_prune", "true"])
        main(["--config", "after_change", "last-view"])
        main(["work", "-rm", "2"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == ["undid: removed #2 bravo (work)"]
        assert load_list(taskli_env, "work") == before

    def test_uses_restored_after_change(self, taskli_env, capsys):
        main(["--config", "after_change", "quiet"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.splitlines() == [
            "undid: set 'after_change' to 'quiet'."
        ]
        assert load_config(taskli_env).after_change == "line"

    def test_uses_restored_delimiter(self, taskli_env, capsys):
        main(["work.sub", "-a", "alpha"])
        main(["work.sub"])
        main(["--config", "after_change", "last-view"])
        main(["--config", "sublist_delimiter", "/"])
        capsys.readouterr()

        exit_code = main(["--undo"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "work.sub" in captured.out
        assert "work/sub" not in captured.out

    def test_brings_back_deleted_list(self, taskli_env, monkeypatch, capsys):
        monkeypatch.setattr("builtins.input", lambda _: "y")
        main(["work", "-a", "alpha"])
        before = load_list(taskli_env, "work")
        main(["work", "--delete"])
        assert not list_file_path(taskli_env, "work").exists()

        exit_code = main(["--undo"])

        assert exit_code == 0
        assert load_list(taskli_env, "work") == before

    @pytest.mark.parametrize(
        ("argv", "expected"),
        [
            (["--undo", "--all"], "--all is not valid with --undo."),
            (["work", "--undo"], "--undo does not take a LIST."),
            (["--undo", "3"], "--undo does not take a LIST."),
        ],
        ids=["modifier", "list-before", "list-after"],
    )
    def test_rejects_arguments(self, taskli_env, capsys, argv, expected):
        main(["work", "-a", "alpha"])
        before = load_list(taskli_env, "work")
        history = undo_files(taskli_env)
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert expected in captured.err
        assert load_list(taskli_env, "work") == before
        assert undo_files(taskli_env) == history

    @pytest.mark.parametrize(
        "argv",
        [
            ["work"],
            ["--all"],
            ["--agenda"],
            ["work", "-D", "1"],
            ["--lists"],
            ["--trash"],
            ["--config"],
            ["--config", "default_list"],
        ],
        ids=[
            "view",
            "all",
            "agenda",
            "details",
            "lists",
            "trash",
            "config",
            "config-key",
        ],
    )
    def test_read_only_command_keeps_history(self, taskli_env, capsys, argv):
        main(["work", "-a", "alpha"])
        history = undo_files(taskli_env)

        exit_code = main(argv)

        assert exit_code == 0
        assert len(history) == 1
        assert undo_files(taskli_env) == history

    def test_declined_delete_keeps_history(
        self, taskli_env, monkeypatch, capsys
    ):
        monkeypatch.setattr("builtins.input", lambda _: "n")
        main(["work", "-a", "alpha"])
        history = undo_files(taskli_env)

        exit_code = main(["work", "--delete"])

        assert exit_code == 1
        assert undo_files(taskli_env) == history

    def test_history_is_not_a_list(self, taskli_env, capsys):
        main(["work", "-a", "alpha"])
        capsys.readouterr()

        main(["--lists"])
        names = complete_list_names("", argparse.Namespace())

        captured = capsys.readouterr()
        assert (taskli_env / ".undo").exists()
        assert "undo" not in captured.out
        assert names == ["work"]

    @pytest.mark.parametrize(
        "flag",
        ["-u", "--undone", "--undon"],
        ids=["short", "long", "abbreviated"],
    )
    def test_undone_still_marks_not_done(self, taskli_env, capsys, flag):
        main(["work", "-a", "alpha"])
        main(["work", "-d", "1"])

        exit_code = main(["work", flag, "1"])

        assert exit_code == 0
        [item] = load_list(taskli_env, "work").items
        assert item.status is Status.TODO


def run_together(commands):
    script = (
        "import sys; from taskli.cli import main;"
        " sys.exit(main(sys.argv[1:]))"
    )
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", script, *argv],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            text=True,
        )
        for argv in commands
    ]
    try:
        errors = [process.communicate(timeout=60)[1] for process in processes]
    finally:
        # only a process that timed out is still running here.
        for process in processes:
            process.kill()

    return [process.returncode for process in processes], errors


class TestConcurrentCommands:
    def test_adds_to_one_list_keep_every_item(self, taskli_env):
        # creating these on first use is deliberately unlocked.
        save_config(taskli_env, Config())
        create_list(taskli_env, "work")
        texts = [f"task {n}" for n in range(6)]

        exit_codes, errors = run_together(
            [["work", "-a", text] for text in texts]
        )

        assert exit_codes == [0] * 6, errors
        items = load_list(taskli_env, "work").items
        assert sorted(item.text for item in items) == texts

    def test_removals_all_reach_trash(self, taskli_env):
        save_config(taskli_env, Config())
        ids = [str(n) for n in range(1, 7)]
        names = [f"list{item_id}" for item_id in ids]
        for name, item_id in zip(names, ids, strict=True):
            task_list = create_list(taskli_env, name)
            add_item(task_list, f"{name} task", item_id=item_id)
            save_list(taskli_env, task_list)

        exit_codes, errors = run_together(
            [
                [name, "-rm", item_id]
                for name, item_id in zip(names, ids, strict=True)
            ]
        )

        assert exit_codes == [0] * 6, errors
        assert [load_list(taskli_env, name).items for name in names] == [
            [] for _ in names
        ]
        entries = load_trash(taskli_env).entries
        assert sorted(entry.item.text for entry in entries) == [
            f"{name} task" for name in names
        ]

    def test_held_lock_errors(self, taskli_env, capsys, monkeypatch):
        monkeypatch.setattr("taskli.storage.lock.LOCK_TIMEOUT", 0)

        with storage_lock(taskli_env):
            exit_code = main(["work", "-a", "x"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "error:" in captured.err


class TestListsCommand:
    def test_shows_all_list_names(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["groceries", "--new"])
        capsys.readouterr()

        main(["--lists"])

        captured = capsys.readouterr()
        assert "work" in captured.out
        assert "groceries" in captured.out

    def test_shows_message_when_empty(self, taskli_env, capsys):
        main(["--lists"])

        captured = capsys.readouterr()
        assert "no lists yet" in captured.out

    def test_shows_nested_sublist(self, taskli_env, capsys):
        main(["work", "--new"])
        main(["work.meetings", "--new"])
        capsys.readouterr()

        main(["--lists"])

        captured = capsys.readouterr()
        lines = captured.out.splitlines()
        parent_line = next(line for line in lines if line.strip() == "work")
        child_line = next(
            line
            for line in lines
            if line.strip().endswith("meetings") and line.strip() != "meetings"
        )

        assert lines.index(child_line) > lines.index(parent_line)

    def test_similarly_prefixed_sibling(self, taskli_env, capsys):
        main(["work", "--new"])
        main(["work-log", "--new"])
        main(["work.meetings", "--new"])
        capsys.readouterr()

        main(["--lists"])

        captured = capsys.readouterr()
        lines = [line.strip() for line in captured.out.splitlines()]
        parent_index = lines.index("work")
        child_index = next(
            i
            for i, line in enumerate(lines)
            if line.endswith("meetings") and line != "meetings"
        )

        assert child_index == parent_index + 1


class TestAllCommand:
    def test_shows_every_list_items(self, taskli_env, capsys):
        main(["work", "-a", "finish report"])
        main(["groceries", "-a", "buy milk"])
        capsys.readouterr()

        main(["--all"])

        captured = capsys.readouterr()
        assert "work" in captured.out
        assert "finish report" in captured.out
        assert "groceries" in captured.out
        assert "buy milk" in captured.out

    def test_shows_message_when_empty(self, taskli_env, capsys):
        main(["--all"])

        captured = capsys.readouterr()
        assert "no lists yet" in captured.out

    def test_shows_sublist_under_parent(self, taskli_env, capsys):
        main(["work", "-a", "finish report"])
        main(["work.meetings", "-a", "sync with design"])
        capsys.readouterr()

        main(["--all"])

        captured = capsys.readouterr()
        lines = captured.out.splitlines()
        parent_index = next(
            i for i, line in enumerate(lines) if line.strip() == "work"
        )
        child_index = next(
            i
            for i, line in enumerate(lines)
            if line.strip().endswith("meetings") and line.strip() != "meetings"
        )

        assert child_index > parent_index
        assert "sync with design" in captured.out

    def test_with_target_scopes_to_its_subtree(self, taskli_env, capsys):
        main(["work", "-a", "finish report"])
        main(["work.meetings", "-a", "sync with design"])
        main(["groceries", "-a", "buy milk"])
        capsys.readouterr()

        main(["work", "--all"])

        captured = capsys.readouterr()
        assert "finish report" in captured.out
        assert "sync with design" in captured.out
        assert "groceries" not in captured.out
        assert "buy milk" not in captured.out

    def test_tag_filter_hides_lists_without_matches(self, taskli_env, capsys):
        main(["alpha", "-a", "keep me", "--tag", "urgent"])
        main(["beta", "-a", "drop me"])
        capsys.readouterr()

        main(["--all", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "keep me" in captured.out
        assert "drop me" not in captured.out
        assert "beta" not in captured.out

    def test_priority_filter_hides_lists_without_matches(
        self, taskli_env, capsys
    ):
        main(["alpha", "-a", "keep me", "--priority", "high"])
        main(["beta", "-a", "drop me", "--priority", "medium"])
        capsys.readouterr()

        main(["--all", "--priority", "high"])

        captured = capsys.readouterr()
        assert "keep me" in captured.out
        assert "drop me" not in captured.out
        assert "beta" not in captured.out

    def test_target_all_with_tag_prunes_to_matching_subtree(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "plain top", "--tag", "later"])
        main(["work.meetings", "-a", "standup", "--tag", "urgent"])
        main(["work.other", "-a", "plain other", "--tag", "later"])
        capsys.readouterr()

        main(["work", "--all", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "meetings" in captured.out
        assert "standup" in captured.out
        assert "work" in captured.out
        assert "plain top" not in captured.out
        assert "plain other" not in captured.out

    def test_target_all_filter_matching_nothing_reports_by_tag(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "task", "--priority", "medium"])
        capsys.readouterr()

        exit_code = main(["work", "--all", "--tag", "ghost"])

        captured = capsys.readouterr()
        assert "no items match the given filter." in captured.out
        assert exit_code == 0

    def test_target_all_filter_matching_nothing_reports_by_priority(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "task", "--priority", "medium"])
        capsys.readouterr()

        exit_code = main(["work", "--all", "--priority", "low"])

        captured = capsys.readouterr()
        assert "no items match the given filter." in captured.out
        assert exit_code == 0

    def test_all_filter_matching_nothing_reports_by_tag(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "task", "--priority", "medium"])
        main(["home", "-a", "chore", "--priority", "medium"])
        capsys.readouterr()

        exit_code = main(["--all", "--tag", "ghost"])

        captured = capsys.readouterr()
        assert "no items match the given filter." in captured.out
        assert "no lists yet" not in captured.out
        assert exit_code == 0

    def test_all_filter_matching_nothing_reports_by_priority(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "task", "--priority", "medium"])
        main(["home", "-a", "chore", "--priority", "medium"])
        capsys.readouterr()

        exit_code = main(["--all", "--priority", "low"])

        captured = capsys.readouterr()
        assert "no items match the given filter." in captured.out
        assert "no lists yet" not in captured.out
        assert exit_code == 0

    def test_all_filter_on_empty_storage_reports_no_lists(
        self, taskli_env, capsys
    ):
        exit_code = main(["--all", "--tag", "ghost"])

        captured = capsys.readouterr()
        assert "no lists yet" in captured.out
        assert "no items match" not in captured.out
        assert exit_code == 0


class TestNewList:
    def test_creates_empty_list(self, taskli_env, capsys):
        exit_code = main(["groceries", "--new"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "created list 'groceries'" in captured.out

    def test_rejects_excessive_depth(self, taskli_env, capsys):
        exit_code = main(["work.meetings.boring.extra", "--new"])

        captured = capsys.readouterr()

        assert exit_code == 1
        assert "nested too deep" in captured.err

    def test_new_list_creates_with_color(self, taskli_env, capsys):
        exit_code = main(["groceries", "--new", "--color", "coral"])

        assert exit_code == 0
        assert load_list(taskli_env, "groceries").color is Color.CORAL

    def test_uses_configured_default_color(self, taskli_env, capsys):
        main(["--config", "default_color", "teal"])
        capsys.readouterr()

        main(["groceries", "--new"])
        capsys.readouterr()

        task_list = load_list(taskli_env, "groceries")
        assert task_list.color == Color.TEAL

    def test_new_list_rejects_invalid_color(self, taskli_env, capsys):
        exit_code = main(["groceries", "--new", "--color", "notacolor"])

        captured = capsys.readouterr()

        assert exit_code == 2
        assert "invalid choice" in captured.err

    def test_sublist_inherits_parent_color(self, taskli_env, capsys):
        main(["work", "--new", "--color", "blue"])
        capsys.readouterr()

        main(["work.meetings", "--new"])
        capsys.readouterr()

        assert load_list(taskli_env, "work.meetings").color is Color.BLUE

    def test_explicit_color_overrides_inheritance(self, taskli_env, capsys):
        main(["work", "--new", "--color", "blue"])
        capsys.readouterr()

        main(["work.other", "--new", "--color", "red"])
        capsys.readouterr()

        assert load_list(taskli_env, "work.other").color is Color.RED

    def test_inheritance_disabled_falls_back_to_default(
        self, taskli_env, capsys
    ):
        main(["--config", "inherit_sublist_color", "false"])
        main(["work", "--new", "--color", "blue"])
        capsys.readouterr()

        main(["work.notes", "--new"])
        capsys.readouterr()

        assert load_list(taskli_env, "work.notes").color is Color.WHITE

    def test_new_sublist_creates_missing_parent(self, taskli_env, capsys):
        exit_code = main(["work.meetings", "--new"])
        capsys.readouterr()

        main(["--lists"])
        lists_captured = capsys.readouterr()

        assert exit_code == 0
        assert "work" in lists_captured.out
        assert "meetings" in lists_captured.out


class TestDeleteList:
    def test_deletes_with_confirmation(self, taskli_env, monkeypatch, capsys):
        monkeypatch.setattr("builtins.input", lambda _: "y")
        main(["groceries", "--new"])
        capsys.readouterr()

        rm_exit_code = main(["groceries", "--delete"])
        capsys.readouterr()

        main(["--lists"])
        lists_captured = capsys.readouterr()

        assert rm_exit_code == 0
        assert "groceries" not in lists_captured.out

    def test_cascades_to_children(self, taskli_env, monkeypatch, capsys):
        prompts = []
        monkeypatch.setattr(
            "builtins.input", lambda p: prompts.append(p) or "y"
        )
        main(["work", "-a", "task"])
        main(["work.meetings", "-a", "sub-task"])
        capsys.readouterr()

        main(["work", "--delete"])
        capsys.readouterr()

        main(["--lists"])
        lists_captured = capsys.readouterr()

        assert "work" not in lists_captured.out
        assert "meetings" not in lists_captured.out
        assert "work.meetings" in prompts[0]

    def test_missing_list_errors(self, taskli_env, monkeypatch, capsys):
        monkeypatch.setattr("builtins.input", lambda _: "y")

        exit_code = main(["ghost", "--delete"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err


class TestRenameList:
    def test_renames_list(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "--rename", "job"])

        captured = capsys.readouterr()
        main(["--lists"])
        lists_captured = capsys.readouterr()

        assert exit_code == 0
        assert "renamed 'work' to 'job'" in captured.out
        assert "job" in lists_captured.out
        assert "work" not in lists_captured.out
        assert load_list(taskli_env, "job").items[0].text == "task"

    def test_cascades_to_children(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work.meetings", "-a", "sub-task"])
        capsys.readouterr()

        exit_code = main(["work", "--rename", "job"])

        captured = capsys.readouterr()
        main(["--lists"])
        lists_captured = capsys.readouterr()

        assert exit_code == 0
        assert "renamed 'work' to 'job' and 1 sublist(s)" in captured.out
        assert "job" in lists_captured.out
        assert "meetings" in lists_captured.out
        assert "work" not in lists_captured.out
        assert load_list(taskli_env, "job.meetings").items[0].text == (
            "sub-task"
        )

    def test_empty_name_errors(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "--rename", ""])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--rename needs a NEW_NAME." in captured.err
        assert load_list(taskli_env, "work").items[0].text == "task"

    def test_missing_list_errors(self, taskli_env, capsys):
        exit_code = main(["ghost", "--rename", "job"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "does not exist" in captured.err

    def test_existing_target_errors(self, taskli_env, capsys):
        main(["work", "--new"])
        main(["job", "--new"])
        capsys.readouterr()

        exit_code = main(["work", "--rename", "job"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "already exists" in captured.err

    def test_self_rename_is_noop(self, taskli_env, capsys):
        main(["work", "--new"])
        capsys.readouterr()

        exit_code = main(["work", "--rename", "work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "already named 'work'" in captured.out

    @pytest.mark.usefixtures("after_change_list")
    def test_default_list_follows_rename(self, taskli_env, capsys):
        main(["work", "--new"])
        main(["--config", "default_list", "work"])
        capsys.readouterr()

        main(["work", "--rename", "job"])
        capsys.readouterr()

        exit_code = main(["-a", "task"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 task (job)" in captured.out

    def test_rejects_modifiers(self, taskli_env, capsys):
        exit_code = main(["work", "--rename", "job", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--tag is not valid with --rename." in captured.err


class TestColorCommand:
    def test_changes_color(self, taskli_env, capsys):
        main(["work", "--new"])
        capsys.readouterr()

        exit_code = main(["work", "--color", "teal"])

        capsys.readouterr()

        assert exit_code == 0
        assert load_list(taskli_env, "work").color is Color.TEAL

    def test_missing_list_errors(self, taskli_env, capsys):
        exit_code = main(["ghost", "--color", "teal"])

        captured = capsys.readouterr()

        assert exit_code == 1
        assert "does not exist" in captured.err

    def test_rejects_invalid_color(self, taskli_env, capsys):
        main(["work", "--new"])
        capsys.readouterr()

        exit_code = main(["work", "--color", "notacolor"])

        captured = capsys.readouterr()

        assert exit_code == 2
        assert "invalid choice" in captured.err


class TestConfigCommand:
    def test_no_args_lists_all_keys(self, taskli_env, capsys):
        exit_code = main(["--config"])

        captured = capsys.readouterr()

        assert exit_code == 0
        assert "auto_prune" in captured.out
        assert "default_color" in captured.out

    def test_key_only_prints_current_value(self, taskli_env, capsys):
        exit_code = main(["--config", "default_list"])

        captured = capsys.readouterr()

        assert exit_code == 0
        assert captured.out.strip() == "inbox"

    def test_key_and_value_sets_and_persists(self, taskli_env, capsys):
        exit_code = main(["--config", "auto_prune", "true"])

        captured = capsys.readouterr()

        assert exit_code == 0
        assert "set 'auto_prune' to 'true'" in captured.out
        assert load_config(taskli_env).auto_prune is True

    def test_sets_default_color(self, taskli_env, capsys):
        exit_code = main(["--config", "default_color", "teal"])

        capsys.readouterr()

        assert exit_code == 0
        assert load_config(taskli_env).default_color == Color.TEAL

    def test_unknown_key_errors(self, taskli_env, capsys):
        exit_code = main(["--config", "nope", "x"])

        captured = capsys.readouterr()

        assert exit_code == 1
        assert "not a config key" in captured.err

    def test_invalid_value_errors(self, taskli_env, capsys):
        exit_code = main(["--config", "auto_prune", "sortof"])

        captured = capsys.readouterr()

        assert exit_code == 1
        assert "not a valid value for 'auto_prune'" in captured.err

    def test_invalid_utf8_file_prints_clean_err(self, taskli_env, capsys):
        config_file_path(taskli_env).write_bytes(b"\xff")

        exit_code = main(["work", "-a", "task"])

        # rich may wrap the message at any space.
        captured = capsys.readouterr()
        err = " ".join(captured.err.split())
        assert exit_code == 1
        assert captured.out == ""
        assert err.startswith("error: config file")
        assert err.endswith("is corrupted and could not be read.")

    def test_default_sort_change_resorts_all_lists(self, taskli_env, capsys):
        main(["work", "--new"])
        main(["work", "-a", "low task", "-p", "low"])
        main(["work", "-a", "high task", "-p", "high"])
        capsys.readouterr()

        exit_code = main(["--config", "default_sort", "priority"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "set 'default_sort' to 'priority'" in captured.out

        task_list = load_list(taskli_env, "work")
        assert [item.text for item in task_list.items] == [
            "high task",
            "low task",
        ]
        assert [item.id for item in task_list.items] == ["2", "1"]


class TestDefaultListAction:
    def test_bare_invocation_shows_inbox(self, taskli_env, capsys):
        exit_code = main([])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "inbox" in captured.out

    @pytest.mark.usefixtures("after_change_list")
    def test_bare_invocation_uses_configured_default_list(
        self, taskli_env, capsys
    ):
        main(["--config", "default_list", "work"])
        capsys.readouterr()

        exit_code = main(["-a", "task"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "✓ added #1 task (work)" in captured.out

    def test_bare_invocation_excludes_descendants(self, taskli_env, capsys):
        main(["-a", "task"])
        main(["inbox.notes", "-a", "sub-task"])
        capsys.readouterr()

        exit_code = main([])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "task" in captured.out
        assert "sub-task" not in captured.out
        assert "notes" not in captured.out

    def test_list_name_shows_items(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "task" in captured.out

    def test_list_name_with_tag_filter(self, taskli_env, capsys):
        main(["work", "-a", "a", "--tag", "urgent"])
        main(["work", "-a", "b", "--tag", "later"])
        capsys.readouterr()

        main(["work", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "a" in captured.out
        assert "b" not in captured.out


class TestSublistDelimiter:
    def test_accepts_configured_delimiter_for_nested_name(
        self, taskli_env, capsys
    ):
        main(["--config", "sublist_delimiter", "/"])
        capsys.readouterr()

        exit_code = main(["work/meetings", "--new"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "created list 'work/meetings'" in captured.out
        assert load_list(taskli_env, "work.meetings").name == "work.meetings"

    def test_lists_shows_tree_structure_regardless_of_delimiter(
        self, taskli_env, capsys
    ):
        main(["--config", "sublist_delimiter", "/"])
        main(["work/meetings", "--new"])
        capsys.readouterr()

        exit_code = main(["--lists"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "work" in captured.out
        assert "meetings" in captured.out
        assert "work/meetings" not in captured.out

    def test_renders_nested_list_view_title_with_configured_delimiter(
        self, taskli_env, capsys
    ):
        main(["--config", "sublist_delimiter", "/"])
        main(["work/meetings", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work/meetings"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "work/meetings" in captured.out
        assert "work.meetings" not in captured.out

    def test_shows_child_section(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work.meetings", "-a", "sub-task"])
        capsys.readouterr()

        exit_code = main(["work", "--all"])

        captured = capsys.readouterr()

        assert exit_code == 0
        assert "task" in captured.out
        assert "sub-task" in captured.out
        assert "meetings" in captured.out

    def test_grandchild_shown_under_parent(self, taskli_env, capsys):
        main(["work.meetings.notes", "-a", "deep-task"])
        capsys.readouterr()

        main(["work", "--all"])
        top_captured = capsys.readouterr()

        main(["work.meetings", "--all"])
        mid_captured = capsys.readouterr()

        assert "deep-task" in top_captured.out
        assert "meetings" in top_captured.out
        assert "notes" in top_captured.out
        assert "deep-task" in mid_captured.out

    def test_tag_filter_applies_to_sublists(self, taskli_env, capsys):
        main(["work", "-a", "a", "--tag", "urgent"])
        main(["work.meetings", "-a", "b", "--tag", "urgent"])
        main(["work.meetings", "-a", "c", "--tag", "later"])
        capsys.readouterr()

        main(["work", "--all", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "a" in captured.out
        assert "b" in captured.out
        assert "c" not in captured.out

    def test_tag_filter_ignores_descendants_without_all(
        self, taskli_env, capsys
    ):
        main(["work", "-a", "a", "--tag", "urgent"])
        main(["work.meetings", "-a", "b", "--tag", "urgent"])
        capsys.readouterr()

        main(["work", "--tag", "urgent"])

        captured = capsys.readouterr()
        assert "a" in captured.out
        assert "b" not in captured.out

    def test_empty_child_section_shown_without_filter(
        self, taskli_env, capsys
    ):
        main(["work.meetings", "--new"])
        capsys.readouterr()

        main(["work", "--all"])

        captured = capsys.readouterr()
        assert "meetings" in captured.out

    def test_default_view_excludes_descendants(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        main(["work.meetings", "-a", "sub-task"])
        capsys.readouterr()

        main(["work"])

        captured = capsys.readouterr()
        assert "task" in captured.out
        assert "sub-task" not in captured.out
        assert "meetings" not in captured.out


class TestOptionGroupPriority:
    def test_list_mgmt_wins_over_item_action(self, taskli_env, capsys):
        exit_code = main(["groceries", "--new", "-a", "buy milk"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "warning:" in captured.out
        assert "multiple option groups" in captured.out
        assert "created list 'groceries'" in captured.out
        assert "added" not in captured.out
        assert "✓" not in captured.out

    def test_list_mgmt_wins_over_config(self, taskli_env, capsys):
        exit_code = main(["--lists", "--config"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "warning:" in captured.out
        assert "no lists yet" in captured.out
        assert "auto_prune" not in captured.out

    @pytest.mark.usefixtures("after_change_list")
    def test_item_action_wins_over_config(self, taskli_env, capsys):
        exit_code = main(["--config", "-a", "x"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "warning:" in captured.out
        assert "✓ added #1 x (inbox)" in captured.out

    def test_delete_wins_over_done_which_never_runs(
        self, taskli_env, monkeypatch, capsys
    ):
        monkeypatch.setattr("builtins.input", lambda _: "y")
        main(["groceries", "-a", "buy milk"])
        capsys.readouterr()

        exit_code = main(["groceries", "--delete", "-d", "1"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "deleted list 'groceries'" in captured.out
        assert "✓" not in captured.out
        assert "does not exist" not in captured.err


class TestFlagCombinations:
    @pytest.mark.parametrize(
        "argv",
        [
            ["work", "-d", "1", "--tag", "urgent"],
            ["work", "-u", "1", "-p", "high"],
            ["work", "-rm", "1", "--text", "new"],
            ["work", "--prune", "-p", "high"],
            ["work", "--new", "-p", "high"],
            ["work", "-a", "task", "--all"],
            ["work", "-e", "1", "--all"],
            ["work", "-d", "1", "--due", "today"],
            ["work", "--prune", "--due", "today"],
            ["work", "-mv", "groceries", "--due", "today"],
            ["work", "--desc", "x"],
            ["work", "-a", "task", "--today"],
            ["work", "-e", "1", "--today"],
            ["work", "-a", "task", "--due", "today", "--due", "tomorrow"],
            ["work", "-e", "1", "--due", "today", "--due", "tomorrow"],
            ["--config", "--today"],
            ["--agenda", "--today"],
        ],
        ids=[
            "done-tag",
            "undone-priority",
            "remove-text",
            "prune-priority",
            "new-priority",
            "add-all",
            "edit-all",
            "done-due",
            "prune-due",
            "move-due",
            "view-desc",
            "add-today",
            "edit-today",
            "add-repeated-due",
            "edit-repeated-due",
            "config-today",
            "agenda-today",
        ],
    )
    def test_modifier_rejected_for_op(self, taskli_env, capsys, argv):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error:" in captured.err

    def test_today_on_edit_names_today(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--today"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--today is not valid with -e/--edit." in captured.err

    def test_today_on_add_names_today(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "x", "--today"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--today is not valid with -a/--add." in captured.err

    def test_undated_on_add_names_undated(self, taskli_env, capsys):
        exit_code = main(["work", "-a", "x", "--undated"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--undated is not valid with -a/--add." in captured.err

    def test_undated_on_edit_names_undated(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(["work", "-e", "1", "--undated"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--undated is not valid with -e/--edit." in captured.err

    def test_repeated_due_on_add_names_flag(self, taskli_env, capsys):
        exit_code = main(
            ["work", "-a", "x", "--due", "today", "--due", "tomorrow"]
        )

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "-a/--add takes one --due value." in captured.err

    def test_repeated_due_on_edit_names_flag(self, taskli_env, capsys):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(
            ["work", "-e", "1", "--due", "today", "--due", "tomorrow"]
        )

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "-e/--edit takes one --due value." in captured.err

    @pytest.mark.parametrize(
        "argv",
        [
            ["work", "--desc", ""],
            ["work", "--desc"],
            ["work", "--prune", "--desc"],
            ["work", "-d", "1", "--desc"],
            ["work", "-d", "1", "--desc", ""],
        ],
        ids=[
            "view-empty",
            "view-bare",
            "prune-bare",
            "done-bare",
            "done-empty",
        ],
    )
    def test_empty_desc_rejected_where_not_valid(
        self, taskli_env, capsys, argv
    ):
        main(["work", "-a", "task"])
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--desc is not valid with" in captured.err

    def test_config_with_three_args_errors(self, taskli_env, capsys):
        exit_code = main(["--config", "a", "b", "c"])

        assert exit_code == 2

    def test_help_exits_zero(self, taskli_env, capsys):
        exit_code = main(["--help"])

        assert exit_code == 0


class TestVersion:
    def test_prints_version(self, taskli_env, capsys):
        exit_code = main(["--version"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert __version__ in captured.out


class TestPath:
    def test_prints_storage_dir(self, taskli_env, capsys, tmp_path):
        exit_code = main(["--path"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.strip() == str(tmp_path)


class TestMigrate:
    def test_migrates_stale_files_and_reports(self, taskli_env, capsys):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )

        exit_code = main(["--migrate"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "migrated 'config'." in captured.out
        assert "migrated 'inbox'." in captured.out

    def test_second_run_reports_all_current(self, taskli_env, capsys):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )
        main(["--migrate"])
        capsys.readouterr()

        exit_code = main(["--migrate"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "'inbox' already current." in captured.out
        assert "'config' already current." in captured.out

    def test_stale_list_view_points_at_migrate(self, taskli_env, capsys):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        exit_code = main(["inbox"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "--migrate" in captured.out + captured.err

    def test_stale_config_read_exits_one(self, taskli_env, capsys):
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )

        exit_code = main(["--config"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "--migrate" in captured.out + captured.err

    def test_rejects_modifiers(self, taskli_env, capsys):
        exit_code = main(["--migrate", "--tag", "x"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "error:" in captured.err

    def test_unreadable_config_still_reports_every_file(
        self, taskli_env, capsys
    ):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text("not valid json")

        exit_code = main(["--migrate"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "migrated 'inbox'." in captured.out
        assert "could not read 'config'; skipped." in captured.out

    def test_no_config_file_creates_none(self, taskli_env, capsys):
        exit_code = main(["--migrate"])

        capsys.readouterr()
        assert exit_code == 0
        assert not config_file_path(taskli_env).exists()


class TestPlacement:
    @pytest.fixture
    def manual_work(self, taskli_env, capsys):
        main(["--config", "default_sort", "manual"])
        main(["work", "-a", "a", "-a", "b", "-a", "c"])
        capsys.readouterr()

        return taskli_env

    def test_add_before_places_at_anchor(self, manual_work, capsys):
        exit_code = main(["-a", "d", "--before", "2"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["a", "d", "b", "c"]

    def test_add_after_places_at_anchor(self, manual_work, capsys):
        exit_code = main(["-a", "d", "--after", "1"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["a", "d", "b", "c"]

    def test_add_shared_after_keeps_item_order(self, manual_work, capsys):
        exit_code = main(["--after", "1", "-a", "x", "-a", "y"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["a", "x", "y", "b", "c"]

    def test_add_binds_anchor_per_item(self, manual_work, capsys):
        exit_code = main(["work", "-a", "x", "--after", "1", "-a", "y"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["a", "x", "b", "c", "y"]

    def test_add_own_anchor_overrides_shared(self, manual_work, capsys):
        exit_code = main(
            ["--before", "2", "-a", "x", "--after", "1", "-a", "y"]
        )

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["a", "x", "y", "b", "c"]

    def test_add_subtask_anchor_nests_new_item(self, manual_work, capsys):
        main(["-a", "x", "--under", "1"])
        main(["-a", "y", "--under", "1"])
        capsys.readouterr()

        exit_code = main(["-a", "z", "--before", "1.2"])

        capsys.readouterr()
        assert exit_code == 0
        parent, *_ = load_list(manual_work, "work").items
        assert [child.text for child in parent.children] == ["x", "z", "y"]

    def test_edit_before_moves_item(self, manual_work, capsys):
        exit_code = main(["-e", "3", "--before", "1"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["c", "a", "b"]

    def test_edit_after_moves_item(self, manual_work, capsys):
        exit_code = main(["-e", "1", "--after", "3"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["b", "c", "a"]

    def test_manual_keeps_order_on_later_add(self, manual_work, capsys):
        main(["-e", "3", "--before", "1"])

        exit_code = main(["work", "-a", "d"])

        capsys.readouterr()
        assert exit_code == 0
        items = load_list(manual_work, "work").items
        assert [item.text for item in items] == ["c", "a", "b", "d"]

    @pytest.mark.parametrize(
        "argv",
        [
            ["-a", "x", "--before", "1"],
            ["-e", "2", "--after", "1"],
        ],
        ids=["add", "edit"],
    )
    def test_refused_unless_manual(self, taskli_env, capsys, argv):
        main(["work", "-a", "a", "-a", "b"])
        capsys.readouterr()

        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "need default_sort manual" in captured.err
        assert [i.text for i in load_list(taskli_env, "work").items] == [
            "a",
            "b",
        ]

    @pytest.mark.parametrize(
        ("argv", "message"),
        [
            (
                ["-a", "x", "--before", "1", "--after", "2"],
                "--before and --after cannot both be given.",
            ),
            (
                ["-e", "1", "--before", "2", "--after", "3"],
                "--before and --after cannot both be given.",
            ),
            (
                ["-a", "x", "--before", "1", "--under", "2"],
                "--under cannot be combined with --before/--after.",
            ),
            (
                ["--under", "2", "-a", "x", "--after", "1"],
                "--under cannot be combined with --before/--after.",
            ),
            (
                ["--after", "1", "-a", "x", "--under", "2"],
                "--under cannot be combined with --before/--after.",
            ),
            (
                ["--under", "2", "-a", "x", "--before", "1"],
                "--under cannot be combined with --before/--after.",
            ),
            (
                ["-e", "1", "--before", "2", "--under", "3"],
                "--under cannot be combined with --before/--after.",
            ),
            (
                ["-e", "1", "2", "--before", "3"],
                "--before/--after take a single id.",
            ),
            (
                ["-a", "x", "--before", ""],
                "ID must be an item id like 142 or 142.1.",
            ),
            (
                ["-a", "x", "--after", "abc"],
                "ID must be an item id like 142 or 142.1.",
            ),
            (
                ["-e", "1", "--before", ""],
                "ID must be an item id like 142 or 142.1.",
            ),
        ],
        ids=[
            "add-both",
            "edit-both",
            "add-under-own",
            "add-under-shared",
            "add-anchor-shared-under-own",
            "add-under-shared-anchor-own",
            "edit-under",
            "edit-several-ids",
            "add-empty-id",
            "add-bad-id",
            "edit-empty-id",
        ],
    )
    def test_parse_errors(self, taskli_env, capsys, argv, message):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert message in captured.err

    @pytest.mark.parametrize("flag", ["--before", "--after"])
    def test_edit_unknown_anchor_changes_nothing(
        self, manual_work, capsys, flag
    ):
        before = file_contents(manual_work)

        exit_code = main(["-e", "1", flag, "99", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "no item with id 99" in captured.err
        assert file_contents(manual_work) == before

    @pytest.mark.parametrize(
        "argv",
        [["--before", "1"], ["--after", "1"], ["-d", "1", "--before", "2"]],
        ids=["before", "after", "status"],
    )
    def test_rejected_outside_add_and_edit(self, taskli_env, capsys, argv):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "is not valid with" in captured.err

    @pytest.mark.parametrize("flag", ["--before", "--after"])
    def test_saved_view_rejects_flag(self, taskli_env, capsys, flag):
        exit_code = main([flag, "1", "--save-view", "v"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "is not valid with" in captured.err


class TestModifierRegistryParity:
    def test_flags_are_registry_attributes(self):
        assert set(MODIFIER_FLAGS) <= set(registry.ATTRIBUTES)

    def test_every_filterable_attr_has_a_flag_dest(self):
        # the VIEW command indexes MODIFIER_FLAGS[name].filter_dest for
        # every registry.filterable() name; a gap would KeyError at runtime.
        for name in registry.filterable():
            assert MODIFIER_FLAGS[name].filter_dest is not None

    def test_every_modifier_attr_has_a_flag(self):
        # the item commands iterate MODIFIER_FLAGS for every attribute
        # carrying modifier_ops; a gap would drop that modifier silently.
        for name, attr in registry.ATTRIBUTES.items():
            if attr.modifier_ops:
                assert name in MODIFIER_FLAGS

    def test_color_is_not_an_item_modifier(self):
        assert registry.ATTRIBUTES["color"].modifier_ops == frozenset()

    def test_due_date_spec_is_multi_with_today_token(self):
        spec = MODIFIER_FLAGS["due_date"]

        assert spec.multi
        (today_arg,) = (arg for arg in spec.args if arg.dest == "today")
        assert today_arg.filter_word == "today"

    def test_multi_flags_are_the_filter_alternatives(self):
        multi = {
            name
            for name in registry.filterable()
            if MODIFIER_FLAGS[name].multi
        }
        alternatives = {
            name
            for name, attr in registry.filterable().items()
            if attr.filter_alternatives
        }

        assert multi == alternatives

    def test_hand_wired_dests_are_the_scope_flags(self):
        # parser.validate guards every MODIFIER_FLAGS dest plus these
        # hand-wired scope flags; any other dest would escape the guard.
        parser = argparse.ArgumentParser()
        add_modifiers(parser)
        flagged = {
            arg.dest for spec in MODIFIER_FLAGS.values() for arg in spec.args
        }

        dests = set(vars(parser.parse_args([])))

        assert dests - flagged == {"all", "under", "before", "after"}


class TestCommands:
    def test_names_are_unique(self):
        names = [command.name for command in COMMANDS]

        assert len(names) == len(set(names))

    def test_modifiers_are_real_dests(self):
        dests = {
            flag.dest
            for flag in (
                *SCOPE_FLAGS,
                *(f for spec in MODIFIER_FLAGS.values() for f in spec.args),
            )
        }

        for command in COMMANDS:
            assert command.modifiers <= dests, command.name


@pytest.mark.usefixtures("after_change_list")
class TestSaveView:
    def test_save_stores_flags_as_typed(self, taskli_env, capsys):
        seed_priority_lists()
        capsys.readouterr()

        exit_code = main(
            ["work", "-p", "high", "--tag", "planned", "--save-view", "focus"]
        )

        captured = capsys.readouterr()
        assert exit_code == 0
        assert load_saved_views(taskli_env).views == {
            "focus": "work -p high --tag planned"
        }
        assert "saved view 'focus': " in captured.out
        assert "work -p high --tag planned" in captured.out
        assert "alpha" not in captured.out

    def test_save_strips_the_equals_spelling(self, taskli_env):
        exit_code = main(["-p", "high", "--save-view=focus"])

        assert exit_code == 0
        assert load_saved_views(taskli_env).views == {"focus": "-p high"}

    def test_save_rejects_an_abbreviated_save_flag(self, taskli_env, capsys):
        exit_code = main(["-p", "high", "--save-v", "focus"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "spell out '--save-v' as '--save-view'" in captured.err
        assert load_saved_views(taskli_env).views == {}

    def test_save_rejects_an_abbreviated_view_flag(self, taskli_env, capsys):
        exit_code = main(["--ag", "week", "--save-view", "v"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "spell out '--ag' as '--agenda'" in captured.err
        assert load_saved_views(taskli_env).views == {}

    def test_save_overwrites(self, taskli_env):
        main(["-p", "high", "--save-view", "focus"])

        main(["-p", "low", "--save-view", "focus"])

        assert load_saved_views(taskli_env).views == {"focus": "-p low"}

    @pytest.mark.parametrize(
        ("argv", "message"),
        [
            (["-a", "x", "--save-view", "v"], "only the default view"),
            (["-d", "1", "--save-view", "v"], "only the default view"),
            (["@a", "--save-view", "b"], "can't use another view"),
            (["--view", "a", "--save-view", "b"], "can't use another view"),
        ],
        ids=["add", "done", "at-view", "view-flag"],
    )
    def test_save_rejects_other_commands(
        self, taskli_env, capsys, argv, message
    ):
        exit_code = main(argv)

        captured = capsys.readouterr()
        assert exit_code == 2
        assert message in captured.err
        assert load_saved_views(taskli_env).views == {}

    def test_save_rejects_a_modifier_the_view_cannot_take(
        self, taskli_env, capsys
    ):
        exit_code = main(["--find", "x", "-p", "high", "--save-view", "v"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--priority is not valid with --find." in captured.err

    def test_save_rejects_a_bad_name(self, taskli_env, capsys):
        exit_code = main(["--save-view", "bad name"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "'bad name' is not a valid view name." in captured.err
        assert load_saved_views(taskli_env).views == {}

    def test_undo_removes_a_saved_view(self, taskli_env, capsys):
        main(["-p", "high", "--save-view", "focus"])

        exit_code = main(["--undo"])

        assert exit_code == 0
        assert load_saved_views(taskli_env).views == {}


@pytest.mark.usefixtures("after_change_list")
class TestRunView:
    @pytest.mark.parametrize(
        "run",
        [["@focus"], ["--view", "focus"]],
        ids=["at", "view-flag"],
    )
    def test_run_matches_typed_flags(self, taskli_env, capsys, run):
        seed_priority_lists()
        capsys.readouterr()
        main(["work", "-p", "high"])
        typed = capsys.readouterr().out
        main(["work", "-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        exit_code = main(run)

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == typed
        assert "alpha" in captured.out
        assert "beta" not in captured.out

    def test_agenda_view(self, taskli_env, capsys):
        seed_due_items()
        capsys.readouterr()
        main(["--agenda", "week"])
        typed = capsys.readouterr().out
        main(["--agenda", "week", "--save-view", "ag"])
        capsys.readouterr()

        exit_code = main(["@ag"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == typed
        assert "t1" in captured.out

    def test_find_view(self, taskli_env, capsys):
        seed_priority_lists()
        capsys.readouterr()
        main(["--find", "alpha"])
        typed = capsys.readouterr().out
        main(["--find", "alpha", "--save-view", "f"])
        capsys.readouterr()

        exit_code = main(["--view", "f"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == typed
        assert "alpha" in captured.out

    def test_single_flag_view(self, taskli_env, capsys):
        seed_due_items()
        capsys.readouterr()
        main(["--today"])
        typed = capsys.readouterr().out
        main(["--today", "--save-view", "t"])
        capsys.readouterr()

        exit_code = main(["@t"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == typed
        assert "t1" in captured.out
        assert "t2" not in captured.out

    @pytest.mark.parametrize(
        "run", [["@nope"], ["--view", "nope"]], ids=["at", "view-flag"]
    )
    def test_unknown_view(self, taskli_env, capsys, run):
        exit_code = main(run)

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "no saved view 'nope'." in captured.err

    @pytest.mark.parametrize("extra", [["-a", "x"], ["-d", "1"], ["--views"]])
    def test_run_rejects_a_command_that_is_not_a_view(
        self, taskli_env, capsys, extra
    ):
        main(["-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        exit_code = main(["@focus", *extra])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "a saved view runs only with view flags." in captured.err

    def test_run_rejects_a_stored_view_naming_another(
        self, taskli_env, capsys
    ):
        save_saved_views(
            taskli_env, SavedViews(views={"a": "@b", "b": "-p high"})
        )

        exit_code = main(["@a"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "can't use another view" in captured.err


@pytest.mark.usefixtures("after_change_list")
class TestViewMerge:
    def test_command_line_value_wins(self, taskli_env, capsys):
        seed_priority_lists()
        main(["work", "-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        exit_code = main(["@focus", "-p", "low"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "beta" in captured.out
        assert "alpha" not in captured.out

    def test_typed_agenda_replaces_the_stored_one(self, taskli_env, capsys):
        seed_due_items()
        main(["--agenda", "week", "--save-view", "ag"])
        capsys.readouterr()
        main(["--agenda", "3"])
        typed = capsys.readouterr().out

        exit_code = main(["@ag", "--agenda", "3"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out == typed

    def test_repeatable_flag_adds(self, taskli_env, capsys):
        seed_due_items()
        main(["--due", "today", "--save-view", "soon"])
        capsys.readouterr()

        exit_code = main(["@soon", "--due", "tomorrow"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "t1" in captured.out
        assert "t2" in captured.out
        assert "t3" not in captured.out

    def test_extra_scope_flag_merges(self, taskli_env, capsys):
        seed_priority_lists()
        main(["-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        exit_code = main(["@focus", "--all"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "gamma" in captured.out
        assert "beta" not in captured.out

    def test_view_list_runs_when_none_typed(self, taskli_env, capsys):
        seed_priority_lists()
        main(["work", "-p", "high", "--save-view", "w"])
        capsys.readouterr()

        main(["@w"])

        captured = capsys.readouterr()
        assert "alpha" in captured.out
        assert "gamma" not in captured.out

    def test_typed_list_replaces_the_view_list(self, taskli_env, capsys):
        seed_priority_lists()
        main(["work", "-p", "high", "--save-view", "w"])
        capsys.readouterr()

        exit_code = main(["--view", "w", "home"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "gamma" in captured.out
        assert "alpha" not in captured.out

    def test_view_without_list_takes_a_typed_list(self, taskli_env, capsys):
        seed_priority_lists()
        main(["-p", "high", "--save-view", "f"])
        capsys.readouterr()

        exit_code = main(["--view", "f", "work"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "alpha" in captured.out
        assert "gamma" not in captured.out

    def test_at_name_with_a_list_is_an_argparse_error(
        self, taskli_env, capsys
    ):
        main(["-p", "high", "--save-view", "f"])
        capsys.readouterr()

        exit_code = main(["@f", "home"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "unrecognized arguments: home" in captured.err

    def test_view_and_at_name_together_error(self, taskli_env, capsys):
        main(["-p", "high", "--save-view", "f"])
        capsys.readouterr()

        exit_code = main(["--view", "f", "@f"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "give one saved view" in captured.err


@pytest.mark.usefixtures("after_change_list")
class TestDropView:
    def test_drop_removes_the_view(self, taskli_env, capsys):
        main(["-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        exit_code = main(["--drop-view", "focus"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "dropped view 'focus'." in captured.out
        assert load_saved_views(taskli_env).views == {}

    def test_drop_unknown_view(self, taskli_env, capsys):
        exit_code = main(["--drop-view", "nope"])

        captured = capsys.readouterr()
        assert exit_code == 1
        assert "no saved view 'nope'." in captured.err


@pytest.mark.usefixtures("after_change_list")
class TestViewsList:
    def test_views_lists_sorted(self, taskli_env, capsys):
        main(["-p", "low", "--save-view", "zed"])
        main(["--find", "x", "--save-view", "abe"])
        capsys.readouterr()

        exit_code = main(["--views"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert captured.out.index("abe") < captured.out.index("zed")
        assert "--find x" in captured.out
        assert "-p low" in captured.out

    def test_views_with_none_saved(self, taskli_env, capsys):
        exit_code = main(["--views"])

        captured = capsys.readouterr()
        assert exit_code == 0
        assert "no saved views." in captured.out

    def test_views_rejects_modifiers(self, taskli_env, capsys):
        exit_code = main(["--views", "-p", "high"])

        captured = capsys.readouterr()
        assert exit_code == 2
        assert "--priority is not valid with --views." in captured.err

    def test_config_table_hides_views(self, taskli_env, capsys):
        main(["-p", "high", "--save-view", "focus"])
        capsys.readouterr()

        main(["--config"])

        captured = capsys.readouterr()
        assert "focus" not in captured.out

    def test_views_are_saved_apart_from_the_config(self, taskli_env):
        main(["-p", "high", "--save-view", "focus"])

        assert (taskli_env / SAVED_VIEWS_FILE_NAME).exists()
        assert "focus" not in config_file_path(taskli_env).read_text()


class TestCompletion:
    def test_autocomplete_invoked(self, taskli_env, monkeypatch, capsys):
        calls = []
        monkeypatch.setattr(
            "taskli.cli.app.argcomplete.autocomplete",
            lambda parser, *a, **kw: calls.append(parser),
        )

        main(["--version"])

        capsys.readouterr()
        assert len(calls) == 1
        assert isinstance(calls[0], argparse.ArgumentParser)

    def test_package_init_has_argcomplete_marker(self):
        with open(taskli.cli.__file__, encoding="utf-8") as init_file:
            head = init_file.read(1024)

        assert "PYTHON_ARGCOMPLETE_OK" in head

    def test_complete_list_names_returns_seeded_names(self, taskli_env):
        main(["alpha", "-a", "first"])
        main(["beta", "-a", "second"])

        names = complete_list_names("", argparse.Namespace())

        assert names == ["alpha", "beta"]

    def test_complete_list_names_includes_views(self, taskli_env):
        main(["alpha", "-a", "first"])
        main(["-p", "high", "--save-view", "focus"])

        names = complete_list_names("", argparse.Namespace())

        assert names == ["alpha", "@focus"]

    def test_complete_view_names(self, taskli_env):
        main(["-p", "high", "--save-view", "focus"])
        main(["--find", "x", "--save-view", "look"])

        names = complete_view_names("", argparse.Namespace())

        assert sorted(names) == ["focus", "look"]

    def test_complete_view_names_without_a_views_file(self, taskli_env):
        assert complete_view_names("", argparse.Namespace()) == []

    @pytest.mark.parametrize(
        ("namespace", "expects_overdue"),
        [
            (argparse.Namespace(add=None, edit=None), True),
            (argparse.Namespace(add=[["x"]], edit=None), False),
            (argparse.Namespace(add=None, edit=["1"]), False),
        ],
        ids=["filter", "add", "edit"],
    )
    def test_complete_due_keywords(self, namespace, expects_overdue):
        keywords = complete_due_keywords("", namespace)

        assert "today" in keywords
        assert "next-week" in keywords
        assert "eow" in keywords
        assert "eom" in keywords
        assert "monday" in keywords
        assert "none" in keywords
        assert ("overdue" in keywords) is expects_overdue

    def test_due_after_a_omits_overdue(self, tmp_path):
        completions = complete_line("tk -a x --due ", tmp_path)

        assert "today" in completions
        assert "overdue" not in completions

    def test_due_without_a_offers_overdue(self, tmp_path):
        completions = complete_line("tk --due ", tmp_path)

        assert "overdue" in completions

    def test_complete_start_keywords(self):
        keywords = complete_start_keywords("", argparse.Namespace())

        assert "today" in keywords
        assert "next-week" in keywords
        assert "monday" in keywords
        assert "none" in keywords
        assert "overdue" not in keywords

    def test_complete_every_keywords(self):
        keywords = complete_every_keywords("", argparse.Namespace())

        assert keywords[:2] == ["day", "week"]
        assert "monday" in keywords
        assert keywords[-1] == "none"
        assert "today" not in keywords
