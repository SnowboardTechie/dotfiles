#!/usr/bin/env python3
"""Tests for dot-agents/skills/next-session/scripts/launch_next_session.py.

A fake `rex` and a fake `ps` stand in for the real ones, and a temporary
HERMES_HOME holds the TTY records, so nothing here touches a live Rex session.

Run: python3 -m unittest tests/test-next-session-launch.py
"""

from __future__ import annotations

import json
import os
import shlex
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "dot-agents" / "skills" / "next-session" / "scripts" / "launch_next_session.py"
SESSION = "local-abc123"
REAL_CONFIG = json.loads((REPO_ROOT / "dot-agents" / "agent-config.json").read_text())
# Ambient variables that would change which caller or config the helper sees.
AMBIENT = ("REX_", "PI_", "HERMES_", "ANTIGRAVITY_", "AGENT_CONFIG_PATH")


def write_config(path: Path, primary: str) -> Path:
    """A valid agent-config.json naming primary as primary_harness."""
    path.write_text(json.dumps({**REAL_CONFIG, "primary_harness": primary}))
    return path

FAKE_REX = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    path = os.environ["FAKE_STATE"]
    state = json.load(open(path))
    args = sys.argv[1:]
    with open(os.environ["FAKE_LOG"], "a") as log:
        log.write(json.dumps(args) + "\\n")
    if os.environ.get("FAKE_SERVER_LOG"):
        with open(os.environ["FAKE_SERVER_LOG"], "a") as log:
            log.write(json.dumps(os.environ.get("REX_SERVER")) + "\\n")
    def out(value):
        print(json.dumps(value))
        sys.exit(0)
    if args[:3] == ["block", "call", "-b"] and args[4] == "process":
        block = args[3]
        if block not in state["blocks"]:
            print(f'Error: block target "{block}" not found', file=sys.stderr)
            sys.exit(1)
        polls = state.setdefault("polls", {})
        polls[block] = polls.get(block, 0) + 1
        json.dump(state, open(path, "w"))
        sequence = state["blocks"][block]
        out({"foreground": sequence[min(polls[block], len(sequence)) - 1]})
    if args[:2] == ["whoami", "--json"]:
        block = os.environ.get("REX_BLOCK", "")
        if block not in state["blocks"]:
            print("Error: no pane", file=sys.stderr)
            sys.exit(1)
        out({"rex_version": "1.0.1", "session_id": "session:s1", "window_id": "window:w1", "block_id": block})
    # rex api call -s SESSION|BLOCK METHOD ARGS: -s attaches to the session and
    # adds session_id when ARGS lacks it; a block: session_id in ARGS is refused.
    if args[:3] == ["api", "call", "-s"] and len(args) == 6:
        target, method, request = args[3], args[4], json.loads(args[5])
        if target not in ("session:s1", *state["blocks"]):
            print(f'Error: session "{target}" not found', file=sys.stderr)
            sys.exit(1)
        if "session_id" in request and not request["session_id"].startswith("session:"):
            print('Error: invalid session_id: session ID must start with "session:"', file=sys.stderr)
            sys.exit(2)
        if method == "session.new_split":
            out({"anchor_id": request["anchor_id"], "block_ids": ["block:new"],
                 "split_ids": ["split:1"], "revision": 7})
        if method == "session.new_window":
            out({"window_id": "window:new", "block_ids": ["block:new"], "revision": 8})
    sys.exit(9)
    """
)


class RexLaunchTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="next-session-rex-test-"))
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        self.rex = self.bin_dir / "rex"
        self.rex.write_text(FAKE_REX)
        self.rex.chmod(0o755)
        self.ps_dir = self.tmp / "ps-bin"
        self.ps_dir.mkdir()
        (self.ps_dir / "ps").write_text(FAKE_PS_TTY)
        (self.ps_dir / "ps").chmod(0o755)
        self.server_log = self.tmp / "rex-server.log"
        self.cwd = self.tmp / "work"
        self.cwd.mkdir()
        hermes_fg = {"pid": 42, "name": "python3.14", "argv0": "/Users/me/.hermes/tools/python/bin/python3", "cwd": str(self.cwd)}
        self.state = {"blocks": {
            "block:me": [{"pid": 7, "name": "python3.14", "argv0": "/Users/me/.hermes/tools/python/bin/python3", "cwd": str(self.cwd)}],
            # The new pane shows its shell first, then Hermes.
            "block:new": [{"pid": 40, "name": "zsh", "argv0": "-zsh", "cwd": str(self.cwd)}, hermes_fg],
        }}
        self.prompt = self.tmp / "prompt's file.md"
        self.prompt.write_text("Work the map.\n")
        self.log = self.tmp / "rex.log"
        # Hermes callers here predate the central config; the default-agent tests set their own.
        self.config = write_config(self.tmp / "agent-config.json", "hermes")

    def run_script(self, *args: str, env_extra: dict | None = None) -> tuple[int, dict]:
        state = self.tmp / "state.json"
        state.write_text(json.dumps(self.state))
        env = {k: v for k, v in os.environ.items() if not k.startswith(AMBIENT)}
        env.update({
            # Not on PATH: found through REX_BIN_DIR, as the Rex app sets it up. The fake ps
            # keeps Rex server discovery off the real process tree.
            "PATH": f"{self.ps_dir}:/usr/bin:/bin",
            "FAKE_SERVER_LOG": str(self.server_log),
            "REX_BIN_DIR": str(self.bin_dir),
            "REX_SESSION": "session:s1",
            "REX_BLOCK": "block:me",
            "HERMES_SESSION_ID": SESSION,
            "HERMES_HOME": str(self.tmp / "hermes"),
            "AGENT_CONFIG_PATH": str(self.config),
            "FAKE_STATE": str(state),
            "FAKE_LOG": str(self.log),
            "NEXT_SESSION_REX_START_TIMEOUT": "3",
            **(env_extra or {}),
        })
        done = subprocess.run(["python3", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)
        return done.returncode, json.loads(done.stdout)

    def calls(self) -> list[list[str]]:
        return [json.loads(line) for line in self.log.read_text().splitlines()] if self.log.exists() else []

    def servers(self) -> list[str | None]:
        """REX_SERVER as each fake rex call saw it."""
        lines = self.server_log.read_text().splitlines() if self.server_log.exists() else []
        return [json.loads(line) for line in lines]

    def api_call(self, method: str) -> list[str]:
        return next(c for c in self.calls() if c[:3] == ["api", "call", "-s"] and c[4] == method)

    def made_any_pane(self) -> bool:
        return any(c[:3] == ["api", "call", "-s"] and c[4] in ("session.new_split", "session.new_window")
                   for c in self.calls())

    def split_request(self) -> dict:
        return json.loads(self.api_call("session.new_split")[5])

    def tab_request(self) -> dict:
        return json.loads(self.api_call("session.new_window")[5])

    def test_whoami_is_this_rex_block(self) -> None:
        code, out = self.run_script("whoami")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["host"], out["pane_id"], out["rex_session"]), ("rex", "block:me", "session:s1"))
        self.assertEqual(out["cwd"], str(self.cwd))

    def test_whoami_without_rex_session_reads_the_session_from_rex(self) -> None:
        # Rex 1.0.1 panes export REX_BLOCK only.
        code, out = self.run_script("whoami", env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertEqual((out["pane_id"], out["rex_session"]), ("block:me", "session:s1"))
        self.assertIn(["whoami", "--json"], self.calls())

    def test_whoami_with_a_legacy_rex_session_does_not_ask_rex(self) -> None:
        code, out = self.run_script("whoami")
        self.assertEqual(code, 0, out)
        self.assertNotIn(["whoami", "--json"], self.calls())

    def test_launch_without_rex_session_attaches_through_the_block(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9",
                                    env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["pane"], "block:new")
        call = self.api_call("session.new_split")
        self.assertEqual(call[3], "block:me")
        self.assertNotIn("session_id", json.loads(call[5]))

    def under_custom_server(self) -> None:
        """This helper runs under a pane of a custom Rex server that left REX_SERVER unset."""
        self.state["procs"] = {str(os.getpid()): [900, "python3 -m unittest"], "900": [1, SERVER_ARGS]}

    def test_whoami_forwards_a_discovered_rex_server(self) -> None:
        self.under_custom_server()
        # The script's parent is this test process; its parent is the custom server.
        code, out = self.run_script("whoami", env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["rex_session"], "session:s1")
        self.assertTrue(self.servers())
        self.assertEqual(set(self.servers()), {CUSTOM_SERVER})
        self.assertFalse(any("-S" in c for c in self.calls()))

    def test_launch_forwards_a_discovered_rex_server(self) -> None:
        self.under_custom_server()
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9",
                                    env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertTrue(self.servers())
        self.assertEqual(set(self.servers()), {CUSTOM_SERVER})

    def test_an_existing_rex_server_is_kept(self) -> None:
        self.under_custom_server()
        code, out = self.run_script("whoami", env_extra={"REX_SESSION": "", "REX_SERVER": "unix:///set.sock"})
        self.assertEqual(code, 0, out)
        self.assertTrue(self.servers())
        self.assertEqual(set(self.servers()), {"unix:///set.sock"})

    def test_no_server_ancestor_leaves_rex_server_unset(self) -> None:
        code, out = self.run_script("whoami", env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertTrue(self.servers())
        self.assertEqual(set(self.servers()), {None})

    def test_refuses_a_stale_block(self) -> None:
        code, out = self.run_script("whoami", env_extra={"REX_BLOCK": "block:gone"})
        self.assertEqual(code, 1)
        self.assertIn("not on the connected server", out["reason"])

    def test_refuses_outside_rex(self) -> None:
        code, out = self.run_script("whoami", env_extra={"REX_BLOCK": ""})
        self.assertEqual(code, 1)
        self.assertIn("not running inside Rex", out["reason"])

    def test_refuses_without_a_session_id(self) -> None:
        code, out = self.run_script("whoami", env_extra={"HERMES_SESSION_ID": ""})
        self.assertEqual(code, 1)
        self.assertIn("HERMES_SESSION_ID", out["reason"])
        self.assertEqual(self.calls(), [])

    def test_dry_run_splits_nothing(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertFalse(out["launched"])
        self.assertEqual(out["placement"], "split")
        self.assertFalse(self.made_any_pane())

    def test_launch_splits_right_unfocused_and_waits_for_hermes(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--skills", "wayfinder")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["launched"], out["pane"], out["foreground_pid"]), (True, "block:new", 42))
        self.assertEqual(out["placement"], "split")
        self.assertNotIn("window", out)
        self.assertEqual(self.api_call("session.new_split")[3], "session:s1")
        req = self.split_request()
        self.assertNotIn("session_id", req)
        self.assertEqual(req["anchor_id"], "block:me")
        self.assertEqual((req["direction"], req["side"], req["focus"]), ("horizontal", "after", False))
        block = req["layout"]["block"]
        self.assertEqual((block["flavor"], block["label"]), ("com.superlogical.terminal.shell", "wf-9"))
        self.assertEqual(block["options"]["cwd"], str(self.cwd))
        typed = block["options"]["initial_input"]
        self.assertTrue(typed.endswith("\n"))
        self.assertEqual(shlex.split(typed), ["hermes", "chat", "--query-file", str(self.prompt.resolve()), "--skills", "wayfinder"])

    def pi_launch(self, *extra: str, prompt: bool = True) -> tuple[int, dict, list[str]]:
        pi_fg = {"pid": 77, "name": "node", "argv0": "pi", "cwd": str(self.cwd)}
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"}, pi_fg]
        prompt_args = ["--prompt-file", str(self.prompt)] if prompt else []
        code, out = self.run_script("launch", *prompt_args, "--name", "wf-9", "--agent", "pi", *extra,
                                    env_extra={"HERMES_SESSION_ID": "", "PI_SESSION_ID": "pi-1"})
        typed = self.split_request()["layout"]["block"]["options"]["initial_input"] if code == 0 else ""
        return code, out, shlex.split(typed)

    def test_a_pi_session_launches_pi_with_the_prompt_as_its_first_message(self) -> None:
        code, out, typed = self.pi_launch("--model", "claude-code/claude-opus-5-5", "--thinking", "medium", "--skills", "wayfinder")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["agent"], out["foreground_pid"]), ("pi", 77))
        self.assertEqual(typed, ["pi", "--name", "wf-9", "--model", "claude-code/claude-opus-5-5", "--thinking", "medium",
                                 f"@{self.prompt.resolve()}"])

    def test_there_is_no_subscription_flag(self) -> None:
        # One Claude login: the launcher has no way to pick another subscription.
        done = subprocess.run(["python3", str(SCRIPT), "launch", "--name", "wf-9", "--subscription", "personal"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2)
        self.assertIn("unrecognized arguments: --subscription", done.stderr)
        self.assertFalse(self.log.exists())

    def test_pi_fork_starts_on_a_copy_of_the_session(self) -> None:
        session = self.tmp / "sessions" / "2026_abc.jsonl"
        session.parent.mkdir()
        session.write_text('{"type":"session"}\n')
        code, out, typed = self.pi_launch("--fork", str(session), "--model", "m/x")
        self.assertEqual(code, 0, out)
        self.assertEqual(typed, ["pi", "--name", "wf-9", "--fork", str(session.resolve()), "--model", "m/x",
                                 f"@{self.prompt.resolve()}"])

    def test_pi_without_a_prompt_starts_empty(self) -> None:
        code, out, typed = self.pi_launch(prompt=False)
        self.assertEqual(code, 0, out)
        self.assertEqual(typed, ["pi", "--name", "wf-9"])
        self.assertIsNone(out["prompt_file"])

    def test_pi_fork_refuses_a_missing_session_before_splitting(self) -> None:
        code, out, _ = self.pi_launch("--fork", str(self.tmp / "gone.jsonl"))
        self.assertEqual(code, 1)
        self.assertIn("not a Pi session file", out["reason"])
        self.assertFalse(self.made_any_pane())

    def test_hermes_still_needs_a_prompt_and_refuses_fork(self) -> None:
        code, out = self.run_script("launch", "--name", "wf-9")
        self.assertEqual(code, 1)
        self.assertIn("--prompt-file is required", out["reason"])
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--fork", "x.jsonl")
        self.assertEqual(code, 1)
        self.assertIn("only to a Pi session", out["reason"])

    def agy_launch(self, *extra: str) -> tuple[int, dict, str]:
        agy_fg = {"pid": 88, "name": "agy", "argv0": "agy", "cwd": str(self.cwd)}
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"}, agy_fg]
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "neon-plan", "--agent", "agy",
                                    *extra, env_extra={"HERMES_SESSION_ID": "", "PI_SESSION_ID": "pi-1"})
        typed = self.split_request()["layout"]["block"]["options"]["initial_input"] if code == 0 else ""
        return code, out, typed

    def trust_settings(self, *paths: Path | str) -> str:
        """The session-only --settings value: each path as given and resolved, without repeats."""
        trusted: list[str] = []
        for path in paths:
            for candidate in (str(path), str(Path(path).resolve())):
                if candidate not in trusted:
                    trusted.append(candidate)
        return json.dumps({"trustedWorkspaces": trusted})

    def test_agy_launch_reads_the_prompt_file_in_the_pane_shell(self) -> None:
        code, out, typed = self.agy_launch("--model", "gemini-4-neon-xhigh", "--thinking", "xhigh")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["agent"], out["foreground_pid"]), ("agy", 88))
        quoted = shlex.quote(str(self.prompt.resolve()))
        settings = self.trust_settings(self.cwd)
        self.assertEqual(typed, f'agy --model gemini-4-neon-xhigh --effort xhigh --settings {shlex.quote(settings)} '
                                f'-i "$(command cat {quoted})"\n')
        # The shell expands it to the prompt's text as one argument ($(...) drops trailing newlines).
        argv = subprocess.run(["sh", "-c", typed.replace("agy ", "cat() { echo aliased; }; printf '%s\\0' ", 1)], capture_output=True,
                              text=True, check=True).stdout.split("\0")[:-1]
        self.assertEqual(argv, ["--model", "gemini-4-neon-xhigh", "--effort", "xhigh", "--settings", settings,
                                "-i", self.prompt.read_text().rstrip("\n")])

    def test_agy_trusts_both_a_symlinked_cwd_and_its_target(self) -> None:
        target = self.tmp / "it's $HOME \"repo\""
        target.mkdir()
        link = self.tmp / "link to repo"
        link.symlink_to(target)
        code, out, typed = self.agy_launch("--cwd", str(link))
        self.assertEqual(code, 0, out)
        argv = out["argv"]
        self.assertEqual(argv[-2], "-i")
        self.assertEqual(argv[-4], "--settings")
        trusted = json.loads(argv[-3])["trustedWorkspaces"]
        self.assertEqual(trusted, list(dict.fromkeys([str(link), str(link.resolve()), str(target.resolve())])))
        self.assertIn(str(link), trusted)
        self.assertIn(str(target.resolve()), trusted)
        self.assertEqual(out["cwd"], str(target.resolve()))
        # The typed line survives the shell: --settings arrives as one argument, byte for byte.
        shown = subprocess.run(["sh", "-c", typed.replace("agy ", "printf '%s\\0' ", 1)], capture_output=True,
                               text=True, check=True).stdout.split("\0")[:-1]
        self.assertEqual(shown[:2], ["--settings", argv[-3]])

    def test_agy_refuses_an_unknown_effort_and_pi_only_flags(self) -> None:
        for extra, reason in ((["--thinking", "huge"], "--thinking for agy"), (["--skills", "x"], "do not apply"),
                              (["--fork", str(self.prompt)], "do not apply")):
            code, out, _ = self.agy_launch(*extra)
            self.assertEqual(code, 1, extra)
            self.assertIn(reason, out["reason"])
            self.assertFalse(self.made_any_pane(), extra)

    def test_agy_waits_for_agy_not_a_shell(self) -> None:
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"}]
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "neon-plan", "--agent", "agy",
                                    env_extra={"HERMES_SESSION_ID": "", "PI_SESSION_ID": "pi-1"})
        self.assertEqual(code, 1)
        self.assertIn("Antigravity did not start", out["reason"])
        self.assertIn('-i "$(command cat ', out["manual"])

    def test_pi_waits_for_pi_not_hermes(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--agent", "pi",
                                    env_extra={"HERMES_SESSION_ID": "", "PI_SESSION_ID": "pi-1"})
        self.assertEqual(code, 1)
        self.assertIn("Pi did not start", out["reason"])

    def test_hermes_refuses_pi_only_flags(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--thinking", "high")
        self.assertEqual(code, 1)
        self.assertIn("do not apply to a Hermes session", out["reason"])
        self.assertIn("Pi or Antigravity session", out["reason"])
        self.assertFalse(self.made_any_pane())

    # An Antigravity CLI orchestrator in Rex: ANTIGRAVITY_CONVERSATION_ID is its session.
    AGY_CALLER = {"HERMES_SESSION_ID": "", "PI_SESSION_ID": "", "ANTIGRAVITY_CONVERSATION_ID": "agy-conv-1"}

    def test_an_antigravity_caller_launches_agy(self) -> None:
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"},
                                             {"pid": 88, "name": "agy", "argv0": "agy", "cwd": str(self.cwd)}]
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "neon-plan", "--agent", "agy",
                                    env_extra=self.AGY_CALLER)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["agent"], out["foreground_pid"]), ("agy", 88))

    def test_an_antigravity_caller_launches_pi(self) -> None:
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"},
                                             {"pid": 77, "name": "node", "argv0": "pi", "cwd": str(self.cwd)}]
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--agent", "pi",
                                    env_extra=self.AGY_CALLER)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["agent"], out["foreground_pid"]), ("pi", 77))
        typed = self.split_request()["layout"]["block"]["options"]["initial_input"]
        self.assertEqual(shlex.split(typed), ["pi", "--name", "wf-9", f"@{self.prompt.resolve()}"])

    def test_an_antigravity_caller_whoami(self) -> None:
        code, out = self.run_script("whoami", env_extra=self.AGY_CALLER)
        self.assertEqual(code, 0, out)
        self.assertEqual((out["session_id"], out["pane_id"]), ("agy-conv-1", "block:me"))

    def test_an_antigravity_caller_cannot_fork(self) -> None:
        session = self.tmp / "s.jsonl"
        session.write_text('{"type":"session"}\n')
        for agent in ("pi", "agy"):
            with self.subTest(agent=agent):
                code, out = self.run_script("launch", "--name", "wf-9", "--agent", agent, "--fork", str(session),
                                            env_extra=self.AGY_CALLER)
                self.assertEqual(code, 1, out)
                self.assertIn("--fork", out["reason"])
                self.assertIn("Antigravity caller", out["reason"])
        self.assertFalse(self.made_any_pane())

    def test_no_caller_session_names_all_three_variables(self) -> None:
        code, out = self.run_script("whoami", env_extra={"HERMES_SESSION_ID": ""})
        self.assertEqual(code, 1)
        for var in ("HERMES_SESSION_ID", "PI_SESSION_ID", "ANTIGRAVITY_CONVERSATION_ID"):
            self.assertIn(var, out["reason"])
        self.assertEqual(self.calls(), [])

    def test_omitted_agent_is_the_primary_harness(self) -> None:
        fg = {"agy": {"pid": 88, "name": "agy", "argv0": "agy"}, "pi": {"pid": 77, "name": "node", "argv0": "pi"}}
        for primary in ("agy", "pi"):
            with self.subTest(primary=primary):
                write_config(self.config, primary)
                self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"}, fg[primary]]
                code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9",
                                            env_extra=self.AGY_CALLER)
                self.assertEqual(code, 0, out)
                self.assertEqual((out["agent"], out["argv"][0]), (primary, primary))

    def test_omitted_agent_refuses_a_missing_invalid_or_unsupported_config(self) -> None:
        bad = self.tmp / "bad.json"
        bad.write_text("{not json")
        unsupported = write_config(self.tmp / "claude.json", "claude")
        for path, reason in ((self.tmp / "missing.json", "agent config is invalid"),
                             (bad, "agent config is invalid"),
                             (unsupported, "'claude' is not one this helper starts")):
            with self.subTest(path=path.name):
                code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9",
                                            env_extra={**self.AGY_CALLER, "AGENT_CONFIG_PATH": str(path)})
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out["reason"])
        self.assertEqual(self.calls(), [])

    def test_an_explicit_agent_ignores_a_broken_config(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--agent", "hermes",
                                    "--dry-run", env_extra={"AGENT_CONFIG_PATH": str(self.tmp / "missing.json")})
        self.assertEqual(code, 0, out)
        self.assertEqual(out["agent"], "hermes")

    def test_dry_run_plan_includes_the_typed_command(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "neon-plan", "--agent", "agy",
                                    "--dry-run", env_extra=self.AGY_CALLER)
        self.assertEqual(code, 0, out)
        quoted = shlex.quote(str(self.prompt.resolve()))
        settings = shlex.quote(self.trust_settings(self.cwd))
        self.assertEqual(out["command"], f'agy --settings {settings} -i "$(command cat {quoted})"')
        self.assertFalse(self.made_any_pane())
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual(shlex.split(out["command"]), out["argv"])

    def test_focus_flag(self) -> None:
        self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--focus")
        self.assertTrue(self.split_request()["focus"])

    def test_tab_opens_a_new_window_left_for_pi_to_name(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--tab",
                                    env_extra={"REX_SESSION": ""})
        self.assertEqual(code, 0, out)
        self.assertEqual((out["placement"], out["window"], out["pane"], out["foreground_pid"]),
                         ("tab", "window:new", "block:new", 42))
        self.assertNotIn("tab_label", out)
        call = self.api_call("session.new_window")
        self.assertEqual(call[3], "block:me")
        req = self.tab_request()
        self.assertEqual(set(req), {"focus", "layout"})
        self.assertFalse(req["focus"])
        block = req["layout"]["block"]
        self.assertEqual((block["flavor"], block["label"], block["options"]["cwd"]),
                         ("com.superlogical.terminal.shell", "wf-9", str(self.cwd)))
        self.assertTrue(block["options"]["initial_input"].endswith("\n"))
        self.assertFalse(any(c[:3] == ["api", "call", "-s"] and c[4] == "session.new_split" for c in self.calls()))

    def test_tab_label_names_the_tab(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--tab",
                                    "--tab-label", "My Tab")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["placement"], out["tab_label"]), ("tab", "My Tab"))
        self.assertEqual(self.tab_request()["window_label"], "My Tab")

    def test_tab_label_alone_implies_a_tab(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--tab-label", "My Tab")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["placement"], "tab")
        self.assertEqual(self.tab_request()["window_label"], "My Tab")

    def test_tab_focus(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--tab", "--focus")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.tab_request()["focus"])

    def test_tab_dry_run_opens_nothing(self) -> None:
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--tab",
                                    "--tab-label", "My Tab", "--dry-run")
        self.assertEqual(code, 0, out)
        self.assertEqual((out["launched"], out["placement"], out["tab_label"]), (False, "tab", "My Tab"))
        self.assertFalse(self.made_any_pane())

    def test_refuses_bad_tab_labels_before_opening_anything(self) -> None:
        for label, reason in (("", "empty"), ("  ", "empty"), ("-x", "start with"), ("a\tb", "control"), ("a\nb", "control")):
            with self.subTest(label=label):
                code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9",
                                            f"--tab-label={label}")
                self.assertEqual(code, 1, out)
                self.assertIn(reason, out["reason"])
        self.assertEqual(self.calls(), [])

    def test_cwd_override(self) -> None:
        other = self.tmp / "other"
        other.mkdir()
        self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9", "--cwd", str(other))
        self.assertEqual(self.split_request()["layout"]["block"]["options"]["cwd"], str(other.resolve()))

    def test_hermes_never_starting_keeps_the_pane_and_prints_the_manual_command(self) -> None:
        self.state["blocks"]["block:new"] = [{"pid": 40, "name": "zsh", "argv0": "-zsh"}]
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9")
        self.assertEqual(code, 1)
        self.assertEqual(out["pane"], "block:new")
        self.assertIn("--query-file", out["manual"])
        self.assertFalse(any("close" in c for c in self.calls()))

    def test_refuses_bad_inputs_before_splitting(self) -> None:
        empty = self.tmp / "empty.md"
        empty.write_text("  \n")
        for args, reason in (
            (["--prompt-file", str(self.prompt), "--name", "Bad Name"], "agent name"),
            (["--prompt-file", str(self.tmp / "missing.md"), "--name", "ok"], "does not exist"),
            (["--prompt-file", str(empty), "--name", "ok"], "empty"),
        ):
            with self.subTest(reason=reason):
                code, out = self.run_script("launch", *args)
                self.assertEqual(code, 1)
                self.assertIn(reason, out["reason"])
        self.assertEqual(self.calls(), [])


# `ps -t TTY` lists the TTY's processes; `ps -ww -o ppid=,args= -p PID` (terminal_host's Rex server
# discovery) answers from state["procs"] and fails for any other PID, so no test reads the real tree.
FAKE_PS_TTY = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import json, os, sys
    state = json.load(open(os.environ["FAKE_STATE"]))
    if "-t" in sys.argv:
        for line in state.get("tty_procs", {}).get(sys.argv[sys.argv.index("-t") + 1], []):
            print(line)
    elif "-p" in sys.argv:
        proc = state.get("procs", {}).get(sys.argv[sys.argv.index("-p") + 1])
        if not proc:
            sys.exit(1)
        print(f"{proc[0]:5d} {proc[1]}")
    """
)
CUSTOM_SERVER = "unix:///Users/me/.local/state/pi-durable/sgg-rex/server.sock"
SERVER_ARGS = f"/Users/me/Library/Application Support/Rex Server.app/Contents/MacOS/rex server run --listen {CUSTOM_SERVER}"


class GatewayAdoptionTest(unittest.TestCase):
    """The helper runs under the Hermes gateway, with no host variables of its own.

    A real child process stands in for this session's Hermes chat, so its
    environment is read from the kernel exactly as it would be live, including
    a REX_BIN_DIR with spaces in it, as the Rex app sets it.
    """

    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="next-session-gw-test-"))
        self.bin_dir = self.tmp / "bin"
        self.bin_dir.mkdir()
        ps = self.bin_dir / "ps"
        ps.write_text(FAKE_PS_TTY)
        ps.chmod(0o755)
        self.rex_dir = self.tmp / "Application Support" / "Rex Server.app" / "Contents" / "MacOS"
        self.rex_dir.mkdir(parents=True)
        rex = self.rex_dir / "rex"
        rex.write_text(FAKE_REX)
        rex.chmod(0o755)
        self.home = self.tmp / "hermes"
        (self.home / "terminal-sessions").mkdir(parents=True)
        (self.home / "terminal-sessions" / "tty-dev-ttys003").write_text(json.dumps({"session_id": SESSION, "cwd": "/", "ts": 1}))
        self.cwd = self.tmp / "work"
        self.cwd.mkdir()
        self.prompt = self.tmp / "prompt.md"
        self.prompt.write_text("Work the map.\n")
        self.log = self.tmp / "rex.log"
        self.server_log = self.tmp / "rex-server.log"
        self.children: list[subprocess.Popen] = []
        hermes_fg = {"pid": 42, "name": "python3.14", "argv0": "/Users/me/.hermes/tools/python/bin/python3", "cwd": str(self.cwd)}
        self.state = {"blocks": {"block:me": [hermes_fg], "block:new": [hermes_fg]}, "tty_procs": {}}

    def tearDown(self) -> None:
        for child in self.children:
            child.kill()
            child.wait()

    def chat_process(self, host_env: dict) -> int:
        env = {k: v for k, v in os.environ.items() if not k.startswith("REX_")}
        env.update(host_env)
        child = subprocess.Popen(["python3", "-c", "import time; time.sleep(60)"], env=env)
        self.children.append(child)
        return child.pid

    def rex_env(self) -> dict:
        return {"REX_SESSION": "session:s1", "REX_BLOCK": "block:me", "REX_BIN_DIR": str(self.rex_dir),
                "REX_SERVER": "unix:///Users/me/Library/Application%20Support/rex/server.sock"}

    def on_tty(self, *lines: str) -> None:
        self.state["tty_procs"]["ttys003"] = list(lines)

    def run_script(self, *args: str, env_extra: dict | None = None) -> tuple[int, dict]:
        state = self.tmp / "state.json"
        state.write_text(json.dumps(self.state))
        env = {k: v for k, v in os.environ.items() if not k.startswith(AMBIENT)}
        env.update({"PATH": f"{self.bin_dir}:/usr/bin:/bin", "HERMES_SESSION_ID": SESSION, "HERMES_HOME": str(self.home),
                    "AGENT_CONFIG_PATH": str(write_config(self.tmp / "agent-config.json", "hermes")),
                    "FAKE_STATE": str(state), "FAKE_LOG": str(self.log), "NEXT_SESSION_REX_START_TIMEOUT": "3",
                    "FAKE_SERVER_LOG": str(self.server_log), **(env_extra or {})})
        done = subprocess.run(["python3", str(SCRIPT), *args], capture_output=True, text=True, env=env, timeout=60)
        return done.returncode, json.loads(done.stdout)

    def test_adopts_rex_variables_with_spaces_from_the_sessions_hermes_process(self) -> None:
        chat = self.chat_process(self.rex_env())
        self.on_tty("  500     1 -zsh", f"{chat:5d}   500 /Users/me/.hermes/tools/python/bin/python3 -I -c import os",
                    f"  777 {chat:5d} /Users/me/.hermes/tools/python/bin/python3 -m some_mcp_server")
        code, out = self.run_script("launch", "--prompt-file", str(self.prompt), "--name", "wf-9")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["host_env_from"], {"tty": "ttys003", "pid": chat})
        self.assertEqual((out["host"], out["caller_pane"], out["pane"]), ("rex", "block:me", "block:new"))
        split = next(c for c in [json.loads(l) for l in self.log.read_text().splitlines()]
                     if c[:3] == ["api", "call", "-s"] and c[4] == "session.new_split")
        self.assertEqual(split[3], "session:s1")

    def test_discovers_rex_server_from_the_hermes_process_when_the_pane_lacks_it(self) -> None:
        host_env = {k: v for k, v in self.rex_env().items() if k != "REX_SERVER"}
        chat = self.chat_process(host_env)
        self.on_tty(f"{chat:5d}   500 /Users/me/.hermes/tools/python/bin/python3 -I -c import os")
        # The Hermes chat runs in a shell in a pane of the custom server.
        self.state["procs"] = {str(chat): [500, "/Users/me/.hermes/tools/python/bin/python3"],
                               "500": [900, "-zsh"], "900": [1, SERVER_ARGS]}
        code, out = self.run_script("whoami")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["host_env_from"], {"tty": "ttys003", "pid": chat})
        servers = self.server_log.read_text().splitlines() if self.server_log.exists() else []
        self.assertTrue(servers)
        self.assertEqual({json.loads(s) for s in servers}, {CUSTOM_SERVER})

    def test_never_takes_the_gateways_rex_server_after_adoption(self) -> None:
        # The adopted Hermes pane runs under the default server (`rex server run`, no --listen);
        # the helper itself runs under the gateway, whose ancestor is a different custom server.
        host_env = {k: v for k, v in self.rex_env().items() if k != "REX_SERVER"}
        chat = self.chat_process(host_env)
        self.on_tty(f"{chat:5d}   500 /Users/me/.hermes/tools/python/bin/python3 -I -c import os")
        self.state["procs"] = {
            str(chat): [500, "/Users/me/.hermes/tools/python/bin/python3"],
            "500": [900, "-zsh"],
            "900": [1, "rex server run"],
            str(os.getpid()): [1, "rex server run --listen unix:///wrong-gateway.sock"],
        }
        code, out = self.run_script("whoami")
        self.assertEqual(code, 0, out)
        self.assertEqual(out["host_env_from"], {"tty": "ttys003", "pid": chat})
        servers = [json.loads(s) for s in self.server_log.read_text().splitlines()] if self.server_log.exists() else []
        self.assertTrue(servers)
        self.assertEqual(set(servers), {None})

    def test_refuses_two_hermes_processes_on_the_tty(self) -> None:
        first, second = self.chat_process(self.rex_env()), self.chat_process(self.rex_env())
        self.on_tty(f"{first} 1 /Users/me/.hermes/tools/python/bin/python3", f"{second} 1 /Users/me/.hermes/tools/python/bin/python3")
        code, out = self.run_script("whoami")
        self.assertEqual(code, 1)
        self.assertIn("not running inside Rex", out["reason"])
        self.assertIn("no single Hermes process", out["lookup"])
        self.assertEqual(out["pids"], sorted([first, second]))

    def test_refuses_when_the_hermes_process_is_outside_rex(self) -> None:
        chat = self.chat_process({})
        self.on_tty(f"{chat} 1 /Users/me/.hermes/tools/python/bin/python3")
        code, out = self.run_script("whoami")
        self.assertEqual(code, 1)
        self.assertIn("not running inside Rex", out["reason"])

    def test_refuses_without_a_tty_record(self) -> None:
        code, out = self.run_script("whoami", env_extra={"HERMES_SESSION_ID": "local-missing"})
        self.assertEqual(code, 1)
        self.assertIn("not running inside Rex", out["reason"])
        self.assertIn("TTY", out["lookup"])

    def test_a_missing_host_binary_is_a_refusal_not_a_traceback(self) -> None:
        code, out = self.run_script("whoami", env_extra={**self.rex_env(), "REX_BIN": str(self.tmp / "no" / "rex")})
        self.assertEqual(code, 1)
        self.assertIn("cannot run", out["reason"])
        self.assertIn("No such file", out["error"])


class TerminalHostTest(unittest.TestCase):
    def setUp(self) -> None:
        import sys
        sys.path.insert(0, str(REPO_ROOT / "dot-agents" / "lib"))
        import terminal_host
        self.th = terminal_host

    def test_only_rex_variables_identify_a_host(self) -> None:
        self.assertEqual(self.th.HOST_PREFIXES, ("REX_",))

    def test_rex_needs_only_the_block(self) -> None:
        self.assertEqual(self.th.detect({"REX_BLOCK": "block:b", "REX_BIN": "/r/rex"}),
                         self.th.Host("rex", "block:b", "block:b", "/r/rex"))

    def test_a_legacy_rex_session_takes_precedence(self) -> None:
        host = self.th.detect({"REX_BLOCK": "block:b", "REX_SESSION": "session:s", "REX_BIN": "/r/rex"})
        self.assertEqual((host.kind, host.pane, host.session, host.binary), ("rex", "block:b", "session:s", "/r/rex"))

    def test_no_block_no_host(self) -> None:
        self.assertIsNone(self.th.detect({"REX_SESSION": "session:s", "REX_BIN": "/r/rex"}))
        self.assertIsNone(self.th.detect({"REX_BLOCK": "", "REX_SESSION": "session:s"}))

    def test_nothing(self) -> None:
        self.assertIsNone(self.th.detect({}))

    def test_cli_prints_host_variables_exactly_even_with_spaces(self) -> None:
        spaced = "/Users/me/Library/Application Support/x/Rex Server.app/Contents/MacOS"
        env = {k: v for k, v in os.environ.items() if not k.startswith("REX_")}
        env.update({"REX_BIN_DIR": spaced, "REX_BLOCK": "block:b", "UNRELATED": "x y"})
        child = subprocess.Popen(["python3", "-c", "import time; time.sleep(60)"], env=env)
        try:
            done = subprocess.run(["python3", str(REPO_ROOT / "dot-agents" / "lib" / "terminal_host.py"), str(child.pid)],
                                  capture_output=True, text=True, timeout=30)
        finally:
            child.kill()
            child.wait()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout), {"REX_BIN_DIR": spaced, "REX_BLOCK": "block:b"})


if __name__ == "__main__":
    unittest.main()
