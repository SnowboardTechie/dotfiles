#!/usr/bin/env python3
"""Tests for the Antigravity-only `dual-pr-review` skill and its Rex helper.

Uses fake `rex`, `pi`, and `claude-usage.sh` binaries inside a throwaway
directory so nothing touches a live Rex server, real Claude Keychain, or real
`$HOME`.

Run: python3 tests/test-dual-pr-review.py
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import textwrap
import time
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = REPO_ROOT / "dot-agents" / "skills" / "dual-pr-review"
SKILL_MD = SKILL_ROOT / "SKILL.md"
PROMPT_REF = SKILL_ROOT / "references" / "opus-review-prompt.md"
HELPER = SKILL_ROOT / "scripts" / "rex_opus_review.py"
RECONCILER = REPO_ROOT / "scripts" / "reconcile-agent-skills.sh"

FAKE_REX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path

    state_path = Path(os.environ["FAKE_REX_STATE"])
    log_path = Path(os.environ["FAKE_REX_LOG"])
    state = json.loads(state_path.read_text())
    args = sys.argv[1:]
    with open(log_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(args) + "\\n")

    def save():
        state_path.write_text(json.dumps(state))

    def out(payload, code=0):
        print(json.dumps(payload))
        sys.exit(code)

    if args[:2] == ["session", "ls"]:
        if state.get("fail_session_ls"):
            print("rex server unreachable", file=sys.stderr)
            sys.exit(1)
        out({"sessions": state.get("sessions", [])})

    if args[:2] == ["session", "new"]:
        label = args[2]
        win_label = args[args.index("--window") + 1] if "--window" in args else "win-1"
        sid = f"session:new-{len(state.get('sessions', [])) + 1}"
        wid = f"window:new-{len(state.get('sessions', [])) + 1}"
        bid = f"block:new-{len(state.get('sessions', [])) + 1}"
        state.setdefault("sessions", []).append({"session_id": sid, "label": label})
        state.setdefault("blocks", {}).setdefault(sid, []).append(
            {"block_id": bid, "label": win_label, "window_id": wid}
        )
        save()
        if state.get("create_transcript_on_launch"):
            sep = args.index("--")
            cmd = args[sep + 1 :]
            uuid_val = cmd[cmd.index("--session-id") + 1]
            tdir = Path(os.environ["PI_AGENT_DIR"]) / "sessions" / "--work--"
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / f"2026-12-08T17-00-00Z_{uuid_val}.jsonl").write_text(
                json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse"}}) + "\\n"
            )
        out({"session_id": sid, "initial_windows": [{"window_id": wid, "block_ids": [bid], "revision": 1}]})

    if args[:2] == ["window", "new"]:
        sid = args[args.index("-s") + 1]
        win_label = args[args.index("-s") + 2]
        wid = f"window:tab-{len(state.get('blocks', {}).get(sid, [])) + 1}"
        bid = f"block:tab-{len(state.get('blocks', {}).get(sid, [])) + 1}"
        state.setdefault("blocks", {}).setdefault(sid, []).append(
            {"block_id": bid, "label": win_label, "window_id": wid}
        )
        save()
        if state.get("create_transcript_on_launch"):
            sep = args.index("--")
            cmd = args[sep + 1 :]
            uuid_val = cmd[cmd.index("--session-id") + 1]
            tdir = Path(os.environ["PI_AGENT_DIR"]) / "sessions" / "--work--"
            tdir.mkdir(parents=True, exist_ok=True)
            (tdir / f"2026-12-08T17-00-00Z_{uuid_val}.jsonl").write_text(
                json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse"}}) + "\\n"
            )
        out({"window_id": wid, "block_ids": [bid], "revision": 2})

    if args[:2] == ["block", "rename"]:
        if state.get("fail_block_rename"):
            print("rename failed", file=sys.stderr)
            sys.exit(1)
        sid = args[args.index("-s") + 1]
        bid = args[args.index("-s") + 2]
        new_label = args[args.index("-s") + 3]
        for blk in state.get("blocks", {}).get(sid, []):
            if blk["block_id"] == bid:
                blk["label"] = new_label
        save()
        sys.exit(0)

    if args[:2] == ["block", "ls"]:
        sid = args[args.index("-s") + 1]
        if state.get("fail_block_ls_after_close") and state.get("closed_once"):
            print("transient socket timeout", file=sys.stderr)
            sys.exit(1)
        if sid not in {s["session_id"] for s in state.get("sessions", [])}:
            print(f"session {sid} not found", file=sys.stderr)
            sys.exit(1)
        out({"blocks": state.get("blocks", {}).get(sid, [])})

    if args[:2] == ["block", "close"]:
        sid = args[args.index("-s") + 1]
        bid = args[args.index("-s") + 2]
        state["closed_once"] = True
        if not state.get("keep_block_on_close"):
            remaining = [b for b in state.get("blocks", {}).get(sid, []) if b["block_id"] != bid]
            state.setdefault("blocks", {})[sid] = remaining
            if state.get("drop_empty_session_on_close") and not remaining:
                state["sessions"] = [s for s in state.get("sessions", []) if s["session_id"] != sid]
        save()
        sys.exit(0)

    if args[:1] in (["send"], ["send-key"]):
        if state.get("fail_send"):
            print("send failed", file=sys.stderr)
            sys.exit(1)
        sys.exit(0)

    if args[:1] == ["capture"]:
        print(state.get("capture_text", "pane tail line 1\\npane tail line 2"))
        sys.exit(0)

    print(f"unhandled fake rex args: {args}", file=sys.stderr)
    sys.exit(9)
    """
)

FAKE_USAGE = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path
    cfg = json.loads(Path(os.environ["FAKE_USAGE_CONFIG"]).read_text())
    with open(os.environ["FAKE_USAGE_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps({
            "argv": sys.argv[1:],
            "CLAUDE_CONFIG_DIR": os.environ.get("CLAUDE_CONFIG_DIR"),
        }) + "\\n")
    if cfg.get("stderr"):
        print(cfg["stderr"], file=sys.stderr)
    if cfg.get("stdout") is not None:
        print(cfg["stdout"])
    sys.exit(cfg.get("rc", 0))
    """
)


def parse_frontmatter(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.DOTALL)
    if not match:
        return {}
    fields: dict[str, str] = {}
    current_key = ""
    for line in match.group(1).splitlines():
        if line[:1] in (" ", "\t") and current_key:
            fields[current_key] = (fields[current_key] + " " + line.strip()).strip()
        elif ":" in line:
            key, _, val = line.partition(":")
            current_key = key.strip()
            fields[current_key] = "" if val.strip() in (">", ">-", "|", "|-") else val.strip()
    return fields


class SkillContractTest(unittest.TestCase):
    def test_files_and_frontmatter_exist(self) -> None:
        self.assertTrue(SKILL_MD.is_file())
        self.assertTrue(PROMPT_REF.is_file())
        self.assertTrue(HELPER.is_file() and os.access(HELPER, os.X_OK))
        fm = parse_frontmatter(SKILL_MD)
        self.assertEqual(fm.get("name"), "dual-pr-review")
        self.assertIn("high thinking", fm.get("description", ""))
        self.assertNotIn("disable-model-invocation", fm)

    def test_relative_links_stay_inside_skill_dir_and_resolve(self) -> None:
        text = SKILL_MD.read_text(encoding="utf-8")
        kept, fenced = [], False
        for line in text.splitlines():
            if line.lstrip().startswith("```"):
                fenced = not fenced
                continue
            if not fenced:
                kept.append(line)
        body = "\n".join(kept)
        for target in re.findall(r"\]\((?!https?:|mailto:|#)([^)]+)\)", body):
            clean = target.split("#", 1)[0]
            with self.subTest(target=target):
                # Skill is linked alone into ~/.gemini/config/skills/, so ../ links fail lexically.
                self.assertFalse(clean.startswith(".."), f"cross-skill relative link breaks in ~/.gemini/config/skills/: {target}")
                resolved = (SKILL_MD.parent / clean).resolve()
                self.assertTrue(resolved.exists(), f"broken link in SKILL.md: {target}")

    def test_curated_only_for_antigravity(self) -> None:
        text = RECONCILER.read_text(encoding="utf-8")
        arrays: dict[str, list[str]] = {}
        for m in re.finditer(r"^([A-Z_]+)=\((.*?)\)\s*$", text, re.DOTALL | re.MULTILINE):
            arrays[m.group(1)] = [t.strip('"') for t in m.group(2).split() if t and not t.startswith("#")]
        self.assertIn("dual-pr-review", arrays.get("ANTIGRAVITY_SKILLS", []))
        for name in ("COMMON_SKILLS", "SHARED_SKILLS", "PI_SKILLS", "CLAUDE_SKILLS", "OPENCODE_SKILLS"):
            with self.subTest(array=name):
                self.assertNotIn("dual-pr-review", arrays.get(name, []))

    def test_blind_isolation_and_exhaustive_ponytail_contract(self) -> None:
        skill = SKILL_MD.read_text(encoding="utf-8")
        for token in (
            "outcome-only",
            "self` subagent",
            "reviewed_paths",
            "complete",
            "wt remove -D",
            "blind dual rereview",
            "final head",
        ):
            with self.subTest(file="SKILL.md", token=token):
                self.assertIn(token, skill)
        prompt = PROMPT_REF.read_text(encoding="utf-8")
        for token in (
            "outcome-only",
            "Do NOT paste or link task-by-task implementation plans",
            "reviewed_paths",
            "what-narrating comments",
            "duplicated docs/checklists",
            "unreferenced scripts",
            "avoidable config overrides",
        ):
            with self.subTest(file="opus-review-prompt.md", token=token):
                self.assertIn(token, prompt)


class RexOpusReviewHelperTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="dual-pr-review-test-"))
        self.home = self.tmp / "home"
        self.home.mkdir()
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()

        self.rex = self.bin_dir / "rex"
        self.rex.write_text(FAKE_REX, encoding="utf-8")
        self.rex.chmod(0o755)

        self.pi = self.bin_dir / "pi"
        self.pi.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        self.pi.chmod(0o755)

        self.usage_script = self.bin_dir / "claude-usage.sh"
        self.usage_script.write_text(FAKE_USAGE, encoding="utf-8")
        self.usage_script.chmod(0o755)

        self.rex_state_path = self.tmp / "rex-state.json"
        self.rex_log_path = self.tmp / "rex.log"
        self.usage_cfg_path = self.tmp / "usage-cfg.json"
        self.usage_log_path = self.tmp / "usage.log"
        self.pi_agent_dir = self.home / ".pi" / "agent"
        self.pi_agent_dir.mkdir(parents=True)

        self.sgg_wt = self.home / "code" / "sgg" / "HHS" / "simpler-grants-protocol.pr-1483-opus"
        self.sgg_wt.mkdir(parents=True)
        self.other_wt = self.home / "code" / "dotfiles.feat-x"
        self.other_wt.mkdir(parents=True)

        self.state_dir = self.tmp / "state"
        self.state_dir.mkdir()
        self.prompt = self.state_dir / "opus-review-prompt.md"
        self.prompt.write_text("# Independent review prompt\n", encoding="utf-8")
        self.report = self.state_dir / "opus-review.md"
        self.identity = self.state_dir / "opus-identity.json"

        self.set_rex_state({"sessions": [], "blocks": {}, "create_transcript_on_launch": True})
        self.set_usage({"rc": 0, "stdout": "Claude 5-hour capacity available: 12%; reset in 1:30"})

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def set_rex_state(self, state: dict) -> None:
        self.rex_state_path.write_text(json.dumps(state), encoding="utf-8")

    def set_usage(self, cfg: dict) -> None:
        self.usage_cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    def rex_calls(self) -> list[list[str]]:
        if not self.rex_log_path.is_file():
            return []
        return [json.loads(line) for line in self.rex_log_path.read_text(encoding="utf-8").splitlines() if line]

    def usage_calls(self) -> list[dict]:
        if not self.usage_log_path.is_file():
            return []
        return [json.loads(line) for line in self.usage_log_path.read_text(encoding="utf-8").splitlines() if line]

    def run_helper(self, *args: str, env_extra: dict[str, str] | None = None) -> tuple[int, dict]:
        env = {k: v for k, v in os.environ.items() if not k.startswith(("REX_", "PI_", "CLAUDE_", "DUAL_PR_REVIEW_"))}
        env.update(
            {
                "HOME": str(self.home),
                "PATH": "/usr/bin:/bin",
                "REX_BIN": str(self.rex),
                "PI_BIN": str(self.pi),
                "PI_AGENT_DIR": str(self.pi_agent_dir),
                "DUAL_PR_REVIEW_USAGE_SCRIPT": str(self.usage_script),
                "DUAL_PR_REVIEW_REX_LOCK": str(self.tmp / "launch.lock"),
                "DUAL_PR_REVIEW_START_TIMEOUT": "2",
                "FAKE_REX_STATE": str(self.rex_state_path),
                "FAKE_REX_LOG": str(self.rex_log_path),
                "FAKE_USAGE_CONFIG": str(self.usage_cfg_path),
                "FAKE_USAGE_LOG": str(self.usage_log_path),
                **(env_extra or {}),
            }
        )
        done = subprocess.run(
            ["python3", str(HELPER), *args],
            capture_output=True,
            text=True,
            env=env,
            timeout=30,
        )
        self.assertTrue(done.stdout.strip(), f"empty stdout (rc={done.returncode}, stderr={done.stderr!r})")
        return done.returncode, json.loads(done.stdout)

    def test_doctor_happy_path_traversal_and_gui_app_rejection(self) -> None:
        rc, out = self.run_helper("doctor", "--worktree", str(self.sgg_wt), "--check-capacity")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["default_model"], "claude-code/claude-opus-5-5")
        self.assertEqual(out["default_thinking"], "high")
        self.assertEqual(out["subscription"], "work")
        self.assertIsNone(out["session_id"])
        self.assertEqual(self.usage_calls(), [{"argv": ["--check-capacity"], "CLAUDE_CONFIG_DIR": None}])

        # Lexical traversal `~/code/sgg/../dotfiles.feat-x` must route to personal, never work.
        tricky = self.home / "code" / "sgg" / ".." / "dotfiles.feat-x"
        rc_t, out_t = self.run_helper("doctor", "--worktree", str(tricky))
        self.assertEqual(rc_t, 0, out_t)
        self.assertEqual(out_t["subscription"], "personal")

        rc_bad, out_bad = self.run_helper(
            "doctor",
            env_extra={"REX_BIN": "/Applications/Rex.app/Contents/MacOS/rex"},
        )
        self.assertEqual(rc_bad, 1)
        self.assertTrue(any("/Applications/Rex.app" in p for p in out_bad["problems"]))

    def test_launch_creates_shared_session_with_high_thinking_no_rename_and_work_sub(self) -> None:
        rc, out = self.run_helper(
            "launch",
            "--worktree",
            str(self.sgg_wt),
            "--prompt-file",
            str(self.prompt),
            "--report-file",
            str(self.report),
            "--identity-file",
            str(self.identity),
            "--name",
            "sgg-1483-opus-review",
            "--tab",
            "sgg-pr-1483",
        )
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["launched"])
        self.assertEqual(out["action"], "session_new")
        self.assertEqual(out["rex_session_label"], "agy-reviews")
        self.assertEqual(out["rex_session_id"], "session:new-1")
        self.assertEqual(out["rex_window_id"], "window:new-1")
        self.assertEqual(out["rex_block_id"], "block:new-1")
        self.assertTrue(out["block_renamed"])
        self.assertEqual(out["model"], "claude-code/claude-opus-5-5")
        self.assertEqual(out["thinking"], "high")
        self.assertEqual(out["subscription"], "work")
        self.assertTrue(Path(out["transcript"]).is_file())
        self.assertTrue(self.identity.is_file())

        self.assertEqual(self.usage_calls(), [{"argv": ["--check-capacity"], "CLAUDE_CONFIG_DIR": None}])

        launch_call = next(c for c in self.rex_calls() if c[:2] == ["session", "new"])
        self.assertEqual(launch_call[:5], ["session", "new", "agy-reviews", "--window", "sgg-pr-1483"])
        self.assertIn("--keep-open", launch_call)
        cmd = launch_call[launch_call.index("--") + 1 :]
        self.assertEqual(
            cmd[:7],
            ["env", "-u", "PI_CLAUDE_CODE_CONFIG_DIR", "-u", "CLAUDE_CONFIG_DIR", "PI_PROGRAM_STATUS=0", "PI_REX_NO_RENAME=1"],
        )
        self.assertEqual(cmd[cmd.index("--model") + 1], "claude-code/claude-opus-5-5")
        self.assertEqual(cmd[cmd.index("--thinking") + 1], "high")
        self.assertEqual(cmd[-1], f"@{self.prompt.resolve()}")

    def test_launch_reuses_existing_agy_reviews_session_and_persists_identity_on_rename_failure(self) -> None:
        self.set_rex_state(
            {
                "sessions": [{"session_id": "session:shared-1", "label": "agy-reviews"}],
                "blocks": {"session:shared-1": [{"block_id": "block:other", "label": "other-pr", "window_id": "window:1"}]},
                "create_transcript_on_launch": True,
                "fail_block_rename": True,
            }
        )
        rc, out = self.run_helper(
            "launch",
            "--worktree",
            str(self.other_wt),
            "--prompt-file",
            str(self.prompt),
            "--report-file",
            str(self.report),
            "--identity-file",
            str(self.identity),
            "--name",
            "dotfiles-opus-review",
            "--tab",
            "dotfiles-feat-x",
        )
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["action"], "window_new")
        self.assertEqual(out["rex_session_id"], "session:shared-1")
        self.assertEqual(out["rex_block_id"], "block:tab-2")
        self.assertFalse(out["block_renamed"])
        self.assertTrue(any("block rename failed" in w for w in out.get("warnings", [])))
        self.assertTrue(self.identity.is_file())

        expected_personal = str(self.home / ".claude-personal")
        self.assertEqual(self.usage_calls(), [{"argv": ["--check-capacity"], "CLAUDE_CONFIG_DIR": expected_personal}])

        win_call = next(c for c in self.rex_calls() if c[:2] == ["window", "new"])
        self.assertIn("--focus=false", win_call)
        cmd = win_call[win_call.index("--") + 1 :]
        self.assertEqual(
            cmd[:5],
            [
                "env",
                f"PI_CLAUDE_CODE_CONFIG_DIR={expected_personal}",
                f"CLAUDE_CONFIG_DIR={expected_personal}",
                "PI_PROGRAM_STATUS=0",
                "PI_REX_NO_RENAME=1",
            ],
        )

    def test_capacity_thresholds_fail_closed_before_touching_rex(self) -> None:
        for label, cfg in (
            ("5h at 75%", {"rc": 0, "stdout": "Claude 5-hour capacity available: 75%; reset in 1:00"}),
            ("weekly at 90%", {"rc": 0, "stdout": "Claude weekly capacity available: 90%; reset in 3d 2h"}),
            ("empty output", {"rc": 0, "stdout": ""}),
            ("nonzero exit (unverifiable)", {"rc": 69, "stdout": "", "stderr": "Claude capacity could not be verified"}),
        ):
            with self.subTest(case=label):
                self.rex_log_path.unlink(missing_ok=True)
                self.set_usage(cfg)
                rc, out = self.run_helper(
                    "launch",
                    "--worktree",
                    str(self.sgg_wt),
                    "--prompt-file",
                    str(self.prompt),
                    "--report-file",
                    str(self.report),
                    "--identity-file",
                    str(self.identity),
                    "--name",
                    "sgg-1483-opus-review",
                    "--tab",
                    "sgg-pr-1483",
                )
                self.assertEqual(rc, 1)
                self.assertFalse(out["ok"])
                self.assertEqual(self.rex_calls(), [])
                self.assertFalse(self.identity.exists())

        # Weekly 89% passes dry-run.
        self.set_usage({"rc": 0, "stdout": "Claude weekly capacity available: 89%; reset in 3d 2h"})
        rc, out = self.run_helper(
            "launch",
            "--worktree",
            str(self.sgg_wt),
            "--prompt-file",
            str(self.prompt),
            "--report-file",
            str(self.report),
            "--identity-file",
            str(self.identity),
            "--name",
            "sgg-1483-opus-review",
            "--tab",
            "sgg-pr-1483",
            "--dry-run",
        )
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["launched"])
        self.assertFalse(self.identity.exists())

    def test_launch_refuses_bad_inputs_leading_dash_and_existing_identity(self) -> None:
        empty_prompt = self.state_dir / "empty.md"
        empty_prompt.write_text("  \n", encoding="utf-8")
        self.identity.write_text("{}", encoding="utf-8")

        cases = [
            (["--name", "Bad Name", "--tab", "tab-1", "--prompt-file", str(self.prompt)], "invalid agent name"),
            (["--name", "ok-name", "--tab=--help", "--prompt-file", str(self.prompt)], "invalid tab label"),
            (["--name", "ok-name", "--tab", "tab-1", "--session=-x", "--prompt-file", str(self.prompt)], "invalid session label"),
            (["--name", "ok-name", "--tab", "tab-1", "--prompt-file", str(empty_prompt)], "prompt file is empty"),
            (["--name", "ok-name", "--tab", "tab-1", "--prompt-file", str(self.prompt)], "identity file already exists"),
        ]
        for extra, expected in cases:
            with self.subTest(expected=expected):
                rc, out = self.run_helper(
                    "launch",
                    "--worktree",
                    str(self.sgg_wt),
                    "--report-file",
                    str(self.report),
                    "--identity-file",
                    str(self.identity),
                    *extra,
                )
                self.assertEqual(rc, 1)
                self.assertIn(expected, out["error"])

    def _seed_identity(self, transcript: Path | None, state_overrides: dict | None = None) -> None:
        state = {
            "sessions": [{"session_id": "session:shared-1", "label": "agy-reviews"}],
            "blocks": {
                "session:shared-1": [
                    {"block_id": "block:other", "label": "other-review", "window_id": "window:1"},
                    {"block_id": "block:me", "label": "sgg-1483-opus-review", "window_id": "window:2"},
                ]
            },
            "capture_text": "Waiting on prompt...",
        }
        if state_overrides:
            state.update(state_overrides)
        self.set_rex_state(state)
        self.identity.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "surface": "rex",
                    "name": "sgg-1483-opus-review",
                    "rex_session_label": "agy-reviews",
                    "rex_session_id": "session:shared-1",
                    "rex_window_id": "window:2",
                    "rex_window_label": "sgg-pr-1483",
                    "rex_block_id": "block:me",
                    "block_renamed": True,
                    "kind": "pi",
                    "model": "claude-code/claude-opus-5-5",
                    "thinking": "high",
                    "subscription": "work",
                    "pi_session_id": "11111111-1111-1111-1111-111111111111",
                    "transcript": str(transcript) if transcript else "",
                    "worktree": str(self.sgg_wt),
                    "prompt_file": str(self.prompt),
                    "report_file": str(self.report),
                    "closed": False,
                }
            ),
            encoding="utf-8",
        )

    def test_wait_and_status_divergence_semantics(self) -> None:
        transcript = self.pi_agent_dir / "sessions" / "--work--" / "2026_11111111-1111-1111-1111-111111111111.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(
            json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "stop"}}) + "\n",
            encoding="utf-8",
        )
        self._seed_identity(transcript)

        # Divergence inside a fenced code block does NOT count.
        self.report.write_text("## Summary\n```md\nDivergence: none\n```\n", encoding="utf-8")
        rc, out = self.run_helper("status", "--identity-file", str(self.identity))
        self.assertEqual(rc, 0)
        self.assertEqual(out["state"], "ended_no_report")
        self.assertFalse(out["report_ready"])

        # Divergence before a later heading does NOT count.
        self.report.write_text("## First\nDivergence: none\n\n## Correction 1\nStill running.\n", encoding="utf-8")
        rc, out = self.run_helper("status", "--identity-file", str(self.identity))
        self.assertFalse(out["report_ready"])

        # Wait exits 2 (ENDTURN-NO-REPORT) when report never gets final Divergence.
        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "5",
            "--poll",
            "0.05",
            "--ended-polls",
            "2",
        )
        self.assertEqual(rc, 2)
        self.assertEqual(out["status"], "ENDTURN-NO-REPORT")
        self.assertIn("Waiting on prompt", out["pane_tail"])

        # Bold Divergence with bullets in final section settles (exit 0), honoring --marker.
        self.report.write_text(
            "## Verdict\nLooks good.\n\n## Correction 1\n**Divergence:**\n- Skipped browser smoke.\n",
            encoding="utf-8",
        )
        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "5",
            "--poll",
            "0.05",
            "--marker",
            "Correction 1",
        )
        self.assertEqual(rc, 0, out)
        self.assertEqual(out["status"], "SETTLED")

    def test_wait_detects_stall_startup_stall_pane_closed_and_timeout(self) -> None:
        # Missing transcript hits STALLED-NO-TRANSCRIPT promptly (exit 3).
        self._seed_identity(None)
        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "5",
            "--poll",
            "0.05",
            "--startup-stall-seconds",
            "0.1",
        )
        self.assertEqual(rc, 3)
        self.assertEqual(out["status"], "STALLED-NO-TRANSCRIPT")
        self.assertIn("Waiting on prompt", out["pane_tail"])

        # Vanished pane without report exits promptly with PANE-CLOSED-NO-REPORT (exit 2).
        self._seed_identity(
            None,
            state_overrides={"blocks": {"session:shared-1": [{"block_id": "block:other", "label": "other-review", "window_id": "window:1"}]}},
        )
        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "5",
            "--poll",
            "0.05",
            "--startup-stall-seconds",
            "10",
        )
        self.assertEqual(rc, 2)
        self.assertEqual(out["status"], "PANE-CLOSED-NO-REPORT")

        # Unanswered silent transcript hits STALLED-NO-REPLY (exit 3).
        transcript = self.pi_agent_dir / "sessions" / "--work--" / "2026_11111111-1111-1111-1111-111111111111.jsonl"
        transcript.parent.mkdir(parents=True, exist_ok=True)
        transcript.write_text(
            json.dumps({"type": "message", "message": {"role": "user"}}) + "\n",
            encoding="utf-8",
        )
        old = time.time() - 600
        os.utime(transcript, (old, old))
        self._seed_identity(transcript)

        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "5",
            "--poll",
            "0.05",
            "--stall-seconds",
            "10",
        )
        self.assertEqual(rc, 3)
        self.assertEqual(out["status"], "STALLED-NO-REPLY")

        # Working state hits timeout (exit 1).
        transcript.write_text(
            json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse"}}) + "\n",
            encoding="utf-8",
        )
        rc, out = self.run_helper(
            "wait",
            "--identity-file",
            str(self.identity),
            "--timeout",
            "0.15",
            "--poll",
            "0.05",
        )
        self.assertEqual(rc, 1)
        self.assertEqual(out["status"], "TIMEOUT")
        self.assertEqual(out["last_state"], "working")

    def test_send_subcommand_checks_label_and_submits_line(self) -> None:
        self._seed_identity(None)
        rc, out = self.run_helper(
            "send",
            "--identity-file",
            str(self.identity),
            "--text",
            "Finish writing opus-review.md with a Divergence: line.",
        )
        self.assertEqual(rc, 0, out)
        self.assertTrue(out["sent"])
        calls = self.rex_calls()
        self.assertIn(["send-key", "-s", "session:shared-1", "-b", "block:me", "ctrl+u"], calls)
        self.assertIn(
            ["send", "-s", "session:shared-1", "-b", "block:me", "Finish writing opus-review.md with a Divergence: line."],
            calls,
        )
        self.assertIn(["send-key", "-s", "session:shared-1", "-b", "block:me", "enter"], calls)

        # Label mismatch refuses without --force.
        state = json.loads(self.rex_state_path.read_text(encoding="utf-8"))
        state["blocks"]["session:shared-1"][1]["label"] = "wrong-pane"
        self.set_rex_state(state)
        rc2, out2 = self.run_helper("send", "--identity-file", str(self.identity), "--text", "Continue")
        self.assertEqual(rc2, 1)
        self.assertIn("does not match recorded name", out2["error"])

    def test_close_checks_label_verifies_absence_and_handles_last_block(self) -> None:
        self._seed_identity(None)

        # Label mismatch refuses without --force.
        state = json.loads(self.rex_state_path.read_text(encoding="utf-8"))
        state["blocks"]["session:shared-1"][1]["label"] = "someone-elses-pane"
        self.set_rex_state(state)
        rc, out = self.run_helper("close", "--identity-file", str(self.identity), "--quit-wait", "0")
        self.assertEqual(rc, 1)
        self.assertIn("does not match recorded name", out["error"])

        # Post-close block ls failure while session still exists MUST fail (never falsely report closed).
        state["blocks"]["session:shared-1"][1]["label"] = "sgg-1483-opus-review"
        state["fail_block_ls_after_close"] = True
        self.set_rex_state(state)
        rc_err, out_err = self.run_helper("close", "--identity-file", str(self.identity), "--quit-wait", "0")
        self.assertEqual(rc_err, 1)
        self.assertIn("could not verify", out_err["error"])
        self.assertFalse(json.loads(self.identity.read_text(encoding="utf-8"))["closed"])

        # Best-effort /quit failing still closes block cleanly when post-close check passes.
        self._seed_identity(None, state_overrides={"fail_send": True})
        rc_ok, out_ok = self.run_helper("close", "--identity-file", str(self.identity), "--quit-wait", "0")
        self.assertEqual(rc_ok, 0, out_ok)
        self.assertTrue(out_ok["closed"])
        self.assertFalse(out_ok["already_closed"])
        after_state = json.loads(self.rex_state_path.read_text(encoding="utf-8"))
        self.assertEqual([b["block_id"] for b in after_state["blocks"]["session:shared-1"]], ["block:other"])
        self.assertEqual([s["label"] for s in after_state["sessions"]], ["agy-reviews"])

        # Second close is idempotent.
        rc2, out2 = self.run_helper("close", "--identity-file", str(self.identity), "--quit-wait", "0")
        self.assertEqual(rc2, 0, out2)
        self.assertTrue(out2["already_closed"])

        # Closing the last block when Rex drops the empty session also verifies closed cleanly.
        self._seed_identity(
            None,
            state_overrides={
                "blocks": {"session:shared-1": [{"block_id": "block:me", "label": "sgg-1483-opus-review", "window_id": "window:2"}]},
                "drop_empty_session_on_close": True,
            },
        )
        rc_last, out_last = self.run_helper("close", "--identity-file", str(self.identity), "--quit-wait", "0")
        self.assertEqual(rc_last, 0, out_last)
        self.assertTrue(out_last["closed"])
        self.assertFalse(out_last["already_closed"])


if __name__ == "__main__":
    unittest.main()
