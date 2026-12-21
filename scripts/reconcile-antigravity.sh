#!/usr/bin/env bash
# reconcile-antigravity.sh — link the repository's Antigravity CLI hooks file,
# dot-gemini/config/hooks.json, to ~/.gemini/config/hooks.json. That file wires
# dot-agents/hooks/agy-rex-hook.ts (SessionStart, PreInvocation: Rex briefing,
# naming and OSC 7577 resume) and dot-agents/hooks/agy-guardrails-hook.ts
# (PostToolUse, Stop: the background-agent watch, the self-review gate, the stream
# rules and the vault check).
#
# It sits beside scripts/reconcile-antigravity-settings.sh, which owns
# ~/.gemini/antigravity-cli/settings.json; this script never touches that file.
# The global rules (~/.gemini/config/AGENTS.md) belong to reconcile-agent-rules.sh.
#
# Ownership: a link to dot-gemini/config/hooks.json in any checkout of this
# repository is repointed here, even when it dangles; a regular file
# byte-identical to the repository's becomes the link; anything else is foreign
# and left alone (reported). Skips when agy is not on PATH and there is no
# Antigravity directory (~/.gemini/antigravity-cli or ~/.gemini/antigravity),
# no ~/.gemini/config/config.json and no hooks.json link: a bare ~/.gemini/config/skills,
# which reconcile-agent-skills.sh makes everywhere, does not count.
# The optional status-line segment (dot-agents/scripts/agy-statusline.sh) is
# reported, never installed: the CLI keeps it in its own settings.

set -euo pipefail

usage() {
    cat <<'EOF'
Usage: reconcile-antigravity.sh (--check | --apply)

  --check   Report what ~/.gemini/config/hooks.json lacks. Never mutates the filesystem.
  --apply   Link the repository's hooks.json into ~/.gemini/config.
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
SRC="$REPO_ROOT/dot-gemini/config/hooks.json"
DEST="$HOME/.gemini/config/hooks.json"
STATUSLINE="$REPO_ROOT/dot-agents/scripts/agy-statusline.sh"

if [[ ! -f "$SRC" ]]; then
    echo "  ERROR: $SRC is missing" >&2
    exit 1
fi

echo "Antigravity CLI hooks ($MODE) for $DEST"

if ! command -v agy >/dev/null 2>&1 \
    && [[ ! -d "$HOME/.gemini/antigravity-cli" && ! -d "$HOME/.gemini/antigravity" \
        && ! -f "$HOME/.gemini/config/config.json" && ! -L "$DEST" ]]; then
    echo "  Skipped (no agy on PATH and no Antigravity directory)"
    exit 0
fi

target="$(readlink "$DEST" 2>/dev/null || true)"
if [[ -L "$DEST" && "$target" == "$SRC" ]]; then
    echo "  ok: $DEST"
elif [[ -L "$DEST" && "$target" == */dot-gemini/config/hooks.json ]]; then
    if [[ "$MODE" == "apply" ]]; then
        ln -sfn "$SRC" "$DEST"
        echo "  Repointed $DEST -> $SRC"
    else
        echo "  WOULD REPOINT $DEST from $target"
    fi
elif [[ -f "$DEST" && ! -L "$DEST" ]] && cmp -s "$SRC" "$DEST"; then
    if [[ "$MODE" == "apply" ]]; then
        rm "$DEST"
        ln -s "$SRC" "$DEST"
        echo "  Replaced identical file $DEST with a link"
    else
        echo "  WOULD REPLACE identical file $DEST with a link"
    fi
elif [[ -e "$DEST" || -L "$DEST" ]]; then
    echo "  WARNING: $DEST is foreign (this repository did not make it), skipping"
elif [[ "$MODE" == "apply" ]]; then
    mkdir -p "$(dirname "$DEST")"
    ln -s "$SRC" "$DEST"
    echo "  Linked $DEST"
else
    echo "  MISSING $DEST"
fi

echo "  Note: optional status-line segment (Claude usage, from cache only): /statusline $STATUSLINE"
exit 0
