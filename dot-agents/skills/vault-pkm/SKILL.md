---
name: vault-pkm
description: >
  PKM conventions for Bryan's workspaces' vaults (tracked vault/ dirs, plus
  retained snapshots under ~/code/archive/notes/) and personal vault
  (~/second-brain/). Use before planning, researching options, or reading/writing
  notes in any repo with a top-level vault/ or in ~/second-brain/ — and when
  capturing decisions, investigations, or learnings. Encodes orientation,
  MOC-and-spoke topology, atomic-spoke discipline, look-first/never-orphan,
  compiled-project reconciliation, filename/frontmatter rules, and per-vault git
  commits.
---

# Vault PKM conventions

Bryan's vaults are PKM-style: MOC-and-spoke topology, atomic spokes, linked
richly. A living graph, not a filing pile. This skill encodes the shared
conventions across his workspaces' vaults and his personal vault.

## When this applies

- You're operating in a repo with a top-level `vault/` — a tracked directory
  (a workspace's vault, e.g. `~/code/durable-pi-workspace/vault/` or
  `~/code/sgg/vault/`) or a legacy symlink
- You're operating in `~/code/archive/notes/<project>/` directly (retained
  dormant/historical snapshots — check the vault's INDEX.md disposition before
  treating contents as current)
- You're operating in `~/second-brain/`
- You're planning, researching options, or designing a change in a workspace with a `vault/`
- The user is capturing a decision, investigation, learning, or exploration
- You're asked "where should this note go?" or "what does the vault say about X?"

## Step 1 — check for per-vault overrides

Before applying defaults, check if the vault has an `AGENTS.md` at its root:
- A workspace's vault: `vault/AGENTS.md`
- `~/second-brain/`: `~/second-brain/AGENTS.md` (already exists — IS the override file for that vault)

If present:
- Read the override file. Its rules take precedence where they conflict with this skill.
- Check the override's `# Overrides from skill version: <date>` stamp. If the stamp is older than 90 days, warn the user: the skill's references may have changed since the override was written; consider re-reading the references and refreshing the override.

If not present, proceed with skill defaults below.

## Step 2 — at session start in a vault

Read the vault's entry point:
- A workspace's vault: `vault/INDEX.md` (the Map of Content)
- The personal vault, `~/second-brain/`: the `AGENTS.md` at the vault root

Check INDEX.md's `index-last-verified:` frontmatter field. If older than 30 days,
mention this to the user — the Map of Content may have drifted from the vault's
actual MOCs and active threads. This is a fallback warning, not a freshness
window: verified changes to current state trigger reconciliation immediately.

For an agent-maintained workspace's vault, also read `status.md` when present and
the relevant topic MOC before planning, researching, or writing. Before proposing
plans or options, scan standing decisions (`<vault root>/decisions/`) and
active or approved plans (`rg -l '^status:\s*(active|approved)'` under
`<vault root>/plans` or `<vault root>/planning` when present, else `<vault root>`)
rather than relying on a single keyword grep — governing boundary decisions and
active workstreams often use different terms than the prompt. Classify the vault
as active compiled work, a dormant snapshot, or a historical/archive corpus before
treating old state as current.

Pull other files lazily, following wikilinks as work surfaces them. Don't
bulk-load the vault.

## Step 3 — pick the right reference for what you're about to do

| Activity | Load |
|---|---|
| Deciding folder + filename shape for a new note | `references/filename-conventions.md` |
| Writing frontmatter | `references/frontmatter.md` |
| Establishing or linking to a MOC, or any "before I write" thinking | `references/hub-and-spoke.md` |
| Grounding and recompiling an agent-maintained workspace's vault | `references/agent-compiled-workspace-vaults.md` |
| Committing + pushing a vault write | `references/commit-discipline.md` |

For anything ambiguous, start with `references/hub-and-spoke.md` — it covers
the core philosophy (look-first, atomic spokes, never-orphan, refinement triggers)
that informs every other choice.

## Don't write

- Routine work, things derivable from `git log`, daily logs, append-only ingest logs
  that add no information beyond Git
- Mid-conversation captures without naming the path and type first

## For non-Skill agents

This skill's content is plain markdown. Agents without a skill-loading harness (aider, codex
when not using its own skills system, Cursor) can read `SKILL.md` directly, and
should also read all files under `references/` since they won't follow the
routing table dynamically. The mechanism differs; the content is the same.

## See also

- `~/second-brain/AGENTS.md` — the personal vault has its own note shapes
  (Exploration / Decision / Idea) and frontmatter tuned for personal-knowledge
  work; this skill defers to that file for the personal vault's specifics
- `~/code/archive/notes/AGENTS.md` — orientation for agents that land in the
  `~/code/archive/notes` repository of retained vaults directly
