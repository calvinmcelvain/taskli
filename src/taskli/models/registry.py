"""Per-attribute domain and render metadata, collected into one table."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import cache
from typing import TYPE_CHECKING, Literal

from .. import clock
from .attributes import Operator, Priority, is_clear_token
from .dates import parse_due_date, parse_recurrence

if TYPE_CHECKING:
    from _typeshed import SupportsRichComparison

    from .items import TaskliItem

_Justify = Literal["default", "left", "center", "right", "full"]

MANUAL_SORT = "manual"

__all__ = [
    "ATTRIBUTES",
    "MANUAL_SORT",
    "Attribute",
    "RenderColumn",
    "filterable",
    "modifiable",
    "renderable",
    "sortable",
]


@dataclass(frozen=True)
class Attribute:
    name: str
    filter_operators: tuple[Operator, ...] = ()
    filter_default_operator: Operator | None = None
    sort_key: Callable[[TaskliItem], SupportsRichComparison] | None = None
    sort_descending: bool = False
    column_header: str | None = None
    column_justify: _Justify = "left"
    render_format: Callable[[TaskliItem], str] | None = None
    render_style: Callable[[TaskliItem], str | None] | None = None
    parse: Callable[[str], object] | None = None
    modifier_ops: frozenset[str] = frozenset()
    # each filter token is one OR-alternative, not a single operand.
    filter_alternatives: bool = False


@dataclass(frozen=True)
class RenderColumn:
    header: str
    justify: _Justify
    format: Callable[[TaskliItem], str]
    style: Callable[[TaskliItem], str | None] | None


def _due_render_style(item: TaskliItem) -> str | None:
    """Return the rich style for an item's due-date cell."""

    if item.due_date is None or item.done:
        return None
    due, now = item.due_date.date(), clock.today()
    if due < now:
        return "red"
    if due == now:
        return "yellow"

    return None


# insertion order is the render column order.
ATTRIBUTES: dict[str, Attribute] = {
    "id": Attribute(name="id"),
    "status": Attribute(name="status"),
    "text": Attribute(
        name="text",
        modifier_ops=frozenset({"edit"}),
    ),
    "description": Attribute(
        name="description",
        parse=lambda s: None if is_clear_token(s) else s,
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "priority": Attribute(
        name="priority",
        column_header="Priority",
        column_justify="left",
        render_format=lambda item: item.priority.label,
        render_style=lambda item: item.priority.color,
        filter_operators=(Operator.EQ,),
        filter_default_operator=Operator.EQ,
        sort_key=lambda item: item.priority.index,
        sort_descending=True,
        parse=lambda s: Priority[s.upper()],
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "tags": Attribute(
        name="tags",
        column_header="Tags",
        column_justify="left",
        render_format=lambda item: ", ".join(item.tags),
        filter_operators=(Operator.CONTAINS,),
        filter_default_operator=Operator.CONTAINS,
        sort_key=lambda item: (
            "".join(item.tags) == "",
            ",".join(sorted(item.tags)),
        ),
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "due_date": Attribute(
        name="due_date",
        column_header="Due",
        column_justify="left",
        render_format=lambda item: (
            item.due_date.date().isoformat() if item.due_date else ""
        ),
        render_style=_due_render_style,
        # the operators due_to_criteria emits. build_filter routes --due
        # through due_to_criteria, not the generic single-operator filter.
        filter_operators=(Operator.EQ, Operator.LT),
        filter_default_operator=Operator.EQ,
        filter_alternatives=True,
        sort_key=lambda item: (
            item.due_date is None,
            item.due_date or datetime.max,
        ),
        sort_descending=False,
        parse=parse_due_date,
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "start_date": Attribute(
        name="start_date",
        render_format=lambda item: (
            item.start_date.date().isoformat() if item.start_date else ""
        ),
        parse=parse_due_date,
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "recurrence": Attribute(
        name="recurrence",
        render_format=lambda item: (
            f"every {item.recurrence}" if item.recurrence else ""
        ),
        parse=parse_recurrence,
        modifier_ops=frozenset({"add", "edit"}),
    ),
    "created_at": Attribute(
        name="created_at",
        sort_key=lambda item: item.created_at,
    ),
    "color": Attribute(name="color"),
}


@cache
def sortable() -> dict[str, Attribute]:
    """Return the attributes that define a sort key, keyed by name."""

    return {name: attr for name, attr in ATTRIBUTES.items() if attr.sort_key}


@cache
def renderable() -> list[RenderColumn]:
    """Return the resolved table columns, in column order."""

    columns: list[RenderColumn] = []
    for attr in ATTRIBUTES.values():
        if attr.column_header is None or attr.render_format is None:
            continue
        columns.append(
            RenderColumn(
                attr.column_header,
                attr.column_justify,
                attr.render_format,
                attr.render_style,
            )
        )

    return columns


@cache
def filterable() -> dict[str, Attribute]:
    """Return the attributes that can be filtered, keyed by name."""

    return {
        name: attr
        for name, attr in ATTRIBUTES.items()
        if attr.filter_operators
    }


@cache
def modifiable(op: str) -> dict[str, Attribute]:
    """Return the attributes settable as an item modifier on ``op``."""

    return {
        name: attr
        for name, attr in ATTRIBUTES.items()
        if op in attr.modifier_ops
    }
