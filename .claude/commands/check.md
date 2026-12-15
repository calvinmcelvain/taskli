---
description: Run the local check sweep (format, lint, tests/build, review)
model: claude-haiku-5-5
effort: low
---

This is the **only** place formatting, linting, and tests run. There is no
write-time hook -- nothing has been checked until this runs, so it is the final
step of every plan.

## 1. Format, lint, test

```bash
python3 .claude/scripts/check.py run
```

It formats, lints, and tests, stops at the first failure, and on a full pass
stamps `.claude/.last-check` for `/pr`. Run it in the background if the suite is
slow and wait for the completion notification (don't poll with `sleep`). A
non-zero exit is a failure -- fix it and re-run from step 1.

## 2. Review pass

Only once step 1 has passed. Run `python3 .claude/scripts/check.py diff`. If it
is empty, skip with a one-line note -- a docs/config-only change has nothing for
a reviewer.

Otherwise get the issue text with `gh issue view <n> --json title,body` for each
number in `.claude/.current-issue`. Dispatch **both** `reviewer` (structure,
isolation) and `reviewer-efficiency` (efficiency, long-term validity, test
quality) in a single message so they run in parallel in the background. They have
Read/Grep only, so paste the diff and the issue text into each prompt. Present
both outputs to the user.

Findings are lines of `path:line: SEVERITY: ...`. **Any HIGH or MED finding
means `/check` has not passed**: re-enter plan mode (`EnterPlanMode`) to plan the
fixes (the small-change exemption in `/start-issue` still applies), implement
them -- `implementer` agent for anything beyond a trivial fix -- then re-run
`/check` from step 1. LOW-only or no findings means `/check` has passed; show any
LOW findings as advisory.

**Loop cap:** count plan -> implement -> `/check` rounds. If the 3rd round still
has HIGH or MED findings, stop and ask the user via `AskUserQuestion` whether to
fix, accept, or abandon instead of looping again.

`/pr` does not verify review itself, so running it before `/check` passes ships
unverified code.
