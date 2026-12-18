from rich.console import Group

from taskli.cli._render.lists import (
    build_list_names,
    build_list_tree,
    render_list_tree,
)
from taskli.models.lists import TaskliList


class TestBuildListTree:
    def test_returns_group_and_prints_nothing(self, capsys):
        lists = [TaskliList(name="work"), TaskliList(name="work.a")]

        result = build_list_tree(lists)

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestBuildListNames:
    def test_returns_group_and_prints_nothing(self, capsys):
        result = build_list_names([("alpha", None), ("beta", None)], "alpha")

        assert isinstance(result, Group)

        captured = capsys.readouterr()
        assert captured.out == ""
        assert captured.err == ""


class TestRenderListTree:
    def test_unrelated_lists_get_own_trees(self, capsys):
        lists = [TaskliList(name="work"), TaskliList(name="groceries")]

        render_list_tree(lists)

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        assert lines.index("work") < lines.index("groceries")

    def test_siblings_without_parent_get_own_trees(self, capsys):
        lists = [
            TaskliList(name="work.b"),
            TaskliList(name="home"),
            TaskliList(name="work.a"),
        ]

        render_list_tree(lists, delimiter="/")

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        assert lines.index("work/a") < lines.index("work/b")
        assert lines.index("work/b") < lines.index("home")

    def test_empty_prints_nothing(self, capsys):
        render_list_tree([])

        assert capsys.readouterr().out == ""
