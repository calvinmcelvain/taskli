from taskli.commands.add import add
from taskli.commands.config import set_config
from taskli.storage.config import load_config
from taskli.storage.lists import load_list


class TestSetConfig:
    def test_persists_value(self, taskli_env, config):
        result = set_config("auto_prune", "true")

        assert result.messages == ["set 'auto_prune' to 'true'."]
        assert load_config(taskli_env).auto_prune is True

    def test_persists_inherit_sublist_color(self, taskli_env, config):
        set_config("inherit_sublist_color", "false")

        assert load_config(taskli_env).inherit_sublist_color is False

    def test_default_sort_resorts_every_list(self, taskli_env, config):
        add("work", ["low task"], {"priority": "low"})
        add("work", ["high task"], {"priority": "high"})

        set_config("default_sort", "priority")

        assert [item.text for item in load_list(taskli_env, "work").items] == [
            "high task",
            "low task",
        ]
