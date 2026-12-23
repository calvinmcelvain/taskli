# Terminal UI

`tk --ui` opens a full-screen browser for your lists. Move through many items
and change them with one keypress each, instead of one `tk` call per change.
Every change runs through the same commands as the flags, so it is saved the
same way and shows up in `tk` straight away.

## Install

The UI needs [Textual](https://textual.textualize.io/), which is an optional
extra:

```bash
uv tool install 'taskli-cli[tui]'
# or
pip install 'taskli-cli[tui]'
```

Without the extra, `tk --ui` prints the install hint and exits `1`. Tab
completion and every other flag work as before.

## Launch

```bash
tk --ui           # opens on the default list
tk --ui work      # opens on work
```

`q` quits, and so does `escape` when there is nothing to clear.

## Layout

<img src="assets/tui_tasks.svg" alt="The Tasks tab: the list sidebar, the work tasks with task 6 expanded, the details pane, and the key footer" width="760">

The details sit below the tasks on every tab, with the fields on the left and
the description above the subtasks on the right. Long titles wrap. The footer
shows the main keys for the focused pane; `h` lists every key.

Each task list has columns under a fixed header row:

| Tab | Columns |
|---|---|
| Tasks | Task, Priority, Due |
| Agenda | List, Task, Priority, Due, under the section headings |
| Done | List, Task, Priority, Due, under a heading for each day |
| Trash | #, List, Task, Priority, Due, Removed |

| Tab | Shows |
|---|---|
| Tasks | The list tree, the tasks of the selected list, and the selected task's details. |
| Agenda | Items due or starting soon across every list, grouped Overdue / Today / Upcoming / Starting, with details. Same as [`tk --agenda`](reference.md#--agenda). |
| Done | Completion stats above the [done log](#done), with details. Same as [`tk --stats` and `tk --log`](tasks.md#done-log-and-stats). |
| Trash | Removed items, newest first, with details. Same as [`tk --trash`](lists.md#trash). |

Each tab has its own color. `shift+tab` goes to the next one. The 🔍 at the
right end of the tab bar opens the [search page](#search).

Drag the divider beside the lists to change their width, or the Details title
bar to change its height. Sizes reset on the next launch.

Selecting a parent list shows its own items, then each sublist's under a
header, as `tk work` does. Selecting a sublist narrows to it.

Messages pop up titled Done, Warning, or Error. A one-line message cuts a task
title over 45 characters and ends it with `...`.

## Keys

`j`/`k` move up and down like the arrow keys. `left` and `right` switch panes,
and `shift+left`/`shift+right` collapse and expand. On a row with nothing to
collapse, `shift+left` moves to the parent. Keys are fixed; there is no keymap
setting.

### Global

| Key | Does |
|---|---|
| `left`, `right` | Move to the pane on that side: sidebar, tasks, details. |
| `tab` | Cycle through the panes. |
| `shift+tab` | Cycle through the Tasks, Agenda, Done, and Trash tabs. On the [search page](#search), go back to the tab you came from. |
| `ctrl+f` | Open the [search page](#search). Off while a popup is open. |
| `escape` | Clear the filter and marks on this tab. With neither, quit. On the search page, it goes back instead of quitting. |
| `ctrl+z` | Undo the last change. Off on the Done tab. |
| `z` | Zoom the focused pane, details included, to full screen; again to restore. `left` and `right` wait until then. |
| `b` | Hide or show the sidebar. |
| `t` | Pick a [theme](#theme). Off while a popup is open. |
| `ctrl+p` | Open the [command palette](#command-palette). Off while a popup is open. |
| `ctrl+o` | Start [jump mode](#jump-mode). Off while a popup is open or a pane is zoomed. |
| `h` | Show a popup listing every key; `escape` or `h` closes it. |
| `q` | Quit. |

### Command palette

`ctrl+p` opens a search box over the actions of the focused pane and the global
ones, each shown with its key, and over your list names. Type to narrow, then
`enter` to run the action or to open the list on the Tasks tab. Keys that only
move around aren't listed.

### Jump mode

`ctrl+o` puts a letter on each tab, the 🔍 included (from `asdfg`), and on
each shown pane of the current tab (from `jkl;`). Press one to go there.
`escape` or `ctrl+o` cancels.

### Tab bar

`up` on the top row of the sidebar, tasks, agenda, done log, or trash, or in
the search field, focuses the tab bar. A zoomed pane hides the bar, so restore
it with `z` first.

| Key | Does |
|---|---|
| `left`, `right` | Switch tab. The 🔍 is reached this way too. |
| `enter`, `space`, `down` | Go into the tab. |

A terminal narrower than about 46 columns hides the 🔍; `ctrl+f` still works.

### Sidebar

| Key | Does |
|---|---|
| `enter` | On a list: move to its tasks. On a view: open the [saved view](#saved-views). On `+ New list`: the new list popup. |
| `shift+left`, `shift+right` | Collapse or expand a list. |
| `n` | New list. A name typed with the `delimiter` becomes a sublist. |
| `e` | Open the list's menu: Rename, Color, or Delete. |

Rename and Delete take the list's sublists with them. Delete asks yes/no
(`y`/`n`) first, and a delete that fails keeps you on the list. A click on
`+ New list` works like `enter`.

Moving the cursor over a list shows its tasks without leaving the sidebar.

### Task pane

These work on the marked tasks, or on the cursor task when none are marked.

| Key | Does |
|---|---|
| `space` | Mark or unmark the task. |
| `d` `i` `u` | Mark done, in progress, or not started. |
| `r` | Remove to the [trash](lists.md#trash). |
| `enter`, `e` | Edit the cursor task in the [form](#forms). `enter` on an add row opens the add form. |
| `m` | Move to a list picked by fuzzy search. Typing a new name creates the list. |
| `a` | Add a task beside the cursor task. |
| `>` | Indent: make the task a subtask of the sibling above it. |
| `<` | Outdent: lift the task one level. |
| `shift+up`, `shift+down` | Move the task among its siblings. Needs [`default_sort manual`](tasks.md#manual-order); otherwise an error toast says so. |
| `f` | Open the [filter form](#filter). |
| `/` | [Quick filter](#quick-filter) the tasks. |
| `H` | Hide or show done items (session only). |
| `P` | Show only planned tasks, or all again. See [below](#planned-tasks). |
| `shift+left`, `shift+right` | Collapse or expand a task. |

`+ Add task` ends each list, and `+ Add subtask` ends each expanded task that
has subtasks. `enter` or a click opens the add form. Add rows can't be marked,
moved, or given a status. A task with no subtasks gets its first one from the
details pane's add row.

`enter` on a list header opens or closes it. `a` adds at the top level when the
cursor is on a list header or its `+ Add task` row, or the pane is empty. With `default_sort manual`,
the new task goes right after the cursor task when its Under field is left as
it was. Otherwise it goes where the sort puts it.

### Quick filter

`/` on the Tasks tab opens a field above the tasks. As you type, the tree
narrows to the tasks whose title or description fuzzy-matches, with their
parents dimmed. A task found only through its description has its `¶`
highlighted. The add rows are hidden, though `a` still adds, and marks on rows
that are hidden are dropped.

| Key | Does |
|---|---|
| `enter`, `down` | From the field: move into the narrowed tasks. |
| `escape` | Clear the filter and show the whole tree again. |

The filter stays, noted under the tasks, until `escape` or until you open
another list or view.

### Details pane

Focus it with `right` from the tasks, or `tab`. It shows the task's fields, its
description, and its subtasks, then a `+ add subtask` row.

| Key | Does |
|---|---|
| `up` `down` | Move through the subtasks and the add row, scrolling to read what doesn't fit. `up` from the top goes back to the tasks. |
| `left` | Go back to the tasks. |
| `enter` | On a subtask: select it in the task pane. On the add row: add a subtask. |
| `d` `i` `u` | Change the highlighted subtask. They do nothing on the add row. |

On the Agenda tab, `enter` on a subtask opens it on the Tasks tab, and the
other keys that change tasks do nothing. The Done tab works the same way,
except that a trashed task's subtasks can't be opened. On the Trash tab the
details are for reading only.

### Agenda

<img src="assets/tui_agenda.svg" alt="The Agenda tab: tasks from every list grouped under Overdue, Today, and Upcoming, with the details pane below" width="760">

Keys apply while the agenda list is focused.

| Key | Does |
|---|---|
| `space` | Mark or unmark. |
| `d` `i` `u` `r` | Change the marked rows, or the cursor row. |
| `enter`, `e` | Edit the cursor row. |
| `m` | Move to a picked list. |
| `g` | Go to the task in its list on the Tasks tab. |
| `shift+left`, `shift+right` | Collapse or expand a section. |

### Search

`ctrl+f`, or a click on the 🔍, opens a page that searches every list, with the
results above the details. It matches titles and descriptions like
[`tk --find`](tasks.md#searching-every-list), best match first, and a task found only
through its description has its `¶` highlighted. An empty field lists all open
tasks. Done tasks are included in a search, and `H` hides them. Opening the page
again keeps your last text, selected.

In the field:

| Key | Does |
|---|---|
| `enter` | Jump to the top result on the Tasks tab. With an empty field, move into the results. |
| `down` | Move into the results. |
| `up` | Focus the tab bar. |
| `escape` | Go back to the tab you came from. |

In the results:

| Key | Does |
|---|---|
| `enter`, `g` | Jump to the task in its list on the Tasks tab. |
| `up` | From the first result: go back to the field. |
| `space` | Mark or unmark. |
| `d` `i` `u` `r` | Change the marked rows, or the cursor row. |
| `e` | Edit the cursor row. |
| `m` | Move to a picked list. |
| `H` | Hide or show done tasks. |
| `escape` | Clear any marks. With none, go back to the tab you came from. |

A task that its list hides (a planned one, or a done one while `H` is on) shows
a warning after a jump.

### Done

<img src="assets/tui_done.svg" alt="The Done tab: completion stats, the done log grouped by day, and the details pane" width="760">

The tab is read-only: the stats sit on top, the done log below them, and the
details at the bottom. It covers [`log_window`](config.md), and a task in the
trash is marked `(trashed)`. `tab` reaches the stats to scroll them.

| Key | Does |
|---|---|
| `g` | Go to the task in its list on the Tasks tab. Not offered on a trashed task. |
| `enter` | On a day heading: open or close it. |
| `shift+up`, `shift+down` | Previous or next task. |
| `shift+left`, `shift+right` | Collapse or expand a day. |
| `shift+space` | Collapse or expand every day. |

### Trash

| Key | Does |
|---|---|
| `space` | Mark or unmark. |
| `r` | Restore the marked entries, or the cursor entry. |

### Forms

| Key | Does |
|---|---|
| `tab`, `shift+tab` | Move between fields. |
| `ctrl+s`, `enter` | Save (add, edit, rename, new list) or apply (filter). In the Description field `enter` adds a new line, so use `ctrl+s`. |
| `down`, `up` | In Due, Start, Repeat, and Under: move through the suggestions. |
| `escape` | Cancel. |

A command error (an unknown parent, a bad date) shows inside the form, which
stays open.

## Marks and batches

`space` marks tasks with a check in the gutter. An action then applies to all
marked tasks in one command, so `ctrl+z` undoes the whole batch. Moving marked
tasks from several lists makes one undo step per source list, and says so.
Marks survive a reload while their task is unchanged. A mark is dropped when
its task is removed, its text changed, or it is no longer shown (a done task
while done tasks are hidden). Pressing `H` to hide done tasks drops the marks
on them, and showing them again does not bring the marks back. `escape` drops
every mark on the tab.

## Forms

The add and edit form has these fields:

| Field | Value |
|---|---|
| Text | Required. |
| Priority | `low`, `medium`, `high`, or the default. |
| Due | A [due date](tasks.md#due-dates), in the same formats as `--due`. Empty clears it on edit. |
| Start | A [start date](tasks.md#start-dates), same formats. |
| Tags | Comma separated. On edit, replaces the tags. |
| Repeat | A [recurrence rule](tasks.md#recurring-tasks): `day`, `week`, a weekday, `N days`, `N weeks`. |
| Description | Free text. |
| Under | The parent's id. Empty means top level. Changing it on edit moves the task, to another list if the parent is in one. A dropdown offers open tasks, the current list's first, and matches by id or title. |

Due, Start, Repeat, and Under list suggested values under the field, narrowed
by what you type. `down` picks one and `enter` accepts it. With nothing picked, `enter`
saves the form, and any other value can be typed in full.

### Filter

`f` opens one field per filterable attribute: priority, tag, and due. Priority
and tag take one value, as on the command line. Due takes comma-separated
values, which combine with OR, like repeated `--due`.
The filter applies to the task pane for the session, on top of a selected
saved view's own filter. A note under the tasks says that one is set, and
`escape` clears it.

## Saved views

The sidebar lists your [saved views](tasks.md#saved-views) under `views`.
`enter` on one:

| View kind | Does |
|---|---|
| Default view (a list, or `--all`) | Fills the task pane. |
| `--agenda` | Switches to the Agenda tab with the view's window. |
| `--find` | Opens the [search page](#search) with the view's text. |

## Planned tasks

Tasks that start in the future are hidden, as in the CLI, and a line under the
task pane counts them (`3 hidden (P shows planned)`). `P` flips to showing only
those planned tasks (`planned tasks only (P shows all)`), like
[`--planned`](reference.md#modifiers).

With [`show_planned`](config.md) on, the task pane shows planned and current
tasks together and has no hidden count. `P` still shows only the planned
tasks.

## Done items

`H` hides done items, and subtrees that are all done, in the task pane until
you press it again. It lasts for the session.

[`auto_prune`](config.md) applies as in the CLI: when it is on, a done top-level
task disappears at the next reload, and `ctrl+z` brings it back. `H` then
matters mostly for done subtasks.

## Theme

`t`, or Theme in the [command palette](#command-palette), opens Textual's theme
picker. A pick applies right away, is saved as [`tui_theme`](config.md), and is
kept for later launches; `ctrl+z` undoes it like any other change.
`tk --config tui_theme NAME` sets it from the shell, and `none` goes back to
Textual's default. A change made outside the UI applies within a second. An unknown name falls back to Textual's default and shows one
warning.

## Shared history

The UI calls the same commands as the flags, so `ctrl+z` and
[`tk --undo`](lists.md#undo) share one history. A change made in the UI can be
undone from the shell, and the other way round.

## Live refresh

The UI checks the storage folder every second and reloads when a file changed,
so a `tk` run in another terminal shows up without restarting. The cursor
stays on the same task. Marks stay while their task is unchanged, and the
check pauses while a form is open.

## Limits

Before it changes an item, the UI checks that the item still matches what it
showed. The check is not atomic with the change, so a write from another
terminal in the same few milliseconds can still land on a different item.
Subtask ids and trash numbers are positions, which is why the check compares
the text as well.

## Not yet

- A configurable keymap
