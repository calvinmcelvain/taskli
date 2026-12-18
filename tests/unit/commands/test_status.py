from datetime import date

import pytest

from taskli.commands.add import add
from taskli.commands.details import item_details
from taskli.commands.edit import edit
from taskli.commands.status import batch_actions
from taskli.commands.transfer import copy, move
from taskli.commands.trash import trash_entries
from taskli.exceptions import (
    AmbiguousItemError,
    CorruptedTrashFileError,
    ItemNotFoundError,
    OutdatedListFileError,
)
from taskli.models.attributes import Status
from taskli.storage.config import save_config
from taskli.storage.lists import list_file_path, load_list, save_list
from taskli.storage.trash import trash_file_path
from taskli.workspace import Workspace
from utils import (
    block_reads,
    copy_file,
    file_contents,
    freeze_today,
    ids_and_texts,
    resource_text,
    save_shared_id,
)


class TestMarkDone:
    def test_marks_and_returns_view(self, taskli_env, config):
        add("work", ["task"], {})

        result = batch_actions("work", done=["1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == ["done #1 task (work)"]
        assert result.item_view.items[0].status is Status.DONE

    def test_missing_id_taints_exit_and_warns(self, taskli_env, config):
        add("work", ["task"], {})

        result = batch_actions("work", done=["1", "99"])

        assert result.exit_code == 1
        assert [c.summary for c in result.changes] == ["done #1 task (work)"]
        assert len(result.warnings) == 1
        assert "99" in result.warnings[0]

    def test_marks_nested_path_partial_success(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", done=["1.1", "1.9"])

        assert result.exit_code == 1
        assert [c.summary for c in result.changes] == [
            "done #1.1 child (work)"
        ]
        assert len(result.warnings) == 1
        assert result.item_view.items[0].children[0].status is Status.DONE

    def test_marks_ancestor_and_descendant_both(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", done=["1", "1.1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "done #1 parent (work)",
            "done #1.1 child (work)",
        ]
        parent = result.item_view.items[0]
        assert parent.status is Status.DONE
        assert parent.children[0].status is Status.DONE


class TestMarkUndone:
    def test_resets_status_to_todo(self, taskli_env, config):
        add("work", ["task"], {})
        batch_actions("work", done=["1"])

        result = batch_actions("work", undone=["1"])

        assert result.item_view.items[0].status is Status.TODO


class TestMarkInProgress:
    def test_sets_status(self, taskli_env, config):
        add("work", ["task"], {})

        result = batch_actions("work", in_progress=["1"])

        assert result.item_view.items[0].status is Status.IN_PROGRESS


class TestRemoveItems:
    def test_removes_named_ids(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        result = batch_actions("work", remove=["1", "2"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["c"]

    def test_missing_id_taints_exit(self, taskli_env, config):
        add("work", ["a"], {})

        result = batch_actions("work", remove=["99"])

        assert result.exit_code == 1
        assert len(result.warnings) == 1

    def test_removes_nested_path(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", remove=["1.1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "removed #1.1 child (work)"
        ]
        assert result.item_view.items[0].children == []

    def test_non_adjacent_ids_keep_user_order(self, taskli_env, config):
        add("work", ["a", "b", "c", "d"], {})

        result = batch_actions("work", remove=["1", "3"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["b", "d"]
        assert [c.summary for c in result.changes] == [
            "removed #1 a (work)",
            "removed #3 c (work)",
        ]

    def test_duplicate_id_acts_once(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        result = batch_actions("work", remove=["1", "1"])

        assert result.exit_code == 0
        assert [item.text for item in result.item_view.items] == ["b", "c"]
        assert [c.summary for c in result.changes] == ["removed #1 a (work)"]
        assert result.warnings == []

    def test_ancestor_covers_descendant(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", remove=["1", "1.1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "removed #1 parent (work)"
        ]
        assert result.item_view.items == []
        assert result.warnings == []

    def test_ancestor_covers_descendant_reverse(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", remove=["1.1", "1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "removed #1 parent (work)"
        ]
        assert result.item_view.items == []

    def test_subtree_goes_to_trash(self, taskli_env, config):
        add("work", ["a"], {})
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="2")

        batch_actions("work", remove=["2"])

        [entry] = trash_entries()
        assert entry.item.id == "2"
        assert entry.item.text == "parent"
        assert [child.text for child in entry.item.children] == ["child"]
        assert entry.list_name == "work"

        items = load_list(taskli_env, "work").items
        assert [item.text for item in items] == ["a"]

    def test_trash_keeps_pre_removal_paths(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["a", "b", "c", "d"], {}, parent_id="1")

        batch_actions("work", remove=["1.1", "1.3"])
        batch_actions("work", remove=["1.1"])

        assert [(e.item.id, e.item.text) for e in trash_entries()] == [
            ("1.1", "b"),
            ("1.1", "a"),
            ("1.3", "c"),
        ]

    def test_other_items_keep_ids(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        batch_actions("work", remove=["1"])

        assert ids_and_texts(taskli_env, "work") == [("2", "b"), ("3", "c")]

    def test_missing_id_writes_no_trash(self, taskli_env, config):
        add("work", ["a"], {})

        batch_actions("work", remove=["99"])

        assert not trash_file_path(taskli_env).exists()

    def test_corrupted_trash_leaves_list_untouched(self, taskli_env, config):
        add("work", ["a", "b"], {})
        list_path = list_file_path(taskli_env, "work")
        before = list_path.read_text()
        trash_file_path(taskli_env).write_text("not json")

        with pytest.raises(CorruptedTrashFileError):
            batch_actions("work", remove=["1"])

        assert list_path.read_text() == before


class TestBatchActions:
    def test_marks_run_before_removals(self, taskli_env, config):
        add("work", ["a", "b", "c", "d"], {})

        result = batch_actions(
            "work", done=["1"], in_progress=["2"], remove=["4"]
        )

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "done #1 a (work)",
            "in progress #2 b (work)",
            "removed #4 d (work)",
        ]
        items = result.item_view.items
        assert [item.text for item in items] == ["a", "b", "c"]
        assert items[0].status is Status.DONE
        assert items[1].status is Status.IN_PROGRESS

    def test_missing_id_taints_exit_other_groups_applied(
        self, taskli_env, config
    ):
        add("work", ["a", "b"], {})

        result = batch_actions("work", done=["1"], remove=["99"])

        assert result.exit_code == 1
        assert [c.summary for c in result.changes] == ["done #1 a (work)"]
        assert len(result.warnings) == 1
        assert result.item_view.items[0].status is Status.DONE

    def test_ancestor_removal_after_descendant_mark(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        result = batch_actions("work", done=["1.1"], remove=["1"])

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "done #1.1 child (work)",
            "removed #1 parent (work)",
        ]
        assert result.item_view.items == []

    def test_empty_call_is_noop(self, taskli_env, config):
        add("work", ["a"], {})

        result = batch_actions("work")

        assert result.exit_code == 0
        assert result.messages == []
        assert [item.text for item in result.item_view.items] == ["a"]

    def test_removal_changes_keep_given_paths(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})

        result = batch_actions("work", remove=["1", "2"])

        assert [
            (c.action, c.item_id, c.text, c.list_name) for c in result.changes
        ] == [
            ("removed", "1", "a", "work"),
            ("removed", "2", "b", "work"),
        ]

    def test_mark_changes_carry_labels(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})
        batch_actions("work", done=["3"])

        result = batch_actions(
            "work", done=["1"], in_progress=["2"], undone=["3"]
        )

        assert [(c.action, c.item_id, c.text) for c in result.changes] == [
            ("done", "1", "a"),
            ("in progress", "2", "b"),
            ("not done", "3", "c"),
        ]

    def test_missing_id_records_no_change(self, taskli_env, config):
        add("work", ["a"], {})

        result = batch_actions("work", done=["1", "99"])

        assert [(c.action, c.item_id) for c in result.changes] == [
            ("done", "1")
        ]

    def test_trash_keeps_mark_from_same_call(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        batch_actions("work", done=["1.1"], remove=["1"])

        [entry] = trash_entries()
        assert entry.item.status is Status.TODO
        assert entry.item.children[0].status is Status.DONE

    def test_marks_ignore_corrupted_trash(self, taskli_env, config):
        add("work", ["a", "b", "c"], {})
        trash_path = trash_file_path(taskli_env)
        trash_path.write_text("not json")

        result = batch_actions(
            "work", done=["1"], in_progress=["2"], undone=["3"]
        )

        assert result.exit_code == 0
        assert len(result.changes) == 3
        assert trash_path.read_text() == "not json"

    def test_acts_across_lists(self, taskli_env, config):
        add("work", ["a", "b"], {})
        add("home", ["c", "d"], {})

        result = batch_actions(
            None, done=["1"], in_progress=["4"], remove=["2", "3"]
        )

        assert result.exit_code == 0
        assert [c.summary for c in result.changes] == [
            "done #1 a (work)",
            "in progress #4 d (home)",
            "removed #2 b (work)",
            "removed #3 c (home)",
        ]
        assert result.item_view is None
        assert [view.name for view in result.tree_view] == ["work", "home"]
        [work_item] = load_list(taskli_env, "work").items
        [home_item] = load_list(taskli_env, "home").items
        assert work_item.status is Status.DONE
        assert home_item.status is Status.IN_PROGRESS
        assert [(e.item.id, e.list_name) for e in trash_entries()] == [
            ("2", "work"),
            ("3", "home"),
        ]

    def test_partial_success_across_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = batch_actions(None, done=["1", "99"], remove=["2"])

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 99."]
        assert [(c.action, c.item_id) for c in result.changes] == [
            ("done", "1"),
            ("removed", "2"),
        ]
        assert load_list(taskli_env, "home").items == []

    def test_views_only_touched_list(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = batch_actions(None, done=["2"])

        assert result.item_view.name == "home"
        assert result.tree_view is None

    def test_no_view_when_nothing_found(self, taskli_env, config):
        add("work", ["a"], {})

        result = batch_actions(None, done=["99"])

        assert result.exit_code == 1
        assert result.item_view is None
        assert result.tree_view is None


class TestRepeat:
    @pytest.fixture(autouse=True)
    def today(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 12, 14))

    def test_done_item_gets_one_next_occurrence(self, taskli_env, config):
        add("home", ["water"], {"recurrence": "week", "due_date": "today"})

        result = batch_actions("home", done=["1"])

        assert result.exit_code == 0
        assert result.warnings == []
        [change] = result.changes
        assert change.notes == ("next due 2026-12-21 as #2",)
        items = {item.id: item for item in load_list(taskli_env, "home").items}
        assert items.keys() == {"1", "2"}
        assert items["1"].status is Status.DONE
        assert items["1"].recurrence is None
        assert items["2"].status is Status.TODO
        assert items["2"].recurrence == "week"
        assert items["2"].due_date.date() == date(2026, 12, 21)

    def test_undated_item_counts_from_today(self, taskli_env, config):
        add("home", ["water"], {"recurrence": "week"})

        result = batch_actions("home", done=["1"])

        [change] = result.changes
        assert change.notes == ("next due 2026-12-21 as #2",)
        copy = load_list(taskli_env, "home").get_item("2")
        assert copy.due_date.date() == date(2026, 12, 21)

    def test_done_twice_makes_one_copy(self, taskli_env, config):
        add("home", ["water"], {"recurrence": "week"})
        batch_actions("home", done=["1"])

        result = batch_actions("home", done=["1"])

        assert [c.notes for c in result.changes] == [()]
        assert ids_and_texts(taskli_env, "home") == [
            ("1", "water"),
            ("2", "water"),
        ]

    def test_undone_then_done_makes_one_copy(self, taskli_env, config):
        add("home", ["water"], {"recurrence": "week"})
        batch_actions("home", done=["1"])
        batch_actions("home", undone=["1"])

        batch_actions("home", done=["1"])

        assert len(load_list(taskli_env, "home").items) == 2

    def test_subtask_repeats_under_same_parent(self, taskli_env, config):
        add("home", ["parent"], {})
        add(
            "home",
            ["child"],
            {"recurrence": "week", "due_date": "today"},
            parent_id="1",
        )

        result = batch_actions("home", done=["1.1"])

        [change] = result.changes
        assert change.notes == ("next due 2026-12-21 as #1.2",)
        [parent] = load_list(taskli_env, "home").items
        assert [(c.id, c.status) for c in parent.children] == [
            ("1.1", Status.DONE),
            ("1.2", Status.TODO),
        ]

    def test_parent_and_subtask_give_one_repeat(self, taskli_env, config):
        add("home", ["parent"], {"recurrence": "week"})
        add("home", ["child"], {"recurrence": "week"}, parent_id="1")

        result = batch_actions("home", done=["1", "1.1"])

        assert [c.notes for c in result.changes] == [
            ("next due 2026-12-21 as #2",),
            (),
        ]
        old, copy = load_list(taskli_env, "home").items
        assert old.children[0].recurrence is None
        assert copy.id == "2"
        assert [(c.id, c.status, c.recurrence) for c in copy.children] == [
            ("2.1", Status.TODO, "week")
        ]

    def test_removed_subtask_is_not_copied(self, taskli_env, config):
        add("home", ["parent"], {"recurrence": "week"})
        add("home", ["keep", "drop"], {}, parent_id="1")

        batch_actions("home", done=["1"], remove=["1.2"])

        old, copy = load_list(taskli_env, "home").items
        assert [c.text for c in old.children] == ["keep"]
        assert [c.text for c in copy.children] == ["keep"]

    def test_item_in_removed_subtree_does_not_repeat(self, taskli_env, config):
        add("home", ["parent"], {})
        add("home", ["child"], {"recurrence": "week"}, parent_id="1")

        result = batch_actions("home", done=["1.1"], remove=["1"])

        assert result.warnings == []
        assert [c.notes for c in result.changes] == [(), ()]
        assert load_list(taskli_env, "home").items == []

    def test_top_level_items_get_different_ids(self, taskli_env, config):
        add("home", ["a", "b"], {"recurrence": "week"})

        result = batch_actions("home", done=["1", "2"])

        assert [c.notes for c in result.changes] == [
            ("next due 2026-12-21 as #3",),
            ("next due 2026-12-21 as #4",),
        ]
        assert [i.id for i in load_list(taskli_env, "home").items] == [
            "1",
            "2",
            "3",
            "4",
        ]

    def test_repeats_in_two_lists(self, taskli_env, config):
        add("work", ["a"], {"recurrence": "week"})
        add("home", ["b"], {"recurrence": "week"})

        result = batch_actions(None, done=["1", "2"])

        assert [(c.list_name, c.notes) for c in result.changes] == [
            ("work", ("next due 2026-12-21 as #3",)),
            ("home", ("next due 2026-12-21 as #4",)),
        ]
        assert ids_and_texts(taskli_env, "work") == [("1", "a"), ("3", "a")]
        assert ids_and_texts(taskli_env, "home") == [("2", "b"), ("4", "b")]

    def test_note_names_id_after_resort(self, taskli_env, config):
        config.default_sort = "priority"
        save_config(taskli_env, config)
        add("home", ["parent"], {})
        add("home", ["rec"], {"recurrence": "week"}, parent_id="1")
        add("home", ["other"], {"priority": "low"}, parent_id="1")

        result = batch_actions("home", done=["1.1"])

        [change] = result.changes
        assert change.item_id == "1.1"
        assert change.notes == ("next due 2026-12-21 as #1.2",)
        [parent] = load_list(taskli_env, "home").items
        assert [(c.id, c.text) for c in parent.children] == [
            ("1.1", "rec"),
            ("1.2", "rec"),
            ("1.3", "other"),
        ]

    def test_failing_next_date_warns_and_keeps_rule(self, taskli_env, config):
        add("home", ["water"], {"recurrence": "week"})
        task_list = load_list(taskli_env, "home")
        task_list.items[0].edit({"recurrence": "fortnight"})
        save_list(taskli_env, task_list)

        result = batch_actions("home", done=["1"])

        assert result.exit_code == 0
        assert result.warnings == [
            "could not repeat #1 water: 'fortnight' is not a recurrence rule."
        ]
        assert [c.notes for c in result.changes] == [()]
        [item] = load_list(taskli_env, "home").items
        assert item.status is Status.DONE
        assert item.recurrence == "fortnight"

    def test_repeat_warning_cuts_long_title(self, taskli_env, config):
        add("home", ["a" * 46], {"recurrence": "week"})
        task_list = load_list(taskli_env, "home")
        task_list.items[0].edit({"recurrence": "fortnight"})
        save_list(taskli_env, task_list)

        result = batch_actions("home", done=["1"])

        [warning] = result.warnings
        assert warning.startswith(f"could not repeat #1 {'a' * 45}...: ")

    def test_plain_item_has_no_notes_and_no_resort(
        self, taskli_env, config, monkeypatch
    ):
        add("home", ["a", "b"], {})

        def fail(*args, **kwargs):
            raise AssertionError("not expected")

        monkeypatch.setattr(Workspace, "resort", fail)
        monkeypatch.setattr(Workspace, "new_ids", fail)

        result = batch_actions("home", done=["1"], in_progress=["2"])

        assert [c.notes for c in result.changes] == [(), ()]


class TestLookup:
    def test_named_list_limits_search(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        result = batch_actions("work", done=["2"])

        assert result.exit_code == 1
        assert result.warnings == ["no item with id 2 in list 'work'."]
        assert result.item_view.name == "work"
        [item] = load_list(taskli_env, "home").items
        assert item.status is Status.TODO

    def test_ambiguous_id_warns(self, taskli_env, config):
        add("work", ["a"], {})
        copy_file(taskli_env, "work", "home")
        add("other", ["b"], {})

        result = batch_actions(None, done=["1", "2"])

        assert result.exit_code == 1
        assert result.warnings == [
            "id 1 is in more than one list ('home', 'work'); "
            "give LIST to pick one."
        ]
        assert [(c.item_id, c.list_name) for c in result.changes] == [
            ("2", "other")
        ]

    def test_ambiguous_id_works_with_list(self, taskli_env, config):
        add("work", ["a"], {})
        copy_file(taskli_env, "work", "home")

        result = batch_actions("home", done=["1"])

        assert [c.summary for c in result.changes] == ["done #1 a (home)"]
        [work_item] = load_list(taskli_env, "work").items
        [home_item] = load_list(taskli_env, "home").items
        assert work_item.status is Status.TODO
        assert home_item.status is Status.DONE

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add(None, ["new"], {}, parent_id="99"),
            lambda config: edit(None, ["1", "99"], {"text": "new"}),
            lambda config: edit(None, ["1"], {}, parent_id="99"),
            lambda config: batch_actions(None, done=["99"], remove=["1"]),
            lambda config: move(None, "new", ["1", "99"]),
            lambda config: copy(None, "new", ["1", "99"]),
            lambda config: item_details(None, "99"),
        ],
        ids=[
            "add",
            "edit",
            "edit-parent",
            "batch-actions",
            "move",
            "copy",
            "item-details",
        ],
    )
    def test_outdated_list_changes_nothing(self, taskli_env, config, command):
        add("work", ["a"], {})
        (taskli_env / "old.json").write_text(resource_text("list_v1.json"))
        before = file_contents(taskli_env)

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            command(config)

        assert file_contents(taskli_env) == before

    @pytest.mark.parametrize(
        "contents",
        ["not json", resource_text("list_v1.json")],
        ids=["corrupted", "outdated"],
    )
    def test_unloadable_list_ignored_when_found(
        self, taskli_env, config, contents
    ):
        add("work", ["a"], {})
        (taskli_env / "broken.json").write_text(contents)

        result = batch_actions(None, done=["1"])

        assert result.exit_code == 0
        assert result.warnings == []

    def test_corrupted_list_warns_when_missing(self, taskli_env, config):
        add("work", ["a"], {})
        (taskli_env / "broken.json").write_text("not json")

        result = batch_actions(None, done=["1", "99"])

        assert result.exit_code == 1
        assert [c.summary for c in result.changes] == ["done #1 a (work)"]
        assert result.warnings == [
            "no item with id 99.",
            "list 'broken' could not be loaded, so it was not searched.",
        ]

    def test_corrupted_list_ignored_with_list(self, taskli_env, config):
        add("work", ["a"], {})
        (taskli_env / "broken.json").write_text("not json")

        result = batch_actions("work", done=["99"])

        assert result.warnings == ["no item with id 99 in list 'work'."]

    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add(None, ["new"], {}, parent_id="99"),
            lambda config: edit(None, ["99"], {"text": "new"}),
            lambda config: item_details(None, "99"),
        ],
        ids=["add", "edit", "item-details"],
    )
    def test_single_id_error_names_corrupted_list(
        self, taskli_env, config, command
    ):
        (taskli_env / "broken.json").write_text("not json")

        with pytest.raises(ItemNotFoundError, match="id 99.*'broken'"):
            command(config)

    def test_unreadable_list_warns_when_missing(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {})
        add("home", ["b"], {})
        block_reads(monkeypatch, "home.json")

        result = batch_actions(None, done=["1", "2"])

        assert [c.summary for c in result.changes] == ["done #1 a (work)"]
        assert result.warnings == [
            "no item with id 2.",
            "list 'home' could not be loaded, so it was not searched.",
        ]

    @pytest.mark.parametrize("list_name", ["work", None])
    def test_id_shared_in_one_list_warns(self, taskli_env, config, list_name):
        save_shared_id(taskli_env)

        result = batch_actions(list_name, done=["1", "2"])

        assert result.exit_code == 1
        assert result.warnings == [
            "id 1 is used more than once in list 'work'; "
            "give each item its own id in the list's file."
        ]
        assert [(c.item_id, c.text) for c in result.changes] == [("2", "c")]

    @pytest.mark.parametrize("list_name", ["work", None])
    @pytest.mark.parametrize(
        "command",
        [
            lambda name, config: add(name, ["x"], {}, parent_id="1"),
            lambda name, config: edit(name, ["1"], {"text": "x"}),
            lambda name, config: edit(name, ["2"], {}, "1"),
            lambda name, config: item_details(name, "1"),
        ],
        ids=["add", "edit", "edit-parent", "item-details"],
    )
    def test_single_id_shared_in_one_list_raises(
        self, taskli_env, config, list_name, command
    ):
        save_shared_id(taskli_env)
        before = file_contents(taskli_env)

        with pytest.raises(AmbiguousItemError, match="more than once"):
            command(list_name, config)

        assert file_contents(taskli_env) == before
