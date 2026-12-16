from dataclasses import replace
from datetime import date, datetime

import pytest

from taskli.exceptions import (
    InvalidConfigValueError,
    InvalidModifierValueError,
)
from taskli.models import registry
from taskli.models.attributes import Operator, Priority
from taskli.models.lists import TaskliList
from taskli.models.query import (
    Criterion,
    Filter,
    Sort,
    agenda_criteria,
    agenda_end,
    build_filter,
    combine_filters,
    due_to_criteria,
    planned_criteria,
)
from utils import (
    add_item,
    freeze_today,
    priority_criterion,
    tag_criterion,
)


class TestOperator:
    def test_eq_true(self):
        assert Operator.EQ.compare(Priority.HIGH, Priority.HIGH) is True

    def test_eq_false(self):
        assert Operator.EQ.compare(Priority.HIGH, Priority.LOW) is False

    @pytest.mark.parametrize(
        ("value", "operand", "expected"),
        [
            ("Buy MILK", "milk", True),
            ("Buy milk", "eggs", False),
            (["Urgent", "Home"], "urgent", True),
            (["home"], "urgent", False),
            (5, "5", False),
            (None, "x", False),
        ],
        ids=[
            "str-substr-ci",
            "str-miss",
            "list-member-ci",
            "list-miss",
            "non-iterable",
            "none",
        ],
    )
    def test_contains(self, value, operand, expected):
        assert Operator.CONTAINS.compare(value, operand) is expected

    @pytest.mark.parametrize(
        ("value", "operand", "expected"),
        [
            (datetime(2020, 1, 1), datetime(2021, 1, 1), True),
            (datetime(2021, 1, 1), datetime(2020, 1, 1), False),
            (datetime(2020, 1, 1), datetime(2020, 1, 1), False),
            (None, datetime(2021, 1, 1), False),
            (datetime(2020, 1, 1), None, False),
        ],
        ids=[
            "before",
            "after",
            "equal",
            "none-value",
            "none-operand",
        ],
    )
    def test_lt(self, value, operand, expected):
        assert Operator.LT.compare(value, operand) is expected

    @pytest.mark.parametrize(
        ("value", "operand", "expected"),
        [
            (datetime(2021, 1, 1), datetime(2020, 1, 1), True),
            (datetime(2020, 1, 1), datetime(2020, 1, 1), True),
            (datetime(2020, 1, 1), datetime(2021, 1, 1), False),
            (None, datetime(2021, 1, 1), False),
            (datetime(2020, 1, 1), None, False),
        ],
        ids=[
            "after",
            "equal",
            "before",
            "none-value",
            "none-operand",
        ],
    )
    def test_gte(self, value, operand, expected):
        assert Operator.GTE.compare(value, operand) is expected


class TestFilter:
    def test_empty_matches_every_item(self):
        todo = TaskliList(name="t")
        tagged = add_item(todo, "a", tags=["x"])
        plain = add_item(todo, "b")

        empty = Filter()

        assert empty.matches(tagged) is True
        assert empty.matches(plain) is True
        assert todo.filtered_items(empty) == todo.items

    def test_active_false_when_empty(self):
        assert Filter().active is False

    def test_active_true_with_criteria(self):
        item_filter = Filter((Criterion("tags", Operator.CONTAINS, "x"),))

        assert item_filter.active is True

    def test_single_criterion_filters(self):
        todo = TaskliList(name="t")
        add_item(todo, "keep", tags=["urgent"])
        add_item(todo, "drop", tags=["later"])
        item_filter = Filter((Criterion("tags", Operator.CONTAINS, "urgent"),))

        result = todo.filtered_items(item_filter)

        assert [i.text for i in result] == ["keep"]

    def test_two_criteria_and_combine(self):
        todo = TaskliList(name="t")
        add_item(todo, "both", tags=["urgent"], priority=Priority.HIGH)
        add_item(todo, "tag only", tags=["urgent"], priority=Priority.LOW)
        add_item(todo, "prio only", tags=["later"], priority=Priority.HIGH)
        item_filter = Filter(
            (
                Criterion("tags", Operator.CONTAINS, "urgent"),
                Criterion("priority", Operator.EQ, Priority.HIGH),
            )
        )

        result = todo.filtered_items(item_filter)

        assert [i.text for i in result] == ["both"]

    def test_any_of_matches_either_group(self):
        todo = TaskliList(name="t")
        add_item(todo, "urgent", tags=["urgent"])
        add_item(todo, "high", priority=Priority.HIGH)
        add_item(todo, "neither", tags=["later"], priority=Priority.LOW)
        item_filter = Filter(
            any_of=(
                (Criterion("tags", Operator.CONTAINS, "urgent"),),
                (Criterion("priority", Operator.EQ, Priority.HIGH),),
            )
        )

        result = todo.filtered_items(item_filter)

        assert [i.text for i in result] == ["urgent", "high"]

    def test_any_of_matches_nothing_when_no_group_matches(self):
        todo = TaskliList(name="t")
        add_item(todo, "plain")
        item_filter = Filter(
            any_of=(
                (Criterion("tags", Operator.CONTAINS, "urgent"),),
                (Criterion("priority", Operator.EQ, Priority.HIGH),),
            )
        )

        assert todo.filtered_items(item_filter) == []

    def test_any_of_group_is_and_combined(self):
        todo = TaskliList(name="t")
        add_item(todo, "both", tags=["urgent"], priority=Priority.HIGH)
        add_item(todo, "tag only", tags=["urgent"], priority=Priority.LOW)
        item_filter = Filter(
            any_of=(
                (
                    Criterion("tags", Operator.CONTAINS, "urgent"),
                    Criterion("priority", Operator.EQ, Priority.HIGH),
                ),
            )
        )

        result = todo.filtered_items(item_filter)

        assert [i.text for i in result] == ["both"]

    def test_criteria_and_any_of_combine(self):
        todo = TaskliList(name="t")
        add_item(todo, "keep", tags=["urgent"], priority=Priority.HIGH)
        add_item(todo, "drop", tags=["later"], priority=Priority.HIGH)
        add_item(todo, "also drop", tags=["urgent"], priority=Priority.LOW)
        item_filter = Filter(
            criteria=(Criterion("priority", Operator.EQ, Priority.HIGH),),
            any_of=(
                (Criterion("tags", Operator.CONTAINS, "urgent"),),
                (Criterion("tags", Operator.CONTAINS, "home"),),
            ),
        )

        result = todo.filtered_items(item_filter)

        assert [i.text for i in result] == ["keep"]

    def test_active_true_with_any_of_only(self):
        item_filter = Filter(
            any_of=((Criterion("tags", Operator.CONTAINS, "x"),),)
        )

        assert item_filter.active is True


class TestSort:
    def test_key_orders_by_created_at(self):
        todo = TaskliList(name="t")
        add_item(todo, "late", created_at=datetime(2022, 1, 1))
        add_item(todo, "early", created_at=datetime(2020, 1, 1))
        add_item(todo, "mid", created_at=datetime(2021, 1, 1))

        ordered = sorted(todo.items, key=Sort("created_at").key)

        assert [i.text for i in ordered] == ["early", "mid", "late"]

    def test_key_orders_by_priority(self):
        todo = TaskliList(name="t")
        add_item(todo, "hi", priority=Priority.HIGH)
        add_item(todo, "lo", priority=Priority.LOW)
        add_item(todo, "mid", priority=Priority.MEDIUM)

        ordered = sorted(todo.items, key=Sort("priority").key)

        assert [i.text for i in ordered] == ["lo", "mid", "hi"]

    def test_key_orders_by_tags(self):
        todo = TaskliList(name="t")
        add_item(todo, "untagged")
        add_item(todo, "z tag", tags=["z"])
        add_item(todo, "a tag", tags=["a"])

        ordered = sorted(todo.items, key=Sort("tags").key)

        assert [i.text for i in ordered] == ["a tag", "z tag", "untagged"]

    def test_descending_reverses(self):
        todo = TaskliList(name="t")
        add_item(todo, "lo", priority=Priority.LOW)
        add_item(todo, "hi", priority=Priority.HIGH)
        descending = Sort("priority", descending=True)

        ordered = sorted(
            todo.items, key=descending.key, reverse=descending.descending
        )

        assert [i.text for i in ordered] == ["hi", "lo"]

    @pytest.mark.parametrize(
        ("value", "descending"),
        [
            ("priority", True),
            ("created_at", False),
            ("tags", False),
            ("due_date", False),
        ],
        ids=["priority", "created-at", "tags", "due-date"],
    )
    def test_from_default_sort_maps_direction(self, value, descending):
        result = Sort.from_default_sort(value)

        assert isinstance(result, Sort)
        assert result.attr_key == value
        assert result.descending is descending

    def test_rejects_unknown_attr_key(self):
        with pytest.raises(InvalidConfigValueError):
            Sort("bogus")

    @pytest.mark.parametrize(
        "attr_key", ["id", "status", "text", "description", "color"]
    )
    def test_rejects_unsortable_attr_key(self, attr_key):
        with pytest.raises(InvalidConfigValueError):
            Sort(attr_key)

    def test_from_default_sort_manual_is_none(self):
        assert Sort.from_default_sort("manual") is None

    def test_from_default_sort_rejects_unknown_value(self):
        with pytest.raises(InvalidConfigValueError):
            Sort.from_default_sort("bogus")


class TestDueToCriteria:
    @pytest.mark.parametrize(
        ("raw", "operand"),
        [
            ("today", datetime(2026, 3, 10)),
            ("03-15-2026", datetime(2026, 3, 15)),
            ("eow", datetime(2026, 3, 13)),
            ("next fri", datetime(2026, 3, 20)),
            ("12-20", datetime(2026, 12, 20)),
        ],
        ids=["today", "explicit-date", "eow", "next-weekday", "month-day"],
    )
    def test_builds_single_day_criterion(self, monkeypatch, raw, operand):
        freeze_today(monkeypatch, date(2026, 3, 10))

        (criterion,) = due_to_criteria(raw)

        assert isinstance(criterion, Criterion)
        assert criterion.attr_key == "due_date"
        assert criterion.operator is Operator.EQ
        assert criterion.operand == operand

    def test_overdue_builds_date_and_not_done_criteria(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = due_to_criteria("overdue")

        assert criteria == (
            Criterion("due_date", Operator.LT, datetime(2026, 3, 10)),
            Criterion("done", Operator.EQ, False),
        )

    @pytest.mark.parametrize("raw", ["none", " None "])
    def test_none_builds_undated_and_not_done_criteria(self, monkeypatch, raw):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = due_to_criteria(raw)

        assert criteria == (
            Criterion("due_date", Operator.EQ, None),
            Criterion("done", Operator.EQ, False),
        )

    def test_none_filter_keeps_only_undated_not_done_items(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo = TaskliList(name="t")
        add_item(todo, "dated", due_date=datetime(2026, 3, 11))
        add_item(todo, "undated")
        done_undated = add_item(todo, "done")
        done_undated.mark_done()

        result = todo.filtered_items(Filter(due_to_criteria("none")))

        assert [i.text for i in result] == ["undated"]

    @pytest.mark.parametrize("raw", ["", "  "], ids=["empty", "whitespace"])
    def test_rejects_blank_token(self, monkeypatch, raw):
        freeze_today(monkeypatch, date(2026, 3, 10))

        with pytest.raises(InvalidModifierValueError):
            due_to_criteria(raw)

    def test_rejects_unparseable_token(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        with pytest.raises(InvalidModifierValueError):
            due_to_criteria("someday")

    def test_overdue_filter_skips_undated_and_done_items(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo = TaskliList(name="t")
        add_item(todo, "past", due_date=datetime(2026, 3, 9))
        add_item(todo, "now", due_date=datetime(2026, 3, 10))
        add_item(todo, "soon", due_date=datetime(2026, 3, 11))
        add_item(todo, "none")
        done_past = add_item(todo, "done", due_date=datetime(2026, 3, 1))
        done_past.mark_done()

        result = todo.filtered_items(Filter(due_to_criteria("overdue")))

        assert [i.text for i in result] == ["past"]

    def test_today_filter_matches_only_today(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo = TaskliList(name="t")
        add_item(todo, "past", due_date=datetime(2026, 3, 9))
        add_item(todo, "now", due_date=datetime(2026, 3, 10))
        add_item(todo, "soon", due_date=datetime(2026, 3, 11))
        add_item(todo, "none")

        result = todo.filtered_items(Filter(due_to_criteria("today")))

        assert [i.text for i in result] == ["now"]


class TestAgendaCriteria:
    def test_today_bounds_single_day(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = agenda_criteria("today", include_overdue=False)

        assert criteria == (
            Criterion("due_date", Operator.GTE, datetime(2026, 3, 10)),
            Criterion("due_date", Operator.LT, datetime(2026, 3, 11)),
            Criterion("done", Operator.EQ, False),
        )

    def test_week_bounds_eight_days(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = agenda_criteria("week", include_overdue=False)

        assert criteria == (
            Criterion("due_date", Operator.GTE, datetime(2026, 3, 10)),
            Criterion("due_date", Operator.LT, datetime(2026, 3, 18)),
            Criterion("done", Operator.EQ, False),
        )

    def test_n_days_bounds_n_plus_one_days(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = agenda_criteria("3", include_overdue=False)

        assert criteria == (
            Criterion("due_date", Operator.GTE, datetime(2026, 3, 10)),
            Criterion("due_date", Operator.LT, datetime(2026, 3, 14)),
            Criterion("done", Operator.EQ, False),
        )

    def test_include_overdue_drops_lower_bound(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        criteria = agenda_criteria("week", include_overdue=True)

        assert criteria == (
            Criterion("due_date", Operator.LT, datetime(2026, 3, 18)),
            Criterion("done", Operator.EQ, False),
        )

    def test_overdue_matches_due_to_criteria(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        assert agenda_criteria(
            "overdue", include_overdue=False
        ) == due_to_criteria("overdue")

    def test_overdue_ignores_include_overdue(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        assert agenda_criteria(
            "overdue", include_overdue=True
        ) == due_to_criteria("overdue")

    def test_rejects_unparseable_token(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        with pytest.raises(InvalidModifierValueError):
            agenda_criteria("someday", include_overdue=False)


class TestAgendaEnd:
    @pytest.mark.parametrize(
        ("window", "expected"),
        [
            ("today", date(2026, 3, 10)),
            ("week", date(2026, 3, 17)),
            ("3", date(2026, 3, 13)),
            ("36500", date(2126, 2, 14)),
            ("overdue", None),
        ],
        ids=["today", "week", "n-days", "cap", "overdue"],
    )
    def test_returns_last_included_day(self, monkeypatch, window, expected):
        freeze_today(monkeypatch, date(2026, 3, 10))

        assert agenda_end(window) == expected

    def test_rejects_unparseable_token(self):
        with pytest.raises(InvalidModifierValueError):
            agenda_end("someday")


class TestPlannedCriteria:
    def test_keeps_not_done_items_starting_today_or_later(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))
        todo = TaskliList(name="t")
        add_item(todo, "past", start_date=datetime(2026, 3, 9))
        add_item(todo, "now", start_date=datetime(2026, 3, 10))
        add_item(todo, "soon", start_date=datetime(2026, 3, 11))
        add_item(todo, "none")
        done = add_item(todo, "done", start_date=datetime(2026, 3, 11))
        done.mark_done()

        result = todo.filtered_items(Filter(planned_criteria()))

        assert [i.text for i in result] == ["now", "soon"]


class TestBuildFilter:
    def test_priority_and_tag_use_their_first_token(self):
        values = {"priority": ["high", "low"], "tags": ["a", "b"]}

        result = build_filter(values)

        assert result == Filter(
            (
                Criterion("priority", Operator.EQ, Priority.HIGH),
                Criterion("tags", Operator.CONTAINS, "a"),
            )
        )

    def test_due_tokens_are_or_alternatives(self, monkeypatch):
        freeze_today(monkeypatch, date(2026, 3, 10))

        result = build_filter({"due_date": ["today", "none"]})

        assert result == Filter(
            any_of=(due_to_criteria("today"), due_to_criteria("none"))
        )

    def test_empty_values_give_an_inactive_filter(self):
        assert not build_filter({}).active
        assert not build_filter({"priority": [], "due_date": []}).active

    def test_a_bad_priority_names_the_attribute(self):
        with pytest.raises(InvalidModifierValueError, match="'priority'"):
            build_filter({"priority": ["urgent"]})

    def test_a_bad_due_value_keeps_its_own_error(self):
        with pytest.raises(InvalidModifierValueError, match="date must be"):
            build_filter({"due_date": ["notadate"]})

    def test_two_attributes_with_alternatives_are_rejected(self, monkeypatch):
        attributes = dict(registry.filterable())
        attributes["priority"] = replace(
            attributes["priority"], filter_alternatives=True
        )
        # filterable() is cached, so patch it rather than ATTRIBUTES.
        monkeypatch.setattr(registry, "filterable", lambda: attributes)

        with pytest.raises(AssertionError, match="filter_alternatives"):
            build_filter({})


class TestCombineFilters:
    def test_an_item_has_to_pass_both(self):
        high = Filter((priority_criterion(Priority.HIGH),))
        tagged = Filter((tag_criterion("a"),))
        both = add_item(TaskliList(name="x"), "t", priority=Priority.HIGH)
        both.add_tags(["a"])
        only_high = add_item(TaskliList(name="x"), "t", priority=Priority.HIGH)

        combined = combine_filters(high, tagged)

        assert combined.matches(both)
        assert not combined.matches(only_high)

    def test_each_filters_any_of_groups_both_apply(self):
        low = priority_criterion(Priority.LOW)
        high = priority_criterion(Priority.HIGH)
        first = Filter(any_of=((low,), (high,)))
        second = Filter(any_of=((tag_criterion("a"),), (tag_criterion("b"),)))
        item = add_item(TaskliList(name="x"), "t", priority=Priority.HIGH)

        combined = combine_filters(first, second)
        assert not combined.matches(item)

        item.add_tags(["b"])
        assert combined.matches(item)

    def test_keeps_the_groups_of_the_only_filter_that_has_them(self):
        group = ((priority_criterion(Priority.LOW),),)

        combined = combine_filters(None, Filter(any_of=group))

        assert combined.any_of == group

    def test_nothing_combined_matches_everything(self):
        assert not combine_filters(None, None).active
