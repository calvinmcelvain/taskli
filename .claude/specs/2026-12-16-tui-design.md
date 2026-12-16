# TUI list browser (`tk --ui`) — design

Issue #161. Brainstormed 2026-12-16.

## Intent

A full-screen Textual app for triage: moving through many items across
lists with one keypress per change, instead of one `tk` call per action.
Its layout follows Posting: a sidebar, a main pane, a detail pane, and a
footer that shows the keys for the focused pane. The flag CLI stays as it is.

## Goals

- `tk --ui [LIST]` opens the TUI with LIST selected, or the default list.
  Without the `tui` extra it prints an install hint and exits 1.
- Every read and write goes through the existing `commands/` functions, so
  each change can be undone (`ctrl+z` in the TUI, `tk --undo` in the CLI) and
  shows up in the CLI afterwards.
- Changes made from another terminal show up without restarting the TUI.

## Non-goals (follow-up issues, drafted after the design is approved)

1. **TUI search:** a Find tab (fuzzy search across lists) and a `/` quick
   filter in the task pane.
2. **TUI navigation:** a command palette (`ctrl+p`) and jump mode (`ctrl+o`).
3. **TUI theme saved in config** (`tui_theme`).

Also out of scope: a stats tab (#163), sort cycling, and a configurable
keymap.

## Anti-goals

- A second write path. The TUI never edits models or files itself.
- Slower tab completion. `import taskli.cli` must not import Textual.
- Data loss from a TUI action while the CLI writes at the same time. The lock
  and the duplicate-never-lose rule (#7) still apply, because the TUI only
  calls `@undoable` commands.

## Approaches considered

- **A. A `taskli/tui/` package as its own layer under `cli` (chosen).**
  Layers become `cli -> tui -> commands -> ...`. `cli/app.py` imports
  `taskli.tui` inside a function for `--ui`. Saved views are stored as CLI
  flag strings, and only `cli` may use argparse. So `cli` passes `tui.run()`
  a resolver function that turns a view name into what the TUI shows, and
  nothing imports upward. This matches Rule 5 ("another front end draws its
  own output").
- **B. A `taskli/cli/tui/` subpackage.** It could call the parser directly,
  but Textual code needs CSS, `BINDINGS`, and classes that `cli/`'s
  conventions forbid. It would need an exemption like `_render/`'s.
- **C. A launcher above `cli`.** Dropped: `cli` would still need a no-op
  `--ui` flag for completion, so `--ui` would be known in two places.

## Screens

```
┌ 1 Tasks │ 2 Agenda │ 3 Trash ───────────────────────────────────────┐
│ LISTS          │ work.meetings              │ #142  Prep slides     │
│ ▾ work         │ ▾ ○ 142 Prep slides  !high │ status   in progress  │
│   ▸ meetings ◂ │     ● 142.1 outline        │ priority high         │
│   ▸ admin      │     ○ 142.2 charts         │ due      Fri 12-18    │
│ ▾ home         │   ◐ 150 Book room          │ tags     q4, deck     │
│   groceries    │   ○ 151 Send notes         │ ── description ──     │
│ ─ views ─      │                            │ Use the Q3 template…  │
│   @focus       │                            │ ── subtasks ──        │
│                │                            │ ● 142.1 outline       │
│                │                            │ ○ 142.2 charts        │
│                │                            │ + add subtask         │
├────────────────┴────────────────────────────┴───────────────────────┤
│ d done  i in-prog  u undone  a add  A sub  e edit  r rm  m move  …  │
└─────────────────────────────────────────────────────────────────────┘
```

Number keys `1`/`2`/`3` switch tabs.

### Tasks tab

- **Sidebar (list tree).** Data comes from `commands.lists.list_entries`,
  nested by dotted name and colored by list color. Below the lists is a
  "views" section with the saved views from `commands.saved_views.list_views`.
  What selecting a view does depends on its kind:
  - a list view fills the task pane, and an `--all` view fills it with one
    group per root list (`views.all_views`);
  - an agenda view switches to the Agenda tab with the view's own window;
  - a find view shows a toast that it needs the TUI search follow-up, until
    that lands.
  Selecting a parent list (`work`) shows its own items and then each
  sublist's items under a header, the same as `tk work`
  (`views.list_view(..., include_descendants=True)`). Selecting a sublist
  narrows to that list.
  - Keys: `n` new list, `R` rename, `D` delete (a confirm dialog, then
    `lists.delete_confirmed`), `c` color picker (`lists.set_list_color`).
- **Task pane (item tree).** A tree of the list's items with status markers
  and priority and due colors taken from `models/` (`Status.marker`,
  `marker_style`, and the registry's `render_style`). Done items show dimmed.
  `H` hides or shows done items for the session.
  - `space` marks rows (a check gutter). With rows marked, actions apply to
    all of them in one command call, so one undo entry. With none marked,
    actions apply to the cursor row.
  - `d` / `i` / `u` / `r`: `status.batch_actions` with done / in_progress /
    undone / remove. Remove goes to the trash.
  - `a`: add a sibling of the cursor task (top level when the cursor is on a
    root). `A`: add a subtask of the cursor task. Both open the add form.
    With `default_sort` manual, the new item goes right after the cursor
    (`add(..., anchor=cursor, after=True)`). Otherwise it goes where the sort
    puts it.
  - `e`: the edit form for the cursor task.
  - `m`: a fuzzy list picker, then `transfer.move` to that list's top level.
  - `>`: indent, making the task a subtask of the sibling above it.
    `<`: outdent, lifting it one level. Both are `edit(..., parent_id=...)`;
    an empty `parent_id` un-nests, as with `--under ""`.
  - `shift+↑/↓`: reorder among siblings with `edit(..., anchor=neighbour,
    after=...)`, only when `default_sort` is manual. Otherwise a toast says
    that reordering needs manual sort.
  - `P`: show or hide items whose start date is in the future. Hidden is the
    default, with an "N hidden" count in the pane footer, as in the CLI.
    The toggle is the `planned` option of `views.list_view`.
  - `f`: the filter form. One field per `registry.filterable()` attribute,
    built into a `Filter` the way `cli/view_commands.py:_view_filter` does.
    The filter applies to the task pane for the session and stacks on top of a
    selected saved view's own filter. `esc` clears it.
- **Detail pane.** Read-only fields (id, list, status, priority, due, start,
  recurrence, tags, created, modified, completed, description), then the
  subtasks with their markers, then a "+ add subtask" row. It can take focus:
  `↑/↓` moves through the subtasks, `enter` moves the tree cursor to the
  highlighted subtask, `+` (or `enter` on the add row) opens the add form
  with Under preset, and `d`/`i`/`u` act on the highlighted subtask.

### Agenda tab

Two panes: the agenda rows from `commands.agenda.agenda(None)`, grouped as
Overdue / Today / Upcoming / Starting, and the same detail pane. Every task
action key works on the highlighted row.

### Trash tab

The entries from `commands.trash.trash_entries`, with the detail pane. `r`
restores the highlighted or marked entries with `trash.restore`.

### Forms (modals)

- **Add / edit form:** text, priority, due, start, tags, recurrence,
  description, and **Under** (parent id; empty means top level). Save calls
  `add` or `edit` with a modifiers dict that uses the same keys as the CLI's
  modifiers. A `TaskliError` shows inside the form, and the form stays open.
- **List picker:** fuzzy matching over list names with `models/fuzzy`.
- **Confirm dialog:** used for deleting a list.

### Global keys

- `ctrl+z`: `history.undo`, with a toast showing what was undone.
- `tab` / `shift+tab`: move between panes.
- `j/k/h/l`: work alongside the arrow keys.
- A key maximizes the focused pane, and a key hides or shows the sidebar.
- `q`: quit.
- The keys are fixed in code. There's no keymap config.

### Feedback

A command's `CommandResult` shows as toasts: changes (`Change.summary` plus
its notes), warnings, and messages. A `TaskliError` shows as an error toast.
Nothing is printed to stdout while the TUI runs.

## Data flow and refresh

- Commands run synchronously on the UI thread. Files are small, and each
  command is one lock plus one save.
- After every action the TUI reloads the sidebar, the task pane, and the
  details.
- A one-second `set_interval` compares the mtimes of the files in the
  storage folder, and reloads when any changed. This picks up `tk` runs in
  other terminals.
- After a reload the cursor goes back to the same top-level id, or failing
  that to the same row position, because subtask ids are positions and
  shift when siblings move.
- The TUI reads through `views.list_view`, so `auto_prune` applies as in the
  CLI: marking a root done makes it vanish on the reload, and `ctrl+z` brings
  it back. `H` therefore matters mostly for subtasks. This is the user's
  decision; no read option or Rule 6 change is needed. A prune saves the
  list, which changes an mtime, so the next poll reloads once and is then
  stable.
- Marks survive a reload while their task is unchanged: a mark is kept when
  its `(list, id)` still exists and the text it was made on still matches, and
  dropped otherwise. Polling pauses while a form is open, because subtask ids
  are positions and an outside change can shift them. Every mutation also
  re-checks the item against the text it was shown with, so a mark that
  survived a shift can't hit another item.

## Architecture

- New package `src/taskli/tui/`, placed in the "Layers" contract between
  `cli` and `commands`. `tui` imports `commands`, `models`, and the leaves.
  It never imports `cli` or `cli._render`.
- New contract: "Only tui uses textual".
- Styled text uses Textual's `Content` and `Style` rather than rich, so
  "Only render uses rich" stays as it is. If something can't avoid rich, the
  plan says so and asks.
- `cli` gets a `--ui` flag (a `Command` in a `cli/` command file plus an
  entry in `parser.COMMANDS`). Its `run` imports `taskli.tui` inside the
  function. If `textual` is missing, it returns exit 1 with the hint
  `uv tool install 'taskli-cli[tui]'`.
- **Saved view resolver.** `cli` passes `tui.run()` a function from a view
  name to a plain description of what the view shows: a list view (list
  name, `Filter`, planned, include_descendants), an all-lists view (`Filter`,
  planned), an agenda (window), or a find (text). argparse stays in `cli`.
- Packaging: `[project.optional-dependencies] tui = ["textual>=..."]`, and
  Textual in the dev dependency group, so mypy and pytest cover it.
- `ARCHITECTURE.md`: Rule 1 gets the new layer and its inner order. Rule 5
  names the TUI as the other front end.
- `.claude/CLAUDE.md`: the module map gets `tui/`.
- `completions/` regenerated for `--ui`. A `docs/tui.md` page covers keys and
  tabs.

## Tests

- Textual pilot (`App.run_test()`) tests under `tests/unit/tui/`, using
  `taskli_env`, covering each key's command call and its effect on disk, the
  forms' error path, the refresh poll, and keeping the cursor after a reload.
- A CLI test for `--ui` with Textual missing (the hint, exit 1).
- A cold-import test asserting `import taskli.cli` doesn't load `textual`.
- The 95% coverage gate still applies. No SVG snapshot tests.

## Left to the builder

- Widget choice (`Tree` vs `ListView`/`DataTable`), CSS, and the exact
  maximize and hide-sidebar keys.
- The tui package's internal module split and its import-linter inner
  layering.
- Debounce details of the mtime poll.
- The minimum Textual version (pick the current stable release).
