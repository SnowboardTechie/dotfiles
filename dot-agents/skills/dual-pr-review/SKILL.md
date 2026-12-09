---
name: dual-pr-review
description: >-
  Use in Antigravity for PR or branch reviews (self-review or teammate PR
  review) to run two independent reviews simultaneously — the active
  Antigravity agent in parallel with a Claude Opus 5.5 (high thinking)
  background reviewer in Rex — then consolidate and verify their findings.
version: 1.0.0
author: Bryan Thompson
license: MIT
---

# Dual PR Review (Antigravity + Rex Opus)

Temporary Antigravity-only bridge (curated only in `~/.gemini/config/skills/`
via `ANTIGRAVITY_SKILLS`) until both reviewers run natively inside Pi-in-Rex.
Retire this skill once Pi-in-Rex runs both reviewers directly.

Run two blind, independent reviews of one frozen candidate at the same time:

1. **This Antigravity agent** (active session); and
2. **Claude Opus 5.5 at `high` thinking**, launched via Pi inside one shared
   `agy-reviews` Rex session (one unfocused tab per PR) through
   [`scripts/rex_opus_review.py`](scripts/rex_opus_review.py).

Treat both reports as **leads**, never votes. Validate contested, unique, or
runtime-claiming findings against code and discriminating commands before
adopting them.

## Fixed boundaries

- **Read-only during review:** Neither reviewer edits candidate code, commits,
  pushes, comments on, approves, or edits the PR during review. In self-review
  mode, fixes happen only after consolidation under `pr-self-review` §5–§8.
- **Blind independence:**
  - In `self-review` mode when the active session planned the work, authored an implementation prompt, or edited/committed the candidate, delegate Antigravity's blind review to a fresh `self` subagent (`invoke_subagent` with `TypeName: "self"`, read-only on the candidate worktree, writing only `{state_dir}/agy-review.md`). Never write `agy-review.md` from the warm planner context or leak implementation recipes or prior findings into it.
  - Write `{state_dir}/agy-review.md` before reading `{state_dir}/opus-review.md`. Do not inspect Opus's pane or transcript while reviewing unless `wait` exits non-zero.
- **No silent downgrade:** If Rex, Pi, or the Claude capacity check fails, stop
  and report the blocker rather than silently falling back to a single-agent
  review or switching providers.
- **Sandbox note:** `rex_opus_review.py` talks to the local Rex server socket,
  runs `claude-usage.sh` (macOS Keychain + Anthropic rate-limit check), and
  reads `~/.pi/agent/sessions/`. If Antigravity's sandbox blocks Keychain,
  network, or `~/.pi/agent/sessions/`, retry the command with
  `BypassSandbox: true`.

## Step 0 — Classify mode and freeze one exact candidate

1. **Select mode:**
   - `self-review`: Bryan's own branch, pre-PR worktree, or self-authored PR.
   - `teammate-pr-review`: another author's PR (GitHub or Forgejo).
2. **Resolve primary checkout and state directory:** Follow `worktrunk`'s
   `resolve_primary_checkout` rule. Create one ignored state directory via
   `dot-agents/lib/agent_state.py` (`dir` prints JSON; capture `.path`):
   ```sh
   STATE_DIR=$(python3 ~/code/dotfiles/dot-agents/lib/agent_state.py dir --create \
     --primary-checkout "$PRIMARY_CHECKOUT" \
     --skill dual-pr-review \
     --key "<owner>-<repo>-<pr-or-branch>-<head-sha8>" | \
     python3 -c 'import json,sys; print(json.load(sys.stdin)["path"])')
   ```
   (During `issue-work` `pre-pr` self-review, store the dual-review sidecars
   inside the existing `issue-work` state directory instead of creating a second
   root.)
3. **Freeze the candidate:** Compute `base_sha`, `head_sha`, `merge_base_sha`,
   `diff_sha256`, and `expected_head_branch` per section 1 of
   `~/.agents/skills/pr-self-review/references/review-contract.md` on a clean
   worktree (`git status --porcelain --untracked-files=all` empty).
4. **Select dimensions deterministically:** Run
   `~/.agents/skills/pr-self-review/scripts/select_review_dimensions.py` against
   exact name-status (`git diff --name-status -z -M -C --find-copies-harder`)
   and unified diff inputs so both reviewers run the identical dimension set
   (Standards, Spec, conditional Risk, mandatory-last Ponytail).
5. **Provision an isolated read-only worktree for Opus:** Never share one
   worktree between Antigravity and Opus (builds, caches, or later self-review
   edits would collide).
   - **Self-review:** Keep the candidate worktree frozen and clean for
     Antigravity's review, and create one separate read-only Worktrunk worktree
     for Opus at exact `head_sha` (e.g., `wt switch --create <branch>-opus-review --base <head_sha>`).
   - **Teammate PR review:** Create two clean review worktrees at exact
     `head_sha` (one for Antigravity, one for Opus); never switch the primary
     checkout in place.

**Done when:** mode, frozen five-field candidate identity, dimension selection,
outcome-only governing authorities (issue/PR description, repo rules, outcome
acceptance criteria — never task-by-task implementation recipes), state
directory, and both clean worktrees at `head_sha` are recorded.

## Step 1 — Launch Opus in Rex and arm the background wait

1. **Write the blind prompt:** Render
   [`references/opus-review-prompt.md`](references/opus-review-prompt.md) to
   `{state_dir}/opus-review-prompt.md` with the exact candidate identity, mode,
   selected dimensions, **outcome-only** governing authorities (issue or PR
   description, repository instructions, and outcome-level acceptance criteria —
   never task-by-task implementation recipes, `impl-prompt.md`, or
   Antigravity's opinions), Opus worktree path, and output path
   `{state_dir}/opus-review.md`.
2. **Launch Opus via the helper script:**
   ```sh
   HELPER=~/.gemini/config/skills/dual-pr-review/scripts/rex_opus_review.py
   python3 "$HELPER" launch \
     --worktree "$OPUS_WORKTREE" \
     --prompt-file "$STATE_DIR/opus-review-prompt.md" \
     --report-file "$STATE_DIR/opus-review.md" \
     --identity-file "$STATE_DIR/opus-identity.json" \
     --name "<slug-e.g.-sgg-1483-opus-review>" \
     --tab "<tab-e.g.-sgg-pr-1483>"
   ```
   Defaults enforced by `rex_opus_review.py`:
   - Shared Rex session: `agy-reviews` (created on demand; subsequent PRs open
     as unfocused tabs via `rex window new --focus=false`; `PI_REX_NO_RENAME=1`
     keeps `pi-rex` from renaming the shared session).
   - Model and thinking: `claude-code/claude-opus-5-5` at `--thinking high`.
   - Silence: `PI_PROGRAM_STATUS=0` (no Rex done/attention badge spam).
   - Subscription routing: work subscription (`PI_CLAUDE_CODE_CONFIG_DIR` and
     `CLAUDE_CONFIG_DIR` unset) for worktrees under `~/code/sgg/`, personal
     (`~/.claude-personal`) elsewhere, gated via `claude-usage.sh --check-capacity`
     on the 75% (5-hour) / 90% (weekly) capacity threshold.
3. **Arm the reactive waiter immediately** as a background command in
   Antigravity (`run_command` with `WaitMsBeforeAsync=500`,
   `NotificationTimeoutSeconds=900`):
   ```sh
   python3 "$HELPER" wait --identity-file "$STATE_DIR/opus-identity.json"
   ```
   Do not poll in a loop; Antigravity notifies you reactively when `wait` exits.

**Done when:** `launch` returned `ok: true` with `opus-identity.json` written,
and `wait` is running in the background.

## Step 2 — Run Antigravity's independent review in parallel

While Opus reviews in Rex, run Antigravity's blind independent review in parallel without reading `{state_dir}/opus-review.md` or Opus's pane:

- **Self-review mode:**
  - When this session planned, prompted, edited, or committed the candidate, invoke a fresh `self` subagent (`invoke_subagent`, `TypeName: "self"`, `Role: "Blind PR Reviewer"`) with the exact same outcome-only governing authorities, frozen candidate identity, and read-only boundary as Opus, operating on `{CANDIDATE_WORKTREE}` and writing ONLY `{state_dir}/agy-review.md` plus `{state_dir}/intent-checklist.json`.
  - When this session is already genuinely independent of both planner and author, run `pr-self-review` §3–§4 directly.
- **Teammate PR mode:** Follow `teammate-pr-review` §2–§3 (Standards and Spec via Matt Pocock's `code-review` against `merge_base_sha`, conditional Risk, and mandatory-last Ponytail per `review-contract.md`; run focused verification against `head_sha`).

Both Antigravity's review and Opus's review must:

- Read the **complete** three-dot diff without skipping truncated chunks, and record `git diff --stat` plus total diff line count.
- Run targeted checks against frozen `head_sha` (never cite pre-commit runs).
- Inspect **every path** from `git diff --name-only` (code, config, workflows, scripts, comments, and docs) in Ponytail and list every changed path in YAML frontmatter `reviewed_paths`.

Once `{state_dir}/agy-review.md` is written, verify its `head_sha`, `diff_sha256`, and `reviewed_paths` match the frozen candidate and confirm the candidate worktree is clean (`git status --porcelain --untracked-files=all` empty).

**Done when:** `{state_dir}/agy-review.md` records Antigravity's independent verdict, per-dimension findings covering all changed paths, `head_sha` commands run, and acceptance-criteria sweep on a still-clean worktree.

## Step 3 — Settle Opus and close its Rex pane

If `wait` has not finished by the time Step 2 completes, stop calling tools and
wait for its reactive completion notification.

Handle `wait` exit codes:

- **Exit 0 (`SETTLED`):** Read `{state_dir}/opus-review.md` and confirm its
  recorded `head_sha` and `diff_sha256` match the frozen candidate and Opus's
  worktree is still clean (`git status --porcelain --untracked-files=all`
  empty).
- **Exit 2 (`ENDTURN-NO-REPORT` / `PANE-CLOSED-NO-REPORT`) or Exit 3 (`STALLED-NO-REPLY` / `STALLED-NO-TRANSCRIPT`):**
  Inspect the returned `pane_tail` (or run `status --with-pane-tail`). If the
  pane closed or Opus hit a real blocker/question, report `INCOMPLETE` to Bryan.
  If the pane is alive and Opus stopped early without writing the report or
  stalled on a transient halt, send at most one short continuation turn and
  re-arm `wait`:
  ```sh
  python3 "$HELPER" send --identity-file "$STATE_DIR/opus-identity.json" \
    --text "Finish writing $STATE_DIR/opus-review.md ending with a ## Divergence section and Divergence: line."
  ```
  Then re-run `wait` in the background (`WaitMsBeforeAsync=500`).
- **Exit 1 (`TIMEOUT`):** Check `status --with-pane-tail` and report
  `INCOMPLETE` rather than fabricating a dual verdict.

As soon as Opus's report is admitted (or fails terminally), close **only**
Opus's recorded block — leaving the `agy-reviews` session intact for other
concurrent reviews:

```sh
python3 "$HELPER" close --identity-file "$STATE_DIR/opus-identity.json"
```

Remove the temporary Opus worktree and unmerged review branch (`wt remove -D <opus-branch>`) once its clean
state has been verified (and after any needed probes).

**Done when:** Opus's report is admitted (or marked `INCOMPLETE`) and `close`
verified `rex_block_id` is absent.

## Step 4 — Consolidate and adjudicate

1. **Check for candidate drift:** For remote PRs, re-read the PR head OID; if
   it moved during the review, report `STALE` and ask Bryan before rerunning.
2. **Build one deduplicated ledger:** Merge leads from `agy-review.md`,
   `opus-review.md`, and (for SGG teammate PRs) any existing SGG pre-review
   draft by violated invariant, tracking provenance (`both`, `antigravity-only`,
   `opus-only`, `pre-review`) in `{state_dir}/consolidated-audit.md`.
3. **Verify every lead independently:** Re-read exact cited lines and run the
   smallest discriminating check for contested, unique, or runtime-claiming
   findings. Classify each lead `confirmed`, `rejected`, or `unresolved` under
   the contract's finding bar (`Critical` → `Major` → `Minor` → `Nit`).
4. **Keep provenance private:** Never mention Antigravity, Opus, dual review,
   or pre-review mechanics inside publishable GitHub/Forgejo review comments.

**Done when:** every lead has an evidence-backed resolution, all acceptance
criteria are swept, and the candidate head is still current.

## Step 5 — Deliver mode-specific handoff

- **Self-review mode:**
  - Report the consolidated verdict, confirmed findings by severity with brief
    provenance (`both` / `Antigravity` / `Opus`), and rejected leads.
  - Complete `pr-self-review` §5–§8: apply validated in-scope fixes in one
    batched correction (respecting the 1+1 correction bound), run final
    verification once, then **freeze the new commit (`head_sha` + `diff_sha256`)
    and run one complete blind dual rereview** (fresh `self` subagent + Rex Opus
    5.5) against that final head. Write updated artifacts and `summary.md` for
    the final head, and require `pr-self-review/scripts/check_self_review.py` to
    exit `0` on that exact final head before reporting ready.
- **Teammate PR mode:**
  - Follow `teammate-pr-review`'s **Human-facing review draft** and
    `voice-bryan`: open directly with `Proposed event:`, the blockquoted review
    body, and exact-head permalinks + blockquoted inlines. Put the consolidated
    audit link and brief dual-review provenance summary after the draft.
  - Preserve Bryan's submission boundary: never post or submit a teammate PR
    review without explicit approval.

## Verification checklist

- [ ] Mode (`self-review` or `teammate-pr-review`) and five-field candidate frozen
- [ ] Same deterministic dimensions given to both reviewers
- [ ] Opus launched in `agy-reviews` at `claude-opus-5-5` / `high` thinking under the right subscription and capacity threshold
- [ ] Both reviewers received outcome-only governing authorities (no task-by-task implementation recipes)
- [ ] In `self-review` when the orchestrator planned/authored/committed the work, Antigravity ran in a fresh `self` subagent (`agy-review.md` written blind before opening `opus-review.md`)
- [ ] Both reports read the complete diff, ran checks on `head_sha`, and list every changed path in `reviewed_paths`
- [ ] Opus worktree verified clean and removed with `wt remove -D <opus-branch>`, with its Rex pane closed promptly via `close`
- [ ] If any fixes were applied after consolidation, a fresh blind dual rereview and `check_self_review.py` passed on the final head before reporting ready
- [ ] Every contested or unique lead independently verified before classification
- [ ] Mode-specific handoff followed (`pr-self-review` / `teammate-pr-review` + `voice-bryan`) with zero provenance leaked into external drafts
