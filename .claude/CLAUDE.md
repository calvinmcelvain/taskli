# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

`taskli` is a Python CLI for nested task lists. It is `taskli-cli` on PyPI and
runs as `tk` or `taskli`.

- Each list is one JSON file under `$TASKLI_PATH` (default `~/.taskli`).
- List names are dotted (`work.meetings`), with at most two sublist levels.
- Items are a tree of any depth. Top-level ids are global numbers (`142`);
  subtask ids are positions (`142.1`).
- Dependencies: `rich`, `pydantic` v2, `argcomplete`; `textual` is optional
  (the `[tui]` extra).

## Commands

```bash
uv sync
source .venv/bin/activate
```

| Task | Command |
|---|---|
| Tests | `env -u FORCE_COLOR pytest -q` (`FORCE_COLOR` breaks the rich-output tests) |
| One test | `pytest tests/unit/test_cli.py::TestAdd::test_creates_list_if_missing` |
| Lint | `ruff check . && lint-imports` |
| Types | `mypy src tests` |
| Format | `black --line-length 79 . && isort .` |
| README screenshots | `env -u FORCE_COLOR python scripts/gen_readme_assets.py` |
| README GIFs | `vhs docs/assets/cli.tape` and `vhs docs/assets/tui.tape` (needs vhs; uses `scripts/demo_tk.py`) |
| Record saved files | `python scripts/record_session.py OUT_DIR` |

`record_session.py` runs a fixed session and saves the storage folder after every
command. Run it before and after a refactor and compare with `diff -r` to see
whether saved files changed. It can't show a change in write order, file modes,
or output.

CI enforces 95% coverage on Python 3.12 and runs the tests on 3.12 to 3.14.
Bumping `__version__.py` on main releases to PyPI; a PR that bumps it publishes
to TestPyPI.

## Architecture

The rules are in [`ARCHITECTURE.md`](ARCHITECTURE.md). Read them before changing
structure. The modules in `src/taskli/`:

| Module | Holds |
|---|---|
| `cli/app.py` | `main`, error handling, and dispatch |
| `cli/parser.py` | `COMMANDS`, the parser, choosing and validating a command |
| `cli/command.py` | `Command`, `Flag`, `Group`; `Command.saveable` marks the commands a saved view may hold |
| `cli/modifiers.py` | `MODIFIER_FLAGS`, completers, and binding modifiers to an `-a` |
| `cli/output.py` | Passing results to `_render` |
| `cli/_render/console.py` | The two consoles, `print_out`, `print_err` |
| `cli/_render/cells.py` | Cell helpers and the cross-list table shared by the views |
| `cli/_render/messages.py` | One-line messages: changes, values, errors, warnings, reminders |
| `cli/_render/*.py` | One view per module, each with `build_*` and `render_*`: `items`, `lists`, `agenda`, `find`, `log`, `stats`, `trash`, `details`, `config`, `saved_views` |
| `cli/*.py` | The `Command` objects, one module per group: `list_commands`, `item_commands`, `view_commands`, `history_commands`, `saved_views`, `ui_commands`, `config`, `migrate` |
| `tui/*.py` | The Textual front end for `tk --ui`: `app`, one module per tab, `keys` (the task and pane keys the tabs share), `forms`, `jump` (jump mode overlay), `palette` (command palette provider), the widgets (`fields` draws the line cursor, `resize` the draggable edges), `actions`, `state`, `style`; styles in `_css/app.tcss` and `forms.tcss` |
| `workspace.py` | `Workspace`: what a command loads, finds, and saves through |
| `commands/_run.py` | `@undoable` and `@locked` |
| `commands/result.py` | `CommandResult` and `Change` |
| `commands/_shared.py` | Helpers used by more than one command |
| `commands/*.py` | One module per command or group: `add`, `edit`, `status`, `trash`, `transfer`, `prune`, `lists`, `config`, `history`, `migrate`, `agenda`, `find`, `stats` (also the done log), `details`, `views`, `saved_views`, `session` |
| `storage/config.py` | The config file |
| `storage/daily_counts.py` | The daily counts file (`.daily-counts.json`) |
| `storage/documents.py` | `Document`: how each versioned file is read, written, migrated |
| `storage/files.py` | `atomic_write` and `change_signature` |
| `storage/ids.py` | Item ids in use and the saved counter |
| `storage/last_view.py` | The record of the most recent view |
| `storage/saved_views.py` | The saved views file (`.saved-views.json`) |
| `storage/view_names.py` | View names read raw from the saved views file, for tab completion only |
| `storage/lists.py` | The list files: paths, load, save, delete, rename |
| `storage/lock.py` | `storage_lock` |
| `storage/trash.py` | The trash file |
| `storage/undo.py` | Undo entries and file snapshots |
| `models/attributes.py` | `Priority`, `Status`, `Color`, `Operator` |
| `models/config.py` | `Config`, the user settings |
| `models/daily_counts.py` | `DailyCounts`, the open and overdue counts per day |
| `models/dates.py` | Parsing for dates, agenda and log windows, and recurrence rules |
| `models/fuzzy.py` | Fuzzy matching and scoring of item text |
| `models/ids.py` | Sort key for dotted item ids |
| `models/items.py` | `TaskliItem` and its status and field changes |
| `models/lists.py` | `TaskliList` and the changes to which items it holds |
| `models/query.py` | `Filter`, `Criterion`, `Sort` |
| `models/saved_views.py` | `SavedViews`, the named view flags |
| `models/registry.py` | `ATTRIBUTES`: how each attribute parses, filters, sorts, renders |
| `models/stats.py` | Done-log selection, completion stats, sparklines |
| `models/trash.py` | `Trash`, `TrashEntry` |
| `models/tree.py` | Functions on item trees |
| `models/undo.py` | `UndoEntry` and file snapshot comparison |
| `clock.py` | The current time |
| `env.py` | Storage folder path, file names (including the saved views file), reserved list names, list-name scan |
| `exceptions.py` | `TaskliError` and its subclasses |
| `hierarchy.py` | Ancestor and descendant list names |
| `migrations.py` | Schema versions and the frozen upgrade steps |

### Adding things

- An attribute that users can set or filter needs an entry in both
  `registry.ATTRIBUTES` and `cli.modifiers.MODIFIER_FLAGS`.
  `TestModifierRegistryParity` checks it.
- A new CLI flag that acts needs a `Command` in a `cli/` command file and an
  entry in `parser.COMMANDS`. A new command file also goes in the "Cli layers"
  contract in `pyproject.toml`. Its `run` returns a `CommandResult`, or None
  when it rendered a view.
- A new nullable field with a default needs no migration.
- A command that changes files needs a `commands/` function with `@undoable`, a
  `ws: Workspace` first argument, and a `CommandResult` return, and a case in
  `TestUndo.test_restores_every_file`.
- New domain errors subclass `TaskliError`; the CLI then handles them.
- Extend an unreleased migration step rather than bumping `CURRENT_*_VERSION`
  when no real data is on the current version.

## Conventions

These override the `python-style` skill where they differ.

- One-line docstrings. Add Parameters or Returns only when names and types don't
  explain it.
- Comments only for a non-obvious why, in one or two lines.
- Line length is 79.
- `cli/`, except `_render/`: no function docstrings (argcomplete callbacks keep
  their one-liners), no module constants beyond the `Command` objects,
  `COMMANDS`, `ITEM_COMMANDS`, the `Group`s, and the flag tables, truthy checks
  over `is not None`, plain values over new dataclasses. `_render/` follows the
  general rules above.
- `models/__init__.py`, `storage/__init__.py`, and `cli/_render/__init__.py`
  export nothing: import from the owning module.
- Styled output uses rich `Text`, never bracket markup.
- `completions/` is generated. Never edit it by hand; see
  `completions/README.md`.

Tests:

- `tests/unit/` mirrors `src/taskli/`, with one `Test<Feature>` class per
  behavior.
- A subfolder of `tests/unit/` needs an `__init__.py`, because file names repeat
  across folders (`storage/test_trash.py` and `models/test_trash.py`).
- Use the `taskli_env` fixture for anything that touches storage.
- Test each rule once, at the lowest level that has it. CLI and Pilot tests
  cover wiring, exit codes, and output, not the rule again.
- Don't assert on box borders, tree connectors, colors, styles, or pane sizes.
- pytest runs in parallel (`-n=auto`); pass `-n0` to debug one test.
- CLI tests call `taskli.cli.main(argv)` and assert on the return code and
  `capsys`. The `after_change_list` fixture gives the list-style output.
- `tests/unit/tui/` is split by behavior (tabs, keys, forms, stale items), not
  by module, because Pilot scenarios span widgets.
- `freeze_today` in `tests/utils.py` pins the date.
- JSON fixtures live in `tests/resources/`.

## Workflow

This repo is issue-gated (`.claude/WORKFLOW.md`). Every change traces to a GitHub
issue, then goes through plan mode, `implementer` agents, `/check`, and `/pr`.

- Claude never commits or pushes.
- Commit messages and PR descriptions carry no Claude attribution of any kind: no
  `Co-Authored-By`, `Claude-Session`, "Generated with" footer, or claude.ai link.
- Local config lives in `.claude/project.json` and `.claude/settings.local.json`.
