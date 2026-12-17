#!/usr/bin/env python3
"""Start the next Hermes, Pi or Antigravity session beside the calling session, or in a new tab.

Works inside Rex; ``dot-agents/lib/terminal_host.py`` detects it.

Every Rex pane exports its own ``REX_BLOCK``, so the caller is that block. It
must still exist on the server. ``REX_SESSION`` is not needed: Rex stopped
exporting it in new panes, and ``rex api call -s BLOCK`` attaches to the session
holding that block and adds its ``session_id`` to the request. ``whoami`` reads
the real session ID from ``rex whoami --json``. The new pane is a shell with the hermes command
typed into it, so a shell remains when Hermes exits. The launch is confirmed
only once a Hermes process is the new pane's foreground.

The new session is ``hermes chat --query-file <prompt>``: on a real TTY the file
seeds the interactive session as its first turn, verbatim. Only the file's path
reaches a shell, quoted. By default the pane is split to the right (a vertical
divider). ``--tab`` opens the session in a new Rex tab of the same Rex session
instead; ``--tab-label L`` names that tab (and implies ``--tab``). Without a
label Rex gives the tab a placeholder name, which Pi's ``pi-rex`` extension
replaces with one drawn from the prompt. Focus stays where it was unless
``--focus`` is given.

The caller is the session running this helper: a Hermes session
(``HERMES_SESSION_ID``), a Pi session (``PI_SESSION_ID``) or an Antigravity CLI
session (``ANTIGRAVITY_CONVERSATION_ID``), checked in that order. The caller
only proves the helper runs inside an agent session; the session it starts is
``--agent``. When ``--agent`` is omitted it is ``primary_harness`` from
``dot-agents/agent-config.json`` (``dot-agents/lib/agent_config.py``; set
``AGENT_CONFIG_PATH`` to read another file). A missing or invalid file, or a
``primary_harness`` this helper can't start, is a refusal: there is no fallback.

``--agent pi`` starts ``pi --name N [--model M] [--thinking T] @<prompt>``: the
file is the first message. There is one Claude login, so nothing picks a
subscription. Pi finds its own skills, so ``--skills`` is not passed on.
``--fork <session file>`` starts the new Pi on a copy of that session
(``pi --fork``), so it carries the conversation so far; only a Pi caller can
fork, since only a Pi conversation is a Pi session file. For Pi the prompt file
is optional: without one the new session waits for input.

``--agent agy`` starts the Antigravity CLI:
``agy [--model M] [--effort T] -i <prompt text>``, which runs the prompt as the
first turn and keeps the session open. ``--thinking`` maps to agy's
``--effort`` (``none|low|medium|high|xhigh|max``). agy has no prompt-file
option, so the pane's shell reads the file into the argument
(``-i "$(command cat <prompt>)"``, so an interactive ``cat`` alias can't change
the text); only the quoted path is typed. ``--fork`` and ``--skills`` do not
apply.

``--agent hermes`` starts ``hermes chat --query-file <prompt>`` (above); it needs
a prompt file and takes ``--skills`` but not ``--model``, ``--thinking`` or
``--fork``.

Commands:
  whoami                       print this session's id and Rex pane
  launch [--prompt-file F] --name N [--cwd D] [--skills S] [--focus] [--dry-run]
         [--tab] [--tab-label L]
         [--agent hermes|pi|agy] [--model M] [--thinking T]
         [--fork SESSION_FILE]

Gateway: when a Hermes caller has no REX_* variables (the agent's commands run
under the Hermes gateway, not in the pane), they are adopted from the one
Hermes process on this session's recorded TTY (``$HERMES_HOME/terminal-sessions``),
read exactly from the kernel. ``host_env_from`` in the output names that TTY and
pid.

Environment: HERMES_SESSION_ID, PI_SESSION_ID or ANTIGRAVITY_CONVERSATION_ID (one
required), AGENT_CONFIG_PATH, HERMES_HOME (default ~/.hermes), REX_BIN (default
``rex`` on PATH, then ``$REX_BIN_DIR/rex``). Exit 0 on success, 1 on a refusal or
a failed step, with one JSON object on stdout either way.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import agent_config  # noqa: E402
import terminal_host  # noqa: E402

NAME = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
TTY_RECORD = re.compile(r"^tty-dev-(tty[A-Za-z0-9]+)$")
MAX_PROMPT_BYTES = 64 * 1024
REX_START_TIMEOUT_S = float(os.environ.get("NEXT_SESSION_REX_START_TIMEOUT", "60"))
SHELL_FLAVOR = "com.superlogical.terminal.shell"
# The sessions this helper starts, and the names its messages use for them.
AGENT_NAMES = {"hermes": "Hermes", "pi": "Pi", "agy": "Antigravity"}
AGY_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
# Caller session variables, in the order they are checked, and the harness each names.
CALLER_SESSION_VARS = (("HERMES_SESSION_ID", "hermes"), ("PI_SESSION_ID", "pi"),
                       ("ANTIGRAVITY_CONVERSATION_ID", "agy"))


class Refused(Exception):
    """A precondition failed; nothing past the failing step was done."""

    def __init__(self, reason: str, **detail: object) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class CannotRun(Refused):
    """The host's binary couldn't be started at all: nothing about panes is known."""


def run_host(exe: str, args: tuple[str, ...], timeout: int,
             env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    try:
        return subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout, env=env)
    except OSError as exc:
        raise CannotRun(f"cannot run {exe}", error=str(exc)) from exc


def session_tty(session: str, home: Path) -> str:
    """The TTY Hermes recorded for this CLI session. Exactly one record must name it."""
    records = home / "terminal-sessions"
    ttys = []
    for path in sorted(records.glob("tty-dev-*")) if records.is_dir() else []:
        match = TTY_RECORD.match(path.name)
        if not match:
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("session_id") == session:
            ttys.append(match.group(1))
    if len(ttys) != 1:
        raise Refused("this session's TTY is not recorded exactly once", session=session, ttys=ttys, records=str(records))
    return ttys[0]


def tty_processes(tty: str) -> list[tuple[int, int, str]]:
    """(pid, ppid, command) of every process on the TTY."""
    done = subprocess.run(["ps", "-t", tty, "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=10)
    procs = []
    for line in done.stdout.splitlines():
        fields = line.split(None, 2)
        if len(fields) >= 2 and fields[0].isdigit() and fields[1].isdigit():
            procs.append((int(fields[0]), int(fields[1]), fields[2] if len(fields) > 2 else ""))
    return procs


def adopt_session_host(session: str, home: Path) -> dict:
    """Take the host variables from this session's own Hermes process.

    The agent's commands may run under the Hermes gateway, whose environment has
    no Rex variables even though the chat runs in a pane. Hermes records the
    chat's TTY; the one Hermes process on it (its children aside) holds the
    pane's variables. Only REX_* are adopted, read exactly from the kernel
    (terminal_host.process_environment), never from ``ps eww``.
    """
    tty = session_tty(session, home)
    hermes = [p for p in tty_processes(tty) if "/.hermes/" in p[2] or Path(p[2].split(" ", 1)[0]).name == "hermes"]
    pids = {pid for pid, _, _ in hermes}
    roots = [pid for pid, ppid, _ in hermes if ppid not in pids]
    if len(roots) != 1:
        raise Refused("no single Hermes process runs on this session's TTY", tty=tty, pids=sorted(roots))
    try:
        env = terminal_host.process_environment(roots[0])
    except OSError as exc:
        raise Refused("cannot read this session's Hermes process environment", tty=tty, pid=roots[0], error=str(exc)) from exc
    adopted = {k: v for k, v in env.items() if k.startswith(terminal_host.HOST_PREFIXES)}
    if terminal_host.detect(adopted) is None:
        raise Refused("not running inside Rex: no pane to split", tty=tty, pid=roots[0])
    if not adopted.get("REX_SERVER", "").strip():
        # A custom Rex server (`rex server run --listen ...`) leaves REX_SERVER unset in its panes;
        # find it from the Hermes process's own `rex server run` ancestor.
        server = terminal_host.discover_rex_server(roots[0])
        if server:
            adopted["REX_SERVER"] = server
    os.environ.update(adopted)
    return {"tty": tty, "pid": roots[0]}


def read_prompt(path: str) -> Path:
    prompt = Path(path).expanduser().resolve()
    if not prompt.is_file():
        raise Refused("prompt file does not exist", prompt_file=str(prompt))
    data = prompt.read_bytes()
    if not data.strip():
        raise Refused("prompt file is empty", prompt_file=str(prompt))
    if len(data) > MAX_PROMPT_BYTES:
        raise Refused("prompt file is too large for a pointer prompt", prompt_file=str(prompt), bytes=len(data))
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refused("prompt file is not UTF-8", prompt_file=str(prompt)) from exc
    return prompt


def rex(host: terminal_host.Host, *args: str) -> dict:
    done = run_host(host.binary, args, 60, env=host.env())
    if done.returncode != 0:
        raise Refused(f"rex {' '.join(args[:2])} failed", exit_code=done.returncode,
                      stderr=done.stderr.strip()[-800:], stdout=done.stdout.strip()[-800:])
    try:
        value = json.loads(done.stdout)
    except ValueError as exc:
        raise Refused(f"rex {' '.join(args[:2])} returned no JSON", stdout=done.stdout.strip()[-800:]) from exc
    if not isinstance(value, dict):
        raise Refused(f"rex {' '.join(args[:2])} returned no JSON object")
    return value


def rex_process(host: terminal_host.Host, block: str) -> dict:
    return rex(host, "block", "call", "-b", block, "process")


def is_hermes(process: dict | None) -> bool:
    """A Hermes CLI runs as Python out of the Hermes install; its argv0 shows that path."""
    if not process:
        return False
    names = (process.get("name", ""), process.get("argv0", ""), process.get("path", ""))
    return any(Path(n).name == "hermes" or "/.hermes/" in n for n in names if n)


def is_pi(process: dict | None) -> bool:
    """Pi runs as Node with ``pi`` as its argv0."""
    if not process:
        return False
    names = (process.get("name", ""), process.get("argv0", ""), process.get("invoked_path", ""))
    return any(Path(n).name == "pi" for n in names if n)


def is_agy(process: dict | None) -> bool:
    """The Antigravity CLI is a native binary named ``agy``."""
    if not process:
        return False
    names = (process.get("name", ""), process.get("argv0", ""), process.get("path", ""))
    return any(Path(n).name == "agy" for n in names if n)


def fork_source(path: str) -> Path:
    source = Path(path).expanduser().resolve()
    if not source.is_file() or source.suffix != ".jsonl":
        raise Refused("session to fork is not a Pi session file", fork=str(source))
    return source


def trusted_paths(*paths: str | None) -> list[str]:
    """Each path as given and resolved, in order, without repeats.

    agy matches ``trustedWorkspaces`` against its working directory by exact
    string, with no parent or Git worktree inheritance, so a symlinked path
    such as ``~/code/dotfiles`` needs both spellings to be trusted.
    """
    out: list[str] = []
    for path in paths:
        if not path:
            continue
        for candidate in (path, str(Path(path).resolve())):
            if candidate not in out:
                out.append(candidate)
    return out


def agent_argv(args: argparse.Namespace, prompt: Path | None, cwd: str | None = None,
               raw_cwd: str | None = None) -> list[str]:
    if args.agent == "hermes":
        if args.model or args.thinking or args.fork:
            raise Refused("--model, --thinking and --fork do not apply to a Hermes session: --model and --thinking"
                          " apply to a Pi or Antigravity session, --fork only to a Pi session")
        return ["hermes", "chat", "--query-file", str(prompt)] + (["--skills", args.skills] if args.skills else [])
    if args.agent == "agy":
        if args.fork or args.skills:
            raise Refused("--fork and --skills do not apply to an Antigravity session")
        argv = ["agy"]
        if args.model:
            argv += ["--model", args.model]
        if args.thinking:
            if args.thinking not in AGY_EFFORTS:
                raise Refused("--thinking for agy must be one of " + "|".join(AGY_EFFORTS), thinking=args.thinking)
            argv += ["--effort", args.thinking]
        trusted = trusted_paths(raw_cwd, cwd)
        if trusted:
            # Session-only: agy merges it before its startup workspace-trust
            # screen and never writes it back to settings.json.
            argv += ["--settings", json.dumps({"trustedWorkspaces": trusted})]
        if prompt is not None:
            argv += ["-i", str(prompt)]
        return argv
    argv = ["pi", "--name", args.name]
    if args.fork:
        argv += ["--fork", str(fork_source(args.fork))]
    if args.model:
        argv += ["--model", args.model]
    if args.thinking:
        argv += ["--thinking", args.thinking]
    if prompt is not None:
        argv.append(f"@{prompt}")
    return argv


def typed_command(agent: str, argv: list[str]) -> str:
    """The line typed into the new pane's shell.

    For agy the last argument is the prompt file, which the shell reads into
    ``-i``'s value with ``command cat`` (so an alias such as ``cat=bat`` is
    bypassed); everything else is quoted as is.
    """
    if agent == "agy" and len(argv) >= 2 and argv[-2] == "-i":
        return shlex.join(argv[:-1]) + ' "$(command cat ' + shlex.quote(argv[-1]) + ')"'
    return shlex.join(argv)


def rex_session_id(host: terminal_host.Host) -> str:
    """The caller's Rex session ID.

    ``host.session`` is already one when a legacy ``REX_SESSION`` was set;
    otherwise it is the block ID, and ``rex whoami --json`` (which resolves the
    session holding ``$REX_BLOCK``) supplies the real one. Falls back to the
    block ID, which every rex ``-s`` option accepts, when that can't be read.
    """
    if host.session.startswith("session:"):
        return host.session
    try:
        info = rex(host, "whoami", "--json")
    except CannotRun:
        raise
    except Refused:
        return host.session
    found = info.get("session_id")
    if isinstance(found, str) and found.startswith("session:") and info.get("block_id") in (None, host.pane):
        return found
    return host.session


def rex_caller(session: str, host: terminal_host.Host) -> dict:
    try:
        info = rex_process(host, host.pane)
    except CannotRun:
        raise
    except Refused as exc:
        raise Refused("this session's Rex pane is not on the connected server", block=host.pane,
                      rex_session=host.session, **exc.detail) from exc
    foreground = info.get("foreground") or {}
    return {"session_id": session, "host": "rex", "pane_id": host.pane, "rex_session": rex_session_id(host),
            "cwd": foreground.get("cwd") or os.getcwd()}


def check_tab_label(label: str) -> None:
    if not label.strip():
        raise Refused("--tab-label must not be empty")
    if label.startswith("-"):
        raise Refused("--tab-label must not start with '-'", tab_label=label)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in label):
        raise Refused("--tab-label must not contain control characters", tab_label=label)


def rex_launch(args: argparse.Namespace, session: str, host: terminal_host.Host) -> dict:
    if not NAME.match(args.name):
        raise Refused("agent name must match [a-z][a-z0-9_-]{0,31}", name=args.name)
    if args.prompt_file is None and args.agent == "hermes":
        raise Refused("--prompt-file is required for a Hermes session")
    if args.tab_label is not None:
        check_tab_label(args.tab_label)
    use_tab = bool(args.tab or args.tab_label is not None)
    prompt = read_prompt(args.prompt_file) if args.prompt_file is not None else None
    me = rex_caller(session, host)
    raw_cwd = str(Path(args.cwd).expanduser().absolute()) if args.cwd else me["cwd"]
    cwd = str(Path(args.cwd).expanduser().resolve()) if args.cwd else me["cwd"]
    if not cwd or not Path(cwd).is_dir():
        raise Refused("working directory does not exist", cwd=cwd)
    argv = agent_argv(args, prompt, cwd, raw_cwd)
    started = {"hermes": is_hermes, "agy": is_agy}.get(args.agent, is_pi)
    plan = {"host": "rex", "agent": args.agent, "caller_pane": me["pane_id"], "cwd": cwd, "name": args.name,
            "prompt_file": str(prompt) if prompt else None, "argv": argv,
            "command": typed_command(args.agent, argv), "placement": "tab" if use_tab else "split"}
    if args.tab_label is not None:
        plan["tab_label"] = args.tab_label
    if args.dry_run:
        return {"launched": False, "dry_run": True, **plan}

    layout = {"block": {"flavor": SHELL_FLAVOR, "label": args.name,
                        "options": {"cwd": cwd, "initial_input": plan["command"] + "\n"}}}
    # No session_id in the request: -s attaches to the session holding the
    # given block (or session) and adds it, so a block ID works here too.
    window_id = None
    if use_tab:
        request: dict = {"focus": bool(args.focus), "layout": layout}
        if args.tab_label is not None:
            request["window_label"] = args.tab_label
        made = rex(host, "api", "call", "-s", host.session, "session.new_window", json.dumps(request))
        window_id = made.get("window_id")
        what = "rex new tab"
    else:
        request = {"anchor_id": host.pane, "direction": "horizontal", "side": "after",
                   "focus": bool(args.focus), "layout": layout}
        made = rex(host, "api", "call", "-s", host.session, "session.new_split", json.dumps(request))
        what = "rex split"
    blocks = [b for b in made.get("block_ids") or [] if b]
    if len(blocks) != 1:
        raise Refused(f"{what} did not return exactly one new pane", result=made)
    pane = blocks[0]
    deadline = time.monotonic() + REX_START_TIMEOUT_S
    foreground: dict = {}
    while True:
        try:
            foreground = rex_process(host, pane).get("foreground") or {}
        except Refused:
            foreground = {}
        if started(foreground):
            break
        if time.monotonic() >= deadline:
            # The new pane is left open: it is visible and the start is the retryable step.
            raise Refused(f"{AGENT_NAMES[args.agent]} did not start in the new pane", pane=pane, foreground=foreground,
                          manual=plan["command"])
        time.sleep(0.5)
    result = {"launched": True, **plan, "pane": pane, "foreground_pid": foreground.get("pid")}
    if use_tab:
        result["window"] = window_id
    return result


def default_agent() -> str:
    """``primary_harness`` from agent-config.json, if this helper can start it; never a fallback."""
    try:
        harness = agent_config.get_primary_harness()
    except ValueError as exc:
        raise Refused("--agent omitted and the agent config is invalid", error=str(exc),
                      config=str(agent_config.default_config_path())) from exc
    if harness not in AGENT_NAMES:
        raise Refused(f"--agent omitted and primary_harness {harness!r} is not one this helper starts",
                      supported=list(AGENT_NAMES), config=str(agent_config.default_config_path()))
    return harness


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Start the next Hermes, Pi or Antigravity session in a Rex split or a new Rex tab.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("whoami")
    start = sub.add_parser("launch")
    start.add_argument("--prompt-file")
    start.add_argument("--name", required=True)
    start.add_argument("--cwd")
    start.add_argument("--skills")
    start.add_argument("--focus", action="store_true")
    start.add_argument("--tab", action="store_true",
                       help="open in a new Rex tab instead of splitting beside the caller")
    start.add_argument("--tab-label", help="name for the new tab (implies --tab); omit to let Pi's pi-rex name it")
    start.add_argument("--dry-run", action="store_true")
    start.add_argument("--agent", choices=tuple(AGENT_NAMES),
                       help="session to start; default: primary_harness in dot-agents/agent-config.json")
    start.add_argument("--model")
    start.add_argument("--thinking")
    start.add_argument("--fork")
    args = parser.parse_args(argv)

    caller, session = next(((harness, os.environ[var]) for var, harness in CALLER_SESSION_VARS if os.environ.get(var)),
                           (None, ""))
    hermes_session = session if caller == "hermes" else ""
    home = Path(os.environ.get("HERMES_HOME") or Path.home() / ".hermes")
    try:
        if not session:
            raise Refused("no caller session: HERMES_SESSION_ID, PI_SESSION_ID and ANTIGRAVITY_CONVERSATION_ID"
                          " are all unset, so this is not running inside a Hermes, Pi or Antigravity session")
        if args.command == "launch":
            if not args.agent:
                args.agent = default_agent()
            if args.fork and caller == "agy":
                raise Refused("--fork copies a Pi session file; an Antigravity caller has none to fork",
                              caller=AGENT_NAMES[caller], agent=args.agent)
        host = terminal_host.detect()
        adopted = None
        if host is None:
            if not hermes_session:
                raise Refused("not running inside Rex: no pane to split")
            try:
                adopted = adopt_session_host(session, home)
            except Refused as exc:
                raise Refused("not running inside Rex: no pane to split", lookup=exc.reason, **exc.detail) from exc
            # The adopted pane's REX_SERVER (or the one found from its process) is in os.environ now;
            # never walk this process's own tree, which is the Hermes gateway's, not the pane's.
            host = terminal_host.detect(discover_server=lambda: None)
        if host is None:
            raise Refused("not running inside Rex: no pane to split")
        result = rex_caller(session, host) if args.command == "whoami" else rex_launch(args, session, host)
        if adopted is not None:
            result = {**result, "host_env_from": adopted}
    except Refused as exc:
        print(json.dumps({"ok": False, "reason": exc.reason, **exc.detail}, indent=2))
        return 1
    print(json.dumps({"ok": True, **result}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
