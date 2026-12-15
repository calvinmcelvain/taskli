import pytest
from rich.console import Console

from taskli.cli._render import console as console_module


@pytest.fixture
def recording_console(monkeypatch):
    console = Console(record=True)
    monkeypatch.setattr(console_module, "_console", console)
    return console


@pytest.fixture
def recording_err_console(monkeypatch):
    console = Console(record=True)
    monkeypatch.setattr(console_module, "_err_console", console)
    return console
