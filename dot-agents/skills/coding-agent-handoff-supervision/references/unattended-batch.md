# Running an unattended multi-workstream batch

When Bryan approves a queue of issues to run while he is away (an overnight
batch), follow this shape:

- **Record the batch.** Write its order, authority (merge-once-cleared or
  stop-at-PR), concurrency limit and live-uptake rule in the workspace's vault before
  dispatch. Change that record, not just the chat, when a decision changes
  mid-run.
- **Workstreams by shared files.** Issues that touch the same files run serially in one
  workstream. Independent workstreams all run in parallel. Bryan sets no cap on how many
  builders run at once (2026-10-23); only the usage threshold in `SKILL.md` step 3 limits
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
  says. Watch every workstream as "Wait on the completion report" in `SKILL.md` step 4 says (Pi:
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
  recommendation read as manufactured blockers.
- **Don't hold work for a date without a reason.** Run authorized work now
  unless a concrete dependency or harm needs the wait. "Run after the window
  closes" for experiments that needed nothing from the window cost a day of
  back-and-forth before Bryan ended it.
- **Absolute scratch paths across calls.** Write PR bodies and comment drafts to
  an absolute path, never `$TMPDIR`: with the harness's file-write tool (Pi's `write`) into the issue's
  state directory (`<state directory>/<name>.md`). Tool
  calls can see different `TMPDIR` values, and a missing body file makes
  `tea pr create` publish an empty description silently. Read the body back
  after creating the PR.
