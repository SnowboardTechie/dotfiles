---
name: coding-agent-handoff-supervision
description: Use when Bryan says "hand off", "hand this off", "handoff" or "do a handoff", or otherwise gives work to a background agent; also for visible CLI or Matrix coding-agent handoffs. A handoff is a background agent this session starts, watches and reports on, never a prompt for Bryan to paste and never a session he drives (that is "launch", next-session).
version: 3.0.0
author: Bryan Thompson
license: MIT
---

# Coding Agent Handoff Supervision

**"Hand off" means this skill.** When Bryan says "hand off", "hand this off", "handoff"
or "do a handoff", start a background agent on it with an assignment and a watch, the
same way as every other slice, and tell him when it settles. Don't print a prompt for
him to paste, and don't launch a session beside this one for him to drive
(`next-session` is for "launch"). He asked for a handoff so he wouldn't have to drive
it, and so this session would know when it finished (Bryan, 2026-11-18).

## Overview

The orchestrator (a Pi or Antigravity CLI session in a Rex pane) leads; a background agent
implements. The default background agent is `roles.implementer` in
`dot-agents/agent-config.json` (read it with `python3 dot-agents/lib/agent_config.py`, or
`agent_config.get_implementer()`): its `harness`, `model` and `thinking`. Hand decision-complete
implementation to a visible background agent, including small changes, fixtures, harnesses, tooling,
and repairs discovered during verification. Task size and background agent startup cost
are not exceptions. The implementer is the background agent for everything (Bryan, 2026-11-10):
implementers, reviewers and requested read-only work alike; simple questions
stay with the orchestrator unless Bryan asks for a background agent. Only Bryan's explicit
selection, or an edit to `agent-config.json`, changes the implementation role or harness. The orchestrator owns scope,
dependencies, handoffs, supervision, independent acceptance, authorized Git
integration/publication, and live verification. A background agent produces changes,
not an accepted deliverable.

The workflow optimizes for one useful implementation turn and one bundled
correction, not a prolonged conversation. Rex mechanics are owned by
[references/rex-claude-handoff.md](references/rex-claude-handoff.md) and its
scripts (`scripts/rex_background_agent_pane.py`, `scripts/rex_wait.sh`); follow that
procedure rather than improvising pane commands in chat.

## Select the execution surface first

Visible background agents run from an interactive Pi or Antigravity CLI (`agy`) session in a
Rex pane, using the Rex procedure below. Select the transport before checking its environment.

A gateway-only conversation (Matrix and similar) has no caller pane and no
visible background-agent transport. Report that blocker and the way to unblock it
(continue from a Pi or Antigravity CLI session in a Rex pane in the project); do not offer
a background fallback. Do not fabricate context bindings, caller-pane variables
or authorization to make a transport work.

For a natural request such as "Have a worker take a look at the dotfiles README",
resolve the project directory from established context; do not ask the user to
supply internal task IDs or paths already known. For a bounded read-only review,
the user's request is the assignment's authority: narrow the assignment to inspection and
reporting, prohibit edits/publication, and start the background agent. Ask a question only
when that changes the work or a required project/permission is genuinely unknown.
Implementation still needs the governing issue/approved plan and the role,
acceptance, correction, capacity and cleanup rules below. The default background agent,
for either orchestrator and every role, is a visible background agent on
`roles.implementer`'s harness, model and thinking from `dot-agents/agent-config.json`
(at present Pi on the one Claude login). Bryan's explicit harness selection overrides this
policy. Do not expand a simple question into an audit: keep the assignment and
verification proportional to the requested answer.

## When to Use

Use for repository implementation of any size when all of these are true:

- one governing issue or approved plan exists;
- goal, scope, exclusions, and architecture are decision-complete;
- acceptance is observable through tests, live checks, or exact readback;
- edit and delivery permissions are explicit.

Delegate a `single-loop` change too; right-size its assignment and verification, not
its implementation owner. For issue work, use `issue-work`'s router with the
standing `roles.implementer` selection. Do not turn a fixture or tooling repair into orchestrator
implementation by calling it verification.

Do not use this workflow for open architecture, live incident diagnosis,
voice-heavy writing, or exploratory research. Resolve those in the orchestrator's own conversation first.

## Delivery boundary and substantive completion report

Default ordinary implementation handoffs to supervised delivery. "Hand it to a worker" does not authorize dropping orchestrator acceptance/publication or inventing
a separate future review invocation. Use `session-handoff` status-only or
fire-and-forget only when Bryan explicitly chooses that boundary. Preserve
installation, download, activation and other real safety gates without turning
every mechanical prerequisite into a separate user decision.

Require a durable completion report path in the governing plan/issue. Before settling,
the background agent writes the identity of its changes, the changes, actual checks/results, unfinished
criteria, blockers, exact approval requests in dependency order, next owner, and
one `Divergence:` line: how the result differs from the task as given (another
approach, changed scope, a new agreement), or `Divergence: None`. Put that line
in every assignment's completion report list. Check it against the diff and the assignment
rather than recording it; an unstated difference the diff shows is a finding.
Read the report and the real changes before reporting completion or answering what the background agent said. A lifecycle `done` event is not a completion report. If the report is
absent, retrieve the final message by reading the recorded background agent's pane after
checking its identity, or request the missing report from the same background agent
within its capacity and turn boundary. Never substitute a runbook for an unread final message while
implying that message was read.

Assign each remaining item to orchestrator verification/publication, background agent
correction, genuinely new user permission, or later optional scope. Finish
orchestrator-owned prerequisites before requesting a downstream approval, and bundle
independent permissions. An unmet assigned criterion cannot become complete
merely because the background agent stopped.

For bounded semantic omission checks, TypeSafe/Jev may compare criteria,
completion report and evidence through separate typed questions. Read its current API,
use authorized credentials and minimal nonsecret state, and validate any flags
yourself. It supplements source review and real tests, never replaces the
acceptance owner; unavailable access does not block ordinary review.

## Role Boundary

The orchestrator owns:

- user deliberation and material decisions;
- plan acceptance, dependency scheduling, bounded handoffs, and risk calibration;
- background agent supervision and recovery within the existing authority;
- independent diff inspection and finding resolution;
- commits, publication, deployment, and live readback.

The background agent owns:

- repository inspection needed to execute the settled plan;
- test-first implementation and local checks, including fixtures, test harnesses,
  implementation spikes, and tooling repairs;
- up to five bundled correction passes when `pr-self-review` permits them.

The orchestrator may inspect source, run existing checks, maintain plans/review artifacts and
perform authorized integration. Sustained prerequisite investigation that needs
new code or a repaired harness belongs in a bounded background agent handoff; do not build
it in the orchestrator while the implementer waits. A background agent's failure, capacity
limit or closed session does not transfer implementation ownership to the orchestrator.
Recover the permitted background agent route or report its concrete blocker.

Do not spend an orchestrator implementation session before handoff and then use a background agent only as reviewer. Do not start your own generic background agent to review
the first: the orchestrator is the independent pre-publication acceptance context, and
its review is `pr-self-review`, which always runs its two cold reviewer sessions
(Claude Opus 5.5 and Gemini 4 Neon, started through `dual_review_runner.py`) and
adjudicates them itself. For SGG issue implementation, `issue-work` owns the
required sequence: orchestrator acceptance, verified draft PR, a fresh final
`pr-self-review` (again with both cold reviewer sessions) on the PR head, orchestrator
resolution of its findings, and cleanup. That post-publication final gate is
required, not an optional redundant pre-publication reviewer.

## Procedure

### Continuation and decision boundaries

When Bryan selects a background agent, settles the plan, and says to proceed, execute the
handoff rather than returning a prompt for him to carry. Verify background agent delivery;
only a real transport/capacity blocker or an explicit prompt-only request
justifies stopping at text. A planning artifact's earlier execution-disabled
status must not erase a later explicit implementation instruction.

For Bryan's SGG issue-implementation handoffs, "proceed" executes the established
complete closeout through the draft PR and the fresh final `pr-self-review` with its
two cold reviewer sessions, unless he explicitly sets an earlier stopping boundary. Record that delivery authority
and continue under `issue-work`; do not return "done" at background agent settlement or a
pushed branch. Plan-only and prompt-only requests remain non-execution requests.

A scope boundary stops applying an unapproved change, not ordinary investigation
of its remedies. Before escalating blocked work, inspect upstream fixes,
compatibility requirements and the actual affected call paths; perform isolated
spikes when already authorized. Preserve the changes and return a concrete,
evidence-backed decision only where implementation would cross the boundary.
Do not ask permission merely to investigate the next recovery step.

When Bryan asks for follow-up issues to be filed, filing includes handing each
one to a background agent and supervising it through merge and live verification. A
filed-but-undelivered issue is not the deliverable.

Keep an authorized multi-issue outcome moving: dispatch ready independent work
within the governing concurrency limit, collect completion reports, accept prerequisites,
and advance their consumers. Routine in-scope implementation and fixture repairs
remain the background agent's under the existing completion authority, not another
"may I proceed?" gate. Preserve actual correction counts and quality stops; ask
Bryan only for a genuinely new decision, permission or applicable safety gate.

When Bryan interrupts with a direct question about the work or agent behavior,
answer that question before further tools. Frustration is not authorization to
cross an explicit scope boundary, and additional activity is not a substitute
for answering.

### 1. Bind one governing issue or approved plan

Reuse the issue supplied by `issue-work` or the decision-complete approved plan
already governing the request. Outside those routes, search the project
workspace and read plausible matches. Only if neither an issue nor an adequate
approved plan governs the work, load `issue-create`, obtain its normal approval,
post one issue, and read it back. Never create a duplicate or require an issue
solely for transport; never replace durable authority with a large prompt.

Complete when one verified issue URL or approved plan path owns the outcome.

### 2. Point at authority, not implementation

The reachable artifact, not the prompt, is self-contained. The prompt contains
only:

- issue or plan URL/path;
- implementation repository and worktree;
- authority boundaries;
- local commit, push, and PR/issue permissions as separate values; and
- a current blocker not already recorded in the artifact.

Do not restate steps, files, tests, requirements, or safeguards from a reachable
plan or issue. If the background agent cannot access it, make it reachable first; for a
true cross-machine handoff use `cross-machine-coding-agent-handoffs`.

Treat the artifact's scope as closed. A background agent may inspect broadly enough to
implement safely, but it edits only what the settled acceptance criteria
require. Unexpected adjacent defects are reported to the orchestrator; the background agent does not
add characterization tests, production fixes, trackers, or "helpful" cleanup
for them. In particular, "cover every existing call site" means apply the
selected mechanism at every site, not exhaustively discover every latent
behavior behind those calls unless the governing artifact explicitly requires
conformance exhaustiveness. The orchestrator resolves observations against the
original assignment before authorizing any correction.

Destructive and history-rewriting Git operations are absolute and not
approval-eligible: forbid `git reset`, `git clean`, checkout-discard operations,
rebase, amend, every other history rewrite, force-push, delete or overwrite any
local ref or branch, branch deletion, and update-ref deletion.

Pi background agents (the current `roles.implementer` harness) are not approval-gated and not
sandbox-confined: Pi runs every tool
call, so a background agent's limits rest on its assignment's prohibitions only. That fits
work in Bryan's own repositories. When a task requires an approval gate or hard
confinement, stop and ask Bryan; he may select a Claude background agent
(`--permission-mode auto`) for it. Stop when hard confinement is required
but cannot be proved.

Use `roles.implementer`'s `model` and `thinking` from `dot-agents/agent-config.json` for
implementers and reviewers alike (Bryan set medium thinking on 2026-10-23). The orchestrator's
own thinking level does not carry over to background agents. Use a higher level only when Bryan
asks for it; change the default by editing the config, not by restating a model in prose.

For an explicitly selected Claude background agent, starting it in the inspected worktree
created for Bryan's authorized task already authorizes Claude's ordinary **Yes,
I trust this folder** startup step. Accept only that recognizable trust prompt,
after confirming the path it shows is the exact worktree in the recorded startup
pane. This is not blanket permission for unrelated paths, login prompts,
destructive commands, broader permission modes, or new task decisions.

Complete when the background agent can identify the artifact, worktree, and authority
boundary without a second copy of the plan.

### 3. Start the background agent in Rex

Require the caller's injected, non-empty `REX_BLOCK`, and start the
background agent through the `rex` CLI as
[references/rex-claude-handoff.md](references/rex-claude-handoff.md) describes.
Visible work has no silent Agent View, print-mode, tmux, or background fallback.

Pi's and the Antigravity CLI's tool shells carry `REX_BLOCK` and `REX_BIN_DIR` directly
(`REX_SERVER` too, except under a custom Rex server that leaves it unset: see below; Rex
stopped exporting `REX_SESSION` in new panes): `echo $REX_BLOCK`
settles it, and an empty result means the session is outside Rex. For Hermes,
read the CLI process with `terminal_host.py PID` and check for `REX_BLOCK`.
`"$REX" whoami --json` confirms the pane still exists and gives its
`session_id`, which goes in the identity record as `background_agent_rex_session`. Check the transport before writing the assignment so the blocker
surfaces early; the worktree and assignment stay useful for the resumed session.

**Stay on the caller's Rex server and session.** A custom Rex server (`rex server run
--listen unix://...`) can leave `REX_SERVER` unset in its panes, and bare `rex` then asks
the default server, which does not hold `$REX_BLOCK`. When `REX_SERVER` is empty, resolve
it with `python3 ~/code/dotfiles/dot-agents/lib/terminal_host.py server` and export it
(in the environment, never as `rex -S`). Before any `window ls` or pane creation,
`rex whoami --json` must report `block_id == "$REX_BLOCK"` and a non-empty `session_id`.
Carry `REX_SERVER` in every background command and in the background agent's own
environment when it is set. If `$REX_BLOCK` still does not resolve, stop and report the
blocker: never fall back to another Rex session or another Rex server.

The background agent opens in the orchestrator's "<tab label> Background Agents" tab (then
"... 2", "... 3"), at most four per tab in a 2x2 grid placed by
`scripts/rex_background_agent_pane.py`, a new tab's root pane being the background agent itself,
never beside the orchestrator's own pane. The background agent gets the prompt file as
its first turn and a fixed `--session-id`. The orchestrator does the checks by hand:
identity record, the capacity limit (a usage threshold of 75% of a 5-hour usage window, 90% of a weekly one), one turn at a time, settlement from
transcript plus completion report, close. Background `terminal` processes do not inherit
foreground exports: put the `export` (or the literal values) inside every
background command.

Never retry a refused action through another tool or infer permission from
frustration. A still-refused action remains blocked; do not escalate to a
broader mode or another execution route. (For an explicitly selected Claude
background agent whose approved installation auto mode misclassifies, pass a scratch file
of only `{"autoMode":{"allow":[...]}}` as inline `--settings`, keep auto mode,
change no deny rules, and record its hash in the identity record.)

Start Claude background agents only on Bryan's explicit selection, as the
reference's "Other harnesses for background agents" describes.

After the start, the orchestrator computes Git identity and records, once:

- `background_agent_surface`;
- `background_agent_name`;
- `background_agent_pane_id`;
- `background_agent_kind`;
- `background_agent_session_id`; and
- `background_agent_worktree_identity`.

Check the capacity limit live before the pane is created when `roles.implementer` has
`requires_claude_capacity: true` (a Pi background agent on `claude-code/...` spends the Claude
subscription), reading it with `CLAUDE_CONFIG_DIR` unset (there is one Claude login). Any nonzero
capacity result stops before a provider turn. An empty capacity reading is a stop, never a pass.

**Bryan's usage threshold depends on the usage window the check reads: 75% consumed
of a 5-hour usage window, 90% of a weekly one.** The check reads the 5-hour usage window
when the subscription has one, and the weekly one when it doesn't (the reading then
says `weekly`). The 75% was set for a 5-hour usage window; for a weekly-only subscription
Bryan set 90% on 2026-11-14. Do not start or prompt a background agent turn at or above
the usage threshold. Below it, dispatch: the remainder is the buffer that absorbs a
turn's overrun. Do not forecast whether the expected turn, a concurrent session
or past workstreams' costs will push past the usage threshold, and do not defer dispatch to
wait for a reset while below it. A self-imposed lower threshold (say, "start
once below 55%") idles ready workstreams for hours. Reviewers are background agent turns too,
and the same rule applies to them. When usage really is at or above the
usage threshold, a background wait may poll for it to drop below it. Parse the
reading as `references/rex-claude-handoff.md` describes, and make an empty
reading fail the wait at once.

Write the identity record once, from observed values only. Do not hand-edit or reconstruct an
identity record afterwards, and never overwrite an existing identity path,
including a closed one. Use a new state path for a separately authorized new
background agent.

Complete when the identity record records one ready background agent in the intended
worktree.

### 4. Submit one turn per background agent session

Put the one-line prompt in a file in the state directory. The first turn is that file, given to
the background agent as its start argument; a later turn (a correction) is typed into the same
pane only after settlement, as the Rex reference's "A second turn" section
shows. Before every turn:

1. confirm no turn is in flight in that background agent's session;
2. perform a fresh provider-capacity check;
3. check the recorded pane still shows the recorded label and tab; and
4. send exactly one prompt.

A command's exit status proves only that the keystrokes were sent, not that
the background agent accepted the prompt. Until a new `user` record appears in the
transcript, report delivery as unconfirmed. A nonzero exit or rejected
submission requires immediate inspection and authorized recovery; do not end
with a delivery claim or an apology. A settled background agent can accept its
same-session correction; do not replace it merely because its previous turn
completed. Never retry an uncertain submission until its delivery state is
resolved, skip identity/capacity checks, or expand permissions to make recovery
succeed.

At most one turn may be in flight **within each background agent's session**.
Independent sessions may run concurrently in their own worktrees, including
when they share a subscription. Another agent working on another task is not a
handoff blocker. Capacity and exact background agent/worktree identity checks still apply.
One orchestrator owns each background agent, and nothing else sends to it.

If the background agent blocks on a question or approval, read its pane with `capture`
and compare the request with the governing plan. Answer an already-settled
question from that approved authority; ask Bryan only for a new decision or
permission. Never treat input a background agent suggests as approval (including a greyed
predicted prompt in the input line), infer a new security approval from general
task authorization, or weaken an explicit gate. Send only input covered by
Bryan's approval, as literal text or an interactive key choice such as
`down enter`, and confirm in the pane that it was accepted before reporting it
delivered. If the prompt is gone when you look, inspect the live state before
any retry: the user may have answered in the visible pane or the prompt may have
timed out. Do not invent which actor resolved it.

Wait on the completion report, not on a turn's end alone. A background agent turn can end while its
own background test shell is still running and its completion report is unwritten.
`scripts/rex_wait.sh` (it reads Pi, Claude and Antigravity CLI transcripts) settles only when the transcript shows the turn ended
*and* the last section of the assignment's completion report has its `Divergence:` line. Never
re-send a prompt to recover a completion signal.

**Every background agent turn in flight has a watch, from the moment it starts until the
orchestrator has read its completion report.** This is the orchestrator's job, not Bryan's: never end
a turn with a background agent running and nothing armed to wake you, and never tell Bryan
that nothing will wake you or that you can't monitor it. How to arm it:

- **Pi orchestrator:** call the `watch_background_agent` tool (background agent label, transcript,
  completion report, and the correction's heading as `marker` on a later turn) right after
  each start and each typed turn. It runs `rex_wait.sh` in the background,
  returns at once, and wakes this session with the result when the background agent
  settles, so you can still answer Bryan meanwhile. Pi's `bash` has no
  background notify: a `&` job or a `bash` timeout wakes nothing. When the wake
  says the wait ended without settling (exit 1, 2 or 3), read the pane, act,
  and call `watch_background_agent` again; call it with `release: true` only once the
  background agent is closed or its completion report is accepted. Several background agents get one call
  each. The `background-agent-watch` extension makes Pi continue any run that started or
  prompted a background agent without one. Without the tool (an older Pi, the extension
  not linked), block in the foreground on `rex_wait.sh` with a `bash` timeout
  just above its cap; that is the only other way to stay attached.
- **Antigravity CLI orchestrator:** run
  `rex_wait.sh <transcript.jsonl> <completion-report.md> <cap-seconds> [marker]` through
  `run_command` with `WaitMsBeforeAsync=500` and `NotificationTimeoutSeconds` just above the
  cap, right after each start and each typed turn. The command goes to the background after
  half a second and Antigravity wakes this session reactively when it exits, with its exit code
  and output; don't poll it in a loop. Exit codes and the re-arm rule are the same as Pi's:
  on exit 1, 2 or 3 read the pane, act, and run it again. Several background agents get
  one command each. Put the `REX_*` exports (or the literal paths) inside the command.

Complete when the original background agent settles and its identity still matches the
record.

### 5. Treat completion as a claim

Inspect the real branch, diff, worktree, and background agent report. Run targeted checks
needed to validate the implementation. Inspecting the diff and rerunning checks is
not that review: now load `pr-self-review` and read it in full, then run it on the
exact candidate. It owns the integrated review, the acceptance-criteria sweep, and
the five-pass correction bound; corrections return to this same background
agent identity.

For security, persistence, migration, protocol, concurrency, public-contract, or
deployment changes, add one targeted Risk reviewer only after the orchestrator gate has
stabilized the candidate. A candidate change invalidates that targeted review;
rerun it once against the corrected exact candidate.

A correction the orchestrator writes is itself a likely source of defects.
Before sending it, trace every edge rule it settles (a default for "nothing
recorded", "stay quiet when...", "fresh state on start") through the first live run
after rollout. That first run is usually exactly the empty-history case, so a
"quiet when nothing is recorded" rule can hide the one change the rollout exists to
announce. When the orchestrator's own instruction caused a gap, say so in the next
correction and report it to Bryan as the orchestrator's error.

Missing verification or an unresolved blocker means do not publish. A stop is
not permission to lower quality or switch providers.

Complete when `pr-self-review/scripts/check_self_review.py --state-dir {state-dir}
--worktree {worktree} --base {base}` exits 0 for the exact candidate.

### 6. Release the pane promptly

Keep the pane only while the background agent is active, blocked on a specific answer, or
has one identified same-session correction. Pending publication, merge, or live
verification is not a concrete next turn. A pending fresh final review is: its
in-scope blockers return to this background agent as the bounded correction. So for a
Risk-reviewed or high-consequence candidate, keep the implementer's pane until the
final review's findings are resolved. A closed pane forces the correction into a new
session that lacks the implementation context.

Close it with the Rex reference's "Close" steps: exit the background agent, close only the
recorded pane, confirm the pane is gone, and then mark the identity closed/non-resumable.
Do not ask for cleanup approval and never close the caller or an unrelated pane.

Complete when the recorded pane is absent.

## Running an unattended multi-workstream batch

When Bryan approves a queue of issues to run while he is away (an overnight
batch), follow this shape:

- **Record the batch.** Write its order, authority (merge-once-cleared or
  stop-at-PR), concurrency limit and live-uptake rule in the workspace's vault before
  dispatch. Change that record, not just the chat, when a decision changes
  mid-run.
- **Workstreams by shared files.** Issues that touch the same files run serially in one
  workstream. Independent workstreams all run in parallel. Bryan sets no cap on how many
  builders run at once (2026-10-23); only the usage threshold above limits
  dispatch. Don't hold a ready workstream because other builders are busy.
- **The assignment is a file.** Write it in the issue's state
  directory: authority links, settled open questions, required behaviour, tests,
  verify commands, permissions and completion report shape. The prompt is one line
  pointing at it. List the state directory first: an issue's directory outlives
  its earlier workstreams, and its ignored `completion-report.md`, `assignment.md` and identity
  records may be the only copies of that evidence. When it already holds them,
  prefix every new file with the workstream name (`<workstream>-assignment.md`,
  `<workstream>-completion-report.md`, `<workstream>-background-agent-identity.json`), and make the assignment
  name that exact completion report path, because the background agent writes wherever the assignment
  says. Watch every workstream as "Wait on the completion report" in step 4 says (Pi:
  `watch_background_agent`; Antigravity CLI: a backgrounded `rex_wait.sh` `run_command`; one per
  workstream), so each settlement wakes the orchestrator.
- **Integrate before the full test run.** Merge the current `origin/main` into the feature
  branch (a signed merge commit, never a rebase) before the full test run. The
  test run and final review then judge the integrated candidate.
- **A workstream that depends on two unpublished workstreams.** Create its branch from one
  prerequisite branch (`wt switch --create <workstream> --base <prereq-A>`), then make a
  signed `--no-ff` merge of the other prerequisite into it. Review only the workstream's
  own changes, `<that merge commit>...<head>`, and say in the PR body which earlier
  PRs its diff against main includes and in what order they merge. When the test
  tool a prerequisite adds isn't on main yet, run it from a clean `git archive`
  export of the candidate, with `--root` at the worktree. Record the rerun from main
  after the merge as a closeout step.
- **A stacked branch after its base PR is squash-merged.** Merging main into it
  conflicts add/add on every file the base PR added and this branch changed,
  because the squash isn't the base branch's commit. When
  `git diff <base branch head> origin/main` is empty (main's only change is that
  squash), abort and `git merge -s ours --no-ff -S origin/main` with a message
  saying so, then check `git diff <tested head> HEAD` is empty: the test evidence
  still holds. If main has anything else, it's an integration background agent turn.
- **Re-integrate if main moved before the merge.** Main can advance after a
  branch's full test run or review, because a sibling workstream merged. Check
  `git diff --stat <branch-base> origin/main -- package.json package-lock.json tsconfig.json packages workspaces`.
  If any code path changed, merge main into the branch again and rerun the test suite
  before squash-merging. A squash that git merges cleanly can still combine
  untested code. A move limited to vault or docs doesn't need a rerun.
- **A design choice the background agent raises is a decision turn, not a correction.**
  Sometimes a completion report asks the orchestrator to choose between two implementations.
  When an existing rule settles the choice (an invariant from an earlier merged
  change, for example), write `decision-N.md`: the choice, the rule behind it, the
  added assertion or mutant, and the reruns. Send it to the same background agent. It
  doesn't spend a correction pass. Ask Bryan only when no existing authority
  settles it.
- **Never file issues from review findings without Bryan's approval.** A finding
  that the issue's acceptance criteria cover is fixed in that workstream before merge;
  don't split it off, even if the issue's examples didn't name it. For other
  non-blocking or pre-existing findings, record them in the PR body, then draft
  any proposed later work in the vault plan's "Proposed for Bryan's approval"
  section and report it when he returns. Keep working; never stop to wait for
  that conversation. Filing an issue per nit makes the queue feed itself, so the
  work never ends.
- **Serialize full test runs.** Two concurrent full runs (browser suites,
  fake services) contend for load and ports. When the repository has a runner
  or lock for its full test run, start every run through it; it queues them itself. Only
  without one, queue the next run behind the running one's PID. Stop a queued
  run whose candidate a dispatched correction is about to change; its result
  would judge a superseded head.
- **Clean up background agents' scratch.** Background agent sessions are often refused `rm -rf` of
  their own scratch directories. The orchestrator removes the paths named in the
  completion report after reading it.
- **Hold live changes that need a human check.** An authorized behaviour change
  whose activation needs a live check, a pending experiment or a message into a
  real room can still merge as source. Hold its live uptake, and record the hold
  and why for Bryan's morning. Its PR says `Refs #N`, not `Closes #N`, so the
  merge doesn't close an issue whose live acceptance item is still open.
- **Don't restart a shared service under another orchestrator's run.** Rebuilding the shared deployment or restarting a
  proxy cuts the in-flight model turns and replays of any other workstream using it. Before a live uptake, check the
  service's own records for running case VMs and recent requests. If either shows activity, start a background wait
  that settles once the service has been idle for about ten minutes, and do the uptake then.
- **Conflicts with a sibling workstream are a background agent turn, not a correction.** When
  `git merge origin/main` stops on conflicts because another workstream landed first,
  write an `integration.md` (what landed, which files conflict, keep both sides'
  tests whole, report rather than work around a behavioural clash, one authorized
  `git commit --no-edit`). Send it to a fresh background agent identity
  (`integration-background-agent-identity.json`). The orchestrator doesn't hand-resolve code
  conflicts, and the turn doesn't spend a correction pass.
- **Final-review findings mid-batch.** Bundle the in-scope blockers into the next
  correction pass right away and dispatch it. Post the items that are Bryan's call
  (scope or semantics the authority left open) on the issue, each with a
  recommendation, and keep going. Don't hold the workstream waiting for him. If the
  candidate changes text he must approve (laws, contracts), park the correction
  until he decides instead of correcting twice.
- **Predicted mutants are not results.** A read-only reviewer may be refused
  permission to execute tests and then only predict which test catches each
  mutant. Put real mutant runs into the correction (or run them as the
  orchestrator) before accepting, and name any mutant that survives today.
- **Ask for what needs Bryan; don't park it in a list.** A "waiting for Bryan"
  line is not a question, and a gate with a deadline can sit in those lists
  across sessions until the deadline passes. The first time you report an item
  that needs him, say in plain words what it is and why it exists, what it costs,
  what his answer unblocks, and your recommendation, cancelling included. Lead
  with deadline-bearing items, before routine choices. Ask one question per
  message, in chat, and wait for it to be settled before the next; while workstreams
  report in between, end each status update by restating the one open question
  rather than queuing the next.
- **Don't ask what you can already answer.** A call whose answer is obvious from
  checked facts is yours to make, even where a design names Bryan as its owner
  (residue rulings, labels, resolutions): make it, record it as yours with the
  reason, and name it in the report. Ask him only a genuinely open call, one at a
  time, with what it changes. Six questions that each came with a confident
  recommendation read as manufactured blockers (Bryan, 2026-11-09, #21).
- **Don't hold work for a date without a reason.** Run authorized work now
  unless a concrete dependency or harm needs the wait. "Run after the window
  closes" for experiments that needed nothing from the window cost a day of
  back-and-forth before Bryan ended it (2026-11-09, #21).
- **Absolute scratch paths across calls.** Write PR bodies and comment drafts to
  an absolute path, never `$TMPDIR`: with the harness's file-write tool (Pi's `write`) into the issue's
  state directory (`<state directory>/<name>.md`). Tool
  calls can see different `TMPDIR` values, and a missing body file makes
  `tea pr create` publish an empty description silently. Read the body back
  after creating the PR.

## Reporting to Bryan

- **Bryan doesn't do PR reviews.** PRs are for the orchestrator and the background agent reviewers. When something needs his
  approval (laws, a config file, a decision), put what he is approving in the message itself, in plain words. A link
  is welcome for the web UI, but only to the exact file at an exact commit
  (`https://<forge>/<owner>/<repo>/src/commit/<sha>/<path>`), one link per file, never a PR page.
- **Every message stands alone.** When Bryan has something to do, restate the exact steps or commands in that message.
  Never point him at "my earlier message", "the commands above" or "the three items I listed". This holds for every
  status update that ends on his pending action, every summary, and a "where is it now?" answer: give the state, then
  the full current ask.
- **Re-raising a pending question means re-explaining it.** Never write "my question is still open" or a one-line
  pointer to it: by the next update he has lost the context. Each time it appears, say what it is, why it exists, what
  each answer does, and your recommendation, in plain words.
- **Don't flip-flop.** Change a recommendation only with named new evidence, and say what that evidence is. Before
  contradicting what he says you said or decided, check the record first; never correct him and reverse your own
  recommendation in the same message. Don't keep tacking a standing proposal ("want me to chart the map?") onto every
  report; re-check that it still fits before offering it again, or drop it.
- **Finish the assigned outcome in one pass.** When he approves a move or migration, do every item the approved scope
  covers. Don't stage it into a first slice he didn't ask for, don't keep the old path as a quiet fallback that defeats
  the purpose, and don't spend his resources on baselines he didn't ask for. Staging is a choice to offer, not a default.
- **Before you say something waits on him, check its evidence by metadata.** Look for the files his step would create,
  or the comment it would post. Then say whether it has happened, rather than repeating the ask blind.
- **Every issue and PR named in a message gets its title and full URL, every time.** A bare `#246` or "PR 2" makes
  Bryan ask again; he has had to repeat this many times. Status updates included.

- **A count you state is the count you list.** "One thing is time-sensitive"
  followed by a numbered list of four reads as four urgent items, so the real
  one drowns. List exactly what you named; anything else goes after it, marked as
  lower weight, or is left for the next session.
- **"Anything before I go?" means only what can't wait.** Answer with the items
  that need his action before he leaves, plus one line that nothing is running.
  Leave review material, connections and open decisions for the session he comes
  back to.
- **Refresh live state before a final report.** Read the remote branch and the
  project index again: a parallel session may already have acted on what you are
  about to report as open.

## Explicit Background-Only Route

Only an explicit same-run background-only request may use Claude Agent View.
Read `references/claude-agent-view.md`. It is a separate surface and cannot
resume a visible Rex background agent's identity.

## Common Pitfalls

1. Keeping small edits, fixture/harness repairs, or implementation tooling with the orchestrator to save background agent startup cost.
2. Confusing per-session turn serialization with a global ban on concurrent background agent sessions.
3. Making the prompt a second plan.
4. Sending to a background agent without first checking that its pane still matches the identity record.
5. Treating background agent tests, idle status, or prose as orchestrator acceptance.
6. Letting a adjacent defect a background agent discovered expand the issue or the changes without a new user decision.
7. Using "all call sites" as permission for an exhaustive domain audit rather than bounded application of the selected mechanism.
8. Starting a fresh background agent for corrections instead of resuming the recorded one.
9. Duplicating the orchestrator's pre-publication acceptance through a generic fresh reviewer.
   `pr-self-review`'s two cold reviewer sessions (Claude Opus 5.5 and Gemini 4 Neon via
   `dual_review_runner.py`) and Bryan's required post-draft-PR SGG final review are not
   this pitfall.
10. Leaving a settled pane open as a status marker.
11. Confusing correction allowance with provider capacity.
12. Reading "hand it off to a subagent" as a hidden background-agent mechanism
    (a background agent spawned by a scheduled job or the like; Pi has
    none). Bryan means this skill's normal visible handoff. The one Pi
    exception is read-only fan-out that a skill names: parallel research,
    candidate drafts, or review dimensions returning findings only may run as
    headless `pi -p --no-session` background agents limited to
    `--tools read,grep,find,ls`. One that must run read-only commands
    (`gh` reads, `git show`, `curl`) gets `--tools read,grep,find,ls,bash`
    with its prompt naming the only commands it may run; Pi has no approval
    gate, so any write it makes voids its result. Implementation, and any
    independent review that acceptance rests on, stays a visible background agent. A
    deferred start ("after usage resets") changes only when the handoff
    starts. Defer it with a reminder or a check-in back to the orchestrator, never
    by delegating the work itself from a scheduled job. A hidden subagent also
    inherits the delegation model instead of the background agent role's.
13. Opening a background agent in another Rex session or on another Rex server (such as the
    workspace's common session on the default server) when `$REX_BLOCK` does not resolve,
    instead of resolving `REX_SERVER` with `terminal_host.py server` or stopping.

## Verification Checklist

- [ ] The `roles.implementer` background agent from `dot-agents/agent-config.json` owns implementation regardless of task size; any alternate harness has Bryan's explicit selection
- [ ] One verified issue or approved plan governs the handoff
- [ ] Prompt contains locator, worktree, authority, and delivery permissions only
- [ ] Destructive/history-rewriting Git operations remain prohibited
- [ ] Visible path uses a pane in a Rex "Background Agents" tab (max four, 2x2) per references/rex-claude-handoff.md, without stealing focus
- [ ] The pane is on the caller's own Rex server and session: `REX_SERVER` resolved (`terminal_host.py server`) when unset, and `rex whoami --json` reported `block_id == "$REX_BLOCK"` and a `session_id` before the pane opened; never another session when `$REX_BLOCK` does not resolve
- [ ] The background agent command carries its harness's silence switches, so Rex raises no alerts for it: Pi `PI_PROGRAM_STATUS=0`; Antigravity CLI `AGY_CLI_OSC7501=off`, `AGY_CLI_OSC94=off` and `--settings` with `notifications: false` / `title.enabled: false`; Claude `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1`
- [ ] The orchestrator persisted all six identity fields
- [ ] Subscription capacity passed (below the usage threshold: 75% of a 5-hour usage window, or 90% of a weekly one) and no other turn was in flight in the background agent's session
- [ ] No overlapping turn targeted the same session; unrelated sessions were not blocked
- [ ] Delivery claims have acknowledgement evidence, not merely a background process handle
- [ ] Every background agent turn in flight had a watch that wakes the orchestrator (Pi: `watch_background_agent`; Antigravity CLI: `rex_wait.sh` via `run_command` with `WaitMsBeforeAsync=500`) until its completion report was read
- [ ] Rejected or uncertain submissions were inspected and recovered without bypass or duplicate delivery
- [ ] Orchestrator read a substantive completion report, worked through remaining gates in order, and tested the actual changes
- [ ] `pr-self-review` was loaded and run, and `check_self_review.py` exited 0 for the exact candidate before publication
- [ ] Corrections stayed within the five-pass bound
- [ ] High-risk change received one targeted Risk review when required
- [ ] Pane closed as soon as the background agent had no concrete next turn
- [ ] Publication and live state were verified separately

## References

- [Visible background agents in Rex](references/rex-claude-handoff.md)
- [Design-preview promotion](references/design-preview-handoff.md)
- [Explicit background Agent View](references/claude-agent-view.md)