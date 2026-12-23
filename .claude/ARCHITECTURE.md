# Architecture

`taskli` is a layered CLI over JSON files. `cli/` parses, `commands/` runs the
command on a `Workspace`, `storage/` reads and writes, and `cli/_render/`
prints.

## Rules

1. **Layers.**
   `cli -> tui -> commands -> workspace -> storage -> models -> leaves`
   (`clock`, `env`, `exceptions`, `hierarchy`, `migrations`). Imports only
   point down, and leaves import nothing from the package. Inside `tui/` the
   order is `app`, then `tasks`, `agenda`, `done`, `trash`, and `search`, then `keys`,
   then `forms`, `jump`, and `palette`, then
   `suggest`, then `fields`, then `sidebar`, `task_tree`, and `details`, then
   `resize`, then `outline`, then `actions`, then `state` and `style`. Its styles live in `tui/_css/app.tcss` and `forms.tcss`, loaded
   through `CSS_PATH`, with no inline CSS in Python; a size the user drags, with
   its limits in `.tcss`, or a jump label's position may be set through
   `styles`. Only `tui` imports `textual`, and `tui` never imports `cli`,
   `argparse`, or `argcomplete`, nor `rich` except `style`, since `Tree` labels
   and outline rows are rich objects. Inside `cli/` the
   order is `app`, then `parser`, then the command files (including `saved_views`), then `modifiers` and
   `output`, then `command` and `_render`. Inside `_render/` it is `lists`,
   then `agenda`, `config`, `details`, `find`, `items`, `log`, `messages`, `saved_views`, `stats`, and `trash`, then
   `cells` and `console`. Inside
   `storage/` it is `lists` and `trash`, then `config`, `daily_counts`, `ids`, and `saved_views`, then
   `documents`, `last_view`, and `undo`, then `files`, `lock`, and `view_names`. Inside
   `models/` it is `trash`, then `lists`, then `tree`, then `stats`, then `config`, `query`, and `saved_views`, then
   `registry`, then `items` and `dates`, then `attributes`, `daily_counts`, `fuzzy`, `ids`, and `undo`.
   Only `_render` and `tui/style.py` use `rich`, and `_render` imports only `models` and the leaves from
   the rest of the package. Only `cli` uses `argparse` and `argcomplete`,
   only `storage` imports `migrations`, and `models` doesn't import `env`,
   `os`, or `pathlib`. Leaves other than `env` and `clock` are pure.
   `lint-imports` checks the imports; the contracts in `pyproject.toml` are the
   source of truth.
2. **Fast tab completion.** `cli/` imports `commands`, `_render`, `storage`, the
   pydantic models, and `models`' `registry`, `query`, and `ids` inside
   functions (`TYPE_CHECKING` imports are fine), so completion skips pydantic
   and rich. `cli/` imports `tui` (and so Textual) only inside the `--ui`
   function and inside `parser.saved_view_spec`, which builds the `ViewSpec`,
   so completion skips it. Modules inside `_render/` are exempt, since
   completion never loads them. `registry`, `query`, and `ids` are kept out for speed;
   `TestColdImport` only checks pydantic and rich.
3. **Pure models.** `models/` holds data, validation, and value parsing: no I/O,
   printing, or argparse. `TaskliItem` methods change an item's status and
   attributes. `TaskliList` methods change which items a list holds and where,
   along with the ids and `modified_at` that follow from a move. They use the
   functions in `tree.py`; outside `models/`, only `walk_items` is called.
   Callers don't assign item fields or edit `items` or `children`. The model
   doesn't allocate global ids; the `Workspace` passes them in.
4. **One owner for files.** `storage/` owns the contents of every project file,
   and every write goes through `files.atomic_write`. Only `Document` loads the
   config, lists, trash, saved views, and daily counts into models, stamps their
   version, or migrates them; `ids` scans their raw JSON, `view_names` reads view names from
   the raw saved views file for tab completion only, and `undo` copies their raw
   bytes. `env.py` owns
   the storage folder path and the list-name scan. Two names can reach one
   file, so a command loads lists through its `Workspace`, which returns one
   object per file; it keys them by `list_identity`, never by name. The
   `Workspace` also decides what a new list gets (its parents, color, and the
   default list); `storage/` only reads and writes the files.
5. **One owner for output.** `cli/_render/` prints everything except the
   `--delete` prompt, which `cli` asks with `input()`. Each view has a
   `build_*` function that returns a rich object and a `render_*` that prints
   it through `console.py`. A `commands/` function returns a `CommandResult` or
   plain data and never prints. `cli` passes it to `render_*` functions and
   never calls `print`. The TUI is the other front end: it draws its own
   Textual widgets, calls `commands/` for every read and write (no new write
   paths), and shares only the markers and colors in `models/`.
6. **Locking and undo.** Every `commands/` function that changes files is
   `@undoable` (from `commands/_run.py`): it takes the storage lock, loads the config, and passes the
   command a `Workspace`, so the config is never older than the lock. It runs
   load to save, and is recorded for `--undo`. After a command succeeds it also
   records the day's overdue and open counts, under the same lock, through a
   private writer in `_run.py`; `--undo` doesn't restore that file. Only `undo` and `migrate` use
   plain `@locked`, since `undo` can restore the config and `migrate` runs on
   files that may not load. The lock isn't re-entrant: a decorated function
   never calls another, and `storage/` never takes the lock itself. The lock
   file is never deleted. Views take no lock, use a read-only `Workspace`, and
   create no undo entry, except that `views._load_pruned` locks to auto-prune with a
   fresh `Workspace` and adds to the newest entry. A read-only `Workspace` may
   still create the missing default list, an empty file written without the
   lock, as loading it always did. Exempt:
   - `delete_prompt`, since nothing should wait while the user answers
   - `record_view`, which writes a throwaway file
7. **Duplicate, never lose.** An interrupted command may duplicate an item but
   never lose one. Save the trash before a list loses an item, the list before
   the trash loses an entry, and a move's target before its sources;
   `ws.save` writes in the order given. An undo
   deletes its entry last, so it can be rerun.
8. **Ids.** Top-level ids are unique across lists and aren't reused, except after
   an undo or if the counter file is lost. Only `save_list`, `delete_list`,
   `save_trash`, `commands.migrate`, and `apply_undo` write the counter. Subtask
   ids are positions, so within a root, sibling order is id order.
9. **Explicit migrations.** Loading never upgrades an old file: it raises, and
   only `tk --migrate` rewrites it, the saved views and daily counts files included. `--migrate` is the one `Command` with
   `loads_config=False`, so nothing loads the config on its way to running.
   Migration steps are frozen: they hard-code old values and don't import from
   `models`. A list step that changes items needs a matching trash step.
10. **One clock.** Only `clock.py` reads the current time. Always call
    `clock.now()` or `clock.today()`, never import them by name, so one patch
    freezes the time. ruff's `TID251` rejects `datetime.now`, `date.today`,
    and `time.time` elsewhere in `src`. `time.monotonic` is fine for measuring waits.
