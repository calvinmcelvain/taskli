from taskli.commands.config import set_config
from taskli.commands.session import (
    display_settings,
    last_view,
    record_view,
    storage_path,
    storage_signature,
)
from utils import save_items


class TestStorageSignature:
    def test_changes_when_a_list_is_saved(self, taskli_env):
        save_items(taskli_env, "work", "1")
        before = storage_signature()

        save_items(taskli_env, "work", "1", "2")

        assert storage_signature() != before

    def test_ignores_recording_a_view(self, taskli_env):
        before = storage_signature()

        record_view({"list": "work"})

        assert storage_signature() == before


class TestDisplaySettings:
    def test_reads_the_delimiter_default_list_and_sort(self, taskli_env):
        settings = display_settings()

        assert settings.delimiter == "."
        assert settings.default_list == "inbox"
        assert settings.default_sort == "created_at"
        assert settings.theme is None

    def test_reads_the_theme(self, taskli_env):
        set_config("tui_theme", "nord")

        settings = display_settings()

        assert settings.theme == "nord"


class TestStoragePath:
    def test_returns_env_dir(self, taskli_env):
        assert storage_path() == taskli_env


class TestLastView:
    def test_round_trips_recorded_view(self, taskli_env):
        record_view({"list": "work", "all": True, "tags": ["urgent"]})

        view = last_view()

        assert view == {"list": "work", "all": True, "tags": ["urgent"]}

    def test_none_when_nothing_recorded(self, taskli_env):
        assert last_view() is None
