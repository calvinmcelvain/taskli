# Working with tasks

## Status

Every item is in one of three states, shown by the marker before its id:

![States](assets/states.svg)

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
tk work -a "Ship v2" -p high
tk work -e 1 -p low
tk work -e 1 2.1 3 -p high   # same change to several items
tk work -p high              # filter: show only high priority
```

Change the default with [`default_priority`](config.md).

## Tags

Items carry any number of free-form tags. `--tag` is **dual-purpose**:

```bash
tk work -a "Ship v2" --tag urgent --tag release   # set on add
tk work -e 1 --tag blocked                         # replace all tags
tk work -e 1 --add-tag review                      # append, keep the rest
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
tk work -a "Submit timesheet" --due friday
tk work -e 3 --due "3 days"
tk work -e 3 --due "next fri"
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
tk work -e 3 --due none
tk work -e 3 --due ""
tk work -e 3 --due
```

`none` and a blank value are case-insensitive and ignore surrounding
whitespace. The bare form exists because some Windows shells drop an
empty-string argument, so `--due ""` can arrive as a bare `--due`. On `-a`
these forms are accepted and do nothing: the item is added undated.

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

![Agenda](assets/agenda.svg)

If any tasks [start](#start-dates) within the agenda's window, a second table
headed `planned` lists them by start date.

When anything is overdue or due today, a one-line reminder also prints
above other commands. Turn it off with `tk --config show_reminders false`.

## Start dates

`--start` hides a task until the day you can work on it. Set it on `-a`/`-e`,
with any value from the [due date table](#due-dates):

```bash
tk work -a "Renew passport" --start "3 days" --due "10 days"
tk work -e 2 --start "next mon"
```

Until that day the task is **planned**. It is left out of the default view, the
reminder line, and the agenda's due tasks. The view ends with a line saying how
many planned tasks it hid:

```
2 planned tasks hidden (--planned shows them).
```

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
tk work -e 2 --start none
```

On `-a` these forms do nothing: the task is added without a start date.

## Descriptions

`--desc` attaches longer notes to an item. A dim `¶` after the task text marks
items that have one, and `-D` shows it in full:

```bash
tk work -a "Ship v2 release" --desc "Cut the branch, then tag the build."
tk work -D 1
```

To clear a description, use `-e` with `--desc none`, `--desc ""`, or a bare
`--desc` (the bare form is there for Windows shells that drop an empty-string
argument):

```bash
tk work -e 1 --desc none
```

> [!NOTE]
> Because `none` clears, a description that is literally the word "none"
> can't be set. On `-a` a clear value is accepted and the item is added
> without a description.

![Details](assets/details.svg)

## Subtasks

Any item can have **subtasks**, nested to any depth. Add one with `--under`:

```bash
tk work -a "Ship v2 release"
tk work -a "Cut release branch" --under 1     # becomes 1.1
tk work -a "Tag the build" --under 1          # becomes 1.2
```

Ids are dotted paths (`1`, `1.2`, `1.2.1`) and every id-taking flag accepts
them (`tk work -d 1.2`). Move an existing item with `-e`:

```bash
tk work -e 3 --under 1       # nest item 3 under item 1
tk work -e 1.2 --under ""    # promote back to the top level
```

- Removing a parent removes its whole subtree. It all goes to the
  [trash](lists.md#trash) as one entry, so `tk --restore` can bring it back.
- `--prune` only removes a done item when **everything under it** is done.
- `-mv`/`--copy` carry the subtree along.

## Sorting

Items sort by creation time by default. `tk --config default_sort <key>`
changes that to `priority`, `tags`, or `due_date` (undated last) and
re-sorts every list. Editing an item does not re-sort until the next add.
