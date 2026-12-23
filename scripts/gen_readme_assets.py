"""Regenerate the README's SVG screenshots from the real CLI and TUI."""

import asyncio
import io
import os
import re
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import ExitStack, contextmanager
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from rich.console import Console
from rich.text import Text
from rich.tree import Tree

from taskli.cli import main
from taskli.cli._render import console as render_console
from taskli.tui.app import TaskliApp
from taskli.tui.state import ViewSpec

ASSETS_DIR = Path(__file__).resolve().parent.parent / "docs" / "assets"

# every screenshot of a kind has the same size.
COLS = 80
CLI_ROWS = 18
# the Tasks footer is cut off below this width.
TUI_COLS = 84
TUI_ROWS = 30

# a wednesday, so "friday" and "monday" resolve to stable dates.
FROZEN_NOW = datetime(2026, 3, 11, 9, 30)

# an argv run at FROZEN_NOW, or at the time paired with it.
type Step = list[str] | tuple[datetime, list[str]]

# the ids typed in docs/assets/*.tape depend on the items added here.
DEMO_SETUP: list[Step] = [
    ["--config", "show_reminders", "false"],
    ["work", "--new", "--color", "blue"],
    ["groceries", "--new", "--color", "green"],
    ["groceries", "-a", "Oat milk", "-a", "Sourdough", "-a", "Coffee beans"],
    ["inbox", "-a", "Call the dentist", "-p", "high", "--due", "tomorrow"],
    ["inbox", "-a", "Pick up dry cleaning", "--due", "today"],
    [
        "work",
        "-a",
        "Ship v2 release",
        "-p",
        "high",
        "--due",
        "03-09-2026",
        "--desc",
        "Cut the branch, tag the build, then announce in #general.",
    ],
    # ids are numbered across every list, so "Ship v2 release" is item 6.
    ["-a", "Write changelog", "--under", "6"],
    ["-a", "Cut release branch", "--under", "6"],
    ["-a", "Tag the build", "--under", "6", "--due", "today"],
    ["work", "-a", "Submit timesheet", "-p", "low", "--due", "friday"],
    ["work", "-a", "Draft Q2 plan", "--tag", "planning", "--due", "2 weeks"],
    ["-d", "6.1"],
    ["-i", "6.2"],
    ["work.meetings", "-a", "Review roadmap", "--due", "tomorrow"],
    [
        "work.meetings",
        "-a",
        "Sync with design",
        "-p",
        "high",
        "--tag",
        "urgent",
    ],
    # completion history, last so the ids above don't move.
    (
        datetime(2026, 3, 5, 17, 0),
        ["home", "-a", "Pay the power bill", "--tag", "errand"],
    ),
    (datetime(2026, 3, 5, 17, 5), ["-d", "11"]),
    (datetime(2026, 3, 6, 12, 0), ["inbox", "-a", "Renew library card"]),
    (datetime(2026, 3, 6, 12, 5), ["-d", "12"]),
    (datetime(2026, 3, 9, 8, 0), ["groceries", "-a", "Eggs"]),
    (datetime(2026, 3, 9, 8, 5), ["-d", "13"]),
    (
        datetime(2026, 3, 9, 18, 0),
        ["home", "-a", "Water the plants", "--tag", "chore"],
    ),
    (datetime(2026, 3, 9, 18, 5), ["-d", "14"]),
    (
        datetime(2026, 3, 10, 10, 0),
        ["inbox", "-a", "Return the parcel", "--tag", "errand"],
    ),
    (datetime(2026, 3, 10, 10, 5), ["-d", "15"]),
]


def make_console(width: int) -> Console:
    """Build a recording, truecolor console that prints nowhere."""

    return Console(
        file=io.StringIO(),
        record=True,
        force_terminal=True,
        color_system="truecolor",
        width=width,
    )


def command_line(argv: list[str]) -> str:
    """Render an argv as the ``tk ...`` line a user would type."""

    parts = [f'"{arg}"' if " " in arg or not arg else arg for arg in argv]

    return " ".join(["tk", *parts])


def run(argv: list[str], console: Console) -> int:
    """Run the CLI in-process with all output routed to ``console``."""

    with ExitStack() as stack:
        stack.enter_context(patch.object(render_console, "_console", console))
        stack.enter_context(
            patch.object(render_console, "_err_console", console)
        )
        return main(argv)


def seed(setup: Sequence[Step]) -> None:
    """Run ``setup`` against ``TASKLI_PATH``, each step at its own time."""

    for step in setup:
        now, argv = step if isinstance(step, tuple) else (FROZEN_NOW, step)
        with patch("taskli.clock.now", return_value=now):
            code = run(argv, make_console(COLS))
        # output is discarded, so a failed step would otherwise go unseen.
        if code:
            raise RuntimeError(f"setup step failed: {command_line(argv)}")

    return None


@contextmanager
def storage(setup: Sequence[Step]) -> Iterator[None]:
    """Provide a fresh storage dir and frozen clock, seeded by ``setup``."""

    with ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory())
        stack.enter_context(patch.dict(os.environ, {"TASKLI_PATH": tmp}))
        seed(setup)
        stack.enter_context(patch("taskli.clock.now", return_value=FROZEN_NOW))
        yield


def save(name: str, console: Console, title: str) -> None:
    """Pad the output to ``CLI_ROWS`` lines and save it as ``name``.svg."""

    rows = len(console.export_text(clear=False).splitlines())
    if rows > CLI_ROWS:
        raise ValueError(f"{name}: {rows} rows > {CLI_ROWS}")
    for _ in range(CLI_ROWS - rows):
        console.print()
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    console.save_svg(
        str(ASSETS_DIR / f"{name}.svg"), title=title, unique_id=name
    )

    return None


def shot(name: str, commands: list[list[str]]) -> None:
    """Run ``commands`` and save the recorded output as ``name``.svg."""

    console = make_console(COLS)
    echo = len(commands) > 1
    for index, argv in enumerate(commands):
        if echo:
            if index:
                console.print()
            prompt = Text.assemble(
                ("$ ", "bold green"), (command_line(argv), "bold")
            )
            console.print(prompt)
        run(argv, console)

    save(name, console, "taskli" if echo else command_line(commands[0]))

    return None


def model_shot() -> None:
    """Save an annotated tree of lists, ids, and sublists as model.svg."""

    def entry(name: str, note: str = "", style: str = "") -> Text:
        return Text.assemble((name, style), "   ", (note, "dim italic"))

    tree = Tree(entry("work", "a list", "bold blue"))
    item = tree.add(entry("#6 Ship v2 release", "global id: never renumbered"))
    item.add(entry("6.1 Write changelog", "position under its parent"))
    item.add(entry("6.2 Cut release branch"))
    tree.add(entry("#7 Submit timesheet"))
    sublist = tree.add(
        entry("work.meetings", "sublist, up to 2 levels", "bold blue")
    )
    sublist.add(entry("#9 Review roadmap"))

    console = make_console(COLS)
    console.print(tree)
    save("model", console, "the model")

    return None


async def tui_shot(name: str, tab_presses: int) -> None:
    """Save the TUI after ``tab_presses`` tab switches as ``name``.svg."""

    app = TaskliApp("work", lambda view: ViewSpec("list", list_name=view))
    # a tab underline caught mid-slide would differ between runs.
    app.animation_level = "none"
    async with app.run_test(size=(TUI_COLS, TUI_ROWS)) as pilot:
        for key in [None, *["shift+tab"] * tab_presses]:
            if key is not None:
                await pilot.press(key)
            await pilot.pause()
            await app.workers.wait_for_complete()
            await pilot.pause()
        svg = app.export_screenshot()

    ASSETS_DIR.mkdir(parents=True, exist_ok=True)
    # textual derives the id from the content; a fixed one keeps diffs small.
    (ASSETS_DIR / f"{name}.svg").write_text(
        re.sub(r"terminal-\d+", name, svg), encoding="utf-8"
    )

    return None


def generate() -> None:
    """Write every README screenshot to ``docs/assets``."""

    with storage([]):
        shot(
            "quickstart",
            [
                ["-a", "Buy oat milk"],
                ["work", "-a", "Ship v2", "-p", "high", "--due", "friday"],
                ["work", "-a", "Write docs"],
                ["work", "--all"],
            ],
        )

    model_shot()

    states_setup: list[Step] = [
        ["work", "-a", "Draft spec", "-a", "Review PR", "-a", "Fix typo"]
    ]
    with storage(states_setup):
        shot("states", [["-i", "2"], ["-d", "3"], ["work"]])

    with storage(states_setup):
        shot("undo", [["-rm", "2"], ["--trash"], ["--undo"]])

    planned_setup: list[Step] = [
        ["--config", "show_reminders", "false"],
        ["home", "-a", "Fix the faucet", "--due", "tomorrow"],
    ]
    with storage(planned_setup):
        shot(
            "planned",
            [
                [
                    "home",
                    "-a",
                    "Renew passport",
                    "--start",
                    "monday",
                    "--due",
                    "2 weeks",
                ],
                ["--agenda"],
            ],
        )

    with storage(DEMO_SETUP):
        shot("hero", [["work", "--all"]])
        shot("agenda", [["--agenda"]])
        shot("filter", [["work", "--all", "-p", "high"]])
        shot("details", [["-D", "6"]])
        shot("lists", [["--lists"]])
        asyncio.run(tui_shot("tui_tasks", 0))
        asyncio.run(tui_shot("tui_agenda", 1))
        asyncio.run(tui_shot("tui_done", 2))

    return None


if __name__ == "__main__":
    generate()
