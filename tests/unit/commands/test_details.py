import pytest

from taskli.commands.add import add
from taskli.commands.details import item_details
from taskli.exceptions import AmbiguousItemError, ItemNotFoundError
from taskli.models.items import TaskliItem
from taskli.models.lists import TaskliList
from utils import copy_file


class TestItemDetails:
    def test_returns_list_and_item(self, taskli_env, config):
        add("work", ["ship it"], {})

        task_list, item = item_details("work", "1")

        assert isinstance(task_list, TaskliList)
        assert isinstance(item, TaskliItem)
        assert item.id == "1"
        assert item.text == "ship it"

    def test_resolves_subtask_id(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        _, item = item_details("work", "1.1")

        assert isinstance(item, TaskliItem)
        assert item.id == "1.1"
        assert item.text == "child"

    def test_unknown_id_raises(self, taskli_env, config):
        add("work", ["only one"], {})

        with pytest.raises(ItemNotFoundError):
            item_details("work", "9")

    def test_finds_item_in_any_list(self, taskli_env, config):
        add("work", ["a"], {})
        add("home", ["b"], {})

        task_list, item = item_details(None, "2")

        assert task_list.name == "home"
        assert item.text == "b"

    def test_ambiguous_id_raises(self, taskli_env, config):
        add("work", ["a"], {})
        copy_file(taskli_env, "work", "home")

        with pytest.raises(AmbiguousItemError, match="'home', 'work'"):
            item_details(None, "1")
