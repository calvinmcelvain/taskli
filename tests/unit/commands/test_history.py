import json
import sys
from pathlib import Path

import pytest

from taskli.commands.add import NewItem, add
from taskli.commands.config import set_config
from taskli.commands.edit import edit
from taskli.commands.history import undo
from taskli.commands.lists import (
    delete_confirmed,
    list_entries,
    new_list,
    rename,
    set_list_color,
)
from taskli.commands.migrate import migrate
from taskli.commands.prune import prune
from taskli.commands.saved_views import drop_view, save_view
from taskli.commands.status import batch_actions
from taskli.commands.transfer import copy, move
from taskli.commands.trash import restore
from taskli.commands.views import list_view
from taskli.exceptions import (
    ItemNotFoundError,
    NothingToUndoError,
    UndoConflictError,
    UndoInterruptedError,
)
from taskli.models.query import Filter
from taskli.storage.config import load_config
from taskli.storage.lists import list_file_path, load_list
from utils import failing_writes, file_contents, resource_text, trashed_texts


class TestUndo:
    @pytest.mark.parametrize(
        "command",
        [
            lambda config: add("work", ["new"], {}),
            lambda config: add("home.garden", ["new"], {}),
            lambda config: add(
                None, [NewItem("a", {}, "1"), NewItem("b", {}, "5")], {}
            ),
            lambda config: set_list_color("work", "teal"),
            lambda config: edit("work", ["1"], {"text": "new"}),
            lambda config: batch_actions("work", undone=["2"], remove=["1"]),
            lambda config: batch_actions("work.meetings", done=["6"]),
            lambda config: restore(["1"]),
            lambda config: move("work", "home", ["1"]),
            lambda config: copy("work", "home", ["1"]),
            lambda config: prune("work", True, True),
            lambda config: new_list("home", None),
            lambda config: rename("work", "office"),
            lambda config: delete_confirmed("work"),
            lambda config: set_config("default_sort", "priority"),
            lambda config: save_view("new", "--agenda"),
            lambda config: drop_view("old"),
        ],
        ids=[
            "add",
            "add-new-sublist",
            "add-two-lists",
            "set-list-color",
            "edit",
            "batch-actions",
            "repeat",
            "restore",
            "move",
            "copy",
            "prune",
            "new-list",
            "rename",
            "delete-confirmed",
            "set-config",
            "save-view",
            "drop-view",
        ],
    )
    def test_restores_every_file(self, taskli_env, command):
        set_config("default_list", "work")
        save_view("old", "-p high")
        config = load_config(taskli_env)
        add("work", ["open", "done", "removed"], {})
        add("work", ["urgent"], {"priority": "high"})
        add("work.meetings", ["sync"], {})
        batch_actions("work", done=["2"])
        batch_actions("work.meetings", done=["5"])
        batch_actions("work", remove=["3"])
        add("work.meetings", ["standup"], {"recurrence": "week"})
        before = file_contents(taskli_env)
        command(config)
        assert file_contents(taskli_env) != before

        result = undo()

        assert result.exit_code == 0
        assert result.messages[0].startswith("undid: ")
        assert file_contents(taskli_env) == before

    def test_steps_back_through_commands(self, taskli_env, config):
        add("work", ["a", "b"], {})
        batch_actions("work", remove=["1"])

        assert undo().messages == ["undid: removed #1 a (work)"]
        assert undo().messages == [
            "undid: added #1 a (work)",
            "undid: added #2 b (work)",
        ]
        with pytest.raises(NothingToUndoError):
            undo()

        assert list(file_contents(taskli_env)) == [".taskli.json"]

    def test_steps_restore_id_counter(self, taskli_env, config):
        states = []
        for name in ("work", "home", "work"):
            states.append(file_contents(taskli_env))
            add(name, ["task"], {})

        for state in reversed(states):
            undo()
            assert file_contents(taskli_env) == state

        result = add("work", ["task"], {})

        assert [c.summary for c in result.changes] == ["added #1 task (work)"]

    def test_reverts_nest_across_lists(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})
        before = file_contents(taskli_env)
        edit(None, ["1"], {}, parent_id="2")

        undo()

        assert file_contents(taskli_env) == before

    def test_returns_changed_lists(self, taskli_env, config):
        add("home", ["a"], {})
        add("other", ["b"], {})
        add("work", ["c"], {})
        move("work", "home", ["3"])

        result = undo()

        assert [view.name for view in result.tree_view] == ["home", "work"]

    def test_no_view_when_list_is_gone(self, taskli_env, config):
        add("work", ["a"], {})

        result = undo()

        assert result.tree_view is None

    def test_depth_limits_steps(self, taskli_env, config):
        set_config("undo_depth", "2")
        for text in ("a", "b", "c"):
            add("work", [text], {})

        undo()
        undo()

        with pytest.raises(NothingToUndoError):
            undo()
        [item] = load_list(taskli_env, "work").items
        assert item.text == "a"

    def test_zero_depth_clears_history(self, taskli_env, config):
        add("work", ["a"], {})

        set_config("undo_depth", "0")

        with pytest.raises(NothingToUndoError):
            undo()

    def test_skips_command_without_changes(self, taskli_env, config):
        add("work", ["a"], {})
        batch_actions("work", remove=["9"])

        result = undo()

        assert result.messages == ["undid: added #1 a (work)"]

    def test_reverts_failed_command(self, taskli_env, config):
        before = file_contents(taskli_env)
        with pytest.raises(ItemNotFoundError):
            add("work", ["a"], {}, parent_id="9")
        assert file_contents(taskli_env) != before

        result = undo()

        assert result.messages == ["undid the last change."]
        assert file_contents(taskli_env) == before

    def test_refuses_to_overwrite_outside_edit(self, taskli_env, config):
        add("home", ["a"], {})
        add("work", ["b"], {})
        move("work", "home", ["2"])
        path = list_file_path(taskli_env, "work")
        path.write_text(path.read_text() + "\n")
        before = file_contents(taskli_env)

        with pytest.raises(UndoConflictError, match="'work.json'"):
            undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_can_run_again(
        self, taskli_env, config, monkeypatch
    ):
        add("home", ["a"], {})
        add("work", ["b"], {})
        before = file_contents(taskli_env)
        move("work", "home", ["2"])
        moved = file_contents(taskli_env)

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(
                UndoInterruptedError, match="disk full.*Run 'tk --undo' again"
            ):
                undo()
        assert file_contents(taskli_env) not in (before, moved)

        undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_keeps_item_moved_to_new_list(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {})
        before = file_contents(taskli_env)
        move("work", "inbox", ["1"])

        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(UndoInterruptedError):
                undo()

        [view], _ = list_view("inbox", Filter(), False)
        assert [item.text for item in view.items] == ["a"]

        undo()

        assert file_contents(taskli_env) == before

    def test_interrupted_undo_can_run_again_after_auto_prune(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        add("away", ["a", "b"], {})
        batch_actions("away", done=["1", "2"])
        add("home", ["c"], {})
        before = file_contents(taskli_env)
        move("away", "home", ["1"])

        with failing_writes(monkeypatch, "home.json"):
            with pytest.raises(UndoInterruptedError):
                undo()

        # the undo had restored both done items, so the view prunes more
        # than the move took out.
        [view], _ = list_view("away", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(taskli_env) == before

    def test_includes_auto_prune(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["a"], {})
        before = file_contents(taskli_env)
        batch_actions("work", done=["1"])
        [view], _ = list_view("work", Filter(), False)
        assert view.items == []

        result = undo()

        assert result.messages == ["undid: done #1 a (work)"]
        assert file_contents(taskli_env) == before

    def test_includes_auto_prune_to_trash(self, taskli_env, config):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        add("work", ["a"], {})
        before = file_contents(taskli_env)
        batch_actions("work", done=["1"])
        list_view("work", Filter(), False)
        assert trashed_texts() == ["a"]

        undo()

        assert file_contents(taskli_env) == before

    def test_includes_counter_advanced_by_auto_prune(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["open", "done"], {})
        batch_actions("work", done=["2"])
        before = file_contents(taskli_env)
        add("home", ["a"], {})

        # an id typed in by hand is above the counter until the next save.
        path = list_file_path(taskli_env, "work")
        raw = json.loads(path.read_text())
        raw["items"][0]["id"] = "9"
        path.write_text(json.dumps(raw))
        before["work.json"] = path.read_bytes()
        list_view("work", Filter(), False)
        assert (taskli_env / ".taskli.next-id").read_text() == "10"

        undo()

        assert file_contents(taskli_env) == before

    def test_restores_default_list_recreated_by_view(self, taskli_env, config):
        add("inbox", ["a"], {})
        before = file_contents(taskli_env)
        delete_confirmed("inbox")
        [view], _ = list_view("inbox", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(taskli_env) == before

    @pytest.mark.skipif(sys.platform == "win32", reason="needs POSIX modes")
    def test_restores_mode_of_recreated_list(self, taskli_env, config):
        add("inbox", ["a"], {})
        path = list_file_path(taskli_env, "inbox")
        path.chmod(0o600)
        delete_confirmed("inbox")
        list_view("inbox", Filter(), False)
        assert path.exists()

        undo()

        assert path.stat().st_mode & 0o777 == 0o600

    def test_refuses_to_overwrite_list_in_other_case(
        self, case_insensitive_env, config
    ):
        add("Work", ["a"], {})
        delete_confirmed("Work")
        (case_insensitive_env / "work.json").write_text(
            '{"items": [{"id": "1"}]}'
        )
        before = file_contents(case_insensitive_env)

        with pytest.raises(UndoConflictError, match="'Work.json'"):
            undo()

        assert file_contents(case_insensitive_env) == before

    def test_includes_auto_prune_viewed_in_other_case(
        self, case_insensitive_env, config
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {})
        before = file_contents(case_insensitive_env)
        batch_actions("work", done=["1"])
        [view], _ = list_view("WORK", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(case_insensitive_env) == before

    def test_includes_auto_prune_after_renaming_file(
        self, case_insensitive_env, config
    ):
        set_config("auto_prune", "true")
        add("work", ["a"], {})
        list_file_path(case_insensitive_env, "work").rename(
            list_file_path(case_insensitive_env, "notes")
        )
        before = file_contents(case_insensitive_env)
        batch_actions("Notes", done=["1"])
        [view], _ = list_view("notes", Filter(), False)
        assert view.items == []

        undo()

        assert file_contents(case_insensitive_env) == before

    def test_ignores_counter_moved_by_unrecorded_command(
        self, taskli_env, config, monkeypatch
    ):
        add("work", ["a"], {})
        with failing_writes(monkeypatch, "00000002.json"):
            unrecorded = add("home", ["b"], {})
        assert len(unrecorded.warnings) == 1

        result = undo()

        assert result.messages == ["undid: added #1 a (work)"]
        assert [name for name, _ in list_entries()] == ["home"]

        added = add("home", ["c"], {})

        assert [c.summary for c in added.changes] == ["added #3 c (home)"]

    def test_migrating_clears_history(self, taskli_env, config):
        add("work", ["a"], {})
        (taskli_env / "old.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        migrate()

        with pytest.raises(NothingToUndoError):
            undo()

    def test_migrating_nothing_keeps_history(self, taskli_env, config):
        add("work", ["a"], {})

        migrate()

        assert undo().messages == ["undid: added #1 a (work)"]

    def test_unsaved_history_only_warns(self, taskli_env, config):
        # a file in the way of the folder makes every entry fail to save.
        (taskli_env / ".undo").write_text("")

        result = add("work", ["a"], {})

        [warning] = result.warnings
        assert "undo history" in warning
        assert "'tk --undo'" in warning
        assert result.exit_code == 0
        assert len(load_list(taskli_env, "work").items) == 1

    def test_names_only_lists_pruned_of_items(self, taskli_env, config):
        add("home", ["a"], {})
        add("work", ["b"], {})
        batch_actions("work", done=["2"])
        prune("work", True, False)

        result = undo()

        assert result.messages == ["undid: pruned #2 b (work)"]

    def test_undoes_entry_saved_with_old_wording(self, taskli_env, config):
        add("work", ["a", "b"], {})
        batch_actions("work", remove=["1"])
        entry_path = max((taskli_env / ".undo").glob("*.json"))
        entry = json.loads(entry_path.read_text())
        entry["messages"] = ["removed #1 from 'work'."]
        entry_path.write_text(json.dumps(entry))

        result = undo()

        assert result.exit_code == 0
        assert result.messages == ["undid: removed #1 from 'work'."]
        assert [item.text for item in load_list(taskli_env, "work").items] == [
            "a",
            "b",
        ]

    def test_works_after_failed_auto_prune(
        self, taskli_env, config, monkeypatch
    ):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        add("work", ["open", "done"], {})
        batch_actions("work", done=["2"])
        before = file_contents(taskli_env)
        batch_actions("work", remove=["1"])
        with failing_writes(monkeypatch, "work.json"):
            with pytest.raises(OSError, match="disk full"):
                list_view("work", Filter(), False)
        assert trashed_texts() == ["done", "open"]

        undo()

        assert file_contents(taskli_env) == before

    def test_deleting_unreadable_list_warns(
        self, taskli_env, config, monkeypatch
    ):
        def fail_read(*args):
            raise PermissionError("read refused")

        add("work", ["a"], {})
        monkeypatch.setattr(Path, "read_bytes", fail_read)

        result = delete_confirmed("work")

        [warning] = result.warnings
        assert "undo history" in warning
        assert not list_file_path(taskli_env, "work").exists()
