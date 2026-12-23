<div align="center">

# taskli

**Nested task lists for your terminal, with a full-screen mode.**

[![PyPI](https://img.shields.io/pypi/v/taskli-cli)](https://pypi.org/project/taskli-cli/)
[![CI](https://github.com/calvinmcelvain/taskli/actions/workflows/ci.yml/badge.svg)](https://github.com/calvinmcelvain/taskli/actions/workflows/ci.yml)
![Python](https://img.shields.io/pypi/pyversions/taskli-cli)
![Type checked: mypy](https://img.shields.io/badge/type--checked-mypy-blue)

[Install](https://github.com/calvinmcelvain/taskli/blob/main/README.md#install) · [Get started](https://github.com/calvinmcelvain/taskli/blob/main/README.md#get-started) · [Full-screen mode](https://github.com/calvinmcelvain/taskli/blob/main/README.md#full-screen-mode-tk---ui) · [Advanced](https://github.com/calvinmcelvain/taskli/blob/main/README.md#advanced) · [Cheat sheet](https://github.com/calvinmcelvain/taskli/blob/main/README.md#cheat-sheet) · [Reference](https://github.com/calvinmcelvain/taskli/blob/main/docs/reference.md)

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/cli.gif" alt="Animated terminal: viewing the inbox and every list, adding tasks and a subtask with priority, tag and due date, changing their status, editing and filtering, task details, trash and undo, the agenda, search, a saved view, the done log and stats" width="760">

</div>

## Install

Needs Python 3.12+.

```bash
uv tool install taskli-cli
uv tool install 'taskli-cli[tui]'   # + full-screen mode (tk --ui)
```

<details>
<summary>pipx, from source, or <code>tk</code> not found</summary>

```bash
pipx install taskli-cli                  # or 'taskli-cli[tui]'
uv tool install git+https://github.com/calvinmcelvain/taskli.git
uv tool update-shell                     # if tk isn't on your PATH
```

</details>

Upgrading from 1.x? Back up, then run [`tk --migrate`](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md#upgrading-files) (can't be undone).

## Get started

Lists are created the first time you add to them.

```bash
tk -a "Buy oat milk"                          # goes to inbox
tk work -a "Ship v2" -p high --due friday
tk work -a "Write docs"
tk work --all                                 # work and its sublists
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/quickstart.svg" alt="Adding Buy oat milk to the inbox and two tasks to work, one high priority and due Friday, then viewing work with tk work --all" width="760">

## The model

Lists hold items, items hold subtasks, and lists can have sublists.

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/model.svg" alt="Annotated tree: the work list, item 6 with subtasks 6.1 and 6.2, item 7, and the work.meetings sublist holding item 9" width="760">

| Id | Example | How it behaves |
|---|---|---|
| Top-level item | `tk -d 5` | Unique across all lists, so no list name needed. Stays the same when sorted or moved. |
| Subtask | `tk -d 5.1` | Position under its parent. Can change when siblings are removed. |

## Core actions

### Status

Mark by id: in progress (`-i`), done (`-d`), or reset (`-u`).

```bash
tk -i 2
tk -d 3
tk work
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/states.svg" alt="Marking item 2 in progress and item 3 done, then viewing work with each status shown" width="760">

### Due dates and agenda

See everything due, from every list, in one place.

```bash
tk work -a "Submit timesheet" --due friday
tk --agenda
```

| `--due` accepts | Examples |
|---|---|
| Relative | `today`, `tomorrow`, `"next week"`, `"3 days"`, `"in 2 weeks"` |
| Weekday | `fri`, `"next fri"` |
| End of | `eow` (Friday), `eom` (month) |
| Date | `"dec 20"`, `12-20`, `03-20-2026` |

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/agenda.svg" alt="tk --agenda: tasks from several lists in due date order, including overdue and due-today items" width="760">

### Subtasks

Nest under any id, at any depth.

```bash
tk -a "Cut release branch" --under 6
tk -D 6                                  # full detail
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/details.svg" alt="tk -D 6: the Ship v2 release task with its priority, due date, description, and subtasks" width="760">

### Undo and trash

Removed something by mistake? Get it back.

```bash
tk -rm 2
tk --undo           # revert the last change

tk --trash          # older removals, numbered
tk --restore 1      # number from --trash
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/undo.svg" alt="Removing item 2, listing it with tk --trash, then tk --undo reverting the removal" width="760">

### Organizing lists

Add color, and nest up to two sublist levels with dots.

```bash
tk groceries --new --color green
tk work.meetings -a "Review roadmap"     # sublist of work
tk -mv later 2 3                         # move items to 'later'
tk work --rename job                     # renames sublists too
tk --lists
```

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/lists.svg" alt="tk --lists: a color-coded tree of all lists, including work and its meetings sublist" width="760">

## Full-screen mode (`tk --ui`)

Manage every list with single keypresses, in four tabs: Tasks, Agenda, Done, and Trash.

<img src="https://raw.githubusercontent.com/calvinmcelvain/taskli/main/docs/assets/tui.gif" alt="Animated full-screen mode: browsing lists, finishing marked tasks, adding one through a form, filtering and searching, the Agenda, Done and Trash tabs, the command palette, jump mode, picking a theme, a saved view, a zoomed details pane and the key list" width="760">

| Key | Does |
|---|---|
| `j` / `k` | Move down / up |
| `shift+←` / `shift+→` | Collapse / expand |
| `space` | Mark tasks to act on together |
| `d` / `i` / `u` | Done / in progress / not started |
| `a` / `e` | Add / edit a task |
| `shift+tab` / `h` | Next tab / list every key |
| `ctrl+p` / `ctrl+o` | Command palette / jump mode |
| `ctrl+f` / `/` | Search every list / filter the current tasks |

Needs the `[tui]` extra. [All keys and features](https://github.com/calvinmcelvain/taskli/blob/main/docs/tui.md).

## Advanced

More when you need it.

| I want to | Type this | Docs |
|---|---|---|
| hide a task until a date | `tk -a "Renew passport" --start monday`<br>`tk --planned --all` shows hidden ones | [Start dates](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#start-dates) |
| repeat a task | `tk home -a "Water plants" --every week` | [Recurring](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#recurring-tasks) |
| search every list | `tk --find report` | [Search](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#searching-every-list) |
| tag and filter | `tk work -a "Ship v2" -p high --tag release`<br>`tk work --all -p high --tag release` | [Tags](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#tags) |
| save a view and rerun it | `tk work -p high --save-view focus`<br>`tk @focus` | [Saved views](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#saved-views) |
| order tasks by hand | `tk --config default_sort manual`<br>`tk -e 7 --before 6` (or `--after`) | [Manual order](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#manual-order) |
| see what I finished | `tk --log month`<br>`tk --stats 90` | [Log and stats](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md#done-log-and-stats) |
| change a setting | `tk --config`<br>`tk --config default_priority high` | [Config](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md) |

## Cheat sheet

Everyday commands.

| I want to | Type this |
|---|---|
| add a task | `tk work -a "Ship v2" -p high --due fri` |
| add a subtask | `tk -a "Tag build" --under 6` |
| see a list | `tk work` |
| include sublists | `tk work --all` |
| see what's due | `tk --agenda` |
| finish / start / reopen | `tk -d 6` · `tk -i 6` · `tk -u 6` |
| edit a task | `tk -e 6 -t "Ship v2.1" --due tomorrow` |
| remove a task | `tk -rm 6` |
| undo | `tk --undo` |
| copy or move | `tk --copy later 6` · `tk -mv later 6` |
| clear finished tasks | `tk work --prune` |
| see all lists | `tk --lists` |

## Rules to know

A few things that can surprise you.

| Rule | Detail |
|---|---|
| `-e --tag` replaces tags | Use `--add-tag` to append. |
| One action per call | Except `-d`, `-i`, `-u`, `-rm`, which combine. |
| Several `-a` | A modifier applies to the `-a` before it. |
| `-rm` goes to trash | Kept 30 days; `--undo` reverts it. |
| `--delete` and `--prune` skip the trash | `--undo` can still revert them. See [`prune_to_trash`](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md). |

## More

Your data is in `~/.taskli` (override with `TASKLI_PATH`; `tk --path` prints it).

- [Tasks](https://github.com/calvinmcelvain/taskli/blob/main/docs/tasks.md) · [Lists](https://github.com/calvinmcelvain/taskli/blob/main/docs/lists.md) · [Configuration](https://github.com/calvinmcelvain/taskli/blob/main/docs/config.md) · [Full-screen mode](https://github.com/calvinmcelvain/taskli/blob/main/docs/tui.md)
- [Tab completion](https://github.com/calvinmcelvain/taskli/blob/main/docs/completion.md) · [Command reference](https://github.com/calvinmcelvain/taskli/blob/main/docs/reference.md)
- [Stability](https://github.com/calvinmcelvain/taskli/blob/main/docs/stability.md) · [Changelog](https://github.com/calvinmcelvain/taskli/blob/main/CHANGELOG.md) · [Contributing](https://github.com/calvinmcelvain/taskli/blob/main/CONTRIBUTING.md)

[MIT License](https://github.com/calvinmcelvain/taskli/blob/main/LICENSE)
