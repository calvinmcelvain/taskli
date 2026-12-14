# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this repo is

`taskli` is a single-package Python CLI for tracking nested task lists, installed
as `tk` / `taskli` (both entry points → `taskli.cli:main`). The PyPI distribution
is `taskli-cli`; the `tk` / `taskli` commands and `import taskli` are unchanged. Each list is one
JSON file under `$TASKLI_PATH` (`~/.taskli` by default); list names are dotted
(`work.meetings` is the file `work.meetings.json`), capped at two sublist levels.
Items form a recursive tree at unlimited depth. A top-level item has a global id,
unique across every list (`142`), and subtasks are numbered by position under it
(`142.1`, `142.1.2`). Output is `rich` tables and trees. Deps: `rich`,
`pydantic` v2, `argcomplete`.

## Commands

Setup (all check commands below assume this `.venv` exists — see
`.claude/project.json`, which prefixes them with `.venv/bin/`):

```bash
uv sync                        # creates .venv with the dev dependency group
source .venv/bin/activate
```

`uv.lock` is committed; dev deps live in `[dependency-groups].dev` in
`pyproject.toml`, and CI installs with `uv sync --locked`.

| Task | Command |
|---|---|
| Tests | `pytest -q` |
| One file / class / test | `pytest tests/unit/test_cli.py::TestAdd::test_creates_list_if_missing` |
| Lint | `ruff check .` |
| Type-check | `mypy src tests` |
| Format (in place) | `black --line-length 79 . && isort .` |

CI (`.github/workflows/ci.yml`) runs ruff, `black --check`
+ `isort --check-only`, `mypy src tests`, and `pytest` with a **95% coverage
gate** (`--cov-fail-under=95`) on Python 3.12, and a separate matrix job runs
`pytest` on 3.12–3.14; a `build` job also smoke-tests the wheel via `uv tool install`. Line
length is 79 everywhere. `.github/workflows/release.yml` builds, tags and releases on a
`__version__.py` bump on main, then publishes to PyPI (trusted publishing, `prod`
environment). A PR that bumps `__version__.py` publishes to TestPyPI first;
`workflow_dispatch` does the same by hand.

## Architecture

Strict one-way dependency chain — the checkable rules live in
`.claude/ARCHITECTURE.md`; `architecture-checker` enforces them against every
plan. The shape:

```
cli → logic → {render, storage} → models/ → exceptions
                                   (leaves: exceptions, hierarchy, migrations, env)
```

- **`cli.py`** — argparse routing only. Every action is a flag (no bare-word
  subcommands), grouped into list-management / item-action / config / default-view;
  `_resolve_op` picks exactly one op per call. The per-attribute **argparse
  vocabulary** (flags, `nargs`, `dest`) lives in the `MODIFIER_FLAGS` table here —
  the one sanctioned `cli.py` module constant, because the registry can't carry
  argparse objects. `_dispatch` is wrapped in `_handle_errors` (renders any
  `TaskliError` as exit 1). `logic`, `render`, and `storage.load_config` are
  function-local imports (at module scope `cli.py` imports only `env` and the
  pydantic-free `models` leaves), so the tab-completion path (`import
  taskli.cli`) never loads pydantic or rich; `_complete_list_names` enumerates
  list names via `env.scan_list_names`. `_emit` renders item-action,
  `--prune`, `--restore`, and `--undo` results per `Config.after_change`
  (`quiet` / `line` / `list` / `last-view`), and the default view / `--agenda`
  record themselves for the `last-view` replay. `--restore` and `--undo` use
  `line` in place of `last-view` when `auto_prune` is on (`_bring_back_mode`),
  since the replayed view would prune a done item just brought back. `--undo`
  rejects a `LIST` (`--undo 3` used to abbreviate `--undone 3`) and reloads the
  config after undoing. `_lookup_list_name` passes `logic` a list name of `None`
  when ids are given without a `LIST`, meaning "look in every list".
- **`logic.py`** — one public function per command. Loads via `storage`, mutates
  via `TaskliList` methods, saves, returns a `CommandResult` (messages / warnings
  / changes / undo_messages / exit_code / optional view) or plain data. Imports no `render`, prints nothing.
  Commands that take ids also take `list_name: str | None`: `None` finds each id in
  any list, so one batch can span lists, while a name limits the lookup to that
  list. Lists that fail to load matter only when an id wasn't found: an outdated
  one is then an error, any other adds a warning. `exit_code` comes from the failed
  ids, not from `warnings`.
  `-rm` sends items to the trash; prunes do too when `Config.prune_to_trash` is
  on. The trash is saved before a list loses an item, the list before the
  trash loses an entry (`restore`), and the target before the sources (`move`, and
  `edit` nesting across lists), so an interruption duplicates rather than
  loses. Entries older than `Config.trash_retention_days` are purged on each
  trash write. `rename` carries trash entries along, including those from
  already deleted sublists (unless the new name would be nested too deep), and
  saves the trash last, after `default_list`.
  Every command that changes list, config, or trash files is `@_undoable`: it runs
  inside `storage.storage_lock`, so commands take turns, and is recorded for
  `undo`. Only `undo` and `migrate` are plain `@_locked` (lock, no record). A new
  command must be `@_undoable` too, and must not call another decorated function
  (the lock isn't re-entrant). The
  exemptions are in `ARCHITECTURE.md` Rule 6. Views take no
  lock, except that `_load_pruned` locks and reloads a list when `auto_prune` has
  something to prune.
  Undo compares files before and after the command rather than hooking into
  writes, so a new command can't miss one. The differing files become one entry,
  none if nothing changed; a failed command's changes are recorded too, and a
  failed or incomplete save only adds a warning. `undo` raises
  `UndoConflictError` rather than overwrite a file changed since the last recorded
  command (the id counter isn't checked, since nobody edits it), and `UndoInterruptedError` when it fails partway.
  `Config.undo_depth` (default 10, `0` =
  off and clears) is read after the command. Views never create entries: an
  `auto_prune` is folded into the newest one. `migrate` clears the history when it
  migrated a file. `--delete` skips the trash, so only `--undo` can revert it.
- **`render.py`** — all `rich`. Every styled span is a `rich.text.Text`
  (`.append` / `Text.assemble`), never bracket-tag markup. `cli.py` calls
  `render_*` and never constructs `rich` objects or `print()`s.
  `render_list_tree` draws unrelated lists as separate trees, one per head list
  (`_split_trees`), for every caller.
- **`storage.py`** — all list-, config-, last-view-state-, id-counter-, trash-, and
  undo-file
  content I/O (`save_last_view` / `load_last_view`: unversioned, never raises;
  `save_trash` / `load_trash`: versioned, raises on a corrupted file (invalid
  UTF-8 included), an outdated one, or a failed write).
  The next global item id is kept in `.taskli.next-id`. `load_next_id` returns the
  larger of that counter and one more than the highest root id in the lists and the
  trash, so a lost or damaged counter never causes a collision. `save_list`
  advances the counter past the root ids in the list and in the file it replaces,
  before writing, `delete_list` past those in the files it deletes, and `save_trash`
  past those in the trash file it replaces, so ids of removed and expired items
  aren't reused; `migrate_all` is its only other writer. Undoing
  restores the counter like any other file, so the next `-a` gets the undone item's id.
  Undo entries are `.undo/<n>.json`, in a `0700` folder: `read_file_states`
  snapshots the config, id counter, trash, and lists (or only the file names it is
  given),
  `record_undo` / `extend_undo` save what
  changed since, and `load_undo` / `apply_undo` / `clear_undo` read, revert, and
  delete. `apply_undo` restores files, then deletes created ones, then the entry,
  so an interrupted undo can be rerun.
  Every write goes through `_atomic_write` (bytes to a unique temp file, fsynced,
  then renamed over the target; symlinks are kept, and so are file modes unless a
  `mode` is passed, which only `apply_undo` does). `storage_lock`
  locks `.taskli.lock`, waiting up to `LOCK_TIMEOUT` (10 s) before raising
  `StorageLockedError`; where the filesystem has no locks it runs unlocked.
  One JSON file per list; enforces the "sibling order = id order" invariant, which
  holds for subtasks only, on
  save (`sort_by_index`) and load (`reindex`). Top-level items keep their ids and
  their stored order. `load_list` names a list after its file, as spelled on disk, so
  a file copied by hand can't save over the original. Compare lists with
  `is_same_list`, not by name: two names can reach one file through a symlink, or in
  another case. `load_list` / `load_config` / `load_trash`
  raise `Outdated*FileError` on an old schema rather than self-healing — only
  `tk --migrate` rewrites files. The list-creation functions take a `config` keyword; when passed, a new
  sublist with no explicit `--color` inherits the nearest existing ancestor
  list's color at creation, gated on `Config.inherit_sublist_color` (default
  `True`). Delegates the storage-dir path and the list-name scan to the `env`
  leaf (`resolve_storage_dir`, `scan_list_names`).
- **`models/`** — pydantic models + enums + pure value objects, no I/O / `rich` /
  `argparse`. `TaskliItem` is a recursive tree (`children: list[TaskliItem]`,
  `id` a string: a global number for a root, a dotted path starting with it for a
  subtask). `TaskliList` owns **all** item-mutation logic as methods, but it doesn't
  allocate global ids: `logic` passes new ones in. `get_item` raises
  `AmbiguousItemError` for an id used twice in the list (from hand-editing).
  A not-done item whose `start_date` is after today is *planned*: views, the
  reminder line, and the agenda's due rows leave it out with its whole subtree.
  That is a tree operation (`filtered_items(..., planned=)`, `started_items`), not
  a `Criterion`, since it depends on an item's ancestors. `logic.list_view` /
  `all_views` also return how many planned subtrees they hid, and `logic.agenda`
  returns `(due, planned)`.
  `trash.py` holds `Trash` / `TrashEntry` (a removed subtree plus where it came
  from; newest first, numbered by position).
  `undo.py` holds `UndoEntry` (a command's messages, plus each changed file's old
  bytes and mode and a digest of its new contents) and `diff_states`.
  `registry.py`'s `ATTRIBUTES` table drives filter operators, sort keys, render
  columns, and value parsing off one per-attribute entry — adding a
  filterable/sortable/settable attribute is a two-table edit (`registry.py` entry
  + `cli.MODIFIER_FLAGS` entry, kept honest by `TestModifierRegistryParity`).
  `models/__init__.py` is empty — consumers deep-import from the leaf modules
  (`from .models.tasks import TaskliList`), though the `registry` module stays
  `from .models import registry`.
- **`migrations.py`** — versioned schema migrations on raw parsed dicts before
  model validation, stdlib-only, historical label strings hard-coded (frozen
  contract). Extend the existing unreleased migration step rather than bumping
  `CURRENT_*_VERSION` when no real data is on the current version. Lists and the
  trash are on version 2 (global ids), the config on 1. List and trash steps also
  take `next_id`, the first unused global id. Trash entries
  embed the list item shape, so a `CURRENT_LIST_VERSION` bump that changes items
  needs a matching trash step.
  Undo entries never need a migration (`CURRENT_UNDO_VERSION` is only a stamp),
  since migrating any file, the trash included, clears them.
- **`env.py`** — stdlib-only leaf (`os` + `pathlib`): `resolve_storage_dir`,
  `scan_list_names`, `CONFIG_FILE_NAME`, `LAST_VIEW_FILE_NAME`, and
  `TRASH_FILE_NAME` (all three excluded from the scan), plus `LOCK_FILE_NAME`,
  `NEXT_ID_FILE_NAME`, and `UNDO_DIR_NAME` (which the scan skips anyway, as they don't match `*.json`). Exists so `cli.py`'s parser /
  tab-completion path can resolve the storage dir and list names without
  importing `storage.py` (and therefore pydantic); `storage.py` delegates
  `config_file_path` / `list_all_lists` to it.

## Conventions

- Python style: numpy-style docstrings, static typing, black at 79, strict
  naming — the `python-style` skill is authoritative (`python-tests` for
  `test_*.py`). `cli.py` specifically: no docstrings, no new module constants
  beyond `MODIFIER_FLAGS`, truthy checks over `is not None`, plain values over
  new dataclasses.
- Tests: `tests/unit/` mirrors `src/taskli/`, one `Test<Feature>` class per
  behavior area. Use the `taskli_env` fixture (points `TASKLI_PATH` at `tmp_path`)
  for anything touching storage. CLI tests call `taskli.cli.main(argv)` directly
  and assert on return code + `capsys`. JSON fixtures live in `tests/resources/`,
  loaded via `tests/utils.py`.
- `completions/` holds the **verbatim** `register-python-argcomplete` output
  (`taskli.sh` for bash/zsh, `taskli.ps1` for PowerShell) — not hand-edited.
  Provenance, the regeneration commands, and the generated-with `argcomplete`
  version live in `completions/README.md`; `tests/test_completions.py` guards
  the committed files against a fresh generation (version-gated on
  `EXPECTED_ARGCOMPLETE`). `pyproject.toml` ships the dir in the sdist and maps
  it into the wheel at `<prefix>/share/taskli/completions/`.

## Workflow

This repo runs the `issue-gated` workflow (`.claude/WORKFLOW.md`): every change
traces to a GitHub issue, goes through plan mode with a `### Task N` breakdown,
is built by `implementer` agents, and passes `/check` (format, lint, tests,
`reviewer`) before `/pr`. Claude never commits or pushes. Commit messages and
PR descriptions carry **no Claude attribution** — no `Co-Authored-By: Claude`,
no `Claude-Session:` trailer, no "Generated with Claude Code" footer, no
`claude.ai/code` link. Draft them as the user would. Local config — the
check commands, source glob, `GH_REPO` (`calvinmcelvain/taskli`), architecture
rules, and `doc_drift` watch paths — lives in `.claude/project.json`,
`.claude/settings.local.json`, and `.claude/ARCHITECTURE.md`.
