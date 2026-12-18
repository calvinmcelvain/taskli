"""Textual content for the markers and colors that ``models`` defines."""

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


def rich_text(content: Content) -> Text:
    """Convert content to rich ``Text``, for tree labels and outline rows."""

    text = Text(content.plain)
    for start, end, style in content.spans:
        parsed = style if isinstance(style, Style) else Style.parse(style)
        text.stylize(parsed.rich_style, start, end)

    return text


def outline_row(
    guides: str, arrow: str, label: Content, *, hang: int, toggle: bool
) -> Table:
    """Return an outline row whose wrapped lines hang under the label.

    Parameters
    ----------
    hang : int
        How many characters of the label stay left of the wrapped lines.
    toggle : bool
        Whether a click on the arrow opens or closes the row.

    Returns
    -------
    Table
        A two-column grid: the lead-in, then the text that wraps.
    """

    text = rich_text(label)
    lead = Text.assemble(
        (guides, "dim"),
        (arrow, RichStyle(meta={"toggle": True}) if toggle else ""),
        text[:hang],
    )
    row = Table.grid()
    row.add_column(width=lead.cell_len, no_wrap=True)
    row.add_column(overflow="fold")
    row.add_row(lead, text[hang:])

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


def item_lead(item: TaskliItem, *, gutter: str = "") -> Content:
    """Return what comes before a task's text: gutter, marker, and id."""

    return Content.assemble(
        gutter,
        marker(item.status),
        " ",
        (f"{item.id}. ", "dim" if item.done else ""),
    )


def item_label(
    item: TaskliItem, *, gutter: str = "", detail: bool = True
) -> Content:
    """Return a task's row: marker, id, text, then its priority and dates."""

    dim = "dim strike" if item.done else ""
    parts: list[str | Content | tuple[str, str]] = [
        item_lead(item, gutter=gutter),
        (item.text, dim),
    ]
    if not detail:
        return Content.assemble(*parts)

    for flag, present in (("¶", item.description), ("↻", item.recurrence)):
        if present:
            parts.append((f" {flag}", dim or "dim"))
    if item.priority is not Priority.MEDIUM:
        parts.append(
            (
                f" !{item.priority.label}",
                "dim" if item.done else item.priority.color,
            )
        )
    if item.due_date is not None:
        due = attribute_text("due_date", item)
        parts.extend([" ", due if not item.done else due.stylize("dim")])
    tags = " ".join(f"#{tag}" for tag in item.tags)
    if tags and len(tags) <= _MAX_TAGS_WIDTH:
        parts.append((f" {tags}", "dim"))
    if item.starts_after(clock.today()):
        start = attribute_text("start_date", item).plain
        parts.append((f" (starts {start})", "dim"))

    return Content.assemble(*parts)
