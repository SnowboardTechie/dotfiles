#!/usr/bin/env bash
# Tests `pi-update` in dot-config/shell/aliases.sh under bash and zsh: it runs
# `pi update --all` (or the arguments given), then restarts each running pi-bots bot.
# Fake `pi` and `pi-bots` on PATH log their calls. Temporary HOMEs only.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ALIASES="$REPO_ROOT/dot-config/shell/aliases.sh"
TESTS=0
FAILURES=0
TMP="$(cd "$(mktemp -d "${TMPDIR:-/tmp}/pi-update-test-XXXXXX")" && pwd -P)"
trap 'rm -rf "$TMP"' EXIT

mkdir -p "$TMP/bin" "$TMP/nobots" "$TMP/home"
cat >"$TMP/bin/pi" <<'EOF'
#!/bin/sh
[ "$1" = --version ] && { echo 1.0; exit 0; }
echo "pi $*" >>"$LOG"
exit "${PI_EXIT:-0}"
EOF
cat >"$TMP/bin/pi-bots" <<'EOF'
#!/bin/sh
echo "pi-bots $*" >>"$LOG"
case "$1 $2" in
  "bot status") printf '%s\n' "${BOTS_JSON}" ;;
  "bot restart") [ "$3" = "${FAIL_BOT:-}" ] && exit 1; echo '{"state":"restarted"}' ;;
esac
EOF
chmod +x "$TMP/bin/pi" "$TMP/bin/pi-bots"
cp "$TMP/bin/pi" "$TMP/nobots/pi"

check() { # <description> <expected> <actual>
    TESTS=$((TESTS + 1))
    if [[ "$2" == "$3" ]]; then
        echo "ok   $1"
    else
        echo "FAIL $1: expected '$2', got '$3'"
        FAILURES=$((FAILURES + 1))
    fi
}

shell_opts() { [[ "$1" == zsh ]] && echo -f || echo --norc; }

# run <shell> <path> <env...> -- <args...>: prints the call log, then rc=<status>
run() {
    local sh="$1" path="$2"; shift 2
    local envs=()
    while [[ "$1" != -- ]]; do envs+=("$1"); shift; done; shift
    : >"$TMP/log"
    env -i PATH="$path:/usr/bin:/bin" HOME="$TMP/home" LOG="$TMP/log" "${envs[@]}" \
        "$sh" "$(shell_opts "$sh")" -c 'source "$1"; shift; pi-update "$@"' _ "$ALIASES" "$@" >/dev/null 2>&1
    local rc=$?
    tr '\n' ';' <"$TMP/log"
    echo "rc=$rc"
}

TWO='{"steve":{"running":true},"bob":{"running":true},"gone":{"running":false}}'

for sh in bash zsh; do
    command -v "$sh" >/dev/null 2>&1 || { echo "skip $sh: not installed"; continue; }

    check "$sh: updates everything, then restarts each running bot" \
        "pi update --all;pi-bots bot status;pi-bots bot restart bob;pi-bots bot restart steve;rc=0" \
        "$(run "$sh" "$TMP/bin" BOTS_JSON="$TWO" --)"

    check "$sh: arguments replace --all" \
        "pi update --extensions;pi-bots bot status;pi-bots bot restart bob;pi-bots bot restart steve;rc=0" \
        "$(run "$sh" "$TMP/bin" BOTS_JSON="$TWO" -- --extensions)"

    check "$sh: a failed update restarts nothing" \
        "pi update --all;rc=1" \
        "$(run "$sh" "$TMP/bin" BOTS_JSON="$TWO" PI_EXIT=1 --)"

    check "$sh: a failed restart still restarts the rest and fails" \
        "pi update --all;pi-bots bot status;pi-bots bot restart bob;pi-bots bot restart steve;rc=1" \
        "$(run "$sh" "$TMP/bin" BOTS_JSON="$TWO" FAIL_BOT=bob --)"

    check "$sh: unreadable bot status restarts nothing" \
        "pi update --all;pi-bots bot status;rc=0" \
        "$(run "$sh" "$TMP/bin" BOTS_JSON="not json" --)"

    check "$sh: without pi-bots it only updates" \
        "pi update --all;rc=0" \
        "$(run "$sh" "$TMP/nobots" --)"
done

echo "$TESTS tests, $FAILURES failures"
[[ $FAILURES -eq 0 ]]
