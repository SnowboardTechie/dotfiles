---
name: issue-work
description: Use when delivering a tracked issue to a reviewable PR.
version: 2.0.0
author: Bryan Thompson
license: MIT
---

# Issue Work

## Overview

Take one GitHub or Forgejo issue from current authority to a verified reviewable
PR through Intake → Plan → Implement → Accept → Publish. Keep durable state under
the issue repository and code in an isolated implementation worktree.

The lean path is deliberate: the orchestrator leads and a Pi background agent implements, including
single-loop changes, fixtures, harnesses, and tooling repairs. Investigate only
unresolved questions, use one implementation context per bounded assignment,
accept through `pr-self-review`'s two blind cold reviewers (Claude Opus 5.5 and
Gemini 4 Neon) with orchestrator verification, batch corrections, and run full
verification once when stable. For Bryan's SGG issue implementation, closeout
then includes a verified draft PR whose exact head has passed that dual review.

## Gates

Read this skill to the end before starting: Phases 4 and 5 hold the review gates.

- Intake: `scripts/validate_cross_repo_context.py` returns `ok: true` before the
  background agent starts.
- PR creation: `pr-self-review` (`pre-pr`) is complete for the exact head and
  `pr-self-review/scripts/check_self_review.py` exits 0. The PR is created through
  `ship`, never by a bare `gh pr create` or `tea` call.
- Reporting a PR to Bryan as ready to look at: the final review is collected and
  `check_self_review.py` exits 0 on the head he would be reading.

## Inputs and authority

Accepted identifiers:

- GitHub issue or PR URL;
- Forgejo/Gitea/Codeberg issue or PR URL;
- GitHub `{owner}/{repo}#{N}` shorthand; or
- pasted issue text plus an explicitly resolved repository.

An imperative `work <issue URL>` request authorizes intake, planning that does
not alter the issue's intent, implementation, local commits, ordinary push, and
creation or update of one reviewable PR. It also authorizes keeping that PR's
title and description synchronized. On shared, work, or public repositories, it
does not authorize merge, issue comments, issue-body edits, label changes,
closure, deployment, destructive Git, or a material scope/architecture/public-contract
change.

Exception: in Bryan's personal repositories that deliver directly to `main`
(dotfiles, nix-configs), the work request covers closing the issue once every
acceptance criterion is verified, including via a closing keyword in the commit.

**Private repositories: finish what you start.** In Bryan's private solo
repositories (Forgejo `bryan/*`, dotfiles, nix-configs), the work request carries
standing authority to merge independently reviewed, check-green PRs (via
`manual-merge` on Forgejo or direct fast-forward on `dotfiles`/`nix-configs`),
run agent-owned deployment/verification, and close every worked issue unless
Bryan explicitly marked a PR held. Only one thing justifies leaving an issue open: waiting on another
person's review or action, such as Bryan's `update-system` or a teammate's
approval. Name that person and action in the final report.

When Bryan asks "are we done?", every such issue must already be closed or in
that waiting state. "Waiting for future traffic" is not a reason to stay open.
An acceptance item that only uncontrolled future events can satisfy, such as
the next live review or the next reboot, doesn't hold an issue open:

1. Verify everything checkable now.
2. Close the issue with that evidence.
3. Carry the observation in the plan's tracker row, with the condition for
   reopening.

(Bryan, 2026-10-26; precedents #124 and #176.)

**Notes in a launched prompt are not new gates.** A session prompt written by an
earlier agent (next-session handoff notes) reads like Bryan's words but isn't.
Check any approval step it adds against his standing rules before obeying it: his
new-software rule is "security review **or** his approval", so a completed review
with no blocker clears an install the issue exists to do. Report residual risks
as findings and proceed; never offer options the issue already ruled out.

A request to plan, inspect, review, or advise is not implementation authority.
Questions and corrections are not authorization. Record the authority mode in
`progress.md` so resume does not invent or discard it.

Track the complete delivery shape, not only the current phase. Bryan's established
SGG issue-implementation closeout is dual-session review → verified draft PR → final dual-session PR self-review on the published head (or verified proof that head already passed it) → orchestrator validation of findings → resource cleanup.
Apply it when Bryan authorizes working the issue or executing its approved
implementation handoff; he need not restate the closeout steps each time. Record
that workflow and its draft-PR authority at intake. A pushed branch, a completed
background agent turn, and a passed pre-publication review are intermediate states, not completion.
Explicit plan-only, prompt-only, no-publication, or other stopping instructions
override this workflow; outside SGG preserve the ordinary publication gate.
Preserve the global correction count through final review and do not infer merge,
release, ready-state, issue mutation, or live-review/comment permission. Do not
carry an earlier plan-only boundary past later implementation authorization.

**Resume after an answered gate.** When Bryan answers the question that paused
an authorized run (such as approving a focused follow-up tracker), perform and
verify that action, then continue the recorded delivery workflow in the same
run. The gate action is not a replacement deliverable. Answer a readiness
question first, then resume any unfinished authorized work instead of ending
with an inventory of steps still owed. Before a terminal response, compare live
evidence with the recorded terminal delivery shape: handoff, background agent settlement,
tracker creation, passing test subset and pushed branch are not substitutes for
a required draft PR and final review. A necessary async yield retains its
completion consumer and states that execution continues, not a completion report or a
request to proceed.

Scope a pending decision to the operation it actually changes. A separate
integration, installation or commissioning prerequisite does not suspend
independent source review, candidate freezing, targeted Risk or canonical
verification of an unchanged source candidate. Finish those authorized gates
and report source acceptance separately from unresolved live readiness. Do not
make Bryan answer a scope-extension question merely to recover unfinished orchestrator
verification. Hold a particular gate only for its evidenced dependency or safety
boundary; a concrete source blocker still requires repair before the full run.

## State and repository roles

State directory (`{ISSUE_STATE_DIR}`):

```text
{ISSUE_PRIMARY_CHECKOUT}/.agent-work/issue-work/{issue-owner}-{issue-repo}-{N}/
```

State started before 2026-11-09 may sit at the legacy
`{ISSUE_PRIMARY_CHECKOUT}/.hermes/issue-work/{issue-owner}-{issue-repo}-{N}/`. Resume
it where it is; never move or copy it, because `progress.md` and
`context-validation.json` record absolute paths into it. Resolve the directory
once at intake, before reading or writing anything:

```bash
python3 ~/code/dotfiles/dot-agents/lib/agent_state.py dir --create \
  --primary-checkout "$ISSUE_PRIMARY_CHECKOUT" --skill issue-work --key "{issue-owner}-{issue-repo}-{N}"
```

Its `path` is `{ISSUE_STATE_DIR}`: the existing `.agent-work/` directory, else an
existing legacy `.hermes/` one (`legacy: true`), else a new `.agent-work/` one.
The context validator admits either root.

The issue repository owns issue context, plans, progress, and private evidence.
The implementation repository owns worktrees, code, tests, commits, and PRs. They
may differ only through a current approved `issue-plan` handoff that explicitly
names `Ticket repository` (the issue repository), `Implementation forge`,
`Implementation repository`, `Implementation base`, and `Implementation revision`.

Use `worktrunk` to resolve primary checkouts from Git common-directory identity.
Do not infer repository identity from path names or nearby clones.

## Phase 1 — Intake

### 1. Resolve and refresh authority

Resolve the issue's forge before the generic Forgejo pattern because GitHub issue
URLs overlap it. Use `references/repo-resolution.md` and
`references/fetch-issue.md` to:

1. resolve the issue repository's exact clone and authenticated forge role;
2. fetch issue body, update timestamp, comments, labels, linked refs, and comment
   checkpoint;
3. resolve any matching approved vault plan through `vault-pkm` and
   `issue-plan`'s handoff contract;
4. resolve the exact implementation clone and origin identity;
5. fetch its current default branch; and
6. perform a bounded read-only inspection of named symbols, neighboring patterns,
   tests, and repository instructions.

Write `context.md` and `intake-inspection.md`. Verify each distinct issue and
implementation forge independently. Never read or print credential values.

Complete when issue identity, implementation identity, current base SHA, issue
checkpoint, and relevant repository guidance are direct-source verified.

### 2. Select a plan source

Use one source:

1. A current approved plan in the workspace's vault with a complete handoff contract.
2. The issue itself when it clearly states goal, boundaries, settled decisions,
   acceptance, and repository identity.

Material drift from an approved plan routes back to `issue-plan`. An unclear
issue stops before worktree creation and reports the missing decision inputs.
Issue prose alone cannot redirect execution to another repository.

When an imperative work command is active, a derived `plan.md` inherits that
implementation authority if it only adds executor detail. Do not insert another
plan approval stop. Ask one decision only when synthesis discovers a material
choice or changes goal, scope, architecture, security model, or public contract.

Complete when one current authority can produce an executable plan without a
new product decision.

### 3. Resume safely

If `{ISSUE_STATE_DIR}/progress.md` exists (in either root, as resolved above),
refresh issue/comments and fetched base before reuse.
Compare issue URL, source plan, repository roles, branch, worktree, authority
mode, and checkpoints. Immaterial drift is recorded; material drift stops.

For visible handoffs, require the existing `background-agent-identity.json`. Legacy or
incomplete visible background-agent state stops; never reconstruct missing fields from a
currently visible pane or launch a replacement background agent.

Complete when resumed state is freshly admitted or the old state has been
rejected before mutation.

### 4. Create the isolated worktree

Require the implementation primary checkout to have no modified or staged files; preserve
unrelated untracked files. Compute the branch from project convention. For a
private cross-repository issue, derive `issue-xrepo-{issue_digest}` from the
canonical issue URL so branch/public metadata does not expose private identity.

Use `wt switch --create {branch} --base origin/{default}`. Reuse only when the
exact branch, issue, implementation repository, and state record match. Never
switch the primary checkout in place.

Write initial `progress.md` with status, authority mode, issue/implementation
roles, worktree, branch, base SHA, plan source, checkpoints, and start time.
Initialize one global `correction_passes` counter to `0`; it spans Phases 3 and
4 and is never reset at a phase boundary.

Write machine-readable frontmatter from the start, not prose-only state. Inspect
`scripts/validate_cross_repo_context.py` for its current required fields and
populate them from verified identities before launching the background agent. Run the
validator once at intake and require `ok: true`; do not defer discovering a
malformed progress record until review admission. Keep later status updates
consistent with that frontmatter.

Complete when the isolated worktree matches the fetched base and its identity is
recorded.

## Phase 2 — Plan efficiently

### 1. Decide whether exploration earns a background agent

Use zero exploration background agents when the current issue/approved plan plus bounded
orchestrator inspection already identifies affected seams, consumers, tests, and
material risks.

Use one exploration background agent only when a concrete unresolved repository question
would otherwise make the plan guess. Add a second only for a genuinely distinct
boundary whose answer can materially change implementation, such as application
data flow versus an external protocol. Give each a bounded scope and distinct
output file. Do not ask one to remap the whole repository or reproduce a
candidate fingerprint supplied by the orchestrator.

External documentation research is inline and conditional on a referenced API or
library whose current behavior is not established by repository sources.

Complete when every exploration has answered a named planning question; no background agent
exists merely because the phase has one.

### 2. Write the execution plan

Compile `context.md`, inspection, any exploration, and the approved authority
into `{ISSUE_STATE_DIR}/plan.md`. Include:

- settled goal, scope, exclusions, and architecture;
- task-sized implementation steps;
- public test seams and expected evidence;
- security/operational boundaries;
- planning closeout and delivery shape; and
- explicit unresolved decisions, which block implementation.

Do not invent file paths, APIs, commands, or counts. For an approved vault plan,
the derived plan may add executor detail but cannot supersede intent.

When the orchestrator settles an issue's open mechanism question in the assignment,
trace the failure path to what the user actually receives.

- A validation failure usually retries as a fresh attempt with no feedback, and
  then ends with no artifact. So "refuse X" can turn a recoverable judgment into
  a lost deliverable.
- Prefer a visible, recorded degradation (hold, mark, downgrade with the reason
  shown) when the user still needs the output. Reserve hard failure for false
  claims.
- Keep untrusted external text (PR bodies, checklist lines, model-chosen names)
  out of any channel an agent with tools reads, such as a chat room. Name items
  by position or count instead.

Under an imperative work command, proceed directly when no material decision was
introduced. Under plan-only or advisory authority, present the plan and stop.

Complete when the plan is decision-complete and authority permits execution.

## Phase 3 — Implement once

### 1. Route implementation to a Pi background agent

Classify task shape to right-size the handoff and checks, not to transfer
implementation to the orchestrator:

- `single-loop`: one coherent edit/test cycle, limited repository reading, and no
  security, persistence, migration, protocol, concurrency, public-contract, or
  deployment boundary.
- `substantial`: anything else, including coordinated multi-file behavior or a
  long repository-reading middle.

Run the deterministic router and preserve its JSON:

```sh
python3 dot-agents/skills/issue-work/scripts/select_issue_agent.py \
  --workdir "$WORKTREE" \
  --ticket-host "$ISSUE_HOST" \
  --ticket-repo "$ISSUE_REPO" \
  --implementation-host "$IMPLEMENTATION_HOST" \
  --implementation-repo "$IMPLEMENTATION_REPO" \
  --task-shape single-loop \
  --override pi
```

Use `--task-shape substantial` when the criteria require it. Bryan's standing
selection is Pi for both shapes (Bryan, 2026-11-10): pass `--override pi` explicitly. The
router's legacy `auto` single-loop route does not supersede that instruction.
Use another implementation route only when Bryan explicitly selects it; task
size, startup cost, fixture ownership and exhausted background agent capacity do not
authorize orchestrator implementation. Qwen is never an automatic route.

Complete when the routing result matches verified repository identity and the
recorded task shape, and selects Pi unless Bryan explicitly chose otherwise.

### 2. Execute the selected route

For the visible Pi route, or an explicit Claude route, load
`coding-agent-handoff-supervision` and reuse this existing governing issue; do
not call `issue-create`. The orchestrator starts a Pi background agent. Require this session's Rex pane and
follow that skill's Rex procedure (`references/rex-claude-handoff.md`). Agent View and
background wrappers are not fallbacks for visible work.

Do the checks by hand as that reference describes. Persist
`background-agent-identity.json`, which owns all six fields:

- `background_agent_surface`;
- `background_agent_name`;
- `background_agent_pane_id`;
- `background_agent_kind`;
- `background_agent_session_id`; and
- `background_agent_worktree_identity`.

The orchestrator holds the background agent's Claude subscription to its capacity limit (usage threshold 75% of a 5-hour usage window, or 90% of a weekly one) before start and every
prompt, serializes provider turns within each background agent's session, waits for
settlement (transcript plus completion report), and records start/end capacity.
Independent background agent sessions may work concurrently in separate worktrees; another
task's active session is not a blocker. A check at or above the usage threshold, or an
unverifiable one, stops before another turn, consumes no correction pass, and
never authorizes an automatic
provider switch.

Send one short artifact-backed implementation prompt. The issue/plan is the
self-contained authority; the prompt adds worktree and permissions, not another
implementation plan.

Default visible background-agent authority forbids staging, local commit, push, and
PR/issue mutation. The orchestrator owns those actions under the imperative work
authorization. Destructive and history-rewriting Git operations are absolute and
not approval-eligible: prohibit `git reset`, `git clean`, checkout-discard,
rebase, amend, history rewrite, force-push, and local-ref/branch deletion.

For an explicit Qwen route, use its original model-pure background agent and session. A
harness-native implementation route requires Bryan's explicit selection; it is not
a fallback when the background agent is unavailable. The orchestrator runs existing checks and independently
accepts results, but sends required code, fixture, harness and tooling repairs
back through a bounded background agent assignment under the current authority.

Complete when the authorized implementation owner has produced the changes and
settled; background agent settlement alone is not acceptance or delivery.

### 3. Inspect, test, and batch correction

Treat background agent output as a claim. Inspect every changed path and the actual diff.
Run the plan's targeted tests and adversarial checks needed to validate the
changed behavior. Do not run the full test run yet.

When the change has observable public-interface behavior (a CLI, endpoint, UI,
written files, or external side effects), load `black-box-verification` and
drive that interface in isolation with contract-derived expectations, instead of
rediscovering how to run the application. It supplies evidence to this step and
Phase 4; it adds no step for internal logic, documentation, or trivial changes.

When the change is to a model's instructions (a skill, prompt or result schema)
and the issue names the real case that motivated it, acceptance is one rerun of
that case through the real model on the current build, with scratch state and
every outward write (posting, comments, notifications) disabled. Put the rerun in the
background agent's assignment or correction. A test that pins the instruction text proves
only the text. Report the rerun's output against each criterion, and name how
its conditions differed from the original run (missing tokens or tools, the
upstream's state having moved), since those can explain a better result.

If targeted checks find blockers that prevent a candidate commit, write one
consolidated correction and resume the same background agent. This consumes one
pass from the global `correction_passes` counter: require the counter to be
below `5`, increment it by `1` before submission, and preserve that value even
when the turn fails after input is accepted. For visible Pi/Claude, follow the
Rex reference's correction steps, checking capacity, single-flight, and identity
before the send.
After the turn, inspect the real diff and rerun affected targeted checks.

Otherwise defer validated findings to Phase 4's review loop rather than
opening an extra pre-review turn. No Phase 3 correction has a separate allowance.

Do not conduct a separate pre-commit reviewer fan-out here. Phase 4 is the one
independent acceptance loop.

Complete when the changes pass targeted checks or have a recorded blocker.

### 4. Reconcile planning sources

Update repository-owned specs, plans, status notes, README/roadmap surfaces, and
their regression tests when the implementation changes living state. If none
needs change, record exactly which sources were inspected and why.

External vault writes remain governed by `knowledge-capture` or `issue-plan`.

Complete when code and living repository authority describe the same state.

### 5. Create the local candidate commit

Stage only task-owned paths, run diff checks and hooks, and commit using the
repository's style. The imperative work command authorizes these local commits.
Never add AI attribution or use `--no-verify`.

Complete when the worktree is clean on one named candidate branch.

## Phase 4 — Accept once

### 1. Freeze and validate context

Run `scripts/validate_cross_repo_context.py` with explicit issue and
implementation identities; store `context-validation.json`. `source_issue` may
use hostless `{owner}/{repo}#{N}` only when that JSON reports
`source_issue_mode: github_shorthand`; omit it for Forgejo and cross-forge work,
because the shorthand resolver is GitHub-only and could select the wrong forge.
Record the validator's canonical absolute `validator_script` field. When a
delegated review is required, pass that path as `context_validator_path`; never
assume the unrelated implementation repository contains this skill's script.

Freeze `base_sha`, `head_sha`, `merge_base_sha`, `diff_sha256`, expected branch,
and clean tracked/untracked state.

Complete when repository roles and exact candidate match direct Git state.

### 2. Run bounded self-review

Load `pr-self-review` in `pre-pr` mode and pass
`correction_passes_consumed` from the global progress counter. That workflow
must continue from this value rather than initializing a new allowance.

`pr-self-review` always dispatches two fresh cold blind sessions, whoever
authored the candidate: the `opus` and `neon` reviewers that
`dot-agents/agent-config.json` configures (today Claude Opus 5.5,
`claude-code/claude-opus-5-5`, on Pi, and Gemini 4 Neon on the Antigravity CLI),
through `dual_review_runner.py`, each in its own clean review worktree at
`head_sha` and a fresh per-head state directory. Both open as visible Rex panes
by default and are each watched with `watch_background_agent` from Pi (or
`rex_wait.sh` in a background `run_command` from the Antigravity CLI); with
`--headless` in unattended runs there is no pane, and the `launch` returns when
the review is done. Neither sees
`plan.md`, `impl-prompt.md`, correction briefs, this conversation, or the other
reviewer. The orchestrator is the independent acceptance context for their
leads: it never reviews alone and never substitutes one
reviewer or another provider when a route fails: that is a hard stop.

Each cold reviewer runs Standards, Spec, conditional Risk, and Ponytail in one
integrated pass. The orchestrator consolidates both reports into
`consolidated-audit.md`, independently verifies every contested, unique, or
runtime-claiming lead, and performs the independent acceptance-criteria sweep.
The review writes `review-opus.md`, `review-neon.md`, consolidated
`review-standards.md`, `review-spec.md`, optional `review-risk.md`, required
`review-ponytail.md`, `intent-checklist.json`, and `summary.md` for one exact
candidate.

There are up to five correction passes in total across Phases 3 and 4, governed
by `pr-self-review` §6. While `correction_passes_consumed` is below `5`, batch
validated in-scope blockers into a bundled correction for the original
background agent, increment the counter by `1`, and run one complete fresh cold
dual rereview unless the correction is Nit-only (`pr-self-review` §6). Passes
2–5 are for bounded implementation defects, not plan or architecture churn. At
`5`, no correction remains.
There is never a sixth correction. Unresolved blockers stop publication.

For security, persistence, migration, protocol, concurrency,
public-contract, or deployment changes, add one targeted Risk reviewer after the
dual review has stabilized the candidate. It reviews only that boundary.

During corrections run targeted checks. Run full repository verification once
after the final candidate is stable: one full test run per PR, on the reviewed final head,
before merge. The final review reads the background agent's targeted results, not a full test run. A candidate change invalidates current
review artifacts; replace them during the required fresh dual rereview, or, after
a Nit-only correction, the consolidated ones only.

Complete when current artifacts, acceptance criteria, and final verification all
match one exact candidate with ready Ship Readiness, the final-head artifacts are
in `{ISSUE_STATE_DIR}` (`pr-self-review`'s state-directory rule), and
`pr-self-review/scripts/check_self_review.py --state-dir {ISSUE_STATE_DIR}
--worktree {worktree} --base {base_sha}` exits 0.

### 3. Present outcome without a redundant approval

Report the headline, all Critical/Major findings, Minor/Nit counts, review-dimension
selection, Ponytail status, acceptance result, verification, and artifact paths.

If the session began with an imperative work command and authority has not
changed, continue directly to publication through `ship`; do not ask again to
push or create the reviewable PR. If publication was not authorized, present one
short publication question and stop.

For a private cross-repository issue, derive a public-safe
`publication-summary.md` and mechanically verify it contains none of the private
issue URL, host, repository, title, vault path, or state-directory path.

Complete when the publication boundary is explicit and non-duplicative.

## Phase 5 — Publish, final-review, and close resources

Load `ship` in `issue-work-authorized` mode; pass the recorded imperative-work
authority and `labels_authorized: false`. Use the current review summary and
repository template. Push the exact reviewed branch, create or update one
reviewable PR, synchronize title/body, skip labels, and read back URL, base,
head, SHA, state, and intended closing syntax. On shared, work, or public
repositories, do not merge; on Bryan's private Forgejo repositories (`bryan/*`),
proceed directly to `manual-merge` and closeout once independent review and
required checks pass (unless the PR is explicitly held).

For Bryan's authorized SGG implementation handoff, use its recorded complete
delivery authority rather than demanding an exact `work <URL>` command token.
Publish one draft PR under `ship`; draft publication is part of that established
handoff workflow unless Bryan explicitly withheld it.

After verifying the draft PR, settle the final review on the published head:

- **Unchanged since Phase 4:** when the PR's read-back head SHA equals the
  `head_sha` that passed dual-session `pr-self-review` in Phase 4, nothing was
  committed or rebased during publication, and a rerun of
  `check_self_review.py --state-dir {ISSUE_STATE_DIR} --worktree {worktree}
  --base {base_sha}` on that head still exits 0 (it recomputes `diff_sha256`
  and the identity in `review-opus.md` and `review-neon.md`), that passing dual
  review is the final review. Record the PR head, the matching `diff_sha256`,
  and the verifier output in `progress.md`.
- **Otherwise:** when the head changed, publication rewrote it, or the Phase 4
  review was not dual-session on that exact head, the orchestrator runs final
  `pr-self-review` in `pr-url` mode: it reads the `pr-self-review` skill file
  (`SKILL.md`) in full and follows it, which dispatches two fresh cold
  reviewers on the published head. Supply only the inputs that skill asks for:
  the exact PR/base/head/diff identity, accepted outcomes, existing
  verification artifacts, and consumed global correction count. The
  orchestrator never writes its own review brief in place of the skill or the
  blind review prompt. The reviewers' authority is read-only review, not edits
  or live GitHub review submission. Use existing verified full-test-run evidence
  instead of rerunning it unnecessarily. Capacity/transport failure is an
  incomplete final gate: report the blocker, never silently substitute another
  provider or one reviewer, or declare the delivery complete.

The orchestrator reads and validates the final artifacts. Route only concrete in-scope blockers
through the remaining bounded correction allowance; a candidate change requires
a fresh exact-candidate dual review, verification, and PR-body synchronization. Preserve
draft state. Close each reviewer pane promptly after its report is admitted, remove
both review worktrees, and verify resource absence. Verify hosted checks for the current head;
report pending/failed checks honestly rather than labeling them green.

After readback, close the visible implementation pane (the Rex reference's
close steps) as soon as it has no concrete next turn. Publication, merge, and live
verification do not justify retaining it. Clean disposable worktrees/branches
only when repository policy permits and unrelated work is safe.

Send the terminal-completion notification from
`references/matrix-attention-notifications.md` when that workflow was armed.

Complete when the draft PR is remotely verifiable, the candidate SHA matches,
the final dual-session review of that head is passed (verified unchanged or rerun) and each finding has a resolution,
`check_self_review.py` exits 0 against the final review's state directory on the PR's
current head, current verification is accurately recorded, and handoff-owned
resources are closed. Only then is the PR reported to Bryan as ready to look at,
with the verifier's readiness line.
Update and synchronize the canonical vault status/index/handoff at that boundary.

### Continue after readiness authorization

A draft-delivery boundary does not erase Bryan's later instruction to move to
human review. After the required final review is accepted, a contextual directive
such as "if this is ready for review, you know what's next" authorizes marking
that PR ready, requesting the established human reviewer, and preparing the Slack
review-request draft. Do not demand a command token or make him repeat those
steps. A question asking whether it is ready, without that directive, is still a
question rather than mutation authority.

Before acting, read back the exact live head, base, draft state and hosted checks
and compare them with accepted review evidence. Reuse completed review and full
verification when the candidate is unchanged; new evidence or candidate drift,
not the transition itself, determines whether review must be refreshed. Resolve
the human reviewer from current project routing and recent review activity, not a
hardcoded roster. Perform and verify the ready transition and review request,
then save/synchronize and show the complete PR-first Slack draft using
`voice-bryan`. Slack posting, live review submission, merge and release remain
separate permissions. An interruption pauses execution; report which actions
actually occurred rather than treating a successful preflight as completion.

## Compact efficiency record

At terminal completion, write one machine-readable JSON object to
`{ISSUE_STATE_DIR}/efficiency.json` and summarize the same totals in
`progress.md`:

```json
{
  "task_shape": "single-loop | substantial",
  "exploration_children": 0,
  "claude_prompts": 0,
  "correction_passes": 0,
  "review_invocations": 2,
  "targeted_risk_reviews": 0,
  "provider_capacity_start": null,
  "provider_capacity_end": null,
  "blocking_findings_after_initial_review": 0,
  "elapsed_to_reviewable_pr_seconds": 0,
  "quota_interruptions": 0,
  "completed_at": "ISO-8601 UTC timestamp"
}
```

Counts are factual totals, not estimates. Capacity values come from the helper;
leave them null when no Claude subscription was used or the end probe was unavailable. Do
not store prompts, transcripts, credentials, or private issue content in this
record.

For the first five terminal runs after this workflow change, atomically upsert
the record into one cross-repository aggregation file for the current user:

```text
${XDG_STATE_HOME:-$HOME/.local/state}/issue-work/issue-work-efficiency-pilot.json
```

Use the deterministic helper; it hashes the canonical issue URL instead of
storing it, assigns stable sequence numbers `1` through `5` under an OS file
lock, rejects a sixth issue, and preserves later observations when a run record
is refreshed:

```sh
PILOT_ROOT="${XDG_STATE_HOME:-$HOME/.local/state}/issue-work"
mkdir -p "$PILOT_ROOT"
chmod 700 "$PILOT_ROOT"
python3 dot-agents/skills/issue-work/scripts/record_efficiency.py record \
  --pilot "$PILOT_ROOT/issue-work-efficiency-pilot.json" \
  --issue-url "$ISSUE_URL" \
  --record-file "$ISSUE_STATE_DIR/efficiency.json"
```

`quota_interruptions` counts provider-capacity failures that prevented an
otherwise eligible background agent turn. (`claude_prompts` and `exploration_children` keep their names for the
recorded history; they count background agent prompts and exploration background agents.) `escaped_critical_major` is owned by the
aggregator and starts empty. If later PR feedback, CI, merge preparation, or
live verification proves an escaped Critical/Major defect, the issue-work owner
must run `record-escape` with the severity, evidence reference, and assessment
time. Seven days after that record's `completed_at`, the same owner runs
`assess` even when no escape was found; an earlier merge/close does not shorten
the window. Do not record a zero until that assessment happens.

After five records are present, run `report`. The pilot is evaluation-ready only
when all five have `escaped_assessed_at`; until then, report escaped-defect data
as pending rather than zero.

Compare time to reviewable PR, background agent prompts, review invocations, quota
interruptions, and later escaped Critical/Major findings. Improvement means
fewer turns and shorter delivery with no increase in escaped blockers; do not
optimize for low counts by weakening a gate.

**A decision Bryan makes is work to finish, not a new question.** When his answer settles how something must behave
and the code doesn't match it yet, record the decision and start the change in the same turn, through the full delivery
(background agent, full test run, final review, merge, redeploy). Don't ask whether to do it now or save it for a later slice. Do the
complete work. (Bryan, 2026-11-05: after he ruled that bot approvals stay, the orchestrator asked whether to start the
code change. "We should be doing the complete work, not saving small pieces for later.")

**An approved plan plus "proceed" authorizes every step in it.** A task the
plan lists (creating a hold branch, opening a staging PR, a tracked follow-up)
is not a separate permission just because it touches GitHub; do it and read it
back. Likewise a rule stated in the draft the plan builds against is
implementation authority, even when Bryan says not to treat the draft as
settled: build to it, record the open point in the plan and PR body, and move
on. Ask only for a decision the plan and its authorities leave open, or a real
safety gate. (Bryan, 2026-11-09, #1387: the hold branch sat in Task 0 of an
approved plan and was still held for a "go"; a Served/OkT choice the ADR draft
already made was asked as a planning question.)

**A blocked tool call blocks that call, not the workstream.** When an approval gate refuses or times out on one command,
don't retry it or reach the same result another way, but keep doing every authorized step that doesn't need it. Never
turn it into a question that reconfirms work the run already covers: a defect found in verification is fixed in the same workstream
under the same authority. Mention the blocked call in the next report. (Bryan, 2026-11-03: a timed-out read of a
replay log became an hour-long "go?" card for an obvious in-scope fix the diagnosis didn't even need.)

## Hard stops

Stop when:

- issue, plan, repository, worktree, or candidate identity is ambiguous;
- a material decision remains open for the operation being attempted (continue
  independently authorized gates that do not depend on that decision);
- selected provider capacity is exhausted or unverifiable;
- another turn targets the same background agent's session and holds its lease;
- a visible background-agent identity is missing or mismatched;
- a plan, architecture, or scope defect is being presented as another correction;
- correction allowance is exhausted with a blocker;
- acceptance authority is unreadable or unswept;
- exact review artifacts are missing or stale;
- final verification is red; or
- remote publication readback differs from the reviewed candidate.

Never convert a hard stop into a silent provider switch, extra approval loop,
weaker review, or fabricated completion claim.

## Common Pitfalls

1. Spawning exploration because the phase exists rather than because a question
   exists.
2. Letting the legacy single-loop router default override Bryan's standing Pi implementation role.
3. Treating independent background agent issue sessions as a global concurrency conflict.
4. Reviewing in the orchestrator's own context, launching one cold reviewer
   instead of two, or rerunning the dual review on a published head that
   `check_self_review.py` already proves unchanged.
4b. Testing only the package you edited. Before the full test run, read the `on.pull_request.paths` of every
   workflow in `.github/workflows/` and run the local equivalent of each one the diff triggers; a
   sibling package's tests can hard-code the current contract (the Python SDK's
   `test_core_baseline_is_v0_5` fails the moment any `openapi.0.6.x.yaml` exists). Otherwise the
   first PR into a hold branch arrives with an undisclosed red check and the body misstates CI.
   (Bryan's #1399, 2026-11-09: both local test runs ran core, website regen and quickstarts; the
   fresh final reviewer found the Python SDK failure on GitHub.)
5. Running full CI after every correction. The full test run happens **once per PR**, on the final reviewed head, right
   before merge (Bryan, 2026-11-07: "it was always supposed to be just one gate run at the end"; a full test run takes 20+
   minutes). Don't start it on the first changes beside the final review, or again after each correction: the
   review and corrections use the background agent's targeted checks, and the assignment's checks must already include every
   suite the change can break (for SGG grant builders, `packages/foundation/test`), so the one full test run rarely fails.
   On #243 slice 3 the orchestrator ran 11 full test runs for 4 PRs. For a small PR in durable-pi-workspace (Bryan,
   2026-11-07): one review, Minor findings recorded in the PR body rather than corrected in another round, a
   correction only for a real blocker, then the one full test run. durable-pi-workspace has no CI (removed 2026-11-17): run the
   test files the change touches and say in the PR what ran; the full suite runs only when Bryan asks for it.
6. Asking for plan or PR permission already carried by an imperative work command.
7. Treating a background agent report or green focused test as final acceptance.
8. Keeping panes open through publication or merge.
9. Merging a PR that makes the live service's current config invalid (a newly
   required field, a now-refused key) before its live config change is ready.
   Anything that rebuilds the deployment from main then breaks a running
   service. State the merge order in the PR body and merge it together with, and
   immediately before, the uptake that changes the config.
10. Running a stacked follow-up PR in the first PR's worktree. Background agent identity
    is bound to worktree and branch, so stack the next PR on its own branch and
    worktree (`wt switch --create <next> --base <first-branch>`) with a fresh
    background agent, and close the first background agent once its corrections are spent. Carry the
    first PR's remaining final-review Minors into the stacked PR's correction
    when the first has none left.
11. Running the tests in a worktree whose `node_modules` predates the lockfile. A checkout
    installed before new workspace packages lacks their tools, and the typecheck
    fails with "command not found". Run `npm ci` from the unchanged lockfile in
    the worktree first, and confirm the lockfile didn't change. Remove its
    `dist/` too before a full test run: a new worktree can arrive with another
    checkout's ignored build output, and a compiled test whose source no longer
    exists fails the run.
12. Merging main into a branch stacked on a squash-merged PR. It conflicts on
    every file that PR added; follow `coding-agent-handoff-supervision`'s
    "stacked branch after its base PR is squash-merged" rule. Merge the stack in
    dependency order, and merge a reviewed stacked PR's main-integration before
    its full test run so the run judges what lands.
13. Leaving a background agent's whole-slice contract shapes implicit when later PRs build
    on it in parallel. Have the first PR's completion report list the config, record and
    API shapes, and point the parallel assignments at that list; any change to a
    shape is then additive and named in the later completion report.

## Verification Checklist

- [ ] Canonical issue and implementation repositories freshly verified
- [ ] One plan source is current and decision-complete
- [ ] Imperative/advisory authority recorded exactly
- [ ] Exploration count follows unresolved questions, including zero
- [ ] Task shape and router output preserved
- [ ] A Pi background agent authored implementation, fixtures and tooling repairs unless Bryan explicitly selected otherwise
- [ ] At most one turn targeted each background agent's session; independent sessions may overlap
- [ ] Background agent identity remained complete and unchanged
- [ ] Orchestrator inspected actual bytes and ran targeted checks
- [ ] Repository planning closeout completed
- [ ] Two fresh cold blind reviewers (Claude Opus 5.5, Gemini 4 Neon) reviewed each candidate (or the cold-reviewed head before a Nit-only correction, `pr-self-review` §6), and the orchestrator verified their leads and swept AC
- [ ] Corrections stayed within the five-pass bound
- [ ] Targeted Risk deepening ran only when required
- [ ] Full verification ran once on the stable candidate
- [ ] Review artifacts match exact candidate identity: `check_self_review.py` exited 0 before `ship` and again after the final review
- [ ] Reviewable PR pushed and read back without a redundant approval
- [ ] SGG closeout shows the published head passed dual-session review (verified unchanged or rerun in `pr-url` mode), with the orchestrator's resolution of each finding
- [ ] No merge or unapproved issue/deployment mutation occurred
- [ ] Background agent pane and watch were released
- [ ] Private-repo issues worked are closed, or wait only on a named person's review or action
- [ ] Compact efficiency record contains factual totals

## References

- [Issue fetch](references/fetch-issue.md)
- [Repository resolution](references/repo-resolution.md)
- [Matrix attention notifications](references/matrix-attention-notifications.md)
- [`issue-plan` handoff contract](../issue-plan/references/handoff-contract.md)