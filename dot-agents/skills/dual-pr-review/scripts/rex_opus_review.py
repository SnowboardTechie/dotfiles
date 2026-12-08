#!/usr/bin/env python3
"""Launch, monitor, nudge, and close an independent Claude Opus reviewer in Rex.

Designed for the temporary Antigravity-only `dual-pr-review` bridge skill:
Antigravity runs outside Rex (so `REX_SESSION`/`REX_BLOCK` are absent), starts
a Claude Opus 5.5 (`high` thinking by default) Pi background reviewer inside
one shared `agy-reviews` Rex session (one unfocused tab per PR), waits for it
to settle without polling loops, and closes only its recorded pane once done.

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

DEFAULT_SESSION = "agy-reviews"
DEFAULT_MODEL = "claude-code/claude-opus-5-5"
DEFAULT_THINKING = "high"
THINKING_LEVELS = ("off", "minimal", "low", "medium", "high", "xhigh")

NAME_RE = re.compile(r"\A[a-z0-9][a-z0-9._-]{0,63}\Z")
CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
PERCENT_RE = re.compile(r"([0-9]+)%")
FENCE_RE = re.compile(r"^[ \t]*(?:```|~~~)")
HEADING_RE = re.compile(r"^#{1,6}[ \t]")
DIVERGENCE_RE = re.compile(r"^(?:\*\*)?Divergence:")

MACOS_REX_CLI = Path(
    "Library/Application Support/com.superlogical.rex/"
    "RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
)
PI_FALLBACK_PATHS = (
    Path("/opt/homebrew/bin/pi"),
    Path("/run/current-system/sw/bin/pi"),
    Path("/usr/local/bin/pi"),
)


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def emit(payload: Mapping[str, Any], exit_code: int = 0) -> int:
    print(json.dumps(payload, indent=2))
    return exit_code


def _is_gui_rex_app(path: str | Path) -> bool:
    """Reject /Applications/Rex.app/... which launches the GUI binary on macOS."""
    raw = str(path)
    if "/Applications/Rex.app/" in raw or raw.endswith("/Applications/Rex.app"):
        return True
    try:
        resolved = str(Path(raw).resolve())
    except OSError:
        resolved = raw
    return "/Applications/Rex.app/" in resolved


def _is_executable_file(path: Path) -> bool:
    return path.is_file() and os.access(path, os.X_OK)


def find_rex(env: Mapping[str, str] | None = None) -> tuple[str | None, str | None]:
    """Locate the Rex CLI binary without touching /Applications/Rex.app."""
    env = os.environ if env is None else env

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

    home = Path(env.get("HOME") or Path.home())
    macos_cli = home / MACOS_REX_CLI
    if _is_executable_file(macos_cli):
        return str(macos_cli), None

    return None, (
        "rex CLI not found via REX_BIN, REX_BIN_DIR, PATH, or "
        f"~/{MACOS_REX_CLI} (never use /Applications/Rex.app/Contents/MacOS/rex)"
    )


def find_pi(env: Mapping[str, str] | None = None) -> tuple[str | None, str | None]:
    env = os.environ if env is None else env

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


def find_usage_script(env: Mapping[str, str] | None = None) -> tuple[Path | None, str | None]:
    env = os.environ if env is None else env

    explicit = env.get("DUAL_PR_REVIEW_USAGE_SCRIPT", "").strip()
    if explicit:
        candidate = Path(explicit).expanduser()
        if _is_executable_file(candidate):
            return candidate, None
        return None, f"DUAL_PR_REVIEW_USAGE_SCRIPT is not executable: {candidate}"

    # Sibling inside the dotfiles skill pool (works through symlinks via resolve()).
    sibling = (
        Path(__file__).resolve().parents[2]
        / "coding-agent-handoff-supervision"
        / "scripts"
        / "claude-usage.sh"
    )
    if _is_executable_file(sibling):
        return sibling, None

    home = Path(env.get("HOME") or Path.home())
    fallback = (
        home
        / "code"
        / "dotfiles"
        / "dot-agents"
        / "skills"
        / "coding-agent-handoff-supervision"
        / "scripts"
        / "claude-usage.sh"
    )
    if _is_executable_file(fallback):
        return fallback, None

    return None, f"claude-usage.sh not found at {sibling} or {fallback}"


def _path_is_under(child: Path, root: Path) -> bool:
    try:
        child.relative_to(root)
        return True
    except ValueError:
        return False


def resolve_subscription(
    worktree: Path | None,
    requested: str = "auto",
    env: Mapping[str, str] | None = None,
) -> tuple[str, Path | None]:
    """Return (subscription_name, claude_config_dir_or_none).

    SGG worktrees under ~/code/sgg use Bryan's work subscription (config dir unset);
    all other repositories use the personal subscription (~/.claude-personal).
    """
    env = os.environ if env is None else env
    home = Path(env.get("HOME") or Path.home())
    personal_dir = home / ".claude-personal"

    if requested == "work":
        return "work", None
    if requested == "personal":
        return "personal", personal_dir
    if worktree is None:
        return "personal", personal_dir

    sgg_root_raw = Path(env.get("DUAL_PR_REVIEW_SGG_ROOT") or (home / "code" / "sgg")).expanduser()
    wt_expanded = worktree.expanduser()
    # Normalize lexical `..` segments before comparing so `~/code/sgg/../other` never matches `sgg`.
    candidates = [
        (Path(os.path.abspath(str(wt_expanded))), Path(os.path.abspath(str(sgg_root_raw)))),
    ]
    try:
        candidates.append((wt_expanded.resolve(), sgg_root_raw.resolve()))
    except OSError:
        pass
    for wt_path, root_path in candidates:
        if _path_is_under(wt_path, root_path):
            return "work", None
    return "personal", personal_dir


def check_capacity(
    usage_script: Path,
    claude_config_dir: Path | None,
    env: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Run `claude-usage.sh --check-capacity` and enforce 75% (5h) / 90% (weekly).

    Always passes `--check-capacity` so stale render-mode cache never fails open
    when live network or Keychain access is unavailable.
    """
    run_env = dict(os.environ if env is None else env)
    if claude_config_dir is None:
        run_env.pop("CLAUDE_CONFIG_DIR", None)
    else:
        run_env["CLAUDE_CONFIG_DIR"] = str(claude_config_dir)

    try:
        done = subprocess.run(
            [str(usage_script), "--check-capacity"],
            capture_output=True,
            text=True,
            env=run_env,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"ok": False, "error": f"claude-usage.sh failed: {exc}"}

    raw = (done.stdout or "").strip()
    if done.returncode != 0:
        detail = (done.stderr or raw or f"exit {done.returncode}").strip()
        return {"ok": False, "error": f"claude-usage.sh exited {done.returncode}: {detail}", "raw": raw}

    match = PERCENT_RE.search(raw)
    if not match:
        return {
            "ok": False,
            "error": f"could not parse capacity percentage from claude-usage.sh output: {raw!r}",
            "raw": raw,
        }

    percent = int(match.group(1))
    is_weekly = "weekly" in raw.lower()
    window = "weekly" if is_weekly else "5h"
    threshold = 90 if is_weekly else 75
    within = percent < threshold
    result: dict[str, Any] = {
        "ok": within,
        "percent": percent,
        "window": window,
        "threshold": threshold,
        "raw": raw,
    }
    if not within:
        result["error"] = f"Claude {window} capacity {percent}% meets/exceeds threshold {threshold}%"
    return result


def run_rex(
    rex_bin: str,
    args: Sequence[str],
    timeout: float = 30.0,
) -> tuple[int, str, str]:
    try:
        done = subprocess.run(
            [rex_bin, *args],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return -1, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def run_rex_json(
    rex_bin: str,
    args: Sequence[str],
    timeout: float = 30.0,
) -> tuple[dict[str, Any] | None, str | None]:
    rc, stdout, stderr = run_rex(rex_bin, args, timeout=timeout)
    if rc != 0:
        detail = (stderr or stdout or f"exit {rc}").strip()
        return None, f"rex {' '.join(args[:3])} exited {rc}: {detail}"
    try:
        data = json.loads(stdout)
    except ValueError as exc:
        return None, f"rex {' '.join(args[:3])} returned non-JSON output: {exc}"
    if not isinstance(data, dict):
        return None, f"rex {' '.join(args[:3])} returned unexpected JSON type: {type(data).__name__}"
    return data, None


def find_session_by_label(rex_bin: str, label: str) -> tuple[str | None, str | None]:
    data, err = run_rex_json(rex_bin, ["session", "ls", "--json"])
    if err is not None or data is None:
        return None, err
    for item in data.get("sessions") or []:
        if isinstance(item, dict) and item.get("label") == label and item.get("session_id"):
            return str(item["session_id"]), None
    return None, None


def _session_exists(rex_bin: str, session_id: str) -> bool | None:
    """Return True/False when session ls succeeds, or None when Rex cannot be queried."""
    data, err = run_rex_json(rex_bin, ["session", "ls", "--json"])
    if err is not None or data is None:
        return None
    return any(
        isinstance(s, dict) and s.get("session_id") == session_id
        for s in (data.get("sessions") or [])
    )


def _build_launch_args(
    existing_sid: str | None,
    session_label: str,
    tab_label: str,
    worktree: Path,
    agent_cmd: Sequence[str],
) -> tuple[str, list[str]]:
    if existing_sid:
        return (
            "window_new",
            [
                "window",
                "new",
                "-s",
                existing_sid,
                tab_label,
                "--focus=false",
                "--keep-open",
                "-c",
                str(worktree),
                "--json",
                "--",
                *agent_cmd,
            ],
        )
    return (
        "session_new",
        [
            "session",
            "new",
            session_label,
            "--window",
            tab_label,
            "--keep-open",
            "-c",
            str(worktree),
            "--json",
            "--",
            *agent_cmd,
        ],
    )


def extract_launch_ids(resp: Mapping[str, Any], fallback_session_id: str | None = None) -> tuple[str, str, str]:
    """Extract (session_id, window_id, block_id) from rex session new OR rex window new JSON."""
    session_id = str(resp.get("session_id") or resp.get("session") or fallback_session_id or "")

    window_id = ""
    block_id = ""

    initial_windows = resp.get("initial_windows")
    if isinstance(initial_windows, list) and initial_windows:
        first = initial_windows[0]
        if isinstance(first, dict):
            window_id = str(first.get("window_id") or "")
            bids = first.get("block_ids")
            if isinstance(bids, list) and bids:
                block_id = str(bids[0])

    if not window_id:
        window_id = str(resp.get("window_id") or "")
    if not block_id:
        bids = resp.get("block_ids")
        if isinstance(bids, list) and bids:
            block_id = str(bids[0])
        elif resp.get("block_id"):
            block_id = str(resp["block_id"])

    return session_id, window_id, block_id


def pi_agent_dir(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    configured = env.get("PI_CODING_AGENT_DIR") or env.get("PI_AGENT_DIR")
    if configured:
        return Path(configured).expanduser()
    home = Path(env.get("HOME") or Path.home())
    return home / ".pi" / "agent"


def find_transcript(pi_session_id: str, env: Mapping[str, str] | None = None) -> Path | None:
    sessions_dir = pi_agent_dir(env) / "sessions"
    if not sessions_dir.is_dir():
        return None
    matches = sorted(sessions_dir.glob(f"*/*_{pi_session_id}.jsonl"))
    return matches[-1] if matches else None


def transcript_turn_state(path: Path) -> str:
    """Return 'working', 'ended', 'unanswered', or 'missing' from the last 40 Pi JSONL records."""
    if not path.is_file():
        return "missing"
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()[-40:]
    except OSError:
        return "missing"

    state = ""
    for line in lines:
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if not isinstance(record, dict) or record.get("type") != "message":
            continue
        msg = record.get("message")
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "assistant":
            state = "working" if msg.get("stopReason") == "toolUse" else "ended"
        elif role in ("user", "toolResult"):
            state = "unanswered"
    return state or "missing"


def report_has_divergence(report_path: Path, marker: str | None = None) -> bool:
    """True when report_path's last Markdown section has a Divergence: line (matching rex_wait.sh)."""
    if not report_path.is_file():
        return False
    try:
        text = report_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False

    fence = False
    found = False
    for line in text.splitlines():
        if FENCE_RE.match(line):
            fence = not fence
            continue
        if fence:
            continue
        if HEADING_RE.match(line):
            found = False
            continue
        if DIVERGENCE_RE.match(line):
            found = True

    if not found:
        return False
    if marker and not re.search(marker, text):
        return False
    return True


def capture_pane_tail(rex_bin: str, session_id: str, block_id: str, lines: int = 25) -> str:
    rc, stdout, _ = run_rex(
        rex_bin,
        ["capture", "-s", session_id, "-b", block_id, "--trim"],
        timeout=15.0,
    )
    if rc != 0:
        return ""
    return "\n".join(stdout.splitlines()[-lines:])


def write_json_atomic(path: Path, payload: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        os.replace(tmp_name, path)
    except Exception:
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
    for field in ("rex_session_id", "rex_block_id", "pi_session_id", "report_file", "name"):
        if not data.get(field):
            return None, f"identity file {path} missing required field {field!r}"
    return data, None


def list_session_blocks(rex_bin: str, session_id: str) -> tuple[list[dict[str, Any]] | None, str | None]:
    data, err = run_rex_json(rex_bin, ["block", "ls", "-s", session_id, "--json"])
    if err is not None or data is None:
        return None, err
    blocks = data.get("blocks")
    if not isinstance(blocks, list):
        return [], None
    return [b for b in blocks if isinstance(b, dict)], None


def _lock_path(env: Mapping[str, str] | None = None) -> Path:
    env = os.environ if env is None else env
    explicit = env.get("DUAL_PR_REVIEW_REX_LOCK", "").strip()
    if explicit:
        return Path(explicit).expanduser()
    tmp = Path(env.get("TMPDIR") or tempfile.gettempdir())
    return tmp / "dual-pr-review-rex-launch.lock"


def _validate_label(kind: str, value: str) -> str | None:
    if not value.strip() or CONTROL_RE.search(value) or value.lstrip().startswith("-"):
        return f"invalid {kind} label {value!r} (must be non-empty, control-free, and not start with '-')"
    return None


def _finish_close(
    identity_file: Path,
    identity: dict[str, Any],
    session_id: str,
    block_id: str,
    already_closed: bool,
) -> int:
    identity["closed"] = True
    identity["closed_at"] = utc_now()
    write_json_atomic(identity_file, identity)
    return emit(
        {
            "ok": True,
            "closed": True,
            "already_closed": already_closed,
            "rex_session_id": session_id,
            "rex_block_id": block_id,
        },
        0,
    )


def cmd_doctor(args: argparse.Namespace) -> int:
    problems: list[str] = []
    rex_bin, rex_err = find_rex()
    if rex_err:
        problems.append(rex_err)
    pi_bin, pi_err = find_pi()
    if pi_err:
        problems.append(pi_err)
    usage_script, usage_err = find_usage_script()
    if usage_err:
        problems.append(usage_err)

    session_id = None
    rex_reachable = False
    if rex_bin:
        sid, sess_err = find_session_by_label(rex_bin, args.session)
        if sess_err:
            problems.append(sess_err)
        else:
            rex_reachable = True
            session_id = sid

    worktree = Path(args.worktree) if args.worktree else None
    subscription, config_dir = resolve_subscription(worktree, args.subscription)
    capacity = None
    if args.check_capacity:
        if usage_script:
            capacity = check_capacity(usage_script, config_dir)
            if not capacity.get("ok"):
                problems.append(capacity.get("error", "capacity check failed"))
        else:
            problems.append("cannot check capacity without claude-usage.sh")

    ok = not problems
    return emit(
        {
            "ok": ok,
            "rex": rex_bin,
            "rex_reachable": rex_reachable,
            "pi": pi_bin,
            "usage_script": str(usage_script) if usage_script else None,
            "session_label": args.session,
            "session_id": session_id,
            "default_model": DEFAULT_MODEL,
            "default_thinking": DEFAULT_THINKING,
            "subscription": subscription,
            "capacity": capacity,
            "problems": problems,
        },
        0 if ok else 1,
    )


def cmd_launch(args: argparse.Namespace) -> int:
    if not NAME_RE.fullmatch(args.name):
        return emit({"ok": False, "error": f"invalid agent name {args.name!r}; expected lowercase slug"}, 1)
    for kind, value in (("tab", args.tab), ("session", args.session)):
        label_err = _validate_label(kind, value)
        if label_err:
            return emit({"ok": False, "error": label_err}, 1)

    worktree_raw = Path(args.worktree).expanduser()
    if not worktree_raw.is_dir():
        return emit({"ok": False, "error": f"worktree directory does not exist: {worktree_raw}"}, 1)
    worktree = worktree_raw.resolve()

    prompt_file = Path(args.prompt_file).expanduser().resolve()
    if not prompt_file.is_file():
        return emit({"ok": False, "error": f"prompt file does not exist: {prompt_file}"}, 1)
    if not prompt_file.read_text(encoding="utf-8", errors="replace").strip():
        return emit({"ok": False, "error": f"prompt file is empty: {prompt_file}"}, 1)

    report_file = Path(args.report_file).expanduser().resolve()
    identity_file = Path(args.identity_file).expanduser().resolve()
    if identity_file.exists() and not args.force:
        return emit(
            {
                "ok": False,
                "error": f"identity file already exists (use a fresh path or --force): {identity_file}",
            },
            1,
        )

    rex_bin, rex_err = find_rex()
    if rex_err or not rex_bin:
        return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    pi_bin, pi_err = find_pi()
    if pi_err or not pi_bin:
        return emit({"ok": False, "error": pi_err or "pi not found"}, 1)

    subscription, config_dir = resolve_subscription(worktree_raw, args.subscription)

    capacity: dict[str, Any] = {"ok": True, "skipped": True}
    if not args.skip_capacity_check:
        usage_script, usage_err = find_usage_script()
        if usage_err or not usage_script:
            return emit({"ok": False, "error": usage_err or "claude-usage.sh not found"}, 1)
        capacity = check_capacity(usage_script, config_dir)
        if not capacity.get("ok"):
            return emit(
                {
                    "ok": False,
                    "error": capacity.get("error", "capacity check failed"),
                    "subscription": subscription,
                    "capacity": capacity,
                },
                1,
            )

    pi_session_id = str(uuid.uuid4())
    if config_dir is None:
        env_prefix = [
            "env",
            "-u",
            "PI_CLAUDE_CODE_CONFIG_DIR",
            "-u",
            "CLAUDE_CONFIG_DIR",
            "PI_PROGRAM_STATUS=0",
            "PI_REX_NO_RENAME=1",
        ]
    else:
        env_prefix = [
            "env",
            f"PI_CLAUDE_CODE_CONFIG_DIR={config_dir}",
            f"CLAUDE_CONFIG_DIR={config_dir}",
            "PI_PROGRAM_STATUS=0",
            "PI_REX_NO_RENAME=1",
        ]

    agent_cmd = [
        *env_prefix,
        pi_bin,
        "--name",
        args.name,
        "--session-id",
        pi_session_id,
        "--model",
        args.model,
        "--thinking",
        args.thinking,
        f"@{prompt_file}",
    ]

    if args.dry_run:
        existing_sid, sess_err = find_session_by_label(rex_bin, args.session)
        if sess_err:
            return emit({"ok": False, "error": sess_err}, 1)
        action, rex_args = _build_launch_args(existing_sid, args.session, args.tab, worktree, agent_cmd)
        return emit(
            {
                "ok": True,
                "launched": False,
                "dry_run": True,
                "action": action,
                "rex_session_label": args.session,
                "rex_session_id": existing_sid,
                "rex_window_label": args.tab,
                "subscription": subscription,
                "model": args.model,
                "thinking": args.thinking,
                "capacity": capacity,
                "command": [rex_bin, *rex_args],
            },
            0,
        )

    lock_file = _lock_path()
    lock_file.parent.mkdir(parents=True, exist_ok=True)
    with open(lock_file, "a+", encoding="utf-8") as lock_handle:
        fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
        try:
            existing_sid, sess_err = find_session_by_label(rex_bin, args.session)
            if sess_err:
                return emit({"ok": False, "error": sess_err}, 1)

            action, rex_args = _build_launch_args(existing_sid, args.session, args.tab, worktree, agent_cmd)
            resp, launch_err = run_rex_json(rex_bin, rex_args, timeout=30.0)
            if launch_err or resp is None:
                return emit({"ok": False, "error": launch_err or "rex launch failed", "action": action}, 1)
        finally:
            fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)

    session_id, window_id, block_id = extract_launch_ids(resp, fallback_session_id=existing_sid)
    if not session_id or not block_id:
        return emit(
            {
                "ok": False,
                "error": "rex launch response missing session_id or block_id",
                "raw_response": resp,
            },
            1,
        )

    # Persist identity immediately so a subsequent rename/poll failure never orphans a live pane.
    identity: dict[str, Any] = {
        "schema_version": 1,
        "surface": "rex",
        "name": args.name,
        "action": action,
        "rex_session_label": args.session,
        "rex_session_id": session_id,
        "rex_window_id": window_id,
        "rex_window_label": args.tab,
        "rex_block_id": block_id,
        "block_renamed": False,
        "kind": "pi",
        "model": args.model,
        "thinking": args.thinking,
        "subscription": subscription,
        "pi_session_id": pi_session_id,
        "transcript": "",
        "worktree": str(worktree),
        "prompt_file": str(prompt_file),
        "report_file": str(report_file),
        "capacity_start_percent": capacity.get("percent"),
        "capacity_window": capacity.get("window"),
        "capacity_threshold": capacity.get("threshold"),
        "launched_at": utc_now(),
        "closed": False,
    }
    write_json_atomic(identity_file, identity)

    warnings: list[str] = []
    rename_rc, _, rename_err = run_rex(rex_bin, ["block", "rename", "-s", session_id, block_id, args.name])
    if rename_rc == 0:
        identity["block_renamed"] = True
    else:
        warnings.append(f"block rename failed (exit {rename_rc}): {rename_err.strip()}")

    start_timeout = args.start_timeout
    deadline = time.monotonic() + max(0.0, start_timeout)
    transcript: Path | None = None
    while True:
        transcript = find_transcript(pi_session_id)
        if transcript is not None:
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(min(1.0, max(0.05, deadline - time.monotonic())))

    pane_tail = ""
    if transcript is not None:
        identity["transcript"] = str(transcript)
    else:
        warnings.append(f"Pi transcript not found within {start_timeout:.1f}s; wait will keep polling for it")
        pane_tail = capture_pane_tail(rex_bin, session_id, block_id, lines=25)

    write_json_atomic(identity_file, identity)

    out: dict[str, Any] = {
        "ok": True,
        "launched": True,
        "identity_file": str(identity_file),
        **identity,
    }
    if warnings:
        out["warnings"] = warnings
    if pane_tail:
        out["pane_tail"] = pane_tail
    return emit(out, 0)


def _refresh_transcript_in_identity(identity_file: Path, identity: dict[str, Any]) -> Path | None:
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

    transcript = _refresh_transcript_in_identity(identity_file, identity)
    t_state = transcript_turn_state(transcript) if transcript else "missing"
    report_path = Path(identity["report_file"])
    report_ready = report_has_divergence(report_path, marker=args.marker)

    if t_state == "ended" and report_ready:
        state = "settled"
    elif t_state == "ended":
        state = "ended_no_report"
    elif t_state == "working":
        state = "working"
    elif t_state == "unanswered":
        state = "unanswered"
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
            pane_tail = capture_pane_tail(
                rex_bin, str(identity["rex_session_id"]), str(identity["rex_block_id"]), lines=args.tail_lines
            )

    out: dict[str, Any] = {
        "ok": True,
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


def cmd_wait(args: argparse.Namespace) -> int:
    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "status": "ERROR", "error": err}, 1)

    report_path = Path(identity["report_file"])
    session_id = str(identity["rex_session_id"])
    block_id = str(identity["rex_block_id"])
    deadline = time.monotonic() + max(0.0, args.timeout)
    ended_count = 0
    missing_since: float | None = None
    last_state = "missing"
    rex_bin, _ = find_rex()
    startup_stall = min(args.stall_seconds, args.startup_stall_seconds)

    while True:
        transcript = _refresh_transcript_in_identity(identity_file, identity)
        t_state = transcript_turn_state(transcript) if transcript else "missing"
        last_state = t_state

        if t_state == "ended":
            missing_since = None
            if report_has_divergence(report_path, marker=args.marker):
                return emit(
                    {
                        "ok": True,
                        "status": "SETTLED",
                        "report_file": str(report_path),
                        "transcript": str(transcript) if transcript else "",
                        "settled_at": utc_now(),
                    },
                    0,
                )
            ended_count += 1
            if ended_count >= args.ended_polls:
                pane_tail = capture_pane_tail(rex_bin, session_id, block_id) if rex_bin else ""
                return emit(
                    {
                        "ok": False,
                        "status": "ENDTURN-NO-REPORT",
                        "report_file": str(report_path),
                        "transcript": str(transcript) if transcript else "",
                        "ended_polls": ended_count,
                        "pane_tail": pane_tail,
                    },
                    2,
                )
        else:
            ended_count = 0
            if t_state == "missing":
                if missing_since is None:
                    missing_since = time.monotonic()
                elif (time.monotonic() - missing_since) >= startup_stall:
                    pane_tail = capture_pane_tail(rex_bin, session_id, block_id) if rex_bin else ""
                    return emit(
                        {
                            "ok": False,
                            "status": "STALLED-NO-TRANSCRIPT",
                            "report_file": str(report_path),
                            "silent_seconds": int(time.monotonic() - missing_since),
                            "pane_tail": pane_tail,
                        },
                        3,
                    )
            else:
                missing_since = None
                if t_state == "unanswered" and transcript is not None:
                    try:
                        silent_for = time.time() - transcript.stat().st_mtime
                    except OSError:
                        silent_for = 0.0
                    if silent_for >= args.stall_seconds:
                        pane_tail = capture_pane_tail(rex_bin, session_id, block_id) if rex_bin else ""
                        return emit(
                            {
                                "ok": False,
                                "status": "STALLED-NO-REPLY",
                                "transcript": str(transcript),
                                "silent_seconds": int(silent_for),
                                "pane_tail": pane_tail,
                            },
                            3,
                        )

        # If the Rex block vanished before settling, fail promptly instead of waiting out --timeout.
        if rex_bin:
            blocks, blk_err = list_session_blocks(rex_bin, session_id)
            block_gone = False
            if blk_err is None and blocks is not None:
                block_gone = not any(b.get("block_id") == block_id for b in blocks)
            elif blk_err is not None and _session_exists(rex_bin, session_id) is False:
                block_gone = True
            if block_gone:
                if report_has_divergence(report_path, marker=args.marker):
                    return emit(
                        {
                            "ok": True,
                            "status": "SETTLED",
                            "report_file": str(report_path),
                            "transcript": str(transcript) if transcript else "",
                            "settled_at": utc_now(),
                        },
                        0,
                    )
                return emit(
                    {
                        "ok": False,
                        "status": "PANE-CLOSED-NO-REPORT",
                        "last_state": last_state,
                        "report_file": str(report_path),
                        "transcript": str(transcript) if transcript else "",
                    },
                    2,
                )

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            pane_tail = capture_pane_tail(rex_bin, session_id, block_id) if rex_bin else ""
            return emit(
                {
                    "ok": False,
                    "status": "TIMEOUT",
                    "last_state": last_state,
                    "report_file": str(report_path),
                    "transcript": str(transcript) if transcript else "",
                    "pane_tail": pane_tail,
                },
                1,
            )
        time.sleep(min(args.poll, remaining))


def cmd_send(args: argparse.Namespace) -> int:
    if not args.text.strip() or CONTROL_RE.search(args.text):
        return emit(
            {"ok": False, "error": "text must be a non-empty single line without control characters"},
            1,
        )

    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "error": err}, 1)

    rex_bin, rex_err = find_rex()
    if rex_err or not rex_bin:
        return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    session_id = str(identity["rex_session_id"])
    block_id = str(identity["rex_block_id"])
    expected_name = str(identity["name"])

    blocks, blk_err = list_session_blocks(rex_bin, session_id)
    if blk_err is not None:
        return emit({"ok": False, "error": blk_err}, 1)
    target = next((b for b in (blocks or []) if b.get("block_id") == block_id), None)
    if target is None:
        return emit({"ok": False, "error": f"block {block_id} is not present in session {session_id}"}, 1)

    live_label = str(target.get("label") or "")
    if not args.force and identity.get("block_renamed", True) and live_label and live_label != expected_name:
        return emit(
            {
                "ok": False,
                "error": (
                    f"refusing to send to block {block_id}: live label {live_label!r} "
                    f"does not match recorded name {expected_name!r} (pass --force to override)"
                ),
            },
            1,
        )

    if not args.no_clear:
        clr_rc, _, clr_err = run_rex(rex_bin, ["send-key", "-s", session_id, "-b", block_id, "ctrl+u"])
        if clr_rc != 0:
            return emit({"ok": False, "error": f"rex send-key ctrl+u failed: {clr_err.strip()}"}, 1)

    send_rc, _, send_err = run_rex(rex_bin, ["send", "-s", session_id, "-b", block_id, args.text])
    if send_rc != 0:
        return emit({"ok": False, "error": f"rex send failed: {send_err.strip()}"}, 1)

    enter_rc, _, enter_err = run_rex(rex_bin, ["send-key", "-s", session_id, "-b", block_id, "enter"])
    if enter_rc != 0:
        return emit({"ok": False, "error": f"rex send-key enter failed: {enter_err.strip()}"}, 1)

    return emit(
        {
            "ok": True,
            "sent": True,
            "rex_session_id": session_id,
            "rex_block_id": block_id,
            "sent_at": utc_now(),
        },
        0,
    )


def cmd_close(args: argparse.Namespace) -> int:
    identity_file = Path(args.identity_file).expanduser().resolve()
    identity, err = load_identity(identity_file)
    if err or identity is None:
        return emit({"ok": False, "error": err}, 1)

    rex_bin, rex_err = find_rex()
    if rex_err or not rex_bin:
        return emit({"ok": False, "error": rex_err or "rex not found"}, 1)

    session_id = str(identity["rex_session_id"])
    block_id = str(identity["rex_block_id"])
    expected_name = str(identity["name"])

    blocks, blk_err = list_session_blocks(rex_bin, session_id)
    if blk_err is not None:
        if _session_exists(rex_bin, session_id) is False:
            return _finish_close(identity_file, identity, session_id, block_id, already_closed=True)
        return emit({"ok": False, "error": blk_err}, 1)

    target = next((b for b in (blocks or []) if b.get("block_id") == block_id), None)
    if target is None:
        return _finish_close(identity_file, identity, session_id, block_id, already_closed=True)

    live_label = str(target.get("label") or "")
    if not args.force and identity.get("block_renamed", True) and live_label and live_label != expected_name:
        return emit(
            {
                "ok": False,
                "error": (
                    f"refusing to close block {block_id}: live label {live_label!r} "
                    f"does not match recorded name {expected_name!r} (pass --force to override)"
                ),
                "rex_session_id": session_id,
                "rex_block_id": block_id,
            },
            1,
        )

    # Ask Pi to quit cleanly before closing the pane (best-effort; pane closes regardless).
    run_rex(rex_bin, ["send", "-s", session_id, "-b", block_id, "/quit"])
    run_rex(rex_bin, ["send-key", "-s", session_id, "-b", block_id, "enter"])
    if args.quit_wait > 0:
        time.sleep(args.quit_wait)

    close_rc, _, close_err = run_rex(rex_bin, ["block", "close", "-s", session_id, block_id])
    if close_rc != 0:
        return emit(
            {
                "ok": False,
                "error": f"rex block close failed (exit {close_rc}): {close_err.strip()}",
                "rex_session_id": session_id,
                "rex_block_id": block_id,
            },
            1,
        )

    # Confirm the closed block is absent without touching any sibling tabs in agy-reviews.
    after_blocks, after_err = list_session_blocks(rex_bin, session_id)
    if after_err is not None:
        if _session_exists(rex_bin, session_id) is False:
            return _finish_close(identity_file, identity, session_id, block_id, already_closed=False)
        return emit(
            {
                "ok": False,
                "error": f"could not verify block {block_id} absence after close: {after_err}",
                "rex_session_id": session_id,
                "rex_block_id": block_id,
            },
            1,
        )

    if any(b.get("block_id") == block_id for b in (after_blocks or [])):
        return emit(
            {
                "ok": False,
                "error": f"block {block_id} is still present after close",
                "rex_session_id": session_id,
                "rex_block_id": block_id,
            },
            1,
        )

    return _finish_close(identity_file, identity, session_id, block_id, already_closed=False)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Manage a Claude Opus background reviewer in Rex for Antigravity dual-pr-review.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="verify rex, pi, claude-usage.sh, and optional capacity")
    p_doc.add_argument("--session", default=DEFAULT_SESSION, help=f"shared Rex session label (default: {DEFAULT_SESSION})")
    p_doc.add_argument("--worktree", help="optional worktree path to check subscription routing")
    p_doc.add_argument("--subscription", choices=("auto", "work", "personal"), default="auto")
    p_doc.add_argument("--check-capacity", action="store_true", help="also check live Claude subscription capacity")

    p_launch = sub.add_parser("launch", help="start an Opus Pi reviewer in a tab of the shared Rex session")
    p_launch.add_argument("--worktree", required=True, help="clean worktree dedicated to the Opus reviewer")
    p_launch.add_argument("--prompt-file", required=True, help="blind review prompt file passed via @file")
    p_launch.add_argument("--report-file", required=True, help="output report path recorded for wait/status")
    p_launch.add_argument("--identity-file", required=True, help="path to write the launch identity JSON")
    p_launch.add_argument("--name", required=True, help="lowercase slug for Pi --name and Rex block label")
    p_launch.add_argument("--tab", required=True, help="Rex tab/window label (e.g. sgg-pr-1483)")
    p_launch.add_argument("--session", default=DEFAULT_SESSION, help=f"shared Rex session label (default: {DEFAULT_SESSION})")
    p_launch.add_argument("--model", default=DEFAULT_MODEL, help=f"Pi model ID (default: {DEFAULT_MODEL})")
    p_launch.add_argument("--thinking", choices=THINKING_LEVELS, default=DEFAULT_THINKING, help=f"Pi thinking level (default: {DEFAULT_THINKING})")
    p_launch.add_argument("--subscription", choices=("auto", "work", "personal"), default="auto")
    p_launch.add_argument("--dry-run", action="store_true", help="print planned command without launching")
    p_launch.add_argument("--skip-capacity-check", action="store_true", help="skip claude-usage.sh check")
    p_launch.add_argument("--force", action="store_true", help="allow overwriting an existing identity file")
    p_launch.add_argument(
        "--start-timeout",
        type=float,
        default=float(os.environ.get("DUAL_PR_REVIEW_START_TIMEOUT", "15")),
        help="seconds to wait for the Pi transcript file after launch",
    )

    p_status = sub.add_parser("status", help="check reviewer transcript, report readiness, and pane state")
    p_status.add_argument("--identity-file", required=True)
    p_status.add_argument("--marker", help="optional regex required in the report")
    p_status.add_argument("--with-pane-tail", action="store_true", help="include recent Rex pane text")
    p_status.add_argument("--tail-lines", type=int, default=25)

    p_wait = sub.add_parser("wait", help="block until the reviewer settles, stalls, or times out")
    p_wait.add_argument("--identity-file", required=True)
    p_wait.add_argument("--timeout", type=float, default=1200.0, help="maximum wait seconds (default: 1200)")
    p_wait.add_argument("--poll", type=float, default=15.0, help="poll interval seconds (default: 15)")
    p_wait.add_argument("--ended-polls", type=int, default=8, help="ended polls without report before exit 2 (default: 8)")
    p_wait.add_argument("--stall-seconds", type=float, default=480.0, help="silent unanswered seconds before exit 3 (default: 480)")
    p_wait.add_argument(
        "--startup-stall-seconds",
        type=float,
        default=90.0,
        help="missing-transcript seconds before exit 3 (default: 90)",
    )
    p_wait.add_argument("--marker", help="optional regex required in the report")

    p_send = sub.add_parser("send", help="send one short continuation line to the recorded reviewer pane")
    p_send.add_argument("--identity-file", required=True)
    p_send.add_argument("--text", required=True, help="single-line continuation prompt to send")
    p_send.add_argument("--no-clear", action="store_true", help="skip ctrl+u before typing")
    p_send.add_argument("--force", action="store_true", help="send even if live block label differs from recorded name")

    p_close = sub.add_parser("close", help="quit Pi and close only the recorded reviewer pane")
    p_close.add_argument("--identity-file", required=True)
    p_close.add_argument("--force", action="store_true", help="close even if live block label differs from recorded name")
    p_close.add_argument("--quit-wait", type=float, default=2.0, help="seconds to wait after /quit before closing block")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "launch":
        return cmd_launch(args)
    if args.command == "status":
        return cmd_status(args)
    if args.command == "wait":
        return cmd_wait(args)
    if args.command == "send":
        return cmd_send(args)
    if args.command == "close":
        return cmd_close(args)
    parser.error(f"unknown command: {args.command}")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
