# Stability

taskli makes a stability promise. Within the 2.x series, the things below won't
change in a way that breaks your scripts or your data. Breaking changes wait
for 3.0 and are called out in the [changelog](../CHANGELOG.md).

## Changed in 2.0

These break from 1.x. The [changelog](../CHANGELOG.md) has the details.

- A bare id is a global [item id](reference.md#item-ids), not a position in
  `LIST`.
- A modifier after `-a` binds to that item only.
- `-e` no longer takes a `LIST` after the ids.
- `-mv` keeps status and completion time.
- List names can't start with `@`.
- List and trash files move to schema v2. Run `tk --migrate` (see
  [Upgrading files](config.md#upgrading-files)).

## What stays stable

**The command-line grammar.**

- Flag names and what they mean. New flags and new values can be added;
  existing ones aren't removed or repurposed.
- `LIST` stays the one positional argument.
- One operation runs per call. The exception is `-d`, `-i`, `-u`, and `-rm`,
  which combine freely.
- Exit codes: `0` for success, `1` for a domain error or a partial failure
  (some ids in a batch weren't found), and `2` for a usage error.

**The on-disk schema.**

- Every list and config file, the [saved views](tasks.md#saved-views) file,
  the [trash](lists.md#trash) file, and the
  [daily counts](tasks.md#done-log-and-stats) file, carries a
  `version`. Newer taskli versions can upgrade files written by older versions,
  1.x included, with `tk --migrate`. The [undo](lists.md#undo) files also carry
  a `version`, with only one schema so far; `--migrate` deletes them when it
  upgrades a file.
- Any schema change ships with a `tk --migrate` step.
- Loading never rewrites an outdated file. Until you migrate, loading fails
  with an error that points you to `tk --migrate` (see
  [Upgrading files](config.md#upgrading-files)).
- Additive, optional fields don't need a migration.

## What isn't covered

- Rendered output: styling, layout, and colors can change in any release.
- The exact wording of messages. Match on exit codes, not text.
- The Python API. `import taskli` is an implementation detail, not a library.

## Deprecations

Where practical, a flag or behavior that's going away gets at least one minor
release of warning before it's removed in the next major version.
