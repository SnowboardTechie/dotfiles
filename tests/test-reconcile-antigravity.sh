#!/usr/bin/env bash
# Tests for scripts/reconcile-antigravity.sh, dot-gemini/config/hooks.json and
# dot-agents/scripts/agy-statusline.sh, in throwaway homes removed on exit.
# PATH holds only the tools the scripts need plus, where a test wants it, a stub
# `agy` that exits 0: the real `agy` is never run.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RECON="$REPO_ROOT/scripts/reconcile-antigravity.sh"
HOOKS="$REPO_ROOT/dot-gemini/config/hooks.json"
STATUSLINE="$REPO_ROOT/dot-agents/scripts/agy-statusline.sh"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/antigravity-hooks-test-XXXXXX")"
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
yes_if() { if "$@"; then echo yes; else echo no; fi; }

mkdir -p "$TMP/sys" "$TMP/agy-bin"
for tool in bash cat cmp dirname ln mkdir readlink rm date stat awk shasum cut; do
    command -v "$tool" >/dev/null 2>&1 && ln -s "$(command -v "$tool")" "$TMP/sys/$tool"
done
printf '#!/bin/sh\necho "agy must not run" >&2\nexit 99\n' >"$TMP/agy-bin/agy"
chmod +x "$TMP/agy-bin/agy"
BASH_BIN="$(command -v bash)"

run() { # <home> <mode> [extra PATH dir]
    env -i HOME="$1" PATH="${3:+$3:}$TMP/sys" "$BASH_BIN" "$RECON" "$2"
}
tree() {
    (cd "$1" && find . -print | sort | while IFS= read -r p; do
        if [[ -L "$p" ]]; then echo "$p -> $(readlink "$p")"
        elif [[ -f "$p" ]]; then echo "$p $(cksum <"$p")"
        else echo "$p/"; fi
    done)
}

# --- hooks.json: Antigravity's schema, and every hook script it names exists ---
shape="$(python3 - "$HOOKS" "$REPO_ROOT" <<'PY'
import json, os, re, sys
hooks, root = json.load(open(sys.argv[1])), sys.argv[2]
FLAT = {"SessionStart", "PreInvocation", "PostInvocation", "Stop"}
GROUPED = {"PreToolUse", "PostToolUse"}
problems, events = [], []
def handler(h, where):
    if set(h) - {"type", "command", "timeout"}:
        problems.append(f"{where}: unknown keys {sorted(set(h) - {'type', 'command', 'timeout'})}")
    if h.get("type", "command") != "command":
        problems.append(f"{where}: type {h.get('type')}")
    if not isinstance(h.get("timeout"), int) or not 0 < h["timeout"] <= 30:
        problems.append(f"{where}: timeout {h.get('timeout')}")
    m = re.fullmatch(r'node "\$HOME/code/dotfiles/(dot-agents/hooks/[\w.-]+\.ts)"', h.get("command", ""))
    if not m:
        problems.append(f"{where}: command {h.get('command')!r}")
    elif not os.path.isfile(os.path.join(root, m.group(1))):
        problems.append(f"{where}: missing {m.group(1)}")
for name, spec in hooks.items():
    for event, entries in spec.items():
        if event == "enabled":
            continue
        events.append(f"{name}.{event}")
        if event in FLAT:
            for i, h in enumerate(entries):
                handler(h, f"{name}.{event}[{i}]")
        elif event in GROUPED:
            for i, group in enumerate(entries):
                if set(group) != {"matcher", "hooks"}:
                    problems.append(f"{name}.{event}[{i}]: keys {sorted(group)}")
                for j, h in enumerate(group.get("hooks", [])):
                    handler(h, f"{name}.{event}[{i}].hooks[{j}]")
        else:
            problems.append(f"{name}: unknown event {event}")
print(";".join(problems) or "ok")
print(",".join(sorted(events)))
print(hooks["guardrails"]["PostToolUse"][0]["matcher"])
print(hooks["rex-session"]["SessionStart"][0]["command"].split("/")[-1].rstrip('"'))
print(hooks["guardrails"]["Stop"][0]["command"].split("/")[-1].rstrip('"'))
PY
)"
check "hooks.json follows Antigravity's schema" "ok" "$(sed -n 1p <<<"$shape")"
check "hooks.json wires the four events" "guardrails.PostToolUse,guardrails.Stop,rex-session.PreInvocation,rex-session.SessionStart" "$(sed -n 2p <<<"$shape")"
check "PostToolUse matches the tools the guardrails read" "run_command|write_file|edit_file" "$(sed -n 3p <<<"$shape")"
check "SessionStart runs the Rex hook" "agy-rex-hook.ts" "$(sed -n 4p <<<"$shape")"
check "Stop runs the guardrails hook" "agy-guardrails-hook.ts" "$(sed -n 5p <<<"$shape")"
check "hooks.json is tracked, not ignored" "no" "$(yes_if git -C "$REPO_ROOT" check-ignore -q "$HOOKS")"

# --- reconciler -----------------------------------------------------------
check "reconciler is executable" "yes" "$(yes_if test -x "$RECON")"
check "bad usage exits 2" "2" "$(bash "$RECON" >/dev/null 2>&1; echo $?)"

H="$TMP/home-none"
mkdir -p "$H"
out="$(run "$H" --apply)"; rc=$?
check "no agy and no ~/.gemini: exits 0 and skips" "0 yes" "$rc $(yes_if grep -q Skipped <<<"$out")"
check "no agy and no ~/.gemini: nothing made" "" "$(cd "$H" && find . -mindepth 1)"

# reconcile-agent-skills.sh --apply makes ~/.gemini/config/skills on every machine;
# without agy that alone must not count as Antigravity being installed.
H="$TMP/home-skills-only"
mkdir -p "$H/.gemini/config/skills"
before="$(tree "$H")"
out="$(run "$H" --check)"; rc=$?
check "skills-only ~/.gemini: check exits 0 and skips" "0 yes" "$rc $(yes_if grep -q Skipped <<<"$out")"
out="$(run "$H" --apply)"; rc=$?
check "skills-only ~/.gemini: apply exits 0 and skips" "0 yes" "$rc $(yes_if grep -q Skipped <<<"$out")"
check "skills-only ~/.gemini: no hooks.json made" "no" "$(yes_if test -e "$H/.gemini/config/hooks.json" -o -L "$H/.gemini/config/hooks.json")"
check "skills-only ~/.gemini: home unchanged" "$before" "$(tree "$H")"

# A repository without dot-gemini/config/hooks.json fails closed and touches nothing.
COPY="$TMP/repo-no-hooks"
mkdir -p "$COPY/scripts"
cp "$RECON" "$COPY/scripts/reconcile-antigravity.sh"
H="$TMP/home-missing-source"
mkdir -p "$H/.gemini/antigravity-cli"
before="$(tree "$H")"
for mode in --check --apply; do
    env -i HOME="$H" PATH="$TMP/sys" "$BASH_BIN" "$COPY/scripts/reconcile-antigravity.sh" "$mode" >/dev/null 2>&1; rc=$?
    check "missing hooks.json source: $mode exits non-zero" "yes" "$(yes_if test "$rc" -ne 0)"
    check "missing hooks.json source: $mode leaves home alone" "$before" "$(tree "$H")"
done

H="$TMP/home-fresh"
mkdir -p "$H/.gemini/antigravity-cli"
echo '{"mine": true}' >"$H/.gemini/antigravity-cli/settings.json"
before="$(tree "$H")"
out="$(run "$H" --check)"; rc=$?
check "check exits 0" "0" "$rc"
check "check reports the missing link" "yes" "$(yes_if grep -qF "MISSING $H/.gemini/config/hooks.json" <<<"$out")"
check "check prints the status-line note" "yes" "$(yes_if grep -qF "/statusline $STATUSLINE" <<<"$out")"
check "check changes nothing" "$before" "$(tree "$H")"
out="$(run "$H" --apply)"; rc=$?
check "apply exits 0" "0" "$rc"
check "apply links hooks.json" "$HOOKS" "$(readlink "$H/.gemini/config/hooks.json")"
check "apply leaves the CLI settings alone" '{"mine": true}' "$(cat "$H/.gemini/antigravity-cli/settings.json")"
after="$(tree "$H")"
out="$(run "$H" --apply)"
check "second apply changes nothing" "$after" "$(tree "$H")"
check "second apply reports ok" "yes" "$(yes_if grep -qF "ok: $H/.gemini/config/hooks.json" <<<"$out")"

H="$TMP/home-agy-only"
mkdir -p "$H"
out="$(run "$H" --apply "$TMP/agy-bin" 2>&1)"
check "agy on PATH without ~/.gemini: links" "$HOOKS" "$(readlink "$H/.gemini/config/hooks.json")"
check "the reconciler never runs agy" "no" "$(yes_if grep -q 'agy must not run' <<<"$out")"

H="$TMP/home-repoint"
mkdir -p "$H/.gemini/config" "$H/.gemini/antigravity-cli"
ln -s /elsewhere/dotfiles/dot-gemini/config/hooks.json "$H/.gemini/config/hooks.json"
out="$(run "$H" --check)"
check "check names the link to repoint" "yes" "$(yes_if grep -qF "WOULD REPOINT $H/.gemini/config/hooks.json" <<<"$out")"
check "check leaves the link" "/elsewhere/dotfiles/dot-gemini/config/hooks.json" "$(readlink "$H/.gemini/config/hooks.json")"
run "$H" --apply >/dev/null
check "apply repoints a dangling link from another checkout" "$HOOKS" "$(readlink "$H/.gemini/config/hooks.json")"

H="$TMP/home-identical"
mkdir -p "$H/.gemini/config" "$H/.gemini/antigravity-cli"
cp "$HOOKS" "$H/.gemini/config/hooks.json"
run "$H" --apply >/dev/null
check "apply replaces an identical copy with the link" "$HOOKS" "$(readlink "$H/.gemini/config/hooks.json")"

H="$TMP/home-foreign"
mkdir -p "$H/.gemini/config" "$H/.gemini/antigravity-cli"
echo '{"mine": {}}' >"$H/.gemini/config/hooks.json"
out="$(run "$H" --apply)"; rc=$?
check "apply with a foreign file exits 0" "0" "$rc"
check "apply keeps a foreign hooks.json" '{"mine": {}}' "$(cat "$H/.gemini/config/hooks.json")"
check "apply warns about it" "yes" "$(yes_if grep -q 'hooks.json is foreign' <<<"$out")"
rm "$H/.gemini/config/hooks.json"
ln -s /elsewhere/hooks.json "$H/.gemini/config/hooks.json"
run "$H" --apply >/dev/null
check "apply keeps a foreign link" "/elsewhere/hooks.json" "$(readlink "$H/.gemini/config/hooks.json")"

check "setup-platform-configs runs it after the settings reconciler" "yes" \
    "$(yes_if bash -c 'grep -A6 -F "reconcile-antigravity-settings.sh\" --apply" "$1" | grep -qF "reconcile-antigravity.sh\" --apply"' _ "$REPO_ROOT/setup-platform-configs.sh")"
check "setup-omarchy registers it" "yes" "$(yes_if grep -qF 'reconcile-antigravity.sh"' "$REPO_ROOT/scripts/setup-omarchy.sh")"

# --- status-line segment: cache only, silent when unavailable ---------------
check "status line is executable" "yes" "$(yes_if test -x "$STATUSLINE")"
check "status line never calls curl or reads a login token" "no" \
    "$(yes_if grep -qE '(^|[^-])curl |security find|credentials' "$STATUSLINE")"
SL_RUN="$TMP/runtime"
mkdir -p "$SL_RUN"
statusline() { env -i HOME="$TMP" PATH="$TMP/sys" XDG_RUNTIME_DIR="$SL_RUN" "$@" "$BASH_BIN" "$STATUSLINE" </dev/null; }
out="$(statusline)"; rc=$?
check "no cache: silent exit 0" "0 []" "$rc [$out]"
future=$(( $(date +%s) + 3600 ))
printf '0.42\n%s\n5h\n' "$future" >"$SL_RUN/claude-usage-cache"
check "5-hour cache renders" "Claude 42%" "$(statusline)"
printf '0.25\n%s\n7d\n' "$future" >"$SL_RUN/claude-usage-cache"
check "weekly cache renders" "Claude 25% weekly" "$(statusline)"
printf '0.10\n%s\n' "$future" >"$SL_RUN/claude-usage-cache"
check "a two-line cache is a 5-hour reading" "Claude 10%" "$(statusline)"
printf '0.42\n%s\n5h\n' "$(( $(date +%s) - 60 ))" >"$SL_RUN/claude-usage-cache"
check "a usage window that has reset is silent" "" "$(statusline)"
printf 'garbage\n\n' >"$SL_RUN/claude-usage-cache"
out="$(statusline)"; rc=$?
check "a corrupt cache is silent, exit 0" "0 []" "$rc [$out]"
printf '0.42\n%s\n5h\n' "$future" >"$SL_RUN/claude-usage-cache"
touch -t 202001010000 "$SL_RUN/claude-usage-cache"
check "a stale cache is silent" "" "$(statusline)"
suffix="$(printf '%s' /tmp/other-claude | shasum -a 256 | cut -c1-8)"
printf '0.07\n%s\n5h\n' "$future" >"$SL_RUN/claude-usage-cache-$suffix"
check "CLAUDE_CONFIG_DIR reads its own cache" "Claude 7%" "$(statusline CLAUDE_CONFIG_DIR=/tmp/other-claude)"

echo "$TESTS tests, $FAILURES failures"
[[ $FAILURES -eq 0 ]]
