#!/usr/bin/env python3
"""Tests for pr-self-review's dual_review_runner.py and its blind review prompt.

Fake `rex`, `pi`, `agy` and `claude-usage.sh` binaries in a throwaway directory
stand in for the live Rex server, Pi, the Antigravity CLI and the Claude plan, so
nothing touches real Rex, the network or the real `$HOME`. The caller pane has
only `REX_BLOCK`, as Rex 0.1.0-preview.23+ sets it (no `REX_SESSION`).

Reviewers come from an agent config named by `AGENT_CONFIG_PATH`. The Pi tests use
one where both reviewers are Pi on Rex (the shape before `neon` moved to `agy`), so
the Pi surfaces stay covered; the `agy` tests use the repository's own config, with `neon` pinned to
`headless` where they test the unattended route.

Run: python3 tests/test-dual-review-runner.py
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import argparse
import contextlib
import importlib.util
import io
import textwrap
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
SKILL = REPO_ROOT / "dot-agents" / "skills" / "pr-self-review"
RUNNER = SKILL / "scripts" / "dual_review_runner.py"
PROMPT = SKILL / "references" / "blind-review-prompt.md"

SESSION = "session:caller"
CALLER_BLOCK = "block:caller"
CALLER_TAB = "Dual Review"
OPUS_MODEL = "claude-code/claude-opus-5-5"
NEON_MODEL = "google-ai-ultra/gemini-4-neon"
AGY_NEON_MODEL = "gemini-4-neon-high"
REPO_CONFIG = REPO_ROOT / "dot-agents" / "agent-config.json"
CONVERSATION = "11111111-2222-3333-4444-555555555555"


def safe_path_dirs(path: str) -> list[str]:
    """PATH entries with no `agy` in them, so no test can ever run the real Antigravity CLI.

    The runner looks for agy at AGY_BIN, then PATH, then ~/.local/bin/agy. Every test sets AGY_BIN to the fake
    (or to an explicit missing path), HOME is a throwaway directory, and this drops any real agy from PATH.
    """
    return [d for d in path.split(os.pathsep) if d and not (Path(d) / "agy").exists()]


def pi_config() -> dict:
    """The repository config with both reviewers as Pi on Rex, to keep the Pi paths under test."""
    config = json.loads(REPO_CONFIG.read_text(encoding="utf-8"))
    config["roles"]["reviewers"] = {
        "opus": {"harness": "pi", "surface": "rex", "model": OPUS_MODEL, "thinking": "high",
                 "model_match": "claude-opus", "requires_claude_capacity": True},
        "neon": {"harness": "pi", "surface": "rex", "model": NEON_MODEL, "thinking": "high",
                 "model_match": "gemini-4-neon", "requires_claude_capacity": False},
    }
    return config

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
    with open(os.environ["FAKE_REX_SERVER_LOG"], "a", encoding="utf-8") as fh:
        fh.write(json.dumps(os.environ.get("REX_SERVER")) + "\\n")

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
        if state.get("exec_on_launch") and "sh" in cmd:  # agy on Rex: run it as the pane would
            import subprocess
            subprocess.run(cmd, cwd=args[args.index("-c") + 1], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
        if not state.get("create_transcript_on_launch") or "--session-id" not in cmd:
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
        "env": {k: os.environ.get(k) for k in ("CLAUDE_CONFIG_DIR", "PI_CLAUDE_CODE_CONFIG_DIR", "PI_PROGRAM_STATUS",
                                              "AGENT_HOOKS_DISABLE")},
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

# `agy usage` prints quota rows; `agy -p` prints stream-json, writes the Antigravity transcript and the report.
FAKE_AGY = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys, time
    from pathlib import Path

    args = sys.argv[1:]
    if args[:1] == ["usage"]:
        if os.environ.get("FAKE_AGY_USAGE_EXIT"):
            print("offline", file=sys.stderr)
            sys.exit(int(os.environ["FAKE_AGY_USAGE_EXIT"]))
        print(os.environ.get("FAKE_AGY_USAGE", "Gemini Models\\tWeekly Limit Remaining\\t98%\\t2026-12-23T20:34:02Z\\n"
                             "Gemini Models\\tFive Hour Limit Remaining\\t95%\\t2026-12-17T01:05:02Z\\n"
                             "Claude and GPT models\\tWeekly Limit Remaining\\t50%\\t2026-12-18T17:22:28Z"))
        sys.exit(0)

    Path(os.environ["FAKE_AGY_LOG"]).write_text(json.dumps({
        "args": args,
        "cwd": os.getcwd(),
        "env": {k: os.environ.get(k) for k in ("AGENT_HOOKS_DISABLE", "PI_REX_NO_RENAME", "AGY_CLI_OSC7501", "AGY_CLI_OSC94",
                                                    "ANTIGRAVITY_APP_DATA_DIR")},
    }))
    if "-i" in args:
        import uuid
        prompt = args[args.index("-i") + 1]
        model = os.environ.get("FAKE_AGY_MODEL") or args[args.index("--model") + 1]
        logs = Path(os.environ["ANTIGRAVITY_APP_DATA_DIR"]) / "brain" / str(uuid.uuid4()) / ".system_generated" / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        steps = [{"step_index": 0, "type": "USER_INPUT", "content": prompt},
                 {"step_index": 1, "type": "PLANNER_RESPONSE", "model": model,
                  "tool_calls": [{"name": "view_file", "args": {}}]}]
        (logs / "transcript_full.jsonl").write_text("".join(json.dumps(s) + "\\n" for s in steps))
        # transcript.jsonl truncates long fields, as the real CLI does
        short = [dict(steps[0], content=prompt[:10], truncated_fields=["content"]), steps[1]]
        (logs / "transcript.jsonl").write_text("".join(json.dumps(s) + "\\n" for s in short))
        sys.exit(0)
    cid = os.environ.get("FAKE_AGY_CONVERSATION", "CONVERSATION")
    model = os.environ.get("FAKE_AGY_MODEL") or args[args.index("--model") + 1]
    print(json.dumps({"event": "init", "conversation_id": cid, "init": {"cwd": os.getcwd()}}))
    print("not json")
    if not os.environ.get("FAKE_AGY_NO_TRANSCRIPT"):
        tdir = Path(os.environ["ANTIGRAVITY_APP_DATA_DIR"]) / "brain" / cid / ".system_generated" / "logs"
        tdir.mkdir(parents=True, exist_ok=True)
        steps = [{"step_index": 0, "source": "USER", "type": "USER_INPUT"}]
        if not os.environ.get("FAKE_AGY_NO_PLANNER"):
            steps.append({"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "model": model})
        (tdir / "transcript.jsonl").write_text("".join(json.dumps(s) + "\\n" for s in steps))
    if os.environ.get("FAKE_AGY_SLEEP"):
        time.sleep(float(os.environ["FAKE_AGY_SLEEP"]))
    report = os.environ.get("FAKE_AGY_REPORT")
    if report:
        Path(report).write_text(os.environ.get("FAKE_AGY_REPORT_TEXT", "# Review\\n\\n## Divergence\\n\\nDivergence: none\\n"))
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    if not os.environ.get("FAKE_AGY_NO_RESULT"):
        print(json.dumps({"event": "result", "result": {
            "conversation_id": cid, "status": os.environ.get("FAKE_AGY_STATUS", "SUCCESS"), "response": "done",
            "duration_seconds": 3.5, "num_turns": 4, "usage": usage}}))
    sys.exit(int(os.environ.get("FAKE_AGY_EXIT", "0")))
    """
).replace("CONVERSATION", CONVERSATION)

# `ps -ww -o ppid=,args= -p PID`, as terminal_host.ps_process runs it: every process's parent is
# PID 1 and its command line is a Rex server listening on FAKE_PS_LISTEN, or launchd when that is
# unset. Keeps discovery from ever reading the real process tree (tests may run inside a custom Rex host).
FAKE_PS = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os, sys
    with open(os.environ["FAKE_PS_LOG"], "a", encoding="utf-8") as fh:
        fh.write(" ".join(sys.argv[1:]) + "\\n")
    listen = os.environ.get("FAKE_PS_LISTEN", "")
    print("    1 rex server run --listen " + listen if listen else "    1 /sbin/launchd")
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
        self.agy = self.write_exec("agy", FAKE_AGY)
        self.write_exec("ps", FAKE_PS)
        self.ps_log = self.dir / "ps-log.txt"
        self.rex_server_log = self.dir / "rex-server-log.jsonl"
        self.agy_log = self.dir / "agy-log.json"
        self.app_data = self.dir / "antigravity-cli"
        self.config_file = self.dir / "agent-config.json"
        self.config_file.write_text(json.dumps(pi_config()))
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
               if not k.startswith(("REX_", "PI_", "DUAL_REVIEW_", "CLAUDE_", "FAKE_", "AGY_", "AGENT_",
                                    "ANTIGRAVITY_"))}
        env.update({
            "PATH": os.pathsep.join([str(self.bin), *safe_path_dirs(env.get("PATH", ""))]),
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
            "FAKE_REX_SERVER_LOG": str(self.rex_server_log),
            "FAKE_PS_LOG": str(self.ps_log),
            "FAKE_USAGE_LOG": str(self.usage_log),
            "FAKE_PI_LOG": str(self.pi_log),
            "AGY_BIN": str(self.agy),
            "FAKE_AGY_LOG": str(self.agy_log),
            "ANTIGRAVITY_APP_DATA_DIR": str(self.app_data),
            "AGENT_CONFIG_PATH": str(self.config_file),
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

    def rex_servers(self) -> list[str | None]:
        """REX_SERVER as each fake rex call saw it, in call order."""
        if not self.rex_server_log.exists():
            return []
        return [json.loads(line) for line in self.rex_server_log.read_text().splitlines() if line.strip()]

    def ps_calls(self) -> list[str]:
        return self.ps_log.read_text().splitlines() if self.ps_log.exists() else []

    def run_runner(self, *args: str, env: dict | None = None) -> tuple[int, dict]:
        run_env = {**self.env, **(env or {})}
        # Never let a test reach the real agy: AGY_BIN must name the fake or a path under this test's directory.
        self.assertTrue(run_env.get("AGY_BIN", "").startswith(str(self.dir)), "AGY_BIN must be a test path")
        self.assertTrue(run_env["HOME"].startswith(str(self.dir)))
        self.assertFalse(any((Path(d) / "agy").exists() for d in run_env["PATH"].split(os.pathsep)
                             if d and d != str(self.bin)), "a real agy is on the test PATH")
        result = subprocess.run(
            [sys.executable, "-I", str(RUNNER), *args],
            env=run_env, capture_output=True, text=True, timeout=60,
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
        self.assertEqual(cmd[:9], ["env", "-u", "PI_CLAUDE_CODE_CONFIG_DIR", "-u", "CLAUDE_CONFIG_DIR",
                                   "PI_PROGRAM_STATUS=0", "AGENT_HOOKS_DISABLE=1", "PI_REX_NO_RENAME=1", str(self.pi)])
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
        self.assertEqual(pi["env"]["AGENT_HOOKS_DISABLE"], "1")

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


class RexServerDiscoveryTests(RunnerTestCase):
    """A custom Rex server (`rex server run --listen ...`) leaves REX_SERVER unset in its panes.

    The runner finds the endpoint from the enclosing `rex server run` (a fake `ps` here), hands it to every
    rex call through REX_SERVER (never `-S`), records it in the identity file, and reuses it later.
    """

    ENDPOINT = "unix:///tmp/custom rex/server.sock"

    def setUp(self) -> None:
        super().setUp()
        self.assertNotIn("REX_SERVER", self.env)
        self.env["FAKE_PS_LISTEN"] = self.ENDPOINT

    def assert_all_rex_calls_used(self, server: str | None) -> None:
        servers = self.rex_servers()
        self.assertTrue(servers, "rex was called")
        self.assertEqual(set(servers), {server})
        self.assertFalse(any("-S" in c for c in self.rex_calls()), "the endpoint never goes through -S")

    def test_doctor_discovers_and_reports_the_server(self) -> None:
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["rex_server"], self.ENDPOINT)
        self.assertEqual(out["caller_session_id"], SESSION)
        self.assert_all_rex_calls_used(self.ENDPOINT)
        self.assertTrue(self.ps_calls())

    def test_existing_rex_server_is_kept_without_discovery(self) -> None:
        code, out = self.run_runner("doctor", env={"REX_SERVER": "unix:///set/by/rex.sock"})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["rex_server"], "unix:///set/by/rex.sock")
        self.assert_all_rex_calls_used("unix:///set/by/rex.sock")
        self.assertEqual(self.ps_calls(), [], "no process walk when REX_SERVER is set")

    def test_no_server_ancestor_leaves_rex_server_unset(self) -> None:
        env = dict(self.env)
        del env["FAKE_PS_LISTEN"]
        self.env = env
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 0, out)
        self.assertIsNone(out["rex_server"])
        self.assert_all_rex_calls_used(None)

    def test_pi_launch_status_send_close_carry_the_server(self) -> None:
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        path = self.state_dir / "opus-identity.json"
        identity = json.loads(path.read_text())
        self.assertEqual(identity["rex_server"], self.ENDPOINT)
        self.assert_all_rex_calls_used(self.ENDPOINT)

        # Later commands reuse the recorded endpoint, even where discovery would now find nothing.
        env = dict(self.env)
        del env["FAKE_PS_LISTEN"]
        self.env = env
        self.rex_server_log.unlink()
        for args in (["status", "--with-pane-tail"], ["send", "--text", "Finish."], ["close", "--quit-wait", "0"]):
            with self.subTest(command=args[0]):
                code, out = self.run_runner(args[0], "--identity-file", str(path), *args[1:])
                self.assertEqual(code, 0, out)
        self.assert_all_rex_calls_used(self.ENDPOINT)

    def test_identity_without_rex_server_still_works(self) -> None:
        env = dict(self.env)
        del env["FAKE_PS_LISTEN"]
        self.env = env
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        path = self.state_dir / "opus-identity.json"
        self.assertNotIn("rex_server", json.loads(path.read_text()))
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assert_all_rex_calls_used(None)

    def test_legacy_identity_without_rex_server(self) -> None:
        """An identity file from before `rex_server` was recorded: each command resolves the server once."""
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        path = self.state_dir / "opus-identity.json"
        identity = json.loads(path.read_text())
        del identity["rex_server"]
        path.write_text(json.dumps(identity))
        for args in (["status", "--with-pane-tail"], ["send", "--text", "Finish."], ["close", "--quit-wait", "0"]):
            with self.subTest(command=args[0]):
                self.rex_server_log.unlink(missing_ok=True)
                self.ps_log.unlink(missing_ok=True)
                code, out = self.run_runner(args[0], "--identity-file", str(path), *args[1:])
                self.assertEqual(code, 0, out)
                self.assertGreater(len(self.rex_servers()), 1, "the command makes several rex calls")
                self.assert_all_rex_calls_used(self.ENDPOINT)
                self.assertEqual(len(self.ps_calls()), 1, "the server is resolved once, not per rex call")

    def test_default_server_walks_ps_at_most_once_per_command(self) -> None:
        """No custom `--listen` ancestor: the server resolves to None once, and rex calls never walk ps again."""
        env = dict(self.env)
        del env["FAKE_PS_LISTEN"]
        self.env = env
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        self.assertLessEqual(len(self.ps_calls()), 1, "launch resolves the server once")
        path = self.state_dir / "opus-identity.json"
        self.assertNotIn("rex_server", json.loads(path.read_text()))
        for args in (["send", "--text", "Finish."], ["status", "--with-pane-tail"], ["close", "--quit-wait", "0"]):
            with self.subTest(command=args[0]):
                self.ps_log.unlink(missing_ok=True)
                self.rex_server_log.unlink(missing_ok=True)
                code, out = self.run_runner(args[0], "--identity-file", str(path), *args[1:])
                self.assertEqual(code, 0, out)
                self.assertGreater(len(self.rex_servers()), 1, "the command makes several rex calls")
                self.assert_all_rex_calls_used(None)
                self.assertLessEqual(len(self.ps_calls()), 1, "ps is walked at most once, not per rex call")

    def test_agy_rex_launch_records_and_reuses_the_server(self) -> None:
        config = json.loads(REPO_CONFIG.read_text())
        config["roles"]["reviewers"]["neon"]["surface"] = "rex"
        self.config_file.write_text(json.dumps(config))
        state = self.state()
        state["exec_on_launch"] = True
        self.save_state(state)
        report = self.state_dir / "review-neon.md"
        self.prompt.write_text(f"# Independent Blind PR Review\n\n- **Report (write ONLY this file):** `{report}`\n")
        code, out = self.launch("neon", env={"FAKE_AGY_REPORT": str(report)})
        self.assertEqual(code, 0, out)
        path = self.state_dir / "neon-identity.json"
        self.assertEqual(json.loads(path.read_text())["rex_server"], self.ENDPOINT)
        self.rex_server_log.unlink()
        env = dict(self.env)
        del env["FAKE_PS_LISTEN"]
        self.env = env
        code, out = self.run_runner("close", "--identity-file", str(path), "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assert_all_rex_calls_used(self.ENDPOINT)


class ConfigTests(RunnerTestCase):
    def test_reviewers_and_choices_come_from_agent_config_path(self) -> None:
        config = pi_config()
        config["roles"]["reviewers"]["extra"] = dict(config["roles"]["reviewers"]["neon"], model="x/extra-model")
        self.config_file.write_text(json.dumps(config))
        code, out = self.run_runner("doctor", "--headless")
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(out["reviewers"]), ["extra", "neon", "opus"])
        self.assertEqual(out["config"], str(self.config_file))
        code, out = self.launch("extra", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["model"], "x/extra-model")

    def test_unknown_reviewer_is_rejected_by_the_parser(self) -> None:
        result = subprocess.run(
            [sys.executable, "-I", str(RUNNER), "launch", "--reviewer", "ghost", "--worktree", "w",
             "--prompt-file", "p", "--report-file", "r", "--identity-file", "i", "--name", "n"],
            env=self.env, capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 2)
        self.assertIn("invalid choice", result.stderr)

    def test_missing_or_malformed_config_fails_closed(self) -> None:
        cases = {
            "missing": None,
            "not json": "{nope",
            "no reviewers": json.dumps({**pi_config(), "roles": {**pi_config()["roles"], "reviewers": {}}}),
            "bad harness": json.dumps({**pi_config(), "roles": {**pi_config()["roles"], "reviewers": {
                "neon": {**pi_config()["roles"]["reviewers"]["neon"], "harness": "nope"}}}}),
        }
        for label, text in cases.items():
            with self.subTest(case=label):
                path = self.dir / f"config-{label.replace(' ', '-')}.json"
                if text is not None:
                    path.write_text(text)
                env = {"AGENT_CONFIG_PATH": str(path)}
                code, out = self.run_runner("doctor", "--headless", env=env)
                self.assertEqual(code, 1, out)
                self.assertFalse(out["ok"])
                self.assertIn("agent config", out["error"])
                code, out = self.launch("neon", "--dry-run", env=env)
                self.assertEqual(code, 1, out)
                self.assertIn("agent config", out["error"])
        self.assertFalse(self.pi_log.exists())
        self.assertFalse(self.agy_log.exists())


class AgyTestCase(RunnerTestCase):
    """The repository's own agent-config.json with `neon` (agy) on the headless surface.

    The repository defaults `neon` to `rex`; these tests pin the unattended route
    that `--headless` or `surface: "headless"` still selects.
    """

    def setUp(self) -> None:
        super().setUp()
        config = json.loads(REPO_CONFIG.read_text())
        config["roles"]["reviewers"]["neon"]["surface"] = "headless"
        headless_config = self.dir / "agent-config-headless-neon.json"
        headless_config.write_text(json.dumps(config))
        self.env["AGENT_CONFIG_PATH"] = str(headless_config)
        self.env.pop("REX_BLOCK")
        self.report = self.state_dir / "review-neon.md"
        self.identity_file = self.state_dir / "neon-identity.json"
        self.prompt = self.state_dir / "neon-review-prompt.md"
        self.prompt.write_text("# Independent Blind PR Review\n\nReview it.\n")

    def neon(self, *extra: str, env: dict | None = None) -> tuple[int, dict]:
        return self.launch("neon", *extra, env={"FAKE_AGY_REPORT": str(self.report), **(env or {})})

    def transcript(self) -> Path:
        return self.app_data / "brain" / CONVERSATION / ".system_generated" / "logs" / "transcript.jsonl"


class AgyLaunchTests(AgyTestCase):
    def test_repository_config_names_neon_as_rex_agy(self) -> None:
        reviewers = json.loads(REPO_CONFIG.read_text())["roles"]["reviewers"]
        self.assertEqual(reviewers["neon"]["harness"], "agy")
        self.assertEqual(reviewers["neon"]["surface"], "rex")

    def test_dry_run_plans_without_running_agy_or_writing_state(self) -> None:
        code, out = self.neon("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["dry_run"])
        self.assertFalse(out["launched"])
        self.assertEqual(out["surface"], "headless")
        self.assertEqual(out["harness"], "agy")
        self.assertEqual(out["model"], AGY_NEON_MODEL)
        self.assertEqual(out["mode"], "auto")
        cmd = out["command"]
        self.assertEqual(cmd[:2], [str(self.agy), "-p"])
        self.assertEqual(cmd[2], f"<contents of {self.prompt}>")
        self.assertEqual(cmd[cmd.index("--model") + 1], AGY_NEON_MODEL)
        self.assertEqual(cmd[cmd.index("--mode") + 1], "auto")
        self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
        self.assertEqual(cmd[cmd.index("--add-dir") + 1], str(self.state_dir))
        self.assertEqual(cmd[cmd.index("--print-timeout") + 1], "3600s")
        self.assertEqual(cmd[cmd.index("--effort") + 1], "high")
        self.assertEqual(out["env"], {"AGENT_HOOKS_DISABLE": "1", "PI_REX_NO_RENAME": "1", "AGY_CLI_OSC7501": "off",
                                      "AGY_CLI_OSC94": "off"})
        self.assertTrue(out["capacity"]["skipped"])
        self.assertFalse(self.agy_log.exists())
        self.assertFalse(self.identity_file.exists())
        self.assertFalse(self.usage_log.exists())
        self.assertEqual(self.rex_calls(), [])

    def test_success_checks_result_provenance_and_report(self) -> None:
        code, out = self.neon("--timeout", "120")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["problems"], [])
        self.assertEqual(self.rex_calls(), [])
        self.assertFalse(self.usage_log.exists(), "neon never runs the Claude capacity check")

        agy = json.loads(self.agy_log.read_text())
        args = agy["args"]
        self.assertEqual(args[:2], ["-p", "# Independent Blind PR Review\n\nReview it.\n"])
        self.assertEqual(args[args.index("--model") + 1], AGY_NEON_MODEL)
        self.assertEqual(args[args.index("--mode") + 1], "auto")
        self.assertEqual(args[args.index("--output-format") + 1], "stream-json")
        self.assertEqual(args[args.index("--add-dir") + 1], str(self.state_dir))
        self.assertEqual(args[args.index("--print-timeout") + 1], "120s")
        self.assertEqual(agy["cwd"], str(self.worktree))
        self.assertEqual(agy["env"], {"AGENT_HOOKS_DISABLE": "1", "PI_REX_NO_RENAME": "1", "AGY_CLI_OSC7501": "off",
                                      "AGY_CLI_OSC94": "off", "ANTIGRAVITY_APP_DATA_DIR": str(self.app_data)})

        identity = json.loads(self.identity_file.read_text())
        for key, value in {"schema_version": 1, "surface": "headless", "harness": "agy", "reviewer": "neon",
                           "name": "pr-12-neon", "model": AGY_NEON_MODEL, "thinking": "high", "mode": "auto",
                           "conversation_id": CONVERSATION, "transcript": str(self.transcript()),
                           "worktree": str(self.worktree), "prompt_file": str(self.prompt),
                           "report_file": str(self.report), "duration_seconds": 3.5, "num_turns": 4,
                           "status": "SUCCESS", "closed": True}.items():
            with self.subTest(key=key):
                self.assertEqual(identity[key], value)
        self.assertEqual(identity["usage"]["total_tokens"], 120)
        self.assertTrue(identity["launched_at"])
        self.assertTrue(identity["provenance"]["ok"])
        self.assertEqual(identity["provenance"]["seen"], [AGY_NEON_MODEL])
        events = Path(identity["events_file"])
        self.assertEqual(events, self.state_dir / "neon-identity.events.jsonl")
        self.assertIn('"event": "result"', events.read_text())
        self.assertEqual(out["identity_file"], str(self.identity_file))
        self.assertEqual(out["conversation_id"], CONVERSATION)

    def test_missing_or_failed_result_fails(self) -> None:
        for label, env, phrase in (
            ("no result", {"FAKE_AGY_NO_RESULT": "1"}, "no final result event"),
            ("not success", {"FAKE_AGY_STATUS": "ERROR"}, "'ERROR', not 'SUCCESS'"),
            ("nonzero exit", {"FAKE_AGY_EXIT": "3"}, "agy exited 3"),
        ):
            with self.subTest(case=label):
                code, out = self.neon("--force", env=env)
                self.assertEqual(code, 1, out)
                self.assertFalse(out["ok"])
                self.assertTrue(any(phrase in p for p in out["problems"]), out["problems"])
                self.assertTrue(json.loads(self.identity_file.read_text())["closed"])

    def test_wrong_or_missing_planner_model_fails_closed(self) -> None:
        for label, env, phrase in (
            ("wrong model", {"FAKE_AGY_MODEL": "gemini-4-hydrogen-low"}, "other than gemini-4-neon"),
            ("no planner step", {"FAKE_AGY_NO_PLANNER": "1"}, "no PLANNER_RESPONSE"),
            ("no transcript", {"FAKE_AGY_NO_TRANSCRIPT": "1"}, "transcript unreadable"),
        ):
            with self.subTest(case=label):
                for f in self.app_data.glob("brain/*/.system_generated/logs/transcript.jsonl"):
                    f.unlink()
                code, out = self.neon("--force", env=env)
                self.assertEqual(code, 1, out)
                self.assertFalse(out["provenance"]["ok"])
                self.assertTrue(any(phrase in p for p in out["problems"]), out["problems"])

    def test_report_without_divergence_or_empty_fails(self) -> None:
        code, out = self.neon(env={"FAKE_AGY_REPORT_TEXT": "# Review\n\n## Verdict\n\nFine.\n"})
        self.assertEqual(code, 1, out)
        self.assertFalse(out["report_ready"])
        self.assertTrue(any("Divergence" in p for p in out["problems"]), out["problems"])
        code, out = self.neon("--force", env={"FAKE_AGY_REPORT_TEXT": ""})
        self.assertEqual(code, 1, out)
        self.assertFalse(out["report_ready"])
        code, out = self.launch("neon", "--force")  # agy wrote no report at all
        self.assertEqual(code, 1, out)
        self.assertFalse(out["report_ready"])

    def test_missing_agy_fails_cleanly(self) -> None:
        code, out = self.neon(env={"AGY_BIN": str(self.dir / "no-agy")})
        self.assertEqual(code, 1, out)
        self.assertIn("AGY_BIN is not an executable file", out["error"])

    def test_opus_stays_on_pi_rex_under_the_repository_config(self) -> None:
        code, out = self.launch("opus", "--dry-run", env={"REX_BLOCK": CALLER_BLOCK})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["surface"], "rex")
        self.assertEqual(out["harness"], "pi")
        self.assertEqual(out["model"], OPUS_MODEL)


class AgyRexTests(AgyTestCase):
    """`neon` as `agy` on `rex`: a visible pane beside Opus, with the same placement, naming and lifecycle."""

    def setUp(self) -> None:
        super().setUp()
        config = json.loads(REPO_CONFIG.read_text())
        config["roles"]["reviewers"]["neon"]["surface"] = "rex"
        self.config_file.write_text(json.dumps(config))
        self.env["AGENT_CONFIG_PATH"] = str(self.config_file)
        self.env["REX_BLOCK"] = CALLER_BLOCK
        state = self.state()
        state["exec_on_launch"] = True
        self.save_state(state)
        # The prompt names its report, as the rendered blind review prompt does.
        self.prompt.write_text(f"# Independent Blind PR Review\n\n- **Report (write ONLY this file):** `{self.report}`\n"
                               "It's a \"quoted\" $HOME `tick` prompt.\n")

    def conversations(self) -> list[Path]:
        brain = self.app_data / "brain"
        return sorted(p for p in brain.iterdir()) if brain.is_dir() else []

    def launched(self) -> dict:
        code, out = self.neon()
        self.assertEqual(code, 0, out)
        return out

    def test_dry_run_plans_the_pane_without_opening_it(self) -> None:
        code, out = self.neon("--dry-run")
        self.assertEqual(code, 0, out)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["surface"], "rex")
        self.assertEqual(out["harness"], "agy")
        self.assertEqual(out["placement"]["action"], "new")
        cmd = out["command"]
        self.assertEqual(cmd[1:3], ["window", "new"])
        self.assertEqual(cmd[cmd.index("-s") + 2], f"{CALLER_TAB} Background Agents")
        for flag in ("--focus=false", "--keep-open"):
            self.assertIn(flag, cmd)
        agent = self.agent_cmd(cmd)
        self.assertEqual(agent[:5], ["env", "AGENT_HOOKS_DISABLE=1", "PI_REX_NO_RENAME=1", "AGY_CLI_OSC7501=off",
                                     "AGY_CLI_OSC94=off"])
        self.assertIn(f"ANTIGRAVITY_APP_DATA_DIR={self.app_data}", agent)
        script = agent[agent.index("sh") + 2]
        self.assertTrue(script.startswith('exec "$1" '), script)
        self.assertIn('$(command cat "$', script)
        self.assertIn("--dangerously-skip-permissions", script)
        self.assertIn('--effort "$4"', script)
        self.assertIn('--settings "$5"', script)
        settings = json.dumps({"notifications": False, "title": {"enabled": False},
                               "trustedWorkspaces": [str(self.worktree.resolve())]})
        self.assertEqual(agent[agent.index("sh") + 3:], ["_", str(self.agy), AGY_NEON_MODEL, "auto", "high",
                                                         settings, str(self.state_dir), str(self.prompt)])
        self.assertFalse(any(c[:2] == ["window", "new"] for c in self.rex_calls()))
        self.assertFalse(self.agy_log.exists())
        self.assertFalse(self.identity_file.exists())

    def test_launch_opens_agy_in_the_background_agents_tab_and_finds_its_conversation(self) -> None:
        old = self.app_data / "brain" / "pre-existing" / ".system_generated" / "logs"
        old.mkdir(parents=True)
        (old / "transcript.jsonl").write_text(json.dumps({"type": "USER_INPUT", "content": str(self.report)}) + "\n")
        out = self.launched()

        new = next(c for c in self.rex_calls() if c[:2] == ["window", "new"])
        self.assertEqual(new[new.index("-c") + 1], str(self.worktree))
        self.assertIn(["block", "rename", "-s", SESSION, "block:tab-2", "pr-12-neon"], self.rex_calls())

        agy = json.loads(self.agy_log.read_text())
        self.assertEqual(agy["args"][:6], ["--model", AGY_NEON_MODEL, "--mode", "auto", "--effort", "high"])
        self.assertIn("--dangerously-skip-permissions", agy["args"])
        settings = json.loads(agy["args"][agy["args"].index("--settings") + 1])
        self.assertEqual(settings, {"notifications": False, "title": {"enabled": False},
                                    "trustedWorkspaces": [str(self.worktree.resolve())]},
                         "agy stays silent and trusts exactly the worktree it starts in, for this session only")
        self.assertEqual(agy["args"][agy["args"].index("--add-dir") + 1], str(self.state_dir))
        self.assertEqual(agy["args"][agy["args"].index("-i") + 1], self.prompt.read_text().rstrip("\n"),
                         "the prompt reaches agy verbatim, quotes, $ and backticks included")
        self.assertEqual(agy["cwd"], str(self.worktree))
        self.assertEqual(agy["env"], {"AGENT_HOOKS_DISABLE": "1", "PI_REX_NO_RENAME": "1", "AGY_CLI_OSC7501": "off",
                                      "AGY_CLI_OSC94": "off", "ANTIGRAVITY_APP_DATA_DIR": str(self.app_data)})

        identity = json.loads(self.identity_file.read_text())
        self.assertNotEqual(identity["conversation_id"], "pre-existing")
        transcript = self.app_data / "brain" / identity["conversation_id"] / ".system_generated" / "logs" / "transcript.jsonl"
        for key, value in {"schema_version": 1, "surface": "rex", "harness": "agy", "name": "pr-12-neon",
                           "reviewer": "neon", "rex_session_id": SESSION, "rex_block_id": "block:tab-2",
                           "rex_window_label": f"{CALLER_TAB} Background Agents", "caller_block_id": CALLER_BLOCK,
                           "block_renamed": True, "model": AGY_NEON_MODEL, "thinking": "high", "mode": "auto",
                           "model_match": "gemini-4-neon", "transcript": str(transcript),
                           "worktree": str(self.worktree), "prompt_file": str(self.prompt),
                           "report_file": str(self.report), "capacity_start_percent": None,
                           "closed": False}.items():
            with self.subTest(key=key):
                self.assertEqual(identity[key], value)
        self.assertTrue(identity["launched_at"])
        self.assertEqual(identity["placement"]["action"], "new")
        watch = {"label": "pr-12-neon", "transcript": str(transcript), "completion_report": str(self.report)}
        self.assertEqual(identity["watch_background_agent"], watch)
        self.assertEqual(out["watch_background_agent"], watch)
        self.assertFalse(self.usage_log.exists(), "neon never runs the Claude capacity check")

    def test_neon_splits_beside_opus(self) -> None:
        self.prompt, neon_prompt = self.state_dir / "opus-review-prompt.md", self.prompt
        self.prompt.write_text("# Independent Blind PR Review\n")
        code, out = self.launch("opus")
        self.assertEqual(code, 0, out)
        self.prompt = neon_prompt
        out = self.launched()
        split = next(c for c in self.rex_calls() if c[:1] == ["split"])
        self.assertEqual(split[split.index("-b") + 1], "block:tab-2")
        self.assertEqual(split[split.index("--label") + 1], "pr-12-neon")
        self.assertEqual(out["placement"]["action"], "split")
        self.assertTrue(out["block_renamed"])

    def test_status_working_settled_and_wrong_model(self) -> None:
        self.launched()
        path = str(self.identity_file)
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(code, 0, out)
        self.assertEqual(out["harness"], "agy")
        self.assertEqual(out["state"], "working")
        self.assertTrue(out["block_alive"])
        self.assertTrue(out["provenance"]["ok"])

        transcript = Path(json.loads(self.identity_file.read_text())["transcript"])
        with transcript.open("a") as fh:
            fh.write(json.dumps({"type": "PLANNER_RESPONSE", "model": AGY_NEON_MODEL}) + "\n")
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(out["state"], "ended_no_report")
        self.report.write_text("# R\n\n## Divergence\n\nDivergence: none\n")
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(out["state"], "settled")
        self.assertTrue(out["report_ready"])

        with transcript.open("a") as fh:
            fh.write(json.dumps({"type": "USER_INPUT", "content": "more"}) + "\n")
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(out["state"], "unanswered")

        with transcript.open("a") as fh:
            fh.write(json.dumps({"type": "PLANNER_RESPONSE", "model": "gemini-4-hydrogen-low"}) + "\n")
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(out["state"], "wrong_model")
        self.assertFalse(out["provenance"]["ok"])

    def test_status_never_settles_without_verified_provenance(self) -> None:
        self.launched()
        path = str(self.identity_file)
        transcript = Path(json.loads(self.identity_file.read_text())["transcript"])
        with transcript.open("a") as fh:
            fh.write(json.dumps({"type": "PLANNER_RESPONSE", "model": AGY_NEON_MODEL}) + "\n")
        self.report.write_text("# R\n\n## Divergence\n\nDivergence: none\n")
        code, out = self.run_runner("status", "--identity-file", path)
        self.assertEqual(out["state"], "settled", out)
        original = json.loads(self.identity_file.read_text())

        # ANTIGRAVITY_APP_DATA_DIR moved since launch: status still reads the recorded transcript.
        code, out = self.run_runner("status", "--identity-file", path,
                                    env={"ANTIGRAVITY_APP_DATA_DIR": str(self.dir / "elsewhere")})
        self.assertEqual(out["state"], "settled", out)
        self.assertEqual(out["provenance"]["transcript"], str(transcript))
        self.assertTrue(out["provenance"]["ok"])

        for label, change in (
            ("empty model_match", {"model_match": ""}),
            ("missing model_match", {"model_match": None}),
            ("non-string conversation_id", {"conversation_id": 12345}),
            ("no conversation_id", {"conversation_id": ""}),
        ):
            with self.subTest(case=label):
                self.identity_file.write_text(json.dumps({**original, **change}))
                code, out = self.run_runner("status", "--identity-file", path)
                self.assertEqual(code, 0, out)
                self.assertEqual(out["transcript_state"], "ended")
                self.assertTrue(out["report_ready"])
                self.assertEqual(out["state"], "unverified_provenance", out)

        with self.subTest(case="missing transcript"):
            self.identity_file.write_text(json.dumps(original))
            transcript.unlink()
            code, out = self.run_runner("status", "--identity-file", path)
            self.assertNotEqual(out["state"], "settled", out)
            self.assertFalse(out["provenance"]["ok"])

        with self.subTest(case="unreadable transcript"):
            transcript.mkdir()  # a directory where the transcript file was: is_file() is false, reads fail
            code, out = self.run_runner("status", "--identity-file", path)
            self.assertNotEqual(out["state"], "settled", out)

    def test_invalid_thinking_for_agy_is_rejected_before_launch(self) -> None:
        code, out = self.neon("--thinking", "minimal")
        self.assertEqual(code, 1, out)
        self.assertIn("--effort", out["error"])
        self.assertFalse(self.agy_log.exists())
        self.assertFalse(self.identity_file.exists())
        self.assertEqual([c for c in self.rex_calls() if c[:2] == ["window", "new"]], [])

    def test_wrong_model_from_the_start_is_reported(self) -> None:
        code, out = self.neon(env={"FAKE_AGY_MODEL": "gemini-4-hydrogen-low"})
        self.assertEqual(code, 0, out)
        code, out = self.run_runner("status", "--identity-file", str(self.identity_file))
        self.assertEqual(out["state"], "wrong_model")

    def test_send_and_close_use_the_recorded_pane(self) -> None:
        self.launched()
        path = str(self.identity_file)
        before = len(self.rex_calls())
        code, out = self.run_runner("send", "--identity-file", path, "--text", "Finish the report.")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.rex_calls()[before:], [
            ["block", "ls", "-s", SESSION, "--json"],
            ["send-key", "-s", SESSION, "-b", "block:tab-2", "ctrl+u"],
            ["send", "-s", SESSION, "-b", "block:tab-2", "--", "Finish the report."],
            ["send-key", "-s", SESSION, "-b", "block:tab-2", "enter"],
        ])
        before = len(self.rex_calls())
        code, out = self.run_runner("close", "--identity-file", path, "--quit-wait", "0")
        self.assertEqual(code, 0, out)
        self.assertFalse(out["already_closed"])
        calls = self.rex_calls()[before:]
        self.assertIn(["send", "-s", SESSION, "-b", "block:tab-2", "/quit"], calls)
        self.assertIn(["send-key", "-s", SESSION, "-b", "block:tab-2", "enter"], calls)
        self.assertIn(["block", "close", "-s", SESSION, "block:tab-2"], calls)
        self.assertTrue(json.loads(self.identity_file.read_text())["closed"])
        self.assertIn(CALLER_BLOCK, json.dumps(self.state()), "the caller's pane is untouched")

    def test_fails_closed_when_no_matching_conversation_appears(self) -> None:
        state = self.state()
        state["exec_on_launch"] = False
        self.save_state(state)
        old = self.app_data / "brain" / "pre-existing" / ".system_generated" / "logs"
        old.mkdir(parents=True)
        (old / "transcript.jsonl").write_text(json.dumps({"type": "USER_INPUT", "content": str(self.report)}) + "\n")
        code, out = self.neon("--start-timeout", "0.3")
        self.assertEqual(code, 1, out)
        self.assertFalse(out["ok"])
        self.assertIn("no new Antigravity conversation", out["error"])
        self.assertIn("block:tab-2", out["error"])
        self.assertEqual(out["rex_block_id"], "block:tab-2")
        identity = json.loads(self.identity_file.read_text())
        self.assertEqual(identity["conversation_id"], "")
        self.assertIsNone(identity["watch_background_agent"])
        code, out = self.run_runner("close", "--identity-file", str(self.identity_file), "--quit-wait", "0")
        self.assertEqual(code, 0, out)

    def test_conversation_for_another_report_is_not_matched(self) -> None:
        self.prompt.write_text("# Review\n\nWrite /elsewhere/review-neon.md\n")
        code, out = self.neon("--start-timeout", "0.3")
        self.assertEqual(code, 1, out)
        self.assertIn("no new Antigravity conversation", out["error"])

    def test_headless_flag_still_runs_agy_print(self) -> None:
        state = self.state()
        state["exec_on_launch"] = False
        self.save_state(state)
        code, out = self.neon("--headless")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["surface"], "headless")
        self.assertEqual(json.loads(self.agy_log.read_text())["args"][0], "-p")
        self.assertFalse(any(c[:2] == ["window", "new"] for c in self.rex_calls()))

    def test_doctor_accepts_agy_on_rex_and_checks_rex(self) -> None:
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["rex"], str(self.rex))
        self.assertEqual(out["caller_block_id"], CALLER_BLOCK)
        self.assertEqual(out["agy"], str(self.agy))
        env = dict(self.env)
        del env["REX_BLOCK"]
        self.env = env
        code, out = self.run_runner("doctor")
        self.assertEqual(code, 1)
        self.assertTrue(any("REX_BLOCK" in p for p in out["problems"]), out)

    def test_doctor_requires_rex_for_agy_alone_on_rex(self) -> None:
        config = json.loads(self.config_file.read_text())
        config["roles"]["reviewers"] = {"neon": config["roles"]["reviewers"]["neon"]}
        self.config_file.write_text(json.dumps(config))
        code, out = self.run_runner("doctor", env={"REX_BIN": str(self.dir / "no-rex")})
        self.assertEqual(code, 1)
        self.assertIsNone(out["pi"])
        self.assertTrue(any("REX_BIN" in p for p in out["problems"]), out)


class AgyLifecycleTests(AgyTestCase):
    def launched(self) -> Path:
        code, out = self.neon()
        self.assertEqual(code, 0, out)
        return self.identity_file

    def test_status_reports_settled_and_provenance(self) -> None:
        path = self.launched()
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(code, 0, out)
        self.assertEqual(out["state"], "settled")
        self.assertEqual(out["harness"], "agy")
        self.assertTrue(out["closed"])
        self.assertTrue(out["provenance"]["ok"])
        self.assertEqual(out["conversation_id"], CONVERSATION)
        self.assertEqual(out["transcript"], str(self.transcript()))
        self.assertEqual(out["result_status"], "SUCCESS")

        self.transcript().write_text(json.dumps({"type": "PLANNER_RESPONSE", "model": "other"}) + "\n")
        code, out = self.run_runner("status", "--identity-file", str(path))
        self.assertEqual(out["state"], "incomplete")
        self.assertFalse(out["provenance"]["ok"])

    def test_close_is_a_clean_no_op(self) -> None:
        path = self.launched()
        code, out = self.run_runner("close", "--identity-file", str(path))
        self.assertEqual(code, 0, out)
        self.assertTrue(out["closed"])
        self.assertTrue(out["already_closed"])
        self.assertEqual(out["surface"], "headless")
        self.assertEqual(self.rex_calls(), [])
        self.assertTrue(json.loads(path.read_text())["closed"])

    def test_send_is_refused(self) -> None:
        path = self.launched()
        code, out = self.run_runner("send", "--identity-file", str(path), "--text", "hi")
        self.assertEqual(code, 1)
        self.assertIn("headless", out["error"])


class AgyDoctorTests(AgyTestCase):
    def test_finds_agy_and_parses_gemini_usage(self) -> None:
        code, out = self.run_runner("doctor", "--headless")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["agy"], str(self.agy))
        self.assertEqual(out["pi"], str(self.pi))
        self.assertEqual(out["reviewers"]["neon"]["harness"], "agy")
        usage = out["agy_usage"]
        self.assertTrue(usage["ok"])
        self.assertEqual([(r["limit"], r["remaining_percent"]) for r in usage["gemini"]],
                         [("Weekly Limit Remaining", 98), ("Five Hour Limit Remaining", 95)])
        self.assertEqual(len(usage["rows"]), 3)

    def test_agy_usage_failure_is_not_fatal(self) -> None:
        code, out = self.run_runner("doctor", "--headless", env={"FAKE_AGY_USAGE_EXIT": "1"})
        self.assertEqual(code, 0, out)
        self.assertFalse(out["agy_usage"]["ok"])
        code, out = self.run_runner("doctor", "--headless", env={"FAKE_AGY_USAGE": "something else"})
        self.assertEqual(code, 0, out)
        self.assertFalse(out["agy_usage"]["ok"])

    def test_missing_agy_is_a_problem(self) -> None:
        code, out = self.run_runner("doctor", "--headless", env={"AGY_BIN": str(self.dir / "no-agy")})
        self.assertEqual(code, 1)
        self.assertIsNone(out["agy"])
        self.assertTrue(any("AGY_BIN" in p for p in out["problems"]), out)

    def test_pi_only_config_skips_agy(self) -> None:
        code, out = self.run_runner("doctor", "--headless", env={"AGENT_CONFIG_PATH": str(self.config_file)})
        self.assertEqual(code, 0, out)
        self.assertIsNone(out["agy"])
        self.assertIsNone(out["agy_usage"])


def load_runner():
    """The runner as a module, for unit tests of helpers that never start a process."""
    spec = importlib.util.spec_from_file_location("dual_review_runner_under_test", RUNNER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AgyUnitTests(unittest.TestCase):
    """In-process checks. Every environment is replaced outright, so the real agy and $HOME are never seen."""

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="dual-review-unit-", dir=os.environ.get("TMPDIR"))
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name).resolve()
        self.runner = load_runner()
        self.home = self.dir / "home"
        self.home.mkdir()
        self.empty_path = self.dir / "empty-bin"
        self.empty_path.mkdir()
        self.isolated = {"HOME": str(self.home), "PATH": str(self.empty_path),
                         "ANTIGRAVITY_APP_DATA_DIR": str(self.dir / "app")}

    def env(self, **extra: str):
        return mock.patch.dict(os.environ, {**self.isolated, **extra}, clear=True)

    def make_agy(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        agy = directory / "agy"
        agy.write_text("#!/bin/sh\nexit 99\n")
        agy.chmod(0o755)
        return agy

    def test_find_agy_uses_path_then_home_local_bin(self) -> None:
        with self.env():
            self.assertEqual(self.runner.find_agy()[0], None)
        home_agy = self.make_agy(self.home / ".local" / "bin")
        with self.env():
            found, err = self.runner.find_agy()
            self.assertEqual(found, str(home_agy))
            self.assertTrue(found.startswith(str(self.dir)))
            self.assertIsNone(err)
        path_agy = self.make_agy(self.dir / "path-bin")
        with self.env(PATH=str(path_agy.parent)):
            self.assertEqual(self.runner.find_agy(), (str(path_agy), None))
        with self.env(AGY_BIN=str(self.dir / "nope")):
            found, err = self.runner.find_agy()
            self.assertIsNone(found)
            self.assertIn("AGY_BIN", err)

    def test_agy_command_never_sends_a_zero_print_timeout(self) -> None:
        report = self.dir / "r.md"
        for timeout, expected in ((0.3, "1s"), (1.0, "1s"), (1.2, "2s"), (120, "120s")):
            with self.subTest(timeout=timeout):
                cmd = self.runner.agy_command("agy", "p", "m", None, report, timeout)
                self.assertEqual(cmd[cmd.index("--print-timeout") + 1], expected)
        self.assertNotIn("--print-timeout", self.runner.agy_command("agy", "p", "m", None, report, 0))

    def test_agy_command_forwards_effort(self) -> None:
        report = self.dir / "r.md"
        for level in self.runner.AGY_EFFORTS:
            cmd = self.runner.agy_command("agy", "p", "m", None, report, 0, level)
            self.assertEqual(cmd[cmd.index("--effort") + 1], level)
        self.assertNotIn("--effort", self.runner.agy_command("agy", "p", "m", None, report, 0, None))

    def test_agy_rex_command_expands_app_data_and_reuses_agy_env(self) -> None:
        with self.env(ANTIGRAVITY_APP_DATA_DIR="~/ag"):
            cmd = self.runner.agy_rex_command("agy", "m", None, self.dir / "r.md", self.dir / "p.md", "low")
        self.assertEqual(cmd[1:5], [f"{k}={v}" for k, v in self.runner.AGY_ENV.items()])
        self.assertIn(f"ANTIGRAVITY_APP_DATA_DIR={self.home / 'ag'}", cmd)
        script = cmd[cmd.index("sh") + 2]
        self.assertIn('--effort "$3"', script)
        self.assertIn('--settings "$4"', script)
        settings = json.dumps({"notifications": False, "title": {"enabled": False}})
        self.assertEqual(cmd[cmd.index("sh") + 3:], ["_", "agy", "m", "low", settings, str(self.dir),
                                                     str(self.dir / "p.md")])

    def test_agy_rex_command_trusts_the_worktree_as_one_positional_argument(self) -> None:
        worktree = self.dir / "it's a \"work\" tree $HOME `x`"
        with self.env():
            cmd = self.runner.agy_rex_command("agy", "m", "auto", self.dir / "r.md", self.dir / "p.md", "high",
                                              worktree)
        sh = cmd.index("sh")
        script, values = cmd[sh + 2], cmd[sh + 4:]
        self.assertIn('--settings "$5"', script)
        self.assertNotIn(str(worktree), script, "the path is never spliced into the shell script")
        settings = values[4]
        self.assertTrue(settings.startswith("{"), settings)
        self.assertEqual(json.loads(settings), {"notifications": False, "title": {"enabled": False},
                                                "trustedWorkspaces": [str(worktree)]})
        # Run the script with printf in agy's place: --settings arrives as one argument, byte for byte.
        (self.dir / "p.md").write_text("prompt\n")
        printed = subprocess.run(["sh", "-c", script.replace('exec "$1"', 'exec printf "%s\\0"', 1), "_", *values],
                                 capture_output=True, text=True, check=True,
                                 env={"PATH": "/usr/bin:/bin"}).stdout.split("\0")[:-1]
        self.assertEqual(printed[printed.index("--settings") + 1], settings)

    def test_provenance_fails_closed(self) -> None:
        transcript = self.dir / "t.jsonl"
        transcript.write_text(json.dumps({"type": "PLANNER_RESPONSE", "model": AGY_NEON_MODEL}) + "\n")
        with self.env():
            ok = self.runner.agy_provenance("c", "gemini-4-neon", transcript)
            self.assertTrue(ok["ok"], ok)
            self.assertEqual(ok["transcript"], str(transcript))
            for label, cid, match, phrase in (
                ("empty model_match", "c", "", "model_match"),
                ("blank model_match", "c", "  ", "model_match"),
                ("None model_match", "c", None, "model_match"),
                ("non-string conversation_id", 42, "gemini-4-neon", "conversation_id"),
                ("list conversation_id", ["c"], "gemini-4-neon", "conversation_id"),
                ("blank conversation_id", " ", "gemini-4-neon", "conversation_id"),
            ):
                with self.subTest(case=label):
                    got = self.runner.agy_provenance(cid, match, transcript)
                    self.assertFalse(got["ok"])
                    self.assertIn(phrase, got["error"])

    def test_headless_timeout_is_a_failure_with_partial_output(self) -> None:
        worktree = self.dir / "wt"
        worktree.mkdir()
        report = self.dir / "review.md"
        report.write_text("# R\n\n## Divergence\n\nDivergence: none\n")
        identity_file = self.dir / "neon-identity.json"
        partial = json.dumps({"event": "init", "conversation_id": "c"}) + "\n"
        args = argparse.Namespace(timeout=5.0, dry_run=False, name="pr-1-neon")
        common = {"reviewer": "neon", "model": AGY_NEON_MODEL, "thinking": "high", "mode": "auto",
                  "model_match": "gemini-4-neon", "capacity": {"ok": True, "skipped": True}}
        timeout = subprocess.TimeoutExpired(["agy"], 65, output=partial.encode())
        buf = io.StringIO()
        with self.env(), mock.patch.object(self.runner.subprocess, "run", side_effect=timeout) as run, \
                contextlib.redirect_stdout(buf):
            code = self.runner.launch_agy_headless(args, "/nonexistent/agy", worktree, self.dir / "p.md", "p",
                                                   report, identity_file, common)
        self.assertEqual(run.call_args.kwargs["timeout"], 65.0)
        self.assertEqual(code, 1)
        out = json.loads(buf.getvalue())
        self.assertFalse(out["ok"])
        self.assertIsNone(out["agy_exit_code"])
        self.assertTrue(any("timed out after 65s" in p for p in out["problems"]), out["problems"])
        self.assertTrue(out["closed"])
        events = Path(out["events_file"]).read_text()
        self.assertEqual(events, partial)
        self.assertEqual(json.loads(identity_file.read_text())["agy_exit_code"], None)


class PromptTemplateTests(unittest.TestCase):
    def setUp(self) -> None:
        self.text = PROMPT.read_text(encoding="utf-8")
        match = re.search(r"```markdown\n(.*)\n```", self.text, re.S)
        self.assertIsNotNone(match, "the template body is one fenced markdown block")
        self.body = match.group(1)

    def test_names_both_reviewers_and_their_files(self) -> None:
        for needle in ("{STATE_DIR}/opus-review-prompt.md", "{STATE_DIR}/review-opus.md", OPUS_MODEL,
                       "{STATE_DIR}/neon-review-prompt.md", "{STATE_DIR}/review-neon.md", AGY_NEON_MODEL,
                       "dot-agents/agent-config.json", "model_match", "dual_review_runner.py launch"):
            self.assertIn(needle, self.text)
        self.assertNotIn(NEON_MODEL, self.text, "the Pi-route Neon model is no longer hardcoded")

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
                       "Batch independent file reads", "Do not run full-repo test suites",
                       "git diff --stat", "total diff line count", "foreground", "git diff --name-only",
                       "Lean already. Ship."):
            self.assertIn(needle, self.body)
        self.assertRegex(self.body, r"line that starts with `Divergence:`")


if __name__ == "__main__":
    unittest.main()
