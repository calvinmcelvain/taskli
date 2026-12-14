# Command reference

```
tk [LIST] [FLAG ...]
```

`LIST` is optional and defaults to `inbox` (or your configured
[`default_list`](config.md)). Every action is an explicit flag, never a bare
word, so a list can be named anything, including `add` or `config`.

`taskli` is an alias for `tk`; use whichever you prefer.

## All flags

| Flag | Purpose | Example |
|---|---|---|
| `-a, --add TEXT` | Add an item (repeatable). Creates the list if needed. | `tk work -a "Ship v2" -p high` |
| `-d, --done ID...` | Mark items done. | `tk work -d 1 2` |
| `-i, --in-progress ID...` | Mark items in progress. | `tk work -i 3` |
| `-u, --undone ID...` | Reset items to not started (from done or in progress). | `tk work -u 1` |
| `-rm, --remove ID...` | Move items (and their subtasks) to the [trash](lists.md#trash). | `tk work -rm 4` |
| `-e, --edit ID...` | Change the priority, tags, due date, start date, or description of one or more items, or the text or parent of a single item. | `tk work -e 1 2 -p high` |
| `-D, --details ID` | Show one item in full (description, timestamps, subtasks). | `tk work -D 1` |
| `-mv, --move TARGET [ID...]` | Move items to another list (all items if no ID). | `tk work -mv later 2 3` |
| `--copy TARGET [ID...]` | Copy items to another list, leaving the source alone. | `tk work --copy later 2` |
| `--prune` | Remove done items from `LIST` (`--all`: and its sublists, or every list when no `LIST`). They skip the [trash](lists.md#trash) unless [`prune_to_trash`](config.md) is on. | `tk work --prune` |
| `--trash` | Show removed items, newest first, numbered for `--restore`. Ignores `LIST`. | `tk --trash` |
| `--restore N...` | Put items back from the [trash](lists.md#trash) by the number `--trash` shows. Ignores `LIST`. | `tk --restore 1` |
| `--undo` | [Revert](lists.md#undo) the last command that changed a list, the trash, or the config. Run it again to step back further. Takes no `LIST`. | `tk --undo` |
| `-n, --new` | Create an empty list. | `tk groceries --new --color green` |
| `--color [COLOR]` | Set the color at `--new`, or recolor an existing list. | `tk work --color coral` |
| `--rename NEW` | Rename a list and its sublists. | `tk work --rename job` |
| `--delete` | Delete a list and its sublists (asks first). | `tk groceries --delete` |
| `-l, --lists` | Show every list as a tree. | `tk --lists` |
| `--agenda [WINDOW]` | Everything due across all lists, chronologically, then items starting in the window. See [`--agenda`](#--agenda). | `tk --agenda 3` |
| `--config [KEY [VALUE]]` | View or change [settings](config.md). | `tk --config default_sort priority` |
| `--migrate` | Upgrade list and config files to the current schema. | `tk --migrate` |
| `--version` | Print the installed version. | `tk --version` |
| `--path` | Print the storage directory in use. | `tk --path` |

### Modifiers

Modifiers layer on top of an action.

| Modifier | Meaning |
|---|---|
| `-p, --priority {low,medium,high}` | Set on `-a`/`-e`; filter on the default view. |
| `--tag TAG` (repeatable) | Set on `-a`; **replace** tags on `-e`; filter on the default view. |
| `--add-tag TAG` (repeatable) | Append tags on `-e`. Cannot be combined with `--tag`. |
| `--due WHEN` | Set on `-a`/`-e` (one value); filter on the default view (repeatable, OR-combined). On `-e`, `none`, `""`, or a bare `--due` clears the due date (a no-op on `-a`). A bare `--due` is an error on the default view. See [due dates](tasks.md#due-dates). |
| `--today` | Default view only: shorthand for `--due today`. |
| `--undated` | Default view only: shorthand for `--due none`. |
| `--start WHEN` | Set a start date on `-a`/`-e`, with the same values as `--due`. The item is hidden until that day. On `-e`, `none`, `""`, or a bare `--start` clears it (a no-op on `-a`). See [start dates](tasks.md#start-dates). |
| `--planned` | Default view only: show only not-done items that start after today, with their subtasks and parents. Combines with the other filters and `--all`. |
| `-t, --text TEXT` | New text for `-e` (single id only). |
| `--desc TEXT` | Set a description on `-a`/`-e`. On `-e`, `none`, `""`, or a bare `--desc` clears it (a no-op on `-a`). |
| `--under PATH` | With `-a`: nest the new item under `PATH`. With `-e` (single id only): re-nest the item; `--under ""` moves it to the top level. |
| `--all` | Default view or `--prune`: include sublists (or every list when no `LIST`). |

A modifier that doesn't apply to the chosen action is an argument error
(exit 2), e.g. `tk work -d 1 --tag urgent`.

## `--agenda`

`tk --agenda [WINDOW]` lists not-done items with a due date, across every
list, soonest first. `WINDOW` is one of:

| Window | Shows |
|---|---|
| `today` | Items due today. |
| `week` | Items due within the next 7 days (default, via `agenda_window`). |
| `N` | Items due within the next `N` days (up to 36500). |
| `overdue` | Only items already past due. |

Overdue items are folded into the other windows by default; set
[`agenda_include_overdue`](config.md) to `false` for window-only output.

Not-done items with a [start date](tasks.md#start-dates) from today through the
window's last day follow in a second table, headed `planned`, sorted by start
date. An item already in the due table isn't repeated, and a subtask is left
out if its parent starts after the window. `overdue` has no `planned` table.
The due table leaves out items that haven't started yet, and their subtasks.

## Routing grammar

| You type | Resolves to | Why |
|---|---|---|
| `tk` | view `inbox` | no args: default list, default (view) action |
| `tk -d 5` | `tk inbox -d 5` | no `LIST` given: `inbox` |
| `tk work` | view `work` | no action flag: default view |
| `tk work -a "Ship it"` | add to `work` | explicit `-a` |
| `tk -a "x" -a "y"` | add two items to `inbox` | `-a` is repeatable |
| `tk buy milk` | error (exit 2) | `buy` fills `LIST`; `milk` has nowhere to go |
| `tk "buy milk"` | error (exit 1) | one token is the list name `buy milk`, which doesn't exist |

### One option group per call

Every command falls into exactly one group:

1. **List management**: `-n`, `--delete`, `--rename`, `-l`, `--prune`,
   `--migrate`, `--agenda`, `--trash`, `--restore`, `--undo`
2. **Item action**: `-a`, `-rm`, `-d`, `-u`, `-i`, `-e`, `-D`, `-mv`, `--copy`
3. **Config**: `--config`
4. **Default view**: nothing from the groups above

If you give flags from more than one group, taskli runs the first group in
that order, prints a warning naming what ran and what was ignored, and
does **not** chain them:

```console
$ tk groceries --new -a "buy milk"
warning: multiple option groups given; using list management ('new'), ignoring item action.
created list 'groceries'.
```

`-d`, `-i`, `-u`, and `-rm` are the exception: they all belong to one
status op and can be combined in a single call
(`tk work -d 1 -i 2 -rm 3`). The same id can't appear under two of them.

## Batches and partial success

`-d`/`-i`/`-u`/`-rm`/`-e`/`-mv`/`--copy` take several ids. A missing id prints
a warning and the rest of the batch still runs; the call exits `1` if any id
failed:

```console
$ tk work -d 1 99
✓ done 1 Write report (work)
warning: no item with id 99 in list 'work'.
```

`--restore` works the same way with trash numbers:

```console
$ tk --restore 1 9
✓ restored 2 Ship v2 (work)
warning: no item numbered 9 in the trash.
```

`-e` applies the same modifiers to every item, in the order given:

```bash
tk work -e 1 2.1 3 -p high --add-tag urgent
```

When `-e` gets only one id and it's missing, that's an error rather than a
warning: nothing is saved and the call exits `1`. `-t` and `--under` take a
single id, so giving either with several is an argument error (exit 2).

`LIST` can also follow the ids of `-e` (`tk -e 1 2 work -p high` edits `work`):
if you gave no `LIST` up front, a last value that isn't an item path is read as
`LIST`. An all-digit list name there reads as an id, so put it first:
`tk 2024 -e 1`, not `tk -e 1 2024`.

## Item ids

An id is an item's **position**, written as a dotted path for subtasks
(`1`, `1.2`, `1.2.1`). Ids are renumbered after `-rm` and `--prune`, so don't
reuse an id across a sequence of commands that removes items.

A restored item gets a new path, which may differ from the one it had. The
numbers in `--trash` are positions too: they shift whenever something is
removed, restored, or undone, so check `--trash` before each `--restore`.

`-mv` and `--copy` carry an item's whole subtree to the target list (state
reset to not started) and keep the item's original creation time.

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success. |
| `1` | A domain error (missing list or item, invalid value, outdated schema), another command was still changing your lists after a 10-second wait, any id or trash number in a batch failed, or `--undo` had nothing to undo, refused to overwrite a later change, or couldn't finish. |
| `2` | Invalid command line (unknown flag, modifier not valid for the action, `LIST` given with `--undo`). |
