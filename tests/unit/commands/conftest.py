import pytest

from taskli.storage.config import load_config


@pytest.fixture
def config(taskli_env):
    return load_config(taskli_env)
