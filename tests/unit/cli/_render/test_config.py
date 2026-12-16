from rich.table import Table

from taskli.cli._render.config import build_config
from taskli.models.config import Config


class TestBuildConfig:
    def test_returns_table_and_prints_nothing(self, capsys):
        result = build_config(Config())

        assert isinstance(result, Table)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""
