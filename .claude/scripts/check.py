#!/usr/bin/env python3
"""Run the check steps and track whether they are fresh."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
CLAUDE_DIR = ROOT / ".claude"
MARKER = CLAUDE_DIR / ".last-check"
STEPS = ("format_cmd", "lint_cmd", "test_cmd")


def load_config() -> dict[str, Any]:
    """Read project.json."""
    return json.loads((CLAUDE_DIR / "project.json").read_text())


def tracked_files(config: dict[str, Any]) -> list[str]:
    """List the find_expr files (NUL-separated output), sorted by path."""
    find_expr = config.get("find_expr", "")
    # An empty file set would hash to a constant and mark anything fresh.
    if not find_expr:
        sys.exit("find_expr is not set in .claude/project.json")
    found = subprocess.run(find_expr, shell=True, capture_output=True)
    if found.returncode:
        sys.exit(f"find_expr failed: {found.stderr.decode().strip()}")
    paths = (p.decode() for p in found.stdout.split(b"\0") if p)
    return sorted(paths)


def freshness_hash(config: dict[str, Any]) -> str:
    """Hash the content of every tracked file."""
    digest = hashlib.sha256()
    for path in tracked_files(config):
        file_hash = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        digest.update(f"{file_hash} {path}\n".encode())
    return digest.hexdigest()


def base_branch() -> str:
    """Name the default branch of origin, or main."""
    result = subprocess.run(
        ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"],
        capture_output=True,
        text=True,
    )
    name = result.stdout.strip()
    if result.returncode or not name:
        return "main"
    return name.removeprefix("origin/")


def cmd_run(config: dict[str, Any]) -> int:
    """Run each step, and record the hash when all pass."""
    MARKER.unlink(missing_ok=True)
    for step in STEPS:
        command = config.get(step, "")
        if not command:
            print(f"skipped {step}: not set", file=sys.stderr)
            continue
        code = subprocess.run(command, shell=True).returncode
        if code:
            print(f"check failed at {step}: {command}", file=sys.stderr)
            return code
    # Hash after the steps, because the formatter edits files.
    current = freshness_hash(config)
    MARKER.write_text(current + "\n")
    print(current)
    return 0


def cmd_hash(config: dict[str, Any]) -> int:
    """Print the freshness hash."""
    print(freshness_hash(config))
    return 0


def cmd_stale(config: dict[str, Any]) -> int:
    """Exit 0 only when the last check matches the current files."""
    if not MARKER.exists():
        print("missing", file=sys.stderr)
        return 1
    if MARKER.read_text().strip() != freshness_hash(config):
        print("stale", file=sys.stderr)
        return 1
    return 0


def git(*args: str) -> subprocess.CompletedProcess[str]:
    """Run git and capture text output."""
    return subprocess.run(["git", *args], capture_output=True, text=True)


def cmd_diff(config: dict[str, Any]) -> int:
    """Print the diff from the merge base, including untracked files."""
    files = tracked_files(config)
    if not files:
        return 0
    # Directories, not files, so deleted files still show in the diff.
    paths = sorted({f.split("/")[0] for f in files})
    base = git("merge-base", f"origin/{base_branch()}", "HEAD")
    if base.returncode:
        print(base.stderr.strip(), file=sys.stderr)
        return base.returncode
    diff = git("diff", base.stdout.strip(), "--", *paths)
    if diff.returncode:
        print(diff.stderr.strip(), file=sys.stderr)
        return diff.returncode
    print(diff.stdout, end="")
    listed = git("ls-files", "--others", "--exclude-standard", "--", *paths)
    if listed.returncode:
        print(listed.stderr.strip(), file=sys.stderr)
        return listed.returncode
    for path in filter(None, listed.stdout.split("\n")):
        # --no-index exits 1 when the files differ, which is expected here.
        added = git("diff", "--no-index", "--", "/dev/null", path)
        if added.returncode > 1:
            print(added.stderr.strip(), file=sys.stderr)
            return added.returncode
        print(added.stdout, end="")
    return 0


COMMANDS = {
    "run": cmd_run,
    "hash": cmd_hash,
    "stale": cmd_stale,
    "diff": cmd_diff,
}


def main() -> int:
    """Parse the subcommand and dispatch it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=sorted(COMMANDS))
    args = parser.parse_args()
    # find_expr and the step commands are relative to the repo root.
    os.chdir(ROOT)
    return COMMANDS[args.command](load_config())


if __name__ == "__main__":
    sys.exit(main())
