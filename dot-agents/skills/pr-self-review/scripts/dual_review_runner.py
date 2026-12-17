#!/usr/bin/env python3
"""Run the two cold reviewers of a `pr-self-review`, as `dot-agents/agent-config.json` names them.

The reviewers (today `opus` and `neon`) and their harness, surface, model, thinking level and
whether they count against the Claude plan come from `roles.reviewers` in
`dot-agents/agent-config.json` (or the file `AGENT_CONFIG_PATH` names), read through
`dot-agents/lib/agent_config.py`. A missing or malformed config fails closed: there is no built-in
reviewer list. Each reviewer is a fresh session with no orchestrator context, started from one
rendered copy of `references/blind-review-prompt.md`.

Harnesses and surfaces:

- `pi` on `rex`: the reviewer opens as a visible background agent in the caller's
  "Background Agents" Rex tab, placed by the handoff skill's `rex_background_agent_pane.py`, and
  the launch output carries the `watch_background_agent` arguments.
- `pi` headless (`surface: headless` or `--headless`): `pi -p` runs to completion with no Rex
  pane and `launch` blocks until it does, so run it in the background; its model provenance and
  report are checked before returning.
- `agy` on `rex`: interactive `agy -i <prompt>` opens in the same Background Agents tab with the same
  placement and naming as Pi. The launch finds the new Antigravity conversation by the report path in
  its first `USER_INPUT` and returns the `watch_background_agent` arguments; `status`, `send` and
  `close` (`/quit`, then close the pane) work as for Pi. `status` never reports `settled` for it
  without verified provenance: a finished turn and report whose provenance cannot be verified is
  `unverified_provenance`.
- `agy` headless (`surface: headless` or `--headless`): `agy -p ... --output-format stream-json` runs
  to completion before `launch` returns; the final `result` event must say `SUCCESS`, and the
  Antigravity CLI transcript (`<app data>/brain/<conversation_id>/.system_generated/logs/transcript.jsonl`) must show a
  `PLANNER_RESPONSE` from the configured `model_match`.

A reviewer with `requires_claude_capacity` checks `claude-usage.sh --check-capacity` first.

Standard library only. Every subcommand prints one JSON object to stdout.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "lib"))
import agent_config  # noqa: E402
import terminal_host  # noqa: E402

THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh")
# agy's --effort values; an agy reviewer's thinking level must be one of these.
AGY_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")

NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
PERCENT_RE = re.compile(r"([0-9]+)%")
FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)")
HEADING_RE = re.compile(r"^#{1,6}[ \t]")
DIVERGENCE_RE = re.compile(r"^(?:\*\*)?Divergence:")

ENV_PREFIX = ["env", "-u", "PI_CLAUDE_CODE_CONFIG_DIR", "-u", "CLAUDE_CONFIG_DIR", "PI_PROGRAM_STATUS=0"]

MACOS_REX_CLI = Path(
    "Library/Application Support/com.superlogical.rex/"
    "RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
)
PI_FALLBACK_PATHS = (
    Path("/opt/homebrew/bin/pi"),
    Path("/run/current-system/sw/bin/pi"),
    Path("/usr/local/bin/pi"),
)
AGY_ENV = {
    "AGENT_HOOKS_DISABLE": "1",
    "PI_REX_NO_RENAME": "1",
    "AGY_CLI_OSC7501": "off",
    "AGY_CLI_OSC94": "off",
}
SKILLS_DIR = Path(__file__).resolve().parents[2]
HANDOFF_SCRIPTS = SKILLS_DIR / "coding-agent-handoff-supervision" / "scripts"


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(payload: Mapping[str, Any], exit_code: int = 0) -> int:
    print(json.dumps(payload, indent=2))
    return exit_code


# -- locating binaries -------------------------------------------------------


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def _is_gui_rex_app(path: str | Path) -> bool:
    """/Applications/Rex.app/... is the GUI binary on macOS, never the CLI."""
    raw = str(path)
    try:
        resolved = str(Path(raw).resolve())
    except OSError:
        resolved = raw
    return any("/Applications/Rex.app/" in p or p.endswith("/Applications/Rex.app") for p in (raw, resolved))


def find_rex() -> tuple[str | None, str | None]:
    env = os.environ
    explicit = env.get("REX_BIN", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if _is_gui_rex_app(candidate):
            return None, f"REX_BIN points inside /Applications/Rex.app ({candidate}); use the RexServer CLI binary"
        if _is_executable_file(candidate):
            return str(candidate), None
        return None, f"REX_BIN is not an executable file: {candidate}"

    bin_dir = env.get("REX_BIN_DIR", "").strip()
    if bin_dir:
        candidate = Path(bin_dir).expanduser() / "rex"
        if not _is_gui_rex_app(candidate) and _is_executable_file(candidate):
            return str(candidate), None

    which_rex = shutil.which("rex", path=env.get("PATH"))
    if which_rex and not _is_gui_rex_app(which_rex):
        return which_rex, None

    macos_cli = Path(env.get("HOME") or Path.home()) / MACOS_REX_CLI
    if _is_executable_file(macos_cli):
        return str(macos_cli), None
    return None, (
        "rex CLI not found via REX_BIN, REX_BIN_DIR, PATH, or "
        f"~/{MACOS_REX_CLI} (never use /Applications/Rex.app/Contents/MacOS/rex)"
    )


def find_pi() -> tuple[str | None, str | None]:
    env = os.environ
    explicit = env.get("PI_BIN", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if _is_executable_file(candidate):
            return str(candidate), None
        return None, f"PI_BIN is not an executable file: {candidate}"
    which_pi = shutil.which("pi", path=env.get("PATH"))
    if which_pi:
        return which_pi, None
    home = Path(env.get("HOME") or Path.home())
    for candidate in (*PI_FALLBACK_PATHS, home / ".local" / "bin" / "pi"):
        if _is_executable_file(candidate):
            return str(candidate), None
    return None, "pi binary not found on PATH or standard install directories"


def find_agy() -> tuple[str | None, str | None]:
    """The Antigravity CLI: AGY_BIN, then PATH, then ~/.local/bin/agy."""
    env = os.environ
    explicit = env.get("AGY_BIN", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if _is_executable_file(candidate):
            return str(candidate), None
        return None, f"AGY_BIN is not an executable file: {candidate}"
    which_agy = shutil.which("agy", path=env.get("PATH"))
    if which_agy:
        return which_agy, None
    candidate = Path(env.get("HOME") or Path.home()) / ".local" / "bin" / "agy"
    if _is_executable_file(candidate):
        return str(candidate), None
    return None, "agy binary not found via AGY_BIN, PATH, or ~/.local/bin/agy"


def antigravity_app_data_dir() -> Path:
    configured = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if configured:
        return Path(configured).expanduser()
    return Path(os.environ.get("HOME") or Path.home()) / ".gemini" / "antigravity-cli"


def is_headless(reviewer: Mapping[str, Any], requested: bool) -> bool:
    return requested or reviewer.get("surface") == "headless"


def find_usage_script() -> tuple[Path | None, str | None]:
    env = os.environ
    explicit = env.get("DUAL_REVIEW_USAGE_SCRIPT", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if _is_executable_file(candidate):
            return candidate, None
        return None, f"DUAL_REVIEW_USAGE_SCRIPT is not executable: {candidate}"
    sibling = HANDOFF_SCRIPTS / "claude-usage.sh"
    if _is_executable_file(sibling):
        return sibling, None
    return None, f"claude-usage.sh not found at {sibling}"


def find_pane_script() -> tuple[Path | None, str | None]:
    env = os.environ
    explicit = env.get("DUAL_REVIEW_PANE_SCRIPT", "").strip()
    candidate = Path(explicit).expanduser() if explicit else HANDOFF_SCRIPTS / "rex_background_agent_pane.py"
    if candidate.is_file():
        return candidate, None
    return None, f"rex_background_agent_pane.py not found at {candidate}"


# -- capacity ----------------------------------------------------------------


def check_capacity(usage_script: Path) -> dict[str, Any]:
    """`claude-usage.sh --check-capacity`, held under 75% (5h window) and 90% (weekly)."""
    # There is one Claude login (Claude Code's default); never point the check at another config dir.
    run_env = dict(os.environ)
    run_env.pop("CLAUDE_CONFIG_DIR", None)
    run_env.pop("PI_CLAUDE_CODE_CONFIG_DIR", None)
    try:
        done = subprocess.run(
            [str(usage_script), "--check-capacity"], capture_output=True, text=True, env=run_env, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"claude-usage.sh failed: {exc}"}

    raw = (done.stdout or "").strip()
    if done.returncode != 0:
        detail = (done.stderr or raw or f"exit {done.returncode}").strip()
        return {"ok": False, "error": f"claude-usage.sh exited {done.returncode}: {detail}", "raw": raw}
    match = PERCENT_RE.search(raw)
    if not match:
        return {"ok": False, "error": f"could not parse a percentage from claude-usage.sh output: {raw!r}", "raw": raw}

    percent = int(match.group(1))
    window = "weekly" if "weekly" in raw.lower() else "5h"
    threshold = 90 if window == "weekly" else 75
    result: dict[str, Any] = {
        "ok": percent < threshold,
        "percent": percent,
        "window": window,
        "threshold": threshold,
        "raw": raw,
    }
    if not result["ok"]:
        result["error"] = f"Claude {window} capacity {percent}% meets/exceeds threshold {threshold}%"
    return result


# -- Rex ---------------------------------------------------------------------


def resolve_rex_server() -> str | None:
    """The caller's Rex server endpoint: REX_SERVER, or the enclosing `rex server run --listen`.

    A custom Rex server can leave REX_SERVER unset in its panes; bare rex then asks the default server,
    which does not hold REX_BLOCK. The endpoint goes to rex through REX_SERVER, never `-S`: Rex 1.0.1's
    `whoami --json` reports the caller's session and block only with REX_SERVER in the environment.
    """
    return terminal_host.rex_env().get("REX_SERVER", "").strip() or None


def run_rex(rex_bin: str, args: Sequence[str], timeout: float = 30.0,
            rex_server: str | None = None) -> tuple[int, str, str]:
    try:
        done = subprocess.run([rex_bin, *args], capture_output=True, text=True, timeout=timeout,
                              env=terminal_host.rex_env(server=rex_server))
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def run_rex_json(rex_bin: str, args: Sequence[str],
                 rex_server: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    rc, stdout, stderr = run_rex(rex_bin, args, rex_server=rex_server)
    if rc != 0:
        return None, f"rex {' '.join(args[:3])} exited {rc}: {(stderr or stdout or '').strip()}"
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        return None, f"rex {' '.join(args[:3])} returned non-JSON output: {exc}"
    if not isinstance(data, dict):
        return None, f"rex {' '.join(args[:3])} returned unexpected JSON type: {type(data).__name__}"
    return data, None


def caller_pane(rex_bin: str, rex_server: str | None = None) -> tuple[str | None, str | None, str | None]:
    """(session_id, block_id, error) for the caller's pane, from `rex whoami --json`.

    Rex stopped setting REX_SESSION in new panes in 0.1.0-preview.23; only REX_BLOCK is reliable.
    """
    rex_block = os.environ.get("REX_BLOCK", "").strip()
    if not rex_block:
        return None, None, (
            "REX_BLOCK is not set: run inside a Rex pane for visible reviewers, "
            "or pass --headless for an unattended run"
        )
    data, err = run_rex_json(rex_bin, ["whoami", "--json"], rex_server)
    if err or data is None:
        return None, rex_block, err or "rex whoami failed"
    session_id = str(data.get("session_id") or "")
    block_id = str(data.get("block_id") or "")
    if not session_id:
        return None, rex_block, "rex whoami --json reported no session_id"
    if block_id != rex_block:
        return None, rex_block, f"rex whoami block_id {block_id!r} does not match REX_BLOCK {rex_block!r}"
    return session_id, rex_block, None


def choose_placement(
    rex_bin: str, pane_script: Path, session_id: str, caller_block: str, rex_server: str | None = None
) -> tuple[dict[str, Any] | None, str | None]:
    rc, listing, stderr = run_rex(rex_bin, ["window", "ls", "-s", session_id, "--json"], rex_server=rex_server)
    if rc != 0:
        return None, f"rex window ls exited {rc}: {(stderr or listing).strip()}"
    try:
        done = subprocess.run(
            ["python3", str(pane_script), "--caller-block", caller_block],
            input=listing, capture_output=True, text=True, timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"rex_background_agent_pane.py failed: {exc}"
    if done.returncode != 0:
        return None, f"rex_background_agent_pane.py exited {done.returncode}: {(done.stderr or done.stdout).strip()}"
    try:
        placement = json.loads(done.stdout)
    except ValueError as exc:
        return None, f"rex_background_agent_pane.py returned non-JSON output: {exc}"
    if not isinstance(placement, dict) or placement.get("action") not in ("new", "split"):
        return None, f"rex_background_agent_pane.py returned an unknown placement: {placement!r}"
    return placement, None


def placement_args(placement: Mapping[str, Any], session_id: str, name: str, worktree: Path,
                   agent_cmd: Sequence[str]) -> list[str]:
    if placement["action"] == "new":
        return ["window", "new", "-s", session_id, str(placement["tab_label"]), "--focus=false", "--keep-open",
                "-c", str(worktree), "--json", "--", *agent_cmd]
    return ["split", "-s", session_id, "-b", str(placement["anchor"]), f"--split={placement['direction']}",
            "--focus=false", "--keep-open", "--label", name, "-c", str(worktree), "--json", "--", *agent_cmd]


def launch_ids(resp: Mapping[str, Any]) -> tuple[str, str]:
    """(window_id, block_id) from `rex window new` or `rex split` JSON."""
    window_id = str(resp.get("window_id") or "")
    block_id = str(resp.get("block_id") or "")
    if not block_id:
        bids = resp.get("block_ids")
        if isinstance(bids, list) and bids:
            block_id = str(bids[0])
    return window_id, block_id


def list_session_blocks(rex_bin: str, session_id: str,
                        rex_server: str | None = None) -> tuple[list[dict[str, Any]] | None, str | None]:
    data, err = run_rex_json(rex_bin, ["block", "ls", "-s", session_id, "--json"], rex_server)
    if err is not None or data is None:
        return None, err
    blocks = data.get("blocks")
    return ([b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []), None


def session_exists(rex_bin: str, session_id: str, rex_server: str | None = None) -> bool | None:
    data, err = run_rex_json(rex_bin, ["session", "ls", "--json"], rex_server)
    if err is not None or data is None:
        return None
    return any(isinstance(s, dict) and s.get("session_id") == session_id for s in data.get("sessions") or [])


def capture_pane_tail(rex_bin: str, session_id: str, block_id: str, lines: int = 25,
                      rex_server: str | None = None) -> str:
    rc, stdout, _ = run_rex(rex_bin, ["capture", "-s", session_id, "-b", block_id, "--trim"], timeout=15.0,
                            rex_server=rex_server)
    return "\n".join(stdout.splitlines()[-lines:]) if rc == 0 else ""


def lock_path() -> Path:
    explicit = os.environ.get("DUAL_REVIEW_REX_LOCK", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    return Path(os.environ.get("TMPDIR") or tempfile.gettempdir()) / "dual-review-rex-launch.lock"


# -- transcripts and reports -------------------------------------------------


def pi_agent_dir() -> Path:
    configured = os.environ.get("PI_CODING_AGENT_DIR") or os.environ.get("PI_AGENT_DIR")
    if configured:
        return Path(configured).expanduser()
    return Path(os.environ.get("HOME") or Path.home()) / ".pi" / "agent"


def find_transcript(pi_session_id: str) -> Path | None:
    sessions_dir = pi_agent_dir() / "sessions"
    if not sessions_dir.is_dir():
        return None
    matches = sorted(sessions_dir.glob(f"*/*_{pi_session_id}.jsonl"))
    return matches[-1] if matches else None


def transcript_turn_state(path: Path) -> str:
    """'working', 'ended', 'unanswered' or 'missing', from the last 40 Pi JSONL records."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except OSError:
        return "missing"
    state = ""
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("type") != "message":
            continue
        msg = record.get("message")
        if not isinstance(msg, dict):
            continue
        if msg.get("role") == "assistant":
            state = "working" if msg.get("stopReason") == "toolUse" else "ended"
        elif msg.get("role") in ("user", "toolResult"):
            state = "unanswered"
    return state or "missing"


def report_has_divergence(report_path: Path, marker: str | None = None) -> bool:
    """True when the report's last Markdown section (outside fences) has a Divergence: line, as rex_wait.sh checks."""
    try:
        text = report_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False
    fence = found = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            fence = not fence
            continue
        if fence:
            continue
        if HEADING_RE.match(line):
            found = False
        elif DIVERGENCE_RE.match(line):
            found = True
    if found and marker:
        try:
            return re.search(marker, text) is not None
        except re.error:
            return False
    return found


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def load_identity(path: Path) -> tuple[dict[str, Any] | None, str | None]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, f"cannot read identity file {path}: {exc}"
    if not isinstance(data, dict):
        return None, f"identity file {path} is not a JSON object"
    required = ["name", "report_file"]
    if data.get("surface") != "headless":
        required += ["rex_session_id", "rex_block_id"]
        if data.get("harness", "pi") == "pi":
            required.append("pi_session_id")
    for field in required:
        if not data.get(field):
            return None, f"identity file {path} missing required field {field!r}"
    return data, None


def model_provenance(stdout: str, model: str) -> dict[str, Any]:
    """Whether any assistant `message_end` event in Pi's JSON stream came from `provider/model_id`."""
    provider, _, model_id = model.partition("/")
    seen: list[str] = []
    matched = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "message_end":
            continue
        msg = event.get("message")
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        got = f"{msg.get('provider')}/{msg.get('model')}"
        if got not in seen:
            seen.append(got)
        if msg.get("provider") == provider and msg.get("model") == model_id:
            matched = True
    return {"ok": matched, "expected": model, "seen": seen}


# -- subcommands -------------------------------------------------------------


def parse_agy_usage(text: str) -> list[dict[str, Any]]:
    """Rows of `agy usage`: `<group>\\t<limit>\\t<NN%>\\t<reset>`; unparseable lines are skipped."""
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.split("\t")]
        if len(cells) < 3:
            continue
        match = re.fullmatch(r"([0-9]+)%", cells[2])
        if not match:
            continue
        rows.append({"group": cells[0], "limit": cells[1], "remaining_percent": int(match.group(1)),
                     "resets_at": cells[3] if len(cells) > 3 and cells[3] else None})
    return rows


def probe_agy_usage(agy_bin: str, timeout: float = 20.0) -> dict[str, Any]:
    """`agy usage`, bounded and never fatal: Gemini remaining percentages when they parse."""
    try:
        done = subprocess.run([agy_bin, "usage"], capture_output=True, text=True, timeout=timeout,
                              env={**os.environ, **AGY_ENV}, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"agy usage failed: {exc}"}
    if done.returncode != 0:
        return {"ok": False, "error": f"agy usage exited {done.returncode}: {(done.stderr or done.stdout).strip()[-300:]}"}
    rows = parse_agy_usage(done.stdout)
    gemini = [r for r in rows if "gemini" in r["group"].lower()]
    out: dict[str, Any] = {"ok": bool(rows), "gemini": gemini, "rows": rows}
    if not rows:
        out["error"] = "could not parse any quota rows from agy usage"
    return out


def cmd_doctor(args: argparse.Namespace) -> int:
    reviewers: dict[str, dict[str, Any]] = args.reviewers
    problems: list[str] = []
    harnesses = {r["harness"] for r in reviewers.values()}
    unsupported = sorted(name for name, r in reviewers.items() if r["harness"] not in ("pi", "agy"))
    for name in unsupported:
        problems.append(f"reviewer {name!r} uses harness {reviewers[name]['harness']!r}, which this runner cannot launch")

    pi_bin = None
    if "pi" in harnesses:
        pi_bin, pi_err = find_pi()
        if pi_err:
            problems.append(pi_err)
    agy_bin = agy_usage = None
    if "agy" in harnesses:
        agy_bin, agy_err = find_agy()
        if agy_err:
            problems.append(agy_err)
        else:
            agy_usage = probe_agy_usage(agy_bin)
    usage_script = None
    if any(r["requires_claude_capacity"] for r in reviewers.values()):
        usage_script, usage_err = find_usage_script()
        if usage_err:
            problems.append(usage_err)

    rex_bin = caller_session = caller_block = rex_server = None
    needs_rex = any(r["surface"] == "rex" for r in reviewers.values())
    if needs_rex and not args.headless:
        rex_bin, rex_err = find_rex()
        if rex_err:
            problems.append(rex_err)
        else:
            rex_server = resolve_rex_server()
            caller_session, caller_block, caller_err = caller_pane(rex_bin, rex_server)
            if caller_err:
                problems.append(caller_err)
        _, pane_err = find_pane_script()
        if pane_err:
            problems.append(pane_err)

    capacity = None
    if args.check_capacity:
        if usage_script:
            capacity = check_capacity(usage_script)
            if not capacity.get("ok"):
                problems.append(capacity.get("error", "capacity check failed"))
        elif any(r["requires_claude_capacity"] for r in reviewers.values()):
            problems.append("cannot check capacity without claude-usage.sh")

    return emit(
        {
            "ok": not problems,
            "config": str(agent_config.default_config_path()),
            "rex": rex_bin,
            "rex_server": rex_server,
            "caller_session_id": caller_session,
            "caller_block_id": caller_block,
            "pi": pi_bin,
            "agy": agy_bin,
            "agy_usage": agy_usage,
            "usage_script": str(usage_script) if usage_script else None,
            "reviewers": reviewers,
            "capacity": capacity,
            "problems": problems,
        },
        0 if not problems else 1,
    )


def cmd_launch(args: argparse.Namespace) -> int:
    reviewer = args.reviewers[args.reviewer]
    harness = reviewer["harness"]
    headless = is_headless(reviewer, args.headless)
    model = args.model or reviewer["model"]
    thinking = args.thinking or reviewer["thinking"]

    if harness not in ("pi", "agy"):
        return emit({"ok": False, "error": f"reviewer {args.reviewer!r} uses harness {harness!r}, which this runner "
                                           "cannot launch"}, 1)
    if not NAME_RE.fullmatch(args.name):
        return emit({"ok": False, "error": f"invalid reviewer name {args.name!r}; expected a lowercase slug"}, 1)
    worktree_raw = Path(args.worktree).expanduser()
    if not worktree_raw.is_dir():
        return emit({"ok": False, "error": f"worktree directory does not exist: {worktree_raw}"}, 1)
    worktree = worktree_raw.resolve()
    prompt_file = Path(args.prompt_file).expanduser().resolve()
    try:
        prompt_text = prompt_file.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return emit({"ok": False, "error": f"prompt file does not exist: {prompt_file}"}, 1)
    if not prompt_text.strip():
        return emit({"ok": False, "error": f"prompt file is empty: {prompt_file}"}, 1)
    report_file = Path(args.report_file).expanduser().resolve()
    identity_file = Path(args.identity_file).expanduser().resolve()
    if identity_file.exists() and not args.force:
        return emit({"ok": False, "error": f"identity file already exists (use a fresh path or --force): {identity_file}"}, 1)

    if harness == "agy" and thinking not in AGY_EFFORTS:
        return emit({"ok": False, "error": f"thinking {thinking!r} is not an agy --effort level; expected one of "
                                           f"{', '.join(AGY_EFFORTS)}"}, 1)
    if harness == "pi" and thinking not in THINKING_LEVELS:
        return emit({"ok": False, "error": f"thinking {thinking!r} is not a Pi thinking level; expected one of "
                                           f"{', '.join(THINKING_LEVELS)}"}, 1)

    if harness == "agy":
        agent_bin, bin_err = find_agy()
    else:
        agent_bin, bin_err = find_pi()
    if bin_err or not agent_bin:
        return emit({"ok": False, "error": bin_err or f"{harness} not found"}, 1)

    rex_bin = None
    if not headless:
        if not os.environ.get("REX_BLOCK", "").strip():
            return emit({"ok": False, "error": (
                "REX_BLOCK is not set: run launch inside a Rex pane for a visible reviewer, "
                "or pass --headless for an unattended run"
            )}, 1)
        rex_bin, rex_err = find_rex()
        if rex_err or not rex_bin:
            return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    capacity: dict[str, Any] = {"ok": True, "skipped": True}
    if reviewer["requires_claude_capacity"] and not args.skip_capacity_check:
        usage_script, usage_err = find_usage_script()
        if usage_err or not usage_script:
            return emit({"ok": False, "error": usage_err or "claude-usage.sh not found"}, 1)
        capacity = check_capacity(usage_script)
        if not capacity.get("ok"):
            return emit({"ok": False, "error": capacity.get("error", "capacity check failed"), "capacity": capacity}, 1)

    if args.start_timeout is None:
        configured = os.environ.get("DUAL_REVIEW_START_TIMEOUT", "").strip()
        try:
            args.start_timeout = float(configured) if configured else (60.0 if harness == "agy" else 15.0)
        except ValueError:
            return emit({"ok": False, "error": f"DUAL_REVIEW_START_TIMEOUT is not a number: {configured!r}"}, 1)

    common = {"reviewer": args.reviewer, "harness": harness, "model": model, "thinking": thinking,
              "capacity": capacity}
    if harness == "agy":
        common["mode"] = reviewer.get("mode")
        common["model_match"] = reviewer["model_match"]
        if headless:
            return launch_agy_headless(args, agent_bin, worktree, prompt_file, prompt_text, report_file,
                                       identity_file, common)
        assert rex_bin is not None
        return launch_agy_rex(args, rex_bin, agent_bin, worktree, prompt_file, report_file, identity_file, common)
    if headless:
        return launch_headless(args, agent_bin, worktree, prompt_file, report_file, identity_file, common)
    assert rex_bin is not None
    return launch_rex(args, rex_bin, agent_bin, worktree, prompt_file, report_file, identity_file, common)


def agy_command(agy_bin: str, prompt_text: str, model: str, mode: str | None, report_file: Path,
                timeout: float, thinking: str | None = None) -> list[str]:
    command = [agy_bin, "-p", prompt_text, "--model", model]
    if mode:
        command += ["--mode", mode]
    if thinking in AGY_EFFORTS:
        command += ["--effort", thinking]
    command += ["--output-format", "stream-json", "--add-dir", str(report_file.parent)]
    if timeout > 0:
        # Round up: `--print-timeout 0s` means no limit, so a sub-second timeout must never truncate to 0.
        command += ["--print-timeout", f"{max(1, math.ceil(timeout))}s"]
    return command


def agy_result(stdout: str) -> dict[str, Any] | None:
    """The last `{"event": "result", "result": {...}}` object in agy's stream-json output."""
    found = None
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("event") == "result" and isinstance(event.get("result"), dict):
            found = event["result"]
    return found


def agy_transcript_path(conversation_id: str) -> Path:
    return antigravity_app_data_dir() / "brain" / conversation_id / ".system_generated" / "logs" / "transcript.jsonl"


def agy_provenance(conversation_id: Any, model_match: Any, transcript_path: Path | None = None) -> dict[str, Any]:
    """Whether the Antigravity CLI transcript's PLANNER_RESPONSE steps all came from a `model_match` model.

    Matching is a case-insensitive substring, as check_self_review.py matches a report's `model`. At least
    one PLANNER_RESPONSE must exist, and any step from another model fails closed. So do an empty `model_match`
    (which would match every model) and a missing or non-string `conversation_id`. `transcript_path`, when
    given, is read instead of the path derived from ANTIGRAVITY_APP_DATA_DIR, so status inspects the file
    launch recorded.
    """
    result: dict[str, Any] = {"ok": False, "expected": model_match, "seen": [], "planner_responses": 0,
                              "transcript": ""}
    if not isinstance(model_match, str) or not model_match.strip():
        result["error"] = "no model_match configured to verify Antigravity provenance"
        return result
    if not isinstance(conversation_id, str) or not conversation_id.strip():
        result["error"] = "no conversation_id to locate the Antigravity transcript"
        return result
    path = transcript_path if transcript_path is not None else agy_transcript_path(conversation_id)
    result["transcript"] = str(path)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        result["error"] = f"Antigravity transcript unreadable: {exc}"
        return result
    seen: list[str] = []
    count = 0
    mismatched = False
    for line in lines:
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if not isinstance(step, dict) or step.get("type") != "PLANNER_RESPONSE":
            continue
        count += 1
        got = str(step.get("model") or "")
        if got not in seen:
            seen.append(got)
        if not got or model_match.lower() not in got.lower():
            mismatched = True
    result.update({"seen": seen, "planner_responses": count, "ok": count > 0 and not mismatched})
    if count == 0:
        result["error"] = "the Antigravity transcript has no PLANNER_RESPONSE step"
    elif mismatched:
        result["error"] = f"a PLANNER_RESPONSE came from a model other than {model_match}: saw {seen}"
    return result


def launch_agy_headless(args: argparse.Namespace, agy_bin: str, worktree: Path, prompt_file: Path, prompt_text: str,
               report_file: Path, identity_file: Path, common: dict[str, Any]) -> int:
    """Run one headless `agy -p` reviewer to completion and check its result, provenance and report."""
    command = agy_command(agy_bin, prompt_text, common["model"], common["mode"], report_file, args.timeout,
                          common["thinking"])
    events_file = identity_file.with_name(f"{identity_file.stem}.events.jsonl")
    if args.dry_run:
        shown = [*command[:2], f"<contents of {prompt_file}>", *command[3:]]
        return emit({"ok": True, "launched": False, "dry_run": True, "surface": "headless", "command": shown,
                     "cwd": str(worktree), "env": AGY_ENV, "identity_file": str(identity_file),
                     "events_file": str(events_file), "app_data_dir": str(antigravity_app_data_dir()),
                     **common}, 0)

    run_env = {**os.environ, **AGY_ENV}
    started = utc_now()
    timed_out = False
    # agy's own --print-timeout stops the turn; this outer bound only catches a hung process.
    outer = args.timeout + 60 if args.timeout > 0 else None
    try:
        done = subprocess.run(command, cwd=worktree, capture_output=True, text=True, timeout=outer, env=run_env,
                              stdin=subprocess.DEVNULL)
        stdout, stderr, returncode = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr, returncode, timed_out = f"timed out after {outer:g}s", None, True
    except OSError as exc:
        stdout, stderr, returncode = "", str(exc), -1

    events_file.parent.mkdir(parents=True, exist_ok=True)
    events_file.write_text(stdout, encoding="utf-8")

    result = agy_result(stdout)
    status = result.get("status") if result else None
    conversation_id = (result or {}).get("conversation_id")
    provenance = agy_provenance(conversation_id, common["model_match"])
    report_ready = report_has_divergence(report_file)

    problems: list[str] = []
    if timed_out:
        problems.append(f"agy {stderr}; the run was stopped")
    elif returncode != 0:
        problems.append(f"agy exited {returncode}: {(stderr or '').strip()[-500:]}")
    if result is None:
        problems.append("agy's stream-json output has no final result event")
    elif status != "SUCCESS":
        problems.append(f"agy's result status is {status!r}, not 'SUCCESS'")
    if not provenance["ok"]:
        problems.append(provenance.get("error") or f"no PLANNER_RESPONSE came from {common['model_match']}")
    if not report_ready:
        problems.append(f"report {report_file} is missing, empty, or has no Divergence: line in its final section")
    ok = not problems

    identity = {
        "schema_version": 1,
        "surface": "headless",
        "harness": "agy",
        "reviewer": common["reviewer"],
        "name": args.name,
        "model": common["model"],
        "thinking": common["thinking"],
        "mode": common["mode"],
        "model_match": common["model_match"],
        "conversation_id": conversation_id,
        "transcript": provenance["transcript"],
        "worktree": str(worktree),
        "prompt_file": str(prompt_file),
        "report_file": str(report_file),
        "events_file": str(events_file),
        "agy_exit_code": returncode,
        "status": status,
        "duration_seconds": (result or {}).get("duration_seconds"),
        "num_turns": (result or {}).get("num_turns"),
        "usage": (result or {}).get("usage"),
        "provenance": provenance,
        "report_ready": report_ready,
        "capacity_start_percent": common["capacity"].get("percent"),
        "launched_at": started,
        "finished_at": utc_now(),
        "closed": True,
    }
    write_json_atomic(identity_file, identity)
    return emit({"ok": ok, "launched": True, "identity_file": str(identity_file), "problems": problems,
                 **identity}, 0 if ok else 1)


def launch_headless(args: argparse.Namespace, pi_bin: str, worktree: Path, prompt_file: Path, report_file: Path,
                    identity_file: Path, common: dict[str, Any]) -> int:
    command = [*ENV_PREFIX, pi_bin, "-p", "--mode", "json", "--no-session",
               "--model", common["model"], "--thinking", common["thinking"], f"@{prompt_file}"]
    if args.dry_run:
        return emit({"ok": True, "launched": False, "dry_run": True, "surface": "headless",
                     "command": command, "cwd": str(worktree), **common}, 0)

    started = utc_now()
    timed_out = False
    try:
        done = subprocess.run(command, cwd=worktree, capture_output=True, text=True, timeout=args.timeout)
        stdout, stderr, returncode = done.stdout, done.stderr, done.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode("utf-8", "replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
        stderr, returncode, timed_out = f"timed out after {args.timeout:g}s", None, True
    except OSError as exc:
        stdout, stderr, returncode = "", str(exc), -1

    events_file = identity_file.with_name(f"{identity_file.stem}.events.jsonl")
    events_file.parent.mkdir(parents=True, exist_ok=True)
    events_file.write_text(stdout, encoding="utf-8")

    provenance = model_provenance(stdout, common["model"])
    report_ready = report_has_divergence(report_file)
    problems: list[str] = []
    if timed_out:
        problems.append(f"pi {stderr}; the run was stopped")
    elif returncode != 0:
        problems.append(f"pi exited {returncode}: {stderr.strip()[-500:]}")
    if not provenance["ok"]:
        problems.append(f"no assistant message_end came from {common['model']}; saw {provenance['seen'] or 'none'}")
    if not report_ready:
        problems.append(f"report {report_file} is missing or has no Divergence: line in its final section")
    ok = not problems

    identity = {
        "schema_version": 1,
        "surface": "headless",
        "harness": "pi",
        "name": args.name,
        "reviewer": common["reviewer"],
        "model": common["model"],
        "thinking": common["thinking"],
        "worktree": str(worktree),
        "prompt_file": str(prompt_file),
        "report_file": str(report_file),
        "events_file": str(events_file),
        "pi_exit_code": returncode,
        "provenance": provenance,
        "report_ready": report_ready,
        "capacity_start_percent": common["capacity"].get("percent"),
        "launched_at": started,
        "finished_at": utc_now(),
        "closed": True,
    }
    write_json_atomic(identity_file, identity)
    return emit({"ok": ok, "launched": True, "identity_file": str(identity_file), "problems": problems,
                 **identity}, 0 if ok else 1)


def open_rex_pane(rex_bin: str, pane_script: Path, session_id: str, caller_block: str, name: str, worktree: Path,
                  agent_cmd: Sequence[str], before_launch: Any = None, rex_server: str | None = None
                  ) -> tuple[dict[str, Any] | None, str, str, dict[str, Any] | None]:
    """Place and open one reviewer pane under the launch lock: (placement, window_id, block_id, error payload).

    `before_launch` runs under the lock just before the pane opens (agy uses it to snapshot conversations).
    """
    lock_file = lock_path()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            placement, place_err = choose_placement(rex_bin, pane_script, session_id, caller_block, rex_server)
            if place_err or placement is None:
                return None, "", "", {"ok": False, "error": place_err}
            if before_launch is not None:
                before_launch()
            resp, launch_err = run_rex_json(rex_bin, placement_args(placement, session_id, name, worktree, agent_cmd),
                                            rex_server)
            if launch_err or resp is None:
                return None, "", "", {"ok": False, "error": launch_err or "rex launch failed", "placement": placement}
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
    window_id, block_id = launch_ids(resp)
    window_id = window_id or str(placement.get("window_id") or "")
    if not block_id:
        return None, "", "", {"ok": False, "error": "rex launch response has no block_id", "raw_response": resp}
    return placement, window_id, block_id, None


def rename_new_tab(rex_bin: str, session_id: str, block_id: str, name: str, placement: Mapping[str, Any],
                   identity: dict[str, Any], warnings: list[str], rex_server: str | None = None) -> None:
    """A pane opened as a new tab is renamed to the reviewer's name (a split is labelled when it opens)."""
    if placement["action"] != "new":
        return
    rc, _, rename_err = run_rex(rex_bin, ["block", "rename", "-s", session_id, block_id, name], rex_server=rex_server)
    if rc == 0:
        identity["block_renamed"] = True
    else:
        warnings.append(f"block rename failed (exit {rc}): {rename_err.strip()}")


def launch_rex(args: argparse.Namespace, rex_bin: str, pi_bin: str, worktree: Path, prompt_file: Path,
               report_file: Path, identity_file: Path, common: dict[str, Any]) -> int:
    rex_server = resolve_rex_server()
    session_id, caller_block, caller_err = caller_pane(rex_bin, rex_server)
    if caller_err or not session_id or not caller_block:
        return emit({"ok": False, "error": caller_err or "could not resolve the caller's Rex session"}, 1)
    pane_script, pane_err = find_pane_script()
    if pane_err or not pane_script:
        return emit({"ok": False, "error": pane_err}, 1)

    pi_session_id = str(uuid.uuid4())
    agent_cmd = [*ENV_PREFIX, "PI_REX_NO_RENAME=1", pi_bin, "--name", args.name, "--session-id", pi_session_id,
                 "--model", common["model"], "--thinking", common["thinking"], f"@{prompt_file}"]

    if args.dry_run:
        placement, place_err = choose_placement(rex_bin, pane_script, session_id, caller_block, rex_server)
        if place_err or placement is None:
            return emit({"ok": False, "error": place_err}, 1)
        return emit({"ok": True, "launched": False, "dry_run": True, "surface": "rex", "placement": placement,
                     "command": [rex_bin, *placement_args(placement, session_id, args.name, worktree, agent_cmd)],
                     **common}, 0)

    placement, window_id, block_id, open_err = open_rex_pane(rex_bin, pane_script, session_id, caller_block,
                                                             args.name, worktree, agent_cmd, rex_server=rex_server)
    if open_err is not None or placement is None:
        return emit(open_err or {"ok": False, "error": "rex launch failed"}, 1)

    # Persist identity before renaming or polling, so a later failure never orphans a live pane.
    identity: dict[str, Any] = {
        "schema_version": 1,
        "surface": "rex",
        "harness": "pi",
        "name": args.name,
        "reviewer": common["reviewer"],
        "placement": placement,
        "rex_session_id": session_id,
        "rex_window_id": window_id,
        "rex_window_label": placement.get("tab_label"),
        "rex_block_id": block_id,
        "caller_block_id": caller_block,
        "block_renamed": placement["action"] == "split",
        "model": common["model"],
        "thinking": common["thinking"],
        "pi_session_id": pi_session_id,
        "transcript": "",
        "worktree": str(worktree),
        "prompt_file": str(prompt_file),
        "report_file": str(report_file),
        "capacity_start_percent": common["capacity"].get("percent"),
        "launched_at": utc_now(),
        "closed": False,
    }
    if rex_server:
        identity["rex_server"] = rex_server
    write_json_atomic(identity_file, identity)

    warnings: list[str] = []
    rename_new_tab(rex_bin, session_id, block_id, args.name, placement, identity, warnings, rex_server)

    deadline = time.monotonic() + max(0.0, args.start_timeout)
    transcript = find_transcript(pi_session_id)
    while transcript is None and time.monotonic() < deadline:
        time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))
        transcript = find_transcript(pi_session_id)

    pane_tail = ""
    if transcript is not None:
        identity["transcript"] = str(transcript)
    else:
        warnings.append(
            f"Pi transcript not found within {args.start_timeout:.1f}s; run "
            f"`dual_review_runner.py status --identity-file {identity_file}` until `transcript` is non-empty, "
            "then arm watch_background_agent with it"
        )
        pane_tail = capture_pane_tail(rex_bin, session_id, block_id, rex_server=rex_server)
    write_json_atomic(identity_file, identity)

    out: dict[str, Any] = {
        "ok": True,
        "launched": True,
        "identity_file": str(identity_file),
        **identity,
        "capacity": common["capacity"],
        "watch_background_agent": {
            "label": args.name,
            "transcript": identity["transcript"],
            "completion_report": str(report_file),
        } if identity["transcript"] else None,
    }
    if warnings:
        out["warnings"] = warnings
    if pane_tail:
        out["pane_tail"] = pane_tail
    return emit(out, 0)


def agy_brain_dir() -> Path:
    return antigravity_app_data_dir() / "brain"


def agy_conversations() -> set[str]:
    try:
        return {p.name for p in agy_brain_dir().iterdir() if p.is_dir()}
    except OSError:
        return set()


def agy_user_inputs(path: Path) -> list[str]:
    contents: list[str] = []
    try:
        handle = path.open(encoding="utf-8", errors="replace")
    except OSError:
        return contents
    with handle:
        for line in handle:
            try:
                step = json.loads(line)
            except ValueError:
                continue
            if isinstance(step, dict) and step.get("type") == "USER_INPUT":
                contents.append(str(step.get("content") or ""))
    return contents


def find_agy_conversation(before: set[str], report_names: Sequence[str]) -> tuple[str, Path] | None:
    """The conversation created after `before` whose USER_INPUT names `report_file`: (conversation_id, transcript).

    `report_names` are the report's resolved and as-given paths. `transcript_full.jsonl` is read first when
    present, because `transcript.jsonl` may truncate a long prompt. A conversation that existed before the
    launch is never matched.
    """
    for cid in sorted(agy_conversations() - before):
        logs = agy_brain_dir() / cid / ".system_generated" / "logs"
        transcript = logs / "transcript.jsonl"
        if not transcript.is_file():
            continue
        full = logs / "transcript_full.jsonl"
        source = full if full.is_file() else transcript
        if any(name in content for content in agy_user_inputs(source) for name in report_names):
            return cid, transcript
    return None


def agy_turn_state(path: Path) -> str:
    """'working', 'ended', 'unanswered' or 'missing', from the last 40 Antigravity transcript steps."""
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except OSError:
        return "missing"
    state = ""
    for line in lines:
        try:
            step = json.loads(line)
        except ValueError:
            continue
        if not isinstance(step, dict):
            continue
        kind = step.get("type")
        if kind == "PLANNER_RESPONSE":
            state = "working" if step.get("tool_calls") else "ended"
        elif kind in ("USER_INPUT", "GENERIC"):
            state = "unanswered"
    return state or "missing"


def agy_rex_command(agy_bin: str, model: str, mode: str | None, report_file: Path, prompt_file: Path,
                    thinking: str | None = None, worktree: Path | None = None) -> list[str]:
    """Interactive agy behind `sh -c`, so no prompt text is ever shell-quoted and `cat` aliases cannot interfere.

    `exec "$1"` replaces sh with agy, so Rex sees agy as the pane's foreground process.

    Rex raises no alerts for a background agy pane: `AGY_ENV` turns off OSC 7501 and OSC 9;4 status reports, and a
    session-only `--settings` object, passed as one positional argument, turns off `notifications` and `title`.
    With a worktree, the same object also sets `trustedWorkspaces: [worktree]`: agy matches trusted workspaces by
    exact path, with no parent or Git worktree inheritance, so a fresh worktree would otherwise stop at the startup
    workspace-trust screen. The override is never written to settings.json.
    """
    env = ["env", *(f"{k}={v}" for k, v in AGY_ENV.items())]
    app_data = os.environ.get("ANTIGRAVITY_APP_DATA_DIR", "").strip()
    if app_data:
        env.append(f"ANTIGRAVITY_APP_DATA_DIR={Path(app_data).expanduser()}")
    values = [agy_bin, model]
    flags = ['--model "$2"']
    if mode:
        values.append(mode)
        flags.append(f'--mode "${len(values)}"')
    if thinking in AGY_EFFORTS:
        values.append(thinking)
        flags.append(f'--effort "${len(values)}"')
    settings: dict[str, Any] = {"notifications": False, "title": {"enabled": False}}
    if worktree is not None:
        settings["trustedWorkspaces"] = [str(worktree)]
    values.append(json.dumps(settings))
    flags.append(f'--settings "${len(values)}"')
    values.append(str(report_file.parent))
    add_dir = len(values)
    values.append(str(prompt_file))
    prompt = len(values)
    script = (f'exec "$1" {" ".join(flags)} --dangerously-skip-permissions --add-dir "${add_dir}" '
              f'-i "$(command cat "${prompt}")"')
    return [*env, "sh", "-c", script, "_", *values]


def launch_agy_rex(args: argparse.Namespace, rex_bin: str, agy_bin: str, worktree: Path, prompt_file: Path,
                   report_file: Path, identity_file: Path, common: dict[str, Any]) -> int:
    """Open interactive agy in a Background Agents pane, then find its conversation by the report path."""
    rex_server = resolve_rex_server()
    session_id, caller_block, caller_err = caller_pane(rex_bin, rex_server)
    if caller_err or not session_id or not caller_block:
        return emit({"ok": False, "error": caller_err or "could not resolve the caller's Rex session"}, 1)
    pane_script, pane_err = find_pane_script()
    if pane_err or not pane_script:
        return emit({"ok": False, "error": pane_err}, 1)
    agent_cmd = agy_rex_command(agy_bin, common["model"], common["mode"], report_file, prompt_file,
                                common["thinking"], worktree)

    if args.dry_run:
        placement, place_err = choose_placement(rex_bin, pane_script, session_id, caller_block, rex_server)
        if place_err or placement is None:
            return emit({"ok": False, "error": place_err}, 1)
        return emit({"ok": True, "launched": False, "dry_run": True, "surface": "rex", "placement": placement,
                     "command": [rex_bin, *placement_args(placement, session_id, args.name, worktree, agent_cmd)],
                     "env": AGY_ENV, "identity_file": str(identity_file),
                     "app_data_dir": str(antigravity_app_data_dir()), **common}, 0)

    before: set[str] = set()

    def snapshot() -> None:
        before.update(agy_conversations())

    placement, window_id, block_id, open_err = open_rex_pane(rex_bin, pane_script, session_id, caller_block,
                                                             args.name, worktree, agent_cmd, before_launch=snapshot,
                                                             rex_server=rex_server)
    if open_err is not None or placement is None:
        return emit(open_err or {"ok": False, "error": "rex launch failed"}, 1)

    # Persist identity before renaming or polling, so a later failure never orphans a live pane.
    identity: dict[str, Any] = {
        "schema_version": 1,
        "surface": "rex",
        "harness": "agy",
        "name": args.name,
        "reviewer": common["reviewer"],
        "placement": placement,
        "rex_session_id": session_id,
        "rex_window_id": window_id,
        "rex_window_label": placement.get("tab_label"),
        "rex_block_id": block_id,
        "caller_block_id": caller_block,
        "block_renamed": placement["action"] == "split",
        "model": common["model"],
        "thinking": common["thinking"],
        "mode": common["mode"],
        "model_match": common["model_match"],
        "conversation_id": "",
        "transcript": "",
        "worktree": str(worktree),
        "prompt_file": str(prompt_file),
        "report_file": str(report_file),
        "capacity_start_percent": common["capacity"].get("percent"),
        "launched_at": utc_now(),
        "closed": False,
        "watch_background_agent": None,
    }
    if rex_server:
        identity["rex_server"] = rex_server
    write_json_atomic(identity_file, identity)

    warnings: list[str] = []
    rename_new_tab(rex_bin, session_id, block_id, args.name, placement, identity, warnings, rex_server)

    report_names = sorted({str(report_file), os.path.abspath(os.path.expanduser(args.report_file))})
    deadline = time.monotonic() + max(0.0, args.start_timeout)
    found = find_agy_conversation(before, report_names)
    while found is None and time.monotonic() < deadline:
        time.sleep(min(0.5, max(0.05, deadline - time.monotonic())))
        found = find_agy_conversation(before, report_names)

    if found is None:
        write_json_atomic(identity_file, identity)
        out: dict[str, Any] = {
            "ok": False,
            "error": (f"no new Antigravity conversation naming {report_file} appeared under {agy_brain_dir()} "
                      f"within {args.start_timeout:g}s; inspect pane {block_id}, then run "
                      f"`dual_review_runner.py close --identity-file {identity_file}`"),
            "identity_file": str(identity_file),
            "rex_session_id": session_id,
            "rex_block_id": block_id,
        }
        tail = capture_pane_tail(rex_bin, session_id, block_id, rex_server=rex_server)
        if tail:
            out["pane_tail"] = tail
        if warnings:
            out["warnings"] = warnings
        return emit(out, 1)

    conversation_id, transcript = found
    identity["conversation_id"] = conversation_id
    identity["transcript"] = str(transcript)
    identity["watch_background_agent"] = {"label": args.name, "transcript": str(transcript),
                                          "completion_report": str(report_file)}
    write_json_atomic(identity_file, identity)
    out = {"ok": True, "launched": True, "identity_file": str(identity_file), **identity,
           "capacity": common["capacity"]}
    if warnings:
        out["warnings"] = warnings
    return emit(out, 0)


def refresh_transcript(identity_file: Path, identity: dict[str, Any]) -> Path | None:
    recorded = identity.get("transcript") or ""
    if recorded and Path(recorded).is_file():
        return Path(recorded)
    found = find_transcript(str(identity["pi_session_id"]))
    if found is not None:
        identity["transcript"] = str(found)
        write_json_atomic(identity_file, identity)
    return found


def cmd_status(args: argparse.Namespace) -> int:
    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "error": err}, 1)
    report_path = Path(identity["report_file"])
    report_ready = report_has_divergence(report_path, marker=args.marker)

    if identity.get("surface") == "headless":
        out: dict[str, Any] = {"ok": True, "surface": "headless", "harness": identity.get("harness", "pi"),
                               "state": "settled" if report_ready else "incomplete",
                               "report_ready": report_ready, "report_file": str(report_path),
                               "provenance": identity.get("provenance"), "closed": True}
        if identity.get("harness") == "agy":
            # Re-read the Antigravity transcript so status reports provenance as it stands now.
            provenance = agy_provenance(identity.get("conversation_id"), identity.get("model_match"),
                                        Path(identity["transcript"]) if identity.get("transcript") else None)
            out.update({"provenance": provenance, "conversation_id": identity.get("conversation_id"),
                        "transcript": provenance["transcript"] or identity.get("transcript", ""),
                        "result_status": identity.get("status")})
            if not (report_ready and provenance["ok"] and identity.get("status") == "SUCCESS"):
                out["state"] = "incomplete"
        return emit(out, 0)

    provenance = None
    if identity.get("harness") == "agy":
        recorded = str(identity.get("transcript") or "")
        transcript = Path(recorded) if recorded and Path(recorded).is_file() else None
        t_state = agy_turn_state(transcript) if transcript else "missing"
        if identity.get("conversation_id"):
            # The same file the turn state came from, whatever ANTIGRAVITY_APP_DATA_DIR says now.
            provenance = agy_provenance(identity["conversation_id"], identity.get("model_match"),
                                        Path(recorded) if recorded else None)
    else:
        transcript = refresh_transcript(identity_file, identity)
        t_state = transcript_turn_state(transcript) if transcript else "missing"
    agy = identity.get("harness") == "agy"
    if provenance is not None and provenance["planner_responses"] and not provenance["ok"]:
        state = "wrong_model"
    elif t_state == "ended":
        if not report_ready:
            state = "ended_no_report"
        elif agy and (provenance is None or not provenance["ok"]):
            # An agy reviewer is settled only on verified provenance; anything less is never `settled`.
            state = "unverified_provenance"
        else:
            state = "settled"
    elif t_state in ("working", "unanswered"):
        state = t_state
    else:
        state = "missing_transcript"

    rex_bin, _ = find_rex()
    block_alive: bool | None = None
    pane_tail = ""
    if rex_bin:
        rex_server = identity.get("rex_server") or resolve_rex_server()
        blocks, blk_err = list_session_blocks(rex_bin, str(identity["rex_session_id"]), rex_server)
        if blk_err is None and blocks is not None:
            block_alive = any(b.get("block_id") == identity["rex_block_id"] for b in blocks)
        if args.with_pane_tail and block_alive:
            pane_tail = capture_pane_tail(rex_bin, str(identity["rex_session_id"]), str(identity["rex_block_id"]),
                                          lines=args.tail_lines, rex_server=rex_server)

    out: dict[str, Any] = {
        "ok": True,
        "surface": "rex",
        "harness": identity.get("harness", "pi"),
        "state": state,
        "transcript_state": t_state,
        "report_ready": report_ready,
        "block_alive": block_alive,
        "transcript": str(transcript) if transcript else "",
        "report_file": str(report_path),
        "rex_session_id": identity["rex_session_id"],
        "rex_block_id": identity["rex_block_id"],
        "closed": bool(identity.get("closed")),
    }
    if provenance is not None:
        out["provenance"] = provenance
        out["conversation_id"] = identity.get("conversation_id")
    if pane_tail:
        out["pane_tail"] = pane_tail
    return emit(out, 0)


def live_target(rex_bin: str, identity: Mapping[str, Any],
                rex_server: str | None = None) -> tuple[dict[str, Any] | None, str | None]:
    blocks, err = list_session_blocks(rex_bin, str(identity["rex_session_id"]), rex_server)
    if err is not None:
        return None, err
    return next((b for b in blocks or [] if b.get("block_id") == identity["rex_block_id"]), None), None


def label_mismatch(target: Mapping[str, Any], identity: Mapping[str, Any], force: bool) -> str | None:
    live = str(target.get("label") or "")
    expected = str(identity["name"])
    if force or not identity.get("block_renamed", True) or not live or live == expected:
        return None
    return f"live label {live!r} does not match recorded name {expected!r} (pass --force to override)"


def cmd_send(args: argparse.Namespace) -> int:
    if not args.text.strip() or CONTROL_RE.search(args.text):
        return emit({"ok": False, "error": "text must be a non-empty single line without control characters"}, 1)
    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "error": err}, 1)
    if identity.get("surface") == "headless":
        return emit({"ok": False, "error": "a headless reviewer has no pane to send to; launch a new review instead"}, 1)
    rex_bin, rex_err = find_rex()
    if rex_err or not rex_bin:
        return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    session_id, block_id = str(identity["rex_session_id"]), str(identity["rex_block_id"])
    rex_server = identity.get("rex_server") or resolve_rex_server()
    target, blk_err = live_target(rex_bin, identity, rex_server)
    if blk_err is not None:
        return emit({"ok": False, "error": blk_err}, 1)
    if target is None:
        return emit({"ok": False, "error": f"block {block_id} is not present in session {session_id}"}, 1)
    mismatch = label_mismatch(target, identity, args.force)
    if mismatch:
        return emit({"ok": False, "error": f"refusing to send to block {block_id}: {mismatch}"}, 1)

    steps = [] if args.no_clear else [["send-key", "-s", session_id, "-b", block_id, "ctrl+u"]]
    steps += [["send", "-s", session_id, "-b", block_id, "--", args.text], ["send-key", "-s", session_id, "-b", block_id, "enter"]]
    for step in steps:
        rc, _, step_err = run_rex(rex_bin, step, rex_server=rex_server)
        if rc != 0:
            return emit({"ok": False, "error": f"rex {' '.join(step[:1] + step[-1:])} failed: {step_err.strip()}"}, 1)
    return emit({"ok": True, "sent": True, "rex_session_id": session_id, "rex_block_id": block_id,
                 "sent_at": utc_now()}, 0)


def finish_close(identity_file: Path, identity: dict[str, Any], already_closed: bool) -> int:
    identity["closed"] = True
    identity.setdefault("closed_at", utc_now())
    write_json_atomic(identity_file, identity)
    return emit({"ok": True, "closed": True, "already_closed": already_closed, "surface": identity.get("surface"),
                 "rex_session_id": identity.get("rex_session_id"), "rex_block_id": identity.get("rex_block_id")}, 0)


def cmd_close(args: argparse.Namespace) -> int:
    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "error": err}, 1)
    if identity.get("surface") == "headless":
        return finish_close(identity_file, identity, already_closed=True)
    rex_bin, rex_err = find_rex()
    if rex_err or not rex_bin:
        return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    session_id, block_id = str(identity["rex_session_id"]), str(identity["rex_block_id"])
    rex_server = identity.get("rex_server") or resolve_rex_server()
    target, blk_err = live_target(rex_bin, identity, rex_server)
    if blk_err is not None:
        if session_exists(rex_bin, session_id, rex_server) is False:
            return finish_close(identity_file, identity, already_closed=True)
        return emit({"ok": False, "error": blk_err}, 1)
    if target is None:
        return finish_close(identity_file, identity, already_closed=True)
    mismatch = label_mismatch(target, identity, args.force)
    if mismatch:
        return emit({"ok": False, "error": f"refusing to close block {block_id}: {mismatch}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)

    # Ask Pi or agy to quit cleanly first (both take /quit) (best effort; the pane is closed regardless).
    run_rex(rex_bin, ["send", "-s", session_id, "-b", block_id, "/quit"], rex_server=rex_server)
    run_rex(rex_bin, ["send-key", "-s", session_id, "-b", block_id, "enter"], rex_server=rex_server)
    if args.quit_wait > 0:
        time.sleep(args.quit_wait)

    rc, _, close_err = run_rex(rex_bin, ["block", "close", "-s", session_id, block_id], rex_server=rex_server)
    if rc != 0:
        return emit({"ok": False, "error": f"rex block close failed (exit {rc}): {close_err.strip()}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)

    target, after_err = live_target(rex_bin, identity, rex_server)
    if after_err is not None:
        if session_exists(rex_bin, session_id, rex_server) is False:
            return finish_close(identity_file, identity, already_closed=False)
        return emit({"ok": False, "error": f"could not verify block {block_id} is gone after close: {after_err}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)
    if target is not None:
        return emit({"ok": False, "error": f"block {block_id} is still present after close",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)
    return finish_close(identity_file, identity, already_closed=False)


def build_parser(reviewers: Mapping[str, Any] | None = None) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run pr-self-review's two cold reviewers, as dot-agents/agent-config.json names them.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="check the configured reviewers' harnesses, claude-usage.sh, and Rex")
    p_doc.add_argument("--check-capacity", action="store_true", help="also check live Claude plan capacity")
    p_doc.add_argument("--headless", action="store_true", help="skip the Rex checks (unattended runs)")

    p_launch = sub.add_parser("launch", help="start one cold reviewer")
    p_launch.add_argument("--reviewer", required=True, choices=sorted(reviewers) if reviewers else None,
                          help="a reviewer named in agent-config.json roles.reviewers")
    p_launch.add_argument("--worktree", required=True, help="clean worktree at the frozen candidate")
    p_launch.add_argument("--prompt-file", required=True, help="rendered blind review prompt")
    p_launch.add_argument("--report-file", required=True, help="the report the prompt tells the reviewer to write")
    p_launch.add_argument("--identity-file", required=True, help="where to write the launch identity JSON")
    p_launch.add_argument("--name", required=True, help="lowercase slug for Pi --name and the Rex pane label")
    p_launch.add_argument("--model", help="override the reviewer's model (default from agent-config.json)")
    p_launch.add_argument("--thinking", choices=sorted(set(THINKING_LEVELS) | set(AGY_EFFORTS)),
                          help="override the reviewer's thinking level (Pi: " + "|".join(THINKING_LEVELS)
                               + "; agy --effort: " + "|".join(AGY_EFFORTS) + ")")
    p_launch.add_argument("--headless", action="store_true",
                          help="run to completion with no Rex pane, whatever the configured surface")
    p_launch.add_argument("--skip-capacity-check", action="store_true",
                          help="skip claude-usage.sh (only reviewers with requires_claude_capacity run it)")
    p_launch.add_argument("--dry-run", action="store_true", help="print the planned command without running it")
    p_launch.add_argument("--force", action="store_true", help="allow overwriting an existing identity file")
    p_launch.add_argument("--start-timeout", type=float, default=None,
                          help="seconds to wait for the reviewer's transcript after a Rex launch "
                               "(default DUAL_REVIEW_START_TIMEOUT, else 15 for Pi and 60 for agy)")
    p_launch.add_argument("--timeout", type=float, default=3600.0,
                          help="seconds a headless run may take before it is stopped and fails (default 3600)")

    p_status = sub.add_parser("status", help="report a reviewer's state")
    p_status.add_argument("--identity-file", required=True)
    p_status.add_argument("--marker", help="optional regex the report must contain")
    p_status.add_argument("--with-pane-tail", action="store_true")
    p_status.add_argument("--tail-lines", type=int, default=25)

    p_send = sub.add_parser("send", help="type one continuation line into the reviewer's pane")
    p_send.add_argument("--identity-file", required=True)
    p_send.add_argument("--text", required=True)
    p_send.add_argument("--no-clear", action="store_true", help="skip ctrl+u before typing")
    p_send.add_argument("--force", action="store_true", help="send even if the live pane label differs")

    p_close = sub.add_parser("close", help="quit Pi or agy and close only the reviewer's recorded pane")
    p_close.add_argument("--identity-file", required=True)
    p_close.add_argument("--force", action="store_true", help="close even if the live pane label differs")
    p_close.add_argument("--quit-wait", type=float, default=2.0, help="seconds between /quit and closing the pane")
    return parser


COMMANDS = {"doctor": cmd_doctor, "launch": cmd_launch, "status": cmd_status, "send": cmd_send, "close": cmd_close}


def main(argv: Sequence[str] | None = None) -> int:
    try:
        reviewers: dict[str, dict[str, Any]] | None = agent_config.get_reviewers()
        config_err = None
    except ValueError as exc:
        reviewers, config_err = None, str(exc)
    args = build_parser(reviewers).parse_args(argv)
    if args.command in ("doctor", "launch"):
        # No built-in reviewer list: a missing or malformed agent-config.json fails closed.
        if config_err or reviewers is None:
            return emit({"ok": False, "error": f"agent config: {config_err}"}, 1)
        args.reviewers = reviewers
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
