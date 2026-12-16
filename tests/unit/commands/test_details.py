import pytest

from taskli.commands.add import add
from taskli.commands.details import current_items, item_details
from taskli.exceptions import (
    AmbiguousItemError,
    ItemNotFoundError,
    ListNotFoundError,
)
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


class TestCurrentItems:
    def test_returns_the_items_that_exist(self, taskli_env, config):
        add("work", ["parent"], {})
        add("work", ["child"], {}, parent_id="1")

        items = current_items("work", ["1", "1.1"])

        assert {key: item.text for key, item in items.items()} == {
            "1": "parent",
            "1.1": "child",
        }

    def test_omits_missing_ids(self, taskli_env, config):
        add("work", ["only"], {})

        items = current_items("work", ["1", "9", "1.4"])

        assert list(items) == ["1"]

    def test_a_missing_list_raises(self, taskli_env, config):
        with pytest.raises(ListNotFoundError):
            current_items("nope", ["1"])
