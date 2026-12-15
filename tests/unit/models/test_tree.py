from taskli.models.lists import TaskliList
from taskli.models.tree import walk_items
from utils import (
    add_item,
    add_subtask,
)


class TestWalkItems:
    def test_pre_order_dfs(self):
        todo_list = TaskliList(name="work")
        add_item(todo_list, "a")
        add_subtask(todo_list, "1", "a1")
        add_subtask(todo_list, "1.1", "a1a")
        add_subtask(todo_list, "1", "a2")
        add_item(todo_list, "b")

        flat = walk_items(todo_list.items)

        assert [item.text for item in flat] == ["a", "a1", "a1a", "a2", "b"]
