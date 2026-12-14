import json
from datetime import datetime

import pytest

from taskli.exceptions import (
    CorruptedListFileError,
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
    OutdatedListFileError,
    TooManyAncestorListsError,
)
from taskli.migrations import CURRENT_LIST_VERSION
from taskli.models.attributes import Color, Priority
from taskli.models.config import Config
from taskli.models.tasks import TaskliList
from taskli.storage.config import load_config, save_config
from taskli.storage.lists import (
    create_list,
    delete_list,
    is_same_list,
    list_all_lists,
    list_exists,
    list_file_path,
    load_list,
    load_or_create_list,
    rename_list,
    resort_all_lists,
    save_list,
)
from utils import add_item, add_subtask, resource_text, save_items, sort


class TestListLifecycle:
    def test_create_list_persists_empty_list(self, tmp_path):
        task_list = create_list(tmp_path, "work")

        assert isinstance(task_list, TaskliList)
        assert list_exists(tmp_path, "work")

    def test_create_list_rejects_duplicate(self, tmp_path):
        create_list(tmp_path, "work")

        with pytest.raises(ListAlreadyExistsError):
            create_list(tmp_path, "work")

    def test_create_list_without_color_defaults_to_none(self, tmp_path):
        task_list = create_list(tmp_path, "work")

        assert task_list.color is None

    def test_create_list_with_color_persists_it(self, tmp_path):
        task_list = create_list(tmp_path, "work", color=Color.CORAL)

        assert task_list.color is Color.CORAL
        assert load_list(tmp_path, "work").color is Color.CORAL

    @pytest.mark.parametrize(
        "name",
        ["work.", ".meetings", "work..meetings"],
        ids=["trailing-dot", "leading-dot", "consecutive-dots"],
    )
    def test_list_file_path_rejects_malformed_name(self, tmp_path, name):
        with pytest.raises(InvalidListNameError):
            list_file_path(tmp_path, name)

    def test_list_file_path_allows_two_ancestor_levels(self, tmp_path):
        list_file_path(tmp_path, "work.meetings.boring")

    def test_list_file_path_rejects_excessive_depth(self, tmp_path):
        with pytest.raises(TooManyAncestorListsError):
            list_file_path(tmp_path, "work.meetings.boring.extra")

    def test_create_list_auto_creates_missing_parent(self, tmp_path):
        create_list(tmp_path, "work.meetings")

        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")
        assert load_list(tmp_path, "work").items == []

    def test_create_list_does_not_reset_existing_parent(self, tmp_path):
        parent = create_list(tmp_path, "work")
        add_item(parent, "existing task")
        save_list(tmp_path, parent)

        create_list(tmp_path, "work.meetings")

        assert load_list(tmp_path, "work").items[0].text == "existing task"

    def test_delete_list_removes_file(self, tmp_path):
        create_list(tmp_path, "work")

        delete_list(tmp_path, "work")

        assert not list_exists(tmp_path, "work")

    def test_delete_list_raises_for_missing(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            delete_list(tmp_path, "ghost")

    def test_delete_list_cascades_to_descendants(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "work.meetings.notes")

        deleted = delete_list(tmp_path, "work")

        assert deleted == ["work.meetings", "work.meetings.notes"]
        assert not list_exists(tmp_path, "work")
        assert not list_exists(tmp_path, "work.meetings")
        assert not list_exists(tmp_path, "work.meetings.notes")

    def test_delete_list_does_not_cascade_to_sibling(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "workshop")

        delete_list(tmp_path, "work")

        assert list_exists(tmp_path, "workshop")

    def test_rename_list_moves_file(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "existing task")
        save_list(tmp_path, task_list)

        rename_list(tmp_path, "work", "job")

        assert not list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "job")
        renamed = load_list(tmp_path, "job")
        assert renamed.name == "job"
        assert renamed.items[0].text == "existing task"

    def test_rename_list_returns_renamed_pairs(self, tmp_path):
        create_list(tmp_path, "work")

        renamed = rename_list(tmp_path, "work", "job")

        assert renamed == [("work", "job")]

    def test_rename_list_raises_for_missing_source(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            rename_list(tmp_path, "ghost", "job")

    def test_rename_list_raises_for_existing_target(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "job")

        with pytest.raises(ListAlreadyExistsError):
            rename_list(tmp_path, "work", "job")

    def test_rename_list_cascades_to_descendants(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "work.meetings.notes")

        renamed = rename_list(tmp_path, "work", "job")

        assert renamed == [
            ("work", "job"),
            ("work.meetings", "job.meetings"),
            ("work.meetings.notes", "job.meetings.notes"),
        ]
        assert not list_exists(tmp_path, "work")
        assert not list_exists(tmp_path, "work.meetings")
        assert not list_exists(tmp_path, "work.meetings.notes")
        assert list_exists(tmp_path, "job")
        assert list_exists(tmp_path, "job.meetings")
        assert list_exists(tmp_path, "job.meetings.notes")

    def test_rename_list_raises_for_colliding_descendant_target(
        self, tmp_path
    ):
        create_list(tmp_path, "work")
        create_list(tmp_path, "work.meetings")
        create_list(tmp_path, "job.meetings")

        with pytest.raises(ListAlreadyExistsError):
            rename_list(tmp_path, "work", "job")

        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")

    def test_rename_list_self_rename_is_noop(self, tmp_path):
        create_list(tmp_path, "work")

        renamed = rename_list(tmp_path, "work", "work")

        assert renamed == []
        assert list_exists(tmp_path, "work")

    def test_rename_list_does_not_affect_sibling(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "workshop")

        rename_list(tmp_path, "work", "job")

        assert list_exists(tmp_path, "workshop")

    def test_list_all_lists_sorted(self, tmp_path):
        create_list(tmp_path, "work")
        create_list(tmp_path, "abc")

        assert list_all_lists(tmp_path) == ["abc", "work"]

    def test_is_same_list_follows_symlink(self, tmp_path):
        create_list(tmp_path, "work")
        list_file_path(tmp_path, "home").symlink_to(
            list_file_path(tmp_path, "work")
        )

        assert is_same_list(tmp_path, "work", "home")

    def test_is_same_list_rejects_copied_file(self, tmp_path):
        create_list(tmp_path, "work")
        contents = list_file_path(tmp_path, "work").read_bytes()
        list_file_path(tmp_path, "home").write_bytes(contents)

        assert not is_same_list(tmp_path, "work", "home")

    def test_is_same_list_compares_names_of_missing_files(self, tmp_path):
        create_list(tmp_path, "work")

        assert is_same_list(tmp_path, "gone", "gone")
        assert not is_same_list(tmp_path, "work", "gone")


class TestSublistColorInheritance:
    def test_sublist_inherits_colored_parent(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(tmp_path, "work.meetings", config=Config())

        assert sublist.color is Color.CORAL
        assert load_list(tmp_path, "work.meetings").color is Color.CORAL

    def test_deep_auto_created_ancestor_inherits(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        create_list(tmp_path, "work.meetings.q3", config=Config())

        assert load_list(tmp_path, "work.meetings").color is Color.CORAL
        assert load_list(tmp_path, "work.meetings.q3").color is Color.CORAL

    def test_explicit_color_overrides_inheritance(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(
            tmp_path, "work.meetings", color=Color.TEAL, config=Config()
        )

        assert sublist.color is Color.TEAL

    def test_inheritance_disabled_falls_back_to_default_color(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)
        config = Config(inherit_sublist_color=False, default_color=Color.TEAL)

        sublist = create_list(tmp_path, "work.meetings", config=config)

        assert sublist.color is Color.TEAL

    def test_root_list_takes_default_color(self, tmp_path):
        config = Config(default_color=Color.TEAL)

        task_list = create_list(tmp_path, "work", config=config)

        assert task_list.color is Color.TEAL

    def test_no_config_leaves_color_unset(self, tmp_path):
        create_list(tmp_path, "work", color=Color.CORAL)

        sublist = create_list(tmp_path, "work.sub")

        assert sublist.color is None

    def test_corrupt_ancestor_falls_back_to_default_color(self, tmp_path):
        (tmp_path / "work.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config = Config(default_color=Color.TEAL)

        create_list(tmp_path, "work.meetings", config=config)

        assert load_list(tmp_path, "work.meetings").color is Color.TEAL

    def test_rename_into_nested_name_keeps_ancestor_white(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "existing task")
        save_list(tmp_path, task_list)

        rename_list(tmp_path, "work", "team.work")

        assert load_list(tmp_path, "team").color is Color.WHITE


class TestLoadList:
    def test_auto_creates_default_list(self, tmp_path):
        task_list = load_list(tmp_path, "inbox")

        assert task_list.name == "inbox"
        assert list_exists(tmp_path, "inbox")

    def test_raises_for_missing_non_default_list(self, tmp_path):
        with pytest.raises(ListNotFoundError):
            load_list(tmp_path, "work")

    def test_round_trips_saved_items(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        save_list(tmp_path, task_list)

        reloaded = load_list(tmp_path, "work")

        assert len(reloaded.items) == 1
        assert reloaded.items[0].text == "task"

    def test_copied_file_saves_to_itself(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")
        save_list(tmp_path, task_list)
        original = list_file_path(tmp_path, "work").read_bytes()
        list_file_path(tmp_path, "home").write_bytes(original)

        copied = load_list(tmp_path, "home")
        add_item(copied, "new")
        save_list(tmp_path, copied)

        assert copied.name == "home"
        assert list_file_path(tmp_path, "work").read_bytes() == original
        assert len(load_list(tmp_path, "home").items) == 2

    def test_symlinked_list_keeps_own_name(self, tmp_path):
        create_list(tmp_path, "work")
        list_file_path(tmp_path, "home").symlink_to(
            list_file_path(tmp_path, "work")
        )

        assert load_list(tmp_path, "home").name == "home"

    def test_symlink_sorted_after_target_keeps_own_name(self, tmp_path):
        create_list(tmp_path, "home")
        list_file_path(tmp_path, "work").symlink_to(
            list_file_path(tmp_path, "home")
        )

        assert load_list(tmp_path, "work").name == "work"

    def test_other_spelling_skips_dangling_symlink(self, case_insensitive_env):
        create_list(case_insensitive_env, "work")
        list_file_path(case_insensitive_env, "dangling").symlink_to(
            case_insensitive_env / "gone"
        )

        assert load_list(case_insensitive_env, "WORK").name == "work"

    def test_matching_name_needs_no_scan(self, tmp_path, monkeypatch):
        def fail_scan(*args):
            raise AssertionError("scanned the folder")

        create_list(tmp_path, "work")
        monkeypatch.setattr("taskli.storage.lists.scan_list_names", fail_scan)

        assert load_list(tmp_path, "work").name == "work"

    def test_invalid_utf8_raises(self, tmp_path):
        list_file_path(tmp_path, "work").write_bytes(b'{"name": "\xff"}')

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "work")

    def test_load_list_preserves_due_date_and_description(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v2.json"))

        items = {i.text: i for i in load_list(tmp_path, "inbox").items}

        assert items["renew the domain"].due_date == datetime(2020, 2, 1)
        assert items["write the changelog"].description == "some longer note"

    def test_raises_for_corrupted_file(self, tmp_path):
        (tmp_path / "broken.json").write_text("not valid json")

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "broken")

    def test_raises_for_non_dict_json(self, tmp_path):
        (tmp_path / "broken.json").write_text("[1, 2, 3]")

        with pytest.raises(CorruptedListFileError):
            load_list(tmp_path, "broken")

    def test_save_list_persists_subtasks_in_id_order(self, tmp_path):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        first = add_subtask(task_list, "1", "a")
        second = add_subtask(task_list, "1", "b")
        first.id, second.id = second.id, first.id

        save_list(tmp_path, task_list)
        reloaded = load_list(tmp_path, "work")

        children = reloaded.items[0].children
        assert [child.text for child in children] == ["b", "a"]

    def test_load_list_reindexes_subtasks_on_read(self, tmp_path):
        task_list = TaskliList(name="work")
        add_item(task_list, "parent")
        add_subtask(task_list, "1", "a").id = "1.5"
        add_subtask(task_list, "1", "b").id = "1.9"

        save_list(tmp_path, task_list)
        reloaded = load_list(tmp_path, "work")

        children = reloaded.items[0].children
        assert [child.id for child in children] == ["1.1", "1.2"]

    def test_keeps_root_ids_and_order(self, tmp_path):
        save_items(tmp_path, "work", "9", "5")

        reloaded = load_list(tmp_path, "work")

        assert [item.id for item in reloaded.items] == ["9", "5"]

    def test_save_list_stamps_current_version(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "task")

        save_list(tmp_path, task_list)

        raw = json.loads(list_file_path(tmp_path, "work").read_text())
        assert raw["version"] == CURRENT_LIST_VERSION

    def test_save_list_refuses_view_only_list(self, tmp_path):
        with pytest.raises(RuntimeError, match="view-only"):
            save_list(tmp_path, TaskliList(name="work", view_only=True))

    def test_raises_for_v1_file(self, tmp_path):
        (tmp_path / "inbox.json").write_text(resource_text("list_v1.json"))

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            load_list(tmp_path, "inbox")

    def test_raises_for_unversioned_legacy_file(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text(
            json.dumps(
                {
                    "name": "work",
                    "items": [
                        {
                            "id": 1,
                            "text": "task",
                            "created_at": "2020-01-01T00:00:00",
                        }
                    ],
                }
            )
        )

        with pytest.raises(OutdatedListFileError, match="tk --migrate"):
            load_list(tmp_path, "work")

    def test_raises_for_legacy_done_bool_not_silently_todo(self, tmp_path):
        path = tmp_path / "work.json"
        path.write_text(
            json.dumps(
                {
                    "name": "work",
                    "items": [
                        {
                            "id": 1,
                            "text": "task",
                            "done": True,
                            "created_at": "2020-01-01T00:00:00",
                        }
                    ],
                }
            )
        )

        with pytest.raises(OutdatedListFileError):
            load_list(tmp_path, "work")

    def test_auto_creates_configured_default_list(self, tmp_path):
        config = load_config(tmp_path)
        config.default_list = "work"
        save_config(tmp_path, config)

        task_list = load_list(tmp_path, "work")

        assert isinstance(task_list, TaskliList)
        assert task_list.name == "work"


class TestLoadOrCreateList:
    def test_creates_when_missing(self, tmp_path):
        task_list = load_or_create_list(tmp_path, "work")

        assert task_list.name == "work"
        assert list_exists(tmp_path, "work")

    def test_loads_existing(self, tmp_path):
        created = create_list(tmp_path, "work")
        add_item(created, "task")
        save_list(tmp_path, created)

        loaded = load_or_create_list(tmp_path, "work")

        assert len(loaded.items) == 1

    def test_creates_missing_parent_chain(self, tmp_path):
        task_list = load_or_create_list(tmp_path, "work.meetings")

        assert task_list.name == "work.meetings"
        assert list_exists(tmp_path, "work")
        assert list_exists(tmp_path, "work.meetings")


class TestResortAllLists:
    def test_resorts_and_reindexes_every_list(self, tmp_path):
        for name in ("work", "home"):
            task_list = create_list(tmp_path, name)
            add_item(task_list, "low", priority=Priority.LOW)
            add_item(task_list, "high", priority=Priority.HIGH)
            add_subtask(task_list, "2", "low", priority=Priority.LOW)
            add_subtask(task_list, "2", "high", priority=Priority.HIGH)
            save_list(tmp_path, task_list)

        resort_all_lists(tmp_path, sort("priority"))

        for name in ("work", "home"):
            reloaded = load_list(tmp_path, name)
            assert [item.text for item in reloaded.items] == [
                "high",
                "low",
            ]
            assert [item.id for item in reloaded.items] == ["2", "1"]
            children = reloaded.items[0].children
            assert [(child.id, child.text) for child in children] == [
                ("2.1", "high"),
                ("2.2", "low"),
            ]

    def test_skips_corrupted_list(self, tmp_path):
        task_list = create_list(tmp_path, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)
        save_list(tmp_path, task_list)
        (tmp_path / "broken.json").write_text("not valid json")

        resort_all_lists(tmp_path, sort("priority"))

        reloaded = load_list(tmp_path, "work")
        assert [item.text for item in reloaded.items] == ["high", "low"]
