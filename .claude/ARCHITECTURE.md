# Architecture

`taskli` is a layered CLI over JSON files. `cli.py` parses, `logic.py` runs the
command, `storage/` reads and writes, and `render.py` prints.

## Rules

1. **Layers.** `cli -> logic -> {render, storage} -> models -> leaves` (`clock`,
   `env`, `exceptions`, `hierarchy`, `migrations`). Imports only point down.
   `render` and `storage` don't import each other, `logic` never imports
   `render`, and leaves import nothing from the package. Inside `storage/` the
   order is `lists` and `trash`, then `config` and `ids`, then `documents`,
   `last_view`, and `undo`, then `files` and `lock`. Inside `models/` it is
   `trash`, then `lists`, then `tree`, then `config` and `query`, then
   `registry`, then `items` and `dates`, then `attributes`, `ids`, and `undo`.
   Only `render` uses `rich`, only `cli` uses `argparse` and `argcomplete`,
   only `storage` imports `migrations`, and `models` doesn't import `env`,
   `os`, or `pathlib`. Leaves other than `env` and `clock` are pure.
   `lint-imports` checks the imports; the contracts in `pyproject.toml` are the
   source of truth.
2. **Fast tab completion.** `cli.py` imports `logic`, `render`, `storage`, and
   the pydantic models inside functions (`TYPE_CHECKING` imports are fine), so
   completion skips pydantic and rich. `TestColdImport` checks it.
3. **Pure models.** `models/` holds data, validation, and value parsing: no I/O,
   printing, or argparse. `TaskliItem` methods change an item's status and
   attributes. `TaskliList` methods change which items a list holds and where,
   along with the ids and `modified_at` that follow from a move. They use the
   functions in `tree.py`; outside `models/`, only `walk_items` is called.
   Callers don't assign item fields or edit `items` or `children`. The model
   doesn't allocate global ids; `logic` passes them in.
4. **One owner for files.** `storage/` owns the contents of every project file,
   and every write goes through `files.atomic_write`. Only `Document` loads the
   config, lists, and trash into models, stamps their version, or migrates them;
   `ids` scans their raw JSON, and `undo` copies their raw bytes. `env.py` owns
   the storage folder path and the list-name scan. Compare lists with
   `is_same_list`, not by name: two names can reach one file.
5. **One owner for output.** `render.py` prints everything except the `--delete`
   prompt, which `cli` asks with `input()`. `logic` returns a `CommandResult` or
   plain data and never prints. `cli` passes it to `render_*` functions and never
   calls `print`.
6. **Locking and undo.** Every `logic` function that changes files is
   `@_undoable`: it runs under the storage lock, load to save, and is recorded
   for `--undo`. Only `undo` and `migrate` use plain `@_locked`. The lock isn't
   re-entrant: a decorated function never calls another, and `storage/` never
   takes the lock itself. The lock file is never deleted. Views take no lock and
   create no undo entry, except that `_load_pruned` locks to auto-prune and adds
   to the newest entry. Exempt:
   - `_mutate`, which runs through a decorated function
   - `delete_prompt`, since nothing should wait while the user answers
   - `record_view`, which writes a throwaway file
7. **Duplicate, never lose.** An interrupted command may duplicate an item but
   never lose one. Save the trash before a list loses an item, the list before
   the trash loses an entry, and a move's target before its sources. An undo
   deletes its entry last, so it can be rerun.
8. **Ids.** Top-level ids are unique across lists and aren't reused, except after
   an undo or if the counter file is lost. Only `save_list`, `delete_list`,
   `save_trash`, `logic.migrate`, and `apply_undo` write the counter. Subtask
   ids are positions, so within a root, sibling order is id order.
9. **Explicit migrations.** Loading never upgrades an old file: it raises, and
   only `tk --migrate` rewrites it. Migration steps are frozen: they hard-code old
   values and don't import from `models`. A list step that changes items needs a
   matching trash step.
10. **One clock.** Only `clock.py` reads the current time. Always call
    `clock.now()` or `clock.today()`, never import them by name, so one patch
    freezes the time. ruff's `TID251` rejects `datetime.now`, `date.today`,
    and `time.time` elsewhere in `src`. `time.monotonic` is fine for measuring waits.
