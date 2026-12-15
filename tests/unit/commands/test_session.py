from taskli.commands.session import last_view, record_view, storage_path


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
