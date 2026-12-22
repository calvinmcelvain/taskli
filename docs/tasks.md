# Working with tasks

## Status

Every item is in one of three states, shown by the marker before its id:

<img src="assets/states.svg" alt="tk -i 2 and tk -d 3, then tk work showing one task not started, one in progress, and one done" width="760">

| Marker | State | Set with |
|---|---|---|
| `☐` | not started | `-u` |
| `■` (cyan) | in progress | `-i` |
| `■` (dim, struck through) | done | `-d` |

`-u` resets an item from either done or in progress. Marking a parent done
does **not** touch its subtasks.

## Priorities

`low`, `medium` (default), or `high`, set with `-p`:

```bash
tk work -a "Ship v2" -p high   # added as item 6
tk -e 6 -p low
tk -e 6 7.1 8 -p high          # same change to several items, in any list
tk work -p high                # filter: show only high priority
```

Every item has an [id](reference.md#item-ids) that is unique across your lists,
so `-e` and the other flags that take one don't need the list name.

Change the default with [`default_priority`](config.md).

To add several items with different settings in one call, put each modifier
after its `-a`:

```bash
tk work -a "call bob" -p high --due fri -a "milk" -p low
```

Modifiers before the first `-a` are shared. See
[several `-a`](reference.md#modifiers-with-several--a) for the rules.

## Tags

Items carry any number of free-form tags. `--tag` is **dual-purpose**:

```bash
tk work -a "Ship v2" --tag urgent --tag release   # set on add
tk -e 6 --tag blocked                              # replace all tags
tk -e 6 --add-tag review                           # append, keep the rest
tk work --tag urgent                               # filter the view
```

Filters match one tag, exactly, case-insensitively.

> [!IMPORTANT]
> `-e --tag` **replaces** the entire tag list. Use `--add-tag` to append.

## Due dates

`--due` sets a due date on `-a`/`-e` and filters on the default view.

| Value | Meaning |
|---|---|
| `today`, `tomorrow`, `next-week` | Relative to today. `next-week` is 7 days out, and can also be typed `"next week"`. |
| `N days`, `N weeks` | e.g. `"3 days"`, `"2 weeks"`. `"in 3 days"` means the same. |
| `monday` ... `sunday` (or `mon` ... `sun`) | The closest upcoming one; naming today's weekday means next week. |
| `next fri` (any weekday) | That day in the next Monday-to-Sunday week. |
| `eow` | Friday: today if it is Friday, or the coming Friday on a weekend. |
| `eom` | The last day of this month. |
| `dec 20`, `december 20`, `12-20` | The next time that day comes around, today included. |
| `MM-DD-YYYY` | An explicit date. |

```bash
tk work -a "Submit timesheet" --due friday   # added as item 7
tk -e 7 --due "3 days"
tk -e 7 --due "next fri"
tk work -a "Book flights" --due 12-20
```

Put quotes around a value with a space in it. Upper and lower case both work.

`next fri` can be later than `fri`. On a Wednesday, `fri` is two days away and
`next fri` is the Friday after that.

Without a year, a date is never in the past: on December 21, `dec 20` means
next year. For a past date, type the full `MM-DD-YYYY`.

To **clear** a due date, edit the item with `--due none`, `--due ""`, or a
bare `--due`:

```bash
tk -e 7 --due none
tk -e 7 --due ""
tk -e 7 --due
```

`none` and a blank value are case-insensitive and ignore surrounding
whitespace. The bare form exists because some Windows shells drop an
empty-string argument, so `--due ""` can arrive as a bare `--due`. On `-a`
these forms are accepted: the item is added undated, and after an `-a` they drop
a shared due date for that item.

The `Due` column turns **red** when an item is overdue and **yellow** when
it's due today (done items are never highlighted).

### Filtering by due date

On the default view `--due` is repeatable and the values **OR** together:

```bash
tk work --due overdue                # only overdue items
tk work --due today --due tomorrow   # due today or tomorrow
tk work --today                      # shorthand for --due today
tk work --undated                    # not-done items with no due date
tk work --undated --due today        # undated, or due today
tk --today --all                     # across every list
```

A date matches that exact day. `--due eow` shows items due on Friday, not
everything due by Friday.

`--due overdue`, `--today`, and `--undated` are filter-only; `-a`/`-e` reject
them. `--due none` filters for undated items on the default view, but on
`-a`/`-e` it clears the due date (see above). A bare or blank `--due` is
rejected on the default view, since there is nothing to filter on.

### Across every list

[`tk --agenda`](reference.md#--agenda) gathers everything due from all lists
into one chronological table:

<img src="assets/agenda.svg" alt="tk --agenda listing due tasks from every list in date order, with list, priority, and due date" width="760">

If any tasks [start](#start-dates) within the agenda's window, a second table
headed `planned` lists them by start date.

When anything is overdue or due today, a one-line reminder also prints
above other commands. Turn it off with `tk --config show_reminders false`.

### Searching every list

`tk --find TEXT` fuzzy-searches item text and descriptions across all lists,
subtasks included:

```bash
tk --find report
tk --find qrev
tk --find "quarterly review"
```

- The characters of each word must appear in order, but not next to each
  other, and case is ignored. `qrev` matches `quarterly review`; a typo like
  `quartly` does not.
- Several words must all match, in any order. Each word can match the text or
  the description.
- Done items and [planned](#start-dates) items are included.
- Results come in a table like the agenda's, best match first. Text matches
  rank above description-only matches; ties go by list, then id. Each id works
  directly with `-d`, `-e` and the other item actions.
- `LIST` is ignored and modifiers are rejected. Blank `TEXT` is a usage error.
- With no match, it prints `no items match "TEXT".`
- The search is recorded as the last view, so `after_change last-view` shows
  it again after a change.

## Start dates

`--start` hides a task until the day you can work on it. Set it on `-a`/`-e`,
with any value from the [due date table](#due-dates):

```bash
tk work -a "Renew passport" --start "3 days" --due "10 days"   # item 12
tk -e 12 --start "next mon"
```

<img src="assets/planned.svg" alt="Adding a task with a start date and a due date, then tk --agenda showing it in the planned table below the due table" width="760">

Until that day the task is **planned**. It is left out of the default view, the
reminder line, and the agenda's due tasks. The view ends with a line saying how
many planned tasks it hid:

```
2 planned tasks hidden (--planned shows them).
```

To show planned tasks in the view along with current ones, run
`tk --config show_planned true`. This covers the default view, `--all`,
filtered and saved views, and the TUI's Tasks tab. In the CLI each planned task
is marked `(starts YYYY-MM-DD)`, and the hidden count goes away. The reminder
line and `--agenda` don't change, so the rules below for them still apply; with
the setting on, views hide nothing because of a start date.

`--planned` shows only the planned tasks, each with its start date. A planned
subtask appears under its parent. It combines with the other filters:

```bash
tk work --planned               # planned tasks in work
tk work --planned --tag urgent  # only those tagged urgent
tk --planned --all              # across every list
```

- A planned task hides all of its subtasks too. A due date on one of them isn't
  in the view, the reminder line, or the agenda's due tasks until the parent
  starts, even if it's overdue.
- A planned subtask of a visible task is hidden by itself.
- A task in progress is hidden too if its start date is after today. A done task
  isn't.

To **clear** a start date and show the task again, use `-e` with `--start none`,
`--start ""`, or a bare `--start`:

```bash
tk -e 12 --start none
```

On `-a` these forms add the task without a start date, and after an `-a` they
drop a shared start date for that task.

## Recurring tasks

`--every` makes a task come back. Set it on `-a`/`-e`:

| Rule | Repeats |
|---|---|
| `day` | Every day. |
| `week` | Every 7 days. |
| `monday` ... `sunday` (or `mon` ... `sun`) | Every week on that day. |
| `N days`, `N weeks` | e.g. `"3 days"`, `"2 weeks"`, up to 36500 days. |

There is no `month`. Put quotes around a value with a space in it.

```bash
tk home -a "Water plants" --every week --due fri   # item 142
tk home -a "Take out bins" --every mon             # item 143
tk -e 143 --every "10 days"
```

When you mark a recurring item done, the next one is added in the same list,
under the same parent:

```console
$ tk -d 142
✓ done #142 Water plants (home)
└── next due 2026-12-25 as #144
```

The new item has a new id. It keeps the text, priority, tags, description, and
rule.

- The next due date is the first date on the schedule after both the old due
  date and today. A weekly Friday task stays on Fridays whether you finish it
  early or late, and missed dates are skipped. A daily task due Monday and
  finished on Thursday is next due on Friday.
- A due date is optional. Without one, the next one is due one step after the
  day you finished it.
- A start date moves by the same number of days as the due date.
- Subtasks are copied as not started, and their due and start dates move by the
  same number of days.
- The rule moves to the next item. The finished one no longer recurs, and `-u`
  on it leaves the next one in place. Remove that one with `-rm`, or use
  `tk --undo` instead of `-u` to revert both.
- A dim `↻` after the text marks a recurring item, and `-D` shows its rule.
- `--copy` copies the rule too, so both items recur.
- If a recurring subtask is under a recurring parent, its finished copies come
  back as not started when the parent repeats.

To **stop** a recurrence, use `-e` with `--every none`, `--every ""`, or a bare
`--every`:

```bash
tk -e 142 --every none
```

On `-a` these forms add the item without a rule, and after an `-a` they drop a
shared rule for that item.

## Descriptions

`--desc` attaches longer notes to an item. A dim `¶` after the task text marks
items that have one, and `-D` shows it in full:

```bash
tk work -a "Ship v2 release" --desc "Cut the branch, then tag the build."
tk -D 6   # the id the item was added with
```

To clear a description, use `-e` with `--desc none`, `--desc ""`, or a bare
`--desc` (the bare form is there for Windows shells that drop an empty-string
argument):

```bash
tk -e 6 --desc none
```

> [!NOTE]
> Because `none` clears, a description that is literally the word "none"
> can't be set. On `-a` a clear value is accepted and the item is added
> without a description, dropping a shared one if it follows an `-a`.

<img src="assets/details.svg" alt="tk -D 6 showing the full details of a task, including its priority, due date, description, and subtasks" width="760">

## Subtasks

Any item can have **subtasks**, nested to any depth. Add one with `--under`:

```bash
tk work -a "Ship v2 release"            # item 6
tk -a "Cut release branch" --under 6    # becomes 6.1
tk -a "Tag the build" --under 6         # becomes 6.2
```

The new subtask goes in its parent's list, so `--under` needs no `LIST`.

With several `-a`, put `--under` before the first one to nest every item:

```bash
tk --under 6 -a "Cut release branch" -a "Tag the build"
```

After an `-a`, it nests only that item. See
[several `-a`](reference.md#modifiers-with-several--a).

A subtask's id is its parent's id plus its position under it (`6.1`, `6.2`,
`6.2.1`), and every id-taking flag accepts it (`tk -d 6.2`). Unlike the number
of a top-level item, the position can change, e.g. when an earlier subtask is
removed.

Move an existing item with `-e`:

```bash
tk -e 7 --under 6       # nest item 7 under item 6
tk -e 6.2 --under ""    # promote back to the top level, with a new id
```

If the two items are in different lists, the first one moves to the second one's
list, and the confirmation says where it came from:

```console
$ tk -e 9 --under 6
✓ updated #6.3 Review roadmap (work)
└── moved from 'work.meetings', where it was #9
```

With a `LIST`, both items must be in it: `tk work -e 9 --under 6` is an error
here, because item 9 isn't in `work`.

- Removing a parent removes its whole subtree. It all goes to the
  [trash](lists.md#trash) as one entry, so `tk --restore` can bring it back.
- `--prune` only removes a done item when **everything under it** is done.
- [`-mv`/`--copy`](lists.md#moving-and-copying-items) carry the subtree along. A
  subtask moved or copied by its own id becomes a top-level item with a new id.

## Sorting

Items sort by creation time by default. `tk --config default_sort <key>`
changes that to `priority`, `tags`, or `due_date` (undated last) and
re-sorts every list. Editing an item does not re-sort until the next add.
Sorting moves top-level items without changing their ids, so the ids in a list
aren't always in order.

### Manual order

`tk --config default_sort manual` keeps items in the order they are stored,
and new items go at the bottom. Place items yourself with `--before` and
`--after`:

```bash
tk -e 151 --before 142        # move item 151 above item 142
tk -a "x" --after 142.1       # add x right below subtask 142.1
```

- `--before` and `--after` are an error (exit 1) under any other
  `default_sort`.
- With `-a`, the anchor decides where the item goes: its list and its parent.
  `LIST` can be left out, and `--under` can't be combined with them.
- With `-e`, give one id. The anchor must be its sibling (same list, same
  parent), and `--under` can't be combined with them.
- Moving a subtask renumbers its siblings.
- Switching to another sort re-sorts every list and overwrites the order.

## Done log and stats

`tk --log [WINDOW]` shows completed tasks grouped by the day you finished them,
newest first. `tk --stats [WINDOW]` summarizes them: the total, completions per
week, how many were late, what is overdue now, streaks, counts per list and per
tag, and a trend.

```bash
tk --log              # the configured log_window
tk --log today
tk --stats month
tk --stats 90         # the last 90 days
```

| Window | Covers |
|---|---|
| `today` | Today. |
| `week` | The last 7 days, today included (default, via [`log_window`](config.md)). |
| `month` | The last 30 days. |
| `N` | The last `N` days (up to 36500). |

Both cover every list, subtasks, and the [trash](lists.md#trash), and ignore
`LIST`. A pruned item is gone from them unless
[`prune_to_trash`](config.md) is on, and any trashed item drops out once
`trash_retention_days` expires it.

- **Per week** is the window's completions scaled to 7 days.
- **Completed late** counts tasks finished after their due date.
- A **streak** is a run of days with at least one completion. It looks past the
  window, and a day with nothing done yet doesn't end the current streak until
  the day is over.

The **trend** shows overdue and open counts over the window, at most the last 60
days of it. The counts are only recorded after a command that changes files, so:

- There is no history from before the first recorded day.
- Today always shows the current counts, unless a list can't be loaded.
- An earlier day with no record repeats the one before it.
- 365 days are kept, in `$TASKLI_PATH/.daily-counts.json`.
- `--undo` doesn't revert them.

## Saved views

A saved view stores the flags of a default view, `--agenda`, or `--find` under
a name, so you can run it again with one word. Names use letters, digits, `_`,
and `-`.

```bash
tk work -p high --tag planned --save-view focus
# saved view 'focus': work -p high --tag planned
tk @focus                  # same as tk --view focus
```

- `--save-view NAME` goes on the command to save, and stores its flags as
  typed, `LIST` included. Saving over an existing name replaces it. A view
  saved without a `LIST` uses the [`default_list`](config.md). Spell flags
  out when saving (`--agenda`, not `--ag`), or the save is an error.
- `tk @NAME` and `tk --view NAME` print what the stored flags print, and record
  the last view the same way.
- Flags you type with a view are merged in and win. Repeatable flags (`--tag`,
  `--due`, `-t`) add to the view's; a single value replaces the view's. A
  `LIST` can only follow `--view`: `tk --view focus home` swaps the list, while
  `tk @focus home` is an argument error.
- `tk --views` lists the saved views, `tk --drop-view NAME` removes one, and
  [`tk --undo`](lists.md#undo) reverts a save or a drop. An unknown name is an
  error (exit 1).

Limits:

- Only the default view, `--agenda`, and `--find` can be saved. A view can't
  hold an item action, and can't use another view.
- A typed value equal to a flag's default can't override the view's, so there
  is no way to turn off a view's `--all` from the command line.
- A view that holds `--agenda` or `--find` doesn't combine with the other one
  typed on the command line.
- A view keeps its list name as typed, so changing
  [`sublist_delimiter`](config.md) can break a view that names a nested list.
- Views live in `$TASKLI_PATH/.saved-views.json`, not the
  [config file](config.md), so `tk --config` doesn't list them. The file is
  created by the first save; without it there are no views.
