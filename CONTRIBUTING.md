# Contributing to taskli

Thanks for helping out. Please open (or comment on) an issue before sending a
change so the work is tracked.

## Setup

Requires Python 3.12+ and [`uv`](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/calvinmcelvain/taskli.git
cd taskli

uv sync                        # creates .venv with the dev dependency group
source .venv/bin/activate      # Git Bash on Windows: source .venv/Scripts/activate
```

To use your checkout as the global `tk` command:

```bash
uv tool install . --force      # or: pipx install . --force
```

## Checks

CI (Python 3.12) runs all of these; run them before pushing:

```bash
ruff check .
lint-imports                   # checks which modules may import which
black --check --line-length 79 .
isort --check-only .
mypy src tests
pytest -q                      # CI also enforces 95% coverage
```

Drop `--check` / `--check-only` to auto-fix formatting.

> [!TIP]
> If rich-output tests fail oddly, make sure `FORCE_COLOR` isn't set in your
> shell: `env -u FORCE_COLOR pytest -q`.

## Layout

- `src/taskli/`: the package. Dependencies flow one way,
  `cli` → `commands` → `workspace` → `storage` → `models/` →
  `exceptions`; see
  [`ARCHITECTURE.md`](.claude/ARCHITECTURE.md) for the rules.
- `tests/unit/` mirrors `src/taskli/`. Tests that touch storage use the
  `taskli_env` fixture, which points `TASKLI_PATH` at a temp directory, so
  they never read or write your real `~/.taskli`.
- `completions/` holds generated shell-completion scripts and is guarded by
  `tests/test_completions.py`; see [`completions/README.md`](completions/README.md).
- `docs/` holds the user documentation linked from the README.

Line length is 79 everywhere.

## README screenshots

The SVGs and GIFs in `docs/assets/` come from the real CLI and TUI running
against throwaway storage under a frozen clock. Regenerate them whenever
rendered output changes, and commit them alongside that change.

```bash
env -u FORCE_COLOR python scripts/gen_readme_assets.py
```

This writes the CLI shots and the TUI shots (`tui_*.svg`, taken with Textual's
test harness, so it needs the dev environment with `textual`).

| Shot | Columns | Rows |
|---|---|---|
| CLI | 80 | 18; generation fails if a shot runs over, so split or trim it |
| TUI | 80 | 30 |

`tests/test_readme_assets.py` checks the viewBoxes.

### GIFs

[vhs](https://github.com/charmbracelet/vhs) is a dev tool, not a dependency
(`brew install vhs`). With the dev venv activated, run from the repo root:

```bash
vhs docs/assets/cli.tape
vhs docs/assets/tui.tape
```

The tapes use `scripts/demo_tk.py`, which seeds a temporary store and runs `tk`
under a frozen clock.
