<div align="center">

# taskli

**Nested task lists for your terminal.**
One command, one JSON file per list, and output that's actually nice to read.

[![PyPI](https://img.shields.io/pypi/v/taskli-cli)](https://pypi.org/project/taskli-cli/)
[![CI](https://github.com/calvinmcelvain/taskli/actions/workflows/ci.yml/badge.svg)](https://github.com/calvinmcelvain/taskli/actions/workflows/ci.yml)
![Python](https://img.shields.io/pypi/pyversions/taskli-cli)
![Type checked: mypy](https://img.shields.io/badge/type--checked-mypy-blue)

[Install](#install) · [Quickstart](#quickstart) · [Tour](#tour) · [Cheat sheet](#cheat-sheet) · [Reference](https://github.com/calvinmcelvain/taskli/blob/main/docs/reference.md)

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/hero.svg" alt="tk work --all: a tree of tasks with subtasks, priorities, tags, and color-coded due dates" width="760">

</div>

## Install

```bash
uv tool install taskli-cli
```

That puts `tk` (and its alias `taskli`) on your `PATH`. It needs Python 3.12+.
If `tk` isn't found afterwards, run `uv tool update-shell` once.

<details>
<summary>Using pipx, or installing from source</summary>

```bash
pipx install taskli-cli
```

To install the latest from GitHub instead:

```bash
uv tool install git+https://github.com/calvinmcelvain/taskli.git
```

To hack on it, see [CONTRIBUTING](https://github.com/calvinmcelvain/taskli/blob/main/CONTRIBUTING.md).

</details>

## Quickstart

```bash
tk -a "Buy oat milk"                                  # goes to your inbox
tk work -a "Ship v2" -p high --due friday             # any list, created on demand
tk work.meetings -a "Review roadmap"                  # a sublist of work
tk work --all                                         # see work and everything under it
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/quickstart.svg" alt="Adding items to the inbox, a work list, and a work.meetings sublist, then viewing the tree" width="640">

> [!TIP]
> `tk` on its own shows your inbox. Every action is a flag, so a list can be
> named anything and `tk work` never gets confused with a command.

## The mental model

```text
work                          a list
├── 1  Ship v2                an item
│   └── 1.2  Tag the build    a subtask (any depth: 1.2.1, ...)
└── work.meetings             a sublist (up to 2 levels deep)
    └── 1  Review roadmap
```

Lists are named; items are numbered by position. That's the whole idea.

## Tour

### Check things off

Mark items done (`-d`), in progress (`-i`), or reset them (`-u`). Pass several
ids at once.

```bash
tk work -i 2
tk work -d 3
tk work
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/states.svg" alt="Marking one item in progress (cyan) and another done (dimmed and struck through)" width="560">

Each change prints a one-line confirmation per item. Prefer to see the whole
list again? Run `tk --config after_change list`. More in
[Output after a change](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md#output-after-a-change).

### Plan your day

Set a due date with `--due`; overdue items turn red and today's turn yellow.
`tk --agenda` pulls everything due, from every list, into one timeline.

```bash
tk work -a "Submit timesheet" --due friday
tk --agenda
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/agenda.svg" alt="The agenda: items from several lists sorted by due date, overdue in red and due-today in yellow" width="640">

Working through the agenda? `tk --config after_change last-view` shows your
last view (such as the agenda) again after each change.

`--due` takes `today`, `tomorrow`, `"3 days"`, `"in 2 weeks"`, a weekday name,
`"next fri"`, `eow` (Friday), `eom` (end of the month), `"dec 20"`, `12-20`, or
`MM-DD-YYYY`. More in [Working with tasks](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#due-dates).

Can't start something yet? `--start` takes the same dates and hides the task
until that day. Tasks that start soon get their own `planned` table in
`tk --agenda`. More in
[Start dates](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#start-dates).

```bash
tk home -a "Renew passport" --start monday --due "2 weeks"
tk home --planned            # only the hidden tasks
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/planned.svg" alt="Adding a task that starts Monday: the home list hides it and says so, and the agenda shows it in a separate planned table" width="640">

### Find what matters

The default view is also a filter. Combine `--tag`, `-p`, `--today`,
`--undated`, `--planned`, and `--all`.

```bash
tk work --all -p high        # high priority, in work and every sublist
tk --today --all             # everything due today, across every list
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/filter.svg" alt="High-priority items in work and its meetings sublist" width="640">

### Break work down

Nest subtasks with `--under`. Ids become dotted paths (`1.2`) that every
command understands.

```bash
tk work -a "Cut release branch" --under 1
tk work -D 1                 # full detail: description, timestamps, subtasks
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/details.svg" alt="The detail view of one task, listing its description and subtasks" width="560">

### Undo mistakes

`tk --undo` reverts the last change. Run it again to step back further, through
the last 10 commands by default. More in
[Undo](https://github.com/calvinmcelvain/taskli/blob/main/docs/lists.md#undo).

```bash
tk work -rm 2                # oops, wrong one
tk --undo                    # puts it back
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/undo.svg" alt="Removing an item from work, the trash table listing it, then --undo reporting that the removal was undone" width="640">

Removed items also stay in the
[trash](https://github.com/calvinmcelvain/taskli/blob/main/docs/lists.md#trash)
for 30 days by default, so you can bring back an older removal by its number.

```bash
tk --trash                   # removed items, newest first
tk --restore 1               # bring back number 1
```

### Organize your lists

```bash
tk groceries --new --color green   # color-code a list
tk work -mv later 2 3              # move items between lists
tk work --rename job               # renames sublists too
tk --lists
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/lists.svg" alt="All lists shown as a color-coded tree" width="360">

## Cheat sheet

| I want to... | Type this |
|---|---|
| add a task | `tk work -a "Ship v2" -p high --tag release` |
| see a list | `tk work` |
| see a list and its sublists | `tk work --all` |
| finish / start / reopen | `tk work -d 1` · `tk work -i 1` · `tk work -u 1` |
| change a task | `tk work -e 1 -t "Ship v2.1" --due tomorrow` |
| change several tasks at once | `tk work -e 1 2.1 3 -p high` |
| add a subtask | `tk work -a "Tag build" --under 1` |
| see everything due | `tk --agenda` |
| hide a task until a date | `tk work -e 1 --start monday` |
| see hidden tasks | `tk work --planned` |
| clear out finished work | `tk work --prune` |
| remove a task | `tk work -rm 1` |
| see removed tasks | `tk --trash` |
| bring back the last removed task | `tk --restore 1` |
| undo the last change | `tk --undo` |
| copy or move to another list | `tk work --copy later 1` · `tk work -mv later 1` |
| change a setting | `tk --config default_priority high` |

Every flag and rule lives in the [full reference](https://github.com/calvinmcelvain/taskli/blob/main/docs/reference.md).

## Good to know

> [!WARNING]
> Ids are **positions**, not permanent. `-rm` and `--prune` renumber what's
> left, so don't reuse an id across commands that remove items. Removed the
> wrong one? Run `tk --undo`. `-rm` also keeps it in the
> [trash](https://github.com/calvinmcelvain/taskli/blob/main/docs/lists.md#trash)
> for 30 days.

> [!WARNING]
> `-e --tag` **replaces** an item's tags. Use `--add-tag` to append.

> [!IMPORTANT]
> One action per call. If you mix flags from different groups (for example
> `--new` and `-a`), taskli runs one and warns about the others instead of
> guessing. `-d`, `-i`, `-u`, and `-rm` can combine freely.

## More

- [Working with tasks](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md): priorities, tags, due and start dates, descriptions, subtasks
- [Lists and sublists](https://github.com/calvinmcelvain/taskli/blob/main/docs/lists.md): nesting, colors, moving, cascading delete and rename, the trash, undo
- [Configuration](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md): every setting
- [Terminal UI](https://github.com/calvinmcelvain/taskli/blob/main/docs/tui.md): `tk --ui`, a full-screen browser (needs the `tui` extra)
- [Tab completion](https://github.com/calvinmcelvain/taskli/blob/main/docs/completion.md): bash, zsh, PowerShell
- [Stability](https://github.com/calvinmcelvain/taskli/blob/main/docs/stability.md): what stays compatible across 1.x
- [Changelog](https://github.com/calvinmcelvain/taskli/blob/main/CHANGELOG.md)
- [Contributing](https://github.com/calvinmcelvain/taskli/blob/main/CONTRIBUTING.md)

Your data lives in `~/.taskli` (override with `TASKLI_PATH`). Run `tk --path` to see it.

Released under the [MIT License](https://github.com/calvinmcelvain/taskli/blob/main/LICENSE).
