# dot-agents

Single source of truth for what Bryan's four coding-agent harnesses share — **Pi**,
**Antigravity**, **Claude Code**, and **OpenCode**:

- [`GLOBAL-CORE.md`](GLOBAL-CORE.md): the one global rules file, linked into each
  harness's user-level rules path by
  [`../scripts/reconcile-agent-rules.sh`](../scripts/reconcile-agent-rules.sh)
  (`~/.pi/agent/AGENTS.md`, `~/.claude/CLAUDE.md`, `~/.gemini/config/AGENTS.md`,
  `~/.config/opencode/AGENTS.md`, `~/.pi/pstack/AGENTS.md`). It replaced four
  per-harness copies that drifted; keep it under 24,000 bytes.
- [`agent-config.json`](agent-config.json): which harness and model fill each
  role (implementer, the two cold reviewers, the namer, the classifier), read
  through `lib/agent_config.py` and `lib/agent-config.ts`.
- [`hooks/`](hooks/): the Antigravity CLI's Rex and guardrails hooks, wired by
  `../dot-gemini/config/hooks.json` (linked by `../scripts/reconcile-antigravity.sh`),
  over the same `lib/` cores Pi's extensions use; `scripts/agy-statusline.sh` is
  the optional status-line segment.
- `skills/`: the personal agent skills, below.

## How it works

`skills/` is the skill pool: flat, one directory per skill, one canonical copy. Each harness
gets a *curated subset* via per-skill symlinks created by
[`../scripts/reconcile-agent-skills.sh`](../scripts/reconcile-agent-skills.sh):

```
~/.agents/skills/<name>          -> dot-agents/skills/<name>  # Shared (Pi + Antigravity parity)
~/.claude/skills/<name>          -> dot-agents/skills/<name>
~/.config/opencode/skills/<name> -> dot-agents/skills/<name>
~/.pi/agent/skills/<name>        -> dot-agents/skills/<name>
~/.gemini/config/skills/<name>   -> dot-agents/skills/<name>  # Antigravity-only add-ons
```

The reconciler is idempotent and has two modes: `--check` reports the plan
without touching anything; `--apply` links the curated skills, prunes symlinks
that are no longer curated, and **never touches** anything that isn't a symlink
into this skill pool — so Claude's own skill entries (such as the claude.ai-synced `synced/` directory) and
Omarchy's packaged skill links (`omarchy`, `diagnose-crash`) are left alone.
The legacy `setup-platform-configs.sh` delegates its agent-skill step to this
reconciler, and `scripts/setup-omarchy.sh` invokes it as one payload in the
additive Omarchy setup.

Why a flat skill pool instead of per-harness subfolders: most skills are wanted by 2+ harnesses.
Subfolders would force either duplicate copies or a `common/` + cross-folder symlink
layer. A flat skill pool keeps one copy of each skill and makes "give harness X skill Y" a
one-line change to a curation array.

## Curation

`~/.agents/skills` is the **Shared** pool for Pi + Antigravity parity (33 portable
dev, SGG, VPS, life-ops and Rex orchestration skills, including `next-session`,
`draw-it` and `coding-agent-handoff-supervision`, since the Antigravity CLI drives
Rex background agents too); Pi and Claude Code get the same set. Antigravity's own
`~/.gemini/config/skills` gets nothing extra since `dual-pr-review` retired (2026-12-16). Personal knowledge
lives in `~/second-brain/` (Forgejo Git), written through `vault-pkm` like any
other vault, with `knowledge-capture` routing resting-point captures between it
and workspace vaults.

Retired skills (`apple-notes-pkm`, `vault-capture`, `code-review`, `grilling`,
`wayfinder`, `tdd`, `diagnosing-bugs`, `codebase-architecture`, `guided-learning`,
`bot-planning`, `bot-reminders`, `rex`, `gamedev`, `obsidian`, `find-skills`,
`superwhisper-meetings`, `weekly-planning`, `hex-meeting-notes`,
`multiagent-pr-review`, `dual-pr-review`, `catalog-review`, `dependency-triage`,
`dx-preview`, `proven-cores`, `sync-hold-branch`, `technical-demo-preparation`) are listed in
`RETIRED_SKILL_POOL_TARGETS` so the reconciler prunes any stale symlinks.

The **single authoritative curation source** is the set of `*_SKILLS` Bash arrays
in [`../scripts/reconcile-agent-skills.sh`](../scripts/reconcile-agent-skills.sh):
`COMMON_SKILLS`, `SHARED_SKILLS` (`~/.agents/skills`), `PI_SKILLS`, `CLAUDE_SKILLS`,
`OPENCODE_SKILLS`, and `ANTIGRAVITY_SKILLS` (`~/.gemini/config/skills`, empty today but still reconciled so stale links prune). A skill existing in the skill pool does not mean every
harness receives it. This README intentionally does not mirror the full
membership lists — read the arrays.

## Adding or re-curating a skill

1. Create `skills/<name>/SKILL.md` (plus optional `references/`, `templates/`).
2. Add `<name>` to the relevant `*_SKILLS` array(s) in
   `scripts/reconcile-agent-skills.sh` (`COMMON_SKILLS`, `SHARED_SKILLS`,
   `PI_SKILLS`, `CLAUDE_SKILLS`, `OPENCODE_SKILLS`, or `ANTIGRAVITY_SKILLS`).
3. Run `./scripts/reconcile-agent-skills.sh --check`, review the plan, then
   re-run with `--apply` to (re)build the symlinks.

To pull a skill from a harness, drop it from that harness's array and re-run `--apply`
— the prune step removes the now-stale symlink.

## Writing a skill that actually gets loaded

A skill body is a **context pointer**: it earns its place by being loaded at the
right moment, not by containing everything.

**When disclosure fails — when the agent had the reference and did not open it,
or opened the wrong one — sharpen the pointer's trigger wording first.** Say when
to reach for it in the words someone would actually use at that moment, and name
what it decides. Inlining the referenced body is the *last* resort: it grows the
always-loaded surface every future session pays for, and it usually treats a
discoverability problem as a content problem. Inline only after a sharper
trigger has been tried and still missed.

Corollary: a reference nothing points at clearly is not a reference, it is dead
weight. Delete it or give it a real trigger.

## Adaptations from skill sources

Skills adapted from a skill source keep a source record under
[`skill-sources/`](skill-sources/): the skill source's repository and commit, the license, one
entry per adaptation mapping the source's paths to canonical local paths, what was
changed and why, which of the source's rules were accepted or rejected, and the list of
the source's files worth watching. Each adapted `SKILL.md` carries a one-line
pointer to its source record rather than repeating its own adaptation history.

Matt Pocock's skills ([`skill-sources/mattpocock-skills.json`](skill-sources/mattpocock-skills.json))
are not adapted: harnesses load a curated subset as written from one checkout.
[`../scripts/reconcile-mattpocock-skills.sh`](../scripts/reconcile-mattpocock-skills.sh)
keeps it at the source record's `commit` in `~/.local/share/mattpocock-skills`,
removes legacy directory entries from Pi's settings, and links each curated
skill into `~/.agents/skills` (Shared for Pi + Antigravity), `~/.claude/skills`,
and `~/.config/opencode/skills` under its own name. The skills the source
record's `excluded` names are omitted and pruned if present. Those
links are not skill pool links: the skill pool's reconciler never touches them,
and his script owns only links into the checkout.

On 2026-11-16 the skill pool's adapted copies retired in favour of his: `grilling`,
`wayfinder`, `tdd`, `diagnosing-bugs`, `codebase-architecture` (his
`codebase-design` and `improve-codebase-architecture`) and `guided-learning`
(his `teach`), after the local `code-review`. What stays local sits on top of
or under his skills: `pr-self-review`'s review contract
(`pr-self-review/references/review-contract.md`), `teammate-pr-review` (his
`code-review` plus Risk, Ponytail and Bryan's drafting rules), and the Forgejo
adapter under [`forgejo-tracker/`](forgejo-tracker/), which his `wayfinder`
reaches through a workspace's tracker doc and the `forgejo-map` command.

The pi-bots scheduled job `mattpocock-skill-watch` advances Matt Pocock's pin by itself
(Bryan, 2026-11-16). Each week, when his repository's `main` is ahead of the pin, it moves `commit`,
`version` and `verifiedOn` in the source record, runs the reconciler, checks that Pi
loads every promoted skill not in `excluded` from the checkout, commits the source record alone to
`main` and announces the advance in Matrix with the rollback. A failed load
puts the old pin back. Every other source's pin is still a reviewed change.

Every other source is adapted, and its pin is a reviewed change:
[pstack-claude](skill-sources/pstack-claude.json) (`black-box-verification`) and
[Ponytail](skill-sources/ponytail.json), the plugin the review contract's Ponytail
pass (also called the simplicity review) is named after and adapted from. The
pi-bots scheduled job `adapted-skill-watch` reads every record whose
`updatePolicy.autoApply` is false, each of which must name it as `monitor`.
Weekly, for each source whose watched files changed since the pin, Steve posts
in `studio-alerts` how many commits behind the pin is and which watched files
changed; it posts nothing otherwise, and never edits a record. A refresh then
reads each change, records it under `refreshes` as accepted or rejected with a
reason, adopts what is accepted with the smallest edit, and advances `commit`,
`version` and `verifiedOn`.

## Notes

- All per-skill symlinks in `~/.agents/skills`, `~/.pi/agent/skills`,
  `~/.claude/skills`, `~/.config/opencode/skills`, and `~/.gemini/config/skills` point into this repository,
  so editing through a linked path mutates the tracked pool.
- Some skills carry **local-only, gitignored** content (e.g. `voice-bryan`'s
  verbatim corpus under `references/`). It lives in the skill pool directory on each machine but
  is never committed; a fresh clone starts without it.
- This skill pool replaced two former per-harness copies (`dot-claude/skills/`,
  `dot-config/opencode/skills/`) that drifted out of sync.
