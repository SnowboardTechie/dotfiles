#!/usr/bin/env python3
"""Tests for dot-agents/lib/terminal_host.py's Rex server discovery.

A custom Rex server (`rex server run --listen unix://...`) started without REX_SERVER
leaves REX_SERVER unset in its panes. These cover how the helper finds the endpoint
from the nearest `rex ... server run` ancestor, mirroring dot-agents/lib/rex-namer.ts.
Process lookups are injected or come from a fake `ps`, so nothing reads the real
process tree (these tests may themselves run inside a custom Rex host).

Run: python3 tests/test-terminal-host.py
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import textwrap
import time
import unittest
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parents[1]
LIB = REPO_ROOT / "dot-agents" / "lib"
CLI = LIB / "terminal_host.py"
sys.path.insert(0, str(LIB))
import terminal_host  # noqa: E402

APP_REX = "/Users/me/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
SOCK = "unix:///Users/me/.local/state/pi-durable/sgg-rex/server.sock"


def table_lookup(table: dict[int, tuple[int, str]], calls: list[int] | None = None):
    def lookup(pid: int):
        if calls is not None:
            calls.append(pid)
        return table.get(pid)
    return lookup


class ParseRexServerListenTests(unittest.TestCase):
    parse = staticmethod(terminal_host.parse_rex_server_listen)

    def test_bare_rex_with_listen(self) -> None:
        self.assertEqual(self.parse(f"rex server run --listen {SOCK}"), {"listen": SOCK})

    def test_listen_equals(self) -> None:
        self.assertEqual(self.parse(f"rex server run --listen={SOCK}"), {"listen": SOCK})

    def test_absolute_path_with_spaces(self) -> None:
        self.assertEqual(self.parse(f"{APP_REX} server run --listen {SOCK}"), {"listen": SOCK})

    def test_global_flags_before_server(self) -> None:
        for flags in ("--autostart=false", "-v", "--timeout 5s", "--timeout=5s", "-v --autostart=false --timeout 5s"):
            with self.subTest(flags=flags):
                self.assertEqual(self.parse(f"{APP_REX} {flags} server run --listen {SOCK}"), {"listen": SOCK})

    def test_trailing_flags_end_the_endpoint(self) -> None:
        self.assertEqual(self.parse(f"rex server run --listen {SOCK} --foreground"), {"listen": SOCK})
        self.assertEqual(self.parse(f"rex server run --listen={SOCK} -v"), {"listen": SOCK})
        self.assertEqual(self.parse(f"rex server run -v --listen {SOCK} --log-level debug"), {"listen": SOCK})

    def test_endpoint_with_percent_escapes_and_spaces(self) -> None:
        escaped = "unix:///Users/me/Library/Application%20Support/rex/server.sock"
        spaced = "unix:///Users/me/Library/Application Support/rex/server.sock"
        self.assertEqual(self.parse(f"rex server run --listen {escaped}"), {"listen": escaped})
        self.assertEqual(self.parse(f"rex server run --listen {spaced}"), {"listen": spaced})
        self.assertEqual(self.parse(f"rex server run --listen {spaced} -v"), {"listen": spaced})

    def test_server_without_listen(self) -> None:
        self.assertEqual(self.parse("rex server run"), {"listen": None})
        self.assertEqual(self.parse(f"{APP_REX} server run --foreground"), {"listen": None})
        self.assertEqual(self.parse("rex server run --listen"), {"listen": None})

    def test_rejects_other_commands(self) -> None:
        for args in (
            "zsh -c rex server run --listen unix:///x.sock",
            "/bin/zsh -c rex server run --listen unix:///x.sock",
            "grep rex server run",
            "python3 -c 'rex server run --listen unix:///x.sock'",
            f"/usr/bin/python3 {APP_REX} server run --listen {SOCK}",
            "/bin/sh -c '/opt/rex server run'",
            "rex whoami --json",
            "rex server status",
            "rexd server run --listen unix:///x.sock",
            "/usr/local/bin/notrex server run",
            "",
        ):
            with self.subTest(args=args):
                self.assertIsNone(self.parse(args))

    def test_many_flags_do_not_backtrack_catastrophically(self) -> None:
        adversarial = "rex " + " ".join(["-a b"] * 40) + " servers run"
        start = time.monotonic()
        self.assertIsNone(self.parse(adversarial))
        spaced = "/" + "a " * 3000 + "x"
        self.assertIsNone(self.parse(spaced))
        self.assertLess(time.monotonic() - start, 1.0)


class DiscoverRexServerTests(unittest.TestCase):
    def test_direct_parent(self) -> None:
        lookup = table_lookup({100: (1, f"rex server run --listen {SOCK}")})
        self.assertEqual(terminal_host.discover_rex_server(100, lookup), SOCK)

    def test_multi_hop(self) -> None:
        lookup = table_lookup({
            300: (200, "python3 dual_review_runner.py doctor"),
            200: (150, "-zsh"),
            150: (100, "pi --name x"),
            100: (1, f"{APP_REX} --autostart=false server run --listen={SOCK}"),
        })
        self.assertEqual(terminal_host.discover_rex_server(300, lookup), SOCK)

    def test_stops_at_the_nearest_server_without_listen(self) -> None:
        calls: list[int] = []
        lookup = table_lookup({
            300: (200, "-zsh"),
            200: (100, "rex server run"),
            100: (1, f"rex server run --listen {SOCK}"),
        }, calls)
        self.assertIsNone(terminal_host.discover_rex_server(300, lookup))
        self.assertEqual(calls, [300, 200])

    def test_cycle(self) -> None:
        calls: list[int] = []
        lookup = table_lookup({10: (20, "a"), 20: (10, "b")}, calls)
        self.assertIsNone(terminal_host.discover_rex_server(10, lookup))
        self.assertEqual(calls, [10, 20])

    def test_depth_cap_is_sixteen(self) -> None:
        table = {pid: (pid + 1, "sh") for pid in range(2, 40)}
        table[18] = (1, f"rex server run --listen {SOCK}")  # the 17th ancestor
        calls: list[int] = []
        self.assertIsNone(terminal_host.discover_rex_server(2, table_lookup(table, calls)))
        self.assertEqual(len(calls), 16)
        table[17] = (1, f"rex server run --listen {SOCK}")  # the 16th
        self.assertEqual(terminal_host.discover_rex_server(2, table_lookup(table)), SOCK)

    def test_lookup_failure_fails_open(self) -> None:
        self.assertIsNone(terminal_host.discover_rex_server(300, table_lookup({300: (200, "sh")})))
        self.assertIsNone(terminal_host.discover_rex_server(300, lambda pid: None))

    def test_pid_one_and_zero_are_never_looked_up(self) -> None:
        calls: list[int] = []
        self.assertIsNone(terminal_host.discover_rex_server(1, table_lookup({}, calls)))
        self.assertIsNone(terminal_host.discover_rex_server(0, table_lookup({}, calls)))
        self.assertEqual(calls, [])

    def test_defaults_to_the_parent_pid(self) -> None:
        calls: list[int] = []
        terminal_host.discover_rex_server(lookup=table_lookup({}, calls))
        self.assertEqual(calls, [os.getppid()])


class PsProcessTests(unittest.TestCase):
    def run_with_ps(self, script: str, pid: int = 123):
        with tempfile.TemporaryDirectory() as tmp:
            ps = Path(tmp) / "ps"
            ps.write_text("#!/bin/sh\n" + script)
            ps.chmod(0o755)
            with mock.patch.dict(os.environ, {"PATH": f"{tmp}:/usr/bin:/bin"}):
                return terminal_host.ps_process(pid)

    def test_parses_ppid_and_args(self) -> None:
        self.assertEqual(self.run_with_ps(f"printf '\\n   42 {APP_REX} server run  \\n'"),
                         (42, f"{APP_REX} server run"))

    def test_non_utf8_argv_decodes_lossily(self) -> None:
        found = self.run_with_ps("printf '   42 cmd bad\\377arg\\n'")
        self.assertIsNotNone(found)
        self.assertEqual(found[0], 42)
        self.assertTrue(found[1].startswith("cmd bad"))
        self.assertIn("\ufffd", found[1])

    def test_fails_open(self) -> None:
        self.assertIsNone(self.run_with_ps("exit 1"))
        self.assertIsNone(self.run_with_ps("echo garbage"))
        self.assertIsNone(self.run_with_ps(""))
        with mock.patch.object(terminal_host.subprocess, "run", side_effect=OSError("nope")):
            self.assertIsNone(terminal_host.ps_process(1))
        with mock.patch.object(terminal_host.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired(["ps"], 2)):
            self.assertIsNone(terminal_host.ps_process(1))

    def test_reads_a_real_process(self) -> None:
        found = terminal_host.ps_process(os.getpid())
        self.assertIsNotNone(found)
        self.assertEqual(found[0], os.getppid())


class RexEnvTests(unittest.TestCase):
    def never(self):
        self.fail("discover must not be called")

    def test_keeps_existing_rex_server(self) -> None:
        env = terminal_host.rex_env({"REX_SERVER": "unix:///set.sock", "A": "1"}, discover=self.never)
        self.assertEqual(env, {"REX_SERVER": "unix:///set.sock", "A": "1"})

    def test_explicit_server_wins_without_discovery(self) -> None:
        env = terminal_host.rex_env({"REX_SERVER": "unix:///old.sock"}, server="  unix:///new.sock ",
                                    discover=self.never)
        self.assertEqual(env["REX_SERVER"], "unix:///new.sock")

    def test_fills_unset_or_blank_from_discovery(self) -> None:
        self.assertEqual(terminal_host.rex_env({}, discover=lambda: SOCK)["REX_SERVER"], SOCK)
        self.assertEqual(terminal_host.rex_env({"REX_SERVER": " "}, discover=lambda: SOCK)["REX_SERVER"], SOCK)
        self.assertEqual(terminal_host.rex_env({}, server=" ", discover=lambda: SOCK)["REX_SERVER"], SOCK)

    def test_nothing_discovered_leaves_it_unset(self) -> None:
        self.assertNotIn("REX_SERVER", terminal_host.rex_env({"A": "1"}, discover=lambda: None))
        self.assertNotIn("REX_SERVER", terminal_host.rex_env({}, discover=lambda: "  "))

    def test_copies_and_never_mutates(self) -> None:
        base = {"A": "1"}
        out = terminal_host.rex_env(base, discover=lambda: SOCK)
        self.assertEqual(base, {"A": "1"})
        self.assertIsInstance(out, dict)

    def test_defaults_to_os_environ(self) -> None:
        with mock.patch.dict(os.environ, {"REX_SERVER": "unix:///env.sock", "MARK": "x"}):
            env = terminal_host.rex_env(discover=self.never)
        self.assertEqual((env["REX_SERVER"], env["MARK"]), ("unix:///env.sock", "x"))


class DetectAndHostEnvTests(unittest.TestCase):
    def test_existing_rex_server_skips_discovery(self) -> None:
        host = terminal_host.detect({"REX_BLOCK": "block:b", "REX_BIN": "/r/rex", "REX_SERVER": SOCK},
                                    discover_server=lambda: self.fail("no discovery"))
        self.assertEqual(host.server, SOCK)
        self.assertEqual(host.env({})["REX_SERVER"], SOCK)

    def test_unset_rex_server_uses_discover_server(self) -> None:
        host = terminal_host.detect({"REX_BLOCK": "block:b", "REX_BIN": "/r/rex"}, discover_server=lambda: f" {SOCK} ")
        self.assertEqual(host, terminal_host.Host("rex", "block:b", "block:b", "/r/rex", SOCK))
        self.assertEqual(host.env({"A": "1"}), {"A": "1", "REX_SERVER": SOCK})

    def test_synthetic_env_never_walks_ps(self) -> None:
        with mock.patch.object(terminal_host, "ps_process", side_effect=AssertionError("walked ps")), \
             mock.patch.object(terminal_host, "discover_rex_server", side_effect=AssertionError("discovered")):
            host = terminal_host.detect({"REX_BLOCK": "block:b", "REX_BIN": "/r/rex"})
        self.assertIsNone(host.server)
        self.assertEqual(host, terminal_host.Host("rex", "block:b", "block:b", "/r/rex"))

    def test_host_env_never_discovers(self) -> None:
        host = terminal_host.Host("rex", "block:b", "block:b", "/r/rex")
        with mock.patch.object(terminal_host, "discover_rex_server", side_effect=AssertionError("discovered")):
            self.assertNotIn("REX_SERVER", host.env({"A": "1"}))
            self.assertEqual(host.env({"REX_SERVER": "unix:///kept.sock"})["REX_SERVER"], "unix:///kept.sock")

    def test_real_environment_discovers_when_unset(self) -> None:
        with mock.patch.dict(os.environ, {"REX_BLOCK": "block:b", "REX_BIN": "/r/rex"}), \
             mock.patch.object(terminal_host, "discover_rex_server", return_value=SOCK):
            os.environ.pop("REX_SERVER", None)
            self.assertEqual(terminal_host.detect().server, SOCK)

    def test_no_block_no_host_and_no_discovery(self) -> None:
        self.assertIsNone(terminal_host.detect({"REX_SERVER": SOCK}, discover_server=lambda: self.fail("x")))


FAKE_PS = textwrap.dedent(
    """\
    #!/usr/bin/env python3
    import os, sys
    pid = sys.argv[sys.argv.index("-p") + 1]
    listen = os.environ.get("FAKE_PS_LISTEN", "")
    if pid == os.environ.get("FAKE_PS_FAIL_PID"):
        sys.exit(1)
    print("    1 rex server run --listen " + listen if listen else "    1 /sbin/launchd")
    """
)


class CliTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="terminal-host-")
        self.addCleanup(tmp.cleanup)
        self.bin = Path(tmp.name)
        (self.bin / "ps").write_text(FAKE_PS)
        (self.bin / "ps").chmod(0o755)

    def run_cli(self, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
        run_env = {k: v for k, v in os.environ.items() if not k.startswith(("REX_", "FAKE_"))}
        run_env["PATH"] = f"{self.bin}:/usr/bin:/bin"
        run_env.update(env or {})
        return subprocess.run([sys.executable, str(CLI), *args], capture_output=True, text=True, env=run_env,
                              timeout=30)

    def test_server_discovers_from_the_parent_chain(self) -> None:
        done = self.run_cli("server", env={"FAKE_PS_LISTEN": SOCK})
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, SOCK + "\n", ""))

    def test_server_prefers_rex_server(self) -> None:
        done = self.run_cli("server", env={"REX_SERVER": " unix:///set.sock ", "FAKE_PS_LISTEN": SOCK})
        self.assertEqual((done.returncode, done.stdout), (0, "unix:///set.sock\n"))

    def test_server_prints_nothing_when_none_found(self) -> None:
        done = self.run_cli("server")
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_server_for_a_pid(self) -> None:
        done = self.run_cli("server", "4242", env={"FAKE_PS_LISTEN": SOCK, "REX_SERVER": "unix:///ignored.sock"})
        self.assertEqual((done.returncode, done.stdout), (0, SOCK + "\n"))
        done = self.run_cli("server", "4242", env={"FAKE_PS_LISTEN": SOCK, "FAKE_PS_FAIL_PID": "4242"})
        self.assertEqual((done.returncode, done.stdout), (0, ""))

    def test_invalid_arguments_exit_nonzero(self) -> None:
        for args in (("server", "abc"), ("server", "1", "2"), ("abc",), ()):
            with self.subTest(args=args):
                done = self.run_cli(*args)
                self.assertNotEqual(done.returncode, 0)
                self.assertIn("usage", done.stderr)
                self.assertEqual(done.stdout, "")

    def test_pid_mode_is_unchanged(self) -> None:
        done = self.run_cli(str(os.getpid()))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.strip().startswith("{"))


if __name__ == "__main__":
    unittest.main()
