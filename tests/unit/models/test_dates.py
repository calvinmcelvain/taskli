from datetime import date, datetime

import pytest

from taskli.exceptions import InvalidModifierValueError
from taskli.models.dates import (
    DUE_DATE_KEYWORDS,
    format_date,
    log_start,
    next_due,
    parse_agenda_window,
    parse_due_date,
    parse_log_window,
    parse_recurrence,
)
from utils import freeze_today


@pytest.fixture(autouse=True)
def fixed_today(monkeypatch):
    freeze_today(monkeypatch, date(2026, 3, 10))


class TestFormatDate:
    def test_uses_the_month_day_year_form(self):
        assert format_date(datetime(2026, 3, 5)) == "03-05-2026"

    def test_round_trips_through_parse_due_date(self):
        value = datetime(2027, 12, 20)

        assert parse_due_date(format_date(value)) == value


class TestParseDueDate:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("today", datetime(2026, 3, 10)),
            ("  TODAY ", datetime(2026, 3, 10)),
            ("tomorrow", datetime(2026, 3, 11)),
            ("next-week", datetime(2026, 3, 17)),
            ("Next-Week", datetime(2026, 3, 17)),
            ("1 day", datetime(2026, 3, 11)),
            ("3 days", datetime(2026, 3, 13)),
            ("1 week", datetime(2026, 3, 17)),
            ("2 weeks", datetime(2026, 3, 24)),
            ("04-15-2026", datetime(2026, 4, 15)),
            ("monday", datetime(2026, 3, 16)),
            ("mon", datetime(2026, 3, 16)),
            ("Wed", datetime(2026, 3, 11)),
            ("sunday", datetime(2026, 3, 15)),
            ("tuesday", datetime(2026, 3, 17)),
            ("in 1 day", datetime(2026, 3, 11)),
            ("In 3 Days", datetime(2026, 3, 13)),
            ("in 2 weeks", datetime(2026, 3, 24)),
            ("eow", datetime(2026, 3, 13)),
            ("  EOW ", datetime(2026, 3, 13)),
            ("eom", datetime(2026, 3, 31)),
            ("next week", datetime(2026, 3, 17)),
            ("next fri", datetime(2026, 3, 20)),
            ("Next Friday", datetime(2026, 3, 20)),
            ("next-fri", datetime(2026, 3, 20)),
            ("next mon", datetime(2026, 3, 16)),
            ("next tue", datetime(2026, 3, 17)),
            ("next sunday", datetime(2026, 3, 22)),
            ("dec 20", datetime(2026, 12, 20)),
            ("DEC 20", datetime(2026, 12, 20)),
            ("december 20", datetime(2026, 12, 20)),
            ("may 5", datetime(2026, 5, 5)),
            ("12-20", datetime(2026, 12, 20)),
            ("mar 10", datetime(2026, 3, 10)),
            ("3-10", datetime(2026, 3, 10)),
            ("3-9", datetime(2027, 3, 9)),
            ("feb 29", datetime(2028, 2, 29)),
        ],
        ids=[
            "today",
            "today-padded-caps",
            "tomorrow",
            "next-week",
            "next-week-caps",
            "one-day",
            "n-days",
            "one-week",
            "n-weeks",
            "explicit-date",
            "weekday-full",
            "weekday-abbrev",
            "weekday-caps",
            "weekday-later-this-week",
            "weekday-today-rolls-to-next-week",
            "in-one-day",
            "in-n-days-caps",
            "in-n-weeks",
            "eow",
            "eow-padded-caps",
            "eom",
            "next-week-spaced",
            "next-weekday-abbrev",
            "next-weekday-full-caps",
            "next-weekday-hyphen",
            "next-weekday-week-start",
            "next-weekday-same-as-today",
            "next-weekday-week-end",
            "month-abbrev",
            "month-caps",
            "month-full",
            "month-may",
            "month-day-numeric",
            "month-day-today",
            "month-day-numeric-today",
            "month-day-past-rolls-to-next-year",
            "leap-day",
        ],
    )
    def test_accepts(self, raw, expected):
        assert parse_due_date(raw) == expected

    @pytest.mark.parametrize(
        ("current", "raw", "expected"),
        [
            (date(2026, 3, 13), "eow", datetime(2026, 3, 13)),
            (date(2026, 3, 14), "eow", datetime(2026, 3, 20)),
            (date(2026, 3, 15), "eow", datetime(2026, 3, 20)),
            (date(2026, 12, 31), "eom", datetime(2026, 12, 31)),
            (date(2026, 2, 10), "eom", datetime(2026, 2, 28)),
            (date(2028, 2, 10), "eom", datetime(2028, 2, 29)),
            (date(2026, 12, 13), "next fri", datetime(2026, 12, 18)),
            (date(2026, 12, 16), "next fri", datetime(2026, 12, 25)),
            (date(2026, 12, 18), "next fri", datetime(2026, 12, 25)),
            (date(2026, 12, 28), "next fri", datetime(2027, 1, 8)),
            (date(2026, 12, 28), "in 5 days", datetime(2027, 1, 2)),
            (date(2026, 12, 28), "jan 5", datetime(2027, 1, 5)),
            (date(2026, 12, 21), "dec 20", datetime(2027, 12, 20)),
            (date(2028, 2, 29), "02-29", datetime(2028, 2, 29)),
            (date(2028, 3, 1), "02-29", datetime(2032, 2, 29)),
            (date(2096, 3, 1), "02-29", datetime(2104, 2, 29)),
        ],
        ids=[
            "eow-on-friday",
            "eow-on-saturday",
            "eow-on-sunday",
            "eom-on-last-day",
            "eom-short-february",
            "eom-leap-february",
            "next-fri-on-sunday",
            "next-fri-on-wednesday",
            "next-fri-on-friday",
            "next-fri-across-year-end",
            "in-n-days-across-year-end",
            "month-day-across-year-end",
            "month-day-just-passed",
            "leap-day-today",
            "leap-day-just-passed",
            "leap-day-skips-2100",
        ],
    )
    def test_resolves_from_current_day(
        self, monkeypatch, current, raw, expected
    ):
        freeze_today(monkeypatch, current)

        assert parse_due_date(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        ["none", "None", "  NONE ", "", "   "],
        ids=["none", "none-caps", "none-padded-caps", "empty", "whitespace"],
    )
    def test_clear_token_returns_none(self, raw):
        assert parse_due_date(raw) is None

    @pytest.mark.parametrize(
        "raw",
        [
            "overdue",
            "someday",
            "2026-04-15",
            "0 days",
            "-3 days",
            "13-40-2026",
            "tues",
            "mondays",
            "in 0 days",
            "in 3",
            "in tomorrow",
            "next",
            "next month",
            "dec",
            "sat 5",
            "feb 30",
            "4-31",
            "13-01",
            "00-10",
            "9999999 days",
            "99999999999 days",
            "9" * 5000 + " days",
        ],
        ids=[
            "overdue",
            "someday",
            "iso",
            "zero-days",
            "negative-days",
            "out-of-range-date",
            "weekday-wrong-abbrev",
            "weekday-plural",
            "in-zero-days",
            "in-without-unit",
            "in-keyword",
            "next-alone",
            "next-month",
            "month-alone",
            "weekday-with-day",
            "month-day-nonexistent",
            "numeric-day-nonexistent",
            "month-too-large",
            "month-zero",
            "days-past-max-date",
            "days-past-max-timedelta",
            "days-past-int-digit-limit",
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(InvalidModifierValueError):
            parse_due_date(raw)

    def test_error_names_accepted_forms(self):
        with pytest.raises(InvalidModifierValueError) as excinfo:
            parse_due_date("someday")

        message = str(excinfo.value)

        assert "today" in message
        assert "tomorrow" in message
        assert "next-week" in message
        assert "N days" in message
        assert "N weeks" in message
        assert "weekday" in message
        assert "eow" in message
        assert "eom" in message
        assert "next fri" in message
        assert "dec 20" in message
        assert "12-20" in message
        assert "MM-DD-YYYY" in message

    @pytest.mark.parametrize("keyword", DUE_DATE_KEYWORDS)
    def test_every_completion_keyword_is_accepted(self, keyword):
        parse_due_date(keyword)


class TestParseAgendaWindow:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("today", "today"),
            ("  TODAY ", "today"),
            ("week", "week"),
            ("Week", "week"),
            ("overdue", "overdue"),
            ("OVERDUE", "overdue"),
            ("3", "3"),
            ("14", "14"),
            ("36500", "36500"),
        ],
        ids=[
            "today",
            "today-padded-caps",
            "week",
            "week-caps",
            "overdue",
            "overdue-caps",
            "digits",
            "multi-digit",
            "cap",
        ],
    )
    def test_accepts(self, raw, expected):
        assert parse_agenda_window(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        [
            "",
            "someday",
            "0",
            "-3",
            "1.5",
            "36501",
            "9999999",
            "²",
            "9" * 5000,
        ],
        ids=[
            "empty",
            "garbage",
            "zero",
            "negative",
            "float",
            "past-cap",
            "past-max-date",
            "superscript",
            "past-int-digit-limit",
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(InvalidModifierValueError):
            parse_agenda_window(raw)


class TestParseLogWindow:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("  TODAY ", "today"),
            ("Week", "week"),
            ("month", "month"),
            ("14", "14"),
            ("36500", "36500"),
        ],
        ids=["today-padded-caps", "week-caps", "month", "digits", "cap"],
    )
    def test_accepts(self, raw, expected):
        assert parse_log_window(raw) == expected

    @pytest.mark.parametrize(
        "raw",
        ["", "overdue", "0", "-3", "1.5", "36501", "²", "9" * 5000],
        ids=[
            "empty",
            "overdue",
            "zero",
            "negative",
            "float",
            "past-cap",
            "superscript",
            "past-int-digit-limit",
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(InvalidModifierValueError):
            parse_log_window(raw)


class TestLogStart:
    @pytest.mark.parametrize(
        ("window", "expected"),
        [
            ("today", date(2026, 3, 10)),
            ("week", date(2026, 3, 4)),
            ("month", date(2026, 2, 9)),
            ("3", date(2026, 3, 8)),
        ],
        ids=["today", "week", "month", "days"],
    )
    def test_counts_today_as_the_last_day(self, window, expected):
        assert log_start(window) == expected


class TestParseRecurrence:
    @pytest.mark.parametrize(
        ("raw", "expected"),
        [
            ("day", "day"),
            ("week", "week"),
            ("  WEEK ", "week"),
            ("1 day", "day"),
            ("1 week", "week"),
            ("3 days", "3 days"),
            ("3 Day", "3 days"),
            ("03 days", "3 days"),
            ("2 weeks", "2 weeks"),
            ("2   weeks", "2 weeks"),
            ("monday", "monday"),
            ("mon", "monday"),
            ("Fri", "friday"),
            ("SUNDAY", "sunday"),
            ("36500 days", "36500 days"),
            ("5214 weeks", "5214 weeks"),
        ],
        ids=[
            "day",
            "week",
            "week-padded-caps",
            "one-day",
            "one-week",
            "n-days",
            "singular-unit",
            "leading-zero",
            "n-weeks",
            "extra-space",
            "weekday-full",
            "weekday-abbrev",
            "weekday-caps-abbrev",
            "weekday-caps-full",
            "day-cap",
            "week-cap",
        ],
    )
    def test_accepts(self, raw, expected):
        assert parse_recurrence(raw) == expected

    @pytest.mark.parametrize("raw", ["", "  ", "none", "None"])
    def test_clear_tokens_give_none(self, raw):
        assert parse_recurrence(raw) is None

    @pytest.mark.parametrize(
        "raw",
        [
            "month",
            "year",
            "daily",
            "someday",
            "0 days",
            "0 weeks",
            "00 days",
            "-3 days",
            "1.5 days",
            "3",
            "3 months",
            "every day",
            "36501 days",
            "5215 weeks",
            "9" * 5000 + " days",
        ],
        ids=[
            "month",
            "year",
            "daily",
            "garbage",
            "zero-days",
            "zero-weeks",
            "zero-padded",
            "negative",
            "float",
            "no-unit",
            "months",
            "every-prefix",
            "days-past-cap",
            "weeks-past-cap",
            "past-int-digit-limit",
        ],
    )
    def test_rejects(self, raw):
        with pytest.raises(InvalidModifierValueError):
            parse_recurrence(raw)

    def test_error_names_accepted_forms(self):
        with pytest.raises(InvalidModifierValueError) as excinfo:
            parse_recurrence("month")

        message = str(excinfo.value)

        assert "day" in message
        assert "week" in message
        assert "weekday" in message
        assert "N days" in message
        assert "N weeks" in message


class TestNextDue:
    @pytest.mark.parametrize(
        ("rule", "due", "expected"),
        [
            ("day", date(2026, 3, 13), date(2026, 3, 14)),
            ("week", date(2026, 3, 13), date(2026, 3, 20)),
            ("2 weeks", date(2026, 3, 13), date(2026, 3, 27)),
            ("day", date(2026, 3, 10), date(2026, 3, 11)),
            ("week", date(2026, 3, 10), date(2026, 3, 17)),
            ("day", date(2026, 3, 9), date(2026, 3, 11)),
            ("week", date(2026, 3, 9), date(2026, 3, 16)),
            ("week", date(2026, 2, 10), date(2026, 3, 17)),
            ("3 days", date(2026, 3, 1), date(2026, 3, 13)),
            ("3 days", date(2026, 3, 7), date(2026, 3, 13)),
            ("3 days", date(2026, 3, 12), date(2026, 3, 15)),
        ],
        ids=[
            "day-early",
            "week-early",
            "weeks-early",
            "day-on-the-day",
            "week-on-the-day",
            "day-late",
            "week-late",
            "week-many-periods-late",
            "days-many-periods-late",
            "days-lands-after-today",
            "days-early",
        ],
    )
    def test_interval_rules(self, rule, due, expected):
        assert next_due(rule, due) == expected

    @pytest.mark.parametrize(
        ("rule", "expected"),
        [
            ("day", date(2026, 3, 11)),
            ("week", date(2026, 3, 17)),
            ("3 days", date(2026, 3, 13)),
            ("monday", date(2026, 3, 16)),
            ("tuesday", date(2026, 3, 17)),
        ],
        ids=["day", "week", "n-days", "weekday", "weekday-today"],
    )
    def test_undated_counts_from_today(self, rule, expected):
        assert next_due(rule, None) == expected

    @pytest.mark.parametrize(
        ("rule", "due", "expected"),
        [
            ("friday", date(2026, 3, 13), date(2026, 3, 20)),
            ("monday", date(2026, 3, 13), date(2026, 3, 16)),
            ("monday", date(2026, 3, 9), date(2026, 3, 16)),
            ("friday", date(2026, 3, 6), date(2026, 3, 13)),
            ("wednesday", date(2026, 3, 1), date(2026, 3, 11)),
        ],
        ids=[
            "early-same-weekday",
            "early-other-weekday",
            "late-same-weekday-as-due",
            "late-before-today",
            "late-weekday-this-week",
        ],
    )
    def test_weekday_rules(self, rule, due, expected):
        assert next_due(rule, due) == expected

    @pytest.mark.parametrize("rule", ["day", "week", "monday"])
    def test_overflow_is_an_invalid_value(self, rule):
        with pytest.raises(InvalidModifierValueError):
            next_due(rule, date(9999, 12, 31))

    @pytest.mark.parametrize("rule", ["month", "fortnight", "", "0 days"])
    def test_unknown_rule(self, rule):
        with pytest.raises(InvalidModifierValueError):
            next_due(rule, date(2026, 3, 10))
