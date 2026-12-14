import pytest

from taskli.models.config import Config
from taskli.storage.config import save_config


@pytest.fixture
def taskli_env(tmp_path, monkeypatch):
    monkeypatch.setenv("TASKLI_PATH", str(tmp_path))

    return tmp_path


@pytest.fixture
def case_insensitive_env(taskli_env):
    probe = taskli_env / "probe.txt"
    probe.write_text("")
    if not (taskli_env / "PROBE.txt").exists():
        pytest.skip("needs a case-insensitive filesystem")
    probe.unlink()

    return taskli_env


@pytest.fixture
def after_change_list(taskli_env):
    save_config(taskli_env, Config(after_change="list"))

    return taskli_env
