#!/usr/bin/env bash
# reconcile-antigravity-settings.sh — keep Antigravity CLI (`agy`) settings synced.
#
# Antigravity CLI stores both user preferences and machine-local runtime state
# (trustedWorkspaces, per-machine allow rules, active model) in
# ~/.gemini/antigravity-cli/settings.json, so that file cannot be stowed or
# symlinked directly. This reconciler merges only the managed settings in place:
#   - toolPermission: always-proceed (persistent equivalent of --dangerously-skip-permissions)
#   - agentMode: "" (explicit default mode — avoids the misleading accept-edits
#     badge/placeholder while preventing agy v1.5.7+'s omitted-key "auto" default
#     from enabling the terminal sandbox; "default" is rejected by agy's schema,
#     and "" survives agy startup and /config saves)
#   - allowNonWorkspaceAccess: true
#   - artifactReviewPolicy: always-proceed
#   - enableTerminalSandbox: unset/false (removed if set to true, because agy strips
#     the false default via omitempty on startup)
#   - permissions.deny: additive catastrophic-command guardrails (still enforced in always-proceed)
#
# All other keys, allow/ask rules, custom deny rules, and file permissions are preserved.
# Refuses to overwrite a symlink at settings.json.
# Skips when neither `agy` nor ~/.gemini/antigravity-cli is present.
#
# trustedWorkspaces stays untouched here on purpose: agy matches it against the
# working directory by exact path, with no parent-directory or Git worktree
# inheritance and no global "trust everything" toggle. Short-lived Worktrunk
# worktrees are trusted per invocation instead, with a session-only
# `agy --settings '{"trustedWorkspaces": [...]}'` that is never written back.

set -euo pipefail

usage() {
    cat <<'EOF'
Usage: reconcile-antigravity-settings.sh (--check | --apply)

  --check   Report Antigravity CLI settings drift without mutating the filesystem.
  --apply   Merge managed Antigravity CLI settings and deny guardrails into
            ~/.gemini/antigravity-cli/settings.json.
EOF
}

MODE=""
if [[ $# -eq 1 ]]; then
    case "$1" in
        --check) MODE="check" ;;
        --apply) MODE="apply" ;;
        -h|--help) usage; exit 0 ;;
    esac
fi
if [[ -z "$MODE" ]]; then
    usage >&2
    exit 2
fi

SETTINGS_DIR="$HOME/.gemini/antigravity-cli"
SETTINGS="$SETTINGS_DIR/settings.json"

echo "Antigravity CLI settings ($MODE)"

if ! command -v agy >/dev/null 2>&1 && [[ ! -e "$SETTINGS_DIR" && ! -L "$SETTINGS_DIR" ]]; then
    echo "  Skipped (agy is not installed and $SETTINGS_DIR does not exist)"
    exit 0
fi

if ! command -v python3 >/dev/null 2>&1; then
    echo "  Skipped (python3 is not installed)"
    exit 0
fi

python3 - "$MODE" "$SETTINGS" <<'PY'
import json
import os
import sys
import tempfile

mode, path = sys.argv[1], sys.argv[2]
parent = os.path.dirname(path)

DESIRED_SETTINGS = {
    "toolPermission": "always-proceed",
    "agentMode": "",
    "allowNonWorkspaceAccess": True,
    "artifactReviewPolicy": "always-proceed",
}

# Antigravity CLI evaluates POSIX command rules word-by-word on each simple
# command (so pipeline-spanning rules like `curl ... | sh` cannot match here).
DESIRED_DENY = [
    "command(rm -rf /)",
    "command(rm -rf /*)",
    "command(rm -rf ~)",
    "command(rm -rf ~/)",
    "command(rm -rf $HOME)",
    "command(rm -rf $HOME/)",
    "command(sudo)",
    "command(su)",
    "command(doas)",
    "command(pkexec)",
    "command(mkfs)",
    "command(regex:mkfs\\.[a-z0-9_]+)",
    "command(dd)",
    "command(osascript)",
]

if os.path.lexists(parent) and not os.path.isdir(parent):
    print(f"ERROR: {parent} exists and is not a directory", file=sys.stderr)
    sys.exit(1)

if os.path.islink(path):
    print(f"ERROR: {path} is a symlink; refusing to replace", file=sys.stderr)
    sys.exit(1)

exists = os.path.exists(path)
if exists:
    if not os.path.isfile(path):
        print(f"ERROR: {path} exists and is not a regular file", file=sys.stderr)
        sys.exit(1)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: failed to read {path}: {exc}", file=sys.stderr)
        sys.exit(1)
    if not isinstance(data, dict):
        print(f"ERROR: {path} must contain a JSON object", file=sys.stderr)
        sys.exit(1)
else:
    data = {}

perms = data.get("permissions")
if perms is not None and not isinstance(perms, dict):
    print(f"ERROR: 'permissions' in {path} must be a JSON object", file=sys.stderr)
    sys.exit(1)

existing_deny = (perms or {}).get("deny")
if existing_deny is not None and not isinstance(existing_deny, list):
    print(f"ERROR: 'permissions.deny' in {path} must be a JSON array", file=sys.stderr)
    sys.exit(1)

changed = False
actions = []

for key, desired in DESIRED_SETTINGS.items():
    if key in data and type(data[key]) is type(desired) and data[key] == desired:
        actions.append(f"  ok: {key} = {json.dumps(desired)}")
    else:
        before = json.dumps(data[key]) if key in data else "<unset>"
        changed = True
        if mode == "apply":
            data[key] = desired
            actions.append(f"  Set {key}: {before} -> {json.dumps(desired)}")
        else:
            actions.append(f"  WOULD SET {key}: {before} -> {json.dumps(desired)}")

# enableTerminalSandbox defaults to false and agy omits false via omitempty at
# startup; accept absent or explicit false, and delete any other value.
if "enableTerminalSandbox" not in data:
    actions.append("  ok: enableTerminalSandbox = false (default)")
elif type(data["enableTerminalSandbox"]) is bool and data["enableTerminalSandbox"] is False:
    actions.append("  ok: enableTerminalSandbox = false")
else:
    before = json.dumps(data["enableTerminalSandbox"])
    changed = True
    if mode == "apply":
        del data["enableTerminalSandbox"]
        actions.append(f"  Unset enableTerminalSandbox: {before} -> <default false>")
    else:
        actions.append(f"  WOULD UNSET enableTerminalSandbox: {before} -> <default false>")

deny_list = list(existing_deny) if existing_deny is not None else []
missing_deny = [rule for rule in DESIRED_DENY if rule not in deny_list]

if not missing_deny:
    actions.append(f"  ok: permissions.deny ({len(DESIRED_DENY)} guardrails present)")
else:
    changed = True
    if mode == "apply":
        if perms is None:
            perms = {}
            data["permissions"] = perms
        deny_list.extend(missing_deny)
        perms["deny"] = deny_list
        actions.append(f"  Added {len(missing_deny)} guardrail(s) to permissions.deny")
    else:
        actions.append(f"  WOULD ADD {len(missing_deny)} guardrail(s) to permissions.deny")

if changed and mode == "apply":
    tmp_path = None
    try:
        os.makedirs(parent, exist_ok=True)
        file_mode = (os.stat(path).st_mode & 0o777) if exists else 0o600
        fd, tmp_path = tempfile.mkstemp(prefix=".settings.", suffix=".tmp", dir=parent)
        try:
            os.fchmod(fd, file_mode)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
                f.write("\n")
        except Exception:
            if tmp_path and os.path.exists(tmp_path):
                os.unlink(tmp_path)
            raise
        os.replace(tmp_path, path)
    except OSError as exc:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        print(f"ERROR: failed to write {path}: {exc}", file=sys.stderr)
        sys.exit(1)

for line in actions:
    print(line)
PY
