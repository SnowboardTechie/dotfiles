#!/usr/bin/env bash
# Tests for dot-agents/bin/gws, the wrapper that runs the real gws with the file
# credential backend. A stub gws records its environment and arguments, so no
# test reaches Google. Everything lives under one temporary directory.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
WRAPPER="$REPO_ROOT/dot-agents/bin/gws"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/gws-wrapper-test-XXXXXX")"
TMP="$(cd "$TMP" && pwd -P)"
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

check "wrapper is executable" "yes" "$([[ -x "$WRAPPER" ]] && echo yes || echo no)"

# Linked the way the reconciler links it, ahead of the real gws on PATH.
LINKS="$TMP/home/.local/bin"
REAL="$TMP/real-bin"
mkdir -p "$LINKS" "$REAL"
ln -s "$WRAPPER" "$LINKS/gws"
cat >"$REAL/gws" <<'EOF'
#!/usr/bin/env bash
printf 'backend=%s\n' "${GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND-<unset>}"
printf 'arg=%s\n' "$@"
exit 7
EOF
chmod +x "$REAL/gws"
BASE_PATH="/usr/bin:/bin"

out="$(env -u GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND PATH="$LINKS:$REAL:$BASE_PATH" gws calendar events list --params '{"a": "b c"}' 2>&1)"; rc=$?
check "unset backend becomes file" "backend=file" "$(sed -n 1p <<<"$out")"
check "arguments pass through unchanged" \
    "$(printf 'arg=%s\n' calendar events list --params '{"a": "b c"}')" "$(sed -n '2,$p' <<<"$out")"
check "the real gws's exit code is returned" "7" "$rc"

out="$(GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND=keyring PATH="$LINKS:$REAL:$BASE_PATH" gws auth status 2>&1)"
check "an explicit backend is kept" "backend=keyring" "$(sed -n 1p <<<"$out")"

# A second link to the wrapper earlier on PATH is skipped too, never looped on.
LINKS2="$TMP/more-links"
mkdir -p "$LINKS2"
ln -s "$LINKS/gws" "$LINKS2/gws"
out="$(env -u GOOGLE_WORKSPACE_CLI_KEYRING_BACKEND PATH="$LINKS2:$LINKS:$REAL:$BASE_PATH" gws x 2>&1)"; rc=$?
check "chained links to the wrapper are skipped" "backend=file" "$(sed -n 1p <<<"$out")"
check "chained links reach the real gws" "7" "$rc"

out="$(PATH="$LINKS:$BASE_PATH" gws auth status 2>&1)"; rc=$?
check "no real gws on PATH exits 127" "127" "$rc"
check "no real gws on PATH says why" "gws wrapper: no other gws found on PATH" "$out"

echo ""
echo "$TESTS tests, $FAILURES failures"
[[ $FAILURES -eq 0 ]]
