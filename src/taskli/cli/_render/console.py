"""The rich consoles and the only functions that print to them."""

from rich.console import Console, RenderableType

_console = Console()
_err_console = Console(stderr=True)


def print_out(
    content: RenderableType,
    *,
    highlight: bool | None = None,
    soft_wrap: bool | None = None,
) -> None:
    """Print a renderable to stdout."""

    _console.print(content, highlight=highlight, soft_wrap=soft_wrap)

    return None


def print_err(content: RenderableType) -> None:
    """Print a renderable to stderr."""

    _err_console.print(content)

    return None
