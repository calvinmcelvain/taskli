# How this workflow works

Five rules hold in a repo using this workflow. The first three are enforced
mechanically; the last two are enforced by an agent's judgement, with a hook
backstop for rule 4.

## 1. No change without a GitHub issue

Every change traces to an issue.

**Enforcement:** `.claude/hooks/issue_gate.py` runs as a `PreToolUse` hook on
`Edit|Write` and *denies* the edit unless `.claude/.current-issue` records an issue
for the current branch. It also refuses any edit made while on the default branch,
and refuses a record written for a different branch.

Run `/start-issue <number> [more...]` to open the gate. One branch may carry several
issues — record them all.

**Direct prompts, not just `/start-issue`.** A change requested directly, with no
issue on record, gets the same treatment `/new-issue` gives: the `issue-drafter`
agent (`.claude/agents/issue-drafter.md`) is dispatched to draft the issue.
`AskUserQuestion` is unavailable inside subagents, so `issue-drafter` hands its
draft(s) and open questions back; the main agent asks with `AskUserQuestion` and
resumes `issue-drafter` via `SendMessage` with the answers and explicit confirmation
before it creates the issue, then cuts the branch and proceeds — never a silent
auto-create.

Deliberately not gated: paths outside the repo, and `.claude/**` (otherwise this
configuration could never be repaired). Known gap: the gate covers `Edit`/`Write`,
not shell redirection through `Bash`.

## 2. Checks run once per change, at `/check`

**Enforcement:** `/check` is the final step of every plan. It runs two stages:

- **`.claude/scripts/check.py run`** formats *in place* (formatting has one correct
  answer, so it is fixed rather than reported), then lints and tests, stopping at
  the first failure. On a full pass it stamps `.claude/.last-check`. The commands
  and the source file set (`find_expr`) come from
  `.claude/project.json`.
- **Two review agents** then run in parallel over the branch's source diff, once
  the script has passed. Skipped when the diff touches no source. Both have
  Read/Grep only, are given the diff and the issue text in their prompt, and
  report findings without editing:
  - `reviewer` (`.claude/agents/reviewer.md`, opus): structure, isolation, and
    convention fit.
  - `reviewer-efficiency` (`.claude/agents/reviewer-efficiency.md`, sonnet):
    efficiency, long-term validity, and test quality.

HIGH and MED findings block: the change goes back through plan, implement, `/check`.
LOW findings are advisory. That loop is capped at 3 rounds; if the 3rd still has
HIGH or MED findings, the user is asked how to proceed.

**Plan mode has a narrow exemption.** A single-file edit that is purely
documentation/comment text, or a genuine one-line fix, may skip formal plan mode —
state the change in a sentence and proceed. Anything touching behavior, spanning
multiple files, or otherwise non-trivial still goes through the full plan-mode flow.

There is deliberately **no `PostToolUse` hook**: nothing is checked while you write.
Checks are a single pass at the end, not once per file.

## 3. Claude never commits or pushes

`git commit` and `git push` are in `permissions.deny` in `.claude/settings.json`,
for both the Bash and PowerShell tools. Staging, branching, diff and log remain
available. `/pr` prepares the title and body and hands the push/create commands back
to you.

Commit messages and PR descriptions carry **no Claude attribution** — no
`Co-Authored-By: Claude`, no `Claude-Session:` trailer, no "Generated with Claude
Code" footer, no `claude.ai/code` link — even when session-level guidance asks
for one. Drafts read as the user wrote them.

---

## 4. CLAUDE.md is checked against reality

*(Only relevant if the repo has a `.claude/CLAUDE.md`.)*

CLAUDE.md makes claims that go stale silently: which hooks are wired, which commands
exist, how checks are enforced. Each claim has a file behind it.

The primary mechanism is the **plan**: `/start-issue` requires every plan to say
whether the change earns a CLAUDE.md update, so documentation is written with the
code rather than bolted on.

**Backstop:** `.claude/hooks/doc_drift.py` runs as a `Stop` hook. It compares the
branch's changed files against a watch list (`.claude/settings.local.json`,
`.claude/project.json`, `.claude/scripts/`, `.claude/ARCHITECTURE.md`, plus any
paths in `project.json`'s `doc_drift_watch`) and, when any of those changed but
`.claude/CLAUDE.md` did not, blocks the stop with the list. The
`.claude/commands/`, `.claude/agents/`, `.claude/hooks/` trees are core files
delivered by `wf sync`, not hand-edited per project, so they're excluded from
the watch list. It fires once per distinct set of changes, recorded in
`.claude/.doc-drift-ack` (gitignored). If the repo has no `.claude/CLAUDE.md`,
the hook does nothing.

---

## 5. Architecture is checked before implementation, not after

*(Only active once `.claude/ARCHITECTURE.md` has real rules — see that file.)*

`.claude/ARCHITECTURE.md`'s rules are the architecture contract. A naturally phrased
request breaks them easily, and nothing else catches that before the code exists:
`reviewer` judges structure only inside `/check`, after the code exists;
`issue_gate.py` gates on whether an issue is recorded, not on design.

**Enforcement:** the `architecture-checker` agent
(`.claude/agents/architecture-checker.md`) is dispatched once per plan during
`/start-issue`'s plan step, before `ExitPlanMode`, whenever the plan touches source.
It reads the plan's proposed changes against `ARCHITECTURE.md`'s rules and hands
back any violation, why the rule holds, and a concrete architecture-preserving
alternative. `AskUserQuestion` is unavailable inside subagents, so it hands the
finding back; the main agent asks the developer which way to go — including
proceeding as planned and updating `ARCHITECTURE.md` instead — and folds the answer
into the plan before presenting it.

---

## Lifecycle

```mermaid
flowchart TD
    Issues["/issues"] --> StartIssue["/start-issue N"]
    StartIssue --> WorktreeCheck{"parallel work?"}
    WorktreeCheck -- "no" --> Trivial{"trivial?<br/>doc/comment-only or<br/>genuine one-liner"}
    WorktreeCheck -- "yes" --> EnterWT["EnterWorktree(name: branch)"]
    EnterWT --> Trivial

    Trivial -- "yes, skip plan mode" --> Implementer
    Trivial -- "no" --> Plan["plan"]

    Plan --> ArchCheck{"architecture-checker:<br/>source touched &<br/>ARCHITECTURE.md has rules?"}
    ArchCheck -- "no" --> Implementer["implementer agent(s)<br/>one per Task: id + Depends on + Subagent<br/><i>gated by issue_gate.py</i>"]
    ArchCheck -- "yes, no violations" --> Implementer
    ArchCheck -- "yes, violation found" --> Resolve["ask developer: alternative,<br/>proceed + update ARCHITECTURE.md,<br/>or revise plan"]
    Resolve --> Plan

    subgraph Loop["Review Loop"]
        Implementer --> Check["/check<br/>(format, lint, tests, review)<br/><i>stamps .last-check</i>"]
        Check -- "reviewer or reviewer-efficiency<br/>found HIGH/MED (max 3 rounds)" --> Plan
    end

    Check -- "clean review" --> DocDrift{"doc_drift.py (Stop hook):<br/>watch-list changed but<br/>CLAUDE.md didn't?"}
    DocDrift -- "yes, unacknowledged" --> Implementer
    DocDrift -- "no / acknowledged / no CLAUDE.md" --> DevReview["developer reviews"]

    DevReview --> PR["/pr<br/>verifies .last-check<br/>writes .claude/.pr-body.md"]
    PR --> CommitPush["you commit + push"]
    CommitPush --> ExitWT["ExitWorktree<br/>(keep or remove)"]
```

Each plan task states an id, a `Depends on: Task N` marker (or `independent`), and
the subagent that executes it — see `/start-issue`'s plan-writing step. Tasks marked
`independent` are dispatched to `.claude/agents/implementer.md` in parallel; a task
with a `Depends on` marker runs only after that dependency lands. This breakdown is
also mirrored into `TaskCreate`/`TaskUpdate` calls before `ExitPlanMode`.

Parallel issues run as separate sessions, each entering its own worktree via
`/start-issue` — not one session juggling several. Worktree cleanup (`ExitWorktree`:
keep or remove) happens after merge, prompted by `/pr`'s handoff or by the harness
at session end — never automatic mid-session.

## Keeping in sync with the toolkit

The workflow files in `.claude/` are copies from the claude-toolkit store, managed
by `wf`. When you change one, or a session reports that they are out of sync:

- **Edited here:** run `wf diff .` and judge each change. If it would help any repo
  on this workflow, offer `wf backport . <path>`. If it is specific to this repo,
  leave it.
- **Store is ahead:** offer `wf sync .` once `.claude/` has no uncommitted changes,
  then work through any migration steps it prints.
- Ask before writing to the store. Its commits and pushes follow the same rules as
  this repo's.

## Common commands

| Command | What it does |
|---|---|
| `/issues [filter]` | List open GitHub issues to pick from (`gh issue list`, repo via `GH_REPO`) |
| `/new-issue <description>` | File a new GitHub issue — also how Claude handles a direct prompt with no issue on record |
| `/start-issue <n> [n...]` | Fetch the issue(s), cut a `<type>/<kebab-description>` branch, record `.claude/.current-issue`, then enter plan mode |
| `/check` | `check.py run` (format, lint, tests; stamps `.claude/.last-check`), then `reviewer` and `reviewer-efficiency` in parallel over the source diff |
| `/pr` | Confirm `/check` is current (`check.py stale`), verify issue + branch, write `.claude/.pr-body.md`, print the push/create commands for you |

## Model and effort per stage

| Stage | Model | Effort |
|---|---|---|
| agent `architecture-checker` | opus | high |
| agent `implementer` | sonnet | medium |
| agent `issue-drafter` | sonnet | low |
| agent `reviewer` | opus | high |
| agent `reviewer-efficiency` | sonnet | medium |
| `/start-issue` | opus | high |
| `/check` | session's | session's |
| `/pr` | haiku | low |
| `/new-issue` | sonnet | low |
| `/issues` | haiku | low |

Pins live in each file's frontmatter, as aliases so they follow new releases.
`/check` is unpinned: it plans fixes, so it runs on the session's model. An unrecognised key is silently ignored, so verify a pin by
running the stage, not by lint.

## Branch and commit conventions

- Branches: `<type>/<kebab-description>` — `feat/`, `fix/`, `refactor/`, `chore/`,
  `docs/`, `test/`. Match whatever the repo's history already uses.
- Commits / PR titles: `type: Sentence-case description`. Optional scope:
  `fix(build):`.
- Issue linkage lives in the PR body's `Closes #N`, not in the commit message.
- No Claude attribution in commit messages or PR bodies (see §3).
