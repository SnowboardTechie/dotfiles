# Review contract

The review semantics `pr-self-review` §4, `teammate-pr-review` and
`pre-review-cleanup` run, and that `ship`, `dual-pr-review` and the Claude
dimension-reviewer agents point to.

Every review is a two-session review. The orchestrator (the session Bryan talks
to) never reviews alone: it freezes one exact candidate, selects dimensions once,
and dispatches two separate, fresh, cold sessions through `pr-self-review`'s
`scripts/dual_review_runner.py` with
[`blind-review-prompt.md`](blind-review-prompt.md), one per reviewer role in
[`dot-agents/agent-config.json`](../../../agent-config.json) `roles.reviewers`,
the single source of truth for their harness, surface, model and thinking:

- `opus`: today `pi`, `claude-code/claude-opus-5-5` at `high` thinking; and
- `neon`: today `agy`, `gemini-4-neon-high` at `high` thinking.

Each runs on the `surface` that config gives it: `rex` is a visible pane,
watched like any background agent; `headless` (or `--headless`) is unattended,
with no pane and no watch, and its launch runs in the background.

Each cold reviewer reviews the candidate through distinct dimensions without
paying for a separate model invocation per dimension: it reads the diff and
authorities once, then evaluates Standards, Spec, conditional Risk, and Ponytail
in order. Its report stays one file per reviewer; the orchestrator consolidates
both into separate per-dimension artifacts so each dimension remains visible.

`pr-self-review` owns finding validation, correction routing, and the bounded
loop. This contract owns review semantics.

Provenance: moved here on 2026-11-16 from the retired local `code-review`
skill, which was adapted from Matt Pocock's `code-review`. Matt Pocock's own
`code-review` now carries that name; its pin is in
[`dot-agents/skill-sources/mattpocock-skills.json`](../../../skill-sources/mattpocock-skills.json).
The Ponytail pass is adapted from the Ponytail plugin; its record is
[`dot-agents/skill-sources/ponytail.json`](../../../skill-sources/ponytail.json).

## When it applies

Use for branch, PR, or pre-publication review after the candidate is stable,
and for every rereview after a correction.

Neither cold reviewer carries any context from the orchestrator's conversation:
no implementation recipes (`plan.md`, `impl-prompt.md`, correction briefs), no
prior review rounds, not the other reviewer's report or pane, and no SGG
pre-review draft. Each gets only the frozen candidate identity, the selected
dimensions, outcome-only governing authorities (the issue or PR description,
repository instructions, outcome-level acceptance criteria), its own clean
Worktrunk worktree at `head_sha` (never the candidate worktree, never shared
with the other reviewer), and its report path. An implementation background
agent's self-review is never acceptance.

No silent downgrade: when Rex, Pi, either model route, or Claude capacity
(`claude-usage.sh --check-capacity`, 75% 5-hour / 90% weekly; Opus only) fails,
stop and report the blocker. Never fall back to a single-session review, a
review written by the orchestrator, or another provider.

## 1. Freeze the candidate

Resolve and record:

- `base_sha`;
- `head_sha`;
- `merge_base_sha`;
- `diff_sha256` from `git diff --binary -M -C --find-copies-harder`;
- `expected_head_branch`; and
- an empty `git status --porcelain --untracked-files=all` result.

Use three-dot diff semantics. A symbolic ref is discovery input, not identity.
Reject an empty diff, detached branch, command failure, or dirty worktree before
review. Recompute the same identity immediately before writing artifacts.

## 2. Select dimensions deterministically

Standards and Spec always run. Use `pr-self-review`'s
`scripts/select_review_dimensions.py` with both authoritative inputs. Resolve it from
the `pr-self-review` skill directory (`../scripts/` from this file), not the
current repository, so it works from any checkout:

```sh
git diff --name-status -z -M -C --find-copies-harder \
  "$base_sha...$head_sha" -- > "$name_status_file"
git diff -M -C --find-copies-harder \
  "$base_sha...$head_sha" -- > "$unified_diff_file"
python3 <pr-self-review-skill-dir>/scripts/select_review_dimensions.py \
  --repo "$OWNER_REPO" \
  --name-status-from "$name_status_file" \
  --diff-from "$unified_diff_file" --json
```

Name-status owns path identity, including rename/copy sources and binary
deletions. The unified diff owns content signals. Malformed or missing input
fails closed. Risk runs for authentication, credentials, private data, untrusted
input, process execution, network, filesystem, persistence, migrations, queues,
retries, concurrency, deployment, publication, agent permissions, memory, or
cryptography. Risk always runs for CairnOS.

Correctness / Integration / Tests remains an optional caller-selected dimension
for a dedicated behavior trace. It is not automatically added to
`pr-self-review`.

## 3. Read authorities once

Read the complete diff, commit list, repository instructions, neighboring code,
and the approved issue/plan/spec. Trace consumers for changed behavior. Read the
diff a second time for omissions and surprising scope.

Do not build broad related-issue or vault-topic caches during ordinary review.
Follow an explicitly linked issue, ADR, note, or spec when it is necessary to
validate intent; otherwise keep review on the candidate's governing authority.

## 4. Run one integrated review

Each cold reviewer runs one integrated review of the selected dimensions. It
keeps the reasoning sections separate, executes Ponytail last, and writes one
report: `review-opus.md` or `review-neon.md`, with a section per dimension and a
concise integrated finding list.

The orchestrator then consolidates the two reports (`pr-self-review` §4) into:

- `review-standards.md`;
- `review-spec.md`;
- `review-risk.md` only when selected;
- `review-ponytail.md`; and
- a deduplicated finding ledger, `consolidated-audit.md`, recording each lead's
  provenance (`both`, `opus-only`, `neon-only`) and resolution.

Each artifact records YAML frontmatter with `base_sha`, `head_sha`, `merge_base_sha`,
`diff_sha256`, `expected_head_branch`, `confidence`, and `reviewed_paths`
listing **every changed path** from `git diff --name-only` across the three-dot
diff. Findings use real `file:line`, severity, observed behavior, consequence,
and smallest correction.

Do not duplicate CI findings. Do not merge dimensions into a majority verdict.
The two reports are leads, never votes: agreement raises the cost of a potential
defect, not confidence in its cause, and a lead only one reviewer raised is
verified, not discounted. The orchestrator re-reads the cited lines and runs the
smallest discriminating check for every contested, unique, or runtime-claiming
lead before adopting it. Provenance stays in the private audit, never in a
publishable comment.

### Standards

Report documented rule violations and concrete maintainability/test-quality
defects. Repository rules override generic heuristics. Skip formatting, import
order, and type/lint errors already enforced by tooling.

Use these smell prompts only when evidenced: mysterious name, duplicated code,
feature envy, data clump, primitive obsession, repeated switch, shotgun surgery,
divergent change, speculative generality, message chain, middle man, refused
bequest, excess test sensitivity, and an interface wider than its callers earn.

### Spec

Report requirements that are missing, partial, wrong, unrequested, outside the
approved scope, or contrary to an accepted decision. Quote the authority. An
empty Spec report is not proof that every acceptance criterion is met;
`pr-self-review` performs the independent sweep.

### Correctness / Integration / Tests (optional)

Trace callers, consumers, serialization/storage, errors, and tests. Report
integration drift, state/concurrency bugs, missing wiring, or tests that cannot
distinguish changed behavior from retained behavior. Do not duplicate another
dimension's finding.

### Risk (conditional)

Report concrete exploitable or operationally dangerous behavior. Name the actor,
path, and consequence. Do not emit generic hardening advice without a path in the
candidate.

### Ponytail, the simplicity review (mandatory, last)

Ponytail checks the candidate for over-engineering: code, config, comments, or
added/edited docs that could be deleted or made smaller. It is named after the
Ponytail plugin ([record](../../../skill-sources/ponytail.json)); "simplicity
review" is another name for this pass.

Review over-engineering only. Inspect **every path** from `git diff --name-only`
(including workflows, manifests, configs, scripts, comments, and markdown) and
walk from largest deletion to smallest simplification: `delete`, `yagni`,
`reuse` (a helper or canonical doc already in the repository; name its path),
`stdlib`, `native`, then `shrink`. Show the smaller replacement across:

- **Code & scripts:** unused helpers, unreferenced manifest scripts (`yagni`),
  or re-implementations of repo helpers (`reuse`) or standard library APIs
  (`stdlib`).
- **Config overrides:** narrow linter/tool overrides added only to permit a
  pattern an already-imported stdlib API avoids (`delete`/`stdlib`).
- **Comments:** comments that narrate *what* obvious code does instead of *why*
  (`delete`; keep comments explaining a non-obvious constraint or boundary), and
  tangled, run-on, or redundant comments (`shrink`).
- **Docs & checklists:** duplicated instructions or checklist items that restate
  a linked canonical doc (`delete`/`reuse`), unreconciled parallel bullets, and
  bloated prose (`shrink`).

Before reporting a cut, re-read the lines and confirm it: the code really is
unused, the helper or canonical doc really exists. Never invent deletions to
look useful. Write `Lean already. Ship.` in the Summary ONLY after accounting
for every changed path.

Never propose cutting validation at a trust boundary, error handling that
prevents data loss, security measures, or accessibility. One small test or
assert-based self-check for non-trivial logic is not bloat. A shortcut marked
with a `shortcut:` (or older `ponytail:`) comment that names its limit is a
decision, not a finding, unless the expected load already crosses it.

Ponytail reads the spec for outcomes, not for form. Ignore task-by-task
implementation recipes when judging complexity: when a spec or plan line names a
form rather than a behavior (a comment, a doc paragraph, a script, a config
override, a wrapper, a helper, a file), that form is a candidate like any
other line of the diff: if Ponytail would cut it, report the cut and mark the
spec line over-specified. A spec that asked for the form is a finding against
the spec, not a reason to pass.

Ponytail does not report correctness, security, spec conformance, coverage, or
formatting. Long, defensive, or unfamiliar code is not automatically
over-engineered.

## 5. Targeted Risk deepening

After the orchestrator has resolved both cold reviewers' findings and stabilized
the candidate, add one targeted Risk reviewer for security, persistence,
migration, protocol, concurrency, public-contract, or deployment changes. Give it
only the exact candidate, governing authority, and implicated boundary.

This targeted reviewer is an exception, not a third generic review. If it finds
a valid blocker and the candidate changes, its artifact is stale; rerun one
targeted Risk reviewer against the corrected identity, inside the fresh dual
rereview the correction already requires. Do not multiply it per dimension.

## 6. Severity

- Critical: production breakage, data exposure/corruption, or direct user harm.
- Major: real blocking defect or meaningful operational risk.
- Minor: non-blocking quality issue worth addressing.
- Nit: optional wording, naming, or local simplification.

### Finding bar

Zero findings is a valid successful review. Report only concrete defects: the
candidate violates an authority or causes an observable failure or risk, the
consequence matters, and the proposed correction materially improves the
candidate. Do not turn an acknowledged limitation, accepted trade-off,
purely stylistic word-choice preference (distinct from what-narrating,
tangled/run-on, or duplicated comments and docs, which Ponytail covers), or
ungrounded improvement opportunity into a finding merely to produce a comment. Drop an inline whose fix already arrives through a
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

## Common Pitfalls

1. Spending one model invocation per dimension inside a cold reviewer.
2. Reviewing before the orchestrator has stabilized the candidate.
2b. Giving a cold reviewer the plan, implementation prompt, a correction brief,
    a prior round, the other reviewer's output, or a pre-review draft.
2c. Falling back to one reviewer, or switching provider, when a route fails.
3. Treating conventional green tests as adversarial boundary coverage.
4. Treating reviewer convergence as independent proof.
5. Letting Ponytail smuggle in correctness or security findings.
6. Re-running every dimension when only a final targeted Risk boundary remains.
7. Passing a form (comment, doc paragraph, wrapper) because the spec named it.
8. Measuring a whole slice against the approved plan instead of the issue's
   acceptance criteria. When the issue owner has already declared one side
   done and that side's production code is unchanged, its added tests and docs
   are a Ponytail `yagni` candidate as a unit, not file by file (PR 1308: TS
   tests and README after #1290 had landed the TS side; dropped, 2026-10-14).

## Verification Checklist

- [ ] Exact candidate and clean branch frozen
- [ ] Standards and Spec selected; Risk classifier recorded
- [ ] Two fresh cold sessions (`opus` and `neon`, as `agent-config.json`
      configures them) ran via `dual_review_runner.py`, each in its own clean
      worktree at `head_sha`
- [ ] Neither reviewer saw orchestrator context, recipes, prior rounds, the
      other reviewer, or a pre-review draft
- [ ] Each reviewer read the diff and authorities once in one review context
- [ ] Consolidated per-dimension artifacts preserve dimension visibility, and
      every unique or contested lead was verified with its provenance recorded
- [ ] No route failure was silently downgraded
- [ ] Ponytail ran last and stayed narrow
- [ ] Spec lines that name a form were judged by Ponytail, not exempted
- [ ] Acceptance criteria were swept independently
- [ ] Targeted Risk reviewer used only for a qualifying boundary
- [ ] Every reported finding passed the finding bar
- [ ] Every challenged finding was defended with evidence or withdrawn
- [ ] Every blocking finding was independently validated
- [ ] Artifacts still match the candidate at resolution
