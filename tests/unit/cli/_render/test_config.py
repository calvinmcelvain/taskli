from io import StringIO

from rich.console import Console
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


class TestNarrowConfigTable:
    def test_prints_full_keys_and_descriptions(self):
        buffer = StringIO()

        Console(width=80, file=buffer).print(build_config(Config()))

        rows = [
            cells[1:-1]
            for line in buffer.getvalue().splitlines()
            if len(cells := line.split("│")) == 5
        ]
        keys = [row[0].strip() for row in rows]
        described = " ".join(word for row in rows for word in row[2].split())
        for key, field in Config.model_fields.items():
            assert key in keys
            assert str(field.description) in described
