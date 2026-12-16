"""Filter, criterion, and sort value objects for querying items."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING

from .. import clock
from ..exceptions import InvalidConfigValueError, InvalidModifierValueError
from . import registry
from .attributes import Operator
from .dates import midnight, parse_agenda_window, parse_due_date

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from _typeshed import SupportsRichComparison

    from .items import TaskliItem

__all__ = [
    "Criterion",
    "Filter",
    "Sort",
    "agenda_criteria",
    "agenda_end",
    "build_filter",
    "combine_filters",
    "due_to_criteria",
    "planned_criteria",
]


@dataclass(frozen=True)
class Criterion:
    attr_key: str
    operator: Operator
    operand: object

    def matches(self, item: TaskliItem) -> bool:
        """Whether ``item``'s ``attr_key`` value satisfies the operand."""

        value = getattr(item, self.attr_key)

        return self.operator.compare(value, self.operand)


@dataclass(frozen=True)
class Filter:
    criteria: tuple[Criterion, ...] = ()
    any_of: tuple[tuple[Criterion, ...], ...] = ()

    @property
    def active(self) -> bool:
        """Whether this filter carries any criteria or OR-groups."""

        return bool(self.criteria or self.any_of)

    def matches(self, item: TaskliItem) -> bool:
        """Whether ``item`` meets every criterion and some OR-group, if any."""

        if not all(c.matches(item) for c in self.criteria):
            return False

        return not self.any_of or any(
            all(c.matches(item) for c in group) for group in self.any_of
        )


@dataclass(frozen=True)
class Sort:
    attr_key: str
    descending: bool = False

    def __post_init__(self) -> None:
        """Reject an ``attr_key`` that names no known sort mode."""

        if self.attr_key not in registry.sortable():
            raise InvalidConfigValueError(
                f"'{self.attr_key}' is not a valid sort key."
            )

    def key(self, item: TaskliItem) -> SupportsRichComparison:
        """Return ``item``'s sort key under this sort mode."""

        sort_key = registry.ATTRIBUTES[self.attr_key].sort_key
        assert sort_key is not None  # guaranteed by __post_init__.

        return sort_key(item)

    @classmethod
    def from_default_sort(cls, value: str) -> Sort | None:
        """Build a ``Sort`` in its default direction, None for manual."""

        if value == registry.MANUAL_SORT:
            return None
        attr = registry.sortable().get(value)
        if attr is None:
            raise InvalidConfigValueError(
                f"'{value}' is not a valid sort key."
            )

        return cls(value, descending=attr.sort_descending)


def due_to_criteria(raw: str) -> tuple[Criterion, ...]:
    """Build the criteria for a ``--due`` day, ``overdue``, or ``none``."""

    if raw.strip().casefold() == "overdue":
        return (
            Criterion("due_date", Operator.LT, midnight(clock.today())),
            Criterion("done", Operator.EQ, False),
        )

    if raw.strip().casefold() == "none":
        return (
            Criterion("due_date", Operator.EQ, None),
            Criterion("done", Operator.EQ, False),
        )

    due = parse_due_date(raw)
    if due is None:
        raise InvalidModifierValueError("a --due filter needs a value.")

    # parse_due_date midnight-normalizes its result, so this exact-datetime
    # match agrees with _due_render_style's calendar-day comparison.
    return (Criterion("due_date", Operator.EQ, due),)


def build_filter(values: Mapping[str, Sequence[str]]) -> Filter:
    """Build a filter from the raw tokens given per filterable attribute."""

    criteria: list[Criterion] = []
    any_of: tuple[tuple[Criterion, ...], ...] = ()
    filterable = registry.filterable()
    # a Filter has one any_of, so only one attribute can fill it.
    assert (
        sum(attr.filter_alternatives for attr in filterable.values()) <= 1
    ), "only one attribute can set filter_alternatives."
    for name, attr in filterable.items():
        tokens = values.get(name, ())
        if not tokens:
            continue
        if attr.filter_alternatives:
            any_of = tuple(due_to_criteria(token) for token in tokens)
            continue

        operator = attr.filter_default_operator

        assert operator is not None  # filterable() entries set it.

        # a filter takes one value per attribute, so only the first counts.
        try:
            operand = attr.parse(tokens[0]) if attr.parse else tokens[0]
        except (KeyError, ValueError) as error:
            raise InvalidModifierValueError(
                f"invalid value for '{name}': {tokens[0]!r}."
            ) from error
        criteria.append(Criterion(name, operator, operand))

    return Filter(tuple(criteria), any_of=any_of)


def combine_filters(first: Filter | None, second: Filter | None) -> Filter:
    """Return a filter that an item has to pass both of."""

    filters = [f for f in (first, second) if f is not None]
    criteria = tuple(c for f in filters for c in f.criteria)
    groups: tuple[tuple[Criterion, ...], ...] = ()
    for f in filters:
        if not f.any_of:
            continue
        # each filter needs one of its groups, so pair every group of one
        # with every group of the other.
        groups = (
            tuple(a + b for a in groups for b in f.any_of)
            if groups
            else f.any_of
        )

    return Filter(criteria, any_of=groups)


def agenda_end(window: str) -> date | None:
    """Return an ``--agenda`` window's last day, or None for ``overdue``."""

    keyword = parse_agenda_window(window)
    if keyword == "overdue":
        return None

    days = (
        0 if keyword == "today" else 7 if keyword == "week" else int(keyword)
    )

    return clock.today() + timedelta(days=days)


def agenda_criteria(
    window: str, *, include_overdue: bool
) -> tuple[Criterion, ...]:
    """Build the criteria for not-done items due in an ``--agenda`` window."""

    last = agenda_end(window)
    if last is None:
        return due_to_criteria("overdue")

    # with include_overdue the window takes in past-due items too, so only
    # its upper bound applies.
    lower = (
        ()
        if include_overdue
        else (Criterion("due_date", Operator.GTE, midnight(clock.today())),)
    )
    return (
        *lower,
        Criterion("due_date", Operator.LT, midnight(last + timedelta(days=1))),
        Criterion("done", Operator.EQ, False),
    )


def planned_criteria() -> tuple[Criterion, ...]:
    """Build the criteria for not-done items starting today or later."""

    # only the lower bound: a caller drops subtrees starting past its window.
    return (
        Criterion("start_date", Operator.GTE, midnight(clock.today())),
        Criterion("done", Operator.EQ, False),
    )
