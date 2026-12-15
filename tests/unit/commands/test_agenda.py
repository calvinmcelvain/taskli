from datetime import date, timedelta

import pytest

from taskli.commands.add import add
from taskli.commands.agenda import agenda, check_reminders
from taskli.commands.status import batch_actions
from taskli.exceptions import InvalidModifierValueError
from taskli.storage.config import save_config
from utils import block_reads


class TestCheckReminders:
    def test_counts_overdue_item(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["alpha"], {"due_date": past})

        assert check_reminders() == (1, 0)

    def test_counts_due_today_item(self, taskli_env, config):
        add("work", ["alpha"], {"due_date": "today"})

        assert check_reminders() == (0, 1)

    def test_excludes_done_items(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["alpha"], {"due_date": past})
        batch_actions("work", done=["1"])

        assert check_reminders() == (0, 0)

    def test_counts_nested_subtask(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["parent"], {})
        add(
            "work",
            ["child"],
            {"due_date": past},
            parent_id="1",
        )

        assert check_reminders() == (1, 0)

    def test_skips_unloadable_list(self, taskli_env):
        (taskli_env / "broken.json").write_text("not json")

        assert check_reminders() == (0, 0)

    def test_skips_unreadable_list(self, taskli_env, config, monkeypatch):
        add("work", ["alpha"], {"due_date": "today"})
        add("home", ["beta"], {"due_date": "today"})
        block_reads(monkeypatch, "home.json")

        assert check_reminders() == (0, 1)

    def test_ignores_planned_subtree(self, taskli_env, config):
        add(
            "work",
            ["parent"],
            {"start_date": "tomorrow", "due_date": "today"},
        )
        add("work", ["child"], {"due_date": "today"}, parent_id="1")

        assert check_reminders() == (0, 0)

    def test_ignores_only_planned_subtask(self, taskli_env, config):
        add("work", ["parent"], {"due_date": "today"})
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow", "due_date": "today"},
            parent_id="1",
        )

        assert check_reminders() == (0, 1)

    def test_counts_item_starting_today(self, taskli_env, config):
        add(
            "work",
            ["alpha"],
            {"start_date": "today", "due_date": "today"},
        )

        assert check_reminders() == (0, 1)


class TestAgenda:
    def test_today_window_includes_only_today(self, taskli_env, config):
        add("work", ["due today"], {"due_date": "today"})
        add("work", ["due tomorrow"], {"due_date": "tomorrow"})

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["due today"]

    def test_week_window_includes_up_to_seven_days(self, taskli_env, config):
        add("work", ["in range"], {"due_date": "7 days"})
        add("work", ["out of range"], {"due_date": "8 days"})

        rows, _ = agenda("week")

        assert [item.text for _, item in rows] == ["in range"]

    def test_digit_window_includes_up_to_n_days(self, taskli_env, config):
        add("work", ["in range"], {"due_date": "3 days"})
        add("work", ["out of range"], {"due_date": "4 days"})

        rows, _ = agenda("3")

        assert [item.text for _, item in rows] == ["in range"]

    def test_overdue_window_includes_only_past(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past})
        add("work", ["due today"], {"due_date": "today"})

        rows, _ = agenda("overdue")

        assert [item.text for _, item in rows] == ["late"]

    def test_window_includes_overdue_by_default(self, taskli_env, config):
        past = (date.today() - timedelta(days=2)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past})
        add("work", ["due today"], {"due_date": "today"})

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["late", "due today"]

    def test_window_excludes_overdue_when_disabled(self, taskli_env, config):
        config.agenda_include_overdue = False
        save_config(taskli_env, config)
        past = (date.today() - timedelta(days=2)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past})
        add("work", ["due today"], {"due_date": "today"})

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["due today"]

    def test_override_beats_config_default(self, taskli_env, config):
        config.agenda_window = "today"
        save_config(taskli_env, config)
        add("work", ["in range"], {"due_date": "3 days"})

        rows, _ = agenda("3")

        assert [item.text for _, item in rows] == ["in range"]

    def test_falls_back_to_config_default(self, taskli_env, config):
        config.agenda_window = "today"
        save_config(taskli_env, config)
        add("work", ["due today"], {"due_date": "today"})
        add("work", ["due tomorrow"], {"due_date": "tomorrow"})

        rows, _ = agenda(None)

        assert [item.text for _, item in rows] == ["due today"]

    def test_empty_when_nothing_matches(self, taskli_env, config):
        add("work", ["far off"], {"due_date": "30 days"})

        assert agenda("today") == ([], [])

    def test_orders_chronologically_across_lists(self, taskli_env, config):
        add("alpha", ["later"], {"due_date": "3 days"})
        add("zebra", ["sooner"], {"due_date": "today"})

        rows, _ = agenda("week")

        assert [item.text for _, item in rows] == ["sooner", "later"]

    def test_includes_subtask(self, taskli_env, config):
        add("work", ["parent"], {})
        add(
            "work",
            ["child"],
            {"due_date": "today"},
            parent_id="1",
        )

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["child"]

    def test_skips_unloadable_list(self, taskli_env, config):
        add("work", ["due today"], {"due_date": "today"})
        (taskli_env / "broken.json").write_text("not json")

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["due today"]

    def test_skips_unreadable_list(self, taskli_env, config, monkeypatch):
        add("work", ["alpha"], {"due_date": "today"})
        add("home", ["beta"], {"due_date": "today"})
        block_reads(monkeypatch, "home.json")

        rows, _ = agenda("today")

        assert [item.text for _, item in rows] == ["alpha"]

    def test_bad_window_raises(self, taskli_env, config):
        with pytest.raises(InvalidModifierValueError):
            agenda("someday")

    def test_planned_item_is_not_due(self, taskli_env, config):
        add(
            "work",
            ["parent"],
            {"start_date": "2 days", "due_date": "3 days"},
        )
        add("work", ["child"], {"due_date": "today"}, parent_id="1")

        due, planned = agenda("week")

        assert due == []
        assert [(name, item.text) for name, item in planned] == [
            ("work", "parent")
        ]

    def test_planned_orders_by_start_across_lists(self, taskli_env, config):
        add("alpha", ["last day"], {"start_date": "7 days"})
        add("alpha", ["too late"], {"start_date": "8 days"})
        add("zebra", ["sooner"], {"start_date": "tomorrow"})
        add("zebra", ["now"], {"start_date": "today"})

        due, planned = agenda("week")

        assert due == []
        assert [item.text for _, item in planned] == [
            "now",
            "sooner",
            "last day",
        ]

    def test_planned_excludes_started_and_done(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["started"], {"start_date": past})
        add("work", ["done"], {"start_date": "tomorrow"})
        batch_actions("work", done=["2"])

        assert agenda("week") == ([], [])

    def test_planned_skips_due_rows(self, taskli_env, config):
        both = {"start_date": "today", "due_date": "today"}
        add("home", ["both"], both)
        add("work", ["starts only"], {"start_date": "today"})

        due, planned = agenda("today")

        assert [item.text for _, item in due] == ["both"]
        assert [item.text for _, item in planned] == ["starts only"]

    def test_planned_includes_subtask(self, taskli_env, config):
        add("work", ["parent"], {})
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow"},
            parent_id="1",
        )

        _, planned = agenda("week")

        assert [item.id for _, item in planned] == ["1.1"]

    def test_planned_skips_child_of_later_parent(self, taskli_env, config):
        add("work", ["parent"], {"start_date": "10 days"})
        add(
            "work",
            ["child"],
            {"start_date": "tomorrow"},
            parent_id="1",
        )

        assert agenda("week") == ([], [])

    def test_overdue_window_has_no_planned(self, taskli_env, config):
        past = (date.today() - timedelta(days=1)).strftime("%m-%d-%Y")
        add("work", ["late"], {"due_date": past})
        add("work", ["starts today"], {"start_date": "today"})

        due, planned = agenda("overdue")

        assert [item.text for _, item in due] == ["late"]
        assert planned == []
