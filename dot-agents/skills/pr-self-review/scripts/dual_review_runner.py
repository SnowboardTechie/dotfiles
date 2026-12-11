#!/usr/bin/env python3
"""Run the two cold reviewers of a `pr-self-review`: Claude Opus and Gemini Neon.

Each reviewer is a fresh Pi session with no orchestrator context, started from
one rendered copy of `references/blind-review-prompt.md`:

- `opus`: `claude-code/claude-opus-5-5`, `high` thinking (counts against the
  Claude plan, so its launch checks `claude-usage.sh --check-capacity` first);
- `neon`: `google-ai-ultra/gemini-4-neon`, `high` thinking (no Claude quota).

Interactive (default): each reviewer opens as a visible background agent in the
caller's "Background Agents" Rex tab, placed by the handoff skill's
`rex_background_agent_pane.py`, and the launch output carries the
`watch_background_agent` arguments. Headless (`--headless`): for unattended
`pi -p` runs with no Rex pane; the reviewer runs to completion in the
foreground and its model provenance and report are checked before returning.

Standard library only. Every subcommand prints one JSON object to stdout.
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

REVIEWERS: dict[str, dict[str, Any]] = {
    "opus": {"model": "claude-code/claude-opus-5-5", "thinking": "high", "requires_claude_capacity": True},
    "neon": {"model": "google-ai-ultra/gemini-4-neon", "thinking": "high", "requires_claude_capacity": False},
}
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh")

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


def run_rex(rex_bin: str, args: Sequence[str], timeout: float = 30.0) -> tuple[int, str, str]:
    try:
        done = subprocess.run([rex_bin, *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def run_rex_json(rex_bin: str, args: Sequence[str]) -> tuple[dict[str, Any] | None, str | None]:
    rc, stdout, stderr = run_rex(rex_bin, args)
    if rc != 0:
        return None, f"rex {' '.join(args[:3])} exited {rc}: {(stderr or stdout or '').strip()}"
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        return None, f"rex {' '.join(args[:3])} returned non-JSON output: {exc}"
    if not isinstance(data, dict):
        return None, f"rex {' '.join(args[:3])} returned unexpected JSON type: {type(data).__name__}"
    return data, None


def caller_pane(rex_bin: str) -> tuple[str | None, str | None, str | None]:
    """(session_id, block_id, error) for the caller's pane, from `rex whoami --json`.

    Rex stopped setting REX_SESSION in new panes in 0.1.0-preview.23; only REX_BLOCK is reliable.
    """
    rex_block = os.environ.get("REX_BLOCK", "").strip()
    if not rex_block:
        return None, None, (
            "REX_BLOCK is not set: run inside a Rex pane for visible reviewers, "
            "or pass --headless for an unattended run"
        )
    data, err = run_rex_json(rex_bin, ["whoami", "--json"])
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
    rex_bin: str, pane_script: Path, session_id: str, caller_block: str
) -> tuple[dict[str, Any] | None, str | None]:
    rc, listing, stderr = run_rex(rex_bin, ["window", "ls", "-s", session_id, "--json"])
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


def list_session_blocks(rex_bin: str, session_id: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    data, err = run_rex_json(rex_bin, ["block", "ls", "-s", session_id, "--json"])
    if err is not None or data is None:
        return None, err
    blocks = data.get("blocks")
    return ([b for b in blocks if isinstance(b, dict)] if isinstance(blocks, list) else []), None


def session_exists(rex_bin: str, session_id: str) -> bool | None:
    data, err = run_rex_json(rex_bin, ["session", "ls", "--json"])
    if err is not None or data is None:
        return None
    return any(isinstance(s, dict) and s.get("session_id") == session_id for s in data.get("sessions") or [])


def capture_pane_tail(rex_bin: str, session_id: str, block_id: str, lines: int = 25) -> str:
    rc, stdout, _ = run_rex(rex_bin, ["capture", "-s", session_id, "-b", block_id, "--trim"], timeout=15.0)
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
        required += ["rex_session_id", "rex_block_id", "pi_session_id"]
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


def cmd_doctor(args: argparse.Namespace) -> int:
    problems: list[str] = []
    pi_bin, pi_err = find_pi()
    if pi_err:
        problems.append(pi_err)
    usage_script, usage_err = find_usage_script()
    if usage_err:
        problems.append(usage_err)

    rex_bin = caller_session = caller_block = None
    if not args.headless:
        rex_bin, rex_err = find_rex()
        if rex_err:
            problems.append(rex_err)
        else:
            caller_session, caller_block, caller_err = caller_pane(rex_bin)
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
        else:
            problems.append("cannot check capacity without claude-usage.sh")

    return emit(
        {
            "ok": not problems,
            "rex": rex_bin,
            "caller_session_id": caller_session,
            "caller_block_id": caller_block,
            "pi": pi_bin,
            "usage_script": str(usage_script) if usage_script else None,
            "reviewers": REVIEWERS,
            "capacity": capacity,
            "problems": problems,
        },
        0 if not problems else 1,
    )


def cmd_launch(args: argparse.Namespace) -> int:
    reviewer = REVIEWERS[args.reviewer]
    model = args.model or reviewer["model"]
    thinking = args.thinking or reviewer["thinking"]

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

    pi_bin, pi_err = find_pi()
    if pi_err or not pi_bin:
        return emit({"ok": False, "error": pi_err or "pi not found"}, 1)

    rex_bin = None
    if not args.headless:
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

    common = {"reviewer": args.reviewer, "model": model, "thinking": thinking, "capacity": capacity}
    if args.headless:
        return launch_headless(args, pi_bin, worktree, prompt_file, report_file, identity_file, common)
    assert rex_bin is not None
    return launch_rex(args, rex_bin, pi_bin, worktree, prompt_file, report_file, identity_file, common)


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


def launch_rex(args: argparse.Namespace, rex_bin: str, pi_bin: str, worktree: Path, prompt_file: Path,
               report_file: Path, identity_file: Path, common: dict[str, Any]) -> int:
    session_id, caller_block, caller_err = caller_pane(rex_bin)
    if caller_err or not session_id or not caller_block:
        return emit({"ok": False, "error": caller_err or "could not resolve the caller's Rex session"}, 1)
    pane_script, pane_err = find_pane_script()
    if pane_err or not pane_script:
        return emit({"ok": False, "error": pane_err}, 1)

    pi_session_id = str(uuid.uuid4())
    agent_cmd = [*ENV_PREFIX, "PI_REX_NO_RENAME=1", pi_bin, "--name", args.name, "--session-id", pi_session_id,
                 "--model", common["model"], "--thinking", common["thinking"], f"@{prompt_file}"]

    if args.dry_run:
        placement, place_err = choose_placement(rex_bin, pane_script, session_id, caller_block)
        if place_err or placement is None:
            return emit({"ok": False, "error": place_err}, 1)
        return emit({"ok": True, "launched": False, "dry_run": True, "surface": "rex", "placement": placement,
                     "command": [rex_bin, *placement_args(placement, session_id, args.name, worktree, agent_cmd)],
                     **common}, 0)

    lock_file = lock_path()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            placement, place_err = choose_placement(rex_bin, pane_script, session_id, caller_block)
            if place_err or placement is None:
                return emit({"ok": False, "error": place_err}, 1)
            rex_args = placement_args(placement, session_id, args.name, worktree, agent_cmd)
            resp, launch_err = run_rex_json(rex_bin, rex_args)
            if launch_err or resp is None:
                return emit({"ok": False, "error": launch_err or "rex launch failed", "placement": placement}, 1)
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)

    window_id, block_id = launch_ids(resp)
    window_id = window_id or str(placement.get("window_id") or "")
    if not block_id:
        return emit({"ok": False, "error": "rex launch response has no block_id", "raw_response": resp}, 1)

    # Persist identity before renaming or polling, so a later failure never orphans a live pane.
    identity: dict[str, Any] = {
        "schema_version": 1,
        "surface": "rex",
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
    write_json_atomic(identity_file, identity)

    warnings: list[str] = []
    if placement["action"] == "new":
        rc, _, rename_err = run_rex(rex_bin, ["block", "rename", "-s", session_id, block_id, args.name])
        if rc == 0:
            identity["block_renamed"] = True
        else:
            warnings.append(f"block rename failed (exit {rc}): {rename_err.strip()}")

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
        pane_tail = capture_pane_tail(rex_bin, session_id, block_id)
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
        return emit({"ok": True, "surface": "headless", "state": "settled" if report_ready else "incomplete",
                     "report_ready": report_ready, "report_file": str(report_path),
                     "provenance": identity.get("provenance"), "closed": True}, 0)

    transcript = refresh_transcript(identity_file, identity)
    t_state = transcript_turn_state(transcript) if transcript else "missing"
    if t_state == "ended":
        state = "settled" if report_ready else "ended_no_report"
    elif t_state in ("working", "unanswered"):
        state = t_state
    else:
        state = "missing_transcript"

    rex_bin, _ = find_rex()
    block_alive: bool | None = None
    pane_tail = ""
    if rex_bin:
        blocks, blk_err = list_session_blocks(rex_bin, str(identity["rex_session_id"]))
        if blk_err is None and blocks is not None:
            block_alive = any(b.get("block_id") == identity["rex_block_id"] for b in blocks)
        if args.with_pane_tail and block_alive:
            pane_tail = capture_pane_tail(rex_bin, str(identity["rex_session_id"]), str(identity["rex_block_id"]),
                                          lines=args.tail_lines)

    out: dict[str, Any] = {
        "ok": True,
        "surface": "rex",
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
    if pane_tail:
        out["pane_tail"] = pane_tail
    return emit(out, 0)


def live_target(rex_bin: str, identity: Mapping[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    blocks, err = list_session_blocks(rex_bin, str(identity["rex_session_id"]))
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
    target, blk_err = live_target(rex_bin, identity)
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
        rc, _, step_err = run_rex(rex_bin, step)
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
    target, blk_err = live_target(rex_bin, identity)
    if blk_err is not None:
        if session_exists(rex_bin, session_id) is False:
            return finish_close(identity_file, identity, already_closed=True)
        return emit({"ok": False, "error": blk_err}, 1)
    if target is None:
        return finish_close(identity_file, identity, already_closed=True)
    mismatch = label_mismatch(target, identity, args.force)
    if mismatch:
        return emit({"ok": False, "error": f"refusing to close block {block_id}: {mismatch}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)

    # Ask Pi to quit cleanly first (best effort; the pane is closed regardless).
    run_rex(rex_bin, ["send", "-s", session_id, "-b", block_id, "/quit"])
    run_rex(rex_bin, ["send-key", "-s", session_id, "-b", block_id, "enter"])
    if args.quit_wait > 0:
        time.sleep(args.quit_wait)

    rc, _, close_err = run_rex(rex_bin, ["block", "close", "-s", session_id, block_id])
    if rc != 0:
        return emit({"ok": False, "error": f"rex block close failed (exit {rc}): {close_err.strip()}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)

    target, after_err = live_target(rex_bin, identity)
    if after_err is not None:
        if session_exists(rex_bin, session_id) is False:
            return finish_close(identity_file, identity, already_closed=False)
        return emit({"ok": False, "error": f"could not verify block {block_id} is gone after close: {after_err}",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)
    if target is not None:
        return emit({"ok": False, "error": f"block {block_id} is still present after close",
                     "rex_session_id": session_id, "rex_block_id": block_id}, 1)
    return finish_close(identity_file, identity, already_closed=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Run pr-self-review's two cold reviewers (Claude Opus and Gemini Neon).")
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="check pi, claude-usage.sh, and (unless --headless) Rex")
    p_doc.add_argument("--check-capacity", action="store_true", help="also check live Claude plan capacity")
    p_doc.add_argument("--headless", action="store_true", help="skip the Rex checks (unattended runs)")

    p_launch = sub.add_parser("launch", help="start one cold reviewer")
    p_launch.add_argument("--reviewer", required=True, choices=sorted(REVIEWERS))
    p_launch.add_argument("--worktree", required=True, help="clean worktree at the frozen candidate")
    p_launch.add_argument("--prompt-file", required=True, help="rendered blind review prompt, passed as @file")
    p_launch.add_argument("--report-file", required=True, help="the report the prompt tells the reviewer to write")
    p_launch.add_argument("--identity-file", required=True, help="where to write the launch identity JSON")
    p_launch.add_argument("--name", required=True, help="lowercase slug for Pi --name and the Rex pane label")
    p_launch.add_argument("--model", help="override the reviewer's model (default from the registry)")
    p_launch.add_argument("--thinking", choices=THINKING_LEVELS, help="override the reviewer's thinking level")
    p_launch.add_argument("--headless", action="store_true", help="run `pi -p` in the foreground with no Rex pane")
    p_launch.add_argument("--skip-capacity-check", action="store_true", help="skip claude-usage.sh (opus only)")
    p_launch.add_argument("--dry-run", action="store_true", help="print the planned command without running it")
    p_launch.add_argument("--force", action="store_true", help="allow overwriting an existing identity file")
    p_launch.add_argument("--start-timeout", type=float,
                          default=float(os.environ.get("DUAL_REVIEW_START_TIMEOUT", "15")),
                          help="seconds to wait for the Pi transcript after a Rex launch (default 15)")
    p_launch.add_argument("--timeout", type=float, default=3600.0,
                          help="seconds a --headless run may take before it is stopped and fails (default 3600)")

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

    p_close = sub.add_parser("close", help="quit Pi and close only the reviewer's recorded pane")
    p_close.add_argument("--identity-file", required=True)
    p_close.add_argument("--force", action="store_true", help="close even if the live pane label differs")
    p_close.add_argument("--quit-wait", type=float, default=2.0, help="seconds between /quit and closing the pane")
    return parser


COMMANDS = {"doctor": cmd_doctor, "launch": cmd_launch, "status": cmd_status, "send": cmd_send, "close": cmd_close}


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return COMMANDS[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
