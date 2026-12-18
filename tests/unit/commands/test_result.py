import pytest

from taskli.cli._render.messages import render_change
from taskli.commands.result import Change


class TestChange:
    def test_summary_joins_fields(self):
        change = Change("removed", "6", "Write report", "work")

        assert change.summary == "removed #6 Write report (work)"

    def test_summary_leaves_notes_out(self):
        change = Change("done", "6", "Water", "home", ("next due 2026-12-21",))

        assert change.summary == "done #6 Water (home)"

    def test_summary_cuts_long_title(self):
        change = Change("done", "16", "a" * 46, "work")

        assert change.summary == f"done #16 {'a' * 45}... (work)"
        assert change.text == "a" * 46

    @pytest.mark.parametrize(
        "change",
        [
            Change("added", "1", "a", "work"),
            Change("in progress", "1.2", "child", "work/sub"),
            Change("moved", "42", "Ship v2", "home"),
        ],
        ids=["added", "nested", "moved"],
    )
    def test_summary_matches_rendered_line(self, change, capsys):
        render_change(
            action=change.action,
            item_id=change.item_id,
            text=change.text,
            list_name=change.list_name,
        )

        captured = capsys.readouterr()
        assert captured.out.strip() == f"✓ {change.summary}"
