from taskli.models.attributes import Priority
from taskli.models.query import Filter
from taskli.tui.state import (
    Cursor,
    describe_filter,
    keep_marks,
    remember_cursor,
    restore_cursor,
    root_id_of,
    toggle_mark,
)
from utils import priority_criterion, tag_criterion


class TestToggleMark:
    def test_adds_a_mark_with_its_text_then_removes_it(self):
        marks: set[int] = set()
        texts: dict[int, str] = {}

        toggle_mark(marks, texts, 1, "one")

        assert marks == {1}
        assert texts == {1: "one"}

        toggle_mark(marks, texts, 1, "one")

        assert marks == set()
        assert texts == {}


class TestKeepMarks:
    def test_drops_marks_that_are_gone_or_have_other_text(self):
        marks = {("a", "1"), ("a", "2"), ("a", "3")}
        texts = {("a", "1"): "one", ("a", "2"): "two", ("a", "3"): "three"}

        keep_marks(marks, texts, {("a", "1"): "one", ("a", "2"): "changed"})

        assert marks == {("a", "1")}
        assert texts == {("a", "1"): "one"}


class TestDescribeFilter:
    def test_names_each_attribute_once(self):
        item_filter = Filter(
            (priority_criterion(Priority.HIGH), tag_criterion("a")),
            any_of=((priority_criterion(Priority.LOW),),),
        )

        assert describe_filter(item_filter) == "filter: priority, tags"

    def test_an_inactive_filter_has_no_description(self):
        assert describe_filter(None) == ""
        assert describe_filter(Filter()) == ""


class TestRootId:
    def test_takes_the_top_level_segment(self):
        assert root_id_of("142.3.1") == "142"
        assert root_id_of("142") == "142"


class TestRememberCursor:
    def test_records_the_row_and_its_root_id(self):
        cursor = remember_cursor(1, ["5", "7", "7"])

        assert cursor == Cursor("7", 1)

    def test_records_nothing_off_the_rows(self):
        assert remember_cursor(-1, ["5"]) is None
        assert remember_cursor(1, ["5"]) is None


class TestRestoreCursor:
    def test_keeps_the_row_that_still_holds_the_task(self):
        cursor = Cursor("7", 2)

        assert restore_cursor(cursor, ["5", "6", "7"]) == 2

    def test_follows_the_task_to_its_new_row(self):
        cursor = Cursor("7", 1)

        assert restore_cursor(cursor, ["5", "6", "7"]) == 2

    def test_goes_to_the_task_row_when_a_subtask_shifted(self):
        cursor = Cursor("7", 2)

        assert restore_cursor(cursor, ["7", "5", "5"]) == 0

    def test_clamps_the_row_when_the_task_is_gone(self):
        cursor = Cursor("7", 4)

        assert restore_cursor(cursor, ["5", "6"]) == 1

    def test_keeps_the_row_from_a_header(self):
        cursor = Cursor(None, 1)

        assert restore_cursor(cursor, ["5", None, "6"]) == 1

    def test_starts_at_the_top_without_a_cursor(self):
        assert restore_cursor(None, ["5", "6"]) == 0

    def test_has_no_row_without_rows(self):
        assert restore_cursor(Cursor("7", 0), []) is None
