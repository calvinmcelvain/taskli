# Configuration

Settings live in `$TASKLI_PATH/.taskli.json` (next to your lists,
`~/.taskli/.taskli.json` by default). Edit it by hand or with `tk --config`:

```bash
tk --config                          # show every setting
tk --config default_priority         # show one
tk --config default_priority high    # change one
```

`tk --config` shows each setting's value with a short description of what it
does. `tk --config KEY` prints only the value.

| Key | Values | Default | Description |
|---|---|---|---|
| `default_list` | any name | `inbox` | List used when `LIST` is omitted and there is no item id to find the list by. |
| `default_priority` | `low` `medium` `high` | `medium` | Priority for new items when `-p` is omitted. |
| `default_color` | a [color](lists.md#colors) | `white` | Color for lists created without `--color`. |
| `default_sort` | `created_at` `priority` `tags` `due_date` `manual` | `created_at` | Sort key for items. Changing it re-sorts every list. `due_date` puts undated items last. `manual` keeps the order you set with `--before`/`--after`, and switching to another key re-sorts and overwrites it. See [manual order](tasks.md#manual-order). |
| `auto_prune` | `true` `false` | `false` | Remove done items whenever a list is viewed. |
| `silent_prune` | `true` `false` | `false` | With `--prune` and `after_change list`, print only the line for each pruned item and skip re-rendering the lists. Doesn't affect `auto_prune`. |
| `prune_to_trash` | `true` `false` | `false` | Send pruned items to the [trash](lists.md#trash) instead of deleting them. Covers `--prune` and `auto_prune`. |
| `trash_retention_days` | `0` to `36500` | `30` | Days to keep items in the trash. `0` or `none` keeps them forever. Expired items are dropped the next time the trash is written. |
| `undo_depth` | `0` to `100` | `10` | How many commands [`tk --undo`](lists.md#undo) can step back through. `0` turns undo off and deletes its history. |
| `after_change` | `quiet` `line` `list` `last-view` | `line` | What prints after a command changes items. See [Output after a change](#output-after-a-change). |
| `show_reminders` | `true` `false` | `true` | Print an "N overdue, M due today" line above commands. [Planned](tasks.md#start-dates) tasks and their subtasks aren't counted. Skipped for `--agenda` and for changes under `after_change last-view`. |
| `show_planned` | `true` `false` | `false` | Show [planned](tasks.md#start-dates) tasks with current ones in the default view, filtered and saved views, and the TUI Tasks tab. Reminders and `--agenda` don't change. |
| `agenda_window` | `today` `week` `overdue` or `N` | `week` | Default window for `tk --agenda`. `N` is a number of days, up to 36500. |
| `agenda_include_overdue` | `true` `false` | `true` | Whether `--agenda` windows also list items already overdue. |
| `log_window` | `today` `week` `month` or `N` | `week` | Default window for [`tk --log` and `tk --stats`](tasks.md#done-log-and-stats), and the TUI's [Done tab](tui.md#done). `N` is a number of days, up to 36500. |
| `inherit_sublist_color` | `true` `false` | `true` | New sublists inherit the nearest ancestor's color. |
| `sublist_delimiter` | `.` `/` `-` `\|` | `.` | Character used to type and display nested names. |
| `tui_theme` | a theme name or `none` | unset | [Theme](tui.md#theme) of `tk --ui`. Unset or `none` uses Textual's default, and `tk --config tui_theme` prints `None`. Any name is accepted. |

> [!WARNING]
> `sublist_delimiter` is a display and input choice; storage always uses `.`.
> Changing it can stop existing nested names containing the old character from
> resolving as sublists until you rename them. The configured character can
> never appear inside a single list name (with `-`, `my-list` means sublist
> `list` under `my`).

> [!NOTE]
> With `auto_prune` and `prune_to_trash` both on, a corrupted trash file makes
> viewing a list with done items fail. The items stay in the list rather than
> being lost.
>
> With `auto_prune` on, viewing a list with done items changes it, so the view
> waits its turn if another command is changing your lists.

[Saved views](tasks.md#saved-views) aren't settings. They live in
`$TASKLI_PATH/.saved-views.json`, which you manage with `--save-view` and
`--drop-view`, not `--config`.

An unknown key or invalid value is an error (exit 1):

```console
$ tk --config nope
error: 'nope' is not a config key.

$ tk --config auto_prune sortof
error: 'sortof' is not a valid value for 'auto_prune'.
```

## Output after a change

`after_change` picks what `-a`, `-e`, `-d`/`-i`/`-u`/`-rm`, `-mv`, `--copy`,
`--prune`, `--restore`, and `--undo` print. `--new`, `--color`, `--rename`,
`--delete`, and `--config` keep their own output.

| Mode | Prints |
|---|---|
| `quiet` | Warnings only. |
| `line` | One line per changed item, then warnings. |
| `list` | The `line` output, then every changed list (only the target for `-mv` and `--copy`, every pruned list for `--prune`, every changed list that still exists for `--undo`). |
| `last-view` | The `line` output, then your last default view or `--agenda` again. |

Warnings and exit codes are the same in every mode. A `line` reads action,
id, text, then list:

```console
$ tk -d 6.1
✓ done #6.1 Write report (work)
```

`-d`/`-i`/`-u`/`-rm` show the [id](reference.md#item-ids) you gave. `-a`, `-e`,
`-mv`, `--copy`, and `--restore` show the id the item has now (for
`-mv`/`--copy`, its id and list in the target). `--prune` shows the id each
removed item had before the prune. When there is nothing to remove, `--prune`
prints `nothing to prune.` once, however many lists it covers. `--undo` prints
an `undid:` line for each item change of the command it reverted, worded like
a `line` without the `✓`, such as `undid: removed #6 Write report (work)`.
For list-level commands, it repeats their message.

`last-view` replays the last default view (with its `LIST`, `--all`, and
filters) or `--agenda` (with its window) you ran. With no recorded view, or
one that can no longer be shown (its list was deleted), you get the `line`
output alone. `--restore` and `--undo` also print only the `line` output when
`auto_prune` is on, because replaying the view could prune a done item you just
brought back.

## Upgrading files

If you upgrade taskli and a list, config, or trash file uses an older schema,
taskli stops with an error telling you to run `tk --migrate`. It never rewrites
your files on its own.

> [!WARNING]
> Migrating can't be undone, and it clears the [`--undo`](lists.md#undo)
> history. Copy your storage directory first. `tk --path` prints where it is.

Files written by taskli 1.x get new item ids when you migrate them. An id used
to be an item's position in its list, so every list had its own item 1. Now each
top-level item has a number that is
[unique across all lists](reference.md#item-ids).

- Items are numbered one list after another, with the lists in name order. Item
  2 of `work` might become item 14. Subtasks are renumbered under the new id of
  their parent.
- Items in the trash get new ids too. `tk --restore` still puts them back in the
  same list and under the same parent.
- This happens once. Afterwards an item keeps its id, so check your lists for
  the new ids and update any scripts or notes that use the old ones.

Running `tk --migrate` again is safe: it skips files that are already current.
If it was interrupted, run it again to finish.
