"""Run fixed CLI sessions and save the storage folder after every command."""

import argparse
import io
import os
import shlex
import shutil
import sys
import tempfile
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch

import taskli
from taskli.cli import main

REPO_DIR = Path(__file__).resolve().parent.parent
RESOURCES_DIR = REPO_DIR / "tests" / "resources"

FROZEN_NOW = datetime(2026, 3, 11, 9, 30)


class Step(NamedTuple):
    slug: str
    # what a user would type after `tk`.
    command: str
    exit_code: int = 0


# ids are numbered across every list, so each step depends on the ones before.
FRESH_STEPS = [
    Step("new-list", "groceries --new --color green"),
    # items 1 to 3.
    Step(
        "add-several",
        "groceries -a 'Oat milk' -a Sourdough -a 'Coffee beans'",
    ),
    # items 4 to 7.
    Step(
        "add-default-list",
        "-a 'Call the dentist' -p high --due 03-12-2026",
    ),
    Step(
        "add-all-modifiers",
        "work -a 'Ship v2 release' -p high --tag release --tag q1"
        " --due 03-20-2026 --start 03-10-2026 --desc 'Cut the branch first.'",
    ),
    Step("add-overdue", "work -a 'Submit timesheet' -p low --due 03-09-2026"),
    Step(
        "add-planned",
        "work -a 'Draft Q2 plan' --tag planning --start 04-01-2026",
    ),
    # items 8 and 9.
    Step(
        "add-nested-list",
        "work.meetings -a 'Review roadmap' -a 'Sync with design'",
    ),
    Step("add-subtask", "-a 'Write changelog' --under 5"),
    Step(
        "add-more-subtasks",
        "--under 5 -a 'Cut release branch' -a 'Tag the build'",
    ),
    Step(
        "add-deep-subtasks",
        "--under 5.1 -a 'Collect merged PRs' -a 'Thank contributors'",
    ),
    Step(
        "edit-fields",
        "-e 5 -t 'Ship v2.0 release' --add-tag launch --desc none"
        " --due 03-27-2026",
    ),
    Step("edit-two-lists", "-e 1 8 -p high --tag soon"),
    Step("edit-subtask", "-e 5.1.2 -p high"),
    Step("edit-nest", "-e 6 --under 7"),
    # "Tag the build" becomes item 10.
    Step("edit-unnest", "-e 5.3 --under ''"),
    Step("edit-nest-other-list", "-e 2 --under 8"),
    Step("done", "-d 5.1.1 1"),
    Step("in-progress", "-i 5.1 9"),
    Step("undone", "-u 1"),
    Step("mixed-status", "-d 10 -i 3 -u 9"),
    Step("done-with-missing-id", "-d 1 999", exit_code=1),
    Step("move-root", "-mv home 4"),
    # "Cut release branch" becomes item 11, and the copy is item 12.
    Step("move-subtask", "-mv home 5.2"),
    Step("copy", "--copy groceries 5"),
    Step("remove-root", "-rm 3"),
    Step("remove-subtask", "-rm 8.1"),
    Step("restore-both", "--restore 1 2"),
    # also swaps 5.1.1 and 5.1.2.
    Step("config-default-sort", "--config default_sort priority"),
    Step("config-prune-to-trash", "--config prune_to_trash true"),
    Step("config-default-list", "--config default_list work"),
    Step("color", "groceries --color teal"),
    # leaves a trash entry for the rename to update.
    Step("remove-before-rename", "-rm 9"),
    Step("rename-with-sublist", "work --rename office"),
    Step("undo-rename", "--undo"),
    Step("rename-again", "work --rename office"),
    Step("rename-to-missing-parent", "home --rename family.home"),
    Step("new-nested-list", "projects.garden --new"),
    # items 13 and 14.
    Step(
        "add-before-delete",
        "projects.garden -a 'Order seeds' -a 'Build raised bed'",
    ),
    Step("add-subtask-before-delete", "-a 'Measure the plot' --under 14"),
    Step("delete", "projects --delete"),
    Step("add-after-delete", "-a 'Plan the retro'"),
    Step("undo-add", "--undo"),
    Step("undo-delete", "--undo"),
    Step("remove-again", "-rm 13"),
    Step("undo-remove", "--undo"),
    # items 15 and 16.
    Step("add-after-undo", "-a 'Plan the retro' -a 'Book the room'"),
    Step("done-before-prune", "-d 16"),
    Step("prune-list", "groceries --prune"),
    Step("prune-all", "--prune --all"),
    # a subtask, then the item removed before its list was renamed.
    Step("restore-after-prune", "--restore 1 5"),
    Step("config-auto-prune", "--config auto_prune true"),
    Step("done-before-view", "-d 15"),
    Step("view-prunes", "office"),
    Step("undo-viewed-prune", "--undo"),
    Step("config-prune-for-good", "--config prune_to_trash false"),
    Step("prune-for-good", "office --prune"),
    Step("add-last", "office.meetings -a 'Agree on dates'"),
]

LEGACY_SEEDS = {
    ".taskli.json": "config_v0_legacy.json",
    "inbox.json": "list_v1.json",
    "work.json": "list_v1.json",
    "home.json": "list_v0_legacy.json",
    ".trash.json": "trash_v1.json",
}

LEGACY_STEPS = [
    Step("legacy-migrate", "--migrate"),
    Step("legacy-migrate-again", "--migrate"),
    Step("legacy-add", "-a 'Water the plants'"),
    # the other entry is old enough to expire here.
    Step("legacy-restore", "--restore 2"),
    Step("legacy-undo", "--undo"),
]


def run(step: Step, storage_dir: Path, now: datetime) -> None:
    """Run a step's command, exiting if it returns an unexpected code."""

    output = io.StringIO()
    with (
        patch.dict(os.environ, {"TASKLI_PATH": str(storage_dir)}),
        patch("taskli.clock.now", return_value=now),
        patch("builtins.input", return_value="y"),
        redirect_stdout(output),
        redirect_stderr(output),
    ):
        exit_code = main(shlex.split(step.command))

    if exit_code != step.exit_code:
        sys.exit(
            f"step '{step.slug}' (tk {step.command}) returned {exit_code}, "
            f"expected {step.exit_code}:\n{output.getvalue()}"
        )

    return None


def record(out_dir: Path) -> int:
    """Run both sessions, returning how many steps were saved."""

    count = 0
    for seeds, steps in (({}, FRESH_STEPS), (LEGACY_SEEDS, LEGACY_STEPS)):
        with tempfile.TemporaryDirectory() as tmp:
            storage_dir = Path(tmp)
            for name, resource in seeds.items():
                shutil.copyfile(RESOURCES_DIR / resource, storage_dir / name)

            for step in steps:
                count += 1

                # the trash finds a parent by its creation time, so no two
                # commands may share one.
                run(step, storage_dir, FROZEN_NOW + timedelta(minutes=count))
                shutil.copytree(
                    storage_dir,
                    out_dir / f"{count:02d}-{step.slug}",
                    copy_function=shutil.copyfile,
                )

    return count


def parse_out_dir() -> Path:
    """Read OUT_DIR, rejecting one in use or code from another checkout."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "out_dir",
        type=Path,
        metavar="OUT_DIR",
        help="A new or empty folder to write one subfolder per step to.",
    )
    out_dir: Path = parser.parse_args().out_dir
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        parser.error(f"'{out_dir}' already exists and isn't an empty folder.")

    # an editable install always points at one checkout, so from another one
    # this would record the wrong code.
    src_dir = Path(taskli.__file__).resolve().parent.parent
    if src_dir != REPO_DIR / "src":
        parser.error(
            f"taskli was imported from '{src_dir}'; "
            f"set PYTHONPATH to '{REPO_DIR / 'src'}'."
        )

    return out_dir


if __name__ == "__main__":
    target = parse_out_dir()
    print(f"wrote {record(target)} steps to '{target}'.")
