#!/usr/bin/env python3
"""Tests for pr-self-review's dual_review_runner.py and its blind review prompt.

Fake `rex`, `pi` and `claude-usage.sh` binaries in a throwaway directory stand in
for the live Rex server, Pi and the Claude plan, so nothing touches real Rex,
the network or the real `$HOME`. The caller pane has only `REX_BLOCK`, as Rex
0.1.0-preview.23+ sets it (no `REX_SESSION`).

Run: python3 tests/test-dual-review-runner.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / "dot-agents" / "skills" / "pr-self-review"
RUNNER = SKILL / "scripts" / "dual_review_runner.py"
PROMPT = SKILL / "references" / "blind-review-prompt.md"

SESSION = "session:caller"
CALLER_BLOCK = "block:caller"
CALLER_TAB = "Dual Review"
OPUS_MODEL = "claude-code/claude-opus-5-5"
NEON_MODEL = "google-ai-ultra/gemini-4-neon"

# State: {"windows": [{"window_id", "label", "blocks": [{"block_id", "label", "rect": [x, y, w, h]}]}], ...}
FAKE_REX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path

    state_path = Path(os.environ["FAKE_REX_STATE"])
    state = json.loads(state_path.read_text())
    args = sys.argv[1:]
    with open(os.environ["FAKE_REX_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps(args) + "\\n")

    def save():
        state_path.write_text(json.dumps(state))

    def out(payload, code=0):
        print(json.dumps(payload))
        sys.exit(code)

    def fail(msg):
        print(msg, file=sys.stderr)
        sys.exit(1)

    def blocks():
        return [b for w in state["windows"] for b in w["blocks"]]

    def layout(bs):
        if len(bs) == 1:
            return {"block_id": bs[0]["block_id"], "rect": bs[0]["rect"]}
        return {"split": {"before": layout(bs[:1]), "after": layout(bs[1:])}}

    def transcript(cmd):
        if not state.get("create_transcript_on_launch"):
            return
        sid = cmd[cmd.index("--session-id") + 1]
        tdir = Path(os.environ["PI_AGENT_DIR"]) / "sessions" / "--work--"
        tdir.mkdir(parents=True, exist_ok=True)
        (tdir / f"2026-12-11T17-00-00Z_{sid}.jsonl").write_text(
            json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "toolUse"}}) + "\\n"
        )

    if args[:1] == ["whoami"]:
        if state.get("whoami_block"):
            out({"session_id": SESSION_ID, "block_id": state["whoami_block"]})
        out({"session_id": SESSION_ID, "window_id": "window:caller", "block_id": os.environ.get("REX_BLOCK", "")})

    if args[:2] == ["session", "ls"]:
        out({"sessions": [{"session_id": s} for s in state.get("sessions", [])]})

    if args[:2] == ["window", "ls"]:
        out({"windows": [
            {"window_id": w["window_id"], "label": w["label"],
             "layers": [{"kind": "tiled", "layout": layout(w["blocks"]),
                         "blocks": [{"block_id": b["block_id"]} for b in w["blocks"]]}]}
            for w in state["windows"]
        ]})

    if args[:2] == ["window", "new"]:
        label = args[args.index("-s") + 2]
        n = len(state["windows"]) + 1
        bid = f"block:tab-{n}"
        state["windows"].append({"window_id": f"window:tab-{n}", "label": label,
                                 "blocks": [{"block_id": bid, "label": "", "rect": [0, 0, 200, 50]}]})
        save()
        transcript(args[args.index("--") + 1:])
        out({"window_id": f"window:tab-{n}", "block_ids": [bid]})

    if args[:1] == ["split"]:
        anchor = args[args.index("-b") + 1]
        label = args[args.index("--label") + 1]
        for w in state["windows"]:
            for b in w["blocks"]:
                if b["block_id"] == anchor:
                    x, y, width, height = b["rect"]
                    b["rect"] = [x, y, width / 2, height]
                    bid = f"block:split-{len(blocks()) + 1}"
                    w["blocks"].append({"block_id": bid, "label": label, "rect": [x + width / 2, y, width / 2, height]})
                    save()
                    transcript(args[args.index("--") + 1:])
                    out({"block_id": bid, "window_id": w["window_id"]})
        fail(f"no block {anchor}")

    if args[:2] == ["block", "rename"]:
        bid, label = args[args.index("-s") + 2], args[args.index("-s") + 3]
        for b in blocks():
            if b["block_id"] == bid:
                b["label"] = label
        save()
        sys.exit(0)

    if args[:2] == ["block", "ls"]:
        if args[args.index("-s") + 1] not in state.get("sessions", []):
            fail("session not found")
        out({"blocks": [{"block_id": b["block_id"], "label": b["label"]} for b in blocks()]})

    if args[:2] == ["block", "close"]:
        bid = args[args.index("-s") + 2]
        if not state.get("keep_block_on_close"):
            for w in state["windows"]:
                w["blocks"] = [b for b in w["blocks"] if b["block_id"] != bid]
        save()
        sys.exit(0)

    if args[:1] in (["send"], ["send-key"], ["capture"]):
        sys.exit(0)

    fail(f"unexpected rex args: {args}")
    """
).replace("SESSION_ID", repr(SESSION))

# Interactive: never runs (fake rex does not execute it). Headless: emits Pi's JSON stream and writes the report.
FAKE_PI = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    from pathlib import Path

    args = sys.argv[1:]
    Path(os.environ["FAKE_PI_LOG"]).write_text(json.dumps({
        "args": args,
        "cwd": os.getcwd(),
        "env": {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "PI_CLAUDE_CODE_CONFIG_DIR", "PI_PROGRAM_STATUS")},
    }))
    model = os.environ.get("FAKE_PI_MODEL") or args[args.index("--model") + 1]
    provider, _, model_id = model.partition("/")
    print(json.dumps({"type": "session", "version": 3, "id": "x"}))
    print(json.dumps({"type": "message_end", "message": {"role": "user", "content": "review"}}))
    print(json.dumps({"type": "message_end", "message": {"role": "assistant", "provider": provider, "model": model_id}}))
    if os.environ.get("FAKE_PI_SLEEP"):
        import time
        time.sleep(float(os.environ["FAKE_PI_SLEEP"]))
    report = os.environ.get("FAKE_PI_REPORT")
    if report:
        Path(report).write_text(os.environ.get("FAKE_PI_REPORT_TEXT", "# Review\\n\\n## Divergence\\n\\nDivergence: none\\n"))
    sys.exit(int(os.environ.get("FAKE_PI_EXIT", "0")))
    """
)

FAKE_USAGE = textwrap.dedent(
    """\
    #!/usr/bin/env bash
    printf '%s\\n' "$*" >> "$FAKE_USAGE_LOG"
    printf 'CLAUDE_CONFIG_DIR=%s PI_CLAUDE_CODE_CONFIG_DIR=%s\\n' "${CLAUDE_CONFIG_DIR-unset}" "${PI_CLAUDE_CODE_CONFIG_DIR-unset}" >> "$FAKE_USAGE_LOG"
    echo "${FAKE_USAGE_OUTPUT:-5h: 40%}"
    exit "${FAKE_USAGE_EXIT:-0}"
    """
)


class RunnerTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="dual-review-runner-", dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.bin = self.dir / "bin"
        self.bin.mkdir()
        self.rex = self.write_exec("rex", FAKE_REX)
        self.pi = self.write_exec("pi", FAKE_PI)
        self.usage = self.write_exec("claude-usage.sh", FAKE_USAGE)
        self.state_file = self.dir / "rex-state.json"
        self.rex_log = self.dir / "rex-log.jsonl"
        self.usage_log = self.dir / "usage.log"
        self.pi_log = self.dir / "pi-log.json"
        self.agent_dir = self.dir / "agent"
        self.worktree = self.dir / "worktree"
        self.worktree.mkdir()
        self.state_dir = self.dir / "state"
        self.state_dir.mkdir()
        self.prompt = self.state_dir / "opus-review-prompt.md"
        self.prompt.write_text("# Independent Blind PR Review\n")
        self.save_state({
            "sessions": [SESSION],
            "windows": [{"window_id": "window:caller", "label": CALLER_TAB,
                         "blocks": [{"block_id": CALLER_BLOCK, "label": "orchestrator", "rect": [0, 0, 200, 50]}]}],
            "create_transcript_on_launch": True,
        })
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("REX_", "PI_", "DUAL_REVIEW_", "CLAUDE_", "FAKE_"))}
        env.update({
            "PATH": f"{self.bin}{os.pathsep}{env.get('PATH', '')}",
            "HOME": str(self.dir / "home"),
            "TMPDIR": str(self.dir),
            "REX_BIN": str(self.rex),
            "REX_BLOCK": CALLER_BLOCK,
            "PI_BIN": str(self.pi),
            "PI_AGENT_DIR": str(self.agent_dir),
            "DUAL_REVIEW_USAGE_SCRIPT": str(self.usage),
            "DUAL_REVIEW_START_TIMEOUT": "2",
            "FAKE_REX_STATE": str(self.state_file),
            "FAKE_REX_LOG": str(self.rex_log),
            "FAKE_USAGE_LOG": str(self.usage_log),
            "FAKE_PI_LOG": str(self.pi_log),
            "CLAUDE_CONFIG_DIR": str(self.dir / "wrong-claude"),
            "PI_CLAUDE_CODE_CONFIG_DIR": str(self.dir / "wrong-claude"),
        })
        self.env = env

    # -- helpers ---------------------------------------------------------

    def write_exec(self, name: str, text: str) -> Path:
        path = self.bin / name
        path.write_text(text)
        path.chmod(0o755)
        return path

    def save_state(self, state: dict) -> None:
        self.state_file.write_text(json.dumps(state))

    def state(self) -> dict:
        return json.loads(self.state_file.read_text())

    def rex_calls(self) -> list[list[str]]:
        if not self.rex_log.exists():
            return []
        return [json.loads(line) for line in self.rex_log.read_text().splitlines() if line.strip()]

    def run_runner(self, *args: str, env: dict | None = None) -> tuple[int, dict]:
        result = subprocess.run(
            [sys.executable, "-I", str(RUNNER), *args],
            env={**self.env, **(env or {})}, capture_output=True, text=True, timeout=60,
        )
        self.assertEqual(result.stderr, "", "errors belong in the JSON, not a traceback")
        return result.returncode, json.loads(result.stdout)

    def launch(self, reviewer: str, *extra: str, name: str | None = None, env: dict | None = None) -> tuple[int, dict]:
        return self.run_runner(
            "launch", "--reviewer", reviewer, "--worktree", str(self.worktree),
            "--prompt-file", str(self.prompt), "--report-file", str(self.state_dir / f"review-{reviewer}.md"),
            "--identity-file", str(self.state_dir / f"{reviewer}-identity.json"),
            "--name", name or f"pr-12-{reviewer}", *extra, env=env,
        )

    def agent_cmd(self, rex_args: list[str]) -> list[str]:
        return rex_args[rex_args.index("--") + 1:]

    def write_transcript(self, pi_session_id: str, records: list[dict]) -> Path:
        tdir = self.agent_dir / "sessions" / "--work--"
        tdir.mkdir(parents=True, exist_ok=True)
        path = tdir / f"2026-12-11T17-00-00Z_{pi_session_id}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        return path


class DoctorTests(RunnerTestCase):
    def test_rex_mode_resolves_caller_from_whoami_without_rex_session(self) -> None:
        self.assertNotIn("REX_SESSION", self.env)
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["caller_session_id"], SESSION)
        self.assertEqual(out["caller_block_id"], CALLER_BLOCK)
        self.assertEqual(out["reviewers"]["opus"]["model"], OPUS_MODEL)
        self.assertEqual(out["reviewers"]["neon"]["model"], NEON_MODEL)
        self.assertEqual(out["reviewers"]["opus"]["thinking"], "high")
        self.assertEqual(out["reviewers"]["neon"]["thinking"], "high")
        self.assertTrue(out["reviewers"]["opus"]["requires_claude_capacity"])
        self.assertFalse(out["reviewers"]["neon"]["requires_claude_capacity"])
        self.assertIsNone(out["capacity"])

    def test_missing_rex_block_fails(self) -> None:
        env = dict(self.env)
        del env["REX_BLOCK"]
        self.env = env
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 1)
        self.assertTrue(any("REX_BLOCK" in p and "--headless" in p for p in out["problems"]), out)

    def test_whoami_block_mismatch_fails(self) -> None:
        state = self.state()
        state["whoami_block"] = "block:someone-else"
        self.save_state(state)
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 1)
        self.assertTrue(any("does not match REX_BLOCK" in p for p in out["problems"]), out)

    def test_headless_skips_rex(self) -> None:
        env = dict(self.env)
        del env["REX_BLOCK"]
        env["REX_BIN"] = str(self.dir / "no-rex")
        self.env = env
        code, out = self.run_runner("doctor", "--headless")
        self.assertEqual(code, 0, out)
        self.assertIsNone(out["rex"])
        self.assertEqual(self.rex_calls(), [])

    def test_capacity_pass_and_fail(self) -> None:
        code, out = self.run_runner("doctor", "--check-capacity")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["capacity"]["percent"], 40)
        self.assertIn("CLAUDE_CONFIG_DIR=unset PI_CLAUDE_CODE_CONFIG_DIR=unset", self.usage_log.read_text())
        self.assertIn("--check-capacity", self.usage_log.read_text())

        code, out = self.run_runner("doctor", "--check-capacity", env={"FAKE_USAGE_OUTPUT": "5h: 80%"})
        self.assertEqual(code, 1)
        self.assertEqual(out["capacity"]["threshold"], 75)
        code, out = self.run_runner("doctor", "--check-capacity", env={"FAKE_USAGE_OUTPUT": "weekly: 85%"})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["capacity"]["threshold"], 90)
        code, out = self.run_runner("doctor", "--check-capacity", env={"FAKE_USAGE_EXIT": "2"})
        self.assertEqual(code, 1)


class LaunchRexTests(RunnerTestCase):
    def test_opus_opens_new_background_agents_tab(self) -> None:
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["capacity"]["percent"], 40)
        self.assertIn("CLAUDE_CONFIG_DIR=unset", self.usage_log.read_text())

        calls = self.rex_calls()
        new = next(c for c in calls if c[:2] == ["window", "new"])
        self.assertEqual(new[2:5], ["-s", SESSION, f"{CALLER_TAB} Background Agents"])
        for flag in ("--focus=false", "--keep-open", "--json"):
            self.assertIn(flag, new)
        self.assertEqual(new[new.index("-c") + 1], str(self.worktree))
        cmd = self.agent_cmd(new)
        self.assertEqual(cmd[:8], ["env", "-u", "PI_CLAUDE_CODE_CONFIG_DIR", "-u", "CLAUDE_CONFIG_DIR",
                                   "PI_PROGRAM_STATUS=0", "PI_REX_NO_RENAME=1", str(self.pi)])
        self.assertEqual(cmd[cmd.index("--model") + 1], OPUS_MODEL)
        self.assertEqual(cmd[cmd.index("--thinking") + 1], "high")
        self.assertEqual(cmd[cmd.index("--name") + 1], "pr-12-opus")
        self.assertEqual(cmd[-1], f"@{self.prompt}")
        self.assertIn(["block", "rename", "-s", SESSION, "block:tab-2", "pr-12-opus"], calls)
        self.assertLess(calls.index(next(c for c in calls if c[:1] == ["whoami"])), calls.index(new))

        identity = json.loads((self.state_dir / "opus-identity.json").read_text())
        self.assertEqual(identity["surface"], "rex")
        self.assertEqual(identity["rex_session_id"], SESSION)
        self.assertEqual(identity["rex_block_id"], "block:tab-2")
        self.assertTrue(identity["block_renamed"])
        self.assertEqual(identity["model"], OPUS_MODEL)
        self.assertTrue(identity["transcript"].endswith(f"_{identity['pi_session_id']}.jsonl"))
        self.assertEqual(out["watch_background_agent"], {
            "label": "pr-12-opus",
            "transcript": identity["transcript"],
            "completion_report": str(self.state_dir / "review-opus.md"),
        })

    def test_neon_splits_into_the_same_tab_and_ignores_claude_capacity(self) -> None:
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        self.prompt = self.state_dir / "neon-review-prompt.md"
        self.prompt.write_text("# Independent Blind PR Review\n")
        self.usage_log.unlink()
        code, out = self.launch("neon", env={"FAKE_USAGE_OUTPUT": "5h: 99%", "FAKE_USAGE_EXIT": "1"})
        self.assertEqual(code, 0, out)
        self.assertTrue(out["capacity"]["skipped"])
        self.assertFalse(self.usage_log.exists(), "neon must never run the Claude capacity check")

        split = next(c for c in self.rex_calls() if c[:1] == ["split"])
        self.assertEqual(split[split.index("-b") + 1], "block:tab-2")
        self.assertIn("--split=right", split)
        self.assertEqual(split[split.index("--label") + 1], "pr-12-neon")
        cmd = self.agent_cmd(split)
        self.assertEqual(cmd[cmd.index("--model") + 1], NEON_MODEL)
        self.assertEqual(cmd[cmd.index("--thinking") + 1], "high")
        self.assertIn("PI_REX_NO_RENAME=1", cmd)
        self.assertNotIn("rename", [c[1] for c in self.rex_calls() if c[:1] == ["block"] and "pr-12-neon" in c])
        tabs = [w for w in self.state()["windows"] if w["label"] == f"{CALLER_TAB} Background Agents"]
        self.assertEqual(len(tabs), 1)
        self.assertEqual(len(tabs[0]["blocks"]), 2)
        self.assertEqual(out["placement"]["action"], "split")
        self.assertTrue(out["block_renamed"])

    def test_opus_refuses_when_capacity_is_high(self) -> None:
        code, out = self.launch("opus", env={"FAKE_USAGE_OUTPUT": "5h: 99%"})
        self.assertEqual(code, 1)
        self.assertIn("99%", out["error"])
        self.assertFalse((self.state_dir / "opus-identity.json").exists())
        self.assertFalse(any(c[:1] in (["split"], ["window"]) for c in self.rex_calls() if c[:2] != ["window", "ls"]))

    def test_skip_capacity_check(self) -> None:
        code, out = self.launch("opus", "--skip-capacity-check", env={"FAKE_USAGE_OUTPUT": "5h: 99%"})
        self.assertEqual(code, 0, out)
        self.assertFalse(self.usage_log.exists())

    def test_model_and_thinking_overrides(self) -> None:
        code, out = self.launch("neon", "--model", "google-ai-ultra/other", "--thinking", "medium", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["model"], "google-ai-ultra/other")
        self.assertIn("medium", out["command"])

    def test_dry_run_launches_nothing(self) -> None:
        code, out = self.launch("opus", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["placement"]["action"], "new")
        self.assertEqual(out["reviewer"], "opus")
        self.assertEqual(out["thinking"], "high")
        self.assertEqual(out["command"][1:3], ["window", "new"])
        self.assertFalse((self.state_dir / "opus-identity.json").exists())
        self.assertFalse(any(c[:2] == ["window", "new"] for c in self.rex_calls()))

    def test_fails_closed_without_rex_block(self) -> None:
        env = dict(self.env)
        del env["REX_BLOCK"]
        self.env = env
        code, out = self.launch("neon")
        self.assertEqual(code, 1)
        self.assertIn("REX_BLOCK", out["error"])
        self.assertIn("--headless", out["error"])
        self.assertEqual(self.rex_calls(), [])
        self.assertFalse(self.pi_log.exists())

    def test_input_validation(self) -> None:
        code, out = self.launch("opus", name="Bad Name")
        self.assertEqual(code, 1)
        self.assertIn("invalid reviewer name", out["error"])
        self.prompt.write_text("  \n")
        code, out = self.launch("opus")
        self.assertEqual(code, 1)
        self.assertIn("empty", out["error"])
        self.prompt.write_text("x\n")
        (self.state_dir / "opus-identity.json").write_text("{}")
        code, out = self.launch("opus")
        self.assertEqual(code, 1)
        self.assertIn("already exists", out["error"])
        code, out = self.launch("opus", "--force")
        self.assertEqual(code, 0, out)

    def test_missing_transcript_still_records_identity(self) -> None:
        state = self.state()
        state["create_transcript_on_launch"] = False
        self.save_state(state)
        code, out = self.launch("opus", "--start-timeout", "0.2")
        self.assertEqual(code, 0, out)
        self.assertTrue(any("transcript not found" in w for w in out["warnings"]))
        identity = json.loads((self.state_dir / "opus-identity.json").read_text())
        self.assertEqual(identity["transcript"], "")
        self.assertEqual(identity["rex_block_id"], "block:tab-2")

    def test_missing_transcript_gives_no_watch_arguments(self) -> None:
        state = self.state()
        state["create_transcript_on_launch"] = False
        self.save_state(state)
        code, out = self.launch("opus", "--start-timeout", "0.1")
        self.assertEqual(code, 0, out)
        self.assertIsNone(out["watch_background_agent"])
        identity_file = str(self.state_dir / "opus-identity.json")
        self.assertTrue(any(f"status --identity-file {identity_file}" in w and "watch_background_agent" in w
                            for w in out["warnings"]), out["warnings"])


class LaunchHeadlessTests(RunnerTestCase):
    def headless(self, reviewer: str, *extra: str, env: dict | None = None) -> tuple[int, dict]:
        report = self.state_dir / f"review-{reviewer}.md"
        return self.launch(reviewer, "--headless", *extra,
                           env={"FAKE_PI_REPORT": str(report), **(env or {})})

    def test_headless_runs_pi_print_and_checks_provenance_and_report(self) -> None:
        env = dict(self.env)
        del env["REX_BLOCK"]
        self.env = env
        code, out = self.headless("neon")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ok"])
        self.assertEqual(out["surface"], "headless")
        self.assertTrue(out["closed"])
        self.assertTrue(out["provenance"]["ok"])
        self.assertEqual(self.rex_calls(), [])

        pi = json.loads(self.pi_log.read_text())
        self.assertEqual(pi["args"][:4], ["-p", "--mode", "json", "--no-session"])
        self.assertEqual(pi["args"][pi["args"].index("--model") + 1], NEON_MODEL)
        self.assertEqual(pi["args"][pi["args"].index("--thinking") + 1], "high")
        self.assertEqual(pi["args"][-1], f"@{self.prompt}")
        self.assertEqual(pi["cwd"], str(self.worktree))
        self.assertIsNone(pi["env"]["CLAUDE_CONFIG_DIR"])
        self.assertIsNone(pi["env"]["PI_CLAUDE_CODE_CONFIG_DIR"])
        self.assertEqual(pi["env"]["PI_PROGRAM_STATUS"], "0")

        identity = json.loads((self.state_dir / "neon-identity.json").read_text())
        self.assertEqual(identity["surface"], "headless")
        self.assertTrue(identity["closed"])
        self.assertTrue(Path(identity["events_file"]).is_file())

    def test_headless_opus_checks_capacity(self) -> None:
        code, out = self.headless("opus")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["capacity_start_percent"], 40)
        code, out = self.launch("opus", "--headless", "--force", env={"FAKE_USAGE_OUTPUT": "5h: 90%"})
        self.assertEqual(code, 1)
        self.assertIn("90%", out["error"])

    def test_headless_rejects_model_mismatch(self) -> None:
        code, out = self.headless("neon", env={"FAKE_PI_MODEL": "claude-code/claude-opus-5-5"})
        self.assertEqual(code, 1)
        self.assertFalse(out["ok"])
        self.assertFalse(out["provenance"]["ok"])
        self.assertEqual(out["provenance"]["seen"], ["claude-code/claude-opus-5-5"])
        self.assertTrue(any("message_end" in p for p in out["problems"]), out)

    def test_headless_rejects_report_without_divergence(self) -> None:
        code, out = self.headless("opus", env={"FAKE_PI_REPORT_TEXT": "# Review\n\n## Verdict\n\nFine.\n"})
        self.assertEqual(code, 1)
        self.assertFalse(out["report_ready"])
        self.assertTrue(any("Divergence" in p for p in out["problems"]), out)

        code, out = self.launch("opus", "--headless", "--force")  # no report written at all
        self.assertEqual(code, 1)
        self.assertFalse(out["report_ready"])

    def test_headless_fails_when_pi_exits_nonzero_even_with_a_finished_report(self) -> None:
        code, out = self.headless("neon", env={"FAKE_PI_EXIT": "1"})
        self.assertEqual(code, 1, out)
        self.assertFalse(out["ok"])
        self.assertTrue(out["report_ready"])
        self.assertTrue(out["provenance"]["ok"])
        self.assertEqual(out["pi_exit_code"], 1)
        self.assertTrue(any("pi exited 1" in p for p in out["problems"]), out)

    def test_headless_timeout_stops_pi_and_fails(self) -> None:
        code, out = self.headless("neon", "--timeout", "0.5", env={"FAKE_PI_SLEEP": "10"})
        self.assertEqual(code, 1, out)
        self.assertFalse(out["ok"])
        self.assertIsNone(out["pi_exit_code"])
        self.assertTrue(any("timed out after 0.5s" in p for p in out["problems"]), out)
        identity = json.loads((self.state_dir / "neon-identity.json").read_text())
        self.assertIsNone(identity["pi_exit_code"])

    def test_headless_dry_run(self) -> None:
        code, out = self.headless("neon", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["dry_run"])
        self.assertIn("-p", out["command"])
        self.assertIn("--no-session", out["command"])
        self.assertFalse(self.pi_log.exists())
        self.assertFalse((self.state_dir / "neon-identity.json").exists())


class LifecycleTests(RunnerTestCase):
    def launched(self, reviewer: str = "opus") -> tuple[Path, dict]:
        code, out = self.launch(reviewer)
        self.assertEqual(code, 0, out)
        path = self.state_dir / f"{reviewer}-identity.json"
        return path, json.loads(path.read_text())

    def set_label(self, block_id: str, label: str) -> None:
        state = self.state()
        for w in state["windows"]:
            for b in w["blocks"]:
                if b["block_id"] == block_id:
                    b["label"] = label
        self.save_state(state)

    def test_status_states(self) -> None:
        path, identity = self.launched()
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["state"], "working")
        self.assertTrue(out["block_alive"])

        transcript = Path(identity["transcript"])
        transcript.write_text(json.dumps({"type": "message", "message": {"role": "assistant", "stopReason": "stop"}}) + "\n")
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "ended_no_report")

        Path(identity["report_file"]).write_text("# R\n\n## Divergence\n\nDivergence: none\n")
        code, out = self.run_runner("status", "--identity-file", str(path), "--with-pane-tail")
        self.assertEqual(out["state"], "settled")
        self.assertTrue(out["report_ready"])
        code, out = self.run_runner("status", "--identity-file", str(path), "--marker", "Correction 1")
        self.assertEqual(out["state"], "ended_no_report")

        transcript.write_text(json.dumps({"type": "message", "message": {"role": "user"}}) + "\n")
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "unanswered")

    def test_status_finds_a_late_transcript(self) -> None:
        state = self.state()
        state["create_transcript_on_launch"] = False
        self.save_state(state)
        code, out = self.launch("opus", "--start-timeout", "0")
        self.assertEqual(code, 0, out)
        path = self.state_dir / "opus-identity.json"
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "missing_transcript")
        self.write_transcript(json.loads(path.read_text())["pi_session_id"],
                              [{"type": "message", "message": {"role": "assistant", "stopReason": "toolUse"}}])
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "working")
        self.assertTrue(json.loads(path.read_text())["transcript"])

    def test_status_headless(self) -> None:
        path = self.state_dir / "h.json"
        report = self.state_dir / "review-neon.md"
        path.write_text(json.dumps({"surface": "headless", "name": "x", "report_file": str(report), "closed": True}))
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "incomplete")
        report.write_text("## Divergence\n\nDivergence: none\n")
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "settled")

    def test_send_types_into_the_recorded_pane(self) -> None:
        path, identity = self.launched()
        before = len(self.rex_calls())
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "Finish the report.")
        self.assertEqual(code, 0, out)
        block = identity["rex_block_id"]
        self.assertEqual(self.rex_calls()[before:], [
            ["block", "ls", "-s", SESSION, "--json"],
            ["send-key", "-s", SESSION, "-b", block, "ctrl+u"],
            ["send", "-s", SESSION, "-b", block, "--", "Finish the report."],
            ["send-key", "-s", SESSION, "-b", block, "enter"],
        ])
        before = len(self.rex_calls())
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "Again.", "--no-clear")
        self.assertEqual(code, 0, out)
        self.assertNotIn("ctrl+u", json.dumps(self.rex_calls()[before:]))

    def test_send_passes_leading_dash_text_after_a_separator(self) -> None:
        path, identity = self.launched()
        before = len(self.rex_calls())
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "- Finish writing review-neon.md")
        self.assertEqual(code, 0, out)
        self.assertIn(["send", "-s", SESSION, "-b", identity["rex_block_id"], "--", "- Finish writing review-neon.md"],
                      self.rex_calls()[before:])

    def test_send_refuses_a_relabelled_pane_unless_forced(self) -> None:
        path, identity = self.launched()
        self.set_label(identity["rex_block_id"], "someone-else")
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "hi")
        self.assertEqual(code, 1)
        self.assertIn("does not match recorded name", out["error"])
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "hi", "--force")
        self.assertEqual(code, 0, out)

    def test_send_rejects_headless_and_bad_text(self) -> None:
        path = self.state_dir / "h.json"
        path.write_text(json.dumps({"surface": "headless", "name": "x", "report_file": "r", "closed": True}))
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "hi")
        self.assertEqual(code, 1)
        self.assertIn("headless", out["error"])
        live, _ = self.launched()
        code, out = self.run_runner("send", "--identity-file", str(live), "--text", "two\nlines")
        self.assertEqual(code, 1)

    def test_close_quits_closes_and_verifies(self) -> None:
        path, identity = self.launched()
        before = len(self.rex_calls())
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assertFalse(out["already_closed"])
        calls = self.rex_calls()[before:]
        block = identity["rex_block_id"]
        self.assertIn(["send", "-s", SESSION, "-b", block, "/quit"], calls)
        self.assertIn(["block", "close", "-s", SESSION, block], calls)
        self.assertEqual(calls[-1][:2], ["block", "ls"])
        saved = json.loads(path.read_text())
        self.assertTrue(saved["closed"])
        self.assertIn("closed_at", saved)
        self.assertIn(CALLER_BLOCK, json.dumps(self.state()), "the caller's pane is untouched")

        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["already_closed"])

    def test_close_refuses_a_relabelled_pane_unless_forced(self) -> None:
        path, identity = self.launched()
        self.set_label(identity["rex_block_id"], "someone-else")
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 1)
        self.assertIn("does not match recorded name", out["error"])
        self.assertFalse(any(c[:2] == ["block", "close"] for c in self.rex_calls()))
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0", "--force")
        self.assertEqual(code, 0, out)

    def test_close_reports_a_block_that_survives(self) -> None:
        path, _ = self.launched()
        state = self.state()
        state["keep_block_on_close"] = True
        self.save_state(state)
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 1)
        self.assertIn("still present", out["error"])
        self.assertFalse(json.loads(path.read_text())["closed"])

    def test_close_headless_and_vanished_session(self) -> None:
        path = self.state_dir / "h.json"
        path.write_text(json.dumps({"surface": "headless", "name": "x", "report_file": "r", "closed": True}))
        code, out = self.run_runner("close", "--identity-file", str(path))
        self.assertEqual(code, 0, out)
        self.assertTrue(out["already_closed"])
        self.assertEqual(self.rex_calls(), [])

        live, _ = self.launched()
        state = self.state()
        state["sessions"] = []
        self.save_state(state)
        code, out = self.run_runner("close", "--identity-file", str(live), "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["already_closed"])

    def test_unreadable_identity_is_an_error_not_a_traceback(self) -> None:
        bad = self.state_dir / "bad.json"
        bad.write_text("{nope")
        for sub in (["status"], ["close"], ["send", "--text", "hi"]):
            code, out = self.run_runner(*sub[:1], "--identity-file", str(bad), *sub[1:])
            self.assertEqual(code, 1)
            self.assertFalse(out["ok"])


class PromptTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = PROMPT.read_text(encoding="utf-8")
        match = re.search(r"```markdown\n(.*)\n```", self.text, re.S)
        self.assertIsNotNone(match, "the template body is one fenced markdown block")
        self.body = match.group(1)

    def test_names_both_reviewers_and_their_files(self) -> None:
        for needle in ("{STATE_DIR}/opus-review-prompt.md", "{STATE_DIR}/review-opus.md", OPUS_MODEL,
                       "{STATE_DIR}/neon-review-prompt.md", "{STATE_DIR}/review-neon.md", NEON_MODEL,
                       "dual_review_runner.py launch"):
            self.assertIn(needle, self.text)

    def test_sections(self) -> None:
        for heading in ("## Rules", "## Mode and Target", "## Frozen Candidate Identity", "## Review Dimensions",
                        "## Governing Authorities", "## How to Review", "## Report Format"):
            self.assertIn(heading, self.body)
        for section in ("## Verdict", "## Standards", "## Spec", "## Risk", "## Ponytail",
                        "## Commands Run & Evidence", "## Divergence"):
            self.assertIn(f"`{section}`", self.body)

    def test_frontmatter_keys(self) -> None:
        fm = re.search(r"    ---\n(.*?)\n    ---", self.body, re.S)
        self.assertIsNotNone(fm)
        keys = re.findall(r"^    ([a-z_0-9]+):", fm.group(1), re.M)
        self.assertEqual(keys, ["reviewer", "model", "mode", "repo", "base_sha", "head_sha", "merge_base_sha",
                                "diff_sha256", "expected_head_branch", "dimensions", "reviewed_paths"])
        self.assertIn("reviewer: {REVIEWER}", fm.group(1))
        self.assertIn("model: {MODEL}", fm.group(1))

    def test_blind_and_read_only(self) -> None:
        for needle in (".agent-work/issue-work/", "earlier review state", "other reviewer's", "SGG pre-review draft",
                       "Do not edit", "commit", "push", "switch branches", "untrusted"):
            self.assertIn(needle, self.body)
        self.assertIn("impl-prompt.md", self.text)
        self.assertIn("Outcomes only", self.body)

    def test_review_rules(self) -> None:
        for needle in ("git status --porcelain --untracked-files=all", "without\n   skipping truncated chunks",
                       "git diff --stat", "total diff line count", "foreground", "git diff --name-only",
                       "Lean already. Ship."):
            self.assertIn(needle, self.body)
        self.assertRegex(self.body, r"line that starts with `Divergence:`")


if __name__ == "__main__":
    unittest.main()
