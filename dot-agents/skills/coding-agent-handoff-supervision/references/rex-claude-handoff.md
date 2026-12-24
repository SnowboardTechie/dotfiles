# Visible background agents in Rex

A Pi, Antigravity CLI (`agy`) or Hermes CLI session in a Rex pane starts and supervises its
background agent (`roles.implementer` in `dot-agents/agent-config.json`, at present Pi) with the
`rex` CLI directly, and does these checks by hand: identity record, capacity limit, one
turn per session, settlement, close. Everything else in the skill (assignment file,
one-line prompt, permissions, orchestrator acceptance, correction bound) is unchanged.
Verified end to end (start, settle, close) on durable-pi-workspace#278's
layout prototype, 2026-11-02.

## Which harness you are in

Pi's and the Antigravity CLI's tool shells carry `REX_BLOCK` and `REX_BIN_DIR` directly
(`REX_SERVER` too, except under a custom Rex server that leaves it unset: see below):
`echo $REX_BLOCK` answers it, and empty means no caller pane. Rex no longer
exports `REX_SESSION` (dropped in Server & CLI 0.1.0-preview.23); nothing here
needs it. The rest of this section applies only to Hermes.

Hermes tools run under the gateway, so the tool shell may have no `REX_*` of
its own. Hermes's `terminal.client_env_passthrough` usually puts the `REX_*`
values in the tool shell already; check `echo $REX_BLOCK` first.
Otherwise find this session's CLI process as SKILL.md describes and read it with
`python3 ~/code/dotfiles/dot-agents/lib/terminal_host.py PID`: a non-empty
`REX_BLOCK` means Rex; use this page. Without it there is no caller
pane and no visible background-agent route.

The binary is not on PATH: `REX="$REX_BIN_DIR/rex"`. `"$REX" whoami --json`
confirms the pane still exists and gives its `session_id` (record it as
`background_agent_rex_session`).

**Find the caller's Rex server before any other `rex` command.** A custom Rex server
(`rex server run --listen unix://...`, such as a dedicated host for one workspace)
that was started without `REX_SERVER` in its own environment leaves `REX_SERVER`
unset in its panes. Bare `rex` then talks to the default server, where `$REX_BLOCK`
does not exist: `whoami --json` omits `session_id` and `block_id`, and `window ls`
fails with `requires one session`. When `REX_SERVER` is empty, resolve it from the
enclosing `rex server run` process and export it:

```sh
if [ -z "${REX_SERVER:-}" ]; then
  REX_SERVER=$(python3 ~/code/dotfiles/dot-agents/lib/terminal_host.py server)
  if [ -n "${REX_SERVER:-}" ]; then export REX_SERVER; fi
fi
WHO=$("$REX" whoami --json)
python3 -c 'import json,sys; d=json.loads(sys.argv[1])
sys.exit(0 if d.get("block_id") == sys.argv[2] and d.get("session_id") else 1)' "$WHO" "$REX_BLOCK" ||
  { echo "rex whoami does not resolve REX_BLOCK on this server: stop"; exit 1; }
```

`REX_SERVER` must be in the environment, never `rex -S <endpoint>`: Rex 1.0.1's
`whoami --json` reports `session_id` and `block_id` only when `REX_SERVER` is set.
Verify `block_id == "$REX_BLOCK"` and a non-empty `session_id` before any
`window ls` or pane creation; if they don't hold, stop (see Failure rules).

Every command below runs in the orchestrator's own Rex session, so none passes
`-s`: with no `-s`, `rex` uses the session holding `$REX_BLOCK` (as
`rex skill show` does). Pass `-s "$REX_BLOCK"` only to make that explicit; a
block ID works anywhere a session does. Put `--` before the text of every
`rex send`, so text starting with `-` is never read as a flag.

## Start

**Background agents never open in the orchestrator's own tab**: a split beside the
orchestrator's pane squeezes the chat Bryan reads. They open in the orchestrator's "Background Agents" tabs, in the same
session, without taking focus:

- **Tabs.** The first is the caller tab's label plus " Background Agents" (for example
  "Pi Durable Background Agents"); when it is full the next is "... Background Agents 2", then
  3. A tab holds at most **four** background agents.
- **Layout: 2x2.** The first background agent is the tab's own root pane. Each later one
  splits the largest pane, right when it is at least as wide as tall, otherwise
  below: 2 side by side, 3 with the left column split, 4 a square grid. A closed
  background agent's quadrant is refilled first. Never stack background agents with `--split=below`
  on a fixed anchor; that is the column of thin panes this rule replaces.
- **No empty shell.** A new tab is created *with the background agent's command*, so its
  root pane is the background agent. Never `window new` without a command and then
  split: the tab's initial shell is left idle and the grid starts one short.
- **One "Background Agents" tab set per orchestrator,** so many orchestrators can run at
  once while Bryan talks only to them. Read-only research and briefing agents
  also run as visible background agents here, not as hidden background delegations.
- **Never** `split -b "$REX_BLOCK"`. A background agent started in the wrong place can be
  moved without stopping it: `"$REX" block move <block> right
  <a block in the "Background Agents" tab>`.

`scripts/rex_background_agent_pane.py` makes the choice from the live layout (tested in
`tests/test_rex_background_agent_pane.py`): it prints `{"action":"new","tab_label":…}`
or `{"action":"split","anchor":…,"direction":…}`. Run it right before each
start, never from a cached layout:

```sh
S=<issue state directory>; W=<worktree>; NAME=<agent name, e.g. sgg-278-layout>
SK=~/code/dotfiles/dot-agents/skills/coding-agent-handoff-supervision
# Model and thinking come from roles.implementer in dot-agents/agent-config.json; never restate them here.
read -r MODEL THINKING < <(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import agent_config as c
i = c.get_implementer(); print(i["model"], i["thinking"])' ~/code/dotfiles/dot-agents/lib)
[ -n "$MODEL" ] && [ -n "$THINKING" ] || { echo "agent config unreadable: stop"; exit 1; }
# One Claude login everywhere (the default; the personal subscription was retired 2026-12).
usage=$(env -u CLAUDE_CONFIG_DIR "$SK/scripts/claude-usage.sh")
cap=$(printf %s "$usage" | grep -oE '[0-9]+%' | head -1 | tr -d %)
# The usage threshold is 75% of a 5-hour usage window and 90% of a weekly one (Bryan, 2026-11-14).
case "$usage" in *weekly*) threshold=90 ;; *) threshold=75 ;; esac
[ -n "$cap" ] && [ "$cap" -lt "$threshold" ] || { echo "capacity $cap (usage threshold $threshold): stop"; exit 1; }
UUID=$(uuidgen | tr A-Z a-z)
# Same Rex server and session as the caller, checked as in "Which harness you are in".
[ -n "${REX_SERVER:-}" ] || REX_SERVER=$(python3 ~/code/dotfiles/dot-agents/lib/terminal_host.py server)
if [ -n "${REX_SERVER:-}" ]; then export REX_SERVER; fi
python3 -c 'import json,sys; d=json.loads(sys.argv[1])
sys.exit(0 if d.get("block_id") == sys.argv[2] and d.get("session_id") else 1)' "$("$REX" whoami --json)" "$REX_BLOCK" ||
  { echo "rex whoami does not resolve REX_BLOCK: stop"; exit 1; }
# Carry REX_SERVER into the background agent when set, so its own rex calls reach this server too.
AGENT=(env -u PI_CLAUDE_CODE_CONFIG_DIR -u CLAUDE_CONFIG_DIR ${REX_SERVER:+"REX_SERVER=$REX_SERVER"}
  PI_PROGRAM_STATUS=0 pi --name "$NAME" --session-id "$UUID"
  --model "$MODEL" --thinking "$THINKING" "@$S/<workstream>-prompt.md")
PANE=$("$REX" window ls --json |
  python3 "$SK/scripts/rex_background_agent_pane.py" --caller-block "$REX_BLOCK")
get() { python3 -c 'import json,sys;print(json.loads(sys.argv[1])[sys.argv[2]])' "$PANE" "$1"; }
if [ "$(get action)" = new ]; then
  "$REX" window new "$(get tab_label)" --focus=false \
    --keep-open -c "$W" --json -- "${AGENT[@]}" > "$S/<workstream>-rex-split.json"
  "$REX" block rename \
    "$(python3 -c 'import json,sys;print(json.load(sys.stdin)["block_ids"][0])' < "$S/<workstream>-rex-split.json")" "$NAME"
else
  "$REX" split -b "$(get anchor)" --split="$(get direction)" \
    --focus=false --keep-open --label "$NAME" -c "$W" --json -- "${AGENT[@]}" \
    > "$S/<workstream>-rex-split.json"
fi
```

`window new` has no `--label` for the pane, hence the `block rename`. Start
background agents one at a time (each start re-reads the layout); two starts racing on
the same layout can pick the same anchor. Verified in a scratch Rex session,
2026-11-02: four starts gave four equal quadrants, a fifth went to a new
"Background Agents 2" tab, a closed quadrant was refilled, and closing a tab's last
background agent removes the tab.

- **The `roles.implementer` harness is the background agent for everything** (Bryan,
  2026-11-10; Pi at present): implementers, reviewers, read-only research, from a Pi, an
  Antigravity CLI or a Hermes orchestrator. The command above is Pi's; if the config names
  another harness, stop and ask before improvising its command. Claude or Hermes runs only when
  Bryan explicitly selects it for that run (see "Other harnesses for background agents" below).
  The capacity check applies when `roles.implementer.requires_claude_capacity` is true.
- `@$S/<workstream>-prompt.md` makes the prompt file the first turn, so the turn
  starts with the pane; no typing into it. `--session-id` fixes the Pi
  session ID up front (Pi warns that no session with that ID exists yet and
  creates it). The transcript lands at
  `~/.pi/agent/sessions/--<worktree path with / as ->--/<time>_<UUID>.jsonl`;
  find it with `ls ~/.pi/agent/sessions/*/*_"$UUID".jsonl` once `capture` shows
  the turn running, and don't let a `set -e` script abort before the identity
  record is written. `pi --session "$UUID"` in the worktree
  reopens it later.
- **Pi has no approval gate.** It runs every tool call, so a background agent's limits
  are the assignment's prohibitions only. That fits work in Bryan's own
  repositories. When a task needs an approval gate or hard confinement, Pi
  can't give it: stop and ask Bryan, who may select a Claude background agent for it.
- **Background agents don't notify Bryan** (Bryan, 2026-11-03, 2026-11-10, 2026-12-17). Rex
  raises its "done" and "needs attention" alerts from OSC 7501 status reports (and the
  "Background Agents" tab shows working dots from them). Every background agent command
  carries its harness's silence switches:
  - **Pi:** `PI_PROGRAM_STATUS=0`, OSC 7501 being Pi's only Rex signal. Checked 2026-11-10:
    a finished Pi turn with the variable left `program_status` empty.
  - **Antigravity CLI (`agy`):** `AGY_CLI_OSC7501=off AGY_CLI_OSC94=off` plus a session-only
    `--settings '{"notifications":false,"title":{"enabled":false}}'` (bell and desktop
    notifications, and terminal titles). Checked 2026-12-17: without `AGY_CLI_OSC7501=off`,
    `agy` emits OSC 7501 `blocked`, `working` and `done` reports; with all of them, a full
    turn left `program_status` empty.
  - **Claude Code:** `CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` (checked 2026-11-03).

  The orchestrator watches background agents through the transcript and completion report,
  never Rex's alerts.
- **Silence the background agent, not the tab.** Rex's per-tab mute exists only in the
  Mac app (right-click a tab); there is no CLI or API for it, and writing its
  `Workspace.mutedTabs` preference while the app runs has no effect (checked
  2026-11-10).
- `--focus=false` keeps Bryan's focus; `--keep-open` keeps the pane readable
  after Pi exits. Record `background_agent_rex_window` as the "Background Agents" tab.
- The background agent spends the one Claude subscription, so the capacity check reads
  it. An empty capacity reading is a stop, never a pass. The usage line reports
  the 5-hour usage window when the subscription has one (e.g. `<icon> 72% ↻1:11`) and the
  weekly one when it doesn't (e.g. `<icon> 25% weekly ↻6d 3h`). Either way
  the first `NN%` is the utilization. The line begins with a non-ASCII icon,
  so an anchored `^ *[0-9]+` never matches; parse it with `grep -oE '[0-9]+%'`
  as above, and make any wait for capacity fail at once on an empty reading
  instead of looping.
- `roles.implementer`'s `model` and `thinking` in `dot-agents/agent-config.json` are the
  default (medium thinking set by Bryan, 2026-10-23). Set another model only when Bryan
  explicitly selects it, and a higher thinking level only when he asks; never add a fallback model.
- **Never pass `--no-extensions` to `pi` when using `claude-code/...` models.** The
  `claude-code` provider is loaded as a Pi extension; `--no-extensions` strips it and
  fails with `Model "claude-code/..." not found`.
- If the background agent doesn't reach a running turn, `capture` its pane before doing
  anything else, so a login or trust prompt isn't lost behind a generic
  failure. Startup prompts remain blockers unless the plan settles them. Never
  attribute a startup failure to unrelated active agents.

Then write `<workstream>-background-agent-identity.json` yourself: `background_agent_surface: "rex"`,
`background_agent_name`, `background_agent_pane_id` (the new pane's ID from
`.block_ids[0]`), `background_agent_rex_session`, `background_agent_rex_window`, `background_agent_kind:
"pi"`, model, thinking level, `background_agent_session_id` (the UUID, after
checking the `.jsonl` exists), `background_agent_transcript` (its path),
`background_agent_worktree_identity` (branch, git common dir, root),
`capacity_start_percent`, `closed: false`. Use a fresh path: never overwrite an
existing identity record, including a closed one.

### Other harnesses for background agents (explicit selection only)

**A Claude background agent** keeps the same placement, capacity limit and identity record, with
this command; its transcript lands at
`~/.claude/projects/<worktree path with / and . as ->/<UUID>.jsonl`
(about 20 s after start), and `rex_wait.sh` reads it too:

```sh
AGENT=(env -u CLAUDE_CONFIG_DIR ${REX_SERVER:+"REX_SERVER=$REX_SERVER"} CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1
  claude --permission-mode auto --model claude-opus-5-6 --effort medium
  --name "$NAME" --session-id "$UUID" "$(cat "$S/<workstream>-prompt.md")")
```

`CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1` is Claude's silence switch (checked
2026-11-03 with Claude Code 2.1.318). A new worktree may show Claude's "Yes, I
trust this folder" prompt: starting in the authorized worktree covers it, so
confirm the shown path in `capture`, then
`"$REX" send-key -b <block> down enter`. Nothing else is
answered this way. Close it with `/exit`; `claude --resume <UUID>` under the
same `CLAUDE_CONFIG_DIR` reopens it. Claude's prompt suggestions grey a
predicted next prompt into the input line (`capture --format=html` shows it at
`opacity: 0.5`); never read it as Bryan's answer or submit it.

**An Antigravity CLI (`agy`) background agent** keeps the same placement and identity
record, with this command (the pattern `dual_review_runner.py`'s `agy_rex_command` builds).
`sh -c` with `exec "$1"` keeps the prompt and the `--settings` object as positional
arguments, never spliced into the script, and leaves `agy` as the pane's foreground process:

```sh
SETTINGS=$(python3 -c 'import json,sys;print(json.dumps({"notifications": False,
  "title": {"enabled": False}, "trustedWorkspaces": [sys.argv[1]]}))' "$W")
AGENT=(env ${REX_SERVER:+"REX_SERVER=$REX_SERVER"} AGENT_HOOKS_DISABLE=1 PI_REX_NO_RENAME=1 AGY_CLI_OSC7501=off
  AGY_CLI_OSC94=off
  sh -c 'exec "$1" --model "$2" --settings "$3" --dangerously-skip-permissions --add-dir "$4" -i "$(command cat "$5")"'
  _ agy "$MODEL" "$SETTINGS" "$S" "$S/<workstream>-prompt.md")
```

`--settings` is session-only and never written to `settings.json`; `trustedWorkspaces`
names the worktree exactly, since `agy` doesn't inherit trust from a parent directory or
Git worktree. Its transcript lands at
`~/.gemini/antigravity-cli/brain/<conversation id>/.system_generated/logs/transcript.jsonl`
(or under `$ANTIGRAVITY_APP_DATA_DIR`). `-i` passes the prompt's contents, so find the new
conversation by a unique path inside the prompt (such as the completion report or plan path)
in its first `USER_INPUT`, reading `transcript_full.jsonl` when present, since
`transcript.jsonl` truncates long prompts. Pass `transcript.jsonl` to `rex_wait.sh`. Close it
with `/quit`.

**A Hermes background agent** uses the same placement with
`hermes chat --query-file "$S/<workstream>-prompt.md"` as the background agent command, as
`next-session` starts Hermes in Rex. It has no transcript `rex_wait.sh` reads,
so settle it on the completion report file plus `capture`. Wait for a `Divergence:` line in the completion report's
last section, with `rex_wait.sh`'s test, as a background job with `notify=true` (from
a Pi orchestrator, run this loop in the foreground with a `bash` timeout, since `watch_background_agent`
needs a transcript; from an Antigravity CLI orchestrator, run it through `run_command` with
`WaitMsBeforeAsync=500`):
`until test -f "$H" && awk '/^[ \t]*(```|~~~)/{fence=!fence; next} !fence && /^#{1,6}[ \t]/{found=0; next} !fence && /^(\*\*)?Divergence:/{found=1} END{exit !found}' "$H"; do sleep 60; done`
(add a cap). Independently check its smart approvals and no yolo mode first. A
Hermes background agent still notifies Bryan: OSC 7501, the bell and an OSC 9 desktop
notification at turn end and on prompts. No per-process switch exists; Bryan
accepted that for rare Hermes background agents (2026-11-03).

## Watch and settle

- Read the pane: `"$REX" capture -b <block> --trim | tail -40`.
- **Settled** means both: the transcript's last message is an assistant one
  that stopped without a tool call (`stopReason` `stop`; `error` and `aborted`
  also end the turn), and the last section of the assignment's completion report file
  has its `Divergence:` line. A turn that ends with a background shell still running
  can end before the completion report exists, so the completion report is the deciding signal.

  ```sh
  tail -40 "$T" | python3 -c '
  import json,sys
  last=None
  for l in sys.stdin:
      d=json.loads(l)
      if d.get("type")=="message": last=d["message"]
  print(last and last.get("role"), last and last.get("stopReason"))'
  ```
  `assistant stop` means the turn ended; `assistant toolUse`, `toolResult` or
  `user` means working.
- Wait with `scripts/rex_wait.sh <transcript> <completion report> <cap seconds>
  [marker]` (it reads Pi, Claude and Antigravity CLI `transcript.jsonl` transcripts alike), armed so settlement wakes the orchestrator: from Pi, the
  `watch_background_agent` tool (it runs this script in the background and wakes the
  session with its exit code and output); from the Antigravity CLI, `run_command` with
  `WaitMsBeforeAsync=500` and `NotificationTimeoutSeconds` just above the cap (the command
  backgrounds after half a second and its exit wakes the session reactively; never poll it in a
  loop); from Hermes, `terminal(background=true, notify=true)`. Arm it after every start and every
  typed turn, before ending your own turn. It polls every 60 s and also exits (code 2) when
  the turn has stayed ended about ten minutes with no completion report: a background agent waiting on a
  question or one that stopped early, so read the pane. It exits 3 when the
  last message is an unanswered user prompt or tool result and the transcript
  has been silent about eight minutes: the turn halted without ending and the
  pane sits idle
  at its prompt. A model safety-filter stop ("…safeguards stopped the response")
  looks like this. A wait keyed only on the turn ending sits until its cap while
  Bryan wonders why nothing moves. Read the pane, then send the same session one
  short continuation (not a correction pass). If exploit-style wording in the
  assignment tripped the filter, restate the work as defensive checks and tests.
  Never resend a prompt merely to regain a completion signal.
- **Watch a read-only reviewer the same way.** Its "completion report" is the summary
  file its assignment names; pass that path to `rex_wait.sh`, so exit 3 covers a
  halted review too.
- **Where `Divergence:` goes.** `rex_wait.sh` settles when the completion report's last
  section (everything after its last Markdown heading outside a code fence, or the whole
  file when it has none) has a line starting `Divergence:` or `**Divergence:**`. A list
  of differences under it, with or without a blank line, is fine, and so is a wrapped
  line. A `Divergence:` line above a later heading doesn't count: that is how a
  correction's new section stays unsettled until its own line is written. Until
  2026-11-24 the line had to be the report's last paragraph, and reports that put a
  bulleted list after `Divergence:` sat unsettled until the ten-minute fallback (exit 2).
  When a wait still exits 2 on a finished report, read the completion report by hand
  rather than resending.
- **A correction turn needs the marker** (its new section's heading, such as
  `"Correction 1"`): the wait needs the new section to exist before the old turn's
  `Divergence:` line stops counting, so without the marker it can settle on the old
  turn before the background agent has appended anything.
- Background shells load the interactive profile: use `test -f`, never `ls`,
  to check a path there, because an alias can swap `ls` for a tool that rejects
  the argument and kills the wait before it starts.
- **A background agent that backgrounds its own long check may not resume.** A background agent can
  start a long run (a full mutant search, a test suite) as a background shell,
  end its turn and promise to finish "once it reports". Put "run long checks in
  the foreground" in every assignment. When it happens anyway (`rex_wait.sh` exits
  2), send the same session one short continuation prompt to finish from the
  run's output. That is not a correction pass.
- A background agent blocked on a permission or question shows it in `capture`. Answer
  only what the governing plan already settles, through `rex send` and
  `rex send-key`; anything new goes to Bryan.
- **"Read outside the working directories."** (Claude background agents only.) The
  issue's state directory sits outside the worktree, so Claude asks before
  reading the completion report it must append to. Choose the narrowest yes, "Yes, but
  ask again next time" (`down down down enter`, after `capture` shows the path
  is the state directory). Never "keep allowing any reads". Pi doesn't ask.

## A second turn (correction)

One turn at a time per session: only after settlement, rerun the capacity
check, then type into the same pane and submit. Clear the input line first
(`"$REX" send-key -b <block> ctrl+u`): leftover text would
join the prompt. Afterwards, read the newest `user` message in the transcript
and check it is exactly your prompt.

Send a one-line pointer to the correction file, never the file's text. A long
multi-line `rex send` arrives truncated: on 2026-11-06 a 1.9 KB correction
reached a background agent as only its last ~500 characters, and the background agent (rightly) asked
for a resend instead of acting.

```sh
"$REX" send -b <block> -- "Read $S/<workstream>-correction-1-prompt.md in full and carry out Correction 1 exactly as written there."
"$REX" send-key -b <block> enter
```

Confirm a new `user` record in the transcript that it was accepted before you
report it delivered; `capture` can still show an empty prompt for several
seconds after a good submit. Then arm the watch with the marker (`watch_background_agent` from Pi, a backgrounded `rex_wait.sh` `run_command` from the Antigravity CLI), before ending your turn.

## Close

When no concrete next turn remains, quit the background agent (Pi: `/quit`) and close only the recorded
pane, then confirm it is gone:

```sh
"$REX" send -b <block> -- "/quit"
"$REX" send-key -b <block> enter
"$REX" block close <block>
"$REX" block ls --json | grep -c <block>    # expect 0
```

Mark the identity record `closed: true` with the end capacity. The transcript
stays at its path; `pi --session <UUID>` in the worktree reopens it later. (A Claude background agent exits with `/exit` instead.)

## What this does not give you

No turn lease or journal: two orchestrators could both type into the pane, so
one orchestrator owns each background agent and nothing else sends to it. No automatic
identity revalidation: before every `send`, `"$REX" block inspect <block>`
must still show the recorded label and tab.

## Failure rules

- Never edit an identity record to make a mismatch pass.
- Never switch providers when capacity or identity fails.
- Never target a globally focused pane when the caller's `REX_BLOCK` is
  unavailable.
- Never open a background agent in another Rex session or on another Rex server
  when `$REX_BLOCK` does not resolve. Resolve `REX_SERVER` with
  `python3 ~/code/dotfiles/dot-agents/lib/terminal_host.py server`; if
  `rex whoami --json` still does not report `block_id == "$REX_BLOCK"` and a
  `session_id`, stop and report the blocker. Never fall back to a named session
  (such as the workspace's common session on the default server) or `-s` elsewhere.
- Preserve partial repository bytes before closing a capacity-blocked background agent.
- Ask Bryan before answering a blocked approval or question that the governing
  plan doesn't already settle.
