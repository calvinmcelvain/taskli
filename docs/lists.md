# Lists and sublists

Each list is one JSON file in `$TASKLI_PATH` (default `~/.taskli`), so your
data is readable, greppable, and easy to back up. `tk --path` prints the
directory in use.

If a list file is a symlink, saving updates the file it points to and keeps the
link. Commands use the `.taskli.lock` file in the same directory to take turns;
you can ignore it. A command that is killed while saving can leave a
`.taskli-*.tmp` file next to the list. Your list is intact, and the leftover is
safe to delete when no `tk` command is running.

The `.taskli.next-id` file holds the next [item id](reference.md#item-ids). Keep
it with your lists when you back them up or copy them. Without it, taskli
continues from the highest id still in your lists or trash, so the id of a
permanently deleted item can come back.

The `.daily-counts.json` file holds the history behind the
[`--stats` trend](tasks.md#done-log-and-stats). `--undo` leaves it as it is.

## Creating lists

Lists are created the first time you add to them:

```bash
tk groceries -a "Oat milk"       # creates 'groceries'
tk groceries --new --color teal  # or create one explicitly, with a color
```

`inbox` (the [`default_list`](config.md)) exists from the first run.

A list name can't start with `@`, because `tk @name` runs a
[saved view](tasks.md#saved-views). It also can't be `.`, `..`, `con`, `prn`,
`aux`, or `nul`. Rename an existing `@` list file by hand; until then only its
item ids reach it.

## Sublists

Join names with a `.` to nest a list under another:

```bash
tk work.meetings -a "Review roadmap"
```

<img src="assets/lists.svg" alt="tk --lists showing groceries, home, inbox, and work, with meetings nested under work" width="760">

- Nesting is capped at **2 sublist levels**, i.e. three name segments
  (`work.meetings.standup`). A fourth is an error.
- **Missing parents are created automatically.** `tk work.meetings -a ...`
  makes an empty `work` first.
- A list view shows only that list's own items. Add `--all` to include every
  descendant as a tree:

<img src="assets/hero.svg" alt="tk work --all showing the work tasks with their subtasks, followed by the work.meetings sublist" width="760">

- Item ids are unique across lists, so you can act on anything in the tree by
  its id alone: `tk -d 9`.
- Filters apply to every section: `tk work --all -p high` filters `work`
  *and* its sublists. A sublist with no matches still renders, just empty.

<img src="assets/filter.svg" alt="tk work --all -p high showing only the high-priority tasks in work and work.meetings" width="760">

Without `LIST`, `tk --all` shows every list.

## Cascading actions

`--delete` and `--rename` on a parent act on every descendant:

```console
$ tk work --delete
delete list 'work' and its 1 sublist(s) (work.meetings) and all their items? [y/N]: y
deleted list 'work' and 1 sublist(s).

$ tk work --rename job
renamed 'work' to 'job' and 1 sublist(s).
```

If the renamed list is your `default_list`, the config follows the new name.

## Colors

Pick one of 16 colors with `--color`, either when creating a list or on its
own to recolor one:

`white` `red` `coral` `orange` `yellow` `lime` `green` `teal` `cyan` `sky`
`blue` `indigo` `violet` `purple` `magenta` `pink`

```bash
tk groceries --new --color teal
tk work --color coral
```

A new sublist inherits the nearest ancestor's color unless you pass
`--color`. Turn that off with `tk --config inherit_sublist_color false`.

## Moving and copying items

```bash
tk -mv later 6 9       # move items 6 and 9 into 'later', from any list
tk work --copy later   # copy everything in 'work' (omit ids for the whole list)
```

- A moved item keeps its id, status, and completion time, and so do its
  subtasks. If you move a subtask by itself, it becomes a top-level item with a
  new id.
- A copy gets a new id and starts as not started, and so do its subtasks.
- The target list (and any missing parents) is created on demand.
- Copied and moved items keep their original creation time, so under the default
  sort they land by that time rather than always last.

If the target already has another item with the same id, which can happen after
copying a list file by hand, the moved item gets a new one.

## Pruning

`tk work --prune` removes done items. `--all` extends it to sublists, or to
every list when you give no `LIST`. Set `tk --config auto_prune true` to
prune whenever you view a list.

Pruned items skip the trash, so only [`--undo`](#undo) can bring them back, and
only while its history lasts. To send them to the [trash](#trash) instead, set
`tk --config prune_to_trash true`.

## Trash

`-rm` moves items, with their subtasks, to the trash. `tk --trash` shows what's
there from every list, newest first, and `tk --restore` puts items back by
number:

```console
$ tk -rm 6
✓ removed #6 Ship v2 (work)

$ tk --trash
┏━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━┓
┃ # ┃ Task       ┃ From          ┃ Removed          ┃
┡━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━┩
│ 1 │ ☐ Ship v2  │ work / 6      │ 2026-12-12 14:03 │
│ 2 │ ☐ Oat milk │ groceries / 1 │ 2026-12-11 09:40 │
└───┴────────────┴───────────────┴──────────────────┘

$ tk --restore 1
✓ restored #6 Ship v2 (work)
```

- `--restore` takes the number in the `#` column, not the item's id. `1` is the
  most recent removal; items removed in one call are numbered in the order you
  gave them. Numbers shift as the trash changes. Give several to restore them
  together: `tk --restore 1 3`.
- A top-level item gets its old id back, unless an item in one of your lists has
  that id now.
- A subtask returns under its original parent if that still exists, or to the
  top level with a new id if not.
- A restored item keeps its status and dates.
- If its list was deleted, the list is created again. If the list was renamed
  with `--rename`, the item goes to the new name.
- Items stay in the trash for 30 days. Change that with
  [`trash_retention_days`](config.md); expired items are dropped the next time
  the trash is written.
- `--delete` doesn't use the trash. Only [`--undo`](#undo) can bring the list and
  its items back, and only while its history lasts.
- With `auto_prune` on, a restored item that is done is pruned again the next
  time you view its list.

## Undo

`tk --undo` reverts the last command that changed a list, the trash, or the
[config](config.md):

```console
$ tk -rm 6
✓ removed #6 Ship v2 (work)

$ tk --undo
undid: removed #6 Ship v2 (work)
```

It puts back every file that command changed and deletes any list it created.
Run it again to step back further. There is no redo.

- The last 10 commands can be undone. Change that with
  [`undo_depth`](config.md).
- Undoing an `-a` also takes back the new item's id, so the next item you add
  gets that id.
- Viewing a list isn't a step of its own. If `auto_prune` removes items while
  you view a list, the next `--undo` brings them back together with the last
  command's changes.
- If a file has changed since the last recorded command, e.g. edited by hand or
  by a sync tool, `--undo` names it and changes nothing, rather than overwrite
  it. Commands you run after that can still be undone.
- If a command warns that it couldn't save the undo history, or is killed before
  it finishes, its changes may be missing from the history. `--undo` would then
  revert an earlier command, or refuse if both changed the same file.
- If an undo is interrupted, say by a full disk, run `tk --undo` again to finish
  it.
- If the command deleted a list that was a symlink, the list comes back as a
  regular file.
- `--migrate` can't be undone, and it clears the history when it upgrades a
  file.
- The history is kept in `.undo/` in the storage directory. It holds copies of
  changed files, including deleted items. `tk --config undo_depth 0` erases it
  and turns undo off.
