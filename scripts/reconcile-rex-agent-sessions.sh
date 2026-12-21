#!/usr/bin/env bash
# Retire the legacy Rex agent-session watcher (replaced by Rex 1.0.1 native
# Program Resume / OSC 7577 + dot-config/rex/init.lua) and validate/reload Rex.
# Usage: reconcile-rex-agent-sessions.sh --check | --apply
# Never replaces a foreign file or symlink. macOS only (Rex server + launchd).
set -e

MODE="${1:-}"
[[ "$MODE" == "--check" || "$MODE" == "--apply" ]] || { echo "Usage: $0 --check|--apply" >&2; exit 2; }

HOME_DIR="${REX_AGENT_SESSIONS_HOME:-$HOME}"
LABEL="com.snowboardtechie.rex-agent-sessions"
EXT_DEST="$HOME_DIR/.pi/agent/extensions/rex-agent-sessions.ts"
PLIST_DEST="$HOME_DIR/Library/LaunchAgents/$LABEL.plist"
LAUNCHCTL="${REX_AGENT_SESSIONS_LAUNCHCTL:-launchctl}"
REX_CONFIG_FILE="$HOME_DIR/.config/rex/init.lua"
drift=0

if [[ "$OSTYPE" != darwin* ]]; then
    echo "  Skipped (Rex agent-session restore is macOS-only)"
    exit 0
fi

# Retire launchd watcher plist if this repository installed it
if [[ -e "$PLIST_DEST" || -L "$PLIST_DEST" ]]; then
    if [[ -f "$PLIST_DEST" && ! -L "$PLIST_DEST" ]] && grep -q "rex-agent-sessions.py" "$PLIST_DEST"; then
        if [[ "$MODE" == "--apply" ]]; then
            "$LAUNCHCTL" bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
            rm "$PLIST_DEST"
            echo "  Removed retired $PLIST_DEST"
        else
            echo "  RETIRED $PLIST_DEST"; drift=1
        fi
    else
        echo "  WARNING: $PLIST_DEST is foreign (this repository did not make it), skipping"
    fi
else
    echo "  OK   $PLIST_DEST (retired)"
fi

# Retire Pi extension symlink if it points into this repository
if [[ -L "$EXT_DEST" ]]; then
    target="$(readlink "$EXT_DEST")"
    if [[ "$target" == */dot-pi/agent/extensions/rex-agent-sessions.ts ]]; then
        if [[ "$MODE" == "--apply" ]]; then
            rm "$EXT_DEST"
            echo "  Removed retired $EXT_DEST"
        else
            echo "  RETIRED $EXT_DEST"; drift=1
        fi
    else
        echo "  WARNING: $EXT_DEST is foreign (this repository did not make it), skipping"
    fi
elif [[ -e "$EXT_DEST" ]]; then
    echo "  WARNING: $EXT_DEST is foreign (this repository did not make it), skipping"
else
    echo "  OK   $EXT_DEST (retired)"
fi

# Validate (and on --apply, reload) Rex's native resume configuration
if [[ -n "${REX_AGENT_SESSIONS_REX+x}" ]]; then
    REX_BIN="$REX_AGENT_SESSIONS_REX"
elif [[ -n "${REX_BIN_DIR:-}" && -x "$REX_BIN_DIR/rex" ]]; then
    REX_BIN="$REX_BIN_DIR/rex"
elif command -v rex >/dev/null 2>&1; then
    REX_BIN="$(command -v rex)"
elif [[ -x "$HOME_DIR/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex" ]]; then
    REX_BIN="$HOME_DIR/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
else
    REX_BIN=""
fi

if [[ -n "$REX_BIN" && -f "$REX_CONFIG_FILE" ]]; then
    if REX_CONFIG="$REX_CONFIG_FILE" "$REX_BIN" --autostart=false config check >/dev/null 2>&1; then
        echo "  OK   $REX_CONFIG_FILE"
        if [[ "$MODE" == "--apply" ]] && "$REX_BIN" --autostart=false whoami --json >/dev/null 2>&1; then
            if "$REX_BIN" --autostart=false config reload >/dev/null 2>&1; then
                echo "  Reloaded Rex config"
            else
                echo "  WARNING: rex config reload failed"
                drift=1
            fi
        fi
    else
        echo "  WARNING: rex config check failed for $REX_CONFIG_FILE"
        drift=1
    fi
fi

exit $drift
