#!/usr/bin/env python3
"""Integration tests for dot-config/rex/init.lua and agy-rex-hook.ts against a real Rex server."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INIT_LUA = REPO / "dot-config/rex/init.lua"
HOOK = REPO / "dot-agents/hooks/agy-rex-hook.ts"
MACOS_REX = Path(
    os.environ.get("HOME") or str(Path.home())
) / "Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"

CONV_1 = "11111111-1111-1111-1111-111111111111"
CONV_2 = "22222222-2222-2222-2222-222222222222"
CONV_3 = "33333333-3333-3333-3333-333333333333"
CONV_4 = "44444444-4444-4444-4444-444444444444"


def find_rex():
    found = shutil.which("rex")
    if found and "/Applications/Rex.app/" not in found:
        return found
    if MACOS_REX.is_file() and os.access(MACOS_REX, os.X_OK):
        return str(MACOS_REX)
    return None


REX = find_rex()
NODE = shutil.which("node")


def run_hook_script():
    return f"""#!/usr/bin/env python3
import json, os, subprocess, sys, time
event_name = os.environ.get("HOOK_EVENT")
conv = os.environ.get("HOOK_CONV")
if event_name and conv:
    pid = os.getpid()
    tty = subprocess.check_output(["ps", "-o", "tty=", "-p", str(pid)], text=True).strip()
    event = {{"hookEventName": event_name, "conversationId": conv, "cwd": os.getcwd()}}
    if event_name == "PreInvocation":
        event["invocationNum"] = 0
    env = dict(os.environ)
    env["AGY_REX_HOOK_AGY_PID"] = str(pid)
    env["AGY_REX_HOOK_TTY"] = tty
    env["PI_REX_NO_RENAME"] = "1"
    r = subprocess.run(
        [{NODE!r}, {str(HOOK)!r}],
        input=json.dumps(event),
        env=env,
        capture_output=True,
        text=True,
        timeout=15,
    )
    if r.returncode != 0:
        print(f"HOOK_ERR={{r.stderr}}", flush=True)
time.sleep(30)
"""


class RexResumeConfigTest(unittest.TestCase):
    def setUp(self):
        if not REX:
            self.skipTest("rex server CLI not installed")
        self.tmp = Path(tempfile.mkdtemp(prefix="rex-resume-test-"))
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.sock = self.tmp / "s.sock"
        self.state_dir = self.tmp / "state"
        self.env = dict(os.environ)
        self.env["REX_CONFIG"] = str(INIT_LUA)
        self.env["REX_SERVER"] = f"unix://{self.sock}"
        self.env.pop("REX_BLOCK", None)
        self.env.pop("OSC7577_TOKEN", None)
        self.srv = None

    def tearDown(self):
        if self.srv is not None:
            self.srv.terminate()
            try:
                self.srv.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.srv.kill()
        if hasattr(self, "tmp"):
            shutil.rmtree(self.tmp, ignore_errors=True)

    def rex(self, *args):
        out = subprocess.run([REX, "--autostart=false", *args], env=self.env, capture_output=True, text=True)
        if out.returncode != 0:
            raise AssertionError(f"rex {args} failed (rc={out.returncode}): {out.stderr}\n{out.stdout}")
        return out.stdout

    def start_server(self):
        self.env["PATH"] = f"{self.bin_dir}:{self.env.get('PATH', '')}"
        self.srv = subprocess.Popen(
            [REX, "--autostart=false", "server", "run", "--listen", f"unix://{self.sock}",
             "--state-dir", str(self.state_dir), "--no-fs"],
            env=self.env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(50):
            if self.sock.exists():
                return
            time.sleep(0.1)
        raise AssertionError("ephemeral Rex server did not create its socket")

    def wait_for_record(self, sid, bid, timeout=6.0):
        deadline = time.monotonic() + timeout
        last = {}
        while time.monotonic() < deadline:
            raw = self.rex("block", "call", "-s", sid, "-b", bid, "program_resume_records")
            last = json.loads(raw)
            if last.get("records"):
                return last["records"]
            time.sleep(0.25)
        return last.get("records", [])

    def test_config_check_has_no_warnings_and_enables_agy_detect(self):
        out = self.rex("config", "check")
        self.assertNotIn("warning ", out.lower(), out)
        self.assertIn("agy (", out)
        self.assertIn("detect: resumes without a report", out)

    def test_agy_hook_and_detect_rules_end_to_end(self):
        if not NODE:
            self.skipTest("node not installed")
        fake_agy = self.bin_dir / "agy"
        fake_agy.write_text(run_hook_script())
        fake_agy.chmod(0o755)

        self.start_server()
        sid = json.loads(self.rex("new", "resume-e2e", "--json"))["session_id"]

        cases = [
            (
                "fresh_hook_keeps_flags_drops_i",
                f'PATH="{self.bin_dir}:$PATH" HOOK_EVENT=SessionStart HOOK_CONV={CONV_1} '
                'agy --add-dir /tmp --add-dir /var --model gemini-4-neon-high -i "hello"',
            ),
            (
                "idle_resumed_detected",
                f'PATH="{self.bin_dir}:$PATH" '
                'agy --settings \'{"trustedWorkspaces":["/tmp"]}\' '
                f"--conversation {CONV_2}",
            ),
            (
                "pre_invocation_overrides_detect",
                f'PATH="{self.bin_dir}:$PATH" HOOK_EVENT=PreInvocation HOOK_CONV={CONV_3} '
                f"agy --model gemini-4-neon-high --conversation {CONV_2}",
            ),
            (
                "print_mode_refused",
                f'PATH="{self.bin_dir}:$PATH" HOOK_EVENT=SessionStart HOOK_CONV={CONV_4} '
                'agy -p "one-shot"',
            ),
        ]

        blocks = {}
        for name, cmd in cases:
            w = json.loads(self.rex("window", "new", "-s", sid, name, "--cwd", "/tmp", "--json"))
            bid = w["block_ids"][0]
            blocks[name] = bid
            time.sleep(0.8)
            self.rex("send", "-s", sid, "-b", bid, "--", cmd)
            self.rex("send-key", "-s", sid, "-b", bid, "enter")

        # 1. Fresh session via real agy-rex-hook.ts SessionStart
        [rec1] = self.wait_for_record(sid, blocks["fresh_hook_keeps_flags_drops_i"])
        self.assertTrue(rec1.get("trusted"), rec1)
        self.assertTrue(rec1.get("chosen"), rec1)
        self.assertEqual(rec1.get("rule"), "agy")
        self.assertEqual(
            rec1.get("command"),
            ["agy", "--conversation", CONV_1, "--add-dir", "/tmp", "--add-dir", "/var", "--model", "gemini-4-neon-high"],
        )

        # 2. Idle resumed session via detect = true (no hook fired)
        [rec2] = self.wait_for_record(sid, blocks["idle_resumed_detected"])
        self.assertEqual(rec2.get("source"), "detected")
        self.assertTrue(rec2.get("trusted"), rec2)
        self.assertTrue(rec2.get("chosen"), rec2)
        self.assertEqual(rec2.get("rule"), "agy")
        self.assertEqual(
            rec2.get("command"),
            ["agy", "--settings", '{"trustedWorkspaces":["/tmp"]}', "--conversation", CONV_2],
        )

        # 3. PreInvocation switches UUID over detected old UUID and keeps --model
        deadline = time.monotonic() + 6.0
        rec3 = None
        while time.monotonic() < deadline:
            recs = self.wait_for_record(sid, blocks["pre_invocation_overrides_detect"], timeout=1.0)
            if recs and CONV_3 in (recs[0].get("command") or []):
                rec3 = recs[0]
                break
            time.sleep(0.25)
        self.assertIsNotNone(rec3, f"PreInvocation did not override detected UUID in {recs!r}")
        self.assertTrue(rec3.get("trusted"), rec3)
        self.assertEqual(
            rec3.get("command"),
            ["agy", "--conversation", CONV_3, "--model", "gemini-4-neon-high"],
        )

        # 4. Print mode is refused
        [rec4] = self.wait_for_record(sid, blocks["print_mode_refused"])
        self.assertFalse(rec4.get("trusted", False), rec4)
        self.assertEqual(rec4.get("untrusted_reason"), "flag_not_listed")


if __name__ == "__main__":
    if not REX:
        print("Skipped (rex server CLI not installed)")
        sys.exit(0)
    unittest.main()
