#!/usr/bin/env bash
# Black-box tests for scripts/reconcile-rex-agent-sessions.sh (retirement + config check).
set -euo pipefail

if [[ "$OSTYPE" != darwin* ]]; then
    echo "Skipped (Rex agent-session retirement is macOS-only)"
    exit 0
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SCRIPT="$REPO_ROOT/scripts/reconcile-rex-agent-sessions.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/reconcile-rex-sessions-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

fail() { echo "FAIL: $*" >&2; exit 1; }

# Fake launchctl logs every call.
LAUNCH_LOG="$TMP/launchctl.log"
FAKE_LAUNCHCTL="$TMP/launchctl"
cat >"$FAKE_LAUNCHCTL" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >>"$LAUNCH_LOG"
EOF
chmod +x "$FAKE_LAUNCHCTL"

HOME_A="$TMP/home-a"
mkdir -p "$HOME_A/Library/LaunchAgents" "$HOME_A/.pi/agent/extensions"
PLIST_A="$HOME_A/Library/LaunchAgents/com.snowboardtechie.rex-agent-sessions.plist"
EXT_A="$HOME_A/.pi/agent/extensions/rex-agent-sessions.ts"
cat >"$PLIST_A" <<'EOF'
<plist><dict><string>/x/scripts/rex-agent-sessions.py</string></dict></plist>
EOF
ln -s "/nonexistent/dotfiles/dot-pi/agent/extensions/rex-agent-sessions.ts" "$EXT_A"

# --check flags both retired artifacts and exits 1 without deleting anything.
set +e
out_check="$(REX_AGENT_SESSIONS_HOME="$HOME_A" REX_AGENT_SESSIONS_LAUNCHCTL="$FAKE_LAUNCHCTL" REX_AGENT_SESSIONS_REX="" bash "$SCRIPT" --check 2>&1)"
rc_check=$?
set -e
[[ $rc_check -eq 1 ]] || fail "expected --check exit 1, got $rc_check: $out_check"
[[ -f "$PLIST_A" ]] || fail "--check must not delete plist"
[[ -L "$EXT_A" ]] || fail "--check must not delete extension symlink"
[[ "$out_check" == *"RETIRED $PLIST_A"* ]] || fail "expected RETIRED plist line: $out_check"
[[ "$out_check" == *"RETIRED $EXT_A"* ]] || fail "expected RETIRED ext line: $out_check"

# --apply boots out the launchd job and removes both retired artifacts.
out_apply="$(REX_AGENT_SESSIONS_HOME="$HOME_A" REX_AGENT_SESSIONS_LAUNCHCTL="$FAKE_LAUNCHCTL" REX_AGENT_SESSIONS_REX="" bash "$SCRIPT" --apply 2>&1)"
[[ ! -e "$PLIST_A" ]] || fail "--apply should remove retired plist"
[[ ! -L "$EXT_A" ]] || fail "--apply should remove retired extension link"
grep -q "bootout gui/$(id -u)/com.snowboardtechie.rex-agent-sessions" "$LAUNCH_LOG" || fail "expected launchctl bootout call"

# Second --check passes cleanly with exit 0.
out_clean="$(REX_AGENT_SESSIONS_HOME="$HOME_A" REX_AGENT_SESSIONS_LAUNCHCTL="$FAKE_LAUNCHCTL" REX_AGENT_SESSIONS_REX="" bash "$SCRIPT" --check 2>&1)"
[[ "$out_clean" == *"OK   $PLIST_A (retired)"* ]] || fail "expected OK plist line: $out_clean"
[[ "$out_clean" == *"OK   $EXT_A (retired)"* ]] || fail "expected OK ext line: $out_clean"

# Foreign files/symlinks are left untouched with warnings.
HOME_B="$TMP/home-b"
mkdir -p "$HOME_B/Library/LaunchAgents" "$HOME_B/.pi/agent/extensions"
PLIST_B="$HOME_B/Library/LaunchAgents/com.snowboardtechie.rex-agent-sessions.plist"
EXT_B="$HOME_B/.pi/agent/extensions/rex-agent-sessions.ts"
printf '<plist><string>someone-else</string></plist>\n' >"$PLIST_B"
printf '// foreign extension\n' >"$EXT_B"
out_foreign="$(REX_AGENT_SESSIONS_HOME="$HOME_B" REX_AGENT_SESSIONS_LAUNCHCTL="$FAKE_LAUNCHCTL" REX_AGENT_SESSIONS_REX="" bash "$SCRIPT" --apply 2>&1)"
[[ -f "$PLIST_B" ]] || fail "foreign plist must be preserved"
[[ -f "$EXT_B" ]] || fail "foreign extension must be preserved"
[[ "$out_foreign" == *"WARNING: $PLIST_B is foreign"* ]] || fail "expected foreign plist warning: $out_foreign"
[[ "$out_foreign" == *"WARNING: $EXT_B is foreign"* ]] || fail "expected foreign ext warning: $out_foreign"

echo "PASS test-reconcile-rex-agent-sessions.sh"
