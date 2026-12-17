#!/usr/bin/env bash
# Tests for scripts/reconcile-agent-rules.sh in throwaway homes, removed on exit.
# PATH holds only the tools the reconciler needs, so a real `agy` is never found;
# RECONCILE_ANTIGRAVITY_RULES pins the Antigravity target either way.

set -u

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RECON="$REPO_ROOT/scripts/reconcile-agent-rules.sh"
CORE="$REPO_ROOT/dot-agents/GLOBAL-CORE.md"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/agent-rules-test-XXXXXX")"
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
for tool in bash cat cmp dirname ln mkdir readlink rm tr wc; do
    ln -s "$(command -v "$tool")" "$TMP/sys/$tool"
done
printf '#!/bin/sh\nexit 0\n' >"$TMP/agy-bin/agy"
chmod +x "$TMP/agy-bin/agy"
BASH_BIN="$(command -v bash)"

run() { # <home> <mode> [VAR=value...]: Linux-like by default, Antigravity off
    local home="$1" mode="$2"
    shift 2
    env -i HOME="$home" PATH="$TMP/sys" OSTYPE=linux-gnu RECONCILE_ANTIGRAVITY_RULES=0 "$@" \
        "$BASH_BIN" "$RECON" "$mode"
}
tree() { # every path under a home with its link target or checksum
    (cd "$1" && find . -print | sort | while IFS= read -r p; do
        if [[ -L "$p" ]]; then echo "$p -> $(readlink "$p")"
        elif [[ -f "$p" ]]; then echo "$p $(cksum <"$p")"
        else echo "$p/"; fi
    done)
}
only_ok() { grep -vc -e '  ok:' -e '^Global agent rules' -e '  Skipped' <<<"$1"; }

check "GLOBAL-CORE.md fits Antigravity's cap" "yes" "$(yes_if test "$(wc -c <"$CORE")" -le 24000)"
check "reconciler is executable" "yes" "$(yes_if test -x "$RECON")"
check "bad usage exits 2" "2" "$(bash "$RECON" >/dev/null 2>&1; echo $?)"

# Fresh home.
H="$TMP/home-fresh"
mkdir -p "$H"
before="$(tree "$H")"
out="$(run "$H" --check)"; rc=$?
check "check exits 0" "0" "$rc"
check "check reports Pi's rules" "yes" "$(yes_if grep -qF "MISSING $H/.pi/agent/AGENTS.md" <<<"$out")"
check "check reports Claude Code's rules" "yes" "$(yes_if grep -qF "MISSING $H/.claude/CLAUDE.md" <<<"$out")"
check "check reports OpenCode's rules" "yes" "$(yes_if grep -qF "MISSING $H/.config/opencode/AGENTS.md" <<<"$out")"
check "check skips Antigravity when off" "yes" "$(yes_if grep -qF "Skipped $H/.gemini/config/AGENTS.md" <<<"$out")"
check "check changes nothing" "$before" "$(tree "$H")"

out="$(run "$H" --apply)"; rc=$?
check "apply exits 0" "0" "$rc"
check "apply links Pi's rules" "$CORE" "$(readlink "$H/.pi/agent/AGENTS.md")"
check "apply links Claude Code's rules" "$CORE" "$(readlink "$H/.claude/CLAUDE.md")"
check "apply links OpenCode's rules" "$CORE" "$(readlink "$H/.config/opencode/AGENTS.md")"
check "apply makes no Antigravity link when off" "no" "$(yes_if test -e "$H/.gemini")"
check "apply makes no pstack directory" "no" "$(yes_if test -e "$H/.pi/pstack")"

after="$(tree "$H")"
out="$(run "$H" --apply)"
check "second apply changes nothing" "$after" "$(tree "$H")"
check "second apply reports only ok" "0" "$(only_ok "$out")"
out="$(run "$H" --check)"
check "check after apply reports only ok" "0" "$(only_ok "$out")"

# Antigravity: forced on, detected by ~/.gemini/antigravity-cli, by agy on PATH, or by macOS.
H="$TMP/home-agy-forced"
mkdir -p "$H"
run "$H" --apply RECONCILE_ANTIGRAVITY_RULES=1 >/dev/null
check "RECONCILE_ANTIGRAVITY_RULES=1 links Antigravity's rules" "$CORE" "$(readlink "$H/.gemini/config/AGENTS.md")"

H="$TMP/home-gemini-dir"
mkdir -p "$H/.gemini/antigravity-cli"
env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu "$BASH_BIN" "$RECON" --apply >/dev/null
check "an existing ~/.gemini/antigravity-cli turns Antigravity on" "$CORE" "$(readlink "$H/.gemini/config/AGENTS.md")"

# reconcile-agent-skills.sh --apply makes ~/.gemini/config/skills on every machine;
# on Linux without agy that alone must not turn Antigravity on.
H="$TMP/home-gemini-skills-only"
mkdir -p "$H/.gemini/config/skills"
out="$(env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu "$BASH_BIN" "$RECON" --check)"
check "skills-only ~/.gemini: check skips Antigravity" "yes" "$(yes_if grep -qF "Skipped $H/.gemini/config/AGENTS.md" <<<"$out")"
out="$(env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu "$BASH_BIN" "$RECON" --apply)"
check "skills-only ~/.gemini: apply skips Antigravity" "yes" "$(yes_if grep -qF "Skipped $H/.gemini/config/AGENTS.md" <<<"$out")"
check "skills-only ~/.gemini: apply makes no AGENTS.md" "no" "$(yes_if test -e "$H/.gemini/config/AGENTS.md" -o -L "$H/.gemini/config/AGENTS.md")"

H="$TMP/home-agy-path"
mkdir -p "$H"
env -i HOME="$H" PATH="$TMP/agy-bin:$TMP/sys" OSTYPE=linux-gnu "$BASH_BIN" "$RECON" --apply >/dev/null
check "agy on PATH turns Antigravity on" "$CORE" "$(readlink "$H/.gemini/config/AGENTS.md")"

H="$TMP/home-macos"
mkdir -p "$H"
env -i HOME="$H" PATH="$TMP/sys" OSTYPE=darwin25 "$BASH_BIN" "$RECON" --apply >/dev/null
check "macOS turns Antigravity on" "$CORE" "$(readlink "$H/.gemini/config/AGENTS.md")"

H="$TMP/home-agy-off"
mkdir -p "$H/.gemini/antigravity-cli"
run "$H" --apply >/dev/null
check "RECONCILE_ANTIGRAVITY_RULES=0 wins over ~/.gemini/antigravity-cli" "no" "$(yes_if test -e "$H/.gemini/config/AGENTS.md")"

# Links to the old per-harness rule files, in this or another checkout, including dangling ones.
H="$TMP/home-migrate"
mkdir -p "$H/.pi/agent" "$H/.claude" "$H/.gemini/config" "$H/.config/opencode" "$H/.pi/pstack"
ln -s "$REPO_ROOT/dot-pi/agent/AGENTS.md" "$H/.pi/agent/AGENTS.md"
ln -s ../code/dotfiles/dot-claude/CLAUDE.md "$H/.claude/CLAUDE.md"
ln -s /elsewhere/dotfiles/dot-gemini/config/AGENTS.md "$H/.gemini/config/AGENTS.md"
ln -s /elsewhere/dotfiles/dot-config/opencode/AGENTS.md "$H/.config/opencode/AGENTS.md"
ln -s /elsewhere/dotfiles/dot-agents/GLOBAL-CORE.md "$H/.pi/pstack/AGENTS.md"
before="$(tree "$H")"
out="$(run "$H" --check RECONCILE_ANTIGRAVITY_RULES=1)"
check "check names five links to repoint" "5" "$(grep -c 'WOULD REPOINT' <<<"$out")"
check "check leaves the old links" "$before" "$(tree "$H")"
run "$H" --apply RECONCILE_ANTIGRAVITY_RULES=1 >/dev/null
for dest in .pi/agent/AGENTS.md .claude/CLAUDE.md .gemini/config/AGENTS.md .config/opencode/AGENTS.md .pi/pstack/AGENTS.md; do
    check "apply repoints $dest" "$CORE" "$(readlink "$H/$dest")"
done

# Identical copies become links; foreign files, links and directories are kept.
H="$TMP/home-foreign"
mkdir -p "$H/.pi/agent" "$H/.claude" "$H/.config/opencode/AGENTS.md" "$H/.gemini/config"
cp "$CORE" "$H/.pi/agent/AGENTS.md"
echo "my own rules" >"$H/.claude/CLAUDE.md"
ln -s /elsewhere/my-rules.md "$H/.gemini/config/AGENTS.md"
out="$(run "$H" --check RECONCILE_ANTIGRAVITY_RULES=1)"
check "check names the identical copy" "yes" "$(yes_if grep -qF "WOULD REPLACE identical file $H/.pi/agent/AGENTS.md" <<<"$out")"
check "check leaves the identical copy" "no" "$(yes_if test -L "$H/.pi/agent/AGENTS.md")"
out="$(run "$H" --apply RECONCILE_ANTIGRAVITY_RULES=1)"; rc=$?
check "apply with foreign entries exits 0" "0" "$rc"
check "apply replaces an identical copy with the link" "$CORE" "$(readlink "$H/.pi/agent/AGENTS.md")"
check "apply keeps a foreign file" "my own rules" "$(cat "$H/.claude/CLAUDE.md")"
check "apply keeps a foreign link" "/elsewhere/my-rules.md" "$(readlink "$H/.gemini/config/AGENTS.md")"
check "apply keeps a foreign directory" "yes" "$(yes_if test -d "$H/.config/opencode/AGENTS.md")"
check "apply warns about each foreign entry" "3" "$(grep -c 'is foreign' <<<"$out")"

# RECONCILE_OPENCODE_SKILLS=0 removes only a link this repository made.
H="$TMP/home-no-opencode"
mkdir -p "$H/.config/opencode"
ln -s "$REPO_ROOT/dot-config/opencode/AGENTS.md" "$H/.config/opencode/AGENTS.md"
out="$(run "$H" --check RECONCILE_OPENCODE_SKILLS=0)"
check "no OpenCode: check names the removal" "yes" "$(yes_if grep -qF "WOULD REMOVE $H/.config/opencode/AGENTS.md" <<<"$out")"
check "no OpenCode: check keeps the link" "yes" "$(yes_if test -L "$H/.config/opencode/AGENTS.md")"
run "$H" --apply RECONCILE_OPENCODE_SKILLS=0 >/dev/null
check "no OpenCode: apply removes the repository's old link" "no" "$(yes_if test -L "$H/.config/opencode/AGENTS.md")"
check "no OpenCode: Pi still linked" "$CORE" "$(readlink "$H/.pi/agent/AGENTS.md")"
ln -s "$CORE" "$H/.config/opencode/AGENTS.md"
run "$H" --apply RECONCILE_OPENCODE_SKILLS=0 >/dev/null
check "no OpenCode: apply removes a GLOBAL-CORE.md link" "no" "$(yes_if test -L "$H/.config/opencode/AGENTS.md")"
echo "mine" >"$H/.config/opencode/AGENTS.md"
out="$(run "$H" --apply RECONCILE_OPENCODE_SKILLS=0)"
check "no OpenCode: apply keeps a foreign file" "mine" "$(cat "$H/.config/opencode/AGENTS.md")"
check "no OpenCode: apply warns about it" "yes" "$(yes_if grep -q 'opencode/AGENTS.md is foreign' <<<"$out")"

# pstack's directory: linked only when it exists; PI_PSTACK_DIR moves it.
H="$TMP/home-pstack"
mkdir -p "$H/.pi/pstack"
run "$H" --apply >/dev/null
check "pstack present: linked" "$CORE" "$(readlink "$H/.pi/pstack/AGENTS.md")"
H="$TMP/home-pstack-moved"
mkdir -p "$H/elsewhere"
run "$H" --apply PI_PSTACK_DIR="$H/elsewhere" >/dev/null
check "PI_PSTACK_DIR is honoured" "$CORE" "$(readlink "$H/elsewhere/AGENTS.md")"

# An oversized or missing GLOBAL-CORE.md fails closed, changing nothing.
FAKE="$TMP/fake-repo"
mkdir -p "$FAKE/scripts" "$FAKE/dot-agents"
cp "$RECON" "$FAKE/scripts/"
head -c 24001 /dev/zero | tr '\0' 'x' >"$FAKE/dot-agents/GLOBAL-CORE.md"
H="$TMP/home-oversized"
mkdir -p "$H"
out="$(env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu RECONCILE_ANTIGRAVITY_RULES=0 \
    "$BASH_BIN" "$FAKE/scripts/reconcile-agent-rules.sh" --apply 2>&1)"; rc=$?
check "oversized GLOBAL-CORE.md exits 1" "1" "$rc"
check "oversized GLOBAL-CORE.md names the cap" "yes" "$(yes_if grep -q 'over Antigravity' <<<"$out")"
check "oversized GLOBAL-CORE.md links nothing" "" "$(cd "$H" && find . -mindepth 1)"
head -c 24000 /dev/zero | tr '\0' 'x' >"$FAKE/dot-agents/GLOBAL-CORE.md"
out="$(env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu RECONCILE_ANTIGRAVITY_RULES=0 \
    "$BASH_BIN" "$FAKE/scripts/reconcile-agent-rules.sh" --check 2>&1)"; rc=$?
check "exactly 24,000 bytes is accepted" "0" "$rc"
rm "$FAKE/dot-agents/GLOBAL-CORE.md"
out="$(env -i HOME="$H" PATH="$TMP/sys" OSTYPE=linux-gnu "$BASH_BIN" "$FAKE/scripts/reconcile-agent-rules.sh" --check 2>&1)"; rc=$?
check "missing GLOBAL-CORE.md exits 1" "1" "$rc"

check "setup-platform-configs runs the reconciler" "yes" \
    "$(yes_if grep -qF 'scripts/reconcile-agent-rules.sh" --apply' "$REPO_ROOT/setup-platform-configs.sh")"
check "setup-omarchy registers the reconciler" "yes" \
    "$(yes_if grep -qF 'reconcile-agent-rules.sh"' "$REPO_ROOT/scripts/setup-omarchy.sh")"
# Stow folds ~/.config (and on a fresh home ~/.pi or ~/.claude) into this repository, so applying the reconciler can
# leave an untracked, ignored symlink at a retired path. A retired path must never be tracked or a regular file again.
regular_file() { test -f "$1" && test ! -L "$1"; }
tracked() { git -C "$REPO_ROOT" ls-files --error-unmatch "$1" >/dev/null 2>&1; }
in_git=no
git -C "$REPO_ROOT" rev-parse --is-inside-work-tree >/dev/null 2>&1 && in_git=yes
for old in dot-pi/agent/AGENTS.md dot-gemini/config/AGENTS.md dot-claude/CLAUDE.md dot-config/opencode/AGENTS.md; do
    check "the retired $old is not a regular file" "no" "$(yes_if regular_file "$REPO_ROOT/$old")"
    if [[ $in_git == yes ]]; then
        check "the retired $old is not tracked" "no" "$(yes_if tracked "$old")"
        check "the retired $old is gitignored" "yes" "$(yes_if git -C "$REPO_ROOT" check-ignore -q "$old")"
    fi
done

echo "$TESTS tests, $FAILURES failures"
[[ $FAILURES -eq 0 ]]
