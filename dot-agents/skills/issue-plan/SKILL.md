---
name: issue-plan
description: Plan an existing issue into a vault-backed handoff.
version: 1.0.0
author: Bryan Thompson
license: MIT
---

# Issue Plan

## Overview

Turn an existing GitHub or Forgejo issue into an approved, durable implementation
plan before implementation starts. The workflow grounds itself in the current
issue, codebase, and the workspace's vault; deliberates unresolved decisions with the
user; invokes the appropriate design skills; and saves one canonical plan note
that `issue-work` can consume later.

Planning is read-only with respect to tracked code and the working tree. An
authenticated issue read and `git fetch` of the default branch are allowed so
the plan is grounded in the current remote base. While planning is unapproved,
do not create a worktree, edit project files, commit code, post issue comments,
or begin implementation—vault writes and the vault's own commit/push discipline
are the only content mutations. Once the user approves the plan **and**
authorizes immediate execution, transition directly into `issue-work` without
asking a second confirmation.

## When to Use

Use when the user:

- Has an issue that is known work but is not ready to implement yet.
- Wants to discuss implementation details before running `issue-work`.
- Asks to prepare, pre-plan, design, or flesh out an existing issue.
- Wants the resulting implementation context saved in the workspace's
  vault.

Do not use for a rough idea that is not yet an issue; use `issue-create`. Do not
use when the user wants implementation to begin now; use `issue-work`, whose
plan-source check will either accept an approved vault plan, accept a sufficiently
clear issue as planning authority, or stop.

## Inputs

Accept the same issue identifiers as `issue-work`:

- GitHub or Forgejo issue URL.
- GitHub shorthand `{owner}/{repo}#{N}`.
- A directly named issue plus an unambiguous current repository.

This workflow plans issues, not pull-request reviews. If the identifier resolves
to a PR, route to the appropriate review workflow instead.

## Phase 1: Resolve and Ground

### 1. Resolve the issue, the issue repository, and the implementation repository

Use `issue-work`'s source detection, issue-fetch, and repository-resolution
references. Fetch the current issue body, `updatedAt`/`updated_at`, every comment
with its stable ID and update timestamp, labels, linked references one level
deep, and acceptance criteria. Compute the canonical comment checkpoint defined
in the issue-fetch reference.

Resolve the issue repository's local primary checkout first. It owns issue identity,
workspace instructions, vault discovery, and planning state. Then determine the
implementation repository: default it to the issue repository, or use a
different repository only when the user or existing project authority names it
explicitly. Resolve that clone independently and verify its origin hostname plus
owner/repository; never infer a cross-repository binding from directory layout,
similar names, or equal content.

Resolve the implementation forge's actual default branch. Fetch that branch,
bind `origin/{default}` (or the forge-equivalent remote ref) as the planning base,
and record its full commit SHA. Do not switch branches or create a worktree.
Inspect implementation content against that fetched base; a dirty or stale local
checkout is not provenance. Also check `git worktree list` and open PRs on the
implementation repository so active in-flight work this issue should build on or
coordinate with is visible before designing.

If default-branch resolution or fetch fails, stop and surface the authentication
or remote error. Never fall back to a stale local ref.

**Complete when:** the canonical issue URL, issue update timestamp, comment
checkpoint, issue repository and primary checkout, implementation forge, repository and primary checkout,
implementation default branch, and fetched base revision are known.

### 2. Resolve the workspace's vault

Load `vault-pkm`; it owns vault discovery, local instructions, topology,
frontmatter, linking, and synchronization. Resolve in this order:

1. A vault path explicitly named by the issue repository's instructions.
2. `{ISSUE_PRIMARY_CHECKOUT}/vault` when it is a directory or symlink.
3. For same-repository work only, a path named by implementation instructions,
   `{IMPLEMENTATION_PRIMARY_CHECKOUT}/vault`, or
   `~/code/notes/{implementation-repo}` when it clearly belongs to the project.

Cross-repository canonical plans must be discoverable from the issue repository through step 1 or
2. Do not place their sole canonical handoff in an implementation-only vault:
`issue-work` cannot know the implementation identity until it finds that handoff.

Do not silently fall back to `~/second-brain` for project implementation plans.
If no vault can be resolved for the workspace, stop and ask where this project's durable
notes belong.

Run `vault-pkm` Steps 1–2 against the resolved `{VAULT_ROOT}` (reading its
`AGENTS.md`, `INDEX.md`, `status.md` when present, relevant MOC, standing
architecture/boundary decisions in `{VAULT_ROOT}/decisions/`, and active plans
via `rg -l '^status:\s*active' {VAULT_ROOT}`), plus existing notes matching the
issue URL, number, title terms, and likely synonyms. Do not rely on a narrow
keyword grep alone: standing decisions and active sibling plans govern where
work lands even when they never mention this issue's title.

**Complete when:** one concrete vault root and one existing or proposed canonical
note location are known, with local rules, governing decisions, and active sibling plans loaded.

### 3. Inspect the implementation surface read-only

Read implementation-repository instructions, manifests, relevant files, nearby
patterns, tests, and repository-owned specs/ADRs. Follow explicit sibling-repo
dependencies declared in manifests (`repos.tsv`, `package.json`, `Cargo.toml`,
`flake.nix`)—and check the relevant forge repo list when org-level prior art may
exist—so reusable primitives in Bryan's existing repos are adopted instead of
rebuilt. Trace named symbols to their definitions and usages. Use one or two
bounded exploration background agents when the issue spans distinct areas; they
return findings only and must not write to the repository or vault. On Pi, each
is a visible Pi background agent in a Rex pane (`coding-agent-handoff-supervision`),
a headless read-only `pi -p --no-session --tools read,grep,find,ls` run that
returns findings only, or do the exploration inline.

Do not invent exact file paths or APIs. External research is conditional: use
primary documentation only when the issue depends on an API or library that the
repository does not already establish.

**Complete when:** affected surfaces, reusable patterns and sibling-repo
primitives, tests, coupling, and source-backed constraints are mapped well
enough to identify the real decisions.

## Phase 2: Deliberate with the Right Skills

Classify the remaining work before drafting. Load every applicable skill; these
are composable, not mutually exclusive:

| Planning need | Required skill and role |
|---|---|
| Vault discovery, note shape, links, synchronization | `vault-pkm` throughout |
| Consumer/plugin-author-facing SGG or CommonGrants surface | `dx-target` before task planning; its chosen target is an acceptance oracle |
| A load-bearing architectural choice is still open | `grilling` (below); `adr-and-spec-coach` only when Bryan asks for it |
| The effort plainly exceeds one planning session | Stop and offer `wayfinder`; a map is a separate effort, not a phase of this one |
| A formal ADR/spec must conform to an established conventions index | `conforming-tech-specs` after decisions are settled |
| Pure decision logic whose rules must never break (lifecycles, approvals, ledgers, deduplication, retry ceilings) | `proven-cores`: weigh a Bend proven core as one option, never a default |
| The design rests on an unproven claim about code across a boundary ("X already handles Y", "nothing else reads this") | `black-box-verification` → its change-impact reference: prove the one or two load-bearing facts read-only; plan any execution-level check as a verification step |
| Concrete implementation sequence, files, and checks | `plan` after design decisions are settled |

Harness mapping is explicit:

| Capability | Pi | Antigravity / Claude / OpenCode |
|---|---|---|
| Generic task-plan authoring | draft directly to the Phase 3 contract | draft directly to the Phase 3 contract (or `/plan` in Antigravity) |
| DX target exploration | installed `dx-target` | use `dx-target` when installed; otherwise hand the session to Pi or Claude Code |
| Decision coaching | `adr-and-spec-coach` (or Antigravity `/grill-me`) | Antigravity `/grill-me` or `adr-and-spec-coach` |
| Spec conformance | `conforming-tech-specs` from `~/.agents/skills` | `conforming-tech-specs` from `~/.agents/skills` |

Do not silently replace a missing specialized workflow with generic drafting.

**Decision coaching.** Use `adr-and-spec-coach` (or `/grill-me` in Antigravity).
Record which method was used in the plan's frontmatter.

A skill's narrower applicability still governs. Do not force `dx-target` onto an
internal bug fix or `conforming-tech-specs` onto a trivial change.

Build a ranked agenda of unresolved decisions. For each load-bearing decision,
use the owning skill's interaction contract and ask **one standalone decision per
turn** in dependency order:

- Keep options self-contained with zero conditional sub-clauses (`if`/`unless`)
  or nested open questions inside an option.
- State why the recommended option wins alongside the strongest concrete case (if
  any) for each alternative. If an alternative has no real benefit, state the
  choice directly as a settled default with its reason instead of manufacturing
  a two-sided question.
- Never hide unresolved choices inside a polished plan, and when Bryan pushes
  back on question framing, fix the framing instead of dumping a full draft plan
  built on unconfirmed assumptions. Cheap, established defaults may be stated and
  confirmed briefly.

If the issue and prior decisions already settle everything important, skip
manufactured Q&A and proceed to drafting. When Bryan accepts a surfaced trade-off
or relaxes a criterion, record that exact decision and resume the already
assigned planning work in the same turn; recording the clarification is not the
deliverable. Do not end with another invitation to continue or a choice of
coaching method when the actual decision is already settled. Before stopping,
verify that the complete draft is presented for its real approval boundary, or
name the specific unresolved material decision that prevents it.

Before asking a behavior question or recommending `"no guard"` / `"no new check"`,
check both what the issue's outcome/acceptance criteria, canonical contract, or
explicitly named reference implementation already answer **and** what invariants
sibling workflows or packages in the repository already enforce (an omission in
older issue ACs is not a reason to skip checking sibling guards). An alignment
requirement is not permission to offer retention of the incompatible behavior as
an equally open option; derive the required behavior and explain compatibility
impact. Ask only when authoritative sources conflict or leave a material choice.

Separate product decisions from engineering discovery before presenting a plan
as handoff-ready. Resolve cheap mechanism feasibility, suspected helper defects,
and concrete consumer-harness commands during planning through bounded read-only
inspection or scratch/in-memory spikes. Do not bury these as "if needed", "choose
a command", or "verify feasibility" implementation tasks and then ask Bryan to
settle them. Record what the spike actually established and leave full candidate
verification to implementation. Classify each apparent open question before
requesting plan approval.

**Complete when:** every load-bearing decision is either user-settled or explicitly
recorded as an implementation blocker. A blocker stops the workflow; it may not
be deferred into an "approved" plan.

## Recommendation and Dependency Checks

When Bryan asks why an order, design, or dependency is recommended, answer the question before editing the plan. A curiosity question is not approval of a different order. Change a recommendation only after naming the new evidence, changed constraint, explicit preference, or error in its original reasoning; distinguish the corrected fact from any newly proposed choice.

For multi-issue sequencing, classify each edge before drawing the review stack:

- **Implementation prerequisite:** the child needs a model, API, or behavior supplied by the parent. Cite the inspected symbol, contract, or acceptance criterion.
- **Integration coordination:** independently buildable changes need a combined regression check. Record the joining point without making every branch inherit both changes.
- **Scheduling preference:** doing one issue first may reduce rework. State the expected benefit and uncertainty; do not turn it into a branch dependency or release gate.

Keep the work-order list, PR-base graph, and release boundary separate. A shared-library fix can be worth doing first without requiring every PR to branch from its unmerged head. Conversely, do not reverse the work order merely because the graph needs correction.

Before changing canonical notes, identify whether the source is a verified fact, an explicit user decision, or an agent recommendation. Preserve the existing recommendation during explanatory Q&A unless evidence warrants revision; do not record a question as a user decision.

**Complete when:** every stack edge has a source-backed prerequisite or is explicitly labeled a review convenience, and any changed recommendation names its reason without implying user acceptance.

## Phase 3: Draft the Canonical Vault Plan

### 1. Choose the note before writing

Follow `vault-pkm` and vault-local conventions. Prefer updating an existing
canonical issue plan over creating a duplicate. Otherwise propose the concrete
vault-relative path and note type before writing. Planning work commonly lands
in an existing `planning/`, `plans/`, or `explorations/` area, but do not create
a new folder or MOC without approval.

Supporting `dx-target`, ADR, or spec notes remain separate atomic notes and link
to the implementation plan. The implementation plan is the canonical handoff.

### 2. Draft the plan at the vault path

After design decisions are settled, draft the plan at the chosen vault note path
following the vault's frontmatter and linking conventions.
The plan must include:

- Goal and externally observable outcome.
- In-scope and out-of-scope boundaries.
- Accepted decisions and linked supporting design notes.
- Current implementation context and assumptions.
- Ordered, bite-sized implementation tasks with exact likely paths.
- Test, lint, typecheck, integration, migration, and rollout checks as applicable.
- Risks and only non-blocking open questions.
- The machine-readable handoff section defined in
  [references/handoff-contract.md](references/handoff-contract.md).

Expected command output must be an evidence-shaped expectation such as "targeted
test passes" rather than invented counts from commands that were not run.

**Complete when:** another agent could implement without making a load-bearing
product or architecture decision, and every exact path or API claim is grounded
in the inspected repository.

## Phase 4: Review, Approve, and Synchronize

Present the complete plan inline and name its vault path. Iterate conversationally
until the user explicitly approves it. Before approval, the handoff section must
say `Planning status: draft`; do not let `issue-work` consume an unfinished plan.

On approval:

1. Set `Planning status: approved` in the handoff section.
2. Re-read the note and linked decision/design artifacts.
3. Verify the issue URL, issue timestamp, comment checkpoint, issue repository,
   implementation forge/repository, implementation default branch, and fetched
   base revision.
4. Ensure the relevant MOC or index has an inbound route to every new durable
   note.
5. Follow `vault-pkm`'s vault-local commit and push discipline, staging only the
   approved non-draft notes.
6. Fetch and verify the vault remote contains the committed plan when local rules
   require synchronization.

Report the canonical plan path, supporting note paths, issue URL, both repository
roles, implementation revision, and whether synchronization succeeded. If the
user only approved the plan (plan-only mode), end by explaining that a future
`issue-work {issue}` run will validate freshness before using the plan. If the
user's approval also authorized starting execution (e.g., replying "approved" to
an offer to launch agents, or saying "approve and build"), proceed directly into
`issue-work` in the same turn without asking again.

**Complete when:** the approved note is readable, linked, synchronized as
required, and conforms to the handoff contract.

## Change and Freshness Rules

An approved plan is not immutable. If the issue, comments, source code, or a
linked decision changes materially, reopen the plan:

- Change `Planning status` back to `draft`.
- Reconcile the affected sections and linked notes.
- Re-run the applicable design skill for any reopened load-bearing decision.
- Obtain explicit approval again before restoring `approved`.

Timestamp or commit drift alone is not material. Scope, acceptance criteria,
architecture, API shape, implementation pattern, migration requirements, or test
strategy drift is material.

## Common Pitfalls

1. **Using generic `plan` alone.** It writes workspace execution state and does
   not perform vault lookup, decision coaching, or the issue handoff contract.
2. **Creating a worktree "for exploration."** Planning inspects the fetched base
   read-only and never needs a worktree.
3. **Saving only an exploration.** Candidate designs are supporting notes; the
   workflow still needs one approved canonical implementation plan.
4. **Marking a plan approved with open architecture choices.** Unresolved
   load-bearing decisions are blockers, not plan footnotes.
5. **Treating stale metadata as automatic invalidation.** Inspect the drift and
   distinguish material change from harmless movement.
6. **Writing to the personal vault by default.** Project implementation plans
   belong in the workspace's vault unless the user explicitly chooses otherwise.
7. **Duplicating issue prose.** Link and synthesize; capture decisions and
   implementation detail the issue does not already preserve.
8. **Inferring a cross-repository target.** A workspace path or related repo name
   is not authority. Require the explicit handoff binding and verify both origins.

## Verification Checklist

- [ ] Current issue body, update timestamp, and all comment IDs/update timestamps fetched
- [ ] Canonical comment checkpoint computed
- [ ] Issue repository and primary checkout, and implementation forge, repository and primary checkout verified
- [ ] Implementation default branch fetched and plan grounded against its remote revision
- [ ] The workspace's vault resolved without guessing
- [ ] Vault-local instructions, index/MOC, standing decisions (`vault/decisions/`), active plans, and related notes read
- [ ] In-flight worktrees and open PRs on the implementation repository checked
- [ ] Relevant code, tests, specs, prior patterns, manifests, and declared sibling repos inspected read-only
- [ ] Applicable planning/design skills loaded in the right order
- [ ] Every load-bearing decision settled by the user
- [ ] Canonical plan path named before writing
- [ ] Plan contains exact grounded paths and verification steps
- [ ] Handoff section matches the shared contract
- [ ] User explicitly approved the final plan
- [ ] Vault links, diff, commit, push, and remote state verified as required
- [ ] No worktree, code edit, issue comment, or implementation action occurred
