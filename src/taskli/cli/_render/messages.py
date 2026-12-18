"""One-line status, error, and hint messages."""

from rich.text import Text

from ...models.items import short_title
from .console import print_err, print_out


def render_message(message: str) -> None:
    """Print a plain status message."""

    print_out(Text(message))

    return None


def render_change(
    action: str,
    item_id: str,
    text: str,
    list_name: str,
    notes: tuple[str, ...] = (),
) -> None:
    """Print a confirmation of a change, with its notes as branches."""

    print_out(
        Text.assemble(
            ("✓", "bold green"),
            " ",
            (action, "bold"),
            " ",
            (f"#{item_id}", "cyan"),
            f" {short_title(text)} ",
            (f"({list_name})", "dim"),
        )
    )
    for position, note in enumerate(notes, start=1):
        connector = "└── " if position == len(notes) else "├── "
        print_out(Text.assemble((connector, "dim"), note))

    return None


def render_value(value: str) -> None:
    """Print a raw value verbatim, without markup or line wrapping."""

    print_out(Text(value), highlight=False, soft_wrap=True)

    return None


def render_error(message: str) -> None:
    """Print an error message in red to stderr."""

    print_err(Text.assemble(("error:", "bold red"), f" {message}"))

    return None


def render_warning(message: str) -> None:
    """Print a non-fatal warning message in yellow."""

    print_out(Text.assemble(("warning:", "bold yellow"), f" {message}"))

    return None


def render_reminder(overdue: int, due_today: int) -> None:
    """Print a due/overdue reminder banner to stderr."""

    parts: list[str] = []
    if overdue:
        parts.append(f"{overdue} overdue")
    if due_today:
        parts.append(f"{due_today} due today")
    message = ", ".join(parts)

    print_err(Text.assemble(("⚠", "bold yellow"), f"  {message}"))

    return None


def render_hidden(count: int) -> None:
    """Print a dim hint that a view left planned tasks out."""

    noun, pronoun = ("task", "it") if count == 1 else ("tasks", "them")
    print_out(
        Text(
            f"{count} planned {noun} hidden (--planned shows {pronoun}).",
            style="dim",
        )
    )

    return None
