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

`q` quits.

## Layout

```
┌ 1 Tasks │ 2 Agenda │ 3 Trash ───────────────────────────────────────┐
│ LISTS          │ work.meetings              │ #142  Prep slides     │
│ ▾ work         │ ▾ ○ 142 Prep slides  !high │ status   in progress  │
│   ▸ meetings ◂ │     ● 142.1 outline        │ priority high         │
│ ▾ home         │   ◐ 150 Book room          │ due      Fri 12-18    │
│ ─ views ─      │                            │ ── subtasks ──        │
│   @focus       │                            │ + add subtask         │
├────────────────┴────────────────────────────┴───────────────────────┤
│ d done  i in-prog  u undone  a add  A sub  e edit  r rm  m move  …  │
└─────────────────────────────────────────────────────────────────────┘
```

The footer shows the keys that work in the focused pane. `tab` and `shift+tab`
move between panes.

| Tab | Shows |
|---|---|
| `1` Tasks | The list tree, the tasks of the selected list, and the selected task's details. |
| `2` Agenda | Items due or starting soon across every list, grouped Overdue / Today / Upcoming / Starting, with details. Same as [`tk --agenda`](reference.md#--agenda). |
| `3` Trash | Removed items, newest first, with details. Same as [`tk --trash`](lists.md#trash). |

Selecting a parent list shows its own items, then each sublist's under a
header, as `tk work` does. Selecting a sublist narrows to it.

## Keys

The arrow keys and `j`/`k`/`h`/`l` both move. Keys are fixed; there is no
keymap setting.

### Global

| Key | Does |
|---|---|
| `1` `2` `3` | Switch to the Tasks, Agenda, or Trash tab. |
| `tab`, `shift+tab` | Move between panes. |
| `ctrl+z` | Undo the last change. |
| `z` | Zoom the focused pane to full screen; again to restore. |
| `b` | Hide or show the sidebar. |
| `q` | Quit. |

### Sidebar

| Key | Does |
|---|---|
| `enter` | On a list: move to its tasks. On a view: open the [saved view](#saved-views). |
| `h` `l` | Collapse or expand a list. |
| `n` | New list. A name typed with the `delimiter` becomes a sublist. |
| `R` | Rename the list and its sublists. |
| `D` | Delete the list and its sublists, after a yes/no prompt (`y`/`n`). A delete that fails keeps you on the list. |
| `c` | Pick a color for the list. |

Moving the cursor over a list shows its tasks without leaving the sidebar.

### Task pane

These work on the marked tasks, or on the cursor task when none are marked.

| Key | Does |
|---|---|
| `space` | Mark or unmark the task. |
| `d` `i` `u` | Mark done, in progress, or not started. |
| `r` | Remove to the [trash](lists.md#trash). |
| `e` | Edit the cursor task in the [form](#forms). |
| `m` | Move to a list picked by fuzzy search. Typing a new name creates the list. |
| `a` | Add a task beside the cursor task. |
| `A`, `+` | Add a subtask of the cursor task. |
| `>` | Indent: make the task a subtask of the sibling above it. |
| `<` | Outdent: lift the task one level. |
| `shift+up`, `shift+down` | Move the task among its siblings. Needs [`default_sort manual`](tasks.md#manual-order); otherwise an error toast says so. |
| `f` | Open the [filter form](#filter). |
| `escape` | Clear the filter. Only active while a filter is set. |
| `H` | Hide or show done items (session only). |
| `P` | Show only planned tasks, or all again. See [below](#planned-tasks). |
| `h` `l` | Collapse or expand a task. |

`a` adds at the top level when the cursor is on a list header or the pane is
empty. With `default_sort manual`, the new task goes right after the cursor
task when its Under field is left as it was. Otherwise it goes where the sort
puts it.

### Details pane

Focus it with `tab`. It shows the task's fields, its description, and its
subtasks, then a `+ add subtask` row.

| Key | Does |
|---|---|
| `up` `down` | Move through the subtasks and the add row. |
| `enter` | On a subtask: select it in the task pane. On the add row: add a subtask. |
| `d` `i` `u` | Change the highlighted subtask. They do nothing on the add row. |
| `A`, `+` | Add a subtask of the task. |

### Agenda

Keys apply while the agenda list is focused.

| Key | Does |
|---|---|
| `space` | Mark or unmark. |
| `d` `i` `u` `r` | Change the marked rows, or the cursor row. |
| `e` | Edit the cursor row. |
| `m` | Move to a picked list. |
| `enter` | Open the task in its list on the Tasks tab. |

### Trash

| Key | Does |
|---|---|
| `space` | Mark or unmark. |
| `r` | Restore the marked entries, or the cursor entry. |

### Forms

| Key | Does |
|---|---|
| `ctrl+s`, `enter` | Save (add, edit, rename, new list) or apply (filter). In the Description field `enter` adds a new line, so use `ctrl+s`. |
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
on them, and showing them again does not bring the marks back.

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
| Under | The parent's id. Empty means top level. Changing it on edit moves the task, to another list if the parent is in one. |

### Filter

`f` opens one field per filterable attribute: priority, tag, and due. Priority
and tag take one value, as on the command line. Due takes comma-separated
values, which combine with OR, like repeated `--due`.
The filter applies to the task pane for the session, on top of a selected
saved view's own filter. `escape` clears it, and the pane border notes that
one is set.

## Saved views

The sidebar lists your [saved views](tasks.md#saved-views) under `views`.
`enter` on one:

| View kind | Does |
|---|---|
| Default view (a list, or `--all`) | Fills the task pane. |
| `--agenda` | Switches to the Agenda tab with the view's window. |
| `--find` | Shows a toast: search isn't available in the TUI yet. |

## Planned tasks

Tasks that start in the future are hidden, as in the CLI, and a line under the
task pane counts them (`3 hidden (P shows planned)`). `P` flips to showing only
those planned tasks (`planned tasks only (P shows all)`), like
[`--planned`](reference.md#modifiers). It does not show planned and current
tasks together.

## Done items

`H` hides done items, and subtrees that are all done, in the task pane until
you press it again. It lasts for the session.

[`auto_prune`](config.md) applies as in the CLI: when it is on, a done top-level
task disappears at the next reload, and `ctrl+z` brings it back. `H` then
matters mostly for done subtasks.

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

- Search in the UI (#214)
- Command palette and jump mode (#215)
- A theme saved in the config (#216)
- A stats tab (#163)
- A configurable keymap
