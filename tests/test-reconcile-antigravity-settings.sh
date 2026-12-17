#!/usr/bin/env bash
# Tests for scripts/reconcile-antigravity-settings.sh. Uses stub `agy` and
# throwaway homes, removed on exit.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RECON="$REPO_ROOT/scripts/reconcile-antigravity-settings.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/antigravity-settings-test-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT

TESTS=0
FAILURES=0
check() { # <description> <expected> <actual>
    TESTS=$((TESTS + 1))
    if [[ "$2" == "$3" ]]; then
        echo "ok   $1"
    else
        echo "FAIL $1: expected [$2], got [$3]"
        FAILURES=$((FAILURES + 1))
    fi
}

mkdir -p "$TMP/bin" "$TMP/empty-bin" "$TMP/sys"
printf '#!/usr/bin/env bash\nexit 0\n' >"$TMP/bin/agy"
chmod +x "$TMP/bin/agy"
for tool in bash python3; do ln -s "$(command -v "$tool")" "$TMP/sys/$tool"; done
BASH_BIN="$(command -v bash)"

run() { # <home> <bin-dir> <mode>
    env -i HOME="$1" PATH="$2:$TMP/sys" "$BASH_BIN" "$RECON" "$3"
}

json_expr() { # <file> <python expr using d>
    python3 - "$1" "$2" <<'PY'
import json, sys
d = json.load(open(sys.argv[1], encoding="utf-8"))
print(json.dumps(eval(sys.argv[2], {"d": d})))
PY
}

file_mode() {
    stat -c %a "$1" 2>/dev/null || stat -f %Lp "$1"
}

# 1. Existing settings.json with local runtime state, allow/custom deny rules,
#    and enableTerminalSandbox enabled.
H="$TMP/home-existing"
mkdir -p "$H/.gemini/antigravity-cli"
cat >"$H/.gemini/antigravity-cli/settings.json" <<'JSON'
{
  "agentMode": "accept-edits",
  "model": "Gemini 4 Neon (High)",
  "enableTerminalSandbox": true,
  "allowNonWorkspaceAccess": 1,
  "permissions": {
    "allow": [
      "command(rex __internal session-start)"
    ],
    "ask": [
      "mcp(sql/execute_mutation)"
    ],
    "deny": [
      "command(sudo)",
      "command(custom-blocked)"
    ]
  },
  "trustedWorkspaces": [
    "/tmp/example-workspace"
  ]
}
JSON
chmod 600 "$H/.gemini/antigravity-cli/settings.json"

out="$(run "$H" "$TMP/bin" --check)"; rc=$?
check "check exits 0 with drift" "0" "$rc"
check "check reports toolPermission drift" "yes" "$(grep -q 'WOULD SET toolPermission:' <<<"$out" && echo yes || echo no)"
check "check reports agentMode drift" "yes" "$(grep -q 'WOULD SET agentMode: "accept-edits" -> ""' <<<"$out" && echo yes || echo no)"
check "check reports bool/int type drift" "yes" "$(grep -q 'WOULD SET allowNonWorkspaceAccess: 1 -> true' <<<"$out" && echo yes || echo no)"
check "check reports sandbox unset" "yes" "$(grep -q 'WOULD UNSET enableTerminalSandbox: true -> <default false>' <<<"$out" && echo yes || echo no)"
check "check reports deny guardrails to add" "yes" "$(grep -q 'WOULD ADD 13 guardrail(s) to permissions.deny' <<<"$out" && echo yes || echo no)"
check "check does not mutate settings.json" "null" "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('toolPermission')")"

out="$(run "$H" "$TMP/bin" --apply)"; rc=$?
check "apply exits 0" "0" "$rc"
check "apply sets toolPermission" '"always-proceed"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('toolPermission')")"
check "apply sets agentMode to empty default" '""' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('agentMode')")"
check "apply keeps explicit agentMode key" 'true' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'agentMode' in d")"
check "apply fixes int to bool for allowNonWorkspaceAccess" 'true' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('allowNonWorkspaceAccess') is True")"
check "apply unsets enableTerminalSandbox" 'false' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'enableTerminalSandbox' in d")"
check "apply sets artifactReviewPolicy" '"always-proceed"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('artifactReviewPolicy')")"
check "apply preserves unrelated model key" '"Gemini 4 Neon (High)"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('model')")"
check "apply preserves trustedWorkspaces" '["/tmp/example-workspace"]' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('trustedWorkspaces')")"
check "apply preserves permissions.allow" '["command(rex __internal session-start)"]' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d['permissions']['allow']")"
check "apply preserves permissions.ask" '["mcp(sql/execute_mutation)"]' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d['permissions']['ask']")"
check "apply preserves custom deny rule" 'true' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'command(custom-blocked)' in d['permissions']['deny']")"
check "apply does not duplicate existing deny rule" '1' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d['permissions']['deny'].count('command(sudo)')")"
check "apply adds missing deny rules" 'true' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'command(rm -rf /)' in d['permissions']['deny'] and 'command(dd)' in d['permissions']['deny'] and 'command(regex:mkfs\\\\.[a-z0-9_]+)' in d['permissions']['deny'] and 'command(osascript)' in d['permissions']['deny']")"
check "apply preserves file mode 600" "600" "$(file_mode "$H/.gemini/antigravity-cli/settings.json")"

# 2. Second apply is idempotent (including absent enableTerminalSandbox) and does not rewrite.
before_inode="$(stat -c '%i:%Y' "$H/.gemini/antigravity-cli/settings.json" 2>/dev/null || stat -f '%i:%m' "$H/.gemini/antigravity-cli/settings.json")"
out="$(run "$H" "$TMP/bin" --apply)"; rc=$?
after_inode="$(stat -c '%i:%Y' "$H/.gemini/antigravity-cli/settings.json" 2>/dev/null || stat -f '%i:%m' "$H/.gemini/antigravity-cli/settings.json")"
check "second apply exits 0" "0" "$rc"
check "second apply reports 6 ok lines" "6" "$(grep -c '^  ok:' <<<"$out")"
check "second apply reports default agentMode ok" "yes" "$(grep -q 'ok: agentMode = ""' <<<"$out" && echo yes || echo no)"
check "second apply reports default sandbox ok" "yes" "$(grep -q 'ok: enableTerminalSandbox = false (default)' <<<"$out" && echo yes || echo no)"
check "second apply leaves file untouched" "$before_inode" "$after_inode"

# 3. Fresh machine with agy installed but no ~/.gemini/antigravity-cli dir yet.
H="$TMP/home-fresh"
mkdir -p "$H"
out="$(run "$H" "$TMP/bin" --check)"; rc=$?
check "fresh check exits 0" "0" "$rc"
check "fresh check creates no directory" "no" "$([[ -d "$H/.gemini/antigravity-cli" ]] && echo yes || echo no)"

out="$(run "$H" "$TMP/bin" --apply)"; rc=$?
check "fresh apply exits 0" "0" "$rc"
check "fresh apply creates settings.json" "yes" "$([[ -f "$H/.gemini/antigravity-cli/settings.json" ]] && echo yes || echo no)"
check "fresh apply sets mode 600" "600" "$(file_mode "$H/.gemini/antigravity-cli/settings.json")"
check "fresh apply sets toolPermission" '"always-proceed"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('toolPermission')")"
check "fresh apply sets explicit empty agentMode" '""' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('agentMode')")"
check "fresh apply keeps agentMode key" 'true' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'agentMode' in d")"
check "fresh apply omits default enableTerminalSandbox" 'false' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "'enableTerminalSandbox' in d")"

# 4. Existing ~/.gemini/antigravity-cli without agy on PATH still reconciles.
H="$TMP/home-dir-only"
mkdir -p "$H/.gemini/antigravity-cli"
out="$(run "$H" "$TMP/empty-bin" --apply)"; rc=$?
check "dir-only apply exits 0" "0" "$rc"
check "dir-only apply writes settings.json" '"always-proceed"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('toolPermission')")"

# 5. Machine with neither agy nor ~/.gemini/antigravity-cli skips cleanly.
H="$TMP/home-absent"
mkdir -p "$H"
out="$(run "$H" "$TMP/empty-bin" --apply)"; rc=$?
check "absent machine exits 0" "0" "$rc"
check "absent machine skips" "yes" "$(grep -q 'Skipped' <<<"$out" && echo yes || echo no)"
check "absent machine creates no directory" "no" "$([[ -d "$H/.gemini" ]] && echo yes || echo no)"

# 6. Symlinks at settings.json (live and dangling) are rejected without replacement.
H="$TMP/home-live-symlink"
mkdir -p "$H/.gemini/antigravity-cli"
printf '{"model": "kept"}\n' >"$H/real-settings.json"
ln -s "$H/real-settings.json" "$H/.gemini/antigravity-cli/settings.json"
out="$(run "$H" "$TMP/bin" --apply 2>&1)"; rc=$?
check "live symlink exits 1" "1" "$rc"
check "live symlink stays symlink" "yes" "$([[ -L "$H/.gemini/antigravity-cli/settings.json" ]] && echo yes || echo no)"
check "live symlink target untouched" '"kept"' "$(json_expr "$H/real-settings.json" "d.get('model')")"

H="$TMP/home-dangling-symlink"
mkdir -p "$H/.gemini/antigravity-cli"
ln -s "$H/does-not-exist.json" "$H/.gemini/antigravity-cli/settings.json"
out="$(run "$H" "$TMP/bin" --apply 2>&1)"; rc=$?
check "dangling symlink exits 1" "1" "$rc"
check "dangling symlink stays symlink" "yes" "$([[ -L "$H/.gemini/antigravity-cli/settings.json" ]] && echo yes || echo no)"

# 7. Malformed JSON, wrong schema types, and non-directory parent fail cleanly.
H="$TMP/home-invalid"
mkdir -p "$H/.gemini/antigravity-cli"
printf '{invalid json\n' >"$H/.gemini/antigravity-cli/settings.json"
out="$(run "$H" "$TMP/bin" --apply 2>&1)"; rc=$?
check "invalid json exits 1" "1" "$rc"
check "invalid json leaves file intact" "{invalid json" "$(cat "$H/.gemini/antigravity-cli/settings.json")"

H="$TMP/home-bad-perms"
mkdir -p "$H/.gemini/antigravity-cli"
printf '{"permissions": "not-an-object"}\n' >"$H/.gemini/antigravity-cli/settings.json"
out="$(run "$H" "$TMP/bin" --apply 2>&1)"; rc=$?
check "non-object permissions exits 1" "1" "$rc"
check "non-object permissions leaves file intact" '"not-an-object"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d.get('permissions')")"

H="$TMP/home-bad-deny"
mkdir -p "$H/.gemini/antigravity-cli"
printf '{"permissions": {"deny": "not-an-array"}}\n' >"$H/.gemini/antigravity-cli/settings.json"
out="$(run "$H" "$TMP/bin" --apply 2>&1)"; rc=$?
check "non-array permissions.deny exits 1" "1" "$rc"
check "non-array permissions.deny leaves file intact" '"not-an-array"' "$(json_expr "$H/.gemini/antigravity-cli/settings.json" "d['permissions']['deny']")"

H="$TMP/home-parent-file"
mkdir -p "$H/.gemini"
printf 'not a dir\n' >"$H/.gemini/antigravity-cli"
out="$(run "$H" "$TMP/bin" --check 2>&1)"; rc=$?
check "non-dir parent check exits 1" "1" "$rc"
check "non-dir parent has clean error" "no" "$(grep -q 'Traceback' <<<"$out" && echo yes || echo no)"

# 8. Usage and setup wiring checks.
check "bad usage exits 2" "2" "$(bash "$RECON" >/dev/null 2>&1; echo $?)"
check "setup-platform-configs runs reconciler" "yes" "$(grep -qF 'scripts/reconcile-antigravity-settings.sh" --apply' "$REPO_ROOT/setup-platform-configs.sh" && echo yes || echo no)"
check "setup-omarchy registers reconciler" "yes" "$(grep -qF 'reconcile-antigravity-settings.sh' "$REPO_ROOT/scripts/setup-omarchy.sh" && echo yes || echo no)"

echo "$TESTS tests, $FAILURES failures"
[[ $FAILURES -eq 0 ]]
