# DOTFILES KNOWLEDGE BASE

## OVERVIEW

GNU Stow-managed dotfiles for macOS + NixOS, plus an additive-only deployment profile for Omarchy. On macOS/NixOS: single-package stow (`stow . --dotfiles --target $HOME`) with a post-stow setup entry point, `setup-platform-configs.sh`, for what stow can't handle. On Omarchy: `scripts/setup-omarchy.sh` only — never root stow (see DEPLOYMENT PROFILES).

## WHERE TO LOOK

Pi extensions under `dot-pi/agent/extensions/` are linked by `scripts/reconcile-pi-extensions.sh`. Each row's full notes,
tests and history are in [dot-agents/docs/agent-tooling.md](dot-agents/docs/agent-tooling.md).

| Task | Location | Notes |
|------|----------|-------|
| Add shell alias | `dot-config/shell/aliases.sh` if portable (bash+zsh, `command -v`-guarded); `dot-config/zsh/aliases.zsh` for zsh/mac/nix-only (eza ls-family, Nix, ssh) | Shared file is sourced by zsh config and by Omarchy's ~/.bashrc |
| Add zsh plugin | `dot-config/zsh/plugins.zsh` | Must add 3-path fallback (Homebrew/NixOS/Linux) |
| Change color theme | See "Nightfly Theme" section below | |
| Omarchy auto suspend | `omarchy/plugins/snowboardtechie.auto-suspend/` + `scripts/reconcile-omarchy-auto-suspend.sh` | Additive: never replace Omarchy's idle service or edit `/usr/share/omarchy/`. [more](dot-agents/docs/agent-tooling.md#omarchy-auto-suspend) |
| Clipboard shared with the Apple devices | `omarchy/clipboard-bridge/clipboard-bridge.sh` + `scripts/reconcile-omarchy-clipboard-bridge.sh` | The Mac's hostname stays machine-local, never in this repo. [more](dot-agents/docs/agent-tooling.md#clipboard-bridge) |
| Add a shared agent skill | `dot-agents/skills/` | Curate in `scripts/reconcile-agent-skills.sh`; never reuse a name Matt Pocock's skills hold. [more](dot-agents/docs/agent-tooling.md#shared-agent-skills) |
| Antigravity CLI settings | `scripts/reconcile-antigravity-settings.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`) | Merged in place, never stowed or symlinked: the file holds machine-local state. [more](dot-agents/docs/agent-tooling.md#antigravity-cli-settings) |
| Antigravity hooks and status line | `dot-gemini/config/hooks.json` + `dot-agents/hooks/agy-{rex,guardrails}-hook.ts` + `dot-agents/scripts/agy-statusline.sh`, linked by `scripts/reconcile-antigravity.sh` | Hooks fail open; the status line reads only a cache. [more](dot-agents/docs/agent-tooling.md#antigravity-hooks-and-status-line) |
| Central agent config: which harness and model fill each role | `dot-agents/agent-config.json`, read by `dot-agents/lib/agent_config.py` and `dot-agents/lib/agent-config.ts` | Never hardcode a reviewer or model elsewhere. [more](dot-agents/docs/agent-tooling.md#central-agent-config) |
| Logic shared by Pi's extensions and the Antigravity hooks | `dot-agents/lib/` (`rex-namer.ts`, `*-core.ts`) | Change the core, not each harness. [more](dot-agents/docs/agent-tooling.md#shared-cores) |
| Worktree guard for work repos | `dot-claude/scripts/require-worktree.sh` + its `PreToolUse` entry in `dot-claude/settings.json` | Claude Code only. [more](dot-agents/docs/agent-tooling.md#worktree-guard) |
| Retired agent memory (Hindsight, context-mode, claude-mem) | `scripts/retire-agent-memory.py` | Never reintroduce Hindsight. [more](dot-agents/docs/agent-tooling.md#retired-agent-memory) |
| Where skills keep resumable state | `dot-agents/lib/agent_state.py` | `.agent-work/<skill>/<key>/`; legacy `.hermes/` resumed in place. [more](dot-agents/docs/agent-tooling.md#resumable-state) |
| Skill launches into Rex | `dot-agents/lib/terminal_host.py` | Never reintroduce Herdr. [more](dot-agents/docs/agent-tooling.md#skill-launches-into-rex) |
| Watch a video Bryan links | `dot-agents/skills/watch-video/` (in `COMMON_SKILLS`) + `dot-agents/GLOBAL-CORE.md` | Real transcript or stop; never coverage. [more](dot-agents/docs/agent-tooling.md#watch-video) |
| Draw a picture in a Rex pane | `dot-agents/skills/draw-it/` (in `SHARED_SKILLS`) | [more](dot-agents/docs/agent-tooling.md#draw-it) |
| Global agent rules, every harness | `dot-agents/GLOBAL-CORE.md`, linked into Pi, Claude Code, the Antigravity CLI, OpenCode and pstack by `scripts/reconcile-agent-rules.sh` | One file, at most 24,000 bytes. The repo is public: no secrets, hostnames or tailnet names. [more](dot-agents/docs/agent-tooling.md#global-agent-rules) |
| One Claude login, no work/personal split | `dot-pi/agent/extensions/pi-subscription.ts` | Never add a second Claude config dir or a subscription choice. [more](dot-agents/docs/agent-tooling.md#one-claude-login) |
| Pi reaching Claude on the plan, not extra usage | `scripts/reconcile-pi-claude-code.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`) | `claude-code` provider, not `anthropic`. [more](dot-agents/docs/agent-tooling.md#pi-claude-code) |
| Third-party Pi packages: web search, hashline edits | `scripts/reconcile-pi-packages.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`) | Exact pins; bumping one is a reviewed change. [more](dot-agents/docs/agent-tooling.md#pi-packages) |
| pstack's own Pi agent directory, for unattended builds | `scripts/reconcile-pi-pstack.sh` (run by `setup-platform-configs.sh`) + `dot-agents/pstack-forgejo/pstack-models.md` | Never install pstack into `~/.pi/agent`. [more](dot-agents/docs/agent-tooling.md#pstack-agent-directory) |
| Stream rules: Bryan's standing corrections, enforced | `dot-pi/agent/extensions/stream-rules.ts` | Add only recurring, regex-safe corrections. [more](dot-agents/docs/agent-tooling.md#stream-rules) |
| Studio Ollama models and loop guard for Pi | `dot-pi/agent/extensions/ollama-models.ts` + `dot-pi/agent/models.json` | [more](dot-agents/docs/agent-tooling.md#ollama-models) |
| Pi in Rex: briefing and names | `dot-pi/agent/extensions/pi-rex.ts` | `PI_REX_NO_RENAME=1` disables naming. [more](dot-agents/docs/agent-tooling.md#pi-in-rex) |
| Pi orchestrators staying attached to their background agents | `dot-pi/agent/extensions/background-agent-watch.ts` | [more](dot-agents/docs/agent-tooling.md#background-agent-watch) |
| Pi noticing a PR created without the self-review | `dot-pi/agent/extensions/self-review-gate.ts` + `dot-agents/skills/pr-self-review/scripts/check_self_review.py` | [more](dot-agents/docs/agent-tooling.md#self-review-gate) |
| Keeping workspace vaults current automatically | `dot-pi/agent/extensions/vault-capture.ts` + `dot-agents/skills/knowledge-capture/SKILL.md` | `PI_VAULT_CAPTURE=0` opts out. [more](dot-agents/docs/agent-tooling.md#vault-capture) |
| Open another Pi beside this one | `dot-pi/agent/extensions/pi-split.ts` | [more](dot-agents/docs/agent-tooling.md#pi-split) |
| `pi-update`: update Pi and restart the bots | `pi-update()` in `dot-config/shell/aliases.sh` | [more](dot-agents/docs/agent-tooling.md#pi-update) |
| `bot <name>`: show a bot's tab | `bot()` in `dot-config/shell/aliases.sh` + `dot-config/shell/bot-tab.py`; trust in `scripts/reconcile-pi-bots-trust.mjs` (run by `setup-platform-configs.sh`) | [more](dot-agents/docs/agent-tooling.md#bot-tab) |
| Agents surviving a Rex server restart | `dot-config/rex/init.lua` + `dot-agents/hooks/agy-rex-hook.ts` + `scripts/reconcile-rex-agent-sessions.sh` | Never restart the Rex server as a no-risk step. [more](dot-agents/docs/agent-tooling.md#rex-agent-sessions) |
| Adapt an agent skill from a skill source | `dot-agents/skills/<name>/` + `dot-agents/skill-sources/<source>.json` | Advancing a pin is reviewed, except Matt Pocock's weekly one. [more](dot-agents/docs/agent-tooling.md#skill-sources) |
| Matt Pocock's skills in Pi, Claude Code and OpenCode | `scripts/reconcile-mattpocock-skills.sh` (run by `setup-platform-configs.sh` after the skill pool's reconciler, and by `setup-omarchy.sh`) | Never `pi install` them. [more](dot-agents/docs/agent-tooling.md#matt-pocock-skills) |
| Review a PR | `dot-agents/skills/pr-self-review/` + `dot-agents/skills/teammate-pr-review/` + `dot-agents/skills/pre-review-cleanup/` | Two cold reviewers via `dual_review_runner.py`; `dual-pr-review` retired 2026-12-16. [more](dot-agents/docs/agent-tooling.md#pr-review) |
| `forgejo-map`: the Forgejo Wayfinder adapter as a command | `dot-agents/bin/forgejo-map` + `scripts/reconcile-agent-commands.sh` (run by `setup-platform-configs.sh` and `setup-omarchy.sh`) | [more](dot-agents/docs/agent-tooling.md#forgejo-map) |
| `gws` with the file credential backend for every caller, agents included | `dot-agents/bin/gws` + `scripts/reconcile-agent-commands.sh` | Keychain-encrypted credentials get deleted by the launchd jobs. [more](dot-agents/docs/agent-tooling.md#gws-wrapper) |
| `file-gripe`: file friction met during a task as an `agent-gripe` issue | `dot-agents/bin/file-gripe` + `dot-agents/gripes/file_gripe.py` + `scripts/reconcile-agent-commands.sh` | Personal repositories only; public ones are scrubbed. [more](dot-agents/docs/agent-tooling.md#file-gripe) |
| Forgejo templates for Matt Pocock's skills | `dot-agents/forgejo-tracker/` (`issue-tracker-forgejo.md`, `triage-labels.md`, `domain.md`) | [more](dot-agents/docs/agent-tooling.md#forgejo-templates) |
| pstack's pull request watcher on Forgejo | `dot-agents/pstack-forgejo/` | Read-only. [more](dot-agents/docs/agent-tooling.md#pstack-pr-watcher) |

## DEPLOYMENT PROFILES

- **macOS / NixOS (full ownership)**: Stow, then `./setup-platform-configs.sh`. On Gnarbox, use the README's tested Stow ignores for Mac-only `dot-gnupg`, `dot-claude`, and OpenCode (Pi replaces it); never use `--adopt`. `setup-platform-configs.sh` remains the compatibility setup entry point; its agent-skill step delegates to `scripts/reconcile-agent-skills.sh --apply` (with OpenCode skill pool links retired only on Gnarbox).
- **Omarchy (additive only)**: `./scripts/setup-omarchy.sh --check` then `--apply`. Omarchy owns shell, terminal, Neovim, Git, GPG, and tool settings; full-replacement application configs are NOT deployed there by default. Never run `stow .` or `stow --adopt` on an Omarchy machine. Additive payload includes per-tool agent-skill links (`scripts/reconcile-agent-skills.sh`; Hermes skipped unless `RECONCILE_HERMES_SKILLS=1`), the global agent rules (`scripts/reconcile-agent-rules.sh`), the Antigravity CLI's settings and hooks (`scripts/reconcile-antigravity-settings.sh`, `scripts/reconcile-antigravity.sh`), one marked `source` line in `~/.bashrc` loading `dot-config/shell/aliases.sh` (`scripts/reconcile-shell-additions.sh`), Pi extension links and the Claude Code provider (`scripts/reconcile-pi-extensions.sh`, `scripts/reconcile-pi-claude-code.sh`), pinned Pi packages (`scripts/reconcile-pi-packages.sh`), and repository-owned personal integrations such as the auto-suspend shell service and the clipboard bridge. pstack's own Pi directory (`~/.pi/pstack`, `scripts/reconcile-pi-pstack.sh`) is deliberately not built on Omarchy, because the ticket runner that uses it runs only on the Mac. Omarchy's own aliases (eza ls-family, zoxide cd, etc.) keep priority; the shared file deliberately omits colliding names.
- **Skill distribution is owned by `scripts/reconcile-agent-skills.sh`**: its `*_SKILLS` arrays are the single curation authority (`dot-agents/README.md` documents rationale only, no mirrored lists). It prunes only symlinks resolving into `dot-agents/skills/` and preserves real dirs, files, foreign/broken symlinks (e.g. Omarchy's `omarchy`/`diagnose-crash` links).
- **Gnarbox's Pi profile**: `dot-pi/agent/models.json` declares tailnet-only Studio Ollama models; `setup-platform-configs.sh` calls the skill reconciler with `RECONCILE_OPENCODE_SKILLS=0` so only OpenCode links into the skill pool are retired. Other machines retain OpenCode.
- **Future reconcilers and profile logic belong under `scripts/`**, invoked from `setup-omarchy.sh`'s reconciler list — never as inline mutation logic in a setup entry point. New root-level project dirs must get root-anchored `.stow-local-ignore` entries (`^/name$`) so legacy root stow can't deploy them.

## CONVENTIONS

### Shell Scripts (Bash/Zsh)
- Shebangs: `#!/usr/bin/env bash` or `#!/usr/bin/env zsh`
- Defaults: `${VAR:-default}` pattern
- Error handling: `|| return 1`, validate dirs exist before operating
- Color output: `GREEN/YELLOW/RED/BOLD/NC` variables for user-facing scripts
- `local` for all function variables
- `set -e` for scripts that should fail fast
- NO trailing whitespace on empty lines

### Cross-Platform Pattern (CRITICAL)
Three-path fallback for anything sourced from the system:
```bash
if [[ -f /opt/homebrew/share/TOOL/FILE ]]; then       # macOS Homebrew
  source /opt/homebrew/share/TOOL/FILE
elif [[ -f /run/current-system/sw/share/TOOL/FILE ]]; then  # NixOS
  source /run/current-system/sw/share/TOOL/FILE
elif [[ -f /usr/share/TOOL/FILE ]]; then               # Standard Linux
  source /usr/share/TOOL/FILE
fi
```
Platform detection: `[[ "$OSTYPE" == "darwin"* ]]`

### Git Commits
- Imperative mood: "Add feature" not "Added feature"
- First line: 50 chars max
- Blank line then details if needed

### Nightfly Theme
Colors are centralized in `dot-config/nvim/lua/bryan/core/colors.lua` (Lua table); gh-dash mirrors the palette in `dot-config/gh-dash/config.yml`.

## ANTI-PATTERNS

| Rule | Reason |
|------|--------|
| Never commit API keys/tokens/secrets | Use `~/.secrets/` + `{file:...}` references |
| Never add plugin path without 3-path fallback | Breaks on the other platform |
| Never stow `~/.gnupg/` directory | Contains sensitive unmanaged files; manual symlink only |
| Never overwrite `dot-agents/GLOBAL-CORE.md` with coding guidelines, or add a per-harness copy | It is every harness's behavioral rules file; copies drift |
| Never add to `.stow-local-ignore` without checking nested impact | Its patterns match at every level, not just the root |
| Never run Forgejo merges in parallel against the same base | API returns `HTTP 200` + `merged=true` for both, but only one advances `main`; the loser is recorded with a `merge_commit_sha` that doesn't exist in the repo and can't be reopened. Serialize merges. |

## STOW QUIRKS

- `.stow-local-ignore` blocks AGENTS.md at ALL levels (not just root)
- `scripts/reconcile-agent-rules.sh` links the global rules, which Stow never deploys
- GPG config requires manual: `ln -s ~/code/dotfiles/dot-gnupg/gpg-agent.conf ~/.gnupg/gpg-agent.conf`
- `~/.config` is one folded symlink to `dot-config/`, so `.gitignore` allowlists the managed tools (`dot-config/*` then `!dot-config/<tool>/`). Adopting a new tool needs its own `!` line; never switch back to per-tool deny lines
- `setup-platform-configs.sh` removes symlinks to the retired tmux configuration while preserving foreign files and links

## GIT IDENTITY

- **Default**: snowboardtechie (personal Forgejo + Gitea credential helper), with `~/.gitconfig.local` included last to override machine-local identity/signing settings
- GPG signing on by default (`commit.gpgsign = true`)
- To scope a different identity to a directory, add an `includeIf "gitdir:..."` block pointing at a new identity file
- Global pre-commit hook in `dot-git-hooks/pre-commit` blocks commits without `user.email` and runs `gitleaks` on the staged diff in every repo (warns instead where gitleaks is missing). Tests: `bash tests/test-pre-commit-hook.sh`

## REPOSITORY DELIVERY

- **This repo is an explicit exception to the default wait-for-authorization rule.** Once requested work is complete and verified, commit the task-owned changes directly to `main` and push `origin main` without waiting for a separate commit or push request.
- A local commit is not completion. Verify that `origin/main` contains the pushed commit before reporting the work done.
- Preserve unrelated work: stage only the exact task-owned paths. Never absorb, discard, stash, reset, or rewrite unrelated changes to make the commit or push succeed.
- If `origin/main` has diverged or the push is rejected, stop and report the blocker rather than rebasing or rewriting user work automatically.
- Stage only at commit time, in the same command as `git commit`. Automated pi-durable commits (`dot-config/pi-durable/*.json`) run `git commit` on this checkout and sweep up whatever is already in the index: `git rm` stages immediately, so prefer plain `rm` while editing.

## COMMANDS

```bash
# Install (macOS/NixOS full ownership only — never on Omarchy)
stow . --dotfiles --target $HOME
./setup-platform-configs.sh

# Install (Omarchy, additive agent skills only)
./scripts/setup-omarchy.sh --check    # report, no mutation
./scripts/setup-omarchy.sh --apply

# Reconcile agent skills alone (any platform)
./scripts/reconcile-agent-skills.sh --check
./scripts/reconcile-agent-skills.sh --apply

# Test the reconciler (isolated throwaway homes)
bash tests/test-reconcile-agent-skills.sh

# Test the Omarchy auto-suspend plugin
bash tests/test-reconcile-omarchy-auto-suspend.sh

# Test the clipboard bridge
bash tests/test-omarchy-clipboard-bridge.sh
omarchy plugin validate omarchy/plugins/snowboardtechie.auto-suspend

# Nix rebuild (auto-detects this machine's flake output and confirms it)
update-system   # rebuild with current flake inputs
upgrade-system  # flake update + rebuild

# Every test: tests/*.sh, *.py, *.ts and the Wayfinder adapter's; needs only
# PATH, HOME, TMPDIR and LANG (the ticket runner runs it so before a merge)
bash tests/run-all.sh

# Validation
git diff --check                 # Trailing whitespace check
```

## NOTES

- `gpg-agent.conf` hardcodes `pinentry-mac` — NixOS users must override manually
- This repo syncs to 2 remotes: git.snowboardtechie.com (primary) and a GitHub push mirror
- `AGENTS.md` is globally gitignored via `dot-config/git/ignore`. Repos that need to track it (dotfiles, nix-configs) use `!AGENTS.md` in their `.gitignore` to override.
- `extensions.worktreeconfig` is deliberately OFF here (`core.repositoryformatversion = 0`). It was on with format version 1, which made strict git backends refuse to open the repo — `tea` errored with `does not support extension: worktreeconfig`, and p10k's bundled gitstatusd silently dropped the git prompt segment. Nothing used per-worktree config. If a `git worktree` or `sparse-checkout` operation re-enables it, the prompt goes quiet again: `git config --unset extensions.worktreeConfig && git config core.repositoryformatversion 0`.

## Verifying the setup entry points and reconcilers

`.agents/skills/verify/` is the project skill for proving a change to what setup does to a home: a control command
(`doctor`, `run <journey>`, `cleanup`) that drives `setup-platform-configs.sh`, `scripts/setup-omarchy.sh` and the
reconcilers (`--check`, then `--apply`, then again, with foreign entries) in throwaway homes under a macOS
`sandbox-exec` profile that allows writes only to the run's scratch and no network, plus a feature map. Never run those
scripts against the real `$HOME` to verify them. It was generated with pstack's `create-verification-skill`; correct it
with `maintain-verification-skill`. It replaces none of `tests/`.

- **A journey counts only once it has been seen to fail** on the break it exists to catch.
  `.agents/skills/verify/scripts/prove-breaks` applies each break in `scripts/breaks.json`, runs its journey, and
  restores the file; the feature map lists them. Add a break with every new claim.
- `.agents/` is excluded from Stow (`^/\.agents$` in `.stow-local-ignore`), so the skill never lands in `~/.agents/skills`.

## Notes vault

This repo has `vault/`.

Usage conventions: invoke the `vault-pkm` skill (Claude Code, opencode) or read
`~/code/dotfiles/dot-agents/skills/vault-pkm/SKILL.md` and its `references/`
directly (any agent — the skill content is plain markdown).
Per-vault overrides, if any, live at `vault/AGENTS.md` (advertised here; not
auto-loaded by agents — the skill checks for it explicitly in its Step 1).
