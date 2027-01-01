#!/usr/bin/env python3
"""Exercise shared-context hooks in disposable Git/Worktrunk worktrees (Python 3.11+)."""

import os
from pathlib import Path
import subprocess
import tempfile
import tomllib
import unittest


ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "dot-config/worktrunk/config.toml"
HELPER = ROOT / "dot-agents/skills/worktrunk/scripts/link-shared-context.sh"


class WorktrunkContextTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="worktrunk-context-", dir=os.environ.get("TMPDIR"))
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name).resolve()
        self.primary = self.directory / "repo"
        self.primary.mkdir()
        self.env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1")
        self.run_command("git", "init", "-b", "main", cwd=self.primary)
        self.run_command("git", "-c", "user.name=Context Test", "-c",
                         "user.email=context@example.invalid", "-c", "commit.gpgsign=false",
                         "commit", "--allow-empty", "-m", "Fixture", cwd=self.primary)
        self.empty_config = self.directory / "config.toml"
        self.empty_config.write_text("")
        self.run_command("wt", "--config", str(self.empty_config), "-y", "switch",
                         "--create", "context-test", "--base", "main", "--no-cd", cwd=self.primary)
        self.worktree = self.directory / "repo.context-test"
        self.assertTrue((self.worktree / ".git").is_file())
        self.addCleanup(self.remove_worktree)

    def run_command(self, *args, cwd):
        result = subprocess.run(args, cwd=cwd, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def remove_worktree(self):
        # Ignored context fixtures are disposable, not user work.
        self.run_command("wt", "--config", str(self.empty_config), "-y", "remove",
                         "context-test", "--force", "--foreground", cwd=self.primary)

    def run_context_hook(self):
        config = tomllib.loads(CONFIG.read_text())
        command = next(step["link-agent-context"] for step in config["pre-start"]
                       if "link-agent-context" in step)
        self.run_command("sh", "-c", command, cwd=self.worktree)

    def test_global_hook_links_agents_without_creating_claude_bridge(self):
        (self.primary / "AGENTS.md").write_text("Shared instructions\n")
        self.run_context_hook()
        self.assertTrue((self.worktree / "AGENTS.md").is_symlink())
        self.assertEqual((self.worktree / "AGENTS.md").resolve(), self.primary / "AGENTS.md")
        self.assertFalse((self.worktree / "CLAUDE.md").exists())
        self.assertFalse((self.worktree / "CLAUDE.md").is_symlink())
        (self.primary / "AGENTS.md").write_text("Updated instructions\n")
        self.assertEqual((self.worktree / "AGENTS.md").read_text(), "Updated instructions\n")

    def test_helper_skips_retired_bridges_and_preserves_real_claude_files(self):
        (self.primary / "AGENTS.md").write_text("Shared instructions\n")
        (self.primary / "CLAUDE.md").symlink_to("AGENTS.md")
        nested = self.primary / "nested"
        nested.mkdir()
        (nested / "AGENTS.md").write_text("Nested instructions\n")
        (nested / "CLAUDE.md").symlink_to(nested / "AGENTS.md")
        (self.worktree / "nested").mkdir()
        (self.primary / "vault").mkdir()
        self.run_command("bash", str(HELPER), str(self.worktree), cwd=self.primary)
        for relative in (Path("."), Path("nested")):
            self.assertTrue((self.worktree / relative / "AGENTS.md").is_symlink())
            self.assertFalse((self.worktree / relative / "CLAUDE.md").is_symlink())
            self.assertFalse((self.worktree / relative / "CLAUDE.md").exists())
        self.assertTrue((self.worktree / "vault").is_symlink())
        # Real Claude-specific instructions may still be shared; existing files stay intact.
        (self.primary / "CLAUDE.md").unlink()
        (self.primary / "CLAUDE.md").write_text("Claude-specific instructions\n")
        (self.worktree / "nested/CLAUDE.md").write_text("Local instructions\n")
        self.run_command("bash", str(HELPER), str(self.worktree), cwd=self.primary)
        self.assertEqual((self.worktree / "CLAUDE.md").read_text(), "Claude-specific instructions\n")
        self.assertEqual((self.worktree / "nested/CLAUDE.md").read_text(), "Local instructions\n")

    def test_global_hook_preserves_real_claude_and_foreign_symlinks(self):
        (self.primary / "AGENTS.md").write_text("Shared instructions\n")
        claude = self.worktree / "CLAUDE.md"
        claude.write_text("Local Claude instructions\n")
        self.run_context_hook()
        self.assertFalse(claude.is_symlink())
        self.assertEqual(claude.read_text(), "Local Claude instructions\n")
        claude.unlink()
        claude.symlink_to("missing-foreign-instructions.md")
        self.run_context_hook()
        self.assertEqual(str(claude.readlink()), "missing-foreign-instructions.md")

    def test_global_hook_without_agents_creates_no_context(self):
        self.run_context_hook()
        self.assertFalse((self.worktree / "AGENTS.md").is_symlink())
        self.assertFalse((self.worktree / "CLAUDE.md").is_symlink())

    def test_global_hook_preserves_tracked_project_guidance(self):
        (self.primary / "AGENTS.md").write_text("Primary checkout guidance\n")
        agents = self.worktree / "AGENTS.md"
        agents.write_text("Branch-owned project guidance\n")
        self.run_command("git", "add", "-f", "AGENTS.md", cwd=self.worktree)
        self.run_command("git", "-c", "user.name=Context Test", "-c",
                         "user.email=context@example.invalid", "-c", "commit.gpgsign=false",
                         "commit", "-m", "Track project guidance", cwd=self.worktree)
        self.run_context_hook()
        self.assertFalse(agents.is_symlink())
        self.assertEqual(agents.read_text(), "Branch-owned project guidance\n")
        self.assertEqual(self.run_command("git", "status", "--porcelain", cwd=self.worktree).stdout, "")

    def run_direnv_hook(self, direnv_status=0):
        config = tomllib.loads(CONFIG.read_text())
        command = next(step["direnv"] for step in config["pre-start"] if "direnv" in step)
        script = f'direnv() {{ printf "called:%s\\n" "$*"; return {direnv_status}; }}; {command}'
        return subprocess.run(["sh", "-c", script], cwd=self.worktree,
                              env=self.env, capture_output=True, text=True)

    def test_direnv_hook_skips_absent_envrc_and_propagates_failures(self):
        (self.primary / ".git/info/exclude").write_text(".envrc\n")
        (self.primary / ".envrc").write_text("# Test fixture\n")
        for exists, direnv_status, expected in ((False, 0, 0), (True, 0, 0), (True, 7, 7)):
            with self.subTest(envrc_exists=exists, direnv_status=direnv_status):
                if exists:
                    (self.worktree / ".envrc").write_text("# Test fixture\n")
                result = self.run_direnv_hook(direnv_status)
                self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
                self.assertEqual(result.stdout, "called:allow\n" if exists else "")

    def test_direnv_hook_never_trusts_branch_or_edited_envrc(self):
        (self.primary / ".git/info/exclude").write_text(".envrc\n")
        (self.primary / ".envrc").write_text("# Primary checkout fixture\n")
        (self.worktree / ".envrc").write_text("# Edited after copy\n")
        result = self.run_direnv_hook()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "", "an untracked .envrc that differs from the primary checkout was trusted")

        (self.worktree / ".envrc").write_text("# Primary checkout fixture\n")
        self.run_command("git", "add", "-f", ".envrc", cwd=self.worktree)
        self.run_command("git", "-c", "user.name=Context Test", "-c",
                         "user.email=context@example.invalid", "-c", "commit.gpgsign=false",
                         "commit", "-m", "Branch supplies .envrc", cwd=self.worktree)
        result = self.run_direnv_hook()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stdout, "", "a branch-tracked .envrc was trusted")

    def test_full_worktree_launch_without_envrc_runs_later_context_hook(self):
        self.remove_worktree()
        (self.primary / ".git/info/exclude").write_text("AGENTS.md\nCLAUDE.md\n")
        (self.primary / "AGENTS.md").write_text("Shared instructions\n")
        self.env["WORKTRUNK_CONFIG_PATH"] = str(CONFIG)
        self.run_command("wt", "--config", str(CONFIG), "-y", "switch", "--create",
                         "context-test", "--base", "main", "--no-cd", cwd=self.primary)
        self.assertFalse((self.worktree / ".envrc").exists())
        self.assertTrue((self.worktree / "AGENTS.md").is_symlink())
        self.assertEqual((self.worktree / "AGENTS.md").resolve(), self.primary / "AGENTS.md")
        self.assertFalse((self.worktree / "CLAUDE.md").exists())
        self.assertFalse((self.worktree / "CLAUDE.md").is_symlink())

    def test_full_worktree_launch_leaves_skill_state_in_the_primary_checkout(self):
        self.remove_worktree()
        (self.primary / ".git/info/exclude").write_text(".agent-work/\n.hermes/\nnode_modules/\n")
        for directory in (".agent-work/pr-self-review/round-1", ".hermes/pr-self-review/round-1", "node_modules"):
            (self.primary / directory).mkdir(parents=True)
            (self.primary / directory / "file.txt").write_text("Fixture\n")
        self.env["WORKTRUNK_CONFIG_PATH"] = str(CONFIG)
        self.run_command("wt", "--config", str(CONFIG), "-y", "switch", "--create",
                         "context-test", "--base", "main", "--no-cd", cwd=self.primary)
        self.assertTrue((self.worktree / "node_modules/file.txt").is_file(), "copy-ignored did not run")
        self.assertFalse((self.worktree / ".agent-work").exists())
        self.assertFalse((self.worktree / ".hermes").exists())


if __name__ == "__main__":
    unittest.main()
