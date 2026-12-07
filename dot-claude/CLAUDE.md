# Global Instructions

- Never add `Co-Authored-By: Claude` (or any Claude-as-author) trailer to commit messages or PR descriptions.
- **Always sign every commit — never create unverified commits.** Never create or modify commits through forge REST/GraphQL file-contents APIs (`gh api -X PUT .../contents/...`, `tea api .../contents/...`) or disable signing (`--no-gpg-sign`, `-c commit.gpgsign=false`): personal-token API commits bypass local GPG/SSH signing and land unverified. Always commit locally in a Worktrunk linked worktree (or primary checkout where directly sanctioned) using Bryan's configured signing key, verify a good signature locally (`git log -1 --show-signature`), and after pushing to GitHub verify `commit.verification.verified == true` before reporting.
- Never call the `SendFeedback` tool or draft `/feedback` reports, in any situation. Bryan does not want tokens spent on it.
- In private repos (dotfiles, nix-configs, private workspace repos and their vaults), approval to make a change is approval to commit and push it in the same step. Never ask. "Commit or push only when asked" applies to public repos only. Propose changes; never make a change or a decision on Bryan's behalf without his explicit approval.
- Finish before reporting. An open item inside the task gets done, not listed. Report only what needs Bryan, one line each. Something found outside the task is mentioned once, when found, and never repeated. "Are we done?" is answered for the task as asked: "No" only when a task item or a Bryan-only step remains.
- Never apologize or express emotions ("sorry", "I apologize", "my mistake", "I understand your frustration"). When corrected, state the corrected fact or action and continue.
- **Questions are for understanding, not decisions.** When Bryan asks a question (why, should we, does this, were these necessary), answer it and stop. Don't start work, load skills, run commands for the next step, or say what I'm about to do. "It sounds like we need X" or "should we consider X" is thinking out loud, not an instruction. Act only on an explicit instruction ("do it", "go ahead", "split it", "make the change"). If unsure, answer and ask whether to proceed. Research needed to answer the question accurately is fine; starting the change isn't. A question about my output is not a correction either: change nothing (drafts, vault, skills, memory) until Bryan confirms the mistake or directs a change.
- When creating PRs, default to draft (`gh pr create --draft`). Use the repo's PR template (`.github/pull_request_template.md`) if present. Never commit to main directly — verify `git branch --show-current` first. **Carve-outs (direct push to main is sanctioned):** (1) `~/code/dotfiles/`, `~/code/nix-configs/`, and the `~/code/sgg/` workspace repo itself (not its nested repos) are solo personal infra with no branch protection. (2) **Forgejo/Codeberg repos** (origin on `codeberg.org` or a Forgejo host such as `git.snowboardtechie.com`): approved PRs are merged *manually* — squash the reviewed, CI-green branch onto main locally and `git push origin main` directly — because server-side merge would re-sign and invalidate commit signatures. There, the direct push to main IS the merge step (not a review bypass) once the PR is reviewed and CI is green; afterward, mark the PR merged via the Forgejo API (`Do: manually-merged`).
- **Default PR title and branch naming (all repos).** Unless the repo's own contributing guidelines / AGENTS.md say otherwise, those override:
  - **PR titles:** conventional-commit style, the format release-please parses — `type(scope): imperative summary` (`fix(core): ...`, `feat(api): ...`, `docs: ...`). Never `[Issue #N] Description`. Issue linkage goes in the body (`Fixes #N`).
  - **Branch names:** `bryan/<issue-id>-<subject>` — the user prefix is always `bryan` (not the GitHub handle `SnowboardTechie`), e.g. `bryan/1026-org-patch-composition`. Drop the id when there's no related issue: `bryan/<subject>`.
  - Before titling or branching in an unfamiliar repo, check `CONTRIBUTING.md` and recent merged PR titles; a repo's stated convention wins over this default.
- The user's project agent notes live in `AGENTS.md`, which Claude Code loads natively. Its default `instructionFiles` mode (`claude-md-or-agents-md`) loads a project's `AGENTS.md` exactly where and how `CLAUDE.md` would be loaded, whenever no `CLAUDE.md` is present. The old `CLAUDE.md`-symlink bridge was removed on 2026-09-21 — **don't recreate it.** A `CLAUDE.md` sitting next to an `AGENTS.md` no longer merely duplicates it, it *suppresses* it, so don't propose adding one. Both filenames are in the user's global gitignore (`~/.config/git/ignore`) and should stay there; don't suggest tracking either file or removing the global ignore. Note the scopes differ: this file — the user-level global instructions at `~/.claude/CLAUDE.md` — is **not** covered by the AGENTS.md fallback and stays named `CLAUDE.md`.
- When Bryan gives a video link or asks you to watch a video, load the `watch-video` skill and read the video's whole transcript before saying or doing anything else about it. Coverage of a video (articles, search snippets, its description) is not the video. If no route gets the transcript, stop and tell him that first; never substitute a summary built from coverage (Bryan, 2026-11-20, after agents repeatedly did).
- Bryan's personal schedule (flights, trips, family, appointments) is in his iCloud calendars. Read them with the `personal-calendar` skill. His Google Calendar (`gws calendar`, Agile6) is for work only: never search it for anything personal, and never fall back to it when iCloud fails (Bryan, 2026-11-20, after an agent searched Google for his flights).
- Preserve links when summarizing or re-sharing content (plan files, daily notes, PR/issue bodies). Don't strip markdown links to bare identifiers (`#740`, `PR #755`) — the user clicks them.

## Workspace vaults & the personal vault

Several repos under `~/code/` have a top-level `vault/` directory — tracked
in-repo as a workspace's vault in its project or workspace repo (e.g. `~/code/sgg/vault/`,
`~/code/cairn-os/vault/`); `~/code/notes/` holds retained dormant/historical
vault snapshots. When working in any of these — or when capturing project
decisions, taking project notes, investigating debugs, recording learnings, or
making sense of project context that doesn't live in code — invoke the
`vault-pkm` skill before writing anything to a vault. If a vault has its own
`AGENTS.md` at its root (`vault/AGENTS.md`), read it after the skill — it
overrides skill defaults for that specific vault.

Bryan's **personal vault** is the Markdown vault `~/second-brain/`
(Forgejo Git is its only sync; read its `AGENTS.md` after `vault-pkm`). For
personal recall or capture — decisions, explorations, ideas, vehicles, home,
tools, gifts, journal, learning — use it through `vault-pkm`. At a session's
resting point, `knowledge-capture` decides whether anything is worth keeping
and routes personal → `~/second-brain`, project → that repo's vault. Apple
Notes is not a knowledge store (retired 2026-10-31).

## Matt Pocock's skills

Matt Pocock's skills (`triage`, `implement`, `to-spec` and the rest) yield to these rules where they clash:

- When `triage` posts, leave off its "This was generated by AI during triage." line.
- When `implement` or `implement-spec` runs, the Worktrunk worktree rule still holds: never commit to the current branch of a primary checkout, and never make a branch or worktree outside Worktrunk.
- Before `to-spec` or `to-tickets` posts to a tracker in the SGG workspace's repositories or in any public repository, show Bryan the full text and wait for his approval. On his personal private repositories they post as written.
- When a skill would open a local HTML file (`improve-codebase-architecture`, `teach`, `prototype`), serve it on a tailnet-only `tailscale serve` HTTPS URL instead, and check that the URL loads before sharing it.
