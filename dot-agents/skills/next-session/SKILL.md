---
name: next-session
description: 'Use when Bryan asks to launch a next session or a fresh session ("launch it", "launch the next session", "start a fresh session"). Starts a session he drives (Antigravity CLI or Pi) in a Rex split beside this one, or in a new Rex tab when he asks for one, with the prompt as its first turn. Not for "hand off": that is a background agent this session starts and watches (coding-agent-handoff-supervision).'
---

# Next session

Many sessions end by suggesting what Bryan should say to the next agent. A Wayfinder ticket, for example, names the next decision on the map. This skill launches that session for him: it splits this session's Rex pane to the right (a vertical divider), or with `--tab` opens a new Rex tab in the same Rex session, starts a fresh session in the new pane (the Antigravity CLI, `agy`, or Pi: `--agent`, defaulting to `primary_harness` in `dot-agents/agent-config.json`), and seeds it with the suggested prompt as its first turn. Bryan then closes this session and carries on in the new one.

It hands over the **conversation**, not a background agent. The new session is Bryan's to drive; nothing here supervises it, reads its pane, or waits on it.

**Launching is not handing off.** Bryan's words decide which one he wants:

| He says | He means | Skill |
|---|---|---|
| "launch it", "launch a next session", "start a fresh session" | a session beside this one that **he** drives; nothing watches it | this one |
| "hand off", "hand this off", "handoff", "do a handoff" | a background agent **this session** starts, watches, and reports on | `coding-agent-handoff-supervision` |
| "give me the prompt", "I'll paste it" | the prompt text, nothing started | none: print it |

## When

- Only when Bryan asks for it ("launch it", "start the next one", "split and start it"). Suggesting the prompt is the default ending; launching is his call, because the new session starts working (and, on a map, claims a ticket) at once.
- Never for "hand off" or "handoff": see the table above.
- Only from a Pi or Antigravity CLI session inside Rex: the helper needs the caller's `PI_SESSION_ID` or `ANTIGRAVITY_CONVERSATION_ID` (a legacy Hermes caller's `HERMES_SESSION_ID` also works), and `REX_BLOCK` (Rex no longer exports `REX_SESSION`, and the helper doesn't need it). If the helper can't find this session's pane or you're outside Rex, give him the prompt to paste and say why.

## The prompt

Use the prompt you suggested, unchanged in meaning. It is a pointer, not a copy: name the map, issue, plan, or note by title and link, plus anything that doesn't autoload. Don't restate what the record already says.

The next session reads the prompt as Bryan's own words, since he launched it. Never add a stop-gate his rules don't have (e.g., his rule for new software is "security review **or** approval first" — a completed review clears it).

Write the prompt to a uniquely named file in `$TMPDIR` (e.g. `next-session-<name>.md`), never into a repository or the vault, and read it back before launching.

## Launch

```sh
S=~/code/dotfiles/dot-agents/skills/next-session/scripts/launch_next_session.py
python3 "$S" launch --prompt-file "$TMPDIR/next-session-<name>.md" --name <name> --dry-run
python3 "$S" launch --prompt-file "$TMPDIR/next-session-<name>.md" --name <name>
```

The dry run prints the plan, including `command`, the exact line it will type into the new pane.

- `--agent agy|pi`: which session to start. Omitted, it is `primary_harness` in `dot-agents/agent-config.json` (read through `dot-agents/lib/agent_config.py`; currently `agy`). A missing or invalid config, or a `primary_harness` the helper can't start, is refused rather than guessed. Pass `--agent` when Bryan names a harness.
- `--name`: short pane label (`[a-z][a-z0-9_-]{0,31}`), e.g. `wf-182`.
- `--cwd`: only when the next session belongs in another directory.
- `--focus`: only if Bryan asks (default keeps focus here so he reads the final report).
- `--tab`: open a new Rex tab instead of splitting beside this pane, when Bryan asks for a tab. The tab gets Rex's placeholder name; in a Pi session `pi-rex` replaces it with one drawn from the prompt, and an Antigravity session keeps it unless you give `--tab-label`.
- `--tab-label <label>`: name the tab yourself (implies `--tab`); only when Bryan gives a name. Empty labels, labels starting with `-` and labels with control characters are refused.
- `--model` and `--thinking`: override the started harness's defaults if needed (Pi takes `<provider/model>` and its thinking level).
- Antigravity CLI specifics (`--agent agy`), e.g. `--agent agy --model gemini-4-neon-xhigh --thinking xhigh`: `--model` takes an `agy models` slug; `--thinking` becomes agy's `--effort` (`none|low|medium|high|xhigh|max`). The pane's shell reads the prompt file into `agy -i` with `command cat` (an interactive `cat` alias can't change it), so the prompt is the first turn and the session stays open. `--fork` and `--skills` don't apply.
- `--fork <session.jsonl>`: start on a copy of that Pi session instead of a fresh one (`--agent pi` only; `--prompt-file` optional; used by `/split` and `/split-fork` in `dot-pi/agent/extensions/pi-split.ts`, which pass `--agent pi` themselves). An Antigravity caller has no Pi session file, so it is refused there.

The helper reads `REX_BLOCK` (`dot-agents/lib/terminal_host.py`; a legacy `REX_SESSION` is used when an older pane still has one) and passes it to `rex api call -s`, which attaches to the session holding that pane. Never scrape `ps eww` for Rex variables (`REX_BIN_DIR` contains spaces). If the split or tab opens but the start fails, leave the new pane open and print the manual command rather than opening a second one.

## Finish

Report the new pane (and tab, with `--tab`), its name, and the prompt it started with, then end the turn. Never close either pane. A launched session proves the first turn was submitted, not that its work completed.
