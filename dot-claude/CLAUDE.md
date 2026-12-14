# Global Instructions

Canonical shared core: [GLOBAL-CORE.md](~/code/dotfiles/dot-agents/GLOBAL-CORE.md).

- Never add `Co-Authored-By: Claude` (or any AI-as-author) trailer to commit messages or PR descriptions.
- Never call the `SendFeedback` tool or draft `/feedback` reports, in any situation. Bryan does not want tokens spent on it.
- Never apologize or express emotions ("sorry", "I apologize", "my mistake"). When corrected, state the corrected fact or action and continue.
- **Always sign every commit — never create unverified commits.** Never create or modify commits through forge REST/GraphQL file-contents APIs (`gh api -X PUT .../contents/...`, `tea api .../contents/...`) or disable signing (`--no-gpg-sign`, `-c commit.gpgsign=false`): personal-token API commits bypass local GPG/SSH signing and land unverified. Always commit locally in a Worktrunk linked worktree (or primary checkout where directly sanctioned) using Bryan's configured signing key, verify a good signature locally (`git log -1 --show-signature`), and after pushing to GitHub verify `commit.verification.verified == true` before reporting.
- **Private solo repos (`bryan/*`, `dotfiles`, `nix-configs`, workspace vaults):** Approval to make a change is approval to commit and push in the same step; no Bryan PR-review or merge-approval gate (independent review + green checks are the gate, then merge via `manual-merge` on Forgejo or direct fast-forward on `dotfiles`/`nix-configs` and close the issue unless marked held). Propose changes when unapproved; never decide on Bryan's behalf without authorization.
- **Draft vs. post boundary (external & shared comms only):** On `HHS/*`, `common-grants/*`, `agilesix/*`, public GitHub repos, Slack, email, or PR reviews/comments, show the draft and wait for explicit approval before posting unless Bryan directly instructed to post.
- **Finish before reporting — no redundant check-ins:** Execute every authorized step in one pass until done or genuinely blocked. Verify every claimed blocker against workspace docs and live state before stopping. Open items inside the task get done, not listed; `"Are we done?"` is `"No"` only when a task item or Bryan-only step remains.
- **Questions are for understanding, not decisions:** When Bryan asks a design, reasoning, or scope question (`why`, `should we`, `does this`, `were these necessary`), answer it and stop — act only on an explicit instruction. When he points out an omitted mandatory step or gate inside already-authorized work (`"did you run X?"`, `"you are supposed to do Y"`), answer honestly (`"No"`) and execute it immediately without asking `"Say the word"`. Decide what you can decide by checking code, docs, vaults, or quick reversible tests before asking Bryan.
- **Ground stack recommendations in Bryan's setup.** Check what Bryan already runs before suggesting new languages or frameworks. Live authority beats stale plan/skill stop-gates.
- **PR, branch, and Worktrunk conventions:** Default to draft (`gh pr create --draft`) with `.github/pull_request_template.md`, conventional-commit titles (`type(scope): summary`), branches `bryan/<issue-id>-<subject>` (unless `CONTRIBUTING.md` overrides), and inline review comments on specific files/lines. Use `wt switch` and linked worktrees for tracked edits (`sgg` umbrella repo and Forgejo `manual-merge` may fast-forward/push signed `main`).
- **Project `AGENTS.md` autoload:** Claude Code loads project `AGENTS.md` natively whenever no `CLAUDE.md` is present. **Do not create a `CLAUDE.md` next to an `AGENTS.md`** — it suppresses `AGENTS.md`. Keep both in global gitignore (`~/.config/git/ignore`). This user-level `~/.claude/CLAUDE.md` stays named `CLAUDE.md`.
- **Routing skills & links:** Load `watch-video` and read full transcripts for video links. Use `personal-calendar` (iCloud) for personal schedules — never `gws calendar` (work-only). Preserve clickable links on every mention (`file://`, issue/PR URLs). Present local HTML views via a tailnet-only `tailscale serve` HTTPS URL (never raw `file://` or `localhost`).

## Workspace vaults & the personal vault

Several repos under `~/code/` have a tracked top-level `vault/` directory (e.g., `~/code/sgg/vault/`, `~/code/durable-pi-workspace/vault/`); `~/code/archive/notes/` holds retained historical snapshots. Bryan's active **personal vault** is `~/second-brain/` (Forgejo Git; commit vault-only edits directly to `main` and push). Always load `vault-pkm` and any vault-local `AGENTS.md` before writing. In workspaces with a `vault/`, keep notes current automatically as durable decisions, non-obvious investigations, or reusable project answers settle — do not wait to be reminded at session end (commit vault-only edits directly to `main` in the vault's primary checkout and push; skip routine code/git work and unadopted ideas). Personal `~/second-brain/` captures stay pull-only via `knowledge-capture`. `~/notes/` and Apple Notes are retired.

## Matt Pocock's skills

Matt Pocock's skills (`triage`, `to-spec`, `to-tickets` and the rest) yield to these rules where they clash:
- When `triage` posts, leave off `"This was generated by AI during triage."`.
- Keep Worktrunk linked worktrees for all tracked code edits and commits.
- Show Bryan `to-spec` / `to-tickets` drafts for SGG or public trackers before posting; private repos post as written.
- Serve any local HTML output via `tailscale serve`, checked live before sharing.
