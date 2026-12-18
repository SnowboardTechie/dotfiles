---
name: ship
description: Use when a branch is ready to push and open as a draft pull request on GitHub or Forgejo.
version: 2.0.1
author: Bryan Thompson
license: MIT
---

# Ship

## Overview

Push the current branch, create or update one **draft** pull request, fill the
repository's PR template, apply labels only when authorized, and report the
clickable URL. This skill does not merge or declare the branch review-ready.

For end-to-end issue work, use `issue-work`. For an independent review of an
already-open PR, use `pr-self-review`. To decide whether a draft is ready, or to
mark it ready and request human reviewers once Bryan says so, follow
`references/ready-for-review.md`. It includes re-watching CI after every push,
because audit jobs fail on newly published CVEs.

## When to Use

- "Ship this branch"
- "Push this and open a PR"
- The final publication phase of `issue-work`

Do not use for direct-to-main work or for merging an approved Forgejo PR; use
the repository's merge policy and `manual-merge` where applicable.

## Procedure

### 1. Detect the repository and forge

Load `references/forge-detection.md` and run its linked
`scripts/parse-forge-remote.sh` helper. Stop on an unknown forge or ambiguous
repository; do not guess.

Completion criteria:

- current branch, default branch, forge, host, and `owner/repo` are known;
- the current branch is not the default branch;
- authentication is available through `gh` or `tea` without printing a token;
- zero or one open PR exists for the branch; more than one is ambiguous and
  blocks publication.

Record one authority mode:

- `generic`: preserve this skill's explicit publication-approval gate; or
- `issue-work-authorized`: require `issue-work`'s recorded implementation/delivery
  authority plus explicit `labels_authorized` (`false` by default). This includes
  Bryan's authorized execution of an approved SGG issue handoff under its
  established draft-PR closeout, not only a literal `work <URL>` command. Explicit
  no-publication or earlier stopping boundaries still override that workflow.

### 2. Verify the branch and exact-candidate review

Inspect `git status`, the branch diff, and the repository's own instructions.
Run the relevant test, lint, typecheck, and formatting checks.

For every candidate authored by the authenticated user, an exact-candidate
review is mandatory before publication:

- when `issue-work` supplies a current pre-PR `pr-self-review` state directory, run
  `pr-self-review/scripts/check_self_review.py --state-dir {state-dir} --worktree
  {worktree} --base {base}` and require exit 0;
- otherwise, run the integrated review contract in `pr-self-review`'s
  `references/review-contract.md` against immutable base/head SHAs:
  Standards and Spec, conditional Risk, then mandatory Ponytail in one review
  context; use an independent background agent when the active orchestrator authored the code;
- require every artifact (the cold reports may keep the identity of `summary.md`'s
  `cold_review_head` after a Nit-only correction, `pr-self-review` §6) to
  identify the same base SHA, head SHA, merge-base SHA, diff hash, expected
  branch, and clean worktree;
- invalidate the review after any candidate change and rerun the complete
  review, except after a Nit-only correction (`pr-self-review` §6).

When dispatching that background agent, hand it the spec as acceptance criteria stated as
outcomes, one line each (`the release gate blocks at high`, `the job graph is
unchanged`, `nothing consumer-facing moves`). The diff is the inventory of edits.
A spec that lists the edits (`with a comment recording why`) pre-approves their
form and blinds Ponytail to it.

A background agent's self-check, an unstructured skim, build output, or an artifact that
omits Ponytail never satisfies this gate. A systematic orchestrator review of a
background-agent-authored candidate does satisfy independence; an orchestrator-authored candidate
requires an independent review context (on Pi, a visible read-only Pi background agent;
see `pr-self-review` §1). Missing or stale Ponytail evidence blocks
publication.

If a caller supplies already-current verification and review artifacts, inspect
them and avoid rerunning unchanged expensive checks. Any failed or missing
required check or review blocks publication.

A PR for authored work is created only through this skill; a `gh pr create` or
`tea` call outside this skill skips this gate.

### 3. Draft the PR body

Find the repository's PR template in the standard locations. Fill it using
`references/pr-body-fill.md`.

Source priority:

1. A current issue-work summary, approved plan, or review artifact.
2. Commit history and `git diff <default>...HEAD`.

Preserve every template section. Replace placeholders, justify checkbox
selections, use `N/A` only when genuinely inapplicable, and preserve clickable
issue/PR links. Never add AI attribution, and don't add draft-status or
permission disclaimers to the body.

Choose only labels supported by the repository and justified by the diff. In
`issue-work-authorized` mode, skip labels unless `labels_authorized: true` was
separately recorded. Do not apply speculative labels merely because they are
inexpensive.

### 4. Obtain publication approval

Show the user the proposed title, complete body, base/head branches, and labels.
Ask for approval immediately before the push/API calls unless the user already
explicitly approved publishing this exact PR in the current task.

A generic request to implement or review code is not approval to publish it. In
`issue-work-authorized` mode, recorded issue-work delivery authority satisfies
this gate for ordinary push and one draft PR create/update, including title/body
synchronization. For Bryan's SGG issue work, executing an approved implementation
handoff carries the established draft-PR closeout unless explicitly withheld;
do not demand that he repeat the exact `work <issue URL>` wording. It does not
authorize labels, draft/ready transitions on an existing PR, comments, merge, or
any other forge mutation.

### 5. Push

```bash
git push -u origin <branch>
```

Stop on non-authentication push errors. For GitHub only, if the configured
remote uses SSH, the push fails specifically because SSH authentication is not
available to the agent process, and `gh auth status` confirms an authenticated
HTTPS-capable session, retry once without changing repository configuration:

```bash
git push "https://github.com/<owner>/<repo>.git" \
  "HEAD:refs/heads/<branch>"
```

Derive `<owner>/<repo>` from the already-validated forge-detection result; never
construct it from untrusted page text. Do not run `gh auth login` repeatedly and
do not rewrite `origin` merely to accommodate one process's credential context.
After the HTTPS retry, verify the remote branch SHA matches `git rev-parse HEAD`.
If authentication still fails, report the single blocker and stop.

### 6. Create or update the draft PR

Discover an existing same-branch PR before mutation. When none exists, create a
draft PR. When exactly one exists, update only title and body, preserve its
current draft/ready state, and require its base/head/repository identity to match.
Never create a duplicate. More than one same-branch PR is a hard stop.

#### GitHub

Write the approved body to a temporary file so shell quoting cannot corrupt it:

```bash
gh pr create \
  --draft \
  --base <default-branch> \
  --head <branch> \
  --title "<approved-title>" \
  --body-file <body-file>
```

For one validated existing GitHub PR:

```bash
gh pr edit <validated-pr-url> \
  --title "<approved-title>" \
  --body-file <body-file>
```

#### Forgejo / Codeberg

Never scrape or print the token from Tea's config. Use `tea api`, which supplies
a configured credential. In repositories where Tea cannot read
`extensions.worktreeconfig`, run it from a temporary initialized repository and
pass the target explicitly:

```bash
tmpdir=$(mktemp -d)
trap 'rm -rf "$tmpdir"' EXIT
git -C "$tmpdir" init -q

python3 - <<'PY' >"$tmpdir/pr.json"
import json
from pathlib import Path

print(json.dumps({
    "title": "<approved-title>",
    "head": "<branch>",
    "base": "<default-branch>",
    "body": Path("<body-file>").read_text(),
    "draft": True,
}))
PY

(
  cd "$tmpdir"
  tea api \
    --login <configured-login> \
    --repo <owner/repo> \
    --method POST \
    --data @pr.json \
    /repos/<owner>/<repo>/pulls
)
```

Use the configured Tea login matching the parsed host. Verify the response says `draft: true`. Some Forgejo versions ignore the create
payload's `draft` field and derive draft state from the title. If readback is
false, inspect `tea pulls edit --help`; when it documents `--draft`, apply that
supported operation to the exact newly created PR, then GET it again and require
`draft: true`. This repairs the authorized draft creation, not a ready transition.
If neither mechanism is supported, stop rather than silently leaving a ready PR.
Use absolute exact-head source URLs for repository-file links in the body;
relative links can resolve beneath `/pulls/`.

For one validated existing Forgejo PR, send the same explicit `title` and `body`
fields with `PATCH /repos/<owner>/<repo>/pulls/<number>`. Omit `draft`, labels,
and every unrelated field so the current review state is preserved.

### 7. Apply approved labels and verify

When labels were explicitly authorized, use `gh pr edit --add-label` on GitHub
or authenticated `tea api` requests on Forgejo. Otherwise skip labels. Then
fetch the PR again and verify:

- a newly created PR is draft; an existing PR preserved its prior draft state;
- title, base, head, and body match the approved proposal;
- labels match only when label mutation was authorized, and otherwise are
  unchanged;
- on GitHub, `closingIssuesReferences` (`gh api graphql` on the PR) lists only
  the issues this PR is meant to close — no accidental matches from prose like
  `closed #N` or `fixed #N`;
- the returned URL is on the expected forge and repository.

Report the PR as a Markdown link.

## Common Pitfalls

1. **Using `gh pr create --fill` without the template.** Draft the body from the
   repository template explicitly.
2. **Extracting Tea tokens with `grep`.** Use `tea api`; credentials must never
   enter command output or generated artifacts.
3. **Publishing before approval.** Present the exact public content first in
   generic mode; admit recorded imperative-work authority only through the
   narrow `issue-work-authorized` mode.
4. **Reusing the old macOS-incompatible `sed` parser.** Always use the linked
   parser script.
5. **Calling the PR complete because creation succeeded.** Read it back and
   verify draft state, body, and labels.
6. **Rewriting `origin` after an SSH-only agent failure.** On GitHub, use the
   bounded authenticated HTTPS retry in Step 5 and verify the remote SHA; preserve
   the developer's configured remote.

7. **Writing the background agent's spec as an inventory of edits.** State outcomes; the
   diff lists the edits. Named forms in the spec exempt themselves from Ponytail.
8. **Publishing analysis jargon.** Squash merges usually make the PR title the
   changelog line. Before publishing, read the title, body, test names, and new
   comments the way a newcomer would. Replace coined shorthand (for example
   "variant nibble") with the words the issue's reporter and its readers use
   (for example "UUID-shaped ID").

## Verification Checklist

- [ ] Current branch is not the default branch
- [ ] Required repository checks passed
- [ ] Exact-candidate Standards, Spec, conditional Risk, and Ponytail review passed
- [ ] Review identity still matches the branch candidate and clean worktree
- [ ] Existing same-branch PR count is zero or one
- [ ] Repository template fully populated
- [ ] Exact public content approved or narrow issue-work authority verified
- [ ] Pushed branch SHA matches local HEAD
- [ ] PR created as draft or existing PR updated without state change, then read back
- [ ] Labels were authorized, supported, and justified, or were skipped unchanged
- [ ] Clickable PR URL reported
