# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Setup (editable install with dev deps; `uv sync` creates `.venv` with the `dev` dependency group):
```bash
uv sync
source .venv/bin/activate
```

Run the CLI once installed: `tk ...` or `taskli ...` (both entry points defined in `pyproject.toml`, pointing at `taskli.cli:main`).

Test:
```bash
pytest -q                                            # full suite
pytest tests/unit/test_cli.py                        # one file
pytest tests/unit/test_cli.py::TestAdd                # one class
pytest tests/unit/test_cli.py::TestAdd::test_creates_list_if_missing  # one test
```

Lint / format / type-check (all run in CI, `.github/workflows/ci.yml`, matched against Python 3.12):
```bash
ruff check .
black --check --line-length 79 .
isort --check-only .
mypy src tests
```
Drop `--check`/`--check-only` from `black`/`isort` to auto-fix.

## Architecture

Single package, `src/taskli/`, with a strict dependency direction
(`exceptions` → `models` → `{storage, render}` → `logic` → `cli`; nothing
later is imported by something earlier — and `logic` imports `storage`
but never `render`). `cli` imports `resolve_storage_dir` / `scan_list_names`
from the `env` leaf at module scope, and takes `logic` / `render` /
`storage.load_config` as function-local imports so the tab-completion path
(`import taskli.cli`) skips pydantic and rich.
`hierarchy` is a second leaf beside `exceptions` — a pure-string module
any layer may import — and `migrations` a third (stdlib-only, operating
on raw parsed file dicts before model validation; imported by `storage`).
`env` is a fourth (`os` + `pathlib` only — `resolve_storage_dir` /
`scan_list_names` / `CONFIG_FILE_NAME` / `LAST_VIEW_FILE_NAME` /
`TRASH_FILE_NAME` / `LOCK_FILE_NAME` / `NEXT_ID_FILE_NAME` /
`UNDO_DIR_NAME`; the one leaf that touches the filesystem, imported by `storage`, `logic`, and `cli`).
`models` is itself a small sub-package rather than one file (with
`attributes.py`, `dates.py`, `paths.py`, and `undo.py` the leaves inside it
and `registry.py` layered on `attributes.py` + `dates.py`, `dates.py`
importing `attributes.py` for `is_clear_token`, and `trash.py` on top,
importing only `tasks.py`) — see below.
`models/__init__.py` is empty: every symbol is imported from its owning
leaf module directly (`from .models.tasks import TaskliItem`), though the
`registry` module stays `from .models import registry`.

- **`models/`** package (`attributes.py` for `Priority`/`Color`/`Status`
  plus the `Operator` enum (`EQ`/`CONTAINS`/`LT`/`GTE`) and its `compare()`,
  `dates.py` for the due- and start-date value parser, `paths.py` for the dotted
  item-path sort key, `config.py` for
  `Config`/`SortBy` (whose `inherit_sublist_color: bool = True` field,
  alongside `auto_prune` / `silent_prune` / `show_reminders` /
  `agenda_window` / `agenda_include_overdue`, is additive with a Python default so it needs
  no migration — `storage` reads it when creating a sublist; likewise
  `after_change: AfterChange = "line"`, beside `silent_prune`, where
  `AfterChange` is a `type` alias for `Literal["quiet", "line", "list",
  "last-view"]` exported in `__all__` — additive, no migration, a bad value
  rejected by pydantic's Literal check through `Config.set_value` as
  `InvalidConfigValueError`, read only by `cli._dispatch`, which passes it
  to `_emit` as `mode`; and, also additive with no migration,
  `prune_to_trash: bool = False`, read by `logic._prune_list`, and
  `trash_retention_days: int = Field(default=30, ge=0, le=36500)`, read by
  `logic._purge_and_save_trash`, where `0` keeps entries forever, the cap
  keeps date math from overflowing, and a `mode="before"` validator maps an
  `is_clear_token` string to `0`, and
  `undo_depth: int = Field(default=10, ge=0, le=100)`, read by
  `logic._undo_depth`, where `0` turns undo off and deletes its history),
  `tasks.py`
  for `TaskliItem`/`TaskliList`, `trash.py` for `Trash`/`TrashEntry`,
  `undo.py` for `UndoEntry`/`FileChange`/`FileState`,
  `query.py`
  for the `Filter`/`Criterion`/`Sort` value objects, `registry.py` for the
  per-attribute `Attribute` dataclass + `ATTRIBUTES` table) — Pydantic
  models and enums, plus the plain frozen dataclasses in `query.py` and
  `registry.py`. The `Operator.LT`/`Operator.GTE` `compare()` branches are
  generic (not date-named) and short-circuit to `False` when either side
  is `None`; `GTE` (`value >= operand`) exists for
  `query.agenda_criteria`'s window lower bound (omitted when
  `agenda_include_overdue` is true) and `query.planned_criteria`, and
  carries no `registry.filter_operators` entry — it is built into
  `Criterion`s directly by those two, bypassing that facet.
  `agenda_end(window) -> date | None` is the window's last day (`None` for
  `overdue`), shared by `agenda_criteria` and `logic.agenda`.
  `planned_criteria()` is `start_date GTE` today plus `done EQ False`; it
  has no upper bound, since `logic.agenda` applies that with
  `started_items(agenda_end(token))`, which also drops the children of an
  item starting after the window.
  `Priority._missing_` / `Status._missing_` accept only a
  case-insensitive label string now — the old container-form (`dict` with
  a `"label"` key) branch is gone, since unwrapping that shape is a
  `migrations.py` step. `attributes.py` also holds `is_clear_token(raw:
  str) -> bool` — `raw.strip().casefold()` is blank or `"none"` — the
  one shared "clear this attribute" test behind `--due` / `--start` /
  `--desc` clearing and `trash_retention_days none`. `dates.py` sits beside `attributes.py`
  (imports only `calendar`, `re`, `datetime`, `..exceptions`, and
  `.attributes` for `is_clear_token` — nothing else from `models/`):
  `parse_due_date(str) -> datetime | None` returns `None` for a clear
  token (blank or `none`, via `is_clear_token`), then tries the private
  `_resolve_day(keyword) -> date | None`, then explicit `MM-DD-YYYY`, all
  normalised to midnight, and raises `InvalidModifierValueError` (listing
  the accepted forms) on anything else, including a count too large for a
  date. `_resolve_day` accepts `today`/`tomorrow`; `N days`/`N weeks`, with
  an optional leading `in`; a bare weekday name (full or 3-letter, via the
  module-level `WEEKDAY_INDEX` map — resolves to the closest upcoming
  occurrence, today-is-that-weekday means +7); `eow` (Friday, today
  included, so on a weekend the coming one); `eom` (last day of the current
  month); `next` plus a space or hyphen, then `week` (+7) or a weekday (that
  day in the next Monday-to-Sunday week, so `next fri` can be later than
  `fri`); and a month and day with no year (`dec 20`, via the hand-written,
  locale-independent `MONTH_INDEX` map, or `12-20`). The last goes through
  the private `_next_occurrence(month, day) -> date | None`, which infers
  the year forward: the first such day on or after today, looking eight
  years ahead so `feb 29` always finds a leap year. A past date therefore
  needs the full `MM-DD-YYYY`. `today() -> date` and `midnight(value) -> datetime` are the
  mockable / normalising seams. `parse_agenda_window(raw: str) -> str`
  lives in this same leaf (same shape: stdlib + `..exceptions` + `.attributes`) —
  it validates/normalises a `--agenda`/`agenda_window` token to
  `"today"`/`"week"`/`"overdue"` or a digit string from 1 to
  `MAX_AGENDA_DAYS` (36500, which keeps date math from overflowing),
  raising `InvalidModifierValueError` otherwise; it's the one source of
  truth both `Config.agenda_window`'s validator and
  `query.agenda_end` call, kept in `dates.py` rather than `query.py`
  specifically so `config.py` (which only imports leaves) doesn't gain a
  new `-> query.py` edge. 1.2.0 could save a larger `agenda_window`, so the
  validator reads one from a saved file as 36500 rather than failing the
  whole config. It knows the value is saved from the validation context that
  `storage._validate_config` passes (used by `load_config` and `migrate_all`);
  `Config.set_value` passes none, so `--config` still rejects it. `paths.py` is a third leaf beside
  `attributes.py` / `dates.py` (imports nothing): `path_key(path: str) ->
  tuple[int, ...]` splits a dotted item path into its integer segments
  (`"1.10" -> (1, 10)`, so it sorts after `"1.2"`), the one shared
  sibling-ordering key; its first element is the item's global root id. It lives here, not in `hierarchy.py`, because
  `hierarchy.py` is list-name math (`int(s)` per segment would raise on a
  real name like `work.meetings`) and `models/tasks.py` can't import
  `hierarchy` under Rule 1 — `paths.py` is imported by `tasks.py`.
  `registry.py` layers on `attributes.py` +
  `dates.py` (runtime imports `.attributes` and `.dates`): `ATTRIBUTES`
  is keyed by field name
  (`id`/`status`/`text`/`description`/`priority`/`tags`/`due_date`/`start_date`/`created_at`,
  plus the list `color`), insertion order = render column order, and each
  entry carries **domain + render + modifier facets** — `filter_operators`
  / `filter_default_operator`, `sort_key` / `sort_descending`,
  `column_header` / `column_justify` / `render_format` / `render_style`
  (only `priority` / `tags` / `due_date` still carry render-column
  facets — `id` / `status` / `text` / `description` lost theirs, and
  `text` its `render_style`, when the items table folded its `ID` /
  `State` / `Text` / `""` columns into one `Task` column, #104;
  `start_date` has a `render_format` but no `column_header`, so it adds no
  column, and no sort or filter facets;
  `render_style` returns a rich colour *name* string, never imports
  rich), plus `parse` (the `str -> value` callable — `priority`'s
  `Priority[...]` lookup, moved here from `cli.MODIFIER_FLAGS`,
  `due_date`'s and `start_date`'s `parse_due_date`, and `description`'s `None if
  is_clear_token(s) else s`, so a blank or `none` description clears
  rather than stores) and `modifier_ops` (a frozenset of
  op-name strings, `"add"`/`"edit"`, marking which item actions may set
  the attribute). Module helpers `sortable()` / `renderable()` /
  `filterable()` / `modifiable(op)` select the entries carrying the
  matching facet. The sort facets feed `query.Sort` +
  `Config.default_sort` validation, the render facets feed
  `render._items_table`, the filter facets (`filter_operators` /
  `filter_default_operator`, `filterable()`) feed `cli._dispatch`'s VIEW
  `Criterion` loop, and the modifier facets (`parse` / `modifier_ops`,
  `modifiable(op)`) feed `logic._resolve_modifiers` + `cli._modifier_values`.
  The argparse vocabulary (flags / `nargs` / `metavar` / `dest`) for the
  same attributes lives in `cli.MODIFIER_FLAGS`, not here (see
  ARCHITECTURE.md Rule 2).
  `TaskliItem` is a **recursive tree**: `id: str` is, for a root (top-level)
  item, a **global id** — a number unique across every list (`"142"`) — and, for a
  subtask, its root's id followed by its dotted position (`"142.1"`,
  `"142.1.2"`). The `is_root` property is "no `.` in the id". The model never
  allocates a global id: callers pass one in (`logic._new_ids`), and
  `children: list[TaskliItem]` (default `[]`, last field, needs
  `TaskliItem.model_rebuild()` for the self-reference) holds nested
  subtasks at **arbitrary depth** (the 2-level cap is a *list-name*
  limit, it does not reach item paths). There is no `progress` / rollup
  property — completion shows through the indented child rows and their
  own state markers. Module helper `walk_items(items) -> list[TaskliItem]`
  (pre-order DFS flatten, exposed by `taskli.models.tasks`) is what
  `TaskliList.get_item` and the model's own lookups iterate (`render`
  walks its own `_task_rows` tree instead, #104). `TaskliList` also carries
  `view_only: bool` (`Field(default=False, exclude=True)`) — a
  persistence-policy hint set on the deep-copied filtered views built in
  `logic._grouped_lists`; `storage.save_list` raises `RuntimeError`
  rather than persist a `view_only` list.
  `TaskliList` owns all item-mutation
  logic (`add_item`, `edit_item`, `add_tags`, `mark_done`, `mark_undone`,
  `mark_in_progress`, `remove_item`, `reindex`, `sort_by`, `resort`,
  `sort_by_index`, `filtered_items`, `started_items`, `planned_count`,
  `prune`, `done_subtrees`,
  `copy_item`, `move_item`, `attach_item_ref`, ...) as methods, not free
  functions — storage and CLI code call into these rather than
  manipulating `items` directly. `TaskliItem.status` is a tri-state `Status` (`TODO`/`IN_PROGRESS`/`DONE`, default `TODO`);
  each member carries a `marker` (`☐` / `■` / `■`) and a `color`
  (`Color.WHITE` / `Color.CYAN` / `Color.WHITE`), and a `marker_style`
  property returns `"dim"` for `DONE` else that `color` — the single
  source the `Task` column and `render_item_details`'s header paint the
  leading state glyph with, #104; `Color` moved above `Status` /
  `Priority` in `attributes.py` so the `Status` tuples can name it.
  `done` is a **derived, read-only property** (`status == Status.DONE`)
  kept for call sites (`prune`, `render.py`) that only need a plain bool
  — it is not a settable field. Legacy on-disk shapes (a `done: bool`
  key instead of `status`, a missing `modified_at`, a `priority`/`status`
  dict) are no longer translated at construction time — that logic moved
  to `migrations.py`, and a file on an older schema now raises on load
  rather than self-healing (see `storage.py` / `migrations.py` below).
  `due_date: datetime | None`, `start_date: datetime | None` (#156), and
  `description: str | None` (all after
  `completed_at`, all default `None`) were added with **no
  `CURRENT_LIST_VERSION` bump and no migration step** — additive,
  nullable, defaulted fields that pydantic fills on `model_validate` of
  an old file, exactly as `completed_at` was added (a bump would raise
  `OutdatedListFileError` on every existing file until `tk --migrate`).
  `due_date` and `start_date` values are normalised to midnight on input.
  `starts_after(day)` is true for a not-done item whose `start_date` is later
  than `day`. An item is **planned** when `starts_after(today())`, so an
  in-progress item can be planned and a done one never is. `description`
  lost its dedicated `*` marker column with the `Task`-column collapse
  (#104) and full display still only returns with `--details` (#96), but
  `render._task_cell` now appends a dim `¶` after the task text whenever
  `item.description` is set (#117) — a bespoke indicator, not a
  `registry.ATTRIBUTES["description"]` render facet, so it shows in both
  the items table and (since `render_agenda` shares `_task_cell`, #116)
  the `--agenda` table for free.
  **Invariant: within a root, sibling order is id order** — each group of
  subtasks gets its ids by position (`reindex`), and only a sort
  (`sort_by`) changes position. It does not hold for roots: a root's id never
  depends on its place in `items`, whose stored order is kept as is.
  `reindex` renumbers only each root's descendants
  (the children of `"142"` become `"142.1".."142.k"`,
  recursively — mutating `item.id` in place so held refs survive); it
  runs after any
  removal, after every add (via `resort`, see `cli.py` below), and on every
  load. `resort(sort)` is `sort_by(sort)` + `reindex()` in one call — the
  two always travel together, so every caller that needs "sort then
  renumber" (adding an item, changing `default_sort`) goes through this
  instead of duplicating the pair. It can move roots, but they keep their ids. Both take a `Sort` value object
  (`query.py`): `sort_by` is no longer a `match` on the `SortBy` string,
  it sorts each sibling group with `sorted(..., key=sort.key,
  reverse=sort.descending)` and recurses into `children`,
  with the per-mode key funcs (`created_at`, `priority.index`, the tags
  tuple) now living on each registry entry's `sort_key`
  (`registry.ATTRIBUTES[...].sort_key`) — `query._SORT_KEYS` is gone.
  `Sort.__post_init__` validates `attr_key` against `registry.sortable()`,
  and `Sort.from_default_sort` reads `sort_descending` off the registry
  entry (the old hard-coded `descending=(value == "priority")` is gone).
  `SortBy` is likewise no longer a `Literal` — it is a plain `str` alias
  (kept for the package export / call sites), and `Config.default_sort` is
  a `str` field with a `field_validator` rejecting anything not in
  `registry.sortable()`. The `str → Sort` conversion is
  `Sort.from_default_sort`, called in `logic.py` at the `add`/`edit --under`/
  `restore`/`move`/`copy`/`set_config` call sites (`storage.resort_all_lists` just
  receives the resulting `Sort`).
  `sort_by_index` is the inverse — it
  reorders each group of subtasks (not the roots) to match existing `id` values
  (keyed on `paths.path_key`), recursively — and exists solely so
  `storage.py` can enforce the invariant before writing, without touching
  `.items` directly. Editing an item's `priority`/`tags`/`due_date` does *not*
  trigger a resort, so under a non-`created_at` `default_sort` (including
  `default_sort due_date`) an edited item can visibly sit out of sort
  order until the next add or `default_sort` change — a known, accepted
  gap. Re-parenting via `-e --under` **does** resort (the item lands in
  `default_sort` order within its new sibling group), unlike other `-e`
  edits. Every id-taking method (`get_item`, `edit_item`, `add_tags`,
  `mark_done`/`mark_undone`/`mark_in_progress`, `remove_item`,
  `copy_item`, `move_item`) accepts `str | int` and normalises via
  `str()`, so existing int-passing call sites keep working; `get_item`
  searches `walk_items(self.items)` and raises `ItemNotFoundError` for a
  missing id, or `AmbiguousItemError` for one that several items in the list have
  (only a hand-edited file can) — there's no plural/batch variant on the model.
  `remove_item`/`copy_item`/`move_item`/`mark_*` are thin wrappers that
  `get_item` the id and delegate to a `*_ref` variant
  (`remove_item_ref`/`copy_item_ref`/`move_item_ref`/`mark_*_ref`) taking
  an already-resolved `TaskliItem`; `remove_item_ref` finds the
  containing sibling list by identity and drops the item with its whole
  subtree (cascade), then `reindex()`es. `reparent_item` /
  `reparent_item_ref` are the same wrapper/`*_ref` pair: an identity
  splice that detaches the item + subtree and re-appends it under the
  new parent (or `self.items` when `parent_path` / `parent` is `None`), preserving
  `status` / `completed_at` / `modified_at`, with a cycle guard raising
  `InvalidReparentError` when the target is the item itself or one of
  its descendants. Both work within one list; `logic.edit` handles a parent in
  another list with `remove_item_ref` + `attach_item_ref`.
  `attach_item_ref(item, parent, root_id=None)` is its tail, shared with
  `move_item_ref` and `logic.restore`: append a detached item + subtree under
  `parent` (or the
  top level when `None`) and `reindex()`, leaving status and timestamps
  alone. `attach_item_ref`, `reparent_item(_ref)`, and `move_item(_ref)` all end
  with that `root_id: str | None = None`, the item's id at the top level: `None`
  keeps its own id, which raises `ValueError` if that is a subtask's, so
  un-nesting a subtask needs a new global id. It is ignored with a parent. Held refs
  survive `reindex()` (it
  mutates `item.id` in place, not identity). `logic`'s batch commands
  (`-d`/`-u`/`-i`/`-rm`/`-e`/`-mv`/`--copy`) resolve every id to a ref up
  front via `_resolve_items` and then mutate the resolved items, rather than
  looping raw ids and catching per id (see below).
  `add_item(text, attrs=None, *, item_id=None, created_at=None,
  modified_at=None, parent_path=None)` and
  `edit_item(item_id, attrs)` take one typed mapping of field name →
  value instead of per-field kwargs: `add_item` splats it into the
  `TaskliItem(...)` constructor (full pydantic validation), `edit_item`
  applies it with a bare `setattr` per key (no `validate_assignment` on
  `TaskliItem` — value correctness is the caller's job, done by
  `logic._resolve_modifiers` running each attribute's registry `parse`);
  an empty `attrs` on `edit_item` is a no-op that leaves `modified_at`
  untouched. `add_item`'s `parent_path` (a dotted item path) nests the
  new item under that parent's `children` instead of at the top level,
  with a provisional child id the following `resort`/`reindex` finalises. Without
  one, `item_id` is required (`ValueError` otherwise), so a caller that forgets
  it can't cause a silent id collision; the caller must make sure it is unused.
  `edit_item` itself has no `parent_path` — re-parenting is a separate
  `reparent_item_ref` (or cross-list attach) call `logic.edit` makes after its
  `edit_item` loop.
  `copy_item_ref` builds its attr mapping generically from
  `registry.modifiable("add")` (re-copying the `tags` list into a fresh
  object), so a new settable field is copied with no `copy_item_ref`
  edit, then recurses each child into the new item's `children` via
  `_copy_subtree` (fresh items, `status` reset to the `TaskliItem`
  default since it isn't an add-modifier).
  `filtered_items(item_filter, *, planned=None)` takes a single `Filter` (`query.py`) and
  returns **deep-copied** narrowed subtrees — an item is kept when it or
  any descendant matches, `children` pruned to the kept copies and the
  originals left untouched (so a filtered forest can never reach
  `save_list`). Combining criteria lives in `Filter.matches` /
  `Criterion.matches`, not in this method: `Filter.criteria` are
  AND-combined (tag + priority), and `Filter.any_of` (a tuple of
  AND-groups, used for repeated `--due` / `--today`) is OR-combined
  across groups, with an item needing to fully match at least one.
  `Filter.active` counts either. `planned` (#156) is `None` to ignore start
  dates, `False` to drop every planned item with its subtree, or `True` to
  keep only those subtrees plus their ancestors (an ancestor's own match
  doesn't count, since it isn't planned). It is a tree operation, not a
  `Criterion` or `Operator`, because whether an item is hidden depends on its
  ancestors, which a per-item criterion can't see.
  `started_items(day)` returns copies without the subtrees that start after
  `day`, and `planned_count(item_filter)` counts the topmost planned items
  with a match in their subtree, i.e. what `planned=False` hid.
  `prune()` works bottom-up: it drops a done item
  only when its *entire* subtree is done (a done leaf always goes, a done
  parent with a surviving un-done descendant stays), returns every
  removed item as one flat list, and `reindex()`es. `done_subtrees()`
  changes nothing and returns the live root of each maximal fully-done
  subtree — what `prune()` would drop, but with the subtrees still intact,
  which the trash needs since `prune()`'s flat list has its children
  already detached. `add_tags(item_id,
  tags)` appends new tags to an item's
  existing tags (deduplicated, order-preserving) — this backs `-e/--edit`'s
  `--add-tag`, as opposed to passing `tags` in `edit_item`'s mapping,
  which replaces the whole list. `copy_item(item_id, target, new_id)` recreates an
  item and its whole subtree at the top level of a
  `TaskliList` as fresh items (root id `new_id`, status reset) via
  `add_item` + `_copy_subtree`. `move_item(item_id, target, root_id=None)` is
  **not** copy + remove: it detaches the same `TaskliItem` object
  (`remove_item_ref`), stamps its `modified_at`, and `attach_item_ref`s it to the
  top level of `target`, so every status, `completed_at`, and child timestamp
  survives, and `target` may be `self`. Neither resorts
  `target` — callers resort once
  after a whole batch, same as `add_item`. `modified_at` defaults to
  `created_at` on `add_item`, and is bumped to `datetime.now()` by
  `mark_done`, `mark_undone`, and `add_tags` unconditionally, and by
  `edit_item` whenever its `attrs` mapping is non-empty (not compared
  against the existing value, so passing the same
  value still bumps it). `mark_undone` resets `status` to `Status.TODO`
  from either `DONE` or `IN_PROGRESS` (not just from `DONE`) and clears
  `completed_at`; `mark_in_progress` sets `status` to `IN_PROGRESS` and
  also clears `completed_at`; `mark_done` sets `status` to `DONE` and
  stamps `completed_at`. All three set `status` unconditionally, with no
  guard on the item's prior state. `copy_item`
  deliberately deviates from `add_item`'s normal "everything is now"
  default: it passes the **source** item's `created_at` through to the
  new item but leaves `modified_at` to be stamped with the copy time,
  via `add_item`'s `created_at`/`modified_at` override params.
  `trash.py` (#153; imports only `.tasks` from the package) models the
  trash file. `TrashEntry` holds `item` (the removed root with its
  subtree), `list_name` (dotted), `parent_path` / `parent_created_at`
  (both `None` for a top-level item; migrating the trash clears only
  `parent_path`, so it can be `None` while `parent_created_at` is set), and
  `removed_at`.
  `TrashEntry.from_item(task_list, item, removed_at)` runs while the item
  is still in its list and deep-copies it, so a later `reindex` can't
  change the recorded path. It finds a subtask's parent by identity, as the item
  whose `children` hold it, so an id that another root shares doesn't matter; a
  top-level item needs no walk, which keeps pruning thousands of them fast.
  `find_parent(task_list)` matches the parent on
  `created_at`, since its path may have shifted; when several items share
  that time (a same-list `--copy`) the one still at `parent_path` wins,
  else the first; no match gives `None`, i.e. the top level. `Trash`
  holds `entries`, newest first — an entry's trash number is its 1-based
  position. `add(entries)` puts them at the front, `take(numbers)`
  returns `(taken, unknown)` with `taken` in **trash order**, not typed
  order (so a parent is re-attached before a child that was removed
  earlier), `purge(days, now)` drops entries older than the window (`0`
  is a no-op), and `rename_lists(renames)` returns whether anything
  changed. Trash numbers are strings throughout, and unrelated to item ids.
  `undo.py` (#154; imports nothing from the package) models one undo entry,
  working on raw file contents rather than parsed lists. `FileState` is a
  file's `text` (its bytes decoded as latin-1, which maps every byte to one
  character and back, so even a corrupted file round-trips exactly) and
  permission `mode`, with a `digest` property (SHA-256 of the bytes).
  `FileChange` is `before: FileState | None` (`None` when the command created
  the file) and `after: str | None`, the digest of the new contents (`None`
  when it deleted the file). `UndoEntry` holds the command's `messages` and
  `files: dict[str, FileChange]`, keyed by file name.
  `diff_states(before, after)` compares two snapshots by contents, not mode;
  in a snapshot a missing key means no such file and a `None` value means it
  couldn't be read, and a file unreadable in either one is skipped.
  `UndoEntry.conflicts(current)` names the files undoing must not overwrite:
  those that exist now but are unreadable or match neither `after` nor
  `before`. Matching `before` is allowed so an interrupted undo can be rerun,
  and so is an empty list in place of one the command deleted or created, since
  viewing a deleted default list recreates it and replacing an empty list loses
  nothing. `UndoEntry.absorb(changes)` folds later changes
  in: a file already in the entry keeps its original `before` and takes the
  new digest, but only if the later change started from the recorded `after`,
  or from `before` (a half-finished undo had already restored the file). Any
  other change in between therefore still shows as a conflict.
- **`hierarchy.py`** — pure list-name hierarchy helpers (`ancestor_chain`,
  `parent_list_name`, `child_list_names`, `descendant_list_names`): dotted-name
  string splitting only, no filesystem, imports nothing from the package.
  Imported by `storage.py`, `render.py`, and `logic.py`.
  `child_list_names`/`parent_list_name`
  have no non-test callers yet but move with the family.
- **`migrations.py`** — versioned schema migrations for on-disk files, a
  stdlib-only leaf beside `hierarchy.py` / `exceptions.py` that operates
  on already-parsed dicts (no `json`, no package imports). Every list, config,
  and trash file carries a top-level `version` key; `file_version(raw)`
  reads it (absent/`null`/non-int → 0). Three ordered chains:
  `_LIST_MIGRATIONS` (`base → v1 → v2`) and `_CONFIG_MIGRATIONS` (`base → v1`),
  where index *i* migrates version *i* → *i*+1, and `_TRASH_MIGRATIONS`
  (`v1 → v2`), where it migrates *i*+1 → *i*+2, since the trash started at v1.
  List and trash steps take `(raw, next_id)`, with `next_id` the first unused
  global id; config steps take only `raw`.
  `_list_base_to_v1` folds a legacy `done: bool` into `status`, fills a
  missing `modified_at` from `created_at`, unwraps a `priority` /
  `status` dict to its `"label"`, and (for the subtasks shape)
  stringifies each `item["id"]` and adds `item["children"] = []`;
  `_config_base_to_v1` unwraps a `default_priority` dict. The subtasks
  change rode that first list step with no version bump, because no real
  data was on v1 yet. It needed a migration step at all — unlike the
  purely-additive `due_date` / `start_date` / `description`, which pydantic just
  back-fills on `model_validate` — because `id` changing type (`int ->
  str`) fails `model_validate` on an int-id file.
  `_list_v1_to_v2` (#149) replaces positional root ids with global ones, numbering
  the roots from `next_id` in file order and rewriting their descendants' paths.
  `_trash_v1_to_v2` does the same for each entry's item, one fresh root id per
  entry, so a trashed v1 item `2` can't collide with global item 2. It also sets
  `parent_path` to `None`, since the old path no longer names the parent;
  `parent_created_at` stays, and restoring finds the parent by it.
  `migrate_list(raw, next_id=1)` / `migrate_config(raw)` /
  `migrate_trash(raw, next_id=1)` deep-copy
  their input, apply every step above the file's version, stamp
  `version = CURRENT_LIST_VERSION` (`2`) / `CURRENT_CONFIG_VERSION` (`1`) /
  `CURRENT_TRASH_VERSION` (`2`),
  and are idempotent. They stay pure functions: `storage.migrate_all` looks up
  `next_id`. `list_needs_migration` / `config_needs_migration` /
  `trash_needs_migration`
  are `file_version(raw) < CURRENT_*_VERSION`. The historical label
  strings (`"done"`, `"todo"`, `"high"`, …) are hard-coded, not imported
  from `attributes.py` — a migration freezes a past on-disk shape, so a
  later enum-label rename must not retroactively change what it means.
  `tk --migrate` (`storage.migrate_all` → `logic.migrate`) is the only
  thing that rewrites an outdated file; `load_*` raises instead of
  healing. Trash entries embed the list item shape, so a
  future `CURRENT_LIST_VERSION` bump that changes items **needs a matching
  trash step**. `CURRENT_UNDO_VERSION` (`1`) is only a stamp:
  undo entries never need a migration, since they hold copies of files on the
  old schema, so `logic.migrate` deletes them all whenever it migrated a
  file. It decides that from `migrate_all`'s outcomes, which include the trash.
- **`env.py`** — stdlib-only leaf beside `hierarchy.py` / `migrations.py` /
  `exceptions.py` (imports only `os` / `pathlib`, nothing from the package),
  and the one leaf that touches the filesystem: `CONFIG_FILE_NAME`
  (`.taskli.json`), `LAST_VIEW_FILE_NAME` (`.taskli-last-view.json`, the
  `after_change last-view` state file), `TRASH_FILE_NAME` (`.trash.json`),
  `LOCK_FILE_NAME` (`.taskli.lock`, the file `storage.storage_lock` locks),
  `NEXT_ID_FILE_NAME` (`.taskli.next-id`, the global id counter),
  `UNDO_DIR_NAME` (`.undo`, the folder of undo entries),
  `resolve_storage_dir() -> Path`
  (expands `TASKLI_PATH` or `~/.taskli` and `mkdir`s it), and
  `scan_list_names(storage_dir) -> list[str]` (a sorted `glob("*.json")`
  stem scan excluding the config, last-view, and trash files — so
  `list_all_lists`, `tk -l`, tab completion, and `migrate_all` never see
  them as lists; the lock file, the id counter, and the undo folder need no
  exclusion, since none of their names match `*.json` and the glob doesn't look inside folders). It exists so `cli.py`'s parser / tab-completion path
  (`import taskli.cli`) can resolve the storage dir and enumerate list
  names without importing `storage.py` — and therefore pydantic.
  `storage.config_file_path` / `storage.list_all_lists` delegate to it, and
  `logic.py` / `cli.py` import `resolve_storage_dir` from `env` directly.
- **`storage.py`** — filesystem persistence. Each list is one JSON file at
  `$TASKLI_PATH/<name>.json` (`TASKLI_PATH` defaults to `~/.taskli`,
  resolved by `env.resolve_storage_dir`). List names double as both the on-disk
  filename and the sublist path: `work.meetings` is a real file
  `work.meetings.json`, not a directory — `hierarchy.py`'s
  `ancestor_chain`/`parent_list_name`/`child_list_names`/
  `descendant_list_names` do the dot-splitting to derive hierarchy from that
  flat file layout. Nesting is hard-capped at 2 sublist levels
  (`list_file_path` raises `TooManyAncestorListsError` past that).
  `ensure_ancestors` auto-creates missing parent lists when a nested name is
  first written to — this is why `tk work.meetings -a "..."` works with no
  prior `tk work --new`. `create_list` / `ensure_ancestors` /
  `load_or_create_list` each take a `config: Config | None = None` keyword:
  when a `Config` is passed, a new (sub)list created with no explicit color
  inherits the nearest existing ancestor list's color (via module-private
  `_inherited_color` walking `ancestor_chain` nearest-first, then
  `_new_list_color` resolving explicit > inherited > `config.default_color`),
  gated on `Config.inherit_sublist_color`; `config=None` keeps the prior
  model-default behavior and only `rename_list` still calls that way. The
  `ensure_ancestors` loop saves each ancestor before resolving the next, so
  a deep chain inherits top-down (`work.meetings` sees `work` a beat before
  `work.meetings.q3` sees `work.meetings`). `save_list` refuses to persist a `view_only`
  (filtered, deep-copied) list — `raise RuntimeError` — a never-happens
  backstop, since `logic` never hands a filtered view to it. `save_list`
  calls `sort_by_index()` before
  writing and `load_list` calls `reindex()` right after parsing — together
  these are the two points that enforce the id-order invariant above, so a
  hand-edited file with non-contiguous subtask ids self-heals on next load. Root ids
  and root order are stored and loaded as they are.
  `load_list` also names the list after its file when the stored name isn't the one
  asked for, since a file copied by hand still holds the original's name, and
  saving under that would overwrite the original. The private `_name_on_disk` gives
  the file's spelling on disk, as another one can reach it too (a case-insensitive
  filesystem, accents): the exact `scan_list_names` entry, else the one that is the
  same file. When the names match there is no scan.
  `is_same_list(storage_dir, name, other) -> bool` tells whether two names reach one
  file (`os.path.samefile`, so symlinks count), comparing the names when either file
  is missing. Use it, not `==`, to decide whether two loaded lists are the same.
  **Global ids (#149):** `.taskli.next-id` holds the next one as a plain integer.
  It is a file of its own so that an `-a` doesn't rewrite the config.
  `load_next_id(storage_dir) -> int` returns the larger of that counter and one
  more than the highest root id in the lists and the trash (at least 1), so a lost,
  stale, or damaged counter can't lead to an id an existing item has. Accepted
  limit: without the file, the id of a permanently deleted item can come back. It
  reserves nothing; `logic._new_ids` counts up from it. `root_ids(storage_dir) ->
  set[int]` is the ids in use by lists. Both read the files as plain JSON via
  `_file_root_ids`, skipping unreadable files and those on an older schema, whose
  ids are positions. `save_list` advances the counter past the highest root id in
  the list and in the file it replaces, **before** writing the list, so stopping in
  between only skips a number. Counting the old file keeps a removed item's id from
  being reused even when the counter was behind (a list copied or synced in). It
  doesn't scan the other lists, and doesn't touch the counter when neither has
  items, which is what makes creating a missing default list
  unlocked safe. `delete_list` does the same for every file it is about to delete,
  before the first one goes, and `save_trash` for the trash file it replaces, so an
  expired entry's id isn't reused either. All three use `_retire_ids`. `migrate_all`
  is the only other writer (`apply_undo` restores the
  file like any other), so removing, pruning, deleting, or expiring never frees an id.
  `load_list` and `load_config` `json.loads` the file first and gate
  the raw dict through `migrations.list_needs_migration` /
  `config_needs_migration` **before** `model_validate`: an older-schema
  file **raises** `OutdatedListFileError` / `OutdatedConfigFileError`
  (message names `tk --migrate`) instead of being silently healed — the
  old load-time `backfill_modified_at()` shim is gone, and a missing
  `modified_at` is now filled by the `base → v1` list migration (which is
  why the field stays `Optional` on the model despite always being set
  going forward). `save_list` / `save_config` inject a top-level `version`
  key (`migrations.CURRENT_LIST_VERSION` / `CURRENT_CONFIG_VERSION`) into
  the dumped JSON. `load_list` reports invalid UTF-8 as `CorruptedListFileError`,
  like bad JSON. **Every write goes through
  `_atomic_write(path, data: bytes, mode=None)`**
  (#174) — `save_list`, `save_config`, `save_last_view`, `save_trash`,
  `migrate_all`, `_advance_counter`, and the undo functions — so a file holds either its old or
  its new contents, never
  part of one. It resolves symlinks first (`os.path.realpath`), so a linked
  file stays a link and its target is replaced; writes a sibling
  `.taskli-<uuid4 hex>.tmp` opened with `"xb"` (unique per write, its
  length doesn't depend on the list name, never matches `*.json`, and gets
  normal umask permissions where `mkstemp` would force `0600`); gives it the
  `mode` argument if one is passed (only `apply_undo` does), else an existing
  target's mode, with `os.chmod` before writing, so a private
  list's contents never sit in a readable temp file, but only when the modes
  differ, since some network drives refuse every `chmod`; flushes and
  `os.fsync`s it; then `os.replace`s it into place. A `finally` removes the temp file, so a
  failed write leaves nothing behind unless the process is killed outright
  (nothing sweeps those leftovers: some writes are unlocked, so a sweep could
  delete one in progress). Saving needs write access to the target's folder,
  not to the file, so a read-only list file is replaced.
  `storage_lock(storage_dir)` (#173) is the context manager that makes
  changing commands take turns. It takes an exclusive lock on
  `env.LOCK_FILE_NAME` — `fcntl.flock`, or `msvcrt.locking` on Windows,
  behind module-level `_try_lock` / `_unlock` helpers — retrying every
  0.05 s up to the module constant `LOCK_TIMEOUT` (10 s), then raises
  `StorageLockedError`. It uses `flock`, not `lockf`: `lockf` locks belong to
  the process, so a second lock in the same process would wrongly succeed.
  `BlockingIOError` / `PermissionError` from the lock call mean someone else
  holds it; any other `OSError` means the filesystem has no locks (some
  network drives), and the body runs unlocked. The lock file is never
  deleted, since that would let two commands lock different files; the OS
  frees the lock if a command is killed. It is **not re-entrant**: nothing
  running inside it may take it again. `load_config` / `load_list` can't take
  it, since locked functions call them, so they create a missing config or
  default list unlocked. `logic` decides what runs under the lock (see
  **Locking** below).
  `migrate_all(storage_dir) -> list[tuple[str, str]]` walks the config
  file, then every list from `list_all_lists`, then the trash (named `"trash"`),
  returning `(name, outcome)`
  pairs where `outcome` is `"migrated"` (a pending migration applied),
  `"current"` (already up to date), or `"unreadable"` (it couldn't be read,
  parsed, or migrated); it is idempotent and is the only thing that rewrites an
  outdated file — load never auto-heals. Global ids are handed out in that order.
  `load_next_id` is called again for each outdated list or trash file, and counts
  only files that are already current, so a run that stopped partway can be
  repeated without collisions. It saves the counter at the end, and only if a file
  was migrated, so a run with nothing to do writes nothing. It backs `tk
  --migrate` via `logic.migrate`. It skips the last-view state file and the undo
  entries.
  `last_view_file_path(storage_dir)` / `save_last_view(storage_dir, view:
  dict[str, object])` / `load_last_view(storage_dir) -> dict[str, object] |
  None` persist the `after_change last-view` state — the parameters of the
  last default view or `--agenda`. It is unversioned, throwaway state (no
  `version` key, never migrated), and neither side raises:
  `save_last_view` writes `json.dumps(view)` via `_atomic_write` and
  swallows any `OSError` (a failed write just leaves no recorded view),
  and `load_last_view` returns `None` for a missing file, an `OSError`,
  invalid JSON, or a non-dict payload.
  `trash_file_path(storage_dir)` / `load_trash(storage_dir) -> Trash` /
  `save_trash(storage_dir, trash)` persist the trash, which is real data,
  not throwaway state, so both sides raise: `load_trash` returns an empty
  `Trash` for a missing file (without creating it) but raises
  `CorruptedTrashFileError` for bad JSON, invalid UTF-8, a non-object, or
  a failed validation, and `OutdatedTrashFileError` for an older schema, and `save_trash` stamps `version`
  (`migrations.CURRENT_TRASH_VERSION`), writes via `_atomic_write`, and
  lets an `OSError` propagate — the caller must not go on to drop an item
  whose only other copy wasn't written.
  **Undo entries (#154)** are one file per command, `.undo/<n>.json`
  (zero-padded to 8 digits, ordered by number, files with other names
  ignored), in a folder created with mode `0700` because they hold copies of
  possibly private lists. None of these functions take the lock; the caller
  must hold it. `read_file_states(storage_dir, names=None) -> dict[str,
  FileState | None]` snapshots the config, the id counter, the trash, and every
  list, but not the last-view file; given `names`, it reads only those files.
  `record_undo(storage_dir, before, messages, depth) -> bool`
  re-reads them all, diffs against `before`, writes one entry if anything
  differs, and deletes all but the newest `depth` entries (every entry when
  `depth` is `0`). It returns `False` on an `OSError` instead of raising, and
  also when the set of unreadable files differs before and after (e.g. an
  unreadable list was deleted); the readable changes are still saved then.
  `extend_undo(storage_dir, before, names)` absorbs the changes to `names`
  into the newest entry; `before` must be a snapshot of the same names. It
  returns before reading them when there is no entry, and never raises, since
  it runs during a view. `load_undo(storage_dir) -> UndoEntry | None` returns the
  newest entry, raising `CorruptedUndoFileError` for bad contents or a
  recorded name that isn't a bare file name, so restoring can't write outside
  the storage dir. `apply_undo(storage_dir, entry)` writes back each old file,
  **then** deletes the ones the command created, and deletes the entry
  **last**, so an interrupted undo can be rerun. Stopping in between leaves an
  item that was moved to a *new* list in both lists. Between two existing
  lists it can be in neither until the rerun, though the entry still holds it.
  The saved mode is used only when the command had deleted the file or it is
  missing now; otherwise the file keeps its current one. It doesn't check for
  conflicts itself.
  `clear_undo(storage_dir)` deletes every entry.
  `resort_all_lists(storage_dir, sort)` walks every list via
  `list_all_lists`, skipping any that fail to load (`TaskliError`), and
  `resort`s + saves each — `sort` is a `Sort` value object (`logic`
  passes `Sort.from_default_sort(config.default_sort)`). This is what
  `--config default_sort <value>` calls, so that config change rewrites
  every list file on disk, not just future adds.
- **`render.py`** — all `rich` output (tables, tree views, error lines).
  Nothing else in the package prints directly. Every styled span is built
  as a `rich.text.Text` (`.append` / `Text.assemble`), never bracket-tag
  markup: the old `_add_bold` / `_add_color` string helpers are one
  `Text`-returning `_label(name, color, *, bold=False)` (a `"bold"` +
  `str(color)` style string). `_label`, every styled `_items_table` /
  `render_agenda` cell, and `render_config`'s cells go through
  `_span(text, style="")` — `Text().append(text, style=...)`, a
  span-scoped style so a table's cell padding stays unstyled (a bare
  `Text(text, style=...)` paints the padding too); an unstyled item
  cell still passes as raw `str`. `render_list_tree(lists, delimiter=".")`
  prints nested tree views for the default view and for `cli._emit`'s
  `tree_view`. The lists needn't be related: module-local
  `_split_trees(lists)` groups them, and each group prints as its own
  tree. A group is one head — the topmost ancestor present in `lists`, or
  the list itself — plus its descendants, ancestors first, with groups
  kept in first-seen root order, so unrelated lists (or siblings whose
  parent isn't in `lists`) never nest under each other. The split lives
  here, not in `cli.py`, so every caller gets it and `cli` needs no
  `hierarchy` import. `_items_table` (shared by `render_items` and
  `render_list_tree`) leads with one bespoke `Task` column built in
  `render.py` (#104): `_task_rows(items)` walks the item tree pre-order,
  yielding each item with its `├── ` / `└── ` tree-branch prefix, and
  `_task_cell` assembles that prefix, the `status.marker` glyph (painted
  `status.marker_style` — a `Status` property returning `"dim"` for a done
  item, else the status color), the trailing-dot id (built inline,
  `"142.1" -> "142.1."`), the item text (`"dim strike"` when done), the `¶`
  marker, and, for a planned item, a dim ` (starts 2026-12-20)` (#156;
  `show_start=False` leaves it off) as one
  `Text` of independently-styled `.append` spans. The
  remaining columns — `Priority` / `Tags` / `Due` — still come from
  `registry.renderable()` (`column_header` / `column_justify` per column,
  `render_format` then optional `render_style` per cell), so a new
  *attribute* render column is a registry entry, but the
  task/id/state/text presentation is a `render.py` edit — the same
  sanctioned bespoke-table pattern `render_agenda` uses. Cells are typed
  `list[str | Text]`: a plain `str` when unstyled, `_span(cell, style)`
  when the column's `render_style` yields one. `TaskliList.get_item`
  still iterates `walk_items`; only `_items_table` switched to
  `_task_rows`. The `Due` column's `render_style` is `"red"` for an
  overdue item, `"yellow"` for one due today, `None` otherwise or when
  done — a plain registry entry, no `render.py` edit. `render_message`
  prints a plain status line, `render_config` a key/value table
  (`_span` cells), and `render_value` a raw value (a path, a config
  value) — all three wrap their strings in an unstyled `Text`, so
  `markup=False` is no longer needed (`Text` never interprets markup)
  and `[`-containing values and long paths survive unmangled;
  `render_value` still passes `highlight=False` / `soft_wrap=True`
  (unrelated concerns). `render_message` / `render_value` replace every bare
  `print()` `cli.py` used to do. One accepted consequence of the
  all-`Text` switch: `render_error` / `render_warning` / `render_reminder`
  no longer run rich's repr-highlighter over the message (quoted names,
  digits render plain now) — the bold-colour prefix is unaffected. `render_reminder(overdue, due_today)`
  prints the bold-yellow due/overdue banner to `_err_console`
  (stderr) — unlike `render_warning`, which (despite its docstring)
  prints to `_console` (stdout); `render_reminder` only borrows its
  bold-yellow styling, not its stream. It joins whichever of "N
  overdue" / "M due today" are nonzero into one line; `cli._dispatch`
  only calls it when at least one count is nonzero. `render_hidden(count)`
  (#156) prints the dim `2 planned tasks hidden (--planned shows them).`
  hint to `_console`, with a singular form; `cli._render_view` only calls it
  for a nonzero count.
  `render_change(action, path, text, list_name)` (#150) prints the
  `after_change` `line`-mode confirmation to `_console` (stdout) as one
  `Text.assemble` — `("✓", "bold green")`, the action (`"bold"`), the
  id after a `#` (`"cyan"`), the plain text, and `(f"({list_name})", "dim")`,
  space-separated: `✓ done #142.1 Write report (work)`. It takes four plain
  strings rather than a `logic.Change` because `render` can't import
  `logic` (Rule 1); `cli._emit` splats each `Change` into it. Being all
  `Text`, a `[`-containing item text survives unmangled.
  `render_agenda(due, planned, delimiter=".")`
  (#94) is `render_reminder`'s detailed companion. `due` and `planned` are
  the two `list[tuple[str, TaskliItem]]` halves of `logic.agenda`, already
  sorted, and each non-empty one prints as its own table, built by
  `_agenda_table(rows, delimiter, *, planned=False)`. The bold `due` /
  `planned` headings appear only when `planned` is non-empty, so a due-only
  agenda is just the table. `_agenda_table` is a flat `List` /
  `Task` / `Priority` / `Due` table across every list, one row per
  `(list_name, item)` pair; with `planned=True` it adds a `Start` column
  before `Due` and passes `show_start=False` to `_task_cell`, so the date
  isn't shown twice. It's a deliberate bespoke table, **not** routed
  through `registry.renderable()`/`_items_table` — those are shaped for
  one list's items, not cross-list `(name, item)` pairs — but it does
  build its `Task` cell via the shared `_task_cell(item, "")` (#116, same
  helper `_items_table` and `render_item_details`'s subtasks block use),
  its `Priority` cell (header / justify off
  `registry.ATTRIBUTES["priority"]`'s `column_header`/`column_justify`)
  via module-local `_attr_display("priority", item)` —
  `(formatted, style)` off that entry's `render_format`/`render_style`,
  the generic helper `_due_display` wraps — and its
  `Due` cell via module-local `_due_display(item)` (shared
  with `render_item_details`) — `(formatted, style)` off
  `registry.ATTRIBUTES["due_date"]`'s `render_format`/`render_style`, the
  same red-overdue/yellow-due-today logic `_items_table`'s `Due` column
  uses — and `TaskliList(name=name).display_name(delimiter)`
  (same pattern `logic.delete_prompt` uses) to turn each row's raw list
  name into a display name. With both halves empty, it prints a dim "nothing on the
  agenda." line, matching `render_list_names`'s empty-state style.
  `render_trash(entries: list[TrashEntry], delimiter=".")` (#153) is the
  same kind of bespoke table: `#` / `Task` / `From` / `Removed`, numbering
  the entries from 1 in the order given, with `From` as `<list> / <id>`
  and `Removed` as `%Y-%m-%d %H:%M`. Each entry's subtree comes from
  `_task_rows([entry.item])`, with the other cells blank on subtask rows,
  and every `Task` cell is built with `_task_cell(..., show_id=False)` (a
  keyword defaulting to `True`) so an item id can't be mistaken for a trash
  number. Empty `entries` prints a dim "the trash is empty." line.
  `render_item_details(task_list, item, delimiter=".")` (#96) prints one
  task's full detail as a `rich.Panel` (title `"<list> / <id>"`,
  `border_style="dim"`): a bold (bold-strike when done) header line, a
  `Table.grid` of `status`/`priority`/`tags`/`start`/`due`/`created`/`modified`
  rows (empty rows skipped, `priority` via `_span`), then an optional
  dim-headed `description` block and an optional `subtasks` block that
  reuses `_task_rows`/`_task_cell` for the child tree. The `due` row calls
  `_due_display(item)` (shared with `_agenda_table`), and both it and the
  `start` row append a relative-day hint from module-local
  `_relative_day(value)`, which reads the
  `today()` seam (`from .models.dates import today`).
  `render_list_names` picks each node's style with a `bold` bool
  (`i == default_name`) fed to `_label`, not the old
  `_add_bold`-vs-`_add_color` function reference. `render_error`,
  `render_warning`, and `render_reminder` compose their prefix + message
  via `Text.assemble` (`("error:", "bold red")` etc.) rather than a
  bracket-markup f-string.
- **`logic.py`** — per-command orchestration, one public function per
  command (`add`, `edit`, `batch_actions` (with `mark_done`/`mark_undone`/
  `mark_in_progress`/`remove_items` as thin delegators to it),
  `move`, `copy`, `prune`, `set_list_color`, `new_list`,
  `rename`, `trash_entries`, `restore`,
  `delete_prompt`/`delete_confirmed`, `set_config`, `undo`, `migrate`
  (takes no `Config` — it may be repairing it), `list_entries`,
  `list_view`, `all_views`, `storage_path`, `check_reminders`, `agenda`,
  `item_details` (returns plain `tuple[TaskliList, TaskliItem]` —
  `_search_lists` + `_resolve_one`, letting `ItemNotFoundError` /
  `AmbiguousItemError` propagate to
  `cli._dispatch`'s `@_handle_errors`; precedent = `agenda`),
  `record_view` / `last_view` (thin delegators over
  `storage.save_last_view` / `load_last_view` at `resolve_storage_dir()`,
  backing `cli`'s `after_change last-view` replay);
  plus private `_mutate` / `_grouped_lists` /
  `_resolve_modifiers` / `_per_item` / `_new_ids` / `_send_to_trash` /
  `_purge_and_save_trash` / `_prune_list` / `_load_pruned` / `_undo_depth` /
  `_record_changes`, the lookup helpers under **Looking up ids** below, and the
  `_locked` and `_undoable` decorators). `_mutate` (load,
  apply a `mutate_fn` returning the message, save, echo the list) now has
  one caller, `set_list_color` — `edit` loads/saves inline so it can
  return each edited `TaskliItem`'s post-edit id and text as a `Change`.
  Each loads via
  `storage`, mutates via `TaskliList` methods, saves, and returns either
  a `CommandResult` (`messages`/`warnings`/`changes`/`undo_messages`/`exit_code` + at
  most one of `item_view` / `tree_view`) or plain data (`list_view` →
  `(list[TaskliList], hidden)`, `all_views` →
  `(list[list[TaskliList]], hidden)`,
  `list_entries` → `[(name, color)]`, `trash_entries` →
  `list[TrashEntry]`, `agenda` → `(due, planned)`, each a
  `list[tuple[str, TaskliItem]]`, `item_details` →
  `tuple[TaskliList, TaskliItem]`). `logic.py` imports no `render` and
  prints nothing.
  `list_view` and `all_views` take `planned: bool = False` (#156), and
  `_grouped_lists` passes it to `filtered_items` for each list. `hidden` sums
  `planned_count(item_filter)` over the same lists, before empty ones are
  dropped, so a hint isn't lost with its list; it is `0` when `planned` is
  set. `planned` drops empty lists just as an active filter does.
  **Looking up ids (#149):** `add`, `edit`, `batch_actions` (and its delegators),
  `move`, `copy`, and `item_details` take `list_name: str | None`. `None` finds
  each id in any list, so one call can span lists; a name limits the lookup to that
  list, `--under`'s parent included. `None` is only valid with ids: `add` needs a
  `parent_path`, and `_resolve_transfer` asserts that a `move` / `copy` without a
  list has some, since otherwise it would take every item of every list. There is
  no saved index; every list is loaded.
  `_search_lists(storage_dir, list_name)` returns `(lists, load_errors)`: the named
  list, or `_all_lists`, which returns every loadable list plus a `(name, error)`
  pair for each other one. `_find_item` looks one id up in them, raising
  `ItemNotFoundError`, or `AmbiguousItemError` naming the lists when several have it
  (a file copied by hand, an interrupted `-mv`). `get_item` raises that error too, with
  or without a `LIST`, when one list has the id twice. `_resolve_items(lists, item_ids,
  list_name, *, drop_covered=False)` returns a `_Found(given_id, item, task_list)`
  per item plus the failures as exceptions. `_settle_failures` turns those into
  warnings, or raises them with `required=True`. The load errors count only when an
  id wasn't found: an `OutdatedListFileError` is then raised, before anything is
  written, so an un-migrated user is told to run `tk --migrate`, and any other
  unreadable list adds a warning that it wasn't searched. `_resolve_one` is the
  single-id version, which raises on any failure. `_touched_lists` lists the affected
  lists once each, and `_set_view` shows one as `item_view` and several as
  `tree_view`. `exit_code` comes from the **failures, not from `warnings`**, so
  `edit`'s cross-list warning exits 0.
  `_new_ids(storage_dir)` yields fresh global ids from `load_next_id`, read when the
  first is needed. Nothing is reserved until a list is saved, so one call must use a
  single iterator.
  **Locking (#173):** `_undoable` runs a whole function, load to save, inside
  `storage_lock(resolve_storage_dir())` and records an undo entry for it (see
  **Undo** below). It decorates `add`,
  `set_list_color`, `edit`, `batch_actions`, `restore`, `move`, `copy`,
  `prune`, `new_list`, `rename`, `delete_confirmed`, and `set_config`.
  `_locked` takes the lock without recording anything, and decorates only
  `undo` and `migrate`. **A new `logic` function that changes files must be
  `@_undoable` (so it must return a `CommandResult`), and must not call
  another `_undoable` or `_locked` one**: the lock isn't re-entrant, so the
  inner call would wait out the timeout and raise `StorageLockedError`.
  Undecorated on purpose: the `mark_*` / `remove_items` delegators and
  `_mutate`, which run through a decorated function; `delete_prompt`, so
  nothing waits while the user answers; and `record_view`, which replaces a
  whole throwaway file. Views take no lock, since atomic writes mean they
  never read a partial file, except when `auto_prune` has something to
  prune. `_load_pruned(storage_dir, name, config)` is how `_grouped_lists`
  loads every list: it returns the list as loaded when `auto_prune` is off or
  `done_subtrees()` is empty, and otherwise takes the lock, **reloads** (the
  first copy may be stale by then), runs `_prune_list`, and saves if anything
  was removed. A `finally` then always calls `extend_undo`, so even a prune that
  failed partway is added to the newest undo entry. It snapshots the list's file,
  the trash, and the id counter, which saving advances when it is behind the list's
  or the trash's ids. Such a view can therefore
  time out like any other change.
  Known, accepted gaps: `cli` loads the config before `logic` takes the lock,
  so a `--rename` that updates `default_list` can still overwrite a
  simultaneous `--config` change, and `add` / `edit --under` / `restore` /
  `move` / `copy` can re-sort a list by a `default_sort` that was changed
  while they waited (the next add corrects it). A view running between
  `rename`'s `rename_list` and `save_config` can recreate the old default
  list, empty. `TestLocking` in `test_logic.py` fails when a new public
  function is neither decorated nor in its list of unlocked ones, and
  (`test_only_migrate_and_undo_are_not_recorded`) when one uses `_locked`
  instead of `_undoable`. Also add a new command to
  `TestUndo.test_restores_every_file`.
  `Change(action, path, text, list_name)` (a `NamedTuple`, #150) is one
  per-item confirmation; `CommandResult.changes: list[Change]` (default
  empty) is populated **alongside** the unchanged `messages` by `add`
  (`"added"`), `edit` (`"updated"`), `batch_actions` (`"done"` /
  `"in progress"` / `"not done"` / `"removed"`), `move` / `copy`
  (`"moved"` / `"copied"`), `prune` (`"pruned"`), and `restore`
  (`"restored"`), and by nothing else.
  `list_name` is the **display** name (`display_name(delimiter)`), and for
  `move` / `copy` it is the *target* list. `path` holds the item's id. Id rules:
  marks and removals
  carry the raw id the user gave (the pre-removal id); `add` reads
  `item.id` back **after** the `resort` (reindex can renumber new subtasks);
  `edit` reads each item's after any `--under` reparent + resort; `move` /
  `copy` report the item's root id in the target, which the later resort can't
  change; `restore` reads each re-attached item's `.id`
  after the resort; `prune` uses each item `TaskliList.prune()` returns,
  whose id is its pre-prune one (detached before `reindex`).
  Batch handlers (`batch_actions`, `edit`, `move`, `copy`) collect one
  message per id and one warning per failed id, and set
  `exit_code = 1 if failures else 0` (except that `edit` raises when its
  only id fails, see below) — the split `messages`/`warnings`
  lists mean the CLI emits all successes then all warnings (the pre-split
  code interleaved them in id order). `batch_actions(list_name, config, *,
  done=None, undone=None, in_progress=None, remove=None)` is the single
  entrypoint for `-d`/`-i`/`-u`/`-rm` (combinable in one invocation, see
  `cli.py` below): one `_search_lists`, then `_resolve_items` for all four groups
  (`drop_covered=False` for the three marks, `True` for `remove`) before anything
  is changed, then
  **all marks, then all removals** (so a removed subtree's cascade +
  `reindex` can't strand a just-marked ref), then one `save_list` per touched
  list. Between the two it builds one `TrashEntry` per resolved
  removal, before the first removal renumbers anything, and writes them
  with `_send_to_trash`. A corrupted trash file therefore raises with every
  list file untouched, and a call with nothing to remove never reads it.
  The four `mark_done`/`mark_undone`/`mark_in_progress`/`remove_items`
  names remain as one-line delegators (call sites and tests unchanged). An
  id under both a mark flag and `remove` is honoured for both — only reachable via distinct raw strings (`-d 1.1 -rm 1`), since
  the CLI rejects the same raw string under two of the four flags.
  All batch handlers resolve
  their ids to `TaskliItem` refs up front via `_resolve_items`
  (identity-deduped, one failure per id that wasn't found or that several items
  have), then mutate the
  resolved items in user-supplied order — iteration order no longer matters
  (`reindex` mutates `item.id`, not identity), and duplicate ids
  collapse to a single action. Messages now come out in user order
  (previously descending for `remove_items`/`move`). Their id params are
  `list[str]` (item ids, dotted for subtasks), not `list[int]`; `move`/`copy`
  still default an empty id list to the source's **top-level** items
  only, each subtree travelling with its root.
  `move` and `copy` share `_resolve_transfer`, which finds the items and then loads
  or creates the target. When the target was also searched (`is_same_list`, as the
  names can differ) it uses that same loaded
  object, since saving two copies of one list would lose changes; moving within one
  list relies on this. `move` keeps a root's id, unless another item in the target
  already has it, and gives a subtask a new one. It saves the **target before the
  sources**, so an interruption leaves a duplicate, never a loss. `copy` always
  takes new ids.
  `add(list_name, texts, modifiers, config, parent_path=None)` and
  `edit(list_name, item_ids: list[str],
  modifiers, config, parent_path=None)` take one raw
  `modifiers: dict[str, object]`
  (field name → unparsed string) instead of per-field params.
  `_resolve_modifiers` runs each attribute's
  `registry.ATTRIBUTES[name].parse` (passthrough when `None`), wrapping
  any `KeyError`/`ValueError`/`TaskliError` from a parser as
  `InvalidModifierValueError` naming the attribute and bad value. `add`
  defaults a missing `priority` to `config.default_priority` before
  resolving, then `_per_item` shallow-copies the typed mapping per item
  so two added items never share one `tags` list; `edit` pops the
  reserved `add_tag` key (append semantics) before resolving the rest.
  `edit` resolves the modifiers once, before the ids (so a bad value fails
  before anything changes and wins over a missing id), then runs
  `_resolve_items` with `drop_covered` off (editing doesn't cascade) and
  applies a `_per_item` copy, plus any `add_tag`, to each resolved item.
  When exactly one id was given and it fails it raises
  `ItemNotFoundError` or `AmbiguousItemError` before saving; with several, failed
  ids are
  warnings (exit 1) and the rest are saved, each touched list once.
  `add` threads one `parent_path` (from `cli`'s `--under`) into every
  `add_item` call, so a repeated `-a` nests every new item under the
  same parent; with `list_name=None` they go in the parent's list. Without a
  parent each item gets an id from `_new_ids`. `edit` likewise takes `parent_path`
  (single id only, enforced by `cli._validate`) — when not `None` it looks the
  parent up in the same lists and
  calls `TaskliList.reparent_item_ref` (`--under ""` un-nests, with a new global id
  unless the item is already a root) then `resort`s before reading the id back for
  the message; a plain `-e` with no `--under` still does not resort. If the parent is
  in another list, the item moves there instead (`remove_item_ref` +
  `attach_item_ref`, target saved first), with a `moved #150 from 'work' to 'home'
  as #142.3.` warning that leaves the exit code at 0. A nested root's old number is
  retired.
  **Trash (#153):** the write order is the invariant — the trash is saved
  before a list loses an item, and the list before the trash loses an
  entry, so (as with the target-first order of `move`) an interrupted command leaves a duplicate, never a loss.
  `_send_to_trash(storage_dir, entries, config)` loads, adds, and saves
  via `_purge_and_save_trash` (`purge` then `save_trash`), and returns
  without reading the file when `entries` is empty. Expiry happens only in
  `_purge_and_save_trash`, i.e. whenever the trash is written, so an
  expired entry still lists and restores until then.
  `_prune_list(storage_dir, task_list, config)` is the one prune path
  (`prune`, and `_load_pruned` for `auto_prune`): with
  `config.prune_to_trash` it sends `done_subtrees()` to the trash first,
  then returns `task_list.prune()`; the caller saves the list. So with
  both settings on, a corrupted trash file makes viewing a list with done
  items raise. `trash_entries()` returns the entries, plain data like
  `agenda`. `restore(numbers, config)` runs `take`, then
  `load_or_create_list`s each origin list once (recreating a deleted
  one, and sharing one object between names that are the same file, by
  `is_same_list`), re-attaches every entry with `attach_item_ref` under
  `find_parent`, `resort`s each list, builds messages / `Change`s from the
  resulting ids, saves the lists, then purges and saves the trash. An item restored
  to the top level gets its old id back, unless it was a subtask (its parent is
  gone) or a list already uses that id (`root_ids`), when it gets a new one. Affected
  lists come back as `tree_view`; unknown numbers are warnings (exit 1),
  and nothing is written when none match. `rename` loads the trash
  **before** `rename_list`, so a corrupted file fails with nothing renamed
  (a same-name rename returns earlier and never reads it). Its rename map
  is `rename_list`'s pairs plus any other trashed list name under the old
  one (`descendant_list_names`), i.e. a sublist that was already deleted,
  so restoring from it goes to the new name too; a name that would end up
  more than two sublists deep is skipped and keeps its old name, since it
  could never be restored. The trash is saved last, after the
  `default_list` update (so a failed trash write can't leave the config
  naming the old list), and only if `rename_lists` changed an entry.
  `delete_confirmed` bypasses the trash, so only `--undo` can bring a deleted
  list back, and only while its entry is still in the history.
  **Undo (#154):** `_undoable` compares files instead of hooking into the
  write and delete paths, so a new command can't miss one. Under the lock it
  takes a `read_file_states` snapshot, runs the command, and calls
  `record_undo`, which re-reads the files and saves the differing ones as one
  entry. A command that changed nothing leaves no entry. One that raised (or
  was interrupted) after changing files is recorded with no messages. If
  `record_undo` returns `False`, or the config can't be loaded for the depth,
  the command still succeeds, with its `exit_code` unchanged and an extra
  warning that `--undo` may revert only part of it, or an earlier command.
  The recorded messages are `CommandResult.undo_messages` when set, else
  `messages`; only `prune` sets it, to leave out lists it removed nothing from.
  `_undo_depth` loads the config before the snapshot, so a missing one is
  created first rather than recorded as the command's doing, and again
  **after** the command, so a new `undo_depth` applies at once (setting it to
  `0` clears the history).
  Views never create an entry. An `auto_prune` in `_load_pruned` goes through
  `extend_undo` instead, so it is undone together with the last command, even
  when it fails partway. It
  snapshots only the trash, the id counter, and the list's own file, named by
  `task_list.name` because that is the file `save_list` writes.
  The id counter is recorded and restored like any other file, so after undoing an
  `-a` the next item gets the same id.
  `undo()` loads the newest entry (`NothingToUndoError` when there is none),
  raises `UndoConflictError` naming any `UndoEntry.conflicts`, i.e. files
  changed since the last recorded command, with nothing changed, and otherwise
  runs `apply_undo`, turning an `OSError` into `UndoInterruptedError`, which
  says to run `tk --undo` again. The conflict check reads the entry's own file
  names rather than a folder scan's, which can differ in case from the file
  they reach. It leaves out the id counter, which nobody edits: a command whose entry
  couldn't be saved still moves it, and that must not block undoing an earlier one.
  Restoring an old counter is safe, since `load_next_id` skips every id in use. It returns one `undid: …` message per recorded message (or
  one generic message when there were none), no `changes`, and the affected
  lists still on disk as `tree_view`. It isn't recorded itself, so there is
  no redo and repeating it steps further back. `migrate` can't be undone, and
  calls `clear_undo` only when some file's outcome was `"migrated"`.
  `_all_lists(storage_dir) -> tuple[list[TaskliList], list[tuple[str,
  OSError | TaskliError]]]` is the
  shared, filter-free load that `check_reminders`, `agenda`, and the id lookup build
  on: every list once, with the ones that fail to load returned separately
  (`TaskliError`, or `OSError`, e.g. for a file without read permission). The first
  two ignore those, much like `list_entries`/`resort_all_lists`, which skip only a
  `TaskliError`.
  Deliberately filter-free rather than filter-taking, so a caller needing
  two filters, or two `started_items` cutoffs (`agenda`), doesn't reparse
  every list file twice.
  `check_reminders() -> tuple[int, int]` counts, over each list's
  `walk_items(started_items(today()))` (so planned items and their subtrees
  are left out), items matching `due_to_criteria("overdue")` against
  those matching `due_to_criteria("today")` plus a `done EQ False`
  criterion — reusing `due_to_criteria` rather than rebuilding its LT/EQ
  formula by hand (`due_to_criteria("none")` is `due_date EQ None` plus
  `done EQ False`, backing `--due none` / `--undated`). It backs the `cli._dispatch` reminder banner
  (`Config.show_reminders` below).
  `agenda(window: str | None, config)` returns `(due, planned)`, two lists of
  `(list name, item)` rows, and
  is `check_reminders`'s detailed companion (`tk --agenda`, #94): resolves
  `window or config.agenda_window` and builds both lists from one
  `_all_lists` load, cross-list, with subtasks flattened by `walk_items`.
  `due` applies
  `Filter(agenda_criteria(token, include_overdue=config.agenda_include_overdue))`
  (`query.py`) to each list's `started_items(today())`, sorted by
  `registry.ATTRIBUTES["due_date"].sort_key`. `planned` (#156) applies
  `planned_criteria()` to `started_items(agenda_end(token))`, sorted by
  `start_date`, so it holds items starting from today, not only planned ones.
  One already in `due` is skipped, matched on `(list name, item.id)` since
  each `started_items` call returns fresh copies. `overdue` has no `planned`
  rows. Returns plain
  data, same precedent as `list_entries`, not a `CommandResult`; `cli.py`
  calls `render.render_agenda` on the result directly.
- **`cli.py`** — argparse routing and command dispatch built from four
  small "register" functions (`_register_list_args`,
  `_register_item_action_args`, `_register_modifier_args`,
  `_register_config_args`), assembled into one parser by
  `_compose_parser`; every command is a flag, so there's no
  `argv[0]`-based dispatch and no reserved bare word a list name could
  collide with.
  - `logic` / `render` / `storage.load_config` are **function-local
    imports**, so the argcomplete / tab-completion path (`import
    taskli.cli`, reached on every `<TAB>`) never loads pydantic or rich —
    module scope imports only `.__version__`, `.exceptions`, `.env`
    (`resolve_storage_dir` / `scan_list_names`), `.models` (`registry`),
    and the pydantic-free `models` leaves (`attributes`, `paths`,
    `query`); `Config` / `TaskliList` / `CommandResult` annotations are
    quoted forward refs under `TYPE_CHECKING`. `_complete_list_names`
    enumerates list names via `env.scan_list_names(resolve_storage_dir())`,
    not `logic`.
  - `list` is the only positional. When omitted it defaults to
    `config.default_list`, except where an id decides the list: `_lookup_list_name`
    then returns `None` (`-d`/`-i`/`-u`/`-rm`/`-e`/`-D`, `-mv`/`--copy` with ids, and
    `-a` with `--under`), which has `logic` look in every list. Flags fall into four **option groups**, each backed
    by its own enum: list management (`ListCommands` —
    `-n/--new`, `--delete`, `-l/--lists`, `--prune`, `--rename`,
    `--migrate`, `--agenda`, `--trash`, `--restore`, `--undo`), item action
    (`ItemActionCommands` — `-a`, `STATUS` covering
    `-rm/--remove`/`-d`/`-u`/`-i/--in-progress` as one combinable op,
    `-e`, `-D/--details`, `-mv/--move`, `--copy`),
    config
    (`ConfigCommands` — `--config`),
    and the default view
    (`ListCommands.VIEW`, when nothing from the other three is given).
    Modifiers (`-p/--priority`, `--tag`, `--add-tag`, `--all`, `--under`,
    `-t/--text`, `--due`, `--today`, `--undated`, `--start`, `--planned`,
    `--desc`, `--color`) are a separate,
    non-mutually-exclusive group layered on top of whichever op is
    resolved. Every modifier except `--all` and `--under` (both scope
    flags, not attributes — `--under ID` works with `-a`, naming the
    parent item for a new subtask, **and** with `-e`, re-nesting an
    existing item + subtree under item `ID`, even in another list when no
    `LIST` is given, where `--under ""` un-nests to
    the top level) is declared in one module-level
    `MODIFIER_FLAGS` table
    keyed by the same field-name strings the registry uses
    (`priority`/`tags`/`due_date`/`start_date`/`text`/`description`/`color`);
    `_register_modifier_args` iterates it to emit the `add_argument`
    calls. Each value is a `ModifierSpec` carrying the argparse args plus
    an optional `filter_dest` (filterable ones), `multi` (a repeatable,
    OR-combined filter), and `to_criteria` (a token →
    `tuple[Criterion, ...]` builder, set by `due_date` to
    `query.due_to_criteria`, which raises `InvalidModifierValueError` on
    a blank token rather than treating it as a clear); the `--due`
    argcomplete completer `_complete_due_keywords` always offers `none`
    (a clear on `-a`/`-e`, the undated filter on the view) and adds
    `overdue` only off `-a`/`-e`, on top of the words from `--start`'s
    `_complete_start_keywords`; a `ModifierArg` may carry a `filter_word`
    that it contributes as one more token to a `multi` filter (`--today`
    → `"today"`, `--undated` → `"none"`). A `multi` spec must set `filter_dest`, which is where
    its repeated values are read from (never `spec.args[0]`). `due_date`'s `--due` values and `--today` become the
    `Filter.any_of` OR-groups. `start_date` (#156) has two args, `--start`
    then `--planned`. `--start` must stay first, since `_modifier_values`
    reads `args[0].dest` for a spec that isn't `multi`. It has no
    `filter_dest` or `filter_word`: `--planned` is a `planned` flag passed to
    the `logic` view functions, not a filter. The table no longer carries
    `parse` — that moved onto the registry entry. This table is the deliberate,
    developer-approved exception to the "no new `cli.py` module
    constants" rule — the registry can't carry argparse vocabulary
    (Rule 2), so the flag spec lives here. Consequence: adding a
    filterable/sortable/settable attribute is a two-table edit — the
    `models/registry.py` `Attribute` entry (`parse` / `modifier_ops`
    plus any filter/sort facets) AND the `MODIFIER_FLAGS` entry (argparse
    vocab, plus `filter_dest` / `to_criteria` as needed) — kept honest by
    `test_cli.py::TestModifierRegistryParity`. `_modifier_values(op,
    namespace)` builds the raw modifier mapping passed to `logic.add` /
    `logic.edit` by iterating `MODIFIER_FLAGS` ∩ `registry.modifiable(op)`,
    including a key whenever its namespace value `is not None` — so
    `--desc ""` is included (and `description`'s `parse`, `None if
    is_clear_token(s) else s`, then turns it into a clear) while an
    omitted `--desc` (namespace default `None`) is left untouched.
    `--desc`, `--start`, and `--due` are declared `nargs="?"`, `const=""`, so a bare
    one arrives as `""` and clears too (Windows shells can
    drop an explicit `""` argument); `--due` stays `action="append"`
    (`default=[]`), so `_modifier_values` takes the first value, and
    `parse_due_date` maps `none` / blank to `None` — on `-e` that clears
    `due_date` / `start_date`, on `-a` it is a no-op (the item is added
    without the date).
    The VIEW filter loop in `_dispatch` iterates `registry.filterable()`
    with no name-based skip, reading `MODIFIER_FLAGS[name].filter_dest`
    off the namespace. For a `multi` spec it collects the `filter_dest`
    values plus each `filter_word` whose namespace flag is set, and
    builds `Filter.any_of` from `spec.to_criteria` per token; the loop
    asserts at most one `multi` filter contributes (`assert not any_of`),
    so a second repeatable filter fails loudly rather than overwriting the
    first. Every other filter takes the generic path, falling back to the
    registry entry's `parse` + `filter_default_operator`.
  - `_resolve_op` picks the op to run: it checks the three flag groups
    in a fixed priority order — list management, then item action, then
    config — and takes the first one with anything set. If two or more
    groups have something set, it calls `render_warning` (naming the
    winning op and the ignored group(s)) instead of erroring; the old
    "list-mgmt + item-action chained in one call" behavior no longer
    exists — exactly one op runs per invocation, full stop (the four
    status flags `-d`/`-i`/`-u`/`-rm` combine *within* the single
    `ItemActionCommands.STATUS` op, resolved before `ADD` so a
    `-a … -d …` combo still lands in the STATUS validation case). Falls
    back to `ListCommands.VIEW` when nothing is set. Bare `--color` (no other
    list-management flag) resolves to `ListCommands.COLOR` — recoloring
    an existing list; `--color` alongside `--new` still resolves to
    `NEW`, with color as the creation modifier.
  - `LIST` has to come before the flags that take ids: their `nargs="+"` reads
    anything after them as another id, so `tk -e 1 work` looks for an item
    `work`.
  - `_validate` is a `match/case` over the resolved op (mutually
    exclusive by construction, since `_resolve_op` already picked one),
    rejecting modifiers that don't apply via `parser.error(...)` (exit
    2). The ~8 repeated `(namespace.priority or namespace.tag or ...)`
    tuples are now one `_reject_modifiers(namespace, parser, context,
    allowed)` helper, called per case with a per-op set of allowed
    modifier dests (dest universe = `MODIFIER_FLAGS` dests `| {"all",
    "under"}`) and the op's label as `context` (e.g. `-a/--add`,
    `-e/--edit`, `--prune`, `--config`, `--new/--color`, or the bare
    phrase `the default view` for VIEW). Each offending dest is mapped to its long option string
    (`MODIFIER_FLAGS` `flags[-1]`, or `--all`/`--under`), and the error is
    derived as `"<flag> is not valid with <context>."` (exit 2) — so
    `tk work -e 1 --today` names `--today`. Repeated-value checks use the
    generic `_reject_multi_values(namespace, parser, op, context)`: for
    every `multi` spec whose `modifier_ops` include `op`, more than one
    value in `filter_dest` errors `"<context> takes one <flag> value."`
    (today: `-a/--add` and `-e/--edit` with two `--due`). E.g.
    `-D`/`--config`/`--delete`/`--lists`/`--rename`/`--migrate`/
    `--agenda`/`--trash`/`--restore`/`--undo` reject every modifier, and
    `--undo` also rejects a `LIST` (see its bullet below); the `STATUS`
    case (`-d`/`-i`/`-u`/`-rm`) also rejects every modifier
    (`"--tag is not valid with -d/-i/-u/-rm."`),
    rejects combining any of the four with `-a`/`-e`/`-D`/`-mv`/`--copy`
    (`"…cannot be combined with…"`, exit 2), and rejects the same raw id
    string given to more than one of the four (`"id X given to more than
    one action flag."`, exit 2) — a duplicate *within* one flag stays
    silent (`_resolve_items` collapses it); `--prune` allows only `--all`;
    `--new` and bare
    `--color` allow only `--color`; `-a` allows
    `-p`/`--tag`/`--due`/`--start`/`--desc`/`--under` and `-e` those plus
    `-t`/`--add-tag`,
    both rejecting `--all`; the default VIEW allows
    `-p`/`--tag`/`--all`/`--due`/`--today`/`--undated`/`--planned` but rejects a
    bare or blank `--due` (`"--due needs a value on the default view."`,
    exit 2 — `--due none` stays the undated filter); `-e`
    additionally rejects giving both `--tag` (replaces) and `--add-tag`
    (appends) in the same call, and, with more than one id (counted as
    typed, so `-e 1 1` too), `-t` and `--under` (`"-t/--text takes a
    single id."` / `"--under takes a single id."`, exit 2; tested with
    `is not None`, since `--under ""` is a real value); `-mv`/`--copy`
    reject every modifier too and additionally validate that every id
    after `TARGET_LIST` parses as an item id via `models.paths.path_key` (error "ID must be an
    item id like 142 or 142.1.", exit 2), since `nargs="+"` can't
    type-check the list itself.
  - `-d`/`-u`/`-i`/`-rm` (and `-e`/`-D`) carry no `type=int` — a subtask's id
    is dotted (`142.1`), and a malformed one falls through to
    `ItemNotFoundError` (exit 1), not an argparse error (exit 2);
    `-mv`/`--copy` keep an explicit `path_key` check in `_validate`
    (exit 2).
  - `-D/--details` (`ItemActionCommands.DETAILS`, `nargs=1`) is a
    read-only item view: `_dispatch` has its own `case` before the
    generic `ItemActionCommands()` arm that calls `logic.item_details`
    (plain `(TaskliList, TaskliItem)` in) then `render_item_details`
    directly and returns 0 — no `CommandResult`/`_emit`, same shape as
    `--agenda`/`--lists`. `_validate` rejects every modifier for it; a
    malformed or missing id falls through to `ItemNotFoundError`
    (exit 1), like `-e` with a single id. `_run_item_action` never sees it.
  - `-e` takes one or more ids (`nargs="+"`) and passes them all to
    `logic.edit`, which applies the same modifiers to each.
  - `-d`/`-u`/`-i`/`-rm` each take one or more ids (`nargs="+"`), are combinable in one
    invocation (each with its own id list), and route through one
    `logic.batch_actions` call
    with
    partial-success semantics: it resolves each group's ids to `TaskliItem`
    refs up front (`_resolve_items`, one `CommandResult.warnings` entry
    per failed id), applies **all marks then all removals** by reference, and
    sets `exit_code` to 1
    if any id failed. Because the mutation targets a held ref, not a
    re-looked-up id, iteration order is irrelevant even though
    `remove_item_ref` reindexes on every call.
  - `-mv/--move`/`--copy` take `TARGET_LIST` plus zero or more ids
    (`nargs="+"`, first token is the list, the rest are ids) — omitting
    every id acts on the whole source list (`LIST`, or the default list), and with
    ids each resolves to its own list. `logic.move`/`logic.copy`
    auto-create `TARGET_LIST` via `load_or_create_list`, same as `-a`.
    Both resolve ids to `TaskliItem` refs up front (`_resolve_items`)
    before mutating, so iteration order doesn't matter. Both resort the
    target once after the batch, and return the target as `item_view`
    (the sources are also saved for `-mv`, after the target, since they changed).
    `-mv` keeps a root's id and every status; `--copy` makes fresh, not-started
    items with new ids.
  - `-a` is repeatable (`nargs="+", action="append"`); each occurrence
    is one item, and a single `-p`/`--tag` pool applies to every item
    added in the same invocation — there's no per-`-a` priority/tags. A
    single `--under ID` (threaded as `logic.add`'s `parent_path`)
    likewise nests every item from that invocation under the same
    parent item, in that item's list when no `LIST` is given.
  - `--prune` supports `--all`, scoped the same way as the default
    view's `--all`: without it, prunes just `list`; with it and an
    explicit `LIST`, prunes `list` plus every descendant
    (`descendant_list_names`) — a missing explicit `list` still raises,
    same as without `--all`; with it and no `LIST` given (falls back to
    `default_list`), prunes the default list plus every other list on
    disk. Each file is loaded once, even when several names reach it (a
    symlink, or `default_list` in another case): `logic.prune` skips a name
    that `is_same_list` matches to a list it already has. Every list is
    loaded before any is pruned, so one that fails to load raises with
    nothing changed. `logic.prune` prunes each list through `_prune_list` (so `config.prune_to_trash`
    applies) and returns one summary line per list in
    `messages`, one `"pruned"` `Change` per removed item, and every
    pruned list in `tree_view` — except when `config.silent_prune` is
    true, which leaves `tree_view` unset so only the per-list summary
    lines print. `silent_prune` therefore only matters in
    `after_change list` mode (the only mode that renders `tree_view`);
    `line` mode prints one `✓ pruned` line per removed item, or the
    summary lines when nothing was pruned. It gates explicit `--prune`
    only, not the `auto_prune` path. `--config silent_prune true` works
    for free through the generic `Config.set_value`/`get_value` path,
    same as `auto_prune`.
  - The default view builds one opaque `Filter` (from `--tag`,
    `-p/--priority`, and `--due`) in `_render_view(namespace, config)`
    (the body of `_dispatch`'s VIEW fallback arm, extracted so the
    `last-view` replay can reuse it) and threads it unchanged
    through
    `TaskliList.filtered_items`, `logic._grouped_lists`,
    `logic.list_view`, and `logic.all_views` — none of these take
    separate `tag`/`priority` params any more, so a new filterable
    attribute doesn't grow their signatures. `--all` (with a target)
    recurses through every descendant via `logic._grouped_lists`, or
    (without a target) every root list via `logic.all_views`. Whether a
    filter is set is `Filter.active` (the old `logic._filter_active`
    helper is gone). `--planned` goes to both view functions as a separate
    `planned` flag, and the hidden count they return goes to `render_hidden`
    after the view, "no items match" included.
  - `_dispatch` (not each handler) is wrapped in `_handle_errors`, which
    catches `TaskliError` subclasses, renders them via `render_error`,
    and returns exit code 1 — the moved `logic.*` functions carry no
    error-handling decorator (the changing ones carry `_undoable` or
    `_locked`, whose `StorageLockedError` lands here too). `_dispatch` resolves the list name via `_list_name(namespace,
    config)` (`namespace.list or config.default_list`, delimiter mapped to
    `.`), or via `_lookup_list_name` for item actions, calls the `logic.*` function for the resolved
    op, then `_emit(result, config, mode="list")` turns the returned
    `CommandResult` into `render_*` calls per `mode` (see the
    `after_change` bullet below); in the default `"list"` mode that is
    `render_message` / `render_warning` / list-view calls (the
    message/warning loop is factored into `_render_notices`, shared with
    the `--migrate` path); view ops
    (`--lists`, `--trash`, `--config` read, default view) call `render_*`
    directly with the data `logic` returns. `--migrate` rejects every modifier
    (like `--lists`), and `_dispatch` short-circuits it — calling
    `_render_notices(logic.migrate())` directly (no config, no view) —
    *before* it calls
    `load_config(resolve_storage_dir())`, so `tk --migrate` still runs
    against an outdated or corrupt config; `main()` no longer loads
    config, and because `load_config` now runs inside `@_handle_errors`,
    a stale/corrupt config renders cleanly instead of crashing.
    `--delete` is a two-call split:
    `logic.delete_prompt` builds the text, `cli._confirm` prompts
    (`input()` stays cli-side, as does the `"aborted."` line), then
    `logic.delete_confirmed` deletes. argparse's own validation failures
    (and `_validate`'s `parser.error` calls) raise `SystemExit`
    independently and surface as exit code 2 — the two error paths are
    not unified.
  - Right after that `load_config`, `_dispatch` runs the due/overdue
    reminder banner — gated on `Config.show_reminders` (default
    `True`, plain bool, no migration needed since it's additive with a
    Python default) — calling `logic.check_reminders()` and, when
    either count is nonzero, `render_reminder(overdue, due_today)`.
    This runs before `list_name` resolution and the `match op:` block,
    so it fires on every op except `ListCommands.MIGRATE` (already
    short-circuited above this point), `ListCommands.AGENDA`, and — under
    `after_change last-view` — the replaying ops. The banner check is
    explicitly gated off for `--agenda` (`op is not ListCommands.AGENDA`)
    since the agenda table it would sit above already shows the same
    overdue/due-today items in full detail; skipping it also avoids a
    second, redundant `_all_lists` load of every list file in the same
    invocation. It is also gated off by a local `replays` flag —
    `config.after_change == "last-view"` and the op is
    `ListCommands.PRUNE`, `ListCommands.RESTORE`, `ListCommands.UNDO`, or an
    `ItemActionCommands` member other than `DETAILS` — since the replay
    already shows the changed items and the banner's counts would predate
    the change. That gate is on the op and mode alone, so the banner is
    skipped even when no view is recorded, the replay fails, or
    `auto_prune` stops `--restore` or `--undo` from replaying. `--config
    show_reminders false` already works for free through the generic `Config.set_value`/`get_value` path,
    same as `auto_prune` — it needed no `MODIFIER_FLAGS` or
    `models/registry.py` entry, since it isn't a per-item attribute.
  - `ListCommands.AGENDA` (`--agenda`, #94) is a fifth member of the
    list-management mutually-exclusive `ops` group, registered with
    `nargs="?", const="", default=None` so `tk --agenda` (no value) and
    `tk --agenda WEEK` both resolve `namespace.agenda is not None` (the
    `is not None` check, not truthiness, mirrors `ConfigCommands`'s
    `namespace.config is not None` — `const=""` for "flag given, no
    override" is falsy). It ignores `LIST`/`list_name` entirely, same as
    `--lists`: `_dispatch`'s case calls `_render_agenda(namespace,
    config)` — `logic.agenda(namespace.agenda or None, config)` unpacked
    into `render_agenda(due, planned, config.sublist_delimiter)`, extracted
    so the `last-view` replay can reuse it — then records the view, and returns 0 — plain
    data in, a `render_*` call, no `CommandResult`/`_emit`, same shape as
    `ListCommands.LISTS`. `_validate` rejects every modifier for it (same
    grouped case as `--delete`/`--lists`/`--rename`/`--migrate`). A bad
    window token surfaces as `InvalidModifierValueError` from
    `logic.agenda` → `query.agenda_criteria` → `query.agenda_end` →
    `dates.parse_agenda_window`,
    caught by the existing `@_handle_errors` on `_dispatch` — same path
    a bad `--due` value already takes, no special handling needed.
    `Config.agenda_window: str = "week"` (validated by
    `dates.parse_agenda_window`) is the fallback when `--agenda` is given
    with no override; `--config agenda_window week` already works for
    free through the generic `Config.set_value`/`get_value` path, same
    as `show_reminders`/`auto_prune` above. `Config.agenda_include_overdue:
    bool = True` (#130) folds not-done overdue items into the today/week/N
    windows (the `overdue` token is unaffected); `--config
    agenda_include_overdue false` restores window-only output.
  - `ListCommands.TRASH` (`--trash`, `store_true`) and
    `ListCommands.RESTORE` (`--restore N...`, `nargs="+"`, kept as
    strings) (#153) sit in the same mutually-exclusive `ops` group and
    ignore `LIST`, like `--agenda`. `TRASH` is plain data in, a `render_*`
    call — `render_trash(logic.trash_entries(), config.sublist_delimiter)`
    — and returns 0; it isn't recorded for the `last-view` replay.
    `RESTORE` goes through `_emit(logic.restore(...), config,
    _bring_back_mode(config))`. `_bring_back_mode`, shared with `--undo`,
    returns `config.after_change`, except that `"last-view"`
    becomes `"line"` when `config.auto_prune` is on: the replayed view
    would prune a done item that was just brought back. An unknown or
    malformed number is a warning from `logic.restore` (exit 1), not an argparse error.
  - `ListCommands.UNDO` (`--undo`, `store_true`, #154) is in that `ops` group
    too. `_validate` rejects every modifier and, unlike its neighbours, a
    `LIST` (`"--undo does not take a LIST."`, exit 2): `--undo 3` used to
    parse as an abbreviation of `--undone 3`, and must not silently undo the
    last command instead. `_dispatch` calls `logic.undo()`, then **reloads the
    config**, since undoing can change it, and passes the new one to
    `_emit(result, config, _bring_back_mode(config))`. Having no `changes`, it
    prints its `undid: …` messages in `line` and `last-view` mode. Having
    nothing to undo, a conflict, or an undo that fails partway is a
    `TaskliError` (exit 1).
  - `Config.after_change` (#150) picks what a change prints, via
    `_emit(result, config, mode)`. Only the `ListCommands.PRUNE`,
    `ListCommands.RESTORE`, `ListCommands.UNDO`, and `ItemActionCommands()`
    call sites pass `config.after_change` (`RESTORE` and `UNDO` through
    `_bring_back_mode`, with the `auto_prune` exception above); every
    other `_emit` call (`--new`, `--color`, `--rename`, `--delete`,
    `--config` set) keeps the default `"list"`. `_emit` is a `match` on
    `mode: AfterChange`: `case "list"` is the pre-#150 path (messages,
    warnings, then `item_view` via `_print_list` / `tree_view` via a single
    `render_list_tree` call, which splits unrelated lists into separate
    trees itself) and returns early. `case "quiet"` prints nothing
    of its own; `case "line" | "last-view"` calls `render.render_change`
    with keyword args (`action=` / `path=` / `text=` / `list_name=`) per
    `result.changes` — or, when `changes` is empty (`--undo`, or `--prune`
    with nothing done), the `result.messages` instead, so a command never
    prints nothing; `case _: assert_never(mode)`. After the `match`, one
    shared loop prints the warnings for `quiet` / `line` / `last-view`,
    then `last-view` calls `_replay_last_view(config)`. Warnings and
    `exit_code` are identical in every mode.
    **Recording:** after a successful VIEW or AGENDA render (i.e. the
    render returned rather than raised — a "no items match" view still
    counts), `_dispatch` calls `_record_view(op, namespace, config)`,
    which hands `logic.record_view` `{"op": op.value, **{dest:
    getattr(namespace, dest)}}` over `_view_dests()` — `list` / `all` /
    `planned` / `agenda` plus every `MODIFIER_FLAGS` `filter_dest` and every
    `ModifierArg.dest` carrying a `filter_word`, derived from the table
    rather than hard-coded, so a new filter is recorded for free — with
    `list` overridden to the normalised dotted name (`_list_name`), or
    `None` when no `LIST` was given, so a replay survives a later
    `sublist_delimiter` change. It records in every mode, so switching to
    `last-view` later already has a view to replay.
    **Replay:** `_replay_last_view(config)` reads `logic.last_view()` and
    returns on `None`/empty; builds a `Namespace` from
    `_compose_parser().get_default(dest)` for each `_view_dests()` dest
    (not `parse_args([])`), then overlays the recorded keys (filtered to
    `_view_dests()`); and calls `_render_view` or `_render_agenda` by the
    recorded `op` (an unknown `op` renders nothing), catching
    `TaskliError`, `AttributeError`, `LookupError`, `TypeError`, and
    `ValueError` — so a replay whose list was since deleted, or a
    hand-edited state file holding a wrong-shaped value, just leaves the
    `line` output standing, no warning, exit code unchanged. Replay
    neither re-records nor re-runs the reminder banner.
- **`exceptions.py`** — flat `TaskliError` subclass hierarchy; every
  domain-level failure (missing list, missing item, an item id found in more
  than one list or twice in one — `AmbiguousItemError`, invalid name,
  nesting too deep, corrupted JSON — including the trash file's
  `CorruptedTrashFileError` and an undo entry's `CorruptedUndoFileError`,
  outdated schema version — `OutdatedListFileError`, `OutdatedConfigFileError`,
  `OutdatedTrashFileError`, invalid
  modifier value — `InvalidModifierValueError`, invalid re-parent —
  `InvalidReparentError`, no recorded change to undo —
  `NothingToUndoError`, an undo that would overwrite changes made since the
  last recorded command — `UndoConflictError`, an undo that failed partway —
  `UndoInterruptedError`, storage still locked by another command after
  `LOCK_TIMEOUT` — `StorageLockedError`) is caught
  centrally in `cli.py`, so new
  storage/model errors should extend `TaskliError` to get free CLI handling.

## Testing conventions

- `tests/unit/` mirrors `src/taskli/` (`test_cli.py`, `test_models.py`,
  `test_storage.py`, `test_migrations.py`, `test_trash.py`, `test_undo.py`),
  grouped into one
  `Test<Feature>` class per command/
  behavior area (see `TestAdd` in `test_cli.py`).
- The `taskli_env` fixture (`tests/conftest.py`) points `TASKLI_PATH` at
  `tmp_path` via `monkeypatch` — always use it (or an equivalent override)
  in any test touching storage, so tests never read/write the real
  `~/.taskli`. `case_insensitive_env` (same file) is `taskli_env`, but skips the
  test on a case-sensitive filesystem.
- The `after_change_list` fixture (`tests/conftest.py`, built on
  `taskli_env`) saves `Config(after_change="list")` so a test sees the
  pre-#150 output (status messages + re-rendered list). CLI tests that
  assert that output opt in with
  `@pytest.mark.usefixtures("after_change_list")` — today `TestAdd`,
  `TestSubtasks`, `TestDoneUndoneRemove`, `TestCombinedActions`,
  `TestDue`, `TestDesc`, `TestMoveCopy`, `TestPrune`, and a few single
  methods; everything else runs under the `line` default.
  `TestAfterChange` covers the modes themselves.
- CLI tests call `taskli.cli.main(argv)` directly and assert on its return
  code plus `capsys` output, rather than shelling out to the `tk`/`taskli`
  binary.
- `tests/resources/` holds JSON fixtures (e.g. the list, config, and trash files
  on older and current schemas that the migration tests exercise), loaded through
  `tests/utils.py`'s `resource_text` / `resource_dict` helpers rather
  than inlined in the test modules.
