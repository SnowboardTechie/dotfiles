---
name: knowledge-capture
author: Bryan
description: >
  Use when durable knowledge settles during work or at a session's resting point
  or end to decide what is worth keeping and where it belongs. Workspace vaults
  (`vault/`) are kept current automatically as verified findings and adopted
  decisions land; personal vault (`~/second-brain`) captures remain pull-only
  (triggers: "anything worth capturing?", "any notes we should save from this
  session?", "should this go in the vault / second brain?", "capture this", or
  /knowledge-capture). Both destinations write through vault-pkm. This skill is
  the judgment of *whether, what, and which destination*; the mechanics belong to
  vault-pkm and the destination vault's AGENTS.md.
---

# Knowledge capture

The end-of-session triage step: decide whether anything from the work just done
earns a durable note, of what kind, and in which backend — then hand the
writing to that backend's skill. This skill is **judgment and routing, not
mechanics.**

| Knowledge is about… | Backend | Skill |
|---|---|---|
| Bryan's life: decisions, explorations, ideas, vehicles, home, tools, gifts, journal, learning | `~/second-brain` (Markdown, Forgejo Git) | `vault-pkm` + `~/second-brain/AGENTS.md` |
| A project or workspace: code, plans, issues, handoffs, architecture, DX artifacts, reviews | that repo's Markdown vault (`vault/`, `~/code/archive/notes/<project>/`) | `vault-pkm` |
| Agent behaviour corrections, "remember to…" for the agent itself | the harness's native instructions/memory (`AGENTS.md`, `CLAUDE.md`, or bot `memory/`) | none — route behavioral fixes via `skill-retrospective` or native memory |

Do not write personal knowledge to any store other than `~/second-brain`.

## Workspace vaults vs. personal vault authorization

The two destinations have different write gates:

- **Workspace vaults (`vault/` in a project or workspace repo) — update as knowledge settles.**
  Do not wait for Bryan to remind you at the end of a conversation, and do not
  stop for a slate-and-wait round when the knowledge is verified against
  code/tools/docs or explicitly adopted by Bryan. Once a decision, non-obvious
  investigation finding, operational gotcha, or reusable architecture fact
  settles, load `vault-pkm` and any `vault/AGENTS.md` + `INDEX.md`, extend an
  existing note (or add an atomic spoke), reconcile `INDEX.md`/`status.md`,
  commit vault-only changes directly to `main` in the vault's primary checkout,
  and push. Link the updated note(s) briefly in your reply. Only pause to ask
  when adoption, scope, or structural layout (a new top-level folder or MOC) is
  genuinely unclear.
- **Personal vault (`~/second-brain`) — pull-only unless authorized.**
  Default to presenting a triaged slate and waiting for Bryan to pick. Treat an
  explicit end-of-session closeout request (*"any notes to save before I end
  this chat?"*) or direct capture instruction as authorization to write and
  sync decisions Bryan already adopted, without another approval round.

Answer a substantive new question before capture housekeeping. If Bryan
interrupts drafting to resume discussion, stop writing. Before resuming a
partial capture, re-read the live target (pull and read the live Git copy):
another session may already have saved it or advanced the plan.

Two failure modes this exists to prevent:

- **Writing personal notes without authorization.** For `~/second-brain`,
  *"Anything worth capturing?"* is a question, not write authorization —
  propose a triaged slate and write what is picked.
- **Provenance pollution (both destinations).** Laundering an agent-synthesized
  heuristic or a half-floated idea into the record as if Bryan had decided it.
  Agent-proposed ideas qualify only after Bryan explicitly approves or adopts
  them.

---

## The spine

### Step 1 — Route, then load the backend's conventions

Decide the backend from the table above before anything else. Mixed sessions
split: the project part goes to the workspace's vault, the personal part to
`~/second-brain`. Then load `vault-pkm` and the destination's own `AGENTS.md`
(`~/second-brain/AGENTS.md` for personal: note shapes, folders, frontmatter,
commit discipline; a project's `vault/AGENTS.md` and `INDEX.md` otherwise).
Search for existing notes to extend. Do not freelance structure from memory.

### Step 2 — Sweep the session for candidates

List everything that *might* be note-worthy; triage happens next. For each,
note **what it is** and **who produced it** — Bryan/the team or the agent —
plus whether Bryan explicitly adopted an agent-proposed idea.

### Step 3 — Triage: two tests, then a tier

**Test A — Provenance and adoption (hard).** Did Bryan or the team decide,
discover, or produce this? If the agent proposed it, did Bryan explicitly
approve or adopt it? "mm, maybe" is not adoption.

**Test B — Already captured / derivable.** Is it in the active project
instructions, the code, the git log, or an existing note? Then link, don't
duplicate.

**Tier** (for what survives):

- **capture-now** — shaped knowledge: a decision + its why, a confirmed
  investigation, an observed behaviour, a learning → a full note.
- **defer-until-signal** — a live but unshaped idea → a one-line seed (an
  `Idea` note in `~/second-brain`; an "Open threads" line in the workspace's vault's
  `INDEX.md`).
- **decline** — routine, derivable, or failed a test → nothing.

### Step 4 — Decide whether to write directly or present a slate

- **Workspace `vault/` (clear provenance & verified/adopted):** skip the slate
  and go straight to Step 5.
- **Personal `~/second-brain` (outside an explicit closeout/capture request),
  or any item whose adoption, scope, or destination is unclear:** show
  survivors with tier, note type, backend, and destination folder/path, then
  **stop and let Bryan choose.** "Nothing worth capturing" is a correct and
  common answer.

### Step 5 — Write via the backend skill

Both destinations → `vault-pkm`: search first, name the path, extend an
existing note where one fits, otherwise create one with the vault's filename,
frontmatter, and linking rules; then commit directly to `main` in the vault's
primary checkout, push per that vault's `AGENTS.md`, and confirm local `HEAD`
equals the remote.

Any structural change — a new folder, a new MOC — is itself a decision:
name it and get a yes first.

---

## Interaction contract (hard rules)

- Workspace `vault/` updates run automatically for verified findings and adopted
  decisions; personal `~/second-brain` captures still require authorization (a
  slate pick or an explicit closeout/capture request).
- The provenance test requires empirical verification or explicit adoption.
- "Nothing worth capturing" is a valid and common result — do not write notes
  for routine sessions.
- Route before writing; never put project plans in `~/second-brain` or personal
  reflection in a workspace's vault because it was convenient.
- defer ≠ a full note.
- Don't duplicate what instructions, code, git, or an existing note hold.

## Red flags — STOP

- Writing to `~/second-brain` before showing a slate (outside an authorized
  closeout or direct capture request).
- Capturing an agent-proposed convention or tentative idea Bryan has not
  adopted.
- Writing personal knowledge to any store other than `~/second-brain`.
- Creating a folder/MOC to fit a capture without asking.
- Manufacturing a note because a blank answer feels unhelpful.

## See also

- `vault-pkm` — Markdown vault mechanics for both destinations: topology,
  frontmatter, links, commit discipline.
- `~/second-brain/AGENTS.md` — personal note shapes, folders, and Git rules.
