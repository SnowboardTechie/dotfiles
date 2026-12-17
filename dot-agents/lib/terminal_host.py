"""Which terminal host, if any, the calling agent runs inside.

Skills that open panes or tabs for other agents support Rex: next-session
through this module, and handoff supervision through the manual procedure in
its references/rex-claude-handoff.md. Rex injects identifying variables into
every pane it starts, and nothing else is trusted: not UI focus, not a running
server, not a binary merely being on PATH.

Import from a skill script with:

    sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
    import terminal_host

``resolve()`` matters: skills are reached through symlinks into this repo.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import os
import re
import shutil
import struct
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

# The variable family that identifies a host. Only these are ever adopted from
# another process's environment.
HOST_PREFIXES = ("REX_",)


@dataclass(frozen=True)
class Host:
    kind: str  # always "rex"
    pane: str  # Rex pane ID (block ID) of the caller
    session: str  # Rex session ID, or the pane's block ID (Rex resolves either)
    binary: str  # executable to run for this host
    server: str | None = None  # REX_SERVER endpoint of the Rex server holding the pane

    def env(self, base: Mapping[str, str] | None = None) -> dict[str, str]:
        """``base`` (default ``os.environ``) with REX_SERVER set to this host's server."""
        return rex_env(base, server=self.server, discover=lambda: None)


def ps_process(pid: int) -> tuple[int, str] | None:
    """A process's parent PID and full command line; None when it can't be read."""
    try:
        result = subprocess.run(
            ["ps", "-ww", "-o", "ppid=,args=", "-p", str(pid)],
            capture_output=True,
            text=True,
            errors="replace",  # an ancestor's argv may hold bytes that aren't UTF-8
            timeout=2,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    line = next((l for l in result.stdout.splitlines() if l.strip()), "")
    m = re.match(r"^\s*(\d+)\s+(.*?)\s*$", line)
    return (int(m.group(1)), m.group(2)) if m else None


# A `rex [global flags] server run ...` command line. The executable is `rex`, bare or at an
# absolute path that may hold spaces (`.../Rex Server.app/Contents/MacOS/rex`) but no quote, no
# ` -` flag and no ` /` argument, so a shell, grep or other command that merely mentions
# `rex server run` in its arguments never matches. Kept identical to rex-namer.ts.
_REX_SERVER_RUN = re.compile(
    r"^(?:/(?:[^'\"\s]|\s(?![-/]))*/)?rex(?:\s+-{1,2}\w[\w-]*(?:=\S*)?(?:\s+(?!-)(?!server\b)\S+)?)*\s+server\s+run(?:\s+(.*))?$"
)
_LISTEN_FLAG = re.compile(r"(?:^|\s)--listen(?:=|\s+)((?!-).*?)(?=\s+-|$)")


def parse_rex_server_listen(args: str) -> dict[str, str | None] | None:
    """Whether a command line is a Rex server, and if so its ``--listen`` endpoint.

    None for any other command; ``{"listen": None}`` for a server without ``--listen``.
    """
    m = _REX_SERVER_RUN.match(args.strip())
    if not m:
        return None
    flag = _LISTEN_FLAG.search(m.group(1) or "")
    listen = flag.group(1).strip() if flag else ""
    return {"listen": listen or None}


def discover_rex_server(
    start_pid: int | None = None,
    lookup: Callable[[int], tuple[int, str] | None] = ps_process,
) -> str | None:
    """The endpoint of the Rex server this process runs under.

    Read from the nearest ``rex server run`` ancestor's ``--listen``. A custom
    server (``rex server run --listen unix://...``) doesn't give its panes
    REX_SERVER, so without this the rex CLI asks the default server about a
    pane it doesn't hold. None when the nearest server has no ``--listen`` (it
    is the default one), when none is found, or when a lookup fails.
    """
    pid = os.getppid() if start_pid is None else start_pid
    seen: set[int] = set()
    depth = 0
    while pid > 1 and depth < 16 and pid not in seen:
        seen.add(pid)
        info = lookup(pid)
        if info is None:
            return None
        server = parse_rex_server_listen(info[1])
        if server is not None:
            return server["listen"]
        pid = info[0]
        depth += 1
    return None


def rex_env(
    env: Mapping[str, str] | None = None,
    *,
    server: str | None = None,
    discover: Callable[[], str | None] = discover_rex_server,
) -> dict[str, str]:
    """A copy of ``env`` with REX_SERVER set for the rex CLI.

    An explicit ``server`` wins; an existing non-empty REX_SERVER is kept;
    otherwise the enclosing Rex server is discovered. Pass the endpoint through
    the environment, never ``rex -S``: Rex 1.0.1's ``whoami`` reports the
    caller's session and block only when REX_SERVER is set.
    """
    out = dict(os.environ if env is None else env)
    if server and server.strip():
        out["REX_SERVER"] = server.strip()
        return out
    if out.get("REX_SERVER", "").strip():
        return out
    found = (discover() or "").strip()
    if found:
        out["REX_SERVER"] = found
    return out


def _rex_binary(env: Mapping[str, str]) -> str:
    found = shutil.which("rex", path=env.get("PATH"))
    if found:
        return found
    # The Rex app doesn't put rex on PATH; it exports the directory instead.
    bin_dir = env.get("REX_BIN_DIR", "")
    candidate = Path(bin_dir) / "rex" if bin_dir else None
    if candidate and candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    return "rex"


def detect(
    env: Mapping[str, str] | None = None,
    *,
    discover_server: Callable[[], str | None] | None = None,
) -> Host | None:
    """The host this process runs in, or None outside Rex.

    Only ``REX_BLOCK`` is required. Rex stopped exporting ``REX_SESSION`` in
    new panes (Server & CLI 0.1.0-preview.23), and every rex command that
    takes ``-s SESSION`` also takes a block ID and uses the session holding
    it. A legacy ``REX_SESSION`` still left in an older pane is preferred.

    ``server`` is REX_SERVER when set; otherwise it is discovered from the
    enclosing ``rex server run`` ancestor, through ``discover_server`` when
    given, or by walking ``ps`` when reading the real environment. A synthetic
    ``env`` without ``discover_server`` never walks ``ps``.
    """
    explicit_env = env is not None
    env = os.environ if env is None else env
    block = env.get("REX_BLOCK", "")
    if not block:
        return None
    session = env.get("REX_SESSION", "") or block
    server = env.get("REX_SERVER", "").strip() or None
    if server is None:
        if discover_server is not None:
            server = (discover_server() or "").strip() or None
        elif not explicit_env:
            server = (discover_rex_server() or "").strip() or None
    return Host("rex", block, session, env.get("REX_BIN") or _rex_binary(env), server)


def process_environment(pid: int) -> dict[str, str]:
    """Another process's environment, read exactly as the kernel holds it.

    Never parse ``ps eww`` for this: it joins variables with spaces, so a value
    containing one (Rex's ``REX_BIN_DIR`` lives under "Application Support" and
    "Rex Server.app") can't be split back reliably. The kernel keeps each
    variable NUL-terminated. Raises OSError when the process can't be read.
    """
    if sys.platform.startswith("linux"):
        raw = Path(f"/proc/{pid}/environ").read_bytes()
        entries = raw.split(b"\0")
    elif sys.platform == "darwin":
        entries = _darwin_environment(pid)
    else:
        raise OSError(f"reading another process's environment is not supported on {sys.platform}")
    env: dict[str, str] = {}
    for entry in entries:
        name, sep, value = entry.decode("utf-8", "surrogateescape").partition("=")
        if sep and name:
            env.setdefault(name, value)
    return env


def _darwin_environment(pid: int) -> list[bytes]:
    # KERN_PROCARGS2: int argc, exec path, NUL padding, argc args, then the
    # environment, each NUL-terminated, ended by an empty string.
    libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)
    mib = (ctypes.c_int * 3)(1, 49, pid)  # CTL_KERN, KERN_PROCARGS2
    size = ctypes.c_size_t(0)
    if libc.sysctl(mib, 3, None, ctypes.byref(size), None, 0) != 0:
        raise OSError(ctypes.get_errno(), f"sysctl KERN_PROCARGS2 size for pid {pid}")
    buf = ctypes.create_string_buffer(size.value)
    if libc.sysctl(mib, 3, buf, ctypes.byref(size), None, 0) != 0:
        raise OSError(ctypes.get_errno(), f"sysctl KERN_PROCARGS2 for pid {pid}")
    raw = buf.raw[: size.value]
    if len(raw) < 4:
        raise OSError(f"pid {pid}: truncated process arguments")
    argc = struct.unpack_from("i", raw)[0]
    rest = raw[4:]
    start = rest.find(b"\0")
    if start < 0:
        raise OSError(f"pid {pid}: no exec path in process arguments")
    while start < len(rest) and rest[start] == 0:
        start += 1
    parts = rest[start:].split(b"\0")
    entries = []
    for part in parts[argc:]:
        if not part:
            break
        entries.append(part)
    return entries


if __name__ == "__main__":
    # python3 terminal_host.py <pid>: that process's REX_* values as
    # JSON, exact even when a value contains spaces. Use it instead of `ps eww`.
    # python3 terminal_host.py server [pid]: the REX_SERVER endpoint for this
    # pane (or that process), from REX_SERVER or the enclosing `rex server run`.
    import json

    usage = "usage: terminal_host.py <pid> | terminal_host.py server [pid]"
    if len(sys.argv) >= 2 and sys.argv[1] == "server":
        if len(sys.argv) == 2:
            endpoint = os.environ.get("REX_SERVER", "").strip() or discover_rex_server() or ""
        elif len(sys.argv) == 3 and sys.argv[2].isdigit():
            endpoint = discover_rex_server(int(sys.argv[2])) or ""
        else:
            sys.exit(usage)
        if endpoint:
            print(endpoint)
        sys.exit(0)
    if len(sys.argv) != 2 or not sys.argv[1].isdigit():
        sys.exit(usage)
    found = process_environment(int(sys.argv[1]))
    print(json.dumps({k: v for k, v in sorted(found.items()) if k.startswith(HOST_PREFIXES)}, indent=2))
