from taskli.commands.add import add
from taskli.commands.find import find
from taskli.commands.status import batch_actions


def ids(results):
    return [(name, item.id) for name, item in results]


class TestFind:
    def test_ignores_case(self, taskli_env, config):
        add("work", ["quarterly review", "other"], {})

        assert ids(find("QREV")) == [("work", "1")]

    def test_matches_description_only(self, taskli_env, config):
        add("work", ["alpha"], {"description": "needs budget sign-off"})
        add("work", ["beta"], {})

        assert ids(find("budget")) == [("work", "1")]

    def test_matches_nested_subtask(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["zebra child"], {}, parent_id="1")

        assert ids(find("zebra")) == [("work", "1.1")]

    def test_includes_done_items(self, taskli_env, config):
        add("work", ["finished thing"], {})
        batch_actions("work", done=["1"])

        assert ids(find("finished")) == [("work", "1")]

    def test_includes_planned_item_and_subtask(self, taskli_env, config):
        add("work", ["later plan"], {"start_date": "tomorrow"})
        add("work", ["later child"], {}, parent_id="1")

        assert ids(find("later")) == [("work", "1"), ("work", "1.1")]

    def test_best_match_first_across_lists(self, taskli_env, config):
        add("a", ["w-x-y-z"], {})
        add("b", ["wxyz"], {})

        assert ids(find("wxyz")) == [("b", "2"), ("a", "1")]

    def test_ties_go_by_list_name(self, taskli_env, config):
        add("b", ["same"], {})
        add("a", ["same"], {})

        assert ids(find("same")) == [("a", "2"), ("b", "1")]

    def test_ties_go_by_numeric_id(self, taskli_env, config):
        add("work", [f"same {n}" for n in range(10)], {})
        add("work", ["same"], {})

        assert ids(find("same"))[-3:] == [
            ("work", "9"),
            ("work", "10"),
            ("work", "11"),
        ]

    def test_skips_corrupt_list(self, taskli_env, config):
        add("work", ["alpha"], {})
        (taskli_env / "broken.json").write_text("not json")

        assert ids(find("alpha")) == [("work", "1")]

    def test_no_match_returns_empty(self, taskli_env, config):
        add("work", ["alpha"], {})

        assert find("zzz") == []
