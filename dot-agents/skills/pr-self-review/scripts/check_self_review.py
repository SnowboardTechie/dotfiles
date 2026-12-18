#!/usr/bin/env python3
"""Check that a current, complete `pr-self-review` exists for the exact candidate.

Recomputes the candidate identity the way `pr-self-review` §2 does, then reads
the review artifacts in the state directory and checks that they were written
for that identity, that none is missing, that no acceptance criterion is
`unswept` or `unmet`, and that Ship Readiness says `Ready to publish`.

It also checks every cold reviewer's report (one `review-<name>.md` per reviewer
in `dot-agents/agent-config.json` `roles.reviewers`, today `review-opus.md` and
`review-neon.md`, from the sessions `dual_review_runner.py` starts): same
identity, every changed path reviewed, the expected `reviewer`, a `model` that
contains the reviewer's `model_match` (case-insensitive), and a `Divergence:`
line in the final section (outside code fences, as `rex_wait.sh` reads it). A
missing or malformed agent config is a problem, never a built-in fallback.

When `summary.md` sets `cold_review_head` to an earlier head (a Nit-only
correction, `SKILL.md` §6), the cold reports are checked against it instead.
It must be a full SHA, a candidate commit and an ancestor of HEAD. Each
report's `base_sha` must be an ancestor of the current base, its identity and
`reviewed_paths` are recomputed from `base_sha...cold_review_head`, and every
path the current candidate changes must appear in that reviewed diff (both
listed without rename detection). Every candidate commit after it, and every
merge other than a clean two-parent one, is named under
`## Nit-only corrections`.

Prints one JSON object: `ok`, the recomputed `identity`, the `readiness` line,
and `problems` (one plain sentence per failed condition). Exits 0 only when
`ok`; 1 otherwise. Missing files and unreadable input are problems, never
tracebacks.

Usage:
    check_self_review.py --state-dir DIR --worktree DIR --base REF
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import agent_config  # noqa: E402

READY = "Ready to publish"
REQUIRED_ARTIFACTS = ("review-standards.md", "review-spec.md", "review-ponytail.md")
SUMMARY_KEYS = {
    "candidate": "head_sha",
    "expected_head_branch": "expected_head_branch",
    "base_sha": "base_sha",
    "merge_base_sha": "merge_base_sha",
    "diff_sha256": "diff_sha256",
}
ARTIFACT_KEYS = ("base_sha", "head_sha", "merge_base_sha", "diff_sha256", "expected_head_branch")
CHECKLIST_KEYS = ("base_sha", "head_sha", "merge_base_sha", "diff_sha256")
BLOCKING_VERDICTS = ("unswept", "unmet")


def cold_reviewers() -> dict[str, tuple[str, str]]:
    """Cold reviewer report -> (required `reviewer`, substring its `model` must contain, case-insensitive).

    One `review-<name>.md` per reviewer in agent-config.json `roles.reviewers`, matched on its `model_match`.
    Raises ValueError when the config is missing or malformed (no built-in fallback).
    """
    return {f"review-{name}.md": (name, str(r["model_match"]).lower())
            for name, r in agent_config.get_reviewers().items()}

FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)")
HEADING_RE = re.compile(r"^#{1,6}[ \t]")
DIVERGENCE_RE = re.compile(r"^(?:\*\*)?Divergence:")
SHA_RE = re.compile(r"\b[0-9a-fA-F]{7,40}\b")
NIT_SECTION = "Nit-only corrections"


def git(worktree: Path, *args: str) -> bytes:
    result = subprocess.run(["git", *args], cwd=worktree, capture_output=True)
    if result.returncode != 0:
        message = result.stderr.decode("utf-8", "replace").strip().splitlines()
        raise RuntimeError(f"`git {' '.join(args)}` failed: {message[-1] if message else 'no output'}")
    return result.stdout


def diff_identity(worktree: Path, base_sha: str, head_sha: str) -> dict:
    """`merge_base_sha` and `diff_sha256` of the three-dot diff `{base_sha}...{head_sha}`."""
    diff = git(worktree, "diff", "--binary", "-M", "-C", "--find-copies-harder", f"{base_sha}...{head_sha}", "--")
    return {
        "merge_base_sha": git(worktree, "merge-base", base_sha, head_sha).decode("utf-8").strip(),
        "diff_sha256": hashlib.sha256(diff).hexdigest(),
    }


def candidate_identity(worktree: Path, base: str) -> dict:
    """The identity `pr-self-review` §2 records, from direct Git state."""
    text = lambda *a: git(worktree, *a).decode("utf-8").strip()  # noqa: E731
    base_sha = text("rev-parse", "--verify", "--end-of-options", f"{base}^{{commit}}")
    head_sha = text("rev-parse", "HEAD")
    status = git(worktree, "status", "--porcelain", "--untracked-files=all").decode("utf-8", "replace")
    return {
        "base_sha": base_sha,
        "head_sha": head_sha,
        **diff_identity(worktree, base_sha, head_sha),
        "expected_head_branch": text("branch", "--show-current"),
        "clean": status == "",
    }


def resolve_commit(worktree: Path, ref: str) -> str | None:
    """The full SHA of `ref` when it names a commit, else None."""
    if not ref:
        return None
    try:
        return git(worktree, "rev-parse", "--verify", "--quiet", "--end-of-options", f"{ref}^{{commit}}").decode("utf-8").strip()
    except RuntimeError:
        return None


def is_ancestor(worktree: Path, ancestor: str, head: str) -> bool:
    return subprocess.run(["git", "merge-base", "--is-ancestor", ancestor, head], cwd=worktree,
                          capture_output=True).returncode == 0


def changed_paths(worktree: Path, base_sha: str, head_sha: str, *, renames: bool = True) -> list[str]:
    """Paths touched in `{base_sha}...{head_sha}` via NUL-delimited name-only diff.

    With `renames=False`, both sides of every rename or copy are listed, so no deletion hides behind one.
    """
    detection = ("-M", "-C", "--find-copies-harder") if renames else ("--no-renames",)
    raw = git(worktree, "diff", "--name-only", "-z", *detection, f"{base_sha}...{head_sha}", "--")
    return sorted({p.removeprefix("./") for p in raw.decode("utf-8", "replace").split("\0") if p})


def section_text(text: str, title: str) -> str | None:
    """The body under the first heading named `title` (case-insensitive), up to the next heading; None if absent."""
    lines: list[str] | None = None
    fence = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            fence = not fence
        elif not fence and HEADING_RE.match(line):
            if lines is not None:
                break
            if line.lstrip("#").strip().lower() == title.lower():
                lines = []
            continue
        if lines is not None:
            lines.append(line)
    return None if lines is None else "\n".join(lines)


def frontmatter(text: str) -> dict[str, str]:
    """Flat `key: value` pairs between the leading `---` fences."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    for line in lines[1:]:
        if line.strip() == "---":
            return fields
        key, sep, value = line.partition(":")
        if sep and not key.startswith((" ", "\t")):
            fields[key.strip()] = value.strip().strip("'\"")
    return {}  # no closing fence


def listed(value: str) -> list[str]:
    return [item.strip().strip("'\"") for item in value.strip().strip("[]").split(",") if item.strip()]


def frontmatter_list(text: str, key: str) -> list[str]:
    """Parse a YAML list under `key` (supports inline `[a, b]` and block `- item` forms)."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    in_key = False
    items: list[str] = []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if not line.startswith((" ", "\t")):
            in_key = False
            k, sep, v = line.partition(":")
            if sep and k.strip() == key:
                val = v.strip()
                if val:
                    return [p.strip("'\"").removeprefix("./") for p in listed(val) if p.strip("'\"")]
                in_key = True
            continue
        if in_key:
            stripped = line.strip()
            if stripped.startswith("-"):
                item = stripped[1:].strip().strip("'\"").removeprefix("./")
                if item:
                    items.append(item)
    return items


def readiness_line(text: str) -> str | None:
    """The first non-empty line under `## Ship Readiness`."""
    for line in (section_text(text, "ship readiness") or "").splitlines():
        if line.strip():
            return line.strip().lstrip("-* ").strip("`*_ ")
    return None


def final_section_has_divergence(text: str) -> bool:
    """A `Divergence:` line in the last Markdown section, outside code fences (rex_wait.sh's rule)."""
    fence = found = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            fence = not fence
        elif fence:
            continue
        elif HEADING_RE.match(line):
            found = False
        elif DIVERGENCE_RE.match(line):
            found = True
    return found


def unlisted_corrections(worktree: Path, summary_text: str, cold_head: str, head_sha: str, base_sha: str) -> list[str]:
    """Problems for each candidate commit after `cold_head` not named under `## Nit-only corrections`.

    Those are the commits in `cold_head..head_sha` that the base does not hold (so not what a `main` merge
    brought in), except clean merges.
    """
    section = section_text(summary_text, NIT_SECTION)
    if section is None:
        return [f"summary.md has no `## {NIT_SECTION}` section, but cold_review_head {cold_head} is not the current head."]
    try:
        commits = git(worktree, "rev-list", "--no-merges", head_sha, f"^{cold_head}", f"^{base_sha}").decode("utf-8").split()
        merges = git(worktree, "rev-list", "--merges", head_sha, f"^{cold_head}", f"^{base_sha}").decode("utf-8").split()
    except RuntimeError as error:
        return [f"Could not list the commits after cold_review_head {cold_head}: {error}."]
    named = tuple({token.lower() for token in SHA_RE.findall(section)})
    problems = []
    for commit in commits:
        if not commit.startswith(named):
            problems.append(f"Commit {commit} after cold_review_head is not listed under `## {NIT_SECTION}` in summary.md.")
    for merge in merges:
        if not merge.startswith(named) and not clean_merge(worktree, merge):
            problems.append(
                f"Merge {merge} after cold_review_head is not a clean merge and is not listed under "
                f"`## {NIT_SECTION}` in summary.md."
            )
    return problems


def clean_merge(worktree: Path, merge: str) -> bool:
    """A two-parent merge whose tree is exactly what `git merge-tree --write-tree` gives for its parents."""
    try:
        parents = git(worktree, "rev-list", "--parents", "-n", "1", merge).decode("utf-8").split()[1:]
        tree = git(worktree, "rev-parse", f"{merge}^{{tree}}").decode("utf-8").strip()
    except RuntimeError:
        return False
    if len(parents) != 2:
        return False
    result = subprocess.run(["git", "merge-tree", "--write-tree", *parents], cwd=worktree, capture_output=True)
    lines = result.stdout.decode("utf-8", "replace").splitlines()
    return result.returncode == 0 and bool(lines) and lines[0].strip() == tree


def earlier_cold_report_problems(worktree: Path, name: str, text: str, fm: dict[str, str], identity: dict,
                                 cold_head: str, cold_head_valid: bool, current_literal_paths: list[str]) -> list[str]:
    """Check a cold report written for the earlier reviewed head `cold_head`, against its own recorded base."""
    problems = []
    if fm.get("head_sha") != cold_head:
        problems.append(f"{name} head_sha is {fm.get('head_sha')!r}, but summary.md cold_review_head is {cold_head!r}.")
    if fm.get("expected_head_branch") != identity["expected_head_branch"]:
        problems.append(
            f"{name} expected_head_branch is {fm.get('expected_head_branch')!r}, "
            f"but the current branch is {identity['expected_head_branch']!r}."
        )
    if not cold_head_valid:
        return problems
    report_base = fm.get("base_sha", "")
    if resolve_commit(worktree, report_base) != report_base:
        problems.append(f"{name} base_sha {report_base!r} is not a full SHA of a commit in {worktree}.")
        return problems
    if not is_ancestor(worktree, report_base, identity["base_sha"]):
        problems.append(
            f"{name} base_sha {report_base} is not an ancestor of the current base {identity['base_sha']}."
        )
        return problems
    try:
        earlier = diff_identity(worktree, report_base, cold_head)
        earlier_paths = changed_paths(worktree, report_base, cold_head)
        earlier_literal_paths = set(changed_paths(worktree, report_base, cold_head, renames=False))
    except (RuntimeError, OSError) as error:
        return [*problems, f"Could not recompute {name}'s reviewed candidate {report_base}...{cold_head}: {error}."]
    for key in ("merge_base_sha", "diff_sha256"):
        if fm.get(key) != earlier[key]:
            problems.append(
                f"{name} {key} is {fm.get(key)!r}, but {report_base}...{cold_head} gives {earlier[key]!r}."
            )
    # Without rename detection on both sides, so a rename can neither hide a deletion nor invent a path.
    unseen = [p for p in current_literal_paths if p not in earlier_literal_paths]
    if unseen:
        problems.append(f"{name} never reviewed paths changed after cold_review_head: {', '.join(unseen)}.")
    covered = set(frontmatter_list(text, "reviewed_paths"))
    missing = [p for p in earlier_paths if p not in covered]
    if missing:
        problems.append(f"{name} reviewed_paths is missing changed paths: {', '.join(missing)}.")
    return problems


def check(state_dir: Path, worktree: Path, base: str) -> dict:
    problems: list[str] = []
    identity: dict | None = None
    readiness: str | None = None

    try:
        identity = candidate_identity(worktree, base)
    except (RuntimeError, OSError) as error:
        problems.append(f"Could not recompute the candidate identity from {worktree} against base {base!r}: {error}.")

    if identity is not None:
        if not identity["expected_head_branch"]:
            problems.append("The worktree is not on a named branch.")
        if not identity["clean"]:
            problems.append("The worktree is not clean: `git status --porcelain --untracked-files=all` is not empty.")

    if not state_dir.is_dir():
        problems.append(f"The state directory {state_dir} does not exist.")

    summary_path = state_dir / "summary.md"
    summary: dict[str, str] = {}
    try:
        summary_text = summary_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        problems.append(f"summary.md is missing or unreadable ({error.__class__.__name__}).")
    else:
        summary = frontmatter(summary_text)
        if not summary:
            problems.append("summary.md has no frontmatter.")
        if identity is not None:
            for field, key in SUMMARY_KEYS.items():
                if summary.get(field) != identity[key]:
                    problems.append(
                        f"summary.md {field} is {summary.get(field)!r}, but the current candidate's is {identity[key]!r}."
                    )
        readiness = readiness_line(summary_text)
        if readiness is None:
            problems.append("summary.md has no line under `## Ship Readiness`.")
        elif not readiness.startswith(READY):
            problems.append(f"Ship Readiness is {readiness!r}, not `{READY}`.")

    # The cold reports' head: the current one, or an earlier reviewed head after Nit-only corrections.
    cold_head: str | None = identity["head_sha"] if identity is not None else None
    cold_head_valid = True
    recorded_cold_head = summary.get("cold_review_head", "")
    if identity is not None and recorded_cold_head and recorded_cold_head != identity["head_sha"]:
        cold_head = recorded_cold_head
        resolved = resolve_commit(worktree, recorded_cold_head)
        if resolved != recorded_cold_head:
            cold_head_valid = False
            problems.append(f"summary.md cold_review_head {recorded_cold_head!r} is not a full SHA of a commit in {worktree}.")
        elif is_ancestor(worktree, recorded_cold_head, identity["base_sha"]):
            cold_head_valid = False
            problems.append(
                f"summary.md cold_review_head {recorded_cold_head} is already in the base {identity['base_sha']}, "
                "so no candidate commit was cold-reviewed."
            )
        elif not is_ancestor(worktree, recorded_cold_head, identity["head_sha"]):
            cold_head_valid = False
            problems.append(
                f"summary.md cold_review_head {recorded_cold_head} is not an ancestor of the current head {identity['head_sha']}."
            )
        else:
            problems.extend(unlisted_corrections(worktree, summary_text, recorded_cold_head, identity["head_sha"],
                                                 identity["base_sha"]))

    expected_paths: list[str] = []
    if identity is not None:
        try:
            expected_paths = changed_paths(worktree, identity["base_sha"], identity["head_sha"])
        except (RuntimeError, OSError) as error:
            problems.append(f"Could not list changed paths for {worktree}: {error}.")
    literal_paths: list[str] = []
    if identity is not None and cold_head != identity["head_sha"]:
        try:
            literal_paths = changed_paths(worktree, identity["base_sha"], identity["head_sha"], renames=False)
        except (RuntimeError, OSError) as error:
            problems.append(f"Could not list changed paths for {worktree}: {error}.")

    try:
        cold = cold_reviewers()
    except ValueError as error:
        problems.append(f"Could not read the cold reviewers from the agent config: {error}.")
        cold = {}
    artifacts = [*REQUIRED_ARTIFACTS, *cold]
    if "risk" in listed(summary.get("dimensions", "")):
        artifacts.append("review-risk.md")
    for name in artifacts:
        artifact_path = state_dir / name
        try:
            art_text = artifact_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            problems.append(f"{name} is missing.")
            continue
        art_fm = frontmatter(art_text)
        if not art_fm:
            problems.append(f"{name} has no frontmatter.")
            continue
        if name in cold and cold_head != (identity or {}).get("head_sha"):
            problems.extend(earlier_cold_report_problems(worktree, name, art_text, art_fm, identity, cold_head,
                                                         cold_head_valid, literal_paths))
        else:
            if identity is not None:
                for key in ARTIFACT_KEYS:
                    if art_fm.get(key) != identity[key]:
                        problems.append(
                            f"{name} {key} is {art_fm.get(key)!r}, but the current candidate's is {identity[key]!r}."
                        )
            covered = set(frontmatter_list(art_text, "reviewed_paths"))
            missing_paths = [p for p in expected_paths if p not in covered]
            if missing_paths:
                problems.append(f"{name} reviewed_paths is missing changed paths: {', '.join(missing_paths)}.")
        if name in cold:
            reviewer, model_part = cold[name]
            if art_fm.get("reviewer") != reviewer:
                problems.append(f"{name} reviewer is {art_fm.get('reviewer')!r}, not {reviewer!r}.")
            if model_part not in art_fm.get("model", "").lower():
                problems.append(f"{name} model is {art_fm.get('model')!r}, which is not a {model_part} model.")
            if not final_section_has_divergence(art_text):
                problems.append(f"{name} has no `Divergence:` line in its final section, so the review did not finish.")

    checklist_path = state_dir / "intent-checklist.json"
    try:
        checklist = json.loads(checklist_path.read_text(encoding="utf-8"))
        if not isinstance(checklist, dict):
            raise ValueError("not a JSON object")
    except (OSError, UnicodeDecodeError, ValueError) as error:
        problems.append(f"intent-checklist.json is missing or unreadable ({error.__class__.__name__}).")
    else:
        recorded = checklist.get("candidate_identity")
        recorded = recorded if isinstance(recorded, dict) else {}
        if identity is not None:
            for key in CHECKLIST_KEYS:
                if recorded.get(key) != identity[key]:
                    problems.append(
                        f"intent-checklist.json {key} is {recorded.get(key)!r}, but the current candidate's is {identity[key]!r}."
                    )
        criteria = checklist.get("criteria")
        if not isinstance(criteria, list) or not criteria:
            problems.append("intent-checklist.json has no acceptance criteria.")
        else:
            for index, criterion in enumerate(criteria):
                item = criterion if isinstance(criterion, dict) else {}
                verdict = item.get("verdict")
                if verdict in BLOCKING_VERDICTS:
                    problems.append(f"Acceptance criterion {item.get('id', index + 1)} is {verdict}.")

    return {"ok": not problems, "identity": identity, "readiness": readiness, "problems": problems}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--state-dir", required=True, type=Path, help="the review's state directory")
    parser.add_argument("--worktree", required=True, type=Path, help="the candidate's worktree")
    parser.add_argument("--base", required=True, help="the base ref or SHA the candidate is reviewed against")
    args = parser.parse_args(argv)
    report = check(args.state_dir, args.worktree, args.base)
    print(json.dumps(report, indent=2))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
