# Architecture

`taskli` is a layered CLI. `cli.py` owns argument parsing and dispatch: it
composes the `argparse` parser, resolves and validates the invoked command,
calls the matching `logic.py` function, and hands the result to `render.py`.
`logic.py` owns per-command orchestration — load via `storage`, mutate via
model methods, save, and return a `CommandResult` (or plain data); it imports
no `render` and prints nothing. `storage.py` owns list-, config-,
last-view-state-, id-counter-, trash-, and undo-file content persistence —
reading, validating, and writing the config file, the per-list files, the
unversioned last-view state file, the id counter (`.taskli.next-id`, a plain
integer: the next global item id), the versioned trash file (`.trash.json`,
holding removed items until they are restored or expire), and the undo entries
(`.undo/<n>.json`, one per command that changed a file, holding what `tk --undo`
needs to revert it). It writes every file atomically
(`_atomic_write`) and provides the lock that makes changing commands take turns
(`storage_lock`). The storage-directory path, the
state-file, counter-file, lock-file, and undo-folder names, and a
dependency-free list-name scan live in the `env.py` leaf, which `storage.py`
delegates to.
`render.py` owns every piece of console output, building all
`rich` tables, trees, and messages. `models/` holds the pydantic data types
(`TaskliItem` — a recursive tree via a `children: list[TaskliItem]`
field, whose root `id` is a number unique across every list and whose subtask
ids are positional under it (`142.1`) — `TaskliList`, `Config`, `trash.py`'s
`Trash` / `TrashEntry`, which import only `tasks.py` from the package, and `undo.py`'s `UndoEntry` /
`FileChange` / `FileState` with the `diff_states` snapshot comparison, a leaf
that imports nothing from the package), the attribute enums (`Priority`,
`Status`, `Color`, `Operator`), the `SortBy` alias (now a plain `str`
validated against the registry, not an enum), the query value objects
(`Filter`, `Criterion`, `Sort`), the due- and start-date value parser (`dates.py` —
`parse_due_date` / `today` / `midnight`, a leaf beside `attributes.py`
importing only `calendar`, `re`, `datetime`, `exceptions`, and `attributes`'
`is_clear_token`), the dotted item-path
sort key (`paths.py` — `path_key`, a leaf that imports nothing), and the
attribute
registry (`registry.py`'s `Attribute` / `ATTRIBUTES` table of
per-attribute domain + render + modifier metadata — filter operators,
sort keys, render column facets (now only on `priority` / `tags` /
`due_date`; `start_date` has a `render_format` but no column, sort, or
filter facet), plus the `parse` callable and the `modifier_ops` op-name
set — that `query.Sort`, `Config.default_sort`, `render._items_table`,
and the `logic` / `cli` modifier path iterate via `sortable()` /
`renderable()` / `filterable()` / `modifiable(op)`). `_items_table`
leads with a bespoke non-registry `Task` column (id, state marker, and
tree-branch text in one cell — the same sanctioned pattern as
`render_agenda`), with `renderable()` driving only the trailing
`priority` / `tags` / `due_date` columns.
`registry.py` sits on top of both `attributes.py` and `dates.py` (and
`dates.py` itself sits on `attributes.py`). The
registry carries domain, render, and value-parsing facets; the argparse
vocabulary (flags, `nargs`, `metavar`, `dest`) for the same attributes
lives in `cli.py`'s `MODIFIER_FLAGS`. `models/__init__.py` carries no
re-exports — consumers import each leaf module directly (`from .models.tasks
import TaskliList`), though the `registry` module is still imported as
`from .models import registry`. `hierarchy.py` holds the pure list-name hierarchy
helpers (`ancestor_chain`, `parent_list_name`, `child_list_names`,
`descendant_list_names`) — dotted-name string math, no I/O. `exceptions.py` is
the shared `TaskliError` hierarchy. `migrations.py` is a third leaf beside
`exceptions.py` and `hierarchy.py` — the versioned-migration module (stdlib
only), operating on the raw parsed file dicts before model validation:
`CURRENT_LIST_VERSION` (2) / `CURRENT_CONFIG_VERSION` (1) /
`CURRENT_TRASH_VERSION` (2), an ordered migration chain for each (list:
`base → v1`, which also stringifies each item id and adds `children: []` for the
recursive-subtasks shape, then `v1 → v2`, which replaces positional root ids with
global ones; config: `base → v1`; trash: `v1 → v2`, the same renumbering),
and `migrate_list` / `migrate_config` / `migrate_trash` / `*_needs_migration`,
with the
historical label strings (`"done"`, `"todo"`, `"high"`, …) hard-coded as a
frozen contract rather than imported from `attributes.py`. List and trash steps
also take `next_id`, the first unused global id, which `storage.migrate_all`
supplies. Trash entries embed the list item shape, so a list step that changes
items needs a matching trash step. `CURRENT_UNDO_VERSION` is only a stamp: undo
entries are never migrated, because `logic.migrate` deletes them all whenever it
migrated a file, the trash included. `env.py` is a
fourth leaf (`os` + `pathlib` only) — `resolve_storage_dir`, the
`scan_list_names` list-name glob, the `CONFIG_FILE_NAME` /
`LAST_VIEW_FILE_NAME` / `TRASH_FILE_NAME` names it excludes, and
`LOCK_FILE_NAME` (`.taskli.lock`), `NEXT_ID_FILE_NAME` (`.taskli.next-id`), and
`UNDO_DIR_NAME` (`.undo`), which the glob
skips because they don't match `*.json` — and the only leaf that touches the filesystem; `storage.py`, `logic.py`, and `cli.py`'s tab-completion path all import it.

## Rules

The rules are the actual architecture. Each is a clause `architecture-checker` can
check a plan against.

1. **One-way dependency chain.** `cli.py` → `logic.py` → {`render.py`,
   `storage.py`} → `models/` → `exceptions.py` (`render.py` and `storage.py`
   are siblings — neither imports the other; `logic.py` imports `storage` but
   never `render`), with `hierarchy.py` a second leaf alongside `exceptions.py`
   (a pure-string module any layer may import), `migrations.py` a third, and
   `env.py` a fourth (`os` + `pathlib`, the one leaf that does filesystem I/O).
   A module imports only from lower
   in the chain, never higher. Concretely: `hierarchy.py`, `migrations.py`, and
   `env.py` import nothing from
   the package; `models/` imports only `exceptions` (and other `models/`
   modules); `storage.py` imports only `models`, `hierarchy`, `migrations`,
   `env`, and `exceptions`;
   `render.py` imports only `models` and `hierarchy`; `logic.py` imports
   `models`, `storage`, `hierarchy`, `env`, and `exceptions` — never `render`;
   `cli.py`
   is the only module that imports `logic.py` or `render.py`, and takes both
   (plus `storage.load_config`) as function-local imports so the tab-completion
   path skips pydantic and rich — at module scope it imports only `env`
   (`resolve_storage_dir` / `scan_list_names`), `exceptions`, `__version__`,
   the `registry` module, and the pydantic-free `models` leaves `attributes` /
   `paths` / `query`; nothing in
   `logic.py`, `{render.py, storage.py}`, `models/`,
   `hierarchy.py`, `migrations.py`, `env.py`, or `exceptions.py` imports
   `render.py`;
   nothing imports `cli.py`.
2. **`models/` is pure data + domain logic.** Pydantic models, enums, field
   validators, in-memory item lookup, pure value parsing (`dates.py`'s
   `calendar`+`re`+`datetime` due-date parser) and criteria construction
   (`query.due_to_criteria`) only — no filesystem access, no `rich` or other
   console output, no `argparse`. The enumeration is descriptive, not
   exhaustive: op-name strings (`registry.Attribute.modifier_ops` holds
   `"add"` / `"edit"`) are admitted; `argparse` types and objects are not.
3. **`storage.py` owns all persistence.** Every read or write of the *content*
   of the config file, the list files, the last-view state file
   (`save_last_view` / `load_last_view`), the id counter (read by
   `load_next_id`, and written only by `save_list`, `delete_list`,
   `save_trash`, and `migrate_all`, plus
   `apply_undo`, which restores it like any other recorded file), the trash file
   (`load_trash` / `save_trash`), and the undo entries (`record_undo` /
   `extend_undo` /
   `load_undo` / `apply_undo` / `clear_undo`, over `read_file_states`
   snapshots) goes through a `storage.py` function, and every write goes
   through its `_atomic_write`: resolve symlinks, write the bytes to a unique
   sibling `.taskli-<uuid>.tmp` with the existing file's mode (unless a `mode`
   is passed, which only `apply_undo` does), fsync, `os.replace`,
   and remove the temp file if anything failed (a killed process can leave it). No code writes a project file
   in place.
   `cli.py` and `render.py` call those functions; they do not open, read, or
   write project files themselves. Whether two list names reach one file is also
   decided here (`is_same_list`). The storage-directory path and the
   dependency-free list-name scan live in the `env` leaf (`resolve_storage_dir`,
   `scan_list_names`); `storage.py` delegates `config_file_path` /
   `list_all_lists` to it, and `cli.py`'s tab-completion callback calls
   `env.scan_list_names` directly.
4. **`render.py` owns all console output.** All `rich` usage — `Console`, `Table`,
   `Tree`, `Text` — lives in `render.py`. `cli.py` calls `render_*` functions and does not
   construct `rich` objects or print results directly (no bare `print()`);
   user-facing errors and warnings go through `render_error` / `render_warning`,
   status lines through `render_message`, per-item confirmation lines through
   `render_change`, and raw values (a path, a config value) through
   `render_value`. `logic.py` never prints — it returns a `CommandResult`
   (messages, warnings, changes, exit code, optional list view) or plain
   data, and `cli.py`'s `_emit` turns that into `render_*` calls.
5. **`exceptions.py`, `hierarchy.py`, `migrations.py`, and `env.py` are
   leaves.** `exceptions.py` defines the `TaskliError` hierarchy; `hierarchy.py`
   holds the dotted-name helpers; `migrations.py` holds the versioned migration
   chains and their frozen historical literals; `env.py` holds
   `resolve_storage_dir` / `scan_list_names` / `CONFIG_FILE_NAME` /
   `LAST_VIEW_FILE_NAME` / `TRASH_FILE_NAME` / `LOCK_FILE_NAME` /
   `NEXT_ID_FILE_NAME` / `UNDO_DIR_NAME`. None of the four import anything from the `taskli` package. The first three are pure
   computation; `env.py` performs filesystem access (`mkdir`, `glob`) but still
   imports nothing from the package.
6. **Commands that change files hold the storage lock and can be undone.** Every
   `logic.py` function that changes files is decorated with `_undoable`, which
   runs all of it, load to save, inside `storage.storage_lock` and records the
   files it changed as one undo entry. Only `undo` and `migrate` use plain
   `_locked`, which takes the lock and records nothing. No command records its
   own changes: `_undoable` finds them by comparing the files before and after.
   The lock is not re-entrant, so a function with either decorator never calls
   another decorated one, and nothing in
   `storage.py` takes the lock itself. It waits up to `LOCK_TIMEOUT` (10 s) and
   then raises `StorageLockedError`; on a filesystem without locks the command
   runs unlocked. The lock file is never deleted. Exempt: the `mark_*` /
   `remove_items` delegators and `_mutate` (they run through a decorated function),
   `delete_prompt` (nothing waits while the user answers), and `record_view` (it
   replaces a whole throwaway file). Views take no lock; the one exception is
   `_load_pruned`, which locks, reloads, prunes, and saves a list when
   `auto_prune` has something to prune, and adds the change to the newest undo
   entry. Views never create an entry.

## Dependency Diagram

```mermaid
flowchart TD
    cli[cli.py] --> logic[logic.py]
    cli --> render[render.py]
    cli --> storage[storage.py]
    cli --> models[models/]
    cli --> env[env.py]
    logic --> storage[storage.py]
    logic --> models
    logic --> hierarchy[hierarchy.py]
    logic --> env
    render --> models
    render --> hierarchy
    storage --> models
    storage --> hierarchy
    storage --> migrations[migrations.py]
    storage --> env
    models --> exc[exceptions.py]
```
