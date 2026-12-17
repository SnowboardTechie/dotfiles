#!/usr/bin/env bash
# agy-statusline.sh — an optional, stackable Antigravity CLI status-line segment
# showing the Claude plan's usage window, such as "Claude 42%" or "Claude 25% weekly".
#
# Enable it in agy with:
#   /statusline ~/code/dotfiles/dot-agents/scripts/agy-statusline.sh
# (with stack_with_default: true, so it sits beside the built-in status line).
#
# It never calls the network and never reads a login token: it only reads the cache that
# dot-agents/skills/coding-agent-handoff-supervision/scripts/claude-usage.sh writes
# (utilization, reset epoch, usage window; one value per line). When that cache is
# missing, unreadable, older than AGY_STATUSLINE_MAX_AGE seconds (default 900), or its
# usage window has already reset, it prints nothing and exits 0, so it can never break
# or slow the status line. agy's JSON payload on stdin is not needed and not read.

CACHE_FILE="${XDG_RUNTIME_DIR:-/tmp}/claude-usage-cache"
if [[ -n "${CLAUDE_CONFIG_DIR:-}" ]]; then
    # claude-usage.sh suffixes the cache for an explicit Claude config directory.
    suffix="$(printf '%s' "$CLAUDE_CONFIG_DIR" | shasum -a 256 2>/dev/null | cut -c1-8)"
    [[ -n "$suffix" ]] || exit 0
    CACHE_FILE="$CACHE_FILE-$suffix"
fi
MAX_AGE="${AGY_STATUSLINE_MAX_AGE:-900}"

[[ -f "$CACHE_FILE" && -r "$CACHE_FILE" ]] || exit 0

now="$(date +%s)"
mtime="$(stat -c %Y "$CACHE_FILE" 2>/dev/null || stat -f %m "$CACHE_FILE" 2>/dev/null)"
[[ "$mtime" =~ ^[0-9]+$ && "$MAX_AGE" =~ ^[0-9]+$ ]] || exit 0
(( now - mtime <= MAX_AGE )) || exit 0

{ IFS= read -r utilization; IFS= read -r reset_epoch; IFS= read -r window; } <"$CACHE_FILE" || true
window="${window:-5h}"
[[ "$utilization" =~ ^[0-9]+(\.[0-9]+)?$ && "$reset_epoch" =~ ^[0-9]+$ ]] || exit 0
(( reset_epoch > now )) || exit 0

pct="$(awk -v u="$utilization" 'BEGIN { printf "%.0f", u * 100 }' 2>/dev/null)"
[[ "$pct" =~ ^[0-9]+$ ]] || exit 0

case "$window" in
    5h) printf 'Claude %s%%\n' "$pct" ;;
    7d) printf 'Claude %s%% weekly\n' "$pct" ;;
esac
exit 0
