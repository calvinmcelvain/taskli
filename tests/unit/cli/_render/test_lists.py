from rich.console import Group

from taskli.cli._render.lists import (
    build_list_names,
    build_list_tree,
    render_list_names,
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

    def test_subtree_nests_under_head(self, capsys):
        lists = [
            TaskliList(name="work"),
            TaskliList(name="work.a"),
            TaskliList(name="work.a.deep"),
            TaskliList(name="work.b"),
        ]

        render_list_tree(lists)

        lines = [line.rstrip() for line in capsys.readouterr().out.split("\n")]
        labels = ["work", "├── a", "│   └── deep", "└── b"]
        assert [line for line in lines if line in labels] == labels

    def test_empty_prints_nothing(self, capsys):
        render_list_tree([])

        assert capsys.readouterr().out == ""


class TestRenderListNames:
    def test_default_list_bold_siblings_plain(self, recording_console):
        render_list_names([("alpha", None), ("beta", None)], "alpha")

        lines = recording_console.export_text(styles=True).splitlines()
        assert "\x1b[1malpha\x1b[0m" in next(
            line for line in lines if "alpha" in line
        )
        assert "\x1b[1mbeta" not in next(
            line for line in lines if "beta" in line
        )
