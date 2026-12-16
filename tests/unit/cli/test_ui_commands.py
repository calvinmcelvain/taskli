import builtins
import sys
from types import ModuleType

import pytest

from taskli.cli import main
from taskli.cli.parser import build_parser, saved_view_spec
from taskli.exceptions import UnsupportedViewError
from taskli.models.config import Config
from taskli.models.saved_views import SavedViews
from taskli.storage.saved_views import save_saved_views
from taskli.tui.state import ViewSpec


def store_views(taskli_env, views):
    save_saved_views(taskli_env, SavedViews(views=views))


def block_tui_import(monkeypatch, name):
    real_import = builtins.__import__

    def fake_import(module, *args, **kwargs):
        if module == "tui.app":
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)

        return real_import(module, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)


class TestUiFlag:
    @pytest.fixture
    def calls(self, monkeypatch):
        calls = []
        stub = ModuleType("taskli.tui.app")

        def run(initial_list, resolve_view):
            calls.append((initial_list, resolve_view))

            return 3

        stub.run = run
        monkeypatch.setitem(sys.modules, "taskli.tui.app", stub)

        return calls

    def test_passes_no_list_and_returns_the_exit_code(self, taskli_env, calls):
        exit_code = main(["--ui"])

        assert exit_code == 3
        assert calls[0][0] is None

    def test_passes_the_list(self, taskli_env, calls):
        main(["work", "--ui"])

        assert calls[0][0] == "work"

    def test_passes_a_resolver_for_saved_views(self, taskli_env, calls):
        store_views(taskli_env, {"urgent": "--agenda week"})

        main(["--ui"])

        assert calls[0][1]("urgent") == ViewSpec("agenda", window="week")

    def test_binds_the_loaded_config_into_the_resolver(
        self, taskli_env, calls
    ):
        store_views(taskli_env, {"v": "--priority high"})

        main(["--ui"])

        assert calls[0][1]("v").list_name == "inbox"

    def test_rejects_a_modifier(self, taskli_env, calls, capsys):
        exit_code = main(["--ui", "--priority", "high"])

        assert exit_code == 2
        assert not calls
        assert "is not valid with --ui" in capsys.readouterr().err


class TestMissingExtra:
    def test_hints_at_the_extra(self, taskli_env, monkeypatch, capsys):
        block_tui_import(monkeypatch, "textual")

        exit_code = main(["--ui"])

        assert exit_code == 1
        assert "taskli-cli[tui]" in capsys.readouterr().err

    def test_hints_for_a_textual_submodule(
        self, taskli_env, monkeypatch, capsys
    ):
        block_tui_import(monkeypatch, "textual.widgets")

        exit_code = main(["--ui"])

        assert exit_code == 1
        assert "taskli-cli[tui]" in capsys.readouterr().err

    def test_reraises_another_import_error(self, taskli_env, monkeypatch):
        block_tui_import(monkeypatch, "other")

        with pytest.raises(ImportError):
            main(["--ui"])


class TestSavedViewSpec:
    def test_list_view_with_a_filter(self, taskli_env):
        store_views(taskli_env, {"v": "work --priority high"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec.kind == "list"
        assert spec.list_name == "work"
        assert spec.item_filter.active
        assert not spec.include_descendants

    def test_list_view_without_a_list_uses_the_default_list(self, taskli_env):
        store_views(taskli_env, {"v": "--priority high"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec.kind == "list"
        assert spec.list_name == "inbox"

    def test_list_name_uses_the_configured_delimiter(self, taskli_env):
        store_views(taskli_env, {"v": "work/meetings --priority high"})

        spec = saved_view_spec(
            build_parser(), "v", Config(sublist_delimiter="/")
        )

        assert spec.list_name == "work.meetings"

    def test_default_list_uses_the_configured_delimiter(self, taskli_env):
        store_views(taskli_env, {"v": "--priority high"})

        spec = saved_view_spec(
            build_parser(),
            "v",
            Config(default_list="work-misc", sublist_delimiter="-"),
        )

        assert spec.list_name == "work.misc"

    def test_all_view(self, taskli_env):
        store_views(taskli_env, {"v": "--all --planned"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec.kind == "all"
        assert spec.planned
        assert not spec.item_filter.active

    def test_list_view_with_descendants(self, taskli_env):
        store_views(taskli_env, {"v": "work --all"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec.kind == "list"
        assert spec.include_descendants

    def test_agenda_view(self, taskli_env):
        store_views(taskli_env, {"v": "--agenda week"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec == ViewSpec("agenda", window="week")

    def test_find_view(self, taskli_env):
        store_views(taskli_env, {"v": "--find milk"})

        spec = saved_view_spec(build_parser(), "v", Config())

        assert spec == ViewSpec("find", text="milk")

    @pytest.mark.parametrize(
        "flags", ["@other", "--trash", "--no-such-flag", "--priority bogus"]
    )
    def test_rejects_a_view_the_tui_cannot_show(
        self, taskli_env, capsys, flags
    ):
        store_views(taskli_env, {"v": flags})

        with pytest.raises(UnsupportedViewError, match="saved view 'v'"):
            saved_view_spec(build_parser(), "v", Config())

        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == ""
