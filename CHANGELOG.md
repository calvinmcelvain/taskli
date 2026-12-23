# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [2.1.0] - 2026-12-23

### Added

- `tk --config` has a Description column saying what each setting does.
- `tk --config show_planned true` shows planned tasks with current ones in list
  views and the TUI's Tasks tab.
- `t` in `tk --ui` picks a theme, saved as the `tui_theme` config setting.
- `ctrl+p` in `tk --ui` opens a command palette of actions and lists.
- `ctrl+o` in `tk --ui` starts jump mode: press a letter to go to a tab or pane.
- `ctrl+f` or the 🔍 in `tk --ui` opens a page that searches every list.
- `/` on the `tk --ui` Tasks tab narrows the tree to matching tasks.

### Changed

- Opening a saved `--find` view in `tk --ui` goes to the search page instead of
  showing a message that search isn't available.

### Fixed

- `tk --config` prints `default_priority` by name, such as `medium`, instead of
  `Priority.MEDIUM`.

## [2.0.0] - 2026-12-19

After upgrading, your lists fail to load until you run `tk --migrate`. Back up
your storage directory first (`tk --path` prints it): migrating can't be
undone.

### Changed

- **Breaking:** an item id is no longer a position in a list. Every top-level
  item now has a number that is unique across all lists and stays the same when
  items are sorted, moved, or removed. `tk -d 5` marks item 5 done in whichever
  list it is, where it used to mean the fifth item of the default list. Subtasks
  are still numbered by position under their parent (`5.1`, `5.2`).
- **Breaking:** list and trash files must be upgraded once with `tk --migrate`,
  which gives every item, including those in the trash, its new id. Migrating
  can't be undone, so back up your storage directory first (`tk --path` prints
  it).
- **Breaking:** `-mv` keeps the status and completion time of an item and its
  subtasks. It used to reset them to not started. `--copy` still does.
- **Breaking:** `-e` no longer accepts a `LIST` after the ids. In
  `tk -e 1 work -p high`, `work` is now read as an id. Put `LIST` first, or
  leave it out.
- **Breaking:** with several `-a`, a modifier now applies to the `-a` before it.
  It used to apply to every item, wherever it stood. `tk work -a x -a y -p high`
  now gives `high` to `y` only, and `tk -a x -a y --under 5` nests only `y`.
  Put the modifiers before the first `-a` (`tk work -p high -a x -a y`,
  `tk --under 5 -a x -a y`) to get the old result. A `--tag` after an `-a`
  adds to the shared tags, and `--due none` after an `-a` drops a shared due
  date.
- **Breaking:** a list name can no longer start with `@`, which now runs a saved
  view. This covers new names, `--rename` targets, and the default list. An
  existing `@x` list can't be reached by name, so rename its file by hand.
- Confirmation lines show an id with a `#` (`✓ done #5.1 Write report (work)`).
- A restored top-level item gets its old id back if it is still free.
- `after_change list` prints the same item lines as `line`, then the lists.
  `--undo` prints one `undid:` line per item change, worded like those lines
  (`undid: removed #6 Write report (work)`).
- `--prune` prints one line per pruned item instead of a count for each list.
  With nothing to remove it prints `nothing to prune.` once. `silent_prune`
  now prints just those lines.
- `-mv` and `--copy` in `list` mode and in `undid:` lines show the item's new
  id and target list, not the source list and the old id.
- One-line messages cut a task title over 45 characters and end it with
  `...`. List and detail views still show the full title.

### Added

- `-d`, `-i`, `-u`, `-rm`, `-e`, `-D`, `-mv`, and `--copy` find an item by its
  id in any list, so they no longer need `LIST`. With a `LIST`, they look only
  there.
- One command can act on items in different lists (`tk -d 5 12`).
- `tk -a "..." --under 5` adds a subtask to item 5 without naming its list.
- `-e --under` can nest an item under one in another list. The item moves to
  that list, and the confirmation shows where it came from.
- `--every` repeats a task. `tk work -a "Water plants" --every week` adds the
  next one when you mark it done (`day`, `week`, a weekday, `N days`, or
  `N weeks`). `--every none` stops it.
- `default_sort manual` keeps items in the order you give them. `--before ID`
  and `--after ID` on `-a` and `-e` place an item next to another one, and
  fail unless `default_sort` is `manual`. Switching to another sort overwrites
  the order.
- `tk --find TEXT` fuzzy-searches task text and descriptions across all lists,
  subtasks included, best match first. Each id works directly with `-d`, `-e`,
  and the other item actions.
- `--save-view NAME` saves the flags of a default view, `--agenda`, or `--find`.
  Run it with `tk @NAME` or `--view NAME`, remove it with `--drop-view NAME`,
  and list saved views with `--views`.
- `tk --log [WINDOW]` shows completed tasks by the day you finished them, across
  all lists, subtasks, and the trash. The default window is the new
  `log_window` config setting.
- `tk --stats [WINDOW]` summarizes completions per list and tag, completions per
  week, late completions, streaks, and the overdue and open trend. Daily counts
  for the trend are saved to `.daily-counts.json` after commands that change
  files, and `--undo` doesn't restore that file.
- `tk --ui [LIST]` opens a full-screen terminal UI with a list sidebar, a task
  tree with priority and due columns, and a details pane, plus Agenda, Done, and
  Trash tabs. The Done tab shows the stats and the done log. One keypress marks
  tasks done, edits, moves, reorders, or removes them, and `ctrl+z` undoes. Add
  rows put a new task or subtask in place, the Under dropdown picks a parent,
  you can drag pane edges to resize them, and `h` lists every key. Install it
  with the `tui` extra (`uv tool install 'taskli-cli[tui]'`); without it,
  `tk --ui` prints that hint and exits 1. See [the guide](docs/tui.md).

### Fixed

- Moving an item to the list it is already in (`tk work -mv work 2`) duplicated
  it.
- Changing a list whose file had been copied by hand under a new name saved over
  the original file. The copy is now a list of its own.
- `--prune --all` pruned a list twice, and put its items in the trash twice, when
  two names reached the same file, e.g. through a symlink.
- A list file or config file that isn't valid UTF-8 no longer crashes taskli. It
  is now a normal error.
- The error for a missing list now suggests `tk --lists`. It used to name a
  command that doesn't exist (`task --lists`).
- `--rename ""` is now an error. It used to show the default view.
- Tags and list names containing brackets print as typed. A tag like `[/x]` no
  longer crashes the list view, and `[red]` no longer disappears.

## [1.3.0] - 2026-12-14

### Added

- `--start WHEN` on `-a` and `-e` sets a start date, written like a `--due`
  date. Until that day the task is planned: it and its subtasks are hidden from
  the default view, the reminder line, and the agenda's due tasks. The view says
  how many it hid. `--start none`, `--start ""`, or a bare `--start` clears it.
- `--planned` on the default view shows only planned tasks. It combines with
  `--tag`, `-p`, `--due`, and `--all`.
- `tk --agenda` lists the tasks that start within the window in a "planned"
  section after the due ones. Without any, its output is the same as before.

### Fixed

- A very large `--agenda` window, such as `--agenda 9999999`, no longer crashes.
  The limit is now 36500 days, and anything above it is a normal error. A larger
  `agenda_window` already saved in the config is read as 36500.

## [1.2.0] - 2026-12-13

### Added

- `tk --trash` shows removed items from every list, newest first, and
  `tk --restore N...` puts them back where they came from.
- `trash_retention_days` config setting: how long removed items are kept
  (default 30; `0` or `none` keeps them forever).
- `prune_to_trash` config setting: send items removed by `--prune` and
  `auto_prune` to the trash instead of deleting them (off by default).
- `tk --undo` reverts the last command that changed a list, the trash, or the
  config, including `--delete` and `--prune`. Run it again to step back further.
- `undo_depth` config setting: how many commands can be undone (default 10).
  Copies of changed files, including deleted items, are kept in `.undo/` in the
  storage directory. `tk --config undo_depth 0` erases them and turns undo off.
- More ways to write a `--due` date: `in 3 days`, `in 2 weeks`, `eow` (Friday),
  `eom` (the last day of the month), `next fri` (Friday of next week),
  `next week`, and a month and day without the year (`dec 20` or `12-20`),
  which means the next time that day comes around.

### Changed

- `-rm` now moves items to the trash instead of deleting them. By default they
  stay on disk, in `.trash.json` in the storage directory, for 30 days.
- `--undo` is now its own command. It used to be read as an abbreviation of
  `--undone`. `-u` and `--undone` are unchanged.

### Fixed

- `tk --prune --all` with no `LIST` pruned and reported the default list twice.
- With `after_change list`, `tk --prune --all` nested unrelated lists under the
  first one. Each now gets its own tree.
- A save interrupted by a crash or a full disk no longer leaves a list or the
  config file truncated. The old contents stay in place.
- Commands run at the same time no longer overwrite each other's changes. They
  wait their turn, and give up with an error after 10 seconds.
- A very large count, such as `--due "9999999 days"`, no longer crashes. It is
  now a normal error.

## [1.1.0] - 2026-12-12

### Added

- `after_change` config setting: what prints after a command changes items
  (`quiet`, `line`, `list`, or `last-view`, which replays your last default
  view or `--agenda`).
- `-e` takes several ids and applies the same modifiers to each
  (`tk work -e 1 2.1 3 -p high`). A missing id prints a warning and the rest
  are still edited. `-t` and `--under` still take a single id.

### Changed

- After `-a`, `-e`, `-d`/`-i`/`-u`/`-rm`, `-mv`, `--copy`, and `--prune`,
  taskli now prints one confirmation line per item
  (`✓ done 2.1 Write report (work)`) instead of re-rendering the list.
  `tk --config after_change list` restores the old output.
- An all-digit list name after `-e`'s id (`tk -e 1 2024`) now reads as another
  id. Put `LIST` first instead: `tk 2024 -e 1`.

## [1.0.2] - 2026-11-20

Version 1.0.1 was never published: its tag name was reserved by an immutable
release and could not be created. These changes ship as 1.0.2.

### Added

- Clear a task's due date with `-e --due none`, `--due ""`, or a bare `--due`.
  On `-a` these are accepted and leave the item undated.

### Fixed

- `-e --desc` can now clear a description on Windows shells that drop an empty
  argument: a bare `--desc` or `--desc none` clears it. As a result, a
  description of exactly `none` can no longer be set.

### Changed

- A bare or blank `--due` is now an error on the default view (`--due none`
  still lists undated tasks), and `--desc ""` or a bare `--desc` is an error
  there too, where it was previously ignored.

## [1.0.0] - 2026-11-05

1.0 begins the [stability promise](docs/stability.md): the CLI flag grammar and
the on-disk schema stay compatible across 1.x.

### Added

- First release on PyPI as `taskli-cli`: `uv tool install taskli-cli` or
  `pipx install taskli-cli`. The `tk` and `taskli` commands are unchanged.
- Nested subtasks at any depth, addressed by dotted ids (`1.2.1`) and created
  with `--under`. `-e --under` re-nests an existing item; `--under ""` moves it
  back to the top level.
- Due dates: `today`, `tomorrow`, `next-week`, `N days`, `N weeks`, weekday
  names, and `MM-DD-YYYY`. Filter with `--today`, a repeatable `--due` (OR),
  and `--due none` / `--undated`.
- `tk --agenda`: one cross-list timeline with a Priority column, a
  configurable window (`agenda_window`), and `agenda_include_overdue`.
- A due/overdue reminder banner above commands, controlled by
  `show_reminders`.
- `-D` / `--details` shows one task in full: description, timestamps, subtasks.
- Task descriptions (`--desc`), flagged with a `¶` in tables.
- `-d`, `-i`, `-u`, and `-rm` can be combined in one call.
- Sublists inherit their parent list's color (`inherit_sublist_color`).
- `silent_prune` config option to print only the `--prune` summary.
- Schema versioning for list and config files, and `tk --migrate` to upgrade
  them.
- Checked-in shell completion scripts for bash, zsh, and PowerShell, and faster
  tab completion.

### Changed

- **Breaking vs 0.3.0-beta:** list and config files written by 0.3.0-beta must
  be upgraded once with `tk --migrate`. taskli errors and points to it rather
  than rewriting files itself.
- Requires Python 3.12 or newer.
- Item tables fold the ID, state, and text columns into a single `Task` column.
- `uv tool install` is now the recommended install path.

## [0.3.0-beta] - 2026-08-12

### Added

- Move and copy items between lists.
- Several modifiers in one command, and per-item tags and priority when adding
  multiple items.
- A `modified_at` timestamp on items.
- `tk --version` and `tk --path`.
- The default list is shown in bold in `--lists`.

### Changed

- **Breaking:** the command-line grammar was rewritten so every action is a
  flag.
- Item ids follow the list's sort order.

## [0.2.0-beta] - 2026-08-03

### Added

- A user config file, managed with `--config`.
- A test suite with coverage reporting.

### Changed

- Subparsers were replaced with plain arguments.
- Models were renamed to `Taskli*`, and `todo` became `task`.

## [0.1.0-beta] - 2026-07-31

### Added

- Initial release.

[Unreleased]: https://github.com/calvinmcelvain/taskli/compare/v2.1.0...HEAD
[2.1.0]: https://github.com/calvinmcelvain/taskli/compare/2.0.0...v2.1.0
[2.0.0]: https://github.com/calvinmcelvain/taskli/compare/v1.3.0...2.0.0
[1.3.0]: https://github.com/calvinmcelvain/taskli/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/calvinmcelvain/taskli/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/calvinmcelvain/taskli/compare/v1.0.2...v1.1.0
[1.0.2]: https://github.com/calvinmcelvain/taskli/compare/v1.0.0...v1.0.2
[1.0.0]: https://github.com/calvinmcelvain/taskli/compare/v0.3.0-beta...v1.0.0
[0.3.0-beta]: https://github.com/calvinmcelvain/taskli/compare/v0.2.0-beta...v0.3.0-beta
[0.2.0-beta]: https://github.com/calvinmcelvain/taskli/compare/v0.1.0-beta...v0.2.0-beta
[0.1.0-beta]: https://github.com/calvinmcelvain/taskli/releases/tag/v0.1.0-beta
