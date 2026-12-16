import pytest

from taskli.storage.config import load_config, save_config


@pytest.fixture
def config(taskli_env):
    return load_config(taskli_env)


@pytest.fixture
def manual(taskli_env, config):
    config.default_sort = "manual"
    save_config(taskli_env, config)
