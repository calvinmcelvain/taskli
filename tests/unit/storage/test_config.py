import json

import pytest

from taskli.exceptions import CorruptedConfigFileError, OutdatedConfigFileError
from taskli.migrations import CURRENT_CONFIG_VERSION
from taskli.models.config import Config
from taskli.storage.config import config_file_path, load_config, save_config
from taskli.storage.lists import list_all_lists
from utils import create_list, resource_text


class TestConfigLifecycle:
    def test_config_file_path_is_dotfile(self, tmp_path):
        assert config_file_path(tmp_path) == tmp_path / ".taskli.json"

    def test_config_file_excluded_from_list_all_lists(self, tmp_path):
        save_config(tmp_path, Config())
        create_list(tmp_path, "work")

        assert list_all_lists(tmp_path) == ["work"]

    def test_load_config_creates_defaults_when_missing(self, tmp_path):
        config = load_config(tmp_path)

        assert isinstance(config, Config)
        assert config_file_path(tmp_path).exists()

    def test_load_config_round_trips(self, tmp_path):
        config = load_config(tmp_path)
        config.set_value("auto_prune", "true")
        save_config(tmp_path, config)

        reloaded = load_config(tmp_path)

        assert reloaded.auto_prune is True

    def test_load_config_raises_for_corrupted_file(self, tmp_path):
        config_file_path(tmp_path).write_text("not valid json")

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_invalid_utf8(self, tmp_path):
        config_file_path(tmp_path).write_bytes(b"\xff")

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_non_dict_json(self, tmp_path):
        config_file_path(tmp_path).write_text("null")

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_bad_default_sort(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "default_sort": "bogus",
                }
            )
        )

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_caps_large_agenda_window(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "agenda_window": "9999999",
                }
            )
        )

        config = load_config(tmp_path)

        assert config.agenda_window == "36500"

    def test_load_config_raises_for_bad_agenda_window(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "agenda_window": "someday",
                }
            )
        )

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_load_config_raises_for_outdated_file(self, tmp_path):
        config_file_path(tmp_path).write_text(
            resource_text("config_v0_legacy.json")
        )

        with pytest.raises(OutdatedConfigFileError, match="tk --migrate"):
            load_config(tmp_path)

    def test_load_config_without_views_defaults_empty(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps({"version": CURRENT_CONFIG_VERSION})
        )

        assert load_config(tmp_path).views == {}

    def test_load_config_round_trips_views(self, tmp_path):
        config = load_config(tmp_path)
        config.save_view("focus", "-p high")
        save_config(tmp_path, config)

        assert load_config(tmp_path).views == {"focus": "-p high"}

    def test_load_config_raises_for_bad_view_name(self, tmp_path):
        config_file_path(tmp_path).write_text(
            json.dumps(
                {
                    "version": CURRENT_CONFIG_VERSION,
                    "views": {"bad name": "-p high"},
                }
            )
        )

        with pytest.raises(CorruptedConfigFileError):
            load_config(tmp_path)

    def test_save_config_stamps_current_version(self, tmp_path):
        save_config(tmp_path, Config())

        raw = json.loads(config_file_path(tmp_path).read_text())

        assert raw["version"] == CURRENT_CONFIG_VERSION
