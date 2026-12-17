#!/usr/bin/env bash
# reconcile-agent-rules.sh — link the one global rules file, dot-agents/GLOBAL-CORE.md,
# into each harness's user-level rules path:
#   ~/.pi/agent/AGENTS.md          Pi
#   ~/.claude/CLAUDE.md            Claude Code (its user-level file keeps that name)
#   ~/.gemini/config/AGENTS.md     the Antigravity CLI, on macOS, with agy on PATH, or when an
#                                  Antigravity directory, config.json or AGENTS.md link is present
#                                  (RECONCILE_ANTIGRAVITY_RULES=1|0 forces it on or off)
#   ~/.config/opencode/AGENTS.md   OpenCode, unless RECONCILE_OPENCODE_SKILLS=0, which removes only
#                                  a link this repository made there (Gnarbox uses Pi instead)
#   ~/.pi/pstack/AGENTS.md         pstack's Pi directory, only when it already exists
#                                  (scripts/reconcile-pi-pstack.sh creates it; PI_PSTACK_DIR moves it)
#
# Ownership: a link to GLOBAL-CORE.md, or to one of the per-harness rule files this repository
# used to keep (dot-pi/agent/AGENTS.md, dot-gemini/config/AGENTS.md, dot-claude/CLAUDE.md,
# dot-config/opencode/AGENTS.md) in any checkout, is this reconciler's own and is repointed here,
# even when it dangles. A regular file byte-identical to GLOBAL-CORE.md becomes the link. Any
# other file, directory or link is foreign and left alone (reported).
#
# GLOBAL-CORE.md must exist and stay within Antigravity's 24,000-byte per-file cap; past it the
# CLI silently truncates the file, so this reconciler fails closed (exit 1) instead of linking it.

set -euo pipefail

usage() {
    cat <<'EOF'
Usage: reconcile-agent-rules.sh (--check | --apply)

  --check   Report what each harness's rules path lacks. Never mutates the filesystem.
  --apply   Link dot-agents/GLOBAL-CORE.md into each harness's rules path.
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

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$REPO_ROOT/dot-agents/GLOBAL-CORE.md"
CAP=24000

echo "Global agent rules ($MODE) from $SRC"

if [[ ! -f "$SRC" ]]; then
    echo "  ERROR: $SRC is missing" >&2
    exit 1
fi
size="$(wc -c <"$SRC" | tr -d ' ')"
if [[ "$size" -gt "$CAP" ]]; then
    echo "  ERROR: $SRC is $size bytes, over Antigravity's $CAP-byte cap; shorten it before linking" >&2
    exit 1
fi

# True when the raw target of link $1 names this repository's rules file in any checkout.
repo_owned_link() {
    local target
    [[ -L "$1" ]] || return 1
    target="$(readlink "$1")"
    case "$target" in
        */dot-agents/GLOBAL-CORE.md | */dot-pi/agent/AGENTS.md | */dot-gemini/config/AGENTS.md | \
            */dot-claude/CLAUDE.md | */dot-config/opencode/AGENTS.md) return 0 ;;
    esac
    return 1
}

ensure_link() {
    local dest="$1"
    if [[ -L "$dest" && "$(readlink "$dest")" == "$SRC" ]]; then
        echo "  ok: $dest"
    elif repo_owned_link "$dest"; then
        if [[ "$MODE" == "apply" ]]; then
            ln -sfn "$SRC" "$dest"
            echo "  Repointed $dest -> $SRC"
        else
            echo "  WOULD REPOINT $dest from $(readlink "$dest")"
        fi
    elif [[ -f "$dest" && ! -L "$dest" ]] && cmp -s "$SRC" "$dest"; then
        if [[ "$MODE" == "apply" ]]; then
            rm "$dest"
            ln -s "$SRC" "$dest"
            echo "  Replaced identical file $dest with a link"
        else
            echo "  WOULD REPLACE identical file $dest with a link"
        fi
    elif [[ -e "$dest" || -L "$dest" ]]; then
        echo "  WARNING: $dest is foreign (this repository did not make it), skipping"
    elif [[ "$MODE" == "apply" ]]; then
        mkdir -p "$(dirname "$dest")"
        ln -s "$SRC" "$dest"
        echo "  Linked $dest"
    else
        echo "  MISSING $dest"
    fi
}

remove_owned_link() {
    local dest="$1"
    if repo_owned_link "$dest"; then
        if [[ "$MODE" == "apply" ]]; then
            rm "$dest"
            echo "  Removed $dest"
        else
            echo "  WOULD REMOVE $dest"
        fi
    elif [[ -e "$dest" || -L "$dest" ]]; then
        echo "  WARNING: $dest is foreign (this repository did not make it), skipping"
    fi
}

ensure_link "$HOME/.pi/agent/AGENTS.md"
ensure_link "$HOME/.claude/CLAUDE.md"

antigravity="${RECONCILE_ANTIGRAVITY_RULES:-}"
if [[ -z "$antigravity" ]]; then
    antigravity=0
    if [[ "${OSTYPE:-}" == darwin* ]] || command -v agy >/dev/null 2>&1 \
        || [[ -d "$HOME/.gemini/antigravity-cli" || -d "$HOME/.gemini/antigravity" \
            || -f "$HOME/.gemini/config/config.json" || -L "$HOME/.gemini/config/AGENTS.md" ]]; then
        antigravity=1
    fi
fi
if [[ "$antigravity" == "1" ]]; then
    ensure_link "$HOME/.gemini/config/AGENTS.md"
else
    echo "  Skipped $HOME/.gemini/config/AGENTS.md (no Antigravity CLI here)"
fi

if [[ "${RECONCILE_OPENCODE_SKILLS:-1}" == "0" ]]; then
    remove_owned_link "$HOME/.config/opencode/AGENTS.md"
else
    ensure_link "$HOME/.config/opencode/AGENTS.md"
fi

PSTACK_DIR="${PI_PSTACK_DIR:-$HOME/.pi/pstack}"
if [[ -d "$PSTACK_DIR" ]]; then
    ensure_link "$PSTACK_DIR/AGENTS.md"
fi

exit 0
