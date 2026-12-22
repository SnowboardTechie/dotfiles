---
name: teammate-pr-review
description: Use when reviewing someone else's pull request (a teammate's or another author's PR, on GitHub or Forgejo), including re-reviews, a simplicity review (the Ponytail pass) of one, drafting review comments, and choosing the review event. For a PR or branch Bryan authored, use pr-self-review instead.
version: 2.0.0
author: Bryan Thompson
license: MIT
---

# Teammate PR Review

## Overview

Review another author's PR with two blind cold reviewers, then draft the review
Bryan's way. The session Bryan talks to is the orchestrator: it freezes the PR
head, selects dimensions once, and always dispatches two separate, fresh cold
sessions through
[`../pr-self-review/scripts/dual_review_runner.py`](../pr-self-review/scripts/dual_review_runner.py)
with
[`../pr-self-review/references/blind-review-prompt.md`](../pr-self-review/references/blind-review-prompt.md):
`opus` and `neon`, whose harness, surface, model and thinking come from
`dot-agents/agent-config.json` `roles.reviewers` (today `opus` is Pi with
`claude-code/claude-opus-5-6` and `neon` is the Antigravity CLI, `agy`; each
runs on the `surface` the config gives it, a visible Rex pane or headless).
Matt Pocock's `code-review`
skill supplies only the Standards and Spec passes' baseline; `pr-self-review`'s
review contract adds conditional Risk and the mandatory Ponytail pass, and each
cold reviewer runs all of them in one integrated pass. Their reports are leads, never votes: the
orchestrator verifies every lead, then owns how the review is drafted and
posted.

This skill does not correct the candidate. The author owns the fix; Bryan owns
whether and when the review is submitted.

## 1. Freeze the PR head

Resolve the PR, its base branch, and its exact head SHA. Record `base_sha`,
`head_sha`, `merge_base_sha`, `diff_sha256`, and `expected_head_branch` as
section 1 of
[`../pr-self-review/references/review-contract.md`](../pr-self-review/references/review-contract.md)
describes. Every link and inline anchor in the draft is fixed on that head.

Allocate a fresh per-head state directory (`dir` prints JSON; take `.path`):

```sh
python3 ~/code/dotfiles/dot-agents/lib/agent_state.py dir --create \
  --primary-checkout "$PRIMARY_CHECKOUT" --skill teammate-pr-review \
  --key "{owner}-{repo}-pr-{N}-{head-sha8}"
```

Provision two clean, isolated Worktrunk worktrees at exact `head_sha` (`worktrunk`),
one for each reviewer, never shared and never made by switching the primary
checkout:

```sh
wt switch --create "pr-{N}-opus-review" --base "$head_sha" --no-cd
wt switch --create "pr-{N}-neon-review" --base "$head_sha" --no-cd
```

## 2. Dual blind review

Run `../pr-self-review/scripts/select_review_dimensions.py` once (review
contract section 2), so both reviewers get the identical dimensions:

- Standards: Matt Pocock's `code-review` smell baseline with `merge_base_sha` as
  the fixed point, plus the repository's documented rules;
- Spec: against the PR's linked issue or spec, given by path or fetched text so
  no reviewer needs a tracker lookup;
- Risk when the selector picks it; and
- Ponytail, always and last.

### Ponytail, the simplicity review

Ponytail checks the PR for over-engineering only: what could be deleted or made
smaller. It is named after the Ponytail plugin, recorded in
[`dot-agents/skill-sources/ponytail.json`](../../skill-sources/ponytail.json), and
"simplicity review" is another name for it. A request for only a simplicity
review runs both cold sessions with only the Ponytail dimension, then drafts as
below.

### Launch both reviewers

Render the blind prompt twice into the state directory with outcome-only
authorities (the PR description, the linked issue or spec, repository
instructions): `opus-review-prompt.md` writing `review-opus.md`, and
`neon-review-prompt.md` writing `review-neon.md`. Neither prompt carries the
orchestrator's conversation, an earlier round, the other reviewer's output, or
any SGG pre-review draft. Launch both:

```sh
RUNNER=~/.agents/skills/pr-self-review/scripts/dual_review_runner.py
python3 "$RUNNER" launch --reviewer opus --worktree "$OPUS_WORKTREE" \
  --prompt-file "$STATE_DIR/opus-review-prompt.md" \
  --report-file "$STATE_DIR/review-opus.md" \
  --identity-file "$STATE_DIR/opus-identity.json" --name "pr-{N}-opus-review"
python3 "$RUNNER" launch --reviewer neon --worktree "$NEON_WORKTREE" \
  --prompt-file "$STATE_DIR/neon-review-prompt.md" \
  --report-file "$STATE_DIR/review-neon.md" \
  --identity-file "$STATE_DIR/neon-identity.json" --name "pr-{N}-neon-review"
```

Each reviewer runs on its configured `surface`. A `rex` reviewer opens in the
orchestrator's `"<caller tab> Background Agents"` tab: a Pi orchestrator calls
`watch_background_agent` with each launch's returned arguments, and an
Antigravity CLI orchestrator runs `rex_wait.sh` in a background `run_command`
(`WaitMsBeforeAsync=500`) for each. A `headless` reviewer (or any reviewer in an
unattended run without `REX_BLOCK`, which passes `--headless`) has no pane: run
its `launch` in a background `run_command` or shell, never blocking in the
foreground; it returns when the review is done. Don't read either report or pane until its watch or launch settles. On a report missing at the end of a turn, send at most
one short continuation turn (`dual_review_runner.py send`) and re-arm the watch;
otherwise report `INCOMPLETE`. Close each pane with `dual_review_runner.py close`
as soon as its report is admitted, release its watch, verify both review
worktrees are clean, and remove them with `wt remove -D`.

No silent downgrade: when Rex, Pi, either model route, or Claude capacity fails,
stop and report the blocker. Never fall back to one reviewer, a review written
by the orchestrator, or another provider.

## 3. Consolidate and verify

Re-read the remote PR head. If it moved during the review, report `STALE` and
ask Bryan before rerunning on the new head.

Merge `review-opus.md` and `review-neon.md` into one deduplicated ledger,
`{state_dir}/consolidated-audit.md`, recording each lead's private provenance
(`both`, `opus-only`, `neon-only`). Verify every contested, unique, or
runtime-claiming lead independently: re-read the cited lines on `head_sha` and
run the smallest discriminating check there. Classify each lead `confirmed`,
`rejected`, or `unresolved`. Use the contract's severity scale for every
finding, and its finding bar (repeated below) for every lead.

Do not merge or rerank findings across dimensions, and never count agreement as
a vote.

## Human-facing review draft

Include a clickable PR link and a source permalink for every file/line finding,
fixed on the reviewed head. Verify the path and line or range against that
candidate. Keep exact inline posting metadata alongside the link so the reader
can both inspect the code and place the comment.

Choose the proposed review event from the evidence: `APPROVE` for a completed
review with no validated blockers; `REQUEST_CHANGES` for validated blocking
findings; `COMMENT` for unresolved discussion or incomplete review coverage.
Optional suggestions do not require withholding approval on teammate PRs. On
outside or paid-contributor PRs, do not include "optional" comments: every
comment should either be a clear ask required before merge or left out of the
review (keep nice-to-haves in the private audit or handle them in a maintainer
follow-up). When a blocker's fix
already exists outside the candidate, as prerequisite PRs that are open now,
the author has nothing to change: propose a conditional `APPROVE`, not
`REQUEST_CHANGES`, and re-choose the event whenever the fix moves. Never
promise future work in a review ("I'll put up a PR"): either make the fix now,
before the review is posted, or make it the author's ask, which rules out
`APPROVE`.
When an open choice would change the candidate itself (an overlapping PR
carries a newer copy of the same work, or the merge order decides what this
head contains), the head is not what will merge. Propose `COMMENT` that asks
the question and recommends the order when the evidence points to one. Do not
approve it, and do not request changes just to hold a question.
On a re-review where the author settled every earlier ask and no new finding
passes the finding bar, propose `APPROVE` with an empty body: the approval closes the
loop, and a line that recaps the fixes adds nothing (PR 1299, 2026-10-14).
Preparing a draft
and submitting that review are separate actions; preserve the user's submission
authorization boundary.

Make actionable inline corrections concrete with a small suggestion block when
the replacement is known and verified. Keep its selected range exact. An
inline's anchor, ask, and evidence cover the same lines: when the concrete
defect is one assertion, ask for that assertion, not the test or file around
it. A Ponytail whole-file deletion stays in the private audit unless its
evidence covers the whole file. Separate
publishable review text from private reviewer provenance and test logs. Inspect
the saved artifact so links, anchors, and complete code fences remain usable.

Write the overall review body in Bryan's voice, leading with the judgment.
Keep routine test counts, execution details, and repeated change or inline-
comment summaries in the private audit. Include technical detail in the
publishable body only when it affects the review decision. Planning or tracker
gaps that do not decide this PR's merge (an unfiled upstream issue, an issue's
stale assumption) stay in the private audit. Any condition on
the event belongs in the body, never only in an inline: list the PRs that must
merge first as linked, numbered items in merge order. Inlines carry the code
defect and point back to that list.

Self-review the publishable text against `voice-bryan` before presenting it:
body length, no restating the author's own claims back, no opener reused from
the same author's other reviews that day. The chat handoff opens with the
drafts themselves, with no narrative or commentary ahead of them: a `Proposed
event:` line, the review body as a rendered `>` blockquote, then every inline
(optional or not-recommended ones included) as its exact-head permalink, side,
and line range, followed by its full text as a blockquote with any suggestion
code nested inside the quote. Never put chat drafts in fenced blocks: the
terminal shows them as raw markdown. Raw copy-paste text lives in the saved
draft. The saved-draft link comes after. Every later turn that changes or
discusses the drafts repeats the whole current set the same way, never only
the changed part. Never summarize an inline or point to the note instead of
showing it: if the user has to ask to see the drafts, the handoff failed.
Considered-not-posted items, evidence, and explanations stay in the saved
draft.

## Finding bar

Zero findings is a valid successful review. Report only concrete defects: the
candidate violates an authority or causes an observable failure or risk, the
consequence matters, and the proposed correction materially improves the
candidate. Do not turn an acknowledged limitation, accepted trade-off,
imprecise-but-accurate wording, or improvement opportunity into a finding merely
to produce a comment. Drop an inline whose fix already arrives through a
decision the body asks for (the newer copy on an overlapping PR, a suggestion
already pending there).

For test-quality comments, a surviving mutation establishes a coverage gap,
not a current implementation defect. Check legitimate inputs and the stated
assertion or requirement, then explain the meaningful consequence. Distinguish
a mis-scoped existing assertion from a request for extra assertions; withdraw
marginal coverage requests that fail the finding bar. Do not imply that an
artificially broken variant is the current code or that a future regression
will occur if the suggestion is left unaddressed.

When the acceptance owner challenges a finding, stop drafting alternative
wording and revalidate it from the exact claim and evidence. If it survives,
defend it with the evidence and consequence. If it does not, withdraw it
immediately. Never preserve the original conclusion by changing qualifiers or
offering a semantically equivalent rewrite.

An empty dimension must state what was checked and its confidence. Reviewer
output is advice. The acceptance owner validates observations, explanations, and
prescriptions before correction.

## Verification Checklist

- [ ] PR head frozen, fresh per-head state directory, and every link fixed on it
- [ ] Two fresh cold sessions (`opus`, `neon`, as `agent-config.json`
      configures them) reviewed via `dual_review_runner.py`, each
      in its own clean worktree, with identical dimensions and no shared context
- [ ] No route failure was silently downgraded
- [ ] Standards used Matt Pocock's `code-review` baseline plus repository rules
- [ ] Risk classifier recorded; Risk ran when selected
- [ ] Ponytail ran last and stayed narrow
- [ ] Every lead in `consolidated-audit.md` has provenance and was verified
- [ ] Both panes closed and review worktrees removed with `wt remove -D`
- [ ] No model or dual-review provenance in publishable text
- [ ] Every reported finding passed the finding bar
- [ ] Human-facing draft has clickable PR and exact-head file/line links
- [ ] Proposed event matches blocker status and review coverage
- [ ] Suggestions have verified replacements and valid inline ranges
- [ ] Nothing was submitted without Bryan's authorization
