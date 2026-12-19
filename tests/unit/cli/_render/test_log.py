from datetime import date

from rich.console import Group

from taskli.cli._render.log import build_log, render_log
from taskli.models.lists import TaskliList
from utils import add_item, freeze_today


def done_item(monkeypatch, task_list, text, day):
    freeze_today(monkeypatch, day)
    item = add_item(task_list, text)
    item.mark_done()

    return item


class TestBuildLog:
    def test_returns_group_and_prints_nothing(self, monkeypatch, capsys):
        work = TaskliList(name="work")
        item = done_item(monkeypatch, work, "ship", date(2026, 3, 11))

        result = build_log([("work", item, False)])

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderLog:
    def test_empty_rows_prints_message(self, capsys):
        render_log([])

        out = capsys.readouterr().out
        assert "nothing completed in this window." in out

    def test_groups_rows_under_their_day(self, monkeypatch, capsys):
        work = TaskliList(name="work")
        older = done_item(monkeypatch, work, "draft", date(2026, 3, 9))
        newer = done_item(monkeypatch, work, "ship", date(2026, 3, 11))

        render_log([("work", newer, False), ("work", older, False)])

        out = capsys.readouterr().out
        positions = [
            out.index(text)
            for text in ("03-11-2026", "ship", "03-09-2026", "draft")
        ]
        assert positions == sorted(positions)
        assert "(trash)" not in out

    def test_marks_trashed_rows(self, monkeypatch, capsys):
        work = TaskliList(name="work.meetings")
        item = done_item(monkeypatch, work, "sync", date(2026, 3, 11))

        render_log([("work.meetings", item, True)], delimiter="/")

        out = capsys.readouterr().out
        assert "work/meetings" in out
        assert "(trash)" in out
