"""Textual content for the markers and colors that ``models`` defines."""

from collections.abc import Sequence
from typing import NamedTuple

from rich.segment import Segment
from rich.style import Style as RichStyle
from rich.table import Table
from rich.text import Text
from textual.content import Content
from textual.strip import Strip
from textual.style import Style

from .. import clock
from ..models import registry
from ..models.attributes import Color, Priority, Status
from ..models.items import TaskliItem

# `models` styles are rich style strings, which Textual's `Style.parse` reads
# as they are.

_MAX_TAGS_WIDTH = 24
# the "Priority" header is wider than any priority.
PRIORITY_WIDTH = 8
DUE_WIDTH = 10


class Cell(NamedTuple):
    content: Content
    width: int


def rich_text(content: Content) -> Text:
    """Convert content to rich ``Text``, for tree labels and outline rows."""

    text = Text(content.plain)
    for start, end, style in content.spans:
        parsed = style if isinstance(style, Style) else Style.parse(style)
        text.stylize(parsed.rich_style, start, end)

    return text


def outline_row(
    guides: str,
    arrow: str,
    label: Content,
    *,
    hang: int,
    toggle: bool,
    before: Sequence[Cell] = (),
    after: Sequence[Cell] = (),
) -> Table:
    """Return an outline row whose wrapped lines hang under the label.

    Parameters
    ----------
    hang : int
        How many characters of the label stay left of the wrapped lines.
    toggle : bool
        Whether a click on the arrow opens or closes the row.
    before : Sequence[Cell]
        Fixed-width cells left of the label.
    after : Sequence[Cell]
        Fixed-width cells that line up on the right.

    Returns
    -------
    Table
        A grid as wide as the row, where the label's column takes the slack.
    """

    text = rich_text(label)
    lead = Text.assemble(
        (guides, "dim"),
        (arrow, RichStyle(meta={"toggle": True}) if toggle else ""),
        text[:hang],
    )

    return _grid(before, lead, text[hang:], after)


def header_row(
    title: str, before: Sequence[Cell], after: Sequence[Cell]
) -> Table:
    """Return the column names, laid out as an outline row is."""

    text = Text(title, no_wrap=True, overflow="crop")

    return _grid(before, Text(), text, after)


def _grid(
    before: Sequence[Cell], lead: Text, text: Text, after: Sequence[Cell]
) -> Table:
    """Lay out a row's columns, two spaces around each fixed cell."""

    row = Table.grid(expand=True)
    parts: list[Text] = []
    for cell in before:
        row.add_column(width=cell.width, overflow="fold")
        row.add_column(width=2)
        parts.extend([rich_text(cell.content), Text()])
    # a zero-width column would still take a space.
    if lead:
        row.add_column(width=lead.cell_len, no_wrap=True)
        parts.append(lead)
    row.add_column(ratio=1, overflow="fold")
    parts.append(text)
    for cell in after:
        row.add_column(width=2)
        row.add_column(width=cell.width, overflow="fold")
        parts.extend([Text(), rich_text(cell.content)])
    row.add_row(*parts)

    return row


def overlay(strip: Strip, style: RichStyle) -> Strip:
    """Return a strip with a style applied over its own colors."""

    return Strip(
        Segment.apply_style(strip, post_style=style), strip.cell_length
    )


def list_label(
    name: str, color: Color | None, *, bold: bool = False
) -> Content:
    """Return a list name in the list's color."""

    styles = ["bold"] if bold else []
    if color is not None:
        styles.append(color.value)

    return Content.styled(name, " ".join(styles))


def marker(status: Status) -> Content:
    """Return a status marker in its style."""

    return Content.styled(status.marker, status.marker_style)


def attribute_text(name: str, item: TaskliItem) -> Content:
    """Return an attribute as the registry formats and styles it."""

    attribute = registry.ATTRIBUTES[name]
    if attribute.render_format is None:
        return Content("")
    style = (
        attribute.render_style(item)
        if attribute.render_style is not None
        else None
    )

    return Content.styled(attribute.render_format(item), style or "")


def detail_headers() -> tuple[Cell, Cell]:
    """Return the header cells over the priority and due columns."""

    priority, due = (
        Content(registry.ATTRIBUTES[name].column_header or "")
        for name in ("priority", "due_date")
    )

    return Cell(priority, PRIORITY_WIDTH), Cell(due, DUE_WIDTH)


def priority_cell(item: TaskliItem) -> Cell:
    """Return a task's priority, dimmed when medium or done."""

    dim = item.done or item.priority is Priority.MEDIUM
    style = "dim" if dim else item.priority.color

    return Cell(Content.styled(item.priority.label, style), PRIORITY_WIDTH)


def due_cell(item: TaskliItem) -> Cell:
    """Return a task's due date, dimmed when done."""

    due = attribute_text("due_date", item)

    return Cell(due.stylize("dim") if item.done else due, DUE_WIDTH)


def item_lead(item: TaskliItem, *, gutter: str = "") -> Content:
    """Return what comes before a task's text: gutter, marker, and id."""

    return Content.assemble(
        gutter,
        marker(item.status),
        " ",
        (f"{item.id}. ", "dim" if item.done else ""),
    )


def item_label(
    item: TaskliItem,
    *,
    gutter: str = "",
    detail: bool = True,
    context: bool = False,
    found_in_description: bool = False,
) -> Content:
    """Return a task's row: marker, id, text, then its flags and tags.

    Parameters
    ----------
    context : bool
        Whether to dim a parent shown only to place a match under it.
    found_in_description : bool
        Whether to highlight the description flag.
    """

    dim = "dim strike" if item.done else "dim" if context else ""
    lead = item_lead(item, gutter=gutter)
    parts: list[str | Content | tuple[str, str]] = [
        lead.stylize("dim") if context else lead,
        (item.text, dim),
    ]
    if not detail:
        return Content.assemble(*parts)

    for flag, present in (("¶", item.description), ("↻", item.recurrence)):
        if not present:
            continue
        if flag == "¶" and found_in_description:
            # reverse video still shows under the cursor row's colors.
            parts.extend([" ", (flag, "reverse")])
        else:
            parts.append((f" {flag}", dim or "dim"))
    tags = " ".join(f"#{tag}" for tag in item.tags)
    if tags and len(tags) <= _MAX_TAGS_WIDTH:
        parts.append((f" {tags}", "dim"))
    if item.starts_after(clock.today()):
        start = attribute_text("start_date", item).plain
        parts.append((f" (starts {start})", "dim"))

    return Content.assemble(*parts)
