---
name: manual-merge
description: Use when an approved, CI-green Forgejo or Codeberg PR must be squash-merged locally to preserve commit signatures.
version: 2.1.0
author: Bryan Thompson
license: MIT
metadata:
  hermes:
    tags: [git, forgejo, codeberg, squash-merge, signed-commits]
    related_skills: [ship, worktrunk, pr-self-review]
---

# Manual Local Squash Merge

## Overview

Squash an approved PR onto the default branch locally, create the signed commit
from the PR title/body, push the default branch, and mark the Forgejo PR as
manually merged. This is Bryan's sanctioned merge path for Forgejo/Codeberg,
where server-side merging may re-sign or invalidate commit signatures.

On shared or public repositories, this is a significant externally visible
operation: never treat implementation approval as merge approval. On Bryan's
private Forgejo repositories (`bryan/*`), independent review plus required
checks carry standing merge authority unless Bryan explicitly held the PR.

## When to Use

- The origin is Forgejo, Gitea, or Codeberg.
- The PR has completed review and all required checks are green. Review means
  human review, or the gates a recorded standing merge authority names in its
  place (see step 3). Where the repository has no hosted CI, the required checks
  are its full local test run on the exact head.
- Local squash merge is required to preserve the expected signature.

Do not use to bypass review, CI, branch protection, or an unresolved discussion.
Do not run two merges against the same base concurrently.

## Procedure

### 1. Resolve the branch, repository, and PR

Load `ship/references/forge-detection.md` and use its parser. Resolve the target
branch from the argument or current branch. Abort if it is the default branch,
does not exist, or has no commits ahead of the default branch.

Fetch the open PR with authenticated `tea api`. If Tea cannot read the current
repository because of `extensions.worktreeconfig`, run it from a temporary
initialized repository and pass `--login` and `--repo` explicitly, as documented
by `ship`.

No matching open PR means stop. A manual commit message is not a substitute for
the reviewed PR record in this workflow.

### 2. Enforce the merge checks

Read back the PR and its current checks immediately before merging. Verify:

- PR is open and not a draft;
- required review is present: human review, or each gate a recorded standing
  merge authority names, passed on this exact head;
- no unresolved review request or blocking conversation remains;
- every required CI check is green;
- head SHA matches the branch SHA being merged;
- the default branch's own CI is green at its current head. A red default branch
  blocks every merge except the fix for it: fix main first (see step 6a);
- base branch is the repository's default branch;
- the repository has Forgejo's `manually-merged` merge style enabled before the
  local squash changes the default branch. Forgejo 16.0.1 exposes
  `allow_manual_merge` only on `EditRepoOption`, not on the `Repository` read
  model, so a GET cannot prove the current value. On that version, include the
  setting change in the exact operation presented below; after approval and
  before changing the default branch, run
  `tea api -X PATCH -F allow_manual_merge=true /repos/<owner>/<repo>`. The later
  manual-merge POST plus exact PR readback is the behavioral verification. On
  versions that expose the value, stop if it is disabled and include enabling
  it in the operation presented for approval. Otherwise the signed commit can
  reach `main` while Forgejo refuses to record the PR as merged;
- active project instructions' completion requirements are satisfied: required
  tracked spec, plan, status, or decision updates are included in the reviewed
  PR, or a concrete no-update rationale identifies what was inspected and why
  no change is needed.

If the forge cannot expose one of these facts, show the missing fact and ask the
user to verify it. Never infer approval from silence.

Two Forgejo states to clear first, once review and the checks have passed:

- **A draft is a `WIP: ` title prefix** (`tea pr create --draft` adds it), and
  Forgejo reports `mergeable: false` while it is there. Mark it ready with
  `tea api -X PATCH -f title="<title without WIP: >" /repos/<owner>/<repo>/pulls/<n>`,
  then read back `draft: false` and `mergeable: true`.
- **A stacked PR still targets its base PR's branch** after that base merged.
  Retarget it in the same PATCH (`-f base=<default-branch>`) and read back the
  base before the squash.

### 3. Present the exact operation for approval

Show:

- clickable PR link and title;
- head SHA and target default branch;
- review/CI evidence;
- planning-closeout evidence from the project instructions;
- squash commit subject;
- planned repository-setting change (if needed), push, manual-merge API call,
  and branch cleanup.

On shared or public repositories, obtain explicit approval immediately before
changing the default branch (one approval may cover the complete listed
sequence, including cleanup).

On Bryan's private Forgejo repositories (`bryan/*`), or wherever a recorded
standing merge authority exists, Bryan does not manually review agent-authored
PRs: independent review plus the repository's required checks on the exact head
satisfy this gate unless Bryan explicitly marked the PR held (e.g., a dated
cut-over PR). Verify each gate on the exact head, cite the evidence in your
report, and proceed without asking again.

### 4. Prepare the default-branch worktree

The default branch may already be checked out in another Worktrunk worktree.
Use `git worktree list --porcelain` to find that path instead of blindly running
`git switch` in the feature worktree.

In the default-branch worktree:

```bash
git status --porcelain
git fetch origin <default-branch>
git rev-parse <default-branch>
git rev-parse origin/<default-branch>
```

Abort unless the worktree is clean and local default exactly matches origin,
with one exception: when that checkout holds unrelated work you must not stash
or reset, or automation commits in it, leave it alone and merge in a throwaway
detached worktree instead:

```bash
git fetch origin <default-branch>
merge_wt=$(mktemp -d)/merge
git worktree add --detach "$merge_wt" origin/<default-branch>
```

Record the rollback point below in `$merge_wt`, then run steps 5 and 6 there,
pushing with `git push origin HEAD:<default-branch>`.
Afterwards remove it with `git worktree remove "$merge_wt"` and fast-forward the
primary checkout with `git pull --ff-only` when its unrelated changes allow;
otherwise report that its local default branch trails origin.

Record the rollback point:

```bash
pre_merge_head=$(git rev-parse HEAD)
```

### 5. Squash and commit

```bash
git merge --squash <feature-branch>
```

If the squash reports conflicts, roll back only the merge attempt:

```bash
git reset --merge "$pre_merge_head"
```

Then verify `git status --porcelain` is empty and `HEAD` still equals
`$pre_merge_head`. If either check fails, stop and ask the user how to proceed;
do not escalate to `git reset --hard` automatically.

On success, inspect the staged diff before committing. Sync the PR body with the
final test run and review results first, because the squash commit carries the body
into `main`. Use the reviewed PR title and body:

```text
<PR title> (#<PR number>)

<PR body>
```

Never add AI attribution. Create the signed commit according to repository git
configuration, then verify the signature locally.

### 6. Push and mark manually merged

Push the default branch first:

```bash
git push origin <default-branch>   # detached merge worktree: HEAD:<default-branch>
```

Verify the remote now points at the new commit. While the feature branch still
exists remotely, mark the PR manually merged:

```bash
MERGE_SHA=$(git rev-parse HEAD)
tea api \
  --login <configured-login> \
  --repo <owner/repo> \
  -X POST \
  -f Do=manually-merged \
  -f MergeCommitID="$MERGE_SHA" \
  /repos/<owner>/<repo>/pulls/<number>/merge
```

Use the exact case-sensitive Forgejo field `MergeCommitID`. The snake-case
`merge_commit_id` field may return HTTP 200 with `{}` while leaving the PR open;
that is not success. Always enforce the read-back check below.

Run this from the same safe Tea context used for lookup. Read the PR back and
require `state: closed`, `merged: true`, and the expected merge SHA before any
branch deletion.

### 6a. Wait for the default branch's own run, and fix it if red

Where pushes to the default branch run CI (a full suite, a deploy check), the merge
is not finished until that run is green on the commit you pushed. Wait for it to
finish and read it. If it is red, fixing it is the next work, ahead of cleanup
reports and any other merge, whatever the failure looks like: read the log, find
the cause, fix it on a branch through the same review and CI, merge, and wait again.
"Flaky" or "not this change's code" is a diagnosis to prove and fix, never a
reason to move on or to hand the failure to the user as a proposal. Never end a
session, or report a merge as done, on a red or still-running default branch.

### 7. Clean up

Only after the forge record is correct, and only where the repository's own
instructions allow deleting branches. Where they say to keep branches and remote
refs, skip this step, report the branch as retained, and retire the worktree
with the project's own non-deleting command instead:

```bash
git push origin --delete <feature-branch>
git branch -d <feature-branch>
git fetch --prune origin
```

Use `-d`, not `-D`. If Git refuses because squash merges are not recognized as
ancestry, report that and leave the local branch in place unless the user
explicitly approves forced deletion.

Report the clickable PR URL, pushed commit SHA, signature result, forge merge
state, and any retained worktree/branch.

## Common Pitfalls

1. **Merging an open draft or unreviewed PR.** The carve-out is a merge
   mechanism, not a review bypass.
2. **Running against a stale default branch.** Local and origin must match
   exactly before the squash.
3. **Using `git merge --abort` after `--squash`.** A squash conflict may have no
   `MERGE_HEAD`; restore with the recorded commit and verify the result.
4. **Deleting the branch before the API call.** Forgejo may reject the manual
   merge record after branch deletion.
5. **Forcing branch deletion automatically.** Keep it when safe deletion fails.
6. **Ending on a red default branch.** A green PR check is not a green main: the
   push run can fail on what the PR's CI never ran (other tiers, load, merge
   effects). Read main's run every time.
7. **Chaining the push with the merge record.** Run `git push` as its own
   command, then the `tea api` call as another, in every harness: a separate push
   keeps the rollback point clear. On Hermes it also avoids a refusal: its
   approval gate flags `git push` as a force push when any `-f` follows it on
   the same command line (`\bgit\s+push\b.*-f\b`), and
   `tea api -X POST -f Do=manually-merged` has one.
8. **Parallel base-branch merges.** Serialize them; concurrent pushes can leave
   a false forge merge record.

## Verification Checklist

- [ ] Human review confirmed, or the standing authority's named gates passed on the exact head
- [ ] Required CI (or the local full test run) green at the current head SHA
- [ ] Project planning-closeout requirements satisfied
- [ ] Explicit merge approval obtained, or the recorded standing authority cited
- [ ] Default worktree clean and synchronized with origin, or a detached merge worktree at origin used and removed
- [ ] Squash diff inspected before commit
- [ ] Commit signature verified
- [ ] Remote default branch verified after push
- [ ] Default branch's own CI run on the merged commit finished green (red: fixed first, before anything else)
- [ ] PR read back as manually merged with expected SHA
- [ ] Remote branch deleted only after merge record succeeded
- [ ] Local branch/worktree cleanup reported accurately
