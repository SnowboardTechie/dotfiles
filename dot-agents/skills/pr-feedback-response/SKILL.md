---
name: pr-feedback-response
description: >
  Use when responding to review comments or feedback on Bryan's own pull
  requests, including pr-feedback-tabs briefings ("PR Feedback: <repo>#<N>").
  Grounds live PR, epic, and sprint state, triages each thread cleanly, drafts
  teammate replies through voice-bryan, and executes approved fixes through
  coding-agent-handoff-supervision and pr-self-review.
version: 1.0.0
author: Bryan Thompson
license: MIT
---

# PR Feedback Response

Respond to review comments on Bryan's own pull requests without guesswork, ticket sprawl, or off-voice drafts.

## 1. Ground live state before triaging

Read every review thread, review summary, comment, and the PR's approval state, then inspect the local branch diff read-only.

Before making any scope or release claim (such as "won't ship in vX.Y" or "out of scope for this release"), verify all three against live state:

1. the parent epic's remaining open sub-issues;
2. the active sprint plan or execution note in the repo's vault; and
3. the current release milestone and target PR list.

Never infer release timing from guesswork or an old note.

## 2. Triage each thread

- **Evaluate from best practice and consumer ergonomics.** Treat a newly written or experimental ADR as revisable, not immovable dogma. When a reviewer raises a better practice, weigh it on its merits; ADRs drift during implementation and get trued up.
- **Default to fixing small, clear, low-risk items in the current PR** instead of spawning follow-up issues.
- **Never invent unrequested follow-up issues**, and never re-introduce a follow-up issue Bryan already rejected.
- **Never add unchecked future-version acceptance criteria** onto an epic that is closing in the current sprint.
- **Frame approved future-version issues on their real dependency**, such as the upstream/downstream change or planned release work they belong to — never as "Deferred from #<PR>".
- **When keeping current behavior as designed**, state the reason directly without adding unasked caveats that read like a known bug.

## 3. Draft replies and present one concise plan

Load `voice-bryan` before drafting any teammate-facing reply.

Present one compact numbered list (one entry per thread) containing:

- disposition (fix in-PR, clarify, or push back with evidence);
- exact file and change if editing; and
- the complete draft reply.

Keep the plan scannable. Stop and wait for explicit approval before making file edits, commits, pushes, or GitHub writes.

## 4. Execute and verify after approval

- Delegate code edits to visible Rex background agents via `coding-agent-handoff-supervision`.
- Run `pr-self-review` on the exact candidate commit before reporting ready or posting.
- **Check Release Please footer wrapping.** When a PR description contains a `BREAKING CHANGE:` footer (or modified conventional-commit trailers), test parsing on a ~72-column wrapped copy of the PR body. GitHub wraps squash-merge commit bodies near 72 columns, which splits parentheticals across lines and can break Release Please's conventional-commit parser. Avoid parentheticals inside `BREAKING CHANGE:` footers.

## 5. Close out

- Verify every pushed commit is GPG-signed (`commit.verification.verified == true`).
- Check `closingIssuesReferences` on the PR body so no unrelated issue is accidentally closed.
- Post only the exact approved replies.
- Report concisely what landed, what was posted, and any remaining blocker.
