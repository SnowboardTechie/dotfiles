#!/usr/bin/env python3
"""Tests for dot-agents/skills/pr-self-review/scripts/check_self_review.py.

The verifier answers one question: does a current, complete `pr-self-review`
exist for this exact candidate, and is it ready? Each test builds a throwaway
Git repository with one candidate commit, writes the review artifacts the skill
would write for it, then breaks one condition.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VERIFIER = ROOT / "dot-agents" / "skills" / "pr-self-review" / "scripts" / "check_self_review.py"
REPO_CONFIG = ROOT / "dot-agents" / "agent-config.json"
# Report `model` values that satisfy the repository config's `model_match` (claude-opus, gemini-4-neon).
COLD_MODELS = {"opus": "claude-code/claude-opus-5-5", "neon": "gemini-4-neon-high"}


class CheckSelfReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="check-self-review-", dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.repo = self.directory / "repo"
        self.state = self.directory / "state"
        self.repo.mkdir()
        self.state.mkdir()
        self.env = {k: v for k, v in os.environ.items() if k != "AGENT_CONFIG_PATH"}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.git("init", "-b", "main")
        (self.repo / "a.txt").write_text("one\n")
        self.commit("Base")
        self.git("switch", "-c", "feature")
        (self.repo / "a.txt").write_text("one\ntwo\n")
        self.commit("Candidate")
        self.identity = self.recompute()
        self.write_review()

    # -- fixture helpers -------------------------------------------------

    def git(self, *args: str) -> str:
        result = subprocess.run(
            ["git", *args], cwd=self.repo, env=self.env, capture_output=True, text=True, check=True
        )
        return result.stdout.strip()

    def commit(self, message: str) -> None:
        self.git("add", "-A")
        self.git(
            "-c", "user.name=Review Test", "-c", "user.email=review@example.invalid",
            "-c", "commit.gpgsign=false", "commit", "-q", "-m", message,
        )

    def recompute(self) -> dict:
        import hashlib

        base = self.git("rev-parse", "main^{commit}")
        head = self.git("rev-parse", "HEAD")
        diff = subprocess.run(
            ["git", "diff", "--binary", "-M", "-C", "--find-copies-harder", f"{base}...{head}", "--"],
            cwd=self.repo, env=self.env, capture_output=True, check=True,
        ).stdout
        return {
            "base_sha": base,
            "head_sha": head,
            "merge_base_sha": self.git("merge-base", base, head),
            "diff_sha256": hashlib.sha256(diff).hexdigest(),
            "expected_head_branch": "feature",
        }

    def artifact_frontmatter(self, paths: list[str] | None = None, *, inline: bool = False,
                             overrides: dict[str, str] | None = None, extra: str = "") -> str:
        i = {**self.identity, **(overrides or {})}
        paths = ["a.txt"] if paths is None else paths
        if inline:
            paths_block = f"reviewed_paths: [{', '.join(paths)}]\n"
        else:
            paths_block = "reviewed_paths:\n" + "".join(f"  - {p}\n" for p in paths)
        return (
            "---\n"
            f"{extra}"
            f"base_sha: {i['base_sha']}\n"
            f"head_sha: {i['head_sha']}\n"
            f"merge_base_sha: {i['merge_base_sha']}\n"
            f"diff_sha256: {i['diff_sha256']}\n"
            f"expected_head_branch: {i['expected_head_branch']}\n"
            "confidence: high\n"
            f"{paths_block}"
            "---\n\n"
        )

    def write_review(self, *, dimensions: str = "[standards, spec]", readiness: str = "Ready to publish",
                     verdict: str = "met", reviewed_paths: list[str] | None = None, inline: bool = False) -> None:
        i = self.identity
        (self.state / "summary.md").write_text(
            "---\n"
            "status: reviewed\n"
            "ticket: example\n"
            f"candidate: {i['head_sha']}\n"
            f"expected_head_branch: {i['expected_head_branch']}\n"
            f"base_sha: {i['base_sha']}\n"
            f"merge_base_sha: {i['merge_base_sha']}\n"
            f"diff_sha256: {i['diff_sha256']}\n"
            "review_context: orchestrator\n"
            f"dimensions: {dimensions}\n"
            "quality_gates: [ponytail]\n"
            "---\n\n"
            "## Headline\n\nFine.\n\n"
            "## Ship Readiness\n\n"
            f"{readiness}\n"
        )
        fm = self.artifact_frontmatter(reviewed_paths, inline=inline)
        for name in ("standards", "spec", "ponytail"):
            (self.state / f"review-{name}.md").write_text(f"{fm}# {name}\n")
        for reviewer in COLD_MODELS:
            self.write_cold_report(reviewer, reviewed_paths=reviewed_paths, inline=inline)
        (self.state / "intent-checklist.json").write_text(json.dumps({
            "candidate_identity": {k: i[k] for k in ("base_sha", "head_sha", "merge_base_sha", "diff_sha256")},
            "sources": [{"kind": "plan", "ref": "plan.md", "available": True, "criteria": 1}],
            "criteria": [{"id": "AC-1", "statement": "two is added", "sources": [],
                          "verdict": verdict, "evidence": "a.txt:2"}],
        }))

    def write_cold_report(self, reviewer: str, *, model: str | None = None, reviewer_field: str | None = None,
                          reviewed_paths: list[str] | None = None, inline: bool = False,
                          overrides: dict[str, str] | None = None, divergence: str = "Divergence: none\n") -> None:
        extra = (
            f"reviewer: {reviewer if reviewer_field is None else reviewer_field}\n"
            f"model: {COLD_MODELS.get(reviewer, '') if model is None else model}\n"
            "mode: self-review\n"
        )
        fm = self.artifact_frontmatter(reviewed_paths, inline=inline, overrides=overrides, extra=extra)
        (self.state / f"review-{reviewer}.md").write_text(
            f"{fm}## Verdict\n\nFine.\n\n## Ponytail\n\nLean already. Ship.\n\n## Divergence\n\n{divergence}"
        )

    def run_verifier(self, base: str = "main") -> tuple[int, dict]:
        result = subprocess.run(
            [sys.executable, "-I", str(VERIFIER), "--state-dir", str(self.state),
             "--worktree", str(self.repo), "--base", base],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.stderr, "", "problems belong in the JSON, not a traceback")
        return result.returncode, json.loads(result.stdout)

    def assert_fails(self, phrase: str) -> dict:
        code, report = self.run_verifier()
        self.assertEqual(code, 1, report)
        self.assertFalse(report["ok"])
        self.assertTrue(any(phrase in p for p in report["problems"]), report["problems"])
        return report

    # -- cases -----------------------------------------------------------

    def test_current_complete_ready_review_passes(self) -> None:
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)
        self.assertTrue(report["ok"])
        self.assertEqual(report["problems"], [])
        self.assertEqual(report["readiness"], "Ready to publish")
        for key, value in self.identity.items():
            self.assertEqual(report["identity"][key], value, key)
        self.assertTrue(report["identity"]["clean"])

    def test_base_given_as_a_sha_passes(self) -> None:
        code, report = self.run_verifier(base=self.identity["base_sha"])
        self.assertEqual(code, 0, report)

    def test_new_commit_after_review_makes_it_stale(self) -> None:
        (self.repo / "a.txt").write_text("one\ntwo\nthree\n")
        self.commit("After review")
        report = self.assert_fails("candidate")
        self.assertNotEqual(report["identity"]["head_sha"], self.identity["head_sha"])
        self.assert_fails("intent-checklist.json")

    def test_dirty_worktree_fails(self) -> None:
        (self.repo / "untracked.txt").write_text("x\n")
        self.assert_fails("worktree is not clean")

    def test_missing_ponytail_artifact_fails(self) -> None:
        (self.state / "review-ponytail.md").unlink()
        self.assert_fails("review-ponytail.md")

    def test_missing_risk_artifact_fails_when_risk_was_selected(self) -> None:
        self.write_review(dimensions="[standards, spec, risk]")
        self.assert_fails("review-risk.md")
        (self.state / "review-risk.md").write_text(f"{self.artifact_frontmatter()}# risk\n")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_artifact_missing_frontmatter_fails(self) -> None:
        (self.state / "review-ponytail.md").write_text("# ponytail\n")
        self.assert_fails("review-ponytail.md has no frontmatter")

    def test_stale_artifact_identity_fails(self) -> None:
        fm = self.artifact_frontmatter(overrides={"head_sha": "0" * 40, "diff_sha256": "f" * 64})
        (self.state / "review-ponytail.md").write_text(f"{fm}# ponytail\n")
        self.assert_fails("review-ponytail.md head_sha")
        self.assert_fails("review-ponytail.md diff_sha256")

    def test_artifact_missing_changed_path_in_reviewed_paths_fails(self) -> None:
        (self.repo / "b.txt").write_text("added\n")
        self.commit("Add b.txt")
        self.identity = self.recompute()
        self.write_review(reviewed_paths=["a.txt"])
        report = self.assert_fails("review-ponytail.md reviewed_paths")
        self.assertTrue(any("b.txt" in p for p in report["problems"]), report["problems"])

    def test_inline_reviewed_paths_syntax_passes(self) -> None:
        self.write_review(inline=True)
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_missing_cold_reviewer_report_fails(self) -> None:
        for reviewer in COLD_MODELS:
            with self.subTest(reviewer=reviewer):
                self.write_review()
                (self.state / f"review-{reviewer}.md").unlink()
                self.assert_fails(f"review-{reviewer}.md is missing")

    def test_stale_cold_reviewer_report_fails(self) -> None:
        for reviewer in COLD_MODELS:
            with self.subTest(reviewer=reviewer):
                self.write_review()
                self.write_cold_report(reviewer, overrides={"head_sha": "0" * 40})
                self.assert_fails(f"review-{reviewer}.md head_sha")

    def test_cold_reviewer_missing_changed_path_fails(self) -> None:
        (self.repo / "b.txt").write_text("added\n")
        self.commit("Add b.txt")
        self.identity = self.recompute()
        for reviewer in COLD_MODELS:
            with self.subTest(reviewer=reviewer):
                self.write_review(reviewed_paths=["a.txt", "b.txt"])
                self.write_cold_report(reviewer, reviewed_paths=["a.txt"])
                report = self.assert_fails(f"review-{reviewer}.md reviewed_paths")
                self.assertEqual(len(report["problems"]), 1, report["problems"])

    def test_cold_reviewer_wrong_reviewer_or_model_fails(self) -> None:
        cases = [
            ("opus", {"reviewer_field": "neon"}, "review-opus.md reviewer"),
            ("opus", {"model": "google-ai-ultra/gemini-4-neon"}, "review-opus.md model"),
            ("neon", {"reviewer_field": "opus"}, "review-neon.md reviewer"),
            ("neon", {"model": "claude-code/claude-opus-5-5"}, "review-neon.md model"),
            ("neon", {"model": ""}, "review-neon.md model"),
        ]
        for reviewer, kwargs, phrase in cases:
            with self.subTest(reviewer=reviewer, **kwargs):
                self.write_review()
                self.write_cold_report(reviewer, **kwargs)
                self.assert_fails(phrase)

    def test_cold_reviewer_model_match_is_case_insensitive(self) -> None:
        self.write_cold_report("neon", model="Google-AI-Ultra/Gemini-4-Neon")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_pi_route_neon_model_still_matches(self) -> None:
        self.write_cold_report("neon", model="google-ai-ultra/gemini-4-neon")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def write_config(self, reviewers: dict[str, dict[str, object]]) -> Path:
        config = json.loads(REPO_CONFIG.read_text(encoding="utf-8"))
        config["roles"]["reviewers"] = reviewers
        path = self.directory / "agent-config.json"
        path.write_text(json.dumps(config))
        self.env["AGENT_CONFIG_PATH"] = str(path)
        return path

    def test_model_match_comes_from_agent_config(self) -> None:
        base = json.loads(REPO_CONFIG.read_text(encoding="utf-8"))["roles"]["reviewers"]
        self.write_config({**base, "neon": {**base["neon"], "model_match": "gemini-5-flare"}})
        self.assert_fails("review-neon.md model is 'gemini-4-neon-high', which is not a gemini-5-flare model")
        self.write_cold_report("neon", model="Gemini-5-Flare-High")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_reviewer_set_comes_from_agent_config(self) -> None:
        base = json.loads(REPO_CONFIG.read_text(encoding="utf-8"))["roles"]["reviewers"]
        self.write_config({**base, "flare": {**base["neon"], "model_match": "gemini-5-flare"}})
        self.assert_fails("review-flare.md is missing.")
        self.write_cold_report("flare", model="gemini-5-flare-high")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_missing_or_malformed_agent_config_fails_closed(self) -> None:
        for label, text in (("missing", None), ("not json", "{nope"), ("no reviewers", "reviewers")):
            with self.subTest(case=label):
                path = self.directory / f"config-{label.replace(' ', '-')}.json"
                if text == "reviewers":
                    path = self.write_config({})
                elif text is not None:
                    path.write_text(text)
                self.env["AGENT_CONFIG_PATH"] = str(path)
                self.assert_fails("Could not read the cold reviewers from the agent config")

    def test_cold_reviewer_without_final_divergence_fails(self) -> None:
        cases = {
            "no line": "Nothing skipped.\n",
            "only in a fence": "```\nDivergence: none\n```\n",
            "not in the final section": "Divergence: none\n\n## Afterword\n\nDone.\n",
        }
        for reviewer in COLD_MODELS:
            for label, body in cases.items():
                with self.subTest(reviewer=reviewer, case=label):
                    self.write_review()
                    self.write_cold_report(reviewer, divergence=body)
                    self.assert_fails(f"review-{reviewer}.md has no `Divergence:` line")

    def test_bold_divergence_line_passes(self) -> None:
        self.write_cold_report("opus", divergence="**Divergence:** none\n")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_legacy_bridge_reports_do_not_replace_cold_reports(self) -> None:
        # The retired Antigravity bridge (2026-12-16) wrote agy-review.md and
        # opus-review.md; they no longer stand in for the configured cold reports.
        for reviewer in COLD_MODELS:
            (self.state / f"review-{reviewer}.md").unlink(missing_ok=True)
        fm = self.artifact_frontmatter(extra="mode: self-review\n")
        (self.state / "opus-review.md").write_text(f"{fm}## Verdict\n\nFine.\n\n## Divergence\n\nDivergence: none\n")
        (self.state / "agy-review.md").write_text(f"{fm}## Verdict\n\nFine.\n")
        self.assert_fails("review-opus.md is missing")
        self.assert_fails("review-neon.md is missing")

    # -- Nit-only corrections after the reviewed head ---------------------

    def nit_correction(self) -> tuple[dict, str]:
        """Reviewed head, then a Nit-only commit and a `main` merge; returns the reviewed identity and the Nit SHA."""
        reviewed = self.identity
        (self.repo / "a.txt").write_text("one\ntwo!\n")
        self.commit("Nit: wording")
        nit = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "main")
        (self.repo / "m.txt").write_text("main moved\n")
        self.commit("Main moves")
        self.git("switch", "-q", "feature")
        self.git("-c", "user.name=Review Test", "-c", "user.email=review@example.invalid",
                 "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "main")
        self.identity = self.recompute()
        return reviewed, nit

    def write_nit_review(self, reviewed: dict, nits: str | None, *, cold_review_head: str | None = None) -> None:
        """Current consolidated artifacts; cold reports kept from the reviewed head."""
        self.write_review()
        head = reviewed["head_sha"] if cold_review_head is None else cold_review_head
        summary = (self.state / "summary.md").read_text()
        summary = summary.replace("review_context:", f"cold_review_head: {head}\nreview_context:", 1)
        if nits is not None:
            summary += f"\n## Nit-only corrections\n\n{nits}"
        (self.state / "summary.md").write_text(summary)
        for reviewer in COLD_MODELS:
            self.cold_at(reviewed, reviewer)

    def cold_at(self, reviewed: dict, reviewer: str, **kwargs) -> None:
        """Rewrite one cold report for the reviewed head."""
        current, self.identity = self.identity, reviewed
        self.write_cold_report(reviewer, **kwargs)
        self.identity = current

    def evil_merge(self, change: dict[str, str]) -> str:
        """Merge a `main` commit with `--no-commit`, apply `change` on top, and commit the merge."""
        self.git("switch", "-q", "main")
        (self.repo / "n.txt").write_text("main again\n")
        self.commit("Main moves again")
        self.git("switch", "-q", "feature")
        self.git("merge", "-q", "--no-commit", "--no-ff", "main")
        for path, content in change.items():
            (self.repo / path).write_text(content)
        self.commit("Merge main")
        self.identity = self.recompute()
        return self.git("rev-parse", "HEAD")

    def test_nit_only_correction_and_main_merge_pass(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- `{nit[:8]}` reworded line two.\n")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["identity"]["head_sha"], self.identity["head_sha"])

    def test_unlisted_correction_commit_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, "- none listed.\n")
        self.assert_fails(f"Commit {nit} after cold_review_head is not listed")

    def test_missing_nit_only_section_fails(self) -> None:
        reviewed, _ = self.nit_correction()
        self.write_nit_review(reviewed, None)
        self.assert_fails("summary.md has no `## Nit-only corrections` section")

    def test_cold_review_head_not_an_ancestor_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.git("switch", "-q", "-c", "elsewhere", "main")
        (self.repo / "z.txt").write_text("off to the side\n")
        self.commit("Unrelated")
        stray = self.git("rev-parse", "HEAD")
        self.git("switch", "-q", "feature")
        self.write_nit_review(reviewed, f"- {nit}\n", cold_review_head=stray)
        self.assert_fails(f"cold_review_head {stray} is not an ancestor")

    def test_cold_report_head_differs_from_cold_review_head_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "opus", overrides={"head_sha": nit})
        self.assert_fails("review-opus.md head_sha")

    def test_cold_report_wrong_diff_for_its_own_base_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        # The hash of the current candidate, not of the reviewed one.
        self.cold_at(reviewed, "neon", overrides={"diff_sha256": self.identity["diff_sha256"]})
        self.assert_fails("review-neon.md diff_sha256")

    def test_consolidated_artifacts_at_the_old_head_fail(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        current, self.identity = self.identity, reviewed
        fm = self.artifact_frontmatter()
        self.identity = current
        (self.state / "review-standards.md").write_text(f"{fm}# standards\n")
        self.assert_fails("review-standards.md head_sha")

    def test_nit_commit_adding_a_new_file_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        (self.repo / "b.txt").write_text("new\n")
        self.commit("Nit that is not one")
        added = self.git("rev-parse", "HEAD")
        self.identity = self.recompute()
        self.write_nit_review(reviewed, f"- {nit}\n- {added}\n")
        self.assert_fails("review-opus.md never reviewed paths changed after cold_review_head: b.txt")

    def test_evil_merge_changing_a_reviewed_file_fails_unless_listed(self) -> None:
        reviewed, nit = self.nit_correction()
        merge = self.evil_merge({"a.txt": "one\ntwo!\nsmuggled\n"})
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.assert_fails(f"Merge {merge} after cold_review_head is not a clean merge")
        self.write_nit_review(reviewed, f"- {nit}\n- {merge[:10]} resolved by hand\n")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_evil_merge_adding_a_file_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        merge = self.evil_merge({"b.txt": "smuggled\n"})
        self.write_nit_review(reviewed, f"- {nit}\n- {merge}\n")
        self.assert_fails("never reviewed paths changed after cold_review_head: b.txt")

    def test_report_base_from_a_candidate_commit_fails(self) -> None:
        first = self.identity["head_sha"]
        (self.repo / "a.txt").write_text("one\ntwo\n2b\n")
        self.commit("Second candidate commit")
        self.identity = self.recompute()
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "opus", overrides={"base_sha": first})
        self.assert_fails(f"review-opus.md base_sha {first} is not an ancestor of the current base")

    def test_report_base_equal_to_cold_review_head_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "neon", overrides={"base_sha": reviewed["head_sha"]})
        self.assert_fails("review-neon.md base_sha")

    def test_cold_review_head_in_the_base_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n", cold_review_head=reviewed["base_sha"])
        self.assert_fails("no candidate commit was cold-reviewed")

    def test_short_cold_review_head_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n", cold_review_head=reviewed["head_sha"][:12])
        self.assert_fails("is not a full SHA")

    def test_report_base_not_a_full_sha_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "opus", overrides={"base_sha": reviewed["base_sha"][:12]})
        self.assert_fails("review-opus.md base_sha")

    def test_wrong_merge_base_on_the_earlier_head_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "opus", overrides={"merge_base_sha": "0" * 40})
        self.assert_fails("review-opus.md merge_base_sha")

    def test_missing_earlier_reviewed_paths_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "neon", reviewed_paths=[])
        report = self.assert_fails("review-neon.md reviewed_paths is missing changed paths: a.txt")
        self.assertFalse(any("never reviewed" in p for p in report["problems"]), report["problems"])

    def test_reviewed_paths_naming_a_path_outside_the_reviewed_diff_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        (self.repo / "b.txt").write_text("new\n")
        self.commit("Adds b.txt")
        added = self.git("rev-parse", "HEAD")
        self.identity = self.recompute()
        self.write_nit_review(reviewed, f"- {nit}\n- {added}\n")
        for reviewer in COLD_MODELS:
            self.cold_at(reviewed, reviewer, reviewed_paths=["a.txt", "b.txt"])
        self.assert_fails("review-opus.md never reviewed paths changed after cold_review_head: b.txt")
        self.assert_fails("review-neon.md never reviewed paths changed after cold_review_head: b.txt")

    def test_branch_mismatch_on_the_earlier_head_fails(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"- {nit}\n")
        self.cold_at(reviewed, "opus", overrides={"expected_head_branch": "elsewhere"})
        self.assert_fails("review-opus.md expected_head_branch")

    def test_cold_review_head_equal_to_head_passes_without_section(self) -> None:
        summary = (self.state / "summary.md").read_text()
        summary = summary.replace("review_context:", f"cold_review_head: {self.identity['head_sha']}\nreview_context:", 1)
        (self.state / "summary.md").write_text(summary)
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_fenced_heading_does_not_end_the_nit_section(self) -> None:
        reviewed, nit = self.nit_correction()
        self.write_nit_review(reviewed, f"```sh\n# comment\n```\n\n- {nit}\n")
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_rename_over_a_base_file_fails(self) -> None:
        # Base holds old.txt; the reviewed head adds new.txt; a later commit renames old.txt over it.
        self.git("switch", "-q", "main")
        (self.repo / "old.txt").write_text("old content\nthat main owns\n")
        self.commit("Main adds old.txt")
        self.git("switch", "-q", "feature")
        self.git("-c", "user.name=Review Test", "-c", "user.email=review@example.invalid",
                 "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "main")
        (self.repo / "new.txt").write_text("brand new\n")
        self.commit("Add new.txt")
        reviewed = self.recompute()
        self.git("mv", "-f", "old.txt", "new.txt")
        self.commit("Rename old.txt over new.txt")
        moved = self.git("rev-parse", "HEAD")
        self.identity = self.recompute()
        self.write_nit_review(reviewed, f"- {moved}\n")
        for reviewer in COLD_MODELS:
            self.cold_at(reviewed, reviewer, reviewed_paths=["a.txt", "new.txt"])
        self.assert_fails("review-opus.md never reviewed paths changed after cold_review_head: old.txt")

    def test_nit_edit_that_breaks_a_reviewed_rename_passes(self) -> None:
        # Base holds big.txt; the reviewed head renames it to moved.txt; a Nit rewrite drops the similarity.
        lines = "".join(f"line {n}\n" for n in range(20))
        self.git("switch", "-q", "main")
        (self.repo / "big.txt").write_text(lines)
        self.commit("Main adds big.txt")
        self.git("switch", "-q", "feature")
        self.git("-c", "user.name=Review Test", "-c", "user.email=review@example.invalid",
                 "-c", "commit.gpgsign=false", "merge", "-q", "--no-edit", "main")
        self.git("mv", "big.txt", "moved.txt")
        self.commit("Rename big.txt")
        reviewed = self.recompute()
        reviewed_paths = ["a.txt", "moved.txt"]
        self.assertEqual(self.git("diff", "--name-only", "-M", "-C", "--find-copies-harder",
                                  f"{reviewed['base_sha']}...{reviewed['head_sha']}").split(), reviewed_paths)
        (self.repo / "moved.txt").write_text("".join(f"reworded {n}\n" for n in range(20)))
        self.commit("Nit: reword moved.txt")
        nit = self.git("rev-parse", "HEAD")
        self.identity = self.recompute()
        self.assertIn("big.txt", self.git("diff", "--name-only", "-M", "-C", "--find-copies-harder",
                                          f"{self.identity['base_sha']}...HEAD").split())
        self.write_review(reviewed_paths=["a.txt", "big.txt", "moved.txt"])
        summary = (self.state / "summary.md").read_text()
        summary = summary.replace("review_context:", f"cold_review_head: {reviewed['head_sha']}\nreview_context:", 1)
        (self.state / "summary.md").write_text(summary + f"\n## Nit-only corrections\n\n- {nit}\n")
        for reviewer in COLD_MODELS:
            self.cold_at(reviewed, reviewer, reviewed_paths=reviewed_paths)
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_dotfile_edit_does_not_hide_behind_a_reviewed_plain_name(self) -> None:
        # The reviewed diff edits `env`; a later listed commit edits `.env`, which must not normalize to `env`.
        (self.repo / "env").write_text("reviewed\n")
        self.commit("Add env")
        reviewed = self.recompute()
        (self.repo / ".env").write_text("SMUGGLED=1\n")
        self.commit("Nit that edits .env")
        later = self.git("rev-parse", "HEAD")
        self.identity = self.recompute()
        self.write_review(reviewed_paths=["a.txt", "env", ".env"])
        summary = (self.state / "summary.md").read_text()
        summary = summary.replace("review_context:", f"cold_review_head: {reviewed['head_sha']}\nreview_context:", 1)
        (self.state / "summary.md").write_text(summary + f"\n## Nit-only corrections\n\n- {later}\n")
        for reviewer in COLD_MODELS:
            self.cold_at(reviewed, reviewer, reviewed_paths=["a.txt", "env"])
        report = self.assert_fails("review-opus.md never reviewed paths changed after cold_review_head: .env")
        self.assertTrue(any("review-neon.md never reviewed" in p and ".env" in p for p in report["problems"]),
                        report["problems"])

    def test_dot_slash_reviewed_paths_still_match(self) -> None:
        self.write_review(reviewed_paths=["./a.txt"])
        code, report = self.run_verifier()
        self.assertEqual(code, 0, report)

    def test_unswept_criterion_fails(self) -> None:
        self.write_review(verdict="unswept")
        self.assert_fails("AC-1")

    def test_unmet_criterion_fails(self) -> None:
        self.write_review(verdict="unmet")
        self.assert_fails("AC-1")

    def test_not_ready_readiness_line_fails(self) -> None:
        self.write_review(readiness="Correction bound reached — do not merge")
        report = self.assert_fails("Ready to publish")
        self.assertEqual(report["readiness"], "Correction bound reached — do not merge")

    def test_no_summary_at_all_fails(self) -> None:
        (self.state / "summary.md").unlink()
        report = self.assert_fails("summary.md")
        self.assertIsNone(report["readiness"])

    def test_unreadable_checklist_is_a_problem_not_a_traceback(self) -> None:
        (self.state / "intent-checklist.json").write_text("{not json")
        self.assert_fails("intent-checklist.json")

    def test_missing_state_dir_and_unknown_base_are_problems(self) -> None:
        result = subprocess.run(
            [sys.executable, "-I", str(VERIFIER), "--state-dir", str(self.directory / "nope"),
             "--worktree", str(self.repo), "--base", "no-such-ref"],
            env=self.env, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stderr, "")
        report = json.loads(result.stdout)
        self.assertFalse(report["ok"])
        self.assertTrue(any("no-such-ref" in p for p in report["problems"]), report["problems"])


if __name__ == "__main__":
    unittest.main()
