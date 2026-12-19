import json

from taskli.commands.migrate import migrate
from taskli.env import NEXT_ID_FILE_NAME
from taskli.models.attributes import Priority, Status
from taskli.storage.config import config_file_path, load_config
from taskli.storage.daily_counts import daily_counts_file_path
from taskli.storage.ids import load_next_id
from taskli.storage.lists import load_list
from taskli.storage.saved_views import saved_views_file_path
from taskli.storage.trash import load_trash, trash_file_path
from utils import resource_text


class TestMigrate:
    def test_migrates_legacy_list_and_config(self, taskli_env):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'config'.", "migrated 'inbox'."]
        assert result.warnings == []
        assert result.exit_code == 0

        task_list = load_list(taskli_env, "inbox")
        config = load_config(taskli_env)
        assert task_list.items[0].status == Status.DONE
        assert task_list.items[0].modified_at == task_list.items[0].created_at
        assert task_list.items[2].priority == Priority.HIGH
        assert config.default_priority == Priority.HIGH

    def test_migrates_config_with_large_agenda_window(self, taskli_env):
        config_file_path(taskli_env).write_text(
            json.dumps({"agenda_window": "9999999"})
        )

        result = migrate()

        assert result.messages == ["migrated 'config'."]
        assert result.warnings == []
        assert result.exit_code == 0
        assert load_config(taskli_env).agenda_window == "36500"

    def test_all_current_reports_no_change(self, taskli_env, config):
        result = migrate()

        assert result.exit_code == 0
        assert result.messages == ["'config' already current."]

    def test_reports_saved_views_file(self, taskli_env, config):
        saved_views_file_path(taskli_env).write_text(
            json.dumps({"version": 1, "views": {"focus": "-p high"}})
        )

        result = migrate()

        assert result.messages == [
            "'config' already current.",
            "'saved views' already current.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0

    def test_reports_unreadable_for_corrupt_saved_views(self, taskli_env):
        saved_views_file_path(taskli_env).write_text("not valid json")

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'saved views'; skipped."]
        assert result.exit_code == 1
        assert saved_views_file_path(taskli_env).read_text() == (
            "not valid json"
        )

    def test_reports_daily_counts_file(self, taskli_env):
        daily_counts_file_path(taskli_env).write_text(
            json.dumps({"version": 1, "days": {}})
        )

        result = migrate()

        assert result.messages == ["'daily counts' already current."]
        assert result.warnings == []
        assert result.exit_code == 0

    def test_current_file_leaves_counter_alone(self, taskli_env):
        (taskli_env / "inbox.json").write_text(resource_text("list_v2.json"))

        result = migrate()

        assert result.messages == ["'inbox' already current."]
        assert result.warnings == []
        assert result.exit_code == 0
        assert not (taskli_env / NEXT_ID_FILE_NAME).exists()

    def test_numbers_lists_then_trash_without_collisions(self, taskli_env):
        (taskli_env / "home.json").write_text(resource_text("list_v1.json"))
        (taskli_env / "work.json").write_text(resource_text("list_v1.json"))
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))

        result = migrate()

        assert result.messages == [
            "migrated 'home'.",
            "migrated 'work'.",
            "migrated 'trash'.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0

        home_ids = [item.id for item in load_list(taskli_env, "home").items]
        work_ids = [item.id for item in load_list(taskli_env, "work").items]
        entries = load_trash(taskli_env).entries
        assert home_ids == ["1", "2", "3"]
        assert work_ids == ["4", "5", "6"]
        assert [entry.item.id for entry in entries] == ["7", "8"]
        assert (taskli_env / NEXT_ID_FILE_NAME).read_text() == "9"

    def test_resumes_after_interrupted_run(self, taskli_env):
        home_path = taskli_env / "home.json"
        home_path.write_text(resource_text("list_v2.json"))
        (taskli_env / "work.json").write_text(resource_text("list_v1.json"))

        result = migrate()

        assert result.messages == [
            "'home' already current.",
            "migrated 'work'.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0
        assert home_path.read_text() == resource_text("list_v2.json")

        work_ids = [item.id for item in load_list(taskli_env, "work").items]
        assert work_ids == ["4", "5", "6"]
        assert load_next_id(taskli_env) == 7

    def test_reports_unreadable_for_corrupt_trash(self, taskli_env):
        trash_file_path(taskli_env).write_text("not valid json")

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'trash'; skipped."]
        assert result.exit_code == 1
        assert trash_file_path(taskli_env).read_text() == "not valid json"

    def test_reports_unreadable_for_corrupt_json(self, taskli_env):
        (taskli_env / "inbox.json").write_text("not valid json")

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'inbox'; skipped."]
        assert result.exit_code == 1

    def test_non_dict_json_reported_without_aborting_walk(self, taskli_env):
        (taskli_env / "aaa.json").write_text("null")
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'aaa'; skipped."]
        assert result.exit_code == 1

    def test_reports_unreadable_when_migrated_form_fails_validation(
        self, taskli_env
    ):
        broken = {"name": "inbox", "items": [{"id": 1, "done": True}]}
        path = taskli_env / "inbox.json"
        path.write_text(json.dumps(broken))

        result = migrate()

        assert result.messages == []
        assert result.warnings == ["could not read 'inbox'; skipped."]
        assert result.exit_code == 1
        assert json.loads(path.read_text()) == broken

    def test_malformed_item_structure_does_not_crash_walk(self, taskli_env):
        (taskli_env / "aaa.json").write_text(
            '{"name": "aaa", "items": [null]}'
        )
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'aaa'; skipped."]
        assert result.exit_code == 1

    def test_unresolvable_list_name_does_not_crash_walk(self, taskli_env):
        (taskli_env / "a.b.c.d.json").write_text('{"name": "a.b.c.d"}')
        (taskli_env / "zzz.json").write_text(
            resource_text("list_v0_legacy.json")
        )

        result = migrate()

        assert result.messages == ["migrated 'zzz'."]
        assert result.warnings == ["could not read 'a.b.c.d'; skipped."]
        assert result.exit_code == 1

    def test_second_run_is_noop(self, taskli_env):
        (taskli_env / "inbox.json").write_text(
            resource_text("list_v0_legacy.json")
        )
        config_file_path(taskli_env).write_text(
            resource_text("config_v0_legacy.json")
        )
        trash_file_path(taskli_env).write_text(resource_text("trash_v1.json"))
        migrate()
        before = {p.name: p.read_bytes() for p in taskli_env.iterdir()}

        result = migrate()

        assert result.messages == [
            "'config' already current.",
            "'inbox' already current.",
            "'trash' already current.",
        ]
        assert result.warnings == []
        assert result.exit_code == 0

        after = {p.name: p.read_bytes() for p in taskli_env.iterdir()}
        assert after == before
