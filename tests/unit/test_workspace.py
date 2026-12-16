import inspect

import pytest

from taskli.exceptions import (
    InvalidListNameError,
    ListAlreadyExistsError,
    ListNotFoundError,
)
from taskli.models.attributes import Color, Priority
from taskli.models.lists import TaskliList
from taskli.storage.config import load_config
from taskli.storage.lists import (
    list_all_lists,
    list_exists,
    list_file_path,
    load_list,
    save_list,
)
from taskli.storage.saved_views import saved_views_file_path
from taskli.workspace import Workspace
from utils import add_item, add_subtask, create_list, resource_text


@pytest.fixture
def ws(taskli_env):
    return Workspace(taskli_env, load_config(taskli_env))


@pytest.fixture
def real_file_key(monkeypatch):
    # stands in for a reused inode: the key outlives the file it names.
    def key(storage_dir, name):
        return str(list_file_path(storage_dir, name).resolve())

    monkeypatch.setattr("taskli.workspace.list_identity", key)


class TestDefaultList:
    def test_reads_delimiter_as_dot(self, ws):
        ws.config.sublist_delimiter = "/"
        ws.config.default_list = "work/inbox"

        assert ws.default_list == "work.inbox"


class TestCheckListName:
    def test_is_a_public_instance_method(self):
        assert callable(Workspace.check_list_name)
        assert not isinstance(
            inspect.getattr_static(Workspace, "check_list_name"),
            staticmethod,
        )

    def test_accepts_a_normal_name(self, ws):
        assert ws.check_list_name("work.meetings") is None

    def test_rejects_a_prefixed_name(self, ws):
        with pytest.raises(
            InvalidListNameError,
            match="'@x' is not a valid list name: names can't start with '@'",
        ):
            ws.check_list_name("@x")

    @pytest.mark.parametrize("name", ["con", "CON", "Nul", "aux", "prn", ".."])
    def test_rejects_a_reserved_name(self, ws, name):
        with pytest.raises(
            InvalidListNameError, match=f"'{name}' is not a valid list name."
        ):
            ws.create(name)

    def test_create_rejects_at_name(self, ws, taskli_env):
        with pytest.raises(InvalidListNameError, match="can't start with"):
            ws.create("@x")

        assert not list_exists(taskli_env, "@x")

    def test_load_or_create_rejects_at_name(self, ws, taskli_env):
        with pytest.raises(InvalidListNameError, match="can't start with"):
            ws.load_or_create("@x")

        assert not list_exists(taskli_env, "@x")

    def test_rename_rejects_at_name(self, ws, taskli_env):
        create_list(taskli_env, "work")

        with pytest.raises(InvalidListNameError, match="can't start with"):
            ws.rename("work", "@x")

        assert list_exists(taskli_env, "work")

    def test_missing_default_list_rejects_at_name(self, ws, taskli_env):
        ws.config.default_list = "@x"

        with pytest.raises(InvalidListNameError, match="can't start with"):
            ws.list("@x")

        assert not list_exists(taskli_env, "@x")

    def test_existing_at_list_still_loads(self, ws, taskli_env):
        create_list(taskli_env, "@x")

        assert ws.list("@x").name == "@x"


class TestViews:
    def test_missing_file_gives_empty_views_and_writes_nothing(
        self, ws, taskli_env
    ):
        assert ws.views.views == {}
        assert not saved_views_file_path(taskli_env).exists()

    def test_save_views_round_trips(self, ws, taskli_env):
        ws.views.save("focus", "-p high")
        ws.save_views()

        reloaded = Workspace(taskli_env, load_config(taskli_env))
        assert reloaded.views.flags("focus") == "-p high"

    def test_read_only_refuses_save_views(self, taskli_env):
        ws = Workspace.for_reading(taskli_env)

        with pytest.raises(RuntimeError, match="read-only"):
            ws.save_views()


class TestList:
    def test_creates_default_list(self, ws, taskli_env):
        task_list = ws.list("inbox")

        assert task_list.name == "inbox"
        assert list_exists(taskli_env, "inbox")

    def test_creates_configured_default_list(self, ws, taskli_env):
        ws.config.default_list = "work"

        task_list = ws.list("work")

        assert isinstance(task_list, TaskliList)
        assert task_list.name == "work"
        assert list_exists(taskli_env, "work")

    def test_raises_for_missing_non_default_list(self, ws, taskli_env):
        with pytest.raises(ListNotFoundError, match="tk --lists"):
            ws.list("work")

        assert not list_exists(taskli_env, "work")

    def test_loads_existing_list(self, ws, taskli_env):
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "task")
        save_list(taskli_env, task_list)

        loaded = ws.list("work")

        assert [item.text for item in loaded.items] == ["task"]

    def test_one_object_per_name(self, ws, taskli_env):
        create_list(taskli_env, "work")

        assert ws.list("work") is ws.list("work")

    def test_one_object_for_created_list(self, ws):
        created = ws.create("work")

        assert ws.list("work") is created

    def test_one_object_for_symlink(self, ws, taskli_env):
        create_list(taskli_env, "work")
        list_file_path(taskli_env, "home").symlink_to(
            list_file_path(taskli_env, "work")
        )

        assert ws.list("home") is ws.list("work")

    def test_one_object_for_other_case(self, ws, case_insensitive_env):
        create_list(case_insensitive_env, "work")

        assert ws.list("WORK") is ws.list("work")

    def test_one_object_after_save(self, ws, taskli_env):
        create_list(taskli_env, "work")
        loaded = ws.list("work")
        add_item(loaded, "task")

        ws.save(loaded)

        assert ws.list("work") is loaded

    def test_all_lists_does_not_compare_files(
        self, ws, taskli_env, monkeypatch
    ):
        for name in ("work", "home", "play"):
            create_list(taskli_env, name)

        def boom(*args):
            raise AssertionError("compared files")

        monkeypatch.setattr("taskli.storage.lists.os.path.samefile", boom)

        lists, load_errors = ws.all_lists()

        assert [task_list.name for task_list in lists] == [
            "home",
            "play",
            "work",
        ]
        assert load_errors == []


class TestCreate:
    def test_persists_empty_list(self, ws, taskli_env):
        task_list = ws.create("work")

        assert isinstance(task_list, TaskliList)
        assert list_exists(taskli_env, "work")

    def test_rejects_duplicate(self, ws):
        ws.create("work")

        with pytest.raises(ListAlreadyExistsError):
            ws.create("work")

    def test_without_default_color_leaves_color_unset(self, ws):
        ws.config.default_color = None

        task_list = ws.create("work")

        assert task_list.color is None

    def test_with_color_persists_it(self, ws, taskli_env):
        task_list = ws.create("work", Color.CORAL)

        assert task_list.color is Color.CORAL
        assert load_list(taskli_env, "work").color is Color.CORAL

    def test_auto_creates_missing_parent(self, ws, taskli_env):
        ws.create("work.meetings")

        assert list_exists(taskli_env, "work")
        assert list_exists(taskli_env, "work.meetings")
        assert load_list(taskli_env, "work").items == []

    def test_does_not_reset_existing_parent(self, ws, taskli_env):
        parent = create_list(taskli_env, "work")
        add_item(parent, "existing task")
        save_list(taskli_env, parent)

        ws.create("work.meetings")

        assert load_list(taskli_env, "work").items[0].text == "existing task"


class TestEnsureAncestors:
    def test_creates_every_missing_ancestor(self, ws, taskli_env):
        ws.ensure_ancestors("work.meetings.q3")

        assert list_all_lists(taskli_env) == ["work", "work.meetings"]

    def test_leaves_the_list_itself(self, ws, taskli_env):
        ws.ensure_ancestors("work.meetings")

        assert not list_exists(taskli_env, "work.meetings")

    def test_keeps_existing_ancestor(self, ws, taskli_env):
        parent = create_list(taskli_env, "work")
        add_item(parent, "existing task")
        save_list(taskli_env, parent)

        ws.ensure_ancestors("work.meetings")

        assert load_list(taskli_env, "work").items[0].text == "existing task"


class TestColorInheritance:
    def test_sublist_inherits_colored_parent(self, ws, taskli_env):
        create_list(taskli_env, "work", Color.CORAL)

        sublist = ws.create("work.meetings")

        assert sublist.color is Color.CORAL
        assert load_list(taskli_env, "work.meetings").color is Color.CORAL

    def test_deep_auto_created_ancestor_inherits(self, ws, taskli_env):
        create_list(taskli_env, "work", Color.CORAL)

        ws.create("work.meetings.q3")

        assert load_list(taskli_env, "work.meetings").color is Color.CORAL
        assert load_list(taskli_env, "work.meetings.q3").color is Color.CORAL

    def test_explicit_color_overrides_inheritance(self, ws, taskli_env):
        create_list(taskli_env, "work", Color.CORAL)

        sublist = ws.create("work.meetings", Color.TEAL)

        assert sublist.color is Color.TEAL

    def test_inheritance_disabled_falls_back_to_default_color(
        self, ws, taskli_env
    ):
        create_list(taskli_env, "work", Color.CORAL)
        ws.config.inherit_sublist_color = False
        ws.config.default_color = Color.TEAL

        sublist = ws.create("work.meetings")

        assert sublist.color is Color.TEAL

    def test_root_list_takes_default_color(self, ws):
        ws.config.default_color = Color.TEAL

        task_list = ws.create("work")

        assert task_list.color is Color.TEAL

    def test_corrupt_ancestor_falls_back_to_default_color(
        self, ws, taskli_env
    ):
        (taskli_env / "work.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        ws.config.default_color = Color.TEAL

        ws.create("work.meetings")

        assert load_list(taskli_env, "work.meetings").color is Color.TEAL


class TestLoadOrCreate:
    def test_creates_when_missing(self, ws, taskli_env):
        task_list = ws.load_or_create("work")

        assert task_list.name == "work"
        assert list_exists(taskli_env, "work")

    def test_loads_existing(self, ws, taskli_env):
        created = create_list(taskli_env, "work")
        add_item(created, "task")
        save_list(taskli_env, created)

        loaded = ws.load_or_create("work")

        assert len(loaded.items) == 1

    def test_creates_missing_parent_chain(self, ws, taskli_env):
        task_list = ws.load_or_create("work.meetings")

        assert task_list.name == "work.meetings"
        assert list_exists(taskli_env, "work")
        assert list_exists(taskli_env, "work.meetings")

    def test_one_object_with_list(self, ws):
        created = ws.load_or_create("work")

        assert ws.list("work") is created

    def test_new_list_inherits_color(self, ws, taskli_env):
        create_list(taskli_env, "work", Color.CORAL)

        task_list = ws.load_or_create("work.meetings")

        assert task_list.color is Color.CORAL


class TestResortAll:
    def test_resorts_and_reindexes_every_list(self, ws, taskli_env):
        ws.config.default_sort = "priority"
        for name in ("work", "home"):
            task_list = create_list(taskli_env, name)
            add_item(task_list, "low", priority=Priority.LOW)
            add_item(task_list, "high", priority=Priority.HIGH)
            add_subtask(task_list, "2", "low", priority=Priority.LOW)
            add_subtask(task_list, "2", "high", priority=Priority.HIGH)
            save_list(taskli_env, task_list)

        ws.resort_all()

        for name in ("work", "home"):
            reloaded = load_list(taskli_env, name)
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

    def test_skips_corrupted_list(self, ws, taskli_env):
        ws.config.default_sort = "priority"
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)
        save_list(taskli_env, task_list)
        (taskli_env / "broken.json").write_text("not valid json")

        ws.resort_all()

        reloaded = load_list(taskli_env, "work")
        assert [item.text for item in reloaded.items] == ["high", "low"]


class TestManualSort:
    def test_resort_all_keeps_order(self, ws, taskli_env):
        ws.config.default_sort = "manual"
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)
        save_list(taskli_env, task_list)

        ws.resort_all()

        reloaded = load_list(taskli_env, "work")
        assert [item.text for item in reloaded.items] == ["low", "high"]

    def test_resort_keeps_order(self, ws, taskli_env):
        ws.config.default_sort = "manual"
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)

        ws.resort(task_list)

        assert [item.text for item in task_list.items] == ["low", "high"]

    def test_switching_back_keeps_stored_order(self, ws, taskli_env):
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "low", priority=Priority.LOW)
        add_item(task_list, "high", priority=Priority.HIGH)
        save_list(taskli_env, task_list)
        ws.config.default_sort = "priority"
        ws.resort_all()

        ws.config.default_sort = "manual"
        ws.resort_all()

        reloaded = load_list(taskli_env, "work")
        assert [item.text for item in reloaded.items] == ["high", "low"]


class TestRename:
    def test_moves_list_and_returns_pairs(self, ws, taskli_env):
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "existing task")
        save_list(taskli_env, task_list)

        renamed = ws.rename("work", "job")

        assert renamed == [("work", "job")]
        assert not list_exists(taskli_env, "work")
        assert load_list(taskli_env, "job").items[0].text == "existing task"

    def test_self_rename_is_noop(self, ws, taskli_env):
        create_list(taskli_env, "work")

        renamed = ws.rename("work", "work")

        assert renamed == []
        assert list_all_lists(taskli_env) == ["work"]

    def test_into_nested_name_creates_parent_with_default_color(
        self, ws, taskli_env
    ):
        task_list = create_list(taskli_env, "work")
        add_item(task_list, "existing task")
        save_list(taskli_env, task_list)

        ws.rename("work", "team.work")

        assert load_list(taskli_env, "team").color is Color.WHITE

    def test_into_nested_name_creates_parent_with_config_color(
        self, ws, taskli_env
    ):
        create_list(taskli_env, "work")
        ws.config.default_color = Color.TEAL

        ws.rename("work", "team.work")

        assert load_list(taskli_env, "team").color is Color.TEAL

    def test_missing_source_creates_no_parent(self, ws, taskli_env):
        with pytest.raises(ListNotFoundError):
            ws.rename("ghost", "team.job")

        assert not list_exists(taskli_env, "team")

    def test_colliding_target_creates_no_parent(self, ws, taskli_env):
        create_list(taskli_env, "work")
        save_list(taskli_env, TaskliList(name="team.work"))

        with pytest.raises(ListAlreadyExistsError):
            ws.rename("work", "team.work")

        assert not list_exists(taskli_env, "team")
        assert list_exists(taskli_env, "work")

    def test_forgets_old_name(self, ws, taskli_env):
        create_list(taskli_env, "old")
        before = ws.list("old")

        ws.rename("old", "new")

        with pytest.raises(ListNotFoundError):
            ws.list("old")
        assert ws.list("new") is not before
        assert ws.list("new").name == "new"

    def test_forgets_list_loaded_through_alias(
        self, ws, taskli_env, real_file_key
    ):
        create_list(taskli_env, "old")
        list_file_path(taskli_env, "home").symlink_to(
            list_file_path(taskli_env, "old")
        )
        before = ws.list("home")

        ws.rename("old", "new")
        create_list(taskli_env, "old")

        assert ws.list("old") is not before


class TestDelete:
    def test_forgets_list_loaded_through_alias(
        self, ws, taskli_env, real_file_key
    ):
        create_list(taskli_env, "work")
        list_file_path(taskli_env, "home").symlink_to(
            list_file_path(taskli_env, "work")
        )
        before = ws.list("home")

        ws.delete("work")
        create_list(taskli_env, "work")

        assert ws.list("work") is not before

    def test_returns_descendants(self, ws, taskli_env):
        create_list(taskli_env, "work")
        create_list(taskli_env, "work.meetings")

        deleted = ws.delete("work")

        assert deleted == ["work.meetings"]
        assert list_all_lists(taskli_env) == []

    def test_forgets_list_and_descendants(self, ws, taskli_env):
        create_list(taskli_env, "work")
        create_list(taskli_env, "work.meetings")
        ws.list("work")
        ws.list("work.meetings")

        ws.delete("work")

        with pytest.raises(ListNotFoundError):
            ws.list("work")
        with pytest.raises(ListNotFoundError):
            ws.list("work.meetings")

    def test_keeps_other_lists(self, ws, taskli_env):
        create_list(taskli_env, "work")
        create_list(taskli_env, "home")
        kept = ws.list("home")

        ws.delete("work")

        assert ws.list("home") is kept


class TestReadOnly:
    @pytest.mark.parametrize(
        "write",
        [
            lambda workspace: workspace.create("work"),
            lambda workspace: workspace.load_or_create("work"),
            lambda workspace: workspace.ensure_ancestors("work.meetings"),
            lambda workspace: workspace.rename("work", "job"),
            lambda workspace: workspace.delete("work"),
            lambda workspace: workspace.resort_all(),
            lambda workspace: workspace.save(TaskliList(name="work")),
        ],
        ids=[
            "create",
            "load-or-create",
            "ensure-ancestors",
            "rename",
            "delete",
            "resort-all",
            "save",
        ],
    )
    def test_write_raises(self, taskli_env, write):
        reading = Workspace.for_reading(taskli_env)

        with pytest.raises(RuntimeError, match="read-only"):
            write(reading)

        assert list_all_lists(taskli_env) == []

    def test_list_creates_missing_default_list(self, taskli_env):
        reading = Workspace.for_reading(taskli_env)

        task_list = reading.list("inbox")

        assert task_list.name == "inbox"
        assert list_exists(taskli_env, "inbox")

    def test_list_raises_for_missing_non_default_list(self, taskli_env):
        reading = Workspace.for_reading(taskli_env)

        with pytest.raises(ListNotFoundError):
            reading.list("work")
