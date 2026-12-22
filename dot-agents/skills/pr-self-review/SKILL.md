---
name: pr-self-review
description: Use for bounded review of an authored candidate, or a simplicity review (the Ponytail pass) of one. Always runs two blind cold reviewers (the `opus` and `neon` roles in dot-agents/agent-config.json) and consolidates their leads.
version: 3.0.0
author: Bryan Thompson
license: MIT
---

# PR Self-Review

## Overview

Review an authored branch or pre-PR candidate with two blind cold reviewers,
correct validated blockers in bundled passes, and stop at five correction
passes. The session Bryan talks to is the orchestrator. It never
reviews alone: for every review and every rereview it freezes the exact
candidate and dispatches two separate, fresh cold sessions that carry none of its
context, one per reviewer role:

- `opus`: today `pi`, `claude-code/claude-opus-5-6` at `medium` thinking; and
- `neon`: today `agy` (the Antigravity CLI), `gemini-4-neon-high` at `high` thinking.

Each reviewer's `surface` in `agent-config.json` decides how it runs. A
`surface: "rex"` reviewer opens as a visible pane in the orchestrator's
Background Agents tab, beside the other, so Rex stays the one place to see
every agent whatever its harness. A `surface: "headless"` reviewer (or any
reviewer launched with `--headless`) runs unattended: no pane, nothing to watch.
Read the config for today's surfaces rather than assuming either.

[`dot-agents/agent-config.json`](../../agent-config.json) `roles.reviewers` is the
single source of truth for each reviewer's harness, surface, model, thinking level,
`model_match` and Claude-capacity check; `dual_review_runner.py` and
`check_self_review.py` read it, so a model or harness switch is an edit to that
file alone. The models above are what it names today.

Both run through [`scripts/dual_review_runner.py`](scripts/dual_review_runner.py)
with [`references/blind-review-prompt.md`](references/blind-review-prompt.md).
Their reports are leads, never votes: the orchestrator consolidates them,
verifies every lead independently, sweeps acceptance criteria, corrects, and
gates on `scripts/check_self_review.py`. Inside each cold reviewer the workflow
keeps Standards, Spec, conditional Risk and Ponytail in one integrated pass.

The review semantics (candidate freeze, dimension selection, the Standards, Spec,
optional Correctness, conditional Risk and Ponytail sections, targeted Risk
deepening, severity, and the finding bar) live in
[`references/review-contract.md`](references/review-contract.md). `ship`,
`teammate-pr-review`, `pre-review-cleanup` and the Claude
dimension-reviewer agents use the same contract.

## Entry Modes

- `pre-pr`: `issue-work` supplies state directory, worktree, issue/plan, branch,
  base, implementation route, candidate identity, and the global
  `correction_passes_consumed` value (`0` through `5`).
- `pr-url`: resolve an authored GitHub or Forgejo PR, then use a controlled
  `worktrunk` worktree.
- `branch-inference`: resolve the open authored PR from the current branch.

For someone else's PR use `teammate-pr-review`, not this correction workflow.

Every cold review pass gets a fresh per-head state directory, so the cold
reviewers never sit beside `plan.md`, `impl-prompt.md`, correction briefs, or
an earlier round's reports:

```text
{PRIMARY_CHECKOUT}/.agent-work/pr-self-review/{owner}-{repo}-{pr-or-branch}-{head-sha8}/
```

Resolve it with `python3 ~/code/dotfiles/dot-agents/lib/agent_state.py dir
--create --primary-checkout "$PRIMARY_CHECKOUT" --skill pr-self-review --key
"{owner}-{repo}-{pr-or-branch}-{head-sha8}"` (a `/` in a branch name becomes
`-`; `dir` prints JSON, take `.path`). A new head is a new key, so a rereview
never reuses an earlier round's directory. It resumes an existing legacy
`.hermes/pr-self-review/...` directory for the same key in place.

In `pre-pr`, `{PRIMARY_CHECKOUT}` is the issue repository's primary checkout
(the validated `ticket_trunk_root`), never the implementation repository for
cross-repository work. The caller's `issue-work` state directory
(`.agent-work/issue-work/{owner}-{repo}-{N}/`, or its legacy `.hermes/` one)
stays the issue's durable record and is never given to a cold reviewer. After
the final clean rereview, or the Nit-only correction after it (§6), copy the
settled final-head artifacts (`review-opus.md`, `review-neon.md`,
`review-standards.md`, `review-spec.md`, optional `review-risk.md`,
`review-ponytail.md`, `intent-checklist.json`, `summary.md`) into the
`issue-work` state directory and run `check_self_review.py` there, or record
the final per-head directory as the verified review state and run it on that
directory.

## 1. Dispatch two blind cold reviewers

The orchestrator never performs a solo self-review, whoever wrote the
candidate. Acceptance rests on two fresh cold sessions, `opus` and `neon`,
and on the orchestrator's own verification of their leads:
the orchestrator is the independent acceptance context for those leads, never
a substitute for them. A background
agent's self-review never satisfies acceptance, and a reviewer is never another
session of the implementation background agent.

Each reviewer gets its own clean, read-only Worktrunk worktree at exact
`head_sha`, never the candidate worktree and never the other reviewer's:

```sh
wt switch --create "<branch>-opus-review" --base "$head_sha" --no-cd
wt switch --create "<branch>-neon-review" --base "$head_sha" --no-cd
```

If the candidate changed manifests or lockfiles, sync gitignored dependencies
(such as `node_modules`) in both review worktrees and verify
`git status --porcelain --untracked-files=all` is empty before launching
reviewers, so they can run targeted checks directly without cloning to `/tmp`.

Each reviewer is told only what `references/blind-review-prompt.md` carries:
the frozen candidate identity, the selected dimensions, outcome-only governing
authorities (the issue or PR description, repository instructions,
outcome-level acceptance criteria), its worktree and its report path. Keep
full-repo gate commands (such as `canonical-gate.ts`) out of the blind prompt's
acceptance criteria — the orchestrator runs the full gate once before merge,
while cold reviewers run targeted checks for the changed modules. Never
give either one the orchestrator's conversation, `plan.md`, `impl-prompt.md`,
correction briefs, prior review rounds, the other reviewer's prompt, report or
pane, or any SGG pre-review draft.

Surfaces (each reviewer's `surface` in `agent-config.json`, or `--headless`):

- **Rex (`surface: "rex"`):** `dual_review_runner.py launch` opens each such
  reviewer as a visible pane in the orchestrator's
  `"<caller tab> Background Agents"` 2x2 tab, the second split beside the
  first, and prints the `watch_background_agent` arguments. Pi starts as
  `pi --session-id ... @prompt` (`PI_PROGRAM_STATUS=0`,
  `AGENT_HOOKS_DISABLE=1`, `PI_REX_NO_RENAME=1`).
  `agy` starts as interactive `agy -i "<prompt>"` with
  `--dangerously-skip-permissions --add-dir <state dir>`
  (`AGENT_HOOKS_DISABLE=1`, `PI_REX_NO_RENAME=1`, `AGY_CLI_OSC7501=off`,
  `AGY_CLI_OSC94=off`, and a session-only `--settings` with
  `notifications: false`, `title.enabled: false` and the worktree trusted, so
  Rex raises no alerts for it), and the launch finds its new
  Antigravity conversation by the report path in its first message. `status`,
  `send` and `close` (`/quit`, then close the pane) work the same for both.
- **Headless Pi (`pi -p`, no `REX_BLOCK`):** `dual_review_runner.py launch
  --headless` runs the reviewer as an isolated `pi -p --no-session` process and
  checks its model provenance and report. A non-zero `pi` exit or a run past
  `--timeout` (default 3600 seconds) fails the launch, even with a report on disk.
- **Headless Antigravity CLI (`agy -p`):** `dual_review_runner.py launch
  --headless --reviewer neon` runs `agy -p ... --output-format stream-json` in
  the review worktree with no Rex pane, then requires a `SUCCESS` result event,
  a `PLANNER_RESPONSE` from the reviewer's `model_match` in the Antigravity
  transcript, and a finished report. Any failure fails the launch.

How the orchestrator watches them:

- **Pi orchestrator:** call `watch_background_agent` at once for each Rex
  reviewer, Opus and Neon alike, with its launch's `watch_background_agent`
  arguments.
- **Antigravity CLI orchestrator:** for each Rex reviewer, run the handoff
  skill's `rex_wait.sh` in a background `run_command` (`WaitMsBeforeAsync=500`).
- **Either orchestrator, headless reviewers:** run the `launch` itself in a
  background `run_command` or background shell, never blocking the
  orchestrator in the foreground; it returns when the reviewer has finished. There is no pane, no
  `watch_background_agent` and no `rex_wait.sh` for it.

No silent downgrade: when Rex, Pi, `agy`, either model route, the agent config,
or Claude capacity (`claude-usage.sh --check-capacity`, 75% 5-hour / 90% weekly,
only for reviewers with `requires_claude_capacity`) fails, stop and report the
blocker. Never fall back to one reviewer, an orchestrator review, or another
provider. `dual_review_runner.py doctor --check-capacity` (add `--headless` for
unattended runs) checks the configured routes before launch, including `agy`
and its Gemini quota (`agy usage`).

In `pre-pr`, validate the caller's issue/implementation repository identities
with `issue-work/scripts/validate_cross_repo_context.py`. Require the supplied
worktree, state directory, branch, issue URL/host/repository, and implementation
host/repository to match its fresh parsed JSON. Private issue identity must not
flow into a public artifact, including a cold reviewer's prompt for a public
implementation repository.

When a Claude dimension-reviewer agent or another delegated reviewer works a
cross-repository candidate, pass the exact `ticket_trunk_root`, `state_dir`,
`context_validation_path`, issue URL/host/repository, implementation
host/repository, and canonical absolute `context_validator_path` from the loaded
`issue-work` skill alongside the ordinary candidate inputs. It invokes that
absolute validator before admitting a plan or output path beneath that exact
validated issue state directory; it never resolves the helper from the
implementation checkout.

Complete when both reviewer routes are available, both review worktrees are
clean at `head_sha`, and all repository roles are verified.

## 2. Freeze one exact candidate

Require a named non-default branch and a clean worktree, including untracked
files:

```sh
git status --porcelain --untracked-files=all
```

A nonignored untracked file is invisible to `{base}...HEAD`; refuse it in both
`pre-pr` and standalone modes. Ignored paths are outside the candidate.

Resolve:

```sh
set -euo pipefail
base_sha=$(git rev-parse "$BASE^{commit}")
head_sha=$(git rev-parse HEAD)
merge_base_sha=$(git merge-base "$base_sha" "$head_sha")
expected_head_branch=$(git branch --show-current)
if command -v shasum >/dev/null 2>&1; then
  diff_sha256=$(git diff --binary -M -C --find-copies-harder \
    "$base_sha...$head_sha" -- | shasum -a 256 | cut -d' ' -f1)
else
  diff_sha256=$(git diff --binary -M -C --find-copies-harder \
    "$base_sha...$head_sha" -- | sha256sum | cut -d' ' -f1)
fi
```

Record `base_sha`, `head_sha`, `merge_base_sha`, `diff_sha256`, and
`expected_head_branch`. Before every review and resolution boundary, recompute
them and require the branch and worktree to remain unchanged. A candidate change
invalidates prior review artifacts; the next rereview, or after a Nit-only
correction the orchestrator (§6), writes replacements for the new identity,
except the cold reports a Nit-only correction keeps.

Complete when the exact candidate is reproducible from direct Git state.

## 3. Build the acceptance-criteria artifact

Create `{state-dir}/intent-checklist.json` once per candidate. Gather explicit
obligations from every available authority:

- approved `plan_path` acceptance/success/done section;
- source issue task lists and prose sections headed `acceptance criteria`,
  `definition of done`, or `done when`;
- governing spec requirements;
- PR body criteria explicitly presented as criteria.

An issue with no task list is not an issue with no acceptance criteria. When a
forge body is fetched, extract criteria while the full body is in hand; do not
mine a truncated excerpt. Normalize one independently checkable statement per
entry, split every compound criterion, deduplicate equivalent statements, and
retain all source locators.

Use this shape:

```json
{
  "candidate_identity": {
    "base_sha": "...",
    "head_sha": "...",
    "merge_base_sha": "...",
    "diff_sha256": "..."
  },
  "sources": [
    {"kind": "plan", "ref": "...", "available": true, "criteria": 4}
  ],
  "criteria": [
    {
      "id": "AC-1",
      "statement": "...",
      "sources": [{"kind": "plan", "locator": "Acceptance, item 1"}],
      "verdict": "met | unmet | out-of-scope | unswept",
      "evidence": "path:line and test"
    }
  ]
}
```

An unreadable authority is `available: false` and its obligations are unswept,
not absent. Those are different facts, and unswept authority blocks readiness.
Both the acceptance sweep and `summary.md` read this artifact rather than
rebuilding criteria from memory.

Judge each criterion against code, tests, and live artifacts:

- `met`: cite concrete implementation and verification;
- `unmet`: raise a normal blocking finding;
- `out-of-scope`: name the separately owning tracked work and why this candidate
  remains complete;
- `unswept`: block publication.

Complete when every criterion has a candidate-bound verdict and evidence.

## 4. Run dual blind review and consolidate

Read [`references/review-contract.md`](references/review-contract.md). Run this
skill's `scripts/select_review_dimensions.py` once, so both reviewers get the
identical dimension set:

```sh
git diff --name-status -z -M -C --find-copies-harder \
  "$base_sha...$head_sha" -- > "$name_status_file"
git diff -M -C --find-copies-harder \
  "$base_sha...$head_sha" -- > "$unified_diff_file"
```

Each cold reviewer runs one integrated review in this order:

1. Standards;
2. Spec;
3. Risk when selected; and
4. mandatory Ponytail last.

One review context reads the diff and authorities once in each cold reviewer.
Render `references/blind-review-prompt.md` twice into the per-head state
directory, with outcome-only governing authorities: `opus-review-prompt.md`
(report `review-opus.md`) and `neon-review-prompt.md` (report
`review-neon.md`). Then launch both:

```sh
RUNNER={this skill}/scripts/dual_review_runner.py
python3 "$RUNNER" launch --reviewer opus --worktree "$OPUS_WORKTREE" \
  --prompt-file "$STATE_DIR/opus-review-prompt.md" \
  --report-file "$STATE_DIR/review-opus.md" \
  --identity-file "$STATE_DIR/opus-identity.json" --name "<slug>-opus-review"
python3 "$RUNNER" launch --reviewer neon --worktree "$NEON_WORKTREE" \
  --prompt-file "$STATE_DIR/neon-review-prompt.md" \
  --report-file "$STATE_DIR/review-neon.md" \
  --identity-file "$STATE_DIR/neon-identity.json" --name "<slug>-neon-review"
```

For each reviewer whose `surface` is `rex`, call `watch_background_agent` with
its launch's `watch_background_agent` arguments (an Antigravity CLI
orchestrator runs `rex_wait.sh` in a background `run_command` instead).
Headless reviewers (`surface: "headless"` or `--headless`) need no watch: their
`launch` returns when they are done, so run it in the background (never block the
orchestrator on it in the foreground) and read its JSON. Its `status` reports
`settled` only when the report, the `SUCCESS` result and the model provenance all
check out; an `agy` Rex reviewer whose turn ended with a report but whose
provenance cannot be verified reports `unverified_provenance`, never `settled`. An `agy` launch
fails, naming the pane, when no new Antigravity conversation for its report
appears within `--start-timeout`; inspect and close that pane rather than
relaunching beside it. When a Pi launch's watch arguments are `null` (the Pi
transcript did not appear in time), run `dual_review_runner.py
status --identity-file <path>` until its `transcript` is set, then watch that. Do not read
either report, pane or transcript until its watch (or headless launch) settles. Write the
orchestrator's own artifacts into the state directory only after both reports
are admitted.

Admit a report only when its frontmatter matches the frozen identity, its
`reviewed_paths` covers every changed path, and it ends with a `Divergence:`
line. On exit 2 or 3 from the watch (ended or stalled without a report), send at
most one short continuation turn with `dual_review_runner.py send` and re-arm
the watch; a closed pane, a real blocker, or a second failure is `INCOMPLETE`,
reported to Bryan. Close each pane promptly with `dual_review_runner.py close
--identity-file ...` once its report is admitted or has failed terminally, and
release its watch. Verify both review worktrees are still clean
(`git status --porcelain --untracked-files=all` empty), then remove them and
their branches with `wt remove -D <branch>-opus-review` and
`wt remove -D <branch>-neon-review`.

Consolidate:

1. Build one deduplicated ledger in `{state-dir}/consolidated-audit.md`, merged
   by violated invariant, recording each lead's provenance (`both`,
   `opus-only`, `neon-only`).
2. Verify every contested, unique, or runtime-claiming lead independently:
   re-read the cited lines and run the smallest discriminating check on
   `head_sha`. Agreement is not proof; a single-reviewer lead is not
   discounted.
3. Write the consolidated `review-standards.md`, `review-spec.md`, optional
   `review-risk.md`, and `review-ponytail.md`, each recording the full candidate
   identity, expected branch and `reviewed_paths`. Keep `review-opus.md` and
   `review-neon.md` beside them unchanged.

### Ponytail, the simplicity review

Ponytail checks the candidate for over-engineering only: what could be deleted
or made smaller. It is named after the Ponytail plugin, recorded in
[`dot-agents/skill-sources/ponytail.json`](../../skill-sources/ponytail.json), and
"simplicity review" is another name for it. A request for only a simplicity
review runs both cold sessions with only the Ponytail dimension against the
frozen candidate (§2), consolidates them into `review-ponytail.md`, and corrects
nothing.

Do not build broad related-issue or vault-topic caches. Read only explicitly
linked context needed to establish intent or ownership.

For security, persistence, migration, protocol, concurrency, public-contract, or
deployment changes, defer one targeted Risk reviewer until the dual review and
ordinary correction have stabilized the candidate. It receives the exact
candidate and implicated boundary only. It is not another generic pass.

Complete when both reports are admitted, both panes and review worktrees are
closed, and every consolidated artifact and the checklist match the exact
candidate.

## 5. Validate and resolve findings

Reviewer output is advice. The acceptance owner validates each observation,
explanation, and prescription against code, tests, reproductions, and intent.
Several dimensions reading the same files are correlated evidence, not votes.

Use these resolutions:

- `fix`: valid, in scope, and preserves documented intent;
- `reject`: false, speculative, already handled, or worse than the code;
- `defer`: valid, non-blocking, and demonstrably owned by separate tracked work;
- `escalate`: blocking and every reasonable correction materially contradicts
  approved product, architecture, public-contract, or security intent.

Routine findings do not go back to Bryan for individual resolution, and the
orchestrator does not stop after consolidation to ask whether to apply them.
Batch all validated in-scope fixes into the available correction automatically.
Ask only for a material intent conflict, with one recommendation and the exact
authority it would change.

Before choosing `escalate`, test the recommended fix against the governing
authority, including a draft the approved plan builds against: if the fix
agrees with that text and a repo precedent exists, it is a `fix`, and the
residual question (say, whether the rule should bind every model) goes in the
PR body and the plan as a note for the owning decision, not to Bryan. "It
touches a public contract" is a reason to run Risk, not a reason to ask.
The same test applies to `defer`: a red check or stale assertion the candidate
itself causes in a sibling package is fixed in this PR when the fix is small
and mechanical (a sentinel, a version string, a count), not handed to a new
issue because the file lives in another package's directory. Directory is
not ownership; the repo's AGENTS.md says follow-up issues are for decisions,
not edits. State the release consequence (release-please bumps every package
the squash touches) in the PR body instead of using it as a reason to defer.
(Bryan, 2026-11-09, #1399: a three-line Python SDK sentinel move was drafted
as a follow-up issue. "Why would you not fix it on your PR?")
(Bryan, 2026-11-09: a sealed-schema Major on #1387 was escalated although the
ADR draft stated the additive rule, `form.tsp` already used `...Record<unknown>`,
and the recommendation was that fix. "How did six must-ask questions become
one?")

Run the acceptance-criteria sweep independently of reviewer findings. An omitted
feature may have no diff line for Spec to flag.

Complete when every unsuppressed finding and criterion has an evidence-backed
resolution.

## 6. Correct within a five-pass bound

There are up to five correction passes in total.
There is never a sixth correction. In `pre-pr`, initialize the counter from
`correction_passes_consumed`; it is the global issue-work counter and this skill
must not reset it. Standalone modes initialize it to `0`.

### Correction passes (1 through 5)

While the counter is below `5`, batch every validated in-scope blocker into one
self-contained correction, increment the counter by `1` before submitting
accepted input, and preserve the increment if the turn fails after submission.
Passes `2` through `5` are for bounded implementation defects that preserve
goal, scope, architecture, public contract, and security model — do not spend
passes on a plan defect, open architecture, scope expansion, unavailable proof,
repeated systemic failure, or a new product decision (stop and report those
instead). On a delegated implementation route, return each correction to the
original background agent:

- visible Pi/Claude uses the existing `background-agent-identity.json` with the
  correction steps in
  `coding-agent-handoff-supervision/references/rex-claude-handoff.md`;
- Qwen uses its original session ID;
- a native orchestrator correction follows normal harness editing only when that orchestrator
  remains the authorized editor.

The correcting background agent does not publish. The orchestrator inspects the real diff, runs
affected targeted checks, commits only accepted paths when authorized, freezes
the new candidate, and runs one complete fresh cold dual rereview: fresh `opus`
and `neon` sessions, fresh review worktrees, and a fresh per-head state
directory for the new head.

A Nit-only correction skips that rereview. It is one whose every change fixes a
Nit in the review contract's meaning (optional wording, naming, or local
simplification), or a Minor as local and behaviour-neutral as a Nit, made after
a final dual round that found no Critical or Major finding and no Minor this
correction leaves unfixed. A Major fix always gets a fresh cold dual rereview;
when unsure, rereview. A correction that touches a path the cold reviewers did
not review is not Nit-only. A Nit-only correction still counts as a correction
pass. The orchestrator still inspects its diff itself, runs the full checks on
the final head (§7), and writes `review-standards.md`, `review-spec.md`,
`review-ponytail.md`, optional `review-risk.md`, `intent-checklist.json` and
`summary.md` for the final head's exact identity, in a fresh per-head directory
for the final head with copies of the two cold reports. Only `review-opus.md`
and `review-neon.md` stay at the reviewed head, which `summary.md` names (§8).
Merging `main` in afterwards also needs no new round. A merge that resolves
conflicts or edits anything beyond what Git merges cleanly is listed like a
commit, and if its resolution is more than a Nit, it gets a rereview.
(Bryan, 2026-12-17.)

At counter `5`, unless the fifth pass was Nit-only, freeze the resulting
candidate and run one complete fresh cold dual rereview; no further correction
is available, and any remaining validated blocker sets the result to
`Correction bound reached — do not merge.`

Provider capacity is an independent hard limit. Before every background agent correction,
the orchestrator must verify capacity and confirm no other turn is in flight in
that background agent's session. Unrelated background agent sessions are not a concurrency blocker. Exhausted
or unverifiable capacity consumes no correction and never permits an automatic
provider switch.

Complete when a rereview is clean, and any Nit-only correction after it is
applied, or the deterministic bound has stopped work.

## 7. Run final verification once

During corrections run focused tests only. After the candidate is stable and all
reviews are clean, run the full repository test, lint, typecheck, build, and
required runtime probes once in a context independent of the code author.

A failed final verification blocks readiness. Fixing it consumes the remaining correction
allowance and requires candidate freeze plus a fresh cold dual rereview; if no allowance
remains, report the bound rather than extending it.

Complete when exact-candidate verification is green and recorded.

## 8. Write summary and exit

Write `{state-dir}/summary.md` with:

```markdown
---
status: reviewed
ticket: {issue-or-pr}
candidate: {head_sha}
expected_head_branch: {expected_head_branch}
base_sha: {base_sha}
merge_base_sha: {merge_base_sha}
diff_sha256: {diff_sha256}
review_context: dual-session
reviewers: [{opus model}, {neon model}]  # as agent-config.json names them
dimensions: [standards, spec, risk?]
quality_gates: [ponytail]
review_invocations: {N}
correction_passes: {0..5}
cold_review_head: {reviewed head_sha}
---

## Headline
## Critical and Major Findings
## Minor and Nit
## Dimension Selection
## Ponytail
## Acceptance Criteria
## Corrections
## Verification
## Nit-only corrections
## Ship Readiness
```

`cold_review_head` is the full SHA the cold reports were written for, set only
when it differs from `candidate`. `## Nit-only corrections` then names, by SHA,
every commit on the candidate after it, each with the Nit it fixes. Merges that
Git made cleanly, and the `main` commits they brought in, are left out.

Read acceptance results from `intent-checklist.json`. Read finding counts from
the current consolidated artifacts and `consolidated-audit.md`. Ship Readiness
is one of:

- `Ready to publish`;
- `Outstanding blocking intent conflict — do not merge`;
- `Correction bound reached — do not merge`;
- `Review artifact missing or stale — do not merge`;
- `Acceptance authority unswept — do not merge`; or
- `Verification failed — do not merge: {key output}`.

Then run this skill's verifier and require it to exit 0 before returning to the
caller:

```sh
python3 {this skill}/scripts/check_self_review.py --state-dir "$STATE_DIR" \
  --worktree "$WORKTREE" --base "$base_sha"
```

The verifier checks `review-opus.md` and `review-neon.md` (identity, every
changed path, reviewer and model, final `Divergence:` line) alongside the
consolidated artifacts, `summary.md` and `intent-checklist.json`. The review is
done only when it exits 0; otherwise its `problems` say what to fix. With
`cold_review_head`, it checks the cold reports against that ancestor head and
their own recorded base, and requires every later correction commit listed.

In standalone PR mode, update the existing branch only when already authorized
and read it back. In `pre-pr`, return to `issue-work` for publication. Do not
merge.

## Common Pitfalls

1. Reviewing in the orchestrator's own context instead of dispatching both cold
   reviewers, or launching only one.
2. Paying for one reviewer per dimension instead of one integrated pass per cold
   reviewer.
3. Leaking orchestrator context into a cold reviewer: the plan, the
   implementation prompt, a correction brief, an earlier round, the other
   reviewer's report, or a reused state directory.
4. Treating two reviewers' agreement as proof, or dropping a lead only one raised.
5. Stopping after consolidation to ask Bryan whether to apply validated fixes.
6. Running final full CI after every correction instead of once when stable.
7. Rebuilding acceptance criteria from a body excerpt or memory.
8. Treating green conventional tests as proof of adversarial boundary behavior.
9. Using a correction pass for plan or architecture churn.
10. Applying a sixth correction instead of reporting the bound.
11. Leaving a reviewer pane or review worktree open after its report is admitted.

## Verification Checklist

- [ ] Two fresh cold sessions reviewed, `opus` and `neon` as
      `dot-agents/agent-config.json` configures them (today
      `claude-code/claude-opus-5-6` on Pi and `gemini-4-neon-high` on `agy`),
      via `scripts/dual_review_runner.py`
- [ ] Neither reviewer saw orchestrator context, recipes, prior rounds, the other
      reviewer, or a pre-review draft; each had its own clean worktree at the head
      it reviewed
- [ ] No route failure was silently downgraded
- [ ] Issue/worktree/repository identities verified
- [ ] Named branch and clean tracked/untracked state verified
- [ ] Exact candidate recorded and rechecked at each boundary
- [ ] `intent-checklist.json` includes every available authority
- [ ] Standards, Spec, conditional Risk, and Ponytail ran as one integrated pass
      in each cold reviewer
- [ ] Every lead in `consolidated-audit.md` has provenance and an independently
      verified resolution
- [ ] Both panes closed, watches released, review worktrees removed with `wt remove -D`
- [ ] Targeted Risk reviewer used only for a qualifying stable boundary
- [ ] Corrections did not exceed five passes, each followed by a fresh cold dual
      rereview unless it was Nit-only (§6)
- [ ] Final full verification ran once against the stable candidate
- [ ] Current artifacts and summary match the exact candidate
- [ ] Ship Readiness reflects blockers honestly
- [ ] `scripts/check_self_review.py` exits 0 for the exact candidate