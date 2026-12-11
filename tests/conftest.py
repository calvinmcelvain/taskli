import pytest

from taskli.models.config import Config
from taskli.storage import save_config


@pytest.fixture
def taskli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKLI_PATH", str(tmp_path))

    return tmp_path


@pytest.fixture
def after_change_list(taskli_env):
    save_config(taskli_env, Config(after_change="list"))

    return taskli_env
