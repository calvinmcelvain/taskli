# Lists and sublists

Each list is one JSON file in `$TASKLI_PATH` (default `~/.taskli`), so your
data is readable, greppable, and easy to back up. `tk --path` prints the
directory in use.

If a list file is a symlink, saving updates the file it points to and keeps the
link. Commands use the `.taskli.lock` file in the same directory to take turns;
you can ignore it. A command that is killed while saving can leave a
`.taskli-*.tmp` file next to the list. Your list is intact, and the leftover is
safe to delete when no `tk` command is running.

## Creating lists

Lists are created the first time you add to them:

```bash
tk groceries -a "Oat milk"       # creates 'groceries'
tk groceries --new --color teal  # or create one explicitly, with a color
```

`inbox` (the [`default_list`](config.md)) exists from the first run.

## Sublists

Join names with a `.` to nest a list under another:

```bash
tk work.meetings -a "Review roadmap"
```

![Lists](assets/lists.svg)

- Nesting is capped at **2 sublist levels**, i.e. three name segments
  (`work.meetings.standup`). A fourth is an error.
- **Missing parents are created automatically.** `tk work.meetings -a ...`
  makes an empty `work` first.
- A list view shows only that list's own items. Add `--all` to include every
  descendant as a tree:

![Tree view](assets/hero.svg)

- Section headers show the **full dotted name** (`work.meetings`), so you
  can act on it directly: `tk work.meetings -d 1`.
- Filters apply to every section: `tk work --all -p high` filters `work`
  *and* its sublists. A sublist with no matches still renders, just empty.

![Filtered tree view](assets/filter.svg)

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
tk work -mv later 2 3     # move items 2 and 3 into 'later'
tk work --copy later      # copy every item (omit ids for the whole list)
```

The target list (and any missing parents) is created on demand. Copied and
moved items keep their original creation time, so under the default sort
they land by that time rather than always last.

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
$ tk work -rm 2
✓ removed 2 Ship v2 (work)

$ tk --trash
┏━━━┳━━━━━━━━━━━━┳━━━━━━━━━━━━━━━┳━━━━━━━━━━━━━━━━━━┓
┃ # ┃ Task       ┃ From          ┃ Removed          ┃
┡━━━╇━━━━━━━━━━━━╇━━━━━━━━━━━━━━━╇━━━━━━━━━━━━━━━━━━┩
│ 1 │ ☐ Ship v2  │ work / 2      │ 2026-12-12 14:03 │
│ 2 │ ☐ Oat milk │ groceries / 1 │ 2026-12-11 09:40 │
└───┴────────────┴───────────────┴──────────────────┘

$ tk --restore 1
✓ restored 2 Ship v2 (work)
```

- `1` is the most recent removal; items removed in one call are numbered in the
  order you gave them. Numbers shift as the trash changes. Give several to
  restore them together: `tk --restore 1 3`.
- An item returns under its original parent if that still exists, or to the
  top level if not. It keeps its status and dates.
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
$ tk work -rm 3
✓ removed 3 Ship v2 (work)

$ tk --undo
undid: removed #3 from 'work'.
```

It puts back every file that command changed and deletes any list it created.
Run it again to step back further. There is no redo.

- The last 10 commands can be undone. Change that with
  [`undo_depth`](config.md).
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
