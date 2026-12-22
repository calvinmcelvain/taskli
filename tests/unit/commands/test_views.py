from pathlib import Path

from taskli.commands.add import add
from taskli.commands.config import set_config
from taskli.commands.lists import new_list
from taskli.commands.status import batch_actions
from taskli.commands.trash import trash_entries
from taskli.commands.views import all_views, list_view
from taskli.models.attributes import Priority
from taskli.models.query import Filter
from taskli.storage.lists import load_list
from taskli.storage.trash import trash_file_path
from utils import priority_criterion, tag_criterion


class TestListView:
    def test_returns_single_list_without_descendants(self, taskli_env, config):
        add("work", ["a"], {})
        add("work.sub", ["b"], {})

        views, _ = list_view("work", Filter(), False)

        assert [v.name for v in views] == ["work"]

    def test_includes_descendants_when_asked(self, taskli_env, config):
        add("work", ["a"], {})
        add("work.sub", ["b"], {})

        views, _ = list_view("work", Filter(), True)

        assert [v.name for v in views] == ["work", "work.sub"]

    def test_filters_by_tag(self, taskli_env, config):
        add("work", ["tagged"], {"tags": ["urgent"]})
        add("work", ["plain"], {})

        views, _ = list_view("work", Filter((tag_criterion("urgent"),)), False)

        assert [i.text for i in views[0].items] == ["tagged"]

    def test_descendants_filter_drops_empty_keeps_ancestors_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})
        add("work.a", ["hit"], {"tags": ["urgent"]})
        add("work.b", ["miss"], {})

        views, _ = list_view("work", Filter((tag_criterion("urgent"),)), True)

        assert [v.name for v in views] == ["work", "work.a"]

    def test_descendants_filter_drops_empty_keeps_ancestors_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})
        add("work.a", ["hit"], {"priority": "high"})
        add("work.b", ["miss"], {})

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), True
        )

        assert [v.name for v in views] == ["work", "work.a"]

    def test_descendants_filter_no_matches_returns_empty_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})
        add("work.sub", ["also plain"], {})

        views, _ = list_view("work", Filter((tag_criterion("ghost"),)), True)

        assert views == []

    def test_descendants_filter_no_matches_returns_empty_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})
        add("work.sub", ["also plain"], {})

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), True
        )

        assert views == []

    def test_without_descendants_keeps_single_list_by_tag(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})

        views, _ = list_view("work", Filter((tag_criterion("ghost"),)), False)

        assert [v.name for v in views] == ["work"]

    def test_without_descendants_keeps_single_list_by_priority(
        self, taskli_env, config
    ):
        add("work", ["plain"], {})

        views, _ = list_view(
            "work", Filter((priority_criterion(Priority.HIGH),)), False
        )

        assert [v.name for v in views] == ["work"]

    def test_hides_planned_subtree_counted_once(self, taskli_env, config):
        add("work", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})
        add(
            "work",
            ["later child"],
            {"start_date": "2 days"},
            parent_id="2",
        )

        [view], hidden = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["now"]
        assert hidden == 1

    def test_hidden_counts_only_filter_matches(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("work", ["tagged"], tagged)
        add("work", ["plain"], {"start_date": "tomorrow"})

        [view], hidden = list_view(
            "work", Filter((tag_criterion("urgent"),)), False
        )

        assert view.items == []
        assert hidden == 1

    def test_hidden_includes_dropped_lists(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("work", ["plain"], {})
        add("work.sub", ["tagged"], tagged)

        views, hidden = list_view(
            "work", Filter((tag_criterion("urgent"),)), True
        )

        assert views == []
        assert hidden == 1

    def test_planned_shows_only_planned(self, taskli_env, config):
        add("work", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})

        [view], hidden = list_view("work", Filter(), False, planned=True)

        assert [(item.id, item.text) for item in view.items] == [
            ("2", "later")
        ]
        assert hidden == 0

    def test_planned_drops_empty_descendants(self, taskli_env, config):
        add("work", ["now"], {})
        add("work.a", ["later"], {"start_date": "tomorrow"})
        add("work.b", ["now too"], {})

        views, hidden = list_view("work", Filter(), True, planned=True)

        assert [v.name for v in views] == ["work", "work.a"]
        assert hidden == 0

    def test_planned_keeps_single_list(self, taskli_env, config):
        add("work", ["now"], {})

        [view], _ = list_view("work", Filter(), False, planned=True)

        assert view.name == "work"
        assert view.items == []

    def test_setting_includes_planned(self, taskli_env, config):
        set_config("show_planned", "true")
        add("work", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})

        [view], hidden = list_view("work", Filter(), False)

        assert [item.text for item in view.items] == ["now", "later"]
        assert hidden == 0

    def test_setting_still_filters_planned(self, taskli_env, config):
        set_config("show_planned", "true")
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("work", ["tagged"], tagged)
        add("work", ["plain"], {"start_date": "tomorrow"})

        [view], hidden = list_view(
            "work", Filter((tag_criterion("urgent"),)), False
        )

        assert [item.text for item in view.items] == ["tagged"]
        assert hidden == 0

    def test_planned_shows_only_planned_with_setting(self, taskli_env, config):
        set_config("show_planned", "true")
        add("work", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})

        [view], hidden = list_view("work", Filter(), False, planned=True)

        assert [item.text for item in view.items] == ["later"]
        assert hidden == 0


class TestAutoPrune:
    def test_trashes_items_when_enabled(self, taskli_env, config):
        set_config("auto_prune", "true")
        set_config("prune_to_trash", "true")
        add("work", ["a"], {})
        add("work.sub", ["b"], {})
        batch_actions("work", done=["1"])
        batch_actions("work.sub", done=["2"])

        views, _ = list_view("work", Filter(), True)

        assert [view.items for view in views] == [[], []]
        assert [(e.item.text, e.list_name) for e in trash_entries()] == [
            ("b", "work.sub"),
            ("a", "work"),
        ]
        assert load_list(taskli_env, "work").items == []
        assert load_list(taskli_env, "work.sub").items == []

    def test_skips_trash_by_default(self, taskli_env, config):
        set_config("auto_prune", "true")
        add("work", ["a"], {})
        batch_actions("work", done=["1"])

        list_view("work", Filter(), False)

        assert load_list(taskli_env, "work").items == []
        assert not trash_file_path(taskli_env).exists()

    def test_snapshots_only_pruned_list(self, taskli_env, config, monkeypatch):
        read_bytes = Path.read_bytes
        read_names = []

        def record_read(path):
            read_names.append(path.name)
            return read_bytes(path)

        set_config("auto_prune", "true")
        add("home", ["a"], {})
        add("work", ["b"], {})
        batch_actions("work", done=["2"])
        monkeypatch.setattr(Path, "read_bytes", record_read)

        list_view("work", Filter(), False)

        assert set(read_names) == {".taskli.next-id", "work.json"}


class TestAllViews:
    def test_one_group_per_root(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        groups, _ = all_views(Filter())

        assert len(groups) == 2

    def test_empty_when_no_lists(self, taskli_env):
        assert all_views(Filter()) == ([], 0)

    def test_tag_drops_root_with_no_matches(self, taskli_env, config):
        add("alpha", ["hit"], {"tags": ["urgent"]})
        add("alpha.sub", ["nope"], {})
        add("beta", ["miss"], {})
        add("beta.sub", ["miss too"], {})

        groups, _ = all_views(Filter((tag_criterion("urgent"),)))

        names = [tl.name for group in groups for tl in group]
        assert "alpha" in names
        assert "alpha.sub" not in names
        assert "beta" not in names
        assert "beta.sub" not in names

    def test_tag_keeps_ancestor_chain_for_deep_match(self, taskli_env, config):
        add("proj", ["top plain"], {})
        add("proj.mid", ["mid plain"], {})
        add("proj.mid.leaf", ["deep hit"], {"tags": ["urgent"]})

        groups, _ = all_views(Filter((tag_criterion("urgent"),)))

        names = [tl.name for group in groups for tl in group]
        assert names == ["proj", "proj.mid", "proj.mid.leaf"]

    def test_priority_drops_root_with_no_matches(self, taskli_env, config):
        add("alpha", ["hit"], {"priority": "high"})
        add("beta", ["miss"], {})

        groups, _ = all_views(Filter((priority_criterion(Priority.HIGH),)))

        names = [tl.name for group in groups for tl in group]
        assert names == ["alpha"]

    def test_no_filter_keeps_empty_descendant(self, taskli_env, config):
        add("work", ["a"], {})
        new_list("work.sub", None)

        groups, _ = all_views(Filter())

        names = [tl.name for group in groups for tl in group]
        assert "work.sub" in names

    def test_totals_hidden_across_lists(self, taskli_env, config):
        add("home.sub", ["later"], {"start_date": "tomorrow"})
        add("work", ["later too"], {"start_date": "tomorrow"})

        groups, hidden = all_views(Filter())

        names = [tl.name for group in groups for tl in group]
        assert names == ["home", "home.sub", "work"]
        assert hidden == 2

    def test_hidden_includes_dropped_roots(self, taskli_env, config):
        tagged = {"tags": ["urgent"], "start_date": "tomorrow"}
        add("home", ["tagged"], tagged)
        add("work", ["plain"], {"start_date": "tomorrow"})

        groups, hidden = all_views(Filter((tag_criterion("urgent"),)))

        assert groups == []
        assert hidden == 1

    def test_planned_drops_root_without_planned(self, taskli_env, config):
        add("home", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})

        groups, hidden = all_views(Filter(), planned=True)

        assert [tl.name for group in groups for tl in group] == ["work"]
        assert hidden == 0

    def test_setting_includes_planned(self, taskli_env, config):
        set_config("show_planned", "true")
        add("home", ["now"], {})
        add("work", ["later"], {"start_date": "tomorrow"})

        groups, hidden = all_views(Filter())

        items = [i.text for group in groups for tl in group for i in tl.items]
        assert items == ["now", "later"]
        assert hidden == 0
