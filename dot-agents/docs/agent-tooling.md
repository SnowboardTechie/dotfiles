# Agent tooling notes

The full notes behind each row of the `WHERE TO LOOK` table in [AGENTS.md](../../AGENTS.md): what each piece does,
its rules and gotchas, its tests, and the incidents and trials that shaped it. `AGENTS.md` keeps one line per row
and links to the section here; keep both in step when a row changes.

## Omarchy

### Omarchy auto suspend

Task: Omarchy auto suspend.

Location: `omarchy/plugins/snowboardtechie.auto-suspend/` + `scripts/reconcile-omarchy-auto-suspend.sh`

Service-only Quickshell plugin with a version-controlled 45-minute timeout. It watches Omarchy's `~/.local/state/omarchy/indicators/stay-awake` state (so the stock indicator and `omarchy toggle idle` apply), uses `IdleMonitor.respectInhibitors = true`, and delegates pre-sleep locking to `omarchy-sleep-lock.service`. Keep it additive: link the plugin and add only its service ID to the existing `shell.json`; never replace Omarchy's idle service or edit `/usr/share/omarchy/`.

### Clipboard bridge

Task: Clipboard shared with the Apple devices.

Location: `omarchy/clipboard-bridge/clipboard-bridge.sh` + `scripts/reconcile-omarchy-clipboard-bridge.sh`

A systemd user service (`clipboard-bridge.service`) holds one SSH connection to a Mac and syncs the text clipboard both ways; the Mac's Universal Clipboard carries it on to the iPhone and other Macs. Nothing is installed on the Mac: the loop it runs is sent as the SSH command and polls the pasteboard once a second. The Mac's SSH hostname is machine-local, on the first line of `~/.config/clipboard-bridge/host` (never in this public repo); without that file the reconciler skips. Text only, 1 MB cap, password-manager entries skipped on both sides (`x-kde-passwordManagerHint` here, `org.nspasteboard.ConcealedType`/`TransientType` on the Mac). Runs beside Omarchy's own clipboard history, which it doesn't touch. Tests: `bash tests/test-omarchy-clipboard-bridge.sh`.

## Agent skills

### Shared agent skills

Task: Add a shared agent skill.

Location: `dot-agents/skills/`

The skill pool shared by Shared/Claude/Pi/OpenCode; curate which harness gets it in the `*_SKILLS` arrays in `scripts/reconcile-agent-skills.sh`. Never give one a name Matt Pocock's promoted skills hold: his are linked into the same Shared, Claude Code, and OpenCode directories, and in Pi a pool copy can win over his. See `dot-agents/README.md`

### Antigravity CLI settings

Task: Antigravity CLI settings.

Location: `scripts/reconcile-antigravity-settings.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`)

`~/.gemini/antigravity-cli/settings.json` holds both user preferences and machine-local runtime state (`trustedWorkspaces`, per-machine `permissions.allow`, active model), so it is never stowed or symlinked. The reconciler merges `toolPermission: "always-proceed"`, `agentMode: ""` (explicit `default` mode: avoids the misleading `accept-edits` indicator while preventing `agy` `v1.5.7+`'s omitted-key `"auto"` default from enabling the terminal sandbox; `"default"` is rejected by `agy` and `""` survives `agy` saves), `allowNonWorkspaceAccess: true`, `artifactReviewPolicy: "always-proceed"`, and additive `permissions.deny` catastrophic-command guardrails in place, and unsets `enableTerminalSandbox` if set to a non-false value (omitting `false` so it never fights `agy`'s `omitempty` startup normalization). Preserves all other keys, rules, and `0600` mode; refuses to replace symlinks. Skips when neither `agy` nor `~/.gemini/antigravity-cli` exists. Tests: `bash tests/test-reconcile-antigravity-settings.sh`.

### Worktree guard

Task: Worktree guard for work repos.

Location: `dot-claude/scripts/require-worktree.sh` + its `PreToolUse` entry in `dot-claude/settings.json`

Denies tracked-file edits, commits, in-place branch switches, and `gh pr checkout` in the primary checkout of repos whose `origin` is GitHub `HHS/`, `common-grants/`, or `agilesix/` (`GUARDED_ORIGIN`). Gitignored files and linked worktrees pass. Keys off the edited file's repo, not the session cwd. Bash parsing is split-on-separators, not a shell parser. Claude Code only; other agents are unguarded. Tests: `bash tests/test-require-worktree.sh`.

### Retired agent memory

Task: Retired agent memory (Hindsight, context-mode, claude-mem).

Location: `scripts/retire-agent-memory.py`

Retired 2026-09-29; no replacement. Agents use harness-native memory (Claude auto-memory, Hermes `MEMORY.md`/`USER.md`) plus project vaults and the `~/second-brain` vault. The helper (`--check`/`--apply`, run by `setup-platform-configs.sh` and `setup-omarchy.sh`) removes only those tools' known hooks, plugins/marketplaces, MCP servers, and Pi/OpenCode entries from machine-local JSON; it never deletes data dirs or native memory and only reports leftovers. Tests: `python3 tests/test-retire-agent-memory.py`. Do not reintroduce a Hindsight installer or plan registry — exact plans stay in Git.

### Resumable state

Task: Where skills keep resumable state.

Location: `dot-agents/lib/agent_state.py`

`{primary checkout}/.agent-work/<skill>/<key>/` (issue-work, issue-create, pr-self-review, teammate-pr-review). An existing legacy `{primary checkout}/.hermes/<skill>/<key>/` is resumed in place, never moved: recorded files hold absolute paths into it. Both are ignored globally (`dot-config/git/ignore`) and here. Worktrunk's `copy-ignored` hook skips both (`dot-config/worktrunk/config.toml`), so a new worktree never holds earlier review reports. The issue-work context validator admits either root. Tests: `python3 tests/test-agent-state.py`.

### Skill launches into Rex

Task: Skill launches into Rex.

Location: `dot-agents/lib/terminal_host.py`

Shared host detection for skill scripts that open panes for other agents: Rex from `REX_BLOCK`, else none (`REX_SESSION` is optional and legacy: Rex stopped exporting it in 0.1.0-preview.23, and every `rex` command taking `-s` accepts the block ID instead). Rex's `rex` isn't on PATH; the helper falls back to `$REX_BIN_DIR/rex`. `next-session` uses it (splitting beside the caller, or a new tab with `--tab`); tests in `tests/test-next-session-launch.py`. Herdr was retired 2026-11-03; don't reintroduce a Herdr host.

A custom Rex server (`rex server run --listen unix://...`) started without `REX_SERVER` in its own environment leaves `REX_SERVER` unset in its panes, so bare `rex` asks the default server, which doesn't hold `$REX_BLOCK`. `discover_rex_server` walks the process's ancestors (at most 16) to the nearest `rex ... server run` and returns its `--listen` endpoint, using the same parsing as `rex-namer.ts`; `rex_env` fills `REX_SERVER` from it when unset, `detect()` records it as `Host.server`, and `Host.env()` gives the environment for `rex` calls. `python3 dot-agents/lib/terminal_host.py server [pid]` prints the endpoint for shell procedures. The endpoint always goes to `rex` through `REX_SERVER` in the environment, never `rex -S`: Rex 1.0.1's `whoami --json` reports `session_id` and `block_id` only with `REX_SERVER` set. Callers: `pr-self-review`'s `dual_review_runner.py` (recorded as `rex_server` in each identity file), `next-session`'s `launch_next_session.py`, `draw-it`'s `show.py`, and `coding-agent-handoff-supervision`'s Rex procedure, which stops rather than opening a background agent in another Rex session or server when `$REX_BLOCK` does not resolve. Tests in `tests/test-terminal-host.py`.

### Watch video

Task: Watch a video Bryan links.

Location: `dot-agents/skills/watch-video/` (in `COMMON_SKILLS`) + `dot-agents/GLOBAL-CORE.md`

Agents kept answering video links from articles and search snippets because Pi's `fetch_content` YouTube mode needs a Gemini key or a Chrome Google login this Mac lacks. `scripts/get_video.py URL DIR [--frames N]` gets the video's own captions through `uvx yt-dlp` (with `--js-runtimes node`, `--remote-components ejs:github` and curl_cffi; without them YouTube extraction fails), and when YouTube answers the caption endpoint with HTTP 429, as it did from this Mac on 2026-11-20, downloads the audio and transcribes it with `mlx-whisper` large-v3-turbo (36-minute video: about 70 s). Also writes `meta.json` (length, chapters) and evenly spaced frames via ffmpeg. The skill says to read the whole transcript first and, if every route fails, to stop and tell Bryan rather than substitute coverage. Tests: `python3 -m unittest tests/test-watch-video.py`.

### Draw it

Task: Draw a picture in a Rex pane.

Location: `dot-agents/skills/draw-it/` (in `SHARED_SKILLS`, so Pi, the Antigravity CLI and Claude Code all get it)

`scripts/show.py` splits the caller's pane and draws a PNG there with the kitty graphics protocol; standard library only, Rex found through `terminal_host.py`. The pane process stays alive to redraw on resize. Rex leaves an unfocused new pane at 80x24 with no owner, so `show.py` sizes it from the caller's pane via the block `resize` method. Drawing is a throwaway Pillow script run with `uv run --with pillow`; `scripts/example.py` holds the sizes Bryan confirmed readable. Tests: `python3 -m unittest tests/test-draw-it.py`.

## Agent rules and configuration

### Global agent rules

Task: Global agent rules, every harness.

Location: `dot-agents/GLOBAL-CORE.md`, linked by `scripts/reconcile-agent-rules.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`)

One rules file for every harness, linked to `~/.pi/agent/AGENTS.md`, `~/.claude/CLAUDE.md` (Claude Code's user-level file keeps that name), `~/.gemini/config/AGENTS.md` (on macOS, with `agy` on `PATH`, or where `~/.gemini/antigravity-cli`, `~/.gemini/antigravity`, `~/.gemini/config/config.json` or an existing rules link is present, never a bare `~/.gemini` or `~/.gemini/config/skills`; `RECONCILE_ANTIGRAVITY_RULES=1|0` forces it), `~/.config/opencode/AGENTS.md` (not on Gnarbox: `RECONCILE_OPENCODE_SKILLS=0` removes only a link this repository made) and, when it already exists, `~/.pi/pstack/AGENTS.md`. Until 2026-12-16 four per-harness copies (`dot-pi/agent/AGENTS.md`, `dot-gemini/config/AGENTS.md`, `dot-claude/CLAUDE.md`, `dot-config/opencode/AGENTS.md`) restated it and drifted; they were merged into this file with no rule dropped, and the reconciler repoints links to any of them (in any checkout, even dangling) at it. An identical regular file becomes the link; any other file or link is foreign and kept. Harness-specific notes sit in its `## Harness notes`. The Antigravity CLI silently truncates a rules file past 24,000 bytes, so the reconciler fails closed above that and `tests/test-agents-md-budget.py` holds it under. Which model fills a role is never written here: it points at `dot-agents/agent-config.json`. Tests: `bash tests/test-reconcile-agent-rules.sh`.

### Central agent config

Task: Central agent config: which harness and model fill each role.

Location: `dot-agents/agent-config.json`, read by `dot-agents/lib/agent_config.py` (Python) and `dot-agents/lib/agent-config.ts` (TypeScript)

The one place that names the primary harness and each role: `implementer` (background agents), `reviewers.opus` and `reviewers.neon` (the two blind cold PR reviewers: harness, `surface` `rex` or `headless`, model, thinking, `model_match` for provenance, whether a Claude capacity check applies), `namer` (the local Ollama model that names Rex panes) and `classifier` (TypeSafe's Jev). Both readers validate the schema and fail closed rather than fall back to a hardcoded model. Both reviewers default to `surface: "rex"`, visible panes in the orchestrator's Background Agents tab (Bryan, 2026-12-16); `dual_review_runner.py launch --headless` still runs either unattended. `AGENT_CONFIG_PATH` points tests at a fixture. Tests: `python3 tests/test-agent-config.py`, `node --test tests/test-agent-config.ts`.

### Antigravity hooks and status line

Task: Antigravity hooks and status line.

Location: `dot-gemini/config/hooks.json` + `dot-agents/hooks/agy-rex-hook.ts` + `dot-agents/hooks/agy-guardrails-hook.ts` + `dot-agents/scripts/agy-statusline.sh`, linked by `scripts/reconcile-antigravity.sh` (run by `setup-platform-configs.sh` after `reconcile-antigravity-settings.sh`, and by `setup-omarchy.sh`)

`hooks.json` follows the schema the `agy` binary documents: named hooks, flat handler lists for `SessionStart`, `PreInvocation` and `Stop`, and `matcher` groups for `PostToolUse`. `rex-session` runs the Rex hook on `SessionStart` (Rex briefing, signed OSC 7577 Program Resume reporting to the enclosing `agy` process's TTY when `OSC7577_TOKEN` is set) and `PreInvocation` (re-reports OSC 7577 at `invocationNum == 0` so `/resume` or `/new` updates Rex, and starts the shared namer detached). `guardrails` runs the guardrails hook on `PostToolUse` for `run_command`, `write_file` and `edit_file` (the tool names real transcripts carry) and on `Stop` (the background-agent watch, the self-review gate, the stream rules, then the vault check). Commands name `$HOME/code/dotfiles/...`, the compatibility path; every hook fails open, and `AGENT_HOOKS_DISABLE=1` turns them off (headless cold reviewers set it). The reconciler links `~/.gemini/config/hooks.json`, repoints a link to `dot-gemini/config/hooks.json` in another checkout, replaces an identical copy, keeps anything else, and skips unless `agy` is on `PATH` or `~/.gemini/antigravity-cli`, `~/.gemini/antigravity`, `~/.gemini/config/config.json` or a `hooks.json` link exists (a bare `~/.gemini` or `~/.gemini/config/skills` is not enough); it never touches `~/.gemini/antigravity-cli/settings.json`. The status line is optional and only reported: `/statusline ~/code/dotfiles/dot-agents/scripts/agy-statusline.sh` (stacked with the default) prints `Claude 42%` (or `… weekly`) from the cache `claude-usage.sh` writes, and prints nothing when that cache is missing, corrupt, over 15 minutes old or past its reset; it makes no network call. Tests: `bash tests/test-reconcile-antigravity.sh`, `node --test tests/test-agy-rex-hook.ts`, `node --test tests/test-agy-guardrails-hook.ts`.

### Shared cores

Task: Logic shared by Pi's extensions and the Antigravity hooks.

Location: `dot-agents/lib/` — `rex-namer.ts`, `background-watch-core.ts`, `self-review-core.ts`, `stream-rules-core.ts`, `vault-capture-core.ts`, `agent-config.ts`

Each Pi extension (`pi-rex.ts`, `background-agent-watch.ts`, `self-review-gate.ts`, `stream-rules.ts`, `vault-capture.ts`) is a thin adapter over one of these, and so are the two Antigravity hooks, so a rule changes once for both harnesses. Pi's adapters re-export the old public names. The hooks import them with Node's type stripping, so the cores stay erasable TypeScript (no enums, no parameter properties). Tests: each extension's and hook's test under `tests/`.

## Pi

### One Claude login

Task: One Claude login, no work/personal split.

Location: `dot-pi/agent/extensions/pi-subscription.ts` (linked by `scripts/reconcile-pi-extensions.sh`)

There is exactly one Claude login: Claude Code's default (`~/.claude`, the Agile Six Team seat), in every directory, for `pi`, `claude`, `/split`, the next-session launcher, Rex background agents and the cold reviewers. Bryan's personal subscription was cancelled; the directory-based `pi()`/`claude()`/`hermes()` wrappers went 2026-12-09 and every remaining `--subscription personal|work` option, `~/.claude-personal` route and pi-bots `subscription` field went 2026-12-11. Never reintroduce a second Claude config dir or a choice of subscription. Launchers that start Pi or Claude unset `PI_CLAUDE_CODE_CONFIG_DIR`/`CLAUDE_CONFIG_DIR` rather than set them (setting `PI_CLAUDE_CODE_CONFIG_DIR` to `~/.claude` breaks pi-claude-code). The footer shows plan usage and the last-sent time, never a subscription name, right-aligned on its bottom line, each percentage green below 50%, yellow from 50% and red from 80% (2026-12-17). Pi puts extension statuses on a left-aligned line, so the extension wraps Pi's built-in footer, found through the TUI, and falls back to `setStatus` where it can't find it; `/subscription` prints the account Claude Code reports. Google AI Ultra (`google-ai-ultra`, `interactions:createPerUserQuota`) exposes no remaining-quota header, SSE field, or API yet during Google's third-party pilot (checked 2026-12-11 against docs and live responses; "A usage meter is coming soon"), and Bryan decided to leave `pi-subscription.ts` unchanged until Google ships one rather than estimate usage locally (see `vault/decisions/2026-12-11-google-ai-ultra-footer-usage.md`). Tests: `bash tests/test-pi-subscription-wrapper.sh` (no `pi`/`claude`/`hermes` shell wrapper, no config dir in any directory) and `node --test tests/test-pi-subscription.ts`.

### Pi Claude Code

Task: Pi reaching Claude on the plan, not extra usage.

Location: `scripts/reconcile-pi-claude-code.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`)

Pi's built-in `anthropic` provider with a subscription login is third-party use that Anthropic bills per token as extra usage; Pi warns about it at startup. The `https://github.com/earendil-works/pi-claude-code` package's `claude-code` provider runs the Claude Code CLI and counts against the plan. The reconciler `pi install`s that package, switches an unset or `anthropic` `defaultProvider` to `claude-code` (other explicit choices stay), and only reports a direct Anthropic login in `auth.json` (remove with `/logout`). Skips without `pi` or `claude`. Tests: `bash tests/test-reconcile-pi-claude-code.sh`.

### Pi packages

Task: Third-party Pi packages: web search, hashline edits.

Location: `scripts/reconcile-pi-packages.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`)

Exact npm pins in the script's `PACKAGES` list, so any model Pi runs (Claude, Codex, Ollama) gets them; never lean on one provider's own tools such as Claude Code's WebSearch. `pi-web-access` adds `web_search`, `fetch_content`, `get_search_content` and `source_check` (Pi has none, and curl to search engines gets bot challenges); keyless search goes through Exa's public MCP endpoint, provider keys only in machine-local `~/.pi/agent/web-search.json`. `@deathbeam/pi-hashline` replaces `read`/`edit`/`grep` with line-hash anchored versions (its `grep` needs `rg`); in a 2026-11-16 trial of the same edit task (tab and space indents, trailing spaces) local Qwen went from 3 of 7 runs correct with 78 bash fallbacks to 5 of 7 with 2, Gemma kept 5 of 5 with about half the output tokens, and Claude Haiku and Codex Luna were unchanged. Pi doesn't auto-update an exact pin, so bumping a version is a reviewed change (Matt Pocock's skills are not a Pi package and advance by themselves, see [Matt Pocock skills](#matt-pocock-skills)); the reconciler swaps out other versions of a listed package. `pi-lens` (diagnostics on every write) was tried and left out: its TypeScript server never started against Nix's `typescript-language-server`, and by default it downloads about 40 linters and language servers into `~/.pi-lens`. Tests: `bash tests/test-reconcile-pi-packages.sh`.

### pstack agent directory

Task: pstack's own Pi agent directory, for unattended builds.

Location: `scripts/reconcile-pi-pstack.sh` (run by `setup-platform-configs.sh`) + `dot-agents/pstack-forgejo/pstack-models.md`

The pi-bots ticket runner starts unattended builds with `PI_CODING_AGENT_DIR=~/.pi/pstack`. That directory is kept apart from `~/.pi/agent` on purpose: 66 of the pstack port's 67 skills are model-invocable, so installing it into `~/.pi/agent` would load them into every Pi session and bot. The reconciler never touches `~/.pi/agent`. It installs (with `pi install`, `PI_CODING_AGENT_DIR` set) pi-claude-code and the port `git:github.com/michael-denyer/pstack-claude@<commit>`, the commit read from `dot-agents/skill-sources/pstack-claude.json` (another pin of the port is removed); sets `defaultProvider` `claude-code` and `defaultModel` `claude-opus-5-6`; links `pstack-models.md` to the tracked sheet (a link, so an edit here is live there; the port reads it with `readFileSync`, which follows links) and `AGENTS.md` to the global rules `dot-agents/GLOBAL-CORE.md` (as `scripts/reconcile-agent-rules.sh` does once the directory exists), repointing its own links from another checkout and links to the retired `dot-pi/agent/AGENTS.md` and keeping any other file or link there; and creates `auth.json`, mode 600, with the `opencode-go` key as `!cat "$HOME/.secrets/opencode-api-key"` only when it is absent. An existing `auth.json` is never rewritten or printed; one without the entry is reported. `PI_PSTACK_DIR` overrides the directory. Skips without `pi` or `claude`. `models.md` beside the sheet records what each line was proven with. Not run by `setup-omarchy.sh`. Tests: `bash tests/test-reconcile-pi-pstack.sh`.

### Stream rules

Task: Stream rules: Bryan's standing corrections, enforced.

Location: `dot-pi/agent/extensions/stream-rules.ts` (linked by `scripts/reconcile-pi-extensions.sh`)

After oh-my-pi's "time-traveling stream rules". Each rule is a regex for something Bryan keeps correcting (an issue or PR number the reply links nowhere, coined labels like "lane A", localhost links and `file://` web pages, "yes" with open items). When a finished reply with no tool calls matches, the `turn_end` boundary drops it from context, adds the rule as a hidden message, and continues so the model writes it again; Pi's abort is a hard stop, so this checks the finished reply rather than cutting the stream. Code, inline code and Markdown link text are ignored. When unlinked numbers are the only fault, the reply stays and Pi is asked for just the missing links. Each rule fires once per prompt. Bryan still sees the first reply. `AGENT_HOOKS_DISABLE=1`, which `dual_review_runner.py` sets for cold reviewers, turns this and vault capture off. Add a rule only for a correction that recurs and that a regex can catch without false alarms. Tests: `node --test tests/test-stream-rules.ts`.

### Ollama models

Task: Studio Ollama models and loop guard for Pi.

Location: `dot-pi/agent/extensions/ollama-models.ts` (linked by `scripts/reconcile-pi-extensions.sh`) + `dot-pi/agent/models.json`

Registers Studio Ollama models over Tailscale (`qwen4-35b-a3b-obliterated:mxfp8` first, `ilsa/qwen4-35b-a3b-mxfp8:latest` second, `1048576` context) with per-thinking-level sampling (`temperature: 1.0`, `top_p: 0.95`, `presence_penalty: 0.3` with thinking on; `temperature: 0.7`, `top_p: 0.8`, `presence_penalty: 1.2` with thinking off) paired with `min_p: 0` / `top_k: 20` in the Ollama Modelfile. Scoped strictly to `provider === "ollama"`, it also filters out irrelevant SGG/code-repo skills outside those workspaces, strips stale thinking blocks from completed prior user turns while keeping active-turn interleaved thinking intact for KV caching, nudges on repeated identical reasoning blocks or 12 consecutive read-only tool turns (blocking further read-only calls at 16 to force synthesis and terminating at 18, reset on edits), and blocks the 3rd (terminating on the 4th) repeated identical unchanged tool call (ignoring comment-only bash padding). Tests: `node --test tests/test-ollama-models.ts`.

### Pi in Rex

Task: Pi in Rex: briefing and names.

Location: `dot-pi/agent/extensions/pi-rex.ts` (linked by `scripts/reconcile-pi-extensions.sh`)

Pi's replacement for the SessionStart hook `rex skill setup` gives Claude/Codex (Rex reports hooks as unsupported for Pi). In a Rex pane, a TUI Pi gets Rex's own briefing (`rex __internal session-start`) as a `rex` prompt section, plus one line telling the model not to rename Rex things unless asked. Naming is not the model's job: there is no naming tool and no naming note, so it costs the model the user talks to no tokens (until 2026-11-18 a `rex_name` tool and note cost about 450 cached tokens a request, and Opus skipped the call in 5 of 21 sessions). When the first user request arrives, a background task asks the local Ollama model in `dot-agents/agent-config.json`'s `roles.namer` (today `qwen4-35b-a3b-obliterated:mxfp8` at `127.0.0.1:11434`; `PI_REX_NAMER_MODEL` and `PI_REX_NAMER_URL` override it; thinking off, a JSON schema, `keep_alive` of a minute; about 1 s warm, 23–33 s cold) for a pane slug (also the Pi session name), a tab title (workstream) and a session title (initiative), from the request and the working directory's name; when it doesn't answer, the request's first words name all three. When the request names a pull request or issue (a GitHub or Forgejo URL, `PR 1411`, `issue 1389`, a bare `#123`), the pane and tab names start with it (`PR 1411 Dependency Updates Feedback`, `pr-1411-feedback`), whatever the model said; a GitHub one's title is read with `gh` and handed to the model, and the system prompt gives formats with invented numbers (real ones leaked into answers) and bans activity-only names like "Review Feedback". A referenced only-tab session takes the model's session title, not the PR number. Added 2026-11-20 after tabs read "Review Feedback" and "PR Review Fixes". The run never waits for it. Each level is renamed only while it holds a placeholder: Rex's generated label or the `/split` launcher's `split-ab12`. A Rex session whose only tab this is takes the tab's name; one with other tabs takes the model's session title. The first agent of any harness to name a Rex session leaves a claim marker in `${XDG_STATE_HOME:-~/.local/state}/rex-namer/sessions/` (the older `~/.pi/agent/runtime/pi-rex/sessions/` is still read), and no Pi or Antigravity CLI names that session again. The naming itself lives in `dot-agents/lib/rex-namer.ts`, shared with the Antigravity CLI's Rex hook. A Pi session that already has a name labels its pane with it. `PI_REX_NO_RENAME=1` disables auto-renaming altogether (used by shared launcher sessions such as `agy-reviews`). The `rex` section is built on the first turn and reused for the rest of the Pi process, never re-checked per turn: a changed section reaches Claude as a mid-conversation system message, which through pi-claude-code pushed requests past Anthropic's four cache breakpoints ("Found 5"). A TUI Pi also sets `PI_CLIPBOARD_OSC52=1` at session start, so its copies reach the clipboard of the Mac whose Rex app shows the pane (OSC 52), not only the server Mac's; `dot-config/zsh/env.zsh` sets it too, but Pis Rex starts directly (splits, launchers, resumes after a server restart) never run a shell profile. Headless Pis (`pi -p`) inherit `REX_BLOCK`, so everything is TUI-only. Rex stopped setting `REX_SESSION` in new terminals in Server & CLI 0.1.0-preview.23 (2026-11-23), and naming silently stopped until 2026-11-30: the extension now passes `REX_BLOCK` where Rex takes a session (`REX_SESSION` when an older pane still has it) and keys the marker by the `session_id` Rex reports. A custom Rex server (`rex server run --listen unix://...`, such as `sgg-rex`) sets no `REX_SERVER` in its panes, so the rex CLI asked the default server and found no pane; `rex-namer.ts` now takes the endpoint from the nearest `rex server run` ancestor's `--listen` when `REX_SERVER` is unset, and the Antigravity hook resolves it before starting the detached namer (2026-12-17). Tab activity is Pi's native OSC 7501, not this. Tests: `node --test tests/test-pi-rex.ts`.

### Background agent watch

Task: Pi orchestrators staying attached to their background agents.

Location: `dot-pi/agent/extensions/background-agent-watch.ts` (linked by `scripts/reconcile-pi-extensions.sh`)

Pi's `bash` blocks until its command ends and has no background notify, so an orchestrator that wanted to answer Bryan while a background agent ran had nothing to wake it, and twice on 2026-11-16 one stopped and left finished background agents unread. The `watch_background_agent` tool runs the handoff skill's `rex_wait.sh` in the background, returns at once, and wakes the session with `pi.sendMessage(..., { triggerTurn: true })` when the background agent settles, ends without a completion report, stalls or hits its cap; `release: true` drops a closed or accepted background agent. Before a run settles, if it started a background agent (`rex window new`/`split` with `--session-id`) or typed a turn into one (`rex send`, not `/quit`) with no watch running and no foreground `rex_wait.sh`, or a watch ended unsettled and wasn't re-armed or released, the run is continued once with an instruction to arm one. Watches live in the Pi process; quitting Pi ends them. A `--tools` allowlist must name `watch_background_agent`. The extension was `worker-watch.ts` with a `watch_worker` tool until 2026-11-16; `scripts/reconcile-pi-extensions.sh` removes its own old link. `coding-agent-handoff-supervision` tells Pi orchestrators to use it. Tests: `node --test tests/test-background-agent-watch.ts`.

### Self-review gate

Task: Pi noticing a PR created without the self-review.

Location: `dot-pi/agent/extensions/self-review-gate.ts` (linked by `scripts/reconcile-pi-extensions.sh`) + `dot-agents/skills/pr-self-review/scripts/check_self_review.py`

The verifier exits 0 only when `pr-self-review`'s artifacts in a state directory are complete, ready, and written for the worktree's exact current candidate. After a Nit-only correction, `summary.md`'s `cold_review_head` lets the two cold reports stay at that earlier, ancestor head (checked against their own recorded base), provided every later correction commit is listed under `## Nit-only corrections`. When a run's bash call creates a PR (`gh pr create`, `tea pr create`, `tea pulls create` at command position) with no earlier passing verifier call in the session (exit code 0 from bash's structured result and `"ok": true`; a later `git commit` makes it stale), the run is continued once with a hidden instruction to review the exact head before telling Bryan the PR is ready. Never blocks a tool call. Added 2026-11-20 after an orchestrator reported a draft PR it had not reviewed. Tests: `node --test tests/test-self-review-gate.ts` and `python3 tests/test-check-self-review.py`.

### Vault capture

Task: Keeping workspace vaults current automatically.

Location: `dot-pi/agent/extensions/vault-capture.ts` (linked by `scripts/reconcile-pi-extensions.sh`) + `dot-agents/skills/knowledge-capture/SKILL.md`

Workspace vaults (`vault/`) are updated as durable decisions, non-obvious findings, or reusable project context settle, while personal `~/second-brain/` captures remain pull-only. In TUI sessions inside a workspace with a `vault/` (walking upward and following symlinks such as `repos/dotfiles/vault -> ../../vault`), `vault-capture.ts` checks recent turns on `agent_before_settle` using TypeSafe's Jev classifier (`typesafe/jev-latest` via `ctx.modelRegistry.classify()`, zero chat tokens) whenever the vault was not already written since the last check. Only when `durable_knowledge >= 0.65`, `resting_point >= 0.65`, and `adopted_or_verified >= 0.50` does it continue once with a hidden `vault-capture` instruction to update `vault/` via `vault-pkm` and commit+push directly to `main`; routine resting turns advance the watermark silently while mid-discussion turns keep context until settled. On `/new` or `/resume` (`session_before_switch`), it checks unchecked turns without requiring `resting_point` and asks before switching. Opt out with `PI_VAULT_CAPTURE=0`; warns once and never falls back to a chat model if Jev is unavailable. Tests: `node --test tests/test-vault-capture.ts`.

### Pi split

Task: Open another Pi beside this one.

Location: `dot-pi/agent/extensions/pi-split.ts` (linked by `scripts/reconcile-pi-extensions.sh`)

`/split [prompt]` opens a fresh Pi in a Rex pane to the right; `/split-fork [prompt]` opens one on a copy of this conversation (`pi --fork`). Both keep this session's model, thinking level and subscription, and focus stays here. Adapted from `split-fork.ts` in `mitsuhiko/agent-stuff`; the Rex work is delegated to the next-session launcher (`--fork`, optional `--prompt-file` for Pi). Tests: `node --test tests/test-pi-split.ts` and `python3 -m unittest tests/test-next-session-launch.py`.

## Bots and Rex

### pi-update

Task: `pi-update`: update Pi and restart the bots.

Location: `pi-update()` in `dot-config/shell/aliases.sh`

Runs `pi update --all` (Pi and its installed packages; arguments replace `--all`), prints the version change, then `pi-bots bot restart` for each bot `pi-bots bot status` reports running (the restart waits until the bot is idle). A Pi left running across an update still asks for the old bundle's chunk files, which the update deletes, so its next model call fails with `Cannot find module ...openai-completions-<hash>.js` (steve-bot, 2026-11-30). A failed update restarts nothing; a failed restart still restarts the rest and returns 1. Pis open in Rex panes are left alone, with a reminder. Defined only where `pi` exists. Tests: `bash tests/test-pi-update.sh`.

### Bot tab

Task: `bot <name>`: show a bot's tab.

Location: `bot()` in `dot-config/shell/aliases.sh` + `dot-config/shell/bot-tab.py`; trust in `scripts/reconcile-pi-bots-trust.mjs` (run by `setup-platform-configs.sh`)

The bots are the directories under `$PI_BOTS_DIR` (default `~/code/pi-bots/bots`) with an `AGENTS.md`, read on every call and completion, so `pi-bots bot create`/`retire` need no new shell. `bot` lists them; `bot <name>` makes the bot's tab active in the `bots` Rex session, then asks one Rex app to show it (`session.select`): the calling pane's owner (the app that claimed it, not necessarily the machine you type on), else the only connected app; with neither, none. Remote Control must be on in that app, else the tab is still active. Completion and the list take only valid pi-bots names. It never opens, closes or restarts a tab: pi-bots owns them. The trust reconciler saves a Pi trust decision for the bots' parent through Pi's own `ProjectTrustStore`, so an interactive Pi in a bot directory reads its `.pi/settings.json`; a saved "do not trust" on that directory is left alone, one on a parent is overridden (and says so). Keys are real paths (`~/code/pi-bots` is a symlink). Defined only where the bot directories exist. Tests: `bash tests/test-bot-alias.sh`.

### Rex agent sessions

Task: Agents surviving a Rex server restart.

Location: `dot-config/rex/init.lua` + `dot-agents/hooks/agy-rex-hook.ts` + `scripts/reconcile-rex-agent-sessions.sh`

Rex 1.0.1 restores panes and resumes agents natively via the Program Resume Protocol (OSC 7577) and trust rules: `claude` (Rex's built-in hook and rule) and `pi` (native OSC 7577 and built-in rule) work out of the box. Antigravity CLI (`agy`) does not emit OSC 7577 natively yet, so `dot-agents/hooks/agy-rex-hook.ts` signs and writes OSC 7577 to the enclosing `agy` process's TTY on `SessionStart` and `PreInvocation` (`invocationNum == 0`, skipped when `AGENT_HOOKS_DISABLE=1`, kept when `PI_REX_NO_RENAME=1`), and `dot-config/rex/init.lua` (deployed to `~/.config/rex/init.lua` via the stowed `~/.config` symlink) defines `resume.trust.agy` with `detect = true` so resumed-but-idle `agy --conversation <uuid>` panes (where `SessionStart` never fires) stay resumable across subsequent restarts while print mode (`-p`/`--print`) and non-session subcommands are refused. The legacy launchd poller (`com.snowboardtechie.rex-agent-sessions`, `scripts/rex-agent-sessions.py`) and its Pi extension (`dot-pi/agent/extensions/rex-agent-sessions.ts`) are retired; `scripts/reconcile-rex-agent-sessions.sh` unloads/removes them if present and validates/reloads `~/.config/rex/init.lua`. `stop`ping the Rex server still ends every running program; never restart it as a no-risk step. Tests: `node --test tests/test-agy-rex-hook.ts`, `python3 tests/test-rex-resume-config.py`, `bash tests/test-reconcile-rex-agent-sessions.sh`.

## Skill sources and review

### Skill sources

Task: Adapt an agent skill from a skill source.

Location: `dot-agents/skills/<name>/` + `dot-agents/skill-sources/<source>.json`

The source record pins the skill source's commit, maps its paths to local ones, records what diverged and which of its rules were rejected, and lists the files worth watching. Advancing a pin is a reviewed change, with one exception: the pi-bots scheduled job `mattpocock-skill-watch` advances Matt Pocock's pin by itself each week (Bryan, 2026-11-16). It moves `commit`, `version` and `verifiedOn`, runs `scripts/reconcile-mattpocock-skills.sh`, checks what Pi loads, commits the source record alone to `main` and announces it in Matrix; a failed load puts the old pin back. Matt Pocock's skills are not adapted: every harness loads them as written ([next section](#matt-pocock-skills)), and `mattpocock-skills.json` keeps only the pin, the licence, the update policy and notes on what sits on top of his skills. Every other source (pstack-claude for `black-box-verification`, and Ponytail, the plugin the review contract's Ponytail pass, also called the simplicity review, is named after) is adapted and its pin is a reviewed change: the pi-bots scheduled job `adapted-skill-watch` (Mondays 9:10, Steve in `studio-alerts`) reads every source record whose `updatePolicy.autoApply` is false, refuses one whose `monitor` doesn't name it, and when watched files changed since the pin posts how many commits behind it is and which files changed; it never edits a source record. A refresh records each change in the skill source under `refreshes` as accepted or rejected with a reason. `tests/test-adapted-agent-skills.py` checks every named monitor has its scheduled job's file in pi-bots (`PI_BOTS_DIR`, else `~/code/pi-bots`). The six copies once adapted from his (`grilling`, `wayfinder`, `tdd`, `diagnosing-bugs`, `codebase-architecture`, `guided-learning`) retired on 2026-11-16 in favour of his; `scripts/reconcile-agent-skills.sh` prunes their old links.

### Matt Pocock skills

Task: Matt Pocock's skills in Pi, Claude Code and OpenCode.

Location: `scripts/reconcile-mattpocock-skills.sh` (run by `setup-platform-configs.sh` after the skill pool's reconciler, and by `setup-omarchy.sh`)

Keeps one plain git checkout of `https://github.com/mattpocock/skills` at the `commit` in `dot-agents/skill-sources/mattpocock-skills.json` (the only place the pin lives) in `~/.local/share/mattpocock-skills`. His promoted skills are the directories with a `SKILL.md` directly under its `skills/engineering` and `skills/productivity` (27 at 1.3.2). The source record's `excluded` lists the names left out (superfluous here or handled natively): no harness gets a link for one, and the pi-bots job `mattpocock-skill-watch` does not expect one to load. Pi: those two directories go in `skills` of `~/.pi/agent/settings.json` (skipped without `pi`). Claude Code (`~/.claude/skills`) and OpenCode (`~/.config/opencode/skills`): one symlink per promoted skill, named for it, pointing at its directory in the checkout; both harnesses load skills through such links (checked 2026-11-16 with Claude Code 2.1.322's `stream-json` init list and OpenCode 2.3.0's `/api/skill`). It owns only links whose raw target is in the checkout: creates missing ones, repoints its own stale ones, removes its own for skills he no longer promotes, and reports and keeps a real directory, a file or a link elsewhere. `RECONCILE_OPENCODE_SKILLS=0` (Gnarbox) makes no OpenCode links and removes its own there. His Claude Code plugin is not used: it namespaces every skill and moves its own pin. The checkout used to be `~/.pi/agent/upstreams/mattpocock-skills`; `--apply` moves a clean one from there (or removes it when the new one exists and the skill source's repository has all its commits) and replaces Pi's two old entries in place. In Pi his copy of a name wins once no copy of that name is in `~/.agents/skills` or `~/.pi/agent/skills`; started from `~` (or a non-Git directory under it), Pi reads `~/.agents/skills` as project skills and a copy there wins, so both modes warn about one, without removing it. No skill in the skill pool takes one of his names. `pi install git:...` is the wrong vehicle: it also loads his unpromoted `in-progress/` and `misc/` skills. A moved pin moves the checkout; a checkout with local modifications, or of another repository, stops `--apply` with a report, never discarded. `--check` uses no network and lists every link it would create, repoint or remove. Skips without `git` or `python3`. Bryan's overrides for clashes with his rules are in `dot-agents/GLOBAL-CORE.md`. List the skills Pi loads without a model: `echo '{"type":"get_commands","id":"1"}' | PI_OFFLINE=1 pi --mode rpc --no-session`. Tests: `bash tests/test-reconcile-mattpocock-skills.sh`.

### PR review

Task: Review a PR.

Location: `dot-agents/skills/pr-self-review/` + `dot-agents/skills/teammate-pr-review/` + `dot-agents/skills/pre-review-cleanup/`

`pr-self-review` reviews Bryan's own candidates and owns the review contract (`references/review-contract.md`: frozen candidate, deterministic dimension selection, Standards, Spec, optional Correctness, conditional Risk, mandatory-last Ponytail, finding bar), which `teammate-pr-review`, `pre-review-cleanup`, `ship` and the Claude dimension-reviewer agents also follow. Every review runs on the always-on two-session engine: `pr-self-review/scripts/dual_review_runner.py` with `references/blind-review-prompt.md` starts one fresh cold session per reviewer in `dot-agents/agent-config.json` `roles.reviewers` (today `opus`, a Pi session, and `neon`, an Antigravity CLI session), each with the harness, surface, model and thinking level the config names and none of the orchestrating conversation's context; a missing or malformed config fails closed; the orchestrator adjudicates both reports as leads. It serves `pr-self-review` (where `scripts/check_self_review.py` requires both cold reports), `teammate-pr-review` (Matt Pocock's `code-review` for Standards and Spec, the contract's Risk and Ponytail, then Bryan's drafting and posting rules) and `pre-review-cleanup`. The opt-in Claude Opus + GPT `multiagent-pr-review` retired on 2026-12-11 in favour of it (listed in `RETIRED_SKILL_POOL_TARGETS`). The Antigravity-only `dual-pr-review` bridge retired on 2026-12-16, once `dual_review_runner.py` drove both Opus and Neon natively from the config: it is in `RETIRED_SKILL_POOL_TARGETS`, `ANTIGRAVITY_SKILLS` is empty but still reconciled so its old `~/.gemini/config/skills` link is pruned, and `check_self_review.py` no longer accepts its `agy-review.md`/`opus-review.md` reports. Tests: `tests/test-dual-review-runner.py` and `tests/test-check-self-review.py`. The local `code-review` skill retired on 2026-11-16.

## Forgejo and pstack

### forgejo-map

Task: `forgejo-map`: the Forgejo Wayfinder adapter as a command.

Location: `dot-agents/bin/forgejo-map` + `scripts/reconcile-agent-commands.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`)

The launcher runs `dot-agents/forgejo-tracker/scripts/forgejo_wayfinder.py` (beside its tests and `references/forgejo-tracker.md`, which describes the map and ticket shapes and claim arbitration; that directory is not a skill), resolving it through its own real path so it works through a symlink, and passes every argument through. Without `--origin` it fills it from the `origin` remote of the Git repository around the current directory, and stops when there is none; `--tracker` is never inferred. The reconciler links every executable in `dot-agents/bin/` into `~/.local/bin` (on PATH in Pi's tool shells): it creates a missing link, repoints its own dangling one, and never replaces a file or a link elsewhere (including a live link into another checkout): it reports it and exits 1, in both modes. Tests: `bash tests/test-reconcile-agent-commands.sh`; the adapter's own: `python3 -m unittest dot-agents/forgejo-tracker/tests/test_forgejo_wayfinder.py`.

### gws wrapper

Task: `gws` with the file credential backend for every caller, agents included.

Location: `dot-agents/bin/gws` + `scripts/reconcile-agent-commands.sh` (which links it into `~/.local/bin`, ahead of Homebrew's `gws` on PATH)

gws 0.22.5 deletes `~/.config/gws/credentials.enc` when it can't decrypt it, which happens whenever the file was written under the other backend (macOS Keychain versus `~/.config/gws/.encryption_key`). The SGG prep and Hermes launchd jobs pin `GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=file`, and interactive zsh exports it from `dot-config/zsh/env.zsh`, but agent tool shells (Pi's bash, non-interactive zsh) load neither. Their `gws` calls used the Keychain, and on 2026-12-17 the prep job then deleted a fresh login. The wrapper defaults the variable to `file` (an explicit value wins) and execs the next `gws` on PATH that isn't itself; with none it exits 127. Tests: `bash tests/test-gws-wrapper.sh`.

### file-gripe

Task: `file-gripe`: file friction met during a task as an `agent-gripe` issue.

Location: `dot-agents/bin/file-gripe` (launcher) + `dot-agents/gripes/file_gripe.py`, linked into `~/.local/bin` by `scripts/reconcile-agent-commands.sh`

```bash
file-gripe --title "..." --happened "..." --repro "..." --cost "..."   # about the repository here
file-gripe --input-json - <<<'{"title": "...", "happened": "...", "repro": "...", "cost": "..."}'
file-gripe --dry-run ...                                               # preview; calls no forge
```

`--happened-file`, `--repro-file` and `--cost-file` read a part from a file (`-` is standard input); `--repo <path>` or `--origin <url>` names another repository; `--json` prints the result as JSON. When to file one is in `dot-agents/GLOBAL-CORE.md`; the `nightly-gripes` job in `pi-bots` acts on them.

- **Where it files.** Only `bryan/*` on the personal Forgejo and `SnowboardTechie/*` on GitHub, over SSH or HTTPS; every other origin is refused before any network call. Gripes about `bryan/dotfiles` and `bryan/pi-bots` go to the private `bryan/dotfiles-workspace` with an `Implementation repository:` line. A repository that moved to another name is refused, because `gh` would follow it to its new owner.
- **Public repositories.** It asks the forge whether the target is public, and files nothing if it can't tell. For a public one (GitHub or Forgejo) it refuses home paths, `.ts.net` names, the Forgejo hostname, private keys and API token prefixes, naming the categories and never the text. `--dry-run` asks no forge, so it scrubs every GitHub target unless `--private` is given, and a Forgejo target only with `--public`.
- **Label.** It lists every page of labels and creates `agent-gripe` only when missing. `tea api` exits 0 on an HTTP error, so each answer is checked by its content.
- **Exit codes.** 0 filed or previewed, 1 a forge call failed, 2 refused or bad input (nothing filed).

`FILE_GRIPE_GIT`, `FILE_GRIPE_TEA` and `FILE_GRIPE_GH` replace the three commands in the tests: `python3 tests/test-file-gripe.py`.

### Forgejo templates

Task: Forgejo templates for Matt Pocock's skills.

Location: `dot-agents/forgejo-tracker/` (`issue-tracker-forgejo.md`, `triage-labels.md`, `domain.md`)

The three files his `setup-matt-pocock-skills` writes under `docs/agents/`, for a Forgejo workspace (placeholders `<owner>/<repo>`, `<owner>`, `<repo>`, `<host>`). The tracker doc follows his GitHub template's sections: `tea`/`tea api` for issues, label creation, native blocking between ordinary issues (`POST …/issues/<n>/dependencies`), comments and the PR triage surface, publish and fetch, and "Wayfinding operations" routing his `wayfinder` to `forgejo-map`. It says what his skills can't know here: `frontier` is issue-number order unless the map's Notes ask otherwise; "assign it to yourself" means `claim`; each write previews and needs `--apply` before the command name; bodies are never edited after creation; `triage` posts without his AI disclaimer line; a new repository has none of the triage labels, and `tea` adds a missing label silently as nothing. The label template maps his roles and says `loop-issue` builds whatever carries the literal `ready-for-agent`, so mapping that role is approval to build. Every command in the three was run on 2026-11-16 against the private scratch repository `bryan/matt-skills-trial`, by headless Pi runs of his `wayfinder` (chart and work), `to-spec`, `to-tickets` and `triage`; that repository's issues are the evidence. `tea comments list` is avoided because it cuts comment bodies short.

### pstack PR watcher

Task: pstack's pull request watcher on Forgejo.

Location: `dot-agents/pstack-forgejo/`

[pstack](https://github.com/cursor/plugins/tree/main/pstack)'s watcher decides whether a pull request is ready, blocked or waiting, and ships a GitHub reader only. `forgejo-reader.ts` is the same reader for Forgejo through `tea api`; `watch-pr-forgejo` (bun) runs the pstack package's own watcher with it, taking the same options. It finds the package's `watch-pr` directory in this order, the first with a `cli.ts` winning (decided in `watch-pr-dir.ts`): `PSTACK_WATCH_PR_DIR` (the directory itself), `$PI_CODING_AGENT_DIR`'s git packages, `~/.pi/pstack` (where `scripts/reconcile-pi-pstack.sh` installs it), then `~/.pi/agent`; unset or empty variables are skipped, and when none is found it exits 64 listing each path tried. Forgejo's `mergeable: false` also covers drafts and "still checking", so a conflict is confirmed with a local `git merge-tree`; review comments are grouped into conversations by file and position; a `warning` status counts as failed. Read-only: it never merges, comments or pushes. Not linked into any harness yet. Tests: `node --test tests/test-pstack-forgejo-reader.ts` and `node --test tests/test-pstack-watch-pr-dir.ts`. `forge-operations.md` beside it gives the `tea`/`tea api` command and readback for each `gh pr` step pstack's playbooks name (create, view, edit, ready, checks, review comments, stacks), each marked verified against a real pull request or not. It says merging is never server-side: it is `manual-merge`, under a recorded standing merge authority. `models.md` beside it gives the model lines pstack's sheet ran with on Pi on 2026-11-16: a two-wide `interrogate` panel of Claude Opus and OpenCode Go's Kimi (the sheet has used no OpenCode Go model since 2026-11-17: no scheduled job spends on it, so each panel's second member is another Claude model, and `tests/test-pstack-model-sheet.py` keeps it so), `sonnet` mapped to `claude-sonnet-5-5` because `claude-sonnet-5` fails in background agents with a 400 on `output_config`, and the OpenCode key read by a `!cat` command in the agent directory's `auth.json`, never exported where the model's shell would see it.
