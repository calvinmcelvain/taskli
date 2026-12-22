# Command reference

```
tk [LIST] [FLAG ...]
```

`LIST` is optional and defaults to `inbox` (or your configured
[`default_list`](config.md)). With an item id you don't need it at all, because
an [id](#item-ids) works in any list. Every action is an explicit flag, never a
bare word, so a list can be named anything, including `add` or `config`.

`taskli` is an alias for `tk`; use whichever you prefer.

Other pages: [tasks](tasks.md), [lists](lists.md), [config](config.md),
[terminal UI](tui.md), [completion](completion.md),
[stability](stability.md).

## All flags

| Flag | Purpose | Example |
|---|---|---|
| `-a, --add TEXT` | Add an item (repeatable). Creates the list if needed. Modifiers after an `-a` apply to that item; see [several `-a`](#modifiers-with-several--a). | `tk work -a "Ship v2" -p high` |
| `-d, --done ID...` | Mark items done. A [recurring](tasks.md#recurring-tasks) item adds its next one. | `tk -d 6 7` |
| `-i, --in-progress ID...` | Mark items in progress. | `tk -i 8` |
| `-u, --undone ID...` | Reset items to not started (from done or in progress). | `tk -u 6` |
| `-rm, --remove ID...` | Move items (and their subtasks) to the [trash](lists.md#trash). | `tk -rm 9` |
| `-e, --edit ID...` | Change the priority, tags, due date, start date, or description of one or more items, or the text or parent of a single item. | `tk -e 6 7 -p high` |
| `-D, --details ID` | Show one item in full (description, timestamps, subtasks). | `tk -D 6` |
| `-mv, --move TARGET [ID...]` | Move items to the list `TARGET` (every item in `LIST` if no ID). | `tk -mv later 7 8` |
| `--copy TARGET [ID...]` | Copy items to the list `TARGET` (every item in `LIST` if no ID), leaving the originals alone. | `tk --copy later 7` |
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
| `--find TEXT` | Fuzzy-search item text and descriptions across all lists, best match first. See [searching](tasks.md#searching-every-list). Ignores `LIST`. | `tk --find report` |
| `--log [WINDOW]` | Completed items across all lists and the trash, grouped by day. See [done log and stats](tasks.md#done-log-and-stats). Ignores `LIST`. | `tk --log month` |
| `--stats [WINDOW]` | Summarize completions and overdue trends. See [done log and stats](tasks.md#done-log-and-stats). Ignores `LIST`. | `tk --stats 90` |
| `--view NAME [LIST]` | Run a [saved view](tasks.md#saved-views); `tk @NAME` is the short form. Flags you add merge in and win. | `tk --view focus home` |
| `--save-view NAME` | Save the flags of a default view, `--agenda`, or `--find` as a view. Replaces an existing name. | `tk work -p high --save-view focus` |
| `--drop-view NAME` | Delete a saved view. Takes no `LIST`. | `tk --drop-view focus` |
| `--views` | List the saved views. | `tk --views` |
| `--ui [LIST]` | Open the [terminal UI](tui.md), on `LIST` when given. Needs the `tui` extra. | `tk --ui work` |
| `--config [KEY [VALUE]]` | View or change [settings](config.md). | `tk --config default_sort priority` |
| `--migrate` | [Upgrade](config.md#upgrading-files) list, config, and trash files to the current schema. | `tk --migrate` |
| `--version` | Print the installed version. | `tk --version` |
| `--path` | Print the storage directory in use. | `tk --path` |

### Modifiers

Modifiers layer on top of an action.

| Modifier | Meaning |
|---|---|
| `-p, --priority {low,medium,high}` | Set on `-a`/`-e`; filter on the default view. |
| `--tag TAG` (repeatable) | Set on `-a` (with several `-a`, it adds to the shared tags); **replace** tags on `-e`; filter on the default view. |
| `--add-tag TAG` (repeatable) | Append tags on `-e`. Cannot be combined with `--tag`. |
| `--due WHEN` | Set on `-a`/`-e` (one value); filter on the default view (repeatable, OR-combined). On `-e`, `none`, `""`, or a bare `--due` clears the due date (on `-a` it adds the item undated, or drops a shared due date). A bare `--due` is an error on the default view. See [due dates](tasks.md#due-dates). |
| `--today` | Default view only: shorthand for `--due today`. |
| `--undated` | Default view only: shorthand for `--due none`. |
| `--start WHEN` | Set a start date on `-a`/`-e`, with the same values as `--due`. The item is hidden until that day, unless [`show_planned`](config.md) is on. On `-e`, `none`, `""`, or a bare `--start` clears it (on `-a` it adds the item without one, or drops a shared start date). See [start dates](tasks.md#start-dates). |
| `--planned` | Default view only: show only not-done items that start after today, with their subtasks and parents. Combines with the other filters and `--all`. |
| `--every RULE` | Repeat the item on `-a`/`-e`: `day`, `week`, a weekday, `N days`, or `N weeks`. Marking it done adds the next one. On `-e`, `none`, `""`, or a bare `--every` stops it (on `-a` it adds the item without a rule, or drops a shared rule). See [recurring tasks](tasks.md#recurring-tasks). |
| `-t, --text TEXT` | New text for `-e` (single id only). |
| `--desc TEXT` | Set a description on `-a`/`-e`. On `-e`, `none`, `""`, or a bare `--desc` clears it (on `-a` it adds the item without one, or drops a shared description). |
| `--under ID` | With `-a`: nest the new item under item `ID`, in that item's list if you give no `LIST`. With `-e` (single id only): nest the item under item `ID`, moving it to that item's list if needed; `--under ""` moves it to the top level. With a `LIST`, `ID` must be in it. With several `-a`, it nests every item only when it comes before the first `-a`. See [subtasks](tasks.md#subtasks). |
| `--before ID` | Place the item just above item `ID`. Needs `default_sort manual`, else exit 1. With `-a`: goes in `ID`'s list and under its parent, so `LIST` can be omitted; can't combine with `--under`. With `-e` (single id only): `ID` must be a sibling; can't combine with `--under`. Moving a subtask renumbers its siblings. See [manual order](tasks.md#manual-order). |
| `--after ID` | Like `--before`, but places the item just below item `ID`. Can't combine with `--before`. |
| `--all` | Default view or `--prune`: include sublists (or every list when no `LIST`). |

A modifier that doesn't apply to the chosen action is an argument error
(exit 2), e.g. `tk -d 6 --tag urgent`.

### Modifiers with several `-a`

When `-a` is repeated, a modifier applies to the `-a` before it. Modifiers
before the first `-a` are shared by every item.

```bash
tk work -a "call bob" -p high --due fri -a "milk" -p low
tk work -p low --tag home -a "milk" -a "eggs" --due tomorrow
```

In the second call, `milk` is low priority and tagged `home`. `eggs` is also low
and tagged `home`, and is due tomorrow.

- A value after an `-a` replaces the shared one, except `--tag`, which adds to
  the shared tags: `tk work --tag work -a "x" --tag urgent` gives `x` the tags
  `work` and `urgent`.
- `--under` binds the same way. `tk --under 5 -a "Cut branch" -a "Tag build"`
  nests both items under 5. With `--under 5` last, only `Tag build` is nested.
- `--before` and `--after` bind the same way. With several `-a` after
  `--after 5`, the items follow 5 in `-a` order.
- A clear value (`--due none`, `--start none`, `--every none`,
  `--desc none`) after an `-a` drops the shared value for that item.
- Two `--due` in the same spot are an error (exit 2), also when both come before
  the first `-a`.
- Without a `LIST`, items with `--under` go to their parent's list and the rest
  go to the default list. With a `LIST`, every `--under` id must be in it.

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
| `tk -d 5` | mark item 5 done, in whichever list it is | an id needs no `LIST` |
| `tk work -d 5` | mark item 5 done, only if it is in `work` | an explicit `LIST` limits the lookup |
| `tk work` | view `work` | no action flag: default view |
| `tk work -a "Ship it"` | add to `work` | explicit `-a` |
| `tk -a "x" -a "y"` | add two items to `inbox` | no `LIST` or id: `inbox`; `-a` is repeatable |
| `tk -a "x" --under 5` | add a subtask to item 5, in its list | `--under` takes an id |
| `tk -a "x" -p high -a "y"` | add `x` as high, `y` as medium | a modifier binds to the `-a` before it; see [several `-a`](#modifiers-with-several--a) |
| `tk -mv later 5` | move item 5 to `later` | an id needs no `LIST` |
| `tk -mv later` | move everything in `inbox` to `later` | no `LIST` or id: `inbox` |
| `tk buy milk` | error (exit 2) | `buy` fills `LIST`; `milk` has nowhere to go |
| `tk "buy milk"` | error (exit 1) | one token is the list name `buy milk`, which doesn't exist |

### One option group per call

Every command falls into exactly one group:

1. **List management**: `-n`, `--delete`, `--rename`, `-l`, `--prune`,
   `--migrate`, `--agenda`, `--find`, `--log`, `--stats`, `--trash`,
   `--restore`, `--undo`
2. **Item action**: `-a`, `-rm`, `-d`, `-u`, `-i`, `-e`, `-D`, `-mv`, `--copy`
3. **Config**: `--config`
4. **Saved views**: `--view`, `--save-view`, `--drop-view`, `--views`
5. **Default view**: nothing from the groups above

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
(`tk -d 6 -i 7 -rm 8`). The same id can't appear under two of them.

## Batches and partial success

`-d`/`-i`/`-u`/`-rm`/`-e`/`-mv`/`--copy` take several ids, which can be in
different lists. A missing id prints a warning and the rest of the batch still
runs; the call exits `1` if any id failed:

```console
$ tk -d 6.1 99
✓ done #6.1 Write report (work)
warning: no item with id 99.
```

With a `LIST`, the warning names it: `no item with id 99 in list 'work'.`

`--restore` works the same way with trash numbers:

```console
$ tk --restore 1 9
✓ restored #6 Ship v2 (work)
warning: no item numbered 9 in the trash.
```

`-e` applies the same modifiers to every item, in the order given:

```bash
tk -e 6 7.1 8 -p high --add-tag urgent
```

When `-e` gets only one id and it's missing, that's an error rather than a
warning: nothing is saved and the call exits `1`. `-t`, `--under`,
`--before`, and `--after` take a single id, so giving any of them with several
is an argument error (exit 2).

## Item ids

Every top-level item has a number that is unique across all of your lists, so
`tk -d 6` finds item 6 wherever it is. A subtask's id is its parent's id plus
its position under it (`6.1`, `6.2`, `6.2.1`).

The number of a top-level item stays the same when the list is sorted, when
other items are removed, and when the item is moved to another list, or removed
and restored. Numbers of removed, pruned, or deleted items aren't given to new
items. Only [undoing](lists.md#undo) an `-a` makes its number available again.

An item gets a different id when you:

- nest it under another item with `-e --under` (its old number is retired)
- move a subtask to the top level, with `-e --under ""` or `-mv`

A copy made with `--copy` always has a new id.

The position of a subtask changes when its siblings are removed or re-sorted, so
check it before reusing it in a later command. The same goes for the numbers in
`--trash`: they shift whenever something is removed, restored, or undone, so
check `--trash` before each `--restore`.

### Where an id is looked up

Without `LIST`, taskli looks in every list. With `LIST`, it looks only in that
list, and not in its sublists.

If an id isn't found and a list file couldn't be read, the item may be in that
file:

- If the file is on an older schema, the command stops with an error asking you
  to run [`tk --migrate`](config.md#upgrading-files), and changes nothing.
- Otherwise a warning names the list that wasn't searched.

If the same id is in more than one list, e.g. because you copied a list file by
hand, the id fails with a message naming the lists. Give `LIST` to pick one.
If two items in one list have the same id, which only editing a list file by hand
can cause, that id fails until you give each item its own in the file.

## Moving and copying

`-mv` and `--copy` carry an item's whole subtree to the target list and keep its
original creation time. `-mv` also keeps the id of a top-level item, and the
status and completion time of the item and its subtasks. `--copy` gives the copy
a new id and resets them all to not started. See
[moving and copying items](lists.md#moving-and-copying-items).

## Exit codes

| Code | Meaning |
|---|---|
| `0` | Success, including when `-e --under` moved the item to another list. |
| `1` | A domain error (missing list or item, an id that more than one item has, invalid value, `--before`/`--after` without `default_sort manual`, outdated schema), another command was still changing your lists after a 10-second wait, any id or trash number in a batch failed, or `--undo` had nothing to undo, refused to overwrite a later change, or couldn't finish. |
| `2` | Invalid command line (unknown flag, modifier not valid for the action, `LIST` given with `--undo`). |
