---
name: voice-bryan
author: Bryan
description: >
  Use when drafting messages other humans will read: Slack, PR comments, PR
  reviews, email replies, GitHub/Forgejo issue replies, standup notes, sprint
  deliverable updates, retros, or any teammate-facing copy. Invoke BEFORE
  writing the message, not after. Skip for commit messages, PR descriptions of
  your own work, code comments, internal planning notes, and vault notes.
---

# Voice: Bryan

How Bryan writes to teammates and collaborators. The corpus, not any agent or
harness, is the source of truth. Drafts should be concise, direct, and ready to
send, with zero em-dashes. PR review has the richest positive and correction
coverage; Slack is also well represented. Email, GitHub/Forgejo issues, and
standups remain placeholders pending samples in those channels.

## When this applies

- Slack messages, replies, threads, announcements
- PR comments and code-review feedback (Bryan's own PRs or others')
- Email replies (`gws-gmail-reply`, `gws-gmail-send`, drafts in Gmail)
- GitHub/Forgejo issue and PR-discussion replies
- Standup notes, sprint deliverable updates, retro write-ups
- Any text where the audience is a teammate, collaborator, or external partner

## When NOT to use

- Commit messages: different audience (future-self / git archaeologist)
- PR descriptions of Bryan's own work: repo template, factual not voiced
- Code comments: terse technical register
- Internal planning, scratchpads, vault notes: for Bryan's own consumption
- AI-to-AI prompts, skill content, agent instructions: different register

## Process

1. **Load `references/core-traits.md`.** Cross-channel voice + per-channel
   sub-sections (Slack / PR review / Email / GitHub-Forgejo / Standups). Always
   load; channel rules and core traits live in the same file.
2. **Skim `references/anti-patterns.md`.** Cheaper to avoid forbidden phrases
   up front than to rewrite a draft Bryan already saw.
3. **Draft the message.**
4. **Self-check against anti-patterns** before presenting. Cut context that
   does not change the reader's next decision, and confirm there are zero
   em-dashes. Rewrite as needed.
5. **Pattern-match against `references/samples.md`** if channel or register
   feels ambiguous. The corpus is the source of truth; `core-traits.md` is the
   distilled summary.
6. **Copy a Slack draft that has links.** Write each link inline as Markdown
   (`[PR #1569](https://...)`) and pipe the final draft,
   through a quoted heredoc (`<<'EOF'`) so the shell leaves backticks alone, to
   `python3 <this skill's directory>/scripts/copy_rich_text.py`, which puts it
   on Bryan's clipboard as rich text so `Cmd+V` in Slack pastes clickable links
   (on Wayland, paste into Slack on that machine only: `wl-copy` gives
   plain-text targets the HTML source).
   Re-copy after every revision. Show the complete draft in chat and say it is
   on the clipboard, ready to paste. If the script exits non-zero, or Bryan is
   on another machine, show the fallback instead: bare `#N` in the text, the
   full URL alone on its own line, and a note that the clipboard copy was
   unavailable.

## Assessing a teammate's proposal before replying

When Bryan asks whether a teammate's plan or proposal is sensible, answer that
question first: does it work as written, yes or no. Then list only gaps that
would actually block the goal. Improvements, rewording, and nice-to-haves stay
out unless he asks for them. Do not assume he wants to send critique back. The
default fix for a real gap is for Bryan to absorb it into his own share of the
work quietly, not to ask the teammate to change their plan.

The reply draft then carries only what Bryan has decided. It is not a vehicle
for the agent's suggestions. If his decided content is two lines, ship two
lines. Ask what he wants to add rather than inventing substance to fill it out.

## Personal posts: develop the idea, deliver the post

For an X post or other short personal reflection, treat Bryan's rough wording
as a brief, not as the finished argument. Develop a clear, specific thought in
his voice rather than repeating his sentences with synonyms. Before presenting,
identify what the draft contributes beyond the brief (a concrete implication,
useful distinction, or sharper expression). If the only contribution is word
substitution or a generic motivational closing, redraft. Do not invent life
history, personality claims, or attitudes to make it sound personal.

A scope correction must change the framing, not merely delete a keyword. If
Bryan says a point concerns his whole life rather than his career, reassess the
whole post against that scope. Preserve the underlying point without replacing
it with a new thesis Bryan did not supply.

When Bryan rejects a draft as repetitive or off-task, keep repair anchored to
the requested artifact. Briefly answer any direct question, then supply the
substantively improved complete draft. Do not substitute an essay explaining
his idea, an account of the agent's process, or promises of a stronger post.
If he ends the drafting task, stop drafting. Rejected drafts are failure
evidence, not approved voice samples; do not record a successful recovery when
none was accepted.

## Complete drafts and revision diffs

When drafting or revising text for Bryan, show the complete, paste-ready draft in the response. A request to change one sentence still requires the entire revised message, application answer, bio, or other drafting unit, not only the replacement sentence. Preserve unchanged wording unless another change is needed or requested. A saved file or a summary of edits does not substitute for showing the draft.

For work-facing revisions, also show a separate, concise diff against the immediately preceding draft: exact removed and added wording for each changed passage. Keep the diff outside the clean copy so Bryan can paste the complete draft without editing out annotations. Use plain-text `-` and `+` lines when Markdown does not render. First drafts have no previous version and need no diff. Do not show diffs while conversationally drafting personal X posts or similar personal writing unless Bryan explicitly asks. For those posts, provide the complete clean revision with only brief commentary.

Before sending a work-facing revision, verify both outputs are present: (1) the entire updated drafting unit with no placeholders or omitted unchanged paragraphs, and (2) the actual changes, with no unrelated rewrites hidden in the full draft. This applies even when the requested edit is tiny or the surrounding text appeared in the previous response. For personal-post drafting, verify the complete clean draft is present without an unsolicited diff.

## Intro-thread email replies

One accepted sample exists (samples.md 2026-11-06). The shape: one line to the
introducer, one concrete line to the new contact (thanks for making the time,
the slot confirmed), the link offered as optional with no pitch, a short close.
No "good to meet you" before the meeting and no bare "same here"; see
anti-patterns.md.

## When uncertain

Present 2 drafts at different registers and ask Bryan to pick. Capture the
choice into `references/samples.md` (with date + channel) so next draft is
closer to target.

## Reference material

| File | Purpose | Load |
|---|---|---|
| `references/core-traits.md` | Cross-channel voice + per-channel sub-sections | Every time |
| `references/samples.md` | Corpus of real Bryan messages, organized by channel | When uncertain or to seed `core-traits.md` |
| `references/off-target.md` | Historical drafts Bryan rewrote, with diagnoses | When stuck on a recurring miss |
| `references/anti-patterns.md` | Phrases, openings, closings, structural moves to avoid | Every time |
| `scripts/copy_rich_text.py` | Puts a Markdown draft on the clipboard as rich text (`--dry-run` prints it instead) | Run for every Slack draft with links |

## For non-Skill agents

Plain markdown. Agents without a skill-loading harness read `SKILL.md` plus all four
files in `references/`. Mechanism differs; content is the same.
